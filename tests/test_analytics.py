import csv
import io
import os
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from pypdf import PdfReader

from smartmess.analytics import aggregate, safe, summarise
from smartmess.db import db
from smartmess.models import Attendance, Event, Institution, MealRecord, Prediction, Student
from test_students import activate, add, world  # noqa: F401  (world is a fixture)

D = date


def row(day, meal="lunch", **kw):
    base = dict(date=day, meal=meal, veg=None, nonveg=None, attendance=None, predicted=None, recommended=None, cooked=None,
                waste_plates=None, waste_kg=None, shortage=None)
    return {**base, **kw}


# ---------- pure ----------
def test_grouping_by_day_week_month():
    rows = [row(D(2026, 12, 1), attendance=10), row(D(2026, 12, 2), attendance=20), row(D(2026, 12, 7), attendance=5), row(D(2026, 11, 30), attendance=1)]
    assert [r["attendance"] for r in aggregate(rows, "day")] == [1, 10, 20, 5]
    weeks = aggregate(rows, "week")
    assert [(r["period"], r["attendance"]) for r in weeks] == [("Week of 2026-11-30", 31), ("Week of 2026-12-07", 5)]
    assert [(r["period"], r["attendance"]) for r in aggregate(rows, "month")] == [("2026-11", 1), ("2026-12", 35)]


def test_missing_values_stay_missing_not_zero():
    out = aggregate([row(D(2026, 12, 1), attendance=10)], "day")[0]
    assert out["waste_plates"] is None and out["predicted"] is None


def test_summary_numbers():
    now = [row(D(2026, 12, d), veg=30, nonveg=10, attendance=40, predicted=45, recommended=47, cooked=50, waste_plates=10, shortage=0) for d in (1, 2, 3, 4)]
    now[3].update(attendance=60, shortage=5)                                   # one meal where more came than recommended
    before = [row(D(2026, 11, d), cooked=50, waste_plates=20) for d in (20, 21, 22)]
    s = summarise(now, before)
    assert s["attendance"] == 180 and s["veg_share"] == 0.75 and s["waste_plates"] == 40 and s["waste_share"] == 0.2
    assert s["shortage_meals"] == 1 and s["shortage_plates"] == 5
    assert s["prediction"]["compared"] == 4 and s["prediction"]["recommendation_covered"] == 3 and s["prediction"]["recommendation_short"] == 1
    assert s["waste_reduction"]["enough_data"] and s["waste_reduction"]["percent_reduction"] == 50.0   # 20 -> 10 plates per meal


def test_no_reduction_claim_without_enough_records():
    now = [row(D(2026, 12, 1), cooked=50, waste_plates=10)]
    s = summarise(now, [row(D(2026, 11, 1), cooked=50, waste_plates=20)])
    assert s["waste_reduction"]["enough_data"] is False and "percent_reduction" not in s["waste_reduction"]


def test_formula_injection_is_neutralised():
    assert safe("=SUM(A1)") == "'=SUM(A1)" and safe("@x") == "'@x" and safe("+1") == "'+1" and safe(5) == "5" and safe(None) == ""


# ---------- with the database ----------
pytestmark_db = pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set")


@pytest.fixture
def today(monkeypatch):
    when = lambda: datetime(2026, 12, 12, 21, tzinfo=ZoneInfo("Asia/Kolkata"))
    for m in ("demand", "recommendations", "waste", "analytics"):
        monkeypatch.setattr(f"smartmess.{m}.now_local", when)


def college_id(aff):
    return Institution.query.filter_by(affiliation_id=aff).one().id


def fill(app, aff, students=100):
    with app.app_context():
        c = college_id(aff)
        db.session.add_all(Student(institution_id=c, name=f"S{i}", roll_no=f"R{i}") for i in range(students))
        db.session.commit()
        return [i for (i,) in db.session.query(Student.id).filter_by(institution_id=c).order_by(Student.id)]


def attend(app, aff, ids, day, meal, veg, nonveg):
    with app.app_context():
        c = college_id(aff)
        db.session.add_all(Attendance(institution_id=c, student_id=sid, meal_date=day, meal_type=meal, choice="veg" if n < veg else "nonveg", source="qr")
                           for n, sid in enumerate(ids[: veg + nonveg]))
        db.session.commit()


def predicted(app, aff, day, meal, veg, nonveg, rec):
    with app.app_context():
        db.session.add(Prediction(institution_id=college_id(aff), meal_date=day, meal_type=meal, veg=veg, nonveg=nonveg, recommended=rec,
                                  margin=5, model_version="test", level="model", veg_recommended=rec // 2, nonveg_recommended=rec - rec // 2))
        db.session.commit()


def wasted(app, aff, day, meal, cooked, waste, shortage=0, kg=None):
    with app.app_context():
        db.session.add(MealRecord(institution_id=college_id(aff), meal_date=day, meal_type=meal, cooked=cooked, served=cooked - waste,
                                  waste_plates=waste, waste_kg=kg, shortage=shortage))
        db.session.commit()


@pytest.fixture
def data(world, today):
    app, a, b = world
    ids = fill(app, "ABC-123")
    attend(app, "ABC-123", ids, D(2026, 12, 10), "lunch", 30, 20)
    attend(app, "ABC-123", ids, D(2026, 12, 11), "lunch", 28, 22)
    attend(app, "ABC-123", ids, D(2026, 12, 11), "dinner", 10, 5)
    attend(app, "ABC-123", ids, D(2026, 11, 24), "lunch", 25, 25)
    predicted(app, "ABC-123", D(2026, 12, 10), "lunch", 40, 20, 63)    # predicted 60, 50 came
    predicted(app, "ABC-123", D(2026, 12, 11), "lunch", 20, 20, 42)    # predicted 40, 50 came, recommendation 42 -> short
    for d in (20, 22, 24, 26):                                         # previous period: 40 plates wasted each time
        wasted(app, "ABC-123", D(2026, 11, d), "lunch", 200, 40)
    for d in (3, 5, 8, 10):                                            # this period: 10 plates wasted each time
        wasted(app, "ABC-123", D(2026, 12, d), "lunch", 200, 10, shortage=4 if d == 10 else 0, kg=2.0 if d == 10 else None)
    return world


Q = "?start=2026-12-01&end=2026-12-12"


@pytestmark_db
def test_analytics_totals_and_filters(data):
    _, a, _ = data
    body = a.get("/api/analytics" + Q).get_json()
    s = body["summary"]
    assert s["attendance"] == 50 + 50 + 15 and s["veg"] == 68 and s["nonveg"] == 47 and s["veg_share"] == 0.591
    assert s["cooked"] == 800 and s["waste_plates"] == 40 and s["shortage_meals"] == 1 and s["shortage_plates"] == 4 and s["waste_kg_recorded"] == 2.0
    assert s["prediction"] == {"compared": 2, "mean_abs_error": 10.0, "bias": 0.0, "recommendation_covered": 1, "recommendation_short": 1}   # +10 and -10
    lunch = a.get("/api/analytics" + Q + "&meal=lunch").get_json()["summary"]
    assert lunch["attendance"] == 100 and a.get("/api/analytics" + Q + "&meal=dinner").get_json()["summary"]["attendance"] == 15


@pytestmark_db
def test_waste_reduction_against_the_previous_period(data):
    _, a, _ = data
    r = a.get("/api/analytics?start=2026-12-01&end=2026-12-12").get_json()["summary"]["waste_reduction"]
    assert r["enough_data"] and r["previous"]["avg_waste_plates"] == 40 and r["current"]["avg_waste_plates"] == 10 and r["percent_reduction"] == 75.0


@pytestmark_db
def test_week_grouping_equals_daily_total(data):
    _, a, _ = data
    daily = a.get("/api/analytics" + Q).get_json()["rows"]
    weekly = a.get("/api/analytics" + Q + "&group=week").get_json()["rows"]
    assert sum(r["attendance"] or 0 for r in daily) == sum(r["attendance"] or 0 for r in weekly) == 115
    assert all(r["period"].startswith("Week of") for r in weekly)
    assert [r["period"] for r in a.get("/api/analytics?start=2026-11-01&end=2026-12-12&group=month").get_json()["rows"]] == ["2026-11", "2026-12"]


@pytestmark_db
def test_event_type_filter_only_keeps_matching_days_and_meals(data):
    app, a, _ = data
    a.post("/api/events", json=dict(name="Internal exam", type="exam_internal", start_date="2026-12-11", end_date="2026-12-11", meal="lunch"))
    a.post("/api/events", json=dict(name="Diwali", type="festival", start_date="2026-12-10", end_date="2026-12-10"))
    exam = a.get("/api/analytics" + Q + "&event_type=exam_internal").get_json()
    assert exam["summary"]["attendance"] == 50 and [r["start"] for r in exam["rows"]] == ["2026-12-11"]    # the dinner that day is excluded
    assert a.get("/api/analytics" + Q + "&event_type=festival").get_json()["summary"]["attendance"] == 50
    assert a.get("/api/analytics" + Q + "&event_type=holiday").get_json()["rows"] == []


@pytestmark_db
@pytest.mark.parametrize("q", ["?start=bad", "?start=2026-12-12&end=2026-12-01", "?start=2025-01-01&end=2026-12-12", "?meal=snack", "?event_type=party", "?group=year"])
def test_invalid_filters(data, q):
    assert data[1].get("/api/analytics" + q).status_code == 400


@pytestmark_db
def test_csv_matches_the_screen_and_is_safe(data):
    _, a, _ = data
    resp = a.get("/api/reports/export?format=csv&start=2026-12-01&end=2026-12-12")
    assert resp.status_code == 200 and resp.mimetype == "text/csv" and "attachment" in resp.headers["Content-Disposition"]
    table = list(csv.reader(io.StringIO(resp.get_data(as_text=True).lstrip("\ufeff"))))
    rows = a.get("/api/analytics?start=2026-12-01&end=2026-12-12").get_json()["rows"]
    assert table[0][:3] == ["Period", "Meals", "Attendance"] and len(table) == len(rows) + 1
    assert [r[0] for r in table[1:]] == [r["period"] for r in rows]
    assert a.get("/api/reports/export?format=xml").status_code == 400


@pytestmark_db
def test_pdf_report_contains_the_college_and_figures(data):
    _, a, _ = data
    resp = a.get("/api/reports/export?format=pdf&start=2026-12-01&end=2026-12-12")
    assert resp.status_code == 200 and resp.mimetype == "application/pdf" and resp.data[:4] == b"%PDF"
    text = " ".join(p.extract_text() for p in PdfReader(io.BytesIO(resp.data)).pages)
    assert "ABC Engineering College" in text and "Attendance recorded: 115" in text and "Plates wasted: 40" in text and "2026-12-10" in text


@pytestmark_db
def test_dashboard_for_a_day(data):
    app, a, _ = data
    body = a.get("/api/dashboard?date=2026-12-11").get_json()
    assert body["students"] == {"total": 100, "active": 100} and body["meals"]["lunch"] == {
        "expected": 40, "recommended": 42, "attendance": 50, "veg": 28, "nonveg": 22, "cooked": None, "waste_plates": None, "shortage": None}
    assert body["meals"]["breakfast"]["attendance"] is None and [r["start"] for r in body["series"]] == ["2026-12-03", "2026-12-05", "2026-12-08", "2026-12-10", "2026-12-11"]
    texts = " ".join(x["text"] for x in body["alerts"])
    assert "No active attendance QR code" in texts and "more than the 42 recommended" in texts and "tomorrow" in texts
    day10 = a.get("/api/dashboard?date=2026-12-10").get_json()
    assert day10["waste"]["day"]["waste_plates"] == 10 and day10["meals"]["lunch"]["shortage"] == 4
    assert any("4 plates short" in x["text"] for x in day10["alerts"])
    assert a.get("/api/dashboard?meal=snack").status_code == 400
    a.post("/api/qr")
    assert "No active attendance QR code" not in " ".join(x["text"] for x in a.get("/api/dashboard?date=2026-12-11").get_json()["alerts"])


@pytestmark_db
def test_other_colleges_see_none_of_it(data):
    _, a, b = data
    assert b.get("/api/analytics" + Q).get_json()["summary"]["attendance"] == 0
    assert b.get("/api/analytics" + Q).get_json()["rows"] == []
    assert b.get("/api/dashboard?date=2026-12-11").get_json()["meals"]["lunch"]["attendance"] is None
    csv_b = b.get("/api/reports/export?format=csv&start=2026-12-01&end=2026-12-12").get_data(as_text=True)
    assert len(csv_b.strip().splitlines()) == 1                                      # header only
    assert b.get("/api/dashboard").get_json()["students"]["total"] == 0


@pytestmark_db
def test_access_control_and_pages(data):
    app, a, _ = data
    add(a)
    s, _, _ = activate(app, a)
    s.post("/api/auth/student/login", json={"affiliation_id": "ABC-123", "roll_no": "21CS001", "password": "Strong#Pass123"})
    anon = app.test_client()
    for url in ("/api/analytics", "/api/dashboard", "/api/reports/export?format=csv"):
        assert anon.get(url).status_code == 401 and s.get(url).status_code == 403
    for url in ("/dashboard", "/analytics"):
        assert a.get(url).status_code == 200 and s.get(url).status_code == 302 and anon.get(url).status_code == 302
    landing = anon.get("/").get_data(as_text=True)
    assert "Register your college mess" in landing and "/login" in landing
    assert anon.get("/demo").status_code == 200 and anon.get("/vendor/chart.umd.js").status_code == 200
    assert a.get("/dashboard.js").status_code == 200 and a.get("/analytics.js").status_code == 200
