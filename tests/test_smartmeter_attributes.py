"""Verify SmartMeter attributes and compatibility with retired options."""

import asyncio
from itertools import count
from unittest.mock import Mock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EVENT_STATE_CHANGED, EVENT_STATE_REPORTED, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.jackery import DOMAIN
from custom_components.jackery.sensor import OFFLINE_TIMEOUT, SUBDEVICE_SENSORS, JackeryDataCoordinator

from .test_multi_instance_identity import coordinator_for, registry_snapshot, report

pytestmark = pytest.mark.usefixtures("enable_custom_integrations")

POWER = {
    "import_l1": "aPhasePw",
    "import_l2": "bPhasePw",
    "import_l3": "cPhasePw",
    "import_total": "tPhasePw",
    "export_l1": "anPhasePw",
    "export_l2": "bnPhasePw",
    "export_l3": "cnPhasePw",
    "export_total": "tnPhasePw",
}
ATTRS = {f"{key}_w" for key in POWER} | {"sche_phase", "fun_form"}
RETIRED_OPTIONS = {
    "reduce_smartmeter_attributes": True,
    "reduce_mqtt_state_writes": True,
}


@pytest.fixture
async def add_host(hass):
    entries = []

    async def idle(_coordinator):
        await asyncio.Future()

    async def add(host, options):
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={"device_sn": host, "token": "synthetic-token", "topic_prefix": "hb"},
            options=options,
        )
        entry.add_to_hass(hass)
        entries.append(entry)
        assert await hass.config_entries.async_setup(entry.entry_id)
        return entry

    with (
        patch("homeassistant.components.mqtt.async_wait_for_mqtt_client", return_value=True),
        patch("homeassistant.components.mqtt.async_subscribe", return_value=Mock()),
        patch.object(JackeryDataCoordinator, "_periodic_data_request", idle),
    ):
        yield add
        for entry in entries:
            if entry.state is ConfigEntryState.LOADED:
                assert await hass.config_entries.async_unload(entry.entry_id)


async def discover(hass, coordinator, subtype, *, missing=()):
    meter = {cfg["key"]: 10 for cfg in SUBDEVICE_SENSORS["ct_3phase"].values()}
    meter.update(
        deviceSn="METER", devType=3, subType=subtype, commMode=1, commState=1, wip="192.0.2.3", schePhase=4, funForm=5
    )
    body = {"cmd": 110, "cts": [{key: value for key, value in meter.items() if key not in missing}]}
    report(coordinator, body)
    await hass.async_block_till_done()
    report(coordinator, body)
    await hass.async_block_till_done()
    return {
        entity._sensor_key: entity.entity_id
        for entity in coordinator._sensors.values()
        if getattr(entity, "_plug_sn", None) == "METER"
    }


def meter_state(hass, ids):
    return {
        key: (state.state, dict(state.attributes))
        for key, eid in ids.items()
        if (state := hass.states.get(eid)) is not None
    }


@pytest.mark.parametrize("subtype", [2, 5])
async def test_smartmeter_event_stream(hass, add_host, subtype):
    entry = await add_host("HOST", RETIRED_OPTIONS)
    coordinator = coordinator_for(hass, entry)
    ids = await discover(hass, coordinator, subtype)
    assert len(ids) == 19
    keys = {entity_id: key for key, entity_id in ids.items()}
    changed, reported = {}, set()

    @callback
    def meter_event(data):
        return data["entity_id"] in keys

    @callback
    def on_changed(event):
        key = keys[event.data["entity_id"]]
        old, new = event.data["old_state"], event.data["new_state"]
        changed[key] = (
            old.state,
            new.state,
            set(k for k in new.attributes if old.attributes.get(k) != new.attributes[k]),
        )

    @callback
    def on_reported(event):
        reported.add(keys[event.data["entity_id"]])

    hass.bus.async_listen(EVENT_STATE_CHANGED, on_changed, event_filter=meter_event)
    hass.bus.async_listen(EVENT_STATE_REPORTED, on_reported, event_filter=meter_event)

    async def update(body, kind=102):
        before = meter_state(hass, ids)
        changed.clear()
        reported.clear()
        report(coordinator, {"deviceSn": "METER", **body}, kind)
        await hass.async_block_till_done()
        return before, meter_state(hass, ids)

    assert all(attrs.keys() & ATTRS == ATTRS for _, attrs in meter_state(hass, ids).values())
    _, after = await update({"aPhasePw": 0})
    assert float(after["import_l1"][0]) == 0
    assert type(after["import_l1"][1]["import_l1_w"]) is int
    assert after["import_l1"][1]["import_l1_w"] == 0
    assert set(changed) == set(keys.values())
    assert not reported
    assert all(diff == {"import_l1_w"} for _, _, diff in changed.values())
    assert all((old == new) == (key != "import_l1") for key, (old, new, _) in changed.items())

    multichannel = {field: str(i + 20) for i, field in enumerate(POWER.values())}
    _, after = await update(multichannel)
    assert {key for key, (old, new, _) in changed.items() if old != new} == POWER.keys()
    assert set(changed) == set(keys.values())
    expected_power = {f"{key}_w": multichannel[field] for key, field in POWER.items()}
    for _, attrs in after.values():
        assert {key: attrs[key] for key in expected_power} == expected_power
    for key, field in POWER.items():
        assert float(after[key][0]) == float(multichannel[field])

    before, after = await update({"devType": 3, "aPhaseEgy": 42}, 23)
    assert set(changed) == {"import_energy_l1"}
    assert float(after["import_energy_l1"][0]) == pytest.approx(0.42)
    assert before["import_energy_l1"][1] == after["import_energy_l1"][1]
    before, after = await update({"schePhase": 0, "funForm": 7})
    assert set(changed) == set(keys.values())
    assert all(old == new and diff == {"sche_phase", "fun_form"} for old, new, diff in changed.values())
    assert after["comm_mode"][1]["sche_phase"] == 0
    assert after["comm_mode"][1]["fun_form"] == 7

    for payload in ({"aPhasePw": None}, {"schePhase": 0, "funForm": 7}, {}):
        before, after = await update(payload)
        assert before == after
        assert not changed
        assert reported == set(keys.values())

    # Type 101 can store explicit null. The unavailable/no-value path must
    # keep its existing write behavior and must not copy a replacement value.
    report(coordinator, {"cts": [{"deviceSn": "METER", "devType": 3, "aPhasePw": None}]})
    await hass.async_block_till_done()
    assert coordinator._data_cache["cts"][0]["aPhasePw"] is None
    assert coordinator._data_cache["cts"][0]["schePhase"] == 0
    assert coordinator._data_cache["cts"][0]["funForm"] == 7
    assert meter_state(hass, ids)["import_l1"] == after["import_l1"]

    with patch("custom_components.jackery.sensor.time") as clock:
        clock.time.return_value = coordinator._subdevice_last_seen["METER"] + OFFLINE_TIMEOUT + 1
        coordinator._update_subdevice_availability()
    await hass.async_block_till_done()
    assert all(state == STATE_UNAVAILABLE for state, _ in meter_state(hass, ids).values())

    _, after = await update({"aPhasePw": 9})
    assert all(state not in {STATE_UNAVAILABLE, STATE_UNKNOWN} for state, _ in after.values())
    assert after["import_l1"][1]["import_l1_w"] == 9


@pytest.mark.parametrize(
    "legacy_options",
    [{key: value} for key, value in RETIRED_OPTIONS.items()] + [RETIRED_OPTIONS],
    ids=["attributes", "writes", "both"],
)
async def test_retired_options_setup_save_and_reload(hass, add_host, monkeypatch, legacy_options):
    entry = await add_host("HOST", {"smartmeter_poll_interval": 15, **legacy_options})
    original = coordinator_for(hass, entry)
    ids = await discover(hass, original, 5)
    registry = registry_snapshot(hass, entry)
    clock = count(1800000000)
    monkeypatch.setattr("homeassistant.helpers.entity.timer", lambda: next(clock))
    reported = []

    @callback
    def meter_event(data):
        return data["entity_id"] in ids.values()

    @callback
    def on_reported(event):
        reported.append(event.data["entity_id"])

    hass.bus.async_listen(EVENT_STATE_REPORTED, on_reported, event_filter=meter_event)

    async def verify_meter(coordinator):
        expected = {f"{key}_w": 10 for key in POWER} | {"sche_phase": 4, "fun_form": 5}
        reports_before = {}
        for entity_id in ids.values():
            state = hass.states.get(entity_id)
            attrs = {key: state.attributes[key] for key in ATTRS}
            assert attrs == expected
            assert all(type(value) is int for value in attrs.values())
            reports_before[entity_id] = (state.last_changed, state.last_updated, state.last_reported)

        reported.clear()
        report(coordinator, {"pvPw": 0}, 106)
        await hass.async_block_till_done()
        assert reported == list(ids.values())
        for entity_id, (changed, updated, previous_report) in reports_before.items():
            state = hass.states.get(entity_id)
            assert (state.last_changed, state.last_updated) == (changed, updated)
            assert state.last_reported > previous_report

    await verify_meter(original)

    async def save_options(*, interval):
        flow = await hass.config_entries.options.async_init(entry.entry_id)
        assert flow["type"] is FlowResultType.FORM
        user_input = flow["data_schema"]({})
        assert RETIRED_OPTIONS.keys().isdisjoint(user_input)
        assert user_input["smartmeter_poll_interval"] == entry.options["smartmeter_poll_interval"]
        user_input["smartmeter_poll_interval"] = interval
        result = await hass.config_entries.options.async_configure(flow["flow_id"], user_input)
        assert result["type"] is FlowResultType.CREATE_ENTRY
        await hass.async_block_till_done()

    # An unchanged form preserves the stored options. An explicit reload must
    # still ignore the retired keys when rebuilding the platforms.
    await save_options(interval=15)
    assert all(entry.options[key] is True for key in legacy_options)
    assert await hass.config_entries.async_reload(entry.entry_id)
    current = coordinator_for(hass, entry)
    assert current is not original
    assert await discover(hass, current, 5) == ids
    await verify_meter(current)

    # Changing a supported option saves the current schema and triggers HA's
    # regular options reload.
    await save_options(interval=23)
    reloaded = coordinator_for(hass, entry)
    assert reloaded is not current
    assert entry.options["smartmeter_poll_interval"] == 23
    assert RETIRED_OPTIONS.keys().isdisjoint(entry.options)
    assert await discover(hass, reloaded, 5) == ids
    assert registry_snapshot(hass, entry) == registry
    await verify_meter(reloaded)
