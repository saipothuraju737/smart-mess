import csv
import io
from datetime import timedelta

from flask import Blueprint, Response, g, jsonify, request
from sqlalchemy import func

from .attendance import now_local
from .auth import role_required, tenant_query
from .db import db
from .menus import EVENT_TYPES, MEALS, parse_date
from .models import Attendance, Event, Institution, MealRecord, Prediction, QrCode, Student
from .students import page

bp = Blueprint("analytics", __name__)
GROUPS = ("day", "week", "month")
MAX_DAYS = 366
MIN_FOR_COMPARISON = 3


@bp.get("/dashboard")
def dashboard_page():
    return page("dashboard.html", "owner", "/login")


@bp.get("/analytics")
def analytics_page():
    return page("analytics.html", "owner", "/login")


# ---------- collecting ----------
def collect(institution_id, start, end, meal=None, event_type=None):
    """One row per (date, meal) that has attendance, a saved recommendation or a waste record."""
    att = {(d, m): (v, n) for d, m, v, n in db.session.query(
        Attendance.meal_date, Attendance.meal_type, func.count().filter(Attendance.choice == "veg"),
        func.count().filter(Attendance.choice == "nonveg")).filter(
        Attendance.institution_id == institution_id, Attendance.meal_date >= start, Attendance.meal_date <= end
    ).group_by(Attendance.meal_date, Attendance.meal_type)}
    preds = {(p.meal_date, p.meal_type): p for p in Prediction.query.filter(
        Prediction.institution_id == institution_id, Prediction.meal_date >= start, Prediction.meal_date <= end)}
    recs = {(r.meal_date, r.meal_type): r for r in MealRecord.query.filter(
        MealRecord.institution_id == institution_id, MealRecord.meal_date >= start, MealRecord.meal_date <= end)}
    events = []
    if event_type:
        events = Event.query.filter(Event.institution_id == institution_id, Event.type == event_type,
                                    Event.end_date >= start, Event.start_date <= end).all()
    rows = []
    for key in sorted(set(att) | set(preds) | set(recs)):
        day, m = key
        if meal and m != meal:
            continue
        if event_type and not any(e.start_date <= day <= e.end_date and e.meal_type in (None, m) for e in events):
            continue
        a, p, r = att.get(key), preds.get(key), recs.get(key)
        rows.append({"date": day, "meal": m, "veg": a[0] if a else None, "nonveg": a[1] if a else None,
                     "attendance": a[0] + a[1] if a else None, "predicted": p.veg + p.nonveg if p else None,
                     "recommended": p.recommended if p else None, "cooked": r.cooked if r else None,
                     "waste_plates": r.waste_plates if r else None, "waste_kg": r.waste_kg if r else None,
                     "shortage": r.shortage if r else None})
    return rows


# ---------- aggregating (pure) ----------
def bucket(day, group):
    return day if group == "day" else day - timedelta(days=day.weekday()) if group == "week" else day.replace(day=1)


def label(b, group):
    return b.isoformat() if group == "day" else f"Week of {b.isoformat()}" if group == "week" else b.strftime("%Y-%m")


def total(rows, key):
    values = [r[key] for r in rows if r[key] is not None]
    return sum(values) if values else None


def aggregate(rows, group="day"):
    buckets = {}
    for r in rows:
        buckets.setdefault(bucket(r["date"], group), []).append(r)
    out = []
    for b in sorted(buckets):
        part = buckets[b]
        out.append({"period": label(b, group), "start": b.isoformat(), "meals": len(part),
                    **{k: total(part, k) for k in ("attendance", "veg", "nonveg", "predicted", "recommended", "cooked", "waste_plates", "waste_kg", "shortage")}})
    return out


def period_waste(rows):
    recorded = [r for r in rows if r["cooked"] is not None]
    cooked = sum(r["cooked"] for r in recorded)
    waste = sum(r["waste_plates"] or 0 for r in recorded)
    return {"meals": len(recorded), "waste_plates": waste, "avg_waste_plates": round(waste / len(recorded), 1) if recorded else None,
            "waste_share": round(waste / cooked, 4) if cooked else None}


def summarise(rows, previous_rows):
    veg, nonveg = total(rows, "veg") or 0, total(rows, "nonveg") or 0
    recorded = [r for r in rows if r["cooked"] is not None]
    cooked = sum(r["cooked"] for r in recorded)
    waste = sum(r["waste_plates"] for r in recorded)
    both = [r for r in rows if r["predicted"] is not None and r["attendance"] is not None]
    errors = [r["attendance"] - r["predicted"] for r in both]
    judged = [r for r in both if r["recommended"] is not None]
    now, before = period_waste(rows), period_waste(previous_rows)
    reduction = {"enough_data": now["meals"] >= MIN_FOR_COMPARISON and before["meals"] >= MIN_FOR_COMPARISON,
                 "current": now, "previous": before}
    if reduction["enough_data"] and before["avg_waste_plates"]:
        reduction["percent_reduction"] = round(100 * (before["avg_waste_plates"] - now["avg_waste_plates"]) / before["avg_waste_plates"], 1)
    return {"meals": len(rows), "attendance": total(rows, "attendance") or 0, "veg": veg, "nonveg": nonveg,
            "veg_share": round(veg / (veg + nonveg), 3) if veg + nonveg else None,
            "cooked": cooked, "waste_plates": waste, "waste_share": round(waste / cooked, 4) if cooked else None,
            "waste_kg_recorded": round(sum(r["waste_kg"] for r in recorded if r["waste_kg"] is not None), 1),
            "shortage_meals": sum(1 for r in recorded if r["shortage"]), "shortage_plates": sum(r["shortage"] or 0 for r in recorded),
            "prediction": {"compared": len(both), "mean_abs_error": round(sum(abs(e) for e in errors) / len(errors), 1) if errors else None,
                           "bias": round(sum(errors) / len(errors), 1) if errors else None,
                           "recommendation_covered": sum(r["attendance"] <= r["recommended"] for r in judged),
                           "recommendation_short": sum(r["attendance"] > r["recommended"] for r in judged)},
            "waste_reduction": reduction}


# ---------- requests ----------
def filters(args):
    today = now_local().date()
    start = parse_date(args.get("start") or (today - timedelta(days=29)).isoformat())
    end = parse_date(args.get("end") or today.isoformat())
    if end < start or (end - start).days >= MAX_DAYS:
        raise ValueError(f"Choose a range of at most {MAX_DAYS} days")
    meal, etype, group = args.get("meal") or None, args.get("event_type") or None, args.get("group") or "day"
    if meal not in (None, *MEALS):
        raise ValueError("Choose breakfast, lunch or dinner")
    if etype not in (None, *EVENT_TYPES):
        raise ValueError("Unknown event type")
    if group not in GROUPS:
        raise ValueError("Group by day, week or month")
    return start, end, meal, etype, group


def report(args):
    start, end, meal, etype, group = filters(args)
    rows = collect(g.institution_id, start, end, meal, etype)
    length = (end - start).days + 1
    previous = collect(g.institution_id, start - timedelta(days=length), start - timedelta(days=1), meal, etype)
    return {"start": start.isoformat(), "end": end.isoformat(), "meal": meal, "event_type": etype, "group": group,
            "summary": summarise(rows, previous), "rows": aggregate(rows, group)}


@bp.get("/api/analytics")
@role_required("owner")
def analytics():
    try:
        return jsonify(ok=True, **report(request.args))
    except ValueError as exc:
        return jsonify(ok=False, error=str(exc)), 400


COLUMNS = [("Period", "period"), ("Meals", "meals"), ("Attendance", "attendance"), ("Veg", "veg"), ("Non-veg", "nonveg"),
           ("Predicted", "predicted"), ("Recommended", "recommended"), ("Cooked", "cooked"), ("Plates wasted", "waste_plates"),
           ("Waste kg", "waste_kg"), ("Plates short", "shortage")]


def safe(value):
    """Stop spreadsheet programs from running text that starts like a formula."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


@bp.get("/api/reports/export")
@role_required("owner")
def export():
    kind = request.args.get("format", "csv")
    if kind not in ("csv", "pdf"):
        return jsonify(ok=False, error="Choose csv or pdf"), 400
    try:
        data = report(request.args)
    except ValueError as exc:
        return jsonify(ok=False, error=str(exc)), 400
    name = f"smart-mess-{data['group']}-{data['start']}-to-{data['end']}.{kind}"
    table = [[head for head, _ in COLUMNS]] + [[safe(r[key]) for _, key in COLUMNS] for r in data["rows"]]
    headers = {"Content-Disposition": f'attachment; filename="{name}"', "X-Content-Type-Options": "nosniff"}
    if kind == "csv":
        buffer = io.StringIO()
        csv.writer(buffer).writerows(table)
        return Response("\ufeff" + buffer.getvalue(), mimetype="text/csv", headers=headers)
    college = db.session.get(Institution, g.institution_id)
    return Response(make_pdf(college.official_name, data, table), mimetype="application/pdf", headers=headers)


def make_pdf(college, data, table):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from html import escape

    out, styles, s = io.BytesIO(), getSampleStyleSheet(), data["summary"]
    doc = SimpleDocTemplate(out, pagesize=landscape(A4), title="Smart Mess report", leftMargin=28, rightMargin=28, topMargin=28, bottomMargin=28)
    pct = lambda x: "not enough data" if x is None else f"{round(100 * x)}%"
    red = s["waste_reduction"].get("percent_reduction")
    lines = [f"Period: {data['start']} to {data['end']} · grouped by {data['group']} · meal: {data['meal'] or 'all'} · event: {data['event_type'] or 'all'}",
             f"Attendance recorded: {s['attendance']} (veg {s['veg']}, non-veg {s['nonveg']}) · Plates cooked: {s['cooked']} · Plates wasted: {s['waste_plates']} ({pct(s['waste_share'])} of cooked)",
             f"Meals short: {s['shortage_meals']} · Plates short: {s['shortage_plates']} · Waste change vs previous period: "
             + ("not enough data" if red is None else f"{red}% less waste per meal" if red >= 0 else f"{abs(red)}% more waste per meal"),
             f"Predicted vs actual: {s['prediction']['compared']} meals compared, average difference {s['prediction']['mean_abs_error'] if s['prediction']['mean_abs_error'] is not None else 'n/a'} students"]
    story = [Paragraph("Smart Mess report", styles["Title"]), Paragraph(escape(college), styles["Heading2"])]
    story += [Paragraph(escape(line), styles["Normal"]) for line in lines] + [Spacer(1, 12)]
    grid = Table([[("" if cell is None else str(cell)) for cell in row] for row in table], repeatRows=1)
    grid.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F1E33")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                              ("FONTSIZE", (0, 0), (-1, -1), 8), ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                              ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F5F8F6")])]))
    story.append(grid)
    story.append(Spacer(1, 8))
    story.append(Paragraph("Counts come from recorded attendance (QR scans and manual entries) and the waste records entered by the mess owner.", styles["Italic"]))
    doc.build(story)
    return out.getvalue()


# ---------- dashboard ----------
@bp.get("/api/dashboard")
@role_required("owner")
def dashboard():
    today = now_local().date()
    try:
        day = parse_date(request.args.get("date") or today.isoformat())
    except ValueError as exc:
        return jsonify(ok=False, error=str(exc)), 400
    meal = request.args.get("meal") or None
    if meal not in (None, *MEALS):
        return jsonify(ok=False, error="Choose breakfast, lunch or dinner"), 400
    inst = g.institution_id
    rows = {r["meal"]: r for r in collect(inst, day, day)}
    meals = {m: {"expected": rows[m]["predicted"], "recommended": rows[m]["recommended"], "attendance": rows[m]["attendance"],
                 "veg": rows[m]["veg"], "nonveg": rows[m]["nonveg"], "cooked": rows[m]["cooked"],
                 "waste_plates": rows[m]["waste_plates"], "shortage": rows[m]["shortage"]} if m in rows else
             {k: None for k in ("expected", "recommended", "attendance", "veg", "nonveg", "cooked", "waste_plates", "shortage")} for m in MEALS}
    series = aggregate(collect(inst, day - timedelta(days=13), day, meal), "day")
    month = collect(inst, day - timedelta(days=29), day, meal)
    week_now, week_before = collect(inst, day - timedelta(days=6), day, meal), collect(inst, day - timedelta(days=13), day - timedelta(days=7), meal)
    waste_today, waste_yesterday = period_waste(collect(inst, day, day, meal)), period_waste(collect(inst, day - timedelta(days=1), day - timedelta(days=1), meal))
    tomorrow = collect(inst, day + timedelta(days=1), day + timedelta(days=1))
    alerts = []
    if not tenant_query(QrCode).filter(QrCode.revoked_at.is_(None)).count():
        alerts.append({"level": "warning", "text": "No active attendance QR code. Students cannot scan until you generate one.", "link": "/attendance"})
    for m in MEALS:
        d = meals[m]
        if d["recommended"] is not None and d["attendance"] is not None and d["attendance"] > d["recommended"]:
            alerts.append({"level": "warning", "text": f"{m.title()}: {d['attendance']} students recorded, more than the {d['recommended']} recommended. Check for a shortage.", "link": "/recommendations"})
        if d["shortage"]:
            alerts.append({"level": "warning", "text": f"{m.title()}: {d['shortage']} plates short were recorded.", "link": "/waste"})
    if not any(r["recommended"] is not None for r in tomorrow):
        alerts.append({"level": "info", "text": "No cooking recommendation is saved for tomorrow yet.", "link": "/recommendations"})
    return jsonify(ok=True, date=day.isoformat(), meal=meal,
                   students={"total": tenant_query(Student).count(), "active": tenant_query(Student).filter_by(active=True).count()},
                   meals=meals, waste={"day": waste_today, "previous_day": waste_yesterday},
                   weekly_waste={"this_week": period_waste(week_now), "last_week": period_waste(week_before)},
                   series=series, performance=summarise(month, [])["prediction"], alerts=alerts)
