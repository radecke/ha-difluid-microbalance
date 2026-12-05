"""Base entities for the DiFluid Microbalance."""

from __future__ import annotations

from homeassistant.core import callback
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
    """Common device info and availability.

    The entity writes its state on a coordinator update only if what it shows
    changed (``_write_key``). A weight frame that changes nothing for this
    entity thus costs no state write.
    """

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: DifluidCoordinator, description: EntityDescription
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.address}_{description.key}"
        self._attr_device_info = _device_info(coordinator)
        self._last_key: tuple[object, ...] | None = None

    def _write_key(self) -> tuple[object, ...]:
        """What the entity shows now. Override to add state and attributes."""
        return (self.available,)

    async def async_added_to_hass(self) -> None:
        """Remember what the first state write shows."""
        await super().async_added_to_hass()
        self._last_key = self._write_key()

    @callback
    def _handle_coordinator_update(self) -> None:
        """Write the state only when it differs from the last write."""
        key = self._write_key()
        if key == self._last_key:
            return
        self._last_key = key
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Available only while the scale is connected."""
        return self.coordinator.connected
