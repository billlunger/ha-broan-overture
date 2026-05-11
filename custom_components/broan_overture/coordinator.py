"""Data coordinator for Broan-NuTone Overture."""

from __future__ import annotations

import logging
import time
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import BroanOvertureApi, BroanOvertureAuthError, BroanOvertureError
from .const import (
    CONF_ACCESS_TOKEN,
    CONF_EXPIRES_AT,
    CONF_HOME_ID,
    CONF_HOME_NAME,
    CONF_REFRESH_TOKEN,
    CONF_TOKEN_TYPE,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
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
        self._access_token = config_entry.data[CONF_ACCESS_TOKEN]
        self._refresh_token = config_entry.data[CONF_REFRESH_TOKEN]
        self._token_type = config_entry.data.get(CONF_TOKEN_TYPE, "Bearer")
        self._expires_at = float(config_entry.data.get(CONF_EXPIRES_AT, 0))
        self.home_id = config_entry.data[CONF_HOME_ID]
        self.home_name = config_entry.data.get(CONF_HOME_NAME, self.home_id)

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch latest state from the API."""
        try:
            await self._async_refresh_if_needed()
        except BroanOvertureAuthError as err:
            raise ConfigEntryAuthFailed("Authentication failed") from err
        except BroanOvertureError as err:
            raise UpdateFailed(str(err)) from err

        try:
            payload = await self._async_fetch_device_details()
        except BroanOvertureAuthError:
            try:
                await self._async_refresh_token()
                payload = await self._async_fetch_device_details()
            except BroanOvertureAuthError as err:
                raise ConfigEntryAuthFailed("Authentication failed") from err
            except BroanOvertureError as err:
                raise UpdateFailed(str(err)) from err
        except BroanOvertureError as err:
            raise UpdateFailed(str(err)) from err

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
            await self._async_refresh_token()
            return await self._api.async_get_device_history(
                self._access_token,
                self._token_type,
                self.home_id,
                device_id,
                property_name,
                start_ms,
                end_ms,
            )

    async def _async_refresh_if_needed(self) -> None:
        """Refresh the access token shortly before expiry."""
        if time.time() < self._expires_at - 120:
            return

        await self._async_refresh_token()

    async def _async_refresh_token(self) -> None:
        """Refresh and persist OAuth tokens."""
        token = await self._api.async_refresh_token(self._refresh_token)
        self._access_token = token[CONF_ACCESS_TOKEN]
        self._refresh_token = token[CONF_REFRESH_TOKEN]
        self._token_type = token.get(CONF_TOKEN_TYPE, "Bearer")
        self._expires_at = time.time() + int(token.get("expires_in", 0))

        self.hass.config_entries.async_update_entry(
            self.config_entry,
            data={
                **self.config_entry.data,
                CONF_ACCESS_TOKEN: self._access_token,
                CONF_REFRESH_TOKEN: self._refresh_token,
                CONF_TOKEN_TYPE: self._token_type,
                CONF_EXPIRES_AT: self._expires_at,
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
