"""A simulated A08S speaking real HTTP on localhost."""

from __future__ import annotations

import copy
from datetime import datetime, timedelta
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

DOMAIN = "akuvox_a08s"
MAC = "02:00:00:00:00:01"
P = "Config.DoorSetting."


class FakeA08S:
    """State and handlers."""

    def __init__(self) -> None:
        self.status = 200
        self.relay = 0
        self.input_a = 0
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.next_id = 10
        self.hidden: dict[str, list[str]] = {}
        self.users = [
            self.user("1", "1", "Anna", PrivatePIN="99887766"),
            self.user("2", "2", "Cloudy", Source="Cloud", SourceType="2"),
        ]
        self.schedules = [
            {
                "ID": "1",
                "DisplayID": "1001",
                "Name": "Always",
                "Type": "2",
                "SourceType": "1",
                "TimeStart": "00:00",
                "TimeEnd": "23:59",
            },
            {
                "ID": "3",
                "DisplayID": "3",
                "Name": "Office",
                "Type": "1",
                "Mon": "1",
                "SourceType": "1",
                "TimeStart": "08:00",
                "TimeEnd": "18:00",
            },
        ]
        self.log: list[dict[str, Any]] = []
        self.config = {
            f"{P}INPUTA.Enable": "1",
            f"{P}INPUTA.Option": "0",
            f"{P}INPUTB.Enable": "0",
            f"{P}INPUTB.Option": "0",
            f"{P}BLE.Enable": "1",
            f"{P}CARD.NFCEnable": "2",
            f"{P}PASSWORD.KeypadEnable": "1",
            f"{P}RELAY.HoldDelayA": "5",
            f"{P}RELAY.RelayAType": "0",
            f"{P}TAMPERALARM.Enable": "0",
            "Config.Features.ACTIONURL.Enable": "0",
            "Config.Features.ACTIONURL.ValidCodeEntered": "",
            "Config.Features.ACTIONURL.RelayATriggered": "http://other/x",
            "Config.Settings.WEB_LOGIN.Password": "topsecret",
        }

    @staticmethod
    def user(id_: str, user_id: str, name: str, **extra: Any) -> dict[str, Any]:
        return {
            "ID": id_,
            "UserID": user_id,
            "Name": name,
            "PrivatePIN": "",
            "CardCode": "",
            "ScheduleRelay": "1001-1",
            "Source": "Local",
            "SourceType": "1",
            "BlePairStatus": "0",
            "BLE_KEY_ID": "blesecret",
            "LicensePlate": [],
            **extra,
        }

    def access(
        self,
        name: str,
        kind: str,
        ok: bool = True,
        code: str = "1234",
        when: datetime | None = None,
    ) -> None:
        when = when or dt_util.now().replace(tzinfo=None)
        self.next_id += 1
        self.log.insert(
            0,
            {
                "ID": str(self.next_id),
                "Name": name,
                "Type": kind,
                "Code": code,
                "Date": when.strftime("%Y-%m-%d"),
                "Time": when.strftime("%H:%M:%S"),
                "Relay": "A",
                "Reader": "",
                "Status": "Success" if ok else "Failed",
            },
        )

    async def handle(self, request: web.Request) -> web.Response:
        if self.status != 200:
            return web.Response(status=self.status)
        path = request.path.removeprefix("/api").strip("/")
        page = int(request.query.get("page", 1))
        if request.method == "POST":
            code = self.post(path, await request.json())
            return self.reply(None, code, "OK" if code >= 0 else "Failed")
        if path == "user/get":
            return self.reply(
                {"num": len(self.users), "item": self.users[(page - 1) * 2 : page * 2]}
            )
        if path == "schedule/get":
            return self.reply({"num": 2, "item": self.schedules if page == 1 else []})
        if path == "doorlog/get":
            return self.reply({"item": self.log[(page - 1) * 5 : page * 5]})
        answers = {
            "system/info": {
                "Status": {
                    "MAC": MAC.upper(),
                    "Model": "A08S",
                    "FirmwareVersion": "1.2.3",
                    "HardwareVersion": "4",
                },
                "Connect": {"ServerMode": "2", "Location": "Porch"},
            },
            "system/status": {"UpTime": 3600},
            "relay/status": {"RelayA": self.relay},
            "input/status": {"InputA": self.input_a, "InputB": 0},
            "config/get": self.config,
        }
        if path not in answers:
            return self.reply(None, -1, "No hanlders for this request")
        return self.reply(answers[path])

    @staticmethod
    def reply(data: Any, code: int = 0, message: str = "") -> web.Response:
        return web.json_response(
            {"retcode": code, "action": "", "message": message, "data": data or {}}
        )

    def post(self, path: str, body: dict[str, Any]) -> int:
        self.calls.append((path, copy.deepcopy(body)))
        data, action = body.get("data", {}), body["action"]
        if path == "user/set":
            for item in data["item"]:
                if action == "del":
                    self.users = [u for u in self.users if u["ID"] != item["ID"]]
                    self.hidden.pop(item["ID"], None)
                    continue
                codes = [p["Code"] for p in item.pop("LicensePlate", [])]
                if action == "add":
                    if any(c in used for c in codes for used in self.hidden.values()):
                        return -1
                    self.next_id += 1
                    item["ID"] = str(self.next_id)
                    self.users.append({**self.user(item["ID"], "", ""), **item})
                else:
                    next(u for u in self.users if u["ID"] == item["ID"]).update(item)
                self.hidden.setdefault(item["ID"], []).extend(codes)
            return len(data["item"])
        elif path == "config/set":
            self.config.update(data)
        elif path == "relay/trig":
            self.relay = 1
        elif action == "check_license_plate":
            plate = data["LicensePlate"]
            owner = next(
                (
                    u["Name"]
                    for u in self.users
                    if plate in self.hidden.get(u["ID"], [])
                ),
                None,
            )
            self.access(owner or "Visitor", "License Plate", bool(owner), plate)
        return 0


@pytest.fixture(autouse=True)
def _custom(enable_custom_integrations, socket_enabled) -> None:
    """Load integrations from this repository and allow localhost."""


@pytest.fixture
async def device():
    """Run the simulated device."""
    fake = FakeA08S()
    app = web.Application()
    app.router.add_route("*", "/{tail:.*}", fake.handle)
    server = TestServer(app)
    await server.start_server()
    fake.host = f"127.0.0.1:{server.port}"
    yield fake
    await server.close()


def entry_data(device: FakeA08S) -> dict[str, Any]:
    return {
        "host": device.host,
        "ssl": False,
        "verify_ssl": False,
        "auth": "none",
        "webhook_id": "hook",
    }


@pytest.fixture
async def entry(hass, device):
    """Set up the integration."""
    device.access(
        "Anna", "PIN", when=dt_util.now().replace(tzinfo=None) - timedelta(days=1)
    )
    item = MockConfigEntry(
        domain=DOMAIN, title="Akuvox A08S", unique_id=MAC, data=entry_data(device)
    )
    item.add_to_hass(hass)
    assert await hass.config_entries.async_setup(item.entry_id)
    await hass.async_block_till_done()
    return item
