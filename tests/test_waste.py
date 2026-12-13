import os
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy.exc import IntegrityError

from smartmess.db import db
from smartmess.models import Attendance, Institution, MealRecord, Student
from test_students import activate, add, world  # noqa: F401  (world is a fixture)

pytestmark = pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set")
BASE = dict(date="2026-12-11", meal="lunch", cooked=400, waste_plates=50, shortage=0)


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    when = lambda: datetime(2026, 12, 12, 21, tzinfo=ZoneInfo("Asia/Kolkata"))
    for target in ("smartmess.demand.now_local", "smartmess.recommendations.now_local", "smartmess.waste.now_local"):
        monkeypatch.setattr(target, when)


def put(c, **kw):
    return c.put("/api/waste", json={**BASE, **kw})


def records(c, q=""):
    return c.get("/api/waste" + q).get_json()["records"]


def test_the_example_from_the_brief_shows_reduced_waste(world):
    _, a, _ = world
    assert put(a).status_code == 200                                              # yesterday: cooked 400, wasted 50
    assert put(a, date="2026-12-12", cooked=370, waste_plates=10).status_code == 200   # today: cooked 370, wasted 10
    today, yesterday = records(a)
    assert today["date"] == "2026-12-12" and today["served"] == 360 and today["waste_share"] == 0.027
    assert today["vs_previous"] == {"date": "2026-12-11", "waste_plates": 50, "cooked": 400, "change_in_waste_plates": -40, "change_in_cooked": -30}
    assert yesterday["vs_previous"] is None


def test_previous_means_the_same_meal_not_another_meal(world):
    _, a, _ = world
    put(a, date="2026-12-10", waste_plates=30)
    put(a, date="2026-12-11", meal="dinner", waste_plates=5)
    put(a, date="2026-12-12", waste_plates=20)
    lunch = [r for r in records(a) if r["meal"] == "lunch" and r["date"] == "2026-12-12"][0]
    assert lunch["vs_previous"]["date"] == "2026-12-10" and lunch["vs_previous"]["change_in_waste_plates"] == -10


@pytest.mark.parametrize("change", [{"waste_plates": 401}, {"cooked": -1}, {"cooked": ""}, {"waste_plates": "x"}, {"shortage": -3},
                                    {"waste_kg": "abc"}, {"waste_kg": -2}, {"waste_kg": "nan"}, {"meal": "snack"}, {"date": "2026-12-13"},
                                    {"date": "2025-01-01"}, {"veg_waste_plates": 40, "nonveg_waste_plates": 20}, {"notes": "x" * 501}])
def test_invalid_waste_records(world, change):
    _, a, _ = world
    assert put(a, **change).status_code == 400
    assert records(a) == []


def test_weight_is_never_invented_and_save_replaces(world):
    _, a, _ = world
    put(a)
    assert records(a)[0]["waste_kg"] is None
    put(a, waste_kg=12.5, waste_plates=30, veg_waste_plates=10, nonveg_waste_plates=20, notes="rain, fewer students")
    rows = records(a)
    assert len(rows) == 1 and rows[0]["waste_kg"] == 12.5 and rows[0]["served"] == 370 and rows[0]["nonveg_waste_plates"] == 20


def test_database_enforces_the_waste_rules_itself(world):
    app, _, _ = world
    with app.app_context():
        college = Institution.query.first().id
        for extra in ({"waste_plates": 500}, {"veg_waste_plates": 40, "nonveg_waste_plates": 20}, {"cooked": -1}):
            row = dict(institution_id=college, meal_date=date(2026, 12, 1), meal_type="lunch", cooked=100, served=50, waste_plates=50, shortage=0)
            db.session.add(MealRecord(**{**row, **extra}))
            with pytest.raises(IntegrityError):
                db.session.commit()
            db.session.rollback()


def test_list_shows_prediction_recommendation_and_attendance(world):
    app, a, _ = world
    with app.app_context():
        college = Institution.query.first().id
        db.session.add_all(Student(institution_id=college, name=f"S{i}", roll_no=f"R{i}") for i in range(400))
        db.session.commit()
        ids = [i for (i,) in db.session.query(Student.id).order_by(Student.id)]
        db.session.add_all(Attendance(institution_id=college, student_id=sid, meal_date=date(2026, 12, 12), meal_type="lunch",
                                      choice="veg" if n < 150 else "nonveg", source="qr") for n, sid in enumerate(ids[:300]))
        db.session.commit()
    a.put("/api/settings", json={"safety_margin": 5, "capacity": 500})
    a.post("/api/recommendations", json={"date": "2026-12-12", "meal": "lunch", "adjust_veg": 150, "adjust_nonveg": 150, "save": True})
    put(a, date="2026-12-12", cooked=315, waste_plates=15)
    row = records(a)[0]
    assert row["recommended_total"] == 316 and row["predicted_total"] == 300 and row["attendance_total"] == 300
    context = a.get("/api/waste/context?date=2026-12-12&meal=lunch").get_json()
    assert context["recommended"] == 316 and context["attendance"]["total"] == 300 and context["existing"]["cooked"] == 315
    saved = a.get("/api/recommendations").get_json()["recommendations"][0]      # Phase 9 table now shows what was cooked
    assert saved["cooked"] == {"plates": 315, "served": 300, "waste_plates": 15, "shortage": 0}


def test_insights_endpoint_reports_waste_reduction(world):
    _, a, _ = world
    for n, day in enumerate(("2026-11-18", "2026-11-20", "2026-11-22", "2026-11-24")):
        put(a, date=day, waste_plates=40)
    for day in ("2026-12-06", "2026-12-08", "2026-12-10", "2026-12-12"):
        put(a, date=day, waste_plates=10)
    body = a.get("/api/waste/insights").get_json()
    assert body["summary"]["meals"] == 8 and body["summary"]["waste_plates"] == 200
    trend = [f for f in body["findings"] if f["kind"] == "trend"][0]
    assert trend["good"] is True and "fell by 30" in trend["text"]


def test_insights_with_no_records_are_empty_not_invented(world):
    _, a, _ = world
    body = a.get("/api/waste/insights").get_json()
    assert body["findings"] == [] and body["summary"]["meals"] == 0 and body["summary"]["waste_share"] is None


def test_waste_records_are_private_to_each_college(world):
    _, a, b = world
    put(a)
    rid = records(a)[0]["id"]
    assert records(b) == [] and b.get("/api/waste/context?date=2026-12-11&meal=lunch").get_json()["existing"] is None
    assert b.delete(f"/api/waste/{rid}").status_code == 404
    put(b, waste_plates=1)                                    # the same date and meal is independent
    assert records(a)[0]["waste_plates"] == 50 and records(b)[0]["waste_plates"] == 1
    assert b.get("/api/waste/insights").get_json()["summary"]["waste_plates"] == 1
    assert a.delete(f"/api/waste/{rid}").status_code == 200 and records(a) == [] and len(records(b)) == 1


def test_access_control_and_page(world):
    app, a, _ = world
    add(a)
    s, _, _ = activate(app, a)
    s.post("/api/auth/student/login", json={"affiliation_id": "ABC-123", "roll_no": "21CS001", "password": "Strong#Pass123"})
    anon = app.test_client()
    for method, url in (("get", "/api/waste"), ("put", "/api/waste"), ("get", "/api/waste/insights"), ("get", "/api/waste/context")):
        assert getattr(anon, method)(url, json={}).status_code == 401 and getattr(s, method)(url, json={}).status_code == 403
    assert a.get("/waste").status_code == 200 and s.get("/waste").status_code == 302 and a.get("/waste.js").status_code == 200
