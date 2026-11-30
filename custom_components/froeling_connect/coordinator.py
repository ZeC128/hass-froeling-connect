"""Data update coordinator for Fröling Connect."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    api_value,
    ComponentInfo,
    FacilityInfo,
    FroelingApiError,
    FroelingAuthError,
    FroelingConnectClient,
    Param,
    detect_version_from_components,
    format_version,
    nxg_value_types_for,
    parse_version,
)
from .const import DEFAULT_UPDATE_INTERVAL_SECONDS, DOMAIN, FACILITY_GENERATION_NXG, LOGGER

type FroelingConnectConfigEntry = ConfigEntry[FroelingConnectDataUpdateCoordinator]


@dataclass
class FroelingConnectData:
    """All parameters read from all facilities, keyed by (facility_id, component_id, param_id)."""

    params: dict[tuple[int, str, str], Param] = field(default_factory=dict)


class FroelingConnectDataUpdateCoordinator(DataUpdateCoordinator[FroelingConnectData]):
    """Fetches every facility/component/parameter on a fixed interval."""

    config_entry: FroelingConnectConfigEntry

    def __init__(self, hass: HomeAssistant, entry: FroelingConnectConfigEntry) -> None:
        super().__init__(
            hass,
            LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=DEFAULT_UPDATE_INTERVAL_SECONDS),
        )
        self.client = FroelingConnectClient(
            async_get_clientsession(hass),
            entry.data[CONF_USERNAME],
            entry.data[CONF_PASSWORD],
        )
        self.facilities: dict[int, FacilityInfo] = {}
        self.component_device_info: dict[tuple[int, str], DeviceInfo] = {}
        self.component_names: dict[tuple[int, str], str] = {}
        # Controller software version per facility (NXG only), e.g. "v1.2.1".
        self.software_versions: dict[int, str | None] = {}

    async def _async_update_data(self) -> FroelingConnectData:
        try:
            facilities = await self.client.get_facilities()
        except FroelingAuthError as err:
            raise ConfigEntryAuthFailed from err
        except FroelingApiError as err:
            raise UpdateFailed(str(err)) from err

        params: dict[tuple[int, str, str], Param] = {}
        device_registry = dr.async_get(self.hass)

        for facility in facilities:
            self.facilities[facility.facility_id] = facility

            status_params: list[Param] = []
            software_version: str | None = None
            if facility.generation == FACILITY_GENERATION_NXG:
                try:
                    status = await self.client.get_nxg_facility_status(facility)
                except FroelingAuthError as err:
                    raise ConfigEntryAuthFailed from err
                except FroelingApiError as err:
                    LOGGER.debug("Facility info for %s unavailable: %s", facility.facility_id, err)
                else:
                    status_params = status.params
                    software_version = status.software_version

            try:
                components = await self.client.get_components(facility)
            except FroelingApiError as err:
                raise UpdateFailed(str(err)) from err

            value_types: frozenset[str] | None = None
            if facility.generation == FACILITY_GENERATION_NXG:
                version = parse_version(software_version) or detect_version_from_components(components)
                software_version = format_version(version)
                value_types = nxg_value_types_for(version)
                if self.software_versions.get(facility.facility_id) != software_version:
                    LOGGER.info(
                        "Facility %s runs controller software %s", facility.facility_id, software_version or "unknown"
                    )
            self.software_versions[facility.facility_id] = software_version
            self._register_facility_device(device_registry, facility)

            for param in [*self.client.get_facility_info_params(facility, value_types), *status_params]:
                params[(facility.facility_id, param.component_id, param.param_id)] = param
            self.component_device_info[(facility.facility_id, "facility_info")] = self._facility_device_info(facility)
            self.component_names[(facility.facility_id, "facility_info")] = "Anlageninfo"

            for component in components:
                key = (facility.facility_id, component.component_id)
                self.component_device_info[key] = self._component_device_info(facility, component)
                self.component_names[key] = component.name
                try:
                    component_params = await self.client.get_component_params(facility, component, value_types)
                except FroelingApiError:
                    LOGGER.exception("Failed to fetch parameters for component %s", component.component_id)
                    continue
                for param in component_params:
                    params[(facility.facility_id, param.component_id, param.param_id)] = param

        return FroelingConnectData(params=params)

    async def async_set_param(self, key: tuple[int, str, str], value: float) -> None:
        """Write a value and show it right away; the next poll confirms what the controller took over."""
        facility_id, _component_id, param_id = key
        await self.client.set_parameter(facility_id, param_id, value)
        params = dict(self.data.params)
        params[key] = replace(params[key], value=str(api_value(value)))
        self.async_set_updated_data(FroelingConnectData(params=params))

    def _register_facility_device(self, device_registry: dr.DeviceRegistry, facility: FacilityInfo) -> None:
        device_registry.async_get_or_create(
            config_entry_id=self.config_entry.entry_id,
            identifiers={(DOMAIN, f"facility_{facility.facility_id}")},
            name=facility.name,
            manufacturer="Fröling",
            model=facility.generation,
            sw_version=self.software_versions.get(facility.facility_id),
        )

    def _facility_device_info(self, facility: FacilityInfo) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, f"facility_{facility.facility_id}")},
            name=facility.name,
            manufacturer="Fröling",
            model=facility.generation,
            sw_version=self.software_versions.get(facility.facility_id),
        )

    def _component_device_info(self, facility: FacilityInfo, component: ComponentInfo) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, f"component_{facility.facility_id}_{component.component_id}")},
            name=component.name,
            manufacturer="Fröling",
            model=component.model,
            sw_version=self.software_versions.get(facility.facility_id),
            via_device=(DOMAIN, f"facility_{facility.facility_id}"),
        )
