"""Constants for the Broan-NuTone Overture integration."""

from datetime import timedelta

DOMAIN = "broan_overture"

CONF_ACCESS_TOKEN = "access_token"
CONF_EXPIRES_AT = "expires_at"
CONF_HOME_ID = "home_id"
CONF_HOME_NAME = "home_name"
CONF_REFRESH_TOKEN = "refresh_token"
CONF_TOKEN_TYPE = "token_type"

DEFAULT_SCAN_INTERVAL = timedelta(seconds=60)
