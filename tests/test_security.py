"""Security tests: they attack the running app and walk through EVERY route, so a new unprotected route fails the build."""
import io
import logging
import os
import re
import shutil
import time
from datetime import timedelta
from pathlib import Path

import pytest
from flask_migrate import downgrade
from openpyxl import Workbook

from smartmess import DEFAULT_CSV, create_app
from smartmess.db import db
from smartmess.models import AuditLog, Institution, Student, User
from test_auth import BASE, REG, approve_all, login, make, register
from test_students import PW, S1, activate, add, find, world  # noqa: F401  (world is a fixture)

URL = os.getenv("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")
UNSAFE = {"POST", "PUT", "DELETE", "PATCH"}
# The only routes an anonymous visitor may use (everything else must refuse).
PUBLIC = {"/", "/demo", "/login", "/register", "/student/login", "/student/activate", "/scan", "/api/csrf", "/api/me",
          "/api/auth/register", "/api/auth/login", "/api/auth/student/login", "/api/auth/student/activate",
          "/api/menu", "/api/metrics", "/api/stats", "/api/predict", "/healthz"}


def routes(app):
    for rule in app.url_map.iter_rules():
        if rule.endpoint == "static":
            continue
        path = re.sub(r"<[^>]+>", "x", re.sub(r"<int:[^>]+>", "999999", rule.rule))
        yield rule, path, rule.methods - {"HEAD", "OPTIONS"}


def send(client, method, path, **kw):
    return getattr(client, method.lower())(path, **kw)


def clients(app, owner):
    admin = app.test_client()
    assert login(admin, "root", "Admin#Pass123").status_code == 200
    add(owner)
    student, _, _ = activate(app, owner)
    student.post("/api/auth/student/login", json={"affiliation_id": "ABC-123", "roll_no": "21CS001", "password": PW})
    return admin, student


def cleanup(app):
    with app.app_context():
        db.session.remove()
        downgrade(revision="base")


# ---------- headers and pages ----------
def test_security_headers_everywhere(world):
    app, a, _ = world
    for url in ("/", "/login", "/register", "/dashboard", "/api/me", "/api/students", "/missing-page"):
        r = a.get(url)
        h = r.headers
        csp = h["Content-Security-Policy"]
        assert "script-src 'self'" in csp and "'unsafe-inline'" not in csp.split("script-src")[1].split(";")[0]
        assert "frame-ancestors 'none'" in csp and "object-src 'none'" in csp and "base-uri 'none'" in csp
        assert h["X-Content-Type-Options"] == "nosniff" and h["X-Frame-Options"] == "DENY" and h["Referrer-Policy"] == "same-origin"
        assert "camera=(self)" in h["Permissions-Policy"] and "no-store" in h["Cache-Control"]


def test_no_inline_scripts_or_handlers_in_any_page():
    folder = Path(__file__).resolve().parent.parent / "smartmess"
    for page in list(folder.glob("templates/*.html")) + [folder / "static" / "planner.html"]:
        text = page.read_text()
        assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", text), f"inline script in {page.name}"
        assert not re.search(r"\son[a-z]+\s*=", text, re.I), f"inline event handler in {page.name}"
        assert "javascript:" not in text.lower(), f"javascript: link in {page.name}"


# ---------- every route ----------
def test_every_route_is_either_public_or_refuses_anonymous_visitors(world):
    app, _, _ = world
    anon, seen = app.test_client(), set()
    for rule, path, methods in routes(app):
        for method in methods:
            seen.add(rule.rule)
            status = send(anon, method, path, json={}).status_code
            assert status < 500, (method, path, status)
            if path not in PUBLIC:
                assert status in (401, 302), f"{method} {path} answered {status} to an anonymous visitor"
    assert len(seen) > 60                                   # the walk really covered the app


def test_every_state_changing_route_requires_a_csrf_token(tmp_path):
    app = make(tmp_path, WTF_CSRF_ENABLED=True)
    try:
        client, unprotected = app.test_client(), []
        for rule, path, methods in routes(app):
            for method in methods & UNSAFE:
                r = send(client, method, path, json={})
                if not (r.status_code == 400 and "out of date" in r.get_data(as_text=True)):   # the CSRF message, not just any 400
                    unprotected.append((method, path))
        assert unprotected == [("POST", "/api/predict")]    # the only exception: the read-only legacy demo calculator
    finally:
        cleanup(app)


def test_malformed_input_never_crashes_any_route(world):
    app, a, _ = world
    admin, student = clients(app, a)
    payloads = [dict(json=[]), dict(json="text"), dict(json=123), dict(json=None), dict(data="{broken", content_type="application/json"),
                dict(data="x=1", content_type="text/plain"),
                dict(json={"date": [], "meal": {}, "name": ["a"], "roll_no": {"a": 1}, "cooked": [1], "token": [1], "choice": {}, "type": [], "year": {}}),
                dict(json={"date": "2026-12-12", "meal": "lunch", "cooked": 10 ** 30, "waste_plates": -10 ** 30, "capacity": 10 ** 30,
                           "safety_margin": 10 ** 400, "min_veg": "9" * 400, "start_date": "2026-12-12", "end_date": "2026-12-12", "name": "N", "type": "festival"}),
                dict(json={"name": "a\u0000b", "roll_no": "A\u0000", "username": "x\u0000y", "mess_name": "\u0000", "notes": "\u0000", "meal": "lunch",
                           "date": "2026-12-12", "official_name": "\u0000", "email": "a\u0000@b.co", "q": "\u0000"})]
    skipped = {"/api/auth/logout"}
    for who in (a, student, admin, app.test_client()):
        for rule, path, methods in routes(app):
            if path in skipped:
                continue
            for method in methods:
                for payload in payloads:
                    kw = payload if method in UNSAFE else {}
                    status = send(who, method, path, **kw).status_code
                    assert status < 500, f"{method} {path} crashed ({status}) on {payload}"
    for query in ("?q=%00", "?q=%27%20OR%201%3D1--&department=%00&year=%00&status=%00", "?start=%00&end=%00&meal=%00&group=%00", "?date=%00&meal=%00"):
        for url in ("/api/students", "/api/analytics", "/api/attendance", "/api/events", "/api/menus", "/api/waste", "/api/recommendations", "/api/dashboard", "/api/waste/context"):
            assert a.get(url + query).status_code < 500, (url, query)


def test_every_route_with_an_id_is_checked_across_colleges(world):
    app, a, b = world
    admin, _ = clients(app, a)
    sid = a.post("/api/students", json={**S1, "roll_no": "A-ONLY"}).get_json()["student"]["id"]
    a.put("/api/menus", json=dict(date="2026-12-14", meal="lunch", name="A menu", veg=True, nonveg=False, dessert=False))
    mid = a.get("/api/menus?start=2026-12-14&end=2026-12-14").get_json()["menus"][0]["id"]
    eid = a.post("/api/events", json=dict(name="A exam", type="exam_internal", start_date="2026-12-14", end_date="2026-12-14")).get_json()["event"]["id"]
    a.post("/api/attendance/manual", json=dict(roll_no="A-ONLY", meal="lunch", choice="veg"))
    aid = a.get("/api/attendance").get_json()["records"][0]["id"]
    a.put("/api/waste", json=dict(date="2026-12-12", meal="lunch", cooked=10, waste_plates=1))
    wid = a.get("/api/waste?start=2026-12-01&end=2026-12-12").get_json()["records"][0]["id"]
    attacks = {
        "/api/students/<int:student_id>": ("PUT", f"/api/students/{sid}", S1),
        "/api/students/<int:student_id>/<action>": ("POST", f"/api/students/{sid}/deactivate", {}),
        "/api/students/<int:student_id>/attendance": ("GET", f"/api/students/{sid}/attendance", None),
        "/api/menus/<int:menu_id>": ("DELETE", f"/api/menus/{mid}", None),
        "/api/attendance/<int:record_id>": ("DELETE", f"/api/attendance/{aid}", None),
        "/api/waste/<int:record_id>": ("DELETE", f"/api/waste/{wid}", None),
    }
    event_attacks = [("PUT", f"/api/events/{eid}", dict(name="HACK", type="festival", start_date="2026-12-14", end_date="2026-12-14")), ("DELETE", f"/api/events/{eid}", None)]
    id_rules = {r.rule for r in app.url_map.iter_rules() if "<int:" in r.rule}
    assert id_rules == set(attacks) | {"/api/events/<int:event_id>", "/api/admin/institutions/<int:inst_id>/<action>"}, "a new id route needs a cross-college test"
    for method, path, payload in [*attacks.values(), *event_attacks]:
        assert send(b, method, path, json=payload).status_code == 404, (method, path)
    assert send(b, "POST", "/api/admin/institutions/1/suspend", json={}).status_code == 403          # owners cannot manage colleges
    # nothing of College A changed
    assert a.get("/api/students?q=A-ONLY").get_json()["students"][0]["name"] == S1["name"] and a.get("/api/students?q=A-ONLY").get_json()["students"][0]["active"]
    assert len(a.get("/api/menus?start=2026-12-14&end=2026-12-14").get_json()["menus"]) == 1
    assert a.get("/api/events?start=2026-12-01&end=2026-12-31").get_json()["events"][0]["name"] == "A exam"
    assert len(a.get("/api/attendance").get_json()["records"]) == 1 and len(a.get("/api/waste?start=2026-12-01&end=2026-12-12").get_json()["records"]) == 1


# ---------- injection and script attacks ----------
def test_sql_injection_strings_are_just_text(world):
    app, a, b = world
    add(a)
    add(b, roll_no="B1", name="Other College Kid")
    for evil in ("' OR '1'='1", "'; DROP TABLE students; --", "%", "_", "\\", "1; SELECT pg_sleep(5)--"):
        r = a.get("/api/students", query_string={"q": evil, "department": evil, "year": evil})
        assert r.status_code == 200 and r.get_json()["students"] == [], evil           # nothing matches, nothing leaks
        assert login(app.test_client(), evil, evil).status_code == 401
        assert app.test_client().post("/api/auth/student/login", json={"affiliation_id": evil, "roll_no": evil, "password": evil}).status_code == 401
    assert len(a.get("/api/students").get_json()["students"]) == 1                     # table intact, no cross-college rows
    with app.app_context():
        assert Student.query.count() == 2


def test_stored_script_text_stays_data(world):
    app, a, _ = world
    payload = "<img src=x onerror=alert(1)><script>alert(2)</script>"
    assert a.post("/api/students", json={**S1, "name": payload, "department": payload}).status_code == 200
    r = a.get("/api/students")
    assert r.mimetype == "application/json" and r.get_json()["students"][0]["name"] == payload and r.headers["X-Content-Type-Options"] == "nosniff"
    for page in ("/students", "/dashboard", "/login", "/student/login"):
        assert payload not in a.get(page).get_data(as_text=True)                       # pages never contain stored text
    assert "alert(1)" not in a.get("/login?next=<script>alert(1)</script>&x=<img onerror=alert(1)>").get_data(as_text=True)
    assert a.post("/api/events", json=dict(name=payload, type="festival", start_date="2026-12-14", end_date="2026-12-14", note=payload)).status_code == 200


# ---------- errors ----------
def test_errors_never_reveal_internals(world, monkeypatch, caplog):
    app, a, _ = world
    r = a.get("/api/does-not-exist")
    assert r.status_code == 404 and r.get_json() == {"ok": False, "error": "Not found."}
    assert a.delete("/api/students").status_code == 405 and a.delete("/api/students").mimetype == "application/json"
    html = a.get("/no-such-page")
    assert html.status_code == 404 and "Traceback" not in html.get_data(as_text=True)
    big = a.post("/api/students/import", data={"file": (io.BytesIO(b"a,b\n" + b"x" * (3 * 1024 * 1024)), "big.csv")})
    assert big.status_code == 413 and "2 MB" in big.get_json()["error"]

    def boom(*args, **kw):
        raise RuntimeError("secret-internal-detail postgresql://user:pw@host/db")
    monkeypatch.setattr("smartmess.waste.counts", boom)
    with caplog.at_level(logging.ERROR):
        r = a.get("/api/waste")
    assert r.status_code == 500 and "secret-internal-detail" not in r.get_data(as_text=True) and r.get_json()["ok"] is False
    assert "secret-internal-detail" in caplog.text                                       # the details go to the server log only


# ---------- secrets, cookies, proxies ----------
@pytest.mark.parametrize("secret", ["", "dev", "short", "change-me-to-a-long-random-string", "secret" + "x" * 40, "a" * 64, "abcabc" * 10])
def test_weak_secret_keys_are_refused(monkeypatch, secret):
    monkeypatch.setenv("SECRET_KEY", secret)
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        create_app(database_url=URL)


@pytest.mark.parametrize("secret", ["3f9a1c07b2d84e65a0c9f1d3b7e2468c5a9d0f31e7b6c284d5a1f9037e6b2c48", "dev" + "Kq8Zr1LmPw4Xv7Tn2Bc5Hd9Fg0Js3Yu6", "secretN7m4Qx1Zb8Vc3Lk6Hd9Fg2Js5Pw0Ty"])
def test_random_keys_are_never_refused_by_their_first_letters(monkeypatch, secret):
    monkeypatch.setenv("SECRET_KEY", secret)
    assert create_app(database_url=URL).config["SECRET_KEY"] == secret


def test_strong_secret_key_is_accepted_and_cookies_are_locked_down(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "3f9a1c07b2d84e65a0c9f1d3b7e2468c5a9d0f31e7b6c284d5a1f9037e6b2c48")
    monkeypatch.setenv("COOKIES_SECURE", "1")
    app = create_app(database_url=URL)
    c = app.config
    assert c["SESSION_COOKIE_SECURE"] and c["SESSION_COOKIE_HTTPONLY"] and c["SESSION_COOKIE_SAMESITE"] == "Lax"
    assert c["SESSION_COOKIE_NAME"] == "__Host-session" and c["PERMANENT_SESSION_LIFETIME"] == timedelta(hours=8)


def test_https_deployment_needs_a_public_address_and_sends_hsts(tmp_path, monkeypatch):
    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    app = make(tmp_path, SESSION_COOKIE_SECURE=True, SESSION_COOKIE_NAME="__Host-session")
    try:
        c = app.test_client()
        register(c)
        approve_all(app)
        https = {"base_url": "https://mess.example"}
        r = c.post("/api/auth/login", json={"username": "ravi", "password": PW}, **https)
        cookie = r.headers["Set-Cookie"]
        assert r.status_code == 200 and "HttpOnly" in cookie and "Secure" in cookie and "SameSite=Lax" in cookie and cookie.startswith("__Host-session=")
        assert "max-age=31536000" in r.headers["Strict-Transport-Security"]
        assert c.post("/api/qr", **https).status_code == 400                             # no PUBLIC_BASE_URL: refuse, change nothing
        assert c.get("/api/qr", **https).get_json()["active"] is False
        monkeypatch.setenv("PUBLIC_BASE_URL", "https://mess.example")
        assert c.post("/api/qr", **https).get_json()["url"].startswith("https://mess.example/scan#t=")
        assert c.post("/api/qr", **https).status_code == 200 and c.get("/api/qr", **https).get_json()["active"] is True
    finally:
        cleanup(app)


@pytest.mark.parametrize("proxies,expected", [("0", "10.1.1.1"), ("1", "203.0.113.9")])
def test_forwarded_ip_is_only_trusted_behind_a_declared_proxy(tmp_path, monkeypatch, proxies, expected):
    monkeypatch.setenv("TRUSTED_PROXIES", proxies)
    shutil.copy(DEFAULT_CSV, tmp_path / "log.csv")
    app = create_app(tmp_path / "log.csv", config={"OPEN_DEMO_LOG": True})
    app.add_url_rule("/_ip", "ip", lambda: __import__("flask").request.remote_addr)
    seen = app.test_client().get("/_ip", environ_base={"REMOTE_ADDR": "10.1.1.1"}, headers={"X-Forwarded-For": "203.0.113.9"})
    assert seen.get_data(as_text=True) == expected                                       # a visitor cannot fake their address


# ---------- accounts and sessions ----------
def test_new_password_ends_every_old_session(world):
    app, a, _ = world
    add(a)
    old, _, _ = activate(app, a)
    old.post("/api/auth/student/login", json={"affiliation_id": "ABC-123", "roll_no": "21CS001", "password": PW})
    assert old.get("/api/student/me").status_code == 200
    new_client, r, _ = activate(app, a, pw="Another#Pass456")                            # owner issues a new code, student sets a new password
    assert r.status_code == 200 and old.get("/api/student/me").status_code == 401        # the old logged-in device is out
    assert new_client.post("/api/auth/student/login", json={"affiliation_id": "ABC-123", "roll_no": "21CS001", "password": "Another#Pass456"}).status_code == 200
    with app.app_context():                                                              # the same for an owner whose password changes
        from werkzeug.security import generate_password_hash
        User.query.filter_by(username="ravi").one().password_hash = generate_password_hash("Changed#Pass789")
        db.session.commit()
    assert a.get("/api/students").status_code == 401


def test_suspending_a_college_logs_its_users_out(world):
    app, a, _ = world
    admin, student = clients(app, a)
    iid = admin.get("/api/admin/institutions").get_json()
    abc = [i["id"] for i in iid if i["affiliation_id"] == "ABC-123"][0]
    assert a.get("/api/students").status_code == 200 and student.get("/api/student/me").status_code == 200
    assert admin.post(f"/api/admin/institutions/{abc}/suspend").status_code == 200
    assert a.get("/api/students").status_code == 401 and student.get("/api/student/me").status_code == 401
    assert login(app.test_client(), "ravi", PW).status_code == 403


def test_activation_codes_cannot_be_guessed(world):
    app, a, _ = world
    add(a)
    sid = find(app, "ABC-123", "21CS001")
    code = a.post(f"/api/students/{sid}/code").get_json()["code"]
    body = {"affiliation_id": "ABC-123", "roll_no": "21CS001", "password": PW, "confirm": PW}
    guesser = app.test_client()
    for n in range(5):
        assert guesser.post("/api/auth/student/activate", json={**body, "code": f"WRONG{n:03d}"}).status_code == 400
    assert guesser.post("/api/auth/student/activate", json={**body, "code": code}).status_code == 400    # the real code is now cancelled too
    fresh = a.post(f"/api/students/{sid}/code").get_json()["code"]
    assert guesser.post("/api/auth/student/activate", json={**body, "code": fresh}).status_code == 200


def test_failed_logins_are_audited_and_limited_per_account(tmp_path):
    app = make(tmp_path, RATELIMIT_ENABLED=True)
    try:
        register(app.test_client())
        approve_all(app)
        codes = []
        for n in range(11):                                  # eleven different addresses attack one account
            c = app.test_client()
            codes.append(c.post("/api/auth/login", json={"username": "Ravi", "password": f"wrong{n}"}, environ_base={"REMOTE_ADDR": f"10.0.0.{n}"}).status_code)
        assert codes[:10] == [401] * 10 and codes[10] == 429
        with app.app_context():
            assert AuditLog.query.filter_by(action="login_failed").count() == 10
    finally:
        cleanup(app)


# ---------- uploads ----------
def sheet(rows):
    book = Workbook()
    ws = book.active
    ws.append(["Name", "Roll Number"])
    for n in range(rows):
        ws.append([f"S{n}", f"R{n}"])
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def test_upload_limits(world, monkeypatch):
    from openpyxl.xml import DEFUSEDXML
    assert DEFUSEDXML, "defusedxml must be installed so spreadsheets cannot carry XML bombs"
    _, a, _ = world
    many = "Name,Roll Number\n" + "".join(f"S{n},R{n}\n" for n in range(5100))
    r = a.post("/api/students/import", data={"file": (io.BytesIO(many.encode()), "s.csv")})
    assert r.status_code == 400 and "5000" in r.get_json()["error"]
    started = time.time()
    r = a.post("/api/students/import", data={"file": (io.BytesIO(sheet(5100)), "s.xlsx")})
    assert r.status_code == 400 and "5000" in r.get_json()["error"] and time.time() - started < 20
    assert a.post("/api/students/import", data={"file": (io.BytesIO(b"PK\x03\x04 not a real spreadsheet"), "s.xlsx")}).status_code == 400
    monkeypatch.setattr("smartmess.students.MAX_UNZIPPED", 500)                         # pretend this sheet expands to a huge size
    r = a.post("/api/students/import", data={"file": (io.BytesIO(sheet(10)), "s.xlsx")})
    assert r.status_code == 400 and "too large" in r.get_json()["error"]
    assert a.get("/api/students").get_json()["students"] == []                          # nothing was half-imported


def test_operator_can_reset_a_forgotten_owner_password(world):
    app, a, _ = world
    runner = app.test_cli_runner()
    assert a.get("/api/students").status_code == 200
    weak = runner.invoke(args=["reset-password", "--username", "ravi", "--password", "short", "--password", "short"])
    assert weak.exit_code != 0 and "10 characters" in weak.output
    assert runner.invoke(args=["reset-password", "--username", "nobody", "--password", "Brand#New12345", "--password", "Brand#New12345"]).exit_code != 0
    ok = runner.invoke(args=["reset-password", "--username", "Ravi", "--password", "Brand#New12345", "--password", "Brand#New12345"])
    assert ok.exit_code == 0 and "Password changed" in ok.output
    assert a.get("/api/students").status_code == 401                              # the old session is gone
    assert login(app.test_client(), "ravi", PW).status_code == 401 and login(app.test_client(), "ravi", "Brand#New12345").status_code == 200
    with app.app_context():
        assert AuditLog.query.filter_by(action="password_reset_by_operator").count() == 1


def test_create_admin_command_works_and_enforces_the_password_rules(world):
    app, _, _ = world
    runner = app.test_cli_runner()
    bad = runner.invoke(args=["create-admin", "--username", "second", "--email", "s@x.io", "--password", "short", "--password", "short"])
    assert bad.exit_code != 0 and "10 characters" in bad.output
    good = runner.invoke(args=["create-admin", "--username", "Second", "--email", "S@x.io", "--password", "Admin#Pass456", "--password", "Admin#Pass456"])
    assert good.exit_code == 0 and "Administrator created" in good.output
    assert login(app.test_client(), "second", "Admin#Pass456").get_json()["role"] == "admin"


def test_https_requests_must_come_from_the_same_site(tmp_path):
    app = make(tmp_path, WTF_CSRF_ENABLED=True, SESSION_COOKIE_SECURE=True, SESSION_COOKIE_NAME="__Host-session")
    try:
        c, https = app.test_client(), {"base_url": "https://mess.example"}
        token = c.get("/api/csrf", **https).get_json()["token"]
        post = lambda referer=None: c.post("/api/auth/login", json={"username": "root", "password": "Admin#Pass123"},
                                           headers={"X-CSRFToken": token, **({"Referer": referer} if referer else {})}, **https)
        assert post().status_code == 400                                   # no Referer
        assert post("https://evil.example/login").status_code == 400       # another website tricking a logged-in user
        assert post("https://mess.example/login").status_code == 200       # the real page
    finally:
        cleanup(app)
