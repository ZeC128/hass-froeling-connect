"""Number platform for Fröling Connect: editable numeric values (GEN_3200), e.g. the heating curve."""

from __future__ import annotations

from homeassistant.components.number import NumberDeviceClass, NumberEntity, NumberMode
from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import FroelingApiError, FroelingAuthError, is_writable_number, number_enabled_by_default
from .const import ATTRIBUTION
from .coordinator import FroelingConnectConfigEntry, FroelingConnectDataUpdateCoordinator
from .sensor import UNIT_MAP


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FroelingConnectConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Add a number entity for every editable numeric value."""
    coordinator = entry.runtime_data
    async_add_entities(
        FroelingConnectNumber(coordinator, key)
        for key, param in coordinator.data.params.items()
        if is_writable_number(param)
    )


class FroelingConnectNumber(CoordinatorEntity[FroelingConnectDataUpdateCoordinator], NumberEntity):
    """An editable Fröling Connect value. The sensor of the same value stays untouched."""

    _attr_attribution = ATTRIBUTION
    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = NumberMode.BOX
    _attr_native_step = 1

    def __init__(self, coordinator: FroelingConnectDataUpdateCoordinator, key: tuple[int, str, str]) -> None:
        super().__init__(coordinator, context=key)
        self._key = key
        facility_id, component_id, _param_id = key

        param = coordinator.data.params[key]
        self._attr_unique_id = f"{facility_id}_{component_id}_{param.param_id}"
        self._attr_name = param.display_text or param.name
        self._attr_device_info = coordinator.component_device_info.get((facility_id, component_id))
        self._attr_entity_registry_enabled_default = number_enabled_by_default(param)
        self._attr_native_min_value = param.min_value
        self._attr_native_max_value = param.max_value
        if param.unit in UNIT_MAP:
            sensor_class, self._attr_native_unit_of_measurement = UNIT_MAP[param.unit]
            if sensor_class is SensorDeviceClass.TEMPERATURE:
                self._attr_device_class = NumberDeviceClass.TEMPERATURE
        elif param.unit:
            self._attr_native_unit_of_measurement = param.unit
        self._update_value()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._update_value()
        self.async_write_ha_state()

    def _update_value(self) -> None:
        param = self.coordinator.data.params.get(self._key)
        if param is None or not is_writable_number(param):
            self._attr_available = False
            return
        self._attr_available = True
        try:
            self._attr_native_value = float(param.value)
        except (TypeError, ValueError):
            self._attr_native_value = None

    async def async_set_native_value(self, value: float) -> None:
        """Send the new value to the controller."""
        try:
            await self.coordinator.async_set_param(self._key, value)
        except (FroelingApiError, FroelingAuthError) as err:
            raise HomeAssistantError(f"Fröling Connect: Wert konnte nicht gesetzt werden: {err}") from err
