"""Sensors exposing match state."""

from __future__ import annotations

from homeassistant.components.sensor import SensorEntity, SensorEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    ATTR_CONFIDENCE,
    ATTR_DX_CM,
    ATTR_DY_CM,
    ATTR_GOLDEN_UPDATED_AT,
    ATTR_HAS_GOLDEN,
    ATTR_HAS_PREVIOUS_GOLDEN,
    ATTR_ROOM_COUNT,
    ATTR_SESSION_PHASE,
    ATTR_THETA_DEG,
    ATTR_VOICE_STATUS,
    DOMAIN,
)

# Friendly vacuum status labels for attribute rows (German UI).
_MATCH_PROGRESS_LABEL = {
    True: "running",
    False: "idle",
}
from .coordinator import MapMatcherCoordinator

SENSORS: tuple[SensorEntityDescription, ...] = (
    SensorEntityDescription(
        key=ATTR_CONFIDENCE,
        translation_key="match_confidence",
        icon="mdi:vector-polyline",
        native_unit_of_measurement=None,
    ),
    SensorEntityDescription(
        key=ATTR_DX_CM,
        translation_key="transform_dx",
        icon="mdi:arrow-left-right",
        native_unit_of_measurement="cm",
    ),
    SensorEntityDescription(
        key=ATTR_DY_CM,
        translation_key="transform_dy",
        icon="mdi:arrow-up-down",
        native_unit_of_measurement="cm",
    ),
    SensorEntityDescription(
        key=ATTR_THETA_DEG,
        translation_key="transform_theta",
        icon="mdi:rotate-right",
        native_unit_of_measurement="°",
    ),
    SensorEntityDescription(
        key=ATTR_SESSION_PHASE,
        translation_key="session_phase",
        icon="mdi:state-machine",
    ),
    SensorEntityDescription(
        key=ATTR_ROOM_COUNT,
        translation_key="room_count",
        icon="mdi:floor-plan",
    ),
    SensorEntityDescription(
        key=ATTR_HAS_GOLDEN,
        translation_key="has_golden_map",
        icon="mdi:map-check",
    ),
    SensorEntityDescription(
        key=ATTR_HAS_PREVIOUS_GOLDEN,
        translation_key="has_previous_golden",
        icon="mdi:map-clock",
    ),
    SensorEntityDescription(
        key=ATTR_GOLDEN_UPDATED_AT,
        translation_key="golden_updated_at",
        icon="mdi:clock-outline",
    ),
    SensorEntityDescription(
        key=ATTR_VOICE_STATUS,
        translation_key="voice_status",
        icon="mdi:account-voice",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: MapMatcherCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        MapMatcherSensor(coordinator, entry, description) for description in SENSORS
    )


class MapMatcherSensor(CoordinatorEntity[MapMatcherCoordinator], SensorEntity):
    """One metric from the coordinator snapshot."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: MapMatcherCoordinator,
        entry: ConfigEntry,
        description: SensorEntityDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)},
            "name": entry.title,
            "manufacturer": "RobotsSecondBrain",
            "model": "Mi Robot V1 helper",
        }

    @property
    def native_value(self):
        value = self.coordinator.data.get(self.entity_description.key)
        if self.entity_description.key in (ATTR_HAS_GOLDEN, ATTR_HAS_PREVIOUS_GOLDEN):
            return "yes" if value else "no"
        if isinstance(value, float):
            return round(value, 3)
        return value

    @property
    def extra_state_attributes(self):
        """Expose background-match flag / Assist fields on selected sensors."""
        if self.entity_description.key == ATTR_VOICE_STATUS:
            attrs = self.coordinator.data.get("voice_status_attrs") or {}
            # native_value already carries the spoken sentence; drop duplicate key.
            return {k: v for k, v in attrs.items() if k != "voice_status"}
        if self.entity_description.key != ATTR_CONFIDENCE:
            return None
        running = bool(self.coordinator.data.get("match_in_progress"))
        return {
            "match_in_progress": running,
            "hintergrund_match": _MATCH_PROGRESS_LABEL[running],
        }
