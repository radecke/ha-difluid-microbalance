"""The scale-provider object of a DiFluid Microbalance (contract 1.0).

A consumer such as Coffee Assistant finds it in ``hass.data["scale_providers"]``
under the HA device id of the scale (see ``scale_provider.py``). Without a
consumer nothing here does any work beyond an empty listener list.
"""

from __future__ import annotations

from collections.abc import Callable
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .protocol import CMD_SETTINGS_AUTO_STOP_TIMING, CMD_TARE
from .scale_provider import (
    CONTRACT_VERSION,
    DATA_PROVIDERS,
    SIGNAL_ANY_REGISTERED,
    SIGNAL_ANY_UNREGISTERED,
    SIGNAL_PROVIDER_REGISTERED,
    SIGNAL_PROVIDER_UNREGISTERED,
    Capabilities,
    ProviderEventHub,
)

if TYPE_CHECKING:
    from .coordinator import DifluidCoordinator

_LOGGER = logging.getLogger(__name__)


class DifluidScaleProvider:
    """Exposes the coordinator's frames, timer state and commands."""

    contract_version = CONTRACT_VERSION

    def __init__(self, coordinator: DifluidCoordinator) -> None:
        """Initialize with the coordinator that owns the BLE link."""
        self._coordinator = coordinator
        self.hub = ProviderEventHub()

    @property
    def capabilities(self) -> Capabilities:
        """Fixed capabilities of the DiFluid; ``auto_stop_timing`` is the
        scale's own setting as last reported (None until it was read)."""
        value = self._coordinator.data.settings.get(CMD_SETTINGS_AUTO_STOP_TIMING)
        return Capabilities(
            timer_count=True,
            timer_state=True,
            tare=True,
            flow=True,
            auto_stop_timing=None if value is None else value == 1,
        )

    @property
    def connected(self) -> bool:
        """True while the GATT link is up (extra to the contract: a consumer
        that starts later reads the current state here)."""
        return self._coordinator.connected

    def add_listener(self, listener: Any) -> Callable[[], None]:
        """Subscribe a listener; returns an idempotent unsubscribe callable."""
        return self.hub.add_listener(listener)

    async def async_stop_timer(self) -> None:
        """DLink press, then ask for the state (see the coordinator)."""
        await self._coordinator.async_stop_timer()

    async def async_request_timer_state(self) -> None:
        """Ask for a status frame; it is answered through ``on_timer_state``."""
        await self._coordinator.async_request_status()

    async def async_tare(self) -> None:
        """Power key click = tare."""
        await self._coordinator.async_send(CMD_TARE)


@callback
def async_register_provider(
    hass: HomeAssistant, device_id: str, provider: DifluidScaleProvider
) -> None:
    """Store the provider for the device and announce it."""
    hass.data.setdefault(DATA_PROVIDERS, {})[device_id] = provider
    async_dispatcher_send(hass, SIGNAL_PROVIDER_REGISTERED.format(device_id), device_id)
    async_dispatcher_send(hass, SIGNAL_ANY_REGISTERED, device_id)
    _LOGGER.debug("Scale provider registered for device %s", device_id)


@callback
def async_unregister_provider(hass: HomeAssistant, device_id: str) -> None:
    """Contract order: clear the listeners, remove the entry, send signals."""
    providers: dict[str, Any] = hass.data.get(DATA_PROVIDERS, {})
    provider = providers.get(device_id)
    if provider is None:
        return
    provider.hub.clear()
    providers.pop(device_id, None)
    async_dispatcher_send(
        hass, SIGNAL_PROVIDER_UNREGISTERED.format(device_id), device_id
    )
    async_dispatcher_send(hass, SIGNAL_ANY_UNREGISTERED, device_id)
    _LOGGER.debug("Scale provider unregistered for device %s", device_id)
