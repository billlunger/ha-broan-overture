"""Data coordinator for Broan-NuTone Overture."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    BroanOvertureApi,
    BroanOvertureAuthError,
    BroanOvertureError,
    BroanOvertureHttpError,
)
from .const import (
    CONF_ACCESS_TOKEN,
    CONF_EXPIRES_AT,
    CONF_HOME_ID,
    CONF_HOME_NAME,
    CONF_REFRESH_TOKEN,
    CONF_REFRESHED_AT,
    CONF_TOKEN_TYPE,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    FAILED_REFRESH_RETRY_INTERVAL,
    PROACTIVE_REFRESH_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)


class BroanOvertureCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Fetch Overture device state."""

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: ConfigEntry,
        api: BroanOvertureApi,
    ) -> None:
        super().__init__(
            hass,
            logger=_LOGGER,
            name=DOMAIN,
            update_interval=DEFAULT_SCAN_INTERVAL,
            config_entry=config_entry,
        )
        self._api = api
        self._refresh_lock = asyncio.Lock()
        self._username = config_entry.data.get(CONF_USERNAME)
        self._password = config_entry.data.get(CONF_PASSWORD)
        self._access_token = config_entry.data[CONF_ACCESS_TOKEN]
        self._refresh_token = config_entry.data[CONF_REFRESH_TOKEN]
        self._token_type = config_entry.data.get(CONF_TOKEN_TYPE, "Bearer")
        self._expires_at = float(config_entry.data.get(CONF_EXPIRES_AT, 0))
        self._refreshed_at = float(config_entry.data.get(CONF_REFRESHED_AT, 0))
        self._next_refresh_attempt_at = 0.0
        self.home_id = config_entry.data[CONF_HOME_ID]
        self.home_name = config_entry.data.get(CONF_HOME_NAME, self.home_id)

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch latest state from the API."""
        try:
            payload = await self._async_fetch_device_details()
        except BroanOvertureAuthError:
            try:
                await self._async_recover_token(
                    stale_access_token=self._access_token,
                )
                payload = await self._async_fetch_device_details()
            except BroanOvertureAuthError as err:
                raise ConfigEntryAuthFailed("Authentication failed") from err
            except BroanOvertureError as err:
                raise UpdateFailed(str(err)) from err
        except BroanOvertureHttpError as err:
            if err.status != 400:
                raise UpdateFailed(str(err)) from err
            try:
                await self._async_recover_token(
                    stale_access_token=self._access_token,
                )
                payload = await self._async_fetch_device_details()
            except BroanOvertureAuthError as auth_err:
                raise ConfigEntryAuthFailed("Authentication failed") from auth_err
            except BroanOvertureError as retry_err:
                raise UpdateFailed(str(retry_err)) from retry_err
        except BroanOvertureError as err:
            raise UpdateFailed(str(err)) from err

        await self._async_proactive_refresh_if_needed()
        return _parse_device_details(payload)

    async def _async_fetch_device_details(self) -> dict[str, Any]:
        """Fetch device details with the current access token."""
        return await self._api.async_get_all_device_details(
            self._access_token,
            self._token_type,
            self.home_id,
        )

    async def async_get_device_history(
        self,
        device_id: str,
        property_name: str,
        start_ms: int,
        end_ms: int,
    ) -> list[dict[str, Any]]:
        """Fetch device history with refresh-on-401 retry."""
        try:
            return await self._api.async_get_device_history(
                self._access_token,
                self._token_type,
                self.home_id,
                device_id,
                property_name,
                start_ms,
                end_ms,
            )
        except BroanOvertureAuthError:
            await self._async_recover_token(stale_access_token=self._access_token)
            return await self._api.async_get_device_history(
                self._access_token,
                self._token_type,
                self.home_id,
                device_id,
                property_name,
                start_ms,
                end_ms,
            )

    async def _async_proactive_refresh_if_needed(self) -> None:
        """Refresh periodically after a successful poll."""
        if not self._should_refresh_token():
            return

        try:
            await self._async_recover_token(only_if_due=True)
        except BroanOvertureError as err:
            self._next_refresh_attempt_at = (
                time.time() + FAILED_REFRESH_RETRY_INTERVAL.total_seconds()
            )
            _LOGGER.debug(
                "Proactive token refresh failed; current access token still "
                "works, so retrying later",
                exc_info=err,
            )

    def _should_refresh_token(self) -> bool:
        """Return whether token rotation should be attempted."""
        now = time.time()
        if now < self._next_refresh_attempt_at:
            return False
        if self._expires_at and now >= self._expires_at - 120:
            return True
        if not self._refreshed_at:
            return True
        return now >= (self._refreshed_at + PROACTIVE_REFRESH_INTERVAL.total_seconds())

    async def _async_recover_token(
        self,
        *,
        stale_access_token: str | None = None,
        only_if_due: bool = False,
    ) -> None:
        """Refresh OAuth tokens, falling back to a password grant."""
        async with self._refresh_lock:
            if stale_access_token is not None and (
                self._access_token != stale_access_token
            ):
                return
            if only_if_due and not self._should_refresh_token():
                return

            try:
                token = await self._api.async_refresh_token(self._refresh_token)
            except BroanOvertureAuthError:
                if not self._username or not self._password:
                    raise
                _LOGGER.info(
                    "Broan refresh token was rejected; recovering with the stored "
                    "account credential"
                )
                token = await self._api.async_login(
                    self._username,
                    self._password,
                )
            refreshed_at = time.time()

            self._access_token = token[CONF_ACCESS_TOKEN]
            self._refresh_token = token.get(
                CONF_REFRESH_TOKEN,
                self._refresh_token,
            )
            self._token_type = token.get(CONF_TOKEN_TYPE, "Bearer")
            self._expires_at = refreshed_at + int(token.get("expires_in", 0))
            self._refreshed_at = refreshed_at
            self._next_refresh_attempt_at = 0.0

            self.hass.config_entries.async_update_entry(
                self.config_entry,
                data={
                    **self.config_entry.data,
                    CONF_ACCESS_TOKEN: self._access_token,
                    CONF_REFRESH_TOKEN: self._refresh_token,
                    CONF_TOKEN_TYPE: self._token_type,
                    CONF_EXPIRES_AT: self._expires_at,
                    CONF_REFRESHED_AT: self._refreshed_at,
                },
            )


def _parse_device_details(payload: dict[str, Any]) -> dict[str, Any]:
    """Normalize the allDeviceDetails payload for entities."""
    rooms: dict[str, dict[str, Any]] = {}
    devices: dict[str, dict[str, Any]] = {}

    for room in payload.get("userHomeRoomsDevicesDetails", []):
        if not isinstance(room, dict):
            continue
        room_id = str(room.get("roomId", ""))
        room_data = {
            "room_id": room_id,
            "room_name": room.get("roomName"),
            "room_type": room.get("roomType"),
            "iaq_index": room.get("iaqIndex"),
        }
        if room_id:
            rooms[room_id] = room_data

        for device in room.get("deviceDetailsDTOs", []):
            if not isinstance(device, dict):
                continue
            device_id = device.get("deviceId")
            if not device_id:
                continue
            normalized = dict(device)
            normalized["_room_id"] = room_id
            normalized["_room_name"] = room_data["room_name"]
            normalized["_room_type"] = room_data["room_type"]
            devices[str(device_id)] = normalized

    return {
        "raw": payload,
        "rooms": rooms,
        "devices": devices,
    }
