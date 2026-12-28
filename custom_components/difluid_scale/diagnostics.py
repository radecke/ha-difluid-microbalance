"""Diagnostics for the DiFluid Microbalance (BLE address redacted)."""

from __future__ import annotations

from dataclasses import asdict
import re
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant

from .coordinator import INFO_SERIAL, DifluidConfigEntry, DifluidCoordinator
from .entity import entry_name
from .legacy import async_has_legacy_data, async_import_done

TO_REDACT = {CONF_ADDRESS, INFO_SERIAL}
REDACTED = "**REDACTED**"
# Scanner names often carry the scanner's Bluetooth address.
_ADDRESS = re.compile(r"(?:[0-9A-F]{2}[:-]){5}[0-9A-F]{2}", re.IGNORECASE)


def _last_connection(coordinator: DifluidCoordinator) -> dict[str, Any] | None:
    if (report := coordinator.last_connection) is None:
        return None
    result = asdict(report)
    if report.proxy is not None:
        result["proxy"] = _ADDRESS.sub(REDACTED, report.proxy)
    return result


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: DifluidConfigEntry
) -> dict[str, Any]:
    """Entry, device and scale-provider state."""
    coordinator = entry.runtime_data
    provider = coordinator.provider
    caps = provider.capabilities
    status = coordinator.data.status
    return {
        "entry": {
            # The fallback title of a manual setup is the BLE address.
            "title": entry.title if entry_name(entry) == entry.title else REDACTED,
            "data": async_redact_data(dict(entry.data), TO_REDACT),
        },
        "device": {
            "info": async_redact_data(dict(coordinator.device_info), TO_REDACT),
            "connected": coordinator.connected,
            "status": None
            if status is None
            else {
                "state": status.state_name,
                "battery": status.battery,
                "charging": status.charging,
            },
            "settings": {str(k): v for k, v in coordinator.data.settings.items()},
        },
        "last_connection": _last_connection(coordinator),
        "scale_provider": {
            "contract_version": provider.contract_version,
            "registered_device": coordinator.provider_device_id is not None,
            "listeners": len(provider.hub),
            "capabilities": {
                "timer_count": caps.timer_count,
                "timer_state": caps.timer_state,
                "tare": caps.tare,
                "flow": caps.flow,
                "auto_stop_timing": caps.auto_stop_timing,
            },
        },
        # Coffee Assistant import (the old brew data stays until imported).
        "coffee_assistant_import": {
            "imported": await async_import_done(hass, entry),
            "old_data_present": await async_has_legacy_data(hass, entry),
        },
    }
