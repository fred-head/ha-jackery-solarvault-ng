"""Type-101 BP2500 reports through the real Home Assistant sensor platform."""

from types import SimpleNamespace

import pytest
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.jackery import DOMAIN
from custom_components.jackery import sensor as sensor_module
from custom_components.jackery.identity import child_device_identifier, child_unique_id
from custom_components.jackery.protocol.battery_packs import parse_battery_pack
from custom_components.jackery.sensor import OFFLINE_TIMEOUT

from .test_multi_instance_identity import HOSTS, coordinator_for, report
from .test_multi_instance_identity import setup_hosts as setup_hosts

pytestmark = pytest.mark.usefixtures("enable_custom_integrations")
PACK = "TEST-BP2500-A"
OTHER_PACK = "TEST-BP2500-B"


def pack(serial=PACK, **measurements):
    # Shape and sample SOC/power from csoscd's published Type-101 hardware example.
    return {"deviceSn": serial, "devType": 1, "subType": 0, "commState": 1, **measurements}


@pytest.mark.parametrize(("raw", "expected"), [(-52, -52.0), (0, 0.0), (274, 274.0)])
def test_pack_parser_accepts_finite_signed_cell_temperature(raw, expected):
    """The wire value is numeric tenths Celsius and may be below zero."""
    report = parse_battery_pack(pack(cellTemp=raw))

    assert report is not None
    assert report.values["cellTemp"] == expected


@pytest.mark.parametrize("raw", [True, "274", float("nan"), float("inf")])
def test_pack_parser_rejects_invalid_cell_temperature_without_other_values(raw):
    """Invalid temperature data alone does not make a battery pack live."""
    assert parse_battery_pack(pack(cellTemp=raw)) is None


def live(coordinator, *packs):
    report(coordinator, {"cmd": 110, "devType": 1, "batteryPacks": list(packs)})


def energy(coordinator, serial=PACK):
    report(coordinator, {"deviceSn": serial, "devType": 1, "subType": 0, "inEgy": 196, "outEgy": 5}, 23)


def entity(hass, key, *, host=HOSTS[0], serial=PACK):
    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id("sensor", DOMAIN, child_unique_id(host, serial, "battery", key))
    return registry.async_get(entity_id) if entity_id is not None else None


def state(hass, key, *, host=HOSTS[0], serial=PACK):
    record = entity(hass, key, host=host, serial=serial)
    return hass.states.get(record.entity_id).state if record is not None else None


@pytest.mark.parametrize("live_first", [False, True])
async def test_live_and_energy_entities_join_the_same_device(hass, setup_hosts, live_first):
    entry = (await setup_hosts((HOSTS[0],)))[HOSTS[0]]
    coordinator = coordinator_for(hass, entry)
    live_report = pack(batSoc=4, inPw=9, outPw=0, cellTemp=274)
    if live_first:
        live(coordinator, live_report)
        await hass.async_block_till_done()
        assert state(hass, "chargeenergy") is None
        assert float(state(hass, "soc")) == 4
        energy(coordinator)
    else:
        energy(coordinator)
        await hass.async_block_till_done()
        assert state(hass, "soc") is None
        assert float(state(hass, "chargeenergy")) == pytest.approx(1.96)
        live(coordinator, live_report)

    await hass.async_block_till_done()
    charged = entity(hass, "chargeenergy")
    assert float(state(hass, "chargepower")) == 9
    assert float(state(hass, "dischargepower")) == 0
    assert float(state(hass, "celltemperature")) == pytest.approx(27.4)
    assert float(state(hass, "chargeenergy")) == pytest.approx(1.96)
    for key in (
        "soc", "chargepower", "dischargepower", "celltemperature", "dischargeenergy"
    ):
        assert entity(hass, key).device_id == charged.device_id
    device = dr.async_get(hass).async_get(charged.device_id)
    assert device.identifiers == {(DOMAIN, child_device_identifier(HOSTS[0], PACK))}
    assert PACK not in coordinator._subdevice_missing_since

    # Reload restores the same registry rows when the sources report again.
    assert await hass.config_entries.async_reload(entry.entry_id)
    coordinator = coordinator_for(hass, entry)
    live(coordinator, live_report)
    energy(coordinator)
    await hass.async_block_till_done()
    assert entity(hass, "chargeenergy").entity_id == charged.entity_id
    assert entity(hass, "chargepower").device_id == charged.device_id
    assert float(state(hass, "celltemperature")) == pytest.approx(27.4)


async def test_temperature_only_pack_report_creates_scaled_sensor(hass, setup_hosts):
    """A valid per-pack temperature is exposed even without SOC telemetry."""
    entry = (await setup_hosts((HOSTS[0],)))[HOSTS[0]]
    coordinator = coordinator_for(hass, entry)

    live(coordinator, pack(cellTemp=-52))
    await hass.async_block_till_done()

    assert float(state(hass, "celltemperature")) == pytest.approx(-5.2)
    assert state(hass, "soc") == "unavailable"


async def test_pack_freshness_idle_zero_disconnect_and_recovery(hass, setup_hosts, monkeypatch):
    clock = SimpleNamespace(now=1000.0)
    monkeypatch.setattr(sensor_module, "time", SimpleNamespace(time=lambda: clock.now))
    entry = (await setup_hosts((HOSTS[0],)))[HOSTS[0]]
    coordinator = coordinator_for(hass, entry)
    energy(coordinator)
    live(coordinator, pack(batSoc=10, inPw=250), pack(OTHER_PACK, batSoc=50, outPw=120))
    await hass.async_block_till_done()
    assert float(state(hass, "chargepower")) == 250
    assert float(state(hass, "dischargepower", serial=OTHER_PACK)) == 120
    assert state(hass, "celltemperature") == "unavailable"

    clock.now += 1
    live(coordinator, pack(batSoc=0, cellTemp=0))
    assert float(state(hass, "soc")) == 0
    assert float(state(hass, "chargepower")) == float(state(hass, "dischargepower")) == 0
    assert float(state(hass, "celltemperature")) == 0

    live(coordinator, pack(commState=0), pack(OTHER_PACK, batSoc=49, outPw=77))
    assert state(hass, "chargepower") == "unavailable"
    assert state(hass, "celltemperature") == "unavailable"
    assert float(state(hass, "chargeenergy")) == pytest.approx(1.96)
    assert float(state(hass, "dischargepower", serial=OTHER_PACK)) == 77

    live(coordinator, pack(batSoc=1, outPw=50, inPw=None))
    assert state(hass, "chargepower") == "unavailable"
    assert float(state(hass, "dischargepower")) == 50

    clock.now += OFFLINE_TIMEOUT
    coordinator._update_subdevice_availability()
    assert float(state(hass, "soc")) == 1
    clock.now += 1
    coordinator._update_subdevice_availability()
    assert state(hass, "soc") == state(hass, "soc", serial=OTHER_PACK) == "unavailable"
    assert state(hass, "celltemperature") == "unavailable"
    energy(coordinator)
    assert state(hass, "soc") == "unavailable"
    assert float(state(hass, "chargeenergy")) == pytest.approx(1.96)

    live(coordinator, pack(batSoc=2, cellTemp=273))
    assert float(state(hass, "soc")) == 2
    assert float(state(hass, "celltemperature")) == pytest.approx(27.3)
    assert state(hass, "soc", serial=OTHER_PACK) == "unavailable"


async def test_empty_malformed_and_non_battery_rows_create_no_live_entities(hass, setup_hosts):
    entry = (await setup_hosts((HOSTS[0],)))[HOSTS[0]]
    coordinator = coordinator_for(hass, entry)
    energy(coordinator)
    live(coordinator)
    live(coordinator, None, pack(), pack(batSoc=True, inPw="invalid"), pack(commState=0),
         pack(HOSTS[0], batSoc=25), pack("WRONG-TYPE", devType=6, batSoc=35))
    report(coordinator, {"batteryPacks": {"deviceSn": PACK, "batSoc": 99}})
    report(coordinator, {"batteryPacks": [pack(batSoc=4)]}, 102)
    await hass.async_block_till_done()
    assert coordinator._runtime_state.battery_packs == {}
    assert state(hass, "soc") is None
    assert float(state(hass, "chargeenergy")) == pytest.approx(1.96)


async def test_same_pack_serial_under_two_hosts_is_isolated(hass, setup_hosts):
    entries = await setup_hosts()
    for host, soc in zip(HOSTS, (0, 100), strict=True):
        live(coordinator_for(hass, entries[host]), pack(batSoc=soc))
    await hass.async_block_till_done()
    assert float(state(hass, "soc", host=HOSTS[0])) == 0
    assert float(state(hass, "soc", host=HOSTS[1])) == 100
    assert entity(hass, "soc", host=HOSTS[0]).device_id != entity(hass, "soc", host=HOSTS[1]).device_id
