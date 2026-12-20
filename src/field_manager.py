from __future__ import annotations

import csv
import json
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from config import (
    CROP_PRESETS,
    FARM_STATE_PATH,
    HISTORY_CSV_PATH,
    MOISTURE_LOG_PATH,
    PIPE_EFFICIENCY,
    TIMEZONE,
)

PKT = ZoneInfo(TIMEZONE)

HISTORY_HEADERS = [
    "timestamp",
    "date",
    "field_id",
    "field_name",
    "crop",
    "water_m3",
    "source",
    "rate_pkr_m3",
    "cost_pkr",
    "moisture_before",
    "moisture_after",
]

MOISTURE_HEADERS = [
    "timestamp",
    "field_id",
    "field_name",
    "old_moisture",
    "new_moisture",
    "source",
    "note",
]


def _now_pkt() -> datetime:
    return datetime.now(PKT)


def load_fields() -> list[dict[str, Any]]:
    """Load persisted field definitions and current moisture states."""
    if not FARM_STATE_PATH.exists():
        return []
    raw = json.loads(FARM_STATE_PATH.read_text(encoding="utf-8"))
    return list(raw.get("fields", []))


def save_fields(fields: list[dict[str, Any]]) -> None:
    """Atomically persist field states to data/farm_state.json."""
    FARM_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = FARM_STATE_PATH.with_suffix(FARM_STATE_PATH.suffix + ".tmp")
    payload = {"fields": fields}
    tmp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    tmp_path.replace(FARM_STATE_PATH)


def add_field(
    name: str,
    crop: str,
    acres: float,
    soil_type: str,
    current_moisture: float,
    m3_per_1pct: float | None = None,
) -> dict[str, Any]:
    """Create and persist a new farm field using FAO-56 crop presets."""
    if acres <= 0:
        raise ValueError("Acres must be greater than 0.")
    if not (0.0 <= current_moisture <= 60.0):
        raise ValueError("Moisture must be between 0% and 60%.")

    preset = CROP_PRESETS.get(crop, CROP_PRESETS["Wheat"])
    fields = load_fields()
    next_num = len(fields) + 1
    field_id = f"field_{next_num}"
    existing_ids = {f.get("id") for f in fields}
    while field_id in existing_ids:
        next_num += 1
        field_id = f"field_{next_num}"

    record = {
        "id": field_id,
        "name": name.strip(),
        "crop": crop,
        "acres": round(float(acres), 2),
        "soil_type": soil_type.strip(),
        "kc_value": float(preset["kc"]),
        "wilting_point": float(preset["wilting_point"]),
        "min_safe": float(preset["min_safe"]),
        "max_safe": float(preset["max_safe"]),
        "m3_per_1pct": float(m3_per_1pct if m3_per_1pct is not None else preset["m3_per_1pct"]),
        "current_moisture": round(float(current_moisture), 1),
        "moisture_source": "manual_init",
        "last_updated": _now_pkt().isoformat(timespec="seconds"),
    }
    fields.append(record)
    save_fields(fields)
    return record


def _append_moisture_log(
    field: dict[str, Any],
    old_moisture: float,
    new_moisture: float,
    source: str,
    note: str,
) -> None:
    MOISTURE_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    write_header = not MOISTURE_LOG_PATH.exists() or MOISTURE_LOG_PATH.stat().st_size == 0
    now = _now_pkt()
    with MOISTURE_LOG_PATH.open("a", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        if write_header:
            writer.writerow(MOISTURE_HEADERS)
        writer.writerow([
            now.strftime("%Y-%m-%d %H:%M"),
            field["id"],
            field["name"],
            round(old_moisture, 1),
            round(new_moisture, 1),
            source,
            note,
        ])


def apply_daily_weather_update(rain_mm: float, et0_mm: float) -> list[dict[str, Any]]:
    """Update every field once per day from ET0 and rain; tags source='api_model'."""
    fields = load_fields()
    now_iso = _now_pkt().isoformat(timespec="seconds")
    for field in fields:
        old_val = float(field["current_moisture"])
        loss_mm = float(et0_mm) * float(field["kc_value"])
        net_pct = (float(rain_mm) - loss_mm) * 0.35
        upper_cap = float(field["max_safe"]) + 5.0
        new_val = round(max(0.0, min(upper_cap, old_val + net_pct)), 1)

        field["current_moisture"] = new_val
        field["moisture_source"] = "api_model"
        field["last_updated"] = now_iso
        _append_moisture_log(
            field,
            old_val,
            new_val,
            source="api_model",
            note=f"rain={rain_mm:.2f}mm, et0={et0_mm:.2f}mm",
        )
    save_fields(fields)
    return fields


def override_moisture_manual(
    field_id: str,
    new_moisture: float,
    note: str = "Manual farmer check",
) -> dict[str, Any]:
    """Overwrite a field's moisture manually and record an audit entry."""
    if not (0.0 <= new_moisture <= 60.0):
        raise ValueError("Moisture must be between 0% and 60%.")

    fields = load_fields()
    target = next((f for f in fields if f["id"] == field_id), None)
    if target is None:
        raise ValueError(f"Field '{field_id}' not found.")

    old_val = float(target["current_moisture"])
    new_val = round(float(new_moisture), 1)
    target["current_moisture"] = new_val
    target["moisture_source"] = "manual_override"
    target["last_updated"] = _now_pkt().isoformat(timespec="seconds")
    save_fields(fields)

    _append_moisture_log(target, old_val, new_val, source="manual_override", note=note)
    return target


def classify_urgency(field: dict[str, Any], expected_24h_loss_pct: float = 2.0) -> str:
    """Classify crop urgency for CLI tables and daily reports."""
    moisture = float(field["current_moisture"])
    wilting = float(field["wilting_point"])
    min_safe = float(field["min_safe"])

    if moisture <= wilting + 4.0:
        return "DANGER"
    if moisture < min_safe:
        return "NEEDS WATER NOW"
    if (moisture - expected_24h_loss_pct) < min_safe:
        return "NEEDS WATER SOON"
    return "SAFE"


def log_irrigation(
    field_id: str,
    water_m3: float,
    source: str,
    rate_pkr_m3: float,
) -> dict[str, Any]:
    """Record a watering event with source, rate, and PKR cost; update moisture."""
    if water_m3 <= 0:
        raise ValueError("water_m3 must be positive.")
    if rate_pkr_m3 < 0:
        raise ValueError("rate_pkr_m3 cannot be negative.")

    fields = load_fields()
    target = next((f for f in fields if f["id"] == field_id), None)
    if target is None:
        raise ValueError(f"Field '{field_id}' not found.")

    moisture_before = float(target["current_moisture"])
    effective_m3 = float(water_m3) * PIPE_EFFICIENCY
    gain_pct = effective_m3 / float(target["m3_per_1pct"])
    upper_cap = float(target["max_safe"]) + 2.0
    moisture_after = round(min(upper_cap, moisture_before + gain_pct), 1)

    target["current_moisture"] = moisture_after
    target["last_updated"] = _now_pkt().isoformat(timespec="seconds")
    save_fields(fields)

    cost_pkr = round(float(water_m3) * float(rate_pkr_m3), 2)
    now = _now_pkt()

    HISTORY_CSV_PATH.parent.mkdir(parents=True, exist_ok=True)
    write_header = not HISTORY_CSV_PATH.exists() or HISTORY_CSV_PATH.stat().st_size == 0
    entry = {
        "timestamp": now.strftime("%Y-%m-%d %H:%M"),
        "date": now.strftime("%Y-%m-%d"),
        "field_id": target["id"],
        "field_name": target["name"],
        "crop": target["crop"],
        "water_m3": round(float(water_m3), 2),
        "source": source,
        "rate_pkr_m3": round(float(rate_pkr_m3), 2),
        "cost_pkr": cost_pkr,
        "moisture_before": round(moisture_before, 1),
        "moisture_after": moisture_after,
    }
    with HISTORY_CSV_PATH.open("a", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=HISTORY_HEADERS)
        if write_header:
            writer.writeheader()
        writer.writerow(entry)

    return entry


def load_irrigation_history() -> list[dict[str, str]]:
    """Read all logged irrigation events from CSV."""
    if not HISTORY_CSV_PATH.exists() or HISTORY_CSV_PATH.stat().st_size == 0:
        return []
    with HISTORY_CSV_PATH.open("r", newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))
