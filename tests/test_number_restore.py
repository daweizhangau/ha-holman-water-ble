"""Tests for restoring number entity values after a restart (issue #4)."""

from __future__ import annotations

import json
import os
import tempfile
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.components.number import RestoreNumber

from custom_components.holman_water_ble.coordinator import HolmanWaterCoordinator
from custom_components.holman_water_ble.models import DeviceConfig
from custom_components.holman_water_ble.number import (
    HolmanPollInterval,
    HolmanWateringDuration,
)

MAC = "AA:BB:CC:DD:EE:FF"


@pytest.fixture
def coordinator():
    with tempfile.TemporaryDirectory() as tmp:
        yield HolmanWaterCoordinator(
            ble_device=MagicMock(address=MAC),
            device_config=DeviceConfig("BX1", "BX1", 1, False),
            hass_config_dir=tmp,
        )


def _entry():
    return SimpleNamespace(entry_id="entry1")


async def _add(entity, last_value):
    last = None if last_value is None else SimpleNamespace(native_value=last_value)
    with patch.object(
        RestoreNumber, "async_added_to_hass", AsyncMock()
    ), patch.object(
        type(entity), "async_get_last_number_data", AsyncMock(return_value=last)
    ):
        await entity.async_added_to_hass()


@pytest.mark.asyncio
async def test_duration_restored_into_coordinator(coordinator):
    entity = HolmanWateringDuration(coordinator, _entry(), 1)
    await _add(entity, 45.0)

    assert entity.native_value == 45.0
    assert coordinator.get_watering_duration(1) == 45


@pytest.mark.asyncio
async def test_duration_without_saved_state_keeps_default(coordinator):
    entity = HolmanWateringDuration(coordinator, _entry(), 1)
    await _add(entity, None)

    assert coordinator.get_watering_duration(1) == 10


@pytest.mark.asyncio
async def test_duration_restored_value_is_clamped(coordinator):
    entity = HolmanWateringDuration(coordinator, _entry(), 1)
    await _add(entity, 9999.0)

    assert coordinator.get_watering_duration(1) == 1439


@pytest.mark.asyncio
async def test_poll_interval_restored_into_coordinator(coordinator):
    entity = HolmanPollInterval(coordinator, _entry())
    await _add(entity, 12.0)

    assert entity.native_value == 12.0
    assert coordinator.poll_interval_hours == 12


def test_passcodes_can_be_loaded_later():
    """HA defers the passcode file read to an executor (no blocking I/O)."""
    with tempfile.TemporaryDirectory() as tmp:
        with open(os.path.join(tmp, "holman_water_ble_passcodes.json"), "w") as f:
            json.dump({MAC: 1234}, f)
        coord = HolmanWaterCoordinator(
            ble_device=MagicMock(address=MAC),
            device_config=DeviceConfig("BX1", "BX1", 1, False),
            hass_config_dir=tmp,
            load_passcodes=False,
        )
        assert coord.has_passcode() is False
        coord.load_passcodes()
        assert coord.has_passcode() is True
