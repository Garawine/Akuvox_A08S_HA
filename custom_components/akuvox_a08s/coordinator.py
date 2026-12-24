"""Coordinators: a fast one for doors and log, a slow one for settings."""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    Access,
    AkuvoxAuthError,
    AkuvoxClient,
    AkuvoxError,
    AkuvoxRejected,
    AkuvoxUnsupported,
    CloudManaged,
    DeviceInfo,
    NotFound,
    Schedule,
    User,
)
from .const import DOMAIN, EVENT_ACCESS, SETTINGS_INTERVAL

_LOGGER = logging.getLogger(__name__)
LOG_PAGES = 10
RECENT = 15


@dataclass(slots=True)
class AkuvoxRuntime:
    """What the platforms need."""

    client: AkuvoxClient
    live: LiveCoordinator
    settings: SettingsCoordinator


type AkuvoxConfigEntry = ConfigEntry[AkuvoxRuntime]


@dataclass(slots=True)
class LiveData:
    """Values that change by the second."""

    relays: dict[str, bool]
    inputs: dict[str, bool]
    log: list[Access] = field(default_factory=list)

    @property
    def last(self) -> Access | None:
        """Return the newest access."""
        return self.log[0] if self.log else None

    def today(self, granted: bool) -> int:
        """Count today's accesses with this outcome."""
        day = dt_util.now().date()
        return sum(a.when.date() == day and a.granted == granted for a in self.log)


@dataclass(slots=True)
class SettingsData:
    """Values that rarely change."""

    info: DeviceInfo
    booted: datetime | None
    users: list[User]
    schedules: list[Schedule]
    config: dict[str, str]


def translate(err: AkuvoxError) -> HomeAssistantError:
    """Turn an API error into a message for the user."""
    key = {
        AkuvoxAuthError: "refused",
        AkuvoxRejected: "rejected",
        AkuvoxUnsupported: "unsupported",
        CloudManaged: "cloud_managed",
        NotFound: "not_found",
    }.get(type(err), "command_failed")
    return HomeAssistantError(
        translation_domain=DOMAIN,
        translation_key=key,
        translation_placeholders={"error": str(err)},
    )


def plate_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, list[str]]]:
    """Plates added through the API, by internal user ID: the device hides them."""
    return Store(hass, 1, f"{DOMAIN}.{entry_id}")


def access_attributes(access: Access) -> dict[str, Any]:
    """Describe an access for attributes and events."""
    result = asdict(access)
    result.pop("id")
    result["when"] = access.when.replace(tzinfo=dt_util.get_default_time_zone())
    if access.plate is None:
        result.pop("plate")
    return result


class LiveCoordinator(DataUpdateCoordinator[LiveData]):
    """Polls relays, inputs and the access log."""

    config_entry: AkuvoxConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: AkuvoxConfigEntry,
        client: AkuvoxClient,
        interval: float,
    ) -> None:
        """Set up polling."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} live",
            update_interval=timedelta(seconds=interval),
        )
        self.client = client
        self.signal = f"{DOMAIN}_{entry.entry_id}_access"
        self._seen: set[tuple[str, datetime]] | None = None
        self._newest: datetime | None = None
        self._log: list[Access] = []
        self._has_inputs = True
        self.test_plate = ""

    async def _async_update_data(self) -> LiveData:
        try:
            relays = await self.client.relays()
            inputs: dict[str, bool] = {}
            if self._has_inputs:
                try:
                    inputs = await self.client.inputs()
                except AkuvoxUnsupported:
                    self._has_inputs = False
            page = await self.client.access_log()
            await self._merge_log(page)
        except AkuvoxError as err:
            raise UpdateFailed(str(err)) from err
        return LiveData(relays, inputs, self._log)

    async def _merge_log(self, page: list[Access]) -> None:
        """Refresh the log and announce the entries not seen before."""
        keys = {a.key for a in page}
        if self._seen is not None and keys == {a.key for a in self._log[: len(page)]}:
            return
        log = list(page)
        midnight = dt_util.now().replace(tzinfo=None, hour=0, minute=0, second=0)
        number = 2
        while page and page[-1].when >= midnight and number <= LOG_PAGES:
            page = [
                a
                for a in await self.client.access_log(number)
                if a.key not in {b.key for b in log}
            ]
            log += page
            number += 1

        if self._seen is not None:
            fresh = [
                a
                for a in log
                if a.key not in self._seen
                and (self._newest is None or a.when >= self._newest)
            ]
            for access in reversed(fresh):
                self._announce(access)
        self._seen = {a.key for a in log}
        self._newest = log[0].when if log else None
        self._log = log

    @callback
    def _announce(self, access: Access) -> None:
        data = access_attributes(access)
        async_dispatcher_send(self.hass, self.signal, access)
        device = dr.async_get(self.hass).async_get_device(
            identifiers={(DOMAIN, str(self.config_entry.unique_id))}
        )
        self.hass.bus.async_fire(
            EVENT_ACCESS,
            {
                **data,
                "when": data["when"].isoformat(),
                "device_id": device.id if device else None,
            },
        )


class SettingsCoordinator(DataUpdateCoordinator[SettingsData]):
    """Polls users, schedules and configuration."""

    config_entry: AkuvoxConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: AkuvoxConfigEntry, client: AkuvoxClient
    ) -> None:
        """Set up polling."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} settings",
            update_interval=timedelta(seconds=SETTINGS_INTERVAL),
        )
        self.client = client
        self._store = plate_store(hass, entry.entry_id)
        self._plates: dict[str, list[str]] = {}

    async def _async_setup(self) -> None:
        self._plates = await self._store.async_load() or {}

    async def remember_plates(self, user_id: str, plates: list[str]) -> None:
        """Keep the plates just written to this user, then read again."""
        await self.async_refresh()
        for user in self.data.users if self.last_update_success else []:
            if user.user_id == user_id and user.local:
                known = self._plates.setdefault(user.id, [])
                known += [p for p in plates if p not in user.plates]
                await self._store.async_save(self._plates)
                self.async_set_updated_data(
                    replace(self.data, users=self._with_plates(self.data.users))
                )
                return

    def _with_plates(self, users: list[User]) -> list[User]:
        """Complete the plates the device does not list."""
        return [
            replace(
                user, plates=list(dict.fromkeys(user.plates + self._plates[user.id]))
            )
            if user.id in self._plates
            else user
            for user in users
        ]

    async def _async_update_data(self) -> SettingsData:
        try:
            info = await self.client.info()
            uptime = await self.client.uptime()
            data = SettingsData(
                info=info,
                booted=self._boot_time(uptime),
                users=await self._users(),
                schedules=await self.client.schedules(),
                config=await self.client.config(),
            )
        except AkuvoxAuthError as err:
            if self.config_entry.data.get("auth", "none") != "none":
                raise ConfigEntryAuthFailed(str(err)) from err
            raise UpdateFailed(str(err)) from err
        except AkuvoxError as err:
            raise UpdateFailed(str(err)) from err
        return data

    async def _users(self) -> list[User]:
        users = await self.client.users()
        gone = self._plates.keys() - {u.id for u in users}
        if gone:
            for user_id in gone:
                del self._plates[user_id]
            await self._store.async_save(self._plates)
        return self._with_plates(users)

    def _boot_time(self, uptime: int) -> datetime:
        """Keep the previous value unless it moved, to avoid jitter."""
        booted = dt_util.utcnow().replace(microsecond=0) - timedelta(seconds=uptime)
        old = self.data.booted if self.data else None
        if old and abs(booted - old) < timedelta(seconds=60):
            return old
        return booted
