# Multan Smart Irrigation Agent

An API-driven **Utility-Based A* Smart Irrigation Agent** for farms in Multan, Pakistan. It combines live Open-Meteo weather and evapotranspiration (`ET0`) forecasts (with an atomic offline cache fallback), *Warabandi* canal rates, and MEPCO peak/off-peak electricity tariffs to produce daily irrigation plans and cost benchmarks.

**Author:** M. Abdullah Khalil (Roll No. 2510329) — BS Data Science, Air University Multan Campus

## Features
- **Live Weather + Offline Fallback:** Pulls 48-hour PKT forecast data (`ET0`, precipitation, probability, temperature) from Open-Meteo and atomically caches to `data/cache_weather.json`.
- **Dynamic Field Management:** Add custom fields (`Cotton`, `Wheat`, `Sugarcane`, `Mango`, `Fodder`) stored in `data/farm_state.json`.
- **Daily Auto-Update + Manual HITL Override:** Updates soil moisture daily (`api_model`) and allows farmer overrides (`manual_override`), both audited in `data/moisture_log.csv`.
- **4-Strategy AI Benchmark:** Compares **★ Utility-Based A* (Our Plan)**, **Uniform-Cost Search (UCS)**, **Greedy Best-First Search**, and **Simple Reflex** on identical inputs (Traditional Flood excluded).
- **Cost & Source History:** Logs every watering with `source`, `rate_pkr_m3`, and `cost_pkr` in `data/irrigation_history.csv`.
- **Daily Reports & Charts:** Upserts `data/daily_plans_log.json`, writes `data/reports/report_YYYY-MM-DD.md`, and renders Matplotlib charts in `images/`.

## Setup & Usage (Windows PowerShell)
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# Run automated checks
.\.venv\Scripts\python.exe tests_check.py

# Core CLI commands
.\.venv\Scripts\python.exe main.py status
.\.venv\Scripts\python.exe main.py add-field --name "Field A - Cotton" --crop Cotton --acres 4.0 --soil "Silt Loam" --moisture 22.0
.\.venv\Scripts\python.exe main.py override --field-id field_1 --moisture 24.5 --note "Probe check"
.\.venv\Scripts\python.exe main.py log-watering --field-id field_1 --water-m3 120
.\.venv\Scripts\python.exe main.py daily-report
.\.venv\Scripts\python.exe main.py history