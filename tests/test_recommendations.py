import os
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from smartmess.db import db
from smartmess.models import Attendance, Institution, Prediction, Student
from test_demand_api import seed
from test_students import activate, add, world  # noqa: F401  (world is a fixture)

pytestmark = pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set")
TODAY = date(2026, 12, 12)


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    when = lambda: datetime(2026, 12, 12, 9, tzinfo=ZoneInfo("Asia/Kolkata"))
    for target in ("smartmess.demand.now_local", "smartmess.recommendations.now_local"):
        monkeypatch.setattr(target, when)


def students(app, aff, n):
    with app.app_context():
        college = Institution.query.filter_by(affiliation_id=aff).one().id
        db.session.add_all(Student(institution_id=college, name=f"S{i}", roll_no=f"R{i}") for i in range(n))
        db.session.commit()


def setup(a, margin=5, capacity=500):
    assert a.put("/api/settings", json={"safety_margin": margin, "capacity": capacity}).status_code == 200


def rec(c, day="2026-12-13", meal="lunch", **kw):
    return c.post("/api/recommendations", json={"date": day, "meal": meal, **kw})


def test_the_worked_example_from_the_brief(world):
    app, a, _ = world
    students(app, "ABC-123", 440)
    setup(a, 5, 500)
    body = rec(a, adjust_veg=180, adjust_nonveg=170).get_json()["recommendation"]
    assert (body["veg"], body["nonveg"], body["total"]) == (189, 179, 368)   # 180+5%, 170+5% rounded up
    assert body["demand"]["total"] == 350 and body["margin"] == 5


@pytest.mark.parametrize("margin,expected", [(0, 350), (10, 385), (2.5, 359), (50, 525)])
def test_margin_values(world, margin, expected):
    app, a, _ = world
    students(app, "ABC-123", 600)
    setup(a, margin, 600)
    assert rec(a, adjust_veg=200, adjust_nonveg=150).get_json()["recommendation"]["total"] == expected


def test_capacity_limits_the_total_but_never_cuts_demand(world):
    app, a, _ = world
    students(app, "ABC-123", 440)
    setup(a, 5, 360)                                     # configured capacity is below demand + margin
    body = rec(a, adjust_veg=180, adjust_nonveg=170).get_json()
    r = body["recommendation"]
    assert r["total"] == 360 and r["limited_by_capacity"] is True
    assert r["veg"] >= 180 and r["nonveg"] >= 170        # demand itself is still covered
    assert any("reduced" in n for n in body["prediction"]["notes"])
    assert rec(a, adjust_veg=300, adjust_nonveg=100).status_code == 400   # fixed numbers above capacity are refused


def test_settings_validation_and_privacy(world):
    app, a, b = world
    assert a.get("/api/settings").get_json()["safety_margin"] == 5
    for bad in ({"safety_margin": -1}, {"safety_margin": 51}, {"safety_margin": "abc"}, {"safety_margin": "nan"}, {"capacity": 0}, {"capacity": "x"}):
        assert a.put("/api/settings", json=bad).status_code == 400
    assert a.get("/api/settings").get_json()["safety_margin"] == 5       # nothing half-saved
    a.put("/api/settings", json={"safety_margin": 12.5})
    assert b.get("/api/settings").get_json()["safety_margin"] == 5       # another college is unaffected


def test_no_numbers_means_nothing_to_save(world):
    _, a, _ = world
    first = rec(a, save=True)
    assert first.status_code == 400
    body = rec(a).get_json()
    assert body["recommendation"] is None and body["prediction"]["status"] == "insufficient"
    assert a.get("/api/recommendations").get_json()["recommendations"] == []


def test_save_replaces_the_same_meal_and_checks_dates(world):
    app, a, _ = world
    students(app, "ABC-123", 440)
    setup(a)
    assert rec(a, adjust_veg=100, adjust_nonveg=100, save=True).get_json()["saved"] is True
    assert rec(a, adjust_veg=120, adjust_nonveg=100, save=True).get_json()["saved"] is True
    saved = a.get("/api/recommendations").get_json()["recommendations"]
    assert len(saved) == 1 and saved[0]["recommended"]["total"] == 231 and saved[0]["own_numbers"] is True
    assert rec(a, day="2026-11-01", adjust_veg=1, adjust_nonveg=1, save=True).status_code == 400   # too old
    assert rec(a, day="2027-02-01", adjust_veg=1, adjust_nonveg=1, save=True).status_code == 400   # too far ahead
    assert rec(a, day="2026-12-12", adjust_veg=1, adjust_nonveg=1, save=True).status_code == 200


def test_saved_recommendation_is_compared_with_actual_attendance(world):
    app, a, _ = world
    students(app, "ABC-123", 440)
    setup(a, 5, 500)
    rec(a, day="2026-12-12", adjust_veg=100, adjust_nonveg=100, save=True)    # recommends 105 + 105 = 210
    rec(a, day="2026-12-12", meal="dinner", adjust_veg=10, adjust_nonveg=10, save=True)   # recommends 11 + 11 = 22
    rec(a, day="2026-12-13", adjust_veg=10, adjust_nonveg=10, save=True)       # tomorrow: still waiting
    with app.app_context():
        college = Institution.query.filter_by(affiliation_id="ABC-123").one().id
        ids = [i for (i,) in db.session.query(Student.id).filter_by(institution_id=college).order_by(Student.id)]
        for meal, veg, nonveg in (("lunch", 90, 80), ("dinner", 20, 15)):
            for n, sid in enumerate(ids[: veg + nonveg]):
                db.session.add(Attendance(institution_id=college, student_id=sid, meal_date=TODAY, meal_type=meal,
                                          choice="veg" if n < veg else "nonveg", source="qr"))
        db.session.commit()
    data = a.get("/api/recommendations").get_json()
    by = {(r["date"], r["meal"]): r for r in data["recommendations"]}
    lunch, dinner, tomorrow = by[("2026-12-12", "lunch")], by[("2026-12-12", "dinner")], by[("2026-12-13", "lunch")]
    assert lunch["actual"] == {"veg": 90, "nonveg": 80, "total": 170} and lunch["outcome"] == "covered" and lunch["extra_servings"] == 40
    assert dinner["outcome"] == "shortage risk" and dinner["short_by"] == 13
    assert tomorrow["actual"] is None and tomorrow["outcome"] == "waiting"
    assert data["summary"] == {"compared": 2, "covered": 1, "short": 1, "mean_abs_error": 22.5}   # (|200-170| + |20-35|) / 2


def test_recommendations_are_private_to_each_college(world):
    app, a, b = world
    students(app, "ABC-123", 100)
    setup(a, 5, 100)
    rec(a, adjust_veg=30, adjust_nonveg=20, save=True)
    assert b.get("/api/recommendations").get_json()["recommendations"] == []
    students(app, "XYZ-9", 100)
    setup(b, 8, 100)
    rec(b, adjust_veg=10, adjust_nonveg=10, save=True)
    assert [r["recommended"]["total"] for r in a.get("/api/recommendations").get_json()["recommendations"]] == [53]
    assert [r["recommended"]["total"] for r in b.get("/api/recommendations").get_json()["recommendations"]] == [22]


def test_recommendation_from_real_history_respects_limits(world):
    app, a, _ = world
    seed(app, "ABC-123", 45, students=60)
    setup(a, 10, 500)
    body = rec(a).get_json()
    r, p = body["recommendation"], body["prediction"]
    assert p["status"] == "model" and r["demand"]["total"] <= 60 and r["total"] <= 60
    assert r["total"] >= r["demand"]["total"]


def test_access_control_and_page(world):
    app, a, _ = world
    add(a)
    s, _, _ = activate(app, a)
    s.post("/api/auth/student/login", json={"affiliation_id": "ABC-123", "roll_no": "21CS001", "password": "Strong#Pass123"})
    anon = app.test_client()
    for method, url in (("get", "/api/settings"), ("put", "/api/settings"), ("post", "/api/recommendations"), ("get", "/api/recommendations")):
        assert getattr(anon, method)(url, json={}).status_code == 401 and getattr(s, method)(url, json={}).status_code == 403
    assert a.get("/recommendations").status_code == 200 and s.get("/recommendations").status_code == 302 and a.get("/recommendations.js").status_code == 200
