import math
from collections import defaultdict
from datetime import date, timedelta

from flask import Blueprint, g, jsonify, request
from flask_login import current_user
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from .security import body
from .attendance import now_local
from .auth import audit, role_required, tenant_query
from .db import db
from .insights import analyse
from .menus import MEALS, parse_date
from .models import Attendance, MealRecord, Menu, Prediction
from .students import page

bp = Blueprint("waste", __name__)


@bp.get("/waste")
def waste_page():
    return page("waste.html", "owner", "/login")


def whole(data, key, low, high, required=True):
    value = data.get(key)
    if value in (None, ""):
        if required:
            raise ValueError(f"{key} is required")
        return None
    text = str(value).strip()
    if not text.isdigit() or not low <= int(text) <= high:
        raise ValueError(f"{key} must be a whole number from {low} to {high}")
    return int(text)


def clean(data):
    bad, f = {}, {}
    try:
        f["date"] = parse_date(data.get("date"))
        today = now_local().date()
        if not today - timedelta(days=365) <= f["date"] <= today:
            bad["date"] = "Choose today or an earlier date within the last year"
    except ValueError as exc:
        bad["date"] = str(exc)
    if data.get("meal") not in MEALS:
        bad["meal"] = "Choose breakfast, lunch or dinner"
    f["meal"] = data.get("meal")
    for key, high, required in (("cooked", 20000, True), ("waste_plates", 20000, True), ("shortage", 20000, False),
                                ("veg_waste_plates", 20000, False), ("nonveg_waste_plates", 20000, False)):
        try:
            f[key] = whole(data, key, 0, high, required)
        except ValueError as exc:
            bad[key] = str(exc)
    f["shortage"] = f.get("shortage") or 0
    if not bad.keys() & {"cooked", "waste_plates"} and f["waste_plates"] > f["cooked"]:
        bad["waste_plates"] = "Wasted plates cannot be more than the plates cooked"
    kg = data.get("waste_kg")
    f["waste_kg"] = None
    if kg not in (None, ""):
        try:
            f["waste_kg"] = float(str(kg))
            if not (math.isfinite(f["waste_kg"]) and 0 <= f["waste_kg"] <= 20000):
                raise ValueError
        except ValueError:
            bad["waste_kg"] = "Enter the weight in kilograms (0 to 20000), or leave it empty if you did not weigh it"
    split = (f.get("veg_waste_plates") or 0) + (f.get("nonveg_waste_plates") or 0)
    if "waste_plates" not in bad and "waste_plates" in f and split > f["waste_plates"]:
        bad["veg_waste_plates"] = "Veg plus non-veg waste cannot be more than the total wasted plates"
    f["notes"] = str(data.get("notes") or "").strip()
    if len(f["notes"]) > 500:
        bad["notes"] = "At most 500 characters"
    return f, bad


def counts(start, end):
    rows = db.session.query(Attendance.meal_date, Attendance.meal_type, func.count().filter(Attendance.choice == "veg"),
                            func.count().filter(Attendance.choice == "nonveg")).filter(
        Attendance.institution_id == g.institution_id, Attendance.meal_date >= start, Attendance.meal_date <= end
    ).group_by(Attendance.meal_date, Attendance.meal_type).all()
    return {(d, m): {"veg": v, "nonveg": n, "total": v + n} for d, m, v, n in rows}


def saved(start, end):
    rows = tenant_query(Prediction).filter(Prediction.meal_date >= start, Prediction.meal_date <= end).all()
    return {(p.meal_date, p.meal_type): p for p in rows}


def item(r, prev, att, pred):
    out = {"id": r.id, "date": r.meal_date.isoformat(), "meal": r.meal_type, "cooked": r.cooked, "served": r.served,
           "waste_plates": r.waste_plates, "waste_kg": r.waste_kg, "shortage": r.shortage, "notes": r.notes,
           "veg_waste_plates": r.veg_waste_plates, "nonveg_waste_plates": r.nonveg_waste_plates,
           "waste_share": round(r.waste_plates / r.cooked, 3) if r.cooked else None,
           "attendance_total": att["total"] if att else None,
           "predicted_total": pred.veg + pred.nonveg if pred else None, "recommended_total": pred.recommended if pred else None,
           "vs_previous": None}
    if prev:
        out["vs_previous"] = {"date": prev.meal_date.isoformat(), "waste_plates": prev.waste_plates, "cooked": prev.cooked,
                              "change_in_waste_plates": r.waste_plates - prev.waste_plates, "change_in_cooked": r.cooked - prev.cooked}
    return out


@bp.get("/api/waste")
@role_required("owner")
def list_waste():
    today = now_local().date()
    try:
        start = parse_date(request.args.get("start") or (today - timedelta(days=30)).isoformat())
        end = parse_date(request.args.get("end") or today.isoformat())
    except ValueError as exc:
        return jsonify(ok=False, error=str(exc)), 400
    if end < start or (end - start).days > 93:
        return jsonify(ok=False, error="Choose a range of at most 93 days"), 400
    older = tenant_query(MealRecord).filter(MealRecord.meal_date >= start - timedelta(days=60), MealRecord.meal_date <= end).order_by(MealRecord.meal_date).all()
    last, previous = {}, {}
    for r in older:                                    # the latest earlier record of the same meal
        previous[r.id] = last.get(r.meal_type)
        last[r.meal_type] = r
    att, preds = counts(start, end), saved(start, end)
    rows = [r for r in older if r.meal_date >= start]
    rows.sort(key=lambda r: (r.meal_date, r.meal_type), reverse=True)
    return jsonify(records=[item(r, previous[r.id], att.get((r.meal_date, r.meal_type)), preds.get((r.meal_date, r.meal_type))) for r in rows])


@bp.put("/api/waste")
@role_required("owner")
def save_waste():
    f, bad = clean(body())
    if bad:
        return jsonify(ok=False, errors=bad), 400
    row = tenant_query(MealRecord).filter_by(meal_date=f["date"], meal_type=f["meal"]).first() or MealRecord(
        institution_id=g.institution_id, meal_date=f["date"], meal_type=f["meal"])
    row.cooked, row.waste_plates, row.served = f["cooked"], f["waste_plates"], f["cooked"] - f["waste_plates"]
    row.waste_kg, row.shortage, row.notes = f["waste_kg"], f["shortage"], f["notes"] or None
    row.veg_waste_plates, row.nonveg_waste_plates = f["veg_waste_plates"], f["nonveg_waste_plates"]
    try:
        db.session.add(row)
        audit("waste_saved", g.institution_id, target=f"{f['date']} {f['meal']}", user=current_user.id)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return jsonify(ok=False, errors={"meal": "This meal was saved at the same time. Reload and try again."}), 409
    return jsonify(ok=True, id=row.id)


@bp.delete("/api/waste/<int:record_id>")
@role_required("owner")
def delete_waste(record_id):
    row = tenant_query(MealRecord).filter_by(id=record_id).first_or_404()
    audit("waste_deleted", g.institution_id, target=f"{row.meal_date} {row.meal_type}", user=current_user.id)
    db.session.delete(row)
    db.session.commit()
    return jsonify(ok=True)


@bp.get("/api/waste/context")
@role_required("owner")
def context():
    try:
        day = parse_date(request.args.get("date"))
    except ValueError as exc:
        return jsonify(ok=False, error=str(exc)), 400
    meal = request.args.get("meal")
    if meal not in MEALS:
        return jsonify(ok=False, error="Choose a meal"), 400
    pred = saved(day, day).get((day, meal))
    record = tenant_query(MealRecord).filter_by(meal_date=day, meal_type=meal).first()
    return jsonify(attendance=counts(day, day).get((day, meal)), recommended=pred.recommended if pred else None,
                   predicted=pred.veg + pred.nonveg if pred else None,
                   existing=item(record, None, None, pred) if record else None)


@bp.get("/api/waste/insights")
@role_required("owner")
def insights():
    try:
        end = parse_date(request.args.get("end") or now_local().date().isoformat())
    except ValueError as exc:
        return jsonify(ok=False, error=str(exc)), 400
    start = end - timedelta(days=60)
    menus = {(m.meal_date, m.meal_type): m for m in tenant_query(Menu).filter(Menu.meal_date >= start, Menu.meal_date <= end)}
    att = []
    for (d, meal), c in counts(start, end).items():
        m = menus.get((d, meal))
        att.append({"date": d, "meal": meal, "total": c["total"], "menu": m.name if m else None,
                    "special": bool(m and (m.special_level > 0 or m.demand_category == "high"))})
    preds = saved(start, end)
    waste = [{"date": r.meal_date, "meal": r.meal_type, "cooked": r.cooked, "waste_plates": r.waste_plates, "waste_kg": r.waste_kg,
              "shortage": r.shortage, "recommended": preds[(r.meal_date, r.meal_type)].recommended if (r.meal_date, r.meal_type) in preds else None}
             for r in tenant_query(MealRecord).filter(MealRecord.meal_date >= start, MealRecord.meal_date <= end)]
    return jsonify(ok=True, window_days=60, **analyse(att, waste, end))
