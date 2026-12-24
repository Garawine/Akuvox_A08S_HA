"""Akuvox A08S access control terminal, fully local."""

from __future__ import annotations

from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_SCAN_INTERVAL,
    CONF_SSL,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
    Platform,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from .api import AkuvoxClient
from .const import AUTH_NONE, CONF_AUTH, CONF_PUSH, DEFAULT_SCAN_INTERVAL, DOMAIN
from .coordinator import (
    AkuvoxConfigEntry,
    AkuvoxRuntime,
    LiveCoordinator,
    SettingsCoordinator,
    plate_store,
)
from .push import async_start_push
from .services import async_setup_services

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.EVENT,
    Platform.LOCK,
    Platform.NUMBER,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.TEXT,
]


def make_client(hass: HomeAssistant, data: dict) -> AkuvoxClient:
    """Build a client from config entry data."""
    return AkuvoxClient(
        async_get_clientsession(hass, verify_ssl=data[CONF_VERIFY_SSL]),
        data[CONF_HOST],
        use_ssl=data[CONF_SSL],
        auth=data.get(CONF_AUTH, AUTH_NONE),
        username=data.get(CONF_USERNAME, ""),
        password=data.get(CONF_PASSWORD, ""),
    )


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the actions."""
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: AkuvoxConfigEntry) -> bool:
    """Set up one device."""
    client = make_client(hass, dict(entry.data))
    settings = SettingsCoordinator(hass, entry, client)
    await settings.async_config_entry_first_refresh()
    live = LiveCoordinator(
        hass,
        entry,
        client,
        entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
    )
    await live.async_config_entry_first_refresh()
    entry.runtime_data = AkuvoxRuntime(client, live, settings)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    if entry.options.get(CONF_PUSH):
        await async_start_push(hass, entry)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: AkuvoxConfigEntry) -> bool:
    """Unload one device."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: AkuvoxConfigEntry) -> None:
    """Forget the stored plates."""
    await plate_store(hass, entry.entry_id).async_remove()
