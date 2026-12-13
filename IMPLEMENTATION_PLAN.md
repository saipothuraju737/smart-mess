# Plan

Each phase ends with tests run and the app still starting.

1. Inspection and documentation (done; assumptions A1-A4 approved).
   Done: restructure into packages, add input validation and baseline tests, fix .gitignore.
2. Design system and page layouts (no dead buttons: screens ship with their feature).
3. PostgreSQL and migrations (done: schema; CSV demo import pending).
4. Registration, approval, login, tenant isolation (done: owner flow; student login and password reset follow later).
5. Students and student login (done; students activate with a one-time code from the owner).
6. QR attendance (done: static QR, meal windows, manual entry; rotating QR still open).
7. Menus and events (done: weekly calendar, copy week, special meals, events; the planner page still uses its built-in sample menu until Phase 8).
8. Veg/non-veg prediction (done: per-college models with honest thin-data levels; results are computed on request and not yet saved).
9. Recommendations and safety margin (done: margin and capacity settings, saved recommendations, comparison with actual attendance; cooked quantity and waste arrive in Phase 10).
10. Waste tracking.
11. Analytics and export (done: landing page, owner dashboard, analytics with filters, CSV and PDF export).
12. Security review and full tests (done: see SECURITY.md).
13. Deployment (done: Render blueprint, production server settings, health check, backups tested, smoke test; first real deploy is yours).

Tenant-isolation and security tests are written with each phase, not only in phase 12.
