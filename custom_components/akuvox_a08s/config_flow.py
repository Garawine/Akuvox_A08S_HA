"""Config flow."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.components import webhook
from homeassistant.config_entries import (
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_SCAN_INTERVAL,
    CONF_SSL,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
)
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.helpers.device_registry import format_mac

from . import make_client
from .api import AkuvoxAuthError, AkuvoxError
from .const import (
    AUTH_BASIC,
    AUTH_DIGEST,
    AUTH_NONE,
    CONF_AUTH,
    CONF_PUSH,
    CONF_WEBHOOK_ID,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)
from .coordinator import AkuvoxConfigEntry
from .push import async_clear_push

_LOGGER = logging.getLogger(__name__)

SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST): str,
        vol.Required(CONF_SSL, default=True): bool,
        vol.Required(CONF_VERIFY_SSL, default=True): bool,
        vol.Required(CONF_AUTH, default=AUTH_NONE): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=[AUTH_NONE, AUTH_BASIC, AUTH_DIGEST],
                translation_key=CONF_AUTH,
            )
        ),
        vol.Optional(CONF_USERNAME): str,
        vol.Optional(CONF_PASSWORD): selector.TextSelector(
            selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
        ),
    }
)


class AkuvoxConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up a device."""

    VERSION = 1

    async def _probe(self, data: dict[str, Any]) -> tuple[str, str, dict[str, str]]:
        """Return MAC, title and errors."""
        try:
            info = await make_client(self.hass, data).info()
        except AkuvoxAuthError:
            return "", "", {"base": "refused"}
        except AkuvoxError as err:
            _LOGGER.debug("Setup failed: %s", err)
            return "", "", {"base": "cannot_connect"}
        if not info.mac:
            return "", "", {"base": "cannot_connect"}
        return format_mac(info.mac), f"Akuvox {info.model or 'A08S'}", {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the address."""
        errors: dict[str, str] = {}
        if user_input is not None:
            mac, title, errors = await self._probe(user_input)
            if not errors:
                await self.async_set_unique_id(mac)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=title,
                    data={
                        **user_input,
                        CONF_WEBHOOK_ID: webhook.async_generate_id(),
                    },
                )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(SCHEMA, user_input),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change address or credentials."""
        entry = (
            self._get_reauth_entry()
            if self.source == "reauth"
            else self._get_reconfigure_entry()
        )
        errors: dict[str, str] = {}
        if user_input is not None:
            mac, _title, errors = await self._probe(user_input)
            if not errors:
                await self.async_set_unique_id(mac)
                self._abort_if_unique_id_mismatch(reason="wrong_device")
                return self.async_update_reload_and_abort(
                    entry,
                    data={
                        **user_input,
                        CONF_WEBHOOK_ID: entry.data[CONF_WEBHOOK_ID],
                    },
                )
        known = {k: v for k, v in entry.data.items() if k != CONF_PASSWORD}
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                SCHEMA, user_input or known
            ),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Credentials stopped working."""
        return await self.async_step_reconfigure()

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: AkuvoxConfigEntry) -> AkuvoxOptionsFlow:
        """Return the options flow."""
        return AkuvoxOptionsFlow()


class AkuvoxOptionsFlow(OptionsFlowWithReload):
    """Polling and notifications."""

    config_entry: AkuvoxConfigEntry

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the options."""
        options = self.config_entry.options
        if user_input is not None:
            if (
                options.get(CONF_PUSH)
                and not user_input[CONF_PUSH]
                and self.config_entry.state is ConfigEntryState.LOADED
            ):
                try:
                    await async_clear_push(self.config_entry)
                except AkuvoxError as err:
                    _LOGGER.warning("Cannot remove notification URLs: %s", err)
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_SCAN_INTERVAL,
                        default=options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
                    ): vol.All(
                        selector.NumberSelector(
                            selector.NumberSelectorConfig(
                                min=MIN_SCAN_INTERVAL,
                                max=MAX_SCAN_INTERVAL,
                                unit_of_measurement="s",
                                mode=selector.NumberSelectorMode.BOX,
                            )
                        ),
                        vol.Coerce(int),
                    ),
                    vol.Required(
                        CONF_PUSH, default=options.get(CONF_PUSH, False)
                    ): bool,
                }
            ),
        )
