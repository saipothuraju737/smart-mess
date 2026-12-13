from datetime import date, timedelta
from decimal import ROUND_CEILING, Decimal

from flask import Blueprint, g, jsonify, request
from flask_login import current_user
from sqlalchemy import func

from .security import body
from .attendance import now_local
from .auth import audit, limiter, role_required, tenant_query
from .db import db
from .demand import capacity_info, compute, fit_capacity, parse_request
from .menus import parse_date
from .models import Attendance, Institution, MealRecord, Prediction
from .students import page

bp = Blueprint("recommendations", __name__)


@bp.get("/recommendations")
def recommendations_page():
    return page("recommendations.html", "owner", "/login")


def with_margin(count, margin):
    """Round UP after adding the margin: 180 plus 5% is exactly 189, 170 plus 5% (178.5) is 179."""
    exact = Decimal(count) * (100 + Decimal(str(margin))) / 100
    return int(exact.to_integral_value(rounding=ROUND_CEILING))


def recommend(result, margin, cap):
    """Cooking quantity = expected demand + safety margin, never above the student capacity."""
    veg, nonveg = result["veg"]["final"], result["nonveg"]["final"]
    if veg is None or nonveg is None:
        return None
    veg, nonveg, _ = fit_capacity(veg, nonveg, 0, 0, cap)           # demand itself cannot exceed capacity
    rec_veg, rec_nonveg, limited = fit_capacity(with_margin(veg, margin), with_margin(nonveg, margin), veg, nonveg, cap)
    return {"demand": {"veg": veg, "nonveg": nonveg, "total": veg + nonveg}, "margin": margin,
            "veg": rec_veg, "nonveg": rec_nonveg, "total": rec_veg + rec_nonveg, "limited_by_capacity": limited}


def margin_of(institution_id):
    return float(db.session.get(Institution, institution_id).safety_margin)


# ---------- settings ----------
@bp.get("/api/settings")
@role_required("owner")
def get_settings():
    info = capacity_info()
    return jsonify(safety_margin=margin_of(g.institution_id), capacity=info["configured"], active_students=info["active"], effective=info["effective"])


@bp.put("/api/settings")
@role_required("owner")
def set_settings():
    data = body()
    college = db.session.get(Institution, g.institution_id)
    errors = {}
    if "safety_margin" in data:
        try:
            value = Decimal(str(data["safety_margin"]))
            if not (value.is_finite() and 0 <= value <= 50):
                raise ValueError
            college.safety_margin = float(value.quantize(Decimal("0.1")))
        except (ValueError, ArithmeticError):
            errors["safety_margin"] = "Enter a number from 0 to 50"
    if "capacity" in data:
        text = str(data["capacity"]).strip()
        if text.isdigit() and 1 <= int(text) <= 20000:
            college.capacity = int(text)
        else:
            errors["capacity"] = "Enter a whole number from 1 to 20000"
    if errors:
        db.session.rollback()
        return jsonify(ok=False, errors=errors), 400
    audit("settings_updated", g.institution_id, user=current_user.id)
    db.session.commit()
    return get_settings()


# ---------- recommend and save ----------
@bp.post("/api/recommendations")
@limiter.limit("30 per minute")
@role_required("owner")
def make_recommendation():
    data = body()
    try:
        day, meal, cap, mins, manual = parse_request(data)
    except ValueError as exc:
        return jsonify(ok=False, error=str(exc)), 400
    result = compute(g.institution_id, day, meal, cap, mins, manual)
    margin = margin_of(g.institution_id)
    rec = recommend(result, margin, cap)
    if rec and rec["limited_by_capacity"]:
        result["notes"].append(f"The safety margin was reduced so the total stays within your capacity of {cap}.")
    saved = False
    if data.get("save"):
        today = now_local().date()
        if rec is None:
            return jsonify(ok=False, error="There is nothing to save yet. Enter your own numbers or wait for more attendance history."), 400
        if not today - timedelta(days=1) <= day <= today + timedelta(days=14):
            return jsonify(ok=False, error="Recommendations can be saved from yesterday up to 14 days ahead"), 400
        row = tenant_query(Prediction).filter_by(meal_date=day, meal_type=meal).first() or Prediction(
            institution_id=g.institution_id, meal_date=day, meal_type=meal)
        row.veg, row.nonveg = rec["demand"]["veg"], rec["demand"]["nonveg"]
        row.veg_recommended, row.nonveg_recommended, row.recommended = rec["veg"], rec["nonveg"], rec["total"]
        row.margin, row.level, row.own_numbers = margin, result["status"], result["own_numbers"]
        row.model_version = (result["method"] or "Owner's own numbers")[:60]
        row.created_at = func.now()
        db.session.add(row)
        audit("recommendation_saved", g.institution_id, target=f"{day} {meal}", user=current_user.id)
        db.session.commit()
        saved = True
    return jsonify(ok=True, saved=saved, prediction=result, recommendation=rec)


# ---------- saved recommendations compared with what happened ----------
@bp.get("/api/recommendations")
@role_required("owner")
def history():
    today = now_local().date()
    try:
        start = parse_date(request.args.get("start") or (today - timedelta(days=30)).isoformat())
        end = parse_date(request.args.get("end") or (today + timedelta(days=14)).isoformat())
    except ValueError as exc:
        return jsonify(ok=False, error=str(exc)), 400
    if end < start or (end - start).days > 93:
        return jsonify(ok=False, error="Choose a range of at most 93 days"), 400
    rows = tenant_query(Prediction).filter(Prediction.meal_date >= start, Prediction.meal_date <= end).order_by(
        Prediction.meal_date.desc(), Prediction.meal_type).all()
    actual = {(d, m): (v, n) for d, m, v, n in db.session.query(
        Attendance.meal_date, Attendance.meal_type, func.count().filter(Attendance.choice == "veg"),
        func.count().filter(Attendance.choice == "nonveg")).filter(
        Attendance.institution_id == g.institution_id, Attendance.meal_date >= start, Attendance.meal_date <= end
    ).group_by(Attendance.meal_date, Attendance.meal_type)}
    cooked = {(r.meal_date, r.meal_type): r for r in tenant_query(MealRecord).filter(MealRecord.meal_date >= start, MealRecord.meal_date <= end)}
    out, errors, covered, short = [], [], 0, 0
    for p in rows:
        got = actual.get((p.meal_date, p.meal_type))
        item = {"date": p.meal_date.isoformat(), "meal": p.meal_type, "level": p.level, "method": p.model_version, "own_numbers": p.own_numbers,
                "predicted": {"veg": p.veg, "nonveg": p.nonveg, "total": p.veg + p.nonveg}, "margin": p.margin,
                "recommended": {"veg": p.veg_recommended, "nonveg": p.nonveg_recommended, "total": p.recommended},
                "actual": None, "outcome": "waiting" if p.meal_date >= today else "no attendance recorded", "cooked": None}
        if got:
            total = got[0] + got[1]
            item["actual"] = {"veg": got[0], "nonveg": got[1], "total": total}
            item["outcome"] = "shortage risk" if total > p.recommended else "covered"
            item["extra_servings"] = max(p.recommended - total, 0)
            item["short_by"] = max(total - p.recommended, 0)
            errors.append(abs(total - (p.veg + p.nonveg)))
            covered += total <= p.recommended
            short += total > p.recommended
        record = cooked.get((p.meal_date, p.meal_type))
        if record:
            item["cooked"] = {"plates": record.cooked, "served": record.served, "waste_plates": record.waste_plates, "shortage": record.shortage}
        out.append(item)
    summary = {"compared": len(errors), "covered": covered, "short": short,
               "mean_abs_error": round(sum(errors) / len(errors), 1) if errors else None}
    return jsonify(recommendations=out, summary=summary)
