"""Offline Jackery replay. Load the integration from cwd, never contact a broker."""

import argparse
import asyncio
import gc
import json
import platform
import subprocess
import sys
import tracemalloc
from collections import Counter
from importlib.metadata import version
from pathlib import Path
from statistics import median
from time import perf_counter_ns, thread_time_ns, time
from types import SimpleNamespace
from unittest.mock import patch

from benchmark_protocol_observer import Store, fields, message, stats
from homeassistant.core import HomeAssistant

from custom_components.jackery import sensor as s
from custom_components.jackery.number import NUMBERS, JackeryMainNumber
from custom_components.jackery.protocol_capture import ProtocolDiscoveryCapture
from custom_components.jackery.select import JackeryAutoStandbySelect, JackeryWorkModeSelect
from custom_components.jackery.switch import (
    JackeryFollowMeterSwitch,
    JackeryMainSwitch,
    JackeryOptimisticSwitch,
    JackeryPlugSwitch,
)

SCENARIOS = ("A", "B", "C", "D", "E", "G", "F1", "F5", "F10", "F25", "F50", "F100")


def arrays(case):
    if case == "A":
        return {}
    meter = {cfg["key"]: 10 for cfg in s.SUBDEVICE_SENSORS["ct_3phase"].values()}
    meter.update(
        deviceSn="METER",
        devType=3,
        subType=5 if case == "C" else 2,
        commMode=1,
        commState=1,
        wip="192.0.2.3",
        funForm=0,
        schePhase=0,
    )
    if case.startswith("F"):
        return {"cts": [dict(meter, deviceSn=f"METER{i}") for i in range(int(case[1:]))]}
    devices = {"cts": [meter]}
    if case in ("D", "E"):
        devices["plugs"] = [
            dict(deviceSn=f"PLUG{i}", devType=6, sysSwitch=1, commMode=1, commState=1, inPw=12, totalEgy=20)
            for i in range(4)
        ]
    if case == "E":
        devices["cts"].extend(dict(sn=f"CT{i}", devType=2, subType=i, aPhasePw=15, tPhasePw=22) for i in range(1, 6))
        devices["collectors"] = [dict(deviceSn="COLLECT", devType=4, subType=7, inPw=25, outPw=0)]
    return devices


def host_fields():
    host = {cfg["json_key"]: 10 for cfg in s.SENSORS.values() if cfg.get("json_key")}
    host.update(
        cmd=106,
        defaultPw=100,
        batSoc=80,
        batState=0,
        workMode=2,
        autoStandby=1,
        isAutoStandby=1,
        swEps=1,
        offGridDown=0,
        socForceChg=0,
        isFollowMeterPw=1,
        pvPw=400,
        batInPw=20,
        batOutPw=0,
        inOngridPw=0,
        outOngridPw=200,
        wname="Synthetic",
        wip="192.0.2.1",
        eip="192.0.2.2",
        wsig=-55,
        ethPort=1,
        pv1={"pvPw": 100, "commState": 1},
    )
    return host


def main_entities(c, entry):
    for key, cfg in s.SENSORS.items():
        if cfg.get("entity_registry_enabled_default", True):
            yield s.JackerySensor(key, c, entry)
    yield s.JackeryWorkModeSensor(c, entry)
    for cls, key in [
        (JackeryMainSwitch, "isAutoStandby"),
        (JackeryMainSwitch, "swEps"),
        (JackeryOptimisticSwitch, "offGridDown"),
        (JackeryOptimisticSwitch, "socForceChg"),
        (JackeryFollowMeterSwitch, "isFollowMeterPw"),
    ]:
        yield cls(key, c, entry, translation_key=key)
    for key, cfg in NUMBERS.items():
        yield JackeryMainNumber(key, cfg["min"], cfg["max"], cfg["step"], c, entry, unit=cfg["unit"])
    yield JackeryAutoStandbySelect(c, entry)
    yield JackeryWorkModeSelect(c, entry)


class Replay:
    """Real discovery, synchronous registration in place of HA platform setup."""

    def __init__(self, case, observer, host="SYNTHETIC", writes=True):
        self.hass = HomeAssistant(str(Path.cwd()))
        self.host = host
        self.devices = arrays(case)
        self.writes = writes
        self.ids = {}
        cap = None
        if observer:
            with patch("custom_components.jackery.protocol_capture.private_entry_store", return_value=Store()):
                cap = ProtocolDiscoveryCapture(None, host, "hb", host)
            for i in range(1, 11):
                cap.observe(**message(fields(i), time() - 100 + i))
        c = self.c = s.JackeryDataCoordinator(None, "hb", None, None, host, protocol_discovery_capture=cap)
        c.config_entry_id = host
        c._protocol_discovery_active = observer
        c.add_entities_callback = c.add_switch_entities_callback = self.add
        self.add(main_entities(c, host))
        self.start = [self.msg(2, host_fields())]
        if self.devices:
            self.start.append(self.msg(101, dict(cmd=110, **self.devices)))
            if not case.startswith("F"):
                self.start.extend(
                    self.msg(23, dict(deviceSn=sn, devType=1, subType=0, inEgy=1000, outEgy=500))
                    for sn in ("BAT1", "BAT2")
                )
        if case == "C":
            self.add(
                s.JackerySmartMeterHttpSensor("METER", key, cfg, c, host)
                for key, cfg in s.SMARTMETER_HTTP_SENSOR_CONFIGS.items()
            )

    def add(self, entities):
        for e in entities:
            e.hass = self.hass
            domain = type(e).__module__.split(".")[-1]
            identity = (domain, e.unique_id)
            index = self.ids.setdefault(identity, len(self.ids))
            e.entity_id = f"{domain}.{self.host.lower()}_{index}"
            e._verified_state_writable = True
            e._attr_name = "Synthetic"
            e._attr_translation_key = None
            if not self.writes:
                e.async_write_ha_state = noop
            key = e.unique_id
            if hasattr(e, "_sm_sn"):
                key = f"http_{e._sm_sn}_{e._sensor_key}"
            elif isinstance(e, JackeryPlugSwitch):
                key = f"plug_switch_{e._plug_sn}"
            self.c.register_sensor(key, e)

    def msg(self, kind, body, flat=False):
        data = {"type": kind, **(body if flat else {"body": body})}
        return SimpleNamespace(topic=f"hb/device/{self.host}/status", payload=json.dumps(data).encode())

    def init(self):
        for m in self.start:
            self.c._handle_message(m)
        self.check()
        return self

    def check(self):
        assert not self.c.diagnostics_observation().protocol.error_counters
        assert len({e.entity_id for e in self.c._sensors.values()}) == len(self.c._sensors)

    def mixed(self):
        for i in range(8):
            yield self.start[0]
            yield self.msg(2, {"pvPw": 400 + i})
            yield self.msg(106, {"cmd": 120, "gridInPw": 0, "gridOutPw": 200})
            yield self.msg(107, {"workModel": 4, "pvPw": i}, True)
            if self.devices:
                sn = self.devices["cts"][0]["deviceSn"]
                yield self.start[1]
                yield self.msg(102, dict(deviceSn=sn, aPhasePw=i))
                yield self.msg(23, dict(deviceSn=sn, devType=3, aPhaseEgy=i))
                yield from self.start[2:]
                if "plugs" in self.devices:
                    yield self.msg(102, dict(deviceSn="PLUG1", sysSwitch=i % 2))


def noop():
    pass


def measure(action, count, rounds):
    wall, cpu = [], []
    runs = []
    collections = [0] * 3
    duration = [0] * 3
    start = 0

    def on_gc(phase, info):
        nonlocal start
        if phase == "start":
            start = perf_counter_ns()
        else:
            gen = info["generation"]
            collections[gen] += 1
            duration[gen] += perf_counter_ns() - start

    for i in range(count):
        action(i)
    for _ in range(rounds):
        gc.callbacks.append(on_gc)
        try:
            for i in range(count):
                c = thread_time_ns()
                t = perf_counter_ns()
                action(i)
                elapsed = perf_counter_ns() - t
                cpu.append(thread_time_ns() - c)
                wall.append(elapsed)
        finally:
            gc.callbacks.remove(on_gc)
        runs.append(median(wall[-count:]))
    peaks = []
    tracemalloc.start()
    try:
        for i in range(min(count, 16)):
            tracemalloc.reset_peak()
            before = tracemalloc.get_traced_memory()[0]
            action(i)
            peaks.append(tracemalloc.get_traced_memory()[1] - before)
    finally:
        tracemalloc.stop()
    return dict(
        n=len(wall),
        wall_ns=stats(wall),
        cpu_ns=stats(cpu),
        medians=runs,
        ops_s=round(len(wall) * 1e9 / sum(wall)),
        gc_count=collections,
        gc_ns=duration,
        peak_bytes=median(peaks),
    )


class Registry(dict):
    def items(self):
        self.scans += 1
        self.checked += len(self)
        return super().items()


class Source(list):
    def __iter__(self):
        self.searches += 1
        for item in super().__iter__():
            self.visits += 1
            yield item


def operations(r):
    """Count work separately from timing. Source probes cover only entity fan-out."""
    c = r.c
    reg = c._sensors = Registry(c._sensors)
    reg.scans = reg.checked = 0
    total = Counter()
    groups = getattr(c, "_child_listener_keys", None)
    if groups is not None:
        total["index_bytes"] = sys.getsizeof(groups) + sum(sys.getsizeof(v) for v in groups.values())

    def count(frame, event, arg):
        if event != "call":
            return
        name = frame.f_code.co_name
        if name in (
            "_update_from_coordinator",
            "classify_device",
            "child_is_available",
            "async_write_ha_state",
            "normalize_payload_fields",
        ):
            total[name] += 1
        if name == "async_fire_internal":
            total[frame.f_locals["event_type"]] += 1

    c._handle_message(r.start[0])
    reg.scans = reg.checked = 0
    sys.setprofile(count)
    try:
        c._handle_message(r.start[0])
        c._handle_message(
            r.msg(102, dict(deviceSn=r.devices["cts"][0]["deviceSn"], aPhasePw=777)) if r.devices else r.start[0]
        )
    finally:
        sys.setprofile(None)
    total.update(scans=reg.scans, checked=reg.checked, listeners=len(reg), messages=2)
    sources = []
    for key in ("cts", "plugs", "collectors"):
        if key in c._data_cache:
            src = Source(c._data_cache[key])
            src.searches = src.visits = 0
            c._data_cache[key] = src
            sources.append(src)
    c._distribute_data(c._data_cache)
    raw = {id(e._raw_data): e._raw_data for e in reg.values() if hasattr(e, "_raw_data")}
    total.update(
        searches=sum(x.searches for x in sources),
        visits=sum(x.visits for x in sources),
        raw_copies=len(raw),
        raw_bytes=sum(
            sys.getsizeof(x.copy()) + (sys.getsizeof(x) if not isinstance(x, dict) else 0) for x in raw.values()
        ),
    )
    return total


def isolate(case, count, rounds):
    r = Replay(case, False, writes=False).init()
    c = r.c
    data = c._data_cache
    children = tuple(c._known_plugs)

    def associate(i):
        for sn in children:
            c._entity_keys_for_subdevice(sn)

    result = {}
    for name, action in [
        ("associate", associate),
        ("availability", lambda i: c._update_subdevice_availability()),
        ("discovery", lambda i: c._check_for_new_plugs(data)),
        ("energy", lambda i: c._calculate_energy_flow(data)),
        ("dispatch", lambda i: c._distribute_data(data)),
    ]:
        result[name] = measure(action, count, rounds)
    if case == "B":
        item = data["cts"][0]
        sensors = {k: e for k, e in c._sensors.items() if getattr(e, "_plug_sn", None) == "METER"}
        c._sensors = sensors
        result["meter"] = measure(lambda i: c._distribute_data(data), count, rounds)
        for e in sensors.values():
            e._sensor_config = {"key": "absent"}
        result["lookup_and_copy"] = measure(lambda i: c._distribute_data(data), count, rounds)
        result["single_copy"] = measure(lambda i: dict(item), count, rounds)
        result["single_search"] = measure(
            lambda i: next(p for p in data["cts"] if p.get("sn") == "METER" or p.get("deviceSn") == "METER"),
            count,
            rounds,
        )
    if case == "D":
        c._sensors = {k: e for k, e in c._sensors.items() if isinstance(e, JackeryPlugSwitch)}
        result["switches"] = measure(lambda i: c._distribute_data(data), count, rounds)
    return result


def transitions(observer, count, rounds):
    r = Replay("D", observer).init()
    c = r.c

    def offline_recovery(i):
        c._subdevice_last_seen["METER"] = time() - s.OFFLINE_TIMEOUT - 1
        c._update_subdevice_availability()
        c._handle_message(r.start[1])

    def rediscover(i):
        c._remove_subdevice_from_ha("METER")
        c._handle_message(r.start[1])

    def first(i):
        fresh = Replay("B", observer, writes=False)
        fresh.c._handle_message(fresh.start[1])
        fresh.check()
        assert "METER" in fresh.c._known_plugs

    with patch(
        "homeassistant.helpers.device_registry.async_get",
        return_value=SimpleNamespace(async_get_devices=lambda **kwargs: ()),
    ):
        rows = {
            "initial_with_setup": measure(first, min(count, 48), rounds),
            "offline_recovery": measure(offline_recovery, count, rounds),
            "remove_rediscover": measure(rediscover, count, rounds),
        }
    r.check()
    assert len(c._sensors) == 120
    return rows


def benchmark(case, count, rounds):
    if case.startswith("F"):
        count = max(12, count // max(1, int(case[1:]) // 5))
    result = {"isolated": isolate(case, count, rounds)}
    for observer in (False, True):
        measurements = result["on" if observer else "off"] = {}
        if case == "D":
            measurements.update(transitions(observer, min(count, 96), rounds))
        for writes in (False, True):
            hosts = ("SYNTHETIC", "OTHER") if case == "G" else ("SYNTHETIC",)
            replays = [Replay(case, observer, h, writes).init() for h in hosts]
            stream = [
                (r.c._handle_message, m)
                for batch in zip(*(r.mixed() for r in replays), strict=True)
                for r, m in zip(replays, batch, strict=True)
            ]

            def run(i):
                handle, msg = stream[i % len(stream)]
                handle(msg)

            measurements["ha" if writes else "mqtt"] = measure(run, count, rounds)
            for r in replays:
                r.check()
            if writes:
                measurements["counts"] = operations(replays[0])
    return result


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--count", type=int, default=240)
    parser.add_argument("--cases", nargs="+", choices=SCENARIOS, default=SCENARIOS)
    args = parser.parse_args()
    if min(args.rounds, args.count) < 1:
        parser.error("Use positive rounds and count")
    result = dict(
        python=platform.python_version(),
        ha=version("homeassistant"),
        architecture=platform.machine(),
        commit=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        rounds=args.rounds,
        count=args.count,
        scenarios={},
    )
    for case in args.cases:
        print(case, file=sys.stderr, flush=True)
        result["scenarios"][case] = benchmark(case, args.count, args.rounds)
    print(json.dumps(result, separators=(",", ":")))


if __name__ == "__main__":
    asyncio.run(main())
