# Broan-NuTone Overture API research notes

Scope: user-owned Broan-NuTone Overture devices/accounts only. The findings
below come from public app/driver artifacts and should be validated against
your own account with normal authentication. Do not bypass TLS, authentication,
rate limits, or device ownership checks.

## Public artifacts checked

- Broan-NuTone integrations page:
  <https://www.broan-nutone.com/en-us/support/integrations>
- Public Control4 driver package:
  <https://www.broan-nutone.com/getmedia/315bb277-5f35-47f9-9a91-8eab98b7ae18/Overture-C4-Driver.zip>
- Public Crestron driver package:
  <https://www.broan-nutone.com/getmedia/7a6fd2f8-85f0-4a16-bf60-eb0f2e37f5b0/Platform_Broannutone_Overture_IP.zip>
- Android package listing used to identify the current app package/version:
  <https://apkpure.net/broan-nutone-overture/com.ciaqbroan.overture.mobile>

## Cloud basics

Base API URL:

```text
https://overtureiot.broan-nutone.com/overturev2/api/v1/ciaq/
```

Common headers:

```text
appKey: d671897a-9e42-4d9a-b846-73c65c560ece
Authorization: Bearer <access_token>
home_id: <home id>  # required by many home-scoped endpoints
```

OAuth client embedded in the Android app:

```text
client_id: broan-ciaq-app.client.e48bfce9b047459a88ecc42daedd53e3
client_secret: 7ee756bccd3ae031ef53d1a938ebf07f905f8819e77f79bf025794515941ec70
```

Token login:

```http
POST /oauth/token?grant_type=password&username=<email>&password=<password>
Authorization: Basic base64(client_id:client_secret)
Content-Type: application/json
appKey: <app key>
```

Token refresh:

```http
POST /oauth/token?grant_type=refresh_token&refresh_token=<refresh_token>
Authorization: Basic base64(client_id:client_secret)
Content-Type: application/json
appKey: <app key>
```

The token response contains `access_token`, `refresh_token`, `token_type`,
`scope`, and `expires_in`.

## Read endpoints to validate first

These are the safest endpoints to probe because they are `GET` requests.

```text
GET user/getallhomesandrooms
GET user/getallhomesandUserInfo
GET user/allRoomsDevices
GET user/allDeviceDetails                         # home_id header
GET thingworx/user/devices                        # home_id header
GET thingworx/user/device/{deviceId}              # home_id header
GET thingworx/user/device/history/{deviceId}      # home_id header, propertyName, startDate, endDate
GET thingworx/admin/GetHomeHistoricalData         # home_id header, startDate, endDate
GET thingworx/admin/GetRoomsHistoricalData        # home_id header, roomId, startDate, endDate
GET thingworx/admin/GetThresholdValues            # home_id header
GET thingworx/admin/GetSensitivity                # home_id header, deviceId
GET thingworx/admin/getLEDIntensity               # home_id header, deviceId
GET thingworx/admin/device/GetDnD/{deviceId}      # home_id header
GET weather/conditions/{zipcode}
```

## Write/control endpoints found

Do not call these from a probe. They are useful later for optional Home
Assistant controls once response shapes and semantics are confirmed.

```text
POST thingworx/user/cmdDevice
POST thingworx/admin/device/SetDnD/{deviceId}
POST thingworx/admin/setLEDIntensity
POST thingworx/admin/AdjustSensitivity
POST thingworx/admin/sendDeviceReset
POST thingworx/admin/setAshare
PUT  thingworx/admin/updateDevice/{deviceId}
PUT  thingworx/admin/UpdateRoomVentilation
```

## Data model clues from public drivers

Home payloads include fields like `homeId`, `homeName`, `iaqScore`,
`iaqColor`, and `rooms`.

Device payloads seen in the public driver UI include:

```text
deviceId
deviceName
deviceType
deviceStatus
realDeviceName
deviceConfig
temperature
humidity
humidityColor
humiditySensitivity
co2
co2Color
co2Sensitivity
tvoc
tvocColor
tvocSensitivity
pm25
pm25Color
pm25Sensitivity
```

Device type capability hints:

```text
WallControl: IAQ, humidity, TVOC, CO2
RoomSensor: IAQ, humidity, CO2, PM2.5, TVOC
HardwiredSensor: IAQ, humidity, CO2, PM2.5, TVOC
SmartPlug: relay/function state, no air quality sensors
```

Driver UI ranges:

```text
IAQ:      green 0-40, yellow 40-80, red 80-100
CO2:      green 400-1000, yellow 1001-2000, red 2001-5000
TVOC:     green 0-1, yellow 1-10, red 11-45
PM2.5:    green 0-19, yellow 20-250, red 250-1000
Humidity: red 0-10, yellow 10-40, green 40-60, yellow 60-90, red 90-100
```

DND payload options observed in the driver UI:

```json
[
  {"dnd": false, "unit": "Permanent", "unitValue": 0},
  {"dnd": true, "unit": "Hour", "unitValue": 1},
  {"dnd": true, "unit": "Hour", "unitValue": 5},
  {"dnd": true, "unit": "Hour", "unitValue": 12},
  {"dnd": true, "unit": "Day", "unitValue": 1},
  {"dnd": true, "unit": "Day", "unitValue": 3},
  {"dnd": true, "unit": "Day", "unitValue": 5},
  {"dnd": true, "unit": "Permanent", "unitValue": 0}
]
```

## Local validation

Run the read-only probe with environment variables so credentials stay out of
shell history as much as possible:

```bash
export BROAN_USERNAME='your-account-email'
export BROAN_PASSWORD='your-account-password'
python3 research/broan_overture_probe.py --save-dir /tmp/broan-overture
```

To re-run with a refresh token:

```bash
export BROAN_REFRESH_TOKEN='refresh-token-from-prior-run'
python3 research/broan_overture_probe.py --save-dir /tmp/broan-overture
```

Saved JSON redacts obvious token/password/email fields. Home names, room names,
device names, and location-like metadata may still be personally identifying.

## Home Assistant integration plan

1. Implement a small async API client using Home Assistant's `aiohttp` session.
2. Add a config flow that logs in with username/password and stores the refresh
   token in the config entry.
3. Use a `DataUpdateCoordinator` to refresh tokens and poll read endpoints.
4. Start with sensor entities for IAQ, humidity, CO2, TVOC, PM2.5, and
   temperature, using per-device unique IDs.
5. Add optional controls only after read support is stable: LED intensity, DND,
   sensitivity, relay/fan commands, and history diagnostics.
