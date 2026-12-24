"""Access events."""

from __future__ import annotations

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import Access
from .coordinator import AkuvoxConfigEntry, access_attributes
from .entity import LiveEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AkuvoxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the entity."""
    async_add_entities([AkuvoxAccessEvent(entry)])


class AkuvoxAccessEvent(LiveEntity, EventEntity):
    """Fires at every access, whatever the method."""

    _attr_translation_key = "access"
    _attr_event_types = ["granted", "denied"]  # noqa: RUF012

    def __init__(self, entry: AkuvoxConfigEntry) -> None:
        """Bind to the log."""
        super().__init__(entry, "access")

    async def async_added_to_hass(self) -> None:
        """Listen for new log entries."""
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, self.coordinator.signal, self._on_access
            )
        )

    @callback
    def _on_access(self, access: Access) -> None:
        self._trigger_event(
            "granted" if access.granted else "denied", access_attributes(access)
        )
        self.async_write_ha_state()
