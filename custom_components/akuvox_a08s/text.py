"""Plate to simulate."""

from __future__ import annotations

from homeassistant.components.text import RestoreText
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import normalize_plate
from .coordinator import AkuvoxConfigEntry
from .entity import LiveEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AkuvoxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the field."""
    async_add_entities([AkuvoxTestPlate(entry)])


class AkuvoxTestPlate(LiveEntity, RestoreText):
    """Used by the button that simulates a camera."""

    _attr_translation_key = "test_plate"
    _attr_native_max = 12
    _attr_native_value = ""

    def __init__(self, entry: AkuvoxConfigEntry) -> None:
        """Bind."""
        super().__init__(entry, "test_plate")

    async def async_added_to_hass(self) -> None:
        """Restore the last value."""
        await super().async_added_to_hass()
        if (old := await self.async_get_last_text_data()) and old.native_value:
            self._attr_native_value = old.native_value
        self.runtime.live.test_plate = self._attr_native_value or ""

    async def async_set_value(self, value: str) -> None:
        """Keep the plate, in the form the device compares."""
        self._attr_native_value = normalize_plate(value)
        self.runtime.live.test_plate = self._attr_native_value
        self.async_write_ha_state()
