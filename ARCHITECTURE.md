# Architecture

## Before restructuring
- `app.py`: Flask, 6 routes, static frontend.
- `train.py`: trains 5 scikit-learn models in memory at start and after every log.
- `menu.py`: one hard-coded weekly menu (IIIT Bhubaneswar).
- `data/mess_log.csv`: storage. `generate_data.py` creates it (synthetic).
- `static/`: plain HTML, CSS, JS. gunicorn listed for Render; no deploy config in repo.

## Findings (input validation, duplicates, date and .gitignore now fixed; /api/log still has no login)
| Severity | Issue |
|---|---|
| High | `/api/log` is open to anyone; negative and duplicate entries are saved (tested). |
| High | Bad input returns HTTP 500 (tested). |
| High | CSV writes on a host with a temporary disk are lost on restart or redeploy. |
| Medium | With several workers, each holds its own models after retraining. |
| Medium | Best model and safety margin are chosen on the same test set that reports results, so figures are optimistic. |
| Medium | Frontend "tomorrow" uses UTC; in India it is wrong before 05:30. |
| Low | `static/u.gitignore` is misnamed and misplaced, so `__pycache__` is committed. |
| Low | Dependencies unpinned; code is densely packed; no tests. |

## Target
Keep Flask, scikit-learn and the plain frontend (no framework migration needed).

    smartmess/
      __init__.py        app factory, config from environment
      models/            SQLAlchemy models
      auth/ students/ attendance/ menus/ events/ waste/ reports/   blueprints
      ml/                features.py, train.py, predict.py
      templates/ static/
    migrations/
    tests/

- PostgreSQL, Flask-Migrate, Flask-Login, Flask-WTF (CSRF), Flask-Limiter.
- Tenant ID always comes from the server session.
- Models are per college, trained outside the request and versioned.
- With little history, fall back to weekday averages and label results preliminary.

## Demand prediction (Phase 8)
`smartmess/ml/demand.py` has no Flask or database code. `smartmess/demand.py` loads one college's attendance, menus and events,
and caches model fits in memory per college and data version. Features: weekday, meal, menu flags, event flags, attendance of the
same meal 7 days earlier, and the average of the last 7 same-meal records. Not yet used: previous food waste (Phase 10).
Thresholds 7 and 28 are judgement calls, kept as constants (MIN_OBS, MODEL_OBS).
The older sample-data planner at `/` is unchanged and still uses the synthetic CSV.

## Waste and insights (Phase 10)
`smartmess/insights.py` is pure Python (no database, no machine learning): it turns a college's attendance and waste records into findings,
each with the number of records it rests on. `smartmess/waste.py` loads the records and serves them. The previous meal's waste share is also a
model feature (`prev_waste`), taken only from earlier meals.

## Analytics (Phase 11)
`smartmess/analytics.py` collects one row per (date, meal) from attendance, saved recommendations and waste records, then aggregates them
(pure functions `aggregate` and `summarise`). Charts use Chart.js 4.4.7 (MIT), copied into `smartmess/static/vendor/` so no CDN is needed.
PDF reports use ReportLab. CSV cells that start like a formula are prefixed with an apostrophe.

## Production (Phase 13)
`gunicorn.conf.py` (2 workers x 4 threads by default, 120 s timeout), `render.yaml` (web service plus PostgreSQL), `/healthz`,
`scripts/` (smoke test, backup, restore) and `.github/workflows/tests.yml` (tests, bandit and pip-audit on every push, with a PostgreSQL service).
Each worker keeps its own model cache and rate-limit counters unless `RATELIMIT_STORAGE_URI` is set.
