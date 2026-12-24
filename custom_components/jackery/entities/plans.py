"""HA entities backed by the device-confirmed plan state."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.components.switch import SwitchEntity
from homeassistant.const import UnitOfPower
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .. import DOMAIN
from ..plans import PlanList, plan_error
from ..protocol.plans import MAX_SCHEDULE_POWER, Schedule

if TYPE_CHECKING:
    from ..sensor import JackeryDataCoordinator


class JackeryPlanEntity(Entity):
    """Watch one family of confirmed plans on the main device."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self,
        coordinator: JackeryDataCoordinator,
        entry_id: str,
        key: str,
        state: PlanList,
        *,
        translation_key: str | None = None,
    ) -> None:
        self._plans = coordinator.plans
        self._state = state
        self._last_presentation: Any = None
        host = coordinator._device_sn or entry_id
        self._attr_unique_id = f"jackery_{host}_{key}"
        self._attr_translation_key = translation_key or key
        self._attr_device_info = {"identifiers": {(DOMAIN, host)}}

    @property
    def available(self) -> bool:
        return self._state.available

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self._state.listen(self._refresh))

    def _presentation(self) -> Any:
        """Return the state shown by this platform, including relevant attributes."""
        raise NotImplementedError

    def _refresh(self) -> None:
        presentation = (self.available, self._presentation())
        if presentation != self._last_presentation:
            self._last_presentation = presentation
            self.async_write_ha_state()


class JackeryLegacyStormSensor(JackeryPlanEntity, SensorEntity):
    """Keep the original entity ID and states for upgrades from csoscd."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["inactive", "active"]
    _attr_icon = "mdi:weather-lightning"

    def __init__(self, coordinator: JackeryDataCoordinator, entry_id: str) -> None:
        super().__init__(coordinator, entry_id, "storm_warning_active", coordinator.plans.storm)

    @property
    def available(self) -> bool:
        return self._plans.storm_enabled is not None

    @property
    def native_value(self) -> str | None:
        enabled = self._plans.storm_enabled
        return None if enabled is None else "active" if enabled else "inactive"

    def _presentation(self) -> str | None:
        return self.native_value


class JackeryStormSwitch(JackeryPlanEntity, SwitchEntity):
    """The device's Storm Warning master setting."""

    _attr_icon = "mdi:weather-lightning"

    def __init__(self, coordinator: JackeryDataCoordinator, entry_id: str) -> None:
        super().__init__(
            coordinator,
            entry_id,
            "switch_wps",
            coordinator.plans.storm,
            translation_key="storm_warning",
        )

    @property
    def available(self) -> bool:
        return super().available and self.is_on is not None

    @property
    def is_on(self) -> bool | None:
        return self._plans.storm_enabled

    def _presentation(self) -> bool | None:
        return self.is_on

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._plans.async_set_storm_enabled(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._plans.async_set_storm_enabled(False)


class JackeryScheduleEntity(JackeryPlanEntity):
    """One stable entity per confirmed schedule ID, scoped to the SolarVault."""

    def __init__(
        self,
        coordinator: JackeryDataCoordinator,
        entry_id: str,
        plan: Schedule,
        suffix: str,
    ) -> None:
        self.plan_id = plan.id
        self._attr_translation_placeholders = {"time": self._label(plan)}
        super().__init__(
            coordinator,
            entry_id,
            f"schedule_{plan.id}_{suffix}",
            coordinator.plans.schedules,
            translation_key=f"schedule_{suffix}",
        )

    @staticmethod
    def _label(plan: Schedule) -> str:
        return f"{plan.start:%H:%M}–{plan.end:%H:%M}"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self._plan is None:
            # A second snapshot may have deleted the schedule while HA was
            # still adding its entity. Wait until platform registration returns.
            self.hass.loop.call_soon(self._remove_if_deleted)

    def _remove_if_deleted(self) -> None:
        if self._plan is None and self.registry_entry is not None:
            registry = er.async_get(self.hass)
            if registry.async_get(self.entity_id) == self.registry_entry:
                registry.async_remove(self.entity_id)

    @property
    def _plan(self) -> Schedule | None:
        return self._plans.schedules.plans.get(self.plan_id)

    @property
    def available(self) -> bool:
        return super().available and self._plan is not None and self._plans.custom_mode is True

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"id": self.plan_id}

    def _presentation(self) -> Schedule | None:
        if (plan := self._plan) is not None:
            label = self._label(plan)
            if self._attr_translation_placeholders["time"] != label:
                self._attr_translation_placeholders = {"time": label}
                self.__dict__.pop("name", None)
        return plan


class JackerySchedulePower(JackeryScheduleEntity, NumberEntity):
    _attr_icon = "mdi:transmission-tower"
    _attr_native_min_value = -MAX_SCHEDULE_POWER
    _attr_native_max_value = MAX_SCHEDULE_POWER
    _attr_native_step = 1
    _attr_native_unit_of_measurement = UnitOfPower.WATT
    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator: JackeryDataCoordinator, entry_id: str, plan: Schedule) -> None:
        super().__init__(coordinator, entry_id, plan, "power")

    @property
    def native_value(self) -> int | None:
        plan = self._plan
        return None if plan is None else plan.power

    async def async_set_native_value(self, value: float) -> None:
        if not float(value).is_integer():
            raise plan_error("schedule_invalid_power", max=str(MAX_SCHEDULE_POWER))
        await self._plans.async_save_schedule(
            self.plan_id,
            power=int(value),
            require_existing=True,
            require_custom=True,
        )


class JackeryScheduleSwitch(JackeryScheduleEntity, SwitchEntity):
    _attr_icon = "mdi:calendar-check"

    def __init__(self, coordinator: JackeryDataCoordinator, entry_id: str, plan: Schedule) -> None:
        super().__init__(coordinator, entry_id, plan, "enabled")

    @property
    def is_on(self) -> bool | None:
        plan = self._plan
        return None if plan is None else plan.enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._plans.async_save_schedule(
            self.plan_id,
            enabled=True,
            require_existing=True,
            require_custom=True,
        )

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._plans.async_save_schedule(
            self.plan_id,
            enabled=False,
            require_existing=True,
            require_custom=True,
        )


def add_when_supported(
    state: PlanList,
    add_entities: AddEntitiesCallback,
    create: Callable[[], list[Entity]],
) -> Callable[[], None]:
    """Add a platform's static plan entities on the first valid list."""
    added = False

    def sync() -> None:
        nonlocal added
        if state.supported and not added:
            added = True
            add_entities(create())

    return state.listen(sync)


def follow_schedules(
    coordinator: JackeryDataCoordinator,
    entry_id: str,
    platform: str,
    suffix: str,
    create: Callable[[Schedule], JackeryScheduleEntity],
    add_entities: AddEntitiesCallback,
) -> Callable[[], None]:
    """Reconcile per-plan entities only from a new complete device snapshot."""
    state = coordinator.plans.schedules
    host = coordinator._device_sn or entry_id
    prefix = f"jackery_{host}_schedule_"
    registered: set[str] = set()
    revision = 0

    def sync() -> None:
        nonlocal registered, revision
        if revision == state.revision:
            return
        revision = state.revision
        wanted = {f"{prefix}{plan.id}_{suffix}": plan for plan in state.plans.values()}
        registry = er.async_get(coordinator.hass)
        for row in er.async_entries_for_config_entry(registry, entry_id):
            if (
                row.platform == DOMAIN
                and row.domain == platform
                and row.unique_id.startswith(prefix)
                and row.unique_id.endswith(f"_{suffix}")
                and row.unique_id not in wanted
            ):
                registry.async_remove(row.entity_id)
        if new_entities := [create(plan) for uid, plan in wanted.items() if uid not in registered]:
            add_entities(new_entities)
        registered = set(wanted)

    return state.listen(sync)
