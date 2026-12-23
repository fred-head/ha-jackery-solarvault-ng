"""Compare observer steps in two checkouts using isolated Python processes."""

import argparse
import asyncio
import hashlib
import json
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

from benchmark_protocol_observer import START, TOPIC, capture, fields, message, owner, sample


def stream():
    # The original probe sequence, with deterministic timestamps.
    cases = [message(fields(i), START + i) for i in range(1, 66)]
    cases.extend(
        [
            message({"batSoc": 50, "pvPw": 200}, START + 66),
            message({"cts": [{"devType": 3, "subType": 2}] * 20}, START + 67, 101),
            message({"cmd": 444}, START + 68),
            message({"devType": 99, "subType": 44}, START + 69, 101),
            message({"other": 2}, START + 70, 555),
        ]
    )
    yield from cases * 3
    yield "restore"
    yield message({"batSoc": None, "pv1": {"pvPw": "bad"}}, START + 100)
    yield message({"mixed": [{"nested": [1] * 24}] * 19}, START + 101)
    yield dict(message({"unknown": 1}, START + 102), payload=None)
    yield dict(message({"unknown": 1}, START + 103), topic="other/device/host/status")
    for i in range(140):
        yield message({"devType": 300 + i, "subType": 5}, START + 200 + i, 101)
        yield message({"cmd": 600 + i}, START + 400 + i)
        yield message({}, START + 600 + i, 900 + i)
    yield "restore"
    yield "clear"
    for name, count in (
        ("mixed", 14),
        ("structure_budget", 55),
        ("sampled", 9),
        ("full", 110),
        ("raw_budget", 70),
        ("oversize", 6),
    ):
        for i in range(count):
            yield sample(name, i)
        yield "restore"
    for i in range(8):
        yield dict(topic=TOPIC, payload=b"\xff" + bytes([i]), now=START + i)
    yield "restore"
    yield "clear"


async def replay():
    cap = owner()
    results = []
    calls = []
    signals = []
    observe = capture.ProtocolDiscoveryState.observe

    def track(*args, **kwargs):
        findings = observe(*args, **kwargs)
        signals.extend(asdict(item) for item in findings)
        return findings

    with patch.object(capture.ProtocolDiscoveryState, "observe", track):
        for step in stream():
            signals.clear()
            before = cap._store.calls
            result = None
            if step == "restore":
                await cap.async_flush()
                cap = owner(cap._store)
                await cap.async_load()
            elif step == "clear":
                await cap.async_clear()
                assert cap._store.data is None
                cap = owner(cap._store)
                await cap.async_load()
            elif "body" in step:
                result = cap.observe(**step)
            else:
                result = cap.observe_invalid(**step)
            calls.append(cap._store.calls - before)
            # Preserve insertion order, including the sampling eviction queue.
            state = (result, signals, asdict(cap.snapshot()), cap.raw_snapshot(), cap._serialize())
            results.append(hashlib.sha256(json.dumps(state, separators=(",", ":")).encode()).hexdigest())
    return dict(results=results, calls=calls)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path, nargs="?")
    args = parser.parse_args()
    current = asyncio.run(replay())
    if not args.baseline:
        print(json.dumps(current))
        return
    baseline = json.loads(subprocess.check_output([sys.executable, str(Path(__file__).resolve())], cwd=args.baseline))
    for index, (old, new) in enumerate(zip(baseline["results"], current["results"], strict=True), 1):
        if old != new:
            raise SystemExit(f"State differs at step {index}")
    print(f"{len(current['results'])} identical steps")
    for label, run in (("baseline", baseline), ("current", current)):
        calls = run["calls"]
        print(label, "save requests", sum(calls), "first 210", sum(calls[:210]), "max per step", max(calls))
    if max(current["calls"]) > 1:
        raise SystemExit("Duplicate save request")


if __name__ == "__main__":
    main()
