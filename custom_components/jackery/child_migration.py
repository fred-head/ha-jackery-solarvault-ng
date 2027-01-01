"""Preflight and in-place migration of host-scoped child registry identities."""

import logging
from dataclasses import dataclass, field
from hashlib import sha256
from typing import cast

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from . import DOMAIN
from .identity import (
    child_device_identifier,
    child_unique_id,
    http_unique_id,
    parse_child_device_identifier,
    parse_child_unique_id,
)
from .official_residue import OFFICIAL_TYPE3_CT_KEYS as _OFFICIAL_TYPE3_CT_KEYS
from .official_residue import OfficialResidue, historical_device_serial, match_official_residue
from .registry_identity import (
    device_owned_by_entry,
    device_parent_id,
    device_references_entry,
    find_devices_by_identifier,
    get_device_by_id,
    iter_all_devices,
    iter_device_identifiers,
    update_device_identifiers,
)

_LOGGER = logging.getLogger(__name__)
_FAMILIES = {
    "battery": "expansion_battery", "ct": "ct", "smartmeter": "ct_3phase",
    "collector": "collector", "plug": "plug",
}
_PREFIXES = {**{family: family for family in _FAMILIES}, "SmartMeter": "smartmeter", "Battery": "battery"}


@dataclass
class ChildMigrationResult:
    """Discovery must not create replacements for unresolved registry records."""

    blocked_children: set[str] = field(default_factory=set)
    block_all: bool = False
    protected_entities: set[str] = field(default_factory=set)
    historical_devices: dict[str, str] = field(default_factory=dict)
    _reported_conflicts: set[tuple[str | None, str]] = field(default_factory=set, repr=False)

    def allows(self, serial: str) -> bool:
        return not self.block_all and serial not in self.blocked_children


@dataclass(frozen=True)
class _ChildPlan:
    serial: str
    device_id: str | None
    identifiers: frozenset[tuple[str, str]]
    entities: tuple[tuple[str, str], ...]
    remove_entities: tuple[str, ...]
    official_residue: OfficialResidue | None = None


def _conflict(result: ChildMigrationResult, entry_id: str, serial: str | None, category: str) -> None:
    if serial is None:
        result.block_all = True
    else:
        result.blocked_children.add(serial)
    if (serial, category) in result._reported_conflicts:
        return
    result._reported_conflicts.add((serial, category))
    # Stable opaque references allow correlation without disclosing raw serials.
    reference = sha256((serial or "unknown").encode()).hexdigest()[:12]
    _LOGGER.warning(
        "Child identity migration refused for entry %s, child ref %s (%s). "
        "Existing records are retained and affected child discovery is paused. "
        "Back up the registries, resolve ownership/identity conflicts with maintainer "
        "assistance, then reload the entry; do not delete history to retry migration.",
        entry_id, reference, category,
    )


def _legacy_candidates(uid: str, domain: str, keys: dict[str, set[str]]) -> set[tuple[str, str, str]]:
    """Match known prefix/field boundaries, preserving the entire middle serial."""
    matches = set()
    for prefix, family in _PREFIXES.items():
        start = f"jackery_{prefix}_"
        if not uid.startswith(start):
            continue
        fields = {"switch"} if domain == "switch" and family == "plug" else keys[family] if domain == "sensor" else set()
        for key in fields:
            end = f"_{key}"
            if uid.endswith(end) and len(uid) > len(start) + len(end):
                matches.add((uid[len(start):-len(end)], family, key.replace("_", "")))
    return matches


def _official_candidates(
    uid: str, domain: str, host: str, keys: dict[str, set[str]],
) -> set[tuple[str, str, str]]:
    """Match Official 2.0 host-prefixed child IDs at known boundaries."""
    matches = set()
    for prefix, family in _PREFIXES.items():
        start = f"jackery_{host}_{prefix}_"
        if not uid.startswith(start):
            continue
        fields = (
            {"switch"}
            if domain == "switch" and family == "plug"
            else keys[family] if domain == "sensor" else set()
        )
        for key in fields:
            end = f"_{key}"
            if uid.endswith(end) and len(uid) > len(start) + len(end):
                matches.add((uid[len(start):-len(end)], family, key.replace("_", "")))
    return matches


def _official_device_serial(
    raw_serial: str, host: str, linked_entities: list[er.RegistryEntry],
) -> str:
    """Disambiguate Official ``sub_{host}_{child}`` using its linked IDs."""
    start = f"{host}_"
    if not raw_serial.startswith(start) or len(raw_serial) == len(start):
        return raw_serial
    child = raw_serial[len(start):]
    if any(
        entity.platform == DOMAIN
        and (
            any(entity.unique_id.startswith(f"jackery_{host}_{prefix}_{child}_") for prefix in _PREFIXES)
            or (parsed := parse_child_unique_id(entity.unique_id)) is not None and parsed[:2] == (host, child)
        )
        for entity in linked_entities
    ):
        return child
    return raw_serial


def _is_official_type3_ct_device(
    device: dr.DeviceEntry | None,
    devices: dr.DeviceRegistry,
    host: str,
    serial: str,
    linked_entities: list[er.RegistryEntry],
) -> bool:
    """Require Official Type 3 registry evidence and its exact main parent."""
    if device is None:
        return False
    official_identifier = (DOMAIN, f"sub_{host}_{serial}")
    own_identifiers = {
        (domain, identifier)
        for domain, identifier in iter_device_identifiers(device)
        if domain == DOMAIN
    }
    if own_identifiers != {official_identifier}:
        return False

    child_entry_type = getattr(dr, "ChildDeviceEntry", None)
    modern_child = isinstance(child_entry_type, type) and isinstance(device, child_entry_type)
    if modern_child:
        # Modern HA's child registry intentionally does not store model or
        # manufacturer. Require all ten observed Official identities instead
        # of guessing devType from a serial or a display name.
        prefix = f"jackery_{host}_ct_{serial}_"
        observed_suffixes = {
            entity.unique_id.removeprefix(prefix)
            for entity in linked_entities
            if entity.domain == "sensor"
            and entity.platform == DOMAIN
            and entity.unique_id.startswith(prefix)
        }
        if observed_suffixes != set(_OFFICIAL_TYPE3_CT_KEYS):
            return False
    elif getattr(device, "model", None) != "Sub-device Type 3" or getattr(device, "manufacturer", None) != "Jackery":
        return False

    parent_id = device_parent_id(device)
    if parent_id is None:
        return False
    parent = get_device_by_id(devices, parent_id)
    # The caller's full preflight separately verifies exclusive ConfigEntry
    # ownership for every non-null parent before any plan can be applied.
    return bool(
        parent
        and (DOMAIN, host) in parent.identifiers
    )


def _official_type3_ct_target(uid: str, host: str, serial: str) -> str | None:
    """Translate only the ten observed Official Type 3 CT identities."""
    prefix = f"jackery_{host}_ct_{serial}_"
    if not uid.startswith(prefix):
        return None
    sensor_key = _OFFICIAL_TYPE3_CT_KEYS.get(uid.removeprefix(prefix))
    if sensor_key is None:
        return None
    # This matches JackerySubDeviceSensor: family ``smartmeter`` and a key with
    # underscores removed, both passed through the production identity helper.
    return child_unique_id(host, serial, "smartmeter", sensor_key.replace("_", ""))


def _known_field(domain: str, family: str, key: str, keys: dict[str, set[str]], http_keys: set[str]) -> bool:
    """Use the same HA domain and canonical field tokens as entity creation."""
    return (
        (domain == "sensor" and family in keys and key in {k.replace("_", "") for k in keys[family]})
        # Cloud firmware is a separate diagnostic entity rather than an MQTT
        # expansion-battery field, but it shares the battery's child device.
        or (domain == "sensor" and family == "battery" and key == "cloudfirmware")
        or (domain == "switch" and family == "plug" and key == "switch")
        or (domain == "sensor" and family == "http" and key in http_keys)
    )


def _http_serials(uid: str, host: str, keys: set[str]) -> set[str]:
    """Match a legacy HTTP identity with known host and field boundaries."""
    start = f"jackery_{host}_http_sm_"
    return {
        uid[len(start):-len(key) - 1] for key in keys
        if uid.startswith(start) and uid.endswith(f"_{key}") and len(uid) > len(start) + len(key) + 1
    }


def _stripped_http_field(uid: str, serial: str, keys: set[str]) -> str | None:
    """Match only the exact HTTP ID damaged by Community v2.5.3 migration."""
    prefix = f"jackery_http_sm_{serial}_"
    if not uid.startswith(prefix):
        return None
    field = uid.removeprefix(prefix)
    return field if field in keys else None


def _is_unmodified_http_duplicate(
    source: er.RegistryEntry,
    duplicate: er.RegistryEntry,
    *,
    entry_id: str,
) -> bool:
    """Recognize the later autogenerated ``_2`` row from the known migration bug."""
    return bool(
        source.platform == duplicate.platform == DOMAIN
        and source.domain == duplicate.domain == "sensor"
        and source.config_entry_id == duplicate.config_entry_id == entry_id
        and source.device_id is not None
        and source.device_id == duplicate.device_id
        and not source.entity_id.endswith("_2")
        and duplicate.entity_id == f"{source.entity_id}_2"
        and source.created_at < duplicate.created_at
        and duplicate.name is None
        and duplicate.icon is None
        and duplicate.area_id is None
        and not duplicate.aliases
        and not duplicate.labels
        and duplicate.disabled_by is None
        and duplicate.hidden_by is None
        and not duplicate.options
    )


def migrate_child_identities(
    hass: HomeAssistant, entry: ConfigEntry, *, retained_historical_ids: frozenset[str] = frozenset(),
) -> ChildMigrationResult:
    """Inspect the complete entry before applying any validated child plan.

    Run on every setup. Persistent registry state is the resume marker; a config
    version cannot represent a mixture of successful and conflicted children.
    All calls here are synchronous HA callbacks, so preflight/apply cannot yield
    to discovery or another entry's setup between validation and registry writes.
    """
    from .entities.sensor_definitions import (
        BATTERY_PACK_SENSORS,
        SENSORS,
        SMARTMETER_HTTP_SENSOR_CONFIGS,
        SUBDEVICE_SENSORS,
    )

    result = ChildMigrationResult()
    host = entry.data.get("device_sn")
    if not isinstance(host, str) or not host or host != host.strip():
        _conflict(result, entry.entry_id, None, "ambiguous-host-identity")
        return result

    keys: dict[str, set[str]] = {}
    for family, group in _FAMILIES.items():
        fields = cast(dict[str, object], SUBDEVICE_SENSORS[group])
        keys[family] = {key for raw in fields for key in (raw, raw.replace("_", ""))}
    keys["battery"].update(key.replace("_", "") for key in BATTERY_PACK_SENSORS)
    # Recorded historical SmartMeter IDs predate the current phase-specific fields.
    keys["smartmeter"].update({"power", "energy"})
    http_keys = set(SMARTMETER_HTTP_SENSOR_CONFIGS)

    devices, entities = dr.async_get(hass), er.async_get(hass)
    own_entities = []
    for entity in er.async_entries_for_config_entry(entities, entry.entry_id):
        parsed = parse_child_unique_id(entity.unique_id)
        if (
            entity.platform == DOMAIN
            and entity.domain == "sensor"
            and parsed is not None
            and parsed[0] == host
            and parsed[2:] == ("battery", "celltemperature")
        ):
            # This was exposed by 3.3.0-rc.1 without real Type-101 evidence.
            # Remove only the exact host-owned registry row when upgrading.
            _LOGGER.info(
                "Removing unverified per-pack temperature entity %s",
                entity.entity_id,
            )
            entities.async_remove(entity.entity_id)
            continue
        own_entities.append(entity)
    referenced = {entity.device_id for entity in own_entities if entity.device_id}
    by_device: dict[str, str] = {}
    child_devices: dict[str, list[dr.DeviceEntry]] = {}
    child_entities: dict[str, dict[str, er.RegistryEntry]] = {}
    main_identifiers = {(DOMAIN, host), (DOMAIN, entry.entry_id)}
    main_targets = find_devices_by_identifier(devices, (DOMAIN, host))
    if parse_child_device_identifier(host) and main_targets and (
        len(main_targets) != 1 or not device_owned_by_entry(main_targets[0], entry.entry_id)
    ):
        _conflict(result, entry.entry_id, None, "main-child-namespace-conflict")
        raise ConfigEntryError(
            "The configured host identity overlaps an existing child owned by another entry. "
            "Registry records were retained; resolve the identity conflict before reloading."
        )

    for entity in entities.entities.values():
        if entity.platform == DOMAIN and entity.config_entry_id != entry.entry_id:
            scoped_entity = parse_child_unique_id(entity.unique_id)
            if scoped_entity and scoped_entity[0] == host and _known_field(entity.domain, *scoped_entity[2:], keys, http_keys):
                _conflict(result, entry.entry_id, scoped_entity[1], "foreign-entity-target")
            if entity.domain == "sensor" and "_http_sm_" not in host:
                for serial in _http_serials(entity.unique_id, host, http_keys):
                    if "_http_sm_" not in serial:
                        _conflict(result, entry.entry_id, serial, "foreign-http-entity-target")

    # Also inspect foreign new-format targets for this host, before HA can claim
    # them through entity device_info on setup. Foreign legacy children remain
    # available for their actual owner's later migration to a different namespace.
    # Include foreign records as well: their identifiers can occupy a target
    # even though scoped ownership prevents this entry from claiming them.
    for device in iter_all_devices(devices):
        identifiers = [
            identifier
            for domain, identifier in iter_device_identifiers(device)
            if domain == DOMAIN
        ]
        linked_entities = list(
            er.async_entries_for_device(entities, device.id, include_disabled_entities=True)
        )
        if device.id in retained_historical_ids and (old_serial := historical_device_serial(hass, entry, device)):
            active_identifiers = {
                (DOMAIN, f"sub_{host}_{old_serial}"),
                (DOMAIN, child_device_identifier(host, old_serial)),
            }
            if not any(candidate.identifiers.intersection(active_identifiers) for candidate in iter_all_devices(devices)):
                # If the meter was unbound later, an archived Type 2 card must
                # never be mistaken for a fresh legacy device and reactivated.
                by_device[device.id] = old_serial
                result.protected_entities.update(entity.entity_id for entity in linked_entities)
                continue
        # Main serials themselves may start with "child:" or "sub_". An exact
        # main identifier is not a child-prefix match.
        if device.identifiers.intersection(main_identifiers) and len(identifiers) == 1:
            continue
        scoped = [decoded_device for identifier in identifiers if (decoded_device := parse_child_device_identifier(identifier))]
        if not device_references_entry(device, entry.entry_id) and device.id not in referenced and not any(h == host for h, _ in scoped):
            continue
        serials = {
            _official_device_serial(identifier[len("sub_"):], host, linked_entities)
            for identifier in identifiers
            if identifier.startswith("sub_")
        }
        serials.update(serial for _, serial in scoped)
        malformed = any(identifier.startswith("child:") and parse_child_device_identifier(identifier) is None for identifier in identifiers)
        if malformed or "" in serials:
            _conflict(result, entry.entry_id, None, "malformed-device-identity")
        if not serials:
            continue
        if len(serials) != 1:
            for serial in serials:
                _conflict(result, entry.entry_id, serial, "multiple-child-identifiers")
            continue
        serial = next(iter(serials))
        if device.id in retained_historical_ids and historical_device_serial(hass, entry, device) is None:
            _conflict(result, entry.entry_id, serial, "unknown-or-mismatched-entity-id")
        if any(not identifier.startswith(("sub_", "child:")) for identifier in identifiers):
            _conflict(result, entry.entry_id, serial, "unrecognized-device-alias")
        by_device[device.id] = serial
        child_devices.setdefault(serial, []).append(device)
        child_entities.setdefault(serial, {}).update({e.entity_id: e for e in linked_entities})
        result.protected_entities.update(child_entities[serial])
        if not device_owned_by_entry(device, entry.entry_id):
            _conflict(result, entry.entry_id, serial, "foreign-or-shared-device")
        if any(h != host for h, _ in scoped):
            _conflict(result, entry.entry_id, serial, "host-identifier-mismatch")
        parent_id = device_parent_id(device)
        if parent_id:
            parent = get_device_by_id(devices, parent_id)
            if (
                parent is None
                or not device_owned_by_entry(parent, entry.entry_id)
                or not parent.identifiers.intersection({(DOMAIN, host), (DOMAIN, entry.entry_id)})
            ):
                _conflict(result, entry.entry_id, serial, "parent-ownership-mismatch")

    # Resolve unlinked records conservatively as well: leaving one legacy record
    # behind while discovery creates its new counterpart would fragment history.
    for entity in own_entities:
        if entity.platform != DOMAIN or entity.device_id in by_device:
            continue
        uid = entity.unique_id
        linked_device = get_device_by_id(devices, entity.device_id) if entity.device_id else None
        if linked_device and linked_device.identifiers.intersection(main_identifiers):
            # The registry link disambiguates a main host named e.g. "plug"
            # from a legacy plug prefix. Unlinked ambiguous records are refused.
            main_suffix = uid.removeprefix(f"jackery_{host}_")
            if (
                (entity.domain == "sensor" and (main_suffix in SENSORS or uid.removeprefix("jackery_") in SENSORS))
                or (entity.domain in {"switch", "number"} and main_suffix.startswith(f"{entity.domain}_"))
                or (entity.domain == "select" and main_suffix in {"auto_standby_select", "work_mode_select", "max_feed_in_select"})
                or (entity.domain == "button" and main_suffix == "reboot")
            ):
                continue
        parsed = parse_child_unique_id(uid)
        candidates = _legacy_candidates(uid, entity.domain, keys) | _official_candidates(
            uid, entity.domain, host, keys,
        )
        http_start = f"jackery_{host}_http_sm_"
        http_serials = _http_serials(uid, host, http_keys) if entity.domain == "sensor" else set()
        looks_child = uid.startswith((
            "jackery_child:",
            http_start,
            *(f"jackery_{prefix}_" for prefix in _PREFIXES),
            *(f"jackery_{host}_{prefix}_" for prefix in _PREFIXES),
        ))
        if not looks_child:
            continue
        # A main device link disambiguates overlapping legacy main field names.
        is_main_key = entity.domain == "sensor" and uid.removeprefix("jackery_") in SENSORS
        if is_main_key and not candidates:
            continue
        result.protected_entities.add(entity.entity_id)
        serials = {c[0] for c in candidates} | http_serials
        if parsed:
            serials.add(parsed[1])
        if len(serials) != 1:
            _conflict(result, entry.entry_id, None, "unresolved-entity-identity")
            continue
        serial = next(iter(serials))
        child_entities.setdefault(serial, {})[entity.entity_id] = entity
        if entity.device_id or is_main_key:
            _conflict(result, entry.entry_id, serial, "ambiguous-entity-device-link")

    plans = []
    for serial in child_entities.keys() | child_devices.keys():
        associated = child_devices.get(serial, [])
        residue = match_official_residue(hass, entry, serial, associated) if len(associated) > 1 else None
        if len(associated) > 1:
            if residue is None:
                _conflict(result, entry.entry_id, serial, "duplicate-device-target")
                continue
            # Retain the old card and its exact entities, but exclude them from
            # the active child's identity writes. They remain protected above.
            associated = [device for device in associated if device.id == residue.active_device_id]
        planned_device = associated[0] if associated else None
        linked_entities = [
            entity for entity in child_entities.get(serial, {}).values()
            if residue is None or entity.device_id != residue.historical_device_id
        ]
        official_type3_ct = _is_official_type3_ct_device(
            planned_device, devices, host, serial,
            linked_entities,
        ) or residue is not None
        target_identifier = (DOMAIN, child_device_identifier(host, serial))
        target_devices = find_devices_by_identifier(devices, target_identifier)
        if any(planned_device is None or target.id != planned_device.id for target in target_devices):
            _conflict(result, entry.entry_id, serial, "device-target-conflict")
        http_repairs: dict[str, str] = {}
        duplicate_http_entities: set[str] = set()
        for entity in linked_entities:
            if (
                entity.domain != "sensor"
                or entity.platform != DOMAIN
                or entity.config_entry_id != entry.entry_id
            ):
                continue
            field = _stripped_http_field(entity.unique_id, serial, http_keys)
            if field is None:
                continue
            target_uid = http_unique_id(host, serial, field)
            http_repairs[entity.entity_id] = target_uid
            duplicate_id = entities.async_get_entity_id(
                "sensor", DOMAIN, target_uid,
            )
            if duplicate_id is None or duplicate_id == entity.entity_id:
                continue
            duplicate = entities.async_get(duplicate_id)
            if duplicate is None or not _is_unmodified_http_duplicate(
                entity, duplicate, entry_id=entry.entry_id,
            ):
                _conflict(result, entry.entry_id, serial, "http-entity-target-conflict")
                continue
            duplicate_http_entities.add(duplicate_id)

        updates = []
        targets: set[tuple[str, str, str]] = set()
        for entity in linked_entities:
            # This is the later untouched row the old integration generated
            # after losing the original HTTP entity's host-prefixed unique ID.
            if entity.entity_id in duplicate_http_entities:
                continue
            if entity.config_entry_id != entry.entry_id or entity.platform != DOMAIN:
                _conflict(result, entry.entry_id, serial, "foreign-entity-on-device")
                continue
            uid = entity.unique_id
            parsed = parse_child_unique_id(uid)
            official_ct_target = (
                _official_type3_ct_target(uid, host, serial)
                if official_type3_ct and entity.domain == "sensor"
                else None
            )
            target: str | None
            if official_ct_target is not None:
                target = official_ct_target
            elif parsed:
                h, c, family, key = parsed
                valid = h == host and c == serial and _known_field(entity.domain, family, key, keys, http_keys)
                target = uid if valid else None
            elif entity.entity_id in http_repairs:
                target = http_repairs[entity.entity_id]
            else:
                matches = {
                    m
                    for m in (
                        _legacy_candidates(uid, entity.domain, keys)
                        | _official_candidates(uid, entity.domain, host, keys)
                    )
                    if m[0] == serial
                }
                target = child_unique_id(host, serial, *next(iter(matches))[1:]) if len(matches) == 1 else None
                if entity.domain == "sensor":
                    for key in SMARTMETER_HTTP_SENSOR_CONFIGS:
                        if uid == f"jackery_{host}_http_sm_{serial}_{key}":
                            target = http_unique_id(host, serial, key)
                            break
            if target is None:
                _conflict(result, entry.entry_id, serial, "unknown-or-mismatched-entity-id")
                continue
            identity = (entity.domain, entity.platform, target)
            existing = entities.async_get_entity_id(*identity)
            if (
                (existing is not None and existing != entity.entity_id and existing not in duplicate_http_entities)
                or identity in targets
            ):
                _conflict(result, entry.entry_id, serial, "entity-target-conflict")
            targets.add(identity)
            if target != uid:
                updates.append((entity.entity_id, target))
        legacy_identifiers = {
            (DOMAIN, f"sub_{serial}"),
            (DOMAIN, f"sub_{host}_{serial}"),
        }
        new_identifiers = frozenset(
            (planned_device.identifiers - legacy_identifiers) | {target_identifier}
        ) if planned_device else frozenset()
        plans.append(
            _ChildPlan(
                serial,
                planned_device.id if planned_device else None,
                new_identifiers,
                tuple(updates),
                tuple(sorted(duplicate_http_entities)),
                residue,
            )
        )

    # No mutation above this line. A conflict vetoes the entire child's plan,
    # including siblings whose own target would otherwise be safe.
    for plan in plans:
        if not result.allows(plan.serial):
            continue
        for entity_id in plan.remove_entities:
            _LOGGER.info(
                "Removing verified duplicate HTTP SmartMeter entity %s",
                entity_id,
            )
            entities.async_remove(entity_id)
        if plan.device_id:
            current = get_device_by_id(devices, plan.device_id)
            if current is not None and current.identifiers != plan.identifiers:
                update_device_identifiers(devices, current, set(plan.identifiers))
        for entity_id, target in plan.entities:
            entities.async_update_entity(entity_id, new_unique_id=target)
        if plan.official_residue is not None:
            result.historical_devices[plan.official_residue.historical_device_id] = plan.official_residue.active_device_id
    return result
