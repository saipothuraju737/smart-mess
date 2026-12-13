import io
import os
from datetime import date, datetime, timedelta, timezone

import pytest
from flask_migrate import downgrade
from openpyxl import Workbook

from smartmess.db import db
from smartmess.models import Attendance, Institution, Student
from test_auth import REG, approve_all, login, make, register

pytestmark = pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set")
PW = "Strong#Pass123"
S1 = dict(name="Sai Kumar", roll_no="21cs001", department="CSE", year="3")


@pytest.fixture
def world(tmp_path):
    app = make(tmp_path)
    a, b = app.test_client(), app.test_client()
    register(a)
    register(b, mess_name="B Mess", official_name="XYZ Institute", affiliation_id="xyz-9",
             email="o@xyz.edu", username="owner_b")
    approve_all(app)
    login(a, "ravi", PW)
    login(b, "owner_b", PW)
    yield app, a, b
    with app.app_context():
        db.session.remove()
        downgrade(revision="base")


def add(c, **kw):
    return c.post("/api/students", json={**S1, **kw})


def activate(app, owner, roll="21cs001", aff="ABC-123", pw=PW, **kw):
    code = owner.post(f"/api/students/{find(app, aff, roll)}/code").get_json()["code"]
    c = app.test_client()
    r = c.post("/api/auth/student/activate", json={"affiliation_id": aff, "roll_no": roll, "code": code,
                                                    "password": pw, "confirm": pw, **kw})
    return c, r, code


def find(app, aff, roll):
    with app.app_context():
        college = Institution.query.filter_by(affiliation_id=aff).one()
        return Student.query.filter_by(institution_id=college.id, roll_no=roll.upper()).one().id


def test_crud_search_filters(world):
    _, a, _ = world
    r = add(a)
    assert r.status_code == 200 and len(r.get_json()["code"]) == 8
    add(a, name="Priya", roll_no="21EC002", department="ECE", year="2")
    listing = lambda q="": a.get(f"/api/students{q}").get_json()
    assert len(listing()["students"]) == 2 and listing()["departments"] == ["CSE", "ECE"]
    assert [s["name"] for s in listing("?q=priya")["students"]] == ["Priya"]
    assert [s["roll_no"] for s in listing("?department=CSE")["students"]] == ["21CS001"]
    assert [s["name"] for s in listing("?year=2")["students"]] == ["Priya"]
    sid = r.get_json()["student"]["id"]
    assert a.put(f"/api/students/{sid}", json={**S1, "name": "Sai K"}).status_code == 200
    assert a.post(f"/api/students/{sid}/deactivate").status_code == 200
    assert len(listing("?status=inactive")["students"]) == 1 and len(listing("?status=active")["students"]) == 1


def test_roll_unique_per_college_only(world):
    _, a, b = world
    assert add(a).status_code == 200
    assert add(a, roll_no="21CS001").status_code == 409  # case-insensitive
    assert add(b).status_code == 200                     # another college may reuse it


@pytest.mark.parametrize("change", [{"name": ""}, {"roll_no": "a b"}, {"year": "9"}, {"email": "x"}, {"mobile": "1"}])
def test_invalid_student(world, change):
    assert add(world[1], **change).status_code == 400


def test_college_cannot_touch_other_college(world):
    app, a, b = world
    sid = add(a).get_json()["student"]["id"]
    for call in (lambda: b.put(f"/api/students/{sid}", json=S1),
                 lambda: b.post(f"/api/students/{sid}/deactivate"),
                 lambda: b.post(f"/api/students/{sid}/code"),
                 lambda: b.get(f"/api/students/{sid}/attendance")):
        assert call().status_code == 404
    assert b.get("/api/students").get_json()["students"] == []
    assert len(a.get("/api/students").get_json()["students"]) == 1
    # a forged institution id in the body is ignored
    forged = b.post("/api/students", json={**S1, "roll_no": "Z1", "institution_id": 1}).get_json()
    assert [s["roll_no"] for s in b.get("/api/students").get_json()["students"]] == ["Z1"]
    assert len(a.get("/api/students").get_json()["students"]) == 1 and forged["ok"]


def test_import_csv_and_xlsx(world):
    _, a, b = world
    csv_text = "Name,Roll Number,Department,Year\nA One,r1,CSE,1\nB Two,R1,CSE,1\n,r3,CSE,1\nC Three,r4,ECE,2\n"
    r = a.post("/api/students/import", data={"file": (io.BytesIO(csv_text.encode()), "s.csv")}).get_json()
    assert r["created"] == 2 and len(r["skipped"]) == 2 and len(r["codes"]) == 2
    book = Workbook()
    sheet = book.active
    sheet.append(["Student Name", "Roll No", "Year"])
    sheet.append(["Excel Kid", "X1", 2.0])
    out = io.BytesIO()
    book.save(out)
    out.seek(0)
    r = a.post("/api/students/import", data={"file": (out, "s.xlsx")}).get_json()
    assert r["created"] == 1
    assert len(a.get("/api/students").get_json()["students"]) == 3
    assert b.get("/api/students").get_json()["students"] == []
    bad = a.post("/api/students/import", data={"file": (io.BytesIO(b"x"), "s.txt")})
    assert bad.status_code == 400
    assert a.post("/api/students/import", data={"file": (io.BytesIO(b"Name\nx\n"), "s.csv")}).status_code == 400


def test_activation_and_student_login(world):
    app, a, _ = world
    add(a)
    c, r, code = activate(app, a)
    assert r.status_code == 200
    again = c.post("/api/auth/student/activate", json={"affiliation_id": "abc-123", "roll_no": "21cs001", "code": code,
                                                        "password": PW, "confirm": PW})
    assert again.status_code == 400  # code is single use
    s = app.test_client()
    assert s.post("/api/auth/student/login", json={"affiliation_id": "ABC-123", "roll_no": "21cs001", "password": "no"}).status_code == 401
    assert s.post("/api/auth/student/login", json={"affiliation_id": "ABC-123", "roll_no": "21cs001", "password": PW}).status_code == 200
    me = s.get("/api/student/me").get_json()
    assert me["name"] == "Sai Kumar" and me["college"] == "ABC Engineering College"
    assert login(app.test_client(), "abc-123/21cs001", PW).status_code == 401  # not via owner login


def test_activation_failures(world):
    app, a, _ = world
    add(a)
    sid = find(app, "ABC-123", "21CS001")
    body = {"affiliation_id": "ABC-123", "roll_no": "21CS001", "password": PW, "confirm": PW}
    c = app.test_client()
    assert c.post("/api/auth/student/activate", json={**body, "code": "WRONG123"}).status_code == 400
    assert c.post("/api/auth/student/activate", json={**body, "roll_no": "NOPE", "code": "AAAAAAAA"}).status_code == 400
    code = a.post(f"/api/students/{sid}/code").get_json()["code"]
    assert c.post("/api/auth/student/activate", json={**body, "code": code, "password": "weak", "confirm": "weak"}).status_code == 400
    with app.app_context():
        db.session.get(Student, sid).activation_expires = datetime.now(timezone.utc) - timedelta(days=1)
        db.session.commit()
    assert c.post("/api/auth/student/activate", json={**body, "code": code}).status_code == 400  # expired


def test_deactivated_student_is_locked_out(world):
    app, a, _ = world
    add(a)
    s, _, _ = activate(app, a)
    s.post("/api/auth/student/login", json={"affiliation_id": "ABC-123", "roll_no": "21CS001", "password": PW})
    assert s.get("/api/student/me").status_code == 200
    a.post(f"/api/students/{find(app, 'ABC-123', '21CS001')}/deactivate")
    assert s.get("/api/student/me").status_code == 401  # existing session stops working
    assert app.test_client().post("/api/auth/student/login", json={"affiliation_id": "ABC-123", "roll_no": "21CS001", "password": PW}).status_code == 403


def test_role_separation_and_own_history_only(world):
    app, a, b = world
    add(a)
    add(a, name="Other Kid", roll_no="21CS002")
    s, _, _ = activate(app, a)
    s.post("/api/auth/student/login", json={"affiliation_id": "ABC-123", "roll_no": "21CS001", "password": PW})
    with app.app_context():
        college = Institution.query.filter_by(affiliation_id="ABC-123").one().id
        for roll, day in (("21CS001", 11), ("21CS002", 11), ("21CS001", 12)):
            sid = Student.query.filter_by(institution_id=college, roll_no=roll).one().id
            db.session.add(Attendance(institution_id=college, student_id=sid, meal_date=date(2026, 12, day),
                                      meal_type="lunch", choice="veg", source="qr"))
        db.session.commit()
    records = s.get("/api/student/attendance").get_json()["records"]
    assert [r["date"] for r in records] == ["2026-12-12", "2026-12-11"]
    assert s.get("/api/students").status_code == 403           # students cannot use owner APIs
    assert s.post("/api/students", json=S1).status_code == 403
    assert a.get("/api/student/me").status_code == 403         # owners are not students
    assert app.test_client().get("/api/students").status_code == 401
    sid = find(app, "ABC-123", "21CS001")
    assert len(a.get(f"/api/students/{sid}/attendance").get_json()["records"]) == 2
    assert s.get("/students").status_code == 302 and a.get("/student").status_code == 302


def test_pages_render(world):
    app, a, _ = world
    assert a.get("/students").status_code == 200
    for url in ("/student/login", "/student/activate", "/panel.css", "/students.js", "/panel.js"):
        assert app.test_client().get(url).status_code == 200
