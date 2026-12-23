"""Persistent child identity; independent of transport and Home Assistant."""

from urllib.parse import quote, unquote


def auto_standby_select_unique_id(host: str) -> str:
    """Return the persistent identity emitted by the current Auto Standby constructor."""
    return f"jackery_{host}_auto_standby_select"


def work_mode_sensor_unique_id(host: str) -> str:
    """Return the persistent identity for the read-only Work Mode sensor."""
    return f"jackery_{host}_work_mode"


def official_work_mode_sensor_unique_id(host: str) -> str:
    """Return the Official 2.0.0 Work Mode sensor identity for migration checks."""
    return work_mode_sensor_unique_id(host)


def child_device_identifier(host: str, child: str) -> str:
    """Scope a physical child to its host without altering either serial."""
    return f"child:{quote(host, safe='')}:{quote(child, safe='')}"


def child_unique_id(host: str, child: str, family: str, key: str) -> str:
    """Build a child entity ID from fixed family/key tokens and encoded serials."""
    return f"jackery_{child_device_identifier(host, child)}:{family}:{key}"


def http_unique_id(host: str, child: str, key: str) -> str:
    """Keep normal HTTP IDs; escape the ambiguous historical host/child delimiter."""
    if "_http_sm_" in host or "_http_sm_" in child:
        return child_unique_id(host, child, "http", key)
    return f"jackery_{host}_http_sm_{child}_{key}"


def sm1p_http_unique_id(host: str, child: str, key: str) -> str:
    """Keep the upstream 1P ID format while escaping ambiguous serials."""
    if "_http_sm1p_" in host or "_http_sm1p_" in child:
        return child_unique_id(host, child, "http_sm1p", key)
    return f"jackery_{host}_http_sm1p_{child}_{key}"


def parse_child_device_identifier(identifier: str) -> tuple[str, str] | None:
    """Recognize only canonical encoded identifiers, including on resumed setup."""
    parts = identifier.split(":")
    if len(parts) != 3 or parts[0] != "child":
        return None
    host, child = unquote(parts[1]), unquote(parts[2])
    if not host or not child or child_device_identifier(host, child) != identifier:
        return None
    return host, child


def parse_child_unique_id(uid: str) -> tuple[str, str, str, str] | None:
    """Read the new namespace; never interpret a legacy serial by splitting it."""
    if not uid.startswith("jackery_child:"):
        return None
    parts = uid.removeprefix("jackery_").split(":")
    if len(parts) != 5 or not parts[3] or not parts[4]:
        return None
    device = parse_child_device_identifier(":".join(parts[:3]))
    return (*device, parts[3], parts[4]) if device else None
