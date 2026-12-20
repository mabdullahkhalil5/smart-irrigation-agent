from __future__ import annotations

import heapq
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from config import ACTION_DOSES_M3, PIPE_EFFICIENCY, TIMEZONE
from src.astar_planner import _heuristic_cost, _quantize_state_key, _stress_penalty, plan_with_astar
from src.tariff_clock import get_water_rate

PKT = ZoneInfo(TIMEZONE)


def _simulate_step(
    fields: list[dict[str, Any]],
    moistures: tuple[float, ...],
    field_idx: int | None,
    dose: float,
    step_et0: float,
    step_rain: float,
    rate_pkr_m3: float,
) -> tuple[tuple[float, ...], float, float]:
    """Advance all fields by one step using 85% pipe delivery efficiency."""
    next_moistures: list[float] = []
    stress_sum = 0.0
    for idx, field in enumerate(fields):
        m = moistures[idx]
        loss_pct = (step_et0 * float(field["kc_value"]) - step_rain) * 0.35
        gain_pct = (dose * PIPE_EFFICIENCY / float(field["m3_per_1pct"])) if idx == field_idx and dose > 0 else 0.0
        next_m = max(0.0, min(float(field["max_safe"]) + 5.0, m + gain_pct - loss_pct))
        next_moistures.append(round(next_m, 2))
        stress_sum += _stress_penalty(field, next_m)
    water_cost = dose * rate_pkr_m3
    return tuple(next_moistures), round(water_cost + stress_sum * 0.15, 2), round(stress_sum, 2)


def plan_with_ucs(
    fields: list[dict[str, Any]],
    weather: dict[str, Any],
    start_dt: datetime | None = None,
    steps: int = 8,
    step_hours: int = 6,
    budget_m3: float = 1200.0,
    max_expansions: int = 12000,
) -> dict[str, Any]:
    """Uniform-Cost Search: optimal cost without a heuristic (expands more nodes)."""
    if not fields:
        return {"name": "Uniform-Cost Search", "water_m3": 0.0, "sources": [], "cost_pkr": 0.0, "stress_penalty": 0.0, "nodes_expanded": 0, "is_selected": False}

    base_dt = (start_dt or datetime.now(PKT)).astimezone(PKT)
    et0_series = weather.get("et0_mm", [])
    rain_series = weather.get("effective_rain_mm", weather.get("rain_mm", []))
    init_moistures = tuple(float(f["current_moisture"]) for f in fields)

    counter = 0
    pq: list[tuple[Any, ...]] = [(0.0, counter, 0, float(budget_m3), init_moistures, 0.0, 0.0, [])]
    visited: dict[tuple[int, int, tuple[float, ...]], float] = {}
    nodes_expanded = 0
    best_partial = (0.0, 0.0, 0.0, [])

    while pq and nodes_expanded < max_expansions:
        g_cost, _, step_idx, budget_left, moistures, water_used, stress_sum, sources = heapq.heappop(pq)
        nodes_expanded += 1
        if step_idx > 0 and (step_idx, -g_cost) > (1, -best_partial[0]):
            best_partial = (g_cost, water_used, stress_sum, sources)

        if step_idx >= steps:
            return {
                "name": "Uniform-Cost Search",
                "water_m3": round(water_used, 1),
                "sources": sorted(set(sources)),
                "cost_pkr": round(g_cost, 2),
                "stress_penalty": round(stress_sum, 2),
                "nodes_expanded": nodes_expanded,
                "is_selected": False,
            }

        key = _quantize_state_key(step_idx, budget_left, moistures)
        if key in visited and visited[key] <= g_cost:
            continue
        visited[key] = g_cost

        slot_dt = base_dt + timedelta(hours=step_idx * step_hours)
        source_label, rate_pkr_m3 = get_water_rate(slot_dt)
        start_h = step_idx * step_hours
        step_et0 = sum(et0_series[start_h:start_h + step_hours]) if et0_series else 1.2
        step_rain = sum(rain_series[start_h:start_h + step_hours]) if rain_series else 0.0

        options: list[tuple[int | None, float]] = [(None, 0.0)]
        for idx, field in enumerate(fields):
            if moistures[idx] < float(field["min_safe"]):
                for dose in ACTION_DOSES_M3:
                    if dose > 0 and dose <= budget_left:
                        options.append((idx, float(dose)))

        for field_idx, dose in options:
            next_m, step_cost, step_stress = _simulate_step(fields, moistures, field_idx, dose, step_et0, step_rain, rate_pkr_m3)
            next_sources = list(sources) + ([source_label] if dose > 0 else [])
            counter += 1
            heapq.heappush(pq, (round(g_cost + step_cost, 2), counter, step_idx + 1, budget_left - dose, next_m, water_used + dose, stress_sum + step_stress, next_sources))

    return {
        "name": "Uniform-Cost Search",
        "water_m3": round(best_partial[1], 1),
        "sources": sorted(set(best_partial[3])),
        "cost_pkr": round(best_partial[0], 2),
        "stress_penalty": round(best_partial[2], 2),
        "nodes_expanded": nodes_expanded,
        "is_selected": False,
    }


def plan_with_greedy(
    fields: list[dict[str, Any]],
    weather: dict[str, Any],
    start_dt: datetime | None = None,
    steps: int = 8,
    step_hours: int = 6,
    budget_m3: float = 1200.0,
) -> dict[str, Any]:
    """Greedy Best-First: picks the action with lowest immediate heuristic h(n) per step."""
    if not fields:
        return {"name": "Greedy Best-First", "water_m3": 0.0, "sources": [], "cost_pkr": 0.0, "stress_penalty": 0.0, "nodes_expanded": 0, "is_selected": False}

    base_dt = (start_dt or datetime.now(PKT)).astimezone(PKT)
    et0_series = weather.get("et0_mm", [])
    rain_series = weather.get("effective_rain_mm", weather.get("rain_mm", []))
    horizon_hours = steps * step_hours

    moistures = tuple(float(f["current_moisture"]) for f in fields)
    budget_left = float(budget_m3)
    total_cost = 0.0
    total_water = 0.0
    total_stress = 0.0
    sources: list[str] = []
    nodes_expanded = 0

    for step_idx in range(steps):
        slot_dt = base_dt + timedelta(hours=step_idx * step_hours)
        source_label, rate_pkr_m3 = get_water_rate(slot_dt)
        start_h = step_idx * step_hours
        end_h = start_h + step_hours
        step_et0 = sum(et0_series[start_h:end_h]) if et0_series else 1.2
        step_rain = sum(rain_series[start_h:end_h]) if rain_series else 0.0
        rem_rain = sum(rain_series[end_h:horizon_hours]) if rain_series else 0.0

        options: list[tuple[int | None, float]] = [(None, 0.0)]
        for idx, field in enumerate(fields):
            if moistures[idx] < float(field["min_safe"]):
                for dose in (60.0, 120.0, 180.0):
                    if dose <= budget_left:
                        options.append((idx, dose))

        best_choice = None
        for field_idx, dose in options:
            nodes_expanded += 1
            next_m, step_cost, step_stress = _simulate_step(fields, moistures, field_idx, dose, step_et0, step_rain, rate_pkr_m3)
            h_next = _heuristic_cost(fields, next_m, base_dt, step_idx + 1, step_hours, rem_rain, horizon_hours)
            score = (h_next, step_cost)
            if best_choice is None or score < best_choice[0]:
                best_choice = (score, field_idx, dose, next_m, step_cost, step_stress)

        _, chosen_idx, chosen_dose, moistures, step_cost, step_stress = best_choice  # type: ignore[misc]
        budget_left -= chosen_dose
        total_water += chosen_dose
        total_cost += step_cost
        total_stress += step_stress
        if chosen_idx is not None and chosen_dose > 0:
            sources.append(source_label)

    return {
        "name": "Greedy Best-First",
        "water_m3": round(total_water, 1),
        "sources": sorted(set(sources)),
        "cost_pkr": round(total_cost, 2),
        "stress_penalty": round(total_stress, 2),
        "nodes_expanded": nodes_expanded,
        "is_selected": False,
    }


def plan_with_simple_reflex(
    fields: list[dict[str, Any]],
    weather: dict[str, Any],
    start_dt: datetime | None = None,
    steps: int = 8,
    step_hours: int = 6,
    budget_m3: float = 1200.0,
) -> dict[str, Any]:
    """Simple Reflex: waters the first field below min_safe immediately, ignoring tariffs/rain."""
    if not fields:
        return {"name": "Simple Reflex", "water_m3": 0.0, "sources": [], "cost_pkr": 0.0, "stress_penalty": 0.0, "nodes_expanded": 0, "is_selected": False}

    base_dt = (start_dt or datetime.now(PKT)).astimezone(PKT)
    et0_series = weather.get("et0_mm", [])
    rain_series = weather.get("effective_rain_mm", weather.get("rain_mm", []))

    moistures = tuple(float(f["current_moisture"]) for f in fields)
    budget_left = float(budget_m3)
    total_cost = 0.0
    total_water = 0.0
    total_stress = 0.0
    sources: list[str] = []

    for step_idx in range(steps):
        slot_dt = base_dt + timedelta(hours=step_idx * step_hours)
        source_label, rate_pkr_m3 = get_water_rate(slot_dt)
        start_h = step_idx * step_hours
        step_et0 = sum(et0_series[start_h:start_h + step_hours]) if et0_series else 1.2
        step_rain = sum(rain_series[start_h:start_h + step_hours]) if rain_series else 0.0

        chosen_idx: int | None = None
        chosen_dose = 0.0
        for idx, field in enumerate(fields):
            if moistures[idx] < float(field["min_safe"]) and budget_left >= 120.0:
                chosen_idx = idx
                chosen_dose = 120.0
                break

        moistures, step_cost, step_stress = _simulate_step(fields, moistures, chosen_idx, chosen_dose, step_et0, step_rain, rate_pkr_m3)
        budget_left -= chosen_dose
        total_water += chosen_dose
        total_cost += step_cost
        total_stress += step_stress
        if chosen_idx is not None and chosen_dose > 0:
            sources.append(source_label)

    return {
        "name": "Simple Reflex",
        "water_m3": round(total_water, 1),
        "sources": sorted(set(sources)),
        "cost_pkr": round(total_cost, 2),
        "stress_penalty": round(total_stress, 2),
        "nodes_expanded": steps,
        "is_selected": False,
    }


def benchmark_all_plans(
    fields: list[dict[str, Any]],
    weather: dict[str, Any],
    start_dt: datetime | None = None,
    steps: int = 8,
    step_hours: int = 6,
    budget_m3: float = 1200.0,
) -> list[dict[str, Any]]:
    """Run all 4 agreed strategies (Traditional Flood excluded) on identical inputs."""
    astar_plan = plan_with_astar(fields, weather, start_dt=start_dt, steps=steps, step_hours=step_hours, budget_m3=budget_m3)
    ucs_plan = plan_with_ucs(fields, weather, start_dt=start_dt, steps=steps, step_hours=step_hours, budget_m3=budget_m3)
    greedy_plan = plan_with_greedy(fields, weather, start_dt=start_dt, steps=steps, step_hours=step_hours, budget_m3=budget_m3)
    reflex_plan = plan_with_simple_reflex(fields, weather, start_dt=start_dt, steps=steps, step_hours=step_hours, budget_m3=budget_m3)
    return [astar_plan, ucs_plan, greedy_plan, reflex_plan]
