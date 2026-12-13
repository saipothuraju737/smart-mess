"""Unit tests of the model code on SYNTHETIC frames made inside the tests (never real college data)."""
import numpy as np
import pandas as pd

from smartmess.ml import demand as ml


def synthetic(days=120, exam_drop=0.0, seed=1, start="2026-01-05"):
    rng = np.random.default_rng(seed)
    rows = []
    for i in range(days):
        day = pd.Timestamp(start) + pd.Timedelta(days=i)
        exam = int(i % 17 == 5)
        for meal, base in (("breakfast", 120), ("lunch", 200), ("dinner", 180)):
            total = base * (0.85 if day.weekday() >= 5 else 1.0) * (1 - exam_drop * exam)
            veg = total * 0.55 + rng.normal(0, 4)
            rows.append({"date": day, "meal": meal, "veg": round(veg), "nonveg": round(total - veg + rng.normal(0, 4)),
                         **{c: 0 for c in ml.MENU_COLS + ml.EVENT_COLS}, "veg_offered": 1, "nonveg_offered": 1, "exam": exam})
    return pd.DataFrame(rows)


def one_row(day, meal="lunch", **flags):
    base = {c: 0 for c in ml.MENU_COLS + ml.EVENT_COLS} | {"veg_offered": 1, "nonveg_offered": 1}
    return pd.DataFrame([{"date": pd.Timestamp(day), "meal": meal, "veg": np.nan, "nonveg": np.nan, **base, **flags}])


def test_all_models_compared_with_standard_metrics():
    fit = ml.evaluate(synthetic(), "veg")
    assert set(fit["table"]) == {"Weekday average", "Linear Regression", "Decision Tree", "Random Forest", "Gradient Boosting", "KNN"}
    for row in fit["table"].values():
        assert {"mae", "mse", "rmse", "r2"} == set(row["test"])
        assert row["test"]["rmse"] >= row["test"]["mae"] >= 0


def test_test_set_is_the_most_recent_meals():
    hist = synthetic(60)
    fit = ml.evaluate(hist, "veg")
    assert fit["n_test"] == len(hist) // 5 and fit["n_train"] + fit["n_test"] == len(hist)


def test_no_future_leakage_in_features():
    hist = synthetic(40)
    _, base = ml.matrix(hist, "veg")
    cut = hist["date"].iloc[len(hist) // 2]
    changed = hist.copy()
    changed.loc[changed["date"] == cut, "veg"] += 500          # change the answers of one day
    _, other = ml.matrix(changed, "veg")
    upto = hist.sort_values(["date"], kind="stable").reset_index(drop=True)["date"] <= cut
    # a row's features may not depend on its own answer, nor on any later answer
    pd.testing.assert_frame_equal(base[upto.values], other[upto.values])


def test_learns_exam_effect_when_history_shows_it():
    hist = synthetic(150, exam_drop=0.3)
    fit = ml.evaluate(hist, "veg")
    day = "2026-07-08"  # a Wednesday after the history
    normal = ml.forecast(fit, hist, one_row(day), "veg")[0]
    exam = ml.forecast(fit, hist, one_row(day, exam=1), "veg")[0]
    assert fit["chosen"] != ml.BASELINE
    assert exam < normal - 20


def test_ignores_exam_when_history_has_no_effect():
    hist = synthetic(150, exam_drop=0.0)
    fit = ml.evaluate(hist, "veg")
    gap = abs(ml.forecast(fit, hist, one_row("2026-07-08", exam=1), "veg")[0] - ml.forecast(fit, hist, one_row("2026-07-08"), "veg")[0])
    assert gap < 15


def test_baseline_wins_on_pure_noise():
    rng = np.random.default_rng(3)
    hist = synthetic(60)
    hist["veg"] = rng.normal(100, 3, len(hist)).round()
    fit = ml.evaluate(hist, "veg")
    assert fit["table"][fit["chosen"]]["cv_mae"] <= fit["table"][ml.BASELINE]["cv_mae"]


def test_range_contains_value_and_is_not_negative():
    hist = synthetic(100)
    fit = ml.evaluate(hist, "nonveg")
    value, low, high = ml.forecast(fit, hist, one_row("2026-05-01", "dinner"), "nonveg")
    assert 0 <= low <= value <= high


def test_simple_estimate_for_thin_data():
    hist = synthetic(10)
    mean, low, high, basis = ml.simple_estimate(hist, "lunch", "veg", pd.Timestamp("2026-01-20"))
    assert low <= mean <= high and 80 < mean < 140 and basis in ("same weekday", "recent meals")


def test_previous_waste_feature_only_uses_earlier_meals():
    hist = synthetic(40)
    hist["waste_share"] = np.linspace(0.05, 0.25, len(hist))
    _, base = ml.matrix(hist, "veg")
    cut = hist["date"].iloc[len(hist) // 2]
    changed = hist.copy()
    changed.loc[changed["date"] == cut, "waste_share"] = 0.9        # a very different waste figure on one day
    _, other = ml.matrix(changed, "veg")
    upto = (hist.sort_values("date", kind="stable").reset_index(drop=True)["date"] <= cut).values
    pd.testing.assert_series_equal(base.loc[upto, "prev_waste"], other.loc[upto, "prev_waste"])  # that day cannot see itself
    assert base["prev_waste"].notna().sum() > 0
