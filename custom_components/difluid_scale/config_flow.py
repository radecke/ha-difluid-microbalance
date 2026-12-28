"""Config flow for the DiFluid Microbalance."""

from __future__ import annotations

from typing import Any, cast

import voluptuous as vol

from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_discovered_service_info,
)
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .const import (
    CONF_PREFERRED_PROXY,
    DOMAIN,
    LOCAL_NAME_PREFIX,
    PREFERRED_PROXY_AUTOMATIC,
    SERVICE_UUID,
)
from .proxy import connectable_scanners


def _is_supported(info: BluetoothServiceInfoBleak) -> bool:
    return SERVICE_UUID in info.service_uuids or (info.name or "").startswith(
        LOCAL_NAME_PREFIX
    )


def _form_schema(schema: dict[Any, Any]) -> Any:
    """Build the data_schema of a form.

    ``vol`` is voluptuous in Home Assistant 2026.5 but probatio in 2026.11,
    where Home Assistant swaps the ``voluptuous`` module for a compatible
    shim at start-up (the installed stubs still show voluptuous). The runtime
    object is the one ``async_show_form`` expects in both versions; only the
    static type differs, so the result is typed ``Any``.
    """
    return cast(Any, vol.Schema(schema))


class DifluidConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for DiFluid Microbalance."""

    VERSION = 1
    # 1.6 (1.0.0b10): the brew features moved to Coffee Assistant (see
    # ``async_migrate_entry``). Options: ``preferred_proxy``; old brew options
    # may still wait there for the import into Coffee Assistant.
    MINOR_VERSION = 6

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> DifluidOptionsFlow:
        """The options: the preferred Bluetooth proxy."""
        return DifluidOptionsFlow()

    def __init__(self) -> None:
        """Initialize the flow."""
        self._discovery_info: BluetoothServiceInfoBleak | None = None
        self._discovered: dict[str, str] = {}

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """Handle a Bluetooth discovery."""
        await self.async_set_unique_id(discovery_info.address)
        self._abort_if_unique_id_configured()
        if not _is_supported(discovery_info):
            return self.async_abort(reason="not_supported")
        self._discovery_info = discovery_info
        self.context["title_placeholders"] = {"name": discovery_info.name}
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm a discovered device."""
        assert self._discovery_info is not None
        name = self._discovery_info.name or self._discovery_info.address
        if user_input is not None:
            return self.async_create_entry(
                title=name, data={CONF_ADDRESS: self._discovery_info.address}
            )
        return self.async_show_form(
            step_id="bluetooth_confirm", description_placeholders={"name": name}
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Let the user pick a discovered scale."""
        if user_input is not None:
            address: str = user_input[CONF_ADDRESS]
            await self.async_set_unique_id(address, raise_on_progress=False)
            self._abort_if_unique_id_configured()
            return self.async_create_entry(
                title=self._discovered.get(address, address),
                data={CONF_ADDRESS: address},
            )

        current = self._async_current_ids(include_ignore=False)
        for info in async_discovered_service_info(self.hass, connectable=True):
            if info.address in current or info.address in self._discovered:
                continue
            if _is_supported(info):
                self._discovered[info.address] = info.name or info.address

        if not self._discovered:
            return self.async_abort(reason="no_devices_found")

        return self.async_show_form(
            step_id="user",
            data_schema=_form_schema(
                {
                    vol.Required(CONF_ADDRESS): vol.In(
                        {
                            addr: f"{name} ({addr})"
                            for addr, name in self._discovered.items()
                        }
                    )
                }
            ),
        )


    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Move this entry to another scale (audit A6: e.g. a replacement).

        Entity and device registry entries are moved to the new address
        (their unique ids carry it), so entity IDs and their history stay."""
        entry = self._get_reconfigure_entry()
        old: str = entry.data[CONF_ADDRESS]
        if user_input is not None:
            address: str = user_input[CONF_ADDRESS]
            if address != old:
                await self.async_set_unique_id(address, raise_on_progress=False)
                self._abort_if_unique_id_configured()
                _async_move_registries(self.hass, entry, old, address)
            return self.async_update_reload_and_abort(
                entry, unique_id=address, data_updates={CONF_ADDRESS: address}
            )
        others = self._async_current_ids(include_ignore=False) - {old}
        found: dict[str, str] = {}
        for info in async_discovered_service_info(self.hass, connectable=True):
            if info.address in others or info.address in found:
                continue
            if _is_supported(info):
                found[info.address] = info.name or info.address
        if not found:
            return self.async_abort(reason="no_devices_found")
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=_form_schema(
                {
                    vol.Required(
                        CONF_ADDRESS, default=old if old in found else vol.UNDEFINED
                    ): vol.In(
                        {addr: f"{name} ({addr})" for addr, name in found.items()}
                    )
                }
            ),
        )


class DifluidOptionsFlow(OptionsFlow):
    """Choose the Bluetooth proxy to connect through.

    No reload: the coordinator reads the option at each connection setup, so a
    change keeps an existing connection."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """The one options step."""
        if user_input is not None:
            # Keep every other option (old brew data waiting for the import).
            options = dict(self.config_entry.options)
            choice: str = user_input[CONF_PREFERRED_PROXY]
            if choice == PREFERRED_PROXY_AUTOMATIC:
                options.pop(CONF_PREFERRED_PROXY, None)
            else:
                options[CONF_PREFERRED_PROXY] = choice
            return self.async_create_entry(data=options)

        current: str = self.config_entry.options.get(
            CONF_PREFERRED_PROXY, PREFERRED_PROXY_AUTOMATIC
        )
        scanners = connectable_scanners(self.hass)
        choices = [
            SelectOptionDict(value=PREFERRED_PROXY_AUTOMATIC, label="Automatic"),
            *(
                SelectOptionDict(value=source, label=name)
                for source, name in sorted(scanners.items(), key=lambda s: s[1])
            ),
        ]
        if current != PREFERRED_PROXY_AUTOMATIC and current not in scanners:
            # A stored proxy that is offline now stays selectable.
            choices.append(
                SelectOptionDict(value=current, label=f"{current} (not available)")
            )
        return self.async_show_form(
            step_id="init",
            data_schema=_form_schema(
                {
                    vol.Required(CONF_PREFERRED_PROXY, default=current): SelectSelector(
                        SelectSelectorConfig(
                            options=choices,
                            mode=SelectSelectorMode.DROPDOWN,
                            translation_key=CONF_PREFERRED_PROXY,
                        )
                    )
                }
            ),
        )


@callback
def _async_move_registries(
    hass: HomeAssistant, entry: ConfigEntry, old: str, new: str
) -> None:
    """Entity unique ids ``<address>_<key>`` and the device's identifier
    and Bluetooth connection follow the new address."""
    ent_reg = er.async_get(hass)
    for ent in er.async_entries_for_config_entry(ent_reg, entry.entry_id):
        prefix = f"{old}_"
        if ent.unique_id.startswith(prefix):
            ent_reg.async_update_entity(
                ent.entity_id, new_unique_id=f"{new}_{ent.unique_id[len(prefix):]}"
            )
    dev_reg = dr.async_get(hass)
    # Not ``async_get_device``: deprecated from HA 2026.11 on.
    for device in dr.async_entries_for_config_entry(dev_reg, entry.entry_id):
        if (DOMAIN, old) not in device.identifiers:
            continue
        dev_reg.async_update_device(
            device.id,
            new_identifiers={(DOMAIN, new)},
            new_connections={(dr.CONNECTION_BLUETOOTH, new)},
        )
