"""Verify the opt-in write contract with HA platforms and the state machine."""

import asyncio
from itertools import count
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.const import EVENT_STATE_CHANGED, EVENT_STATE_REPORTED, STATE_UNAVAILABLE
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er

from custom_components.jackery import OPTION_REDUCE_MQTT_STATE_WRITES, OPTION_REDUCE_SMARTMETER_ATTRIBUTES
from custom_components.jackery.sensor import OFFLINE_TIMEOUT, JackeryDataCoordinator

from .test_multi_instance_identity import coordinator_for, report
from .test_smartmeter_attributes import add_host as add_host
from .test_smartmeter_attributes import discover

pytestmark = pytest.mark.usefixtures("enable_custom_integrations")
PERIODIC_REQUEST = JackeryDataCoordinator._periodic_data_request


@pytest.fixture
def state_events(hass):
    events = []

    @callback
    def record(event):
        events.append((event.event_type, event.data["entity_id"]))

    @callback
    def all_reports(_data):
        return True

    hass.bus.async_listen(EVENT_STATE_CHANGED, record)
    hass.bus.async_listen(EVENT_STATE_REPORTED, record, event_filter=all_reports)
    return events


def timestamps(state):
    return state.last_changed, state.last_updated, state.last_reported


@pytest.mark.parametrize("reduced_attrs", [False, True])
@pytest.mark.parametrize("reduced_writes", [False, True])
async def test_mqtt_reports(hass, add_host, state_events, monkeypatch, reduced_attrs, reduced_writes):
    entry = await add_host("HOST", {
        OPTION_REDUCE_SMARTMETER_ATTRIBUTES: reduced_attrs,
        OPTION_REDUCE_MQTT_STATE_WRITES: reduced_writes,
    })
    c = coordinator_for(hass, entry)
    ids = await discover(hass, c, 5, missing=("aPhasePw",))
    l1 = ids["import_l1"]
    grid = c._sensors["grid_net_power"].entity_id
    mode = c._sensors["main_work_mode"].entity_id

    # Pin a strictly increasing HA write timestamp independently of MQTT freshness.
    clock = count(1800000000)
    current_time = next(clock)
    monkeypatch.setattr("homeassistant.helpers.entity.timer", lambda: current_time)

    async def send(body, kind):
        nonlocal current_time
        current_time = next(clock)
        state_events.clear()
        report(c, body, kind)
        await hass.async_block_till_done()

    await send({"workModel": 91, "pvPw": 0}, 107)
    await send({"deviceSn": "METER", "aPhasePw": 0}, 102)
    assert float(hass.states.get(l1).state) == 0
    assert (EVENT_STATE_CHANGED, l1) in state_events
    before = timestamps(hass.states.get(l1))
    await send({"deviceSn": "METER", "aPhasePw": 0, "bPhasePw": None}, 102)
    assert (EVENT_STATE_REPORTED, l1) in state_events
    own = timestamps(hass.states.get(l1))
    assert own[:2] == before[:2]
    assert own[2] > before[2]
    await send({"pvPw": 0}, 106)
    assert ((EVENT_STATE_REPORTED, l1) in state_events) is not reduced_writes
    assert sum(kind == EVENT_STATE_REPORTED and eid in ids.values() for kind, eid in state_events) == (0 if reduced_writes else 19)
    assert timestamps(hass.states.get(l1))[:2] == own[:2]
    assert (hass.states.get(l1).last_reported == own[2]) is reduced_writes

    # Type 102 patches the same row. The next unrelated dispatch still sees an
    # attribute-only change, even though the converted measurement stays zero.
    c._data_cache["cts"][0]["aPhasePw"] = "0"
    await send({"pvPw": 0}, 107)
    changed = hass.states.get(l1)
    assert (EVENT_STATE_CHANGED, l1) in state_events
    assert changed.attributes["import_l1_w"] == "0"
    assert changed.last_changed == own[0]
    assert changed.last_updated == changed.last_reported > own[1]

    # Work modes 91 and 92 both map to the same enum state.
    c._data_cache["workMode"] = 92
    await send({"deviceSn": "METER", "tPhasePw": 80}, 102)
    assert (EVENT_STATE_CHANGED, mode) in state_events
    assert hass.states.get(mode).attributes["raw_value"] == 92
    assert (EVENT_STATE_CHANGED, grid) in state_events
    assert float(hass.states.get(grid).state) == 70

    # Host traffic preserves availability of the host but cannot revive a meter.
    expiry = c._subdevice_last_seen["METER"] + OFFLINE_TIMEOUT + 1
    monkeypatch.setattr("custom_components.jackery.sensor.time", SimpleNamespace(time=lambda: expiry))
    await send({"pvPw": 0}, 2)
    assert (EVENT_STATE_CHANGED, l1) in state_events
    assert hass.states.get(l1).state == STATE_UNAVAILABLE
    assert (EVENT_STATE_CHANGED, grid) in state_events
    await send({"deviceSn": "METER", "aPhasePw": "0"}, 102)
    assert (EVENT_STATE_CHANGED, l1) in state_events
    assert float(hass.states.get(l1).state) == 0
    assert float(hass.states.get(grid).state) == 70

    entity = next(entity for entity in c._sensors.values() if entity.entity_id == l1)
    monkeypatch.setattr(entity, "_attr_force_update", True, raising=False)
    await send({"pvPw": 0}, 2)
    assert (EVENT_STATE_CHANGED, l1) in state_events
    monkeypatch.setattr(entity, "_attr_force_update", False)
    assert not entity.force_update

    # HA registry updates publish themselves and can change the formatting of
    # subsequent MQTT reports even when the native measurement is unchanged.
    registry = er.async_get(hass)
    registry.async_update_entity(l1, name="Meter L1", icon="mdi:flash")
    registry.async_update_entity_options(l1, "sensor", {"unit_of_measurement": "kW"})
    await hass.async_block_till_done()
    await send({"deviceSn": "METER", "aPhasePw": 1000}, 102)
    assert float(hass.states.get(l1).state) == 1
    assert hass.states.get(l1).attributes["unit_of_measurement"] == "kW"
    assert hass.states.get(l1).attributes["friendly_name"] == "Meter L1"
    assert hass.states.get(l1).attributes["icon"] == "mdi:flash"


async def test_mqtt_write_option_reload_and_entry_isolation(hass, add_host, state_events):
    first = await add_host("FIRST", {OPTION_REDUCE_SMARTMETER_ATTRIBUTES: True})
    second = await add_host("SECOND", {})
    original = coordinator_for(hass, first)
    independent = coordinator_for(hass, second)
    other_ids = await discover(hass, independent, 5)
    ids = await discover(hass, original, 5)

    for enabled in (True, False):
        flow = await hass.config_entries.options.async_init(first.entry_id)
        user_input = flow["data_schema"]({})
        assert user_input[OPTION_REDUCE_MQTT_STATE_WRITES] is not enabled
        user_input[OPTION_REDUCE_MQTT_STATE_WRITES] = enabled
        result = await hass.config_entries.options.async_configure(flow["flow_id"], user_input=user_input)
        assert result["type"] is FlowResultType.CREATE_ENTRY
        await hass.async_block_till_done()
        current = coordinator_for(hass, first)
        assert current is not original
        assert coordinator_for(hass, second) is independent
        assert current.reduce_mqtt_state_writes is enabled
        assert current.reduce_smartmeter_attributes
        assert not independent.reduce_mqtt_state_writes
        assert await discover(hass, current, 5) == ids
        state_events.clear()
        for coordinator in (current, independent):
            report(coordinator, {"pvPw": 0}, 107)
        await hass.async_block_till_done()
        assert ((EVENT_STATE_REPORTED, ids["ip_address"]) in state_events) is not enabled
        assert (EVENT_STATE_REPORTED, other_ids["ip_address"]) in state_events
        original = current


async def test_periodic_source_expiry_and_independent_http(hass, add_host, monkeypatch):
    entry = await add_host("HOST", {OPTION_REDUCE_MQTT_STATE_WRITES: True})
    c = coordinator_for(hass, entry)
    ids = await discover(hass, c, 5)
    await c._create_http_sensors("METER")
    await hass.async_block_till_done()
    c._distribute_http_data("METER", {"freq": 50})
    http = next(e.entity_id for k, e in c._sensors.items() if k.startswith("http_") and e.native_value == 50)
    grid = c._sensors["grid_net_power"].entity_id
    report(c, {"deviceSn": "METER", "tPhasePw": 130}, 102)
    report(c, {"pvPw": 200, "gridInPw": 35, "gridOutPw": 0}, 106)
    assert float(hass.states.get(grid).state) == 120
    before_http = timestamps(hass.states.get(http))
    expiry = c._subdevice_last_seen["METER"] + OFFLINE_TIMEOUT + 1
    c._runtime_state.record_host_activity(expiry)
    monkeypatch.setattr("custom_components.jackery.sensor.time", SimpleNamespace(time=lambda: expiry))
    monkeypatch.setattr(c, "_send_poll_requests", AsyncMock())
    with patch("custom_components.jackery.sensor.asyncio", SimpleNamespace(
        sleep=AsyncMock(side_effect=[None, asyncio.CancelledError()]), CancelledError=asyncio.CancelledError
    )):
        # Run one iteration of the actual periodic path.
        await PERIODIC_REQUEST(c)
    assert hass.states.get(ids["import_total"]).state == STATE_UNAVAILABLE
    assert hass.states.get(grid).state != "120"
    assert timestamps(hass.states.get(http)) == before_http
    c._distribute_http_data("METER", {"freq": 50})
    assert timestamps(hass.states.get(http))[2] > before_http[2]


async def test_optimistic_controls_and_device_reports(hass, add_host, state_events):
    entry = await add_host("HOST", {OPTION_REDUCE_MQTT_STATE_WRITES: True})
    c = coordinator_for(hass, entry)
    await discover(hass, c, 5)
    operations = (
        ("switch", "turn_on", "offGridDown", {}, 0, 1, "off", "on"),
        ("select", "select_option", "workModel", {"option": "custom"}, 2, 4, "self_consumption", "custom"),
        ("number", "set_value", "maxOutPw", {"value": 500}, 700, 500, "700.0", "500.0"),
    )
    for domain, service, key, data, old, target, old_state, new_state in operations:
        entity = next(e for e in c._sensors.values() if getattr(e, "_key", None) == key or (
            key == "workModel" and type(e).__name__ == "JackeryWorkModeSelect"
        ))
        eid = entity.entity_id
        report(c, {key: old}, 107)
        assert hass.states.get(eid).state == old_state
        with patch.object(c, "async_control_main_device", new_callable=AsyncMock) as publish:
            await hass.services.async_call(domain, service, {"entity_id": eid, **data}, blocking=True)
            publish.assert_awaited_once()
        assert hass.states.get(eid).state == new_state
        state_events.clear()
        report(c, {"deviceSn": "METER", "aPhasePw": 0}, 102)
        report(c, {key: target}, 107)
        await hass.async_block_till_done()
        assert state_events.count((EVENT_STATE_REPORTED, eid)) == (0 if domain == "number" else 2)
        assert (EVENT_STATE_CHANGED, eid) not in state_events
        report(c, {key: old}, 107)
        assert hass.states.get(eid).state == old_state


async def test_nested_dispatch_preserves_remaining_callbacks(hass, add_host):
    entry = await add_host("HOST", {OPTION_REDUCE_MQTT_STATE_WRITES: True})
    c = coordinator_for(hass, entry)
    ids = await discover(hass, c, 2)
    meter = next(e for e in c._sensors.values() if e.entity_id == ids["import_l1"])
    key = next(key for key, e in c._sensors.items() if e is meter)
    c.unregister_sensor(key)
    writes = []

    def reenter(data):
        c.unregister_sensor("test-hook")
        report(c, {"deviceSn": "METER", "aPhasePw": 23}, 102)

    c.register_sensor("test-hook", SimpleNamespace(_update_from_coordinator=reenter))
    c.register_sensor(key, meter)
    real_write = meter.async_write_ha_state

    def write():
        writes.append(meter.native_value)
        real_write()

    with patch.object(meter, "async_write_ha_state", write):
        report(c, {"pvPw": 10}, 107)
    assert writes == [23, 23]
    assert float(hass.states.get(meter.entity_id).state) == 23
    await hass.async_block_till_done()
