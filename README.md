# CampusFest Growth Center (RISA Labs Growth APM, Part 2, Challenge A)

Chaudhari Jenishkumar, IIT (BHU) Varanasi

A working command centre for growing **actual attendance** at CampusFest. It covers four jobs:
- **Measure:** the full funnel, KPIs per campaign, targets vs actuals, budget, and projections.
- **Diagnose:** health signals that say scale, hold, change or stop, plus the bottleneck stage for each campaign.
- **Decide:** a budget what-if, a decision log, and thresholds you can edit.
- **Execute:** campaigns, tasks and owners you can edit, plus an audit trail.

An embedded **AI Growth Analyst** sits on the same live data and can turn an insight into a task that you confirm.

The 3-slide strategy deck and its README (research, assumptions, calculations) are in `strategy/`.

## Run it (2 minutes)

```bash
export GROQ_API_KEY=...          # optional; create a free developer key at https://console.groq.com/keys
./run.sh                          # installs requirements, serves http://localhost:8000
```

- On the first start, the database `data/growth_center.db` is built from the original RISA `Attendee Dataset.xlsx` (bundled in `data/`).
- **Data & targets → Reset to original data** restores that original state at any time.
- **Without an AI key,** the analyst runs in a labelled *rules mode*. With `GROQ_API_KEY`, tool calls use Groq's OpenAI-compatible endpoint (`GROQ_MODEL`, default `openai/gpt-oss-20b`). Keys belong in environment variables, never source files.
- **Docker:** `docker build -t growth-center . && docker run -p 8000:8000 -e GROQ_API_KEY="$GROQ_API_KEY" growth-center`.
- **Tests:** `python3 tests/test_app.py`. They check:
  - the audited 2025 numbers
  - that no future data leaks into an earlier snapshot
  - that edits flow into the analytics
  - that the SQL tool is read-only
  - that the AI proposes, then waits for confirmation before it writes

## Render deployment and persistence

`render.yaml` prepares a free Render web service and requests `GROQ_API_KEY`, `DATABASE_URL` and `APP_ADMIN_TOKEN` as dashboard-managed secrets. Set `APP_ADMIN_TOKEN` to a long random value; public edits are disabled on Render until it is set. The dashboard asks for the token when the first edit is made and keeps it in tab-only session storage. Do not commit secret values.

Render's free web service filesystem is ephemeral, and free Render Postgres expires after 30 days. To keep edits across restarts without paying Render, create a free-tier external Postgres database (for example Neon or Supabase), copy its connection URL into `DATABASE_URL` in Render, and redeploy. The app uses Postgres when this variable is set and local SQLite otherwise. Without an external Postgres URL, hosted edits will reset when Render restarts or spins down.

The Postgres option uses `psycopg` and initializes the schema and source workbook on first start. The workbook remains the reset source; operational edits and chat history live in Postgres.

## How it works

| Layer | What it does |
|---|---|
| `app/db.py` | Loads the source tables, de-duplicating on their stable IDs as the RISA Read-me requires. Adds the management tables: campaign plan and status, tasks, decisions, thresholds, chat, pending actions and an audit log. SQLite. |
| `app/metrics.py` | Computes every number live for a chosen **as-of date**: the end of that day in IST, with no later outcome leaking in. See the definitions below. |
| `app/agent.py` | The AI analyst, described below. |
| `app/main.py` | REST API (FastAPI). |
| `static/` | Single-page UI in the RISA style: Geist type, black and white with RISA blue. Charts use Chart.js. |

**Definitions** (they match the deck and `strategy/README_strategy.md`):
- **Attendee:** a distinct *external* person with an *admitted and verified* check-in.
- **Registration:** a distinct external person.
- **Confirmed:** the latest status version at or before the cutoff.
- **Spend:** net of vendor credits.
- **Impressions, clicks, sessions and form starts** are anonymous events, not people.
- **Identified → registered** counts only people identified at least 14 days ago, because every 2025 registration happened within 14 days.

**The as-of date** at the top right lets you stand at any day of the 2025 campaign. Examples: 15 Mar, the day the targets were revised (T-4), or after the event. Every view and every AI answer use that date.

**Health signals.**
- **Window:** the last 14 days of activity, plus the cohort of registrants who signed up 7–21 days ago.
- **Signals:** cost per registration, click → form-start, CTR, confirm rate, cancel rate and projected cost per attendee.
- **Lines:** 2025 campaign-week percentiles (scale at P25, change at P75, stop at P90). They can be edited in Data & targets.
- **Overall call:** the campaign gets its worst signal.

**Projections are labelled as assumptions.**
- Projected attendees = registrations × each campaign's 2025 show-up rate.
- The final-registrations projection follows the 2025 cumulative registration path.
- The budget what-if uses A(S) = A₀·(S/S₀)^0.4. That elasticity is weakly identified, and the app says so.

## AI Growth Analyst

**Tools (function calling).** The model has no data except what these tools return:
- `get_overview`
- `get_funnel` (per campaign or for a date window)
- `get_weekly_trend`
- `check_campaign_health`
- `find_bottlenecks`
- `simulate_budget_shift`
- `list_campaigns`
- `list_tasks`
- `get_data_dictionary`, which lists the tables, the definitions, and **what the data does not contain**
- `run_sql`, a read-only SELECT on a separate read-only connection, for unfamiliar questions and custom calculations

**Grounded.** The system prompt requires every number to come from a tool result and every calculation to be shown. Projections and the elasticity must be labelled as assumptions.

**Honest about gaps.** Before saying whether something can be answered, the analyst checks the data dictionary. The data has no demographics, locations, revenue, cancellation reasons or causal lift, and no 2026 data. When a question needs any of these, the analyst says so, names the data that would answer it, and gives the closest answer the data does support.

**Connected to execution.** The model can only *propose* changes, using four tools:
- `propose_task`
- `propose_campaign_change` (status or budget)
- `propose_decision`
- `propose_task_update`

Each proposal shows as a card with **Confirm / Reject** buttons, or you can reply "yes" or "no". Nothing is written until you confirm. Confirmed changes are written to the audit log and appear right away in the dashboard and on the task board.

**Follow-ups.** The chat history is stored per browser session, and the last 20 turns are sent with each question.

## A complete workflow to demo

1. Set **as of 15 Mar 2025**. The overview shows 1,562 registrations, which is 85% of the path (a gap of −275). It also shows a projection of about 1,898 attendees against the 2,200 goal, and Paid Social and Creator Partners flagged **STOP**.
2. Ask: *"Are we on track, and what should I change this week?"* The analyst pulls the overview and health data and recommends moves with the numbers behind them.
3. Ask a follow-up: *"What if we move ₹20,000 from Paid Social to Student Referrals?"* It runs the simulator and explains the result. At this date, referrals' spend would go past 2× its observed level, so the net gain is about 0. That is a useful "don't over-invest" answer.
4. Ask: *"Create a task for Arjun to pause paid set B by Friday."* A proposal card appears. Confirm it, and it shows up on the Tasks board and in the audit log.
5. Ask: *"Which age group attends most?"* The analyst says the data has no ages and explains what would be needed.
6. Change the data: edit a day's spend in **Data & targets**, or add a new target version. The KPIs, the health signals and the next AI answer all reflect the change.

## Tools used and what was reused

- **Python:** FastAPI, pandas, SQLite.
- **Front end:** plain JS with Chart.js (MIT).
- **Fonts:** Geist and Geist Mono (OFL).
- **AI:** Groq API (optional; rules mode works without a key).
- **Building this app:** Claude, an AI assistant from Anthropic.

The metric definitions and thresholds come from my own analysis (summarised in `strategy/README_strategy.md`). All code was written for this assignment, and the numbers were verified against that analysis (see `tests/`).

## Known limitations

- **SQLite with a single process,** which is fine for a team-sized tool. For a hosted multi-user deployment, point it at Postgres (Supabase).
- **Rules mode is basic.** Full question-answering needs an AI key.
- **The data is synthetic,** with single-touch attribution. Projections rely on 2025 rates and a weak elasticity estimate.
- **No authentication.** That is fine for a demo, but not for production.
