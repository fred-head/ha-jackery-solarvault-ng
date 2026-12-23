"""Offline observer benchmark. Run with the project Python, from the checkout to measure."""

import argparse
import gc
import json
import platform
import subprocess
import sys
import tracemalloc
from collections import Counter
from contextlib import ExitStack
from importlib.metadata import version
from math import ceil
from pathlib import Path
from statistics import median
from time import perf_counter_ns, thread_time_ns
from unittest.mock import patch

sys.path.insert(0, str(Path.cwd()))
from custom_components.jackery import protocol_capture as capture  # noqa: E402

TOPIC = "hb/device/SYNTHETIC/status"
START = 1_800_000_000.0
SCENARIOS = (
    "disabled",
    "empty",
    "known",
    "known10",
    "known32",
    "known64",
    "repeat",
    "new",
    "identical",
    "sampled",
    "admitted",
    "full",
    "raw_budget",
    "oversize",
    "structure_budget",
    "mixed",
)


class Store:
    calls = 0
    data = None

    def async_delay_save(self, callback, delay):
        self.calls += 1

    async def async_save(self, data):
        self.data = data

    async def async_load(self):
        return self.data

    async def async_remove(self):
        self.data = None


def owner(store=None):
    with patch.object(capture, "private_entry_store", return_value=store or Store()):
        return capture.ProtocolDiscoveryCapture(None, "benchmark", "hb", "SYNTHETIC")


def message(body, now, kind=2):
    envelope = {"type": kind, "body": body}
    return dict(
        topic=TOPIC, raw_envelope=envelope, body=body, message_type=kind, now=now, payload=json.dumps(envelope).encode()
    )


def mixed(i, now):
    meter = dict(deviceSn="SHELLY", devType=3, subType=2, aPhasePw=i, tPhasePw=i, funForm=1, schePhase=0)
    stream = [
        (2, dict(cmd=106, pvPw=i, batSoc=50, pv1={"pvPw": i})),
        (101, dict(cmd=110, cts=[meter])),
        (102, meter),
        (106, dict(cmd=120, gridInPw=i, gridOutPw=0)),
        (107, dict(workModel=4)),
        *[(23, dict(deviceSn=sn, devType=1, subType=0, inEgy=i, outEgy=0)) for sn in ("BAT1", "BAT2")],
    ]
    kind, body = stream[i % len(stream)]
    return message(body, now, kind)


def fields(n):
    return {f"field{j}": j for j in range(n)}


def sample(name, i):
    now = START + i
    if name == "mixed":
        return mixed(i, now)
    if name == "new":
        return message(fields(i + 1), now)
    if name == "structure_budget":
        return message({f"k{j}": [[0, None, "value"]] for j in range(16 + i % 48)}, now)
    if name == "repeat":
        return message(fields(10), now)
    if name in ("identical", "sampled"):
        return message({"unknown": 0 if name == "identical" else i}, now)
    if name in ("full", "admitted", "raw_budget", "oversize"):
        size = {"raw_budget": 3800, "oversize": 8192}.get(name, 16)
        return message({"unknown": "x" * size + str(i)}, START + i * 3600)
    return message({"batSoc": 50, "pvPw": i}, now)


def batch(name, count):
    cap = None if name == "disabled" else owner()
    signatures = {"known": 1, "known10": 10, "known32": 32, "known64": 64, "repeat": 64, "mixed": 32}.get(name, 0)
    if signatures:
        for i in range(1, signatures + 1):
            cap.observe(**message(fields(i), START - 100 + i))
        assert len(cap.snapshot().structures) == signatures
    seed = {"identical": 1, "sampled": 4, "full": 100, "raw_budget": 60, "structure_budget": 48}.get(name, 0)
    for i in range(seed):
        cap.observe(**sample(name, i))
    if name == "full":
        assert len(cap._events) == 100
    if name == "raw_budget":
        assert cap._overflow_count
    if name == "structure_budget":
        assert cap.snapshot().structural_overflow
    return cap, [sample(name, i) for i in range(seed, seed + count)]


def deliver(cap, data):
    if cap is not None:
        cap.observe(**data)


def instrument(name, count):
    cap, inputs = batch(name, count)
    calls = Counter()

    def track(obj, key):
        original = getattr(obj, key)
        calls[key] = 0

        def counted(*args, **kwargs):
            calls[key] += 1
            return original(*args, **kwargs)

        return patch.object(obj, key, counted)

    with ExitStack() as stack:
        for key in ("snapshot", "to_storage", "enforce_storage_budget"):
            stack.enter_context(track(capture.ProtocolDiscoveryState, key))
        for key in ("_serialize", "_enforce_limits", "_raw_storage"):
            stack.enter_context(track(capture.ProtocolDiscoveryCapture, key))
        for obj, key in ((json, "dumps"), (capture, "compact_size"), (Store, "async_delay_save")):
            stack.enter_context(track(obj, key))
        for data in inputs:
            deliver(cap, data)
    cap, inputs = batch(name, count)
    peaks = []
    tracemalloc.start()
    try:
        for data in inputs:
            tracemalloc.reset_peak()
            before = tracemalloc.get_traced_memory()[0]
            deliver(cap, data)
            peaks.append(tracemalloc.get_traced_memory()[1] - before)
    finally:
        tracemalloc.stop()
    return dict(calls=calls, probe_n=count, median_peak_bytes=median(peaks))


def stats(values):
    ordered = sorted(values)
    return dict(
        p50=median(values),
        p95=ordered[ceil(0.95 * len(values)) - 1],
        p99=ordered[ceil(0.99 * len(values)) - 1],
        maximum=ordered[-1],
        total=sum(values),
    )


def benchmark(name, rounds, count):
    wall, cpu = [], []
    collections = [0, 0, 0]
    duration = [0, 0, 0]
    start = 0

    def on_gc(phase, info):
        nonlocal start
        if phase == "start":
            start = perf_counter_ns()
        else:
            gen = info["generation"]
            collections[gen] += 1
            duration[gen] += perf_counter_ns() - start

    # Restart growing scenarios before signature or ring saturation.
    chunk = 48 if name in ("new", "admitted", "oversize") else count
    for run in range(rounds + 1):
        for offset in range(0, count, chunk):
            cap, inputs = batch(name, min(chunk, count - offset))
            if run == 0:
                for data in inputs:
                    deliver(cap, data)
                continue
            gc.callbacks.append(on_gc)
            try:
                for data in inputs:
                    c = thread_time_ns()
                    t = perf_counter_ns()
                    deliver(cap, data)
                    elapsed = perf_counter_ns() - t
                    spent = thread_time_ns() - c
                    wall.append(elapsed)
                    cpu.append(spent)
            finally:
                gc.callbacks.remove(on_gc)
    return dict(
        wall_ns=stats(wall),
        cpu_ns=stats(cpu),
        messages_s=round(len(wall) * 1e9 / sum(wall)),
        gc_count=collections,
        gc_ns=duration,
        **instrument(name, min(chunk, 96)),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--count", type=int, default=480)
    args = parser.parse_args()
    if args.rounds < 1 or args.count < 1:
        parser.error("Use positive rounds and count")
    result = dict(
        commit=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        architecture=platform.machine(),
        python=platform.python_version(),
        ha=version("homeassistant"),
        rounds=args.rounds,
        count=args.count,
        warmup_rounds=1,
        scenarios={name: benchmark(name, args.rounds, args.count) for name in SCENARIOS},
    )
    print(json.dumps(result, separators=(",", ":")))


if __name__ == "__main__":
    main()
