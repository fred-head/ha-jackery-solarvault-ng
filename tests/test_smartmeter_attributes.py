"""Verify opt-in attributes with HA's platforms, registry and event bus."""

import asyncio
from unittest.mock import Mock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EVENT_STATE_CHANGED, EVENT_STATE_REPORTED, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.jackery import DOMAIN, OPTION_REDUCE_SMARTMETER_ATTRIBUTES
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
@pytest.mark.parametrize("reduced", [None, False, True])
async def test_smartmeter_event_stream(hass, add_host, subtype, reduced):
    options = {} if reduced is None else {OPTION_REDUCE_SMARTMETER_ATTRIBUTES: reduced}
    entry = await add_host("HOST", options)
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

    assert all(
        attrs.keys() & ATTRS
        == (
            ATTRS
            if not reduced
            else {f"{key}_w"}
            if key in POWER
            else {"sche_phase", "fun_form"}
            if key == "comm_mode"
            else set()
        )
        for key, (_, attrs) in meter_state(hass, ids).items()
    )
    before, after = await update({"aPhasePw": 0})
    assert float(after["import_l1"][0]) == 0
    assert type(after["import_l1"][1]["import_l1_w"]) is int
    assert after["import_l1"][1]["import_l1_w"] == 0
    assert set(changed) == ({"import_l1"} if reduced else set(keys.values()))
    assert reported == (set(keys.values()) - {"import_l1"} if reduced else set())
    assert all(diff == {"import_l1_w"} for _, _, diff in changed.values())
    assert all((old == new) == (key != "import_l1") for key, (old, new, _) in changed.items())
    assert all(value == before[key] for key, value in after.items() if reduced and key != "import_l1")

    multichannel = {field: str(i + 20) for i, field in enumerate(POWER.values())}
    _, after = await update(multichannel)
    assert {key for key, (old, new, _) in changed.items() if old != new} == POWER.keys()
    assert set(changed) == (POWER.keys() if reduced else set(keys.values()))
    for key, field in POWER.items():
        state, attrs = after[key]
        assert attrs[f"{key}_w"] == multichannel[field]
        assert float(state) == float(multichannel[field])

    before, after = await update({"devType": 3, "aPhaseEgy": 42}, 23)
    assert set(changed) == {"import_energy_l1"}
    assert float(after["import_energy_l1"][0]) == pytest.approx(0.42)
    assert before["import_energy_l1"][1] == after["import_energy_l1"][1]
    before, after = await update({"schePhase": 0, "funForm": 7})
    assert set(changed) == ({"comm_mode"} if reduced else set(keys.values()))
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


async def test_smartmeter_option_reload_both_directions_and_disabled_target(hass, add_host):
    legacy = await add_host("LEGACY", {})
    reduced = await add_host("REDUCED", {OPTION_REDUCE_SMARTMETER_ATTRIBUTES: True})
    old_legacy = coordinator_for(hass, legacy)
    other = coordinator_for(hass, reduced)
    ids = await discover(hass, old_legacy, 5)

    async def http_snapshot(coordinator):
        await coordinator._create_http_sensors("METER")
        await hass.async_block_till_done()
        coordinator._distribute_http_data("METER", {"freq": 50, "volt1": 231})
        return {
            entity.entity_id: (state.state, dict(state.attributes))
            for key, entity in coordinator._sensors.items()
            if key.startswith("http_") and (state := hass.states.get(entity.entity_id))
        }

    http_before = await http_snapshot(old_legacy)
    assert len(http_before) == 16
    other_ids = await discover(hass, other, 5, missing=("tPhasePw", "commMode"))
    legacy_registry = registry_snapshot(hass, legacy)
    assert OPTION_REDUCE_SMARTMETER_ATTRIBUTES not in legacy.options
    assert float(meter_state(hass, ids)["import_total"][0]) == 10
    other_before = meter_state(hass, other_ids)
    assert other_before["import_total"][0] in {STATE_UNAVAILABLE, STATE_UNKNOWN}
    assert other_before["import_total"][1].get("import_total_w") is None
    assert other_before["comm_mode"][0] in {STATE_UNAVAILABLE, STATE_UNKNOWN}
    assert other._data_cache["cts"][0]["funForm"] == 5
    assert other._data_cache["calc_grid_net_power"] == 20
    assert not (other_before["ip_address"][1].keys() & ATTRS)

    legacy_ip = ids["ip_address"]
    for enabled in (True, False):
        flow = await hass.config_entries.options.async_init(legacy.entry_id)
        user_input = flow["data_schema"]({})
        assert user_input[OPTION_REDUCE_SMARTMETER_ATTRIBUTES] is not enabled
        user_input[OPTION_REDUCE_SMARTMETER_ATTRIBUTES] = enabled
        result = await hass.config_entries.options.async_configure(flow["flow_id"], user_input=user_input)
        assert result["type"] is FlowResultType.CREATE_ENTRY
        await hass.async_block_till_done()
        current = coordinator_for(hass, legacy)
        assert current is not old_legacy
        assert legacy.options[OPTION_REDUCE_SMARTMETER_ATTRIBUTES] is enabled
        placeholder = hass.states.get(legacy_ip)
        assert placeholder.state == STATE_UNAVAILABLE
        assert not (placeholder.attributes.keys() & ATTRS)
        assert await discover(hass, current, 5) == ids
        assert await http_snapshot(current) == http_before
        assert registry_snapshot(hass, legacy) == legacy_registry
        assert hass.states.get(legacy_ip).attributes.keys() & ATTRS == (set() if enabled else ATTRS)
        assert coordinator_for(hass, reduced) is other
        assert meter_state(hass, other_ids) == other_before
        old_legacy = current

    registry = er.async_get(hass)
    for disabled_key in ("import_l1", "comm_mode"):
        registry.async_update_entity(other_ids[disabled_key], disabled_by=er.RegistryEntryDisabler.USER)
    await hass.async_block_till_done()
    assert await hass.config_entries.async_reload(reduced.entry_id)
    other = coordinator_for(hass, reduced)
    disabled_ids = await discover(hass, other, 5)
    for disabled_key in ("import_l1", "comm_mode"):
        assert disabled_key not in disabled_ids
        assert hass.states.get(other_ids[disabled_key]) is None
    before = meter_state(hass, disabled_ids)
    report(other, {"deviceSn": "METER", "aPhasePw": 777, "schePhase": 0, "funForm": 7}, 102)
    await hass.async_block_till_done()
    assert meter_state(hass, disabled_ids) == before
    assert other._data_cache["cts"][0]["aPhasePw"] == 777
    assert other._data_cache["cts"][0]["schePhase"] == 0
    assert other._data_cache["cts"][0]["funForm"] == 7
