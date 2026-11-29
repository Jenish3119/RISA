"""SQLite storage: the RISA source tables (deduplicated on their stable IDs) plus the
management tables the team edits (campaign plans, tasks, decisions, thresholds, chat)."""
import os, sqlite3, json, datetime as dt
from contextlib import contextmanager

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.environ.get("GC_DB", os.path.join(ROOT, "data", "growth_center.db"))
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
SOURCE_XLSX = os.environ.get("GC_SOURCE", os.path.join(ROOT, "data", "attendee_dataset.xlsx"))


class CompatRow(dict):
    """Postgres row with sqlite.Row's integer indexing and mapping behavior."""
    def __getitem__(self, key):
        if isinstance(key, int):
            return tuple(self.values())[key]
        return super().__getitem__(key)


class PostgresConnection:
    """Small SQLite-compatible DB-API surface for this app's SQL and local Postgres deployments."""
    def __init__(self, url):
        import psycopg
        def row_factory(cur):
            names = [c.name for c in cur.description]
            return lambda values: CompatRow(zip(names, values))
        self.raw = psycopg.connect(url, row_factory=row_factory)

    def execute(self, sql, params=()):
        import re
        q = sql.strip()
        if q.upper().startswith("PRAGMA "):
            return self.raw.execute("SELECT 1")
        ignore = bool(re.match(r"(?is)^INSERT\s+OR\s+IGNORE\s+INTO\s+", q))
        replace = bool(re.match(r"(?is)^INSERT\s+OR\s+REPLACE\s+INTO\s+", q))
        q = re.sub(r"(?i)\bINTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT\b", "SERIAL PRIMARY KEY", q)
        q = re.sub(r"(?i)^INSERT\s+OR\s+(?:IGNORE|REPLACE)\s+INTO\s+", "INSERT INTO ", q)
        q = q.replace("?", "%s")
        if ignore:
            q += " ON CONFLICT DO NOTHING"
        elif replace:
            table = re.search(r"(?i)INSERT\s+INTO\s+(\w+)", q).group(1)
            key, columns = ("effective_at", ["effective_at", "identified_external_people_goal", "registration_goal", "unique_external_visitors_goal", "marketing_budget_inr", "target_version"]) if table == "targets" else ("key", ["key", "value"])
            q += f" ON CONFLICT ({key}) DO UPDATE SET " + ", ".join(f"{c}=EXCLUDED.{c}" for c in columns if c != key)
        return self.raw.execute(q, params)

    def executescript(self, script):
        for statement in script.split(";"):
            if statement.strip():
                self.execute(statement)
        self.commit()

    def commit(self): self.raw.commit()
    def close(self): self.raw.close()

SCHEMA = """
CREATE TABLE IF NOT EXISTS event (event_name TEXT, history_start TEXT, history_end TEXT, event_starts_at TEXT, event_ends_at TEXT, timezone TEXT, currency TEXT);
CREATE TABLE IF NOT EXISTS targets (effective_at TEXT PRIMARY KEY, identified_external_people_goal INT, registration_goal INT,
  unique_external_visitors_goal INT, marketing_budget_inr INT, target_version TEXT);
CREATE TABLE IF NOT EXISTS campaigns (campaign_id TEXT PRIMARY KEY, campaign_name TEXT, channel TEXT, target_audience TEXT, objective TEXT,
  owner_id TEXT, owner_name TEXT, planned_start_at TEXT, planned_end_at TEXT,
  status TEXT DEFAULT 'active', planned_budget_inr INT DEFAULT 0, notes TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS daily_marketing (activity_id TEXT PRIMARY KEY, campaign_id TEXT, activity_date TEXT, impressions INT, clicks INT,
  reported_reach INT, landing_page_sessions INT, registration_starts INT, marketing_spend_inr INT, platform TEXT, edited INT DEFAULT 0);
CREATE TABLE IF NOT EXISTS people (person_id TEXT PRIMARY KEY, person_name TEXT, person_type TEXT, first_seen_at TEXT, first_touch_source TEXT, first_campaign_id TEXT);
CREATE TABLE IF NOT EXISTS interactions (interaction_id TEXT PRIMARY KEY, person_id TEXT, campaign_id TEXT, occurred_at TEXT, event_type TEXT);
CREATE TABLE IF NOT EXISTS registrations (registration_id TEXT PRIMARY KEY, person_id TEXT, campaign_id TEXT, registered_at TEXT);
CREATE TABLE IF NOT EXISTS registration_history (history_id TEXT PRIMARY KEY, registration_id TEXT, person_id TEXT, campaign_id TEXT, effective_at TEXT, status TEXT);
CREATE TABLE IF NOT EXISTS checkins (event_id TEXT PRIMARY KEY, person_id TEXT, registration_id TEXT, campaign_id TEXT, occurred_at TEXT, result TEXT, verification TEXT, source TEXT);
CREATE TABLE IF NOT EXISTS owners (owner_id TEXT PRIMARY KEY, owner_name TEXT);

CREATE TABLE IF NOT EXISTS tasks (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, campaign_id TEXT, owner_name TEXT, due_date TEXT,
  status TEXT DEFAULT 'todo', priority TEXT DEFAULT 'medium', source TEXT DEFAULT 'user', rationale TEXT DEFAULT '', created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS decisions (id INTEGER PRIMARY KEY AUTOINCREMENT, campaign_id TEXT, decision TEXT, rationale TEXT, source TEXT DEFAULT 'user', created_at TEXT);
CREATE TABLE IF NOT EXISTS thresholds (metric TEXT PRIMARY KEY, label TEXT, direction TEXT, scale REAL, change REAL, stop REAL, unit TEXT, basis TEXT);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS chat_messages (id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, role TEXT, content TEXT, meta TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS pending_actions (id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, kind TEXT, payload TEXT, summary TEXT,
  status TEXT DEFAULT 'pending', created_at TEXT, resolved_at TEXT);
CREATE TABLE IF NOT EXISTS audit_log (id INTEGER PRIMARY KEY AUTOINCREMENT, entity TEXT, entity_id TEXT, change TEXT, actor TEXT, created_at TEXT);
"""

# Lines derived from 2025 campaign-week percentiles (see README); editable in the app.
THRESHOLDS = [
    ("cost_per_registration", "Cost per registration (last 14 days)", "lower_is_better", 51, 109, 198, "INR", "2025 campaign-week P25 / P75 / P90"),
    ("click_to_form_start", "Click → form-start rate (last 14 days)", "higher_is_better", 23.4, 14.2, 11.2, "%", "2025 campaign-week P75 / P25 / P10"),
    ("ctr", "Click-through rate (last 14 days)", "higher_is_better", 4.2, 2.9, 2.4, "%", "2025 campaign-week P75 / P25 / P10"),
    ("confirm_rate", "Registrant confirm rate (registered 7–21 days ago)", "higher_is_better", 96, 94.1, 92.2, "%", "2025 cohort median / P25 / P10"),
    ("cancel_rate", "Registrant cancel rate (registered 7–21 days ago)", "lower_is_better", 3.8, 10.8, 13.7, "%", "2025 cohort P25 / P75 / P90"),
    ("projected_cac", "Projected cost per attendee (cumulative)", "lower_is_better", 64, 184, 357, "INR", "2025 campaign-week P25 / P75 / P90"),
]

def now():
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

def connect(path=None):
    if DATABASE_URL:
        return PostgresConnection(DATABASE_URL)
    con = sqlite3.connect(path or DB_PATH, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con

@contextmanager
def tx(con):
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise

def _ts(v):
    if v is None or (isinstance(v, float) and v != v):
        return None
    s = str(v)
    if s in ("NaT", "nan", ""):
        return None
    return s.replace("T", " ")[:19]

def load_source(con, xlsx=None):
    """(Re)load the source workbook. Exact repeated stable IDs are import copies and count once."""
    import pandas as pd
    x = pd.read_excel(xlsx or SOURCE_XLSX, sheet_name=None)
    c = con.cursor()
    for t in ["event", "targets", "daily_marketing", "people", "interactions", "registrations", "registration_history", "checkins", "owners", "campaigns"]:
        c.execute(f"DELETE FROM {t}")
    e = x["Event"].iloc[0]
    c.execute("INSERT INTO event VALUES (?,?,?,?,?,?,?)", (e.event_name, _ts(e.history_start)[:10], _ts(e.history_end)[:10], _ts(e.event_starts_at), _ts(e.event_ends_at), e.timezone, e.currency))
    for r in x["Targets"].itertuples():
        c.execute("INSERT OR REPLACE INTO targets VALUES (?,?,?,?,?,?)", (_ts(r.effective_at), int(r.identified_external_people_goal), int(r.registration_goal), int(r.unique_external_visitors_goal), int(r.marketing_budget_inr), r.target_version))
    dm = x["Daily Marketing"].drop_duplicates("activity_id")
    spend = dm.groupby("campaign_id").marketing_spend_inr.sum()
    budget = int(x["Targets"].sort_values("effective_at").iloc[-1].marketing_budget_inr)
    for r in x["Campaigns"].itertuples():
        plan = int(round(spend.get(r.campaign_id, 0) / spend.sum() * budget / 500.0) * 500)
        c.execute("INSERT INTO campaigns (campaign_id,campaign_name,channel,target_audience,objective,owner_id,owner_name,planned_start_at,planned_end_at,status,planned_budget_inr) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                  (r.campaign_id, r.campaign_name, r.channel, r.target_audience, r.objective, r.owner_id, r.owner_name, _ts(r.planned_start_at), _ts(r.planned_end_at), "active", plan))
        c.execute("INSERT OR IGNORE INTO owners VALUES (?,?)", (r.owner_id, r.owner_name))
    for r in dm.itertuples():
        c.execute("INSERT INTO daily_marketing VALUES (?,?,?,?,?,?,?,?,?,?,0)", (r.activity_id, r.campaign_id, _ts(r.activity_date)[:10], int(r.impressions), int(r.clicks), int(r.reported_reach),
                  int(r.landing_page_sessions), int(r.registration_starts), int(r.marketing_spend_inr), r.platform))
    for r in x["People"].drop_duplicates("person_id").itertuples():
        c.execute("INSERT INTO people VALUES (?,?,?,?,?,?)", (r.person_id, r.person_name, r.person_type, _ts(r.first_seen_at), r.first_touch_source, None if pd.isna(r.first_campaign_id) else r.first_campaign_id))
        if isinstance(r.owner_id, str):
            c.execute("INSERT OR IGNORE INTO owners VALUES (?,?)", (r.owner_id, r.owner_name))
    for r in x["Interest and Engagement"].drop_duplicates("interaction_id").itertuples():
        c.execute("INSERT INTO interactions VALUES (?,?,?,?,?)", (r.interaction_id, r.person_id, r.campaign_id, _ts(r.occurred_at), r.event_type))
    for r in x["Registrations"].drop_duplicates("registration_id").itertuples():
        c.execute("INSERT INTO registrations VALUES (?,?,?,?)", (r.registration_id, r.person_id, r.campaign_id, _ts(r.registered_at)))
    for r in x["Registration History"].drop_duplicates("history_id").itertuples():
        c.execute("INSERT INTO registration_history VALUES (?,?,?,?,?,?)", (r.history_id, r.registration_id, r.person_id, r.campaign_id, _ts(r.effective_at), r.status))
    for r in x["Check-ins"].drop_duplicates("event_id").itertuples():
        c.execute("INSERT INTO checkins VALUES (?,?,?,?,?,?,?,?)", (r.event_id, r.person_id, None if pd.isna(r.registration_id) else r.registration_id,
                  None if pd.isna(r.campaign_id) else r.campaign_id, _ts(r.occurred_at), r.result, r.verification, r.source))
    con.commit()

def seed_management(con, as_of_default="2025-03-15"):
    c = con.cursor()
    for t in ["tasks", "decisions", "thresholds", "settings", "chat_messages", "pending_actions", "audit_log"]:
        c.execute(f"DELETE FROM {t}")
    for t in THRESHOLDS:
        c.execute("INSERT INTO thresholds VALUES (?,?,?,?,?,?,?,?)", t)
    c.execute("INSERT INTO settings VALUES ('as_of', ?)", (as_of_default,))
    c.execute("INSERT INTO settings VALUES ('elasticity', '0.4')")
    seed = [
        ("Sign 6 more partner colleges for group registrations", "C04", "Meera Iyer", "2025-03-20", "in_progress", "high", "College partners show up at 85.6% at ₹81 per attendee but started late."),
        ("Launch registrant referral link (reward on friend's check-in)", "C05", "Dev Malhotra", "2025-03-18", "todo", "high", "Referrals are the cheapest attended channel (₹69)."),
        ("Set up WhatsApp reminders at T-7, T-2, T-1 with 10% holdout", None, "Nisha Rao", "2025-04-04", "todo", "medium", "875 registrants did not attend in 2025."),
        ("Refresh paid social creative set B", "C02", "Arjun Verma", "2025-03-17", "todo", "medium", "CTR below the 2.9% change line."),
    ]
    for s in seed:
        c.execute("INSERT INTO tasks (title,campaign_id,owner_name,due_date,status,priority,source,rationale,created_at,updated_at) VALUES (?,?,?,?,?,?,'seed',?,?,?)", (*s[:6], s[6], now(), now()))
    con.commit()

def init(reset=False, path=None):
    if DATABASE_URL:
        con = connect()
        con.executescript(SCHEMA)
        if reset or con.execute("SELECT COUNT(*) FROM daily_marketing").fetchone()[0] == 0:
            load_source(con)
            seed_management(con)
        return con
    p = path or DB_PATH
    if reset and os.path.exists(p):
        os.remove(p)
    fresh = not os.path.exists(p)
    con = connect(p)
    con.executescript(SCHEMA)
    if fresh or con.execute("SELECT COUNT(*) FROM daily_marketing").fetchone()[0] == 0:
        load_source(con)
        seed_management(con)
    return con

def audit(con, entity, entity_id, change, actor="user"):
    con.execute("INSERT INTO audit_log (entity,entity_id,change,actor,created_at) VALUES (?,?,?,?,?)", (entity, str(entity_id), json.dumps(change, default=str), actor, now()))

def get_setting(con, key, default=None):
    r = con.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return r[0] if r else default

def set_setting(con, key, value):
    con.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, str(value)))
