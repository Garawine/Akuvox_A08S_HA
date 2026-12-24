"""Base entities."""

from __future__ import annotations

from collections.abc import Awaitable

from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import AkuvoxError
from .const import DOMAIN
from .coordinator import (
    AkuvoxConfigEntry,
    LiveCoordinator,
    SettingsCoordinator,
    translate,
)


class AkuvoxEntity[C: (LiveCoordinator, SettingsCoordinator)](CoordinatorEntity[C]):
    """Common parts."""

    _attr_has_entity_name = True

    def __init__(self, entry: AkuvoxConfigEntry, coordinator: C, key: str) -> None:
        """Bind to the device."""
        super().__init__(coordinator)
        info = entry.runtime_data.settings.data.info
        self.runtime = entry.runtime_data
        self.client = entry.runtime_data.client
        self._attr_unique_id = f"{entry.unique_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, str(entry.unique_id))},
            connections={(CONNECTION_NETWORK_MAC, info.mac)},
            manufacturer="Akuvox",
            model=info.model,
            name=entry.title,
            sw_version=info.firmware,
            hw_version=info.hardware,
            configuration_url=f"https://{entry.data['host']}",
        )

    async def run(self, command: Awaitable[None]) -> None:
        """Run a command, translating its errors."""
        try:
            await command
        except AkuvoxError as err:
            raise translate(err) from err


class LiveEntity(AkuvoxEntity[LiveCoordinator]):
    """Entity on the fast coordinator."""

    def __init__(self, entry: AkuvoxConfigEntry, key: str) -> None:
        """Bind to the live data."""
        super().__init__(entry, entry.runtime_data.live, key)


class SettingsEntity(AkuvoxEntity[SettingsCoordinator]):
    """Entity on the slow coordinator."""

    def __init__(self, entry: AkuvoxConfigEntry, key: str) -> None:
        """Bind to the settings."""
        super().__init__(entry, entry.runtime_data.settings, key)
