"""Standalone analytical probe using existing HA fixtures, not a product test.

Run pytest on this explicit path from an archived tag root with PYTHONPATH set
to that root followed by the repository. No existing test is modified.
"""
import json

import pytest
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.jackery import DOMAIN
from custom_components.jackery.child_migration import migrate_child_identities
from custom_components.jackery.identity import child_device_identifier, child_unique_id
from custom_components.jackery.registry_identity import update_device_identifiers
from custom_components.jackery.sensor import JackeryDataCoordinator, JackerySubDeviceSensor
from tests.conftest import FakeMqttMsg
from tests.conftest import avoid_new_registry_disk_loads_in_tests as avoid_new_registry_disk_loads_in_tests
from tests.test_child_migration import seed_child
from tests.test_multi_instance_identity import HOSTS
from tests.test_multi_instance_identity import registry_entries as registry_entries


@pytest.mark.parametrize("cloud", [False, True])
@pytest.mark.parametrize("layout", ["legacy", "scoped"])
async def test_registry_scenario(hass, registry_entries, cloud, layout):
    entry, _ = registry_entries
    entities, devices = er.async_get(hass), dr.async_get(hass)
    originals = []
    for serial in ["SYNTHETIC-BAT1", "SYNTHETIC-BAT2"]:
        device, rows = seed_child(hass, entry, serial=serial, family="battery")
        if layout == "scoped":
            update_device_identifiers(devices, device, {
                (DOMAIN, child_device_identifier(HOSTS[0], serial))})
            for record, target in rows:
                entities.async_update_entity(record.entity_id, new_unique_id=target)
        if cloud:
            entities.async_get_or_create("sensor", DOMAIN,
                child_unique_id(HOSTS[0], serial, "battery", "cloudfirmware"),
                config_entry=entry, device_id=device.id)
        originals.extend(record.entity_id for record, _ in rows)
    seed_child(hass, entry, serial="SYNTHETIC-METER", family="smartmeter")
    before_ids = set(entities.entities)
    migration = migrate_child_identities(hass, entry)
    c = JackeryDataCoordinator(hass, "hb", None, None, HOSTS[0])
    c.config_entry_id = entry.entry_id
    c._child_migration = migration
    created = []
    c.add_entities_callback = created.extend
    for sn in ["SYNTHETIC-BAT1", "SYNTHETIC-BAT2"]:
        c._handle_message(FakeMqttMsg(f"hb/device/{HOSTS[0]}/status", json.dumps({
            "type": 23, "body": {"deviceSn": sn, "devType": 1,
                                  "subType": 0, "inEgy": 100, "outEgy": 50}})))
    c._handle_message(FakeMqttMsg(f"hb/device/{HOSTS[0]}/event", json.dumps({
        "type": 101, "body": {"cts": [{"deviceSn": "SYNTHETIC-METER",
                                         "devType": 3, "subType": 2, "tPhasePw": 50}]}})))
    assert set(entities.entities) == before_ids
    assert all(entities.async_get(eid) is not None for eid in originals)
    print(json.dumps({"layout": layout, "cloud_rows": cloud,
        "blocked": sorted(migration.blocked_children),
        "battery_sensor_objects": sum(isinstance(e, JackerySubDeviceSensor)
                                      and e._use_expansion for e in created),
        "meter_sensor_objects": sum(isinstance(e, JackerySubDeviceSensor)
                                    and e._data_key == "cts" for e in created),
        "all_original_entity_ids_retained": True}, sort_keys=True))
