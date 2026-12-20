from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from config import IMAGES_DIR, PLANS_LOG_PATH, REPORTS_DIR, TIMEZONE
from src.field_manager import classify_urgency, load_irrigation_history

PKT = ZoneInfo(TIMEZONE)


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    tmp.replace(path)


def _plot_moisture_urgency(fields: list[dict[str, Any]], date_str: str) -> Path | None:
    if not fields:
        return None
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    names = [f["name"] for f in fields]
    moistures = [float(f["current_moisture"]) for f in fields]
    min_safes = [float(f["min_safe"]) for f in fields]
    statuses = [classify_urgency(f) for f in fields]

    color_map = {
        "DANGER": "#c0392b",
        "NEEDS WATER NOW": "#e67e22",
        "NEEDS WATER SOON": "#f1c40f",
        "SAFE": "#27ae60",
    }
    colors = [color_map.get(s, "#3498db") for s in statuses]

    fig, ax = plt.subplots(figsize=(8, max(3.2, 0.85 * len(fields) + 1.2)))
    y_pos = range(len(fields))
    ax.barh(list(y_pos), moistures, color=colors, height=0.55, label="Current Moisture (%)")
    ax.scatter(min_safes, list(y_pos), color="#1f2937", marker="|", s=450, linewidths=2.5, label="Min Safe Threshold")

    for i, (f, m, s) in enumerate(zip(fields, moistures, statuses)):
        src = f.get("moisture_source", "api_model")
        ax.text(m + 0.6, i, f"{m:.1f}% ({s}, {src})", va="center", fontsize=8.5)

    ax.set_yticks(list(y_pos))
    ax.set_yticklabels(names)
    ax.set_xlabel("Soil Moisture (%)")
    ax.set_title(f"Field Moisture & Urgency — {date_str}")
    ax.set_xlim(0, max(moistures + min_safes + [40.0]) + 14)
    ax.grid(axis="x", linestyle="--", alpha=0.4)
    ax.legend(loc="lower right", fontsize=8)
    fig.tight_layout()

    out_path = IMAGES_DIR / f"moisture_urgency_{date_str}.png"
    fig.savefig(out_path, dpi=150)
    plt.close(fig)
    return out_path


def _plot_plan_comparison(plans: list[dict[str, Any]], date_str: str) -> Path | None:
    if not plans:
        return None
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    ordered = sorted(plans, key=lambda p: float(p["cost_pkr"]))
    labels = [
        f"★ {p['name']}" if p.get("is_selected") else p["name"]
        for p in ordered
    ]
    costs = [float(p["cost_pkr"]) for p in ordered]
    bar_colors = ["#1b5e20" if p.get("is_selected") else "#90a4ae" for p in ordered]

    fig, ax = plt.subplots(figsize=(8, 4))
    bars = ax.bar(labels, costs, color=bar_colors, width=0.55)
    for bar, cost in zip(bars, costs):
        ax.text(
            bar.get_x() + bar.get_width() / 2,
            cost + max(costs) * 0.02,
            f"PKR {cost:,.0f}",
            ha="center",
            va="bottom",
            fontsize=8.5,
            fontweight="bold",
        )

    ax.set_ylabel("Estimated Cost (PKR)")
    ax.set_title(f"Daily Plan Cost Benchmark (A* Highlighted) — {date_str}")
    ax.grid(axis="y", linestyle="--", alpha=0.4)
    fig.tight_layout()

    out_path = IMAGES_DIR / f"plan_comparison_{date_str}.png"
    fig.savefig(out_path, dpi=150)
    plt.close(fig)
    return out_path


def _plot_source_cost_history(history: list[dict[str, str]]) -> Path | None:
    if not history:
        return None
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    dates = sorted({row["date"] for row in history if row.get("date")})
    sources = ["Warabandi Canal", "Tube-Well (Off-Peak)", "Tube-Well (Peak)"]
    totals: dict[str, dict[str, float]] = {src: defaultdict(float) for src in sources}
    other_totals: dict[str, float] = defaultdict(float)

    for row in history:
        d = row.get("date", "")
        src = row.get("source", "Other")
        cost = float(row.get("cost_pkr") or 0.0)
        if src in totals:
            totals[src][d] += cost
        else:
            other_totals[d] += cost

    fig, ax = plt.subplots(figsize=(8.5, 4))
    bottoms = [0.0] * len(dates)
    palette = {
        "Warabandi Canal": "#2e7d32",
        "Tube-Well (Off-Peak)": "#1565c0",
        "Tube-Well (Peak)": "#c62828",
    }

    for src in sources:
        vals = [totals[src][d] for d in dates]
        ax.bar(dates, vals, bottom=bottoms, label=src, color=palette[src], width=0.55)
        bottoms = [b + v for b, v in zip(bottoms, vals)]

    if any(other_totals.values()):
        vals = [other_totals[d] for d in dates]
        ax.bar(dates, vals, bottom=bottoms, label="Other", color="#757575", width=0.55)

    ax.set_ylabel("Total Cost (PKR)")
    ax.set_xlabel("Date")
    ax.set_title("Historical Irrigation Spend by Source")
    ax.grid(axis="y", linestyle="--", alpha=0.4)
    ax.legend(fontsize=8)
    plt.xticks(rotation=25, ha="right")
    fig.tight_layout()

    out_path = IMAGES_DIR / "source_cost_history.png"
    fig.savefig(out_path, dpi=150)
    plt.close(fig)
    return out_path


def build_daily_report(
    fields: list[dict[str, Any]],
    plans: list[dict[str, Any]],
    weather: dict[str, Any],
    actions_logged: list[dict[str, Any]] | None = None,
    date_str: str | None = None,
) -> Path:
    """Upsert daily_plans_log.json, generate charts, and write report_YYYY-MM-DD.md."""
    now = datetime.now(PKT)
    day_key = date_str or now.strftime("%Y-%m-%d")
    actions = actions_logged or []
    history = load_irrigation_history()
    today_history = [r for r in history if r.get("date") == day_key]

    ordered_plans = sorted(plans, key=lambda p: float(p["cost_pkr"]))
    selected = next((p for p in ordered_plans if p.get("is_selected")), ordered_plans[0] if ordered_plans else None)
    selected_cost = float(selected["cost_pkr"]) if selected else 0.0

    urgency_chart = _plot_moisture_urgency(fields, day_key)
    plan_chart = _plot_plan_comparison(ordered_plans, day_key)
    history_chart = _plot_source_cost_history(history)

    field_snapshot = [
        {
            "id": f["id"],
            "name": f["name"],
            "crop": f["crop"],
            "moisture": f["current_moisture"],
            "source": f.get("moisture_source", "api_model"),
            "urgency": classify_urgency(f),
        }
        for f in fields
    ]

    record = {
        "date": day_key,
        "generated_at": now.isoformat(timespec="seconds"),
        "weather_mode": weather.get("mode", "unknown"),
        "daily_et0_mm": weather.get("daily_et0_mm", 0.0),
        "daily_rain_mm": weather.get("daily_rain_mm", 0.0),
        "selected_plan": selected["name"] if selected else None,
        "fields": field_snapshot,
        "plans": ordered_plans,
        "actions_logged": actions,
    }

    existing_log: list[dict[str, Any]] = []
    if PLANS_LOG_PATH.exists() and PLANS_LOG_PATH.stat().st_size > 0:
        existing_log = json.loads(PLANS_LOG_PATH.read_text(encoding="utf-8"))
    upserted = [entry for entry in existing_log if entry.get("date") != day_key]
    upserted.append(record)
    upserted.sort(key=lambda e: e.get("date", ""))
    _atomic_write_json(PLANS_LOG_PATH, upserted)

    lines = [
        f"# Multan Smart Irrigation Daily Report — {day_key}",
        f"**Generated:** {now.strftime('%Y-%m-%d %H:%M PKT')} | **Weather Mode:** {weather.get('mode', 'unknown')} | **24h ET0:** {weather.get('daily_et0_mm', 0.0)} mm | **24h Eff. Rain:** {weather.get('daily_rain_mm', 0.0)} mm",
        "",
        "## Field Moisture & Urgency",
        "| Field | Crop | Moisture | Source | Min Safe | Status |",
        "|---|---|---:|---|---:|---|",
    ]
    for f in fields:
        status = classify_urgency(f)
        lines.append(
            f"| {f['name']} | {f['crop']} | {float(f['current_moisture']):.1f}% | {f.get('moisture_source', 'api_model')} | {float(f['min_safe']):.1f}% | **{status}** |"
        )

    if urgency_chart:
        lines += ["", f"![Field Moisture & Urgency](../../images/{urgency_chart.name})"]

    lines += [
        "",
        "## Daily Plan Comparison (Our A* Plan Highlighted)",
        "| Rank | Strategy | Water (m³) | Sources | Est. Cost (PKR) | Stress Penalty | Diff vs. Our Plan |",
        "|---:|---|---:|---|---:|---:|---|",
    ]
    for rank, p in enumerate(ordered_plans, start=1):
        cost = float(p["cost_pkr"])
        diff = cost - selected_cost
        is_sel = bool(p.get("is_selected"))
        label = f"**★ {p['name']} (OUR PLAN)**" if is_sel else p["name"]
        diff_str = "**SELECTED**" if is_sel else f"+{diff:.2f}"
        srcs = ", ".join(p.get("sources") or ["None"])
        lines.append(
            f"| {rank} | {label} | {float(p['water_m3']):.1f} | {srcs} | **{cost:,.2f}** | {float(p['stress_penalty']):.1f} | {diff_str} |"
        )

    if plan_chart:
        lines += ["", f"![Plan Cost Comparison](../../images/{plan_chart.name})"]

    lines += [
        "",
        "## Irrigation Cost & Source History (Today's Logged Waterings)",
        "| Time | Field | Water (m³) | Source | Rate (PKR/m³) | Cost (PKR) | Moisture |",
        "|---|---|---:|---|---:|---:|---|",
    ]
    if not today_history:
        lines.append("| - | No waterings logged today | 0.0 | - | 0.00 | 0.00 | - |")
    else:
        for row in today_history:
            lines.append(
                f"| {row['timestamp']} | {row['field_name']} | {row['water_m3']} | **{row['source']}** | {row['rate_pkr_m3']} | **{row['cost_pkr']}** | {row['moisture_before']}% -> {row['moisture_after']}% |"
            )

    total_hist_cost = sum(float(r.get("cost_pkr") or 0.0) for r in history)
    total_hist_water = sum(float(r.get("water_m3") or 0.0) for r in history)
    lines += [
        "",
        f"**Cumulative History Totals:** {total_hist_water:,.1f} m³ | **PKR {total_hist_cost:,.2f}**",
    ]

    if history_chart:
        lines += ["", f"![Source Cost History](../../images/{history_chart.name})"]

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    report_path = REPORTS_DIR / f"report_{day_key}.md"
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return report_path
