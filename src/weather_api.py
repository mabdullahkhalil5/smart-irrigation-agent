from __future__ import annotations

import json
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import requests

from config import CACHE_WEATHER_PATH, LATITUDE, LONGITUDE, TIMEZONE

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
PKT = ZoneInfo(TIMEZONE)


def _atomic_write_json(path, payload: dict[str, Any]) -> None:
    """Write JSON safely via temp file + replace to avoid partial cache files."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    tmp_path.replace(path)


def _normalize_hourly(raw: dict[str, Any], hours: int = 48, mode: str = "live") -> dict[str, Any]:
    """Slice and sanitize Open-Meteo hourly arrays into a clean internal contract."""
    hourly = raw.get("hourly", {})
    times = hourly.get("time", [])[:hours]

    def _slice_floats(key: str, default: float = 0.0) -> list[float]:
        values = hourly.get(key, [])[:hours]
        cleaned: list[float] = []
        for val in values:
            cleaned.append(float(val) if val is not None else default)
        return cleaned

    rain_mm = _slice_floats("precipitation", 0.0)
    rain_prob = _slice_floats("precipitation_probability", 0.0)
    et0_mm = _slice_floats("et0_fao_evapotranspiration", 0.0)
    temp_c = _slice_floats("temperature_2m", 25.0)

    # Probability-weighted rainfall matches the Chapter 6.3 uncertainty safeguard
    effective_rain_mm = [
        round(r * (max(0.0, min(100.0, p)) / 100.0), 3)
        for r, p in zip(rain_mm, rain_prob)
    ]

    daily_et0_mm = round(sum(et0_mm[:24]), 2) if et0_mm else 0.0
    daily_rain_mm = round(sum(effective_rain_mm[:24]), 2) if effective_rain_mm else 0.0

    return {
        "mode": mode,
        "fetched_at": raw.get("fetched_at") or datetime.now(PKT).isoformat(timespec="seconds"),
        "latitude": LATITUDE,
        "longitude": LONGITUDE,
        "timezone": TIMEZONE,
        "times": times,
        "temp_c": temp_c,
        "rain_mm": rain_mm,
        "rain_prob": rain_prob,
        "effective_rain_mm": effective_rain_mm,
        "et0_mm": et0_mm,
        "daily_et0_mm": daily_et0_mm,
        "daily_rain_mm": daily_rain_mm,
    }


def fetch_weather(hours: int = 48, timeout_s: float = 10.0) -> dict[str, Any]:
    """Fetch live Open-Meteo data for Multan; fall back to atomic cache if offline."""
    params = {
        "latitude": LATITUDE,
        "longitude": LONGITUDE,
        "hourly": [
            "temperature_2m",
            "precipitation",
            "precipitation_probability",
            "et0_fao_evapotranspiration",
        ],
        "timezone": TIMEZONE,
        "forecast_days": 2,
    }

    try:
        response = requests.get(OPEN_METEO_URL, params=params, timeout=timeout_s)
        response.raise_for_status()
        payload = response.json()
        payload["fetched_at"] = datetime.now(PKT).isoformat(timespec="seconds")
        _atomic_write_json(CACHE_WEATHER_PATH, payload)
        return _normalize_hourly(payload, hours=hours, mode="live")
    except (requests.RequestException, ValueError, KeyError) as exc:
        if CACHE_WEATHER_PATH.exists():
            cached = json.loads(CACHE_WEATHER_PATH.read_text(encoding="utf-8"))
            normalized = _normalize_hourly(cached, hours=hours, mode="cached_fallback")
            normalized["fallback_reason"] = str(exc)
            return normalized
        raise RuntimeError(
            f"Weather API failed ({exc}) and no cache exists at {CACHE_WEATHER_PATH}."
        ) from exc
