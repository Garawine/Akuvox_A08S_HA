"""Minimal async client for the local HTTP API of the Akuvox A08S."""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import aiohttp

TIMEOUT = aiohttp.ClientTimeout(total=10)
MAX_PAGES = 50


class AkuvoxError(Exception):
    """Base error."""


class AkuvoxConnectionError(AkuvoxError):
    """The device cannot be reached."""


class AkuvoxAuthError(AkuvoxError):
    """The device refused us (API off, not in allowlist, bad credentials)."""


class AkuvoxUnsupported(AkuvoxError):
    """The firmware does not know this command."""


class AkuvoxRejected(AkuvoxError):
    """The device did not accept a change, e.g. a duplicate PIN or plate."""


def normalize_plate(plate: Any) -> str:
    """Return a plate as the device should compare it: AB123CD."""
    return re.sub(r"[^A-Z0-9]", "", str(plate).upper())


def _method(raw: str) -> str:
    """Map the device's access type to a stable slug."""
    text = raw.strip().lower()
    if "plate" in text:
        return "license_plate"
    if "qr" in text:
        return "qr"
    if "ble" in text or "bluetooth" in text or "bkey" in text:
        return "ble"
    if "nfc" in text:
        return "nfc"
    if "card" in text:
        return "card"
    if "face" in text:
        return "face"
    if "pin" in text or "key" in text or "password" in text or "code" in text:
        return "pin"
    return "other"


@dataclass(slots=True, frozen=True)
class Access:
    """One entry of the access log. The credential itself is never kept."""

    id: str
    when: datetime
    name: str | None
    method: str
    granted: bool
    relay: str
    reader: str
    plate: str | None

    @classmethod
    def parse(cls, raw: dict[str, Any]) -> Access | None:
        """Build from a raw entry, None when the timestamp is unusable."""
        try:
            when = datetime.strptime(
                f"{raw['Date']} {raw['Time']}", "%Y-%m-%d %H:%M:%S"
            )
        except KeyError, ValueError:
            return None
        granted = str(raw.get("Status", "")).lower() in ("success", "0")
        method = _method(str(raw.get("Type", "")))
        name = str(raw.get("Name") or "").strip()
        if not granted and name.lower() == "visitor":
            name = ""
        return cls(
            id=str(raw.get("ID", "")),
            when=when,
            name=name or None,
            method=method,
            granted=granted,
            relay=str(raw.get("Relay") or ""),
            reader=str(raw.get("Reader") or ""),
            plate=(str(raw.get("Code") or "") or None)
            if method == "license_plate"
            else None,
        )

    @property
    def key(self) -> tuple[str, datetime]:
        """Identity that survives a cleared log restarting from ID 1."""
        return (self.id, self.when)


@dataclass(slots=True, frozen=True)
class User:
    """A user, without the credentials."""

    id: str
    user_id: str
    name: str
    has_pin: bool
    has_card: bool
    ble: bool
    plates: list[str]
    schedules: list[str]
    local: bool

    @classmethod
    def parse(cls, raw: dict[str, Any]) -> User:
        """Build from a raw entry."""
        plates = raw.get("LicensePlate")
        return cls(
            id=str(raw.get("ID", "")),
            user_id=str(raw.get("UserID", "")),
            name=str(raw.get("Name", "")),
            has_pin=bool(raw.get("PrivatePIN")),
            has_card=bool(raw.get("CardCode")),
            ble=str(raw.get("BlePairStatus", "0")) == "1",
            plates=[
                str(p["Code"])
                for p in (plates if isinstance(plates, list) else [])
                if isinstance(p, dict) and p.get("Code")
            ],
            schedules=[
                part.rsplit("-", 1)[0]
                for part in re.split(r"[,;]", str(raw.get("ScheduleRelay") or ""))
                if part.strip()
            ],
            local=_is_local(raw),
        )


def _is_local(raw: dict[str, Any]) -> bool:
    return (
        str(raw.get("Source") or "Local").lower() == "local"
        and str(raw.get("SourceType") or "1") == "1"
    )


@dataclass(slots=True, frozen=True)
class Schedule:
    """An access schedule."""

    id: str
    code: str
    name: str
    kind: str
    days: list[str]
    start: str
    end: str
    date_start: str
    date_end: str
    local: bool
    factory: bool

    @classmethod
    def parse(cls, raw: dict[str, Any]) -> Schedule:
        """Build from a raw entry."""
        code = str(raw.get("DisplayID", ""))
        return cls(
            id=str(raw.get("ID", "")),
            code=code,
            name=str(raw.get("Name", "")),
            kind={"0": "range", "1": "weekly", "2": "daily"}.get(
                str(raw.get("Type")), "daily"
            ),
            days=[slug for slug, key in DAYS.items() if str(raw.get(key, "0")) == "1"],
            start=str(raw.get("TimeStart", ""))[:5],
            end=str(raw.get("TimeEnd", ""))[:5],
            date_start=str(raw.get("DateStart", "")),
            date_end=str(raw.get("DateEnd", "")),
            local=_is_local(raw),
            factory=code in ("1001", "1002"),
        )


DAYS = {
    "mon": "Mon",
    "tue": "Tue",
    "wed": "Wed",
    "thu": "Thur",
    "fri": "Fri",
    "sat": "Sat",
    "sun": "Sun",
}
_WEEK_DIGIT = {"sun": 0, "mon": 1, "tue": 2, "wed": 3, "thu": 4, "fri": 5, "sat": 6}


@dataclass(slots=True)
class DeviceInfo:
    """Identity of the device."""

    mac: str
    model: str
    firmware: str
    hardware: str
    location: str
    cloud: bool
    ip: str = field(default="")


class AkuvoxClient:
    """Serialised access to the device: it copes badly with parallel calls."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        *,
        use_ssl: bool = True,
        auth: str = "none",
        username: str = "",
        password: str = "",
    ) -> None:
        """Set up the client."""
        self._session = session
        self._base = f"{'https' if use_ssl else 'http'}://{host}/api"
        self._lock = asyncio.Lock()
        self._kwargs: dict[str, Any] = {}
        if auth == "basic":
            self._kwargs["auth"] = aiohttp.BasicAuth(username, password)
        elif auth == "digest":
            self._kwargs["middlewares"] = (
                aiohttp.DigestAuthMiddleware(username, password),
            )

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        # Error texts name only the command: bodies may hold a PIN.
        where = path or str((body or {}).get("action", "api"))
        async with self._lock:
            try:
                async with self._session.request(
                    method,
                    f"{self._base}/{path}" if path else self._base,
                    params=params,
                    json=body,
                    timeout=TIMEOUT,
                    headers={"Connection": "close"},
                    allow_redirects=False,
                    **self._kwargs,
                ) as resp:
                    status = resp.status
                    text = await resp.text(errors="replace")
            except (aiohttp.ClientError, TimeoutError, OSError) as err:
                raise AkuvoxConnectionError(f"{where}: {type(err).__name__}") from err
        if status in (401, 403):
            raise AkuvoxAuthError(f"{where}: HTTP {status}")
        if status != 200:
            raise AkuvoxConnectionError(f"{where}: HTTP {status}")
        try:
            reply = json.loads(text)
        except ValueError as err:
            raise AkuvoxError(f"{where}: invalid reply") from err
        if not isinstance(reply, dict):
            raise AkuvoxError(f"{where}: invalid reply")
        code = reply.get("retcode")
        # Reads answer 0, changes answer how many items they touched.
        if not isinstance(code, int) or code < 0:
            message = str(reply.get("message") or "error")
            if re.search(r"(?i)unsupported|no han", message):
                raise AkuvoxUnsupported(f"{where}: {message}")
            if method == "POST" and path.endswith("/set"):
                raise AkuvoxRejected(f"{where}: {message}")
            raise AkuvoxError(f"{where}: {message}")
        data = reply.get("data")
        return data if isinstance(data, dict) else {}

    async def _items(self, path: str) -> list[dict[str, Any]]:
        """Read every page of a list."""
        found: list[dict[str, Any]] = []
        seen: set[str] = set()
        for page in range(1, MAX_PAGES + 1):
            data = await self._request(
                "GET", path, params={"page": page} if page > 1 else None
            )
            items = data.get("item")
            fresh = [
                item
                for item in (items if isinstance(items, list) else [])
                if isinstance(item, dict)
                and f"{item.get('SourceType')}/{item.get('ID')}" not in seen
            ]
            if not fresh:
                break
            seen.update(f"{i.get('SourceType')}/{i.get('ID')}" for i in fresh)
            found += fresh
            total = data.get("num")
            if isinstance(total, int) and len(found) >= total:
                break
        return found

    async def _change(self, target: str, action: str, item: dict[str, Any]) -> None:
        await self._request(
            "POST",
            f"{target}/set",
            body={"target": target, "action": action, "data": {"item": [item]}},
        )

    # -- reading -----------------------------------------------------------

    async def info(self) -> DeviceInfo:
        """Return identity and network data."""
        data = await self._request("GET", "system/info")
        status = data.get("Status") or {}
        connect = data.get("Connect") or {}
        return DeviceInfo(
            mac=str(status.get("MAC", "")).lower(),
            model=str(status.get("Model", "")),
            firmware=str(status.get("FirmwareVersion", "")),
            hardware=str(status.get("HardwareVersion", "")),
            location=str(connect.get("Location", "")),
            cloud=str(connect.get("ServerMode", "")) == "2",
            ip=str((data.get("Lan") or {}).get("IPAddress", "")),
        )

    async def uptime(self) -> int:
        """Return seconds since the device started."""
        return int((await self._request("GET", "system/status")).get("UpTime", 0))

    async def relays(self) -> dict[str, bool]:
        """Return {letter: energised}."""
        return _letters(await self._request("GET", "relay/status"), "Relay")

    async def inputs(self) -> dict[str, bool]:
        """Return {letter: high level}."""
        return _letters(await self._request("GET", "input/status"), "Input")

    async def config(self) -> dict[str, str]:
        """Return the whole configuration."""
        data = await self._request("GET", "config/get")
        return {k: str(v) for k, v in data.items()}

    async def access_log(self, page: int = 1) -> list[Access]:
        """Return one page of the access log, newest first."""
        data = await self._request(
            "GET", "doorlog/get", params={"page": page} if page > 1 else None
        )
        items = data.get("item")
        parsed = (
            Access.parse(item)
            for item in (items if isinstance(items, list) else [])
            if isinstance(item, dict)
        )
        return sorted(
            (a for a in parsed if a), key=lambda a: (a.when, _num(a.id)), reverse=True
        )

    async def raw_users(self) -> list[dict[str, Any]]:
        """Return users with their credentials, for internal use only."""
        return await self._items("user/get")

    async def users(self) -> list[User]:
        """Return users without credentials."""
        return [User.parse(raw) for raw in await self.raw_users()]

    async def schedules(self) -> list[Schedule]:
        """Return the access schedules."""
        return [Schedule.parse(raw) for raw in await self._items("schedule/get")]

    # -- commands ----------------------------------------------------------

    async def open_relay(self, letter: str, *, hold: int, level: int = 0) -> None:
        """Energise a relay, the device releases it after `hold` seconds."""
        await self._request(
            "POST",
            "relay/trig",
            body={
                "target": "relay",
                "action": "trig",
                "data": {
                    "num": ord(letter.upper()) - 64,
                    "mode": 0,
                    "level": level,
                    "delay": hold,
                },
            },
        )

    async def check_plate(self, plate: str) -> None:
        """Hand over a plate as an LPR camera would; the device decides."""
        await self._request(
            "POST",
            "",
            body={
                "target": "user",
                "action": "check_license_plate",
                "data": {"LicensePlate": plate},
            },
        )

    async def reboot(self) -> None:
        """Restart the device."""
        await self._request(
            "POST", "system/reboot", body={"target": "system", "action": "reboot"}
        )

    async def set_config(self, values: dict[str, str]) -> None:
        """Write configuration keys."""
        await self._request(
            "POST",
            "config/set",
            body={"target": "config", "action": "set", "data": values},
        )

    async def add_user(
        self,
        name: str,
        *,
        pin: str | None,
        card: str | None,
        plates: list[str],
        schedules: list[str],
    ) -> str:
        """Create a local user, return its user ID."""
        used = [
            int(raw["UserID"])
            for raw in await self.raw_users()
            if str(raw.get("UserID", "")).isdigit()
        ]
        user_id = str(max(used, default=0) + 1)
        item: dict[str, Any] = {
            "Name": name,
            "UserID": user_id,
            **_schedule_fields(schedules),
            "LiftFloorNum": "0",
            "WebRelay": "0",
        }
        if pin:
            item["PrivatePIN"] = pin
        if card:
            item["CardCode"] = card
        if plates:
            item["LicensePlate"] = _plates(plates)
        await self._change("user", "add", item)
        return user_id

    async def update_user(
        self,
        user_id: str,
        *,
        name: str | None = None,
        pin: str | None = None,
        card: str | None = None,
        schedules: list[str] | None = None,
    ) -> None:
        """Change only the given fields. Plates left out are kept."""
        item = dict(await self._local_user(user_id))
        item.pop("QrCodeUrl", None)
        item.pop("LicensePlate", None)
        if name:
            item["Name"] = name
        if pin is not None:
            item["PrivatePIN"] = pin
        if card is not None:
            item["CardCode"] = card
        item.update(
            _schedule_fields(schedules)
            if schedules is not None
            else {"Schedule-Relay": item.get("ScheduleRelay", "")}
        )
        await self._change("user", "set", item)

    async def add_plate(self, user_id: str, plate: str) -> None:
        """Add a plate. The device merges it with the existing ones.

        Seen on firmware 108.30.11.61: a plate written through the API is stored
        (its duplicate is refused) but user/get does not list it, and no request
        removes a single plate. Deleting the user frees them all.
        """
        item = dict(await self._local_user(user_id))
        item.pop("QrCodeUrl", None)
        item["Schedule-Relay"] = item.get("ScheduleRelay", "")
        item["LicensePlate"] = _plates([plate])
        await self._change("user", "set", item)

    async def delete_user(self, user_id: str) -> None:
        """Delete a local user."""
        raw = await self._local_user(user_id)
        await self._change("user", "del", {"ID": str(raw["ID"])})

    async def _local_user(self, user_id: str) -> dict[str, Any]:
        matches = [
            raw
            for raw in await self.raw_users()
            if str(raw.get("UserID")) == str(user_id)
        ]
        local = [raw for raw in matches if _is_local(raw)]
        if local:
            return local[0]
        if matches:
            raise CloudManaged(user_id)
        raise NotFound(user_id)

    async def add_schedule(
        self,
        name: str,
        *,
        start: str,
        end: str,
        days: list[str],
        date_start: str | None = None,
        date_end: str | None = None,
    ) -> None:
        """Create a daily, weekly or date-range schedule."""
        ranged = bool(date_start and date_end)
        if ranged and not days:
            days = list(DAYS)
        item: dict[str, Any] = {
            "Type": "0" if ranged else "1" if days else "2",
            "Name": name,
            "TimeStart": start,
            "TimeEnd": end,
        }
        if days:
            item["Week"] = "".join(sorted(str(_WEEK_DIGIT[d]) for d in days))
            item.update({key: str(int(d in days)) for d, key in DAYS.items()})
        if ranged:
            item["DateStart"] = str(date_start)
            item["DateEnd"] = str(date_end)
        await self._change("schedule", "add", item)

    async def delete_schedule(self, code: str) -> None:
        """Delete a local schedule by its code."""
        for schedule in await self.schedules():
            if schedule.code == str(code):
                if schedule.factory or not schedule.local:
                    raise CloudManaged(code)
                await self._change("schedule", "del", {"ID": schedule.id})
                return
        raise NotFound(code)


class NotFound(AkuvoxError):
    """No such user or schedule."""


class CloudManaged(AkuvoxError):
    """Managed by the cloud or by the firmware, not editable from here."""


def _num(value: str) -> int:
    return int(value) if value.isdigit() else 0


def _letters(data: dict[str, Any], prefix: str) -> dict[str, bool]:
    return {
        key[len(prefix) :]: str(value) == "1"
        for key, value in data.items()
        if re.fullmatch(rf"{prefix}[A-Z]", key)
    }


def _plates(plates: list[str]) -> list[dict[str, str]]:
    return [{"Code": p, "LongTermEnable": "1"} for p in plates]


def _schedule_fields(codes: list[str], relay: int = 1) -> dict[str, str]:
    # The firmware family reads one of two spellings of this key.
    value = ",".join(f"{code}-{relay}" for code in codes)
    return {"ScheduleRelay": value, "Schedule-Relay": value}
