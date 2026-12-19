"""Measure MQTT fan-out with real Jackery entities and compare HA reporting per step."""

import argparse
import asyncio
import json
import os
import subprocess
import sys
from collections import Counter
from importlib.metadata import version
from math import ceil
from pathlib import Path
from time import perf_counter_ns
from unittest.mock import patch

from benchmark_device_processing import Replay, s
from compare_device_processing import digest, observation


def setup(scenario, attributes, reduce_writes):
    run = Replay("B" if scenario == "meter" else "E", False)
    run.c.reduce_smartmeter_attributes = attributes == "reduced"
    run.c.reduce_mqtt_state_writes = reduce_writes
    run.init()
    if scenario == "host":
        messages = [run.start[0]] * 80
    elif scenario == "meter":
        messages = [run.msg(102, {"deviceSn": "METER", "aPhasePw": x}) for x in (777, 10) * 40]
    elif scenario == "edges":
        messages = [
            run.msg(102, {"deviceSn": "METER", "aPhasePw": 0, "bPhasePw": None, "tPhasePw": 70}),
            run.msg(101, {"ct": [{"sn": "METER", "aPhasePw": None, "schePhase": 4}]}),
            run.msg(23, {"deviceSn": "METER", "aPhaseEgy": 0}),
            run.msg(107, {"workModel": 91, "batState": 91, "pvPw": 0}, True),
            run.msg(107, {"workModel": 92, "batState": 92, "gridBuyPw": 0}, True),
            run.msg(106, {"gridInPw": 0, "gridOutPw": 77}),
            run.msg(102, {"deviceSn": "METER", "AphasePw": 99, "TphasePw": 40}, True),
            "expire",
            run.msg(102, {"deviceSn": "METER", "aPhasePw": 0}),
            "offline",
            run.start[0],
            run.start[1],
        ]
    else:
        messages = list(run.mixed())
    return run, messages


def group(entity):
    if not isinstance(entity, (s.JackerySensor, s.JackeryWorkModeSensor, s.JackerySubDeviceSensor)):
        return "controls"
    sn = getattr(entity, "_plug_sn", None)
    if sn is None:
        return "host"
    return sn.rstrip("0123456789").lower()


def fixture_reporters(run, message):
    """Known reporting devices in the synthetic fixtures."""
    if isinstance(message, str):
        return None
    envelope = json.loads(message.payload)
    body = envelope.get("body", envelope)
    if envelope["type"] == 101:
        return {
            row.get("deviceSn") or row["sn"]
            for key, rows in body.items()
            if key in ("cts", "ct", "plugs", "collectors")
            for row in rows
        }
    return {body.get("deviceSn", run.host)}


def replay(scenario, attributes, reduce_writes):
    now = 1800000000.0
    with patch("time.time", lambda: now), patch("homeassistant.helpers.entity.timer", lambda: now):
        run, messages = setup(scenario, attributes, reduce_writes)
        counts = {}
        events = []
        calls = []
        steps = []

        def profile(frame, event, _arg):
            if event != "call":
                return
            name = frame.f_code.co_name
            local = frame.f_locals
            if name in ("_update_from_coordinator", "async_write_ha_state"):
                entity = local["self"]
                calls.append((name, entity.entity_id))
            elif name == "async_fire_internal":
                kind = local["event_type"]
                if kind not in ("state_changed", "state_reported"):
                    return
                data = local["event_data"]
                new = data["new_state"]
                old = data.get("old_state")
                if kind == "state_changed":
                    if old is not None and new.state == old.state:
                        kind = "attribute_change"
                    elif new.state == "unavailable" or (old is not None and old.state == "unavailable"):
                        kind = "availability_change"
                    else:
                        kind = "value_change"
                events.append((kind, new.entity_id, new.state, dict(new.attributes), new.last_reported.timestamp()))

        for message in messages:
            now += s.OFFLINE_TIMEOUT + 1 if message == "expire" else 1
            if message == "expire":
                # Keep the host fresh while meter freshness expires.
                run.c._runtime_state.record_host_activity(now)
            reporters = fixture_reporters(run, message)
            calls.clear()
            events.clear()
            sys.setprofile(profile)
            try:
                if message == "expire":
                    run.c._update_subdevice_availability()
                    run.c._calculate_energy_flow(run.c._data_cache)
                    for key in ("grid_net_power", "home_power"):
                        entity = next(e for e in run.c._sensors.values() if getattr(e, "_sensor_id", None) == key)
                        entity._update_from_coordinator(run.c._data_cache)
                elif message == "offline":
                    run.c._mark_all_offline()
                else:
                    run.c._handle_message(message)
            finally:
                sys.setprofile(None)
            by_id = {entity.entity_id: entity for entity in run.c._sensors.values()}
            for kind, eid, *_ in [*calls, *events]:
                entity = by_id[eid]
                counter = counts.setdefault(group(entity), Counter())
                counter[kind] += 1
                if kind == "state_reported":
                    own = getattr(entity, "_plug_sn", run.host)
                    counter["matching" if reporters is None or own in reporters else "foreign"] += 1
            runtime, membership, entities, states = observation(run)
            steps.append({
                "jackery": digest((runtime, membership, entities)),
                "calls": list(calls),
                "events": list(events),
                "states": states,
            })
        run.check()
        return {"counts": counts, "listeners": Counter(map(group, run.c._sensors.values())), "steps": steps}


def percentiles(values):
    values = sorted(values)
    return {f"p{p}_ns": values[ceil(len(values) * p / 100) - 1] for p in (50, 95, 99)} | {"max_ns": values[-1]}


def timing(scenario, attributes, reduce_writes, rounds, *, ha_window=False):
    lengths = []
    windows = []
    start_ns = None

    def timer():
        nonlocal start_ns
        current = perf_counter_ns()
        if start_ns is None:
            start_ns = current
        else:
            windows.append(current - start_ns)
            start_ns = None
        return now

    now = 1800000000.0
    with patch("time.time", lambda: now), patch("homeassistant.helpers.entity.timer", timer if ha_window else lambda: now):
        run, messages = setup(scenario, attributes, reduce_writes)
        for iteration in range(rounds + 1):
            if iteration == 1:
                windows.clear()
            for message in messages:
                now += 1
                before = perf_counter_ns()
                run.c._handle_message(message)
                elapsed = perf_counter_ns() - before
                if iteration:
                    lengths.append(elapsed)
        run.check()
    return (
        percentiles(windows) | {"sum_ns": sum(windows), "writes": len(windows)}
        if ha_window
        else percentiles(lengths) | {"messages": len(lengths)}
    )


def compare(before, after, *, reduce_writes):
    assert before["listeners"] == after["listeners"]
    latest = {}
    skipped = Counter()
    for old, new in zip(before["steps"], after["steps"], strict=True):
        if not reduce_writes:
            assert old == new
            continue
        assert old["jackery"] == new["jackery"]
        assert [x for x in old["calls"] if x[0] == "_update_from_coordinator"] == [
            x for x in new["calls"] if x[0] == "_update_from_coordinator"
        ]
        reports = iter(new["events"])
        next_event = next(reports, None)
        for row in old["events"]:
            kind, eid, _, _, reported = row
            if row == next_event:
                latest[eid] = reported
                next_event = next(reports, None)
            else:
                assert kind == "state_reported", (row, next_event)
                skipped[eid] += 1
        assert next_event is None
        for a, b in zip(old["states"], new["states"], strict=True):
            assert a[:-1] == b[:-1]
            assert b[-1] == latest.get(b[0], a[-1]), (a, b)
    return dict(skipped)


async def measure(reduce_writes, rounds):
    return {
        attributes: {
            scenario: replay(scenario, attributes, reduce_writes) | (
                {
                    "timing": timing(scenario, attributes, reduce_writes, rounds),
                    "ha_window": timing(scenario, attributes, reduce_writes, rounds, ha_window=True),
                } if scenario != "edges" else {}
            )
            for scenario in ("host", "meter", "mixed", "edges")
        }
        for attributes in ("legacy", "reduced")
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path, nargs="?")
    parser.add_argument("--reduce-writes", action="store_true")
    parser.add_argument("--rounds", default=9, type=int)
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("Use positive rounds")
    if args.baseline is None:
        print(json.dumps(asyncio.run(measure(args.reduce_writes, args.rounds))))
        return
    results = {}
    for mode, cwd in (("baseline", args.baseline), ("standard", Path.cwd()), ("optimized", Path.cwd())):
        command = [sys.executable, str(Path(__file__).resolve()), "--rounds", str(args.rounds)]
        if mode == "optimized":
            command.append("--reduce-writes")
        results[mode] = json.loads(subprocess.check_output(command, cwd=cwd, env=dict(os.environ, PYTHONHASHSEED="0")))
    for attributes, scenarios in results["baseline"].items():
        for scenario, baseline in scenarios.items():
            for mode in ("standard", "optimized"):
                result = results[mode][attributes][scenario]
                result["skipped_reports_by_entity"] = compare(baseline, result, reduce_writes=mode == "optimized")
                del result["steps"]
            del baseline["steps"]
    print(json.dumps({"ha": version("homeassistant"), **results}, indent=2))


if __name__ == "__main__":
    main()
