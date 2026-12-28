"""Connection handling and data push for the DiFluid Microbalance."""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
import logging
import time
from typing import Any

from bleak.backends.device import BLEDevice
from bleak.exc import BleakError
from bluetooth_data_tools import monotonic_time_coarse
from bleak_retry_connector import (
    BleakClientWithServiceCache,
    establish_connection,
)

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from . import proxy
from .const import (
    ADVERTISEMENT_MAX_AGE,
    CHAR_UUID,
    CONF_PREFERRED_PROXY,
    CONNECT_RETRIES,
    CONNECT_RETRY_DELAY,
    DOMAIN,
    PREFERRED_PROXY_WAIT,
    SETUP_COMMAND_GAP,
    SETUP_DELAY,
    STATUS_POLL_INTERVAL,
)
from .provider import DifluidScaleProvider
from .protocol import (
    CMD_AUTO_SEND_ON,
    CMD_GET_FIRMWARE,
    CMD_GET_MODEL,
    CMD_GET_SERIAL,
    CMD_GET_STATUS,
    CMD_INFO_FIRMWARE,
    CMD_INFO_MODEL,
    CMD_SETTINGS_AUTO_DETECT_TIMING,
    CMD_SETTINGS_AUTO_STOP_TIMING,
    CMD_SETTINGS_WEIGHT_UNIT,
    CMD_TIMER_STOP,
    FUNC_INFO,
    DeviceState,
    Frame,
    FrameBuffer,
    SensorData,
    SerialAssembler,
    StatusData,
    build_get_setting,
    build_set_setting,
    is_key_frame,
    parse_info_string,
    parse_key_event,
    parse_sensor,
    parse_setting,
    parse_status,
)

_LOGGER = logging.getLogger(__name__)

INFO_TIMEOUT = 2.0  # seconds per device-info request (best effort)
# A failing frame consumer logs its stack trace at most this often.
ERROR_LOG_INTERVAL = 60.0  # seconds

# Settings read on every connect (Func 1 get requests).
READ_SETTINGS = (
    CMD_SETTINGS_AUTO_DETECT_TIMING,
    CMD_SETTINGS_AUTO_STOP_TIMING,
    CMD_SETTINGS_WEIGHT_UNIT,
)
# Func 1 Cmd 3 (weight unit switch lock) is deliberately not exposed: on
# firmware V320 and V326 neither HA nor the DiFluid app could make the setting
# stick (tested 2026-11-20).

INFO_SERIAL = "serial"
INFO_MODEL = "model"
INFO_FIRMWARE = "firmware"

# Device states that tell a consumer (``on_timer_state``) the timer runs /
# does not run.
# Others (e.g. taring) say nothing about the timer and are ignored.
_TIMER_RUNNING_STATES = {DeviceState.TIMING}
_TIMER_STOPPED_STATES = {
    DeviceState.POWER_DOWN,
    DeviceState.LOW_BATTERY_SHUTDOWN,
    DeviceState.IDLE,
    DeviceState.TIMER_PAUSE,
    DeviceState.AUTO_STOP_TIMING_TRIGGER,
    DeviceState.TIMER_READY,
}
# Stopped states in which the timer is back at 0 (a paused timer cannot be
# continued).
_TIMER_RESET_STATES = {DeviceState.IDLE, DeviceState.TIMER_READY}

type KeyEventListener = Callable[[str], None]
type FrameListener = Callable[[], None]

type DifluidConfigEntry = ConfigEntry[DifluidCoordinator]


# Diagnostics (0.5.0): log raw bytes when the raw weight jumps this much
# (x10 g, i.e. 50 g); hunting a recurring single -197.5 g frame.
WEIGHT_JUMP_LOG_RAW = 500


@dataclass(frozen=True)
class DifluidData:
    """Latest known values from the scale."""

    sensor: SensorData | None = None
    status: StatusData | None = None
    # Func 1 setting cmd -> last reported value (from responses/echoes; the
    # weight unit is also taken from sensor frames).
    settings: dict[int, int] = field(default_factory=dict)


@dataclass
class ConnectionSetup:
    """One connection setup (all attempts), for the log and diagnostics."""

    started: float
    # Source of the preferred proxy (None: Home Assistant chooses).
    preferred: str | None = None
    pin: proxy.Pin | None = None
    # Seconds until the preferred proxy reported the scale.
    waited: float | None = None
    # Seconds waited without such a report.
    gave_up: float | None = None
    fallback: str | None = None
    # (name, source) of the scanner the connection uses.
    used: tuple[str, str] | None = None


@dataclass(frozen=True)
class ConnectionReport:
    """How the last connection setup went."""

    connected: bool
    proxy: str | None
    preferred_configured: bool
    preferred_used: bool
    preferred_wait: float | None
    total: float
    fallback_reason: str | None


class DifluidCoordinator(DataUpdateCoordinator[DifluidData]):
    """Owns the GATT connection and pushes decoded frames to entities.

    The scale is off most of the time: we connect when an advertisement is
    seen and simply wait for the next one after a disconnect.
    """

    config_entry: DifluidConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: DifluidConfigEntry, address: str
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {address}",
            update_interval=None,
        )
        self.address = address
        self.data = DifluidData()
        self._client: BleakClientWithServiceCache | None = None
        self._connect_lock = asyncio.Lock()
        self._buffer = FrameBuffer()
        # Diagnostics (0.5.0): last raw notifications, logged on a weight jump.
        self._recent_payloads: deque[bytes] = deque(maxlen=6)
        self._cancel_poll: CALLBACK_TYPE | None = None
        self._unloading = False
        self._status_event = asyncio.Event()
        self._key_listeners: list[KeyEventListener] = []
        self._frame_listeners: list[FrameListener] = []
        self._serial = SerialAssembler()
        self._info_waiters: dict[str, asyncio.Future[str]] = {}
        self.device_info: dict[str, str] = {}
        self._connecting = False
        # Wakes the wait for the preferred proxy (report heard, shutdown).
        self._wake = asyncio.Event()
        self.last_connection: ConnectionReport | None = None
        # The connection setup in progress.
        self._setup: ConnectionSetup | None = None
        # Scale-provider object (contract 1.0): frames, timer state, commands.
        self.provider = DifluidScaleProvider(self)
        # HA device id the provider is registered under (None: not registered).
        self.provider_device_id: str | None = None
        # Last connection state sent to the provider listeners.
        self._connection_sent = False
        # Data decoded from the notification being handled.
        self._sensor: SensorData | None = None
        self._status: StatusData | None = None
        self._settings: dict[int, int] = {}
        self._changed = False
        # A scale (weight) frame was in the notification being handled.
        self._sensor_frame = False
        # Warned about a weight unit without a gram conversion (audit B8).
        self._unit_warned = False
        # Throttled error logging per handler (_guarded).
        self._error_logged: dict[str, float] = {}
        self._error_repeats: dict[str, int] = {}

    @property
    def unloading(self) -> bool:
        """True once this instance is shutting down (unload, HA stop)."""
        return self._unloading

    @property
    def connected(self) -> bool:
        """Return True while a GATT connection is up."""
        return self._client is not None and self._client.is_connected

    async def _async_update_data(self) -> DifluidData:
        """Push-only coordinator: nothing to fetch."""
        return self.data

    # ------------------------------------------------------------------ setup

    @callback
    def async_start(self) -> CALLBACK_TYPE:
        """Listen for advertisements; return a cancel callback."""
        cancel = bluetooth.async_register_callback(
            self.hass,
            self._async_on_advertisement,
            bluetooth.BluetoothCallbackMatcher(address=self.address, connectable=True),
            bluetooth.BluetoothScanningMode.ACTIVE,
        )
        # Scale may already be on and advertising when HA starts. If HA only
        # remembers an old advertisement, clear it so the next (unchanged)
        # one after power-on reaches the callback.
        if self._advertisement_fresh():
            self._schedule_connect()
        else:
            self._clear_advertisement_history()
        return cancel

    @callback
    def async_listen_ha_stop(self) -> CALLBACK_TYPE:
        """Disconnect on HA stop too (entries are not unloaded then).

        Returns a remover for ``async_on_unload``; safe after the event fired.
        """
        cancel: CALLBACK_TYPE | None = None

        async def _on_stop(_event: Event) -> None:
            nonlocal cancel
            cancel = None
            await self.async_shutdown()

        cancel = self.hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _on_stop)

        @callback
        def _remove() -> None:
            nonlocal cancel
            if cancel is not None:
                cancel()
                cancel = None

        return _remove

    async def async_shutdown(self) -> None:
        """Disconnect cleanly on unload or HA stop."""
        if self._unloading:
            return  # also registered via async_on_unload
        self._unloading = True
        self._wake.set()
        self._stop_poll()
        client, self._client = self._client, None
        if client is not None and client.is_connected:
            try:
                await client.disconnect()
            except BleakError as err:
                _LOGGER.debug("%s: error during disconnect: %s", self.address, err)
        await super().async_shutdown()

    # -------------------------------------------------------------- connection

    @callback
    def _async_on_advertisement(
        self,
        service_info: bluetooth.BluetoothServiceInfoBleak,
        change: bluetooth.BluetoothChange,
    ) -> None:
        """Connect when the scale advertises and we are not connected."""
        _LOGGER.debug(
            "%s: advertisement (rssi %s, connected=%s, connecting=%s)",
            self.address,
            service_info.rssi,
            self.connected,
            self._connecting,
        )
        if self.connected or self._connecting:
            return
        self._schedule_connect()

    @callback
    def _clear_advertisement_history(self) -> None:
        """Let the next advertisement through HA's change detection.

        The scale's advertisement never changes, so HA's Bluetooth manager
        drops it as a duplicate and no callback fires after a quick power
        cycle. Clearing the history makes the next one count as new."""
        bluetooth.async_clear_advertisement_history(self.hass, self.address)

    @callback
    def _advertisement_fresh(self) -> bool:
        """True if the scale advertised within ADVERTISEMENT_MAX_AGE."""
        info = bluetooth.async_last_service_info(
            self.hass, self.address, connectable=True
        )
        return (
            info is not None
            and monotonic_time_coarse() - info.time <= ADVERTISEMENT_MAX_AGE
        )

    @callback
    def _schedule_connect(self) -> None:
        if self._unloading or self._connecting:
            _LOGGER.debug(
                "%s: connect skipped (unloading=%s, connecting=%s)",
                self.address,
                self._unloading,
                self._connecting,
            )
            return
        _LOGGER.debug("%s: connecting", self.address)
        self._connecting = True
        self.config_entry.async_create_background_task(
            self.hass,
            self._async_connect_with_retry(),
            f"{DOMAIN}_connect_{self.address}",
        )

    async def _async_connect_with_retry(self) -> None:
        """Connect; retry a few times, since a failed attempt (e.g. GATT
        error 133 during setup) is not reliably followed by another
        advertisement callback before the scale powers itself off."""
        try:
            setup = self._setup = ConnectionSetup(
                started=proxy.now(),
                preferred=self.config_entry.options.get(CONF_PREFERRED_PROXY),
            )
            if setup.preferred and not await self._async_await_proxy(setup):
                return
            for attempt in range(1 + CONNECT_RETRIES):
                if await self._async_connect():
                    self._report_connection(setup, connected=True)
                    return
                if self._unloading or not self._scale_in_range(setup):
                    break
                if attempt < CONNECT_RETRIES:
                    _LOGGER.debug(
                        "%s: retrying connect in %ss (%s/%s)",
                        self.address,
                        CONNECT_RETRY_DELAY,
                        attempt + 1,
                        CONNECT_RETRIES,
                    )
                    await asyncio.sleep(CONNECT_RETRY_DELAY)
            # Not connected: let the next advertisement trigger a new attempt.
            _LOGGER.debug("%s: not connected, waiting for advertisement", self.address)
            if not self._unloading:
                self._report_connection(setup, connected=False)
                self._clear_advertisement_history()
        finally:
            self._setup = None
            self._connecting = False

    @callback
    def _scale_in_range(self, setup: ConnectionSetup) -> bool:
        """The scale still advertises. With a preferred proxy, Home
        Assistant's history can lag behind a weaker scanner, so every
        scanner's own timestamp counts too."""
        if self._advertisement_fresh():
            return True
        return bool(setup.preferred) and proxy.any_recently_heard(
            self.hass, self.address
        )

    async def _async_await_proxy(self, setup: ConnectionSetup) -> bool:
        """Wait for the preferred proxy. False: give up this setup (unload,
        or the scale is gone); True: connect (pinned or through any path)."""
        assert setup.preferred is not None
        if not proxy.supports_pinning(proxy.client_class()):
            proxy.warn_unsupported("client class without path selection")
            setup.fallback = proxy.REASON_UNSUPPORTED
            return True
        deadline = setup.started + PREFERRED_PROXY_WAIT
        self._wake.clear()
        reason = await proxy.async_wait_for_proxy(
            self.hass,
            setup.preferred,
            self.address,
            deadline,
            self._wake,
            lambda: self._unloading,
        )
        if self._unloading:
            return False
        if reason is None:
            setup.waited = proxy.now() - setup.started
            setup.pin = proxy.Pin(setup.preferred, deadline)
            return True
        setup.fallback = reason
        setup.gave_up = proxy.now() - setup.started
        if reason == proxy.REASON_NOT_HEARD:
            # The whole wait has passed: only a report made during it shows that
            # the scale is still on. One from the start can be exactly
            # ADVERTISEMENT_MAX_AGE old here, which counts as recent elsewhere.
            present = proxy.any_heard_after(self.hass, self.address, setup.started)
        else:
            present = self._scale_in_range(setup)
        if present:
            return True
        # Switched off while waiting: connecting now would only block.
        self._report_connection(setup, connected=False)
        self._clear_advertisement_history()
        return False

    @callback
    def _report_connection(self, setup: ConnectionSetup, *, connected: bool) -> None:
        """One INFO line per connection setup; kept for diagnostics."""
        if self._unloading or (connected and self._client is None):
            return
        used = setup.used if connected else None
        preferred_used = used is not None and used[1] == setup.preferred
        fallback, waited = setup.fallback, setup.waited
        if preferred_used:
            # No fallback, even if the wait ran out and Home Assistant then
            # picked this proxy itself; the time waited stays visible.
            fallback = None
            waited = setup.gave_up if waited is None else waited
        elif setup.pin is not None:
            fallback = setup.pin.reason or (
                proxy.REASON_FAILED if setup.pin.attempted else None
            )
        report = self.last_connection = ConnectionReport(
            connected=connected,
            proxy=used[0] if used else None,
            preferred_configured=setup.preferred is not None,
            preferred_used=preferred_used,
            preferred_wait=None if waited is None else round(waited, 1),
            total=round(proxy.now() - setup.started, 1),
            fallback_reason=fallback,
        )
        _LOGGER.info(
            "%s: %s, proxy: %s, waited for the preferred proxy: %s, "
            "total: %.1f s, fallback: %s",
            self.config_entry.title,
            "connected" if connected else "not connected",
            report.proxy or "unknown",
            "-" if report.preferred_wait is None else f"{report.preferred_wait} s",
            report.total,
            report.fallback_reason or "-",
        )

    async def _async_connect(self) -> bool:
        """Establish the connection and enable auto-send.

        Returns True when connected (or nothing left to do)."""
        async with self._connect_lock:
            if self.connected:
                return True
            if self._unloading:
                return True
            ble_device: BLEDevice | None = bluetooth.async_ble_device_from_address(
                self.hass, self.address, connectable=True
            )
            if ble_device is None:
                _LOGGER.debug("%s: no connectable BLE device", self.address)
                return False
            setup = self._setup
            pin = setup.pin if setup is not None else None
            client_class = BleakClientWithServiceCache
            if pin is not None:
                client_class = proxy.pinned_client_class(
                    proxy.client_class(), self.address, pin
                )
            try:
                client = await establish_connection(
                    client_class,
                    ble_device,
                    ble_device.name or self.address,
                    disconnected_callback=self._on_disconnected,
                    # Retries take the best path known at that moment
                    # (another proxy or adapter), not the first one.
                    ble_device_callback=lambda: (
                        bluetooth.async_ble_device_from_address(
                            self.hass, self.address, connectable=True
                        )
                        or ble_device
                    ),
                )
            except (BleakError, TimeoutError) as err:
                _LOGGER.debug("%s: connect failed: %s", self.address, err)
                return False
            if self._unloading:
                # Unloaded while connecting: nothing of this instance may
                # keep the link or start polling.
                await self._async_drop_client(client)
                return True

            if setup is not None:
                setup.used = proxy.used_scanner(client)
                if pin is not None and not pin.consulted:
                    proxy.warn_unsupported("path selection was not used")
                    pin.reason = proxy.REASON_UNSUPPORTED

            self._client = client
            self._buffer.clear()
            # Typed so the lambdas below are typed calls (mypy --strict).
            setup_steps: tuple[tuple[float, Callable[[], Awaitable[Any]]], ...] = (
                (
                    SETUP_DELAY,
                    lambda: client.start_notify(
                        CHAR_UUID, self._on_notification
                    ),
                ),
                (
                    SETUP_COMMAND_GAP,
                    lambda: client.write_gatt_char(
                        CHAR_UUID, CMD_GET_STATUS, response=True
                    ),
                ),
                (
                    SETUP_COMMAND_GAP,
                    lambda: client.write_gatt_char(
                        CHAR_UUID, CMD_AUTO_SEND_ON, response=True
                    ),
                ),
            )
            try:
                for pause, step in setup_steps:
                    await asyncio.sleep(pause)
                    if self._unloading:
                        if self._client is client:  # pragma: no cover  # async_shutdown detaches the client before any await
                            self._client = None
                        await self._async_drop_client(client)
                        return True
                    await step()
                    if self._unloading:
                        if self._client is client:  # pragma: no cover  # async_shutdown detaches the client before any await
                            self._client = None
                        await self._async_drop_client(client)
                        return True
            except (BleakError, TimeoutError) as err:
                _LOGGER.debug("%s: setup after connect failed: %s", self.address, err)
                self._client = None
                try:
                    await client.disconnect()
                except BleakError:
                    pass
                self.async_update_listeners()
                return False

            _LOGGER.debug("%s: connected", self.address)
            self._start_poll()
            self._emit_connection()
            self.async_update_listeners()
            self.config_entry.async_create_background_task(
                self.hass,
                self._async_after_connect(),
                f"{DOMAIN}_init_{self.address}",
            )
            return True

    async def _async_drop_client(self, client: BleakClientWithServiceCache) -> None:
        """Disconnect a client this instance no longer uses (unloading)."""
        _LOGGER.debug("%s: unloaded while connecting, disconnecting", self.address)
        try:
            await client.disconnect()
        except BleakError as err:
            _LOGGER.debug("%s: error during disconnect: %s", self.address, err)

    async def _async_after_connect(self) -> None:
        """Read settings and device info; best effort, never fatal."""
        for cmd in READ_SETTINGS:
            try:
                await self._async_write(build_get_setting(cmd))
            except HomeAssistantError as err:
                _LOGGER.debug(
                    "%s: reading setting %s failed: %s", self.address, cmd, err
                )
                return
        # Serial and model are read once; the firmware on every connect (it
        # changes with an update over the DiFluid app, audit A3).
        self.device_info.pop(INFO_FIRMWARE, None)
        await self._async_fetch_device_info()

    async def _async_fetch_device_info(self) -> None:
        """Request serial, model and firmware; update the device registry."""
        for key, frame in (
            (INFO_SERIAL, CMD_GET_SERIAL),
            (INFO_MODEL, CMD_GET_MODEL),
            (INFO_FIRMWARE, CMD_GET_FIRMWARE),
        ):
            if key in self.device_info:
                continue
            future: asyncio.Future[str] = self.hass.loop.create_future()
            self._info_waiters[key] = future
            if key == INFO_SERIAL:
                self._serial.reset()
            try:
                await self._async_write(frame)
                self.device_info[key] = await asyncio.wait_for(future, INFO_TIMEOUT)
            except HomeAssistantError as err:
                _LOGGER.debug("%s: %s request failed: %s", self.address, key, err)
                return
            except TimeoutError:
                _LOGGER.debug("%s: no %s response", self.address, key)
            finally:
                self._info_waiters.pop(key, None)
        _LOGGER.debug("%s: device info %s", self.address, self.device_info)
        self._async_update_device_registry()

    @callback
    def _async_update_device_registry(self) -> None:
        if not self.device_info:
            return
        registry = dr.async_get(self.hass)
        devices = dr.async_entries_for_config_entry(
            registry, self.config_entry.entry_id
        )
        if not devices:
            return
        device = devices[0]
        # Any: async_update_device takes differently typed keyword arguments.
        changes: dict[str, Any] = {}
        if (fw := self.device_info.get(INFO_FIRMWARE)) and device.sw_version != fw:
            changes["sw_version"] = fw
        if (sn := self.device_info.get(INFO_SERIAL)) and device.serial_number != sn:
            changes["serial_number"] = sn
        if (model := self.device_info.get(INFO_MODEL)) and device.model_id != model:
            changes["model_id"] = model
        if changes:
            registry.async_update_device(device.id, **changes)

    def _on_disconnected(self, client: BleakClientWithServiceCache) -> None:
        """Bleak disconnect callback (may not run in the event loop)."""
        self.hass.loop.call_soon_threadsafe(self._async_handle_disconnect, client)

    @callback
    def _async_handle_disconnect(self, client: BleakClientWithServiceCache) -> None:
        if self._unloading:
            # Unloaded (bleak reports our own disconnect late): nothing of
            # this instance acts any more.
            if self._client is client:  # pragma: no cover  # async_shutdown detaches the client first
                self._client = None
            return
        if self._client is not client and self._client is not None:
            return  # stale callback from an older connection
        _LOGGER.debug("%s: disconnected", self.address)
        self._client = None
        self._stop_poll()
        self._buffer.clear()
        self._serial.reset()
        self._emit_connection()
        self.async_update_listeners()
        # Reconnect happens on the next advertisement; clear HA's history so
        # an unchanged advertisement (quick power cycle) is not dropped.
        if not self._unloading:
            self._clear_advertisement_history()

    # ------------------------------------------------------------- status poll

    @callback
    def _start_poll(self) -> None:
        self._stop_poll()
        self._cancel_poll = async_track_time_interval(
            self.hass, self._async_poll_status, STATUS_POLL_INTERVAL
        )

    @callback
    def _stop_poll(self) -> None:
        if self._cancel_poll is not None:
            self._cancel_poll()
            self._cancel_poll = None

    async def _async_poll_status(self, _now: datetime) -> None:
        if not self.connected:
            return
        try:
            await self._async_write(CMD_GET_STATUS)
        except HomeAssistantError as err:
            _LOGGER.debug("%s: status poll failed: %s", self.address, err)

    # ------------------------------------------------------------- data in/out

    def _on_notification(self, _char: object, payload: bytearray) -> None:
        """Handle a notification; one packet may hold several frames.

        Every frame and every consumer (provider listeners, entities,
        key listeners) is guarded on its own: an error in one is logged and
        does not drop the rest of the packet.
        """
        if self._unloading:
            return
        self._sensor = self.data.sensor
        self._status = self.data.status
        self._settings = self.data.settings
        self._changed = False
        self._sensor_frame = False
        events: list[str] = []
        self._recent_payloads.append(bytes(payload))
        try:
            frames = self._buffer.feed(bytes(payload))
        except Exception:
            _LOGGER.exception("%s: could not split notification", self.address)
            self._buffer.clear()
            return
        for frame in frames:
            self._guarded(
                f"frame func={frame.func} cmd={frame.cmd}",
                self._handle_frame,
                frame,
                events,
            )
        new_data = DifluidData(
            sensor=self._sensor, status=self._status, settings=self._settings
        )
        if self._changed:
            self._guarded("updating entities", self.async_set_updated_data, new_data)
        else:
            # Keep the tick (not exposed) current without writing state.
            self.data = new_data
            if self._sensor_frame:
                # A frame that changed nothing still tells the throttled
                # sensors that the scale stands still.
                for frame_listener in list(self._frame_listeners):
                    self._guarded("frame listener", frame_listener)
        for event in events:
            _LOGGER.debug("%s: key event %s", self.address, event)
            for listener in list(self._key_listeners):
                self._guarded("key listener", listener, event)

    def _guarded(self, what: str, func: Callable[..., object], *args: object) -> None:
        """Call ``func``; log (not raise) an error.

        Throttled per handler: the full stack trace at most once per
        ERROR_LOG_INTERVAL, repeats in between only as a debug line with a
        count (a failing handler would otherwise log 10 times a second).
        """
        try:
            func(*args)
        except Exception:
            now = monotonic_time_coarse()
            last = self._error_logged.get(what)
            if last is None or now - last >= ERROR_LOG_INTERVAL:
                repeats = self._error_repeats.pop(what, 0)
                self._error_logged[what] = now
                _LOGGER.exception(
                    "%s: error in %s (%s more since the last report)",
                    self.address,
                    what,
                    repeats,
                )
            else:
                self._error_repeats[what] = self._error_repeats.get(what, 0) + 1
                _LOGGER.debug(
                    "%s: error in %s again (%s since the last report)",
                    self.address,
                    what,
                    self._error_repeats[what],
                    exc_info=True,
                )

    def _handle_frame(self, frame: Frame, events: list[str]) -> None:
        """Decode one frame into the pending data of this notification."""
        if (new_sensor := parse_sensor(frame)) is not None:
            self._sensor_frame = True
            sensor = self._sensor
            if (
                sensor is not None
                and abs(new_sensor.weight_raw - sensor.weight_raw) >= WEIGHT_JUMP_LOG_RAW
                and _LOGGER.isEnabledFor(logging.DEBUG)
            ):
                # Debug only (audit A1): placing or lifting a cup does this
                # every brew; it was a WARNING with the address and raw
                # frames for every user.
                _LOGGER.debug(
                    "%s: weight jump %s -> %s (raw), frame data %s, "
                    "recent notifications %s",
                    self.address,
                    sensor.weight_raw,
                    new_sensor.weight_raw,
                    frame.data.hex(),
                    [p.hex() for p in self._recent_payloads],
                )
            if sensor is None or (
                new_sensor.weight_raw,
                new_sensor.flow_raw,
                new_sensor.timer_raw,
                new_sensor.unit,
            ) != (sensor.weight_raw, sensor.flow_raw, sensor.timer_raw, sensor.unit):
                self._changed = True
            self._sensor = new_sensor
            if self._settings.get(CMD_SETTINGS_WEIGHT_UNIT) != new_sensor.unit:
                self._settings = {
                    **self._settings,
                    CMD_SETTINGS_WEIGHT_UNIT: new_sensor.unit,
                }
                self._changed = True
            if (grams := new_sensor.weight_grams) is None:
                self._guarded("weight unit", self._weight_unconvertible)
            else:
                self._unit_warned = False
            # Every frame goes to the provider listeners, also one whose
            # weight did not change or is not convertible to grams (then
            # ``None``, contract 1.0; the hub isolates listener errors).
            self.provider.hub.emit_sample(
                grams,
                new_sensor.flow_rate,
                new_sensor.timer,
                time.monotonic(),
                time.time(),
            )
        elif (new_status := parse_status(frame)) is not None:
            if self._status is None or new_status.raw != self._status.raw:
                self._changed = True
            self._status = new_status
            self._status_event.set()
            self._guarded("timer state", self._emit_timer_state, new_status.state)
        elif (setting := parse_setting(frame)) is not None:
            cmd, value = setting
            if self._settings.get(cmd) != value:
                self._settings = {**self._settings, cmd: value}
                self._changed = True
        elif is_key_frame(frame):
            # App command echoes yield None and are ignored.
            if (event := parse_key_event(frame)) is not None:
                events.append(event)
        elif frame.func == FUNC_INFO:
            self._handle_info_frame(frame)
        else:
            _LOGGER.debug(
                "%s: unknown frame func=%s cmd=%s data=%s",
                self.address,
                frame.func,
                frame.cmd,
                frame.data.hex(),
            )

    @callback
    def _weight_unconvertible(self) -> None:
        """A weight frame in a unit without a gram conversion ("gering"): the
        provider listeners get the sample with ``weight_g=None``. Warned once
        while it lasts, if a consumer is listening."""
        if self._unit_warned:
            return
        self._unit_warned = True
        _LOGGER.log(
            logging.WARNING if len(self.provider.hub) else logging.DEBUG,
            "%s: the scale shows the weight in a unit that cannot be converted "
            "to grams: samples are passed on without a weight until it shows "
            "grams or ounces again",
            self.address,
        )

    # ------------------------------------------------------- provider events

    @callback
    def device_id(self) -> str | None:
        """HA device registry id of this scale (None before it exists)."""
        # Not ``async_get_device``: deprecated from HA 2026.11 on (device
        # identifiers are no longer unique across config entries).
        registry = dr.async_get(self.hass)
        for device in dr.async_entries_for_config_entry(
            registry, self.config_entry.entry_id
        ):
            if (DOMAIN, self.address) in device.identifiers:
                return device.id
        return None

    @callback
    def _emit_timer_state(self, state: int) -> None:
        """Device state -> ``on_timer_state``; states that say nothing about
        the timer (e.g. taring) are not passed on."""
        if state in _TIMER_RUNNING_STATES:
            running = True
        elif state in _TIMER_STOPPED_STATES:
            running = False
        else:
            return
        self.provider.hub.emit_timer_state(
            running, state in _TIMER_RESET_STATES
        )

    @callback
    def _emit_connection(self) -> None:
        """Tell the provider listeners about a change of the link."""
        connected = self.connected
        if connected == self._connection_sent:
            return
        self._connection_sent = connected
        self.provider.hub.emit_connection(connected)

    def _handle_info_frame(self, frame: Frame) -> None:
        """Resolve pending device-info requests from Func 0 responses."""
        key: str | None = None
        value: str | None = None
        if (serial := self._serial.feed(frame)) is not None:
            key, value = INFO_SERIAL, serial
        elif (model := parse_info_string(frame, CMD_INFO_MODEL)) is not None:
            key, value = INFO_MODEL, model
        elif (fw := parse_info_string(frame, CMD_INFO_FIRMWARE)) is not None:
            key, value = INFO_FIRMWARE, fw
        if key is None or value is None:
            return
        future = self._info_waiters.get(key)
        if future is not None and not future.done():
            future.set_result(value)

    @callback
    def async_add_key_listener(self, listener: KeyEventListener) -> CALLBACK_TYPE:
        """Register a callback for physical key events; return unsubscribe."""
        self._key_listeners.append(listener)

        @callback
        def _remove() -> None:
            if listener in self._key_listeners:
                self._key_listeners.remove(listener)

        return _remove

    @callback
    def async_add_frame_listener(self, listener: FrameListener) -> CALLBACK_TYPE:
        """Register a callback for a scale frame that changed no value.

        A frame with a changed value reaches the entities through the normal
        coordinator update. Return unsubscribe.
        """
        self._frame_listeners.append(listener)

        @callback
        def _remove() -> None:
            if listener in self._frame_listeners:
                self._frame_listeners.remove(listener)

        return _remove

    async def async_set_setting(self, cmd: int, value: int) -> None:
        """Write a Func 1 setting; the echo updates ``data.settings``."""
        await self.async_send(build_set_setting(cmd, value))

    async def async_stop_timer(self) -> None:
        """DLink press, then ask for the state so the stop is seen at once
        (a consumer otherwise notices it only by the timer stalling)."""
        await self.async_send(CMD_TIMER_STOP)
        try:
            await self.async_request_status()
        except HomeAssistantError:
            pass  # the stop itself went out; a stalled timer still shows it

    async def async_request_status(self, timeout: float = 2.0) -> int | None:
        """Ask for a fresh status frame and return the device state."""
        self._status_event.clear()
        await self.async_send(CMD_GET_STATUS)
        try:
            await asyncio.wait_for(self._status_event.wait(), timeout)
        except TimeoutError:
            return None
        status = self.data.status
        return status.state if status else None

    async def async_send(self, frame: bytes) -> None:
        """Write a frame."""
        await self._async_write(frame)

    async def _async_write(self, frame: bytes) -> None:
        """Write a frame to the cleartext characteristic."""
        client = self._client
        if client is None or not client.is_connected:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="not_connected"
            )
        try:
            await client.write_gatt_char(CHAR_UUID, frame, response=True)
        except (BleakError, TimeoutError) as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="write_failed",
                translation_placeholders={"error": str(err)},
            ) from err
