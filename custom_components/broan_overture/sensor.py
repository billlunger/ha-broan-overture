"""Sensor entities for Broan-NuTone Overture."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    CONCENTRATION_MICROGRAMS_PER_CUBIC_METER,
    CONCENTRATION_PARTS_PER_MILLION,
    PERCENTAGE,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import BroanOvertureCoordinator


@dataclass(frozen=True, kw_only=True)
class BroanOvertureSensorDescription(SensorEntityDescription):
    """Description for an Overture sensor."""

    source_key: str
    allowed_categories: frozenset[str] | None = None


SENSOR_DESCRIPTIONS: tuple[BroanOvertureSensorDescription, ...] = (
    BroanOvertureSensorDescription(
        key="iaqindex",
        source_key="iaqindex",
        translation_key="indoor_air_quality_index",
        native_unit_of_measurement=None,
        icon="mdi:air-filter",
        state_class=SensorStateClass.MEASUREMENT,
        allowed_categories=frozenset(
            {"HardwiredSensor", "RoomSensor", "WallControl"}
        ),
    ),
    BroanOvertureSensorDescription(
        key="temperature",
        source_key="temperature",
        translation_key="temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        allowed_categories=frozenset(
            {"HardwiredSensor", "RoomSensor", "WallControl"}
        ),
    ),
    BroanOvertureSensorDescription(
        key="humidity",
        source_key="humidity",
        translation_key="humidity",
        device_class=SensorDeviceClass.HUMIDITY,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        allowed_categories=frozenset(
            {"HardwiredSensor", "RoomSensor", "WallControl"}
        ),
    ),
    BroanOvertureSensorDescription(
        key="co2",
        source_key="co2",
        translation_key="carbon_dioxide",
        device_class=SensorDeviceClass.CO2,
        native_unit_of_measurement=CONCENTRATION_PARTS_PER_MILLION,
        state_class=SensorStateClass.MEASUREMENT,
        allowed_categories=frozenset(
            {"HardwiredSensor", "RoomSensor", "WallControl"}
        ),
    ),
    BroanOvertureSensorDescription(
        key="tvoc",
        source_key="tvoc",
        translation_key="total_volatile_organic_compounds",
        device_class=SensorDeviceClass.VOLATILE_ORGANIC_COMPOUNDS,
        native_unit_of_measurement="mg/m3",
        state_class=SensorStateClass.MEASUREMENT,
        allowed_categories=frozenset(
            {"HardwiredSensor", "RoomSensor", "WallControl"}
        ),
    ),
    BroanOvertureSensorDescription(
        key="pm2_5",
        source_key="pm2_5",
        translation_key="pm25",
        device_class=SensorDeviceClass.PM25,
        native_unit_of_measurement=CONCENTRATION_MICROGRAMS_PER_CUBIC_METER,
        state_class=SensorStateClass.MEASUREMENT,
        allowed_categories=frozenset({"HardwiredSensor", "RoomSensor"}),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Overture sensors."""
    coordinator: BroanOvertureCoordinator = hass.data[DOMAIN][entry.entry_id]
    known_unique_ids: set[str] = set()

    def add_current_entities() -> None:
        entities: list[BroanOvertureSensor] = []
        for device_id, device in coordinator.data.get("devices", {}).items():
            for description in SENSOR_DESCRIPTIONS:
                if not _supports_sensor(device, description):
                    continue
                unique_id = f"{device_id}_{description.key}"
                if unique_id in known_unique_ids:
                    continue
                known_unique_ids.add(unique_id)
                entities.append(
                    BroanOvertureSensor(coordinator, device_id, description)
                )
        if entities:
            async_add_entities(entities)

    add_current_entities()
    entry.async_on_unload(coordinator.async_add_listener(add_current_entities))


class BroanOvertureSensor(
    CoordinatorEntity[BroanOvertureCoordinator],
    SensorEntity,
):
    """A Broan-NuTone Overture sensor."""

    _attr_has_entity_name = True

    entity_description: BroanOvertureSensorDescription

    def __init__(
        self,
        coordinator: BroanOvertureCoordinator,
        device_id: str,
        description: BroanOvertureSensorDescription,
    ) -> None:
        super().__init__(coordinator)
        self._device_id = device_id
        self.entity_description = description
        self._attr_unique_id = f"{device_id}_{description.key}"

    @property
    def native_value(self) -> Any:
        """Return the sensor value."""
        return self._device.get(self.entity_description.source_key)

    @property
    def available(self) -> bool:
        """Return if the entity is available."""
        return (
            super().available
            and bool(self._device)
            and self._device.get("isConnected") is not False
        )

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
            "iaq_color": device.get("iaqcolor"),
            "linked_fan": device.get("linkedFan"),
        }

    @property
    def _device(self) -> dict[str, Any]:
        """Return the current device payload."""
        return self.coordinator.data.get("devices", {}).get(self._device_id, {})


def _supports_sensor(
    device: dict[str, Any],
    description: BroanOvertureSensorDescription,
) -> bool:
    """Return whether the device should expose a sensor."""
    if device.get(description.source_key) is None:
        return False
    if description.allowed_categories is None:
        return True
    return device.get("deviceCategory") in description.allowed_categories
