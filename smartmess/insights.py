"""Plain rule-based insights computed from a college's own records. No machine learning, no invented numbers.

Every finding states how many records it rests on, and is skipped when there are too few."""
from collections import defaultdict
from datetime import timedelta
from statistics import mean

MIN_GROUP = 3        # records needed before a pattern is reported
HIGH_WASTE = 0.10    # share of cooked food wasted that counts as high
GAP = 0.10           # 10% above or below usual counts as a real difference
WEEKDAYS = ["Mondays", "Tuesdays", "Wednesdays", "Thursdays", "Fridays", "Saturdays", "Sundays"]


def share(row):
    return row["waste_plates"] / row["cooked"] if row["cooked"] else 0.0


def period(rows):
    if not rows:
        return {"meals": 0}
    return {"meals": len(rows), "avg_waste_plates": round(mean(r["waste_plates"] for r in rows), 1),
            "waste_share": round(sum(r["waste_plates"] for r in rows) / max(sum(r["cooked"] for r in rows), 1), 3),
            "shortage_meals": sum(r["shortage"] > 0 for r in rows), "shortage_plates": sum(r["shortage"] for r in rows)}


def trend(waste, end, days=14):
    cut = end - timedelta(days=days)
    recent = [r for r in waste if r["date"] > cut]
    before = [r for r in waste if cut - timedelta(days=days) < r["date"] <= cut]
    out = {"days": days, "recent": period(recent), "previous": period(before), "enough_data": len(recent) >= MIN_GROUP and len(before) >= MIN_GROUP}
    if out["enough_data"]:
        out["change_in_waste_plates"] = round(out["recent"]["avg_waste_plates"] - out["previous"]["avg_waste_plates"], 1)
        out["change_in_waste_share_points"] = round(100 * (out["recent"]["waste_share"] - out["previous"]["waste_share"]), 1)
    return out


def ratios(att, keyfunc):
    """Attendance of each meal relative to the usual attendance of that meal type, grouped by keyfunc."""
    usual = defaultdict(list)
    for r in att:
        usual[r["meal"]].append(r["total"])
    usual = {m: mean(v) for m, v in usual.items()}
    groups = defaultdict(list)
    for r in att:
        key = keyfunc(r)
        if key is not None and usual[r["meal"]]:
            groups[key].append(r["total"] / usual[r["meal"]])
    return groups


def analyse(att, waste, end):
    """att: [{date, meal, total, menu, special}], waste: [{date, meal, cooked, waste_plates, shortage, recommended}]"""
    found = []
    total_cooked = sum(r["cooked"] for r in waste)
    summary = {"meals": len(waste), "cooked": total_cooked, "served": sum(r["cooked"] - r["waste_plates"] for r in waste),
               "waste_plates": sum(r["waste_plates"] for r in waste), "shortage_plates": sum(r["shortage"] for r in waste),
               "waste_kg_recorded": round(sum(r["waste_kg"] for r in waste if r["waste_kg"] is not None), 1),
               "meals_with_kg": sum(r["waste_kg"] is not None for r in waste),
               "waste_share": round(sum(r["waste_plates"] for r in waste) / total_cooked, 3) if total_cooked else None}
    t = trend(waste, end)

    if t["enough_data"]:
        d = t["change_in_waste_plates"]
        word = "fell" if d < 0 else "rose" if d > 0 else "stayed the same"
        found.append({"kind": "trend", "good": d <= 0, "basis": f"{t['recent']['meals']} recent and {t['previous']['meals']} earlier meals",
                      "text": f"Average waste per meal {word}"
                              + (f" by {abs(d)} plates" if d else "") + f": {t['previous']['avg_waste_plates']} plates in the earlier {t['days']} days, "
                              f"{t['recent']['avg_waste_plates']} in the latest {t['days']} days."})
        s_recent, s_prev = t["recent"]["shortage_meals"], t["previous"]["shortage_meals"]
        if s_recent > s_prev:
            found.append({"kind": "shortage_trend", "good": False, "basis": "same periods",
                          "text": f"Meals that ran short rose from {s_prev} to {s_recent}. If waste is falling too, the cooking quantity may now be slightly too low."})

    by_meal = defaultdict(list)
    for r in waste:
        by_meal[r["meal"]].append(r)
    for meal, rows in by_meal.items():
        cooked = sum(r["cooked"] for r in rows)
        if len(rows) >= 5 and cooked and sum(r["waste_plates"] for r in rows) / cooked >= HIGH_WASTE:
            pct = round(100 * sum(r["waste_plates"] for r in rows) / cooked)
            found.append({"kind": "high_waste", "good": False, "basis": f"{len(rows)} {meal} records",
                          "text": f"{meal.title()} wastes about {pct}% of the food cooked. Cook closer to the recommendation for this meal."})

    with_rec = [r for r in waste if r.get("recommended")]
    if len(with_rec) >= 5:
        over = mean((r["cooked"] - r["recommended"]) / r["recommended"] for r in with_rec)
        if over >= 0.05:
            found.append({"kind": "above_recommendation", "good": False, "basis": f"{len(with_rec)} meals with a saved recommendation",
                          "text": f"You cooked about {round(100 * over)}% more than recommended on average."})
        within = [share(r) for r in with_rec if r["cooked"] <= r["recommended"]]
        above = [share(r) for r in with_rec if r["cooked"] > r["recommended"]]
        if len(within) >= MIN_GROUP and len(above) >= MIN_GROUP and mean(above) - mean(within) >= 0.03:
            found.append({"kind": "recommendation_helps", "good": True, "basis": f"{len(within)} meals within and {len(above)} above the recommendation",
                          "text": f"Meals cooked within the recommendation wasted {round(100 * mean(within))}% of the food, against {round(100 * mean(above))}% when cooked above it."})

    for day, vals in sorted(ratios(att, lambda r: r["date"].weekday()).items()):
        if len(vals) >= MIN_GROUP and mean(vals) <= 1 - GAP:
            found.append({"kind": "low_weekday", "good": None, "basis": f"{len(vals)} {WEEKDAYS[day].lower()[:-1]} meals",
                          "text": f"{WEEKDAYS[day]} have about {round(100 * (1 - mean(vals)))}% fewer students than usual."})

    special = ratios(att, lambda r: bool(r["special"]))
    if len(special.get(True, [])) >= MIN_GROUP and len(special.get(False, [])) >= MIN_GROUP and mean(special[True]) >= 1 + GAP:
        found.append({"kind": "special_demand", "good": None, "basis": f"{len(special[True])} special meals",
                      "text": f"Special meals draw about {round(100 * (mean(special[True]) - 1))}% more students than usual."})

    menus = ratios(att, lambda r: (r["meal"], r["menu"].strip().lower()) if r.get("menu") else None)
    ranked = sorted(((mean(v), k, len(v)) for k, v in menus.items() if len(v) >= MIN_GROUP), reverse=True)
    for ratio, (meal, name), n in ranked[:3]:
        if ratio >= 1 + GAP:
            found.append({"kind": "popular_menu", "good": None, "basis": f"{n} times served",
                          "text": f'"{name}" at {meal} brings about {round(100 * (ratio - 1))}% more students than a usual {meal}.'})
    for ratio, (meal, name), n in ranked[::-1][:3]:
        if ratio <= 1 - GAP:
            found.append({"kind": "unpopular_menu", "good": None, "basis": f"{n} times served",
                          "text": f'"{name}" at {meal} brings about {round(100 * (1 - ratio))}% fewer students than a usual {meal}.'})
    return {"summary": summary, "trend": t, "findings": found,
            "note": "Findings come only from your own records and are skipped when fewer than 3 records support them."}
