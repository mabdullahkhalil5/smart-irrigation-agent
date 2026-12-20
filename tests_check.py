from __future__ import annotations

import json
import tempfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import config
from src import field_manager, reporter, tariff_clock, weather_api
from src.baseline_agents import benchmark_all_plans

PKT = ZoneInfo(config.TIMEZONE)


def test_tariff_boundaries() -> None:
    # MEPCO evening peak: 18:00-21:59 PKT -> 7.00; off-peak -> 4.30
    assert tariff_clock.get_water_rate(datetime(2026, 12, 20, 17, 59, tzinfo=PKT)) == ("Tube-Well (Off-Peak)", 4.30)
    assert tariff_clock.get_water_rate(datetime(2026, 12, 20, 18, 0, tzinfo=PKT)) == ("Tube-Well (Peak)", 7.00)
    assert tariff_clock.get_water_rate(datetime(2026, 12, 20, 21, 59, tzinfo=PKT)) == ("Tube-Well (Peak)", 7.00)
    assert tariff_clock.get_water_rate(datetime(2026, 12, 20, 22, 0, tzinfo=PKT)) == ("Tube-Well (Off-Peak)", 4.30)

    # Warabandi canal turn takes precedence over peak/off-peak (Wednesday 06:00-08:59 PKT)
    wed_canal = datetime(2026, 12, 23, 7, 0, tzinfo=PKT)
    assert tariff_clock.get_water_rate(wed_canal) == ("Warabandi Canal", 0.15)


def test_sandboxed_persistence_and_report() -> None:
    with tempfile.TemporaryDirectory() as tmp_dir:
        root = Path(tmp_dir)
        data_dir = root / "data"
        reports_dir = data_dir / "reports"
        images_dir = root / "images"

        # Redirect module paths so tests never pollute your real E:\smart_irrigation_agent\data
        field_manager.FARM_STATE_PATH = data_dir / "farm_state.json"
        field_manager.HISTORY_CSV_PATH = data_dir / "irrigation_history.csv"
        field_manager.MOISTURE_LOG_PATH = data_dir / "moisture_log.csv"
        reporter.PLANS_LOG_PATH = data_dir / "daily_plans_log.json"
        reporter.REPORTS_DIR = reports_dir
        reporter.IMAGES_DIR = images_dir
        weather_api.CACHE_WEATHER_PATH = data_dir / "cache_weather.json"

        f1 = field_manager.add_field("Field A - Cotton", "Cotton", 4.0, "Silt Loam", 22.0)
        f2 = field_manager.add_field("Field C - Sugarcane", "Sugarcane", 3.0, "Clay Loam", 18.0)

        # Manual HITL override + audit log
        overridden = field_manager.override_moisture_manual(f1["id"], 24.5, note="Probe test")
        assert overridden["moisture_source"] == "manual_override"
        assert overridden["current_moisture"] == 24.5
        assert (data_dir / "moisture_log.csv").exists()

        # Watering log with source, rate, cost, and 85% delivery efficiency
        entry = field_manager.log_irrigation(f2["id"], 120.0, "Tube-Well (Off-Peak)", 4.30)
        assert entry["cost_pkr"] == 516.0
        assert entry["moisture_after"] > 18.0

        # Synthetic 48h weather + offline cache fallback check
        fake_weather = {
            "mode": "cached_fallback",
            "daily_et0_mm": 4.2,
            "daily_rain_mm": 0.0,
            "et0_mm": [0.2] * 48,
            "effective_rain_mm": [0.0] * 48,
        }
        fields = field_manager.load_fields()
        plans = benchmark_all_plans(fields, fake_weather, start_dt=datetime(2026, 12, 20, 22, 0, tzinfo=PKT), steps=4)

        names = [p["name"] for p in plans]
        assert names == ["Utility-Based A*", "Uniform-Cost Search", "Greedy Best-First", "Simple Reflex"]
        assert "Traditional Flood" not in names

        # Idempotent daily report upsert (run twice on same date)
        r1 = reporter.build_daily_report(fields, plans, fake_weather, actions_logged=[entry], date_str="2026-12-20")
        r2 = reporter.build_daily_report(fields, plans, fake_weather, actions_logged=[entry], date_str="2026-12-20")
        assert r1 == r2 and r1.exists()

        log_entries = json.loads((data_dir / "daily_plans_log.json").read_text(encoding="utf-8"))
        assert len(log_entries) == 1
        assert "★ Utility-Based A* (OUR PLAN)" in r2.read_text(encoding="utf-8")


if __name__ == "__main__":
    test_tariff_boundaries()
    test_sandboxed_persistence_and_report()
    print("ALL TESTS PASSED")
