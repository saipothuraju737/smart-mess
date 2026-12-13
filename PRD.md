# Product Requirements: Smart Mess

## Goal
Reduce hostel mess food waste and shortages by predicting meal attendance and recommending cooking quantities, for multiple colleges with fully separated data.

## Users
- Platform admin: approves colleges (assumption A1).
- Mess owner: one primary account per college.
- Student: own attendance and permitted college information only.

## Scope
1. College registration (unique institution ID and normalised name), approval, login, password reset.
2. Student management with CSV/Excel import; roll number unique per college.
3. QR attendance: college and meal-window checks, one record per student, date and meal; manual entry by staff.
4. Daily and weekly menus, events (exams, festivals, holidays, special food).
5. Separate veg and non-veg demand prediction.
6. Cooking recommendation = predicted attendance + configurable safety margin, capped at capacity.
7. Waste and shortage records, comparisons, analytics, CSV/PDF export.

Out of scope: ingredient quantities.

## Existing today
Prediction with 5 models, model comparison, back-test, weekday averages, logging actuals with retraining.

## Missing
Everything in items 1-4 (menu is hard-coded), veg/non-veg split, configurable margin, database, authentication, reports, tests.

## Assumptions (A1-A4 approved; A5 open)
- A1: A platform admin approves each college manually.
- A2: Owner imports students; each student activates with roll number and a one-time code.
- A3: At scan time the student selects Veg or Non-veg. Without this there is no data to learn the split from.
- A4: Printed static QR first; rotating QR (needs a screen at the entrance) later.
- A5: Password reset by email only once an email service is configured.

## Acceptance
Each feature has an executed test. College A cannot read or change College B's data.

## Status after Phase 13
Built and tested: everything in Scope except the items below. Assumptions A1 to A4 were implemented as approved.
Not built: forgot-password by email (A5; an operator command exists), a rotating QR code, PostgreSQL row-level security, student data deletion or export,
a phone-friendly navigation drawer, and a real food photo for the background (add `smartmess/static/img/food-bg.jpg`).
Not proven: prediction accuracy on real colleges, and the layout on real phones (the pages were checked in tests, not in a browser).
