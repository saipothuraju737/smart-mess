"""Per-college veg / non-veg demand models. Pure pandas + scikit-learn (no Flask, no database).

Honesty rules: only earlier dates are used to predict later ones, models are compared by walk-forward
validation, and an ML model is used only if it beats the plain "weekday average" baseline.
"""
import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, RegressorMixin
from sklearn.ensemble import GradientBoostingRegressor, RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import TimeSeriesSplit
from sklearn.neighbors import KNeighborsRegressor
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.tree import DecisionTreeRegressor

MEALS = ("breakfast", "lunch", "dinner")
MENU_COLS = ["menu_known", "special_level", "veg_offered", "nonveg_offered", "dessert", "demand_high", "demand_low"]
EVENT_COLS = ["exam", "festival", "holiday", "college_event", "special_food"]
WD = [f"wd{i}" for i in range(7)]
MEAL_COLS = [f"m_{m}" for m in MEALS]
MIN_OBS = 7      # fewer recorded meals than this: no number is given
MODEL_OBS = 28   # at least this many recorded meals: machine-learning models are compared
BASELINE = "Weekday average"


class WeekdayMealMean(BaseEstimator, RegressorMixin):
    """Average of earlier meals on the same weekday (falls back to the meal's average)."""

    @staticmethod
    def _keys(X):
        return list(zip(X[WD].values.argmax(1), X[MEAL_COLS].values.argmax(1)))

    def fit(self, X, y):
        keys, y = self._keys(X), np.asarray(y, dtype=float)
        by_key, by_meal = {}, {}
        for (weekday, meal), value in zip(keys, y):
            by_key.setdefault((weekday, meal), []).append(value)
            by_meal.setdefault(meal, []).append(value)
        self.by_key_ = {k: float(np.mean(v)) for k, v in by_key.items()}
        self.by_meal_ = {k: float(np.mean(v)) for k, v in by_meal.items()}
        self.overall_ = float(y.mean())
        return self

    def predict(self, X):
        return np.array([self.by_key_.get(k, self.by_meal_.get(k[1], self.overall_)) for k in self._keys(X)])


def _pipe(model, scale=False):
    steps = [SimpleImputer(strategy="mean", keep_empty_features=True)] + ([StandardScaler()] if scale else [])
    return make_pipeline(*steps, model)


CANDIDATES = {
    BASELINE: WeekdayMealMean,
    "Linear Regression": lambda: _pipe(LinearRegression(), True),
    "Decision Tree": lambda: _pipe(DecisionTreeRegressor(max_depth=5, min_samples_leaf=3, random_state=0)),
    "Random Forest": lambda: _pipe(RandomForestRegressor(n_estimators=60, min_samples_leaf=2, random_state=0, n_jobs=1)),
    "Gradient Boosting": lambda: _pipe(GradientBoostingRegressor(n_estimators=80, max_depth=2, random_state=0)),
    "KNN": lambda: _pipe(KNeighborsRegressor(n_neighbors=5), True),
}


def matrix(df, target):
    """Feature matrix. Lag features only look at EARLIER rows, so no future data leaks in."""
    d = df.copy()
    d["order"] = d["meal"].map({m: i for i, m in enumerate(MEALS)})
    d = d.sort_values(["date", "order"], kind="stable").reset_index(drop=True)
    d["roll7"] = d.groupby("meal")[target].transform(lambda s: s.shift(1).rolling(7, min_periods=1).mean())
    seen = {(m, t): v for m, t, v in zip(d["meal"], d["date"], d[target])}
    if "waste_share" not in d:
        d["waste_share"] = np.nan
    d["prev_waste"] = d.groupby("meal")["waste_share"].transform(lambda s: s.ffill().shift(1))   # last known waste, earlier meals only
    d["lag7"] = [seen.get((m, t - pd.Timedelta(days=7)), np.nan) for m, t in zip(d["meal"], d["date"])]
    X = pd.DataFrame(index=d.index)
    for i in range(7):
        X[f"wd{i}"] = (d["date"].dt.weekday == i).astype(float)
    for m in MEALS:
        X[f"m_{m}"] = (d["meal"] == m).astype(float)
    for col in MENU_COLS + EVENT_COLS:
        X[col] = d[col].astype(float)
    X["lag7"], X["roll7"], X["prev_waste"] = d["lag7"], d["roll7"], d["prev_waste"]
    return d, X


def metrics(actual, predicted):
    mse = float(mean_squared_error(actual, predicted))
    ok = len(actual) > 1 and np.var(actual) > 0
    return {"mae": round(float(mean_absolute_error(actual, predicted)), 2), "mse": round(mse, 2),
            "rmse": round(mse ** 0.5, 2), "r2": round(float(r2_score(actual, predicted)), 3) if ok else None}


def evaluate(hist, target):
    """Compare all models with walk-forward validation; report on the most recent 20% of meals."""
    d, X = matrix(hist, target)
    y = d[target].astype(float).values
    n = len(y)
    test_n = max(5, n // 5)
    cut = n - test_n
    Xtr, Xte, ytr, yte = X.iloc[:cut], X.iloc[cut:], y[:cut], y[cut:]
    folds = list(TimeSeriesSplit(n_splits=3).split(Xtr))
    table, residuals = {}, {}
    for name, make in CANDIDATES.items():
        res = []
        for a, b in folds:
            res += list(ytr[b] - make().fit(Xtr.iloc[a], ytr[a]).predict(Xtr.iloc[b]))
        table[name] = {"cv_mae": round(float(np.mean(np.abs(res))), 2),
                       "test": metrics(yte, make().fit(Xtr, ytr).predict(Xte))}
        residuals[name] = res
    chosen = BASELINE
    for name in table:  # the baseline is first, so an ML model must be strictly better to win
        if table[name]["cv_mae"] < table[chosen]["cv_mae"]:
            chosen = name
    return {"table": table, "chosen": chosen, "residuals": residuals[chosen], "n_train": cut, "n_test": test_n,
            "model": CANDIDATES[chosen]().fit(X, y)}


def forecast(fit, hist, row, target):
    """Predicted value and an 80% range from the model's own walk-forward errors."""
    d, X = matrix(pd.concat([hist, row], ignore_index=True), target)
    value = float(fit["model"].predict(X.iloc[[-1]])[0])
    res = np.array(fit["residuals"], dtype=float)
    if len(res) >= 10:
        low, high = np.percentile(res, 10), np.percentile(res, 90)
    else:
        low, high = -1.28 * np.sqrt(np.mean(res ** 2)), 1.28 * np.sqrt(np.mean(res ** 2))
    return max(value, 0), max(value + low, 0), max(value + high, 0)


def simple_estimate(hist, meal, target, day):
    """Preliminary estimate from few observations: same-weekday average, else the recent average."""
    sub = hist[hist["meal"] == meal].sort_values("date")
    same = sub[sub["date"].dt.weekday == day.weekday()]
    pool = same if len(same) >= 2 else sub.tail(14)
    values = pool[target].astype(float).values
    mean = float(values.mean())
    spread = max(float(values.std(ddof=1)) if len(values) > 2 else 0.0, 0.25 * mean)
    return mean, max(mean - 1.28 * spread, 0), mean + 1.28 * spread, ("same weekday" if len(same) >= 2 else "recent meals")
