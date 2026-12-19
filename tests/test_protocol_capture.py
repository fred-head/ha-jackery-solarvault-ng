"""Persistence, sampling, and raw-byte guarantees for Protocol Discovery."""

from __future__ import annotations

import base64
import hashlib
import json
from copy import deepcopy

import pytest

from custom_components.jackery import DOMAIN
from custom_components.jackery import capture_storage as capture_storage_module
from custom_components.jackery import protocol_capture as protocol_capture_module
from custom_components.jackery.capture_storage import compact_size
from custom_components.jackery.protocol_capture import (
    MAX_INITIAL_SAMPLES,
    MAX_PROTOCOL_EVENTS,
    MAX_PROTOCOL_EXPORT_BYTES,
    MAX_PROTOCOL_PAYLOAD_BYTES,
    MAX_PROTOCOL_RAW_STORAGE_BYTES,
    MAX_PROTOCOL_STRUCTURE_STORAGE_BYTES,
    PROTOCOL_CAPTURE_VERSION,
    ProtocolDiscoveryCapture,
    async_delete_protocol_capture,
    build_protocol_capture_export,
)

pytestmark = [
    pytest.mark.usefixtures("enable_custom_integrations"),
    pytest.mark.parametrize("load_registries", [False]),
]

TOPIC = "hb/device/HOST_A/status"


def _capture(hass, entry_id: str = "protocol-entry", prefix: str = "hb", host: str = "HOST_A"):
    return ProtocolDiscoveryCapture(hass, entry_id, prefix, host)


def _observe(
    capture: ProtocolDiscoveryCapture,
    payload: bytes,
    *,
    message_type: object = 2,
    body: dict | None = None,
    topic: str = TOPIC,
    now: float = 10_000,
) -> bool:
    data = body if body is not None else {"batSoc": 50, "newField": payload.decode("ascii", "replace")}
    return capture.observe(
        topic=topic,
        payload=payload,
        raw_envelope={"type": message_type, "body": data},
        body=data,
        message_type=message_type,
        now=now,
        qos=1,
        retain=False,
    )


async def test_only_findings_are_sampled_and_raw_bytes_are_preserved(hass) -> None:
    capture = _capture(hass)
    await capture.async_load()

    assert not _observe(
        capture,
        b'{"type":101,"body":{"plugs":[]}}',
        message_type=101,
        body={"plugs": []},
    )
    assert _observe(
        capture,
        b'{ "type" : 147, "body" : { "batSoc" : 50 } }',
        message_type=147,
        body={"batSoc": 50},
    )
    raw = b'{"type":2,"body":{"newField":"first","bad_utf8":"\xff"}}'
    assert _observe(capture, raw, message_type=2, body={"newField": "first"})

    snapshot = capture.raw_snapshot()
    assert snapshot["stored_count"] == 2
    assert snapshot["events"][0]["discovery_reason"] == "unknown_message_type"
    event = snapshot["events"][1]
    assert event["discovery_reason"] == "unknown_structure"
    assert base64.b64decode(event["payload_base64"]) == raw
    assert event["payload_size"] == len(raw)
    assert event["payload_truncated"] is False
    assert event["qos"] == 1
    assert event["retain"] is False
    await capture.async_clear()


async def test_unknown_device_classes_and_new_signatures_are_findings(hass) -> None:
    capture = _capture(hass)
    await capture.async_load()

    child_body = {
        "plugs": [{"devType": 4003, "subType": 7, "newChildValue": 1}],
    }
    assert _observe(
        capture,
        b'{"type":101,"body":{"plugs":[{"devType":4003,"subType":7}]}}',
        message_type=101,
        body=child_body,
    )
    assert capture.raw_snapshot()["events"][0]["discovery_reason"] == "unknown_device_type"

    before = len(capture.raw_snapshot()["events"])
    assert _observe(
        capture,
        b'{"type":2,"body":{"batSoc":50,"newField":10}}',
        body={"batSoc": 50, "newField": 10},
    )
    assert _observe(
        capture,
        b'{"type":2,"body":{"batSoc":51,"newField":11}}',
        body={"batSoc": 51, "newField": 11},
        now=10_001,
    )
    events = capture.raw_snapshot()["events"]
    assert len(events) == before + 2
    assert events[-2]["discovery_reason"] == "unknown_structure"
    assert events[-1]["discovery_reason"] == "unknown_structure"
    state = capture.snapshot()
    assert any(item.observation.count == 2 for item in state.structures)
    await capture.async_clear()


async def test_known_expansion_payload_is_not_sampled_twice(hass) -> None:
    capture = _capture(hass, entry_id="known-expansion-entry")
    await capture.async_load()
    body = {
        "deviceSn": "BATTERY",
        "devType": 1,
        "subType": 0,
        "inEgy": 100,
        "outEgy": 80,
    }

    captured = capture.observe(
        topic=TOPIC,
        payload=b'{"type":23,"body":{"devType":1,"subType":0,"inEgy":100,"outEgy":80}}',
        raw_envelope={"type": 23, "body": body},
        body=body,
        message_type=23,
        now=10_000,
    )

    assert captured is False
    assert capture.snapshot().structures == ()
    assert capture.raw_snapshot()["total_observed"] == 0
    assert capture.raw_snapshot()["stored_count"] == 0
    await capture.async_clear()


async def test_unknown_command_capture_persists_and_explicit_clear_resets_period(hass) -> None:
    capture = _capture(hass, entry_id="unknown-command-entry")
    await capture.async_load()
    body = {"cmd": 108}
    assert capture.observe(
        topic=TOPIC,
        payload=b'{"type":2,"body":{"cmd":108}}',
        raw_envelope={"type": 2, "body": body},
        body=body,
        message_type=2,
        now=10_000,
    )
    await capture.async_flush()

    restored = _capture(hass, entry_id="unknown-command-entry")
    await restored.async_load()
    assert restored.snapshot().unknown_commands[0].key.message_type == 2
    assert restored.snapshot().unknown_commands[0].key.command == 108
    assert restored.raw_snapshot()["events"][0]["discovery_reason"] == "unknown_command"

    await restored.async_clear()
    fresh_period = _capture(hass, entry_id="unknown-command-entry")
    await fresh_period.async_load()
    assert fresh_period.snapshot().unknown_commands == ()
    assert fresh_period.raw_snapshot()["events"] == []
    await fresh_period.async_clear()


async def test_sampling_deduplicates_and_allows_occasional_new_examples(hass) -> None:
    capture = _capture(hass)
    await capture.async_load()
    assert _observe(capture, b"sample-0")
    assert not _observe(capture, b"sample-0", now=10_001)
    for index in range(1, MAX_INITIAL_SAMPLES):
        assert _observe(capture, f"sample-{index}".encode(), now=10_000 + index)
    assert not _observe(capture, b"sample-after-four", now=10_010)
    assert _observe(capture, b"sample-after-hour", now=10_000 + 3 + 3600)

    snapshot = capture.raw_snapshot()
    assert snapshot["stored_count"] == MAX_INITIAL_SAMPLES + 1
    assert snapshot["sampled_out_count"] == 2
    await capture.async_clear()


async def test_invalid_and_non_utf8_payloads_are_captured_only_for_exact_host(hass) -> None:
    capture = _capture(hass)
    await capture.async_load()
    assert not capture.observe_invalid(
        topic="hb/device/OTHER/status",
        payload=b"foreign",
        now=10_000,
    )
    raw = b"\xff\xfe\x00bad json"
    assert capture.observe_invalid(topic=TOPIC, payload=raw, now=10_000)
    event = capture.raw_snapshot()["events"][0]
    assert event["discovery_reason"] == "invalid_envelope"
    assert base64.b64decode(event["payload_base64"]) == raw
    await capture.async_clear()


async def test_truncation_ring_buffer_and_raw_storage_budget(hass) -> None:
    capture = _capture(hass)
    await capture.async_load()
    large = b"a" * (MAX_PROTOCOL_PAYLOAD_BYTES + 1)
    assert capture.observe_invalid(topic=TOPIC, payload=large, now=1)
    event = capture.raw_snapshot()["events"][0]
    assert event["payload_truncated"] is True
    assert len(base64.b64decode(event["payload_base64"])) == MAX_PROTOCOL_PAYLOAD_BYTES

    for index in range(100):
        capture.observe_invalid(
            topic=TOPIC,
            payload=f"event-{index}".encode() + b"x" * 4_000,
            now=2 + (index + 1) * 3600,
        )
    saved = capture._serialize()
    assert len(capture.raw_snapshot()["events"]) <= MAX_PROTOCOL_EVENTS
    assert compact_size(saved["raw_capture"]) <= MAX_PROTOCOL_RAW_STORAGE_BYTES
    assert capture.raw_snapshot()["dropped_count"] > 0
    assert capture.raw_snapshot()["overflow_count"] > 0
    assert capture.raw_snapshot()["truncated_count"] == 1
    await capture.async_clear()


async def test_structure_counters_first_last_seen_and_raw_events_restore(hass) -> None:
    capture = _capture(hass)
    await capture.async_load()
    _observe(capture, b'{"type":147,"body":{"new":1}}', message_type=147, body={"new": 1}, now=100)
    _observe(capture, b'{"type":147,"body":{"new":2}}', message_type=147, body={"new": 2}, now=200)
    await capture.async_flush()

    restored = _capture(hass)
    await restored.async_load()
    type_bucket = restored.snapshot().unknown_message_types[0].observation
    assert (type_bucket.count, type_bucket.first_seen_at, type_bucket.last_seen_at) == (2, 100, 200)
    assert restored.raw_snapshot()["stored_count"] == 2
    assert base64.b64decode(restored.raw_snapshot()["events"][0]["payload_base64"]) == (
        b'{"type":147,"body":{"new":1}}'
    )
    assert compact_size(restored._serialize()["discovery_state"]) <= MAX_PROTOCOL_STRUCTURE_STORAGE_BYTES
    assert not _observe(
        restored,
        b'{"type":147,"body":{"new":1}}',
        message_type=147,
        body={"new": 1},
        now=300,
    )
    assert restored.raw_snapshot()["sampled_out_count"] == 1
    await restored.async_clear()


async def test_out_of_range_integer_bucket_preserves_full_capture_across_reload(hass) -> None:
    capture = _capture(hass, entry_id="integer-roundtrip-entry")
    await capture.async_load()
    payloads = [
        b'{"type":147,"body":{"batSoc":50}}',
        b'{"type":70000,"body":{"batSoc":51}}',
    ]
    assert _observe(
        capture,
        payloads[0],
        message_type=147,
        body={"batSoc": 50},
        now=100,
    )
    assert _observe(
        capture,
        payloads[1],
        message_type=70_000,
        body={"batSoc": 51},
        now=200,
    )
    expected_discovery = capture.snapshot()
    expected_raw = capture.raw_snapshot()
    assert [(item.key.kind, item.key.value) for item in expected_discovery.unknown_message_types] == [
        ("integer", 147),
        ("integer", None),
    ]
    await capture.async_flush()

    restored = _capture(hass, entry_id="integer-roundtrip-entry")
    await restored.async_load()

    assert restored.snapshot() == expected_discovery
    restored_buckets = {
        (item.key.kind, item.key.value): item.observation
        for item in restored.snapshot().unknown_message_types
    }
    assert (restored_buckets[("integer", 147)].count,
            restored_buckets[("integer", 147)].first_seen_at,
            restored_buckets[("integer", 147)].last_seen_at) == (1, 100, 100)
    assert (restored_buckets[("integer", None)].count,
            restored_buckets[("integer", None)].first_seen_at,
            restored_buckets[("integer", None)].last_seen_at) == (1, 200, 200)
    restored_raw = restored.raw_snapshot()
    assert restored_raw == expected_raw
    assert restored_raw["total_captured"] == expected_raw["total_captured"] == 2
    assert restored_raw["stored_count"] == expected_raw["stored_count"] == 2
    assert [base64.b64decode(item["payload_base64"]) for item in restored_raw["events"]] == payloads
    assert await restored._store.async_load() is not None
    await restored.async_clear()


async def test_overflow_and_traversal_counts_survive_restore(hass) -> None:
    capture = _capture(hass, entry_id="overflow-entry")
    await capture.async_load()
    for message_type in range(2_000, 2_000 + 34):
        body = {"batSoc": 50}
        raw = json.dumps({"type": message_type, "body": body}).encode()
        _observe(
            capture,
            raw,
            message_type=message_type,
            body=body,
            now=10_000 + message_type,
        )
    large_body = {f"field-{index}": index for index in range(70)}
    _observe(
        capture,
        json.dumps({"type": 2, "body": large_body}).encode(),
        message_type=2,
        body=large_body,
        now=20_000,
    )
    before = capture.snapshot()
    assert before.message_type_overflow == 2
    assert before.traversal_dropped == 6
    await capture.async_flush()

    restored = _capture(hass, entry_id="overflow-entry")
    await restored.async_load()
    after = restored.snapshot()
    assert after.message_type_overflow == before.message_type_overflow
    assert after.traversal_dropped == before.traversal_dropped
    assert after.unknown_message_types == before.unknown_message_types
    await restored.async_clear()


async def test_host_binding_prefix_change_entry_isolation_and_host_change(hass) -> None:
    original = _capture(hass)
    await original.async_load()
    _observe(original, b'{"type":147,"body":{"x":1}}', message_type=147, body={"x": 1})
    await original.async_flush()

    isolated = _capture(hass, entry_id="another-entry")
    await isolated.async_load()
    assert isolated.raw_snapshot()["stored_count"] == 0

    prefix_changed = _capture(hass, prefix="newroot")
    await prefix_changed.async_load()
    assert prefix_changed.raw_snapshot()["stored_count"] == 1
    assert prefix_changed.raw_snapshot()["events"][0]["topic"] == TOPIC

    changed_host = _capture(hass, host="HOST_B")
    await changed_host.async_load()
    assert changed_host.raw_snapshot()["stored_count"] == 0
    assert changed_host.snapshot().unknown_message_types == ()
    await async_delete_protocol_capture(hass, "another-entry")
    await async_delete_protocol_capture(hass, "protocol-entry")


async def test_corrupted_state_is_discarded_fail_closed(hass) -> None:
    capture = _capture(hass, entry_id="corrupt-entry")
    await capture.async_load()
    _observe(capture, b'{"type":147,"body":{"x":1}}', message_type=147, body={"x": 1})
    await capture.async_flush()

    stored = await capture._store.async_load()
    assert stored is not None
    corrupted = deepcopy(stored)
    corrupted["discovery_state"]["unknown_message_types"][0]["kind"] = {"bad": "shape"}
    await capture._store.async_save(corrupted)

    restored = _capture(hass, entry_id="corrupt-entry")
    await restored.async_load()
    assert restored.snapshot().unknown_message_types == ()
    assert restored.raw_snapshot()["stored_count"] == 0
    assert await restored._store.async_load() is None


async def test_deactivation_clear_cancels_delayed_saves(hass) -> None:
    capture = _capture(hass, entry_id="clear-entry")
    await capture.async_load()
    assert _observe(capture, b'{"type":147,"body":{"x":1}}', message_type=147, body={"x": 1})
    await capture.async_clear()
    assert await capture._store.async_load() is None
    assert not capture.observe_invalid(topic=TOPIC, payload=b"late", now=20_000)
    assert await capture._store.async_load() is None


async def test_both_capture_extensions_respect_independent_24k_and_112k_budgets(hass) -> None:
    capture = _capture(hass, entry_id="export-entry")
    await capture.async_load()
    for index in range(20):
        _observe(
            capture,
            json.dumps({"type": 147, "body": {"new": index}}).encode(),
            message_type=147,
            body={"new": index},
            now=10_000 + index,
        )
    raw = capture.raw_snapshot()
    base = {
        "normal": "x" * 63_000,
        "experimental_alert_capture": {"events": [{"payload_base64": "a" * 20_000}]},
    }
    exported = build_protocol_capture_export(raw, base)
    complete = {**base, "experimental_protocol_capture": exported}
    assert compact_size(exported) <= MAX_PROTOCOL_EXPORT_BYTES
    assert compact_size(complete) <= 64 * 1024 + 24 * 1024 + MAX_PROTOCOL_EXPORT_BYTES
    assert exported["privacy_warning"]
    assert exported["events"]
    assert all(item["topic"] == "{prefix}/device/{host}/status" for item in exported["events"])
    assert exported["export_omitted_count"] == raw["stored_count"] - len(exported["events"])
    await capture.async_clear()


async def test_protocol_store_is_private_versioned_and_entry_scoped(hass, monkeypatch) -> None:
    real_store = capture_storage_module.Store
    created: list[tuple[int, str, bool]] = []

    def recording_store(hass, version: int, key: str, *args, **kwargs):
        created.append((version, key, kwargs.get("private", False)))
        return real_store(hass, version, key, *args, **kwargs)

    monkeypatch.setattr(capture_storage_module, "Store", recording_store)
    capture = _capture(hass, entry_id="private-entry")
    await capture.async_load()
    await capture.async_clear()
    assert created == [
        (
            PROTOCOL_CAPTURE_VERSION,
            f"{DOMAIN}.private-entry.experimental_protocol_discovery",
            True,
        ),
    ]


async def test_known_messages_do_no_snapshot_budget_or_storage_work(hass, monkeypatch) -> None:
    capture = _capture(hass)
    assert _observe(capture, b"example")
    await capture.async_flush()

    def unexpected(*args, **kwargs):
        pytest.fail("Unchanged observation performed storage or snapshot work")

    with monkeypatch.context() as scoped:
        for name in ("snapshot", "to_storage", "enforce_storage_budget"):
            scoped.setattr(capture.state, name, unexpected)
        for name in ("_schedule_save", "_serialize", "_enforce_limits"):
            scoped.setattr(capture, name, unexpected)
        assert not _observe(capture, b"known", body={"batSoc": 0, "pvPw": 0})
    await capture.async_clear()


async def test_traversal_without_signals_schedules_persistence(hass, monkeypatch) -> None:
    capture = _capture(hass)
    saves = []
    monkeypatch.setattr(capture, "_schedule_save", lambda: saves.append(capture.snapshot()))
    assert not _observe(capture, b"many", body={"cts": [{}] * 20}, message_type=101)
    assert len(saves) == 1
    assert saves[0].traversal_dropped == 4
    assert capture.raw_snapshot()["total_observed"] == 0
    await capture.async_flush()
    restored = _capture(hass)
    await restored.async_load()
    assert restored.snapshot() == saves[0]
    await restored.async_clear()


async def test_one_save_per_finding_including_invalid_rejected_and_dropped(hass, monkeypatch) -> None:
    capture = _capture(hass)
    saves = []
    monkeypatch.setattr(capture, "_schedule_save", lambda: saves.append(True))
    for payload, expected in ((b"a", True), (b"a", False), (None, False)):
        for invalid in (False, True):
            saves.clear()
            if invalid:
                result = capture.observe_invalid(topic=TOPIC, payload=payload, now=10_000)
            else:
                result = _observe(capture, payload, body={"unknown": 1})
            assert result is expected
            assert saves == [True]
    raw = capture.raw_snapshot()
    assert raw["total_observed"] == 6
    assert raw["total_captured"] == raw["dropped_count"] == raw["sampled_out_count"] == 2
    await capture.async_clear()


async def test_sampling_interval_skips_hash_but_keeps_digest_window(hass, monkeypatch) -> None:
    capture = _capture(hass)
    for i in range(MAX_INITIAL_SAMPLES):
        assert _observe(capture, str(i).encode())
    payload = b"unique" * 1000
    original = hashlib.sha256

    def checked(data):
        assert data != payload
        return original(data)

    with monkeypatch.context() as scoped:
        scoped.setattr(hashlib, "sha256", checked)
        assert not _observe(capture, payload, now=13_599)
    assert not _observe(capture, b"0", now=13_600)
    assert _observe(capture, payload, now=13_600)
    assert _observe(capture, b"0", now=17_200)
    assert capture.raw_snapshot()["sampled_out_count"] == 2
    await capture.async_clear()


@pytest.mark.parametrize("limit", ["MAX_PROTOCOL_RAW_STORAGE_BYTES", "MAX_PROTOCOL_STORE_BYTES"])
async def test_compact_ring_size_matches_storage_at_exact_boundary(hass, monkeypatch, limit) -> None:
    prefix = 'hb/ä"'
    topic = f"{prefix}/device/HOST_A/status"
    capture = _capture(hass, prefix=prefix)
    for i in range(11):
        assert _observe(capture, str(i).encode(), topic=topic, now=10_000 + i * 3600)

    def size():
        data = capture._serialize()
        return compact_size(data if limit == "MAX_PROTOCOL_STORE_BYTES" else data["raw_capture"])

    boundary = size()
    monkeypatch.setattr(protocol_capture_module, limit, boundary)
    capture._enforce_limits()
    assert size() == boundary
    monkeypatch.setattr(protocol_capture_module, limit, boundary - 1)
    capture._enforce_limits()
    assert size() < boundary
    assert capture.raw_snapshot()["stored_count"] == 10
    # Removing nine more records changes both stored_count and overflow_count width.
    monkeypatch.setattr(protocol_capture_module, limit, size() - 9 * (compact_size(capture._events[0]) + 1) + 1)
    capture._enforce_limits()
    assert size() == getattr(protocol_capture_module, limit)
    assert capture.raw_snapshot()["stored_count"] == 1
    assert capture.raw_snapshot()["overflow_count"] == 10
    await capture.async_clear()


async def test_admission_checks_structure_once_and_avoids_ring_copies(hass, monkeypatch) -> None:
    capture = _capture(hass)
    checks = []
    enforce = capture.state.enforce_storage_budget

    def counted(budget):
        checks.append(budget)
        enforce(budget)

    with monkeypatch.context() as scoped:
        scoped.setattr(capture.state, "enforce_storage_budget", counted)
        scoped.setattr(capture, "_raw_storage", lambda: pytest.fail("Copied the ring for a size check"))
        assert _observe(capture, b"example")
        assert capture.observe_invalid(topic=TOPIC, payload=b"bad", now=10_001)
    assert checks == [MAX_PROTOCOL_STRUCTURE_STORAGE_BYTES]
    await capture.async_clear()


async def test_pending_samples_survive_stop_reload_and_clear(hass) -> None:
    from custom_components.jackery.sensor import JackeryDataCoordinator

    capture = _capture(hass)
    coordinator = JackeryDataCoordinator(hass, "hb", None, None, "HOST_A", protocol_discovery_capture=capture)
    coordinator.config_entry_id = "protocol-entry"
    assert _observe(capture, b"example", now=10_000.0)
    assert not _observe(capture, b"example", now=10_001.0)
    expected = capture._serialize()
    await coordinator.async_stop()
    restored = _capture(hass)
    await restored.async_load()
    assert restored._serialize() == expected
    assert not _observe(restored, b"example", now=14_000.0)
    await restored.async_clear()
    await restored.async_flush()
    fresh = _capture(hass)
    await fresh.async_load()
    assert fresh.raw_snapshot()["total_observed"] == 0
    assert fresh.snapshot().structures == ()
    assert _observe(fresh, b"example", now=14_001.0)
    await fresh.async_clear()


async def test_sampling_budget_evicts_oldest_and_preserves_order_on_restore(hass, monkeypatch) -> None:
    capture = _capture(hass)
    for i in range(3):
        assert _observe(capture, bytes([i]), message_type=800 + i, body={}, now=10_000.0)
    buckets = capture._serialize()["raw_capture"]["sampling_buckets"]
    exact = compact_size({"sampling_buckets": buckets[1:]})
    monkeypatch.setattr(protocol_capture_module, "MAX_PROTOCOL_SAMPLING_STORAGE_BYTES", exact)
    capture._enforce_limits()
    assert capture._serialize()["raw_capture"]["sampling_buckets"] == buckets[1:]
    assert capture.raw_snapshot()["sampling_overflow_count"] == 1
    await capture.async_flush()
    restored = _capture(hass)
    await restored.async_load()
    assert restored._serialize() == capture._serialize()
    assert _observe(restored, bytes([0]), message_type=800, body={}, now=10_001.0)
    assert restored.raw_snapshot()["sampling_overflow_count"] == 2
    await restored.async_clear()


async def test_count_eviction_precedes_ring_serialization(hass, monkeypatch) -> None:
    capture = _capture(hass)
    monkeypatch.setattr(protocol_capture_module, "MAX_PROTOCOL_EVENTS", 2)
    sizes = []

    def measure(data):
        if isinstance(data, list):
            sizes.append(len(data))
        return compact_size(data)

    monkeypatch.setattr(protocol_capture_module, "compact_size", measure)
    for i in range(3):
        assert capture.observe_invalid(topic=TOPIC, payload=bytes([i]), now=10_000 + i)
    assert sizes == [1, 2, 2]
    raw = capture.raw_snapshot()
    assert raw["overflow_count"] == raw["dropped_count"] == 1
    assert [base64.b64decode(event["payload_base64"]) for event in raw["events"]] == [bytes([1]), bytes([2])]
    await capture.async_clear()
