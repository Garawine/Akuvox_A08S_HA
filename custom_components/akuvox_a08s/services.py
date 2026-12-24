"""Actions."""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from dataclasses import asdict
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.service import async_register_admin_service

from .api import DAYS, AkuvoxError, normalize_plate
from .const import CONFIG_ALLOWED, CONFIG_DENIED, DOMAIN, SCHEDULE_ALWAYS
from .coordinator import AkuvoxRuntime, access_attributes, translate

ENTRY = {vol.Optional("config_entry_id"): cv.string}


def _pin(value: Any) -> str:
    text = str(value).strip()
    if not re.fullmatch(r"\d{4,8}", text):
        raise vol.Invalid("The PIN must have 4 to 8 digits")
    return text


def _plate(value: Any) -> str:
    text = normalize_plate(value)
    if not 4 <= len(text) <= 12:
        raise vol.Invalid("Invalid license plate")
    return text


def _optional(check: Callable[[Any], str]) -> Callable[[Any], str | None]:
    """Treat an empty form field as not given."""
    return lambda value: None if value in (None, "") else check(value)


def _split(value: Any) -> list[str]:
    parts = value if isinstance(value, list) else re.split(r"[,;]", str(value or ""))
    return [str(p).strip() for p in parts if str(p).strip()]


def _codes(value: Any) -> list[str]:
    codes = _split(value)
    if not all(re.fullmatch(r"\d+", c) for c in codes):
        raise vol.Invalid("Schedule codes are numbers")
    return codes


PLATES = vol.All(_split, [_plate], vol.Length(max=5))
TIME = vol.All(cv.time, lambda t: t.strftime("%H:%M"))
DATE = vol.All(cv.date, lambda d: d.strftime("%Y%m%d"))
NAME = vol.All(cv.string, vol.Strip, vol.Length(min=1, max=63))


def _runtime(hass: HomeAssistant, call: ServiceCall) -> AkuvoxRuntime:
    """Find the device: the given one, or the only one."""
    entries = [
        e
        for e in hass.config_entries.async_entries(DOMAIN)
        if e.state is ConfigEntryState.LOADED
        and call.data.get("config_entry_id") in (None, e.entry_id)
    ]
    if len(entries) != 1:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="choose_device"
        )
    return entries[0].runtime_data


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register every action."""

    async def run(call: ServiceCall, work: Callable[[AkuvoxRuntime], Awaitable]) -> Any:
        runtime = _runtime(hass, call)
        try:
            return await work(runtime)
        except AkuvoxError as err:
            raise translate(err) from err

    async def change(call: ServiceCall, work: Callable[[AkuvoxRuntime], Awaitable]):
        """Run a change, then read users and settings again."""
        result = await run(call, work)
        await _runtime(hass, call).settings.async_refresh()
        return result

    async def add_user(call: ServiceCall) -> ServiceResponse:
        data = call.data
        if not (data.get("pin") or data.get("card") or data.get("plates")):
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="no_credential"
            )
        user_id = await change(
            call,
            lambda r: r.client.add_user(
                data["name"],
                pin=data.get("pin"),
                card=data.get("card"),
                plates=data.get("plates") or [],
                schedules=data.get("schedules") or [SCHEDULE_ALWAYS],
            ),
        )
        if data.get("plates"):
            settings = _runtime(hass, call).settings
            await settings.remember_plates(user_id, data["plates"])
        return {"user_id": user_id} if call.return_response else None

    async def update_user(call: ServiceCall) -> None:
        data = call.data
        await change(
            call,
            lambda r: r.client.update_user(
                data["user_id"],
                name=data.get("name"),
                pin=data.get("pin"),
                card=data.get("card"),
                schedules=data.get("schedules") or None,
            ),
        )

    async def add_plate(call: ServiceCall) -> None:
        user_id, plate = call.data["user_id"], call.data["plate"]
        settings = _runtime(hass, call).settings
        await settings.async_refresh()
        user = next((u for u in settings.data.users if u.user_id == user_id), None)
        if user and len(user.plates) >= 5:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="too_many_plates"
            )
        await run(call, lambda r: r.client.add_plate(user_id, plate))
        await settings.remember_plates(user_id, [plate])

    async def delete_user(call: ServiceCall) -> None:
        await change(call, lambda r: r.client.delete_user(call.data["user_id"]))

    async def add_schedule(call: ServiceCall) -> None:
        data = call.data
        await change(
            call,
            lambda r: r.client.add_schedule(
                data["name"],
                start=data["start"],
                end=data["end"],
                days=data.get("days") or [],
                date_start=data.get("date_start"),
                date_end=data.get("date_end"),
            ),
        )

    async def delete_schedule(call: ServiceCall) -> None:
        code = call.data["code"]
        if any(code in u.schedules for u in _runtime(hass, call).settings.data.users):
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="schedule_in_use"
            )
        await change(call, lambda r: r.client.delete_schedule(code))

    async def set_config(call: ServiceCall) -> None:
        key = call.data["key"]
        if not re.match(CONFIG_ALLOWED, key) or re.search(
            CONFIG_DENIED, key.rsplit(".", 1)[-1]
        ):
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="key_not_allowed"
            )
        await change(call, lambda r: r.client.set_config({key: call.data["value"]}))

    async def check_plate(call: ServiceCall) -> None:
        await run(call, lambda r: r.client.check_plate(call.data["plate"]))
        await _runtime(hass, call).live.async_request_refresh()

    async def get_log(call: ServiceCall) -> ServiceResponse:
        log = _runtime(hass, call).live.data.log[: call.data["limit"]]
        return {
            "log": [
                {**(a := access_attributes(x)), "when": a["when"].isoformat()}
                for x in log
            ]
        }

    async def get_users(call: ServiceCall) -> ServiceResponse:
        settings = _runtime(hass, call).settings
        await settings.async_refresh()
        if not settings.last_update_success:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="command_failed",
                translation_placeholders={"error": str(settings.last_exception)},
            )
        return {"users": [asdict(u) for u in settings.data.users]}

    user_id = {vol.Required("user_id"): cv.string}
    credentials = {
        vol.Optional("pin"): _optional(_pin),
        vol.Optional("card"): _optional(cv.string),
        vol.Optional("schedules"): _codes,
    }
    admin: dict[str, tuple[Callable, dict]] = {
        "update_user": (
            update_user,
            {**user_id, vol.Optional("name"): _optional(NAME), **credentials},
        ),
        "delete_user": (delete_user, user_id),
        "add_plate": (add_plate, {**user_id, vol.Required("plate"): _plate}),
        "add_schedule": (
            add_schedule,
            {
                vol.Required("name"): NAME,
                vol.Required("start"): TIME,
                vol.Required("end"): TIME,
                vol.Optional("days"): vol.All(cv.ensure_list, [vol.In(list(DAYS))]),
                vol.Inclusive("date_start", "dates"): _optional(vol.Schema(DATE)),
                vol.Inclusive("date_end", "dates"): _optional(vol.Schema(DATE)),
            },
        ),
        "delete_schedule": (delete_schedule, {vol.Required("code"): cv.string}),
        "set_config": (
            set_config,
            {vol.Required("key"): cv.string, vol.Required("value"): cv.string},
        ),
        "check_plate": (check_plate, {vol.Required("plate"): _plate}),
    }
    for name, (handler, schema) in admin.items():
        async_register_admin_service(
            hass, DOMAIN, name, handler, vol.Schema({**ENTRY, **schema})
        )
    async_register_admin_service(
        hass,
        DOMAIN,
        "add_user",
        add_user,
        vol.Schema(
            {
                **ENTRY,
                vol.Required("name"): NAME,
                **credentials,
                vol.Optional("plates"): PLATES,
            }
        ),
        SupportsResponse.OPTIONAL,
    )
    async_register_admin_service(
        hass,
        DOMAIN,
        "get_users",
        get_users,
        vol.Schema(ENTRY),
        SupportsResponse.ONLY,
    )
    async_register_admin_service(
        hass,
        DOMAIN,
        "get_log",
        get_log,
        vol.Schema(
            {
                **ENTRY,
                vol.Optional("limit", default=50): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=500)
                ),
            }
        ),
        SupportsResponse.ONLY,
    )
