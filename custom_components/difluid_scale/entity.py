"""Base entities for the DiFluid Microbalance."""

from __future__ import annotations

from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.entity import EntityDescription
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from homeassistant.config_entries import ConfigEntry

from .const import DOMAIN, MANUFACTURER, MODEL
from .coordinator import DifluidCoordinator


def entry_name(entry: ConfigEntry) -> str:
    """The entry title, unless it is (or contains) the BLE address."""
    address = str(entry.data.get("address", "")).upper()
    if address and address in entry.title.upper():
        return f"DiFluid {MODEL}"
    return entry.title


def _device_info(coordinator: DifluidCoordinator) -> DeviceInfo:
    address = coordinator.address
    return DeviceInfo(
        identifiers={(DOMAIN, address)},
        connections={(CONNECTION_BLUETOOTH, address)},
        manufacturer=MANUFACTURER,
        model=MODEL,
        name=coordinator.config_entry.title,
    )


class DifluidEntity(CoordinatorEntity[DifluidCoordinator]):
    """Common device info and availability."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: DifluidCoordinator, description: EntityDescription
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.address}_{description.key}"
        self._attr_device_info = _device_info(coordinator)

    @property
    def available(self) -> bool:
        """Available only while the scale is connected."""
        return self.coordinator.connected
