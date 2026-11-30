"""AI Growth Analyst: an LLM that answers only from the app's live data through tools, and can
propose (never silently execute) tasks, campaign changes and decisions. Writes need the user's
confirmation (a button in the UI, or a plain "yes"/"confirm" reply in chat).

Provider: Groq (GROQ_API_KEY, with a free developer tier).
Without a key it falls back to a small rules engine that uses the same tools, and says so."""
import os, re, json, sqlite3, datetime as dt, logging
from . import metrics as M
from .db import now, audit, get_setting

MAX_ROWS = 200
logger = logging.getLogger(__name__)

# ------------------------------------------------------------------ data dictionary (also tells the model what is NOT in the data)
DICTIONARY = {
    "tables": {
        "campaigns": "campaign_id, campaign_name, channel, target_audience, objective, owner_name, planned_start_at, planned_end_at, status (active/paused/stopped), planned_budget_inr (team's planned allocation, editable), notes",
        "daily_marketing": "activity_id, campaign_id, activity_date (IST date), impressions, clicks, reported_reach, landing_page_sessions, registration_starts, marketing_spend_inr (net; negative = vendor credit), platform. Anonymous event counts, NOT people.",
        "people": "person_id, person_name, person_type (external/internal/staff/test), first_seen_at, first_touch_source (campaign/walk_in/internal_registration/event_access), first_campaign_id. Only external people count toward goals. Names can repeat; use person_id.",
        "interactions": "interaction_id, person_id, campaign_id, occurred_at, event_type (page_visit, registration_start, brochure_download, nurture_email_sent/opened/clicked, opted_out, event_question_submitted)",
        "registrations": "registration_id, person_id, campaign_id (acquisition source), registered_at",
        "registration_history": "history_id, registration_id, person_id, campaign_id, effective_at, status (interested/confirmed/cancelled/waitlisted). Use the LATEST version at or before the as-of cutoff per registration.",
        "checkins": "event_id, person_id, registration_id, campaign_id, occurred_at, result (admitted/denied/pending), verification (verified/unverified), source (scanner/manual). Attendance = admitted AND verified; count distinct person_id.",
        "targets": "effective_at, identified_external_people_goal, registration_goal, unique_external_visitors_goal, marketing_budget_inr, target_version. The latest version at or before the as-of date applies.",
        "tasks": "id, title, campaign_id, owner_name, due_date, status (todo/in_progress/done/blocked), priority, source (user/ai/seed), rationale",
        "decisions": "id, campaign_id, decision (scale/hold/change/stop), rationale, source, created_at",
        "thresholds": "metric, label, direction, scale, change, stop, unit, basis",
    },
    "event": "CampusFest 2025, 12–13 Apr 2025 (synthetic). Records 15 Jan–20 Apr 2025. Currency INR, timezone IST.",
    "not_in_data": [
        "No ages, colleges, courses, gender, city or location of people, so no demographic or geographic breakdowns.",
        "No ticket price or revenue; spend is marketing spend only.",
        "No cost per campaign activity type (creative, influencer fee) beyond the daily net ledger amount.",
        "No unique reach across days (reported_reach cannot be summed into people).",
        "No incremental (causal) lift measurement for any campaign or for sponsor activations; attribution is single-touch first source.",
        "No 2026 data: projections for the future are assumptions built on 2025 rates.",
        "No information on why individual people cancelled or did not show up.",
    ],
}

TOOLS = [
    {"name": "get_overview", "description": "Targets vs actuals, pace vs the registration path, projected final attendees, and budget status as of a date.",
     "input_schema": {"type": "object", "properties": {"as_of": {"type": "string", "description": "YYYY-MM-DD; defaults to the dashboard date"}}}},
    {"name": "get_funnel", "description": "Full funnel and unit economics per campaign and total (impressions → clicks → form starts → identified → registered → confirmed → attended; spend, CTR, CPC, cost per registration, cost per attendee, projected attendees). Optional start_date gives a window (cohort) view.",
     "input_schema": {"type": "object", "properties": {"campaign_id": {"type": "string"}, "start_date": {"type": "string"}, "as_of": {"type": "string"}}}},
    {"name": "get_weekly_trend", "description": "Weekly registrations, identified people, spend, clicks and cumulative registrations vs the target path.",
     "input_schema": {"type": "object", "properties": {"campaign_id": {"type": "string"}, "as_of": {"type": "string"}}}},
    {"name": "check_campaign_health", "description": "Scale / hold / change / stop recommendation per campaign from the last N days vs the team's thresholds, with each signal shown.",
     "input_schema": {"type": "object", "properties": {"as_of": {"type": "string"}, "window_days": {"type": "integer"}}}},
    {"name": "find_bottlenecks", "description": "For each campaign, stage conversion rates relative to all campaigns; the weakest stage is the bottleneck.",
     "input_schema": {"type": "object", "properties": {"as_of": {"type": "string"}}}},
    {"name": "simulate_budget_shift", "description": "What-if: move INR between two campaigns using a diminishing-returns curve (elasticity 0.4, weak evidence). Returns attendee change per campaign and net.",
     "input_schema": {"type": "object", "properties": {"from_campaign_id": {"type": "string"}, "to_campaign_id": {"type": "string"}, "amount_inr": {"type": "number"}, "as_of": {"type": "string"}},
                      "required": ["from_campaign_id", "to_campaign_id", "amount_inr"]}},
    {"name": "list_campaigns", "description": "Campaign list with ids, owners, status and planned budget.", "input_schema": {"type": "object", "properties": {}}},
    {"name": "list_tasks", "description": "Tasks in the management tool, optionally filtered.",
     "input_schema": {"type": "object", "properties": {"status": {"type": "string"}, "campaign_id": {"type": "string"}}}},
    {"name": "get_data_dictionary", "description": "Tables, fields, definitions and what the data does NOT contain. Call this before saying a question can or cannot be answered.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "run_sql", "description": "Read-only SQLite SELECT over the tables in the data dictionary, for questions the other tools do not cover (custom cuts, counts, calculations). Max 200 rows. Respect the definitions: external people only, admitted+verified for attendance, latest status version, as-of cutoffs (timestamps are 'YYYY-MM-DD HH:MM:SS' IST text).",
     "input_schema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}},
    {"name": "propose_task", "description": "Propose a new task in the management tool. It is NOT created until the user confirms.",
     "input_schema": {"type": "object", "properties": {"title": {"type": "string"}, "campaign_id": {"type": "string"}, "owner_name": {"type": "string"}, "due_date": {"type": "string"},
                                                        "priority": {"type": "string", "enum": ["low", "medium", "high"]}, "rationale": {"type": "string"}}, "required": ["title", "rationale"]}},
    {"name": "propose_campaign_change", "description": "Propose changing a campaign's status (active/paused/stopped) and/or planned budget. NOT applied until the user confirms.",
     "input_schema": {"type": "object", "properties": {"campaign_id": {"type": "string"}, "status": {"type": "string", "enum": ["active", "paused", "stopped"]},
                                                        "planned_budget_inr": {"type": "number"}, "rationale": {"type": "string"}}, "required": ["campaign_id", "rationale"]}},
    {"name": "propose_decision", "description": "Propose logging a scale/hold/change/stop decision for a campaign in the decision log. NOT logged until the user confirms.",
     "input_schema": {"type": "object", "properties": {"campaign_id": {"type": "string"}, "decision": {"type": "string", "enum": ["scale", "hold", "change", "stop"]}, "rationale": {"type": "string"}},
                      "required": ["campaign_id", "decision", "rationale"]}},
    {"name": "propose_task_update", "description": "Propose updating an existing task's status, owner or due date. NOT applied until the user confirms.",
     "input_schema": {"type": "object", "properties": {"task_id": {"type": "integer"}, "status": {"type": "string", "enum": ["todo", "in_progress", "done", "blocked"]},
                                                        "owner_name": {"type": "string"}, "due_date": {"type": "string"}, "rationale": {"type": "string"}}, "required": ["task_id"]}},
]

SYSTEM = """You are the AI Growth Analyst inside the CampusFest Growth Center, used by the festival's marketing team to grow ACTUAL ATTENDANCE.
The dashboard date ("as of") is {as_of} (end of day, IST). The event runs {event_start} to {event_end}. Treat the as-of date as "today" unless the user names another date.

Rules:
1. Every number you state must come from a tool result in this conversation. Call tools first; never estimate from general knowledge. For any arithmetic, show the inputs and the result (e.g. "₹93,000 ÷ 680 = ₹137").
2. Separate evidence from assumption. Label projections, the elasticity (0.4, weak) and benchmark show-up rates as assumptions.
3. If the data cannot answer (see get_data_dictionary "not_in_data"), say so plainly, say what data would be needed, and offer the closest answer the data does support. Do not guess.
4. Recommend concrete actions (scale / change / stop, budget moves, tasks) with the reason and the number behind it, and note risks or what to monitor. Whenever you recommend a specific change the team could execute, call the relevant propose_* tool in the same turn so the user can review a confirmation card.
5. To change anything (tasks, campaign status or budget, decisions) use a propose_* tool. Tell the user it is waiting for their confirmation. Never claim a change is done unless a tool result says it was applied.
6. Be concise: lead with the answer, then 2–5 bullets of support. Use ₹ and Indian digit grouping where natural. Refer to campaigns by name (and id).
7. When you report campaign health, use the tool's `recommendation` field exactly and say which window you used (default 14 days). If your own judgement differs (e.g. you would scale a HOLD campaign), say it is your judgement and give the number that supports it.
8. Definitions: attendees = distinct external people with an admitted+verified check-in; registrations = distinct external people; confirmed = latest status at the cutoff; spend is net of credits. Impressions/clicks/sessions are events, not people.
"""


# ------------------------------------------------------------------ tool execution
class Ctx:
    def __init__(self, con, session_id, as_of):
        self.con, self.session_id, self.as_of = con, session_id, as_of
        self.trace, self.proposals, self.model = [], [], None


def _sql_readonly(con, query):
    q = query.strip().rstrip(";")
    if not re.match(r"(?is)^\s*(with|select)\b", q) or re.search(r"(?i)\b(insert|update|delete|drop|alter|create|attach|pragma|replace|vacuum|load_extension)\b", q) or ";" in q or re.search(r"(?i)\bsqlite_", q):
        return {"error": "Only a single read-only SELECT (or WITH … SELECT) statement is allowed."}
    from . import db
    from pathlib import Path
    if db.DATABASE_URL:
        ro = db.connect()
        ro.raw.execute("SET TRANSACTION READ ONLY")
    else:
        ro = sqlite3.connect(Path(db.DB_PATH).resolve().as_uri() + "?mode=ro", uri=True)
        ro.row_factory = sqlite3.Row
    try:
        if not db.DATABASE_URL:
            ro.execute("PRAGMA query_only=ON")
        cur = ro.execute(q)
        rows = cur.fetchmany(MAX_ROWS + 1)
        cols = [d[0] for d in cur.description] if cur.description else []
        return {"columns": cols, "rows": [list(r) for r in rows[:MAX_ROWS]], "truncated": len(rows) > MAX_ROWS}
    except Exception as e:
        return {"error": f"SQL error: {e}"}
    finally:
        ro.close()


def _propose(ctx, kind, payload, summary):
    con = ctx.con
    cur = con.execute("INSERT INTO pending_actions (session_id,kind,payload,summary,status,created_at) VALUES (?,?,?,?, 'pending', ?) RETURNING id",
                      (ctx.session_id, kind, json.dumps(payload), summary, now()))
    action_id = cur.fetchone()[0]
    con.commit()
    p = {"id": action_id, "kind": kind, "summary": summary, "payload": payload, "status": "pending"}
    ctx.proposals.append(p)
    return {"proposal_id": p["id"], "status": "pending_user_confirmation", "summary": summary}


def run_tool(ctx, name, args):
    con, a = ctx.con, dict(args or {})
    as_of = a.get("as_of") or ctx.as_of
    camp_ids = {r["campaign_id"] for r in con.execute("SELECT campaign_id FROM campaigns")}
    def chk(cid):
        if cid and cid not in camp_ids:
            raise ValueError(f"Unknown campaign_id {cid}. Valid: {sorted(camp_ids)}")
    try:
        if name == "get_overview":
            return M.overview(con, as_of)
        if name == "get_funnel":
            chk(a.get("campaign_id")); return M.funnel(con, as_of, a.get("campaign_id"), a.get("start_date"))
        if name == "get_weekly_trend":
            chk(a.get("campaign_id")); return M.weekly(con, as_of, a.get("campaign_id"))
        if name == "check_campaign_health":
            return M.health(con, as_of, int(a.get("window_days") or 14))
        if name == "find_bottlenecks":
            return M.bottlenecks(con, as_of)
        if name == "simulate_budget_shift":
            chk(a["from_campaign_id"]); chk(a["to_campaign_id"])
            return M.simulate_shift(con, as_of, a["from_campaign_id"], a["to_campaign_id"], float(a["amount_inr"]))
        if name == "list_campaigns":
            return M.campaigns(con)
        if name == "list_tasks":
            q, p = "SELECT * FROM tasks WHERE 1=1", []
            if a.get("status"): q += " AND status=?"; p.append(a["status"])
            if a.get("campaign_id"): q += " AND campaign_id=?"; p.append(a["campaign_id"])
            return [dict(r) for r in con.execute(q + " ORDER BY due_date", p)]
        if name == "get_data_dictionary":
            return DICTIONARY
        if name == "run_sql":
            if len(str(a.get("query", ""))) > 4000:
                return {"error": "Query is too long (maximum 4000 characters)."}
            return _sql_readonly(con, a["query"])
        if name == "propose_task":
            chk(a.get("campaign_id"))
            payload = {k: a.get(k) for k in ("title", "campaign_id", "owner_name", "due_date", "priority", "rationale")}
            payload["priority"] = payload.get("priority") or "medium"
            return _propose(ctx, "create_task", payload, f"Create task “{a['title']}”" + (f" for {a['owner_name']}" if a.get("owner_name") else "") + (f", due {a['due_date']}" if a.get("due_date") else ""))
        if name == "propose_campaign_change":
            chk(a["campaign_id"])
            if not a.get("status") and a.get("planned_budget_inr") is None:
                return {"error": "Give a status and/or planned_budget_inr."}
            if a.get("status") not in (None, "active", "paused", "stopped"):
                return {"error": "Invalid campaign status."}
            if a.get("planned_budget_inr") is not None and not 0 <= float(a["planned_budget_inr"]) <= 100_000_000:
                return {"error": "Budget must be between ₹0 and ₹10 crore."}
            c = con.execute("SELECT campaign_name,status,planned_budget_inr FROM campaigns WHERE campaign_id=?", (a["campaign_id"],)).fetchone()
            parts = []
            if a.get("status"): parts.append(f"status {c['status']} → {a['status']}")
            if a.get("planned_budget_inr") is not None: parts.append(f"planned budget ₹{c['planned_budget_inr']:,} → ₹{int(a['planned_budget_inr']):,}")
            return _propose(ctx, "update_campaign", {k: a.get(k) for k in ("campaign_id", "status", "planned_budget_inr", "rationale")}, f"{c['campaign_name']}: " + ", ".join(parts))
        if name == "propose_decision":
            chk(a["campaign_id"])
            if a.get("decision") not in ("scale", "hold", "change", "stop"):
                return {"error": "Invalid decision."}
            n = con.execute("SELECT campaign_name FROM campaigns WHERE campaign_id=?", (a["campaign_id"],)).fetchone()[0]
            return _propose(ctx, "log_decision", {k: a.get(k) for k in ("campaign_id", "decision", "rationale")}, f"Log decision {a['decision'].upper()} for {n}")
        if name == "propose_task_update":
            t = con.execute("SELECT * FROM tasks WHERE id=?", (a["task_id"],)).fetchone()
            if not t:
                return {"error": f"No task {a['task_id']}"}
            ch = {k: a[k] for k in ("status", "owner_name", "due_date") if a.get(k)}
            if ch.get("status") not in (None, "todo", "in_progress", "blocked", "done"):
                return {"error": "Invalid task status."}
            return _propose(ctx, "update_task", {"task_id": a["task_id"], **ch, "rationale": a.get("rationale")}, f"Task #{t['id']} “{t['title']}”: " + ", ".join(f"{k} → {v}" for k, v in ch.items()))
        return {"error": f"Unknown tool {name}"}
    except Exception as e:
        return {"error": str(e)}


def execute_action(con, action_id, actor="user"):
    """Apply a confirmed proposal. Returns a dict describing what changed."""
    p = con.execute("SELECT * FROM pending_actions WHERE id=?", (action_id,)).fetchone()
    if not p or p["status"] != "pending":
        return {"error": "Not a pending action."}
    d = json.loads(p["payload"])
    if p["kind"] == "create_task":
        cur = con.execute("INSERT INTO tasks (title,campaign_id,owner_name,due_date,status,priority,source,rationale,created_at,updated_at) VALUES (?,?,?,?,'todo',?, 'ai',?,?,?) RETURNING id",
                          (d["title"], d.get("campaign_id"), d.get("owner_name"), d.get("due_date"), d.get("priority") or "medium", d.get("rationale") or "", now(), now()))
        task_id = cur.fetchone()[0]
        audit(con, "task", task_id, {"created": d}, "ai+user"); res = {"task_id": task_id}
    elif p["kind"] == "update_campaign":
        sets, vals = [], []
        if d.get("status"): sets.append("status=?"); vals.append(d["status"])
        if d.get("planned_budget_inr") is not None: sets.append("planned_budget_inr=?"); vals.append(int(d["planned_budget_inr"]))
        con.execute(f"UPDATE campaigns SET {', '.join(sets)} WHERE campaign_id=?", vals + [d["campaign_id"]])
        audit(con, "campaign", d["campaign_id"], d, "ai+user"); res = {"campaign_id": d["campaign_id"]}
    elif p["kind"] == "log_decision":
        cur = con.execute("INSERT INTO decisions (campaign_id,decision,rationale,source,created_at) VALUES (?,?,?,'ai',?) RETURNING id", (d["campaign_id"], d["decision"], d["rationale"], now()))
        decision_id = cur.fetchone()[0]
        audit(con, "decision", decision_id, d, "ai+user"); res = {"decision_id": decision_id}
    elif p["kind"] == "update_task":
        ch = {k: d[k] for k in ("status", "owner_name", "due_date") if d.get(k)}
        con.execute(f"UPDATE tasks SET {', '.join(k + '=?' for k in ch)}, updated_at=? WHERE id=?", list(ch.values()) + [now(), d["task_id"]])
        audit(con, "task", d["task_id"], ch, "ai+user"); res = {"task_id": d["task_id"]}
    else:
        return {"error": "unknown kind"}
    con.execute("UPDATE pending_actions SET status='applied', resolved_at=? WHERE id=?", (now(), action_id))
    con.commit()
    return {"applied": True, "summary": p["summary"], **res}


def reject_action(con, action_id):
    con.execute("UPDATE pending_actions SET status='rejected', resolved_at=? WHERE id=? AND status='pending'", (now(), action_id))
    con.commit()
    return {"rejected": True}


# ------------------------------------------------------------------ provider
def provider():
    p = os.environ.get("LLM_PROVIDER", "auto").lower()
    if p in ("auto", "groq") and os.environ.get("GROQ_API_KEY"):
        return "groq"
    return "rules"


def _clip(obj, n=12000):
    s = json.dumps(obj, default=str)
    return s if len(s) <= n else s[:n] + ' …"(truncated; narrow the query)"'


def _safe_log_value(value, limit=100):
    """Strip credential-shaped values from metadata supplied by an HTTP response."""
    value = str(value or "unknown")
    secret = os.environ.get("GROQ_API_KEY", "")
    if secret:
        value = value.replace(secret, "[redacted]")
    value = re.sub(r"(?i)Bearer\s+\S+", "Bearer [redacted]", value)
    value = re.sub(r"\bgsk_[A-Za-z0-9_-]+", "[redacted]", value)
    return value[:limit]


def _create_groq_client(api_key, timeout):
    """Create the supported Groq client; leave endpoint and access policy at provider defaults."""
    from groq import Groq
    return Groq(api_key=api_key, timeout=timeout, max_retries=0)


def _completion_dict(completion):
    if isinstance(completion, dict):
        return completion
    if hasattr(completion, "model_dump"):
        return completion.model_dump(exclude_none=False)
    if hasattr(completion, "dict"):
        return completion.dict(exclude_none=False)
    raise TypeError("Unexpected Groq SDK response type")


def _groq_error_details(error):
    """Classify SDK errors using status and response metadata without logging body text."""
    status = getattr(error, "status_code", None)
    response = getattr(error, "response", None)
    headers = getattr(response, "headers", {}) or {}
    body = getattr(error, "body", None)
    if body is None and response is not None:
        try:
            body = response.json()
        except Exception:
            body = getattr(response, "text", "")

    detail = body.get("error", body) if isinstance(body, dict) else {}
    if not isinstance(detail, dict):
        detail = {}
    error_type = _safe_log_value(detail.get("type"))
    error_code = _safe_log_value(detail.get("code"))
    message = str(detail.get("message", "")).lower() if detail else ""
    if isinstance(body, bytes):
        raw_body = body.decode("utf-8", errors="ignore").lower()
    else:
        raw_body = body.lower() if isinstance(body, str) else ""
    server = str(headers.get("server", "")).lower()
    content_type = str(headers.get("content-type", "")).lower()
    has_edge_markers = "cloudflare" in server or "text/html" in content_type or any(
        marker in raw_body for marker in ("cloudflare", "cf-chl-", "attention required", "error 1020")
    )
    if status == 401 or type(error).__name__ == "AuthenticationError":
        category = "authentication"
    elif status == 403 and has_edge_markers:
        category = "edge_or_network_restriction"
    elif status == 403 and re.search(
        r"model.{0,80}(?:permission|access|available|not found|does not exist|unavailable|not enabled|unsupported)|"
        r"(?:permission|access).{0,80}model", message
    ):
        category = "model_permission"
    elif status == 403 and isinstance(body, dict):
        category = "provider_permission"
    elif status == 403:
        category = "forbidden_response_unclassified"
    elif status == 429:
        category = "rate_limit"
    elif "timeout" in type(error).__name__.lower():
        category = "timeout"
    elif "connection" in type(error).__name__.lower():
        category = "network_connection"
    else:
        category = "sdk_error"

    request_id = "unknown"
    for header in ("x-request-id", "request-id", "cf-ray"):
        if headers.get(header):
            request_id = _safe_log_value(headers[header])
            break
    retry_after = _safe_log_value(headers.get("retry-after", ""), 40) if headers else ""
    return status or "unknown", category, error_type, error_code, request_id, retry_after


def _groq_loop(ctx, system, history, user_msg, max_steps=8):
    """Groq's official SDK tool-call loop; local tools remain confirmation-gated."""
    key = os.environ["GROQ_API_KEY"]
    model = os.environ.get("GROQ_MODEL", "openai/gpt-oss-20b")
    ctx.model = model
    try:
        timeout = max(5, min(90, int(os.environ.get("GROQ_TIMEOUT", "30"))))
    except (TypeError, ValueError):
        timeout = 30
    client = _create_groq_client(key, timeout)
    try:
        return _groq_loop_with_client(client, ctx, system, history, user_msg, model, max_steps)
    finally:
        client.close()


def _groq_loop_with_client(client, ctx, system, history, user_msg, model, max_steps):
    tools = [{"type": "function", "function": {"name": t["name"], "description": t["description"], "parameters": t["input_schema"]}}
             for t in TOOLS]
    messages = [{"role": "system", "content": system}]
    messages.extend({"role": h["role"], "content": h["content"]} for h in history)
    messages.append({"role": "user", "content": user_msg})
    for step in range(max_steps):
        body = {
            "model": model,
            "messages": messages,
            "tools": tools,
            "tool_choice": "auto",
            # GPT-OSS 20B supports local tool calls but not parallel tool calls on Groq.
            "parallel_tool_calls": False,
            # Avoid returning private reasoning content that must not be replayed as chat history.
            "include_reasoning": False,
            "temperature": 0.2,
            "max_completion_tokens": 2048,
        }
        try:
            out = _completion_dict(client.chat.completions.create(**body))
        except Exception as e:
            status, category, error_type, error_code, request_id, retry_after = _groq_error_details(e)
            logger.warning(
                "Groq SDK request failed model=%s category=%s status=%s error_type=%s error_code=%s request_id=%s retry_after=%s step=%s",
                model, category, status, error_type, error_code, request_id, retry_after, step + 1,
            )
            raise RuntimeError(f"Groq API request failed ({category}; HTTP {status}).") from None

        choices = out.get("choices") if isinstance(out, dict) else None
        if not choices or not isinstance(choices[0], dict) or not isinstance(choices[0].get("message"), dict):
            logger.warning("Groq response shape invalid model=%s step=%s response_id=%s", model, step + 1,
                           str(out.get("id", "unknown"))[:100] if isinstance(out, dict) else "unknown")
            raise RuntimeError("Groq API returned an incomplete response.")
        choice = choices[0]
        msg = choice["message"]
        calls = msg.get("tool_calls") or []
        if not calls:
            content = msg.get("content")
            if isinstance(content, list):
                content = "\n".join(part.get("text", "") for part in content if isinstance(part, dict))
            if not isinstance(content, str) or not content.strip():
                refusal = msg.get("refusal")
                if isinstance(refusal, str) and refusal.strip():
                    return refusal.strip()
                logger.warning("Groq response had no answer or tool calls model=%s step=%s finish_reason=%s",
                               model, step + 1, choice.get("finish_reason", "unknown"))
                raise RuntimeError("Groq API returned no answer.")
            return content.strip()

        # Replay only the OpenAI-compatible assistant fields. Groq's GPT-OSS `reasoning`
        # extension is intentionally not included in the next request's conversation.
        assistant_message = {"role": "assistant"}
        if isinstance(msg.get("content"), str) or msg.get("content") is None:
            assistant_message["content"] = msg.get("content")
        assistant_message["tool_calls"] = []
        tool_messages = []
        for call in calls:
            if not isinstance(call, dict):
                continue
            fn = call.get("function") or {}
            call_id, name = call.get("id"), fn.get("name")
            if not call_id or not name:
                logger.warning("Groq returned malformed tool call model=%s step=%s", model, step + 1)
                continue
            try:
                args = json.loads(fn.get("arguments") or "{}")
                if not isinstance(args, dict):
                    raise ValueError("arguments must be an object")
            except (TypeError, ValueError):
                logger.warning("Groq returned invalid tool arguments model=%s tool=%s step=%s", model, str(name)[:80], step + 1)
                args = {}
                result = {"error": "Tool arguments were not valid JSON. Please retry with valid arguments."}
            else:
                result = run_tool(ctx, name, args)
                ctx.trace.append({"tool": name, "args": args})
            assistant_message["tool_calls"].append({
                "id": call_id, "type": "function", "function": {
                    "name": name, "arguments": json.dumps(args, separators=(",", ":")),
                },
            })
            tool_messages.append({"role": "tool", "tool_call_id": call_id, "content": _clip(result)})
        if not assistant_message["tool_calls"]:
            logger.warning("Groq returned no usable tool calls model=%s step=%s", model, step + 1)
            raise RuntimeError("Groq API returned unusable tool calls.")
        messages.append(assistant_message)
        messages.extend(tool_messages)
    return "I stopped after too many tool steps. Please narrow the question."


# ------------------------------------------------------------------ rules fallback (no LLM key)
def _inr(x):
    return "₹{:,}".format(int(round(x))) if x is not None else "n/a"


def _rules(ctx, msg):
    m = msg.lower(); con = ctx.con
    names = {r["campaign_id"]: r["campaign_name"] for r in con.execute("SELECT campaign_id,campaign_name FROM campaigns")}
    def find_campaigns():
        hits = []
        for cid, n in names.items():
            if cid.lower() in m or n.lower() in m or n.split()[0].lower() in m.split():
                hits.append(cid)
        return hits
    note = ("\n\n_Rules mode: the AI model is unavailable right now, so this is a basic answer from the same data. Try again in a minute._" if provider() != "rules"
            else "\n\n_Rules mode: no Groq key is configured, so I only handle common questions. Set GROQ_API_KEY for full analysis._")
    amt = re.search(r"(?:₹|rs\.?|inr)?\s*([\d,]+)\s*(k|l|lakh)?", m)
    if re.search(r"\b(move|shift|reallocat)", m) and amt and len(find_campaigns()) >= 2:
        v = float(amt.group(1).replace(",", "")); v *= {"k": 1e3, "l": 1e5, "lakh": 1e5}.get(amt.group(2) or "", 1)
        cs = find_campaigns(); r = run_tool(ctx, "simulate_budget_shift", {"from_campaign_id": cs[0], "to_campaign_id": cs[1], "amount_inr": v}); ctx.trace.append({"tool": "simulate_budget_shift", "args": {}})
        if "error" in r: return r["error"] + note
        d = r["detail"]
        return (f"Moving {_inr(v)} from {names[cs[0]]} to {names[cs[1]]} changes projected attendees by **{r['net_attendee_change']:+d}** "
                f"({d[cs[0]]['attendees_before']}→{d[cs[0]]['attendees_after']} and {d[cs[1]]['attendees_before']}→{d[cs[1]]['attendees_after']}). "
                f"Assumption: elasticity {r['elasticity_b']}. {r['caveat']}" + note)
    if re.search(r"\b(create|add|make)\b.*\btask\b", m):
        title = re.sub(r"(?i)^.*?\btask\b\s*(to|:)?\s*", "", msg).strip() or msg
        cs = find_campaigns()
        r = run_tool(ctx, "propose_task", {"title": title[:120], "campaign_id": cs[0] if cs else None, "rationale": "Requested in chat"}); ctx.trace.append({"tool": "propose_task", "args": {}})
        return f"I've proposed the task “{title[:120]}”. Confirm it below to add it to the tracker." + note
    if re.search(r"(age|gender|city|college name|revenue|ticket price|demograph|why .*cancel|incremental|causal|sponsor.*(impact|lift))", m):
        return ("The data can't answer that. It has no " + ("demographics or locations" if re.search("age|gender|city|college|demograph", m) else "revenue/ticket data" if re.search("revenue|ticket", m) else "causal lift or cancellation reasons") +
                ". " + " ".join(DICTIONARY["not_in_data"][:2]) + " To answer it we would need a holdout test or extra fields in registration." + note)
    if re.search(r"(bottleneck|leak|drop|where.*losing)", m):
        b = run_tool(ctx, "find_bottlenecks", {}); ctx.trace.append({"tool": "find_bottlenecks", "args": {}})
        lines = [f"- {c['campaign_name']}: weakest stage **{c['weakest_stage']['stage']}** at {c['weakest_stage']['campaign_pct']}% vs {c['weakest_stage']['all_campaigns_pct']}% overall"
                 for c in b["campaigns"] if c["weakest_stage"]]
        return "Weakest funnel stage per campaign, as of " + ctx.as_of + ":\n" + "\n".join(lines) + note
    if re.search(r"(scale|stop|pause|cut|health|threshold|underperform|working)", m):
        h = run_tool(ctx, "check_campaign_health", {}); ctx.trace.append({"tool": "check_campaign_health", "args": {}})
        lines = []
        for c in h["campaigns"]:
            bad = [x for x in c["checks"] if x["verdict"] in ("change", "stop")]
            lines.append(f"- **{c['campaign_name']}: {c['recommendation'].upper()}**" + (" — " + "; ".join(f"{x['label']} {x['value']} ({x['verdict']})" for x in bad[:2]) if bad else ""))
        return f"Campaign health for {h['campaigns'][0]['window']}:\n" + "\n".join(lines) + note
    if re.search(r"(cac|cost per|cheapest|expensive|best|worst|compare|campaign)", m):
        f = run_tool(ctx, "get_funnel", {}); ctx.trace.append({"tool": "get_funnel", "args": {}})
        rows = sorted(f["campaigns"], key=lambda r: (r["cost_per_attendee_inr"] or r["projected_cost_per_attendee_inr"] or 9e9))
        lines = [f"- {r['campaign_name']}: {r['registrations']} regs, {_inr(r['spend_inr'])} spent, cost/registration {_inr(r['cost_per_registration_inr'])}, "
                 + (f"cost/attendee {_inr(r['cost_per_attendee_inr'])}" if r["cost_per_attendee_inr"] else f"projected cost/attendee {_inr(r['projected_cost_per_attendee_inr'])} (assumes 2025 show-up)") for r in rows]
        return f"Campaigns ranked by cost per attendee, as of {ctx.as_of}:\n" + "\n".join(lines) + note
    o = run_tool(ctx, "get_overview", {}); ctx.trace.append({"tool": "get_overview", "args": {}})
    a, t, p = o["actuals"], o["targets"], o["pace"]
    return (f"As of {ctx.as_of} ({o['weeks_to_event']} weeks to the event): **{a['registrations']:,} registrations** vs a goal of {t['registration_goal']:,} "
            f"({p['registrations_vs_path_pct']}% of where the 2025 path says we should be, gap {p['gap_to_path']:+,}). "
            f"Projected attendees **{o['projection']['final_attendees']:,}** vs goal {t['unique_external_visitors_goal']:,} (assumption-based). "
            f"Spend {_inr(o['budget']['spent_inr'])} of {_inr(o['budget']['approved_inr'])}." + note)


# ------------------------------------------------------------------ entry point
AFFIRM = re.compile(r"^\s*(yes|yep|yeah|confirm|confirmed|go ahead|do it|approve|approved|ok(ay)?|sure)\b[\s.!]*(please)?[\s.!]*$", re.I)
DENY = re.compile(r"^\s*(no|nope|cancel|reject|don'?t)\b", re.I)


def chat(con, session_id, message, as_of):
    ctx = Ctx(con, session_id, as_of)
    con.execute("INSERT INTO chat_messages (session_id,role,content,meta,created_at) VALUES (?,?,?,?,?)", (session_id, "user", message, "{}", now()))
    con.commit()
    pend = [dict(r) for r in con.execute("SELECT * FROM pending_actions WHERE session_id=? AND status='pending' ORDER BY id", (session_id,))]
    applied_note = ""
    if pend and AFFIRM.match(message):
        done = [execute_action(con, p["id"]) for p in pend]
        answer = "Done. " + " ".join(f"✓ {d['summary']}." for d in done if d.get("applied")) + " The dashboard and task list reflect it now."
        return _save(con, session_id, answer, ctx, applied=done)
    if pend and DENY.match(message):
        for p in pend: reject_action(con, p["id"])
        return _save(con, session_id, "Okay, I've discarded " + ("that proposal." if len(pend) == 1 else f"those {len(pend)} proposals."), ctx)
    history = [{"role": r["role"], "content": r["content"]} for r in con.execute(
        "SELECT role, content FROM (SELECT * FROM chat_messages WHERE session_id=? ORDER BY id DESC LIMIT 21) ORDER BY id", (session_id,))][:-1]
    ev = M.event_info(con)
    system = SYSTEM.format(as_of=as_of, event_start=ev["event_starts_at"], event_end=ev["event_ends_at"])
    prov = provider()
    try:
        if prov == "groq":
            answer = _groq_loop(ctx, system, history, message)
        else:
            answer = _rules(ctx, message)
    except Exception as e:
        # No exception message, request body, or key: HTTP libraries can include sensitive data there.
        logger.error("Groq chat failed model=%s error_type=%s", ctx.model or "unknown", type(e).__name__)
        answer = _rules(ctx, message)
        prov = "rules"
    return _save(con, session_id, answer, ctx, provider_used=prov)


def _save(con, session_id, answer, ctx, applied=None, provider_used=None):
    meta = {"trace": ctx.trace, "proposals": ctx.proposals, "applied": applied or [], "provider": provider_used, "model": ctx.model}
    con.execute("INSERT INTO chat_messages (session_id,role,content,meta,created_at) VALUES (?,?,?,?,?)", (session_id, "assistant", answer, json.dumps(meta, default=str), now()))
    con.commit()
    return {"answer": answer, **meta}
