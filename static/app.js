"use strict";
const $ = (s) => document.querySelector(s);
let currentUser = null;
let machines = [], spares = [], users = [];
let chart = null;

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    credentials: "same-origin",
    ...opts,
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
  return data;
}
function toast(msg, ok = true) {
  const t = $("#toast");
  t.textContent = msg; t.className = "toast " + (ok ? "ok" : "err");
  setTimeout(() => t.classList.add("hidden"), 6000);
}
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
function badge(status) {
  const map = { OPEN:"blue", IN_PROGRESS:"blue", WAITING_FOR_PARTS:"amber", RESOLVED:"green", CLOSED:"",
    BREAKDOWN:"red", RUNNING:"green", PM:"blue", OVERDUE:"red", AT_RISK:"amber", SCHEDULED:"blue",
    DONE:"green", ACTIVE:"green", PREEMPTED:"red", RELEASED:"", CONSUMED:"", RECEIVED:"green",
    CANCELLED:"", ORDERED:"amber", CRITICAL:"red", HIGH:"amber" };
  return `<span class="badge ${map[status] || ""}">${esc(status)}</span>`;
}
const fmtCost = (n) => "Rs " + Number(n).toLocaleString("en-IN");

async function loadRefs() {
  machines = await api("/api/machines");
  spares = await api("/api/inventory");
  users = await api("/api/users");
  const mOpts = machines.map((m) => `<option value="${m.id}">${esc(m.code)} — ${esc(m.name)}</option>`).join("");
  $("#wo-machine").innerHTML = mOpts; $("#pm-machine").innerHTML = mOpts;
  const sOpts = spares.map((s) => `<option value="${s.id}">${esc(s.sku)} (${esc(s.description)})</option>`).join("");
  $("#recv-spare").innerHTML = sOpts; $("#em-spare").innerHTML = sOpts; $("#pm-spare").innerHTML = sOpts;
  $("#em-spare").value = String((spares.find((s) => s.sku === "SP-BRG-6205") || {}).id || "");
  $("#wo-assignee").innerHTML = users.map((u) => `<option value="${u.id}">${esc(u.name)} (${esc(u.role)})</option>`).join("");
}
async function loadOpenWosForEmergency() {
  const wos = await api("/api/work-orders");
  const open = wos.filter((w) => ["OPEN","IN_PROGRESS","WAITING_FOR_PARTS"].includes(w.status));
  $("#em-wo").innerHTML = open.map((w) => `<option value="${w.id}">WO-${w.id} · ${esc(w.machine_code)} · ${esc(w.status)}</option>`).join("");
}

async function renderDashboard() {
  const d = await api("/api/dashboard");
  const cards = [
    ["Total machines", d.total_machines], ["Running", d.running_machines],
    ["Under breakdown", d.breakdown_machines], ["Open work orders", d.open_work_orders],
    ["Overdue PMs", d.overdue_pms], ["At-risk PMs", d.at_risk_pms],
    ["Available spare stock", d.available_spare_stock], ["Low-stock alerts", d.low_stock_alerts.length],
  ];
  $("#dash-cards").innerHTML = cards.map(([l, v], i) =>
    `<div class="card ${i >= 4 && v ? "alert" : ""}"><div class="num">${v}</div><div class="lbl">${l}</div></div>`).join("");
  $("#dash-recent").innerHTML = d.recent_work_orders.length
    ? `<table><tr><th>WO</th><th>Machine</th><th>Type</th><th>Status</th><th>Reported</th></tr>` +
      d.recent_work_orders.map((w) => `<tr><td>WO-${w.id}</td><td>${esc(w.machine_code)}</td><td>${badge(w.type)}</td><td>${badge(w.status)}</td><td>${esc(w.reported_at)}</td></tr>`).join("") + "</table>"
    : '<p class="muted">No work orders yet.</p>';
  $("#dash-notifs").innerHTML = d.critical_notifications.length
    ? "<ul class='tight'>" + d.critical_notifications.map((n) => `<li><strong>${esc(n.title)}</strong> — ${esc(n.body)}</li>`).join("") + "</ul>"
    : '<p class="muted">No unread critical notifications.</p>';
  $("#dash-lowstock").innerHTML = d.low_stock_alerts.length
    ? "<ul class='tight'>" + d.low_stock_alerts.map((s) => `<li>${esc(s.sku)}: available ${s.available} ≤ reorder ${s.reorder_point}</li>`).join("") + "</ul>"
    : '<p class="muted">No low-stock spares.</p>';
}

async function renderWorkOrders() {
  const params = new URLSearchParams();
  if ($("#wo-filter-status").value) params.set("status", $("#wo-filter-status").value);
  if ($("#wo-filter-type").value) params.set("type", $("#wo-filter-type").value);
  const wos = await api("/api/work-orders?" + params.toString());
  $("#wo-table").innerHTML = wos.length
    ? `<table><tr><th>WO</th><th>Machine</th><th>Type</th><th>Priority</th><th>Description</th><th>Assignee</th><th>Status</th><th></th></tr>` +
      wos.map((w) => `<tr><td>WO-${w.id}</td><td>${esc(w.machine_code)}</td><td>${badge(w.type)}</td><td>${badge(w.priority)}</td><td>${esc(w.description)}</td><td>${esc(w.assignee_name || "")}</td><td>${badge(w.status)}</td><td><button data-wo="${w.id}">Details</button></td></tr>`).join("") + "</table>"
    : '<p class="muted">No work orders match.</p>';
  document.querySelectorAll("[data-wo]").forEach((b) => b.addEventListener("click", () => showWoDetail(+b.dataset.wo)));
}
const ALLOWED = { OPEN:["IN_PROGRESS"], IN_PROGRESS:["WAITING_FOR_PARTS","RESOLVED"], WAITING_FOR_PARTS:["IN_PROGRESS","RESOLVED"], RESOLVED:["CLOSED"], CLOSED:[] };
async function showWoDetail(id) {
  const wo = await api(`/api/work-orders/${id}`);
  const targets = ALLOWED[wo.status] || [];
  $("#wo-detail").innerHTML = `<div class="detail-box">
    <h3>WO-${wo.id} · ${esc(wo.machine_code)} · ${badge(wo.status)}</h3>
    <p>${esc(wo.description)}</p>
    <h4>Status history</h4><ul class="tight">${wo.history.map((h) => `<li>${esc(h.created_at)} — ${esc(h.from_status || "—")} → <strong>${esc(h.to_status)}</strong> by ${esc(h.actor_name || "")} ${esc(h.note || "")}</li>`).join("")}</ul>
    ${wo.consumptions.length ? `<h4>Spare movements</h4><ul class="tight">${wo.consumptions.map((c) => `<li>${esc(c.created_at)} — ${c.qty} × ${esc(c.sku)} (${esc(c.kind)}) — ${esc(c.reason || "")}</li>`).join("")}</ul>` : ""}
    ${targets.length ? `<form id="wo-transition" class="inline-form"><label>Move to <select id="wo-next">${targets.map((t) => `<option>${t}</option>`).join("")}</select></label><label class="grow">Note <input id="wo-note"></label><button class="primary" type="submit">Apply transition</button></form>` : '<p class="muted">No further transitions allowed.</p>'}
  </div>`;
  const form = $("#wo-transition");
  if (form) form.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api(`/api/work-orders/${id}/transition`, { method: "POST", body: { to_status: $("#wo-next").value, note: $("#wo-note").value } });
      toast(`WO-${id} moved to ${$("#wo-next").value}`);
      renderWorkOrders(); renderDashboard(); showWoDetail(id);
    } catch (err) { toast(err.message, false); }
  });
}

async function renderInventory() {
  const inv = await api("/api/inventory"); spares = inv;
  $("#inv-table").innerHTML = `<table><tr><th>Spare</th><th>Description</th><th>On hand</th><th>Reserved</th><th>Available</th><th>Reorder pt</th><th>Unit cost</th><th>Reservations</th></tr>` +
    inv.map((s) => `<tr><td><strong>${esc(s.sku)}</strong></td><td>${esc(s.description)}</td><td>${s.on_hand}</td><td>${s.reserved}</td><td><strong>${s.available}</strong></td><td>${s.reorder_point}</td><td>${fmtCost(s.unit_cost)}</td><td>${s.reservations.filter(r=>r.status==="ACTIVE").map((r) => `${esc(r.machine_code||"—")} ×${r.qty}`).join(", ") || "—"}</td></tr>`).join("") + "</table>";
  const prs = await api("/api/purchase-requisitions");
  $("#pr-table").innerHTML = prs.length
    ? `<table><tr><th>PR</th><th>Spare</th><th>Suggested qty</th><th>Available</th><th>Reorder</th><th>Unit cost</th><th>Status</th><th></th></tr>` +
      prs.map((p) => `<tr><td>PR-${p.id}</td><td>${esc(p.sku)}</td><td>${p.suggested_qty}</td><td>${p.available_snapshot}</td><td>${p.reorder_point_snapshot}</td><td>${fmtCost(p.unit_cost_snapshot)}</td><td>${badge(p.status)}</td><td>${p.status !== "RECEIVED" ? `<button data-pr="${p.id}">Mark RECEIVED</button>` : ""}</td></tr>`).join("") + "</table>"
    : '<p class="muted">No purchase requisitions.</p>';
  document.querySelectorAll("[data-pr]").forEach((b) => b.addEventListener("click", async () => {
    try { await api(`/api/purchase-requisitions/${b.dataset.pr}/status`, { method: "POST", body: { status: "RECEIVED" } }); toast("PR marked RECEIVED"); renderInventory(); }
    catch (e) { toast(e.message, false); }
  }));
  await loadOpenWosForEmergency();
}

async function renderPm() {
  const pms = await api("/api/pm");
  $("#pm-table").innerHTML = `<table><tr><th>PM</th><th>Machine</th><th>Due</th><th>Spare</th><th>Required</th><th>Reserved</th><th>Status</th><th>Update</th></tr>` +
    pms.map((p) => `<tr><td>PM-${p.id}</td><td>${esc(p.machine_code)} — ${esc(p.machine_name)}</td><td>${esc(p.due_at)}</td><td>${esc(p.spare_sku || "—")}</td><td>${p.qty_required}</td><td>${p.reserved_qty}</td><td>${badge(p.display_status)}</td><td><select id="pm-st-${p.id}"><option>SCHEDULED</option><option>AT_RISK</option><option>DONE</option><option>CANCELLED</option></select> <button data-pm="${p.id}">Save</button></td></tr>`).join("") + "</table>";
  document.querySelectorAll("[data-pm]").forEach((b) => b.addEventListener("click", async () => {
    try { await api(`/api/pm/${b.dataset.pm}/status`, { method: "POST", body: { status: $(`#pm-st-${b.dataset.pm}`).value } }); toast("PM updated"); renderPm(); renderDashboard(); }
    catch (e) { toast(e.message, false); }
  }));
}

async function renderAnalytics() {
  const rows = await api("/api/analytics");
  const fmt = (v) => (v === null || v === undefined ? "N/A" : `${v} h`);
  $("#analytics-table").innerHTML = `<table><tr><th>Machine</th><th>Completed breakdowns</th><th>MTTR (reported→resolved)</th><th>Wrench time</th><th>Waiting for parts</th><th>MTBF</th><th>PM WOs excluded</th></tr>` +
    rows.map((r) => `<tr><td>${esc(r.machine_code)} — ${esc(r.machine_name)}</td><td>${r.completed_breakdowns}</td><td>${fmt(r.mttr_hours)}</td><td>${fmt(r.wrench_hours)}</td><td>${fmt(r.waiting_hours)}</td><td>${fmt(r.mtbf_hours)}</td><td>${r.pm_work_orders_excluded}</td></tr>`).join("") + "</table>";
  const ctx = $("#analytics-chart");
  if (window.Chart && ctx) {
    if (chart) chart.destroy();
    chart = new Chart(ctx, { type: "bar", data: { labels: rows.map((r) => r.machine_code),
      datasets: [
        { label: "MTTR (h)", data: rows.map((r) => r.mttr_hours), backgroundColor: "#1668b4" },
        { label: "MTBF (h)", data: rows.map((r) => r.mtbf_hours), backgroundColor: "#8fa6bd" },
      ]}, options: { responsive: true, scales: { y: { beginAtZero: true, title: { display: true, text: "hours" } } } } });
  }
}

async function renderNotifications() {
  const unread = $("#notif-unread").checked ? "?unread=1" : "";
  const list = await api("/api/notifications" + unread);
  $("#notif-list").innerHTML = list.length
    ? `<table><tr><th></th><th>Kind</th><th>Title</th><th>Detail</th><th>When</th><th></th></tr>` +
      list.map((n) => `<tr><td>${n.is_read ? "" : '<span class="badge red">NEW</span>'}</td><td>${esc(n.kind)}</td><td><strong>${esc(n.title)}</strong></td><td>${esc(n.body)}</td><td>${esc(n.created_at)}</td><td>${n.is_read ? "" : `<button data-notif="${n.id}">Mark read</button>`}</td></tr>`).join("") + "</table>"
    : '<p class="muted">No notifications.</p>';
  document.querySelectorAll("[data-notif]").forEach((b) => b.addEventListener("click", async () => {
    await api(`/api/notifications/${b.dataset.notif}/read`, { method: "POST" }); renderNotifications(); updateBadge();
  }));
  updateBadge(list.filter((n) => !n.is_read).length);
}
async function updateBadge(n) {
  if (n === undefined) { const l = await api("/api/notifications?unread=1"); n = l.length; }
  const b = $("#notif-badge");
  b.textContent = n; b.classList.toggle("hidden", !n);
}

const views = { dashboard: renderDashboard, workorders: renderWorkOrders, inventory: renderInventory, pm: renderPm, analytics: renderAnalytics, notifications: renderNotifications };
async function showView(name) {
  document.querySelectorAll("#nav button").forEach((b) => b.classList.toggle("active", b.dataset.view === name));
  document.querySelectorAll(".view").forEach((v) => v.classList.add("hidden"));
  $("#view-" + name).classList.remove("hidden");
  try { await views[name](); } catch (e) { toast(e.message, false); }
}
document.querySelectorAll("#nav button").forEach((b) => b.addEventListener("click", () => showView(b.dataset.view)));

async function enterApp() {
  $("#login-view").classList.add("hidden"); $("#app-view").classList.remove("hidden");
  $("#current-user").textContent = `${currentUser.name} · ${currentUser.role}`;
  await loadRefs(); await showView("dashboard");
}
$("#login-form").addEventListener("submit", async (e) => {
  e.preventDefault(); $("#login-error").textContent = "";
  try {
    currentUser = await api("/api/auth/login", { method: "POST", body: { username: $("#login-user").value, pin: $("#login-pin").value } });
    await enterApp();
  } catch (err) { $("#login-error").textContent = err.message; }
});
$("#logout-btn").addEventListener("click", async () => {
  await api("/api/auth/logout", { method: "POST" });
  location.reload();
});
$("#wo-create").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    const wo = await api("/api/work-orders", { method: "POST", body: { machine_id: +$("#wo-machine").value, type: $("#wo-type").value, priority: $("#wo-priority").value, assignee_id: +$("#wo-assignee").value, description: $("#wo-desc").value } });
    toast(`Created WO-${wo.id}`); $("#wo-desc").value = ""; renderWorkOrders(); renderDashboard();
  } catch (err) { toast(err.message, false); }
});
$("#wo-filter-status").addEventListener("change", renderWorkOrders);
$("#wo-filter-type").addEventListener("change", renderWorkOrders);
$("#wo-refresh").addEventListener("click", renderWorkOrders);
$("#receive-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  try { await api("/api/inventory/receive", { method: "POST", body: { spare_id: +$("#recv-spare").value, qty: +$("#recv-qty").value } }); toast("Stock received"); renderInventory(); renderDashboard(); }
  catch (err) { toast(err.message, false); }
});
$("#emergency-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const qty = $("#em-qty").value;
  if (!confirm(`Confirm emergency allocation of ${qty} spare(s)? This may preempt a PM reservation (latest-due first; earliest PM protected) and flag that PM AT_RISK.`)) return;
  try {
    const r = await api("/api/inventory/emergency-allocate", { method: "POST", body: { spare_id: +$("#em-spare").value, work_order_id: +$("#em-wo").value, qty: +qty, reason: $("#em-reason").value } });
    $("#em-result").innerHTML = `<p class="muted">Done: ${esc(r.sku)} on_hand=${r.on_hand}, reserved=${r.reserved}, available=${r.available}; preempted from ${r.preempted_from.map((p) => esc(p.machine_code)).join(", ") || "none"}</p>`;
    toast("Emergency allocation complete"); renderInventory(); renderDashboard();
  } catch (err) { toast(err.message, false); }
});
$("#pm-create").addEventListener("submit", async (e) => {
  e.preventDefault();
  const due = $("#pm-due").value;
  try {
    const pm = await api("/api/pm", { method: "POST", body: { machine_id: +$("#pm-machine").value, spare_id: +$("#pm-spare").value, qty_required: +$("#pm-qty").value, due_at: due.length === 16 ? due + ":00+05:30" : due } });
    toast(`Created PM-${pm.id} (${pm.display_status})`); renderPm(); renderDashboard();
  } catch (err) { toast(err.message, false); }
});
$("#notif-unread").addEventListener("change", renderNotifications);

// restore session on load / refresh
(async () => {
  try { currentUser = await api("/api/auth/me"); await enterApp(); }
  catch { /* logged out: login view is already visible */ }
})();
