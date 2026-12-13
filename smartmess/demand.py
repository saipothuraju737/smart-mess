import pandas as pd
from flask import Blueprint, g, jsonify, request
from sqlalchemy import func

from .security import body
from .attendance import now_local
from .auth import limiter, role_required, tenant_query
from .db import db
from .menus import MEALS, parse_date
from .ml import demand as ml
from .models import Attendance, Event, Institution, MealRecord, Menu, Student
from .students import page

bp = Blueprint("demand", __name__)
_cache = {}
EXAM = ("exam_internal", "exam_semester")


@bp.get("/predictions")
def predictions_page():
    return page("predictions.html", "owner", "/login")


def context(day, meal, menus, events):
    m = menus.get((day, meal))
    row = {"menu_known": int(bool(m)), "special_level": m.special_level if m else 0, "veg_offered": int(m.veg) if m else 1,
           "nonveg_offered": int(m.nonveg) if m else 1, "dessert": int(m.dessert) if m else 0,
           "demand_high": int(bool(m) and m.demand_category == "high"), "demand_low": int(bool(m) and m.demand_category == "low")}
    live = [e for e in events if e.start_date <= day <= e.end_date and e.meal_type in (None, meal)]
    row.update(exam=int(any(e.type in EXAM for e in live)), festival=int(any(e.type == "festival" for e in live)),
               holiday=int(any(e.type == "holiday" for e in live)), college_event=int(any(e.type == "college_event" for e in live)),
               special_food=int(any(e.type == "special_food" for e in live)))
    return row, [e.name for e in live], m


def load(institution_id, before):
    menus = {(m.meal_date, m.meal_type): m for m in Menu.query.filter_by(institution_id=institution_id)}
    events = Event.query.filter_by(institution_id=institution_id).all()
    counts = (db.session.query(Attendance.meal_date, Attendance.meal_type,
                               func.count().filter(Attendance.choice == "veg"), func.count().filter(Attendance.choice == "nonveg"))
              .filter(Attendance.institution_id == institution_id, Attendance.meal_date < before)
              .group_by(Attendance.meal_date, Attendance.meal_type).all())
    waste = {(r.meal_date, r.meal_type): r.waste_plates / r.cooked for r in MealRecord.query.filter_by(institution_id=institution_id) if r.cooked}
    cols = ["date", "meal", "veg", "nonveg", "waste_share", *ml.MENU_COLS, *ml.EVENT_COLS]
    rows = [{"date": d, "meal": m, "veg": v, "nonveg": n, "waste_share": waste.get((d, m), float("nan")), **context(d, m, menus, events)[0]}
            for d, m, v, n in counts]
    frame = pd.DataFrame(rows, columns=cols)
    frame["date"] = pd.to_datetime(frame["date"])
    return frame, menus, events


def fits_for(institution_id, hist):
    key = (institution_id, len(hist), int(pd.util.hash_pandas_object(hist, index=False).sum()))
    if key not in _cache:
        if len(_cache) > 50:
            _cache.clear()
        _cache[key] = {t: ml.evaluate(hist, t) for t in ("veg", "nonveg")}
    return _cache[key]


def readiness(hist):
    out = {}
    for meal in MEALS:
        sub = hist[hist["meal"] == meal]
        n = len(sub)
        out[meal] = {"observations": n, "status": "none" if n < ml.MIN_OBS else "preliminary" if n < ml.MODEL_OBS else "model",
                     "first": sub["date"].min().date().isoformat() if n else None, "last": sub["date"].max().date().isoformat() if n else None}
    return out


def capacity_info():
    active = tenant_query(Student).filter_by(active=True).count()
    configured = db.session.get(Institution, g.institution_id).capacity
    return {"active": active, "configured": configured, "effective": min(active, configured)}


def eligible_count():
    return capacity_info()["effective"]


@bp.get("/api/demand/status")
@role_required("owner")
def status():
    hist, _, _ = load(g.institution_id, now_local().date())
    return jsonify(eligible=eligible_count(), **{"active": capacity_info()["active"]}, meals=readiness(hist), needs={"min": ml.MIN_OBS, "model": ml.MODEL_OBS})


@bp.get("/api/demand/performance")
@limiter.limit("20 per minute")
@role_required("owner")
def performance():
    hist, _, _ = load(g.institution_id, now_local().date())
    if max(v["observations"] for v in readiness(hist).values()) < ml.MODEL_OBS:
        return jsonify(available=False, message=f"Models are compared once at least {ml.MODEL_OBS} days of attendance are recorded for a meal.")
    fits = fits_for(g.institution_id, hist)
    return jsonify(available=True, rows=len(hist), targets={t: {"chosen": f["chosen"], "n_train": f["n_train"], "n_test": f["n_test"], "table": f["table"]}
                                                            for t, f in fits.items()})


def fit_capacity(veg, nonveg, min_veg, min_nonveg, cap):
    extra = veg + nonveg - cap
    if extra <= 0:
        return veg, nonveg, False
    room_v, room_n = veg - min_veg, nonveg - min_nonveg
    cut_v = round(extra * room_v / (room_v + room_n)) if room_v + room_n else 0
    return veg - cut_v, nonveg - (extra - cut_v), True


def number(data, key, cap):
    value = data.get(key)
    if value in (None, ""):
        return None
    try:
        n = int(str(value))
    except ValueError:
        raise ValueError(f"{key} must be a whole number") from None
    if not 0 <= n <= cap:
        raise ValueError(f"{key} must be between 0 and {cap}")
    return n


def limits(data, cap):
    """Owner's optional minimums and fixed numbers; raises ValueError with a message for the owner."""
    mins = {t: number(data, f"min_{t}", cap) for t in ("veg", "nonveg")}
    manual = {t: number(data, f"adjust_{t}", cap) for t in ("veg", "nonveg")}
    if sum(v or 0 for v in mins.values()) > cap or sum(v or 0 for v in manual.values()) > cap:
        raise ValueError(f"Veg plus non-veg cannot exceed your {cap} students")
    return mins, manual


def parse_request(data):
    day = parse_date(data.get("date"))
    if data.get("meal") not in MEALS:
        raise ValueError("Choose breakfast, lunch or dinner")
    cap = eligible_count()
    return day, data["meal"], cap, *limits(data, cap)


@bp.post("/api/demand/predict")
@limiter.limit("30 per minute")
@role_required("owner")
def predict():
    try:
        day, meal, cap, mins, manual = parse_request(body())
    except ValueError as exc:
        return jsonify(ok=False, error=str(exc)), 400
    return jsonify(ok=True, **compute(g.institution_id, day, meal, cap, mins, manual))


def compute(institution_id, day, meal, cap, mins, manual):
    hist, menus, events = load(institution_id, day)
    ready = readiness(hist)[meal]
    extra, event_names, menu = context(day, meal, menus, events)
    row = pd.DataFrame([{"date": pd.Timestamp(day), "meal": meal, "veg": float("nan"), "nonveg": float("nan"), **extra}])
    notes = ["Numbers count students who were recorded as present (QR scan or manual). If some students never scan, real demand is higher."]
    result = {}
    if ready["status"] == "none":
        method, status_name = None, "insufficient"
        notes.append(f"Only {ready['observations']} {meal} records so far; at least {ml.MIN_OBS} are needed for an estimate. "
                     "Use your own minimum or manual numbers meanwhile.")
        raw = {t: None for t in ("veg", "nonveg")}
        span = {t: (None, None) for t in raw}
    elif ready["status"] == "preliminary":
        status_name = "preliminary"
        raw, span = {}, {}
        for t in ("veg", "nonveg"):
            mean, low, high, basis = ml.simple_estimate(hist, meal, t, day)
            raw[t], span[t], method = mean, (low, high), f"Average of {basis} (not a trained model)"
        notes.append(f"Preliminary: based on only {ready['observations']} {meal} records. Treat as a rough guide until {ml.MODEL_OBS} are recorded.")
    else:
        status_name = "model"
        fits = fits_for(institution_id, hist)
        raw, span = {}, {}
        for t in ("veg", "nonveg"):
            raw[t], low, high = ml.forecast(fits[t], hist, row, t)
            span[t] = (low, high)
        method = f"{fits['veg']['chosen']} (veg), {fits['nonveg']['chosen']} (non-veg)"
        if "Weekday average" in (fits["veg"]["chosen"], fits["nonveg"]["chosen"]):
            notes.append("Where the weekday average is shown, no machine-learning model was more accurate on your history.")
    if event_names:
        notes.append("Events that day: " + ", ".join(event_names) + ". The model only learns their effect if similar days exist in your history.")
    if not menu:
        notes.append("No menu is saved for this meal, so the prediction ignores the menu.")

    pred = {t: (None if raw[t] is None else int(round(raw[t]))) for t in raw}
    low_high = {t: (None if span[t][0] is None else (int(round(span[t][0])), int(round(span[t][1])))) for t in raw}
    if menu and not menu.nonveg:
        pred["nonveg"], low_high["nonveg"] = (0 if pred["nonveg"] is not None else None), (0, 0)
    if menu and not menu.veg:
        pred["veg"], low_high["veg"] = (0 if pred["veg"] is not None else None), (0, 0)

    final = {}
    for t in pred:
        if manual[t] is not None:
            final[t] = manual[t]
        elif pred[t] is not None:
            final[t] = max(pred[t], mins[t] or 0)
        else:
            final[t] = mins[t] if mins[t] else None
    capped = False
    if None not in final.values():
        lo = {t: manual[t] if manual[t] is not None else (mins[t] or 0) for t in final}
        final["veg"], final["nonveg"], capped = fit_capacity(final["veg"], final["nonveg"], lo["veg"], lo["nonveg"], cap)
        if capped:
            notes.append(f"Reduced so veg + non-veg does not exceed your {cap} students.")
    total = None if None in final.values() else final["veg"] + final["nonveg"]
    shape = lambda t: {"predicted": pred[t], "range": low_high[t], "final": final[t]}
    return {"date": day.isoformat(), "meal": meal, "status": status_name, "method": method, "eligible": cap,
            "observations": ready["observations"], "veg": shape("veg"), "nonveg": shape("nonveg"), "total": total,
            "menu": menu.name if menu else None, "events": event_names, "capped": capped, "notes": notes,
            "own_numbers": any(v is not None for v in (*mins.values(), *manual.values()))}
