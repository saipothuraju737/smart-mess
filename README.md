# 🍛 Smart Mess

**Intelligent meal planning and food-waste reduction for college hostel messes.**
Students scan a QR code at mealtime, the system learns how many will eat Veg and Non-veg, and the mess owner gets a cooking recommendation, then tracks how much food was actually wasted.

> **Status:** built and tested (218 automated tests), deployed on Render. It has not yet run with a real college over weeks, so prediction accuracy on real data is still unproven. See [Honest status](#honest-status).

---

## 🌐 Live demo

**Website:**https://smart-mess-cbis.onrender.com/admin

| What | Where | Login |
|---|---|---|
| Sample planner (synthetic data, no login) | `/demo` | none |
| Mess owner dashboard | `/login` | `<demo owner username>` / `<demo owner password>` |
| Student view | `/student/login` | College ID `<DEMO-ID>`, roll number `<roll>`, password `<password>` |
| Register a new college | `/register` | needs administrator approval before login |

**A quick tour (about 3 minutes)**
1. Open the **sample planner** (`/demo`) to see the prediction layout on synthetic data.
2. Log in as the **demo owner** and look at the **Dashboard** and **Analytics** pages.
3. Open **Attendance**, create the QR code, then scan it on a phone as the demo student and choose Veg or Non-veg.
4. Open **Cooking** and press *Calculate*: expected Veg and Non-veg demand plus a safety margin.
5. Record a meal on the **Waste** page and see the comparison with earlier meals.
6. Download the report as **CSV or PDF** from Analytics.

> ⚠️ **The demo contains made-up sample data only.** Please do not enter real names, roll numbers or phone numbers. The demo data may be reset at any time. If the site is hosted on a plan that sleeps when idle, the first page can take up to a minute to load.

<!--
Take the screenshots, save them in docs/screenshots/, then delete the first and last lines of this comment block to show them:
## 📸 Screenshots
| Landing page | Owner dashboard | Analytics |
|---|---|---|
| ![Landing](docs/screenshots/landing.png) | ![Dashboard](docs/screenshots/dashboard.png) | ![Analytics](docs/screenshots/analytics.png) |
| QR attendance | Cooking recommendation | Waste tracking |
| ![Attendance](docs/screenshots/attendance.png) | ![Cooking](docs/screenshots/cooking.png) | ![Waste](docs/screenshots/waste.png) |
-->

---

## The problem
In most hostel messes the quantity to cook is a guess. Cook too much and food is wasted; cook too little and students go hungry. Smart Mess replaces the guess with the college's own attendance records.

## What it does
| Area | Features |
|---|---|
| **Colleges** | Registration with duplicate prevention, administrator approval, private data per college, owner profile, password change |
| **Students** | Add or import (CSV or Excel), one-time activation codes, student login, own attendance history |
| **Attendance** | College QR code, scan with a Veg or Non-veg choice, meal-time windows, duplicate and fraud checks, manual entry for students without a phone |
| **Planning** | Daily and weekly menus, copy last week, special meals, exams, festivals and other events |
| **Prediction** | Veg and non-veg demand per meal, honest "not enough data" and "preliminary" levels, model comparison with MAE, MSE, RMSE and R² |
| **Cooking** | Recommended servings = expected demand + a safety margin you set, never above your student capacity |
| **Waste** | Cooked, wasted and short plates, comparison with earlier meals, findings from your own records |
| **Reports** | Dashboard, analytics with date, meal and event filters, CSV and PDF export |

## How it works

```mermaid
flowchart LR
  subgraph Users
    O["Mess owner"]
    S["Student"]
    A["Platform admin"]
  end
  O & S & A -->|"HTTPS"| P["Hosting proxy (Render)"]
  P --> G["Gunicorn: 2 workers x 4 threads"]
  subgraph App["Flask application"]
    SEC["Security layer: headers, CSRF, rate limits, safe error pages"]
    AU["Auth: sessions, roles, college filter"]
    BP["Feature modules: students, attendance, menus, demand, recommendations, waste, analytics, profile"]
    ML["Prediction code: pandas + scikit-learn"]
    RP["Reports: CSV and PDF (ReportLab)"]
    QR["QR codes (segno)"]
  end
  G --> SEC --> AU --> BP
  BP --> ML
  BP --> RP
  BP --> QR
  BP -->|"SQLAlchemy"| DB[("PostgreSQL")]
```

### From attendance to a cooking recommendation
```mermaid
flowchart TD
  A["Recorded attendance, Veg and Non-veg"] --> F
  M["Menus"] --> F
  E["Events: exams, festivals"] --> F
  W["Past waste records"] --> F
  F["Features: weekday, meal, menu, events, same meal last week, recent average, previous waste"] --> L{"Recorded days for this meal"}
  L -->|"under 7"| N["No number is given"]
  L -->|"7 to 27"| P["Preliminary: weekday or recent average with a likely range"]
  L -->|"28 or more"| C["Compare 6 methods by walk-forward validation. A model is used only if it beats the weekday average"]
  P --> D["Expected Veg and Non-veg demand"]
  C --> D
  N --> O["Owner's own minimums or fixed numbers"]
  D --> R["Add the safety margin, round up per food type, limit to student capacity"]
  O --> R
  R --> V["Saved recommendation"]
  V --> X["After the meal: compared with actual attendance, cooked plates and waste"]
```
Example: expected 180 Veg and 170 Non-veg with a 5% margin gives **189 + 179 = 368** servings.
More diagrams (data privacy, QR scan, database, deployment) are in **[ARCHITECTURE.md](ARCHITECTURE.md)**.

## Tech stack
| Layer | Technology |
|---|---|
| Backend | Python 3.12, Flask, SQLAlchemy, Flask-Migrate, Flask-Login, Flask-WTF, Flask-Limiter |
| Database | PostgreSQL 16 (13 tables, 7 migrations) |
| Machine learning | pandas, NumPy, scikit-learn (Linear Regression, Decision Tree, Random Forest, Gradient Boosting, KNN) |
| Front end | Plain HTML, CSS and JavaScript, Chart.js (included locally) |
| Reports and QR | ReportLab (PDF), segno (QR codes), openpyxl (Excel import) |
| Server and hosting | Gunicorn, Render, GitHub Actions |

## Run it on your computer
Needs Python 3.12 or newer and PostgreSQL.
```bash
pip install -r requirements.txt
cp .env.example .env        # edit DATABASE_URL and SECRET_KEY (instructions are inside the file)
flask --app app db upgrade
flask --app app create-admin
python app.py               # http://localhost:5000
```
Register a college at `/register`, log in as the administrator and approve it at `/admin`, then log in as the owner.

## Tests
```bash
pip install -r requirements-dev.txt
createdb smartmess_test     # an EMPTY database: the tests delete its tables when they finish
export TEST_DATABASE_URL=postgresql://USER:PASSWORD@localhost:5432/smartmess_test
python -m pytest            # 218 tests
```
They cover colleges not seeing each other's data (every route is attacked from a second college), login and CSRF on every route, hostile input, prediction logic with no use of future data, and the cooking and waste calculations. `python scripts/smoke_test.py basic https://YOUR-SITE` checks a running site.

## Deploy
Step-by-step instructions for Render, backups and a go-live checklist are in **[DEPLOYMENT.md](DEPLOYMENT.md)**.

## Security
Passwords are hashed, sessions expire, every state-changing request needs a CSRF token, logins and scans are rate limited, QR codes are checked server-side, and uploads are size limited. What was checked, what was found and fixed, and the known limits are in **[SECURITY.md](SECURITY.md)**. This is my own review, not an independent audit.

## Project structure
```
smartmess/            application code (one file per area)
smartmess/ml/         prediction code (no web or database code)
smartmess/templates/  pages        smartmess/static/  scripts, styles, Chart.js
migrations/           database changes     tests/    automated tests
scripts/              smoke_test.py, backup.sh, restore.sh
render.yaml           Render blueprint     gunicorn.conf.py   server settings
```

## Honest status
- **Built and tested:** everything in the feature table above.
- **Not yet proven:** prediction accuracy on a real college (it needs a few weeks of real attendance), and the layout on every phone.
- **Not built:** forgot-password by email (an operator command exists), a rotating QR code, PostgreSQL row-level security, student data deletion and export, a phone navigation drawer.
- **Known limit:** a printed QR code can be photographed and shared. Only students of the same college can still mark attendance, and only at mealtime.

## Documentation
[PRD](PRD.md) · [Architecture](ARCHITECTURE.md) · [Database](DATABASE.md) · [API](API.md) · [Design](DESIGN.md) · [Security](SECURITY.md) · [Deployment](DEPLOYMENT.md) · [Implementation plan](IMPLEMENTATION_PLAN.md)

## Author
**<Your name>** · <your email or LinkedIn> · <licence, for example MIT; add a LICENSE file>
