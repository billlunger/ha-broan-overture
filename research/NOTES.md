# Broan Overture → Home Assistant — Research Notes

## What Overture is
- Broan-NuTone's cloud-connected indoor air quality system
- Hardware: BIAQRS100 room sensor, BIAQSP100P smart plug, BIAQWC100P wall control
- Each room sensor reports: temperature, humidity, **TVOC**, **CO2**, **PM2.5** (some models)
- Data model: **Houses → Rooms → Devices**
- Cloud-only — no local API. Devices talk to cloud over Wi-Fi; phone app talks to cloud.
- Backend platform: **PTC ThingWorx** (inferred from `/thingworx/...` URL namespace)

## Existing community work
- **No existing Home Assistant integration** — first to attempt
- `Akshat-0208/Broan_Automation` — UI test automation for the mobile app, no API specifics
- Adjacent HA forum thread (rowan.computer) is about a Broan ERV controlled via 12V wiring — different product
- Official partners: Control4, ELAN, Crestron, Alexa, Google Home

## How we recovered the API contract

Two independent paths were tried; the Android route was the winner.

### Path 1: Janus Technology Control4 driver (partial)
Public driver downloads:
- Control4 `.c4z`: https://broan-nutone.com/getmedia/315bb277-5f35-47f9-9a91-8eab98b7ae18/Overture-C4-Driver.zip
- ELAN `.pkg`: https://broan-nutone.com/getmedia/7a6fd2f8-85f0-4a16-bf60-eb0f2e37f5b0/Platform_Broannutone_Overture_IP.zip

The `.c4z` is a zip containing a React webview + an **encrypted** Lua driver (`driver.lua.encrypted`).
- Recovered original webview source from webpack source maps → see `control4-driver/recovered-src/cloud-webview/`
- Webview is **only** the OAuth setup UI, talks to local Lua over `ws://host:13012`
- 4-stage auth state machine: `UNAUTHORIZED → GRANT_RECEIVED → PREREGISTERED → REGISTERED → AUTHORIZED`
- All cloud calls live in the encrypted Lua, so this path **doesn't yield endpoint URLs or OAuth secrets**

### Path 2: Android APK static analysis (winner)
The mobile app `com.ciaqbroan.overture.mobile` (listed on apkpure) embeds the OAuth credentials and exposes the full endpoint list as plain strings — no decryption needed. This is the source for everything below.

## Cloud API contract

Base URL:
```
https://overtureiot.broan-nutone.com/overturev2/api/v1/ciaq/
```

Common headers:
```
appKey: d671897a-9e42-4d9a-b846-73c65c560ece
Authorization: Bearer <access_token>
home_id: <home id>           # required by many home-scoped endpoints
```

OAuth (password grant — embedded in the Android app):
```
client_id:     broan-ciaq-app.client.e48bfce9b047459a88ecc42daedd53e3
client_secret: 7ee756bccd3ae031ef53d1a938ebf07f905f8819e77f79bf025794515941ec70
```

Token login:
```http
POST /oauth/token?grant_type=password&username=<email>&password=<password>
Authorization: Basic base64(client_id:client_secret)
appKey: <app key>
```

Token refresh:
```http
POST /oauth/token?grant_type=refresh_token&refresh_token=<refresh_token>
Authorization: Basic base64(client_id:client_secret)
appKey: <app key>
```

Response: `access_token`, `refresh_token`, `token_type`, `scope`, `expires_in`.

> **Open question:** the probe script sends OAuth params as URL query params with no body. RFC 6749 says they belong in a form-urlencoded body. If login returns 400/401, try moving them to the body. Will know after the first probe run.

### Read endpoints (safe to probe)
```
GET user/getallhomesandrooms
GET user/getallhomesandUserInfo
GET user/allRoomsDevices
GET user/allDeviceDetails                        # home_id header
GET thingworx/user/devices                       # home_id header
GET thingworx/user/device/{deviceId}             # home_id header
GET thingworx/user/device/history/{deviceId}     # home_id header, propertyName, startDate, endDate
GET thingworx/admin/GetHomeHistoricalData        # home_id header, startDate, endDate
GET thingworx/admin/GetRoomsHistoricalData       # home_id header, roomId, startDate, endDate
GET thingworx/admin/GetThresholdValues           # home_id header
GET thingworx/admin/GetSensitivity               # home_id header, deviceId
GET thingworx/admin/getLEDIntensity              # home_id header, deviceId
GET thingworx/admin/device/GetDnD/{deviceId}     # home_id header
GET weather/conditions/{zipcode}
```

### Write/control endpoints (don't call from probe — for the integration later)
```
POST thingworx/user/cmdDevice
POST thingworx/admin/device/SetDnD/{deviceId}
POST thingworx/admin/setLEDIntensity
POST thingworx/admin/AdjustSensitivity
POST thingworx/admin/sendDeviceReset
POST thingworx/admin/setAshare
PUT  thingworx/admin/updateDevice/{deviceId}
PUT  thingworx/admin/UpdateRoomVentilation
```

## Data model

Home payload fields: `homeId`, `homeName`, `iaqScore`, `iaqColor`, `rooms`.

Device payload fields:
```
deviceId, deviceName, deviceType, deviceStatus, realDeviceName, deviceConfig
temperature
humidity, humidityColor, humiditySensitivity
co2, co2Color, co2Sensitivity
tvoc, tvocColor, tvocSensitivity
pm25, pm25Color, pm25Sensitivity
```

Capabilities by device type:
| Type | IAQ | Humidity | CO2 | TVOC | PM2.5 | Relay |
|---|---|---|---|---|---|---|
| WallControl | ✓ | ✓ | ✓ | ✓ | | |
| RoomSensor | ✓ | ✓ | ✓ | ✓ | ✓ | |
| HardwiredSensor | ✓ | ✓ | ✓ | ✓ | ✓ | |
| SmartPlug | | | | | | ✓ |

Driver UI threshold ranges (for color states):
```
IAQ:      green 0-40,    yellow 40-80,   red 80-100
CO2:      green 400-1000, yellow 1001-2000, red 2001-5000
TVOC:     green 0-1,     yellow 1-10,    red 11-45
PM2.5:    green 0-19,    yellow 20-250,  red 250-1000
Humidity: red 0-10, yellow 10-40, green 40-60, yellow 60-90, red 90-100
```

DnD payload options:
```json
[
  {"dnd": false, "unit": "Permanent", "unitValue": 0},
  {"dnd": true,  "unit": "Hour",      "unitValue": 1},
  {"dnd": true,  "unit": "Hour",      "unitValue": 5},
  {"dnd": true,  "unit": "Hour",      "unitValue": 12},
  {"dnd": true,  "unit": "Day",       "unitValue": 1},
  {"dnd": true,  "unit": "Day",       "unitValue": 3},
  {"dnd": true,  "unit": "Day",       "unitValue": 5},
  {"dnd": true,  "unit": "Permanent", "unitValue": 0}
]
```

## Read-only probe script

`research/broan_overture_probe.py` — logs in, lists homes/rooms/devices, fetches details, redacts secrets in saved output. Safe to run.

```bash
export BROAN_USERNAME='your-email'
export BROAN_PASSWORD='your-password'
python3 research/broan_overture_probe.py --save-dir /tmp/broan-overture --debug
```

To re-run with refresh token:
```bash
export BROAN_REFRESH_TOKEN='refresh-token-from-prior-run'
python3 research/broan_overture_probe.py --save-dir /tmp/broan-overture
```

## Plan for the HA integration

1. Validate the probe against your account → confirm endpoints + payload shapes
2. Async API client using HA's `aiohttp` session
3. Config flow: username/password login, store refresh token in config entry
4. `DataUpdateCoordinator` for token refresh + polling reads
5. Sensor entities first: IAQ, humidity, CO2, TVOC, PM2.5, temperature (per-device unique IDs)
6. Add controls only after reads are stable: LED intensity, DnD, sensitivity, relay/fan commands

## History endpoint findings

The per-device history endpoint works for a subset of properties:

```text
GET thingworx/user/device/history/{deviceId}
home_id: <home id>
propertyName=CO2|TVOC
startDate=<epoch ms or accepted date string>
endDate=<epoch ms or accepted date string>
```

For CO2 and TVOC, the endpoint returned timestamped points at about 10-second resolution for the tested one-hour window. Several likely property names for temperature, humidity/RH, PM2.5, and device IAQ returned `Data not found`, so they should stay on normal polling unless another internal property name is confirmed.

Home-level history also works:

```text
GET thingworx/admin/GetHomeHistoricalData
home_id: <home id>
startDate=<...>
endDate=<...>
```

That endpoint returned home IAQ values at an irregular/change-triggered cadence. `GetRoomsHistoricalData` returned only one current-looking point in the live probe and is not useful for backfill yet.

For a v0.2 Home Assistant backfill, prefer importing CO2, TVOC, and home IAQ into long-term statistics. Do not try to inject recorder states directly.

## Repo layout
```
research/
  NOTES.md                          ← this file
  codex_api_notes.md                ← Codex's original notes (preserved)
  broan_overture_probe.py           ← read-only probe
  control4-driver/                  ← unpacked Janus Control4 driver + recovered React source
  elan-driver/                      ← unpacked Janus ELAN driver
```

The original Codex working directory at `/Users/bill/ai_playground/Home Assistant/research/` can be deleted once you've confirmed the copies here look right.
