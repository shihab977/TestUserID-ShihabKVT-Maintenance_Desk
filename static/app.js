"use strict";
const $ = (s) => document.querySelector(s);
let currentUser = null;
let machines = [], spares = [], users = [];
let charts = {};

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
    CANCELLED:"", ORDERED:"amber", CRITICAL:"red", HIGH:"amber", MEDIUM:"blue",
    NEW_BREAKDOWN:"red", OVERDUE_PM:"red", PM_AT_RISK:"amber", EMERGENCY_PREEMPTION:"red", LOW_STOCK:"amber" };
  return `<span class="badge ${map[status] || ""}">${esc(status)}</span>`;
}
const fmtCost = (n) => "Rs " + Number(n).toLocaleString("en-IN");
function fmtDateTime(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return esc(iso);
  return d.toLocaleString("en-IN", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", hour12: false });
}
const ICON = (paths) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths}</svg>`;
const CARD_ICONS = {
  grid: ICON('<path d="M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z"/>'),
  play: ICON('<path d="M8 5v14l11-7z"/>'),
  alert: ICON('<path d="M12 3.5 2.5 20h19zM12 10v4M12 17.2v.3"/>'),
  clipboard: ICON('<rect x="6" y="4" width="12" height="17" rx="2"/><path d="M9.5 4h5M9.5 10h5M9.5 14h5"/>'),
  clock: ICON('<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>'),
  shield: ICON('<path d="M12 3l7 3v5c0 4.5-3 8-7 10-4-2-7-5.5-7-10V6zM12 8v4M12 15.2v.3"/>'),
  box: ICON('<path d="M3 8l9-4.5L21 8v8l-9 4.5L3 16zM3 8l9 4.5L21 8M12 12.5V20"/>'),
  trend: ICON('<path d="M4 17l5.5-5.5L13 15l6-7M14.5 8H19v4.5"/>'),
};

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
    { label: "Total machines", value: d.total_machines, sub: "across all cells", tone: "", icon: CARD_ICONS.grid },
    { label: "Running", value: d.running_machines, sub: `of ${d.total_machines} machines`, tone: "tone-green", icon: CARD_ICONS.play },
    { label: "Under breakdown", value: d.breakdown_machines, sub: d.breakdown_machines ? "machines stopped" : "none stopped", tone: "tone-red", icon: CARD_ICONS.alert, alert: d.breakdown_machines > 0 },
    { label: "Open work orders", value: d.open_work_orders, sub: "active lifecycle", tone: "", icon: CARD_ICONS.clipboard },
    { label: "Overdue PMs", value: d.overdue_pms, sub: d.overdue_pms ? "past due date" : "none overdue", tone: "tone-red", icon: CARD_ICONS.clock, alert: d.overdue_pms > 0 },
    { label: "At-risk PMs", value: d.at_risk_pms, sub: d.at_risk_pms ? "spare not fully reserved" : "all PMs covered", tone: "tone-amber", icon: CARD_ICONS.shield, alert: d.at_risk_pms > 0 },
    { label: "Available spare stock", value: d.available_spare_stock, sub: "units free to allocate", tone: "", icon: CARD_ICONS.box },
    { label: "Low-stock alerts", value: d.low_stock_alerts.length, sub: "at/below reorder point", tone: "tone-amber", icon: CARD_ICONS.trend, alert: d.low_stock_alerts.length > 0 },
  ];
  $("#dash-cards").innerHTML = cards.map((c) =>
    `<div class="card ${c.tone} ${c.alert ? "has-alert" : ""}">
       <div class="card-top"><span class="card-icon">${c.icon}</span><span class="lbl">${c.label}</span></div>
       <div class="num">${c.value}</div><div class="card-sub">${c.sub}</div>
     </div>`).join("");
  $("#dash-recent").innerHTML = d.recent_work_orders.length
    ? `<div class="table-wrap"><table><thead><tr><th>WO</th><th>Machine</th><th>Type</th><th>Priority</th><th>Status</th><th>Description</th><th>Reported</th></tr></thead><tbody>` +
      d.recent_work_orders.map((w) => `<tr><td class="wo-id">WO-${w.id}</td><td class="machine-cell">${esc(w.machine_code)}</td><td>${badge(w.type)}</td><td>${badge(w.priority)}</td><td>${badge(w.status)}</td><td class="desc-cell" title="${esc(w.description)}">${esc(w.description)}</td><td class="time-cell">${fmtDateTime(w.reported_at)}</td></tr>`).join("") + "</tbody></table></div>"
    : '<p class="empty-note">No work orders yet.</p>';
  const NOTIF_DOT = { LOW_STOCK: "amber", PM_AT_RISK: "amber", NEW_BREAKDOWN: "", OVERDUE_PM: "", EMERGENCY_PREEMPTION: "" };
  $("#dash-notifs").innerHTML = d.critical_notifications.length
    ? '<ul class="notif-list">' + d.critical_notifications.map((n) =>
        `<li class="notif-item"><span class="notif-dot ${NOTIF_DOT[n.kind] || "blue"}" aria-hidden="true"></span><div>
           <div class="notif-title">${esc(n.title)} ${badge(n.kind)}</div>
           <p class="notif-body">${esc(n.body)}</p><time>${fmtDateTime(n.created_at)}</time>
         </div></li>`).join("") + "</ul>"
    : '<p class="empty-note">No unread critical notifications.</p>';
  $("#dash-lowstock").innerHTML = d.low_stock_alerts.length
    ? '<ul class="stock-list">' + d.low_stock_alerts.map((s) => {
        const pct = s.reorder_point > 0 ? Math.min(100, Math.round((s.available / s.reorder_point) * 100)) : 0;
        return `<li class="stock-item">
          <div class="stock-row"><span><span class="sku">${esc(s.sku)}</span> <span class="muted">${esc(s.description)}</span></span>
          <span class="qty">available <strong>${s.available}</strong> / reorder ${s.reorder_point}</span></div>
          <div class="meter"><span class="${s.available === 0 ? "empty" : ""}" style="width:${pct}%"></span></div>
        </li>`;
      }).join("") + "</ul>"
    : '<p class="empty-note">No low-stock spares.</p>';
}

async function renderWorkOrders() {
  const params = new URLSearchParams();
  const status = $("#wo-filter-status").value, priority = $("#wo-filter-priority").value, type = $("#wo-filter-type").value;
  const search = $("#wo-search-input").value.trim();
  if (status) params.set("status", status);
  if (priority) params.set("priority", priority);
  if (type) params.set("type", type);
  if (search) params.set("q", search);
  const hasFilters = Boolean(status || priority || type || search);
  const wos = await api("/api/work-orders?" + params.toString());
  $("#wo-result-count").textContent = wos.length
    ? `${wos.length} work order${wos.length === 1 ? "" : "s"}${hasFilters ? " match your search/filters" : ""}`
    : "";
  $("#wo-table").innerHTML = wos.length
    ? `<div class="table-wrap"><table><thead><tr><th>WO</th><th>Machine</th><th>Type</th><th>Priority</th><th>Description</th><th>Assignee</th><th>Status</th><th></th></tr></thead><tbody>` +
      wos.map((w) => `<tr><td class="wo-id">WO-${w.id}</td><td class="machine-cell">${esc(w.machine_code)}${w.machine_name ? ` <span class="muted">${esc(w.machine_name)}</span>` : ""}</td><td>${badge(w.type)}</td><td>${badge(w.priority)}</td><td class="desc-cell" title="${esc(w.description)}">${esc(w.description)}</td><td>${esc(w.assignee_name || "")}</td><td>${badge(w.status)}</td><td><button data-wo="${w.id}">Details</button></td></tr>`).join("") + "</tbody></table></div>"
    : `<p class="empty-note">${hasFilters ? "No work orders match your search/filters. Try clearing them." : "No work orders yet."}</p>`;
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

function renderInventoryTable() {
  const q = (($("#inv-search-input") || {}).value || "").trim().toLowerCase();
  const filtered = spares.filter((s) => !q
    || s.sku.toLowerCase().includes(q) || s.description.toLowerCase().includes(q));
  $("#inv-result-count").textContent = filtered.length
    ? `${filtered.length} spare part${filtered.length === 1 ? "" : "s"}${q ? " match your search" : ""}`
    : "";
  if (!spares.length) { $("#inv-table").innerHTML = '<p class="empty-note">No spare parts in inventory.</p>'; return; }
  if (!filtered.length) { $("#inv-table").innerHTML = '<p class="empty-note">No spare parts match your search.</p>'; return; }
  $("#inv-table").innerHTML = `<div class="table-wrap"><table><thead><tr><th>Spare</th><th>Description</th><th>On hand</th><th>Reserved</th><th>Available</th><th>Reorder pt</th><th>Unit cost</th><th>Stock status</th><th>Reservations</th></tr></thead><tbody>` +
    filtered.map((s) => {
      const low = s.available <= s.reorder_point;
      const out = s.available === 0;
      const pct = s.on_hand > 0 ? Math.round((s.available / s.on_hand) * 100) : 0;
      const stockBadge = out
        ? '<span class="badge red">Reorder now — 0 available</span>'
        : low ? '<span class="badge amber">Low stock — reorder</span>'
        : '<span class="badge green">In stock</span>';
      const reservedBadge = s.reserved > 0 ? `<span class="badge blue">Reserved ×${s.reserved}</span>` : "";
      return `<tr class="${out ? "row-out" : low ? "row-low" : ""}"><td class="wo-id">${esc(s.sku)}</td><td>${esc(s.description)}</td><td>${s.on_hand}</td><td><strong>${s.reserved}</strong></td><td class="avail-cell"><strong>${s.available}</strong><div class="meter"><span class="${out ? "empty" : low ? "" : "ok"}" style="width:${pct}%"></span></div></td><td>${s.reorder_point}</td><td>${fmtCost(s.unit_cost)}</td><td><div class="stock-status">${stockBadge}${reservedBadge}</div></td><td>${s.reservations.filter(r=>r.status==="ACTIVE").map((r) => `${esc(r.machine_code||"—")} ×${r.qty}`).join(", ") || "—"}</td></tr>`;
    }).join("") + "</tbody></table></div>";
}

async function renderInventory() {
  const inv = await api("/api/inventory"); spares = inv;
  renderInventoryTable();
  const prs = await api("/api/purchase-requisitions");
  $("#pr-table").innerHTML = prs.length
    ? `<div class="table-wrap"><table><thead><tr><th>PR</th><th>Spare</th><th>Suggested qty</th><th>Available</th><th>Reorder</th><th>Unit cost</th><th>Status</th><th></th></tr></thead><tbody>` +
      prs.map((p) => `<tr><td class="wo-id">PR-${p.id}</td><td>${esc(p.sku)}</td><td>${p.suggested_qty}</td><td>${p.available_snapshot}</td><td>${p.reorder_point_snapshot}</td><td>${fmtCost(p.unit_cost_snapshot)}</td><td>${badge(p.status)}</td><td>${p.status !== "RECEIVED" ? `<button data-pr="${p.id}">Mark RECEIVED</button>` : ""}</td></tr>`).join("") + "</tbody></table></div>"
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
  const naCell = (reason) => `<span class="badge">N/A</span><span class="na-reason">${reason}</span>`;
  const fmt = (v, reason) => (v === null || v === undefined ? naCell(reason) : `<strong>${v} h</strong>`);
  $("#analytics-table").innerHTML = `<div class="table-wrap"><table><thead><tr><th>Machine</th><th>Completed breakdowns</th><th>MTTR — repair time</th><th>Wrench time</th><th>Waiting for parts</th><th>MTBF — between breakdowns</th><th>PM jobs excluded</th></tr></thead><tbody>` +
    rows.map((r) => `<tr><td class="machine-cell">${esc(r.machine_code)} <span class="muted">${esc(r.machine_name)}</span></td><td>${r.completed_breakdowns}</td><td>${fmt(r.mttr_hours, "no completed breakdowns")}</td><td>${fmt(r.wrench_hours, "no completed breakdowns")}</td><td>${fmt(r.waiting_hours, "no completed breakdowns")}</td><td>${fmt(r.mtbf_hours, "needs 2+ breakdowns")}</td><td>${r.pm_work_orders_excluded}</td></tr>`).join("") + "</tbody></table></div>";

  const notes = [];
  for (const r of rows) {
    const parts = [];
    if (r.mttr_hours === null) parts.push("MTTR, wrench and waiting time are N/A — no completed breakdowns yet");
    if (r.mtbf_hours === null) parts.push("MTBF is N/A — fewer than 2 breakdowns recorded");
    if (parts.length) notes.push(`<li><strong>${esc(r.machine_code)}</strong> — ${parts.join("; ")}</li>`);
  }
  $("#analytics-notes").innerHTML = notes.length
    ? `<ul class="tight analytics-notes">${notes.join("")}</ul>`
    : '<p class="empty-note">Every machine has enough data for all metrics.</p>';

  Object.values(charts).forEach((c) => c.destroy());
  charts = {};
  $("#analytics-chart-note").classList.toggle("hidden", Boolean(window.Chart));
  if (!window.Chart) return;
  Chart.defaults.font.family = "system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif";
  const labels = rows.map((r) => r.machine_code);
  const tooltipFmt = (label) => ({
    callbacks: { label: (c) => c.parsed.y === null ? `${label}: N/A` : `${label}: ${c.parsed.y} h` },
  });
  const barOptions = (title, extra = {}) => ({
    responsive: true, maintainAspectRatio: false,
    plugins: { legend: { display: false }, tooltip: tooltipFmt(title) },
    scales: { y: { beginAtZero: true, title: { display: true, text: "hours" } } },
    ...extra,
  });
  const mk = (id, cfg) => { const el = document.getElementById(id); if (el) charts[id] = new Chart(el, cfg); };
  mk("chart-mttr", { type: "bar", data: { labels, datasets: [{ label: "MTTR (h)", data: rows.map((r) => r.mttr_hours), backgroundColor: "#1668b4", borderRadius: 6, maxBarThickness: 56 }] }, options: barOptions("MTTR") });
  mk("chart-mtbf", { type: "bar", data: { labels, datasets: [{ label: "MTBF (h)", data: rows.map((r) => r.mtbf_hours), backgroundColor: "#067647", borderRadius: 6, maxBarThickness: 56 }] }, options: barOptions("MTBF") });
  mk("chart-wrench", { type: "bar",
    data: { labels, datasets: [
      { label: "Wrench time (h)", data: rows.map((r) => r.wrench_hours), backgroundColor: "#1668b4", borderRadius: 4, maxBarThickness: 56 },
      { label: "Waiting for parts (h)", data: rows.map((r) => r.waiting_hours), backgroundColor: "#dc8a03", borderRadius: 4, maxBarThickness: 56 },
    ]},
    options: { responsive: true, maintainAspectRatio: false,
      plugins: { legend: { position: "bottom" },
        tooltip: { callbacks: { label: (c) => `${c.dataset.label}: ${c.parsed.y === null ? "N/A" : c.parsed.y + " h"}` } } },
      scales: { x: { stacked: true }, y: { stacked: true, beginAtZero: true, title: { display: true, text: "hours" } } } } });
}

const NOTIF_CATEGORIES = [
  { kind: "EMERGENCY_PREEMPTION", label: "Emergency stock allocation", tone: "red" },
  { kind: "LOW_STOCK", label: "Low inventory", tone: "amber" },
  { kind: "OVERDUE_PM", label: "Overdue PMs", tone: "red" },
  { kind: "NEW_BREAKDOWN", label: "Breakdown reports", tone: "red" },
  { kind: "PM_AT_RISK", label: "PM at risk", tone: "amber" },
];
const CRITICAL_KINDS = new Set(["EMERGENCY_PREEMPTION", "NEW_BREAKDOWN", "OVERDUE_PM", "PM_AT_RISK"]);
function notifCategory(kind) {
  return NOTIF_CATEGORIES.find((c) => c.kind === kind) || { kind, label: "Other", tone: "blue" };
}
function notifItemHtml(n) {
  const cat = notifCategory(n.kind);
  const critical = !n.is_read && CRITICAL_KINDS.has(n.kind);
  const dotClass = cat.tone === "amber" ? "amber" : cat.tone === "blue" ? "blue" : "";
  return `<li class="notif-item ${critical ? "critical" : ""}">
    <span class="notif-dot ${dotClass}" aria-hidden="true"></span>
    <div class="notif-main">
      <div class="notif-title">${esc(n.title)} <span class="badge ${cat.tone}">${esc(cat.label)}</span>${critical ? ' <span class="badge red">Critical</span>' : ""}</div>
      <p class="notif-body">${esc(n.body)}</p>
      <div class="notif-meta"><time>${fmtDateTime(n.created_at)}</time><span class="badge ${n.is_read ? "" : "red"}">${n.is_read ? "Read" : "Unread"}</span></div>
    </div>
    ${!n.is_read ? `<button class="notif-action" data-notif="${n.id}">Mark read</button>` : ""}
  </li>`;
}

async function renderNotifications() {
  const unread = $("#notif-unread").checked ? "?unread=1" : "";
  const list = await api("/api/notifications" + unread);
  const cat = $("#notif-category").value;
  let filtered = list;
  if (cat === "CRITICAL") filtered = list.filter((n) => CRITICAL_KINDS.has(n.kind));
  else if (cat !== "ALL") filtered = list.filter((n) => n.kind === cat);
  $("#notif-result-count").textContent = filtered.length
    ? `${filtered.length} notification${filtered.length === 1 ? "" : "s"}`
    : "";
  if (!filtered.length) {
    $("#notif-list").innerHTML = `<p class="empty-note">${list.length ? "No notifications in this category." : "No notifications."}</p>`;
  } else {
    const groups = cat === "ALL"
      ? [...NOTIF_CATEGORIES.map((c) => ({ label: c.label, tone: c.tone, items: filtered.filter((n) => n.kind === c.kind) })),
         { label: "Other", tone: "blue", items: filtered.filter((n) => !NOTIF_CATEGORIES.some((c) => c.kind === n.kind)) }]
      : [{ label: cat === "CRITICAL" ? "Critical notifications" : notifCategory(cat).label,
           tone: cat === "CRITICAL" ? "red" : notifCategory(cat).tone, items: filtered }];
    $("#notif-list").innerHTML = groups.filter((g) => g.items.length).map((g) =>
      `<section class="notif-group"><h3 class="notif-group-head">${esc(g.label)} <span class="badge ${g.tone}">${g.items.length}</span></h3>
       <ul class="notif-list">${g.items.map(notifItemHtml).join("")}</ul></section>`).join("");
  }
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
  $("#current-user-name").textContent = currentUser.name;
  $("#current-user-role").textContent = currentUser.role;
  $("#user-avatar").textContent = currentUser.name.split(/\s+/).map((w) => w[0]).slice(0, 2).join("").toUpperCase();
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
$("#wo-filter-priority").addEventListener("change", renderWorkOrders);
$("#wo-filter-type").addEventListener("change", renderWorkOrders);
let woSearchTimer = null;
$("#wo-search-input").addEventListener("input", () => {
  clearTimeout(woSearchTimer);
  woSearchTimer = setTimeout(renderWorkOrders, 250);
});
$("#wo-clear-filters").addEventListener("click", () => {
  $("#wo-search-input").value = "";
  $("#wo-filter-status").value = ""; $("#wo-filter-priority").value = ""; $("#wo-filter-type").value = "";
  renderWorkOrders();
});
$("#wo-refresh").addEventListener("click", renderWorkOrders);
$("#inv-search-input").addEventListener("input", renderInventoryTable);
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
$("#notif-category").addEventListener("change", renderNotifications);

// restore session on load / refresh
(async () => {
  try { currentUser = await api("/api/auth/me"); await enterApp(); }
  catch { /* logged out: login view is already visible */ }
})();
