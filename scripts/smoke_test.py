#!/usr/bin/env python3
"""Checks a running Smart Mess server over real HTTP.

  basic    read-only checks, safe to run against your live site:
             python scripts/smoke_test.py basic https://your-site.onrender.com
  journey  walks through a whole college's life (register, approve, students, QR scan, menus, waste, reports).
           It CREATES data, so use it only on your computer or a test copy, never on the live site:
             python scripts/smoke_test.py journey http://127.0.0.1:5000 --admin-user admin --admin-password '...'
           The server must run with COOKIES_SECURE=0 and PUBLIC_BASE_URL set.
"""
import argparse
import sys
import time
from datetime import date, timedelta

import requests

failed = []


def check(name, condition, detail=""):
    print(("  ok   " if condition else "  FAIL ") + name + (f"   [{detail}]" if detail and not condition else ""))
    if not condition:
        failed.append(name)
    return condition


class Client:
    def __init__(self, base):
        self.base, self.s = base.rstrip("/"), requests.Session()

    def call(self, method, path, **kw):
        headers = kw.pop("headers", {})
        if method != "GET":
            headers["X-CSRFToken"] = self.s.get(self.base + "/api/csrf", timeout=30).json()["token"]
        return self.s.request(method, self.base + path, headers=headers, timeout=60, **kw)

    def get(self, path, **kw):
        return self.call("GET", path, **kw)

    def post(self, path, **kw):
        return self.call("POST", path, **kw)

    def put(self, path, **kw):
        return self.call("PUT", path, **kw)


def basic(base):
    print("Basic checks on", base)
    c = Client(base)
    r = c.get("/healthz")
    check("health check answers ok", r.status_code == 200 and r.json() == {"status": "ok"}, r.text[:80])
    home = c.get("/")
    check("landing page loads", home.status_code == 200 and "Register your college mess" in home.text)
    for page in ("/login", "/register", "/student/login"):
        check(f"{page} loads", c.get(page).status_code == 200)
    h = home.headers
    check("security headers are present", "script-src 'self'" in h.get("Content-Security-Policy", "") and h.get("X-Content-Type-Options") == "nosniff"
          and h.get("X-Frame-Options") == "DENY")
    if base.startswith("https://"):
        check("HSTS is sent over https", "max-age" in h.get("Strict-Transport-Security", ""))
    else:
        print("  note  not https: HSTS and secure cookies are not checked")
    check("nobody is logged in by default", c.get("/api/me").json() == {"user": None})
    check("private data is refused to visitors", c.get("/api/students").status_code == 401 and c.get("/api/analytics").status_code == 401)
    r = c.get("/api/no-such-thing")
    check("unknown address gives a clean error", r.status_code == 404 and r.json().get("ok") is False)
    check("pages are not cached", "no-store" in c.get("/api/me").headers.get("Cache-Control", ""))


def journey(base, admin_user, admin_password):
    basic(base)
    print("\nJourney on", base)
    stamp = str(int(time.time()))
    today, yesterday, tomorrow = date.today(), date.today() - timedelta(days=1), date.today() + timedelta(days=1)

    def register(client, tag):
        body = dict(mess_name=f"Smoke {tag} Mess", official_name=f"Smoke Test College {tag} {stamp}", affiliation_id=f"SMK-{tag}-{stamp}",
                    owner_name="Smoke Owner", email=f"smoke-{tag.lower()}-{stamp}@example.com", mobile="9876543210",
                    username=f"smoke_{tag.lower()}_{stamp}", password="Smoke#Test12345", confirm="Smoke#Test12345", capacity="200")
        return body, client.post("/api/auth/register", json=body)

    one, two, admin, student = Client(base), Client(base), Client(base), Client(base)
    body, r = register(one, "A")
    check("college registers", r.status_code == 200, r.text[:100])
    check("the same college cannot register twice", register(one, "A")[1].status_code in (400, 409))
    body_dup = dict(body, official_name=body["official_name"].upper().replace(" ", "  "), affiliation_id="OTHER-" + stamp, username="x" + body["username"], email="x" + body["email"])
    check("changing capital letters and spaces does not make a second account", one.post("/api/auth/register", json=body_dup).status_code == 409)
    r = one.post("/api/auth/login", json={"username": body["username"], "password": body["password"]})
    check("owner cannot log in before approval", r.status_code == 403)
    check("administrator logs in", admin.post("/api/auth/login", json={"username": admin_user, "password": admin_password}).status_code == 200)
    colleges = admin.get("/api/admin/institutions").json()
    mine = [x for x in colleges if x["affiliation_id"] == body["affiliation_id"]][0]
    check("administrator approves the college", admin.post(f"/api/admin/institutions/{mine['id']}/approve").status_code == 200)
    check("owner logs in after approval", one.post("/api/auth/login", json={"username": body["username"], "password": body["password"]}).status_code == 200)

    r = one.put("/api/attendance/windows", json={"breakfast": ["00:00", "08:00"], "lunch": ["08:00", "16:00"], "dinner": ["16:00", "23:59"]})
    check("meal times set (all day, so the scan works now)", r.status_code == 200)
    r = one.post("/api/students", json={"name": "Smoke Student", "roll_no": "S001", "department": "CSE", "year": "2"})
    code = r.json().get("code")
    check("owner adds a student and gets an activation code", r.status_code == 200 and bool(code))
    csv_file = "Name,Roll Number,Department,Year\nImport One,S002,CSE,1\nImport Two,S003,ECE,2\nBad Row,,CSE,1\n"
    r = one.post("/api/students/import", files={"file": ("students.csv", csv_file)})
    check("CSV import adds two students and skips the bad row", r.json().get("created") == 2 and len(r.json().get("skipped", [])) == 1, r.text[:120])
    r = student.post("/api/auth/student/activate", json={"affiliation_id": body["affiliation_id"], "roll_no": "S001", "code": code, "password": "Student#Pass123", "confirm": "Student#Pass123"})
    check("student activates the account", r.status_code == 200, r.text[:100])
    r = student.post("/api/auth/student/login", json={"affiliation_id": body["affiliation_id"], "roll_no": "S001", "password": "Student#Pass123"})
    check("student logs in", r.status_code == 200)

    r = one.post("/api/qr")
    token = r.json()["url"].split("#t=")[1] if r.status_code == 200 else ""
    check("owner creates the QR code", r.status_code == 200 and r.json()["image"].startswith("data:image/png"), r.text[:100])
    r = student.post("/api/attendance/scan", json={"token": token, "choice": "veg"})
    check("student scan marks attendance", r.status_code == 200 and r.json().get("ok"), r.text[:120])
    check("a second scan is refused", student.post("/api/attendance/scan", json={"token": token, "choice": "veg"}).status_code == 409)
    check("a made-up QR code is refused", student.post("/api/attendance/scan", json={"token": "x" * 43, "choice": "veg"}).status_code == 400)
    check("owner sees the attendance", one.get(f"/api/attendance?date={today}").json()["counts"]["total"] == 1)
    r = one.post("/api/attendance/manual", json={"roll_no": "S002", "meal": "dinner", "choice": "nonveg"})
    check("owner marks a student manually", r.status_code == 200)

    r = one.put("/api/menus", json={"date": str(today), "meal": "lunch", "name": "Rice, Dal, Egg Curry", "veg": True, "nonveg": True, "dessert": False})
    check("menu saved", r.status_code == 200)
    r = one.post("/api/events", json={"name": "Internal exam", "type": "exam_internal", "start_date": str(tomorrow), "end_date": str(tomorrow)})
    check("event saved", r.status_code == 200)
    r = one.post("/api/demand/predict", json={"date": str(tomorrow), "meal": "lunch"})
    check("a new college gets NO invented prediction", r.status_code == 200 and r.json()["status"] == "insufficient" and r.json()["total"] is None, r.text[:150])
    r = one.post("/api/recommendations", json={"date": str(tomorrow), "meal": "lunch", "adjust_veg": 100, "adjust_nonveg": 80})
    check("more meals than the college has students is refused", r.status_code == 400)
    r = one.post("/api/recommendations", json={"date": str(tomorrow), "meal": "lunch", "adjust_veg": 2, "adjust_nonveg": 1, "save": True})
    rec = r.json().get("recommendation") or {}
    check("recommendation is saved and never exceeds the 3 students", r.status_code == 200 and rec.get("total") == 3 and rec.get("limited_by_capacity") is True, r.text[:150])
    r = one.put("/api/waste", json={"date": str(yesterday), "meal": "lunch", "cooked": 180, "waste_plates": 20, "shortage": 0})
    check("waste record saved", r.status_code == 200)
    check("waste insights load", one.get("/api/waste/insights").status_code == 200)
    r = one.get(f"/api/analytics?start={yesterday}&end={today}")
    check("analytics add up", r.status_code == 200 and r.json()["summary"]["attendance"] == 2 and r.json()["summary"]["waste_plates"] == 20, r.text[:200])
    check("dashboard loads", one.get(f"/api/dashboard?date={today}").status_code == 200)
    csv = one.get(f"/api/reports/export?format=csv&start={yesterday}&end={today}")
    check("CSV report downloads", csv.status_code == 200 and csv.text.lstrip("\ufeff").startswith("Period,Meals"))
    pdf = one.get(f"/api/reports/export?format=pdf&start={yesterday}&end={today}")
    check("PDF report downloads", pdf.status_code == 200 and pdf.content[:4] == b"%PDF")
    for page in ("/dashboard", "/students", "/attendance", "/menus", "/events", "/predictions", "/recommendations", "/waste", "/analytics", "/profile"):
        check(f"owner page {page} opens", one.get(page).status_code == 200)

    other_body, r = register(two, "B")
    mine2 = [x for x in admin.get("/api/admin/institutions").json() if x["affiliation_id"] == other_body["affiliation_id"]][0]
    admin.post(f"/api/admin/institutions/{mine2['id']}/approve")
    two.post("/api/auth/login", json={"username": other_body["username"], "password": other_body["password"]})
    first_student = one.get("/api/students?q=S001").json()["students"][0]["id"]
    check("a second college sees none of the first college's students", two.get("/api/students").json()["students"] == [])
    check("a second college cannot change them", two.put(f"/api/students/{first_student}", json={"name": "Hacked", "roll_no": "S001"}).status_code == 404
          and two.post(f"/api/students/{first_student}/deactivate").status_code == 404)
    check("a second college sees none of the attendance or reports", two.get(f"/api/analytics?start={yesterday}&end={today}").json()["summary"]["attendance"] == 0)

    other_device = Client(base)
    other_device.post("/api/auth/student/login", json={"affiliation_id": body["affiliation_id"], "roll_no": "S001", "password": "Student#Pass123"})
    r = student.post("/api/auth/password", json={"current_password": "Student#Pass123", "new_password": "Student#Pass456", "confirm": "Student#Pass456"})
    check("student changes the password", r.status_code == 200 and student.get("/api/student/me").status_code == 200)
    check("the student's other device is signed out", other_device.get("/api/student/me").status_code == 401)
    one.post("/api/auth/logout")
    check("owner logs out", one.get("/api/students").status_code == 401)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=["basic", "journey"])
    p.add_argument("base_url")
    p.add_argument("--admin-user")
    p.add_argument("--admin-password")
    a = p.parse_args()
    if a.mode == "basic":
        basic(a.base_url)
    else:
        if not (a.admin_user and a.admin_password):
            sys.exit("journey needs --admin-user and --admin-password")
        journey(a.base_url, a.admin_user, a.admin_password)
    print(f"\n{'ALL CHECKS PASSED' if not failed else str(len(failed)) + ' CHECK(S) FAILED: ' + '; '.join(failed)}")
    sys.exit(1 if failed else 0)
