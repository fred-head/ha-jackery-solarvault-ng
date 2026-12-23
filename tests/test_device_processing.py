"""Contracts for per-child work, including callbacks changing the live registry."""

import gc
import weakref
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from custom_components.jackery.sensor import (
    OFFLINE_TIMEOUT,
    SUBDEVICE_SENSORS,
    JackeryDataCoordinator,
    JackerySubDeviceSensor,
)
from custom_components.jackery.switch import JackeryPlugSwitch, plug_mqtt_control_allowed


def meter(c, sn="M", key="aPhasePw"):
    e = JackerySubDeviceSensor(sn, 3, key, {"key": key}, c, "entry", data_key="cts", sensor_group="ct_3phase")
    e.async_write_ha_state = lambda: None
    return e


def test_registration_order_and_replacement(coordinator):
    c = coordinator
    first = meter(c)
    second = meter(c, "X")
    both = SimpleNamespace(_plug_sn="M", _sm_sn="X")
    for key, e in [("a", first), ("b", second), ("both", both), ("http_x", SimpleNamespace(_sm_sn="M"))]:
        c.register_sensor(key, e)
    assert c._entity_keys_for_subdevice("M") == ["a", "both", "http_x"]
    c.register_sensor("a", second)
    c.register_sensor("a", second)
    assert c._entity_keys_for_subdevice("X") == ["a", "b", "both"]
    assert c._entity_keys_for_subdevice("M") == ["both", "http_x"]
    c.unregister_sensor("a")
    c.unregister_sensor("a")
    c.register_sensor("a", first)
    assert c._entity_keys_for_subdevice("M") == ["both", "http_x", "a"]


def test_availability_registry_change_visible_to_next_child(coordinator):
    c = coordinator
    c._known_plugs.update(("M", "X"))
    a, b = c._known_plugs
    c._subdevice_last_seen.update({a: 1, b: 1})
    events = []

    def change():
        events.append(a)
        c.unregister_sensor("other")
        c.register_sensor(
            "new", SimpleNamespace(_plug_sn=b, available=True, async_write_ha_state=lambda: events.append(b))
        )

    c.register_sensor("one", SimpleNamespace(_plug_sn=a, available=True, async_write_ha_state=change))
    c.register_sensor(
        "other", SimpleNamespace(_plug_sn=b, available=True, async_write_ha_state=lambda: pytest.fail("stale"))
    )
    c._update_subdevice_availability()
    assert events == [a, b]


@pytest.mark.parametrize("bad", [None, "", [], {}, 17])
def test_first_match_and_shallow_isolation(coordinator, bad):
    c = coordinator
    first = meter(c)
    other = meter(c, "X")
    missing = meter(c, key="missing")
    for key, e in enumerate((first, other, missing)):
        c.register_sensor(str(key), e)
    nested = []
    row = dict(sn="X", deviceSn="M", aPhasePw=0, name="original", nested=nested)
    data = {"cts": [dict(sn=bad, deviceSn=bad), row, dict(sn="M", aPhasePw=33)]}
    c._distribute_data(data)
    assert first.native_value == other.native_value == 0
    row.update(name="new", aPhasePw=42)
    nested.append(1)
    for e in (first, other, missing):
        assert e.extra_state_attributes["name"] == "original"
        assert e._raw_data["nested"] is nested
    c._distribute_data(data)
    assert first.native_value == 42
    assert missing.extra_state_attributes["name"] == "new"
    data["cts"] = [dict(sn="M", deviceSn="Z", aPhasePw=7)]
    c._distribute_data(data)
    assert first.native_value == 7
    assert other.native_value == 42


def test_callback_mutation_and_nested_dispatch(coordinator):
    c = coordinator
    left, right = meter(c), meter(c)
    events = []
    left.async_write_ha_state = lambda: events.append(("left", left.native_value))
    right.async_write_ha_state = lambda: events.append(("right", right.native_value))

    def change(data):
        c.unregister_sensor("change")
        c.unregister_sensor("right")
        c.register_sensor("later", SimpleNamespace(_update_from_coordinator=lambda _: events.append("later")))
        c._distribute_data({"cts": [dict(sn="M", aPhasePw=8)]})
        data["cts"][0].update(aPhasePw=9)

    c.register_sensor("left", left)
    c.register_sensor("change", SimpleNamespace(_update_from_coordinator=change))
    c.register_sensor("right", right)
    c._distribute_data({"cts": [dict(sn="M", aPhasePw=1)]})
    assert events == [("left", 1), ("left", 8), "later", ("right", 9)]


def test_timeout_crosses_between_callbacks(coordinator):
    c = coordinator
    c._subdevice_last_seen["M"] = 100
    a, b = meter(c), meter(c)
    b._attr_available = True
    c.register_sensor("a", a)
    c.register_sensor("b", b)
    with patch("time.time", side_effect=[100 + OFFLINE_TIMEOUT, 101 + OFFLINE_TIMEOUT]):
        c._distribute_data({"cts": [dict(sn="M", aPhasePw=7)]})
    assert a.available and not b.available


def test_live_plug_control_and_alias_priority(coordinator):
    c = coordinator
    sw = JackeryPlugSwitch("M", 6, c, "entry")
    sw.async_write_ha_state = lambda: None
    cfg = next(iter(SUBDEVICE_SENSORS["plug"].values()))
    e = JackerySubDeviceSensor("M", 6, "test", cfg, c, "entry")
    e.async_write_ha_state = lambda: None
    c.register_sensor("e", e)
    c.register_sensor("s", sw)
    row = dict(sn="M", commMode=1, sysSwitch=0)
    c._data_cache.update(plugs=[row], plug=[dict(row, commMode=2)])
    c._distribute_data(c._data_cache)
    assert plug_mqtt_control_allowed(sw._plug_item())[0]
    row.update(commMode=2)
    assert not plug_mqtt_control_allowed(sw._plug_item())[0]
    assert e._raw_data["commMode"] == 1
    c._data_cache["plugs"] = []
    c._distribute_data(c._data_cache)
    assert e._raw_data["commMode"] == 2
    assert not plug_mqtt_control_allowed(sw._plug_item())[0]


async def test_repeated_discovery_removal_and_unload():
    refs = []
    for _ in range(3):
        c = JackeryDataCoordinator(None, "hb", None, None, "host")

        def add(entities):
            for e in entities:
                refs.append(weakref.ref(e))
                e.async_write_ha_state = lambda: None
                c.register_sensor(e.unique_id, e)

        c.add_entities_callback = add
        for i in range(4):
            c._merge_subdevice_arrays({"cts": [dict(sn="M", devType=3, aPhasePw=i)]})
            c._check_for_new_plugs(c._data_cache)
            c._distribute_data(c._data_cache)
            assert len(c._entity_keys_for_subdevice("M")) == 19
            with patch(
                "homeassistant.helpers.device_registry.async_get",
                return_value=SimpleNamespace(async_get_devices=lambda **kwargs: ()),
            ):
                c._remove_subdevice_from_ha("M")
            assert not c._sensors and not c._entity_keys_for_subdevice("M")
        await c.async_stop()
        gc.collect()
        assert all(ref() is None for ref in refs)


def test_grouping_scans_once_per_registry_revision(coordinator):
    class CountRegistry(dict):
        scans = 0

        def items(self):
            self.scans += 1
            return super().items()

    c = coordinator
    registry = c._sensors = CountRegistry()
    for sn in ("A", "B", "C"):
        c.register_sensor(sn, meter(c, sn))
        c._known_plugs.add(sn)
        c._subdevice_last_seen[sn] = 1
    for _ in range(10):
        c._update_subdevice_availability()
    assert registry.scans == 1
    c.register_sensor("A", meter(c, "B"))
    assert c._entity_keys_for_subdevice("B") == ["A", "B"]
    assert registry.scans == 2
    c.unregister_sensor("A")
    assert c._child_listener_keys is None
    assert c._entity_keys_for_subdevice("B") == ["B"]
    assert registry.scans == 3


def test_one_search_and_copy_for_19_meter_entities(coordinator):
    class Source(list):
        searches = 0

        def __iter__(self):
            self.searches += 1
            return super().__iter__()

    c = coordinator
    calls = []
    for key, cfg in SUBDEVICE_SENSORS["ct_3phase"].items():
        e = JackerySubDeviceSensor("M", 3, key, cfg, c, "entry", data_key="cts", sensor_group="ct_3phase")
        e.async_write_ha_state = lambda key=key: calls.append(key)
        c.register_sensor(key, e)
    row = {cfg["key"]: 1 for cfg in SUBDEVICE_SENSORS["ct_3phase"].values()}
    src = Source([dict(row, deviceSn="M")])
    data = {"cts": src}
    for i in range(1, 4):
        src[0]["aPhasePw"] = i
        c._distribute_data(data)
        assert src.searches == i
        assert calls == list(c._sensors) * i
        assert len({id(e._raw_data) for e in c._sensors.values()}) == 1
        assert e._raw_data["aPhasePw"] == i
        with pytest.raises(TypeError):
            e._raw_data["aPhasePw"] = 55


def test_exception_drops_temporary_lookup(coordinator):
    c = coordinator
    e = meter(c)
    c.register_sensor("m", e)
    data = {"cts": [dict(sn="M", aPhasePw=12)]}
    with patch.object(e, "async_write_ha_state", side_effect=RuntimeError("boom")), pytest.raises(RuntimeError):
        c._distribute_data(data)
    data["cts"][0]["aPhasePw"] = 21
    c._distribute_data(data)
    assert e.native_value == 21


def test_synchronous_write_mutates_row(coordinator):
    c = coordinator
    left, right = meter(c), meter(c)
    data = {"cts": [dict(sn="M", aPhasePw=1)]}
    left.async_write_ha_state = lambda: data["cts"][0].update(aPhasePw=0)
    c.register_sensor("left", left)
    c.register_sensor("right", right)
    c._distribute_data(data)
    assert left.native_value == 1
    assert right.native_value == 0


def test_only_identical_aliases_skip_a_second_scan(coordinator):
    class Source(list):
        visits = 0

        def __iter__(self):
            self.visits += 1
            return super().__iter__()

    c = coordinator
    first = Source([dict(sn="P", devType=6)])
    second = Source(first.copy())
    c._data_cache.update(plugs=first, plug=first)
    c._check_for_new_plugs(c._data_cache)
    assert first.visits == 1
    c._data_cache["plug"] = second
    with patch("custom_components.jackery.sensor.classify_device", side_effect=AssertionError("known child")):
        c._check_for_new_plugs(c._data_cache)
    assert first.visits == 2 and second.visits == 1
    second.append(dict(sn="Q", devType=6))
    c._check_for_new_plugs(c._data_cache)
    assert c._known_plugs == {"P", "Q"}
    assert c._merge_subdevice_point_update(dict(sn="Q", outPw=0))
    assert second[1]["outPw"] == 0 and "outPw" not in first[0]


def test_reentrant_dispatch_can_change_first_match(coordinator):
    c = coordinator
    left, right = meter(c), meter(c)
    data = {"cts": [dict(deviceSn="X", aPhasePw=2), dict(sn="M", aPhasePw=1)]}
    seen = []

    def reenter():
        left.async_write_ha_state = lambda: None
        data["cts"][0]["sn"] = "M"
        c._distribute_data(data)

    left.async_write_ha_state = reenter
    right.async_write_ha_state = lambda: seen.append(right.native_value)
    c.register_sensor("left", left)
    c.register_sensor("right", right)
    c._distribute_data(data)
    assert seen == [2, 2]
