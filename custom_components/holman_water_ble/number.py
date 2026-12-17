"""Number platform for Holman Water BLE watering duration."""

from __future__ import annotations

import logging
from typing import Any, Optional

from homeassistant.components.number import NumberMode, RestoreNumber
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo, EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    DEFAULT_POLL_INTERVAL_HOURS,
    DEFAULT_WATERING_DURATION_MINUTES,
    DOMAIN,
    MANUFACTURER,
    MAX_POLL_INTERVAL_HOURS,
    MAX_WATERING_DURATION_MINUTES,
    MIN_POLL_INTERVAL_HOURS,
    MIN_WATERING_DURATION_MINUTES,
)
from .coordinator import HolmanWaterCoordinator

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up number entities.

    Args:
        hass: Home Assistant instance.
        entry: Config entry.
        async_add_entities: Callback to add entities.
    """
    coordinator: HolmanWaterCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities = []

    for zone in range(1, coordinator.device_config.total_zones + 1):
        entities.append(HolmanWateringDuration(coordinator, entry, zone))

    # Add the poll interval entity
    entities.append(HolmanPollInterval(coordinator, entry))

    async_add_entities(entities)


def _restored_value(
    last: Any, minimum: float, maximum: float
) -> Optional[float]:
    """Return a restored number value clamped to the allowed range."""
    if last is None or last.native_value is None:
        return None
    return float(min(max(last.native_value, minimum), maximum))


class HolmanWateringDuration(RestoreNumber):
    """Representation of a watering duration setting.

    Restores its last value after a restart or reload; the duration only
    lives in the integration (it is sent with each start command).
    """

    def __init__(
        self,
        coordinator: HolmanWaterCoordinator,
        entry: ConfigEntry,
        zone: int,
    ) -> None:
        """Initialize the watering duration number.

        Args:
            coordinator: Device coordinator.
            entry: Config entry.
            zone: 1-based zone number.
        """
        self._coordinator = coordinator
        self._entry = entry
        self._zone = zone
        self._attr_unique_id = f"{entry.entry_id}_duration_{zone}"
        self._attr_name = f"{coordinator.device_config.name} Valve {zone} Duration"
        self._attr_native_min_value = MIN_WATERING_DURATION_MINUTES
        self._attr_native_max_value = MAX_WATERING_DURATION_MINUTES
        self._attr_native_step = 1.0
        self._attr_native_unit_of_measurement = UnitOfTime.MINUTES
        # A 1-1439 slider can't be set precisely; use a number box.
        self._attr_mode = NumberMode.BOX
        self._attr_icon = "mdi:timer-cog-outline"
        self._attr_native_value = float(
            coordinator.get_watering_duration(zone)
        )

    @property
    def available(self) -> bool:
        """Return whether the device is available."""
        return self._coordinator.available

    @property
    def device_info(self) -> DeviceInfo:
        """Return device information."""
        return DeviceInfo(
            identifiers={(DOMAIN, self._coordinator.mac_address)},
            name=self._coordinator.device_config.name,
            manufacturer=MANUFACTURER,
            model=self._coordinator.device_config.model,
        )

    async def async_added_to_hass(self) -> None:
        """Restore the last duration and push it into the coordinator."""
        await super().async_added_to_hass()
        value = _restored_value(
            await self.async_get_last_number_data(),
            MIN_WATERING_DURATION_MINUTES,
            MAX_WATERING_DURATION_MINUTES,
        )
        if value is not None:
            self._coordinator.set_watering_duration(self._zone, int(value))
            self._attr_native_value = value

    async def async_set_native_value(self, value: float) -> None:
        """Set the watering duration.

        Args:
            value: Duration in minutes.
        """
        duration = int(value)
        self._coordinator.set_watering_duration(self._zone, duration)
        self._attr_native_value = value
        self.async_write_ha_state()


class HolmanPollInterval(RestoreNumber):
    """Representation of the periodic health check interval (restored on restart)."""

    def __init__(
        self,
        coordinator: HolmanWaterCoordinator,
        entry: ConfigEntry,
    ) -> None:
        """Initialize the poll interval number.

        Args:
            coordinator: Device coordinator.
            entry: Config entry.
        """
        self._coordinator = coordinator
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_poll_interval"
        self._attr_name = f"{coordinator.device_config.name} Poll Interval"
        self._attr_native_min_value = MIN_POLL_INTERVAL_HOURS
        self._attr_native_max_value = MAX_POLL_INTERVAL_HOURS
        self._attr_native_step = 1.0
        self._attr_native_unit_of_measurement = UnitOfTime.HOURS
        self._attr_mode = NumberMode.SLIDER
        self._attr_icon = "mdi:calendar-sync"
        self._attr_entity_category = EntityCategory.DIAGNOSTIC
        self._attr_native_value = float(
            coordinator.poll_interval_hours
        )

    @property
    def available(self) -> bool:
        """Return whether the device is available."""
        return self._coordinator.available

    @property
    def device_info(self) -> DeviceInfo:
        """Return device information."""
        return DeviceInfo(
            identifiers={(DOMAIN, self._coordinator.mac_address)},
            name=self._coordinator.device_config.name,
            manufacturer=MANUFACTURER,
            model=self._coordinator.device_config.model,
        )

    async def async_added_to_hass(self) -> None:
        """Restore the last poll interval and apply it to the coordinator."""
        await super().async_added_to_hass()
        value = _restored_value(
            await self.async_get_last_number_data(),
            MIN_POLL_INTERVAL_HOURS,
            MAX_POLL_INTERVAL_HOURS,
        )
        if value is not None and value != self._coordinator.poll_interval_hours:
            self._coordinator.set_poll_interval_hours(int(value))
            self._attr_native_value = value

    async def async_set_native_value(self, value: float) -> None:
        """Set the poll interval.

        Args:
            value: Interval in hours.
        """
        hours = int(value)
        self._coordinator.set_poll_interval_hours(hours)
        self._attr_native_value = value
        self.async_write_ha_state()
