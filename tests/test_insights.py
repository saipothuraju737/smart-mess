"""Pure tests of the rule-based insights (no database)."""
from datetime import date, timedelta

from smartmess.insights import analyse

END = date(2026, 12, 12)


def w(days_ago, meal="lunch", cooked=100, waste=10, shortage=0, rec=None, kg=None):
    return {"date": END - timedelta(days=days_ago), "meal": meal, "cooked": cooked, "waste_plates": waste,
            "waste_kg": kg, "shortage": shortage, "recommended": rec}


def a(days_ago, total, meal="lunch", menu=None, special=False):
    return {"date": END - timedelta(days=days_ago), "meal": meal, "total": total, "menu": menu, "special": special}


def kinds(result):
    return [f["kind"] for f in result["findings"]]


def test_nothing_is_reported_without_data():
    r = analyse([], [], END)
    assert r["findings"] == [] and r["summary"]["waste_share"] is None and r["trend"]["enough_data"] is False


def test_waste_reduction_is_measured_between_two_periods():
    waste = [w(d, waste=20) for d in (15, 18, 21, 24)] + [w(d, waste=8) for d in (1, 3, 5, 7)]
    r = analyse([], waste, END)
    assert r["trend"]["change_in_waste_plates"] == -12.0 and r["trend"]["change_in_waste_share_points"] == -12.0
    trend = next(f for f in r["findings"] if f["kind"] == "trend")
    assert trend["good"] is True and "fell by 12 plates" in trend["text"]


def test_too_few_records_means_no_trend():
    r = analyse([], [w(1), w(2), w(20)], END)
    assert r["trend"]["enough_data"] is False and "trend" not in kinds(r)


def test_high_waste_meal_needs_five_records():
    assert "high_waste" not in kinds(analyse([], [w(d, waste=30) for d in range(1, 5)], END))
    r = analyse([], [w(d, waste=30) for d in range(1, 6)] + [w(d, "dinner", waste=1) for d in range(1, 8)], END)
    texts = [f["text"] for f in r["findings"] if f["kind"] == "high_waste"]
    assert len(texts) == 1 and texts[0].startswith("Lunch") and "30%" in texts[0]


def test_recommendation_comparison():
    waste = [w(d, cooked=130, waste=30, rec=100) for d in range(1, 7)] + [w(d, cooked=100, waste=5, rec=100) for d in range(8, 14)]
    r = analyse([], waste, END)
    assert "above_recommendation" in kinds(r) and "recommendation_helps" in kinds(r)
    helps = next(f for f in r["findings"] if f["kind"] == "recommendation_helps")
    assert "5%" in helps["text"] and "23%" in helps["text"]


def test_shortage_trend_warns_when_meals_run_short_more_often():
    waste = [w(d, waste=5, shortage=0) for d in (16, 19, 22)] + [w(d, waste=2, shortage=10) for d in (1, 3, 5)]
    assert "shortage_trend" in kinds(analyse([], waste, END))


def test_low_weekday_special_days_and_menu_effects_from_attendance():
    att = []
    for week in range(5):
        for day in range(7):
            n = week * 7 + day
            d = END - timedelta(days=n)
            total = 100
            menu = "dal rice"
            special = False
            if d.weekday() == 5:
                total = 70                      # Saturdays are quiet
            if d.weekday() == 2:
                total, menu, special = 140, "Chicken Biryani", True    # Wednesdays: biryani special
            att.append(a(n, total, menu=menu, special=special))
    r = analyse(att, [], END)
    text = " ".join(f["text"] for f in r["findings"])
    assert "Saturdays have about" in text and "Special meals draw" in text and "chicken biryani" in text
    assert "popular_menu" in kinds(r)


def test_small_samples_are_ignored():
    att = [a(1, 40, menu="rare dish"), a(2, 100), a(3, 100), a(4, 100)]
    assert analyse(att, [], END)["findings"] == []


def test_only_recorded_weights_are_added_up():
    r = analyse([], [w(1, kg=5.0), w(2, kg=None), w(3, kg=2.5)], END)
    assert r["summary"]["waste_kg_recorded"] == 7.5 and r["summary"]["meals_with_kg"] == 2
