# Development rules

1. Read files before changing them; preserve working features and the ML models.
2. Never commit secrets; use environment variables.
3. Every query on college data filters by the session's institution.
4. Schema changes only through migrations; never delete user data.
5. Validate all input on the server.
6. Label synthetic data; never report it as real performance.
7. A test counts as passed only if it was run.
8. One commit per completed step; update docs with the change.
9. No ingredient estimation or features outside PRD.md.
10. Ask before consequential decisions.
