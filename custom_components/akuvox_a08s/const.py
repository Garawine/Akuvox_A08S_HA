"""Constants for the Akuvox A08S integration."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "akuvox_a08s"

CONF_AUTH: Final = "auth"
CONF_PUSH: Final = "push"
CONF_WEBHOOK_ID: Final = "webhook_id"

AUTH_NONE: Final = "none"
AUTH_BASIC: Final = "basic"
AUTH_DIGEST: Final = "digest"

DEFAULT_SCAN_INTERVAL: Final = 3
MIN_SCAN_INTERVAL: Final = 2
MAX_SCAN_INTERVAL: Final = 60
SETTINGS_INTERVAL: Final = 300

EVENT_ACCESS: Final = f"{DOMAIN}_access"
EVENT_TAMPER: Final = f"{DOMAIN}_tamper"

METHODS: Final = [
    "pin",
    "card",
    "nfc",
    "ble",
    "qr",
    "license_plate",
    "face",
    "other",
]

SCHEDULE_ALWAYS: Final = "1001"

# Configuration keys
KEY_BLE: Final = "Config.DoorSetting.BLE.Enable"
KEY_NFC: Final = "Config.DoorSetting.CARD.NFCEnable"
KEY_CARD_IC: Final = "Config.DoorSetting.CARD.ICEnable"
KEY_CARD_ID: Final = "Config.DoorSetting.CARD.IDEnable"
KEY_KEYPAD: Final = "Config.DoorSetting.PASSWORD.KeypadEnable"
KEY_QR: Final = "Config.DoorSetting.RELAY.RelayOnQRCode"
KEY_TAMPER: Final = "Config.DoorSetting.TAMPERALARM.Enable"
KEY_STATUS_LIGHT: Final = "Config.DoorSetting.LED.StatusLightEnable"
KEY_INPUT: Final = "Config.DoorSetting.INPUT"
KEY_RELAY: Final = "Config.DoorSetting.RELAY."
KEY_ACTION: Final = "Config.Features.ACTIONURL."
KEY_ACTION_ENABLE: Final = f"{KEY_ACTION}Enable"

# Device action URL -> event name sent to our webhook. No credential is sent:
# the notification only says "something happened", details come from the log.
PUSH_EVENTS: Final[dict[str, str]] = {
    "RelayATriggered": "relay",
    "RelayAClosed": "relay",
    "InputATriggered": "input",
    "InputAClosed": "input",
    "InputBTriggered": "input",
    "InputBClosed": "input",
    "ValidCodeEntered": "access",
    "InvalidCodeEntered": "access",
    "ValidCardEntered": "access",
    "InvalidCardEntered": "access",
    "ValidQRCodeEntered": "access",
    "InvalidQRCodeEntered": "access",
    "AlarmTriggered": "tamper",
}

# set_config accepts only these groups, never network, API or passwords.
CONFIG_ALLOWED: Final = (
    r"^Config\.DoorSetting\."
    r"(RELAY|BLE|CARD|RFCARD|LED|TAMPERALARM|Audio|INPUTA|INPUTB|KEYPAD)\.[A-Za-z0-9]+$"
)
CONFIG_DENIED: Final = r"(?i)(url|pwd|passw|user|server|http|ftp|sip|dtmf|encrypt)"
