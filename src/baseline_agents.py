from __future__ import annotations

import heapq
from datetime import datetime, timedelta
from typing import Any

from config import PIPE_EFFICIENCY
from src.astar_planner import _stress_penalty, plan_with_astar
from src.tariff_clock import get_water_rate, min_reachable_rate

DISCRETE_DOSES = (0.0, 60.0, 120.0, 180.0)


def _heuristic_cost(
    moistures: tuple[float, ...],
    fields: list[dict[str, Any]],
    remaining_rain_mm: float,
    min_rate: float,
) -> float:
    """Admissible optimistic estimate (uses 1.0 delivery efficiency and lowest reachable tariff)."""
    total_deficit_m3 = 0.0
    for m, f in zip(moistures, fields):
        target = float(f["min_safe"])
        rain_gain = max(0.0, remaining_rain_mm * 0.1)
        deficit_pct = max(0.0, target - (m + rain_gain))
        total_deficit_m3 += deficit_pct * float(f["m3_per_1pct"])
    return total_deficit_m3 * min_rate


def _run_graph_search(
    name: str,
    use_g: bool,
    use_h: bool,
    fields: list[dict[str, Any]],
    weather: dict[str, Any],
    start_dt: datetime,
    steps: int = 8,
    step_hours: int = 6,
    budget_m3: float = 1200.0,
    max_expansions: int = 4000,
) -> dict[str, Any]:
    """Generic priority-queue search used for UCS (g only) and Greedy Best-First (h only)."""
    et0_series = weather.get("et0_mm") or [0.2] * (steps * step_hours)
    rain_series = weather.get("effective_rain_mm") or [0.0] * (steps * step_hours)

    init_moistures = tuple(round(float(f["current_moisture"]), 2) for f in fields)
    init_rain = sum(rain_series[: steps * step_hours])
    init_min_rate = min_reachable_rate(start_dt, steps * step_hours)
    init_h = _heuristic_cost(init_moistures, fields, init_rain, init_min_rate) if use_h else 0.0

    # Heap tuple: (priority, g_cost, water_used, stress_total, step, moistures, budget, schedule, sources)
    heap: list[tuple[Any, ...]] = [
        (init_h, 0.0, 0.0, 0.0, 0, init_moistures, budget_m3, [], set())
    ]
    visited: dict[tuple[Any, ...], float] = {}
    expansions = 0
    best_solution: dict[str, Any] | None = None

    while heap and expansions < max_expansions:
        _, g_cost, water_used, stress_total, step, moistures, rem_budget, schedule, sources = heapq.heappop(heap)
        expansions += 1

        if step == steps:
            best_solution = {
                "name": name,
                "is_selected": False,
                "water_m3": round(water_used, 1),
                "cost_pkr": round(g_cost, 2),
                "stress_penalty": round(stress_total, 1),
                "sources": sorted(sources) if sources else ["None"],
                "schedule": schedule,
            }
            break

        state_key = (
            step,
            tuple(round(m * 2) / 2 for m in moistures),
            round(rem_budget / 10) * 10,
        )
        if state_key in visited and visited[state_key] <= g_cost:
            continue
        visited[state_key] = g_cost

        step_dt = start_dt + timedelta(hours=step * step_hours)
        source, rate = get_water_rate(step_dt)
        start_idx = step * step_hours
        end_idx = start_idx + step_hours
        step_et0 = sum(et0_series[start_idx:end_idx])
        step_rain = sum(rain_series[start_idx:end_idx])
        rem_rain = sum(rain_series[end_idx : steps * step_hours])
        rem_min_rate = min_reachable_rate(step_dt + timedelta(hours=step_hours), max(step_hours, (steps - step - 1) * step_hours))

        # Candidate actions: WAIT or apply a discrete dose to the most deficient field
        candidate_actions: list[tuple[int | None, float]] = [(None, 0.0)]
        deficient_indices = [
            idx for idx, f in enumerate(fields) if moistures[idx] < float(f["max_safe"])
        ]
        if deficient_indices:
            target_idx = min(deficient_indices, key=lambda i: moistures[i] - float(fields[i]["min_safe"]))
            for dose in DISCRETE_DOSES[1:]:
                if dose <= rem_budget:
                    candidate_actions.append((target_idx, dose))

        for field_idx, dose in candidate_actions:
            next_m = list(moistures)
            step_cost = 0.0
            next_sources = set(sources)
            next_sched = list(schedule)

            if field_idx is not None and dose > 0.0:
                step_cost = dose * rate
                next_sources.add(source)
                gain_pct = (dose * PIPE_EFFICIENCY) / float(fields[field_idx]["m3_per_1pct"])
                next_m[field_idx] = min(100.0, next_m[field_idx] + gain_pct)
                next_sched.append(
                    {
                        "time": step_dt.strftime("%Y-%m-%d %H:%M"),
                        "field": fields[field_idx]["name"],
                        "water_m3": dose,
                        "source": source,
                        "cost_pkr": round(step_cost, 2),
                    }
                )

            step_stress = 0.0
            for idx, f in enumerate(fields):
                loss = (step_et0 * float(f.get("kc", 1.0)) - step_rain) * 0.1
                next_m[idx] = max(0.0, min(100.0, next_m[idx] - loss))
                step_stress += _stress_penalty(next_m[idx], f)

            new_g = g_cost + step_cost + step_stress
            next_m_tuple = tuple(round(m, 2) for m in next_m)
            h_val = _heuristic_cost(next_m_tuple, fields, rem_rain, rem_min_rate) if use_h else 0.0
            priority = (new_g if use_g else 0.0) + (h_val if use_h else 0.0)

            heapq.heappush(
                heap,
                (
                    priority,
                    new_g,
                    water_used + dose,
                    stress_total + step_stress,
                    step + 1,
                    next_m_tuple,
                    rem_budget - dose,
                    next_sched,
                    next_sources,
                ),
            )

    if best_solution is None:
        return plan_with_simple_reflex(fields, weather, start_dt, steps, step_hours, budget_m3) | {
            "name": name
        }
    return best_solution


def plan_with_ucs(
    fields: list[dict[str, Any]],
    weather: dict[str, Any],
    start_dt: datetime,
    steps: int = 8,
    step_hours: int = 6,
    budget_m3: float = 1200.0,
) -> dict[str, Any]:
    """Uniform-Cost Search baseline (uses g(n) only, no heuristic)."""
    return _run_graph_search(
        name="Uniform-Cost Search",
        use_g=True,
        use_h=False,
        fields=fields,
        weather=weather,
        start_dt=start_dt,
        steps=steps,
        step_hours=step_hours,
        budget_m3=budget_m3,
    )


def plan_with_greedy(
    fields: list[dict[str, Any]],
    weather: dict[str, Any],
    start_dt: datetime,
    steps: int = 8,
    step_hours: int = 6,
    budget_m3: float = 1200.0,
) -> dict[str, Any]:
    """Greedy Best-First Search baseline (uses h(n) only, ignores cumulative g(n))."""
    return _run_graph_search(
        name="Greedy Best-First",
        use_g=False,
        use_h=True,
        fields=fields,
        weather=weather,
        start_dt=start_dt,
        steps=steps,
        step_hours=step_hours,
        budget_m3=budget_m3,
    )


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
    """Run all 4 strategies on identical inputs for benchmarking."""
    astar_plan = plan_with_astar(
        fields=fields,
        weather=weather,
        start_dt=start_dt,
        steps=steps,
        step_hours=step_hours,
        budget_m3=budget_m3,
    )
    astar_plan["is_selected"] = True

    ucs_plan = plan_with_ucs(fields, weather, start_dt, steps, step_hours, budget_m3)
    greedy_plan = plan_with_greedy(fields, weather, start_dt, steps, step_hours, budget_m3)
    reflex_plan = plan_with_simple_reflex(fields, weather, start_dt, steps, step_hours, budget_m3)

    return [astar_plan, ucs_plan, greedy_plan, reflex_plan]