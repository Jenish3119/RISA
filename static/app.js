// Growth Center front end: plain JS. Every view re-reads the API after a change, so analytics stay in sync with edits.
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const api = async (path, opts = {}) => {
  const headers = { "Content-Type": "application/json", ...(opts.headers || {}) };
  const token = sessionStorage.getItem("gcAdminToken");
  if (token) headers["X-Admin-Token"] = token;
  let r = await fetch(path, { ...opts, headers, body: opts.body ? JSON.stringify(opts.body) : undefined });
  if (r.status === 401) {
    const entered = prompt("Enter the dashboard admin token (kept in this browser tab only):");
    if (entered) { sessionStorage.setItem("gcAdminToken", entered); headers["X-Admin-Token"] = entered; r = await fetch(path, { ...opts, headers, body: opts.body ? JSON.stringify(opts.body) : undefined }); }
  }
  if (!r.ok) { const t = await r.text(); alert(t); throw new Error(t); }
  return r.json();
};
const inr = (x) => (x == null ? "—" : "₹" + Math.round(x).toLocaleString("en-IN"));
const num = (x) => (x == null ? "—" : Math.round(x).toLocaleString("en-IN"));
const pct = (x) => (x == null ? "—" : x + "%");
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const md = (s) => esc(s).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/_(Rules mode.+?)_/g, "<i>$1</i>");
let S = null, SEL = null, CH = {};
const SID = localStorage.gcSession || (localStorage.gcSession = "s-" + Math.random().toString(36).slice(2, 10));
const chatToggle = document.createElement("button");
chatToggle.id = "chatToggle"; chatToggle.className = "btn blue"; chatToggle.textContent = "Ask AI";
chatToggle.hidden = true; document.body.append(chatToggle);
chatToggle.onclick = () => { document.body.classList.toggle("chat-open"); chatToggle.textContent = document.body.classList.contains("chat-open") ? "Close chat" : "Ask AI"; };
const updateChatToggle = () => { chatToggle.hidden = innerWidth > 1023; };
addEventListener("resize", updateChatToggle); updateChatToggle();

// ---------------- tabs & date
$$("#tabs button").forEach((b) => (b.onclick = () => { $$("#tabs button").forEach((x) => x.classList.toggle("on", x === b)); $$(".tab").forEach((t) => t.classList.toggle("on", t.id === b.dataset.tab)); renderTab(b.dataset.tab); }));
$("#asof").onchange = async (e) => { await api("/api/settings", { method: "PUT", body: { as_of: e.target.value } }); load(); };
$("#asofQuick").onchange = async (e) => { if (!e.target.value) return; $("#asof").value = e.target.value; e.target.value = ""; $("#asof").onchange({ target: $("#asof") }); };

async function load() {
  S = await api("/api/state");
  $("#asof").value = S.as_of;
  $("#prov").textContent = S.provider === "rules" ? "RULES MODE" : S.provider.toUpperCase();
  renderOverview(); renderCampaigns(); fillSelects();
  const on = $("#tabs button.on").dataset.tab; if (on !== "overview" && on !== "campaigns") renderTab(on);
}
function renderTab(t) { if (t === "tasks") renderTasks(); if (t === "data") renderData(); if (t === "log") renderLog(); }

function fillSelects() {
  const opts = S.campaigns.map((c) => `<option value="${c.campaign_id}">${esc(c.campaign_name)}</option>`).join("");
  ["#simFrom", "#simTo", "#dailyCamp", "#decCamp"].forEach((s) => { const v = $(s).value; $(s).innerHTML = opts; if (v) $(s).value = v; });
  if (!$("#simTo").dataset.init) { $("#simFrom").value = "C02"; $("#simTo").value = "C05"; $("#simTo").dataset.init = 1; }
  $("#taskCamp").innerHTML = `<option value="">(no campaign)</option>` + opts;
  $("#owners").innerHTML = [...new Set(S.campaigns.map((c) => c.owner_name))].map((o) => `<option value="${esc(o)}">`).join("");
}

// ---------------- overview
function renderOverview() {
  const o = S.overview, a = o.actuals, t = o.targets, v = o.vs_target_pct;
  $("#ovSub").textContent = ` · ${o.event_started ? "event started" : o.weeks_to_event + " weeks to the event"} · ${o.target_version}`;
  const k = (l, val, sub, p, hero) => `<div class="kpi ${hero ? "hero" : ""}"><div class="l">${l}</div><div class="v">${val}</div><div class="s">${sub}</div>${p != null ? `<div class="bar2"><i style="width:${Math.min(100, p)}%"></i></div>` : ""}</div>`;
  const att = o.event_started ? k("Unique attendees", num(a.attended), `${pct(v.attended)} of ${num(t.unique_external_visitors_goal)} goal · ${num(a.walk_ins)} walk-ins`, v.attended, true)
    : k("Projected attendees*", num(o.projection.final_attendees), `${pct(o.projection.vs_visitor_goal_pct)} of ${num(t.unique_external_visitors_goal)} goal`, o.projection.vs_visitor_goal_pct, true);
  $("#kpis").innerHTML = att +
    k("Registrations", num(a.registrations), `${pct(v.registrations)} of ${num(t.registration_goal)} goal`, v.registrations) +
    k("Pace vs path", pct(o.pace.registrations_vs_path_pct), `path says ${num(o.pace.registrations_on_path)} by now (gap ${o.pace.gap_to_path >= 0 ? "+" : ""}${num(o.pace.gap_to_path)})`, o.pace.registrations_vs_path_pct) +
    k("Identified people", num(a.identified_people), `${pct(v.identified_people)} of ${num(t.identified_external_people_goal)} goal`, v.identified_people) +
    k("Spend vs budget", inr(a.spend_inr), `${pct(v.budget_used)} of ${inr(t.marketing_budget_inr)} · ${inr(o.budget.remaining_inr)} left`, v.budget_used);
  // path chart
  const w = S.weekly.weeks;
  CH.path && CH.path.destroy();
  CH.path = new Chart($("#pathChart"), { type: "line", data: { labels: w.map((x) => "T-" + Math.round(x.weeks_to_event)),
    datasets: [{ label: "Cumulative registrations", data: w.map((x) => x.cumulative_registrations), borderColor: "#0F5BFF", backgroundColor: "#0F5BFF", tension: .2 },
      { label: "Target path", data: w.map((x) => x.path_registrations), borderColor: "#000", borderDash: [5, 4], pointRadius: 0, tension: .2 },
      { type: "bar", label: "Weekly registrations", data: w.map((x) => x.registrations), backgroundColor: "#87ADFF", yAxisID: "y2" }] },
    options: { plugins: { legend: { labels: { font: { family: "Geist" }, boxWidth: 12 } } }, scales: { x: { ticks: { autoSkip: true, maxTicksLimit: 6, maxRotation: 0 } }, y: { beginAtZero: true }, y2: { position: "right", beginAtZero: true, grid: { display: false } } } } });
  $("#pathNote").textContent = o.pace.method + " " + o.projection.method;
  // funnel
  const T = S.funnel.total;
  // [label, value, anonymous?, conversion shown (only between comparable stages)]
  const st = [["Impressions (events)", T.impressions, 1, null], ["Clicks (events)", T.clicks, 1, `CTR ${pct(T.ctr_pct)}`], ["Form starts (events)", T.registration_starts, 1, `${pct(T.click_to_form_start_pct)} of clicks`],
    ["Identified people", T.identified_people, 0, null], ["Registered", T.registrations, 0, `${pct(T.identified_to_registered_14d_pct)} within 14 days`],
    ["Confirmed (latest status)", T.confirmed, 0, `${pct(T.confirm_rate_pct)} of registered`]];
  if (S.overview.event_started) st.push(["Attended (verified, unique)", T.attended_registrants, 0, `${pct(T.showup_of_registered_pct)} of registered`]);
  const mx = Math.log10(T.impressions || 10);
  $("#funnel").innerHTML = st.map(([l, n, anon, conv]) =>
    `<div class="funnelrow"><span>${l}</span><div class="b ${anon ? "anon" : ""}" style="width:${n ? Math.max(2, (Math.log10(n) / mx) * 100) : 0}%"></div><span class="n">${num(n)} ${conv ? `<span class="dim">${conv}</span>` : ""}</span></div>`).join("")
    + (S.overview.event_started ? "" : `<div class="note">Attendance appears after the event starts; until then the dashboard projects it.</div>`)
    + `<div class="note">Light bars are anonymous events, not people.</div>` + `<div class="note">Bars on a log scale. Spend ${inr(T.spend_inr)} · cost per registration ${inr(T.cost_per_registration_inr)}${T.cost_per_attendee_inr ? " · cost per attendee " + inr(T.cost_per_attendee_inr) : ""}.</div>`;
  // alerts (insight → action)
  const H = S.health.campaigns.filter((c) => c.recommendation !== "hold" && c.recommendation !== "n/a").sort((a, b) => ({ stop: 0, change: 1, scale: 2 }[a.recommendation] - { stop: 0, change: 1, scale: 2 }[b.recommendation]));
  $("#hwin").textContent = S.health.campaigns[0]?.window || "";
  $("#alerts").innerHTML = H.length ? H.map((c) => {
    const bad = c.checks.filter((x) => x.verdict === c.recommendation || (c.recommendation === "scale" && x.verdict === "scale"));
    const why = bad.slice(0, 3).map((x) => `${x.label} <b>${x.unit === "INR" ? inr(x.value) : x.value + "%"}</b> (${x.verdict} line ${x.unit === "INR" ? inr(x.lines[x.verdict]) : x.lines[x.verdict] + "%"})`).join("; ");
    return `<div class="alert ${c.recommendation}"><span class="pill ${c.recommendation}">${c.recommendation}</span> <b>${esc(c.campaign_name)}</b> <span class="dim">· ${esc(c.status)}</span><div class="note">${why}</div>
      <div class="acts"><button class="btn sm" data-quick-task="${esc(c.campaign_id)}" data-recommendation="${esc(c.recommendation)}">Create task</button>
      <button class="btn sm ghost" data-ask-campaign="${esc(c.campaign_id)}">Ask AI why</button>
      <button class="btn sm ghost" data-log-campaign="${esc(c.campaign_id)}" data-recommendation="${esc(c.recommendation)}">Log decision</button></div></div>`;
  }).join("") : `<div class="dim">No campaign is at a change or stop line.</div>`;
  // glance
  $("#glance").innerHTML = `<table><tr><th>Campaign</th><th class="n">Regs</th><th class="n">Spend</th><th class="n">₹/reg</th><th class="n">${S.overview.event_started ? "₹/attendee" : "Proj. ₹/attendee*"}</th><th>Signal</th></tr>` +
    S.funnel.campaigns.map((r) => { const h = S.health.campaigns.find((x) => x.campaign_id === r.campaign_id);
      return `<tr><td>${esc(r.campaign_name)}</td><td class="n">${num(r.registrations)}</td><td class="n">${inr(r.spend_inr)}</td><td class="n">${inr(r.cost_per_registration_inr)}</td><td class="n">${inr(r.cost_per_attendee_inr ?? r.projected_cost_per_attendee_inr)}</td><td><span class="pill ${h.recommendation === "n/a" ? "na" : h.recommendation}">${h.recommendation}</span></td></tr>`; }).join("") +
    `</table><div class="note">* Projections apply each campaign's 2025 show-up rate, an assumption.</div>`;
}

window.quickTask = async (cid, rec) => {
  const c = S.campaigns.find((x) => x.campaign_id === cid);
  const title = { stop: `Pause or fix ${c.campaign_name}: past stop line`, change: `Change creative/audience for ${c.campaign_name}`, scale: `Scale ${c.campaign_name} budget +25%` }[rec];
  const due = new Date(S.as_of); due.setDate(due.getDate() + 3);
  await api("/api/tasks", { method: "POST", body: { title, campaign_id: cid, owner_name: c.owner_name, due_date: due.toISOString().slice(0, 10), priority: rec === "stop" ? "high" : "medium", rationale: `Flagged ${rec} by health check as of ${S.as_of}` } });
  toast(`Task created for ${c.owner_name}`); renderTasks();
};
window.logDecision = async (cid, rec) => {
  const why = prompt(`Rationale for ${rec.toUpperCase()} on ${cid}:`, `Health check ${S.as_of}`); if (!why) return;
  await api("/api/decisions", { method: "POST", body: { campaign_id: cid, decision: rec, rationale: why } }); toast("Decision logged"); load();
};
window.askAI = (q) => { $("#chatIn").value = q; $("#chatForm").requestSubmit(); };
function toast(t) { const d = document.createElement("div"); d.textContent = t; Object.assign(d.style, { position: "fixed", bottom: "18px", left: "18px", background: "#000", color: "#fff", padding: "8px 12px", font: "12px Geist", zIndex: 9 }); document.body.append(d); setTimeout(() => d.remove(), 2200); }

// ---------------- campaigns
function renderCampaigns() {
  const rows = S.funnel.campaigns, camp = Object.fromEntries(S.campaigns.map((c) => [c.campaign_id, c]));
  $("#campTable").innerHTML = `<table><tr><th>Campaign</th><th>Owner</th><th>Status</th><th class="n">Planned ₹</th><th class="n">Spent</th><th class="n">CTR</th><th class="n">Click→start</th><th class="n">Ident→reg 14d</th><th class="n">Regs</th><th class="n">Confirm</th><th class="n">Cancel</th><th class="n">₹/reg</th><th class="n">${S.overview.event_started ? "Show-up" : "Proj. att.*"}</th><th class="n">₹/attendee</th><th>Signal</th></tr>` +
    rows.map((r) => { const c = camp[r.campaign_id], h = S.health.campaigns.find((x) => x.campaign_id === r.campaign_id);
      return `<tr class="click ${SEL === r.campaign_id ? "sel" : ""}" data-id="${r.campaign_id}"><td><b>${esc(r.campaign_name)}</b></td><td>${esc(c.owner_name)}</td>
      <td><select data-f="status">${["active", "paused", "stopped"].map((s) => `<option ${s === c.status ? "selected" : ""}>${s}</option>`).join("")}</select></td>
      <td class="n"><input data-f="planned_budget_inr" type="number" step="500" value="${c.planned_budget_inr}" style="width:90px"></td>
      <td class="n">${inr(r.spend_inr)} <span class="dim">${c.planned_budget_inr ? Math.round(100 * r.spend_inr / c.planned_budget_inr) + "%" : ""}</span></td>
      <td class="n">${pct(r.ctr_pct)}</td><td class="n">${pct(r.click_to_form_start_pct)}</td><td class="n">${pct(r.identified_to_registered_14d_pct)}</td><td class="n">${num(r.registrations)}</td>
      <td class="n">${pct(r.confirm_rate_pct)}</td><td class="n">${pct(r.cancel_rate_pct)}</td><td class="n">${inr(r.cost_per_registration_inr)}</td>
      <td class="n">${S.overview.event_started ? pct(r.showup_of_registered_pct) : num(r.projected_attendees)}</td><td class="n">${inr(r.cost_per_attendee_inr ?? r.projected_cost_per_attendee_inr)}</td>
      <td><span class="pill ${h.recommendation === "n/a" ? "na" : h.recommendation}">${h.recommendation}</span></td></tr>`; }).join("") + `</table>`;
  $$("#campTable tr.click").forEach((tr) => {
    tr.onclick = (e) => { if (e.target.closest("select,input")) return; SEL = tr.dataset.id; renderCampaigns(); };
    $$("[data-f]", tr).forEach((inp) => (inp.onchange = async () => { await api("/api/campaigns/" + tr.dataset.id, { method: "PATCH", body: { [inp.dataset.f]: inp.dataset.f === "status" ? inp.value : +inp.value } }); toast("Saved"); load(); }));
  });
  $("#bval").textContent = "0.4";
  if (SEL) renderDetail(SEL);
}
async function renderDetail(cid) {
  const r = S.funnel.campaigns.find((x) => x.campaign_id === cid), h = S.health.campaigns.find((x) => x.campaign_id === cid), b = S.bottlenecks.campaigns.find((x) => x.campaign_id === cid);
  const w = await api(`/api/campaigns/${cid}/weekly`);
  $("#campDetail").innerHTML = `<div class="eyebrow">■ ${esc(r.campaign_name)} · health ${h.window}</div>
    <table><tr><th>Signal</th><th class="n">Value</th><th class="n">Scale</th><th class="n">Change</th><th class="n">Stop</th><th>Verdict</th></tr>${h.checks.map((x) => `<tr><td>${esc(x.label)}</td><td class="n">${x.value ?? "—"}</td><td class="n">${x.lines.scale}</td><td class="n">${x.lines.change}</td><td class="n">${x.lines.stop}</td><td><span class="pill ${x.verdict === "n/a" ? "na" : x.verdict}">${x.verdict}</span></td></tr>`).join("")}</table>
    <div class="note">Weakest stage vs all campaigns: <b>${b.weakest_stage ? `${b.weakest_stage.stage} ${b.weakest_stage.campaign_pct}% vs ${b.weakest_stage.all_campaigns_pct}%` : "—"}</b>. Window registrations ${h.window_registrations}, spend ${inr(h.window_spend_inr)}.</div>
    <canvas id="campChart" height="150"></canvas>
    <div class="row"><button class="btn sm" data-quick-task="${esc(cid)}" data-recommendation="${h.recommendation === "n/a" || h.recommendation === "hold" ? "change" : h.recommendation}">Create task</button><button class="btn sm ghost" data-ask-campaign="${esc(cid)}">Ask AI to diagnose</button></div>`;
  CH.camp && CH.camp.destroy();
  CH.camp = new Chart($("#campChart"), { data: { labels: w.weeks.map((x) => x.week_start.slice(5)),
    datasets: [{ type: "bar", label: "Registrations", data: w.weeks.map((x) => x.registrations), backgroundColor: "#0F5BFF" },
      { type: "line", label: "Spend ₹", data: w.weeks.map((x) => x.spend_inr), borderColor: "#000", yAxisID: "y2", tension: .2 }] },
    options: { plugins: { legend: { labels: { boxWidth: 12 } } }, scales: { x: { ticks: { autoSkip: true, maxTicksLimit: 6, maxRotation: 0 } }, y2: { position: "right", grid: { display: false } } } } });
}
$("#simGo").onclick = async () => {
  const r = await api(`/api/simulate?from_id=${$("#simFrom").value}&to_id=${$("#simTo").value}&amount=${$("#simAmt").value}`);
  if (r.error) { $("#simOut").textContent = r.error; return; }
  const d = Object.values(r.detail);
  $("#simOut").innerHTML = `<b>Net change in projected attendees: ${r.net_attendee_change >= 0 ? "+" : ""}${r.net_attendee_change}</b><br>` + d.map((x) => `${esc(x.campaign_name)}: ${inr(x.spend_before)} → ${inr(x.spend_after)}, attendees ${x.attendees_before} → ${x.attendees_after}, marginal ₹/attendee ${inr(x.marginal_cost_per_attendee_inr)}${x.beyond_2x_observed ? " ⚠ beyond 2× observed spend" : ""}`).join("<br>");
};
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-quick-task], [data-ask-campaign], [data-log-campaign]");
  if (!b) return;
  const cid = b.dataset.quickTask || b.dataset.askCampaign || b.dataset.logCampaign;
  const campaign = S.campaigns.find((c) => c.campaign_id === cid);
  if (b.hasAttribute("data-quick-task")) quickTask(cid, b.dataset.recommendation);
  else if (b.hasAttribute("data-log-campaign")) logDecision(cid, b.dataset.recommendation);
  else askAI(`${b.textContent.trim() === "Ask AI why" ? `Why is ${campaign.campaign_name} flagged ${b.dataset.recommendation}, and what exactly should we do?` : `Diagnose ${campaign.campaign_name} as of ${S.as_of}: what is driving its numbers and what should we do?`}`);
});

// ---------------- tasks
async function renderTasks() {
  const T = await api("/api/tasks"), cols = ["todo", "in_progress", "blocked", "done"], names = Object.fromEntries(S.campaigns.map((c) => [c.campaign_id, c.campaign_name]));
  $("#kanban").innerHTML = cols.map((s) => `<div class="col"><h4>${s.replace("_", " ")} · ${T.filter((t) => t.status === s).length}</h4>` + T.filter((t) => t.status === s).map((t) =>
    `<div class="task ${t.status !== "done" && t.due_date && t.due_date < S.as_of ? "overdue" : ""}"><div class="t">${esc(t.title)}${t.source === "ai" ? '<span class="ai">AI</span>' : ""}</div>
     <div class="m">${esc(t.owner_name || "unassigned")} · due ${t.due_date || "—"} · ${t.priority}${t.campaign_id ? " · " + esc(names[t.campaign_id] || t.campaign_id) : ""}</div>
     ${t.rationale ? `<div class="m">${esc(t.rationale)}</div>` : ""}
     <select data-id="${t.id}">${cols.map((c) => `<option ${c === t.status ? "selected" : ""}>${c}</option>`).join("")}</select> <button class="btn sm ghost" data-del="${t.id}">Delete</button></div>`).join("") + "</div>").join("");
  $$("#kanban select").forEach((s) => (s.onchange = async () => { await api("/api/tasks/" + s.dataset.id, { method: "PATCH", body: { status: s.value } }); renderTasks(); }));
  $$("#kanban [data-del]").forEach((b) => (b.onclick = async () => { await api("/api/tasks/" + b.dataset.del, { method: "DELETE" }); renderTasks(); }));
}
$("#taskForm").onsubmit = async (e) => { e.preventDefault(); const f = Object.fromEntries(new FormData(e.target)); await api("/api/tasks", { method: "POST", body: f }); e.target.reset(); renderTasks(); };

// ---------------- data & targets
async function renderData() {
  const tg = await api("/api/targets");
  $("#targets").innerHTML = `<table><tr><th>Effective</th><th>Version</th><th class="n">Identified</th><th class="n">Regs</th><th class="n">Visitors</th><th class="n">Budget</th></tr>` +
    tg.map((t) => `<tr><td>${t.effective_at.slice(0, 10)}</td><td>${esc(t.target_version)}</td><td class="n">${num(t.identified_external_people_goal)}</td><td class="n">${num(t.registration_goal)}</td><td class="n">${num(t.unique_external_visitors_goal)}</td><td class="n">${inr(t.marketing_budget_inr)}</td></tr>`).join("") + "</table>";
  const th = await api("/api/thresholds");
  $("#thresholds").innerHTML = `<table><tr><th>Metric</th><th class="n">Scale</th><th class="n">Change</th><th class="n">Stop</th><th></th></tr>` +
    th.map((t) => `<tr data-m="${t.metric}"><td>${esc(t.label)}<div class="note">${esc(t.basis)} · ${t.direction.replaceAll("_", " ")}</div></td>${["scale", "change", "stop"].map((k) => `<td class="n"><input type="number" step="0.1" data-k="${k}" value="${t[k]}" style="width:70px"></td>`).join("")}<td><button class="btn sm">Save</button></td></tr>`).join("") + "</table>";
  $$("#thresholds tr[data-m]").forEach((tr) => ($("button", tr).onclick = async () => { const b = {}; $$("input", tr).forEach((i) => (b[i.dataset.k] = +i.value)); await api("/api/thresholds/" + tr.dataset.m, { method: "PUT", body: b }); toast("Saved"); load(); }));
  renderDaily();
}
async function renderDaily() {
  const rows = await api(`/api/daily?campaign_id=${$("#dailyCamp").value || "C01"}&limit=40`);
  const F = ["impressions", "clicks", "landing_page_sessions", "registration_starts", "marketing_spend_inr"];
  $("#daily").innerHTML = `<table><tr><th>Date</th><th>ID</th>${F.map((f) => `<th class="n">${f.replaceAll("_", " ")}</th>`).join("")}<th></th></tr>` +
    rows.map((r) => `<tr data-a="${r.activity_id}"><td>${r.activity_date}${r.edited ? ' <span class="pill change">edited</span>' : ""}</td><td class="dim">${r.activity_id}</td>${F.map((f) => `<td class="n"><input type="number" data-f="${f}" value="${r[f]}" style="width:90px"></td>`).join("")}<td><button class="btn sm ghost" data-x>✕</button></td></tr>`).join("") + "</table>";
  $$("#daily tr[data-a]").forEach((tr) => {
    $$("input", tr).forEach((i) => (i.onchange = async () => { await api("/api/daily/" + tr.dataset.a, { method: "PATCH", body: { [i.dataset.f]: +i.value } }); toast("Saved · metrics updated"); load(); }));
    $("[data-x]", tr).onclick = async () => { if (!confirm("Delete this day?")) return; await api("/api/daily/" + tr.dataset.a, { method: "DELETE" }); load(); renderDaily(); };
  });
}
$("#dailyCamp").onchange = renderDaily;
$("#dailyForm").onsubmit = async (e) => { e.preventDefault(); const f = Object.fromEntries(new FormData(e.target)); for (const k in f) if (k !== "activity_date") f[k] = +f[k] || 0; f.campaign_id = $("#dailyCamp").value; await api("/api/daily", { method: "POST", body: f }); e.target.reset(); toast("Day added · metrics updated"); load(); renderDaily(); };
$("#targetForm").onsubmit = async (e) => { e.preventDefault(); const f = Object.fromEntries(new FormData(e.target)); ["identified_external_people_goal", "registration_goal", "unique_external_visitors_goal", "marketing_budget_inr"].forEach((k) => (f[k] = +f[k])); await api("/api/targets", { method: "POST", body: f }); toast("Target version added"); load(); renderData(); };
$("#resetBtn").onclick = async () => { if (!confirm("Reload the original RISA dataset and seed tasks? Your edits will be lost.")) return; await api("/api/reset", { method: "POST" }); toast("Original data restored"); load(); renderData(); };

// ---------------- log
async function renderLog() {
  const names = Object.fromEntries(S.campaigns.map((c) => [c.campaign_id, c.campaign_name]));
  $("#decisions").innerHTML = S.decisions.length ? `<table><tr><th>When</th><th>Campaign</th><th>Decision</th><th>Why</th><th>By</th></tr>` + S.decisions.map((d) => `<tr><td>${d.created_at.slice(0, 16)}</td><td>${esc(names[d.campaign_id] || d.campaign_id)}</td><td><span class="pill ${d.decision}">${d.decision}</span></td><td>${esc(d.rationale)}</td><td>${d.source}</td></tr>`).join("") + "</table>" : `<div class="dim">No decisions yet.</div>`;
  const a = await api("/api/audit");
  $("#audit").innerHTML = `<table><tr><th>When</th><th>What</th><th>Change</th><th>By</th></tr>` + a.map((x) => `<tr><td>${x.created_at.slice(5, 16)}</td><td>${x.entity} ${esc(x.entity_id)}</td><td class="dim" style="font-size:11px">${esc(x.change).slice(0, 140)}</td><td>${x.actor}</td></tr>`).join("") + "</table>";
}
$("#decForm").onsubmit = async (e) => { e.preventDefault(); await api("/api/decisions", { method: "POST", body: Object.fromEntries(new FormData(e.target)) }); e.target.reset(); await load(); renderLog(); };

// ---------------- chat
function addMsg(role, text, meta = {}) {
  const d = document.createElement("div"); d.className = "msg " + role; d.innerHTML = md(text);
  if (meta.trace?.length) d.innerHTML += `<div class="trace">data used: ${esc([...new Set(meta.trace.map((t) => t.tool))].join(", "))}${meta.model ? " · " + esc(meta.model) : ""}</div>`;
  (meta.proposals || []).forEach((p) => d.append(propCard(p)));
  $("#msgs").append(d); $("#msgs").scrollTop = 1e9; return d;
}
function propCard(p) {
  const c = document.createElement("div"); c.className = "prop " + (p.status || "pending");
  c.innerHTML = `<b>Proposed:</b> ${esc(p.summary)}${p.payload?.rationale ? `<div class="note">${esc(p.payload.rationale)}</div>` : ""}` + (p.status === "pending" || !p.status ? `<div class="acts"><button class="btn sm blue">Confirm</button><button class="btn sm ghost">Reject</button></div>` : ` <i>(${p.status})</i>`);
  const [ok, no] = $$("button", c);
  if (ok) {
    ok.onclick = async () => { const r = await api(`/api/actions/${p.id}/confirm`, { method: "POST" }); c.className = "prop applied"; c.innerHTML = `✓ ${esc(r.summary)} — applied`; load(); renderTasks(); };
    no.onclick = async () => { await api(`/api/actions/${p.id}/reject`, { method: "POST" }); c.className = "prop rejected"; c.innerHTML = `✕ ${esc(p.summary)} — rejected`; };
  }
  return c;
}
$("#chatForm").onsubmit = async (e) => {
  e.preventDefault(); const q = $("#chatIn").value.trim(); if (!q) return; $("#chatIn").value = "";
  addMsg("user", q); const t = addMsg("assistant", "Analysing live data…"); t.classList.add("typing");
  try { const r = await api("/api/chat", { method: "POST", body: { session_id: SID, message: q, as_of: S.as_of } }); t.remove(); addMsg("assistant", r.answer, r); if (r.applied?.length) { load(); renderTasks(); } }
  catch (err) { t.textContent = "Error: " + err.message; }
};
$$("#suggest button").forEach((b) => (b.onclick = () => askAI(b.textContent)));
(async () => {
  await load();
  if (location.hash) $(`#tabs button[data-tab="${location.hash.slice(1)}"]`)?.click();
  const h = await api("/api/chat/" + SID);
  const pend = Object.fromEntries(h.pending.map((p) => [p.id, p]));
  h.messages.forEach((m) => addMsg(m.role, m.content, { ...m.meta, proposals: (m.meta.proposals || []).map((p) => ({ ...p, status: pend[p.id] ? "pending" : "resolved" })) }));
  if (!h.messages.length) addMsg("assistant", "Hi. I answer from the live campaign data for the date at the top right, and I can draft tasks, budget changes and decisions for you to confirm. Try a suggestion below.");
})();
