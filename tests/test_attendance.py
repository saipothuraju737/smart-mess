import os
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest
from flask_migrate import downgrade

from smartmess.db import db
from smartmess.models import Attendance, ScanLog
from test_auth import approve_all, login, make, register
from test_students import PW, S1, activate, add, find, world  # noqa: F401  (world is a fixture)

pytestmark = pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set")
IST = ZoneInfo("Asia/Kolkata")


def at(monkeypatch, hour, minute=0, day=12):
    monkeypatch.setattr("smartmess.attendance.now_local", lambda: datetime(2026, 12, day, hour, minute, tzinfo=IST))


def make_qr(owner):
    return owner.post("/api/qr").get_json()["url"].split("#t=")[1]


def student_client(app, owner, aff="ABC-123", roll="21CS001"):
    add(owner, roll_no=roll, name=f"Student {roll}")
    c, r, _ = activate(app, owner, roll=roll, aff=aff)
    assert r.status_code == 200
    c.post("/api/auth/student/login", json={"affiliation_id": aff, "roll_no": roll, "password": PW})
    return c


def scan(c, token, choice="veg"):
    return c.post("/api/attendance/scan", json={"token": token, "choice": choice})


def logs(app):
    with app.app_context():
        return sorted(r for (r,) in db.session.query(ScanLog.result))


def test_qr_generate_and_regenerate_revokes_old(world):
    _, a, _ = world
    assert a.get("/api/qr").get_json()["active"] is False
    r = a.post("/api/qr").get_json()
    assert r["image"].startswith("data:image/png;base64,") and "/scan#t=" in r["url"]
    first = r["url"].split("#t=")[1]
    assert a.get("/api/qr").get_json()["active"] is True
    make_qr(a)
    app, _, _ = world
    s = student_client(app, a)
    assert scan(s, first).status_code == 400  # old code no longer works


def test_valid_scan_then_duplicate(world, monkeypatch):
    app, a, _ = world
    token, s = make_qr(a), None
    s = student_client(app, a)
    at(monkeypatch, 13)
    r = scan(s, token, "nonveg")
    body = r.get_json()
    assert r.status_code == 200 and body["meal"] == "lunch" and body["date"] == "2026-12-12" and body["name"] == "Student 21CS001"
    assert scan(s, token).status_code == 409
    with app.app_context():
        assert Attendance.query.count() == 1
    assert logs(app) == ["duplicate", "ok"]
    assert s.get("/api/student/attendance").get_json()["records"][0]["choice"] == "nonveg"


def test_outside_meal_window(world, monkeypatch):
    app, a, _ = world
    token = make_qr(a)
    s = student_client(app, a)
    at(monkeypatch, 16)
    assert scan(s, token).status_code == 400
    with app.app_context():
        assert Attendance.query.count() == 0
    assert logs(app) == ["outside_window"]


def test_wrong_college_and_invalid_qr(world, monkeypatch):
    app, a, b = world
    token_b = make_qr(b)
    s = student_client(app, a)
    at(monkeypatch, 13)
    r = scan(s, token_b)
    assert r.status_code == 400 and r.get_json() == scan(s, "x" * 43).get_json()  # same answer: no hint it exists
    assert scan(s, "").status_code == 400
    with app.app_context():
        assert Attendance.query.count() == 0
    assert logs(app) == ["invalid_qr", "invalid_qr", "wrong_college"]


def test_revoked_qr_and_bad_choice(world, monkeypatch):
    app, a, _ = world
    token = make_qr(a)
    s = student_client(app, a)
    at(monkeypatch, 8)
    assert scan(s, token, "meat").status_code == 400
    a.post("/api/qr/revoke")
    assert scan(s, token).status_code == 400


def test_access_rules(world, monkeypatch):
    app, a, _ = world
    token = make_qr(a)
    at(monkeypatch, 13)
    assert app.test_client().post("/api/attendance/scan", json={"token": token, "choice": "veg"}).status_code == 401
    assert scan(a, token).status_code == 403  # owners cannot scan as students
    s = student_client(app, a)
    for call in (lambda: s.post("/api/qr"), lambda: s.get("/api/attendance"), lambda: s.post("/api/attendance/manual", json={}),
                 lambda: s.put("/api/attendance/windows", json={})):
        assert call().status_code == 403
    assert app.test_client().get("/scan").status_code == 200 and a.get("/attendance").status_code == 200


def test_manual_attendance_list_and_undo(world, monkeypatch):
    app, a, b = world
    at(monkeypatch, 13)
    add(a)
    add(b, name="B Student", roll_no="B1")
    ok = {"roll_no": "21cs001", "meal": "lunch", "choice": "veg"}
    assert a.post("/api/attendance/manual", json=ok).status_code == 200
    assert a.post("/api/attendance/manual", json=ok).status_code == 409
    assert a.post("/api/attendance/manual", json={**ok, "roll_no": "NOPE"}).status_code == 404
    assert a.post("/api/attendance/manual", json={**ok, "meal": "dinner", "date": "2026-12-13"}).status_code == 400  # future
    assert a.post("/api/attendance/manual", json={**ok, "meal": "dinner", "date": "2026-11-01"}).status_code == 400  # too old
    assert a.post("/api/attendance/manual", json={**ok, "meal": "dinner", "choice": "x"}).status_code == 400
    listing = a.get("/api/attendance?date=2026-12-12").get_json()
    assert listing["counts"] == {"total": 1, "veg": 1, "nonveg": 0} and listing["records"][0]["source"] == "manual"
    assert b.get("/api/attendance?date=2026-12-12").get_json()["counts"]["total"] == 0
    rid = listing["records"][0]["id"]
    assert b.delete(f"/api/attendance/{rid}").status_code == 404  # another college cannot remove it
    assert a.delete(f"/api/attendance/{rid}").status_code == 200
    assert a.get("/api/attendance?date=2026-12-12").get_json()["counts"]["total"] == 0
    assert b.post("/api/attendance/manual", json=ok).status_code == 404  # roll no belongs to College A


def test_manual_and_qr_cannot_double_count(world, monkeypatch):
    app, a, _ = world
    token = make_qr(a)
    s = student_client(app, a)
    at(monkeypatch, 13)
    assert a.post("/api/attendance/manual", json={"roll_no": "21CS001", "meal": "lunch", "choice": "veg"}).status_code == 200
    assert scan(s, token).status_code == 409


def test_meal_windows(world, monkeypatch):
    app, a, _ = world
    w = a.get("/api/attendance/windows").get_json()
    assert w["lunch"] == ["12:00", "15:00"]
    assert a.put("/api/attendance/windows", json={**w, "lunch": ["15:00", "12:00"]}).status_code == 400
    assert a.put("/api/attendance/windows", json={**w, "lunch": ["09:30", "12:30"]}).status_code == 400  # overlaps breakfast
    assert a.put("/api/attendance/windows", json={**w, "lunch": ["16:00", "17:00"]}).status_code == 200
    token = make_qr(a)
    s = student_client(app, a)
    at(monkeypatch, 13)
    assert scan(s, token).status_code == 400
    at(monkeypatch, 16, 30)
    assert scan(s, token).get_json()["meal"] == "lunch"


def test_scan_rate_limit(tmp_path, monkeypatch):
    app = make(tmp_path, RATELIMIT_ENABLED=True)
    try:
        a = app.test_client()
        register(a)
        approve_all(app)
        login(a, "ravi", PW)
        s = student_client(app, a)
        codes = [scan(s, "x" * 43).status_code for _ in range(21)]
        assert codes[-1] == 429 and set(codes[:20]) == {400}
    finally:
        with app.app_context():
            db.session.remove()
            downgrade(revision="base")
