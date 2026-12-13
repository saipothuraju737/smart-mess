import os
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from smartmess.db import db
from smartmess.models import Attendance, Institution, Student
from test_students import add, world  # noqa: F401  (world is a fixture)

pytestmark = pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set")
MEALS = ("breakfast", "lunch", "dinner")


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    monkeypatch.setattr("smartmess.demand.now_local", lambda: datetime(2026, 12, 12, 9, tzinfo=ZoneInfo("Asia/Kolkata")))


def seed(app, aff, days, start=date(2026, 10, 1), students=60, meals=MEALS, exam_days=(), skip_students=False):
    """Insert test attendance. Veg and non-veg students are different people each meal."""
    with app.app_context():
        college = Institution.query.filter_by(affiliation_id=aff).one().id
        if not skip_students:
            db.session.add_all(Student(institution_id=college, name=f"S{i}", roll_no=f"R{i}") for i in range(students))
            db.session.commit()
        ids = [i for (i,) in db.session.query(Student.id).filter_by(institution_id=college).order_by(Student.id)]
        rows = []
        for n in range(days):
            day = start + timedelta(days=n)
            for meal in meals:
                veg = 20 + (day.weekday() % 3) * 3
                nonveg = 14 + (day.weekday() % 2) * 4
                if day in exam_days:
                    veg, nonveg = veg // 2, nonveg // 2
                chosen = [(ids[i], "veg") for i in range(veg)] + [(ids[veg + i], "nonveg") for i in range(nonveg)]
                rows += [Attendance(institution_id=college, student_id=s, meal_date=day, meal_type=meal, choice=c, source="qr")
                         for s, c in chosen]
        db.session.add_all(rows)
        db.session.commit()


def predict(c, **kw):
    return c.post("/api/demand/predict", json={"date": "2026-12-14", "meal": "lunch", **kw})


def test_no_history_gives_no_number(world):
    app, a, b = world
    seed(app, "XYZ-9", 40)                     # College B has plenty of data
    body = predict(a).get_json()
    assert body["status"] == "insufficient" and body["veg"]["final"] is None and body["total"] is None
    assert a.get("/api/demand/status").get_json()["meals"]["lunch"]["observations"] == 0
    assert a.get("/api/demand/performance").get_json()["available"] is False
    assert predict(b).get_json()["status"] == "model"   # B's own data is used for B only


def test_owner_limits_used_when_no_history(world):
    _, a, _ = world
    for i in range(3):
        add(a, roll_no=f"A{i}", name=f"Kid {i}")
    body = predict(a, min_veg=2, min_nonveg=1).get_json()
    assert body["status"] == "insufficient" and body["total"] == 3
    assert predict(a, adjust_veg=2, adjust_nonveg=1).get_json()["total"] == 3
    assert predict(a, adjust_veg=2, adjust_nonveg=2).status_code == 400  # more than the 3 active students


def test_preliminary_with_a_few_days(world):
    app, a, _ = world
    seed(app, "ABC-123", 10)
    body = predict(a).get_json()
    assert body["status"] == "preliminary" and "not a trained model" in body["method"]
    assert 15 <= body["veg"]["final"] <= 40 and body["veg"]["range"][0] <= body["veg"]["final"] <= body["veg"]["range"][1]
    assert any("Preliminary" in n for n in body["notes"])
    assert a.get("/api/demand/performance").get_json()["available"] is False


def test_model_level_totals_and_comparison(world):
    app, a, _ = world
    seed(app, "ABC-123", 45)
    body = predict(a).get_json()
    assert body["status"] == "model" and body["observations"] == 45
    assert body["veg"]["final"] + body["nonveg"]["final"] == body["total"] <= body["eligible"] == 60
    perf = a.get("/api/demand/performance").get_json()
    assert perf["available"] and set(perf["targets"]) == {"veg", "nonveg"}
    assert "Gradient Boosting" in perf["targets"]["veg"]["table"] and perf["targets"]["veg"]["n_test"] >= 5
    assert a.get("/api/demand/status").get_json()["meals"]["lunch"]["status"] == "model"


def test_only_earlier_days_are_used(world):
    app, a, _ = world
    seed(app, "ABC-123", 70, start=date(2026, 10, 1))          # history runs to 9 December
    first = predict(a, date="2026-11-30").get_json()          # asks about a day inside the history
    with app.app_context():
        assert Attendance.query.filter(Attendance.meal_date >= date(2026, 11, 30)).count() > 0  # there is something to leak
    with app.app_context():                                    # change attendance on and after that day
        Attendance.query.filter(Attendance.meal_date >= date(2026, 11, 30)).delete()
        db.session.commit()
    assert predict(a, date="2026-11-30").get_json()["veg"] == first["veg"]


def test_menu_flags_limits_and_capacity(world):
    app, a, _ = world
    seed(app, "ABC-123", 45)
    a.put("/api/menus", json=dict(date="2026-12-14", meal="lunch", name="Veg thali", veg=True, nonveg=False, dessert=False))
    body = predict(a).get_json()
    assert body["nonveg"]["final"] == 0 and body["menu"] == "Veg thali"
    assert predict(a, adjust_veg=50, adjust_nonveg=10).get_json()["total"] == 60
    assert predict(a, min_veg=5, adjust_nonveg=3).get_json()["nonveg"]["final"] == 3
    big = predict(a, date="2026-12-15", min_veg=40, min_nonveg=20).get_json()  # no menu saved that day
    assert big["total"] <= 60 and big["veg"]["final"] >= 40 and big["nonveg"]["final"] >= 20


@pytest.mark.parametrize("change", [{"date": "bad"}, {"meal": "snack"}, {"min_veg": -1}, {"min_veg": "x"}, {"adjust_veg": 999},
                                    {"min_veg": 40, "min_nonveg": 40}])
def test_invalid_requests(world, change):
    app, a, _ = world
    seed(app, "ABC-123", 3)
    assert predict(a, **change).status_code == 400


def test_exam_event_is_learned_from_history(world):
    app, a, _ = world
    start = date(2026, 9, 1)
    exams = {start + timedelta(days=n) for n in range(4, 70, 9)}
    seed(app, "ABC-123", 70, start=start, exam_days=exams)
    for d in exams:  # the owner records the exams as events
        assert a.post("/api/events", json=dict(name="Internal exam", type="exam_internal", start_date=d.isoformat(), end_date=d.isoformat())).status_code == 200
    a.post("/api/events", json=dict(name="Semester exam", type="exam_semester", start_date="2026-12-21", end_date="2026-12-21"))
    normal, exam = predict(a, date="2026-12-14").get_json(), predict(a, date="2026-12-21").get_json()  # both Mondays
    assert exam["events"] == ["Semester exam"]
    assert exam["veg"]["final"] < normal["veg"]["final"] - 5


def test_exam_event_without_history_is_not_assumed(world):
    app, a, _ = world
    seed(app, "ABC-123", 45)
    a.post("/api/events", json=dict(name="Semester exam", type="exam_semester", start_date="2026-12-21", end_date="2026-12-21"))
    normal, exam = predict(a, date="2026-12-14").get_json(), predict(a, date="2026-12-21").get_json()
    assert abs(exam["veg"]["final"] - normal["veg"]["final"]) <= 4
    assert any("only learns" in n for n in exam["notes"])


def test_access_control_and_page(world):
    app, a, _ = world
    from test_students import activate
    add(a)
    s, _, _ = activate(app, a)
    s.post("/api/auth/student/login", json={"affiliation_id": "ABC-123", "roll_no": "21CS001", "password": "Strong#Pass123"})
    for url in ("/api/demand/status", "/api/demand/performance"):
        assert app.test_client().get(url).status_code == 401 and s.get(url).status_code == 403
    assert app.test_client().post("/api/demand/predict", json={}).status_code == 401 and s.post("/api/demand/predict", json={}).status_code == 403
    assert a.get("/predictions").status_code == 200 and s.get("/predictions").status_code == 302
    assert a.get("/predictions.js").status_code == 200


def test_total_never_exceeds_active_students(world):
    app, a, _ = world
    seed(app, "ABC-123", 45)                                   # about 40 people ate each meal
    with app.app_context():                                    # then most students are deactivated
        for student in Student.query.order_by(Student.id).limit(30):
            student.active = False
        db.session.commit()
    body = predict(a).get_json()
    assert body["eligible"] == 30 and body["capped"] is True
    assert body["veg"]["final"] + body["nonveg"]["final"] == body["total"] == 30
    assert any("does not exceed" in n for n in body["notes"])
