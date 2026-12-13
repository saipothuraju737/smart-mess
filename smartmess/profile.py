import re

from flask import g, jsonify
from flask_login import current_user

from .auth import audit, role_required
from .db import db
from .models import Institution, User
from .security import body
from .students import page
from flask import Blueprint

bp = Blueprint("profile", __name__)


@bp.get("/profile")
def profile_page():
    return page("profile.html", "owner", "/login")


def show():
    college, owner = db.session.get(Institution, g.institution_id), db.session.get(User, current_user.id)
    return {"college": {"name": college.name, "official_name": college.official_name, "affiliation_id": college.affiliation_id,
                        "status": college.status, "capacity": college.capacity, "safety_margin": college.safety_margin},
            "owner": {"full_name": owner.full_name, "username": owner.username, "email": owner.email, "mobile": owner.mobile}}


@bp.get("/api/profile")
@role_required("owner")
def get_profile():
    return jsonify(show())


@bp.put("/api/profile")
@role_required("owner")
def update_profile():
    data = body()
    name = str(data.get("full_name") or "").strip()
    mobile = re.sub(r"[\s-]", "", str(data.get("mobile") or ""))
    errors = {}
    if not 2 <= len(name) <= 120:
        errors["full_name"] = "Enter your name (2-120 characters)"
    if not re.fullmatch(r"(\+91)?[6-9]\d{9}", mobile):
        errors["mobile"] = "Enter a valid 10-digit Indian mobile number"
    if errors:
        return jsonify(ok=False, errors=errors), 400
    owner = db.session.get(User, current_user.id)       # only these two fields can change; the college and email cannot
    owner.full_name, owner.mobile = name, mobile
    audit("profile_updated", g.institution_id, user=owner.id)
    db.session.commit()
    return jsonify(ok=True, **show())
