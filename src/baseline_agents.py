from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from config import PIPE_EFFICIENCY
from src.astar_planner import _stress_penalty, plan_with_astar
from src.tariff_clock import get_water_rate


def plan_with_simple_reflex(
    fields: list[dict[str, Any]],
    weather: dict[str, Any],
    start_dt: datetime,
    steps: int = 8,
    step_hours: int = 6,
    budget_m3: float = 1200.0,
) -> dict[str, Any]:
    """Baseline: immediately water the first field below min_safe with 120 m³."""
    et0_series = weather.get("et0_mm") or [0.2] * (steps * step_hours)
    rain_series = weather.get("effective_rain_mm") or [0.0] * (steps * step_hours)

    moistures = [float(f["current_moisture"]) for f in fields]
    remaining_budget = budget_m3
    total_cost = 0.0
    total_water = 0.0
    total_stress = 0.0
    sources_used: set[str] = set()
    schedule: list[dict[str, Any]] = []

    for step in range(steps):
        step_dt = start_dt + timedelta(hours=step * step_hours)
        source, rate = get_water_rate(step_dt)
        start_idx = step * step_hours
        end_idx = start_idx + step_hours
        step_et0 = sum(et0_series[start_idx:end_idx])
        step_rain = sum(rain_series[start_idx:end_idx])

        # Simple reflex rule: pick the first field below min_safe
        action_field_idx: int | None = None
        for idx, f in enumerate(fields):
            if moistures[idx] < float(f["min_safe"]):
                action_field_idx = idx
                break

        dose = 0.0
        if action_field_idx is not None and remaining_budget >= 120.0:
            dose = 120.0
            remaining_budget -= dose
            cost = dose * rate
            total_cost += cost
            total_water += dose
            sources_used.add(source)
            gain_pct = (dose * PIPE_EFFICIENCY) / float(fields[action_field_idx]["m3_per_1pct"])
            moistures[action_field_idx] = min(100.0, moistures[action_field_idx] + gain_pct)
            schedule.append(
                {
                    "time": step_dt.strftime("%Y-%m-%d %H:%M"),
                    "field": fields[action_field_idx]["name"],
                    "water_m3": dose,
                    "source": source,
                    "cost_pkr": round(cost, 2),
                }
            )

        # Advance soil moisture for this 6-hour step
        for idx, f in enumerate(fields):
            loss = (step_et0 * float(f["kc"]) - step_rain) * 0.1
            moistures[idx] = max(0.0, min(100.0, moistures[idx] - loss))
            total_stress += _stress_penalty(moistures[idx], f)

    return {
        "name": "Simple Reflex",
        "is_selected": False,
        "water_m3": round(total_water, 1),
        "cost_pkr": round(total_cost, 2),
        "stress_penalty": round(total_stress, 1),
        "sources": sorted(sources_used) if sources_used else ["None"],
        "schedule": schedule,
    }


def benchmark_all_plans(
    fields: list[dict[str, Any]],
    weather: dict[str, Any],
    start_dt: datetime,
    steps: int = 8,
    step_hours: int = 6,
    budget_m3: float = 1200.0,
) -> list[dict[str, Any]]:
    """Run Utility-Based A* (primary) and Simple Reflex (baseline) on identical inputs."""
    astar_plan = plan_with_astar(
        fields=fields,
        weather=weather,
        start_dt=start_dt,
        steps=steps,
        step_hours=step_hours,
        budget_m3=budget_m3,
    )
    astar_plan["is_selected"] = True

    reflex_plan = plan_with_simple_reflex(
        fields=fields,
        weather=weather,
        start_dt=start_dt,
        steps=steps,
        step_hours=step_hours,
        budget_m3=budget_m3,
    )

    return [astar_plan, reflex_plan]