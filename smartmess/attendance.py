import hashlib
import os
import secrets
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import segno
from flask import Blueprint, current_app, g, jsonify, render_template, request
from flask_login import current_user
from sqlalchemy.exc import IntegrityError

from .security import body
from .auth import audit, limiter, role_required, tenant_query
from .db import db
from .models import Attendance, Institution, MealWindow, QrCode, ScanLog, Student

bp = Blueprint("attendance", __name__)
MEALS = ("breakfast", "lunch", "dinner")
DEFAULT_WINDOWS = {"breakfast": (time(7), time(10)), "lunch": (time(12), time(15)), "dinner": (time(19), time(22))}
INVALID_QR = "This QR code is not valid for your college. Scan the code at your own mess."


def now_local():
    return datetime.now(ZoneInfo(os.getenv("MESS_TIMEZONE", "Asia/Kolkata")))


def windows_for(institution_id):
    result = dict(DEFAULT_WINDOWS)
    for w in MealWindow.query.filter_by(institution_id=institution_id):
        result[w.meal_type] = (w.opens, w.closes)
    return result


def open_meal(institution_id, moment):
    for meal, (opens, closes) in windows_for(institution_id).items():
        if opens <= moment.time().replace(tzinfo=None) < closes:
            return meal


def token_hash(token):
    return hashlib.sha256(str(token).encode()).hexdigest()


@bp.get("/attendance")
def attendance_page():
    from .students import page
    return page("attendance.html", "owner", "/login")


@bp.get("/scan")
def scan_page():
    return render_template("scan.html")  # login and token handled client-side; the token never reaches server logs


# ---------- QR management (owner) ----------
@bp.get("/api/qr")
@role_required("owner")
def qr_status():
    active = tenant_query(QrCode).filter(QrCode.revoked_at.is_(None)).first()
    return jsonify(active=bool(active))


@bp.post("/api/qr")
@role_required("owner")
def qr_generate():
    base = os.getenv("PUBLIC_BASE_URL")
    if not base and current_app.config.get("SESSION_COOKIE_SECURE"):   # checked first, so nothing changes if it fails
        return jsonify(ok=False, error="The server has no PUBLIC_BASE_URL set, so a safe QR address cannot be made."), 400
    base = (base or request.host_url).rstrip("/")
    now = datetime.now(timezone.utc)
    tenant_query(QrCode).filter(QrCode.revoked_at.is_(None)).update({"revoked_at": now})
    db.session.flush()
    token = secrets.token_urlsafe(32)
    db.session.add(QrCode(institution_id=g.institution_id, token_hash=token_hash(token)))
    audit("qr_generated", g.institution_id, user=current_user.id)
    db.session.commit()
    url = f"{base}/scan#t={token}"
    college = db.session.get(Institution, g.institution_id)
    return jsonify(ok=True, url=url, college=college.name, image=segno.make(url, error="m").png_data_uri(scale=8, border=3))


@bp.post("/api/qr/revoke")
@role_required("owner")
def qr_revoke():
    count = tenant_query(QrCode).filter(QrCode.revoked_at.is_(None)).update({"revoked_at": datetime.now(timezone.utc)})
    audit("qr_revoked", g.institution_id, user=current_user.id)
    db.session.commit()
    return jsonify(ok=True, revoked=count)


# ---------- meal windows (owner) ----------
@bp.get("/api/attendance/windows")
@role_required("owner")
def get_windows():
    return jsonify({m: [o.strftime("%H:%M"), c.strftime("%H:%M")] for m, (o, c) in windows_for(g.institution_id).items()})


@bp.put("/api/attendance/windows")
@role_required("owner")
def set_windows():
    data = body()
    parsed = {}
    for meal in MEALS:
        try:
            opens, closes = (datetime.strptime(v, "%H:%M").time() for v in data[meal])
        except (KeyError, ValueError, TypeError):
            return jsonify(ok=False, error=f"Enter opening and closing time for {meal} as HH:MM"), 400
        if opens >= closes:
            return jsonify(ok=False, error=f"{meal.title()} must close after it opens"), 400
        parsed[meal] = (opens, closes)
    spans = sorted(parsed.values())
    if any(a[1] > b[0] for a, b in zip(spans, spans[1:])):
        return jsonify(ok=False, error="Meal times must not overlap"), 400
    tenant_query(MealWindow).delete()
    for meal, (opens, closes) in parsed.items():
        db.session.add(MealWindow(institution_id=g.institution_id, meal_type=meal, opens=opens, closes=closes))
    audit("windows_updated", g.institution_id, user=current_user.id)
    db.session.commit()
    return jsonify(ok=True)


# ---------- student scan ----------
def own_student():
    return Student.query.filter_by(institution_id=g.institution_id, user_id=current_user.id).first_or_404()


def refuse(student, result, message, status):
    db.session.rollback()
    db.session.add(ScanLog(institution_id=student.institution_id, student_id=student.id, result=result,
                           ip=request.remote_addr))
    db.session.commit()
    return jsonify(ok=False, error=message), status


@bp.get("/api/attendance/now")
@role_required("student")
def current_meal():
    moment = now_local()
    return jsonify(meal=open_meal(g.institution_id, moment), date=moment.date().isoformat())


@bp.post("/api/attendance/scan")
@limiter.limit("20 per minute", key_func=lambda: f"user-{current_user.get_id()}")
@role_required("student")
def scan():
    data = body()
    student = own_student()
    qr = QrCode.query.filter_by(token_hash=token_hash(data.get("token") or "")).first()
    if not qr or qr.revoked_at:
        return refuse(student, "invalid_qr", INVALID_QR, 400)
    if qr.institution_id != student.institution_id:
        return refuse(student, "wrong_college", INVALID_QR, 400)
    choice = data.get("choice")
    if choice not in ("veg", "nonveg"):
        return jsonify(ok=False, error="Choose Veg or Non-veg"), 400
    moment = now_local()
    meal = open_meal(student.institution_id, moment)
    if not meal:
        return refuse(student, "outside_window", "No meal is being served right now. Attendance opens at mealtime.", 400)
    db.session.add(Attendance(institution_id=student.institution_id, student_id=student.id, meal_date=moment.date(),
                              meal_type=meal, choice=choice, source="qr"))
    try:
        db.session.add(ScanLog(institution_id=student.institution_id, student_id=student.id, result="ok", ip=request.remote_addr))
        db.session.commit()
    except IntegrityError:
        return refuse(student, "duplicate", f"You are already marked present for {meal} today.", 409)
    college = db.session.get(Institution, student.institution_id)
    return jsonify(ok=True, name=student.name, college=college.official_name, date=moment.date().isoformat(),
                   meal=meal, choice=choice)


# ---------- owner: view, manual entry, undo ----------
def entry(a, s):
    return {"id": a.id, "roll_no": s.roll_no, "name": s.name, "meal": a.meal_type, "choice": a.choice, "source": a.source,
            "time": a.scanned_at.astimezone(now_local().tzinfo).strftime("%H:%M")}


@bp.get("/api/attendance")
@role_required("owner")
def list_attendance():
    try:
        day = date.fromisoformat(request.args.get("date") or now_local().date().isoformat())
    except ValueError:
        return jsonify(ok=False, error="Invalid date"), 400
    q = (db.session.query(Attendance, Student).join(Student, Attendance.student_id == Student.id)
         .filter(Attendance.institution_id == g.institution_id, Attendance.meal_date == day))
    if request.args.get("meal") in MEALS:
        q = q.filter(Attendance.meal_type == request.args["meal"])
    rows = q.order_by(Attendance.scanned_at.desc()).all()
    counts = {"total": len(rows), "veg": sum(a.choice == "veg" for a, _ in rows),
              "nonveg": sum(a.choice == "nonveg" for a, _ in rows)}
    return jsonify(date=day.isoformat(), counts=counts, records=[entry(a, s) for a, s in rows])


@bp.post("/api/attendance/manual")
@role_required("owner")
def manual():
    data = body()
    today = now_local().date()
    try:
        day = date.fromisoformat(data.get("date") or today.isoformat())
    except ValueError:
        return jsonify(ok=False, error="Invalid date"), 400
    if not today - timedelta(days=7) <= day <= today:
        return jsonify(ok=False, error="Date must be within the last 7 days"), 400
    if data.get("meal") not in MEALS or data.get("choice") not in ("veg", "nonveg"):
        return jsonify(ok=False, error="Choose a meal and Veg or Non-veg"), 400
    student = tenant_query(Student).filter_by(roll_no=str(data.get("roll_no") or "").strip().upper(), active=True).first()
    if not student:
        return jsonify(ok=False, error="No active student with this roll number in your college"), 404
    record = Attendance(institution_id=g.institution_id, student_id=student.id, meal_date=day,
                        meal_type=data["meal"], choice=data["choice"], source="manual")
    try:
        db.session.add(record)
        audit("attendance_manual", g.institution_id, target=f"{student.roll_no} {day} {data['meal']}", user=current_user.id)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return jsonify(ok=False, error="This student is already marked for that meal"), 409
    return jsonify(ok=True)


@bp.delete("/api/attendance/<int:record_id>")
@role_required("owner")
def undo(record_id):
    record = tenant_query(Attendance).filter_by(id=record_id).first_or_404()
    audit("attendance_deleted", g.institution_id, target=f"{record.student_id} {record.meal_date} {record.meal_type}", user=current_user.id)
    db.session.delete(record)
    db.session.commit()
    return jsonify(ok=True)
