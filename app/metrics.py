"""Every dashboard and chatbot number is computed here, live from the database, for a chosen
"as of" date (end of that day, IST). No later outcome leaks into an earlier snapshot."""
import datetime as dt
from collections import defaultdict

# Cumulative share of final registrations reached N weeks before the event (2025 data).
PATH_SHARE = {11: 0.013, 10: 0.052, 9: 0.124, 8: 0.223, 7: 0.330, 6: 0.419, 5: 0.481, 4: 0.574, 3: 0.689, 2: 0.816, 1: 0.939, 0: 1.0}
SEV = {"scale": 0, "hold": 1, "change": 2, "stop": 3, "n/a": -1}


def cutoff(as_of):
    return f"{as_of} 23:59:59"


def _d(s):
    return dt.date.fromisoformat(s[:10])


def event_info(con):
    e = con.execute("SELECT * FROM event").fetchone()
    return dict(e)


def campaigns(con):
    return [dict(r) for r in con.execute("SELECT * FROM campaigns ORDER BY campaign_id")]


def cname(con):
    return {r["campaign_id"]: r["campaign_name"] for r in con.execute("SELECT campaign_id, campaign_name FROM campaigns")}


def target_at(con, as_of):
    r = con.execute("SELECT * FROM targets WHERE effective_at <= ? ORDER BY effective_at DESC LIMIT 1", (cutoff(as_of),)).fetchone()
    if not r:
        r = con.execute("SELECT * FROM targets ORDER BY effective_at LIMIT 1").fetchone()
    return dict(r)


def path_share(weeks_to_event):
    """Interpolated cumulative registration share at a (fractional) number of weeks before the event."""
    w = max(0.0, min(11.0, weeks_to_event))
    lo, hi = int(w), min(11, int(w) + 1)
    if lo == hi:
        return PATH_SHARE[lo]
    f = w - lo
    return PATH_SHARE[lo] * (1 - f) + PATH_SHARE[hi] * f


def weeks_to_event(con, as_of):
    ev = _d(event_info(con)["event_starts_at"])
    return (ev - _d(as_of)).days / 7.0


# ---------------------------------------------------------------- core counts
def _sum_marketing(con, as_of, start=None, campaign_id=None):
    q = """SELECT campaign_id, SUM(impressions) imp, SUM(clicks) clk, SUM(landing_page_sessions) lps, SUM(registration_starts) rs,
                  SUM(marketing_spend_inr) spend, SUM(reported_reach) reach FROM daily_marketing WHERE activity_date <= ?"""
    args = [as_of]
    if start:
        q += " AND activity_date >= ?"; args.append(start)
    if campaign_id:
        q += " AND campaign_id = ?"; args.append(campaign_id)
    q += " GROUP BY campaign_id"
    return {r["campaign_id"]: dict(r) for r in con.execute(q, args)}


def _identified(con, as_of, start=None):
    q = "SELECT first_campaign_id c, COUNT(*) n FROM people WHERE person_type='external' AND first_campaign_id IS NOT NULL AND first_seen_at <= ?"
    args = [cutoff(as_of)]
    if start:
        q += " AND first_seen_at >= ?"; args.append(start)
    return {r["c"]: r["n"] for r in con.execute(q + " GROUP BY c", args)}


def _registrations(con, as_of, start=None):
    q = """SELECT r.campaign_id c, COUNT(DISTINCT r.person_id) n FROM registrations r JOIN people p ON p.person_id=r.person_id
           WHERE p.person_type='external' AND r.registered_at <= ?"""
    args = [cutoff(as_of)]
    if start:
        q += " AND r.registered_at >= ?"; args.append(start)
    return {r["c"]: r["n"] for r in con.execute(q + " GROUP BY c", args)}


def latest_status(con, as_of, reg_from=None, reg_to=None):
    """Latest eligible status version per external registration as of the cutoff. Returns rows (registration_id, campaign_id, status, registered_at)."""
    q = """WITH h AS (SELECT registration_id, status, effective_at,
                ROW_NUMBER() OVER (PARTITION BY registration_id ORDER BY effective_at DESC, history_id DESC) rn
              FROM registration_history WHERE effective_at <= ?)
           SELECT r.registration_id, r.campaign_id, r.registered_at, COALESCE(h.status,'interested') status
           FROM registrations r JOIN people p ON p.person_id=r.person_id
           LEFT JOIN h ON h.registration_id=r.registration_id AND h.rn=1
           WHERE p.person_type='external' AND r.registered_at <= ?"""
    args = [cutoff(as_of), cutoff(as_of)]
    if reg_from:
        q += " AND r.registered_at >= ?"; args.append(reg_from)
    if reg_to:
        q += " AND r.registered_at <= ?"; args.append(reg_to)
    return [dict(r) for r in con.execute(q, args)]


def _attended(con, as_of):
    """Distinct external people with an admitted + verified check-in, keyed by the campaign of their registration (None = walk-in)."""
    q = """SELECT DISTINCT c.person_id, r.campaign_id FROM checkins c JOIN people p ON p.person_id=c.person_id
           LEFT JOIN registrations r ON r.person_id=c.person_id
           WHERE p.person_type='external' AND c.result='admitted' AND c.verification='verified' AND c.occurred_at <= ?"""
    out = defaultdict(set)
    for r in con.execute(q, (cutoff(as_of),)):
        out[r["campaign_id"]].add(r["person_id"])
    return {k: len(v) for k, v in out.items()}


def benchmark_showup(con):
    """2025 final show-up per campaign (attended registrants ÷ registrations) and of confirmed, computed on the full history.
    Used only as a forecasting prior, and labelled as such."""
    end = event_info(con)["history_end"]
    regs = _registrations(con, end)
    att = _attended(con, end)
    st = latest_status(con, event_info(con)["event_starts_at"][:10])
    conf = defaultdict(int)
    for r in st:
        if r["status"] == "confirmed":
            conf[r["campaign_id"]] += 1
    out = {}
    for c, n in regs.items():
        out[c] = {"showup_of_reg": att.get(c, 0) / n if n else None, "showup_of_confirmed": att.get(c, 0) / conf[c] if conf[c] else None}
    tot_r = sum(regs.values()); tot_a = sum(v for k, v in att.items() if k)
    out["_all"] = {"showup_of_reg": tot_a / tot_r if tot_r else None, "walk_ins": att.get(None, 0)}
    return out


def _rate(a, b):
    return round(100.0 * a / b, 1) if b else None


def _div(a, b, nd=0):
    return round(a / b, nd) if b else None


# ---------------------------------------------------------------- funnel
def funnel(con, as_of, campaign_id=None, start=None):
    """Full funnel per campaign plus total. Anonymous stages are event counts; identified stages are distinct people."""
    # identified → registered only for people identified at least 14 days before the cutoff (2025: every registration came within 14 days)
    mature_cut = (_d(as_of) - dt.timedelta(days=14)).isoformat() + " 23:59:59"
    mat = {r["c"]: (r["n"], r["k"]) for r in con.execute(
        """SELECT p.first_campaign_id c, COUNT(*) n, SUM(CASE WHEN r.person_id IS NOT NULL AND r.registered_at <= ? THEN 1 ELSE 0 END) k
           FROM people p LEFT JOIN (SELECT DISTINCT person_id, MIN(registered_at) registered_at FROM registrations GROUP BY person_id) r ON r.person_id=p.person_id
           WHERE p.person_type='external' AND p.first_campaign_id IS NOT NULL AND p.first_seen_at <= ?""" + (" AND p.first_seen_at >= ?" if start else "") + " GROUP BY c",
        [cutoff(as_of), mature_cut] + ([start] if start else []))}
    mk = _sum_marketing(con, as_of, start)
    idn = _identified(con, as_of, start)
    reg = _registrations(con, as_of, start)
    st = latest_status(con, as_of, reg_from=start)
    att = _attended(con, as_of)
    bm = benchmark_showup(con)
    stc = defaultdict(lambda: defaultdict(int))
    for r in st:
        stc[r["campaign_id"]][r["status"]] += 1
    names = cname(con)
    rows = []
    ids = [campaign_id] if campaign_id else sorted(names)
    for c in ids:
        m = mk.get(c, {})
        imp, clk, lps, rs, spend = (m.get(k) or 0 for k in ("imp", "clk", "lps", "rs", "spend"))
        n_reg = reg.get(c, 0); s = stc[c]
        attended = att.get(c, 0) if not start else None
        exp_show = bm.get(c, {}).get("showup_of_reg")
        proj_att = round(n_reg * exp_show) if exp_show is not None else None
        rows.append({
            "campaign_id": c, "campaign_name": names.get(c, c),
            "impressions": imp, "clicks": clk, "landing_page_sessions": lps, "registration_starts": rs,
            "identified_people": idn.get(c, 0), "registrations": n_reg,
            "confirmed": s["confirmed"], "cancelled": s["cancelled"], "waitlisted": s["waitlisted"], "interested": s["interested"],
            "attended": attended, "spend_inr": spend,
            "ctr_pct": _rate(clk, imp), "click_to_session_pct": _rate(lps, clk), "session_to_form_start_pct": _rate(rs, lps),
            "click_to_form_start_pct": _rate(rs, clk), "identified_to_registered_pct": _rate(n_reg, idn.get(c, 0)),
            "identified_to_registered_14d_pct": _rate(mat.get(c, (0, 0))[1], mat.get(c, (0, 0))[0]),
            "confirm_rate_pct": _rate(s["confirmed"], n_reg), "cancel_rate_pct": _rate(s["cancelled"], n_reg),
            "showup_of_registered_pct": _rate(attended, n_reg) if attended else None,
            "cpm_inr": _div(spend * 1000, imp), "cpc_inr": _div(spend, clk, 1), "cost_per_registration_inr": _div(spend, n_reg),
            "cost_per_attendee_inr": _div(spend, attended) if attended else None,
            "benchmark_showup_pct": round(100 * exp_show, 1) if exp_show is not None else None,
            "projected_attendees": proj_att, "projected_cost_per_attendee_inr": _div(spend, proj_att) if proj_att else None,
        })
    tot = {"campaign_id": "TOTAL", "campaign_name": "All campaigns"}
    if not campaign_id:
        for k in ["impressions", "clicks", "landing_page_sessions", "registration_starts", "identified_people", "registrations", "confirmed", "cancelled", "waitlisted", "interested", "spend_inr", "projected_attendees"]:
            tot[k] = sum((r[k] or 0) for r in rows)
        tot["identified_people_incl_walk_ins"] = con.execute("SELECT COUNT(*) FROM people WHERE person_type='external' AND first_seen_at <= ?" + (" AND first_seen_at >= ?" if start else ""), [cutoff(as_of)] + ([start] if start else [])).fetchone()[0]
        tot["attended_registrants"] = sum(att.get(c, 0) for c in ids) if not start else None
        tot["walk_ins"] = att.get(None, 0) if not start else None
        tot["attended"] = (tot["attended_registrants"] or 0) + (tot["walk_ins"] or 0) if not start else None
        T = tot
        mn, mk_ = sum(v[0] for v in mat.values()), sum(v[1] for v in mat.values())
        T["identified_to_registered_14d_pct"] = _rate(mk_, mn)
        T.update({"ctr_pct": _rate(T["clicks"], T["impressions"]), "click_to_form_start_pct": _rate(T["registration_starts"], T["clicks"]),
                  "identified_to_registered_pct": _rate(T["registrations"], T["identified_people"]), "confirm_rate_pct": _rate(T["confirmed"], T["registrations"]),
                  "cancel_rate_pct": _rate(T["cancelled"], T["registrations"]), "cost_per_registration_inr": _div(T["spend_inr"], T["registrations"]),
                  "cost_per_attendee_inr": _div(T["spend_inr"], T["attended"]) if T["attended"] else None,
                  "showup_of_registered_pct": _rate(T["attended_registrants"], T["registrations"]) if T["attended_registrants"] else None})
    return {"as_of": as_of, "start": start, "campaigns": rows, "total": tot if not campaign_id else None,
            "notes": ["Impressions, clicks, sessions and form starts are anonymous event counts, not people.",
                      "Identified, registered, confirmed and attended are distinct external people (internal, staff and test excluded).",
                      "Attended = admitted + verified check-in; duplicates of the same person count once. Walk-ins have no campaign.",
                      "Projected attendees use the 2025 final show-up rate per campaign as a prior (an assumption, not an observation)."]}


# ---------------------------------------------------------------- targets, pacing, projection
def overview(con, as_of):
    f = funnel(con, as_of)
    T = f["total"]
    tg = target_at(con, as_of)
    w = weeks_to_event(con, as_of)
    share = path_share(w)
    ev = event_info(con)
    started = cutoff(as_of) >= ev["event_starts_at"]
    path_regs = round(tg["registration_goal"] * share)
    run_rate_final_regs = round(T["registrations"] / share) if share else T["registrations"]
    bm = benchmark_showup(con)
    walk = bm["_all"]["walk_ins"]
    proj_att = sum(r["projected_attendees"] or 0 for r in f["campaigns"])
    # projected final attendees if registrations keep following the 2025 path from here, keeping the current channel mix
    mix_show = (proj_att / T["registrations"]) if T["registrations"] else bm["_all"]["showup_of_reg"]
    proj_final = round(run_rate_final_regs * mix_show + walk) if not started else T["attended"]
    days_elapsed = (_d(as_of) - _d(ev["history_start"])).days + 1
    budget = tg["marketing_budget_inr"]
    return {
        "as_of": as_of, "event": ev, "weeks_to_event": round(w, 1), "event_started": started,
        "target_version": tg["target_version"], "targets": tg,
        "actuals": {"identified_people": T["identified_people_incl_walk_ins"], "identified_via_campaigns": T["identified_people"], "registrations": T["registrations"], "confirmed": T["confirmed"],
                    "attended": T["attended"], "attended_registrants": T["attended_registrants"], "walk_ins": T["walk_ins"], "spend_inr": T["spend_inr"]},
        "vs_target_pct": {"identified_people": _rate(T["identified_people_incl_walk_ins"], tg["identified_external_people_goal"]),
                          "registrations": _rate(T["registrations"], tg["registration_goal"]),
                          "attended": _rate(T["attended"], tg["unique_external_visitors_goal"]),
                          "budget_used": _rate(T["spend_inr"], budget)},
        "pace": {"path_share_pct": round(100 * share, 1), "registrations_on_path": path_regs, "registrations_vs_path_pct": _rate(T["registrations"], path_regs),
                 "gap_to_path": T["registrations"] - path_regs,
                 "method": "Path = registration goal × 2025 cumulative share at this many weeks before the event."},
        "projection": {"final_registrations_if_on_2025_path": run_rate_final_regs, "final_attendees": proj_final,
                       "vs_visitor_goal_pct": _rate(proj_final, tg["unique_external_visitors_goal"]),
                       "method": "Final regs = regs so far ÷ path share; attendees = final regs × current mix's 2025 show-up + 2025 walk-ins (" + str(walk) + "). Assumption-based."},
        "budget": {"approved_inr": budget, "spent_inr": T["spend_inr"], "remaining_inr": budget - T["spend_inr"],
                   "avg_daily_spend_inr": round(T["spend_inr"] / max(days_elapsed, 1))},
        "funnel_total": T,
    }


def weekly(con, as_of, campaign_id=None):
    """Weekly (Mon-start) registrations, identified people, spend and cumulative registrations vs path."""
    ev = event_info(con)
    start = _d(ev["history_start"]); end = _d(as_of)
    args = [cutoff(as_of)] + ([campaign_id] if campaign_id else [])
    cflt = " AND r.campaign_id=?" if campaign_id else ""
    regs = [r[0][:10] for r in con.execute(f"SELECT r.registered_at FROM registrations r JOIN people p ON p.person_id=r.person_id WHERE p.person_type='external' AND r.registered_at<=?{cflt}", args)]
    idn = [r[0][:10] for r in con.execute(f"SELECT first_seen_at FROM people WHERE person_type='external' AND first_campaign_id IS NOT NULL AND first_seen_at<=?" + (" AND first_campaign_id=?" if campaign_id else ""), args)]
    sp = con.execute("SELECT activity_date, marketing_spend_inr, clicks, impressions FROM daily_marketing WHERE activity_date<=?" + (" AND campaign_id=?" if campaign_id else ""), [as_of] + ([campaign_id] if campaign_id else [])).fetchall()
    wk = lambda d: (d - dt.timedelta(days=d.weekday()))
    buckets = defaultdict(lambda: {"registrations": 0, "identified": 0, "spend_inr": 0, "clicks": 0, "impressions": 0})
    for s in regs: buckets[wk(_d(s))]["registrations"] += 1
    for s in idn: buckets[wk(_d(s))]["identified"] += 1
    for r in sp:
        b = buckets[wk(_d(r[0]))]; b["spend_inr"] += r[1]; b["clicks"] += r[2]; b["impressions"] += r[3]
    tg = target_at(con, as_of)
    out, cum = [], 0
    d = wk(start)
    evd = _d(ev["event_starts_at"])
    while d <= end:
        b = buckets[d]; cum += b["registrations"]
        wend = min(d + dt.timedelta(days=6), end)
        share = path_share((evd - wend).days / 7.0)
        out.append({"week_start": d.isoformat(), "weeks_to_event": round((evd - d).days / 7.0, 1), **b, "cumulative_registrations": cum,
                    "path_registrations": None if campaign_id else round(target_at(con, wend.isoformat())["registration_goal"] * share)})
        d += dt.timedelta(days=7)
    return {"as_of": as_of, "campaign_id": campaign_id, "weeks": out}


# ---------------------------------------------------------------- thresholds and diagnosis
def thresholds(con):
    return [dict(r) for r in con.execute("SELECT * FROM thresholds")]


def _verdict(val, th):
    if val is None:
        return "n/a"
    if th["direction"] == "lower_is_better":
        return "stop" if val > th["stop"] else "change" if val > th["change"] else "scale" if val <= th["scale"] else "hold"
    return "stop" if val < th["stop"] else "change" if val < th["change"] else "scale" if val >= th["scale"] else "hold"


def health(con, as_of, window_days=14):
    """Scale / hold / change / stop per campaign from the last `window_days` of activity and recent registrant cohorts."""
    end = _d(as_of)
    s14 = (end - dt.timedelta(days=window_days - 1)).isoformat()
    f14 = funnel(con, as_of, start=s14)
    full = {r["campaign_id"]: r for r in funnel(con, as_of)["campaigns"]}
    coh_from = f"{(end - dt.timedelta(days=21)).isoformat()} 00:00:00"; coh_to = f"{(end - dt.timedelta(days=7)).isoformat()} 23:59:59"
    coh = defaultdict(lambda: defaultdict(int))
    ever = {r[0] for r in con.execute("SELECT DISTINCT registration_id FROM registration_history WHERE status='confirmed' AND effective_at <= ?", (cutoff(as_of),))}
    for r in latest_status(con, as_of, coh_from, coh_to):
        k = coh[r["campaign_id"]]
        k["n"] += 1; k["cancelled"] += r["status"] == "cancelled"; k["ever_confirmed"] += r["registration_id"] in ever
    TH = {t["metric"]: t for t in thresholds(con)}
    camp = {c["campaign_id"]: c for c in campaigns(con)}
    out = []
    for r in f14["campaigns"]:
        c = r["campaign_id"]; ch = coh[c]; fr = full[c]
        vals = {"cost_per_registration": r["cost_per_registration_inr"] if r["registrations"] >= 10 else None,
                "click_to_form_start": r["click_to_form_start_pct"] if r["clicks"] >= 200 else None,
                "ctr": r["ctr_pct"] if r["impressions"] >= 5000 else None,
                "confirm_rate": _rate(ch["ever_confirmed"], ch["n"]) if ch["n"] >= 15 else None,
                "cancel_rate": _rate(ch["cancelled"], ch["n"]) if ch["n"] >= 15 else None,
                "projected_cac": fr["projected_cost_per_attendee_inr"]}
        checks = []
        for m, v in vals.items():
            th = TH.get(m)
            if th:
                checks.append({"metric": m, "label": th["label"], "value": v, "unit": th["unit"], "verdict": _verdict(v, th),
                               "lines": {"scale": th["scale"], "change": th["change"], "stop": th["stop"]}})
        worst = max((x["verdict"] for x in checks), key=lambda v: SEV[v], default="n/a")
        overall = worst
        if worst in ("hold", "scale"):
            cpr = next(x for x in checks if x["metric"] == "cost_per_registration")["verdict"]
            overall = "scale" if cpr == "scale" and all(x["verdict"] in ("scale", "hold", "n/a") for x in checks) else "hold"
        out.append({"campaign_id": c, "campaign_name": r["campaign_name"], "status": camp[c]["status"], "window": f"{s14} to {as_of}",
                    "recommendation": overall, "checks": checks,
                    "window_spend_inr": r["spend_inr"], "window_registrations": r["registrations"], "cohort_size": ch["n"]})
    return {"as_of": as_of, "window_days": window_days, "campaigns": out,
            "rule": "Overall = worst signal; 'scale' only if cost per registration is at the scale line and nothing is at change or stop. Signals with too little volume show n/a."}


def bottlenecks(con, as_of):
    """Stage-by-stage conversion for each campaign vs the all-campaign rate; the weakest relative stage is its bottleneck."""
    f = funnel(con, as_of)
    T = f["total"]
    stages = [("ctr_pct", "impression → click"), ("click_to_form_start_pct", "click → form start"),
              ("identified_to_registered_14d_pct", "identified → registered within 14 days"), ("confirm_rate_pct", "registered → confirmed")]
    if T.get("showup_of_registered_pct"):
        stages.append(("showup_of_registered_pct", "registered → attended"))
    out = []
    for r in f["campaigns"]:
        rel = []
        for k, lab in stages:
            if r.get(k) is not None and T.get(k):
                rel.append({"stage": lab, "campaign_pct": r[k], "all_campaigns_pct": T[k], "index": round(r[k] / T[k], 2)})
        rel.sort(key=lambda x: x["index"])
        weak = rel[0] if rel and rel[0]["index"] < 0.97 else None
        out.append({"campaign_id": r["campaign_id"], "campaign_name": r["campaign_name"], "weakest_stage": weak, "stages": rel})
    return {"as_of": as_of, "campaigns": out, "rule": "Bottleneck = the stage with the lowest ratio to the all-campaign rate, if it is at least 3% below it. Identified→registered uses people identified 14+ days ago so recent leads are not counted as lost."}


def simulate_shift(con, as_of, from_id, to_id, amount_inr, b=None):
    """What-if: move budget between campaigns using a diminishing-returns curve A(S) = A0 · (S/S0)^b, b from settings (0.4, weak evidence)."""
    from .db import get_setting
    b = float(b or get_setting(con, "elasticity", 0.4))
    rows = {r["campaign_id"]: r for r in funnel(con, as_of)["campaigns"]}
    if from_id not in rows or to_id not in rows:
        return {"error": "unknown campaign id"}
    res = {}
    for cid, delta in ((from_id, -amount_inr), (to_id, amount_inr)):
        r = rows[cid]; S0 = r["spend_inr"]; A0 = r["projected_attendees"] or 0
        S1 = S0 + delta
        if S0 <= 0 or S1 < 0:
            return {"error": f"{r['campaign_name']} has ₹{S0} spend so far; cannot model this shift."}
        A1 = A0 * (S1 / S0) ** b
        res[cid] = {"campaign_name": r["campaign_name"], "spend_before": S0, "spend_after": S1, "attendees_before": A0, "attendees_after": round(A1),
                    "marginal_cost_per_attendee_inr": round(S0 / (b * A0)) if A0 else None, "beyond_2x_observed": S1 > 2 * S0}
    net = res[to_id]["attendees_after"] - res[to_id]["attendees_before"] + res[from_id]["attendees_after"] - res[from_id]["attendees_before"]
    return {"as_of": as_of, "elasticity_b": b, "amount_inr": amount_inr, "net_attendee_change": net, "detail": res,
            "caveat": "Elasticity 0.4 is weakly identified in 2025 data (95% CI −0.07 to 0.89). Treat as directional; test with a holdout before moving large sums."}
