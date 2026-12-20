from __future__ import annotations

import argparse
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from config import CROP_PRESETS, TIMEZONE
from src.baseline_agents import benchmark_all_plans
from src.field_manager import (
    add_field,
    apply_daily_weather_update,
    classify_urgency,
    load_fields,
    load_irrigation_history,
    log_irrigation,
    override_moisture_manual,
)
from src.reporter import build_daily_report
from src.tariff_clock import get_water_rate
from src.weather_api import fetch_weather

PKT = ZoneInfo(TIMEZONE)


def _print_fields_table(fields: list[dict[str, Any]]) -> None:
    if not fields:
        print("No fields found. Run dd-field first.")
        return
    print(f"{'ID':<9} {'Field':<22} {'Crop':<11} {'Moist%':<7} {'MinSafe':<7} {'Source':<15} {'Status'}")
    print("-" * 92)
    for f in fields:
        status = classify_urgency(f)
        print(
            f"{f['id']:<9} {f['name'][:21]:<22} {f['crop']:<11} "
            f"{float(f['current_moisture']):<7.1f} {float(f['min_safe']):<7.1f} "
            f"{str(f.get('moisture_source', 'api_model')):<15} {status}"
        )


def cmd_status(args: argparse.Namespace) -> None:
    weather = fetch_weather(hours=48)
    fields = load_fields()
    print(
        f"Multan Farm Status | Mode: {weather['mode']} | "
        f"24h ET0: {weather['daily_et0_mm']} mm | 24h Eff. Rain: {weather['daily_rain_mm']} mm"
    )
    _print_fields_table(fields)


def cmd_add_field(args: argparse.Namespace) -> None:
    crop = args.crop or input(f"Crop ({', '.join(CROP_PRESETS)}): ").strip() or "Wheat"
    name = args.name or input("Field name (e.g., Field A - Cotton): ").strip()
    acres = args.acres if args.acres is not None else float(input("Acres: ").strip())
    soil = args.soil or input("Soil type (e.g., Silt Loam): ").strip() or "Loam"
    moisture = (
        args.moisture
        if args.moisture is not None
        else float(input("Current moisture (%): ").strip())
    )
    record = add_field(name=name, crop=crop, acres=acres, soil_type=soil, current_moisture=moisture)
    print(f"Added {record['id']} ({record['name']}) at {record['current_moisture']}%.")


def cmd_override(args: argparse.Namespace) -> None:
    fields = load_fields()
    if not fields:
        print("No fields found.")
        return
    _print_fields_table(fields)
    field_id = args.field_id or input("Field ID to override: ").strip()
    moisture = (
        args.moisture
        if args.moisture is not None
        else float(input("Corrected moisture (%): ").strip())
    )
    note = args.note or input("Note (optional): ").strip() or "Manual farmer check"
    updated = override_moisture_manual(field_id=field_id, new_moisture=moisture, note=note)
    print(
        f"Updated {updated['name']} -> {updated['current_moisture']}% "
        f"(source={updated['moisture_source']})."
    )


def cmd_log_watering(args: argparse.Namespace) -> None:
    fields = load_fields()
    if not fields:
        print("No fields found.")
        return
    _print_fields_table(fields)
    field_id = args.field_id or input("Field ID: ").strip()
    water_m3 = (
        args.water_m3
        if args.water_m3 is not None
        else float(input("Water applied (m^3): ").strip())
    )
    default_source, default_rate = get_water_rate(datetime.now(PKT))
    source = args.source or default_source
    rate = args.rate if args.rate is not None else default_rate
    entry = log_irrigation(field_id=field_id, water_m3=water_m3, source=source, rate_pkr_m3=rate)
    print(
        f"Logged {entry['water_m3']} m^3 on {entry['field_name']} via {entry['source']} "
        f"@ PKR {entry['rate_pkr_m3']}/m^3 = PKR {entry['cost_pkr']:.2f} "
        f"({entry['moisture_before']}% -> {entry['moisture_after']}%)."
    )


def cmd_daily_report(args: argparse.Namespace) -> None:
    weather = fetch_weather(hours=48)
    fields = load_fields()
    if not args.skip_update and fields:
        fields = apply_daily_weather_update(
            rain_mm=weather["daily_rain_mm"],
            et0_mm=weather["daily_et0_mm"],
        )

    plans = benchmark_all_plans(
        fields=fields,
        weather=weather,
        start_dt=datetime.now(PKT),
        steps=args.steps,
        step_hours=args.step_hours,
        budget_m3=args.budget,
    )
    report_path = build_daily_report(
        fields=fields,
        plans=plans,
        weather=weather,
        date_str=args.date,
    )
    print(f"Daily report written to: {report_path}")
    print("Plan comparison (sorted by cost):")
    for p in sorted(plans, key=lambda x: float(x["cost_pkr"])):
        marker = "★ OUR PLAN" if p.get("is_selected") else "          "
        print(f"  {marker} | {p['name']:<20} | {float(p['water_m3']):>6.1f} m^3 | PKR {float(p['cost_pkr']):>8.2f}")


def cmd_history(args: argparse.Namespace) -> None:
    rows = load_irrigation_history()
    if not rows:
        print("No irrigation history recorded yet.")
        return
    recent = rows[-args.limit :]
    total_water = sum(float(r.get("water_m3") or 0.0) for r in rows)
    total_cost = sum(float(r.get("cost_pkr") or 0.0) for r in rows)
    print(f"Showing last {len(recent)} of {len(rows)} records | Total: {total_water:.1f} m^3, PKR {total_cost:,.2f}")
    for r in recent:
        print(
            f"  {r['timestamp']} | {r['field_name']:<20} | {r['water_m3']:>6} m^3 | "
            f"{r['source']:<20} | PKR {float(r['cost_pkr']):>7.2f}"
        )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Multan Smart Irrigation Agent CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_status = sub.add_parser("status", help="Show live weather & crop urgency")
    p_status.set_defaults(func=cmd_status)

    p_add = sub.add_parser("add-field", help="Add a custom field")
    p_add.add_argument("--name")
    p_add.add_argument("--crop", choices=list(CROP_PRESETS.keys()))
    p_add.add_argument("--acres", type=float)
    p_add.add_argument("--soil")
    p_add.add_argument("--moisture", type=float)
    p_add.set_defaults(func=cmd_add_field)

    p_ovr = sub.add_parser("override", help="Manually override a field's moisture")
    p_ovr.add_argument("--field-id")
    p_ovr.add_argument("--moisture", type=float)
    p_ovr.add_argument("--note")
    p_ovr.set_defaults(func=cmd_override)

    p_log = sub.add_parser("log-watering", help="Log a watering event with cost & source")
    p_log.add_argument("--field-id")
    p_log.add_argument("--water-m3", type=float)
    p_log.add_argument("--source")
    p_log.add_argument("--rate", type=float)
    p_log.set_defaults(func=cmd_log_watering)

    p_rep = sub.add_parser("daily-report", help="Update daily moisture, benchmark 4 plans, write report")
    p_rep.add_argument("--date", help="Override report date (YYYY-MM-DD)")
    p_rep.add_argument("--steps", type=int, default=8)
    p_rep.add_argument("--step-hours", type=int, default=6)
    p_rep.add_argument("--budget", type=float, default=1200.0)
    p_rep.add_argument("--skip-update", action="store_true", help="Skip daily api_model moisture update")
    p_rep.set_defaults(func=cmd_daily_report)

    p_hist = sub.add_parser("history", help="Show irrigation cost & source history")
    p_hist.add_argument("--limit", type=int, default=15)
    p_hist.set_defaults(func=cmd_history)

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
