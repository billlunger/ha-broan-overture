#!/usr/bin/env python3
"""Probe Broan-NuTone Overture cloud API endpoints with a user-owned account.

This script is intentionally read-only. It logs in, refreshes if requested,
lists homes/rooms/devices, and optionally fetches per-device details. It does
not issue commands, update settings, or delete anything.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


API_BASE = "https://overtureiot.broan-nutone.com/overturev2/api/v1/ciaq"
APP_KEY = "d671897a-9e42-4d9a-b846-73c65c560ece"
CLIENT_ID = "broan-ciaq-app.client.e48bfce9b047459a88ecc42daedd53e3"
CLIENT_SECRET = "7ee756bccd3ae031ef53d1a938ebf07f905f8819e77f79bf025794515941ec70"

SENSITIVE_KEY_PARTS = (
    "authorization",
    "access_token",
    "refreshtoken",
    "refresh_token",
    "password",
    "secret",
    "email",
    "accesstoken",
)


class ApiError(RuntimeError):
    """Raised when the API returns an HTTP error."""

    def __init__(self, method: str, url: str, status: int, body: str) -> None:
        super().__init__(f"{method} {url} failed with HTTP {status}: {body[:500]}")
        self.method = method
        self.url = url
        self.status = status
        self.body = body


def normalize_key(key: str) -> str:
    return "".join(ch for ch in key.lower() if ch.isalnum())


def redact(value: Any) -> Any:
    if isinstance(value, dict):
        redacted: dict[str, Any] = {}
        for key, item in value.items():
            norm = normalize_key(str(key))
            if any(part in norm for part in SENSITIVE_KEY_PARTS):
                redacted[key] = "<redacted>"
            else:
                redacted[key] = redact(item)
        return redacted
    if isinstance(value, list):
        return [redact(item) for item in value]
    return value


def dump_json(value: Any) -> str:
    return json.dumps(redact(value), indent=2, sort_keys=True)


def basic_authorization() -> str:
    raw = f"{CLIENT_ID}:{CLIENT_SECRET}".encode("utf-8")
    return "Basic " + base64.b64encode(raw).decode("ascii")


def bearer_authorization(token: dict[str, Any]) -> str:
    token_type = token.get("token_type") or token.get("tokenType") or "Bearer"
    access_token = token.get("access_token") or token.get("accessToken")
    if not access_token:
        raise ValueError("Token response did not contain access_token/accessToken")
    return f"{token_type} {access_token}"


def join_url(base: str, path: str, params: dict[str, Any] | None = None) -> str:
    if path.startswith("http://") or path.startswith("https://"):
        url = path
    else:
        url = base.rstrip("/") + "/" + path.lstrip("/")
    if params:
        cleaned = {key: value for key, value in params.items() if value is not None}
        if cleaned:
            url += "?" + urllib.parse.urlencode(cleaned)
    return url


def parse_response(raw: bytes) -> Any:
    if not raw:
        return None
    text = raw.decode("utf-8", errors="replace")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def request_json(
    method: str,
    path: str,
    *,
    params: dict[str, Any] | None = None,
    body: Any = None,
    authorization: str | None = None,
    home_id: str | None = None,
    include_app_key: bool = True,
    force_json_content_type: bool = False,
    timeout: int = 30,
    debug: bool = False,
) -> Any:
    url = join_url(API_BASE, path, params)
    headers = {
        "Accept": "application/json",
        "User-Agent": "broan-overture-ha-probe/0.1",
    }
    if include_app_key:
        headers["appKey"] = APP_KEY
    if authorization:
        headers["Authorization"] = authorization
    if home_id:
        headers["home_id"] = str(home_id)

    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    elif force_json_content_type:
        headers["Content-Type"] = "application/json"

    if debug:
        safe_headers = redact(headers)
        print(f"> {method.upper()} {url}")
        print(dump_json(safe_headers))

    req = urllib.request.Request(
        url,
        data=data,
        headers=headers,
        method=method.upper(),
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return parse_response(response.read())
    except urllib.error.HTTPError as err:
        error_body = err.read().decode("utf-8", errors="replace")
        raise ApiError(method.upper(), url, err.code, error_body) from err


def login(username: str, password: str, timeout: int, debug: bool) -> dict[str, Any]:
    response = request_json(
        "POST",
        "oauth/token",
        params={
            "grant_type": "password",
            "username": username,
            "password": password,
        },
        authorization=basic_authorization(),
        include_app_key=True,
        force_json_content_type=True,
        timeout=timeout,
        debug=debug,
    )
    if not isinstance(response, dict):
        raise ValueError(f"Unexpected login response: {response!r}")
    return response


def refresh(refresh_token: str, timeout: int, debug: bool) -> dict[str, Any]:
    response = request_json(
        "POST",
        "oauth/token",
        params={
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
        },
        authorization=basic_authorization(),
        include_app_key=True,
        force_json_content_type=True,
        timeout=timeout,
        debug=debug,
    )
    if not isinstance(response, dict):
        raise ValueError(f"Unexpected refresh response: {response!r}")
    return response


def walk_dicts(value: Any) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if isinstance(value, dict):
        found.append(value)
        for item in value.values():
            found.extend(walk_dicts(item))
    elif isinstance(value, list):
        for item in value:
            found.extend(walk_dicts(item))
    return found


def value_for(dct: dict[str, Any], *candidates: str) -> Any:
    normalized = {normalize_key(key): key for key in dct.keys()}
    for candidate in candidates:
        key = normalized.get(normalize_key(candidate))
        if key is not None:
            return dct[key]
    return None


def extract_homes(payloads: list[Any]) -> list[dict[str, Any]]:
    homes: dict[str, dict[str, Any]] = {}
    for payload in payloads:
        for dct in walk_dicts(payload):
            home_id = value_for(dct, "homeId", "home_id", "home_Id")
            if home_id is None:
                continue
            home_key = str(home_id)
            homes[home_key] = {
                "home_id": home_key,
                "home_name": value_for(dct, "homeName", "home_name", "name"),
            }
    return list(homes.values())


def extract_devices(payloads: list[Any]) -> list[dict[str, Any]]:
    devices: dict[str, dict[str, Any]] = {}
    for payload in payloads:
        for dct in walk_dicts(payload):
            device_id = value_for(dct, "deviceId", "device_id", "UDID", "udid")
            if device_id is None:
                continue
            device_key = str(device_id)
            devices[device_key] = {
                "device_id": device_key,
                "device_name": value_for(dct, "deviceName", "device_name", "name"),
                "device_type": value_for(dct, "deviceType", "device_type", "type"),
            }
    return list(devices.values())


def save_payload(save_dir: Path | None, label: str, payload: Any) -> None:
    if save_dir is None:
        return
    save_dir.mkdir(parents=True, exist_ok=True)
    safe_label = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in label)
    path = save_dir / f"{safe_label}.json"
    path.write_text(dump_json(payload) + "\n", encoding="utf-8")
    print(f"saved {path}")


def call_read_endpoint(
    label: str,
    path: str,
    *,
    auth: str,
    home_id: str | None,
    timeout: int,
    debug: bool,
    save_dir: Path | None,
    payloads: list[Any],
    params: dict[str, Any] | None = None,
    print_limit: int | None = None,
) -> Any | None:
    print(f"\n=== {label} ===")
    if params:
        print(f"  params: {params}")
    try:
        payload = request_json(
            "GET",
            path,
            params=params,
            authorization=auth,
            home_id=home_id,
            timeout=timeout,
            debug=debug,
        )
    except ApiError as err:
        print(f"HTTP {err.status}: {err.body[:500]}")
        return None

    payloads.append(payload)
    save_payload(save_dir, label, payload)
    rendered = dump_json(payload)
    if print_limit is not None and len(rendered) > print_limit:
        print(rendered[:print_limit] + f"\n... [truncated, full body saved to {label}.json]")
    else:
        print(rendered)
    return payload


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Read-only probe for Broan-NuTone Overture cloud API.",
    )
    parser.add_argument("--username", default=os.getenv("BROAN_USERNAME"))
    parser.add_argument("--password", default=os.getenv("BROAN_PASSWORD"))
    parser.add_argument("--refresh-token", default=os.getenv("BROAN_REFRESH_TOKEN"))
    parser.add_argument("--home-id", default=os.getenv("BROAN_HOME_ID"))
    parser.add_argument("--save-dir", type=Path, default=None)
    parser.add_argument("--timeout", type=int, default=30)
    parser.add_argument("--debug", action="store_true")
    parser.add_argument("--skip-device-detail", action="store_true")
    parser.add_argument(
        "--device-detail-limit",
        type=int,
        default=20,
        help="Maximum number of discovered devices to fetch individually.",
    )
    parser.add_argument(
        "--history",
        action="store_true",
        help="Probe the history endpoints (last 1 hour) for response shape.",
    )
    parser.add_argument(
        "--history-hours",
        type=int,
        default=1,
        help="How many hours of history to request (default 1).",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    started = time.strftime("%Y-%m-%d %H:%M:%S")
    print(f"Broan Overture read-only probe started at {started}")

    if args.refresh_token:
        print("Refreshing OAuth token from BROAN_REFRESH_TOKEN/--refresh-token.")
        token = refresh(args.refresh_token, args.timeout, args.debug)
    elif args.username and args.password:
        print("Logging in with BROAN_USERNAME/BROAN_PASSWORD or CLI arguments.")
        token = login(args.username, args.password, args.timeout, args.debug)
    else:
        print(
            "Set BROAN_USERNAME and BROAN_PASSWORD, or set BROAN_REFRESH_TOKEN. "
            "Do not paste credentials into chat."
        )
        return 2

    save_payload(args.save_dir, "oauth_token", token)
    auth = bearer_authorization(token)
    payloads: list[Any] = []

    call_read_endpoint(
        "user_getallhomesandrooms",
        "user/getallhomesandrooms",
        auth=auth,
        home_id=None,
        timeout=args.timeout,
        debug=args.debug,
        save_dir=args.save_dir,
        payloads=payloads,
    )
    call_read_endpoint(
        "user_getallhomesandUserInfo",
        "user/getallhomesandUserInfo",
        auth=auth,
        home_id=None,
        timeout=args.timeout,
        debug=args.debug,
        save_dir=args.save_dir,
        payloads=payloads,
    )
    call_read_endpoint(
        "user_allRoomsDevices",
        "user/allRoomsDevices",
        auth=auth,
        home_id=None,
        timeout=args.timeout,
        debug=args.debug,
        save_dir=args.save_dir,
        payloads=payloads,
    )

    homes = extract_homes(payloads)
    print("\n=== discovered homes ===")
    print(dump_json(homes))

    selected_home_id = args.home_id
    if selected_home_id is None and homes:
        selected_home_id = homes[0]["home_id"]
        print(f"Using first discovered home_id: {selected_home_id}")

    if selected_home_id:
        call_read_endpoint(
            "user_allDeviceDetails",
            "user/allDeviceDetails",
            auth=auth,
            home_id=selected_home_id,
            timeout=args.timeout,
            debug=args.debug,
            save_dir=args.save_dir,
            payloads=payloads,
        )
        call_read_endpoint(
            "thingworx_user_devices",
            "thingworx/user/devices",
            auth=auth,
            home_id=selected_home_id,
            timeout=args.timeout,
            debug=args.debug,
            save_dir=args.save_dir,
            payloads=payloads,
        )
        call_read_endpoint(
            "thingworx_admin_GetThresholdValues",
            "thingworx/admin/GetThresholdValues",
            auth=auth,
            home_id=selected_home_id,
            timeout=args.timeout,
            debug=args.debug,
            save_dir=args.save_dir,
            payloads=payloads,
        )
    else:
        print("No home_id discovered. Set BROAN_HOME_ID to probe home-scoped endpoints.")

    if selected_home_id and not args.skip_device_detail:
        devices = extract_devices(payloads)
        print("\n=== discovered devices ===")
        print(dump_json(devices))
        for device in devices[: args.device_detail_limit]:
            device_id = device["device_id"]
            call_read_endpoint(
                f"thingworx_user_device_{device_id}",
                f"thingworx/user/device/{urllib.parse.quote(device_id, safe='')}",
                auth=auth,
                home_id=selected_home_id,
                timeout=args.timeout,
                debug=args.debug,
                save_dir=args.save_dir,
                payloads=payloads,
            )

    if args.history and selected_home_id:
        probe_history(
            auth=auth,
            home_id=selected_home_id,
            payloads=payloads,
            hours_back=args.history_hours,
            save_dir=args.save_dir,
            timeout=args.timeout,
            debug=args.debug,
        )

    print("\nProbe complete.")
    return 0


def probe_history(
    *,
    auth: str,
    home_id: str,
    payloads: list[Any],
    hours_back: int,
    save_dir: Path | None,
    timeout: int,
    debug: bool,
) -> None:
    """Probe the three history endpoints with both epoch-ms and ISO date formats."""
    print(f"\n=== probing history endpoints (last {hours_back}h) ===")

    now_epoch = time.time()
    start_epoch = now_epoch - (hours_back * 3600)
    now_ms = int(now_epoch * 1000)
    start_ms = int(start_epoch * 1000)
    now_iso = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(now_epoch))
    start_iso = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(start_epoch))

    # Pick the first sensor-like device and the first room from prior payloads.
    devices = extract_devices(payloads)
    first_device_id = devices[0]["device_id"] if devices else None
    first_device_category: str | None = None
    if first_device_id:
        for payload in payloads:
            for dct in walk_dicts(payload):
                if str(dct.get("deviceId")) == first_device_id:
                    first_device_category = dct.get("deviceCategory")
                    break
            if first_device_category:
                break

    first_room_id: str | None = None
    for payload in payloads:
        for dct in walk_dicts(payload):
            if dct.get("roomId") is not None and dct.get("roomName") is not None:
                first_room_id = str(dct["roomId"])
                break
        if first_room_id:
            break

    print(f"  device: {first_device_id} ({first_device_category})")
    print(f"  room:   {first_room_id}")

    # Home-wide history — no propertyName needed; simplest shape to confirm endpoint family works.
    for fmt_label, start, end in (
        ("epoch_ms", start_ms, now_ms),
        ("iso", start_iso, now_iso),
    ):
        call_read_endpoint(
            f"history_home_{fmt_label}",
            "thingworx/admin/GetHomeHistoricalData",
            auth=auth,
            home_id=home_id,
            timeout=timeout,
            debug=debug,
            save_dir=save_dir,
            payloads=payloads,
            print_limit=4000,
            params={"startDate": start, "endDate": end},
        )

    # Room-wide history.
    if first_room_id:
        for fmt_label, start, end in (
            ("epoch_ms", start_ms, now_ms),
            ("iso", start_iso, now_iso),
        ):
            call_read_endpoint(
                f"history_room_{fmt_label}",
                "thingworx/admin/GetRoomsHistoricalData",
                auth=auth,
                home_id=home_id,
                timeout=timeout,
                debug=debug,
                save_dir=save_dir,
                payloads=payloads,
                params={
                    "roomId": first_room_id,
                    "startDate": start,
                    "endDate": end,
                },
            )

    # Per-device per-property history. Try a few likely property-name variants
    # since we don't know which casing ThingWorx wants.
    if first_device_id:
        # Property-name casing follows GetThresholdValues conventions (SHOUTING_SNAKE).
        # Humidity = RH (Relative Humidity), PM2.5 = PM25. Temperature has no threshold
        # prefix to crib from, so we try both forms.
        # CO2 + TVOC are confirmed. From the snapshot's slope fields
        # (slopeCO2/slopeRH/slopeTVOC/slopeTmp) the canonical names are
        # CO2/RH/TVOC/Tmp — try mixed-case + several variants for the unknowns.
        property_candidates = [
            "CO2",
            "TVOC",
            "Tmp",        # matches slopeTmp
            "tmp",
            "Humidity",
            "humidity",
            "Pm25",
            "Pm2_5",
            "PM2_5",
            "Iaq",
            "IAQ_INDEX_VALUE",
        ]
        for prop in property_candidates:
            call_read_endpoint(
                f"history_device_{first_device_id}_{prop}",
                f"thingworx/user/device/history/{urllib.parse.quote(first_device_id, safe='')}",
                auth=auth,
                home_id=home_id,
                timeout=timeout,
                debug=debug,
                save_dir=save_dir,
                payloads=payloads,
                params={
                    "propertyName": prop,
                    "startDate": start_ms,
                    "endDate": now_ms,
                },
            )


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ApiError as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(1) from exc
