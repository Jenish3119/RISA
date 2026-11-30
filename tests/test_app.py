"""Smoke tests: metrics reproduce the audited 2025 numbers, edits flow into analytics, the agent loop works with a mocked LLM,
and writes need confirmation. Run: python -m pytest -q tests (or python tests/test_app.py)."""
import os, sys, json, tempfile, logging
from types import SimpleNamespace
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
        {"choices": [{"message": {"role": "assistant", "content": None, "reasoning": "Do not replay this private extension.", "tool_calls": [{"id": "call_1", "type": "function", "function": {"name": "propose_task", "arguments": json.dumps({"title": "Pause paid set B", "campaign_id": "C02", "rationale": "CPR above stop line"})}}]}}]},
        {"choices": [{"message": {"role": "assistant", "content": "I proposed a task. Confirm to add it."}}]},
        {"choices": [{"message": {"role": "assistant", "content": None, "reasoning": "Another private extension.", "tool_calls": [{"id": "call_2", "type": "function", "function": {"name": "get_overview", "arguments": "{\"as_of\":\"2025-04-20\"}"}}]}}]},
        {"choices": [{"message": {"role": "assistant", "content": "There were 2,800 registrations against a goal of 3,200."}}]},
    ])
    requests, timeouts, clients = [], [], []
    class FakeClient:
        def __init__(self, timeout):
            self.timeout = timeout
            self.closed = False
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))
            clients.append(self)
        def create(self, **body):
            requests.append(body)
            return next(calls)
        def close(self): self.closed = True
    factory = agent._create_groq_client
    def create_client(api_key, timeout):
        timeouts.append(timeout)
        return FakeClient(timeout)
    agent._create_groq_client = create_client
    os.environ["GROQ_API_KEY"] = "test"
    try:
        n0 = con.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
        r = agent.chat(con, "s1", "create a task to pause paid social set B", "2025-03-15")
        assert r["proposals"] and con.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == n0  # not created yet
        r2 = agent.chat(con, "s1", "yes", "2025-03-15")
        assert r2["applied"][0]["applied"] and con.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == n0 + 1
        followup = agent.chat(con, "s1", "How many registrations against goal?", "2025-04-20")
        assert followup["provider"] == "groq" and followup["trace"][0]["tool"] == "get_overview"
        assert "2,800 registrations" in followup["answer"]
        assert requests[0]["parallel_tool_calls"] is False and requests[0]["include_reasoning"] is False
        assert all(5 <= timeout <= 90 for timeout in timeouts)
        replayed = requests[1]["messages"]
        assistant_tool_msg = next(m for m in replayed if m.get("role") == "assistant" and m.get("tool_calls"))
        assert "reasoning" not in assistant_tool_msg
        assert replayed.index(assistant_tool_msg) < next(i for i,m in enumerate(replayed) if m.get("role") == "tool")
        assert any(m.get("role") == "assistant" and m.get("content") == "I proposed a task. Confirm to add it." for m in requests[2]["messages"])
    finally:
        agent._create_groq_client = factory; del os.environ["GROQ_API_KEY"]
    assert clients and all(client.closed for client in clients)


def test_groq_http_failure_is_logged_without_credentials(caplog):
    secret = "gsk_test_do_not_log"
    os.environ["GROQ_API_KEY"] = secret
    original = agent._create_groq_client
    class AuthenticationError(Exception):
        status_code = 401
        body = {"error": {"type": "authentication_error", "code": "invalid_api_key", "message": f"Bearer {secret}"}}
        response = SimpleNamespace(headers={"x-request-id": "req-safe", "retry-after": "0"})
        def close(self): pass
    class Client:
        chat = SimpleNamespace(completions=SimpleNamespace(create=lambda **kwargs: (_ for _ in ()).throw(AuthenticationError())))
        def close(self): pass
    agent._create_groq_client = lambda api_key, timeout: Client()
    try:
        with caplog.at_level(logging.WARNING, logger=agent.__name__):
            result = agent.chat(con, "safe-error", "What is our registration count?", "2025-04-20")
        assert result["provider"] == "rules"
        assert "status=401" in caplog.text and "invalid_api_key" in caplog.text
        assert secret not in caplog.text and "What is our registration count?" not in caplog.text
    finally:
        agent._create_groq_client = original
        del os.environ["GROQ_API_KEY"]


def test_groq_rate_limit_is_logged_with_retry_after(caplog):
    os.environ["GROQ_API_KEY"] = "gsk_test_do_not_log"
    original = agent._create_groq_client
    class RateLimitError(Exception):
        status_code = 429
        body = {"error": {"type": "rate_limit_error", "code": "rate_limit_exceeded"}}
        response = SimpleNamespace(headers={"retry-after": "3", "x-request-id": "req-rate"})
    class Client:
        chat = SimpleNamespace(completions=SimpleNamespace(create=lambda **kwargs: (_ for _ in ()).throw(RateLimitError())))
        def close(self): pass
    agent._create_groq_client = lambda api_key, timeout: Client()
    try:
        with caplog.at_level(logging.WARNING, logger=agent.__name__):
            result = agent.chat(con, "rate-limit", "What is our registration count?", "2025-04-20")
        assert result["provider"] == "rules"
        assert "status=429" in caplog.text and "retry_after=3" in caplog.text
        assert "gsk_test_do_not_log" not in caplog.text
    finally:
        agent._create_groq_client = original
        del os.environ["GROQ_API_KEY"]


def test_groq_timeout_is_logged_and_falls_back(caplog):
    os.environ["GROQ_API_KEY"] = "gsk_test_do_not_log"
    original = agent._create_groq_client
    class APITimeoutError(Exception): pass
    class Client:
        chat = SimpleNamespace(completions=SimpleNamespace(create=lambda **kwargs: (_ for _ in ()).throw(APITimeoutError())))
        def close(self): pass
    agent._create_groq_client = lambda api_key, timeout: Client()
    try:
        with caplog.at_level(logging.WARNING, logger=agent.__name__):
            result = agent.chat(con, "timeout", "How many registrations?", "2025-04-20")
        assert result["provider"] == "rules"
        assert "category=timeout" in caplog.text
        assert "gsk_test_do_not_log" not in caplog.text
        assert "How many registrations?" not in caplog.text
    finally:
        agent._create_groq_client = original
        del os.environ["GROQ_API_KEY"]


def test_groq_403_diagnostic_distinguishes_model_and_edge_restrictions():
    class SDKError(Exception):
        def __init__(self, status, body, headers):
            self.status_code = status
            self.body = body
            self.response = SimpleNamespace(headers=headers)

    model_error = SDKError(403, {"error": {"type": "permission_error", "message": "This model is not available to this project."}},
                           {"x-request-id": "req-model"})
    edge_error = SDKError(403, "<html>Cloudflare access denied</html>",
                          {"content-type": "text/html", "server": "cloudflare", "cf-ray": "ray-test"})
    assert agent._groq_error_details(model_error)[1] == "model_permission"
    assert agent._groq_error_details(edge_error)[1] == "edge_or_network_restriction"

if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"): f(); print("ok", k)
