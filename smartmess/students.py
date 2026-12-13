import csv
import io
import zipfile
from itertools import islice
import re
import secrets
from datetime import datetime, timedelta, timezone

from flask import Blueprint, current_app, g, jsonify, redirect, render_template, request, session
from flask_login import current_user, login_user
from openpyxl import load_workbook
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

from .security import body
from .auth import DUMMY_HASH, audit, limiter, role_required, tenant_query, weak_password
from .db import db
from .models import Attendance, Institution, Student, User

bp = Blueprint("students", __name__)
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
MAX_ROWS = 5000
MAX_UNZIPPED = 30_000_000   # a spreadsheet that expands to more than this is refused
MAX_CODE_TRIES = 5
ALIASES = {"name": "name", "studentname": "name", "rollnumber": "roll_no", "rollno": "roll_no",
           "roll": "roll_no", "department": "department", "dept": "department", "year": "year",
           "academicyear": "year", "email": "email", "mobile": "mobile", "mobilenumber": "mobile",
           "phone": "mobile"}


def clean_student(data):
    f = {k: str(data.get(k) if data.get(k) is not None else "").strip()
         for k in ["name", "roll_no", "department", "year", "email", "mobile"]}
    f["roll_no"] = f["roll_no"].upper()
    f["email"] = f["email"].lower()
    f["mobile"] = re.sub(r"[\s-]", "", f["mobile"])
    if f["year"].endswith(".0"):  # Excel stores numbers as floats
        f["year"] = f["year"][:-2]
    bad = {}
    if not 2 <= len(f["name"]) <= 120:
        bad["name"] = "Name is required (2-120 characters)"
    if not re.fullmatch(r"[A-Z0-9/_.-]{1,40}", f["roll_no"]):
        bad["roll_no"] = "Roll number: letters, digits, - _ . / only"
    if len(f["department"]) > 80:
        bad["department"] = "Too long"
    if f["year"] and not (f["year"].isdigit() and 1 <= int(f["year"]) <= 8):
        bad["year"] = "Year must be 1-8"
    if f["email"] and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]{2,}", f["email"]):
        bad["email"] = "Invalid email"
    if f["mobile"] and not re.fullmatch(r"(\+91)?[6-9]\d{9}", f["mobile"]):
        bad["mobile"] = "Invalid mobile number"
    return f, bad


def issue_code(student):
    code = "".join(secrets.choice(ALPHABET) for _ in range(8))
    student.activation_hash = generate_password_hash(code)
    student.activation_expires = datetime.now(timezone.utc) + timedelta(days=7)
    student.activation_failures = 0
    return code


def present(s):
    return {"id": s.id, "name": s.name, "roll_no": s.roll_no, "department": s.department,
            "year": s.year, "email": s.email, "mobile": s.mobile, "active": s.active,
            "activated": s.user_id is not None}


def apply(student, f):
    student.name, student.roll_no = f["name"], f["roll_no"]
    student.department, student.email, student.mobile = f["department"] or None, f["email"] or None, f["mobile"] or None
    student.year = int(f["year"]) if f["year"] else None


def mine(student_id):
    return tenant_query(Student).filter_by(id=student_id).first_or_404()


def dup_error():
    return jsonify(ok=False, errors={"roll_no": "This roll number already exists in your college"}), 409


# ---------- pages ----------
def page(template, role, login_url):
    if current_user.is_authenticated and current_user.role == role:
        return render_template(template)
    return redirect(login_url)


@bp.get("/students")
def students_page():
    return page("students.html", "owner", "/login")


@bp.get("/student")
def student_page():
    return page("student_home.html", "student", "/student/login")


@bp.get("/student/login")
def student_login_page():
    return render_template("student_login.html")


@bp.get("/student/activate")
def student_activate_page():
    return render_template("student_activate.html")


# ---------- owner API ----------
@bp.get("/api/students")
@role_required("owner")
def list_students():
    q = tenant_query(Student)
    if text := request.args.get("q", "").strip():
        q = q.filter(Student.name.icontains(text, autoescape=True) | Student.roll_no.icontains(text, autoescape=True))
    if dept := request.args.get("department"):
        q = q.filter_by(department=dept)
    if (year := request.args.get("year", "")).isdigit():
        q = q.filter_by(year=int(year))
    if status := {"active": True, "inactive": False}.get(request.args.get("status")):
        q = q.filter_by(active=status)
    elif request.args.get("status") == "inactive":
        q = q.filter_by(active=False)
    rows = q.order_by(Student.roll_no).limit(500).all()
    depts = [d for (d,) in db.session.query(Student.department).filter_by(institution_id=g.institution_id)
             .filter(Student.department.isnot(None)).distinct().order_by(Student.department)]
    return jsonify(students=[present(s) for s in rows], departments=depts)


@bp.post("/api/students")
@role_required("owner")
def create_student():
    f, bad = clean_student(body())
    if bad:
        return jsonify(ok=False, errors=bad), 400
    student = Student(institution_id=g.institution_id)
    apply(student, f)
    try:
        db.session.add(student)
        db.session.flush()
        code = issue_code(student)
        audit("student_created", g.institution_id, target=str(student.id), user=current_user.id)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return dup_error()
    return jsonify(ok=True, student=present(student), code=code)


@bp.put("/api/students/<int:student_id>")
@role_required("owner")
def edit_student(student_id):
    student = mine(student_id)
    f, bad = clean_student(body())
    if bad:
        return jsonify(ok=False, errors=bad), 400
    try:
        apply(student, f)
        audit("student_edited", g.institution_id, target=str(student.id), user=current_user.id)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return dup_error()
    return jsonify(ok=True, student=present(student))


@bp.post("/api/students/<int:student_id>/<action>")
@role_required("owner")
def student_action(student_id, action):
    student = mine(student_id)
    if action not in ("activate", "deactivate", "code"):
        return jsonify(ok=False, error="Not found"), 404
    code = None
    if action == "code":
        code = issue_code(student)
    else:
        student.active = action == "activate"
    audit(f"student_{action}", g.institution_id, target=str(student.id), user=current_user.id)
    db.session.commit()
    return jsonify(ok=True, student=present(student), code=code)


@bp.get("/api/students/<int:student_id>/attendance")
@role_required("owner")
def student_history(student_id):
    student = mine(student_id)
    rows = tenant_query(Attendance).filter_by(student_id=student.id).order_by(Attendance.meal_date.desc()).limit(200).all()
    return jsonify(student=student.name, records=[history_row(a) for a in rows])


def history_row(a):
    return {"date": a.meal_date.isoformat(), "meal": a.meal_type, "choice": a.choice,
            "source": a.source, "time": a.scanned_at.isoformat()}


def read_rows(upload):
    name = (upload.filename or "").lower()
    if name.endswith(".csv"):
        text = upload.read().decode("utf-8-sig", errors="replace")
        raw = list(islice(csv.reader(io.StringIO(text)), MAX_ROWS + 2))
    elif name.endswith(".xlsx"):
        data = upload.read()
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                if sum(i.file_size for i in archive.infolist()) > MAX_UNZIPPED:
                    raise ValueError("This spreadsheet is too large to import")
        except zipfile.BadZipFile:
            raise ValueError("Could not read this file") from None
        sheet = load_workbook(io.BytesIO(data), read_only=True, data_only=True).worksheets[0]
        raw = [["" if c is None else c for c in r] for r in islice(sheet.iter_rows(values_only=True), MAX_ROWS + 2)]
    else:
        raise ValueError("Upload a .csv or .xlsx file")
    if not raw:
        raise ValueError("The file is empty")
    keys = [ALIASES.get(re.sub(r"[^a-z]", "", str(h).lower())) for h in raw[0]]
    if "name" not in keys or "roll_no" not in keys:
        raise ValueError("The first row must have Name and Roll Number columns")
    body = [dict(zip(keys, r)) for r in raw[1:] if any(str(c).strip() for c in r)]
    if len(body) > MAX_ROWS:
        raise ValueError(f"At most {MAX_ROWS} students per file")
    return body


@bp.post("/api/students/import")
@role_required("owner")
def import_students():
    upload = request.files.get("file")
    if not upload:
        return jsonify(ok=False, error="Choose a file"), 400
    try:
        rows = read_rows(upload)
    except Exception as exc:  # unreadable or malformed file
        msg = str(exc) if isinstance(exc, ValueError) else "Could not read this file"
        return jsonify(ok=False, error=msg), 400
    seen = {r for (r,) in db.session.query(Student.roll_no).filter_by(institution_id=g.institution_id)}
    skipped, created = [], []
    for number, row in enumerate(rows, start=2):
        f, bad = clean_student({k: v for k, v in row.items() if k})
        if not bad and f["roll_no"] in seen:
            bad = {"roll_no": "Duplicate roll number"}
        if bad:
            skipped.append({"row": number, "error": "; ".join(bad.values())})
            continue
        seen.add(f["roll_no"])
        student = Student(institution_id=g.institution_id)
        apply(student, f)
        db.session.add(student)
        created.append((student, issue_code(student)))
    audit("students_imported", g.institution_id, target=str(len(created)), user=current_user.id)
    db.session.commit()
    return jsonify(ok=True, created=len(created), skipped=skipped,
                   codes=[{"name": s.name, "roll_no": s.roll_no, "code": c} for s, c in created])


# ---------- student auth ----------
def find_student(data):
    aff = re.sub(r"\s+", "", str(data.get("affiliation_id") or "")).upper()
    roll = str(data.get("roll_no") or "").strip().upper()
    college = Institution.query.filter_by(affiliation_id=aff).first()
    student = college and Student.query.filter_by(institution_id=college.id, roll_no=roll).first()
    return college, student


@bp.post("/api/auth/student/activate")
@limiter.limit("10 per hour")
def activate():
    data = body()
    college, student = find_student(data)
    stored = student.activation_hash if student else None
    code_ok = check_password_hash(stored or DUMMY_HASH, str(data.get("code") or "").strip().upper()) and stored
    fresh = student and student.activation_expires and student.activation_expires > datetime.now(timezone.utc)
    if not (code_ok and fresh and student.active and college.status == "active"):
        if student and stored and not code_ok:          # too many wrong guesses cancel the code, whatever IP they come from
            student.activation_failures += 1
            if student.activation_failures >= MAX_CODE_TRIES:
                student.activation_hash = student.activation_expires = None
            db.session.commit()
        return jsonify(ok=False, error="Invalid details, or the code is wrong or expired. Ask the mess owner for a new code."), 400
    if weak := weak_password(str(data.get("password") or "")):
        return jsonify(ok=False, errors={"password": weak}), 400
    if data.get("password") != data.get("confirm"):
        return jsonify(ok=False, errors={"confirm": "Passwords do not match"}), 400
    user = db.session.get(User, student.user_id) if student.user_id else None
    if not user:
        user = User(institution_id=college.id, role="student", username=f"{college.affiliation_id}/{student.roll_no}".lower())
        db.session.add(user)
    user.full_name, user.mobile = student.name, student.mobile
    user.password_hash = generate_password_hash(data["password"])
    db.session.flush()
    student.user_id, student.activation_hash, student.activation_expires = user.id, None, None
    student.activation_failures = 0
    audit("student_activated", college.id, user=user.id)
    db.session.commit()
    return jsonify(ok=True, message="Account ready. You can log in now.")


@bp.post("/api/auth/student/login")
@limiter.limit("10 per minute")
@limiter.limit("10 per hour", key_func=lambda: "stu-" + str(body().get("affiliation_id", "")).strip().upper()[:40] + "-" + str(body().get("roll_no", "")).strip().upper()[:40])
def student_login():
    data = body()
    college, student = find_student(data)
    user = db.session.get(User, student.user_id) if student and student.user_id else None
    ok = check_password_hash(user.password_hash if user else DUMMY_HASH, str(data.get("password") or ""))
    if not (user and ok):
        return jsonify(ok=False, error="Incorrect details"), 401
    if not (student.active and college.status == "active"):
        return jsonify(ok=False, error="This account is not active"), 403
    login_user(user)
    session.permanent = True
    audit("login", college.id, user=user.id)
    db.session.commit()
    return jsonify(ok=True, role="student")


# ---------- student API ----------
def own_student():
    return Student.query.filter_by(institution_id=g.institution_id, user_id=current_user.id).first_or_404()


@bp.get("/api/student/me")
@role_required("student")
def student_me():
    s = own_student()
    college = db.session.get(Institution, g.institution_id)
    return jsonify(name=s.name, roll_no=s.roll_no, department=s.department, year=s.year, college=college.official_name)


@bp.get("/api/student/attendance")
@role_required("student")
def student_own_attendance():
    s = own_student()
    rows = tenant_query(Attendance).filter_by(student_id=s.id).order_by(Attendance.meal_date.desc()).limit(200).all()
    return jsonify(records=[history_row(a) for a in rows])
