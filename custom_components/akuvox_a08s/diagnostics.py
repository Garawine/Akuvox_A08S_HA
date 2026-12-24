"""Diagnostics without personal data."""

from __future__ import annotations

import re
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from .const import CONF_WEBHOOK_ID
from .coordinator import AkuvoxConfigEntry

SAFE_CONFIG = re.compile(
    r"^Config\.DoorSetting\.(RELAY|BLE|CARD|RFCARD|LED|TAMPERALARM|INPUTA|INPUTB)\."
)
SECRET = re.compile(r"(?i)(url|pwd|passw|user|code|name|deviceid|server|encrypt)")


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: AkuvoxConfigEntry
) -> dict[str, Any]:
    """Return counters and harmless settings only."""
    live = entry.runtime_data.live
    settings = entry.runtime_data.settings.data
    return {
        "entry": async_redact_data(
            dict(entry.data), {"host", "username", "password", CONF_WEBHOOK_ID}
        ),
        "options": dict(entry.options),
        "model": settings.info.model,
        "firmware": settings.info.firmware,
        "cloud": settings.info.cloud,
        "online": live.last_update_success,
        "relays": live.data.relays,
        "inputs": live.data.inputs,
        "log_entries": len(live.data.log),
        "log_methods": sorted({a.method for a in live.data.log}),
        "users": len(settings.users),
        "schedules": len(settings.schedules),
        "config": {
            k: v
            for k, v in settings.config.items()
            if v and SAFE_CONFIG.match(k) and not SECRET.search(k.rsplit(".", 1)[-1])
        },
    }
