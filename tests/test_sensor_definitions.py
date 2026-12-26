"""Direct contract tests for declarative sensor metadata."""

import ast
import json
from pathlib import Path
from unittest.mock import MagicMock

from custom_components.jackery import sensor
from custom_components.jackery.entities import sensor_definitions


def test_sensor_definition_exports_remain_compatible() -> None:
    """The historical sensor-module imports remain the same objects."""
    for name in sensor_definitions.__all__:
        assert getattr(sensor, name) is getattr(sensor_definitions, name)


def test_sensor_definition_group_shape_is_unchanged() -> None:
    """Protect the complete declarative entity counts and group boundaries."""
    assert len(sensor_definitions.SENSORS) == 76
    assert {
        group: len(configs)
        for group, configs in sensor_definitions.SUBDEVICE_SENSORS.items()
    } == {
        "plug": 2,
        "ct": 2,
        "ct_3phase": 19,
        "collector": 5,
        "expansion_battery": 2,
    }
    assert len(sensor_definitions.SMARTMETER_HTTP_SENSOR_CONFIGS) == 16


def test_battery_count_uses_a_supported_battery_icon() -> None:
    """The battery count sensor uses a valid, broadly supported HA icon."""
    assert sensor_definitions.SENSORS["battery_count"]["icon"] == "mdi:battery"


def test_device_status_identity_and_entity_shape_are_unchanged(coordinator) -> None:
    """Status support extends the existing entity without adding or renaming one."""
    entity = sensor.JackerySensor("device_status", coordinator, "entry")

    assert entity._attr_unique_id == "jackery_TESTSN001_device_status"
    assert entity._attr_translation_key == "device_status"
    assert entity._attr_has_entity_name is True
    assert entity._config["name"] == "Device Status"
    assert list(sensor_definitions.SENSORS).count("device_status") == 1
    assert len(sensor_definitions.SENSORS) == 76
    assert set(sensor_definitions.DEVICE_STATUS_MAP) == {0, 1, 2, 3, 4, 5, 8}


def test_raw_device_capability_sensors_are_disabled_by_default(coordinator) -> None:
    """Users can enable the two low-level bitmask sensors when needed."""
    disabled = ("device_capability", "func_enable")

    for sensor_id in disabled:
        entity = sensor.JackerySensor(sensor_id, coordinator, "entry")
        assert entity._attr_entity_registry_enabled_default is False

    regular = sensor.JackerySensor("device_status", coordinator, "entry")
    assert regular._attr_entity_registry_enabled_default is True


def test_fast_charging_translations_are_complete_and_valid() -> None:
    """All shipped status translation JSON files contain the same option keys."""
    integration_dir = Path(sensor_definitions.__file__).parents[1]
    expected = {
        "strings.json": "Fast charging",
        "translations/en.json": "Fast charging",
        "translations/de.json": "Schnellladen",
        "translations/fr.json": "Charge rapide",
    }
    for relative_path, label in expected.items():
        document = json.loads((integration_dir / relative_path).read_text())
        states = document["entity"]["sensor"]["device_status"]["state"]
        assert set(states) == set(sensor_definitions.DEVICE_STATUS_MAP.values())
        assert states["fast_charging"] == label


def test_comm_mode_display_labels_are_readable_in_all_locales() -> None:
    """The protocol's numeric LAN/Cloud enum is rendered as user-facing labels."""
    integration_dir = Path(sensor_definitions.__file__).parents[1]
    for relative_path in (
        "strings.json",
        "translations/en.json",
        "translations/de.json",
        "translations/fr.json",
    ):
        document = json.loads((integration_dir / relative_path).read_text())
        for key in ("ct_3phase_comm_mode", "collector_comm_mode"):
            state = document["entity"]["sensor"][key]["state"]
            assert state == {"lan": "LAN", "cloud": "Cloud"}


def test_entity_translation_keys_are_complete_in_all_locales() -> None:
    """Every entity translation in the English source exists in each shipped locale."""
    integration_dir = Path(sensor_definitions.__file__).parents[1]
    source = json.loads((integration_dir / "strings.json").read_text())["entity"]
    for relative_path in (
        "translations/en.json",
        "translations/de.json",
        "translations/fr.json",
    ):
        translated = json.loads((integration_dir / relative_path).read_text())["entity"]
        assert {
            platform: set(entries) for platform, entries in source.items()
        } == {
            platform: set(entries) for platform, entries in translated.items()
        }


def test_off_grid_auto_shutdown_translations_and_four_timer_labels() -> None:
    """The switch name and timer choices exist in the source and all locales."""
    integration_dir = Path(sensor_definitions.__file__).parents[1]
    expected_names = {
        "strings.json": ("Off-grid Auto Shutdown", "Off-grid Auto Shutdown Timer"),
        "translations/en.json": ("Off-grid Auto Shutdown", "Off-grid Auto Shutdown Timer"),
        "translations/de.json": ("Auto-Aus Insel", "Auto-Aus Insel Timer"),
        "translations/fr.json": (
            "Arrêt automatique hors réseau",
            "Minuterie d’arrêt automatique hors réseau",
        ),
    }
    expected_states = {
        "strings.json": {
            "two_hours": "2 hours",
            "eight_hours": "8 hours",
            "twelve_hours": "12 hours",
            "twenty_four_hours": "24 hours",
        },
        "translations/en.json": {
            "two_hours": "2 hours",
            "eight_hours": "8 hours",
            "twelve_hours": "12 hours",
            "twenty_four_hours": "24 hours",
        },
        "translations/de.json": {
            "two_hours": "2 Stunden",
            "eight_hours": "8 Stunden",
            "twelve_hours": "12 Stunden",
            "twenty_four_hours": "24 Stunden",
        },
        "translations/fr.json": {
            "two_hours": "2 heures",
            "eight_hours": "8 heures",
            "twelve_hours": "12 heures",
            "twenty_four_hours": "24 heures",
        },
    }

    for relative_path, (switch_name, timer_name) in expected_names.items():
        entity = json.loads((integration_dir / relative_path).read_text())["entity"]
        assert entity["switch"]["off_grid_auto_shutdown"]["name"] == switch_name
        timer = entity["select"]["off_grid_auto_shutdown_timer"]
        assert timer["name"] == timer_name
        assert timer["state"] == expected_states[relative_path]


def test_off_grid_time_sensor_preserves_seconds_unit_and_converts_reported_minutes(coordinator) -> None:
    """The legacy sensor keeps its identity and seconds unit with corrected value scaling."""
    entity = sensor.JackerySensor("off_grid_time", coordinator, "entry")
    entity.async_write_ha_state = MagicMock()

    entity._update_from_coordinator({"offGridTime": 120})

    assert entity.unique_id == "jackery_TESTSN001_off_grid_time"
    assert entity.native_unit_of_measurement == sensor_definitions.SENSORS["off_grid_time"]["unit"]
    assert entity.native_value == 7200


def test_sensor_definitions_depend_only_on_ha_metadata() -> None:
    """Declarative metadata must not depend on runtime or entity implementations."""
    path = Path(sensor_definitions.__file__)
    imports = {
        node.module
        for node in ast.walk(ast.parse(path.read_text()))
        if isinstance(node, ast.ImportFrom)
    }
    assert imports == {"typing", "homeassistant.components.sensor", "homeassistant.const"}


def test_ct_energy_sensors_keep_identity_and_scale_but_default_disabled(coordinator) -> None:
    """The evidence-driven default changes no protocol or entity identity."""
    expected = {
        "ct_import_energy": ("inCtEgy", 12345),
        "ct_export_energy": ("outCtEgy", 23456),
    }

    for sensor_id, (json_key, raw_value) in expected.items():
        config = sensor_definitions.SENSORS[sensor_id]
        entity = sensor.JackerySensor(sensor_id, coordinator, "entry")

        assert config["json_key"] == json_key
        assert config["scale"] == 0.01
        assert entity._attr_unique_id == f"jackery_TESTSN001_{sensor_id}"
        assert entity._attr_entity_registry_enabled_default is False
        entity.async_write_ha_state = MagicMock()

        entity._update_from_coordinator({json_key: raw_value})
        assert entity._attr_native_value == raw_value * 0.01
        assert entity._attr_available is True
