import re
from functools import wraps

import click
from flask.cli import with_appcontext
from flask import Blueprint, session, current_app, g, jsonify, redirect, render_template, request
from flask_login import LoginManager, current_user, login_required, login_user, logout_user
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_wtf.csrf import CSRFProtect, generate_csrf
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

from .security import body, log
from .db import db
from .models import AuditLog, Institution, Student, User

bp = Blueprint("auth", __name__)
login_manager = LoginManager()
csrf = CSRFProtect()
limiter = Limiter(get_remote_address, default_limits=[])
DUMMY_HASH = generate_password_hash("not-a-real-password")


def init_auth(app):
    login_manager.init_app(app)
    csrf.init_app(app)
    limiter.init_app(app)
    app.register_blueprint(bp)
    app.cli.add_command(create_admin)
    app.cli.add_command(reset_password)


@login_manager.user_loader
def load_user(user_id):
    uid, _, fingerprint = str(user_id).partition(":")
    user = db.session.get(User, int(uid)) if uid.isdigit() else None
    if user and user.get_id() != f"{uid}:{fingerprint}":
        return None
    if not user or (user.role != "admin" and user.institution.status != "active"):
        return None
    if user.role == "student":
        student = Student.query.filter_by(user_id=user.id).first()
        return user if student and student.active else None
    return user


@login_manager.unauthorized_handler
def unauthorized():
    if request.path.startswith("/api/"):
        return jsonify(ok=False, error="Please log in"), 401
    return redirect("/login")


def role_required(role):
    def wrap(view):
        @wraps(view)
        @login_required
        def inner(*args, **kwargs):
            if current_user.role != role:
                return jsonify(ok=False, error="Not allowed"), 403
            # Tenant comes from the server session, never from the request.
            g.institution_id = current_user.institution_id
            return view(*args, **kwargs)
        return inner
    return wrap


def tenant_query(model):
    """Every query on college data must start here."""
    return model.query.filter_by(institution_id=g.institution_id)


def audit(action, institution_id, target=None, user=None, admin=None):
    db.session.add(AuditLog(institution_id=institution_id, action=action, target=target,
                            user_id=user, admin_id=admin))


def normalize_name(text):
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", text.lower())).strip()


def weak_password(pw):
    ok = 10 <= len(pw) <= 128 and re.search(r"[A-Za-z]", pw) and re.search(r"\d", pw)
    return None if ok else "At least 10 characters with letters and digits"


def clean(data):
    f = {k: str(data.get(k) or "").strip() for k in
         ["mess_name", "official_name", "affiliation_id", "owner_name", "email", "mobile",
          "username", "password", "confirm", "capacity"]}
    f["affiliation_id"] = re.sub(r"\s+", "", f["affiliation_id"]).upper()
    f["email"] = f["email"].lower()
    f["mobile"] = re.sub(r"[\s-]", "", f["mobile"])
    problems = {}
    for key in ["mess_name", "official_name", "owner_name"]:
        if not 2 <= len(f[key]) <= 150:
            problems[key] = "Required (2-150 characters)"
    if not re.fullmatch(r"[A-Z0-9/_-]{3,40}", f["affiliation_id"]):
        problems["affiliation_id"] = "Use 3-40 letters, digits, - or /"
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]{2,}", f["email"]) or len(f["email"]) > 254:
        problems["email"] = "Enter a valid email"
    if not re.fullmatch(r"(\+91)?[6-9]\d{9}", f["mobile"]):
        problems["mobile"] = "Enter a valid 10-digit Indian mobile number"
    if not re.fullmatch(r"[a-z0-9_.]{4,30}", f["username"].lower()):
        problems["username"] = "4-30 letters, digits, _ or ."
    f["username"] = f["username"].lower()
    if weak_password(f["password"]):
        problems["password"] = weak_password(f["password"])
    pw = f["password"]
    if pw != f["confirm"]:
        problems["confirm"] = "Passwords do not match"
    if not (f["capacity"].isdigit() and 1 <= int(f["capacity"]) <= 20000):
        problems["capacity"] = "Enter the number of hostel students (1-20000)"
    return f, problems


@bp.get("/register")
def register_page():
    return render_template("register.html")


@bp.get("/login")
def login_page():
    return render_template("login.html")


@bp.get("/admin")
def admin_page():
    return render_template("admin.html") if current_user.is_authenticated and current_user.role == "admin" else redirect("/login")


@bp.get("/api/csrf")
def token():
    return jsonify(token=generate_csrf())


@bp.get("/api/me")
def me():
    if not current_user.is_authenticated:
        return jsonify(user=None)
    return jsonify(user={"name": current_user.full_name, "role": current_user.role})


@bp.post("/api/auth/register")
@limiter.limit("5 per hour")
def register():
    f, problems = clean(body())
    if problems:
        return jsonify(ok=False, errors=problems), 400
    try:
        college = Institution(name=f["mess_name"], official_name=f["official_name"],
                              normalized_name=normalize_name(f["official_name"]),
                              affiliation_id=f["affiliation_id"], capacity=int(f["capacity"]))
        db.session.add(college)
        db.session.flush()
        owner = User(institution_id=college.id, full_name=f["owner_name"], email=f["email"],
                     username=f["username"], mobile=f["mobile"], role="owner",
                     password_hash=generate_password_hash(f["password"]))
        db.session.add(owner)
        db.session.flush()
        audit("college_registered", college.id, user=owner.id)
        db.session.commit()
    except IntegrityError as exc:
        db.session.rollback()
        name = getattr(getattr(exc.orig, "diag", None), "constraint_name", "") or ""
        if "institutions" in name:
            msg = "This college is already registered. Please log in, or contact the existing mess owner."
            return jsonify(ok=False, errors={"official_name": msg}), 409
        field = "email" if "email" in name else "username"
        return jsonify(ok=False, errors={field: f"This {field} is already in use"}), 409
    return jsonify(ok=True, message="Registered. An administrator must approve your college before you can log in.")


@bp.post("/api/auth/login")
@limiter.limit("10 per minute")
@limiter.limit("10 per hour", key_func=lambda: "acct-" + str(body().get("username", "")).strip().lower()[:80])
def login():
    data = body()
    ident, password = str(data.get("username") or "").strip().lower(), str(data.get("password") or "")
    user = User.query.filter((User.username == ident) | (User.email == ident)).first()
    ok = check_password_hash(user.password_hash if user else DUMMY_HASH, password)
    if not (user and ok) or user.role == "student":
        log.warning("failed login for %r from %s", ident[:40], request.remote_addr)
        if user and user.institution_id and user.role != "student":
            audit("login_failed", user.institution_id, user=user.id)
            db.session.commit()
        return jsonify(ok=False, error="Incorrect username or password"), 401
    if user.role != "admin" and user.institution.status != "active":
        text = "Your college is awaiting approval" if user.institution.status == "pending" else "This account is suspended"
        return jsonify(ok=False, error=text), 403
    login_user(user)
    session.permanent = True
    if user.role != "admin":
        audit("login", user.institution_id, user=user.id)
        db.session.commit()
    return jsonify(ok=True, role=user.role)


@bp.post("/api/auth/password")
@login_required
@limiter.limit("5 per 15 minutes", key_func=lambda: f"pw-{current_user.get_id()}")
def change_password():
    data = body()
    current, new = str(data.get("current_password") or ""), str(data.get("new_password") or "")
    if not check_password_hash(current_user.password_hash, current):
        return jsonify(ok=False, errors={"current_password": "Your current password is not correct"}), 400  # nosec B105 - an error message for the user, not a credential
    if problem := weak_password(new):
        return jsonify(ok=False, errors={"new_password": problem}), 400
    if new == current:
        return jsonify(ok=False, errors={"new_password": "Choose a password different from the current one"}), 400  # nosec B105 - an error message for the user, not a credential
    if new != data.get("confirm"):
        return jsonify(ok=False, errors={"confirm": "Passwords do not match"}), 400
    user = db.session.get(User, current_user.id)
    user.password_hash = generate_password_hash(new)
    if user.institution_id:
        audit("password_changed", user.institution_id, user=user.id)
    db.session.commit()
    login_user(user)          # other devices are signed out (the session id contains a password fingerprint); this one stays in
    session.permanent = True
    return jsonify(ok=True)


@bp.post("/api/auth/logout")
@login_required
def logout():
    logout_user()
    return jsonify(ok=True)


@bp.get("/api/admin/institutions")
@role_required("admin")
def institutions():
    rows = Institution.query.order_by(Institution.id.desc()).all()
    return jsonify([{"id": r.id, "name": r.official_name, "mess": r.name, "affiliation_id": r.affiliation_id,
                     "status": r.status} for r in rows])


@bp.post("/api/admin/institutions/<int:inst_id>/<action>")
@role_required("admin")
def review(inst_id, action):
    status = {"approve": "active", "suspend": "suspended"}.get(action)
    college = db.session.get(Institution, inst_id)
    if not status or not college:
        return jsonify(ok=False, error="Not found"), 404
    college.status = status
    audit(f"college_{action}d", college.id, target=str(college.id), admin=current_user.id)
    db.session.commit()
    return jsonify(ok=True, status=status)


@click.command("create-admin")
@with_appcontext
@click.option("--username", prompt=True)
@click.option("--email", prompt=True)
@click.password_option()
def create_admin(username, email, password):
    """Create a platform administrator."""
    if problem := weak_password(password):
        raise click.UsageError(problem)
    db.session.add(User(role="admin", full_name="Administrator", username=username.lower(),
                        email=email.lower(), password_hash=generate_password_hash(password)))
    db.session.commit()
    click.echo("Administrator created")


@click.command("reset-password")
@with_appcontext
@click.option("--username", prompt=True)
@click.password_option()
def reset_password(username, password):
    """Set a new password for an owner or administrator who has forgotten theirs (their old sessions end)."""
    if problem := weak_password(password):
        raise click.UsageError(problem)
    user = User.query.filter_by(username=username.strip().lower()).first()
    if not user or user.role == "student":
        raise click.UsageError("No owner or administrator has that username")
    user.password_hash = generate_password_hash(password)
    if user.institution_id:
        audit("password_reset_by_operator", user.institution_id, user=user.id)
    db.session.commit()
    click.echo("Password changed")
