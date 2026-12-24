"""Optional instant notifications from the device.

The device calls a Home Assistant webhook when something happens and the
integration then reads the log. No PIN or card number travels in the call.
"""

from __future__ import annotations

import logging

from aiohttp.web import Request, Response
from homeassistant.components import webhook
from homeassistant.core import HomeAssistant
from homeassistant.helpers.network import NoURLAvailableError, get_url

from .api import AkuvoxError
from .const import (
    CONF_WEBHOOK_ID,
    DOMAIN,
    EVENT_TAMPER,
    KEY_ACTION,
    KEY_ACTION_ENABLE,
    PUSH_EVENTS,
)
from .coordinator import AkuvoxConfigEntry

_LOGGER = logging.getLogger(__name__)


async def async_start_push(hass: HomeAssistant, entry: AkuvoxConfigEntry) -> None:
    """Register the webhook and point the device at it."""
    webhook_id = entry.data[CONF_WEBHOOK_ID]

    async def handle(hass: HomeAssistant, _id: str, request: Request) -> Response:
        if request.query.get("e") == "tamper":
            hass.bus.async_fire(EVENT_TAMPER, {"config_entry_id": entry.entry_id})
        await entry.runtime_data.live.async_request_refresh()
        return Response()

    webhook.async_register(
        hass,
        DOMAIN,
        entry.title,
        webhook_id,
        handle,
        local_only=True,
        allowed_methods=["GET"],
    )
    entry.async_on_unload(lambda: webhook.async_unregister(hass, webhook_id))

    runtime = entry.runtime_data
    try:
        base = get_url(hass, allow_external=False, allow_cloud=False)
    except NoURLAvailableError:
        _LOGGER.warning("No internal URL configured, instant notifications are off")
        return
    config = runtime.settings.data.config
    wanted = {
        f"{KEY_ACTION}{name}": (
            f"{base}{webhook.async_generate_path(webhook_id)}?e={event}"
        )
        for name, event in PUSH_EVENTS.items()
        if f"{KEY_ACTION}{name}" in config
    }
    wanted[KEY_ACTION_ENABLE] = "1"
    changed = {k: v for k, v in wanted.items() if config.get(k) != v}
    if changed:
        try:
            await runtime.client.set_config(changed)
        except AkuvoxError as err:
            _LOGGER.warning("Cannot configure instant notifications: %s", err)


async def async_clear_push(entry: AkuvoxConfigEntry) -> None:
    """Remove from the device only the URLs that are ours."""
    ours = f"/{entry.data[CONF_WEBHOOK_ID]}?"
    runtime = entry.runtime_data
    changed = {
        key: ""
        for key, value in (await runtime.client.config()).items()
        if key.startswith(KEY_ACTION) and ours in value
    }
    if changed:
        await runtime.client.set_config(changed)
