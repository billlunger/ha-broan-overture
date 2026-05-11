"""Broan-NuTone Overture integration."""

from __future__ import annotations

import logging
from datetime import datetime

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_interval

from .api import BroanOvertureApi
from .const import DOMAIN, HISTORY_BACKFILL_INTERVAL
from .coordinator import BroanOvertureCoordinator
from .statistics import async_backfill_statistics

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.BINARY_SENSOR, Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Broan-NuTone Overture from a config entry."""
    session = async_get_clientsession(hass)
    api = BroanOvertureApi(session)
    coordinator = BroanOvertureCoordinator(hass, entry, api)
    await coordinator.async_config_entry_first_refresh()

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    async def _periodic_backfill(_now: datetime) -> None:
        try:
            await async_backfill_statistics(hass, coordinator)
        except Exception:  # pragma: no cover - belt-and-braces around schedule
            _LOGGER.exception("Statistics backfill failed")

    entry.async_on_unload(
        async_track_time_interval(hass, _periodic_backfill, HISTORY_BACKFILL_INTERVAL)
    )

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id)
    return unload_ok
