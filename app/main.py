"""CampusFest Growth Center: FastAPI backend. Run: uvicorn app.main:app --port 8000"""
import os, threading, uuid, secrets
from typing import Optional, Literal
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from . import db, metrics as M, agent

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
app = FastAPI(title="CampusFest Growth Center")
CON = db.init()
LOCK = threading.RLock()
ADMIN_TOKEN = os.environ.get("APP_ADMIN_TOKEN", "").strip()


@app.middleware("http")
async def security_headers(request: Request, call_next):
    if (ADMIN_TOKEN or os.environ.get("RENDER")) and request.method not in ("GET", "HEAD", "OPTIONS") and request.url.path.startswith("/api/"):
        if not ADMIN_TOKEN:
            return __import__("starlette.responses", fromlist=["JSONResponse"]).JSONResponse({"detail": "Set APP_ADMIN_TOKEN in the deployment environment to enable dashboard edits."}, status_code=503)
        supplied = request.headers.get("x-admin-token", "")
        if not secrets.compare_digest(supplied, ADMIN_TOKEN):
            return __import__("starlette.responses", fromlist=["JSONResponse"]).JSONResponse({"detail": "Admin token required."}, status_code=401)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'"
    return response


def as_of_default():
    return db.get_setting(CON, "as_of", "2025-03-15")


# ---------------------------------------------------------------- analytics
@app.get("/api/state")
def state(as_of: Optional[str] = None):
    a = as_of or as_of_default()
    with LOCK:
        return {"as_of": a, "provider": agent.provider(), "overview": M.overview(CON, a), "funnel": M.funnel(CON, a), "weekly": M.weekly(CON, a),
                "health": M.health(CON, a), "bottlenecks": M.bottlenecks(CON, a), "campaigns": M.campaigns(CON),
                "decisions": [dict(r) for r in CON.execute("SELECT * FROM decisions ORDER BY id DESC LIMIT 50")]}


@app.get("/api/campaigns/{cid}/weekly")
def campaign_weekly(cid: str, as_of: Optional[str] = None):
    with LOCK:
        return M.weekly(CON, as_of or as_of_default(), cid)


@app.get("/api/simulate")
def simulate(from_id: str, to_id: str, amount: float, as_of: Optional[str] = None):
    with LOCK:
        return M.simulate_shift(CON, as_of or as_of_default(), from_id, to_id, amount)


class Settings(BaseModel):
    as_of: Optional[str] = None
    elasticity: Optional[float] = None


@app.get("/api/settings")
def get_settings():
    ev = M.event_info(CON)
    return {"as_of": as_of_default(), "elasticity": float(db.get_setting(CON, "elasticity", 0.4)), "history_start": ev["history_start"], "history_end": ev["history_end"],
            "event_starts_at": ev["event_starts_at"], "provider": agent.provider()}


@app.put("/api/settings")
def put_settings(s: Settings):
    with LOCK:
        if s.as_of: db.set_setting(CON, "as_of", s.as_of)
        if s.elasticity is not None:
            if not 0.05 <= s.elasticity <= 1.0: raise HTTPException(400, "elasticity must be 0.05–1.0")
            db.set_setting(CON, "elasticity", s.elasticity)
        CON.commit()
    return get_settings()


# ---------------------------------------------------------------- campaigns & source data edits
class CampaignPatch(BaseModel):
    status: Optional[str] = None
    planned_budget_inr: Optional[int] = Field(default=None, ge=0, le=100_000_000)
    owner_name: Optional[str] = None
    notes: Optional[str] = None


@app.patch("/api/campaigns/{cid}")
def patch_campaign(cid: str, p: CampaignPatch):
    ch = {k: v for k, v in p.model_dump().items() if v is not None}
    if "status" in ch and ch["status"] not in ("active", "paused", "stopped"): raise HTTPException(400, "bad status")
    with LOCK:
        if not CON.execute("SELECT 1 FROM campaigns WHERE campaign_id=?", (cid,)).fetchone(): raise HTTPException(404)
        if ch:
            CON.execute(f"UPDATE campaigns SET {', '.join(k + '=?' for k in ch)} WHERE campaign_id=?", list(ch.values()) + [cid])
            db.audit(CON, "campaign", cid, ch); CON.commit()
        return dict(CON.execute("SELECT * FROM campaigns WHERE campaign_id=?", (cid,)).fetchone())


@app.get("/api/daily")
def list_daily(campaign_id: Optional[str] = None, limit: int = 60):
    q, a = "SELECT * FROM daily_marketing", []
    if campaign_id: q += " WHERE campaign_id=?"; a.append(campaign_id)
    with LOCK:
        return [dict(r) for r in CON.execute(q + " ORDER BY activity_date DESC LIMIT ?", a + [limit])]


class Daily(BaseModel):
    campaign_id: str
    activity_date: str
    impressions: int = Field(default=0, ge=0)
    clicks: int = Field(default=0, ge=0)
    reported_reach: int = Field(default=0, ge=0)
    landing_page_sessions: int = Field(default=0, ge=0)
    registration_starts: int = Field(default=0, ge=0)
    marketing_spend_inr: int = 0
    platform: str = "manual entry"


@app.post("/api/daily")
def add_daily(d: Daily):
    with LOCK:
        if not CON.execute("SELECT 1 FROM campaigns WHERE campaign_id=?", (d.campaign_id,)).fetchone(): raise HTTPException(400, "unknown campaign")
        aid = f"AD-{d.campaign_id}-{d.activity_date.replace('-', '')[4:]}-M{uuid.uuid4().hex[:4]}"
        CON.execute("INSERT INTO daily_marketing VALUES (?,?,?,?,?,?,?,?,?,?,1)", (aid, d.campaign_id, d.activity_date, d.impressions, d.clicks, d.reported_reach,
                    d.landing_page_sessions, d.registration_starts, d.marketing_spend_inr, d.platform))
        db.audit(CON, "daily_marketing", aid, {"added": d.model_dump()}); CON.commit()
        return {"activity_id": aid}


class DailyPatch(BaseModel):
    impressions: Optional[int] = None
    clicks: Optional[int] = None
    reported_reach: Optional[int] = None
    landing_page_sessions: Optional[int] = None
    registration_starts: Optional[int] = None
    marketing_spend_inr: Optional[int] = None


@app.patch("/api/daily/{aid}")
def patch_daily(aid: str, p: DailyPatch):
    ch = {k: v for k, v in p.model_dump().items() if v is not None}
    with LOCK:
        old = CON.execute("SELECT * FROM daily_marketing WHERE activity_id=?", (aid,)).fetchone()
        if not old: raise HTTPException(404)
        if ch:
            CON.execute(f"UPDATE daily_marketing SET {', '.join(k + '=?' for k in ch)}, edited=1 WHERE activity_id=?", list(ch.values()) + [aid])
            db.audit(CON, "daily_marketing", aid, {"from": {k: old[k] for k in ch}, "to": ch}); CON.commit()
        return dict(CON.execute("SELECT * FROM daily_marketing WHERE activity_id=?", (aid,)).fetchone())


@app.delete("/api/daily/{aid}")
def delete_daily(aid: str):
    with LOCK:
        CON.execute("DELETE FROM daily_marketing WHERE activity_id=?", (aid,)); db.audit(CON, "daily_marketing", aid, {"deleted": True}); CON.commit()
    return {"deleted": aid}


@app.get("/api/targets")
def get_targets():
    return [dict(r) for r in CON.execute("SELECT * FROM targets ORDER BY effective_at")]


class Target(BaseModel):
    effective_at: str
    identified_external_people_goal: int
    registration_goal: int
    unique_external_visitors_goal: int
    marketing_budget_inr: int
    target_version: str = "Revised in Growth Center"


@app.post("/api/targets")
def add_target(t: Target):
    with LOCK:
        CON.execute("INSERT OR REPLACE INTO targets VALUES (?,?,?,?,?,?)", (t.effective_at if len(t.effective_at) > 10 else t.effective_at + " 00:00:00", t.identified_external_people_goal,
                    t.registration_goal, t.unique_external_visitors_goal, t.marketing_budget_inr, t.target_version))
        db.audit(CON, "targets", t.effective_at, t.model_dump()); CON.commit()
    return get_targets()


@app.get("/api/thresholds")
def get_thresholds():
    return M.thresholds(CON)


class Thr(BaseModel):
    scale: float
    change: float
    stop: float


@app.put("/api/thresholds/{metric}")
def put_threshold(metric: str, t: Thr):
    with LOCK:
        CON.execute("UPDATE thresholds SET scale=?, change=?, stop=? WHERE metric=?", (t.scale, t.change, t.stop, metric))
        db.audit(CON, "threshold", metric, t.model_dump()); CON.commit()
    return M.thresholds(CON)


# ---------------------------------------------------------------- tasks & decisions
class Task(BaseModel):
    title: str = Field(min_length=1, max_length=240)
    campaign_id: Optional[str] = None
    owner_name: Optional[str] = None
    due_date: Optional[str] = None
    status: Literal["todo", "in_progress", "blocked", "done"] = "todo"
    priority: Literal["low", "medium", "high"] = "medium"
    rationale: str = ""


class TaskPatch(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=240)
    campaign_id: Optional[str] = None
    owner_name: Optional[str] = None
    due_date: Optional[str] = None
    status: Optional[Literal["todo", "in_progress", "blocked", "done"]] = None
    priority: Optional[Literal["low", "medium", "high"]] = None
    rationale: Optional[str] = None


@app.get("/api/tasks")
def tasks():
    return [dict(r) for r in CON.execute("SELECT * FROM tasks ORDER BY CASE status WHEN 'done' THEN 1 ELSE 0 END, due_date")]


@app.post("/api/tasks")
def add_task(t: Task):
    with LOCK:
        cur = CON.execute("INSERT INTO tasks (title,campaign_id,owner_name,due_date,status,priority,source,rationale,created_at,updated_at) VALUES (?,?,?,?,?,?,'user',?,?,?) RETURNING id",
                          (t.title, t.campaign_id or None, t.owner_name, t.due_date, t.status, t.priority, t.rationale, db.now(), db.now()))
        task_id = cur.fetchone()[0]
        db.audit(CON, "task", task_id, t.model_dump()); CON.commit()
        return dict(CON.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone())


@app.patch("/api/tasks/{tid}")
def patch_task(tid: int, p: TaskPatch):
    ch = {k: v for k, v in p.model_dump().items() if v is not None}
    with LOCK:
        if ch:
            CON.execute(f"UPDATE tasks SET {', '.join(k + '=?' for k in ch)}, updated_at=? WHERE id=?", list(ch.values()) + [db.now(), tid])
            db.audit(CON, "task", tid, ch); CON.commit()
        r = CON.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
        if not r: raise HTTPException(404)
        return dict(r)


@app.delete("/api/tasks/{tid}")
def delete_task(tid: int):
    with LOCK:
        CON.execute("DELETE FROM tasks WHERE id=?", (tid,)); db.audit(CON, "task", tid, {"deleted": True}); CON.commit()
    return {"deleted": tid}


class Decision(BaseModel):
    campaign_id: str
    decision: Literal["scale", "hold", "change", "stop"]
    rationale: str


@app.post("/api/decisions")
def add_decision(d: Decision):
    with LOCK:
        cur = CON.execute("INSERT INTO decisions (campaign_id,decision,rationale,source,created_at) VALUES (?,?,?,'user',?) RETURNING id", (d.campaign_id, d.decision, d.rationale, db.now()))
        decision_id = cur.fetchone()[0]
        db.audit(CON, "decision", decision_id, d.model_dump()); CON.commit()
    return {"id": decision_id}


@app.get("/api/audit")
def audit_log(limit: int = 100):
    return [dict(r) for r in CON.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,))]


# ---------------------------------------------------------------- chat
class ChatIn(BaseModel):
    session_id: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")
    message: str = Field(min_length=1, max_length=4000)
    as_of: Optional[str] = None


@app.post("/api/chat")
def chat(c: ChatIn):
    with LOCK:
        return agent.chat(CON, c.session_id, c.message, c.as_of or as_of_default())


@app.get("/api/chat/{sid}")
def chat_history(sid: str):
    import json
    rows = [dict(r) for r in CON.execute("SELECT * FROM chat_messages WHERE session_id=? ORDER BY id", (sid,))]
    for r in rows: r["meta"] = json.loads(r["meta"] or "{}")
    return {"messages": rows, "pending": [dict(r) for r in CON.execute("SELECT * FROM pending_actions WHERE session_id=? AND status='pending'", (sid,))]}


@app.post("/api/actions/{aid}/confirm")
def confirm(aid: int):
    with LOCK:
        r = agent.execute_action(CON, aid)
        if "error" in r: raise HTTPException(400, r["error"])
        return r


@app.post("/api/actions/{aid}/reject")
def reject(aid: int):
    with LOCK:
        return agent.reject_action(CON, aid)


@app.post("/api/reset")
def reset():
    """Reload the original RISA source data and the seed tasks (judges' 'original data' state)."""
    global CON
    with LOCK:
        db.load_source(CON); db.seed_management(CON)
    return {"reset": True}


# ---------------------------------------------------------------- static UI
app.mount("/static", StaticFiles(directory=os.path.join(ROOT, "static")), name="static")


@app.get("/")
def index():
    return FileResponse(os.path.join(ROOT, "static", "index.html"))
