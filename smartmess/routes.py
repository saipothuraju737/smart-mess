import math
import os
from threading import Lock

import pandas as pd
from flask import Blueprint, current_app, jsonify, render_template, request
from flask_login import current_user

from .security import body
from .menu import DAYS, MENU
from .ml.train import CAPACITY, KG_PER_MEAL, train
from .validation import MEALS, InvalidInput, date_and_meal, integer

api = Blueprint("api", __name__)
write_lock = Lock()


def error(message, status):
    return jsonify({"ok": False, "error": message}), status


@api.errorhandler(InvalidInput)
def invalid(exc):
    return error(str(exc), 400)


@api.get("/")
def home():
    return render_template("landing.html")


@api.get("/healthz")
def healthz():
    """Used by the hosting platform. Says only ok or not ok; never any detail."""
    if "SQLALCHEMY_DATABASE_URI" in current_app.config:
        try:
            from sqlalchemy import text
            from .db import db
            db.session.execute(text("SELECT 1"))
        except Exception:  # any database problem means "not ready"
            current_app.logger.exception("health check: database unavailable")
            return jsonify(status="unavailable"), 503
    return jsonify(status="ok")


@api.get("/demo")
def demo():
    return current_app.send_static_file("planner.html")


@api.get("/api/menu")
def menu():
    keys = ["menu", "special", "nonveg", "dessert"]
    return jsonify({day: {meal: dict(zip(keys, v)) for meal, v in meals.items()}
                    for day, meals in MENU.items()})


@api.get("/api/metrics")
def metrics():
    state = current_app.extensions["models"]
    return jsonify({k: state[k] for k in ["metrics", "best", "backtest", "rows"]})


@api.get("/api/stats")
def stats():
    df = pd.read_csv(current_app.config["CSV_PATH"])
    mean = df.groupby(["day", "meal"]).served.mean().round()
    return jsonify({d: {m: int(mean.get((d, m), 0)) for m in MEALS} for d in DAYS})


@api.post("/api/predict")
def predict():
    data = body()
    _, day, meal = date_and_meal(data)
    row = {"day": day, "meal": meal, "special": integer(data, "special", 0, 3)}
    for key in ["nonveg", "dessert", "exam", "festival"]:
        row[key] = integer(data, key, 0, 1)
    current = integer(data, "current", 0, 2000, default=370)

    state = current_app.extensions["models"]
    frame = pd.DataFrame([row])
    every = {name: max(0, round(float(model.predict(frame)[0])))
             for name, model in state["models"].items()}
    name = data.get("model") or state["best"]
    if name not in list(every):
        raise InvalidInput("Unknown model")
    suggested = min(CAPACITY, math.ceil(every[name] + 1.28 * state["rmse"]))
    extra = max(current - suggested, 0)
    return jsonify({"day": day, "model": name, "predicted": every[name],
                    "suggested": suggested, "current": current, "extra_now": extra,
                    "kg_avoidable": round(extra * KG_PER_MEAL, 1), "all": every})


@api.post("/api/log")
def log():
    # The shared demo data is only editable by the platform admin (or in local demo mode).
    open_demo = current_app.config.get("OPEN_DEMO_LOG") or os.getenv("OPEN_DEMO_LOG") == "1"
    if not open_demo and not (hasattr(current_app, "login_manager") and current_user.is_authenticated
                         and current_user.role == "admin"):
        return error("Demo data can only be edited by the platform administrator", 401)
    data = body()
    date, day, meal = date_and_meal(data)
    prepared = integer(data, "prepared", 0, 2000)
    served = integer(data, "served", 0, CAPACITY)
    exam = integer(data, "exam", 0, 1)
    festival = integer(data, "festival", 0, 1)
    left = max(prepared - served, 0)
    try:
        kg = float(data.get("leftover_kg") or round(left * KG_PER_MEAL, 1))
    except (TypeError, ValueError):
        raise InvalidInput("leftover_kg must be a number") from None
    if not 0 <= kg <= 2000:
        raise InvalidInput("leftover_kg must be between 0 and 2000")

    path = current_app.config["CSV_PATH"]
    with write_lock:
        df = pd.read_csv(path)
        if ((df.date == date) & (df.meal == meal)).any():
            return error("This date and meal is already logged", 409)
        name, special, nonveg, dessert = MENU[day][meal]
        pd.DataFrame([[date, day, meal, name, special, nonveg, dessert, exam, festival,
                       prepared, served, left, kg]]).to_csv(path, mode="a", header=False, index=False)
        state = current_app.extensions["models"] = train(path)
    return jsonify({"ok": True, "rows": state["rows"], "best": state["best"]})
