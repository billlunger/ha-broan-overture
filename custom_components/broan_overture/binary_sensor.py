"""Binary sensor entities for Broan-NuTone Overture."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import BroanOvertureCoordinator


@dataclass(frozen=True, kw_only=True)
class BroanOvertureBinarySensorDescription(BinarySensorEntityDescription):
    """Description for an Overture binary sensor."""

    value_fn: Callable[[dict[str, Any]], bool | None]
    supported_fn: Callable[[dict[str, Any]], bool]


BINARY_SENSOR_DESCRIPTIONS: tuple[BroanOvertureBinarySensorDescription, ...] = (
    BroanOvertureBinarySensorDescription(
        key="connected",
        translation_key="connected",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        value_fn=lambda device: device.get("isConnected"),
        supported_fn=lambda device: device.get("isConnected") is not None,
    ),
    BroanOvertureBinarySensorDescription(
        key="bath_fan_running",
        translation_key="bath_fan_running",
        device_class=BinarySensorDeviceClass.RUNNING,
        value_fn=lambda device: _any_numeric_state(
            device.get("bathFanState"),
            device.get("fanRealState"),
        ),
        supported_fn=lambda device: device.get("systemType") == "BathFan"
        or device.get("deviceType") == "BathFanSwitch",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Overture binary sensors."""
    coordinator: BroanOvertureCoordinator = hass.data[DOMAIN][entry.entry_id]
    known_unique_ids: set[str] = set()

    def add_current_entities() -> None:
        entities: list[BroanOvertureBinarySensor] = []
        for device_id, device in coordinator.data.get("devices", {}).items():
            for description in BINARY_SENSOR_DESCRIPTIONS:
                if not description.supported_fn(device):
                    continue
                unique_id = f"{device_id}_{description.key}"
                if unique_id in known_unique_ids:
                    continue
                known_unique_ids.add(unique_id)
                entities.append(
                    BroanOvertureBinarySensor(coordinator, device_id, description)
                )
        if entities:
            async_add_entities(entities)

    add_current_entities()
    entry.async_on_unload(coordinator.async_add_listener(add_current_entities))


class BroanOvertureBinarySensor(
    CoordinatorEntity[BroanOvertureCoordinator],
    BinarySensorEntity,
):
    """A Broan-NuTone Overture binary sensor."""

    _attr_has_entity_name = True

    entity_description: BroanOvertureBinarySensorDescription

    def __init__(
        self,
        coordinator: BroanOvertureCoordinator,
        device_id: str,
        description: BroanOvertureBinarySensorDescription,
    ) -> None:
        super().__init__(coordinator)
        self._device_id = device_id
        self.entity_description = description
        self._attr_unique_id = f"{device_id}_{description.key}"

    @property
    def is_on(self) -> bool | None:
        """Return the binary sensor state."""
        return self.entity_description.value_fn(self._device)

    @property
    def available(self) -> bool:
        """Return if the entity is available."""
        return super().available and bool(self._device)

    @property
    def device_info(self) -> DeviceInfo:
        """Return device information."""
        device = self._device
        return DeviceInfo(
            identifiers={(DOMAIN, self._device_id)},
            manufacturer="Broan-NuTone",
            name=device.get("customDeviceName") or device.get("deviceId"),
            model=device.get("deviceCategory") or device.get("deviceType"),
            sw_version=device.get("fwVersion"),
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return additional state attributes."""
        device = self._device
        return {
            "room_name": device.get("_room_name"),
            "room_type": device.get("_room_type"),
            "device_category": device.get("deviceCategory"),
            "device_type": device.get("deviceType"),
            "fan_real_state": device.get("fanRealState"),
            "fan_cloud_state": device.get("fanCloudState"),
            "cfm_rate_s1": device.get("cfmRateS1"),
        }

    @property
    def _device(self) -> dict[str, Any]:
        """Return the current device payload."""
        return self.coordinator.data.get("devices", {}).get(self._device_id, {})


def _numeric_state(value: Any) -> bool | None:
    """Convert numeric state fields into booleans."""
    if value is None:
        return None
    try:
        return float(value) > 0
    except (TypeError, ValueError):
        return None


def _any_numeric_state(*values: Any) -> bool | None:
    """Return true if any state field is on, false if known fields are off."""
    known_states = [
        state for value in values if (state := _numeric_state(value)) is not None
    ]
    if not known_states:
        return None
    return any(known_states)
