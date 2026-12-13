# Design system

- Colours: navy #0F1E33, green #16804B, light background #F5F8F6, white cards, amber #B45309 for warnings, red #B42318 for errors.
- Type: system sans-serif; 16px body.
- Spacing in 8px steps; 12px card radius; subtle transitions only.
- Login and registration: food background, dark overlay, centred glass card, solid readable inputs with labels and icons, password toggle. (The reference screenshot has not been provided yet.)
- Dashboard: side navigation (bottom or drawer on mobile), date and meal filters.
- Predicted values are dashed and labelled; actual values are solid.
- Every screen has loading, empty and error states. No dead buttons.
- Meet WCAG AA contrast and keyboard access.

## Implemented so far
Landing page, owner login and registration (glass cards), owner dashboard and analytics with charts, and consistent owner navigation.
Predicted values are dashed and amber; recorded values are solid green or navy.
Still open: institution profile page, responsive navigation drawer for small phones, a real food photo at `static/img/food-bg.jpg`.
