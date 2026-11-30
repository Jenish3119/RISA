"""Smoke tests: metrics reproduce the audited 2025 numbers, edits flow into analytics, the agent loop works with a mocked LLM,
and writes need confirmation. Run: python -m pytest -q tests (or python tests/test_app.py)."""
import os, sys, json, tempfile, io
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["GC_DB"] = os.path.join(tempfile.mkdtemp(), "t.db")
from app import db, metrics as M, agent

con = db.init(reset=True, path=os.environ["GC_DB"])
db.DB_PATH = os.environ["GC_DB"]

def test_2025_numbers():
    o = M.overview(con, "2025-04-20")
    a = o["actuals"]
    assert (a["registrations"], a["confirmed"], a["attended"], a["walk_ins"], a["spend_inr"]) == (2800, 2500, 2050, 125, 274000)
    f = {r["campaign_id"]: r for r in M.funnel(con, "2025-04-20")["campaigns"]}
    assert f["C02"]["cost_per_attendee_inr"] == 274 and f["C05"]["cost_per_attendee_inr"] == 69

def test_no_future_leak():
    a = M.overview(con, "2025-03-15")["actuals"]
    assert a["attended"] == 0 and a["registrations"] < 2800

def test_edit_flows_through():
    before = M.funnel(con, "2025-04-20", "C02")["campaigns"][0]["spend_inr"]
    con.execute("UPDATE daily_marketing SET marketing_spend_inr = marketing_spend_inr + 10000 WHERE activity_id = (SELECT activity_id FROM daily_marketing WHERE campaign_id='C02' AND marketing_spend_inr>0 LIMIT 1)")
    after = M.funnel(con, "2025-04-20", "C02")["campaigns"][0]["spend_inr"]
    assert after == before + 10000
    db.load_source(con)

def test_sql_readonly():
    ctx = agent.Ctx(con, "x", "2025-04-20")
    assert "error" in agent.run_tool(ctx, "run_sql", {"query": "DELETE FROM tasks"})
    r = agent.run_tool(ctx, "run_sql", {"query": "SELECT COUNT(*) FROM people WHERE person_type='external'"})
    assert r["rows"][0][0] == 3625
    assert "error" in agent.run_tool(ctx, "run_sql", {"query": "WITH x AS (SELECT 1) DELETE FROM tasks"})


def test_postgres_sql_translation():
    class FakeRaw:
        def __init__(self): self.query = None
        def execute(self, query, params=()): self.query = (query, params); return self
        def cursor(self): return self
    pg = db.PostgresConnection.__new__(db.PostgresConnection)
    pg.raw = FakeRaw()
    pg.execute("CREATE TABLE t (id INTEGER PRIMARY KEY AUTOINCREMENT)")
    assert "SERIAL PRIMARY KEY" in pg.raw.query[0]
    pg.execute("INSERT OR IGNORE INTO owners VALUES (?,?)", ("x", "X"))
    assert "ON CONFLICT DO NOTHING" in pg.raw.query[0] and pg.raw.query[1] == ("x", "X")
    pg.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", ("k", "v"))
    assert "ON CONFLICT (key) DO UPDATE" in pg.raw.query[0]

def test_groq_loop_and_confirmation(monkeypatch=None):
    calls = iter([
        {"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [{"id": "call_1", "type": "function", "function": {"name": "propose_task", "arguments": json.dumps({"title": "Pause paid set B", "campaign_id": "C02", "rationale": "CPR above stop line"})}}]}}]},
        {"choices": [{"message": {"role": "assistant", "content": "I proposed a task. Confirm to add it."}}]},
    ])
    class R(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): pass
    orig = agent.urllib.request.urlopen
    agent.urllib.request.urlopen = lambda req, timeout=0: R(json.dumps(next(calls)).encode())
    os.environ["GROQ_API_KEY"] = "test"
    try:
        n0 = con.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
        r = agent.chat(con, "s1", "create a task to pause paid social set B", "2025-03-15")
        assert r["proposals"] and con.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == n0  # not created yet
        r2 = agent.chat(con, "s1", "yes", "2025-03-15")
        assert r2["applied"][0]["applied"] and con.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == n0 + 1
    finally:
        agent.urllib.request.urlopen = orig; del os.environ["GROQ_API_KEY"]

if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"): f(); print("ok", k)
