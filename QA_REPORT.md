# RISA Growth Center QA

## Reviewed artifacts

- Read `README.md`, deployment files, app code, tests, frontend assets and repository handoff notes.
- Extracted and reviewed all 3 pages of `strategy/RISA_Growth_APM_Deck.pdf`. The 2025 audited baseline remains 2,800 registrations, 2,500 confirmed, 2,050 attendees including 125 walk-ins, and ₹2,74,000 spend; no deck numbers were changed.
- Inspected all workbook sheets and data-bearing sheets: 7 campaigns, 483 daily marketing rows, 3,685 people, 11,650 interactions, 2,840 registrations, 5,911 registration history rows and 3,390 check-ins. Source cleaning and metric definitions were left intact.

## Automated checks

| Check | Result | Evidence |
|---|---|---|
| Audited metrics and no-future-leak tests | PASS | `python -m pytest -q tests` |
| Data edits flow through metrics | PASS | Same test run |
| Read-only SQL tool | PASS | Same test run; corrected Windows SQLite URI handling |
| AI tool loop and confirmation-before-write | PASS | Same test run with mocked Groq-compatible tool calls |
| Postgres SQL compatibility translation | PASS | Fake-driver test for schema IDs, ignore and upsert statements |
| Python syntax | PASS | `python -m compileall -q app` |
| Frontend JavaScript syntax | PASS | `node --check static/app.js` |
| Whitespace and patch validity | PASS | `git diff --check` |
| Secret/provider scan in app, assets, tests, README and deployment config | PASS | No Gemini/Anthropic remnants or key-like values in active project files |

The test suite initially had one failure: the SQL tool's read-only SQLite URI did not resolve the Windows absolute path. That was fixed; the final run passed all 6 tests.

## Changes made

- Replaced Gemini and Anthropic with Groq chat completions and locally executed tool calls. The existing confirmation card and explicit yes/no confirmation workflow remains in place.
- Added external Postgres support via `DATABASE_URL`, keeping SQLite as the local default. This gives the app a persistent storage option without changing the dashboard or source-data reset behavior.
- Added write/API-call protection through `APP_ADMIN_TOKEN` on Render, request bounds for chat input, enum/range validation for management actions, SQL query restrictions, and browser security headers. The UI stores the admin token in session-only browser storage.
- Added narrow-screen horizontal navigation/table handling, chart tick limits, keyboard focus outlines and a mobile chat drawer.
- Updated Render configuration, dependencies, run instructions and deployment/persistence documentation.

## Hosted checks pending

- Made a read-only request to the existing live Render URL; it returned HTTP 200 with 7 campaigns and 1,562 registrations, but still reports `provider=gemini`. That response is the old app, so the new pushed commit has not reached the live service yet. No Render settings or live data were modified.
- The Postgres adapter is included but was not exercised against a live Postgres instance. Set a free-tier provider connection URL in Render's `DATABASE_URL` and test a write/restart cycle to verify persistence on that account.
- Set a long random `APP_ADMIN_TOKEN` in Render before dashboard edits; Render write requests fail closed until it is configured. Set `GROQ_API_KEY` to enable full AI chat; rules mode remains available without it.
- Responsive layout changes were reviewed in source but were not browser-checked at 1440, 1280, 1024, 768 and 390 px. A live redeploy and post-deploy verification remain unavailable without hosted access.
