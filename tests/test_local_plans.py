"""Local plans through the HA entry, entity, action and MQTT boundaries."""

import asyncio
import json
import time
from datetime import datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.jackery import DOMAIN, plans
from custom_components.jackery.protocol.plans import MAX_SCHEDULES, MAX_STORM_WINDOWS
from custom_components.jackery.sensor import JackeryDataCoordinator

from .test_mqtt_lifecycle import Subscriptions, idle

pytestmark = pytest.mark.usefixtures("enable_custom_integrations")


def task(plan_id="morning", start="23:00", end="00:30", **updates):
    return {
        "tid": plan_id,
        "loops": "1000000",
        "start": start,
        "end": end,
        "mode": 1,
        "pw": 400,
        "sysSwitch": 1,
        **updates,
    }


class PlanDevice(Subscriptions):
    """Firmware double: write echoes are partial, queries return full lists."""

    def __init__(self):
        super().__init__()
        self.tasks = {}
        self.windows = {}
        self.wps = {}
        self.confirm_writes = True
        self.answer_queries = True
        self.fail_storm_publish = False

    def schedules(self, host, *items):
        self.tasks[host] = {plan["tid"]: plan for plan in items}
        self.send(
            host,
            "event",
            message_type=104,
            body={
                "cmd": 112,
                "actionType": 4,
                "taskType": 2,
                "tasks": list(items),
            },
        )

    def storm(self, host, *items):
        self.windows[host] = {plan["alertId"]: plan for plan in items}
        self.send(host, "event", message_type=43, body={"cmd": 23, "storm": list(items)})

    def host_status(self, host, *, wps=0, mode=4):
        self.wps[host] = wps
        self.send(host, message_type=106, body={"wps": wps, "workMode": mode})

    def writes(self):
        return [
            (row.topic.split("/")[-2], msg["type"], msg["body"])
            for row in self.published
            if (msg := json.loads(row.payload))["type"] in (1, 40, 41)
            or (msg["type"] == 104 and msg["body"]["actionType"] != 4)
        ]

    async def publish(self, hass, topic, payload, qos, retain):
        await super().publish(hass, topic, payload, qos, retain)
        host = topic.split("/")[-2]
        msg = json.loads(payload)
        kind, body = msg["type"], msg["body"]
        if kind == 104:
            action = body["actionType"]
            if action == 4:
                if self.answer_queries:
                    self.schedules(host, *self.tasks[host].values())
            else:
                self.send(host, "event", message_type=104, body={"cmd": 112, **body})
                if self.confirm_writes:
                    item = body["tasks"][0]
                    if action == 1:
                        self.tasks[host][item["tid"]] = item
                    else:
                        del self.tasks[host][item["tid"]]
        elif kind == 1 and "wps" in body and self.confirm_writes:
            self.wps[host] = body["wps"]
            self.send(host, message_type=2, body={"cmd": 107, "wps": body["wps"]})
        elif kind == 105 and self.answer_queries:
            self.send(host, message_type=106, body={"wps": self.wps[host]})
        elif kind == 40:
            if self.fail_storm_publish:
                raise HomeAssistantError("test publish failed")
            if self.confirm_writes:
                self.windows[host][body["alertId"]] = {**body, "status": int(body["startTs"] <= time.time())}
        elif kind == 41 and self.confirm_writes:
            del self.windows[host][body["alertId"]]
        elif kind == 42 and self.answer_queries:
            self.storm(host, *self.windows[host].values())


@pytest.fixture
async def device(hass, monkeypatch):
    broker = PlanDevice()
    hass.config.components.add("mqtt")
    monkeypatch.setattr("homeassistant.components.mqtt.async_wait_for_mqtt_client", AsyncMock(return_value=True))
    monkeypatch.setattr("homeassistant.components.mqtt.async_subscribe", broker.subscribe)
    monkeypatch.setattr("homeassistant.components.mqtt.async_publish", broker.publish)
    monkeypatch.setattr(JackeryDataCoordinator, "_periodic_data_request", lambda self: idle())
    monkeypatch.setattr(plans, "SCHEDULE_STORE_DELAY", 0)
    monkeypatch.setattr(plans, "STORM_STORE_DELAY", 0)
    monkeypatch.setattr(plans, "CONFIRM_TIMEOUT", 0.05)
    yield broker
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state.recoverable:
            await hass.config_entries.async_unload(entry.entry_id)


async def setup(hass, host="HOST_A", *, legacy_storm=False):
    entry = MockConfigEntry(domain=DOMAIN, unique_id=host, data={"device_sn": host, "token": "test-token"})
    entry.add_to_hass(hass)
    if legacy_storm:
        device = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={(DOMAIN, host)})
        er.async_get(hass).async_get_or_create(
            "sensor",
            DOMAIN,
            f"jackery_{host}_storm_warning_active",
            config_entry=entry,
            device_id=device.id,
            suggested_object_id="existing_storm_sensor",
        )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry, hass.data[DOMAIN][entry.entry_id]["coordinator"]


def entity_id(hass, platform, key, host="HOST_A"):
    return er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"jackery_{host}_{key}")


def state(hass, platform, key, host="HOST_A"):
    entity = entity_id(hass, platform, key, host)
    return hass.states.get(entity).state if entity else None


async def action(hass, service, **data):
    await hass.services.async_call(DOMAIN, service, data, blocking=True)
    await hass.async_block_till_done()


async def test_cell_extremes_charge_plan_and_mac_are_enabled_and_scaled(hass, device):
    await setup(hass)
    device.send("HOST_A", body={"maxCellTemp": 226, "minCellTemp": 0, "maxCellVolt": 33500, "minCellVolt": 33450})
    device.send("HOST_A", message_type=106, body={"emac": "AA:BB:CC:00:11:22", "chargePlanPw": 0})
    expected = {
        "max_cell_temperature": 22.6,
        "min_cell_temperature": 0,
        "max_cell_voltage": 3.35,
        "min_cell_voltage": 3.345,
        "charge_plan_power": 0,
    }
    for key, value in expected.items():
        assert float(state(hass, "sensor", key)) == pytest.approx(value)
    assert state(hass, "sensor", "ethernet_mac") == "AA:BB:CC:00:11:22"
    device.send("HOST_A", body={"maxCellTemp": "NaN", "minCellVolt": None})
    assert state(hass, "sensor", "max_cell_temperature") == "unknown"
    assert state(hass, "sensor", "min_cell_voltage") == "unknown"


async def test_schedules_full_list_gating_mode_and_external_changes(hass, device):
    _, coordinator = await setup(hass)
    device.send("HOST_A", "event", message_type=104, body={"actionType": 1, "taskType": 2, "tasks": [task()]})
    device.send(
        "HOST_A",
        "event",
        message_type=104,
        body={
            "actionType": 4,
            "taskType": 2,
            "tasks": [None],
            "batSoc": 99,
        },
    )
    device.send(
        "HOST_A",
        "event",
        message_type=104,
        body={
            "deviceSn": "CHILD",
            "actionType": 4,
            "taskType": 2,
            "tasks": [],
        },
    )
    await hass.async_block_till_done()
    assert not coordinator.plans.schedules.supported
    assert "batSoc" not in coordinator._data_cache
    with pytest.raises(ServiceValidationError) as err:
        await action(hass, "set_schedule", id="morning", power=300)
    assert err.value.translation_key == "schedule_not_supported"

    device.host_status("HOST_A", mode=2)
    device.schedules("HOST_A", task(), task("extra", "09:00", "10:00"))
    await hass.async_block_till_done()
    assert state(hass, "binary_sensor", "schedules_active") == "off"
    assert state(hass, "number", "schedule_morning_power") == "unavailable"
    assert state(hass, "switch", "schedule_morning_enabled") == "unavailable"
    await action(hass, "set_schedule", id="morning", power=500)
    assert device.writes()[-1] == (
        "HOST_A",
        104,
        {
            "actionType": 1,
            "taskType": 2,
            "tasks": [task(mode=2, pw=500)],
        },
    )

    device.send("HOST_A", message_type=107, body={"workModel": 4})
    assert state(hass, "binary_sensor", "schedules_active") == "on"
    assert float(state(hass, "number", "schedule_morning_power")) == 500
    assert state(hass, "switch", "schedule_morning_enabled") == "on"
    device.schedules("HOST_A", task("extra", "09:00", "10:00"))
    await hass.async_block_till_done()
    assert entity_id(hass, "number", "schedule_morning_power") is None
    device.schedules("HOST_A", task(), task("extra", "09:00", "10:00"))
    await hass.async_block_till_done()
    assert float(state(hass, "number", "schedule_morning_power")) == -400


async def test_schedule_number_and_switch_only_write_changes_and_serialize(hass, device):
    await setup(hass)
    device.host_status("HOST_A")
    device.schedules("HOST_A", task())
    await hass.async_block_till_done()
    number = entity_id(hass, "number", "schedule_morning_power")
    switch = entity_id(hass, "switch", "schedule_morning_enabled")
    await hass.services.async_call("number", "set_value", {"entity_id": number, "value": -400}, blocking=True)
    await hass.services.async_call("switch", "turn_on", {"entity_id": switch}, blocking=True)
    assert device.writes() == []
    await asyncio.gather(
        hass.services.async_call("number", "set_value", {"entity_id": number, "value": -800}, blocking=True),
        hass.services.async_call("switch", "turn_off", {"entity_id": switch}, blocking=True),
    )
    assert device.tasks["HOST_A"]["morning"] == task(pw=800, sysSwitch=0)
    assert len(device.writes()) == 2
    await action(hass, "delete_schedule", id="morning")
    assert device.writes()[-1][2]["actionType"] == 2


async def test_schedule_deleted_during_platform_add_leaves_no_entity(hass, device):
    await setup(hass)
    device.host_status("HOST_A")
    device.schedules("HOST_A", task())
    device.schedules("HOST_A")
    await hass.async_block_till_done()
    assert entity_id(hass, "number", "schedule_morning_power") is None
    assert entity_id(hass, "switch", "schedule_morning_enabled") is None


async def test_schedule_retry_reads_device_after_missing_confirmation(hass, device):
    await setup(hass)
    device.host_status("HOST_A")
    device.schedules("HOST_A", task())
    await hass.async_block_till_done()
    device.answer_queries = False
    with pytest.raises(HomeAssistantError) as err:
        await action(hass, "set_schedule", id="morning", power=-900)
    assert err.value.translation_key == "plan_not_confirmed"
    assert state(hass, "number", "schedule_morning_power") == "unavailable"
    assert len(device.writes()) == 1
    device.answer_queries = True
    await action(hass, "set_schedule", id="morning", power=-900)
    assert len(device.writes()) == 1
    assert float(state(hass, "number", "schedule_morning_power")) == -900


@pytest.mark.parametrize(
    ("changes", "key"),
    [
        ({"power": 0}, "schedule_invalid_power"),
        ({"power": 2501}, "schedule_invalid_power"),
        ({"days": []}, "schedule_no_day"),
        ({"start": "00:20", "end": "00:40", "days": ["wed"]}, "schedule_overlap"),
        ({"start": "10:00", "end": "10:00"}, "schedule_same_start_end"),
        ({"id": "x" * 13}, "schedule_invalid_id"),
    ],
)
async def test_invalid_schedule_never_writes(hass, device, changes, key):
    await setup(hass)
    device.schedules("HOST_A", task())
    with pytest.raises(ServiceValidationError) as err:
        await action(hass, "set_schedule", **{"start": "10:00", "end": "11:00", "power": 100, **changes})
    assert err.value.translation_key == key
    assert device.writes() == []


async def test_schedule_limit_and_calendar_series(hass, device):
    await setup(hass)
    device.schedules("HOST_A", *[task(str(hour), f"{hour:02}:00", f"{hour:02}:30") for hour in range(MAX_SCHEDULES)])
    with pytest.raises(ServiceValidationError) as err:
        await action(hass, "set_schedule", start="20:00", end="21:00", power=120)
    assert err.value.translation_key == "schedule_too_many"
    device.schedules("HOST_A", task())
    await hass.async_block_till_done()
    calendar = hass.data["calendar"].get_entity(entity_id(hass, "calendar", "schedule"))
    tz = dt_util.get_default_time_zone()
    tuesday = datetime(2026, 12, 22, tzinfo=tz)
    events = await calendar.async_get_events(hass, tuesday, tuesday + timedelta(days=1))
    assert [(event.summary, event.start.day, event.end.day, event.rrule) for event in events] == [
        ("-400 W", 21, 22, "FREQ=WEEKLY;BYDAY=MO"),
    ]
    event = {
        "summary": "250 W ⏸",
        "dtstart": tuesday.replace(hour=10),
        "dtend": tuesday.replace(hour=11),
        "rrule": "FREQ=DAILY",
    }
    await calendar.async_create_event(**event)
    assert device.writes()[-1][2]["tasks"][0]["sysSwitch"] == 0
    with pytest.raises(ServiceValidationError) as err:
        await calendar.async_update_event("morning", event, "20261221T230000")
    assert err.value.translation_key == "schedule_only_series"
    await calendar.async_update_event(
        "morning",
        {**event, "dtstart": tuesday.replace(hour=12), "dtend": tuesday.replace(hour=13)},
        "id",
        "THISANDFUTURE",
    )
    await calendar.async_delete_event("morning", "id", "THISANDFUTURE")
    assert "morning" not in device.tasks["HOST_A"]


async def test_storm_window_switch_readback_and_legacy_entity(hass, device):
    entry, _ = await setup(hass, legacy_storm=True)
    device.host_status("HOST_A", wps=0)
    assert state(hass, "sensor", "storm_warning_active") == "inactive"
    assert not entity_id(hass, "switch", "switch_wps")
    start = dt_util.now().replace(microsecond=0) - timedelta(minutes=1)
    end = start + timedelta(minutes=10)
    old_window = {"alertId": "tariff", "startTs": int(start.timestamp()), "endTs": int(end.timestamp()), "status": 1}
    device.storm("HOST_A", old_window)
    await hass.async_block_till_done()
    assert state(hass, "binary_sensor", "storm_warning_running") == "off"
    await action(hass, "set_storm_warning", id="tariff", start=start, end=end)
    assert device.writes() == [("HOST_A", 1, {"cmd": 5, "rc": 1, "wps": 1})]
    assert state(hass, "binary_sensor", "storm_warning_running") == "on"
    assert state(hass, "sensor", "storm_warning_active") == "active"
    assert entity_id(hass, "sensor", "storm_warning_active") == "sensor.existing_storm_sensor"

    calendar = hass.data["calendar"].get_entity(entity_id(hass, "calendar", "storm_warning"))
    assert (await calendar.async_get_events(hass, start, end))[0].uid == "tariff"
    await calendar.async_update_event("tariff", {"dtstart": start, "dtend": end + timedelta(hours=1)})
    assert device.writes()[-1][1] == 40
    await action(hass, "delete_storm_warning", id="tariff")
    assert device.writes()[-1] == ("HOST_A", 41, {"alertId": "tariff"})
    assert state(hass, "binary_sensor", "storm_warning_running") == "off"
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    device.host_status("HOST_A", wps=1)
    device.storm("HOST_A")
    await hass.async_block_till_done()
    assert entity_id(hass, "sensor", "storm_warning_active") == "sensor.existing_storm_sensor"
    assert state(hass, "switch", "switch_wps") == "on"


async def test_storm_confirmed_enable_survives_failed_window_publish(hass, device):
    await setup(hass)
    device.host_status("HOST_A")
    device.storm("HOST_A")
    start = dt_util.now().replace(microsecond=0) + timedelta(minutes=1)
    end = start + timedelta(minutes=1)
    device.fail_storm_publish = True
    with pytest.raises(HomeAssistantError, match="test publish failed"):
        await action(hass, "set_storm_warning", id="test", start=start, end=end)
    assert device.wps["HOST_A"] == 1
    assert not device.windows["HOST_A"]
    device.fail_storm_publish = False
    await action(hass, "set_storm_warning", id="test", start=start, end=end)
    assert [kind for _, kind, _ in device.writes()] == [1, 40, 40]


async def test_invalid_storm_window_does_not_enable_switch(hass, device):
    await setup(hass)
    device.host_status("HOST_A")
    start = dt_util.utcnow() + timedelta(minutes=1)
    end = start + timedelta(minutes=5)
    device.storm(
        "HOST_A",
        *[
            {"alertId": str(index), "startTs": int(start.timestamp()), "endTs": int(end.timestamp())}
            for index in range(MAX_STORM_WINDOWS)
        ],
    )
    with pytest.raises(ServiceValidationError) as err:
        await action(hass, "set_storm_warning", start=start, end=end)
    assert err.value.translation_key == "storm_too_many"
    assert device.writes() == []


async def test_two_entries_are_isolated_and_stale_list_recovers(hass, device):
    _, first = await setup(hass)
    other, _ = await setup(hass, "HOST_B")
    for host in ("HOST_A", "HOST_B"):
        device.host_status(host)
        device.schedules(host, task())
    await hass.async_block_till_done()
    with pytest.raises(ServiceValidationError) as err:
        await action(hass, "set_schedule", id="morning", power=100)
    assert err.value.translation_key == "plan_select_device"
    await action(hass, "set_schedule", config_entry_id=other.entry_id, id="morning", power=100)
    assert device.writes()[-1][0] == "HOST_B"
    assert float(state(hass, "number", "schedule_morning_power")) == -400
    assert float(state(hass, "number", "schedule_morning_power", "HOST_B")) == 100

    first.plans.schedules.received_at = time.monotonic() - plans.PLAN_TIMEOUT
    first.plans.refresh_entities()
    assert state(hass, "calendar", "schedule") == "unavailable"
    device.send("HOST_A", value=50)
    assert state(hass, "calendar", "schedule") == "unavailable"
    device.schedules("HOST_A", task())
    assert state(hass, "calendar", "schedule") != "unavailable"
