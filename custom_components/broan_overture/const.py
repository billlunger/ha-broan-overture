"""Constants for the Broan-NuTone Overture integration."""

from datetime import timedelta

DOMAIN = "broan_overture"

CONF_ACCESS_TOKEN = "access_token"
CONF_EXPIRES_AT = "expires_at"
CONF_HOME_ID = "home_id"
CONF_HOME_NAME = "home_name"
CONF_REFRESHED_AT = "refreshed_at"
CONF_REFRESH_TOKEN = "refresh_token"
CONF_TOKEN_TYPE = "token_type"

DEFAULT_SCAN_INTERVAL = timedelta(seconds=30)
FAILED_REFRESH_RETRY_INTERVAL = timedelta(hours=6)
PROACTIVE_REFRESH_INTERVAL = timedelta(hours=24)

# History backfill: Broan only exposes time-series for CO2 and TVOC.
# Resolution is ~10 seconds per point; we aggregate into 5-minute buckets for HA statistics.
HISTORY_PROPERTIES: tuple[str, ...] = ("CO2", "TVOC")
HISTORY_BACKFILL_INTERVAL = timedelta(minutes=5)
HISTORY_INITIAL_LOOKBACK = timedelta(hours=24)
STATISTICS_BUCKET_SECONDS = 300

# Maps Broan history propertyName -> our SensorEntityDescription.key in sensor.py.
HISTORY_PROPERTY_TO_SENSOR_KEY: dict[str, str] = {
    "CO2": "co2",
    "TVOC": "tvoc",
}
