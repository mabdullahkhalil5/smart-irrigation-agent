from __future__ import annotations

import heapq
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from config import (
    ACTION_DOSES_M3,
    HEURISTIC_EFFICIENCY,
    PIPE_EFFICIENCY,
    TIMEZONE,
)
from src.tariff_clock import get_water_rate, min_reachable_rate

PKT = ZoneInfo(TIMEZONE)


def _quantize_state_key(
    step_idx: int,
    budget_left: float,
    moistures: tuple[float, ...],
) -> tuple[int, int, tuple[float, ...]]:
    """Bucket moisture to 0.5% and budget to 10 m^3 so CLOSED stays bounded."""
    quantized_moistures = tuple(round(m * 2.0) / 2.0 for m in moistures)
    quantized_budget = int(round(budget_left / 10.0) * 10)
    return (step_idx, quantized_budget, quantized_moistures)


def _heuristic_cost(
    fields: list[dict[str, Any]],
    moistures: tuple[float, ...],
    start_dt: datetime,
    step_idx: int,
    step_hours: int,
    remaining_rain_mm: float,
    horizon_hours: int,
) -> float:
    """Admissible rain-aware lower bound: relaxed 1.0 efficiency * min tariff."""
    total_deficit_m3 = 0.0
    for field, moisture in zip(fields, moistures):
        min_safe = float(field["min_safe"])
        if moisture < min_safe:
            deficit_pct = min_safe - moisture
            total_deficit_m3 += deficit_pct * float(field["m3_per_1pct"])

    if total_deficit_m3 <= 0.0:
        return 0.0

    # Optimistic credit for remaining expected rain at 100% efficiency
    rain_credit_m3 = max(0.0, remaining_rain_mm) * HEURISTIC_EFFICIENCY * 10.0
    net_needed_m3 = max(0.0, total_deficit_m3 - rain_credit_m3)

    rem_hours = max(1, horizon_hours - step_idx * step_hours)
    step_dt = start_dt + timedelta(hours=step_idx * step_hours)
    cheapest_rate = min_reachable_rate(step_dt, horizon_hours=rem_hours)
    return round(net_needed_m3 * cheapest_rate, 2)


def _stress_penalty(field: dict[str, Any], moisture: float) -> float:
    """Penalty for wilting danger, below-safe dryness, or overwatering."""
    wilting = float(field["wilting_point"])
    min_safe = float(field["min_safe"])
    max_safe = float(field["max_safe"])

    if moisture <= wilting + 4.0:
        return 350.0 + (wilting + 4.0 - moisture) * 40.0
    if moisture < min_safe:
        return 60.0 + (min_safe - moisture) * 18.0
    if moisture > max_safe:
        return 45.0 + (moisture - max_safe) * 15.0
    return 0.0


def plan_with_astar(
    fields: list[dict[str, Any]],
    weather: dict[str, Any],
    start_dt: datetime | None = None,
    steps: int = 8,
    step_hours: int = 6,
    budget_m3: float = 1200.0,
    max_expansions: int = 25000,
) -> dict[str, Any]:
    """Run Utility-Based A* over a multi-step horizon and return a shared benchmark dict."""
    if not fields:
        return {
            "name": "Utility-Based A*",
            "water_m3": 0.0,
            "sources": [],
            "cost_pkr": 0.0,
            "stress_penalty": 0.0,
            "nodes_expanded": 0,
            "schedule": [],
            "is_selected": True,
        }

    base_dt = (start_dt or datetime.now(PKT)).astimezone(PKT)
    et0_series = weather.get("et0_mm", [])
    rain_series = weather.get("effective_rain_mm", weather.get("rain_mm", []))
    horizon_hours = steps * step_hours

    init_moistures = tuple(float(f["current_moisture"]) for f in fields)
    total_rain_horizon = sum(rain_series[:horizon_hours]) if rain_series else 0.0
    h0 = _heuristic_cost(
        fields, init_moistures, base_dt, 0, step_hours, total_rain_horizon, horizon_hours
    )

    # Priority queue entries: (f_cost, h_cost, tie_breaker, g_cost, step_idx, budget_left, moistures, water_used, stress_sum, sources, schedule)
    counter = 0
    open_heap: list[tuple[Any, ...]] = [
        (h0, h0, counter, 0.0, 0, float(budget_m3), init_moistures, 0.0, 0.0, [], [])
    ]
    best_g: dict[tuple[int, int, tuple[float, ...]], float] = {}
    nodes_expanded = 0
    best_fallback: tuple[float, float, float, list[str], list[dict[str, Any]]] | None = None

    while open_heap and nodes_expanded < max_expansions:
        f_cost, h_cost, _, g_cost, step_idx, budget_left, moistures, water_used, stress_sum, sources, schedule = heapq.heappop(
            open_heap
        )
        nodes_expanded += 1

        # Track best completed or deepest partial plan in case budget/expansion cap hits
        if best_fallback is None or (step_idx, -g_cost) > (len(best_fallback[4]), -best_fallback[0]):
            best_fallback = (g_cost, water_used, stress_sum, sources, schedule)

        if step_idx >= steps:
            all_safe = all(
                float(f["min_safe"]) <= m <= float(f["max_safe"]) + 2.0
                for f, m in zip(fields, moistures)
            )
            if all_safe or nodes_expanded > 500:
                return {
                    "name": "Utility-Based A*",
                    "water_m3": round(water_used, 1),
                    "sources": sorted(set(sources)),
                    "cost_pkr": round(g_cost, 2),
                    "stress_penalty": round(stress_sum, 2),
                    "nodes_expanded": nodes_expanded,
                    "schedule": schedule,
                    "is_selected": True,
                }
            continue

        state_key = _quantize_state_key(step_idx, budget_left, moistures)
        if state_key in best_g and best_g[state_key] <= g_cost:
            continue
        best_g[state_key] = g_cost

        slot_dt = base_dt + timedelta(hours=step_idx * step_hours)
        source_label, rate_pkr_m3 = get_water_rate(slot_dt)

        start_h = step_idx * step_hours
        end_h = start_h + step_hours
        step_et0 = sum(et0_series[start_h:end_h]) if et0_series else 1.2
        step_rain = sum(rain_series[start_h:end_h]) if rain_series else 0.0
        rem_rain = sum(rain_series[end_h:horizon_hours]) if rain_series else 0.0

        # Candidate actions: WAIT (no field watered) or apply a dose to one urgent/eligible field
        candidates: list[tuple[int | None, float]] = [(None, 0.0)]
        for idx, field in enumerate(fields):
            if moistures[idx] <= float(field["max_safe"]):
                for dose in ACTION_DOSES_M3:
                    if dose > 0 and dose <= budget_left:
                        candidates.append((idx, float(dose)))

        for field_idx, dose in candidates:
            next_moistures_list: list[float] = []
            step_stress = 0.0
            for idx, field in enumerate(fields):
                m = moistures[idx]
                loss_pct = (step_et0 * float(field["kc_value"]) - step_rain) * 0.35
                gain_pct = 0.0
                if idx == field_idx and dose > 0:
                    gain_pct = (dose * PIPE_EFFICIENCY) / float(field["m3_per_1pct"])
                next_m = max(0.0, min(float(field["max_safe"]) + 5.0, m + gain_pct - loss_pct))
                next_moistures_list.append(round(next_m, 2))
                step_stress += _stress_penalty(field, next_m)

            # Emergency moisture-floor check: penalize ignoring a wilting-risk field when dose==0
            emergency_override_cost = 0.0
            if dose == 0.0:
                for field, m in zip(fields, moistures):
                    if m <= float(field["wilting_point"]) + 2.0:
                        emergency_override_cost += 120.0

            water_cost = dose * rate_pkr_m3
            step_cost = water_cost + step_stress * 0.15 + emergency_override_cost
            next_g = round(g_cost + step_cost, 2)
            next_moistures = tuple(next_moistures_list)

            h_next = _heuristic_cost(
                fields, next_moistures, base_dt, step_idx + 1, step_hours, rem_rain, horizon_hours
            )
            f_next = round(next_g + h_next, 2)

            next_sources = list(sources)
            next_schedule = list(schedule)
            if field_idx is not None and dose > 0:
                target = fields[field_idx]
                next_sources.append(source_label)
                next_schedule.append({
                    "step": step_idx + 1,
                    "time_pkt": slot_dt.strftime("%Y-%m-%d %H:%M"),
                    "field_id": target["id"],
                    "field_name": target["name"],
                    "water_m3": dose,
                    "source": source_label,
                    "rate_pkr_m3": rate_pkr_m3,
                    "cost_pkr": round(water_cost, 2),
                })

            counter += 1
            heapq.heappush(
                open_heap,
                (
                    f_next,
                    h_next,
                    counter,
                    next_g,
                    step_idx + 1,
                    budget_left - dose,
                    next_moistures,
                    water_used + dose,
                    stress_sum + step_stress,
                    next_sources,
                    next_schedule,
                ),
            )

    g_cost, water_used, stress_sum, sources, schedule = best_fallback or (0.0, 0.0, 0.0, [], [])
    return {
        "name": "Utility-Based A*",
        "water_m3": round(water_used, 1),
        "sources": sorted(set(sources)),
        "cost_pkr": round(g_cost, 2),
        "stress_penalty": round(stress_sum, 2),
        "nodes_expanded": nodes_expanded,
        "schedule": schedule,
        "is_selected": True,
    }
