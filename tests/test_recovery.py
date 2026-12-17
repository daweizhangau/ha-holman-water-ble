"""Regression tests for connection-recovery behaviour."""

from __future__ import annotations

import asyncio
import tempfile
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.holman_water_ble import coordinator as coord_mod
from custom_components.holman_water_ble.coordinator import HolmanWaterCoordinator
from custom_components.holman_water_ble.holman_ble import HolmanBLE
from custom_components.holman_water_ble.models import DeviceConfig, DeviceInfo

MAC = "AA:BB:CC:DD:EE:FF"


@pytest.fixture
def coordinator():
    device = MagicMock()
    device.address = MAC
    with tempfile.TemporaryDirectory() as tmp:
        coord = HolmanWaterCoordinator(
            ble_device=device,
            device_config=DeviceConfig("BX1", "BX1", 1, False),
            hass_config_dir=tmp,
        )
        coord._passcode_store.set(MAC, 1234)
        yield coord


def _client(**overrides):
    client = MagicMock()
    client.connect = AsyncMock(return_value=True)
    client.disconnect = AsyncMock()
    client.authenticate = AsyncMock(return_value=True)
    client.clear_schedules = AsyncMock(return_value=True)
    client.set_current_time = AsyncMock(return_value=True)
    client.read_device_info = AsyncMock(return_value=DeviceInfo())
    client.stop_watering = AsyncMock(return_value=True)
    for k, v in overrides.items():
        setattr(client, k, v)
    return client


@pytest.mark.asyncio
@patch("custom_components.holman_water_ble.coordinator.HolmanBLE")
async def test_changing_poll_interval_keeps_coordinator_working(cls, coordinator):
    """Changing the poll interval used to set the shutdown flag permanently."""
    cls.return_value = _client()
    coordinator.start_polling()
    coordinator.set_poll_interval_hours(2)
    await asyncio.sleep(0)

    assert coordinator._shutdown is False
    assert coordinator._poll_task is not None and not coordinator._poll_task.done()
    assert await coordinator.read_diagnostics() is not None

    await coordinator.async_shutdown()