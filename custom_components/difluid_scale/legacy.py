"""Hand-over of the brew features to Coffee Assistant (DiFluid 1.0.0b10).

DiFluid 1.0.0b9 and 0.7.0 kept brews, the learned stop model, beans, recipes
and the (b) options for the brew features. They are Coffee Assistant's now.
This module only

- removes the old entities from the entity registry (migration 1.5 -> 1.6),
- tells the user, with a repair issue, that Coffee Assistant can import the
  old data, as long as that data exists and was not imported yet,
- after the import (marker written by Coffee Assistant) deletes the old
  stores and options and the repair, and
- unregisters the old Lovelace resource of the brew card.

Stores and options are never touched before the marker exists, so a
downgrade to 1.0.0b9 or an import that has not happened yet loses nothing.
"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.helpers.storage import Store

from .const import (
    DOMAIN,
    IMPORT_MARKER_KEY,
    IMPORT_MARKER_VERSION,
    ISSUE_COFFEE_ASSISTANT_AVAILABLE,
    LEGACY_CARD_URL_PREFIX,
    LEGACY_ENTITY_SUFFIXES,
    LEGACY_OPTION_KEYS,
    LEGACY_STORES,
)
from .entity import entry_name

_LOGGER = logging.getLogger(__name__)


class _ReadOnlyStore(Store[Any]):
    """A store that is only looked at: loading must not migrate or rewrite
    a file written by another version (``Store.async_load`` saves the file
    again when its version differs from the one it was built with)."""

    async def _async_migrate_func(
        self, old_major_version: int, old_minor_version: int, old_data: Any
    ) -> Any:
        return old_data

    async def async_save(self, data: Any) -> None:
        """Never write."""


def issue_id(entry_id: str) -> str:
    """Repair issue id of an entry."""
    return f"{ISSUE_COFFEE_ASSISTANT_AVAILABLE}_{entry_id}"


async def _load(hass: HomeAssistant, key: str, version: int) -> Any:
    try:
        return await _ReadOnlyStore(hass, version, key).async_load()
    except Exception:  # noqa: BLE001 - unreadable/newer file: it exists
        _LOGGER.debug("Store %s could not be read, treated as present", key)
        return {}


async def async_import_done(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """True once Coffee Assistant wrote its import marker for this entry."""
    data = await _load(
        hass, IMPORT_MARKER_KEY.format(entry.entry_id), IMPORT_MARKER_VERSION
    )
    return isinstance(data, dict) and data.get("imported") is True


async def async_has_legacy_data(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """True if a brew store exists or the entry still holds (b) options."""
    if any(key in entry.options for key in LEGACY_OPTION_KEYS):
        return True
    for key, version in LEGACY_STORES:
        if await _load(hass, key.format(entry.entry_id), version) is not None:
            return True
    return False


@callback
def async_remove_assistant_entities(hass: HomeAssistant, entry: ConfigEntry) -> int:
    """Remove the entities of the brew features from the entity registry
    (unique id ``<address>_<suffix>``, by platform). Returns the count."""
    registry = er.async_get(hass)
    prefix = f"{entry.data[CONF_ADDRESS]}_"
    removed = 0
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        suffixes = LEGACY_ENTITY_SUFFIXES.get(entity.domain, ())
        if entity.platform != DOMAIN or not entity.unique_id.startswith(prefix):
            continue
        if entity.unique_id[len(prefix) :] in suffixes:
            registry.async_remove(entity.entity_id)
            removed += 1
    return removed


@callback
def _create_issue(hass: HomeAssistant, entry: ConfigEntry) -> None:
    ir.async_create_issue(
        hass,
        DOMAIN,
        issue_id(entry.entry_id),
        is_fixable=False,
        is_persistent=True,
        severity=ir.IssueSeverity.WARNING,
        translation_key=ISSUE_COFFEE_ASSISTANT_AVAILABLE,
        translation_placeholders={"name": entry_name(entry)},
    )


@callback
def async_delete_issue(hass: HomeAssistant, entry_id: str) -> None:
    """Delete the repair issue of an entry."""
    ir.async_delete_issue(hass, DOMAIN, issue_id(entry_id))


async def async_sync_import_state(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Every setup and the migration; idempotent.

    - marker present: delete the old stores, strip the (b) options once,
      delete the repair (the marker itself stays);
    - no marker, old data present: keep the repair;
    - no old data (fresh install): no repair.
    """
    if await async_import_done(hass, entry):
        for key, version in LEGACY_STORES:
            await Store(hass, version, key.format(entry.entry_id)).async_remove()
        stale = [k for k in LEGACY_OPTION_KEYS if k in entry.options]
        if stale:
            hass.config_entries.async_update_entry(
                entry,
                options={
                    k: v for k, v in entry.options.items() if k not in stale
                },
            )
        async_delete_issue(hass, entry.entry_id)
    elif await async_has_legacy_data(hass, entry):
        _create_issue(hass, entry)
    else:
        async_delete_issue(hass, entry.entry_id)


async def async_remove_entry_data(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """The entry is removed: the repair, the old stores (as in 1.0.0b9) and
    the import marker go with it."""
    async_delete_issue(hass, entry.entry_id)
    for key, version in LEGACY_STORES:
        await Store(hass, version, key.format(entry.entry_id)).async_remove()
    await Store(
        hass, IMPORT_MARKER_VERSION, IMPORT_MARKER_KEY.format(entry.entry_id)
    ).async_remove()


async def async_remove_legacy_resource(hass: HomeAssistant) -> None:
    """Unregister the brew card's old Lovelace resource ``/difluid_scale/...``
    (the card is served by Coffee Assistant now). Never raises: Lovelace may
    not be loaded or be in YAML mode (nothing to delete then)."""
    try:
        lovelace: Any = hass.data.get("lovelace")
        if lovelace is None:
            return
        if isinstance(lovelace, dict):  # older Home Assistant
            mode = lovelace.get("mode")
            resources = lovelace.get("resources")
        else:
            mode = getattr(lovelace, "resource_mode", getattr(lovelace, "mode", None))
            resources = getattr(lovelace, "resources", None)
        if mode != "storage" or resources is None:
            return
        if not getattr(resources, "loaded", True):
            await resources.async_load()
            resources.loaded = True
        for item in list(resources.async_items()):
            url: str = item.get("url", "")
            if url.startswith(LEGACY_CARD_URL_PREFIX):
                await resources.async_delete_item(item["id"])
                _LOGGER.info("Removed the old Lovelace resource %s", url)
    except Exception:  # noqa: BLE001 - never break setup over a resource
        _LOGGER.warning(
            "Could not remove the old Lovelace resource of the brew card; "
            "remove /%s/... under Settings > Dashboards > Resources",
            DOMAIN,
            exc_info=True,
        )
