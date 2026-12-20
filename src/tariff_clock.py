from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from config import (
    OFF_PEAK_RATE_PKR_M3,
    PEAK_END_HOUR,
    PEAK_RATE_PKR_M3,
    PEAK_START_HOUR,
    TIMEZONE,
    WARABANDI_DURATION_HOURS,
    WARABANDI_RATE_PKR_M3,
    WARABANDI_START_HOUR,
    WARABANDI_WEEKDAY,
)

PKT = ZoneInfo(TIMEZONE)


def to_pkt(dt: datetime) -> datetime:
    """Normalize any datetime into Asia/Karachi (PKT)."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=PKT)
    return dt.astimezone(PKT)


def is_warabandi_window(
    dt: datetime,
    weekday: int = WARABANDI_WEEKDAY,
    start_hour: int = WARABANDI_START_HOUR,
    duration_hours: int = WARABANDI_DURATION_HOURS,
) -> bool:
    """Return True when dt falls inside the configured weekly Warabandi canal turn."""
    local_dt = to_pkt(dt)
    end_hour = start_hour + duration_hours
    return local_dt.weekday() == weekday and start_hour <= local_dt.hour < end_hour


def is_peak_hour(dt: datetime) -> bool:
    """Return True during MEPCO evening peak hours (18:00-21:59 PKT)."""
    local_dt = to_pkt(dt)
    return PEAK_START_HOUR <= local_dt.hour < PEAK_END_HOUR


def get_water_rate(
    dt: datetime,
    weekday: int = WARABANDI_WEEKDAY,
    start_hour: int = WARABANDI_START_HOUR,
    duration_hours: int = WARABANDI_DURATION_HOURS,
) -> tuple[str, float]:
    """Return (source_label, rate_pkr_per_m3) for a given PKT timestamp."""
    if is_warabandi_window(dt, weekday, start_hour, duration_hours):
        return ("Warabandi Canal", WARABANDI_RATE_PKR_M3)
    if is_peak_hour(dt):
        return ("Tube-Well (Peak)", PEAK_RATE_PKR_M3)
    return ("Tube-Well (Off-Peak)", OFF_PEAK_RATE_PKR_M3)


def min_reachable_rate(
    start_dt: datetime,
    horizon_hours: int = 48,
    weekday: int = WARABANDI_WEEKDAY,
    start_hour: int = WARABANDI_START_HOUR,
    duration_hours: int = WARABANDI_DURATION_HOURS,
) -> float:
    """Lowest tariff available within horizon_hours (used by admissible A* heuristic)."""
    rates = [OFF_PEAK_RATE_PKR_M3]
    base_pkt = to_pkt(start_dt).replace(minute=0, second=0, microsecond=0)
    for offset in range(horizon_hours):
        _, rate = get_water_rate(
            base_pkt + timedelta(hours=offset),
            weekday=weekday,
            start_hour=start_hour,
            duration_hours=duration_hours,
        )
        rates.append(rate)
    return min(rates)
