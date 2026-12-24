"""Door relays as locks."""

from __future__ import annotations

from typing import Any

from homeassistant.components.lock import LockEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN, KEY_RELAY
from .coordinator import AkuvoxConfigEntry
from .entity import LiveEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AkuvoxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add one lock per relay."""
    async_add_entities(
        AkuvoxLock(entry, letter) for letter in entry.runtime_data.live.data.relays
    )


class AkuvoxLock(LiveEntity, LockEntity):
    """A relay: energised means unlocked."""

    _attr_translation_key = "relay"

    def __init__(self, entry: AkuvoxConfigEntry, letter: str) -> None:
        """Bind to a relay."""
        super().__init__(entry, f"relay_{letter.lower()}")
        self._letter = letter
        self._attr_translation_placeholders = {"letter": letter}

    @property
    def is_locked(self) -> bool | None:
        """Return the relay state."""
        state = self.coordinator.data.relays.get(self._letter)
        return None if state is None else not state

    @property
    def changed_by(self) -> str | None:
        """Return who opened last."""
        return next(
            (
                a.name
                for a in self.coordinator.data.log
                if a.granted and a.relay == self._letter
            ),
            None,
        )

    async def async_unlock(self, **kwargs: Any) -> None:
        """Energise the relay for the configured time."""
        config = self.runtime.settings.data.config
        hold = config.get(f"{KEY_RELAY}HoldDelay{self._letter}", "5")
        level = config.get(f"{KEY_RELAY}Relay{self._letter}Type", "0")
        await self.run(
            self.client.open_relay(
                self._letter,
                hold=int(hold) if hold.isdigit() else 5,
                level=1 if level == "1" else 0,
            )
        )
        await self.coordinator.async_request_refresh()

    async def async_lock(self, **kwargs: Any) -> None:
        """The device releases the relay by itself."""
        if not self.is_locked:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="closes_by_itself"
            )
