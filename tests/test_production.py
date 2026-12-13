import os

import pytest

from smartmess.db import db
from smartmess.models import AuditLog, Institution
from test_auth import login
from test_students import PW, activate, add, find, world  # noqa: F401  (world is a fixture)

pytestmark = pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set")
NEW = "Brand#New12345"


def change(c, current=PW, new=NEW, confirm=None):
    return c.post("/api/auth/password", json={"current_password": current, "new_password": new, "confirm": new if confirm is None else confirm})


# ---------- health check ----------
def test_health_check_is_public_and_tells_nothing(world):
    app, _, _ = world
    r = app.test_client().get("/healthz")
    assert r.status_code == 200 and r.get_json() == {"status": "ok"} and "no-store" in r.headers["Cache-Control"]


def test_health_check_fails_when_the_database_is_down(world, monkeypatch):
    app, _, _ = world

    def down(*args, **kw):
        raise RuntimeError("connection to postgresql://user:secret@db failed")
    monkeypatch.setattr(db.session, "execute", down)
    r = app.test_client().get("/healthz")
    assert r.status_code == 503 and r.get_json() == {"status": "unavailable"} and "secret" not in r.get_data(as_text=True)


# ---------- password change ----------
def test_owner_changes_password_other_devices_are_signed_out(world):
    app, a, _ = world
    other_device = app.test_client()
    assert login(other_device, "ravi", PW).status_code == 200
    r = change(a)
    assert r.status_code == 200
    assert a.get("/api/students").status_code == 200                      # this device stays signed in
    assert other_device.get("/api/students").status_code == 401           # the other one is out
    assert login(app.test_client(), "ravi", PW).status_code == 401 and login(app.test_client(), "ravi", NEW).status_code == 200
    with app.app_context():
        assert AuditLog.query.filter_by(action="password_changed").count() == 1


@pytest.mark.parametrize("kw,field", [({"current": "wrong"}, "current_password"), ({"new": "short1", "confirm": "short1"}, "new_password"),
                                      ({"new": "alllettersnodigits", "confirm": "alllettersnodigits"}, "new_password"),
                                      ({"new": PW, "confirm": PW}, "new_password"), ({"confirm": "different#Pass1"}, "confirm")])
def test_password_change_rules(world, kw, field):
    app, a, _ = world
    r = change(a, **kw)
    assert r.status_code == 400 and field in r.get_json()["errors"]
    assert login(app.test_client(), "ravi", PW).status_code == 200        # nothing changed


def test_students_change_their_password_too(world):
    app, a, _ = world
    add(a)
    s, _, _ = activate(app, a)
    s.post("/api/auth/student/login", json={"affiliation_id": "ABC-123", "roll_no": "21CS001", "password": PW})
    assert change(s).status_code == 200 and s.get("/api/student/me").status_code == 200
    again = app.test_client()
    assert again.post("/api/auth/student/login", json={"affiliation_id": "ABC-123", "roll_no": "21CS001", "password": NEW}).status_code == 200


def test_password_change_needs_login_and_is_limited(tmp_path):
    from test_auth import make, register, approve_all
    from test_security import cleanup
    app = make(tmp_path, RATELIMIT_ENABLED=True)
    try:
        c = app.test_client()
        assert change(c).status_code == 401
        register(c)
        approve_all(app)
        login(c, "ravi", PW)
        codes = [change(c, current=f"wrong{n}").status_code for n in range(6)]
        assert codes[:5] == [400] * 5 and codes[5] == 429                 # guessing the current password is stopped
    finally:
        cleanup(app)


# ---------- profile ----------
def test_owner_profile_view_and_edit(world):
    app, a, b = world
    d = a.get("/api/profile").get_json()
    assert d["college"]["official_name"] == "ABC Engineering College" and d["college"]["affiliation_id"] == "ABC-123" and d["owner"]["username"] == "ravi"
    r = a.put("/api/profile", json={"full_name": "Ravi Kumar", "mobile": "98765 43211", "email": "hacker@x.io", "institution_id": 2,
                                     "affiliation_id": "HACK-1", "official_name": "Hacked College"})
    assert r.status_code == 200 and r.get_json()["owner"]["full_name"] == "Ravi Kumar" and r.get_json()["owner"]["mobile"] == "9876543211"
    d = a.get("/api/profile").get_json()                                   # college and email cannot be changed through the profile
    assert d["college"]["affiliation_id"] == "ABC-123" and d["college"]["official_name"] == "ABC Engineering College" and d["owner"]["email"] == "ravi@abc.edu"
    assert b.get("/api/profile").get_json()["owner"]["full_name"] == "Owner B" or b.get("/api/profile").get_json()["owner"]["username"] == "owner_b"
    with app.app_context():
        assert Institution.query.filter_by(affiliation_id="HACK-1").count() == 0


@pytest.mark.parametrize("change_", [{"full_name": ""}, {"full_name": "x" * 121}, {"mobile": "123"}, {"mobile": ""}])
def test_profile_validation(world, change_):
    _, a, _ = world
    assert a.put("/api/profile", json={"full_name": "Ravi", "mobile": "9876543210", **change_}).status_code == 400


def test_profile_pages_and_access(world):
    app, a, _ = world
    add(a)
    s, _, _ = activate(app, a)
    s.post("/api/auth/student/login", json={"affiliation_id": "ABC-123", "roll_no": "21CS001", "password": PW})
    assert a.get("/profile").status_code == 200 and s.get("/profile").status_code == 302 and a.get("/profile.js").status_code == 200
    assert s.get("/api/profile").status_code == 403 and app.test_client().get("/api/profile").status_code == 401
    assert "Change password" in s.get("/student").get_data(as_text=True)
