# Smart Mess

Meal attendance, veg and non-veg demand prediction, cooking recommendations and food-waste tracking for college hostel messes. Many colleges can use one deployment; each college's data is private to it.

**Honest status:** all features below are built and tested, but the system has not yet run with a real college. The prediction models learn from *your* attendance, so for the first weeks it gives no number, then a rough average, and only after about four weeks of data does it compare trained models. Its accuracy on real data is unproven. The page at `/demo` uses synthetic data and is only a layout preview.

## What it does
- **Colleges:** registration with duplicate prevention, administrator approval, owner login, profile, password change.
- **Students:** add or import (CSV, Excel), one-time activation codes, student login, own attendance history.
- **Attendance:** college QR code, student scan with Veg / Non-veg choice, meal-time windows, duplicate and fraud checks, manual entry.
- **Planning:** daily and weekly menus, special meals, exams, festivals and other events.
- **Prediction:** veg and non-veg demand per meal, with clear "not enough data" and "preliminary" levels and honest model comparison.
- **Cooking:** recommended servings = expected demand + a safety margin you set, never above your student capacity; saved and later compared with what happened.
- **Waste:** record cooked, wasted and short plates; comparison with earlier meals; findings from your own records.
- **Reports:** dashboard, analytics with filters, CSV and PDF export.

## Run it on your computer
Needs Python 3.12 or newer and PostgreSQL.
```
pip install -r requirements.txt
cp .env.example .env        # then edit: DATABASE_URL and SECRET_KEY (see the comments inside)
flask --app app db upgrade
flask --app app create-admin
python app.py               # http://localhost:5000
```
Register a college at `/register`, log in at `/login` as the administrator and approve it at `/admin`, then log in as the owner.

## Test it
```
pip install -r requirements-dev.txt
createdb smartmess_test     # an EMPTY database: the tests delete its tables when they finish
export TEST_DATABASE_URL=postgresql://USER:PASSWORD@localhost:5432/smartmess_test
python -m pytest
```
Without `TEST_DATABASE_URL` the database tests are skipped. After starting a server you can also run `python scripts/smoke_test.py basic http://localhost:5000`.

## Put it online
See **DEPLOYMENT.md** (Render, step by step, with backups and a go-live checklist) and **SECURITY.md** (what was checked and the known limits).

## Settings (environment variables)
| Name | Meaning |
|---|---|
| `DATABASE_URL` | PostgreSQL address (required) |
| `SECRET_KEY` | Random, 32 or more characters (required; weak values are refused) |
| `COOKIES_SECURE` | `1` online with HTTPS (default), `0` only on your own computer |
| `PUBLIC_BASE_URL` | Your website address, printed inside the QR code (required online) |
| `TRUSTED_PROXIES` | Number of proxies in front of the app (Render: `1`) |
| `MESS_TIMEZONE` | Default `Asia/Kolkata`; decides the current meal |
| `RATELIMIT_STORAGE_URI` | Redis address, needed when running more than one worker |
| `WEB_CONCURRENCY`, `GUNICORN_THREADS`, `PORT` | Server size and port |

## Project layout
```
smartmess/        the application (one file per area: auth, students, attendance, menus, demand, recommendations, waste, analytics, profile)
smartmess/ml/     prediction code (no web or database code)
smartmess/templates, smartmess/static/   pages, scripts, styles, Chart.js (MIT, included)
migrations/       database changes, applied in order
tests/            automated tests
scripts/          smoke_test.py, backup.sh, restore.sh
```
Design documents: PRD.md, ARCHITECTURE.md, DATABASE.md, API.md, DESIGN.md, AGENTS.md, IMPLEMENTATION_PLAN.md.
The original sample-data tools (`generate_data.py`, `data/`) remain for the `/demo` page only.
