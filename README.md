# Broan-NuTone Overture for Home Assistant

Unofficial Home Assistant integration for the [Broan-NuTone Overture](https://broan-nutone.com/en-us/overture) cloud-connected indoor air quality system.

**Not affiliated with or endorsed by Broan-NuTone.** Built from public driver downloads and static analysis of the official mobile app.

## What it does

Polls the Broan Overture cloud every 60 seconds and exposes each device as a Home Assistant device with sensors for the available air quality metrics. Wall Controls that drive a bath fan also get a connectivity and fan-running binary sensor.

**Supported hardware** (anything that talks to the Overture cloud should work — these are the device categories the integration knows about):

| Category | Sensors exposed |
|---|---|
| Room Sensor (`BIAQRS100`) | IAQ, temperature, humidity, CO2, TVOC, PM2.5, connectivity |
| Hardwired Sensor | IAQ, temperature, humidity, CO2, TVOC, PM2.5, connectivity |
| Wall Control (`BIAQWC100P`) | IAQ, temperature, humidity, CO2, TVOC, connectivity, bath fan running |
| Smart Plug (`BIAQSP100P`) | connectivity |

**v0.1.0 is read-only.** No fan control, DnD, sensitivity, or LED-intensity writes yet — those endpoints exist in the API and are planned for v0.2.

## Install

### HACS (custom repository)

1. HACS → Integrations → ⋮ → **Custom repositories**
2. Add this repo URL, category **Integration**
3. Install **Broan-NuTone Overture**
4. Restart Home Assistant
5. **Settings → Devices & services → Add integration → "Broan-NuTone Overture"**
6. Enter your Broan Overture account email and password

### Manual

```bash
cd <your-ha-config>/
git clone https://github.com/billlunger/ha-broan-overture.git
cp -r ha-broan-overture/custom_components/broan_overture custom_components/
# restart Home Assistant
```

## Configuration

The config flow asks for the email and password you use in the Broan Overture mobile app. Credentials are exchanged for an OAuth refresh token immediately; the password is never stored. If the refresh token later becomes invalid (password change, force-logout, etc.) Home Assistant will prompt you to reauthenticate.

If another client logs in or refreshes the same Broan account, Broan may invalidate existing access tokens. The integration handles that by refreshing once and retrying the poll before asking Home Assistant to reauthenticate.

If your account contains more than one home, you'll be asked which one to add. To add another, just run the config flow again.

## Requirements

- Home Assistant **2024.11** or later (the integration uses `_get_reauth_entry`, `_abort_if_unique_id_mismatch`, and the `config_entry=` kwarg on `DataUpdateCoordinator`)
- A working Broan Overture account with at least one paired device

## How this was built

There's no published Broan Overture API. The integration was built from three public sources:

1. **Janus Technology's official Control4 driver** (downloadable from [broan-nutone.com/en-us/support/integrations](https://broan-nutone.com/en-us/support/integrations)) — confirmed the data model (Houses → Rooms → Devices), the OAuth-style auth flow, and which metrics each device type reports.
2. **The Android app** (`com.ciaqbroan.overture.mobile`) — static-analyzing the APK surfaced the base URL, OAuth client credentials, app key, and the full endpoint list, all as plain strings.
3. **A read-only probe** ([`research/broan_overture_probe.py`](research/broan_overture_probe.py)) — ran against a real account to validate every endpoint's response shape before any HA code was written.

Detailed notes: [`research/NOTES.md`](research/NOTES.md).

### A note on OAuth credentials

The OAuth `client_id` and `client_secret` baked into the Android app are present in [`custom_components/broan_overture/api.py`](custom_components/broan_overture/api.py). This is standard practice for unofficial HA cloud integrations (Tesla, Withings, etc. all ship vendor-app credentials the same way) — the integration has to identify itself as a known client to Broan's OAuth server. **They are not user credentials and they grant no access on their own.** If Broan rotates them, the integration will stop working until rotated upstream as well.

## Disclaimer

This integration is provided as-is under the MIT license. It may break at any time if Broan changes their API. Use at your own risk. Don't open issues against Broan-NuTone for problems with this integration.

## Credits

API contract recovered by [Codex](https://openai.com/codex) (Android APK static analysis); architecture review, code review, and probe validation by Claude. Both worked in parallel from the same prompt — see `research/NOTES.md` for the full collaboration trail.
