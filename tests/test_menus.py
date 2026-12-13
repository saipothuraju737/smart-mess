import os
from datetime import date

import pytest
from sqlalchemy.exc import IntegrityError

from smartmess.db import db
from smartmess.models import Event, Institution, Menu
from test_students import add, world  # noqa: F401  (world is a fixture)

pytestmark = pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set")
LUNCH = dict(date="2026-12-14", meal="lunch", name="Rice, Dal, Chicken Curry", veg=True, nonveg=True, dessert=False,
             special_level=0, demand_category="normal")
EVENT = dict(name="Semester Examination", type="exam_semester", start_date="2026-12-15", end_date="2026-12-20",
             meal="lunch", impact="reduced", note="Students stay in the library")


def put(c, **kw):
    return c.put("/api/menus", json={**LUNCH, **kw})


def week(c, start="2026-12-14", end="2026-12-20", extra=""):
    return c.get(f"/api/menus?start={start}&end={end}{extra}").get_json()["menus"]


def test_save_update_and_history(world):
    _, a, _ = world
    assert put(a).status_code == 200
    assert put(a, name="Rice, Dal, Egg Curry", special_level=2, demand_category="high").status_code == 200
    menus = week(a)
    assert len(menus) == 1 and menus[0]["name"] == "Rice, Dal, Egg Curry" and menus[0]["special_level"] == 2  # updated, not duplicated
    put(a, date="2026-06-01", meal="dinner", name="Old dinner")  # past menus stay available
    assert [m["name"] for m in week(a, "2026-06-01", "2026-06-07")] == ["Old dinner"]
    assert [m["meal"] for m in week(a, extra="&special=1")] == ["lunch"]


@pytest.mark.parametrize("change", [{"date": "nope"}, {"date": "1999-01-01"}, {"meal": "snack"}, {"name": ""}, {"name": "x" * 201},
                                    {"veg": False, "nonveg": False}, {"veg": "yes"}, {"special_level": 4}, {"demand_category": "huge"},
                                    {"description": "x" * 501}])
def test_invalid_menu(world, change):
    assert put(world[1], **change).status_code == 400


def test_range_limits(world):
    a = world[1]
    assert a.get("/api/menus?start=2026-01-01&end=2026-12-31").status_code == 400
    assert a.get("/api/menus?start=2026-12-20&end=2026-12-14").status_code == 400


def test_delete_and_copy_week(world):
    _, a, _ = world
    put(a)
    put(a, date="2026-12-15", meal="dinner", name="Fried Rice")
    r = a.post("/api/menus/copy", json={"from": "2026-12-16", "to": "2026-12-23"}).get_json()  # any day of a week works
    assert r["created"] == 2 and r["skipped"] == 0
    copied = week(a, "2026-12-21", "2026-12-27")
    assert sorted(m["date"] for m in copied) == ["2026-12-21", "2026-12-22"]
    put(a, date="2026-12-21", name="Changed")
    again = a.post("/api/menus/copy", json={"from": "2026-12-14", "to": "2026-12-21"}).get_json()
    assert again["created"] == 0 and again["skipped"] == 2
    assert [m["name"] for m in week(a, "2026-12-21", "2026-12-21")] == ["Changed"]  # never overwritten
    assert a.post("/api/menus/copy", json={"from": "2026-12-14", "to": "2026-12-15"}).status_code == 400
    assert a.delete(f"/api/menus/{copied[0]['id']}").status_code == 200
    assert len(week(a, "2026-12-21", "2026-12-27")) == 1


def test_menus_are_private_to_each_college(world):
    _, a, b = world
    put(a)
    menu_id = week(a)[0]["id"]
    assert week(b) == []
    assert b.delete(f"/api/menus/{menu_id}").status_code == 404
    assert put(b, name="B lunch").status_code == 200        # same date and meal is independent
    assert [m["name"] for m in week(a)] == ["Rice, Dal, Chicken Curry"]
    assert b.post("/api/menus/copy", json={"from": "2026-12-14", "to": "2026-12-21"}).get_json()["created"] == 1
    assert week(a, "2026-12-21", "2026-12-27") == []


def test_event_lifecycle_and_validation(world):
    _, a, _ = world
    r = a.post("/api/events", json=EVENT).get_json()
    assert r["ok"] and r["event"]["meal"] == "lunch" and r["event"]["impact"] == "reduced"
    eid = r["event"]["id"]
    assert a.post("/api/events", json={**EVENT, "meal": "", "name": "Diwali", "type": "festival", "impact": ""}).status_code == 200
    names = lambda q: [e["name"] for e in a.get("/api/events?" + q).get_json()["events"]]
    assert names("start=2026-12-18&end=2026-12-19") == ["Semester Examination", "Diwali"]  # overlap with a long event
    assert names("start=2026-12-21&end=2026-12-30") == []
    assert names("start=2026-12-01&end=2026-12-30&type=festival") == ["Diwali"]
    assert a.put(f"/api/events/{eid}", json={**EVENT, "name": "Semester Exam", "impact": "increased"}).get_json()["event"]["impact"] == "increased"
    for change in ({"end_date": "2026-12-01"}, {"type": "party"}, {"meal": "snack"}, {"impact": "huge"}, {"name": "x"}, {"start_date": "bad"}):
        assert a.post("/api/events", json={**EVENT, **change}).status_code == 400
    assert a.delete(f"/api/events/{eid}").status_code == 200
    assert a.put(f"/api/events/{eid}", json=EVENT).status_code == 404


def test_events_are_private_to_each_college(world):
    _, a, b = world
    eid = a.post("/api/events", json=EVENT).get_json()["event"]["id"]
    assert b.get("/api/events?start=2026-12-01&end=2026-12-31").get_json()["events"] == []
    assert b.put(f"/api/events/{eid}", json=EVENT).status_code == 404
    assert b.delete(f"/api/events/{eid}").status_code == 404
    assert len(a.get("/api/events?start=2026-12-01&end=2026-12-31").get_json()["events"]) == 1


def test_access_control_and_pages(world):
    app, a, _ = world
    from test_students import activate
    add(a)
    s, _, _ = activate(app, a)
    s.post("/api/auth/student/login", json={"affiliation_id": "ABC-123", "roll_no": "21CS001", "password": "Strong#Pass123"})
    anon = app.test_client()
    for method, url in (("get", "/api/menus"), ("put", "/api/menus"), ("get", "/api/events"), ("post", "/api/events")):
        assert getattr(anon, method)(url, json={}).status_code == 401
        assert getattr(s, method)(url, json={}).status_code == 403
    assert a.get("/menus").status_code == 200 and a.get("/events").status_code == 200
    assert s.get("/menus").status_code == 302 and anon.get("/events").status_code == 302
    assert a.get("/menus.js").status_code == 200 and a.get("/events.js").status_code == 200


def test_database_rejects_bad_values_even_without_the_api(world):
    app, a, _ = world
    with app.app_context():
        college = Institution.query.first().id
        bad = [Event(institution_id=college, name="x", type="party", start_date=date(2026, 1, 1), end_date=date(2026, 1, 1)),
               Event(institution_id=college, name="x", type="festival", start_date=date(2026, 1, 1), end_date=date(2026, 1, 1), impact="huge"),
               Menu(institution_id=college, meal_date=date(2026, 1, 1), meal_type="lunch", name="x", veg=False, nonveg=False, dessert=False),
               Menu(institution_id=college, meal_date=date(2026, 1, 1), meal_type="lunch", name="x", veg=True, nonveg=False, dessert=False, special_level=9)]
        for row in bad:
            db.session.add(row)
            with pytest.raises(IntegrityError):
                db.session.commit()
            db.session.rollback()
