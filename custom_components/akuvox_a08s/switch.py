"""Device settings that are on or off."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import (
    KEY_BLE,
    KEY_CARD_IC,
    KEY_CARD_ID,
    KEY_KEYPAD,
    KEY_NFC,
    KEY_QR,
    KEY_STATUS_LIGHT,
    KEY_TAMPER,
)
from .coordinator import AkuvoxConfigEntry
from .entity import SettingsEntity

PARALLEL_UPDATES = 1

SWITCHES = {
    "keypad": KEY_KEYPAD,
    "ble": KEY_BLE,
    "nfc": KEY_NFC,
    "card_ic": KEY_CARD_IC,
    "card_id": KEY_CARD_ID,
    "qr": KEY_QR,
    "tamper": KEY_TAMPER,
    "status_light": KEY_STATUS_LIGHT,
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AkuvoxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add a switch for each setting this firmware has."""
    config = entry.runtime_data.settings.data.config
    async_add_entities(
        AkuvoxSwitch(entry, name, key)
        for name, key in SWITCHES.items()
        if config.get(key, "") != ""
    )


class AkuvoxSwitch(SettingsEntity, SwitchEntity):
    """One configuration key."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, entry: AkuvoxConfigEntry, name: str, key: str) -> None:
        """Bind to the key."""
        super().__init__(entry, name)
        self._attr_translation_key = name
        self._key = key

    @property
    def is_on(self) -> bool:
        """Any value but 0 means enabled (NFC also has combined modes)."""
        return self.coordinator.data.config.get(self._key, "0") != "0"

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable."""
        await self._write("1")

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable."""
        await self._write("0")

    async def _write(self, value: str) -> None:
        await self.run(self.client.set_config({self._key: value}))
        self.coordinator.data.config[self._key] = value
        self.async_write_ha_state()
        await self.coordinator.async_request_refresh()
