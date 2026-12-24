"""End-to-end tests against the simulated device."""

import json
from pathlib import Path

import pytest
import voluptuous as vol
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import async_capture_events

from custom_components.akuvox_a08s.diagnostics import (
    async_get_config_entry_diagnostics,
)

from .conftest import DOMAIN, MAC, P, entry_data

BASE = Path(__file__).parent.parent / "custom_components" / DOMAIN


def eid(hass, platform, key):
    found = er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"{MAC}_{key}")
    assert found, key
    return found


def state(hass, platform, key):
    return hass.states.get(eid(hass, platform, key))


async def call(hass, action, response=False, /, **data):
    return await hass.services.async_call(
        DOMAIN, action, data, blocking=True, return_response=response
    )


async def refresh(hass, entry):
    await entry.runtime_data.live.async_refresh()
    await hass.async_block_till_done()


async def test_states(hass, entry):
    assert state(hass, "lock", "relay_a").state == "locked"
    assert state(hass, "binary_sensor", "online").state == "on"
    assert state(hass, "binary_sensor", "cloud").state == "on"
    assert state(hass, "sensor", "users").state == "2"
    assert state(hass, "sensor", "schedules").state == "2"
    assert state(hass, "sensor", "last_access").state == "Anna"
    assert state(hass, "sensor", "last_method").state == "pin"
    assert state(hass, "sensor", "granted_today").state == "0"
    assert state(hass, "switch", "nfc").state == "on"
    assert state(hass, "number", "hold_a").state == "5"
    # Existing entries are not replayed at start
    assert state(hass, "event", "access").state == "unknown"


async def test_new_access(hass, device, entry):
    events = async_capture_events(hass, f"{DOMAIN}_access")
    device.access("Anna", "PIN", code="99887766")
    device.access("Visitor", "QR Code", ok=False, code="qrsecret")
    await refresh(hass, entry)
    assert [(e.data["name"], e.data["method"], e.data["granted"]) for e in events] == [
        ("Anna", "pin", True),
        (None, "qr", False),
    ]
    assert events[0].data["device_id"]
    assert state(hass, "event", "access").attributes["event_type"] == "denied"
    assert state(hass, "sensor", "granted_today").state == "1"
    assert state(hass, "sensor", "denied_today").state == "1"
    await refresh(hass, entry)
    assert len(events) == 2


async def test_burst_over_one_page_and_cleared_log(hass, device, entry):
    events = async_capture_events(hass, f"{DOMAIN}_access")
    for n in range(12):
        device.access(f"U{n}", "BLE")
    await refresh(hass, entry)
    assert [e.data["name"] for e in events] == [f"U{n}" for n in range(12)]
    device.log.clear()
    await refresh(hass, entry)
    device.next_id = 0
    device.access("After", "Card")
    await refresh(hass, entry)
    assert events[-1].data["name"] == "After"
    assert len(events) == 13


async def test_unlock(hass, device, entry):
    await hass.services.async_call(
        "lock", "unlock", {"entity_id": eid(hass, "lock", "relay_a")}, blocking=True
    )
    assert device.calls[-1][1]["data"] == {"num": 1, "mode": 0, "level": 0, "delay": 5}
    await refresh(hass, entry)
    assert state(hass, "lock", "relay_a").state == "unlocked"
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "lock", "lock", {"entity_id": eid(hass, "lock", "relay_a")}, blocking=True
        )


async def test_offline_and_back(hass, device, entry):
    device.status = 403
    await refresh(hass, entry)
    assert state(hass, "binary_sensor", "online").state == "off"
    assert state(hass, "lock", "relay_a").state == "unavailable"
    device.status = 200
    await refresh(hass, entry)
    assert state(hass, "binary_sensor", "online").state == "on"


async def test_user_lifecycle(hass, device, entry):
    made = await call(
        hass,
        "add_user",
        True,
        name="Test",
        plates="ab 123-cd",
        schedules="1001, 3",
        pin="",
    )
    uid = made["user_id"]
    assert uid == "3"
    raw = device.users[-1]
    assert device.hidden[raw["ID"]] == ["AB123CD"]
    assert raw["ScheduleRelay"] == "1001-1,3-1"
    assert state(hass, "sensor", "users").state == "3"
    await call(hass, "add_plate", user_id=uid, plate="ZZ999ZZ")
    await call(hass, "update_user", user_id=uid, name="Test 2", pin="4321")
    raw = device.users[-1]
    assert (raw["Name"], raw["PrivatePIN"]) == ("Test 2", "4321")
    assert raw["ScheduleRelay"] == "1001-1,3-1"
    assert device.hidden[raw["ID"]] == ["AB123CD", "ZZ999ZZ"]
    # The device does not list these plates, the integration remembers them
    assert "LicensePlate" not in device.calls[-1][1]["data"]["item"][0]
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    users = (await call(hass, "get_users", True))["users"]
    assert users[-1]["plates"] == ["AB123CD", "ZZ999ZZ"]
    with pytest.raises(HomeAssistantError) as err:
        await call(hass, "add_user", name="Twin", plates="AB123CD")
    assert err.value.translation_key == "rejected"
    await call(hass, "check_plate", plate="zz 999 zz")
    await refresh(hass, entry)
    last = state(hass, "sensor", "last_access")
    assert (last.state, last.attributes["plate"]) == ("Test 2", "ZZ999ZZ")
    await call(hass, "delete_user", user_id=uid)
    assert [u["Name"] for u in device.users] == ["Anna", "Cloudy"]


async def test_refusals(hass, device, entry):
    with pytest.raises(HomeAssistantError):
        await call(hass, "delete_user", user_id="2")
    with pytest.raises(HomeAssistantError):
        await call(hass, "delete_user", user_id="77")
    with pytest.raises(HomeAssistantError):
        await call(hass, "delete_schedule", code="1001")
    with pytest.raises(ServiceValidationError):
        await call(hass, "add_user", name="Nobody")
    with pytest.raises(vol.Invalid):
        await call(hass, "add_user", name="X", pin="12")
    for key in (
        "Config.Settings.WEB_LOGIN.Password",
        "Config.DoorSetting.HTTPAPI.Enable",
        f"{P}PASSWORD.PublicKey",
        f"{P}RELAY.UserName",
    ):
        with pytest.raises(ServiceValidationError):
            await call(hass, "set_config", key=key, value="1")
    assert device.calls == []


async def test_schedules(hass, device, entry):
    await call(
        hass,
        "add_schedule",
        name="Work",
        start="08:00",
        end="17:30",
        days=["mon", "sun"],
        date_start="",
        date_end="",
    )
    item = device.calls[-1][1]["data"]["item"][0]
    assert (item["Type"], item["Week"], item["Mon"], item["Tue"]) == (
        "1",
        "01",
        "1",
        "0",
    )
    await call(
        hass,
        "add_schedule",
        name="Trip",
        start="00:00",
        end="23:59",
        date_start="2026-12-24",
        date_end="2026-12-31",
    )
    item = device.calls[-1][1]["data"]["item"][0]
    assert (item["Type"], item["DateStart"], item["Thur"]) == ("0", "20261224", "1")
    await call(hass, "delete_schedule", code="3")
    assert device.calls[-1][1]["data"] == {"item": [{"ID": "3"}]}


async def test_settings(hass, device, entry):
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": eid(hass, "switch", "ble")}, blocking=True
    )
    assert device.config[f"{P}BLE.Enable"] == "0"
    assert state(hass, "switch", "ble").state == "off"
    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": eid(hass, "number", "hold_a"), "value": 3},
        blocking=True,
    )
    assert device.config[f"{P}RELAY.HoldDelayA"] == "3"


async def test_simulated_plate_button(hass, device, entry):
    press = {"entity_id": eid(hass, "button", "simulate_plate")}
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call("button", "press", press, blocking=True)
    await hass.services.async_call(
        "text",
        "set_value",
        {"entity_id": eid(hass, "text", "test_plate"), "value": "zz 000 zz"},
        blocking=True,
    )
    await hass.services.async_call("button", "press", press, blocking=True)
    assert device.calls[-1][1]["data"] == {"LicensePlate": "ZZ000ZZ"}


async def test_no_secret_leaves(hass, device, entry):
    device.access("Anna", "PIN", code="99887766")
    await refresh(hass, entry)
    seen = json.dumps(
        [
            [s.as_dict() for s in hass.states.async_all()],
            await call(hass, "get_users", True),
            await call(hass, "get_log", True),
            await async_get_config_entry_diagnostics(hass, entry),
        ],
        default=str,
    )
    for secret in ("99887766", "blesecret", "topsecret"):
        assert secret not in seen


async def test_push(hass, device, entry):
    assert (
        device.config["Config.Features.ACTIONURL.RelayATriggered"] == "http://other/x"
    )
    hass.config.internal_url = "http://192.0.2.1:8123"
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(
        flow["flow_id"], {"scan_interval": 5, "push": True}
    )
    await hass.async_block_till_done()
    url = device.config["Config.Features.ACTIONURL.ValidCodeEntered"]
    assert url == "http://192.0.2.1:8123/api/webhook/hook?e=access"
    assert device.config["Config.Features.ACTIONURL.Enable"] == "1"
    assert entry.runtime_data.live.update_interval.total_seconds() == 5
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(
        flow["flow_id"], {"scan_interval": 5, "push": False}
    )
    await hass.async_block_till_done()
    assert device.config["Config.Features.ACTIONURL.ValidCodeEntered"] == ""


async def test_config_flow(hass, device):
    data = {k: v for k, v in entry_data(device).items() if k != "webhook_id"}
    device.status = 403
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    flow = await hass.config_entries.flow.async_configure(flow["flow_id"], data)
    assert flow["errors"] == {"base": "refused"}
    flow = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {**data, "host": "127.0.0.1:1"}
    )
    assert flow["errors"] == {"base": "cannot_connect"}
    device.status = 200
    flow = await hass.config_entries.flow.async_configure(flow["flow_id"], data)
    assert flow["type"] == "create_entry"
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id}
    )
    flow = await hass.config_entries.flow.async_configure(flow["flow_id"], data)
    assert flow["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert await hass.config_entries.async_unload(entry.entry_id)


def test_translations_match():
    def keys(node, path=""):
        if not isinstance(node, dict):
            return {path}
        return set().union(*(keys(v, f"{path}/{k}") for k, v in node.items()))

    files = [
        json.loads((BASE / f).read_text())
        for f in ("strings.json", "translations/en.json", "translations/it.json")
    ]
    assert keys(files[0]) == keys(files[1]) == keys(files[2])


async def test_inputs(hass, device, entry):
    # Triggers on low level: low is on, high is at rest; B is disabled
    assert state(hass, "binary_sensor", "input_a").state == "on"
    assert state(hass, "binary_sensor", "input_b").state == "unavailable"
    device.input_a = 1
    await refresh(hass, entry)
    assert state(hass, "binary_sensor", "input_a").state == "off"
    device.config[f"{P}INPUTA.Option"] = "1"
    await entry.runtime_data.settings.async_refresh()
    await refresh(hass, entry)
    assert state(hass, "binary_sensor", "input_a").state == "on"
