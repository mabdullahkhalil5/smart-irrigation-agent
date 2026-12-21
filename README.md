# Multan Smart Irrigation Daily Report — 2026-12-21
**Generated:** 2026-12-21 07:29 PKT | **Weather Mode:** `live` | **24h ET0:** 2.46 mm | **24h Eff. Rain:** 0.0 mm

## Field Moisture & Urgency
| Field | Crop | Moisture | Source | Min Safe | Status |
|---|---|---:|---|---:|---|
| Field A - Cotton | Cotton | 24.5% | `manual_override` | 26.0% | **NEEDS WATER NOW** |
| Field B - Wheat | Wheat | 35.0% | `manual_init` | 22.0% | **SAFE** |
| Field C - Sugarcane | Sugarcane | 28.2% | `manual_init` | 30.0% | **NEEDS WATER NOW** |

![Field Moisture & Urgency](images/moisture_urgency_2026-12-21.png)

## Daily Plan Comparison (Our A* Plan Highlighted)
| Rank | Strategy | Water (m³) | Sources | Est. Cost (PKR) | Stress Penalty | Diff vs. Our Plan |
|---:|---|---:|---|---:|---:|---|
| 1 | Uniform-Cost Search | 0.0 | None | **386.93** | 2579.6 | +-1275.67 |
| 2 | Greedy Best-First | 180.0 | Tube-Well (Off-Peak) | **923.05** | 993.8 | +-739.55 |
| 3 | Simple Reflex | 240.0 | Tube-Well (Off-Peak) | **1,172.18** | 934.5 | +-490.42 |
| 4 | **★ Utility-Based A* (OUR PLAN)** | 300.0 | Tube-Well (Off-Peak) | **1,662.60** | 2483.9 | **SELECTED** |

![Plan Cost Comparison](images/plan_comparison_2026-12-21.png)

## Irrigation Cost & Source History (Today's Logged Waterings)
| Time | Field | Water (m³) | Source | Rate (PKR/m³) | Cost (PKR) | Moisture |
|---|---|---:|---|---:|---:|---|
| - | No waterings logged today | 0.0 | - | 0.00 | 0.00 | - |

**Cumulative History Totals:** 240.0 m³ | **PKR 1,032.00**

![Source Cost History](images/source_cost_history.png)
