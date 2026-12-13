from datetime import date, timedelta

from flask import Blueprint, g, jsonify, request
from flask_login import current_user
from sqlalchemy.exc import IntegrityError

from .security import body
from .attendance import now_local
from .auth import audit, role_required, tenant_query
from .db import db
from .models import Event, Menu
from .students import page

bp = Blueprint("menus", __name__)
MEALS = ("breakfast", "lunch", "dinner")
DEMAND = ("low", "normal", "high")
IMPACTS = ("reduced", "increased", "none", "unknown")
EVENT_TYPES = ("exam_internal", "exam_semester", "festival", "holiday", "college_event", "special_food", "other")
MAX_SPAN = 93


def fail(errors, status=400):
    return jsonify(ok=False, errors=errors), status


def parse_date(value, key="date"):
    try:
        d = date.fromisoformat(str(value))
    except ValueError:
        raise ValueError("Use a valid date (YYYY-MM-DD)") from None
    if not now_local().year - 2 <= d.year <= now_local().year + 3:
        raise ValueError("Date is out of range")
    return d


def monday(d):
    return d - timedelta(days=d.weekday())


def span(args):
    today = now_local().date()
    start = parse_date(args.get("start") or monday(today).isoformat())
    end = parse_date(args.get("end") or (start + timedelta(days=6)).isoformat())
    if end < start or (end - start).days > MAX_SPAN:
        raise ValueError(f"Choose a range of at most {MAX_SPAN} days")
    return start, end


@bp.errorhandler(ValueError)
def bad_value(exc):
    return fail({"date": str(exc)})


@bp.get("/menus")
def menus_page():
    return page("menus.html", "owner", "/login")


@bp.get("/events")
def events_page():
    return page("events.html", "owner", "/login")


# ---------- menus ----------
def menu_row(m):
    return {"id": m.id, "date": m.meal_date.isoformat(), "meal": m.meal_type, "name": m.name,
            "description": m.description, "veg": m.veg, "nonveg": m.nonveg, "special_level": m.special_level,
            "dessert": m.dessert, "demand_category": m.demand_category}


def clean_menu(data):
    bad, f = {}, {}
    try:
        f["date"] = parse_date(data.get("date"))
    except ValueError as exc:
        bad["date"] = str(exc)
    if data.get("meal") not in MEALS:
        bad["meal"] = "Choose breakfast, lunch or dinner"
    f["name"] = str(data.get("name") or "").strip()
    if not 1 <= len(f["name"]) <= 200:
        bad["name"] = "Menu name is required (up to 200 characters)"
    f["description"] = str(data.get("description") or "").strip()
    if len(f["description"]) > 500:
        bad["description"] = "At most 500 characters"
    for key in ("veg", "nonveg", "dessert"):
        if not isinstance(data.get(key), bool):
            bad[key] = "Must be yes or no"
        f[key] = data.get(key)
    if not (f["veg"] or f["nonveg"]):
        bad["veg"] = "Offer at least vegetarian or non-vegetarian food"
    try:
        f["special_level"] = int(data.get("special_level", 0))
        if not 0 <= f["special_level"] <= 3:
            raise ValueError
    except (TypeError, ValueError):
        bad["special_level"] = "Special level must be 0 to 3"
    f["demand_category"] = data.get("demand_category") or "normal"
    if f["demand_category"] not in DEMAND:
        bad["demand_category"] = "Choose low, normal or high"
    f["meal"] = data.get("meal")
    return f, bad


@bp.get("/api/menus")
@role_required("owner")
def list_menus():
    start, end = span(request.args)
    q = tenant_query(Menu).filter(Menu.meal_date >= start, Menu.meal_date <= end)
    if request.args.get("special") == "1":
        q = q.filter((Menu.special_level > 0) | (Menu.demand_category == "high"))
    return jsonify(menus=[menu_row(m) for m in q.order_by(Menu.meal_date, Menu.meal_type)])


@bp.put("/api/menus")
@role_required("owner")
def save_menu():
    f, bad = clean_menu(body())
    if bad:
        return fail(bad)
    menu = tenant_query(Menu).filter_by(meal_date=f["date"], meal_type=f["meal"]).first() or Menu(
        institution_id=g.institution_id, meal_date=f["date"], meal_type=f["meal"])
    for key in ("name", "veg", "nonveg", "dessert", "special_level", "demand_category"):
        setattr(menu, key, f[key])
    menu.description = f["description"] or None
    try:
        db.session.add(menu)
        audit("menu_saved", g.institution_id, target=f"{f['date']} {f['meal']}", user=current_user.id)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return fail({"meal": "This meal was saved at the same time by someone else. Reload and try again."}, 409)
    return jsonify(ok=True, menu=menu_row(menu))


@bp.delete("/api/menus/<int:menu_id>")
@role_required("owner")
def delete_menu(menu_id):
    menu = tenant_query(Menu).filter_by(id=menu_id).first_or_404()
    audit("menu_deleted", g.institution_id, target=f"{menu.meal_date} {menu.meal_type}", user=current_user.id)
    db.session.delete(menu)
    db.session.commit()
    return jsonify(ok=True)


@bp.post("/api/menus/copy")
@role_required("owner")
def copy_week():
    data = body()
    try:
        src, dst = monday(parse_date(data.get("from"))), monday(parse_date(data.get("to")))
    except ValueError as exc:
        return fail({"date": str(exc)})
    if src == dst:
        return fail({"date": "Choose two different weeks"})
    have = {(m.meal_date, m.meal_type) for m in tenant_query(Menu).filter(
        Menu.meal_date >= dst, Menu.meal_date <= dst + timedelta(days=6))}
    created = skipped = 0
    for m in tenant_query(Menu).filter(Menu.meal_date >= src, Menu.meal_date <= src + timedelta(days=6)):
        target = m.meal_date + (dst - src)
        if (target, m.meal_type) in have:
            skipped += 1
            continue
        db.session.add(Menu(institution_id=g.institution_id, meal_date=target, meal_type=m.meal_type, name=m.name,
                            description=m.description, veg=m.veg, nonveg=m.nonveg, special_level=m.special_level,
                            dessert=m.dessert, demand_category=m.demand_category))
        created += 1
    audit("menu_week_copied", g.institution_id, target=f"{src} to {dst}", user=current_user.id)
    db.session.commit()
    return jsonify(ok=True, created=created, skipped=skipped)


# ---------- events ----------
def event_row(e):
    return {"id": e.id, "name": e.name, "type": e.type, "start_date": e.start_date.isoformat(),
            "end_date": e.end_date.isoformat(), "meal": e.meal_type, "impact": e.impact, "note": e.impact_note}


def clean_event(data):
    bad, f = {}, {}
    f["name"] = str(data.get("name") or "").strip()
    if not 2 <= len(f["name"]) <= 160:
        bad["name"] = "Event name is required (2-160 characters)"
    f["type"] = data.get("type")
    if f["type"] not in EVENT_TYPES:
        bad["type"] = "Choose an event type"
    for key in ("start_date", "end_date"):
        try:
            f[key] = parse_date(data.get(key))
        except ValueError as exc:
            bad[key] = str(exc)
    if not bad.keys() & {"start_date", "end_date"} and f["end_date"] < f["start_date"]:
        bad["end_date"] = "End date cannot be before the start date"
    f["meal"] = data.get("meal") or None
    if f["meal"] not in (None, *MEALS):
        bad["meal"] = "Choose a meal or leave it as all meals"
    f["impact"] = data.get("impact") or "unknown"
    if f["impact"] not in IMPACTS:
        bad["impact"] = "Choose reduced, increased, none or unknown"
    f["note"] = str(data.get("note") or "").strip()
    if len(f["note"]) > 500:
        bad["note"] = "At most 500 characters"
    return f, bad


def apply_event(event, f):
    event.name, event.type, event.start_date, event.end_date = f["name"], f["type"], f["start_date"], f["end_date"]
    event.meal_type, event.impact, event.impact_note = f["meal"], f["impact"], f["note"] or None


@bp.get("/api/events")
@role_required("owner")
def list_events():
    today = now_local().date()
    try:
        start = parse_date(request.args.get("start") or (today - timedelta(days=60)).isoformat())
        end = parse_date(request.args.get("end") or (today + timedelta(days=365)).isoformat())
    except ValueError as exc:
        return fail({"date": str(exc)})
    q = tenant_query(Event).filter(Event.end_date >= start, Event.start_date <= end)
    if request.args.get("type") in EVENT_TYPES:
        q = q.filter_by(type=request.args["type"])
    return jsonify(events=[event_row(e) for e in q.order_by(Event.start_date, Event.id).limit(500)])


@bp.post("/api/events")
@role_required("owner")
def create_event():
    f, bad = clean_event(body())
    if bad:
        return fail(bad)
    event = Event(institution_id=g.institution_id)
    apply_event(event, f)
    db.session.add(event)
    db.session.flush()
    audit("event_created", g.institution_id, target=str(event.id), user=current_user.id)
    db.session.commit()
    return jsonify(ok=True, event=event_row(event))


@bp.put("/api/events/<int:event_id>")
@role_required("owner")
def edit_event(event_id):
    event = tenant_query(Event).filter_by(id=event_id).first_or_404()
    f, bad = clean_event(body())
    if bad:
        return fail(bad)
    apply_event(event, f)
    audit("event_edited", g.institution_id, target=str(event.id), user=current_user.id)
    db.session.commit()
    return jsonify(ok=True, event=event_row(event))


@bp.delete("/api/events/<int:event_id>")
@role_required("owner")
def delete_event(event_id):
    event = tenant_query(Event).filter_by(id=event_id).first_or_404()
    audit("event_deleted", g.institution_id, target=str(event.id), user=current_user.id)
    db.session.delete(event)
    db.session.commit()
    return jsonify(ok=True)
