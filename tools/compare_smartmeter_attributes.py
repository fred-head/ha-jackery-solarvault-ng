"""Measure SmartMeter events and compare Phase 3 against a Phase 2 checkout."""

import argparse
import asyncio
import json
import os
import platform
import subprocess
import sys
from collections import Counter
from importlib.metadata import version
from pathlib import Path
from statistics import median
from time import perf_counter_ns
from unittest.mock import patch

from benchmark_device_processing import Replay
from compare_device_processing import digest, observation
from homeassistant.core import callback

POWER_ATTRIBUTES = (
    "import_l1_w",
    "import_l2_w",
    "import_l3_w",
    "import_total_w",
    "export_l1_w",
    "export_l2_w",
    "export_l3_w",
    "export_total_w",
)
METER_ATTRIBUTES = (*POWER_ATTRIBUTES, "sche_phase", "fun_form")


def setup(scenario, mode):
    run = Replay("B" if scenario == "l1" else "E", False)
    if mode != "baseline":
        run.c.reduce_smartmeter_attributes = mode == "reduced"
    run.init()
    if scenario == "l1":
        messages = [run.msg(102, {"deviceSn": "METER", "aPhasePw": 777})]
    else:
        messages = list(run.mixed())
    return run, messages


def snapshot(run, meter_ids, *, project=False):
    if not project:
        return digest(observation(run))

    runtime, membership, entities, states = observation(run)

    def common_attrs(attrs):
        return {key: value for key, value in attrs.items() if key not in METER_ATTRIBUTES}

    entities = [(*row[:5], common_attrs(row[5]), *row[6:]) if row[1] in meter_ids else row for row in entities]
    # last_updated can differ when only removed attributes changed.
    states = [
        (eid, state, common_attrs(attrs), changed, reported)
        if eid in meter_ids
        else (eid, state, attrs, changed, updated, reported)
        for eid, state, attrs, changed, updated, reported in states
    ]
    return digest([runtime, membership, entities, states])


async def replay(scenario, mode):
    now = 1800000000.0
    with patch("time.time", lambda: now), patch("homeassistant.helpers.entity.timer", lambda: now):
        run, messages = setup(scenario, mode)
        meter = {e.entity_id: e._sensor_key for e in run.c._sensors.values() if getattr(e, "_plug_sn", None) == "METER"}
        work = []
        events = []
        counts = Counter()
        meter_counts = Counter()
        steps = []

        def profile(frame, event, arg):
            if event == "call" and (name := frame.f_code.co_name) in (
                "_update_from_coordinator",
                "_update_from_http",
                "async_write_ha_state",
            ):
                work.append((name, frame.f_locals["self"].entity_id))

        @callback
        def listen(event):
            old, new = event.data.get("old_state"), event.data["new_state"]
            kind = event.event_type
            if kind == "state_changed":
                kind = "attribute_change" if old is not None and old.state == new.state else "state_change"
            events.append((kind, new.entity_id, new.state, dict(new.attributes)))

        @callback
        def all_reports(_data):
            return True

        run.hass.bus.async_listen("state_changed", listen)
        run.hass.bus.async_listen("state_reported", listen, event_filter=all_reports)
        before = snapshot(run, meter)
        projected_before = snapshot(run, meter, project=True)
        for msg in messages:
            now += 1
            work.clear()
            events.clear()
            sys.setprofile(profile)
            try:
                run.c._handle_message(msg)
            finally:
                sys.setprofile(None)
            await asyncio.sleep(0)
            for name, eid, *_ in [*work, *events]:
                counts[name] += 1
                if eid in meter:
                    meter_counts[name] += 1
            after = snapshot(run, meter)
            projected_after = snapshot(run, meter, project=True)
            steps.append(
                {
                    "before": before,
                    "after": after,
                    "projected": (projected_before, projected_after),
                    "work": digest(work),
                    "events": digest(events),
                    # Compare all other-device events and the meter's native transitions.
                    "observable": digest(
                        [
                            event if event[1] not in meter else event[:3]
                            for event in events
                            if event[1] not in meter or event[0] == "state_change"
                        ]
                    ),
                }
            )
            before, projected_before = after, projected_after
            for eid, key in meter.items():
                state = run.hass.states.get(eid)
                if state is None:
                    continue
                attrs = state.attributes.keys() & set(METER_ATTRIBUTES)
                if mode != "reduced":
                    assert attrs == set(METER_ATTRIBUTES)
                elif f"{key}_w" in POWER_ATTRIBUTES:
                    assert attrs == {f"{key}_w"}
                elif key == "comm_mode":
                    assert attrs == {"sche_phase", "fun_form"}
                else:
                    assert not attrs
        if scenario == "l1":
            assert len(meter) == 19
            assert meter_counts["state_change"] == 1
            assert meter_counts["async_write_ha_state"] == meter_counts["_update_from_coordinator"] == 19
            assert meter_counts["attribute_change"] == (0 if mode == "reduced" else 18)
            assert meter_counts["state_reported"] == (18 if mode == "reduced" else 0)
        run.check()
        await run.c.async_stop()
        return dict(counts=counts, meter=meter_counts, steps=steps)


async def benchmark(scenario, mode, rounds):
    now = 1800000000.0
    with patch("time.time", lambda: now), patch("homeassistant.helpers.entity.timer", lambda: now):
        run, messages = setup(scenario, mode)
        if scenario == "l1":
            messages = [run.msg(102, {"deviceSn": "METER", "aPhasePw": 777 if i % 2 == 0 else 10}) for i in range(80)]
        elapsed = []
        for iteration in range(rounds + 1):
            start = perf_counter_ns()
            for msg in messages:
                now += 1
                run.c._handle_message(msg)
            if iteration:
                elapsed.append(perf_counter_ns() - start)
        run.check()
        await run.c.async_stop()
    return dict(messages_per_round=len(messages), rounds=rounds, median_round_ns=median(elapsed), round_ns=elapsed)


async def measure(mode, rounds):
    ret = {}
    for scenario in ("l1", "mixed"):
        ret[scenario] = await replay(scenario, mode)
        ret[scenario]["timing"] = await benchmark(scenario, mode, rounds)
    return ret


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path, nargs="?")
    parser.add_argument("--mode", choices=("baseline", "legacy", "reduced"), default="legacy")
    parser.add_argument("--rounds", type=int, default=9)
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("Use a positive number of rounds")
    if args.baseline is None:
        print(json.dumps(asyncio.run(measure(args.mode, args.rounds))))
        return

    results = {}
    for mode, cwd in (("baseline", args.baseline), ("legacy", Path.cwd()), ("reduced", Path.cwd())):
        results[mode] = json.loads(
            subprocess.check_output(
                [sys.executable, str(Path(__file__).resolve()), "--mode", mode, "--rounds", str(args.rounds)],
                cwd=cwd,
                env=dict(os.environ, PYTHONHASHSEED="0"),
            )
        )
    for scenario in ("l1", "mixed"):
        before, legacy, reduced = (results[mode][scenario] for mode in ("baseline", "legacy", "reduced"))
        assert before["steps"] == legacy["steps"], scenario
        assert before["counts"] == legacy["counts"], scenario
        for index, (old, new) in enumerate(zip(before["steps"], reduced["steps"], strict=True)):
            assert old["work"] == new["work"], (scenario, index, "callback/write order")
            assert old["projected"] == new["projected"], (scenario, index, "state")
            assert old["observable"] == new["observable"], (scenario, index, "event")
        old, new = before["counts"], reduced["counts"]
        assert old["state_change"] == new["state_change"]
        assert old.get("attribute_change", 0) - new.get("attribute_change", 0) == (
            new["state_reported"] - old["state_reported"]
        )
        for value in (before, legacy, reduced):
            value["messages"] = len(value.pop("steps"))
    print(json.dumps({"python": platform.python_version(), "ha": version("homeassistant"), **results}, indent=2))


if __name__ == "__main__":
    main()
