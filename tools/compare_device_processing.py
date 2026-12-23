"""Compare per-step Jackery and HA observations in two fresh, hash-seeded processes."""

import argparse
import asyncio
import hashlib
import json
import os
import subprocess
import sys
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from benchmark_device_processing import JackeryPlugSwitch, Replay, s

from custom_components.jackery.switch import plug_mqtt_control_allowed


def digest(value):
    def encode(x):
        if isinstance(x, set):
            return sorted(x)
        raise TypeError(type(x))

    return hashlib.sha256(json.dumps(value, default=encode, sort_keys=True).encode()).hexdigest()


def observation(r):
    c = r.c
    entities = []
    for key, e in c._sensors.items():
        control = plug_mqtt_control_allowed(e._plug_item()) if isinstance(e, JackeryPlugSwitch) else None
        entities.append(
            (
                key,
                e.entity_id,
                e.unique_id,
                e.available,
                getattr(e, "native_value", None),
                e.extra_state_attributes,
                dict(getattr(e, "_raw_data", {})),
                getattr(e, "_enum_raw_value", None),
                control,
            )
        )
    states = [
        (
            v.entity_id,
            v.state,
            dict(v.attributes),
            v.last_changed.timestamp(),
            v.last_updated.timestamp(),
            v.last_reported.timestamp(),
        )
        for v in r.hass.states.async_all()
    ]
    return [asdict(c._runtime_state), asdict(c._child_membership()), entities, states]


async def replay():
    now = 1800000000.0
    trace = []
    steps = []
    counts = Counter()

    def profile(frame, event, arg):
        if event != "call":
            return
        name = frame.f_code.co_name
        if name in ("_update_from_coordinator", "_update_from_http", "async_write_ha_state"):
            trace.append((name, frame.f_locals["self"].entity_id))
            counts[name] += 1
        elif name == "async_fire_internal":
            local = frame.f_locals
            event_type = local["event_type"]
            if event_type in ("state_changed", "state_reported"):
                data = local["event_data"]
                state = data.get("new_state")
                trace.append(
                    (
                        event_type,
                        data["entity_id"],
                        state.state if state else None,
                        dict(state.attributes) if state else None,
                        str(data.get("old_last_reported")),
                    )
                )
                counts[event_type] += 1

    with (
        patch("time.time", lambda: now),
        patch("homeassistant.helpers.entity.timer", lambda: now),
        patch(
            "homeassistant.helpers.device_registry.async_get",
            return_value=SimpleNamespace(async_get_devices=lambda **kwargs: ()),
        ),
    ):
        for case in ("A", "B", "C", "D", "E", "G"):
            runs = [Replay(case, True)]
            if case == "G":
                runs.append(Replay(case, False, "OTHER"))

            def step(label, action):
                nonlocal now
                now += 1
                trace.clear()
                sys.setprofile(profile)
                try:
                    action()
                finally:
                    sys.setprofile(None)
                for run in runs:
                    run.check()
                steps.append((case, label, digest(trace), digest([observation(run) for run in runs])))

            for r in runs:
                c = r.c
                for m in r.start + list(r.mixed())[:20]:
                    step("message", lambda: c._handle_message(m))
                if not r.devices:
                    continue
                if case == "B":
                    step("phase", lambda: c._handle_message(r.msg(102, dict(deviceSn="METER", aPhasePw=777))))
                    meter_ids = {e.entity_id for e in c._sensors.values() if getattr(e, "_plug_sn", None) == "METER"}
                    changed = [event for event in trace if event[0] == "state_changed" and event[1] in meter_ids]
                    assert len(changed) == len(meter_ids) == 19
                if case == "C":
                    step("http", lambda: c._distribute_http_data("METER", {"freq": 50}))
                    step("http timeout", lambda: c._mark_http_sensors_unavailable("METER"))
                for kind, body in [
                    (102, dict(deviceSn="METER", aPhasePw=0, bPhasePw=None)),
                    (101, dict(cts=[dict(deviceSn="METER", aPhasePw=None)])),
                    (23, dict(deviceSn="METER", devType=3, aPhasePw=77)),
                    (107, dict(pvPw=0, gridBuyPw=0)),
                    (106, dict(cmd=120, gridInPw=44)),
                ]:
                    step(str(kind), lambda: c._handle_message(r.msg(kind, body)))
                if "plugs" in r.devices:
                    step("cloud", lambda: c.get_plug_item("PLUG0").update(commMode=2))
                    step("lan", lambda: c._handle_message(r.msg(102, dict(deviceSn="PLUG0", commMode=1))))
                data = c._data_cache
                step(
                    "conflict",
                    lambda: data.update(
                        cts=[dict(sn="METER", deviceSn="X", aPhasePw=11), dict(deviceSn="METER", aPhasePw=55)]
                    ),
                )
                step("first match", lambda: c._distribute_data(data))
                step("mutate", lambda: data["cts"][0].update(aPhasePw=22))
                tail = list(c._sensors.items())
                pos = next(i for i, (_, e) in enumerate(tail) if getattr(e, "_plug_sn", None) == "METER") + 1
                for k, _ in tail[pos:]:
                    c.unregister_sensor(k)

                def mutate(payload):
                    trace.append(("before mutation", digest(observation(r))))
                    payload["cts"][0]["aPhasePw"] = 91
                    c.unregister_sensor("hook")
                    c.unregister_sensor(tail[-1][0])
                    c.register_sensor(*tail[-1])
                    trace.append(("after mutation", digest(observation(r))))

                hook = SimpleNamespace(
                    _update_from_coordinator=mutate,
                    entity_id="hook",
                    unique_id="hook",
                    available=True,
                    extra_state_attributes={},
                )
                c.register_sensor("hook", hook)
                for pair in tail[pos:]:
                    c.register_sensor(*pair)
                step("side effects", lambda: c._distribute_data(data))
                now += s.OFFLINE_TIMEOUT
                step("expire", c._update_subdevice_availability)
                step("recover", lambda: c._handle_message(r.start[1]))
                if case == "C":
                    step("http recovery", lambda: c._distribute_http_data("METER", {"freq": 49}))
                step("remove", lambda: c._remove_subdevice_from_ha("METER"))
                step("rediscover", lambda: c._handle_message(r.start[1]))
                step("unregister", lambda: [c.unregister_sensor(k) for k in tuple(c._sensors)])
                await c.async_stop()
                step("stop", lambda: None)
    assert all(counts[k] for k in ("async_write_ha_state", "state_changed", "state_reported", "_update_from_http"))
    return dict(steps=steps, counts=counts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path, nargs="?")
    args = parser.parse_args()
    if args.baseline is None:
        print(json.dumps(asyncio.run(replay())))
        return

    def run(root):
        return json.loads(
            subprocess.check_output(
                [sys.executable, str(Path(__file__).resolve())], cwd=root, env=dict(os.environ, PYTHONHASHSEED="0")
            )
        )

    before = run(args.baseline)
    after = run(Path.cwd())
    for i, (old, new) in enumerate(zip(before["steps"], after["steps"], strict=True)):
        if old != new:
            raise SystemExit(f"Step {i} {old[:2]} differs in {'trace' if old[2] != new[2] else 'state'}")
    assert before["counts"] == after["counts"]
    print(len(after["steps"]), "identical steps", after["counts"])


if __name__ == "__main__":
    main()
