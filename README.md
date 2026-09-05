# Broan-NuTone Overture for Home Assistant

Unofficial Home Assistant integration for the [Broan-NuTone Overture](https://broan-nutone.com/en-us/overture) cloud-connected indoor air quality system.

**Not affiliated with or endorsed by Broan-NuTone.** Built from public driver downloads and static analysis of the official mobile app.

## What it does

Polls the Broan Overture cloud every 30 seconds and exposes each device as a Home Assistant device with sensors for the available air quality metrics. Wall Controls that drive a bath fan also get a connectivity and fan-running binary sensor.

In addition to live state polling, a separate **statistics backfill** runs every 5 minutes: it fetches Broan's native ~10-second-resolution history for CO2 and TVOC and imports it into Home Assistant's long-term statistics layer (5-minute buckets). The first run after install backfills the previous 24 hours. After that, you get full-fidelity CO2 and TVOC history on the entity's **Statistics** tab and on Statistics dashboard cards, regardless of polling cadence. The other measurements (temperature, humidity, PM2.5, per-device IAQ) are not exposed by Broan's history endpoint and remain polling-only.

**Supported hardware** (anything that talks to the Overture cloud should work — these are the device categories the integration knows about):

| Category | Sensors exposed | History backfill |
|---|---|---|
| Room Sensor (`BIAQRS100`) | IAQ, temperature, humidity, CO2, TVOC, PM2.5, connectivity | CO2, TVOC |
| Hardwired Sensor | IAQ, temperature, humidity, CO2, TVOC, PM2.5, connectivity | CO2, TVOC |
| Wall Control (`BIAQWC100P`) | IAQ, temperature, humidity, CO2, TVOC, connectivity, bath fan running | CO2, TVOC |
| Smart Plug (`BIAQSP100P`) | connectivity | — |

**Read-only.** No fan control, DnD, sensitivity, or LED-intensity writes yet — those endpoints exist in the API and are planned for a future release.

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

The config flow asks for the email and password you use in the Broan Overture mobile app. Credentials are exchanged for OAuth tokens immediately. The password is stored in Home Assistant's config entry so the integration can obtain a fresh token set automatically when Broan invalidates its refresh token. Home Assistant will only prompt you to reauthenticate if the stored password no longer works or the account no longer has access to the configured home.

If another client logs in or refreshes the same Broan account, Broan may invalidate existing access and refresh tokens. The integration handles that by refreshing once and retrying the poll. If Broan rejects the refresh token too, the integration uses the credential stored in the Home Assistant config entry to sign in again, saves the replacement tokens, and retries the poll. It also performs a proactive refresh roughly once per day after a successful poll.

Home Assistant stores config-entry data in its protected `.storage` directory. Anyone with access to the Home Assistant host or a full unencrypted backup may be able to read the saved credential; protect both accordingly.

Some Broan API paths return `HTTP 400` instead of `401/403` when the access token is stale. Version 0.3.0 treats token-related 400 responses, plus a single 400 from the setup poll, as a stale-token signal and refreshes once before failing setup. If Broan has also invalidated the refresh token, the integration automatically performs a password grant, persists the replacement token set, and retries without user interaction.

Existing installations upgrading from 0.2.x need to complete reauthentication one final time so Home Assistant can save the password for automatic recovery. After that migration, routine Broan token invalidation no longer requires password entry.

If your account contains more than one home, you'll be asked which one to add. To add another, just run the config flow again.

## Testing auth recovery

You can force-test the refresh-on-401 recovery path without waiting for Broan to expire a token. The safe test is to corrupt only Home Assistant's stored Broan access token and leave the refresh token intact.

1. Stop Home Assistant.
2. Back up your HA config directory, or at least `.storage/core.config_entries`.
3. From this repo, run:

```bash
python3 scripts/invalidate_broan_access_token.py /path/to/ha/config --yes
```

4. Start Home Assistant.
5. Watch the Broan Overture integration for one or two poll intervals.

Expected result: the first poll gets rejected, the integration refreshes the token, retries the request, and the entities recover without a reauth prompt. The script creates a timestamped backup next to `core.config_entries` before writing.

Do not corrupt the refresh token during this access-token-only test. After an existing 0.2.x installation completes its one-time reauthentication migration, version 0.3.0 can recover from an invalid refresh token by signing in with the credential stored in Home Assistant.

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
