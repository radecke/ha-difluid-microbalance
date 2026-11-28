"""The DiFluid Microbalance integration (the scale; brew features are in
Coffee Assistant since 1.0.0b10)."""

from __future__ import annotations

import logging

from homeassistant.const import CONF_ADDRESS, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN
from .coordinator import DifluidConfigEntry, DifluidCoordinator
from .legacy import (
    async_remove_assistant_entities,
    async_remove_entry_data,
    async_remove_legacy_resource,
    async_sync_import_state,
)
from .provider import async_register_provider, async_unregister_provider

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.EVENT,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Unregister the old brew card resource once Home Assistant is up."""

    async def _remove_resource(_hass: HomeAssistant) -> None:
        await async_remove_legacy_resource(hass)

    async_at_started(hass, _remove_resource)
    return True


async def async_migrate_entry(hass: HomeAssistant, entry: DifluidConfigEntry) -> bool:
    """1.x -> 1.6 (1.0.0b10): the brew features moved to Coffee Assistant.

    The entities of the brew features leave the entity registry. Stores and
    options are left as they are until Coffee Assistant has imported them
    (``legacy.py``), whatever minor version the entry had: 1.1 to 1.5 (0.7.0
    wrote 1.4, 1.0.0b9 wrote 1.5) only changed how those options and stores
    are laid out, which is Coffee Assistant's business now. A newer major
    version is refused (downgrade)."""
    if entry.version > 1:
        return False
    if entry.minor_version < 6:
        removed = async_remove_assistant_entities(hass, entry)
        _LOGGER.debug("%s: %s brew entities removed", entry.title, removed)
        hass.config_entries.async_update_entry(entry, minor_version=6)
        await async_sync_import_state(hass, entry)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: DifluidConfigEntry) -> bool:
    """Set up a DiFluid Microbalance from a config entry."""
    address: str = entry.data[CONF_ADDRESS]
    coordinator = DifluidCoordinator(hass, entry, address)
    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await async_sync_import_state(hass, entry)
    # The device exists now (the entities created it).
    if (device_id := coordinator.device_id()) is not None:
        coordinator.provider_device_id = device_id
        async_register_provider(hass, device_id, coordinator.provider)
    else:  # pragma: no cover - the platforms above always create it
        _LOGGER.warning("%s: no device, no scale provider registered", address)
    entry.async_on_unload(coordinator.async_listen_ha_stop())
    # Start listening only after entities exist so the first connect is seen.
    entry.async_on_unload(coordinator.async_start())
    return True


async def async_unload_entry(hass: HomeAssistant, entry: DifluidConfigEntry) -> bool:
    """Unload a config entry and disconnect from the scale."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        coordinator = entry.runtime_data
        if coordinator.provider_device_id is not None:
            async_unregister_provider(hass, coordinator.provider_device_id)
            coordinator.provider_device_id = None
        await coordinator.async_shutdown()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: DifluidConfigEntry) -> None:
    """Delete the repair issue, the old stores and the import marker."""
    await async_remove_entry_data(hass, entry)
