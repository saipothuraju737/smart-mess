# API

## Existing
| Route | Purpose | Notes |
|---|---|---|
| GET / | Frontend | |
| GET /api/menu | Weekly menu | |
| GET /api/metrics | Model metrics, back-test | |
| GET /api/stats | Average served by day and meal | |
| POST /api/predict | date, meal, special, nonveg, dessert, exam, festival, model?, current? | validated |
| POST /api/log | date, meal, prepared, served, leftover_kg?, exam, festival | validated, no auth yet |

## Planned (session auth, CSRF on writes, institution from session)
- /api/auth: register, login, logout, reset
- /api/admin/institutions: approve
- /api/students: CRUD, import
- /api/attendance: scan, manual, history
- /api/qr: generate, revoke
- /api/menus, /api/events: CRUD
- /api/predictions, /api/records, /api/reports

Errors: `{"error": {"code", "message"}}` with 400, 401, 403, 404, 409 or 429. Other colleges' records return 404.

## Implemented in Phase 4
| Route | Access |
|---|---|
| GET /api/csrf, GET /api/me | public |
| POST /api/auth/register | public, 5/hour |
| POST /api/auth/login | public, 10/minute |
| POST /api/auth/logout | logged in |
| GET /api/admin/institutions | admin |
| POST /api/admin/institutions/<id>/approve or suspend | admin |
| POST /api/log | admin only (shared demo data) |

All POST requests except /api/predict need the `X-CSRFToken` header (from /api/csrf). Create the first admin with `flask --app app create-admin`.

## Implemented in Phase 5
Owner (own college only; other colleges' records return 404):
GET/POST /api/students, PUT /api/students/<id>, POST /api/students/<id>/deactivate|activate|code,
POST /api/students/import (.csv/.xlsx, max 2 MB, 5000 rows), GET /api/students/<id>/attendance.

Student: POST /api/auth/student/activate (10/hour), POST /api/auth/student/login (10/minute),
GET /api/student/me, GET /api/student/attendance (own records only).

Pages: /students, /student, /student/login, /student/activate.

## Implemented in Phase 6
Owner: GET/POST /api/qr (POST creates a new code and revokes the old one), POST /api/qr/revoke,
GET/PUT /api/attendance/windows, GET /api/attendance?date=&meal=, POST /api/attendance/manual, DELETE /api/attendance/<id>.

Student: GET /api/attendance/now, POST /api/attendance/scan {token, choice: veg|nonveg} (20/minute per student).
The server decides the meal from the current time and the college's meal windows; the client cannot choose it.

Pages: /attendance (owner), /scan (student; the QR link is /scan#t=TOKEN, kept in the URL fragment so it never reaches server logs).

Environment: MESS_TIMEZONE (default Asia/Kolkata), PUBLIC_BASE_URL (the address printed inside the QR code).

## Implemented in Phase 7 (owner only, own college only)
Menus: GET /api/menus?start=&end=&special=1 (max 93 days), PUT /api/menus (create or update one meal), DELETE /api/menus/<id>, POST /api/menus/copy {from, to} (copies a week, never overwrites).
Events: GET /api/events?start=&end=&type=, POST /api/events, PUT/DELETE /api/events/<id>.
Event types: exam_internal, exam_semester, festival, holiday, college_event, special_food, other. Impact (reduced, increased, none, unknown) is a note only.
Pages: /menus, /events.

## Implemented in Phase 8 (owner only, own college only)
GET /api/demand/status: meals recorded per meal type and the prediction level (none, preliminary, model).
GET /api/demand/performance: model comparison (MAE, MSE, RMSE, R2) once a meal has 28 recorded days.
POST /api/demand/predict {date, meal, min_veg?, min_nonveg?, adjust_veg?, adjust_nonveg?} (30/minute).
Page: /predictions.

Levels: fewer than 7 recorded days for that meal gives no number; 7 to 27 gives a preliminary average; 28 or more compares the
Weekday average baseline with Linear Regression, Decision Tree, Random Forest, Gradient Boosting and KNN by walk-forward validation,
and uses a model only if it beats the baseline. Only attendance dated before the requested day is used. Veg + non-veg never exceeds
active students.

## Implemented in Phase 9 (owner only, own college only)
GET/PUT /api/settings {safety_margin 0-50, capacity 1-20000}.
POST /api/recommendations {date, meal, min_*, adjust_*, save?}: returns the prediction and the recommendation
(expected demand + safety margin, rounded up per food type, limited to min(active students, capacity)). With save=true it stores one
recommendation per meal (a new save replaces the old one), allowed from yesterday up to 14 days ahead.
GET /api/recommendations?start=&end=: saved recommendations with the actual veg and non-veg attendance and a covered / shortage-risk result.
Page: /recommendations.

## Implemented in Phase 10 (owner only, own college only)
PUT /api/waste {date, meal, cooked, waste_plates, shortage?, waste_kg?, veg_waste_plates?, nonveg_waste_plates?, notes?}: one record per meal, saving again replaces it.
Served plates = cooked - wasted. Weight is optional and is never estimated. Dates: today or earlier, within one year.
GET /api/waste?start=&end= (default last 30 days): records with the saved prediction and recommendation, recorded attendance and the change since the previous record of the same meal.
GET /api/waste/context?date=&meal=: recommendation and attendance for the form, plus any existing record.
GET /api/waste/insights: totals, a 14-day versus previous-14-day trend, and findings (high-waste meals, cooking above the recommendation, shortage trend,
quiet weekdays, special-day demand, popular and unpopular menus). A finding appears only if at least 3 records back it (5 for high-waste meals).
DELETE /api/waste/<id>. Page: /waste.

## Implemented in Phase 11 (owner only, own college only)
GET /api/analytics?start=&end=&meal=&event_type=&group=day|week|month (at most 366 days): summary (attendance, veg share, waste, shortages,
prediction vs actual, waste change against the previous period of the same length) and report rows.
GET /api/reports/export?format=csv|pdf with the same filters.
GET /api/dashboard?date=&meal=: students, per-meal expected / recommended / actual / cooked / wasted, alerts, 14-day series, 30-day prediction performance.
Pages: / (landing), /dashboard, /analytics. The sample-data planner moved from / to /demo.

## Changes in Phase 12
All errors now return `{"ok": false, "error": "..."}` with the right status (400, 401, 403, 404, 405, 413, 429, 500) and no internal details.
Operator commands: `flask --app app create-admin`, `flask --app app reset-password`. See SECURITY.md for settings and limits.

## Added in Phase 13
GET /healthz: public, returns only {"status": "ok"} (200) or {"status": "unavailable"} (503).
POST /api/auth/password {current_password, new_password, confirm}: any logged-in user; other devices are signed out; 5 tries per 15 minutes.
GET/PUT /api/profile (owner): name and mobile only. Page: /profile.
