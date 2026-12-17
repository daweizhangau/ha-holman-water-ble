"""Coordinator for Holman Water BLE device operations.

Manages the lifecycle of BLE connections and coordinates operations
across multiple entity platforms.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional

from bleak.backends.device import BLEDevice

from .const import (
    DEFAULT_POLL_INTERVAL_HOURS,
    DEFAULT_WATERING_DURATION_MINUTES,
    DOMAIN,
    OPERATION_TIMEOUT,
    PASSCODE_FILENAME,
    RECOVERY_BACKOFF_BASE_SECONDS,
    RECOVERY_BACKOFF_MAX_SECONDS,
    WATERING_COMPLETION_MARGIN_SECONDS,
)
from .holman_ble import HolmanBLE
from .models import DeviceConfig, DeviceInfo, PasscodeStore

_LOGGER = logging.getLogger(__name__)


class HolmanWaterCoordinator:
    """Coordinator for a single Holman Water BLE device.

    Handles connection lifecycle, passcode management, watering timers,
    periodic health checks, and dispatching operations to the BLE client.
    """

    def __init__(
        self,
        ble_device: BLEDevice,
        device_config: DeviceConfig,
        hass_config_dir: str,
        ble_device_callback: Optional[Callable[[], Optional[BLEDevice]]] = None,
        load_passcodes: bool = True,
    ) -> None:
        """Initialize the coordinator.

        Args:
            ble_device: The BLE device to manage.
            device_config: Device configuration (model, zones, etc.).
            hass_config_dir: Path to the HA config directory for passcode storage.
            ble_device_callback: Optional callable returning the freshest
                BLEDevice for this address (from HA's Bluetooth manager).
                BLEDevice objects go stale when the adapter/proxy that sees
                the device changes, so we re-resolve before every connect.
            load_passcodes: Load stored passcodes now. Home Assistant passes
                False and calls load_passcodes() in an executor instead,
                because file I/O must not block the event loop.
        """
        self._ble_device = ble_device
        self._ble_device_callback = ble_device_callback
        # Recovery backoff state (see RECOVERY_BACKOFF_* in const.py)
        self._consecutive_failures: int = 0
        self._next_retry_at: float = 0.0  # time.monotonic() timestamp
        self._recovery_task: Optional[asyncio.Task] = None
        self._device_config = device_config
        self._passcode_store = PasscodeStore()
        self._passcode_file = os.path.join(hass_config_dir, PASSCODE_FILENAME)
        self._client: Optional[HolmanBLE] = None
        self._lock = asyncio.Lock()
        self._watering_durations: dict[int, int] = {}
        self._device_info: Optional[DeviceInfo] = None
        self._available: bool = True
        self._poll_interval_hours: float = DEFAULT_POLL_INTERVAL_HOURS
        self._poll_task: Optional[asyncio.Task] = None
        self._shutdown: bool = False
        self._background_tasks: set[asyncio.Task] = set()

        # Watering timers: zone -> asyncio.Task handle
        self._watering_timers: dict[int, asyncio.Task] = {}
        # Watering end times: zone -> datetime
        self._watering_end_times: dict[int, datetime] = {}
        # Callbacks to notify entities of state changes
        self._state_update_callbacks: list[Callable] = []

        # Initialize default durations
        for zone in range(1, device_config.total_zones + 1):
            self._watering_durations[zone] = DEFAULT_WATERING_DURATION_MINUTES

        if load_passcodes:
            self.load_passcodes()

    @property
    def ble_device(self) -> BLEDevice:
        """Get the BLE device."""
        return self._ble_device

    @property
    def device_config(self) -> DeviceConfig:
        """Get the device configuration."""
        return self._device_config

    @property
    def device_info(self) -> Optional[DeviceInfo]:
        """Get the last known device info."""
        return self._device_info

    @property
    def mac_address(self) -> str:
        """Get the device MAC address."""
        return self._ble_device.address

    @property
    def available(self) -> bool:
        """Whether the device is considered available (paired + reachable)."""
        return self._available and self.has_passcode()

    @property
    def paired(self) -> bool:
        """Whether the device has a stored passcode (is paired)."""
        return self.has_passcode()

    @property
    def poll_interval_hours(self) -> float:
        """Get the periodic poll interval in hours."""
        return self._poll_interval_hours

    def set_poll_interval_hours(self, hours: float) -> None:
        """Set the periodic poll interval and restart the task.

        Args:
            hours: Interval in hours (1-24).
        """
        self._poll_interval_hours = hours
        self._restart_poll_task()

    def is_watering(self, zone: int) -> bool:
        """Check if a zone is currently watering.

        Args:
            zone: 1-based zone number.

        Returns:
            True if the watering timer is still active.
        """
        return zone in self._watering_timers

    def get_watering_end_time(self, zone: int) -> Optional[datetime]:
        """Get the expected end time for a zone's watering.

        Args:
            zone: 1-based zone number.

        Returns:
            Expected end time, or None if not watering.
        """
        return self._watering_end_times.get(zone)

    def get_watering_duration(self, zone: int) -> int:
        """Get the watering duration for a zone.

        Args:
            zone: 1-based zone number.

        Returns:
            Duration in minutes.
        """
        return self._watering_durations.get(zone, DEFAULT_WATERING_DURATION_MINUTES)

    def set_watering_duration(self, zone: int, duration: int) -> None:
        """Set the watering duration for a zone.

        Args:
            zone: 1-based zone number.
            duration: Duration in minutes.
        """
        self._watering_durations[zone] = duration

    def has_passcode(self) -> bool:
        """Check if a passcode is stored for this device."""
        return self._passcode_store.has(self.mac_address)

    def register_state_update_callback(self, callback: Callable) -> None:
        """Register a callback to be called when entity state may have changed.

        Args:
            callback: A callable with no arguments.
        """
        self._state_update_callbacks.append(callback)

    def unregister_state_update_callback(self, callback: Callable) -> None:
        """Unregister a previously registered callback.

        Args:
            callback: The callback to remove.
        """
        self._state_update_callbacks.remove(callback)

    def _notify_state_update(self) -> None:
        """Notify all registered callbacks of a state change."""
        for cb in self._state_update_callbacks:
            try:
                cb()
            except Exception as exc:
                _LOGGER.warning("State callback error: %s", exc)

    def start_polling(self) -> None:
        """Start the periodic health check poll loop."""
        if self._shutdown:
            return
        if self._poll_task is not None and not self._poll_task.done():
            return
        self._poll_task = asyncio.create_task(self._poll_loop())
        _LOGGER.debug(
            "Polling started for %s (interval=%dh)",
            self.mac_address,
            self._poll_interval_hours,
        )

    async def async_shutdown(self) -> None:
        """Stop all activity. Called when the config entry is unloaded."""
        self._shutdown = True
        await self._cancel_all_background_tasks()
        await self.stop_polling()
        self.cancel_all_watering_timers()

    async def stop_polling(self) -> None:
        """Stop the periodic health check poll loop.

        Note: this must NOT set the shutdown flag. It is also used when the
        poll interval changes; setting shutdown here previously made every
        later operation a no-op until Home Assistant was restarted.
        """
        if self._poll_task is not None:
            self._poll_task.cancel()
            try:
                await self._poll_task
            except asyncio.CancelledError:
                pass
            self._poll_task = None
            _LOGGER.debug("Polling stopped for %s", self.mac_address)

    def _restart_poll_task(self) -> None:
        """Restart the poll loop with the current interval."""
        was_running = self._poll_task is not None and not self._poll_task.done()
        if was_running:
            self._poll_task.cancel()
            self._poll_task = None
            self.start_polling()

    async def _poll_loop(self) -> None:
        """Periodic health check loop.

        Connects to the device every N hours, reads diagnostics,
        and updates availability.
        """
        interval = lambda: self._poll_interval_hours * 3600  # noqa: E731
        while not self._shutdown:
            # While unavailable, retry on the backoff schedule (sooner than
            # the poll interval) so we recover once the device is reachable.
            if self._available:
                delay = interval()
            else:
                delay = min(
                    max(self._next_retry_at - time.monotonic(), 0.0), interval()
                )
            try:
                await asyncio.sleep(delay)
            except asyncio.CancelledError:
                return

            if not self.has_passcode():
                continue
            # An advertisement-triggered attempt may be running, or may have
            # failed meanwhile and pushed the next retry further out.
            if self._recovery_task is not None and not self._recovery_task.done():
                continue
            if not self._available and time.monotonic() + 1 < self._next_retry_at:
                continue

            _LOGGER.debug("Running periodic health check for %s", self.mac_address)
            try:
                await self._run_health_check()
            except asyncio.CancelledError:
                return

    async def _run_health_check(self) -> None:
        """Read diagnostics and update availability and backoff state."""
        try:
            info = await self.read_diagnostics()
        except asyncio.CancelledError:
            raise
        except Exception:
            # Never let one unexpected error kill the poll loop for good.
            _LOGGER.exception("Health check error for %s", self.mac_address)
            info = None

        if info is None and not self._shutdown:
            self._record_health_check_failure()

    def _record_health_check_failure(self) -> None:
        """Mark unavailable and push the next retry out exponentially."""
        self._consecutive_failures += 1
        delay = min(
            RECOVERY_BACKOFF_BASE_SECONDS * 2 ** (self._consecutive_failures - 1),
            RECOVERY_BACKOFF_MAX_SECONDS,
        )
        self._next_retry_at = time.monotonic() + delay
        log = _LOGGER.warning if self._available else _LOGGER.debug
        log(
            "Health check failed for %s (%d in a row), marking unavailable; "
            "next retry in %ds",
            self.mac_address,
            self._consecutive_failures,
            delay,
        )
        self._set_available(False)

    def _reset_backoff(self) -> None:
        """Clear backoff state after a successful exchange with the device."""
        self._consecutive_failures = 0
        self._next_retry_at = 0.0

    def _set_available(self, available: bool) -> None:
        """Update availability and notify entities if it changed."""
        if available == self._available:
            return
        if available:
            _LOGGER.info("Device %s is back online", self.mac_address)
        self._available = available
        self._notify_state_update()

    def handle_advertisement(self, ble_device: BLEDevice) -> None:
        """Handle a BLE advertisement for this device from HA's Bluetooth stack.

        Keeps the BLEDevice fresh and, if the device is currently marked
        unavailable, triggers a recovery health check right away instead of
        waiting for the next poll.
        """
        self._ble_device = ble_device
        if self._shutdown or self._available or not self.has_passcode():
            return
        if self._lock.locked():
            return
        if self._recovery_task is not None and not self._recovery_task.done():
            return
        # Respect the same backoff as the poll loop: a device that keeps
        # advertising but can't be connected to must not cause a connection
        # attempt on every advertisement.
        if time.monotonic() < self._next_retry_at:
            return
        _LOGGER.debug(
            "Device %s advertised while unavailable, attempting recovery",
            self.mac_address,
        )
        self._recovery_task = asyncio.create_task(self._run_health_check())
        self.track_background_task(self._recovery_task)

    async def first_pair(self) -> bool:
        """Perform first-time pairing with the device.

        Connects, generates a passcode, writes it to the device,
        and saves it to the passcode store.

        Returns:
            True if pairing was successful.
        """
        async with self._lock:
            client = await self._create_client()
            if client is None:
                return False

            try:
                passcode = HolmanBLE.generate_passcode()
                async with asyncio.timeout(OPERATION_TIMEOUT):
                    paired = await client.pair(passcode)
                if not paired:
                    _LOGGER.error("Failed to write passcode during pairing")
                    return False

                self._passcode_store.set(self.mac_address, passcode)
                await self._async_save_passcodes()
                _LOGGER.info(
                    "Device %s paired with passcode %d",
                    self.mac_address,
                    passcode,
                )
                self._notify_state_update()
                return True
            except TimeoutError:
                _LOGGER.warning("Timed out pairing with %s", self.mac_address)
                return False
            finally:
                await client.disconnect()

    async def read_diagnostics(self) -> Optional[DeviceInfo]:
        """Read device diagnostics.

        Connects, authenticates, reads device info, and disconnects.

        Returns:
            DeviceInfo if successful, None otherwise.
        """
        if self._shutdown:
            return None

        async def _read(client: HolmanBLE) -> Optional[DeviceInfo]:
            info = await client.read_device_info()
            if info is not None:
                self._device_info = info
            return info

        result = await self._operate(_read)
        if result is not None:
            self._reset_backoff()
            if not self._available:
                _LOGGER.info("Device %s is back online", self.mac_address)
            self._available = True
            self._notify_state_update()
        return result

    async def start_watering(self, zone: int) -> bool:
        """Start watering for a specific zone.

        Connects, authenticates, sends the watering start command,
        and starts a timer to auto-stop after the duration.

        Args:
            zone: 1-based zone number.

        Returns:
            True if successful.
        """
        # Cancel any existing timer for this zone
        self._cancel_watering_timer(zone)

        duration = self.get_watering_duration(zone)

        async def _start(client: HolmanBLE) -> bool:
            return await client.start_watering(zone, duration)

        result = await self._operate(_start, skip_housekeeping=True)
        if result:
            self._watering_end_times[zone] = datetime.now(timezone.utc) + timedelta(
                minutes=duration, seconds=WATERING_COMPLETION_MARGIN_SECONDS
            )
            self._watering_timers[zone] = asyncio.create_task(
                self._watering_timer(zone, duration)
            )
            # Update device info directly — we know watering started
            if self._device_info is not None:
                self._device_info.is_watering = True
            self._notify_state_update()
        return result if isinstance(result, bool) else False

    async def stop_watering(self, zone: int) -> bool:
        """Stop watering for a specific zone.

        Cancels the watering timer and sends the stop command.

        Args:
            zone: 1-based zone number.

        Returns:
            True if successful.
        """
        # Cancel the timer regardless of BLE success
        self._cancel_watering_timer(zone)

        async def _stop(client: HolmanBLE) -> bool:
            return await client.stop_watering(zone)

        result = await self._operate(_stop, skip_housekeeping=True)
        if result:
            if self._device_info is not None:
                self._device_info.is_watering = False
            self._notify_state_update()
        return result if isinstance(result, bool) else False

    async def _watering_timer(self, zone: int, duration_minutes: int) -> None:
        """Background task that waits for watering to complete and updates state.

        Args:
            zone: 1-based zone number.
            duration_minutes: The watering duration in minutes.
        """
        try:
            # Wait for the duration plus a margin
            wait_seconds = duration_minutes * 60 + WATERING_COMPLETION_MARGIN_SECONDS
            await asyncio.sleep(wait_seconds)

            # If shutting down, don't try to reconnect
            if self._shutdown:
                return

            # Deregister ourselves before talking to the device: stop_watering()
            # below cancels whatever timer is registered for this zone, which
            # used to be *this* task, so the forced stop was never sent.
            if self._watering_timers.get(zone) is asyncio.current_task():
                self._watering_timers.pop(zone, None)

            # Verify the device has stopped watering
            info = await self.read_diagnostics()

            # A new watering run may have been started for this zone while we
            # were talking to the device; leave that one alone.
            if zone in self._watering_timers:
                return

            if info is not None:
                if info.is_watering:
                    _LOGGER.debug(
                        "Device still watering after timer for zone %d, forcing stop",
                        zone,
                    )
                    await self.stop_watering(zone)
                else:
                    _LOGGER.debug("Watering completed for zone %d", zone)
            else:
                _LOGGER.debug(
                    "Could not verify watering status for zone %d", zone
                )

            if zone not in self._watering_timers:
                self._watering_end_times.pop(zone, None)
            self._notify_state_update()
        except asyncio.CancelledError:
            if self._watering_timers.get(zone) is asyncio.current_task():
                self._watering_timers.pop(zone, None)
                self._watering_end_times.pop(zone, None)
            raise

    def _cancel_watering_timer(self, zone: int) -> None:
        """Cancel a watering timer for a zone if one exists.

        Args:
            zone: 1-based zone number.
        """
        task = self._watering_timers.pop(zone, None)
        if task is not None and not task.done():
            task.cancel()
        self._watering_end_times.pop(zone, None)

    def cancel_all_watering_timers(self) -> None:
        """Cancel all watering timers. Called on shutdown."""
        for zone in list(self._watering_timers.keys()):
            self._cancel_watering_timer(zone)

    async def unpair(self) -> bool:
        """Unpair the device by clearing the passcode.

        Connects, writes passcode=0, removes the stored passcode,
        and marks the device as unpaired. All entities become unavailable
        except the pair button.

        Returns:
            True if successful.
        """
        async def _unpair(client: HolmanBLE) -> bool:
            return await client.unpair()

        result = await self._operate(_unpair)
        if result:
            self._passcode_store.delete(self.mac_address)
            await self._async_save_passcodes()
            self._available = False
            self.cancel_all_watering_timers()
            _LOGGER.info("Device %s unpaired", self.mac_address)
            self._notify_state_update()
        return isinstance(result, bool) and result

    async def re_pair(self) -> bool:
        """Re-pair an unpaired device.

        Connects, generates a new passcode, writes it to the device,
        saves it, and marks the device as paired again.

        Returns:
            True if successful.
        """
        async with self._lock:
            client = await self._create_client()
            if client is None:
                return False

            try:
                passcode = HolmanBLE.generate_passcode()
                async with asyncio.timeout(OPERATION_TIMEOUT):
                    paired = await client.pair(passcode)
                if not paired:
                    _LOGGER.error("Failed to write passcode during re-pairing")
                    return False

                self._passcode_store.set(self.mac_address, passcode)
                await self._async_save_passcodes()
                self._available = True
                _LOGGER.info(
                    "Device %s re-paired with passcode %d",
                    self.mac_address,
                    passcode,
                )

                # Refresh diagnostics
                async with asyncio.timeout(OPERATION_TIMEOUT):
                    info = await client.read_device_info()
                if info is not None:
                    self._device_info = info

                self._notify_state_update()
                return True
            except TimeoutError:
                _LOGGER.warning("Timed out re-pairing with %s", self.mac_address)
                return self.has_passcode()
            finally:
                await client.disconnect()

    async def _operate(self, operation: Callable, skip_housekeeping: bool = False) -> Any:
        """Execute an operation within a connect-authenticate-disconnect cycle.

        Args:
            operation: Async callable that takes a HolmanBLE client and returns a result.
            skip_housekeeping: If True, skip clearing schedules and setting time.
                Used for watering operations where these writes could interfere.

        Returns:
            The result of the operation, or None if connection/auth failed.
        """
        async with self._lock:
            client = await self._create_client()
            if client is None:
                return None

            try:
                # Bound the whole cycle: a GATT call that never returns would
                # otherwise hold the lock forever and block every later
                # operation (including the health check that should recover).
                async with asyncio.timeout(OPERATION_TIMEOUT):
                    return await self._authenticated_operation(
                        client, operation, skip_housekeeping
                    )
            except TimeoutError:
                _LOGGER.warning(
                    "Operation on %s timed out after %ss",
                    self.mac_address,
                    OPERATION_TIMEOUT,
                )
                return None
            except Exception:
                _LOGGER.exception("Operation on %s failed", self.mac_address)
                return None
            finally:
                await client.disconnect()

    async def _authenticated_operation(
        self, client: HolmanBLE, operation: Callable, skip_housekeeping: bool
    ) -> Any:
        """Authenticate, run housekeeping, then run the operation."""
        # Authenticate if we have a passcode
        if self.has_passcode():
            passcode = self._passcode_store.get(self.mac_address)
            if passcode is not None:
                if not await client.authenticate(passcode):
                    _LOGGER.error(
                        "Authentication failed for %s",
                        self.mac_address,
                    )
                    return None

        # Clear schedules and set time (best-effort, skip for watering)
        if not skip_housekeeping:
            try:
                await client.clear_schedules(self._device_config.total_zones)
            except Exception:
                _LOGGER.debug("Failed to clear schedules (non-fatal)")

            try:
                await client.set_current_time()
            except Exception:
                _LOGGER.debug("Failed to set time (non-fatal)")

        # Execute the actual operation
        return await operation(client)

    async def _create_client(self) -> Optional[HolmanBLE]:
        """Create and connect a BLE client.

        Returns:
            Connected HolmanBLE client, or None if connection failed or shutting down.
        """
        if self._shutdown:
            _LOGGER.debug("Shutdown in progress, not connecting to %s", self.mac_address)
            return None

        # Re-resolve the BLEDevice: the cached one may point at an adapter or
        # proxy that no longer sees the device.
        fresh = self._resolve_ble_device()
        if fresh is not None:
            self._ble_device = fresh

        client = HolmanBLE(self._ble_device, ble_device_callback=self._ble_device_for_retry)
        if not await client.connect():
            _LOGGER.warning("Failed to connect to %s", self.mac_address)
            return None
        return client

    def _resolve_ble_device(self) -> Optional[BLEDevice]:
        """Return the freshest BLEDevice from the callback, if any."""
        if self._ble_device_callback is None:
            return None
        try:
            return self._ble_device_callback()
        except Exception as exc:
            _LOGGER.debug("BLE device lookup failed for %s: %s", self.mac_address, exc)
            return None

    def _ble_device_for_retry(self) -> BLEDevice:
        """Callback for bleak-retry-connector between connection attempts."""
        fresh = self._resolve_ble_device()
        if fresh is not None:
            self._ble_device = fresh
        return self._ble_device

    def track_background_task(self, task: asyncio.Task) -> None:
        """Track a background task for cancellation on shutdown."""
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)

    async def _cancel_all_background_tasks(self) -> None:
        """Cancel all tracked background tasks."""
        for task in self._background_tasks:
            task.cancel()
        if self._background_tasks:
            await asyncio.gather(*self._background_tasks, return_exceptions=True)
        self._background_tasks.clear()

    async def _async_save_passcodes(self) -> None:
        """Save passcodes without blocking the event loop."""
        await asyncio.get_running_loop().run_in_executor(None, self._save_passcodes)

    def load_passcodes(self) -> None:
        """Load passcodes from the JSON file."""
        try:
            if os.path.exists(self._passcode_file):
                with open(self._passcode_file) as f:
                    data = json.load(f)
                for mac, code in data.items():
                    self._passcode_store.set(mac, code)
                _LOGGER.debug("Loaded %d passcodes", len(data))
        except Exception as exc:
            _LOGGER.error("Failed to load passcodes: %s", exc)

    def _save_passcodes(self) -> None:
        """Save passcodes to the JSON file."""
        try:
            data = dict(self._passcode_store.passcodes)
            with open(self._passcode_file, "w") as f:
                json.dump(data, f, indent=2)
            _LOGGER.debug("Saved %d passcodes", len(data))
        except Exception as exc:
            _LOGGER.error("Failed to save passcodes: %s", exc)
