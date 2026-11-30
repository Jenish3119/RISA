"""Opt-in tests against Groq. Set GROQ_API_KEY in the environment; never put it in test output."""
import os
import tempfile
import pytest

from app import agent, db


@pytest.mark.skipif(not os.environ.get("GROQ_API_KEY"), reason="GROQ_API_KEY is not configured")
def test_live_groq_data_answer_and_followup():
    groq = pytest.importorskip("groq")

    model = os.environ.get("GROQ_MODEL", "openai/gpt-oss-20b")
    client = groq.Groq(api_key=os.environ["GROQ_API_KEY"], timeout=15, max_retries=0)
    try:
        models = client.models.list()
        assert any(item.id == model for item in models.data)
    finally:
        client.close()

    old_url, old_path = db.DATABASE_URL, db.DB_PATH
    db.DATABASE_URL = ""
    db.DB_PATH = os.path.join(tempfile.mkdtemp(prefix="risa-groq-live-"), "live.sqlite3")
    con = None
    try:
        con = db.init(reset=True)
        first = agent.chat(con, "groq-live-regression", "Using live data, report registrations and goal as of 2025-04-20.", "2025-04-20")
        assert first["provider"] == "groq"
        assert "get_overview" in {entry["tool"] for entry in first["trace"]}
        assert "2,800" in first["answer"] or "2800" in first["answer"]
        assert "3,200" in first["answer"] or "3200" in first["answer"]

        followup = agent.chat(con, "groq-live-regression", "What percentage of the goal is that?", "2025-04-20")
        assert followup["provider"] == "groq"
        assert "get_overview" in {entry["tool"] for entry in followup["trace"]}
        assert "87.5" in followup["answer"]
    finally:
        if con:
            con.close()
        db.DATABASE_URL, db.DB_PATH = old_url, old_path
