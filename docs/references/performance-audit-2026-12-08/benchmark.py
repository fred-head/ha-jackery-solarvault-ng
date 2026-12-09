"""Offline analytical harness; no broker, HA instance, or production-file writes.

Run with the repository .venv Python. Archives and results require --workspace
under the persistent cache. The sink measures native values and extra attributes,
NOT HA state calculation/state machine/recorder. Storage scheduling is a counter.
"""
from __future__ import annotations

import argparse
import gc
import importlib.metadata
import io
import json
import platform
import statistics
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


def summary(values):
    ordered = sorted(values)
    return {"n": len(values), "p50_us": statistics.median(values) / 1000,
            "p95_us": ordered[int((len(values) - 1) * .95)] / 1000,
            "p99_us": ordered[int((len(values) - 1) * .99)] / 1000,
            "max_us": max(values) / 1000}


class StoreSink:
    calls = 0

    def async_delay_save(self, *args, **kwargs):
        self.calls += 1


def worker(root, count):
    sys.path.insert(0, str(root))
    from custom_components.jackery.child_migration import _known_field
    from custom_components.jackery.number import NUMBERS, JackeryMainNumber
    from custom_components.jackery.protocol_capture import ProtocolDiscoveryCapture
    from custom_components.jackery.select import JackeryAutoStandbySelect, JackeryWorkModeSelect
    from custom_components.jackery.sensor import (
        SENSORS,
        SUBDEVICE_SENSORS,
        JackeryDataCoordinator,
        JackerySensor,
        JackerySubDeviceSensor,
        JackeryWorkModeSensor,
    )
    from custom_components.jackery.switch import (
        JackeryFollowMeterSwitch,
        JackeryMainSwitch,
        JackeryOptimisticSwitch,
    )

    def make_capture():
        store = StoreSink()
        with patch("custom_components.jackery.protocol_capture.private_entry_store", return_value=store):
            cap = ProtocolDiscoveryCapture(None, "audit", "hb", "SYNTHETIC-HOST")
        return cap, store

    def make_coord(observer, batteries):
        cap, store = make_capture()
        c = JackeryDataCoordinator(None, "hb", None, None, "SYNTHETIC-HOST",
                                   protocol_discovery_capture=cap if observer else None)
        c._protocol_discovery_active = observer
        entities = [JackerySensor(k, c, "audit") for k, cfg in SENSORS.items()
                    if cfg.get("entity_registry_enabled_default", True)]
        entities += [JackeryWorkModeSensor(c, "audit")]
        entities += [JackerySubDeviceSensor("SYNTHETIC-METER", 3, k, cfg, c, "audit",
                     data_key="cts", sensor_group="ct_3phase")
                     for k, cfg in SUBDEVICE_SENSORS["ct_3phase"].items()]
        for sn in ["SYNTHETIC-BAT1", "SYNTHETIC-BAT2"]:
            c._child_membership().register(sn, expansion_battery=True)
            if batteries:
                entities += [JackerySubDeviceSensor(sn, 1, k, cfg, c, "audit",
                             use_expansion=True, sensor_group="expansion_battery")
                             for k, cfg in SUBDEVICE_SENSORS["expansion_battery"].items()]
        c._child_membership().register("SYNTHETIC-METER")
        for cls, key in [(JackeryMainSwitch, "isAutoStandby"), (JackeryMainSwitch, "swEps"),
                         (JackeryOptimisticSwitch, "offGridDown"),
                         (JackeryOptimisticSwitch, "socForceChg"),
                         (JackeryFollowMeterSwitch, "isFollowMeterPw")]:
            entities.append(cls(key, c, "audit", translation_key=key))
        for key, cfg in NUMBERS.items():
            entities.append(JackeryMainNumber(key, cfg["min"], cfg["max"], cfg["step"],
                                             c, "audit", unit=cfg["unit"]))
        entities += [JackeryAutoStandbySelect(c, "audit"), JackeryWorkModeSelect(c, "audit")]
        stats = {"writes": 0, "same_native_and_extra": 0, "child_writes": 0}
        for i, entity in enumerate(entities):
            previous = [object()]

            def sink(entity=entity, previous=previous):
                # This is deliberately not called a complete HA-state comparison.
                pair = (getattr(entity, "native_value", getattr(entity, "_attr_is_on", None)),
                        entity.extra_state_attributes, entity.available,
                        getattr(entity, "_attr_current_option", None))
                stats["writes"] += 1
                stats["same_native_and_extra"] += pair == previous[0]
                stats["child_writes"] += isinstance(entity, JackerySubDeviceSensor)
                previous[0] = pair

            entity.async_write_ha_state = sink
            c.register_sensor(str(i), entity)
        return c, cap, store, stats

    host = {cfg["json_key"]: 10 for cfg in SENSORS.values() if cfg.get("json_key")}
    host.update(batSoc=80, batState=0, workMode=2, autoStandby=1, isAutoStandby=1,
                swEps=1, offGridDown=0, socForceChg=0, isFollowMeterPw=1,
                pvPw=400, batInPw=20, batOutPw=0, inOngridPw=0, outOngridPw=200,
                wname="Synthetic", wip="192.0.2.1", eip="192.0.2.2", wsig=-55,
                ethPort=1, pv1={"pvPw": 100, "commState": 1})
    meter = {cfg["key"]: 10 for cfg in SUBDEVICE_SENSORS["ct_3phase"].values()}
    meter.update(deviceSn="SYNTHETIC-METER", devType=3, subType=2,
                 commMode=1, commState=1, wip="192.0.2.3", funForm=0, schePhase=0)
    base = [{"type": 2, "body": {"cmd": 106, **host}},
            {"type": 106, "body": {"cmd": 120, "gridInPw": 0, "gridOutPw": 200}},
            {"type": 101, "body": {"cmd": 110, "devType": 3, "cts": [meter]}},
            *[{"type": 23, "body": {"deviceSn": sn, "devType": 1, "subType": 0,
                                    "inEgy": 1000, "outEgy": 500}}
              for sn in ["SYNTHETIC-BAT1", "SYNTHETIC-BAT2"]]]

    def message(obj):
        return SimpleNamespace(topic="hb/device/SYNTHETIC-HOST/status",
                               payload=json.dumps(obj, separators=(",", ":")).encode())

    sequences = {}
    sequences["identical_host"] = [message(base[0])]
    sequences["identical_mixed"] = [message(obj) for obj in base]
    sequences["changed_mixed"] = []
    for i in range(32):
        objs = json.loads(json.dumps(base))
        objs[0]["body"]["pvPw"] += i
        objs[2]["body"]["cts"][0]["aPhasePw"] += i
        for obj in objs:
            sequences["changed_mixed"].append(message(obj))
    rows = []
    # Observer on/off and counterfactual four missing battery listeners.
    for observer, batteries in [(False, True), (True, True), (False, False)]:
        for scenario, sequence in sequences.items():
            c, cap, store, stats = make_coord(observer, batteries)
            for msg in [message(obj) for obj in base]:
                c._handle_message(msg)
            for i in range(200):
                c._handle_message(sequence[i % len(sequence)])
            for key in stats:
                stats[key] = 0
            durations, cpu = [], []
            gc_times, starts = [], {}

            def gc_callback(phase, info):
                generation = info["generation"]
                if phase == "start":
                    starts[generation] = time.perf_counter_ns()
                elif generation in starts:
                    gc_times.append(time.perf_counter_ns() - starts.pop(generation))

            gc.callbacks.append(gc_callback)
            try:
                for i in range(count):
                    msg = sequence[i % len(sequence)]
                    t = time.perf_counter_ns()
                    cpu_start = time.thread_time_ns()
                    c._handle_message(msg)
                    cpu.append(time.thread_time_ns() - cpu_start)
                    durations.append(time.perf_counter_ns() - t)
            finally:
                gc.callbacks.remove(gc_callback)
            rows.append({"scenario": scenario, "observer": observer,
                         "listeners": len(c._sensors), "wall": summary(durations),
                         "thread_cpu": summary(cpu), "sink_counts": stats,
                         "gc": summary(gc_times) if gc_times else {"n": 0},
                         "storage_schedule_calls_including_warmup": store.calls,
                         "capture": {k: v for k, v in cap.raw_snapshot().items() if k != "events"}})
            assert not c.diagnostics_observation().protocol.error_counters

    # Isolate observer sampling on a full synthetic ring: not a real traffic model.
    cap, store = make_capture()
    obj = {"type": 2, "body": {"cmd": 106, "audit_unknown": "x" * 3800}}
    samples = []
    for i in range(140):
        obj["body"]["batSoc"] = i
        payload = json.dumps(obj).encode()
        t = time.perf_counter_ns()
        cap.observe(topic="hb/device/SYNTHETIC-HOST/status", payload=payload,
                    raw_envelope=obj, body=obj["body"], message_type=2,
                    now=1700000000 + i * 3601)
        if i >= 100:
            samples.append(time.perf_counter_ns() - t)
    ser = []
    for _ in range(100):
        t = time.perf_counter_ns()
        json.dumps(cap._serialize(), separators=(",", ":"))
        ser.append(time.perf_counter_ns() - t)
    return {"python": sys.version, "ha": importlib.metadata.version("homeassistant"),
            "platform": platform.platform(), "machine": platform.machine(), "rows": rows,
            "cloud_field_allowed": _known_field("sensor", "battery", "cloudfirmware",
                                               {"battery": {"charge_energy", "discharge_energy"}}, set()),
            "full_ring_capture_wall": summary(samples), "full_ring_serialize_wall": summary(ser),
            "full_ring": {k: v for k, v in cap.raw_snapshot().items() if k != "events"}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", type=Path)
    parser.add_argument("--workspace", type=Path)
    parser.add_argument("--count", type=int, default=3000)
    parser.add_argument("--rounds", type=int, default=3)
    args = parser.parse_args()
    assert tempfile.gettempdir() == "/home/fredmin/.cache/tmp", tempfile.gettempdir()
    if args.worker:
        print(json.dumps(worker(args.worker, args.count), indent=2))
        return
    repo = Path(__file__).resolve().parents[3]
    workspace = args.workspace.resolve()
    assert workspace.is_relative_to(Path(tempfile.gettempdir()))
    workspace.mkdir(parents=True, exist_ok=True)
    tags = ["v3.1.1", "v3.1.2", "v3.1.3"]
    for tag in tags:
        dest = workspace / tag
        dest.mkdir(exist_ok=True)
        archive = subprocess.check_output(["git", "archive", tag, "custom_components"], cwd=repo)
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            tar.extractall(dest, filter="data")
    for run in range(args.rounds):
        # Rotate ordering so one tag is not always measured first.
        for tag in tags[run % 3:] + tags[:run % 3]:
            result = subprocess.check_output([sys.executable, str(Path(__file__).resolve()),
                     "--worker", str(workspace / tag), "--count", str(args.count)], cwd=workspace)
            (workspace / f"{tag}-run{run + 1}.json").write_bytes(result)
            print(f"completed {tag} round {run + 1}", flush=True)


if __name__ == "__main__":
    main()
