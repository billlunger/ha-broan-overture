"""Historical statistics backfill for Broan-NuTone Overture.

Broan exposes ~10-second time-series for CO2 and TVOC via the per-device history
endpoint. This module fetches that history on a slower cadence (5 minutes) than
the live state polling, aggregates the raw points into 5-minute buckets, and
imports them as internal Home Assistant statistics tied to the existing sensor
entities. The result is a long-term statistics layer with higher fidelity than
the polling cadence would otherwise produce.

Only CO2 and TVOC are exposed by the upstream API; temperature, humidity, PM2.5,
and per-device IAQ all return "Data not found" against the history endpoint.
"""

from __future__ import annotations

import logging
import time
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import (
    async_import_statistics,
    get_last_statistics,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .api import BroanOvertureError
from .const import (
    DOMAIN,
    HISTORY_INITIAL_LOOKBACK,
    HISTORY_PROPERTIES,
    HISTORY_PROPERTY_TO_SENSOR_KEY,
    STATISTICS_BUCKET_SECONDS,
)
from .coordinator import BroanOvertureCoordinator

_LOGGER = logging.getLogger(__name__)

_UNIT_FOR_PROPERTY: dict[str, str] = {
    "CO2": "ppm",
    "TVOC": "mg/m³",
}


async def async_backfill_statistics(
    hass: HomeAssistant,
    coordinator: BroanOvertureCoordinator,
) -> None:
    """Pull recent CO2/TVOC history for each device and import as statistics."""
    devices = coordinator.data.get("devices", {}) if coordinator.data else {}
    if not devices:
        return

    registry = er.async_get(hass)
    end_ms = int(time.time() * 1000)

    for device_id, device in devices.items():
        category = device.get("deviceCategory")
        # All three air-quality device categories report CO2 and TVOC.
        if category not in {"HardwiredSensor", "RoomSensor", "WallControl"}:
            continue

        for property_name in HISTORY_PROPERTIES:
            sensor_key = HISTORY_PROPERTY_TO_SENSOR_KEY[property_name]
            unique_id = f"{device_id}_{sensor_key}"
            entity_id = registry.async_get_entity_id("sensor", DOMAIN, unique_id)
            if entity_id is None:
                # Sensor platform hasn't registered this entity yet; try next cycle.
                continue

            start_ms = await _async_resolve_start_ms(hass, entity_id, end_ms)
            if end_ms - start_ms < 60_000:
                # Less than a minute of new data; skip.
                continue

            try:
                points = await coordinator.async_get_device_history(
                    device_id, property_name, start_ms, end_ms
                )
            except BroanOvertureError as err:
                _LOGGER.warning(
                    "History fetch failed for %s/%s: %s",
                    device_id,
                    property_name,
                    err,
                )
                continue

            if not points:
                continue

            buckets = _bucket_points(points)
            if not buckets:
                continue

            statistics_rows = [
                {
                    "start": bucket_start,
                    "mean": sum(values) / len(values),
                    "min": min(values),
                    "max": max(values),
                }
                for bucket_start, values in sorted(buckets.items())
            ]

            metadata = {
                "has_mean": True,
                "has_sum": False,
                "name": None,
                "source": "recorder",
                "statistic_id": entity_id,
                "unit_of_measurement": _UNIT_FOR_PROPERTY[property_name],
            }
            async_import_statistics(hass, metadata, statistics_rows)
            _LOGGER.debug(
                "Imported %d %s buckets for %s (%s)",
                len(statistics_rows),
                property_name,
                entity_id,
                device_id,
            )


async def _async_resolve_start_ms(
    hass: HomeAssistant,
    statistic_id: str,
    end_ms: int,
) -> int:
    """Return epoch ms to begin the next backfill window from.

    Resumes one bucket before the last imported point so any partial bucket gets
    recomputed. Caps the window to HISTORY_INITIAL_LOOKBACK so a long offline
    period doesn't trigger a giant single request.
    """
    initial_window_ms = int(HISTORY_INITIAL_LOOKBACK.total_seconds() * 1000)
    cap_ms = end_ms - initial_window_ms

    recorder = get_instance(hass)
    last_stats = await recorder.async_add_executor_job(
        get_last_statistics,
        hass,
        1,
        statistic_id,
        True,
        {"mean"},
    )
    rows = last_stats.get(statistic_id) if last_stats else None
    if not rows:
        return cap_ms

    last_end = rows[0].get("end")
    if isinstance(last_end, datetime):
        last_end_ms = int(last_end.timestamp() * 1000)
    elif isinstance(last_end, (int, float)):
        last_end_ms = int(last_end * 1000)
    else:
        return cap_ms

    resume_ms = last_end_ms - STATISTICS_BUCKET_SECONDS * 1000
    return max(resume_ms, cap_ms)


def _bucket_points(points: list[dict[str, Any]]) -> dict[datetime, list[float]]:
    """Group 10s history points into 5-minute UTC-aligned buckets."""
    buckets: dict[datetime, list[float]] = defaultdict(list)
    for point in points:
        ts_ms = point.get("timestamp")
        value = point.get("value")
        if ts_ms is None or value is None:
            continue
        try:
            value_f = float(value)
            ts_sec = int(ts_ms) // 1000
        except (TypeError, ValueError):
            continue
        bucket_sec = (ts_sec // STATISTICS_BUCKET_SECONDS) * STATISTICS_BUCKET_SECONDS
        bucket_dt = datetime.fromtimestamp(bucket_sec, tz=timezone.utc)
        buckets[bucket_dt].append(value_f)
    return buckets


