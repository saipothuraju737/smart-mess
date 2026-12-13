# Database (tables created by migration; the app does not use them yet)

All tables except `institutions` and platform admin users carry `institution_id` (FK, indexed).

| Table | Main columns | Constraints |
|---|---|---|
| institutions | name, normalized_name, affiliation_id, status, capacity, safety_margin | normalized_name, affiliation_id unique |
| users | email, username, password_hash, role | email, username unique; one owner per institution (partial index) |
| students | user_id, name, roll_no, department, year, status | unique (institution_id, roll_no) |
| menus | meal_date, meal_type, name, veg, nonveg, special_level, dessert | unique (institution_id, meal_date, meal_type) |
| events | name, type, start_date, end_date, impact_note | end >= start |
| meal_windows | meal_type, opens, closes | unique per meal |
| qr_codes | token_hash, active, revoked_at | one active per institution |
| attendance | student_id, meal_date, meal_type, choice, source, scanned_at, status | unique (student_id, meal_date, meal_type) |
| scan_logs | student_id, result, ip, at | |
| predictions | meal_date, meal_type, veg, nonveg, recommended, margin, model_version | |
| meal_records | meal_date, meal_type, cooked, served, waste_plates, waste_kg, shortage | unique per date and meal; values >= 0 |
| model_runs | model, mae, mse, rmse, r2, rows, trained_at | |
| audit_logs | user_id, action, target, at | |

Child rows use composite foreign keys including `institution_id`, so records cannot cross colleges. Consider Row-Level Security as a second layer.

Migration: import `mess_log.csv` into a clearly labelled demo college only. It is synthetic.

## Migration notes
Migration d8e3f2a50005 adds the veg/non-veg split, level and own-numbers columns to `predictions` and makes (college, date, meal) unique.
It also renames seven check constraints that earlier hand-written migrations had created with a doubled prefix (for example
`ck_menus_ck_menus_demand` becomes `ck_menus_demand`); its downgrade restores the old names so older downgrades still work.

Migration e9f4a3b60006: `meal_records.waste_kg` becomes optional; adds veg and non-veg wasted plates; the database refuses waste above cooked
and a veg plus non-veg split above the total wasted.
