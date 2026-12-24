"""Relay timings."""

from __future__ import annotations

from homeassistant.components.number import NumberDeviceClass, NumberEntity
from homeassistant.const import EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import KEY_RELAY
from .coordinator import AkuvoxConfigEntry
from .entity import SettingsEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AkuvoxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the opening time of each relay."""
    runtime = entry.runtime_data
    async_add_entities(
        AkuvoxHoldTime(entry, letter)
        for letter in runtime.live.data.relays
        if runtime.settings.data.config.get(f"{KEY_RELAY}HoldDelay{letter}")
    )


class AkuvoxHoldTime(SettingsEntity, NumberEntity):
    """How long a relay stays energised."""

    _attr_translation_key = "hold_time"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_device_class = NumberDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.SECONDS
    _attr_native_min_value = 1
    _attr_native_max_value = 10
    _attr_native_step = 1

    def __init__(self, entry: AkuvoxConfigEntry, letter: str) -> None:
        """Bind to a relay."""
        super().__init__(entry, f"hold_{letter.lower()}")
        self._key = f"{KEY_RELAY}HoldDelay{letter}"
        self._attr_translation_placeholders = {"letter": letter}

    @property
    def native_value(self) -> float | None:
        """Return the seconds."""
        value = self.coordinator.data.config.get(self._key, "")
        return int(value) if value.isdigit() else None

    async def async_set_native_value(self, value: float) -> None:
        """Write the seconds."""
        await self.run(self.client.set_config({self._key: str(int(value))}))
        self.coordinator.data.config[self._key] = str(int(value))
        self.async_write_ha_state()
        await self.coordinator.async_request_refresh()
