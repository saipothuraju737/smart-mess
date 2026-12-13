import os
import shutil
import time
from datetime import timedelta

import pytest
from flask import g
from flask_migrate import downgrade, upgrade
from werkzeug.security import generate_password_hash

from smartmess import DEFAULT_CSV, create_app
from smartmess.auth import tenant_query
from smartmess.db import db
from smartmess.models import Institution, Student, User

URL = os.getenv("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")
BASE = {"SECRET_KEY": "test", "SESSION_COOKIE_SECURE": False, "WTF_CSRF_ENABLED": False,
        "RATELIMIT_ENABLED": False}
REG = dict(mess_name="Main Mess", official_name="ABC Engineering College", affiliation_id="abc-123",
           owner_name="Ravi", email="ravi@abc.edu", mobile="9876543210", username="ravi",
           password="Strong#Pass123", confirm="Strong#Pass123", capacity="400")


def make(tmp_path, **extra):
    shutil.copy(DEFAULT_CSV, tmp_path / "log.csv")
    app = create_app(tmp_path / "log.csv", database_url=URL, config={**BASE, **extra})
    with app.app_context():
        upgrade()
        db.session.add(User(role="admin", full_name="Admin", username="root", email="root@x.io",
                            password_hash=generate_password_hash("Admin#Pass123")))
        db.session.commit()
    return app


@pytest.fixture
def app(tmp_path):
    app = make(tmp_path)
    yield app
    with app.app_context():
        db.session.remove()
        downgrade(revision="base")


def register(c, **change):
    return c.post("/api/auth/register", json={**REG, **change})


def login(c, user, pw):
    return c.post("/api/auth/login", json={"username": user, "password": pw})


def approve_all(app):
    with app.app_context():
        Institution.query.update({"status": "active"})
        db.session.commit()


def test_register_pending_then_approved(app):
    c = app.test_client()
    assert register(c).status_code == 200
    assert login(c, "ravi", "Strong#Pass123").status_code == 403  # pending
    admin = app.test_client()
    assert login(admin, "root", "Admin#Pass123").status_code == 200
    iid = admin.get("/api/admin/institutions").get_json()[0]["id"]
    assert admin.post(f"/api/admin/institutions/{iid}/approve").status_code == 200
    assert login(c, "ravi", "Strong#Pass123").status_code == 200
    assert c.get("/api/me").get_json()["user"]["role"] == "owner"
    c.post("/api/auth/logout")
    assert c.get("/api/me").get_json()["user"] is None


@pytest.mark.parametrize("change", [
    {"official_name": "abc engineering   COLLEGE"}, {"official_name": "A.B.C. Engineering College!"},
    {"affiliation_id": "ABC-123", "official_name": "Other"},
    {"official_name": "Other", "affiliation_id": "x-9", "email": "RAVI@abc.edu"}])
def test_duplicate_college_or_email(app, change):
    c = app.test_client()
    assert register(c).status_code == 200
    assert register(c, username="second", **change).status_code == 409


@pytest.mark.parametrize("change", [{"email": "bad"}, {"password": "short1", "confirm": "short1"},
    {"password": "onlyletterslong", "confirm": "onlyletterslong"}, {"confirm": "different123"},
    {"affiliation_id": "!!"}, {"mobile": "123"}, {"capacity": "0"}])
def test_invalid_registration(app, change):
    assert register(app.test_client(), **change).status_code == 400


def test_login_errors_do_not_leak(app):
    c = app.test_client()
    register(c)
    approve_all(app)
    wrong, unknown = login(c, "ravi", "nope"), login(c, "nobody", "nope")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.get_json() == unknown.get_json()


def test_access_control(app, tmp_path):
    c = app.test_client()
    register(c)
    approve_all(app)
    assert c.get("/api/admin/institutions").status_code == 401
    assert c.post("/api/log", json={}).status_code == 401
    login(c, "ravi", "Strong#Pass123")
    assert c.get("/api/admin/institutions").status_code == 403
    assert c.post("/api/admin/institutions/1/approve").status_code == 403
    assert c.post("/api/log", json={}).status_code == 401  # demo data is admin only
    assert c.get("/admin").status_code == 302


def test_tenant_query_only_returns_own_college(app):
    with app.app_context():
        a, b = (Institution(name=n, official_name=n, normalized_name=n, affiliation_id=n, capacity=9)
                for n in "ab")
        db.session.add_all([a, b])
        db.session.flush()
        db.session.add_all([Student(institution_id=a.id, name="A1", roll_no="1"),
                            Student(institution_id=b.id, name="B1", roll_no="1")])
        db.session.commit()
        with app.test_request_context():
            g.institution_id = a.id
            assert [s.name for s in tenant_query(Student).all()] == ["A1"]


def test_audit_trail(app):
    c = app.test_client()
    register(c)
    with app.app_context():
        from smartmess.models import AuditLog
        assert AuditLog.query.filter_by(action="college_registered").count() == 1


def test_csrf_is_enforced(tmp_path):
    app = make(tmp_path, WTF_CSRF_ENABLED=True)
    try:
        assert app.test_client().post("/api/auth/login", json={}).status_code == 400
    finally:
        with app.app_context():
            db.session.remove()
            downgrade(revision="base")


def test_login_rate_limit(tmp_path):
    app = make(tmp_path, RATELIMIT_ENABLED=True)
    try:
        c = app.test_client()
        codes = [login(c, "x", "y").status_code for _ in range(11)]
        assert codes[-1] == 429 and 429 not in codes[:10]
    finally:
        with app.app_context():
            db.session.remove()
            downgrade(revision="base")


def test_session_expires(tmp_path):
    app = make(tmp_path, PERMANENT_SESSION_LIFETIME=timedelta(seconds=1))
    try:
        c = app.test_client()
        assert login(c, "root", "Admin#Pass123").status_code == 200
        time.sleep(2)
        assert c.get("/api/me").get_json()["user"] is None
    finally:
        with app.app_context():
            db.session.remove()
            downgrade(revision="base")
