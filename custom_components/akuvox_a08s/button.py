"""Buttons."""

from __future__ import annotations

from homeassistant.components.button import ButtonDeviceClass, ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .coordinator import AkuvoxConfigEntry
from .entity import LiveEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AkuvoxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the buttons."""
    async_add_entities(
        [AkuvoxReboot(entry), AkuvoxRefresh(entry), AkuvoxSimulatePlate(entry)]
    )


class AkuvoxReboot(LiveEntity, ButtonEntity):
    """Restart the device."""

    _attr_device_class = ButtonDeviceClass.RESTART
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, entry: AkuvoxConfigEntry) -> None:
        """Bind."""
        super().__init__(entry, "reboot")

    async def async_press(self) -> None:
        """Restart."""
        await self.run(self.client.reboot())


class AkuvoxRefresh(LiveEntity, ButtonEntity):
    """Read everything now."""

    _attr_translation_key = "refresh"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, entry: AkuvoxConfigEntry) -> None:
        """Bind."""
        super().__init__(entry, "refresh")

    async def async_press(self) -> None:
        """Refresh both coordinators."""
        await self.runtime.settings.async_refresh()
        await self.runtime.live.async_refresh()


class AkuvoxSimulatePlate(LiveEntity, ButtonEntity):
    """Send the test plate as an LPR camera would."""

    _attr_translation_key = "simulate_plate"

    def __init__(self, entry: AkuvoxConfigEntry) -> None:
        """Bind."""
        super().__init__(entry, "simulate_plate")

    async def async_press(self) -> None:
        """Send it: a registered plate opens the door."""
        plate = self.runtime.live.test_plate
        if len(plate) < 4:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="invalid_plate"
            )
        await self.run(self.client.check_plate(plate))
        await self.coordinator.async_request_refresh()
