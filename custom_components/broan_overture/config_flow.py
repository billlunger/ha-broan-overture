"""Config flow for Broan-NuTone Overture."""

from __future__ import annotations

import time
from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import BroanOvertureApi, BroanOvertureAuthError, BroanOvertureError
from .const import (
    CONF_ACCESS_TOKEN,
    CONF_EXPIRES_AT,
    CONF_HOME_ID,
    CONF_HOME_NAME,
    CONF_REFRESH_TOKEN,
    CONF_REFRESHED_AT,
    CONF_TOKEN_TYPE,
    DOMAIN,
)


class BroanOvertureConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Broan-NuTone Overture."""

    VERSION = 1

    def __init__(self) -> None:
        self._token: dict[str, Any] | None = None
        self._username: str | None = None
        self._password: str | None = None
        self._homes: list[dict[str, Any]] = []
        self._reauth_entry: ConfigEntry | None = None

    async def async_step_user(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> config_entries.ConfigFlowResult:
        """Handle the initial step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            api = BroanOvertureApi(async_get_clientsession(self.hass))
            username = user_input[CONF_USERNAME]
            try:
                token = await api.async_login(username, user_input[CONF_PASSWORD])
                homes = await api.async_get_homes(
                    token[CONF_ACCESS_TOKEN],
                    token.get(CONF_TOKEN_TYPE, "Bearer"),
                )
            except BroanOvertureAuthError:
                errors["base"] = "invalid_auth"
            except BroanOvertureError:
                errors["base"] = "cannot_connect"
            except Exception:
                errors["base"] = "unknown"
            else:
                if not homes:
                    errors["base"] = "no_homes"
                else:
                    self._token = token
                    self._username = username
                    self._password = user_input[CONF_PASSWORD]
                    self._homes = homes
                    if len(homes) == 1:
                        return await self._async_create_entry(homes[0])
                    return await self.async_step_home()

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_USERNAME): str,
                    vol.Required(CONF_PASSWORD): str,
                }
            ),
            errors=errors,
        )

    async def async_step_home(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> config_entries.ConfigFlowResult:
        """Select a home if the account has more than one."""
        if user_input is not None:
            selected = user_input[CONF_HOME_ID]
            for home in self._homes:
                if home.get(CONF_HOME_ID) == selected:
                    return await self._async_create_entry(home)

        homes = {
            str(home[CONF_HOME_ID]): home.get(CONF_HOME_NAME, home[CONF_HOME_ID])
            for home in self._homes
            if home.get(CONF_HOME_ID)
        }
        return self.async_show_form(
            step_id="home",
            data_schema=vol.Schema({vol.Required(CONF_HOME_ID): vol.In(homes)}),
            errors={},
        )

    async def async_step_reauth(
        self,
        entry_data: dict[str, Any],
    ) -> config_entries.ConfigFlowResult:
        """Handle reauthentication."""
        self._reauth_entry = self._get_reauth_entry()
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> config_entries.ConfigFlowResult:
        """Prompt for fresh account credentials."""
        errors: dict[str, str] = {}
        entry = self._reauth_entry or self._get_reauth_entry()

        if user_input is not None:
            api = BroanOvertureApi(async_get_clientsession(self.hass))
            username = user_input[CONF_USERNAME]
            try:
                token = await api.async_login(username, user_input[CONF_PASSWORD])
                homes = await api.async_get_homes(
                    token[CONF_ACCESS_TOKEN],
                    token.get(CONF_TOKEN_TYPE, "Bearer"),
                )
            except BroanOvertureAuthError:
                errors["base"] = "invalid_auth"
            except BroanOvertureError:
                errors["base"] = "cannot_connect"
            except Exception:
                errors["base"] = "unknown"
            else:
                home_id = entry.data[CONF_HOME_ID]
                matching_home = next(
                    (
                        home
                        for home in homes
                        if str(home.get(CONF_HOME_ID)) == str(home_id)
                    ),
                    None,
                )
                if matching_home is None:
                    errors["base"] = "wrong_account"
                else:
                    refreshed_at = time.time()
                    await self.async_set_unique_id(f"{username.lower()}:{home_id}")
                    self._abort_if_unique_id_mismatch()
                    return self.async_update_reload_and_abort(
                        entry,
                        data_updates={
                            CONF_USERNAME: username,
                            CONF_PASSWORD: user_input[CONF_PASSWORD],
                            CONF_HOME_NAME: matching_home.get(
                                CONF_HOME_NAME,
                                entry.data.get(CONF_HOME_NAME, home_id),
                            ),
                            CONF_ACCESS_TOKEN: token[CONF_ACCESS_TOKEN],
                            CONF_REFRESH_TOKEN: token[CONF_REFRESH_TOKEN],
                            CONF_TOKEN_TYPE: token.get(CONF_TOKEN_TYPE, "Bearer"),
                            CONF_EXPIRES_AT: refreshed_at
                            + int(token.get("expires_in", 0)),
                            CONF_REFRESHED_AT: refreshed_at,
                        },
                    )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_USERNAME,
                        default=entry.data.get(CONF_USERNAME, ""),
                    ): str,
                    vol.Required(CONF_PASSWORD): str,
                }
            ),
            errors=errors,
        )

    async def _async_create_entry(
        self,
        home: dict[str, Any],
    ) -> config_entries.ConfigFlowResult:
        """Create the config entry."""
        assert self._token is not None
        assert self._username is not None
        assert self._password is not None

        home_id = str(home[CONF_HOME_ID])
        home_name = home.get(CONF_HOME_NAME, home_id)
        refreshed_at = time.time()
        await self.async_set_unique_id(f"{self._username.lower()}:{home_id}")
        self._abort_if_unique_id_configured()

        return self.async_create_entry(
            title=str(home_name),
            data={
                CONF_USERNAME: self._username,
                CONF_PASSWORD: self._password,
                CONF_HOME_ID: home_id,
                CONF_HOME_NAME: home_name,
                CONF_ACCESS_TOKEN: self._token[CONF_ACCESS_TOKEN],
                CONF_REFRESH_TOKEN: self._token[CONF_REFRESH_TOKEN],
                CONF_TOKEN_TYPE: self._token.get(CONF_TOKEN_TYPE, "Bearer"),
                CONF_EXPIRES_AT: refreshed_at + int(self._token.get("expires_in", 0)),
                CONF_REFRESHED_AT: refreshed_at,
            },
        )
