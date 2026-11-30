# CampusFest Growth Center (RISA Labs Growth APM, Part 2, Challenge A)

Chaudhari Jenishkumar, IIT (BHU) Varanasi

## Live dashboard

**[Open the RISA Growth Center](https://risa-c1bz.onrender.com)**

The three-slide submission deck is [available here](strategy/RISA_Growth_APM_Deck.pdf); its editable source is [RISA_Growth_APM_Deck.pptx](strategy/RISA_Growth_APM_Deck.pptx).

A working command centre for growing **actual attendance** at CampusFest. It covers four jobs:
- **Measure:** the full funnel, KPIs per campaign, targets vs actuals, budget, and projections.
- **Diagnose:** health signals that say scale, hold, change or stop, plus the bottleneck stage for each campaign.
- **Decide:** a budget what-if, a decision log, and thresholds you can edit.
- **Execute:** campaigns, tasks and owners you can edit, plus an audit trail.

An embedded **AI Growth Analyst** sits on the same live data and can turn an insight into a task that you confirm.

The 3-slide strategy deck and its README (research, assumptions, calculations) are in `strategy/`.

## Local setup

Requires Python 3.12 or newer.

### macOS / Linux

```bash
git clone https://github.com/Jenish3119/RISA.git
cd RISA
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### Windows PowerShell

```powershell
git clone https://github.com/Jenish3119/RISA.git
cd RISA
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open <http://localhost:8000>. On first start, `data/growth_center.db` is initialized from the bundled RISA attendee workbook in `data/`.

For the optional AI analyst, set `GROQ_API_KEY` in the shell environment before starting the server. Create a key at [Groq Console](https://console.groq.com/keys); do not put it in a source file, README, or commit. The default model is `openai/gpt-oss-20b`; optionally set `GROQ_MODEL` to another available Groq model and `GROQ_TIMEOUT` to a request timeout in seconds (default 30). With no key, the dashboard remains usable and chat uses the labelled rules fallback.

For Windows PowerShell, set a local key for that terminal session with `$env:GROQ_API_KEY = '<your key>'` before launching. Treat the placeholder as a prompt only; never commit a real value. Alternatively, `./run.sh` installs dependencies and starts the app on port 8000 on macOS/Linux.

- **Data & targets → Reset to original data** restores that original state at any time.
- **Docker:** `docker build -t growth-center . && docker run -p 8000:8000 -e GROQ_API_KEY="$GROQ_API_KEY" growth-center`.
- **Tests:** install the test runner with `python -m pip install pytest`, then run `python -m pytest -q tests`. The suite covers audited metrics, no future-data leakage, edits and SQL safety, Groq request/response handling, and confirmation-gated AI actions. Optional live Groq and PostgreSQL integration tests run only when `GROQ_API_KEY` or `TEST_DATABASE_URL` is available in the test environment.

## Render deployment and persistence

`render.yaml` configures the free Render web service. Set `GROQ_API_KEY`, `DATABASE_URL` (optional), and `APP_ADMIN_TOKEN` in the Render service's environment settings; these are secrets and must never be committed. `APP_ADMIN_TOKEN` should be a long random value. On Render, all API write requests—including chatbot requests—require this token. The dashboard prompts for it and keeps it in tab-only session storage.

### Evaluator access

- Open the live dashboard above; viewing dashboard data does not require a token.
- To use chat or save any changes, enter the evaluator token when the dashboard prompts for it. Request `APP_ADMIN_TOKEN` from the candidate directly through a secure channel if it has not already been provided. **Do not request or share `GROQ_API_KEY`; it is only for the server.**
- Chat actions remain proposals until the evaluator confirms them in the UI.

### SQLite persistence limitation

With `DATABASE_URL` unset, the app stores operational edits and chat history in the local file `data/growth_center.db` (SQLite). The Render free web service has an ephemeral filesystem: local file changes, including this database, are lost when the service redeploys, restarts, or spins down. The bundled workbook is imported again as the initial state, but previous edits and chat history do not survive. This deployment uses the existing SQLite setup; the app also supports PostgreSQL through `DATABASE_URL` when a persistent database is configured. See [Render's free service limitations](https://render.com/docs/free).

## How it works

| Layer | What it does |
|---|---|
| `app/db.py` | Loads the source tables, de-duplicating on their stable IDs as the RISA readme requires. Adds management tables for campaigns, tasks, decisions, thresholds, chat, pending actions, and audit; uses SQLite locally or PostgreSQL when `DATABASE_URL` is set. |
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

## Credits and reused components

- **RISA source material:** The attendee workbook and strategy assignment materials supplied for this project are the source for the dashboard dataset, definitions, and campaign assumptions. The original author credit, **Advait Pathak, IIT (BHU) Varanasi**, remains in [`strategy/README_strategy.md`](strategy/README_strategy.md); the submitted deck names the candidate as **Chaudhari Jenishkumar**.
- **Application code:** The FastAPI backend, metrics, SQLite/PostgreSQL storage layer, dashboard integration, and Groq tool orchestration were developed for this assignment. AI-assisted development used Claude (Anthropic) and OpenAI Codex.
- **Chart.js 4.6.2:** vendored in [`static/vendor/chart.umd.js`](static/vendor/chart.umd.js), copyright Chart.js Contributors, MIT License (notice is in the bundle; [project site](https://www.chartjs.org/)).
- **Geist and Geist Mono:** bundled fonts by The Geist Project Authors, SIL Open Font License 1.1 ([license](https://github.com/vercel/geist-font/blob/main/LICENSE.TXT)).
- **Python dependencies:** FastAPI, Uvicorn, pandas, openpyxl, and optional psycopg are listed in [`requirements.txt`](requirements.txt) and remain under their respective upstream licenses.

The metric definitions and thresholds are summarized in `strategy/README_strategy.md` and are implemented in this app. The strategy notes retain their original author attribution and document the use of the author's own HiLabs deck helper code during deck production; those helper files are not part of this application.

## Known limitations

- **SQLite uses one application process and is ephemeral on Render Free.** See the persistence note above. A persistent database must be configured separately if operational changes need to survive restarts.
- **Rules mode is basic.** Full question-answering needs a valid Groq API key and an available model; API failures are logged server-side without recording prompts or credentials.
- **The data is synthetic,** with single-touch attribution. Projections rely on 2025 rates and a weak elasticity estimate.
- **Evaluator writes require a shared admin token.** The token is not bundled with the repository and must be shared securely.
