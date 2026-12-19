"""Conservative write filtering for read-only MQTT telemetry."""

from __future__ import annotations

import math
from datetime import datetime
from typing import TYPE_CHECKING, Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.core import State
from homeassistant.core_config import DATA_CUSTOMIZE

if TYPE_CHECKING:
    from ..sensor import JackeryDataCoordinator

_SCALAR_TYPES = (type(None), bool, int, float, str)


class JackeryMqttTelemetry(SensorEntity):
    """Remember the inputs of a completed MQTT publication for this entity."""

    _coordinator: JackeryDataCoordinator
    _mqtt_publication: tuple[State, datetime, tuple[Any, ...]] | None = None

    def _mqtt_state_inputs(self) -> tuple[Any, ...] | None:
        value = self.native_value
        custom = self.hass.data.get(DATA_CUSTOMIZE)
        if (
            not self.available
            or self.force_update
            or type(value) not in _SCALAR_TYPES
            or (type(value) is float and not math.isfinite(value))
            or (custom and custom.get(self.entity_id))
        ):
            return None

        attrs = self.extra_state_attributes or {}
        # A shallow snapshot suffices for scalar inputs, including raw enum
        # attributes. Containers may be patched in place by later messages.
        if any(type(part) not in _SCALAR_TYPES for part in attrs.values()):
            return None

        # SensorEntity still owns state formatting, conversion and publication.
        return (
            type(value),
            value,
            math.copysign(1, value) if type(value) is float and value == 0 else None,
            attrs,
            self.registry_entry,
            self.device_entry,
            self.name,
            self.icon,
            self.entity_picture,
            self.native_unit_of_measurement,
            self.unit_of_measurement,
            self.device_class,
            self.state_class,
            tuple(self.options or ()),
            self.suggested_display_precision,
            self.last_reset,
            self.assumed_state,
            self.attribution,
            self.supported_features,
        )

    def _write_mqtt_state(self, foreign_report: bool | None) -> None:
        """Skip a foreign report only when its visible inputs are unchanged."""
        if foreign_report is None:
            self.async_write_ha_state()
            return

        previous = self._mqtt_publication
        inputs = self._mqtt_state_inputs() if foreign_report else None
        if foreign_report and inputs is not None and previous is not None:
            current = self.hass.states.get(self.entity_id)
            if current is previous[0] and current.last_reported == previous[1] and inputs == previous[2]:
                return

        generation = self._coordinator._dispatch_generation
        self._mqtt_publication = None
        self.async_write_ha_state()
        state = self.hass.states.get(self.entity_id)
        if state is None or generation != self._coordinator._dispatch_generation:
            return

        if not foreign_report:
            # HA retains the same State object for identical writes. If a
            # matching report left that state intact, the old inputs are still
            # sufficient proof for a later foreign report with those inputs.
            inputs = previous[2] if previous is not None and state is previous[0] else self._mqtt_state_inputs()
        if inputs is not None:
            self._mqtt_publication = (state, state.last_reported, inputs)
