"""Short-lived read views for consecutive sensor callbacks in one MQTT fan-out."""

from types import MappingProxyType
from typing import Any


class SensorLookup:
    """Keep only the last successful lookup. Never reuse across arbitrary listeners."""

    __slots__ = ("_index", "_item", "_serial", "_snapshot", "_source")

    def __init__(self) -> None:
        self._index = 0
        self._item: dict[str, Any] | None = None
        self._source: list[dict[str, Any]] | None = None
        self._serial: str | None = None
        self._snapshot: MappingProxyType[str, Any] | None = None

    def resolve(self, source: list[dict[str, Any]], serial: str) -> MappingProxyType[str, Any] | None:
        # A synchronous write can re-enter processing and patch the current row.
        if (
            self._source is source
            and self._serial == serial
            and self._index < len(source)
            and self._item is source[self._index]
            and self._snapshot == self._item
        ):
            return self._snapshot

        # Unlike merge identity, either field may match, even if they disagree.
        for index, item in enumerate(source):
            if item.get("sn") == serial or item.get("deviceSn") == serial:
                self._index = index
                self._item = item
                self._source = source
                self._serial = serial
                # Type 23 and 102 can patch the same object on the next message.
                self._snapshot = MappingProxyType(dict(item))
                return self._snapshot
        return None
