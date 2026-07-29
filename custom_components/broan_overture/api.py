"""Async client for the Broan-NuTone Overture cloud API."""

from __future__ import annotations

import base64
import json
from typing import Any

from aiohttp import ClientError, ClientResponseError, ClientSession, ClientTimeout

from .const import CONF_HOME_ID, CONF_HOME_NAME

API_BASE = "https://overtureiot.broan-nutone.com/overturev2/api/v1/ciaq"
APP_KEY = "d671897a-9e42-4d9a-b846-73c65c560ece"
CLIENT_ID = "broan-ciaq-app.client.e48bfce9b047459a88ecc42daedd53e3"
CLIENT_SECRET = "7ee756bccd3ae031ef53d1a938ebf07f905f8819e77f79bf025794515941ec70"
REQUEST_TIMEOUT = ClientTimeout(total=30)


class BroanOvertureError(Exception):
    """Base API error."""


class BroanOvertureAuthError(BroanOvertureError):
    """Authentication failed."""


class BroanOvertureHttpError(BroanOvertureError):
    """HTTP error from the Overture API."""

    def __init__(self, status: int, body: str) -> None:
        super().__init__(f"HTTP {status}: {_trim_error_body(body)}")
        self.status = status
        self.body = body


class BroanOvertureApi:
    """Small wrapper around the Overture REST API."""

    def __init__(self, session: ClientSession) -> None:
        self._session = session

    async def async_login(self, username: str, password: str) -> dict[str, Any]:
        """Exchange username and password for OAuth tokens."""
        return await self._request(
            "POST",
            "oauth/token",
            params={
                "grant_type": "password",
                "username": username,
                "password": password,
            },
            authorization=_basic_authorization(),
            force_json_content_type=True,
        )

    async def async_refresh_token(self, refresh_token: str) -> dict[str, Any]:
        """Refresh OAuth tokens."""
        return await self._request(
            "POST",
            "oauth/token",
            params={
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
            },
            authorization=_basic_authorization(),
            force_json_content_type=True,
        )

    async def async_get_homes(
        self,
        access_token: str,
        token_type: str,
    ) -> list[dict[str, Any]]:
        """Return homes available to the authenticated user."""
        payload = await self._request(
            "GET",
            "user/getallhomesandUserInfo",
            authorization=_bearer_authorization(access_token, token_type),
        )
        if isinstance(payload, list):
            homes: list[dict[str, Any]] = []
            for home in payload:
                if not isinstance(home, dict):
                    continue
                home_id = home.get("homeId") or home.get(CONF_HOME_ID)
                if not home_id:
                    continue
                normalized = dict(home)
                normalized[CONF_HOME_ID] = str(home_id)
                normalized[CONF_HOME_NAME] = (
                    home.get("homeName") or home.get(CONF_HOME_NAME) or str(home_id)
                )
                homes.append(normalized)
            return homes
        raise BroanOvertureError("Unexpected homes response")

    async def async_get_all_device_details(
        self,
        access_token: str,
        token_type: str,
        home_id: str,
    ) -> dict[str, Any]:
        """Return room and device details for a home."""
        payload = await self._request(
            "GET",
            "user/allDeviceDetails",
            authorization=_bearer_authorization(access_token, token_type),
            home_id=home_id,
        )
        if isinstance(payload, dict):
            return payload
        raise BroanOvertureError("Unexpected device details response")

    async def async_get_device_history(
        self,
        access_token: str,
        token_type: str,
        home_id: str,
        device_id: str,
        property_name: str,
        start_ms: int,
        end_ms: int,
    ) -> list[dict[str, Any]]:
        """Return per-property time-series points for a device.

        Broan exposes history only for CO2 and TVOC; other propertyName values
        return HTTP 400 "Data not found". Response shape is
        {"deviceHistoryData": [{"timestamp": <epoch_ms>, "value": <float>}, ...]}
        at roughly 10-second resolution.
        """
        payload = await self._request(
            "GET",
            f"thingworx/user/device/history/{device_id}",
            params={
                "propertyName": property_name,
                "startDate": start_ms,
                "endDate": end_ms,
            },
            authorization=_bearer_authorization(access_token, token_type),
            home_id=home_id,
        )
        if isinstance(payload, dict):
            points = payload.get("deviceHistoryData")
            if isinstance(points, list):
                return points
        return []

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        authorization: str | None = None,
        home_id: str | None = None,
        force_json_content_type: bool = False,
    ) -> Any:
        """Make an API request."""
        url = f"{API_BASE.rstrip('/')}/{path.lstrip('/')}"
        headers = {
            "Accept": "application/json",
            "appKey": APP_KEY,
            "User-Agent": "HomeAssistant-BroanOverture/0.1",
        }
        if authorization:
            headers["Authorization"] = authorization
        if home_id:
            headers["home_id"] = str(home_id)
        if force_json_content_type:
            headers["Content-Type"] = "application/json"

        try:
            async with self._session.request(
                method,
                url,
                params=params,
                headers=headers,
                timeout=REQUEST_TIMEOUT,
            ) as response:
                body = await response.text()
                if _is_auth_error(response.status, body, path):
                    raise BroanOvertureAuthError(body)
                if response.status >= 400:
                    raise BroanOvertureHttpError(response.status, body)
        except BroanOvertureAuthError:
            raise
        except BroanOvertureHttpError:
            raise
        except ClientResponseError as err:
            raise BroanOvertureError(f"HTTP {err.status}: {err.message}") from err
        except ClientError as err:
            raise BroanOvertureError(str(err)) from err

        if not body:
            return None
        try:
            return json.loads(body)
        except json.JSONDecodeError as err:
            raise BroanOvertureError("API returned non-JSON response") from err


def _basic_authorization() -> str:
    raw = f"{CLIENT_ID}:{CLIENT_SECRET}".encode()
    return "Basic " + base64.b64encode(raw).decode("ascii")


def _bearer_authorization(access_token: str, token_type: str) -> str:
    return f"{token_type or 'Bearer'} {access_token}"


def _is_auth_error(status: int, body: str, path: str) -> bool:
    """Return whether the API error is an auth/token failure."""
    if status in (401, 403):
        return True
    if status == 400 and path.lstrip("/").startswith("oauth/token"):
        return True
    if status != 400:
        return False

    lowered = body.lower()
    return "token" in lowered and any(
        marker in lowered
        for marker in (
            "access",
            "auth",
            "bearer",
            "expired",
            "invalid",
            "unauthorized",
        )
    )


def _trim_error_body(body: str) -> str:
    """Return a readable single-line API error body."""
    cleaned = " ".join(body.strip().split())
    if not cleaned:
        return ""
    if len(cleaned) > 500:
        return cleaned[:497] + "..."
    return cleaned
