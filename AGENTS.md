# AGENTS.md — Handoff brief for Codex (RISA Labs APM take-home)

You are taking over as Jenishkumar's assistant on this repo. Read this whole file before changing anything.

## 1. Context
- Assignment: RISA Labs APM take-home, **Challenge A: grow CampusFest attendees**. City chosen: **Bengaluru** (AISHE 2021–22: Bengaluru Urban has 1,106 colleges, #1 in India).
- Part 1 = 3-slide strategy deck (done, `strategy/RISA_Growth_APM_Deck.pdf`, notes in `strategy/README_strategy.md`). Do NOT change the numbers in the deck.
- Part 2 (40% of score) = this app, the **Growth Center**: working dashboard + campaign management + embedded AI chatbot that answers from the data and can take actions. README quality earns brownie points.
- Live: https://campusfest-growth-center-iz6a.onrender.com (Render free tier, auto-deploys from `main`, sleeps after 15 min, SQLite resets on restart).

## 2. Hard rules
- **Never commit secrets.** `GEMINI_API_KEY` lives only in Render env vars / local env. Grep the diff for `AQ.` and `AIza` before every commit.
- Keep the RISA brand: fonts Geist + Geist Mono (in `static/fonts`), black/white base, blue `#0F5BFF`, navy `#072972`, light blue `#87ADFF`, greys; square corners, thin 1px borders, mono uppercase eyebrows like `01 OVERVIEW`.
- No new frameworks. Backend FastAPI + SQLite, frontend vanilla JS + Chart.js (vendored in `static/vendor`). No CDN calls.
- Writes from the chatbot must stay **propose → user confirms** (button or "yes"). Never let the model write directly.
- Keep `pytest tests/` green. Run it before every commit. Small, clearly named commits to `main`.
- Do not change the data-cleaning rules or headline numbers (below) unless you find a real bug; if so, note it in README under "Changes".

## 3. Code map
- `app/db.py` — schema, loads source CSVs, seeds management tables (campaigns, tasks, decisions, thresholds, settings, chat_messages, pending_actions, audit_log). Default as-of date 2025-03-15.
- `app/metrics.py` — `funnel`, `overview` (targets, pace vs path, projection), `weekly`, `health` (14-day window, scale/hold/change/stop per campaign), `bottlenecks`, `simulate_shift` (elasticity 0.4).
- `app/agent.py` — tool definitions, SYSTEM prompt (rules 1–8), Gemini loop with model fallback (`GEMINI_MODELS` env, default `gemini-3.5-flash,gemini-3.1-flash-lite,gemini-flash-lite-latest`), Anthropic loop, rules-mode fallback when no key, `chat()`, `execute_action()`.
- `app/main.py` — REST API (`/api/state`, `/api/chat` needs `{session_id, message}`, `/api/actions/{id}/confirm|reject`, campaigns PATCH, daily CRUD, targets, thresholds, tasks, decisions, audit, reset).
- `static/index.html`, `static/app.js`, `static/styles.css` — 5 tabs (Overview, Campaigns, Tasks, Data & Targets, Decisions & Log) + right chat panel, as-of date picker, hash routing.
- `tests/test_app.py` — 5 tests.

Run locally: `pip install -r requirements.txt && GEMINI_API_KEY=... ./run.sh` → http://localhost:8000

## 4. Key numbers (must stay consistent across app, deck, README)
2025: 2,800 regs, 2,500 confirmed, 2,050 attendees (1,925 registrants + 125 walk-ins), spend ₹2,74,000, CAC ₹134. Show-up: paid social/creators ~50% vs 75–86% others. Channel CAC: referrals ₹69, organic ₹72, college ₹81, community ₹97, ambassadors ₹108, paid ₹274, creators ₹337. 2026 plan: base 2,592 on ₹3.0L, stretch 3,412 on ₹4.1L. Thresholds: cost/registration scale ≤₹51, change >₹109, stop >₹198.

## 5. What to CHECK (do this first, write findings in `QA_REPORT.md`)
Test on the live URL and locally, at widths 1440, 1280, 1024, 768 and 390 (mobile), in Chrome devtools.
1. Every tab loads with no console errors and no failed network calls.
2. As-of date picker: change dates (e.g. 2025-02-01, 2025-03-15, event day) → all KPIs, charts, health and chatbot answers update and never use data after the as-of date.
3. Campaigns tab: edit status/budget, save, refresh → persisted; audit log row added.
4. Data & Targets: add/edit/delete a daily data row; change targets and thresholds → overview and health recompute.
5. Tasks: create, edit, complete, delete. Decisions: add, view.
6. Reset button restores seed state.
7. Chatbot — ask each and check answer vs dashboard numbers:
   - "Are we on track, and what should I change this week?"
   - "Which campaign is the biggest bottleneck and why?"
   - "What if we move ₹20,000 from Paid Social to Student Referrals?"
   - "Which age group attends most?" (must say the data has no age field, not invent)
   - "Pause Creator Partners" → must show a confirm card; confirm → campaign status changes + audit log.
   - "Add a task for Priya to brief 10 college ambassadors by Friday" → confirm card → task appears.
   - "yes" / "no" handling on pending actions.
   - A custom SQL-ish question ("registrations by city last 7 days").
   - Behaviour with no API key (rules mode) and when Gemini returns 429/503 (fallback chain, friendly message).
8. Cold start on Render (first load after sleep) — show a loading state, not a blank page.
9. Accessibility: keyboard tab order, focus rings, contrast ≥ 4.5:1, chart alt text/aria labels.

## 6. What to IMPROVE (priority order)
P0 — must fix
1. **Responsive layout.** Header tabs wrap to 2 lines under ~1100px → make them a single row that scrolls horizontally or collapse into a menu. Funnel table clips on the right → allow horizontal scroll or tighter columns. Chart axis labels overlap at narrow widths → fewer ticks / rotate. Chat panel: collapsible drawer on < 1024px with a floating "Ask AI" button.
2. **Chatbot must actually propose actions.** Right now it says "Would you like me to propose these changes?" but does not call `propose_campaign_change` / `propose_task`. Update SYSTEM prompt in `app/agent.py`: whenever recommending a concrete action, call the propose_* tool in the same turn so the confirm card appears. Add a test.
3. Chat suggestion chips are far below the welcome message → place them directly under it; hide after first message.
4. Any console error or broken button found in section 5.

P1 — polish (this is what makes it look like a product)
5. Consistent spacing scale (4/8/12/16/24/32), equal card heights in KPI row, aligned section eyebrows.
6. Loading skeletons for cards/charts; toast after every save ("Saved", "Campaign paused"); empty states for tasks/decisions.
7. Chat: render markdown tables cleanly, show "thinking…" indicator, show which tools were used (small mono "used: check_campaign_health" line), copy button, clear-chat button, Enter to send / Shift+Enter newline, auto-scroll.
8. Number formatting: Indian grouping everywhere (₹1,89,575), percentages 1 decimal max, dates as "15 Mar 2025".
9. Overview "Needs attention" list: each row links to the campaign and has a one-click "Ask AI why" button.
10. Favicon, page title, meta description, Open Graph image (RISA logo).

P2 — nice to have
11. Export: download campaigns/tasks as CSV; "Copy weekly summary" button that asks the bot for a 5-line status update.
12. Persist data across Render restarts (optional: Supabase/Postgres via `DATABASE_URL`, falling back to SQLite). Only if quick; don't break tests.
13. Dark mode toggle respecting the brand palette.

## 7. README (brownie points) — rewrite `README.md`
Sections: one-line pitch; live link; 3 screenshots (overview, campaigns, chatbot with a confirm card) in `docs/`; 60-second demo script (the chatbot questions above); architecture diagram (browser → FastAPI → metrics/SQLite, agent → Gemini tools → propose → confirm → audit); data-cleaning rules (external people only, dedupe stable IDs, attendance = admitted+verified distinct person, latest status as of cutoff, net spend, end-of-day IST snapshot, no future leakage); metric definitions; how thresholds were set; how to run locally; tests; limitations and what I'd build next; link to the strategy deck PDF.

## 8. Definition of done
- `QA_REPORT.md` lists each check in section 5 with pass/fail and what was fixed.
- All P0 done, most P1 done, tests green, no console errors at all 5 widths.
- Live site redeployed and re-checked after the last commit.
- Summarise for Jenishkumar at the end: what changed, what's left, any decision he needs to make.
