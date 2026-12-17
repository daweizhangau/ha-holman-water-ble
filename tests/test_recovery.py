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


@pytest.mark.asyncio
@patch("custom_components.holman_water_ble.coordinator.HolmanBLE")
async def test_hung_operation_times_out_and_releases_lock(cls, coordinator):
    """A GATT call that never returns must not hold the lock forever."""

    async def hang():
        await asyncio.sleep(3600)

    client = _client(read_device_info=AsyncMock(side_effect=hang))
    cls.return_value = client

    with patch.object(coord_mod, "OPERATION_TIMEOUT", 0.05):
        assert await coordinator.read_diagnostics() is None

    assert not coordinator._lock.locked()
    client.disconnect.assert_awaited()


@pytest.mark.asyncio
@patch("custom_components.holman_water_ble.coordinator.HolmanBLE")
async def test_successful_read_restores_availability(cls, coordinator):
    cls.return_value = _client()
    coordinator._available = False
    assert coordinator.available is False

    await coordinator.read_diagnostics()

    assert coordinator.available is True


@pytest.mark.asyncio
@patch("custom_components.holman_water_ble.coordinator.HolmanBLE")
async def test_poll_loop_survives_unexpected_error(cls, coordinator):
    """An unexpected exception used to end the poll loop for good."""
    cls.return_value = _client()
    calls = 0

    async def flaky():
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("boom")
        return DeviceInfo()

    coordinator.read_diagnostics = flaky
    with patch.object(coordinator, "_poll_interval_hours", 0):
        coordinator.start_polling()
        for _ in range(20):
            await asyncio.sleep(0)
            if calls >= 2:
                break

    assert calls >= 2
    assert not coordinator._poll_task.done()
    await coordinator.async_shutdown()


@pytest.mark.asyncio
@patch("custom_components.holman_water_ble.coordinator.HolmanBLE")
async def test_watering_timer_forced_stop_is_sent(cls, coordinator):
    """The timer used to cancel itself before sending the forced stop."""
    client = _client(
        read_device_info=AsyncMock(return_value=DeviceInfo(is_watering=True))
    )
    cls.return_value = client

    with patch.object(coord_mod, "WATERING_COMPLETION_MARGIN_SECONDS", 0):
        task = asyncio.create_task(coordinator._watering_timer(1, 0))
        coordinator._watering_timers[1] = task
        await task

    client.stop_watering.assert_awaited_once_with(1)
    assert coordinator.is_watering(1) is False


@pytest.mark.asyncio
@patch("custom_components.holman_water_ble.holman_ble.establish_connection")
async def test_connect_failure_after_link_tears_down_connection(mock_establish):
    """A half-open connection must be disconnected, not leaked."""
    bleak_client = MagicMock()
    bleak_client.is_connected = True
    type(bleak_client).services = property(
        lambda self: (_ for _ in ()).throw(RuntimeError("no services"))
    )
    bleak_client.disconnect = AsyncMock()
    mock_establish.return_value = bleak_client

    ble = HolmanBLE(MagicMock(address=MAC))
    assert await ble.connect() is False
    bleak_client.disconnect.assert_awaited_once()
    assert ble._client is None