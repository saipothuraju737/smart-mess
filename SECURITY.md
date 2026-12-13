# Security notes (Phase 12)

This is my own review and testing, **not** an independent audit or a certification. Re-run the checks below before each release.

## What was checked and how
| Area | Result |
|---|---|
| Static code scan (bandit) | No issues after one fix (`xml escape` replaced by `html.escape`) |
| Dependency vulnerabilities (pip-audit) | None known on the day of the audit (re-run regularly) |
| Every route, anonymous visitor | Test walks the whole route table: each route is public or answers 401/302 |
| CSRF | Test sends a no-token request to every POST/PUT/DELETE route; only the read-only demo calculator is exempt |
| Cross-college access | Test attacks every route that takes an id as a second college; a new id route without a test fails the build |
| Malformed input | About 2,000 hostile requests (wrong types, huge numbers, NUL characters, broken JSON) across all routes and 4 user types: no 500 errors |
| SQL injection / script injection | Injection strings behave as plain text; stored script text is returned as data and never placed in a page |
| Sessions | 8-hour limit; old sessions end when a password changes or a college is suspended |
| Brute force | Per-IP and per-account login limits; activation codes cancel after 5 wrong guesses |
| Uploads | 2 MB limit, 5000 rows, spreadsheet expansion limit, XML-bomb protection (defusedxml) |
| Errors | Users see a generic message; details go only to the server log |

## Problems found and fixed in this phase
1. A NUL character in a login or form field crashed the server (HTTP 500).
2. A JSON list or string instead of an object crashed several endpoints.
3. A student's old session stayed valid after their password changed.
4. Activation codes could only be limited per IP, not per student.
5. Spreadsheet uploads were read fully before the row limit applied.
6. Three pages had inline scripts, which blocked a strict Content-Security-Policy.
7. No security headers, no safe error pages, no `no-store` on private pages.
8. Behind a hosting proxy every visitor would have looked like one IP address.
9. The QR address came from the request's Host header (now `PUBLIC_BASE_URL` is required over HTTPS).
10. `create-admin` was never tested and lacked an app context; migrations silenced the app's own logging.
11. Owners with no email setup had no way to recover a password (new command: `flask --app app reset-password`).

## Settings that matter in production
- `SECRET_KEY`: random, 32+ characters. The app refuses to start otherwise.
- `COOKIES_SECURE=1` (default) with HTTPS only. Never set `0` on a real site.
- `PUBLIC_BASE_URL`: your real https address (used inside the QR code).
- `TRUSTED_PROXIES`: number of proxies in front of the app (Render: `1`). Leave `0` otherwise, or visitors could fake their IP.
- `RATELIMIT_STORAGE_URI`: a Redis address when running more than one worker; the default memory store is per worker, so limits are looser.
- Database URL: add `?sslmode=require` for a hosted database.

## Known limits (not fixed, by design or for later)
- No forgot-password email yet; use the operator command above. No two-factor login.
- Registration says whether a college, email or username already exists (needed for a clear message).
- A printed QR code can be photographed and shared; only students of the same college can still mark attendance, and only at mealtime. A rotating code would close this.
- Isolation between colleges is enforced in the application and by database keys; PostgreSQL row-level security is not enabled.
- The style policy still allows inline styles. The old sample planner (`/demo`) builds some HTML from its own fixed demo data, not from user input.
- Camera scanning needs HTTPS.
- Backups, log retention and monitoring belong to deployment (Phase 13).

## Added in Phase 13
- Over HTTPS the CSRF check also requires a same-site Referer header (tested), on top of the token.
- Password change for every account, with other devices signed out; owner profile cannot change the college, affiliation ID or email.
- The access log records the path only, never query strings.
- Health check reveals nothing but ok or unavailable.
- Student data: deactivate exists, hard delete and data export do not (see DEPLOYMENT.md section 9).
