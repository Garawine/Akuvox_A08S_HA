"""Inputs and connection state."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import AkuvoxConfigEntry
from .entity import LiveEntity, SettingsEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AkuvoxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the sensors."""
    async_add_entities(
        [
            AkuvoxOnline(entry),
            AkuvoxCloud(entry),
            *(AkuvoxInput(entry, x) for x in entry.runtime_data.live.data.inputs),
        ]
    )


class AkuvoxInput(LiveEntity, BinarySensorEntity):
    """A digital input (exit button, door contact...)."""

    _attr_translation_key = "input"

    def __init__(self, entry: AkuvoxConfigEntry, letter: str) -> None:
        """Bind to an input."""
        super().__init__(entry, f"input_{letter.lower()}")
        self._letter = letter
        self._attr_translation_placeholders = {"letter": letter}

    @property
    def is_on(self) -> bool | None:
        """Return the level."""
        return self.coordinator.data.inputs.get(self._letter)


class AkuvoxOnline(LiveEntity, BinarySensorEntity):
    """Whether the device answers."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, entry: AkuvoxConfigEntry) -> None:
        """Bind to the coordinator."""
        super().__init__(entry, "online")

    @property
    def available(self) -> bool:
        """Always meaningful."""
        return True

    @property
    def is_on(self) -> bool:
        """Return the outcome of the last poll."""
        return self.coordinator.last_update_success


class AkuvoxCloud(SettingsEntity, BinarySensorEntity):
    """Whether a cloud account manages the device."""

    _attr_translation_key = "cloud"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, entry: AkuvoxConfigEntry) -> None:
        """Bind to the settings."""
        super().__init__(entry, "cloud")

    @property
    def is_on(self) -> bool:
        """Return the server mode."""
        return self.coordinator.data.info.cloud
