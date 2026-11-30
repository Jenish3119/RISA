"""End-to-end Postgres checks. Set TEST_DATABASE_URL to a disposable PostgreSQL database."""
import os
import uuid

import pytest

from app import agent, db, metrics


@pytest.fixture
def postgres_db():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to run PostgreSQL integration tests")
    psycopg = pytest.importorskip("psycopg")
    from psycopg.conninfo import make_conninfo

    schema = "risa_test_" + uuid.uuid4().hex
    admin = psycopg.connect(url, connect_timeout=5)
    admin.execute(f'CREATE SCHEMA "{schema}"')
    admin.commit()
    original_url = db.DATABASE_URL
    con = None
    try:
        db.DATABASE_URL = make_conninfo(url, options=f"-c search_path={schema}", connect_timeout=5)
        con = db.init(reset=True)
        yield con
    finally:
        if con:
            con.close()
        db.DATABASE_URL = original_url
        admin.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        admin.commit()
        admin.close()


def test_postgres_initialization_and_app_writes(postgres_db):
    con = postgres_db

    # Full workbook import and the same core analytics used by the dashboard.
    assert con.execute("SELECT COUNT(*) FROM daily_marketing").fetchone()[0] > 0
    assert con.execute("SELECT COUNT(*) FROM people").fetchone()[0] > 0
    overview = metrics.overview(con, "2025-04-20")
    assert overview["actuals"]["registrations"] == 2800
    assert len(metrics.funnel(con, "2025-04-20")["campaigns"]) > 0

    # Keep qmarks in SQL string literals unchanged and verify named and integer row access.
    row = con.execute("SELECT '?' AS marker, campaign_id FROM campaigns ORDER BY campaign_id LIMIT 1").fetchone()
    assert row["marker"] == "?" and row[0] == "?"

    # Campaign update and rollback use real PostgreSQL transactions.
    before = con.execute("SELECT status FROM campaigns WHERE campaign_id='C02'").fetchone()[0]
    with pytest.raises(RuntimeError):
        with db.tx(con):
            con.execute("UPDATE campaigns SET status='paused' WHERE campaign_id='C02'")
            raise RuntimeError("exercise rollback")
    assert con.execute("SELECT status FROM campaigns WHERE campaign_id='C02'").fetchone()[0] == before
    con.execute("UPDATE campaigns SET status='paused' WHERE campaign_id='C02'")
    con.commit()
    assert con.execute("SELECT status FROM campaigns WHERE campaign_id='C02'").fetchone()[0] == "paused"

    # SQLite-style lastrowid compatibility and explicit RETURNING id both work.
    cur = con.execute("INSERT INTO tasks (title,created_at,updated_at) VALUES (?,?,?)",
                      ("Postgres lastrowid check", db.now(), db.now()))
    task_id = cur.lastrowid
    assert task_id and cur.fetchone()[0] == task_id
    explicit = con.execute("INSERT INTO decisions (campaign_id,decision,rationale,source,created_at) VALUES (?,?,?,'user',?) RETURNING id",
                           ("C02", "hold", "integration test", db.now()))
    assert explicit.fetchone()[0] > 0
    con.commit()

    # AI action proposals remain pending until explicitly confirmed.
    ctx = agent.Ctx(con, "postgres-integration", "2025-03-15")
    n_before = con.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
    proposal = agent.run_tool(ctx, "propose_task", {"title": "Confirmed Postgres task", "campaign_id": "C02",
                                                       "rationale": "Integration test", "priority": "high"})
    assert proposal["status"] == "pending_user_confirmation"
    assert con.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == n_before
    result = agent.execute_action(con, proposal["proposal_id"])
    assert result["applied"] is True
    created = con.execute("SELECT title,source FROM tasks WHERE id=?", (result["task_id"],)).fetchone()
    assert created["title"] == "Confirmed Postgres task" and created["source"] == "ai"
    assert con.execute("SELECT status FROM pending_actions WHERE id=?", (proposal["proposal_id"],)).fetchone()[0] == "applied"

    # Data and writes survive a second connection to the same database/schema.
    restarted = db.connect()
    try:
        assert restarted.execute("SELECT title FROM tasks WHERE id=?", (result["task_id"],)).fetchone()[0] == "Confirmed Postgres task"
    finally:
        restarted.close()
