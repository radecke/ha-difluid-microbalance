"""Preferred Bluetooth proxy: wait for it, then connect through it.

Home Assistant picks the adapter or proxy itself at the moment it connects
(``HaBleakClientWrapper._async_get_best_available_backend_and_device`` of
habluetooth); the ``BLEDevice`` that is passed in decides nothing. This module
holds every use of habluetooth internals: a subclass of the client class that
overrides that one selection step. Connection slots, the "connecting" state
and the failure counters stay where habluetooth keeps them (``connect`` is not
touched). If an internal is missing, Home Assistant picks as usual and one
warning is logged.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import contextlib
from dataclasses import dataclass
import logging
from typing import Any

import bleak_retry_connector
from bluetooth_data_tools import monotonic_time_coarse

from homeassistant.components import bluetooth
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback

from .const import ADVERTISEMENT_MAX_AGE, PREFERRED_PROXY_CHECK_INTERVAL

_LOGGER = logging.getLogger(__name__)

# Why a connection was not (only) made through the preferred proxy.
REASON_NOT_AVAILABLE = "proxy_not_available"
REASON_NO_SLOT = "no_free_connection_slot"
REASON_CANNOT_CONNECT = "proxy_cannot_connect"
REASON_NOT_HEARD = "scale_not_heard_in_time"
REASON_FAILED = "connect_through_proxy_failed"
REASON_UNSUPPORTED = "not_supported_by_this_home_assistant"
REASON_STOPPED = "stopped"

_SELECT = "_async_get_best_available_backend_and_device"
_BACKEND = "_async_get_backend_for_ble_device"

_warned = False
_warned_listen = False


@dataclass
class Pin:
    """One connection setup through the preferred proxy."""

    source: str
    # ``now()`` up to which repeated attempts go through the proxy; the first
    # one always does.
    until: float
    # The selection step was reached (False after a connect: not supported).
    consulted: bool = False
    # An attempt was started through the proxy.
    attempted: bool = False
    # Why the last selection was not the proxy.
    reason: str | None = None


def now() -> float:
    """The clock of the advertisement timestamps."""
    return float(monotonic_time_coarse())


async def async_tick(wake: asyncio.Event, seconds: float) -> None:
    """Wait until ``wake`` is set, at most ``seconds``."""
    with contextlib.suppress(TimeoutError):
        async with asyncio.timeout(seconds):
            await wake.wait()


def warn_unsupported(detail: object) -> None:
    """Warn once per Home Assistant run."""
    global _warned  # noqa: PLW0603
    if _warned:
        _LOGGER.debug("Preferred Bluetooth proxy not applied: %s", detail)
        return
    _warned = True
    _LOGGER.warning(
        "This version of Home Assistant does not support the preferred Bluetooth "
        "proxy setting; Home Assistant chooses the proxy (%s)",
        detail,
    )


def client_class() -> type[bleak_retry_connector.BleakClientWithServiceCache]:
    """The client class as Home Assistant has replaced it at runtime."""
    return bleak_retry_connector.BleakClientWithServiceCache


def supports_pinning(base: type) -> bool:
    """True if the internals this module overrides and calls exist."""
    return all(callable(getattr(base, name, None)) for name in (_SELECT, _BACKEND))


@callback
def connectable_scanners(hass: HomeAssistant) -> dict[str, str]:
    """``source -> name`` of the scanners that can connect right now."""
    return {
        scanner.source: scanner.name
        for scanner in bluetooth.async_current_scanners(hass)
        if scanner.connectable
    }


def _slots_full(scanner: Any) -> bool:
    allocations = scanner.get_allocations()
    return bool(allocations and allocations.slots > 0 and allocations.free == 0)


@callback
def _blocked(hass: HomeAssistant, source: str) -> str | None:
    """Why the proxy cannot connect at all right now (None: it can)."""
    scanner: Any = bluetooth.async_scanner_by_source(hass, source)
    if scanner is None or not scanner.connectable:
        return REASON_NOT_AVAILABLE
    if _slots_full(scanner):
        return REASON_NO_SLOT
    # A remote proxy says "no" when it is offline or has no free slot; its
    # allocations do not show a full proxy here.
    if scanner.connector is not None and not scanner.connector.can_connect():
        return REASON_CANNOT_CONNECT
    return None


@callback
def _recently_heard(hass: HomeAssistant, source: str, address: str) -> bool:
    """True if this scanner itself reported the address recently."""
    oldest = now() - ADVERTISEMENT_MAX_AGE
    scanner: Any = bluetooth.async_scanner_by_source(hass, source)
    heard = scanner.discovered_device_timestamps.get(address)
    if heard is not None and heard >= oldest:
        return True
    # Local adapters keep no timestamps of their own.
    info = bluetooth.async_last_service_info(hass, address, connectable=True)
    return info is not None and info.source == source and info.time >= oldest


@callback
def _newest_report(hass: HomeAssistant, address: str) -> float:
    """The newest timestamp of any connectable scanner (0.0: none)."""
    try:
        return max(
            (
                device.scanner.discovered_device_timestamps.get(address, 0.0)
                for device in bluetooth.async_scanner_devices_by_address(
                    hass, address, connectable=True
                )
            ),
            default=0.0,
        )
    except Exception as err:  # noqa: BLE001 - internals of a future version
        warn_unsupported(err)
        return 0.0


@callback
def any_recently_heard(hass: HomeAssistant, address: str) -> bool:
    """True if any connectable scanner reported the address recently."""
    return _newest_report(hass, address) >= now() - ADVERTISEMENT_MAX_AGE


@callback
def any_heard_after(hass: HomeAssistant, address: str, after: float) -> bool:
    """True if any connectable scanner reported the address after ``after``."""
    info = bluetooth.async_last_service_info(hass, address, connectable=True)
    # Local adapters keep no timestamps of their own.
    if info is not None and info.time > after:
        return True
    return _newest_report(hass, address) > after


@callback
def _listen(address: str, on_report: Callable[[Any], None]) -> CALLBACK_TYPE | None:
    """Every report of the address by every scanner, also the ones Home
    Assistant discards. None if this habluetooth version has no such hook."""
    global _warned_listen  # noqa: PLW0603
    try:
        # Imported here: a missing name must not break the integration.
        from habluetooth import get_manager  # noqa: PLC0415

        register = getattr(
            get_manager(), "async_register_advertisement_callback", None
        )
        if register is None:
            # Older versions, among them the minimum one: remote proxies keep
            # timestamps, a local adapter may be seen only in HA's history.
            _LOGGER.debug(
                "No per-scanner advertisement callback; using timestamps only"
            )
            return None
        cancel: CALLBACK_TYPE = register(on_report, address)
    except Exception as err:  # noqa: BLE001 - optional, timestamps remain
        if not _warned_listen:
            _warned_listen = True
            _LOGGER.warning(
                "This version of Home Assistant does not report every "
                "advertisement; the preferred Bluetooth proxy may be recognised "
                "later or not at all (%s)",
                err,
            )
        return None
    return cancel


async def async_wait_for_proxy(
    hass: HomeAssistant,
    source: str,
    address: str,
    deadline: float,
    wake: asyncio.Event,
    stopped: Callable[[], bool],
) -> str | None:
    """Wait until the proxy itself reports the address. None: it did;
    otherwise the reason to connect through any path."""
    heard = False

    def _on_report(info: Any) -> None:
        nonlocal heard
        if info.source == source:
            heard = True
            wake.set()

    cancel = _listen(address, _on_report)
    try:
        while not stopped():
            if reason := _blocked(hass, source):
                return reason
            if heard or _recently_heard(hass, source, address):
                return None
            if (remaining := deadline - now()) <= 0:
                return REASON_NOT_HEARD
            await async_tick(wake, min(PREFERRED_PROXY_CHECK_INTERVAL, remaining))
        return REASON_STOPPED
    except Exception as err:  # noqa: BLE001 - internals of a future version
        warn_unsupported(err)
        return REASON_UNSUPPORTED
    finally:
        if cancel is not None:
            cancel()


def _pinned_backend(client: Any, manager: Any, address: str, pin: Pin) -> Any:
    """The backend of the preferred proxy, or None with ``pin.reason``."""
    for device in manager.async_scanner_devices_by_address(address, True):
        if device.scanner.source != pin.source:
            continue
        if _slots_full(device.scanner):
            pin.reason = REASON_NO_SLOT
            return None
        backend = getattr(client, _BACKEND)(manager, device.scanner, device.ble_device)
        if not backend:
            pin.reason = REASON_CANNOT_CONNECT
        return backend or None
    pin.reason = REASON_NOT_AVAILABLE
    return None


def pinned_client_class(
    base: type[bleak_retry_connector.BleakClientWithServiceCache],
    address: str,
    pin: Pin,
) -> type[bleak_retry_connector.BleakClientWithServiceCache]:
    """``base`` with the path selection limited to the preferred proxy: for the
    first attempt, and for repeated ones until ``pin.until``. ``base`` must pass
    :func:`supports_pinning`."""
    original = getattr(base, _SELECT)

    def _select(client: Any, *args: Any, **kwargs: Any) -> Any:
        first, pin.consulted = not pin.consulted, True
        if first or now() < pin.until:
            try:
                backend = _pinned_backend(client, args[0], address, pin)
            except Exception as err:  # noqa: BLE001 - internals of a future version
                warn_unsupported(err)
                pin.reason = REASON_UNSUPPORTED
            else:
                if backend is not None:
                    pin.attempted = True
                    pin.reason = None
                    return backend
        elif pin.attempted:
            pin.reason = REASON_FAILED
        return original(client, *args, **kwargs)

    return type(base.__name__, (base,), {_SELECT: _select})


def used_scanner(client: object) -> tuple[str, str] | None:
    """``(name, source)`` of the scanner a connected client uses, if known."""
    scanner = getattr(client, "_connected_scanner", None)
    name = getattr(scanner, "name", None)
    source = getattr(scanner, "source", None)
    if isinstance(name, str) and isinstance(source, str):
        return name, source
    return None
