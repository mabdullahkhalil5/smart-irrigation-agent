from pathlib import Path

# Location & timezone (Basti Malook / Multan, Pakistan)
LATITUDE = 30.1575
LONGITUDE = 71.5249
TIMEZONE = "Asia/Karachi"

# Water & electricity tariffs (PKR per m^3)
WARABANDI_RATE_PKR_M3 = 0.15
OFF_PEAK_RATE_PKR_M3 = 4.30
PEAK_RATE_PKR_M3 = 7.00

# MEPCO peak window (18:00 to 21:59 PKT)
PEAK_START_HOUR = 18
PEAK_END_HOUR = 22

# Weekly Warabandi canal turn defaults (0 = Monday, 6 = Sunday)
WARABANDI_WEEKDAY = 2
WARABANDI_START_HOUR = 6
WARABANDI_DURATION_HOURS = 3

# Delivery efficiency: 85% reaches roots in simulation/logging; 1.0 in heuristic h(n)
PIPE_EFFICIENCY = 0.85
HEURISTIC_EFFICIENCY = 1.0

# Discrete watering actions (m^3)
ACTION_DOSES_M3 = (0, 60, 120, 180)

# FAO-56 aligned crop presets
CROP_PRESETS = {
    "Cotton": {"kc": 1.15, "wilting_point": 14.0, "min_safe": 26.0, "max_safe": 33.0, "m3_per_1pct": 15.0},
    "Wheat": {"kc": 1.15, "wilting_point": 10.0, "min_safe": 22.0, "max_safe": 27.0, "m3_per_1pct": 12.0},
    "Sugarcane": {"kc": 1.25, "wilting_point": 18.0, "min_safe": 30.0, "max_safe": 38.0, "m3_per_1pct": 20.0},
    "Mango": {"kc": 0.90, "wilting_point": 18.0, "min_safe": 30.0, "max_safe": 38.0, "m3_per_1pct": 20.0},
    "Fodder": {"kc": 0.95, "wilting_point": 12.0, "min_safe": 22.0, "max_safe": 28.0, "m3_per_1pct": 12.0},
}

# Storage paths
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
REPORTS_DIR = DATA_DIR / "reports"
IMAGES_DIR = BASE_DIR / "images"

FARM_STATE_PATH = DATA_DIR / "farm_state.json"
HISTORY_CSV_PATH = DATA_DIR / "irrigation_history.csv"
MOISTURE_LOG_PATH = DATA_DIR / "moisture_log.csv"
PLANS_LOG_PATH = DATA_DIR / "daily_plans_log.json"
CACHE_WEATHER_PATH = DATA_DIR / "cache_weather.json"
