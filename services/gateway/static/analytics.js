// Module 3 portal: People Analytics & Workforce Intelligence (3.2.1 HR Analytics Dashboard).
// Self-contained like talent.js; relies on authState/apiFetch/showToast from app.js.
(function () {
  const A = "/api/analytics";
  const HR_ROLES = ["HR_ADMIN", "SYSTEM_ADMIN"];
  const FILTER_ROLES = ["HR_ADMIN", "SYSTEM_ADMIN", "PAYROLL_ADMIN"];
  const state = { months: 12, department: "", departments: null };

  const role = () => authState.user.role;
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const num = (v, d = 0) => (v === null || v === undefined ? "–" : Number(v).toLocaleString("en-US", { maximumFractionDigits: d, minimumFractionDigits: d }));
  const money = (v) => {
    if (v === null || v === undefined) return "–";
    const a = Math.abs(v);
    if (a >= 1e6) return `₺${(v / 1e6).toFixed(1)}M`;
    if (a >= 1e3) return `₺${(v / 1e3).toFixed(0)}K`;
    return `₺${num(v)}`;
  };
  const pct = (v, d = 1) => (v === null || v === undefined ? "–" : `${num(v, d)}%`);
  const monthLabel = (p) => new Date(`${p}-01T00:00:00`).toLocaleString("en-US", { month: "short", year: "2-digit" });
  const hidden = `<span class="muted" title="Fewer employees than the privacy threshold">hidden</span>`;

  // ------------------------------------------------------------------ charts (single-series SVG)
  function chart(trend, { type = "line", fmt = (v) => num(v, 1), title }) {
    const pts = trend.map((t) => ({ label: t.period, value: t.value }));
    const values = pts.map((p) => p.value).filter((v) => v !== null && v !== undefined);
    if (!values.length) return `<p class="muted">No data for this window.</p>`;
    const W = 560, H = 210, L = 56, R = 12, T = 12, B = 28;
    const iw = W - L - R, ih = H - T - B;
    const minV = type === "bar" ? 0 : Math.min(...values);
    const maxV = Math.max(...values);
    const pad = type === "bar" ? 0 : (maxV - minV) * 0.15 || Math.abs(maxV) * 0.1 || 1;
    const lo = type === "bar" ? 0 : Math.max(0, minV - pad), hi = maxV + pad || 1;
    const y = (v) => T + ih - ((v - lo) / (hi - lo)) * ih;
    const step = iw / pts.length;
    const x = (i) => L + step * i + step / 2;
    const ticks = [lo, (lo + hi) / 2, hi];

    let svg = `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(title)}">`;
    ticks.forEach((t) => {
      svg += `<line class="chart-grid" x1="${L}" x2="${W - R}" y1="${y(t)}" y2="${y(t)}"/>`;
      svg += `<text class="chart-axis" x="${L - 8}" y="${y(t) + 4}" text-anchor="end">${esc(fmt(t))}</text>`;
    });
    const every = Math.ceil(pts.length / 6);
    pts.forEach((p, i) => {
      if (i % every === 0 || i === pts.length - 1) svg += `<text class="chart-axis" x="${x(i)}" y="${H - 8}" text-anchor="middle">${esc(monthLabel(p.label))}</text>`;
    });
    if (type === "bar") {
      const bw = Math.max(4, Math.min(28, step - 6));
      pts.forEach((p, i) => {
        if (p.value === null || p.value === undefined) return;
        const top = y(p.value), h = Math.max(0, T + ih - top), r = Math.min(4, h / 2, bw / 2);
        // rounded data end at the top, square at the baseline
        svg += `<path class="chart-bar" d="M${x(i) - bw / 2},${T + ih} V${top + r} Q${x(i) - bw / 2},${top} ${x(i) - bw / 2 + r},${top} H${x(i) + bw / 2 - r} Q${x(i) + bw / 2},${top} ${x(i) + bw / 2},${top + r} V${T + ih} Z"/>`;
      });
    } else {
      let d = "", started = false;
      pts.forEach((p, i) => {
        if (p.value === null || p.value === undefined) { started = false; return; }
        d += `${started ? "L" : "M"}${x(i)},${y(p.value)} `;
        started = true;
      });
      svg += `<path class="chart-line" d="${d}"/>`;
      const last = pts.map((p, i) => [p, i]).filter(([p]) => p.value !== null && p.value !== undefined).pop();
      if (last) svg += `<circle class="chart-dot" cx="${x(last[1])}" cy="${y(last[0].value)}" r="4"/>`;
    }
    svg += `<line class="chart-cross hidden" x1="0" x2="0" y1="${T}" y2="${T + ih}"/>`;
    pts.forEach((p, i) => {
      const tip = `${monthLabel(p.label)}: ${p.value === null || p.value === undefined ? "no data" : fmt(p.value)}`;
      svg += `<rect class="chart-hit" x="${L + step * i}" y="${T}" width="${step}" height="${ih}" data-x="${x(i)}" data-tip="${esc(tip)}"/>`;
    });
    return svg + `</svg>`;
  }

  function chartCard(title, subtitle, trend, opts) {
    return `<div class="card chart-card"><h3>${esc(title)}</h3><p class="muted chart-sub">${esc(subtitle)}</p>${chart(trend, { ...opts, title })}</div>`;
  }

  function tile(label, value, sub) {
    return `<div class="kpi-card"><div class="kpi-label">${esc(label)}</div><div class="kpi-value">${value}</div><div class="kpi-sub">${sub}</div></div>`;
  }

  // ------------------------------------------------------------------ view
  async function render() {
    const root = document.getElementById("analytics-root");
    if (!root || !authState?.user) return;
    tooltip.classList.add("hidden"); // the chart under a visible tooltip is about to be replaced
    if (![...HR_ROLES, "PAYROLL_ADMIN", "MANAGER"].includes(role())) {
      root.innerHTML = `<div class="card"><h3>People Analytics</h3><p class="muted">Workforce analytics are available to HR, payroll and managers.</p></div>`;
      return;
    }
    root.innerHTML = `<div class="card"><p class="muted">Loading workforce indicators…</p></div>`;
    try {
      if (FILTER_ROLES.includes(role()) && !state.departments) state.departments = await apiFetch(`${A}/dashboard/departments`);
      const q = new URLSearchParams({ months: state.months });
      if (state.department) q.set("department_id", state.department);
      const d = await apiFetch(`${A}/dashboard?${q}`);
      root.innerHTML = view(d);
    } catch (err) {
      root.innerHTML = `<div class="card"><h3>People Analytics</h3><p class="alert-error">${esc(err.message)}</p>${HR_ROLES.includes(role()) ? `<button class="btn btn-primary btn-sm" data-an="sync">Sync data from Core HR &amp; Talent</button>` : ""}</div>`;
    }
  }

  function view(d) {
    const k = d.kpis;
    const fresh = d.data_freshness;
    const sync = fresh.last_sync ? `Last sync ${new Date(fresh.last_sync.finished_at).toLocaleString()} (${fresh.last_sync.status})` : "Not synced yet: showing baseline history and live events";
    const deptOptions = (state.departments || []).map((x) => `<option value="${esc(x.id)}" ${x.id === state.department ? "selected" : ""}>${esc(x.name)}</option>`).join("");

    let html = `<div class="card"><div class="card-header"><div><h3>3.2.1 HR Analytics Dashboard</h3>
      <p class="muted chart-sub">${esc(d.scope.level === "ORGANIZATION" ? "Whole organisation" : d.scope.department_name)} · ${esc(monthLabel(d.window.start_period))} – ${esc(monthLabel(d.window.end_period))} · as of ${esc(d.as_of)}</p></div>
      <div class="row-gap">
        <select data-an-filter="months">${[6, 12, 24].map((m) => `<option value="${m}" ${m === state.months ? "selected" : ""}>Last ${m} months</option>`).join("")}</select>
        ${FILTER_ROLES.includes(role()) ? `<select data-an-filter="department"><option value="">All departments</option>${deptOptions}</select>` : ""}
        ${HR_ROLES.includes(role()) ? `<button class="btn btn-primary btn-sm" data-an="sync">Sync from Core HR &amp; Talent</button>` : ""}
      </div></div>
      <p class="muted">${esc(sync)}. ${esc(d.privacy.note)}${d.restricted_metrics.length ? ` Not available for your role: ${esc(d.restricted_metrics.join(", ").replace("_", " "))}.` : ""}</p></div>`;

    // KPI tiles
    let tiles = "";
    if (k.headcount) tiles += tile("Headcount", num(k.headcount.value), `${k.headcount.net_change >= 0 ? "+" : ""}${num(k.headcount.net_change)} in window · ${num(k.headcount.new_hires)} hires`);
    if (k.turnover) tiles += tile("Turnover (annualised)", k.turnover.suppressed ? hidden : pct(k.turnover.value), k.turnover.suppressed ? "" : `${num(k.turnover.separations)} leavers · ${pct(k.turnover.voluntary_rate)} voluntary`);
    if (k.absenteeism) tiles += tile("Absenteeism", k.absenteeism.suppressed ? hidden : pct(k.absenteeism.value, 2), k.absenteeism.suppressed ? "" : `${num(k.absenteeism.lost_days)} days lost · ${pct(k.absenteeism.sick_share_pct, 0)} sick`);
    if (k.recruitment) tiles += tile("Time to fill", k.recruitment.avg_time_to_fill_days === null ? "–" : `${num(k.recruitment.avg_time_to_fill_days)} d`, `${num(k.recruitment.open_requisitions)} open · ${pct(k.recruitment.offer_acceptance_rate, 0)} offers accepted`);
    if (k.labor_costs) {
      const lc = k.labor_costs;
      tiles += lc.latest_period
        ? tile(`Labour cost (${monthLabel(lc.latest_period)})`, money(lc.value), `${money(lc.avg_cost_per_employee)} / employee · ${pct(lc.cost_to_revenue_pct)} of revenue`)
        : tile("Labour cost run-rate", lc.suppressed ? hidden : money(lc.value), lc.suppressed ? "" : `${money(lc.avg_cost_per_employee)} / employee / month`);
    }
    if (k.productivity) {
      const p = k.productivity;
      tiles += p.value !== null && p.value !== undefined
        ? tile("Revenue per employee", money(p.value), `per year · ${pct(p.utilization_pct)} utilisation`)
        : tile("Utilisation", p.suppressed ? hidden : pct(p.utilization_pct), p.suppressed ? "" : `${pct(p.overtime_share_pct)} overtime`);
      tiles += tile("Avg performance rating", p.avg_performance_rating === null ? hidden : num(p.avg_performance_rating, 2), p.avg_performance_rating === null ? `${p.ratings_count} ratings (below privacy threshold)` : `${pct(p.high_performer_pct, 0)} rated 4.0+ · ${p.ratings_count} appraisals`);
    }
    html += `<div class="kpi-grid">${tiles}</div>`;

    if (d.insights.length) {
      html += `<div class="card"><h3>Insights</h3>${d.insights.map((i) => `<div class="insight insight-${esc(i.severity)}"><span class="insight-badge">${i.severity === "warning" ? "⚠ Warning" : "ℹ Note"}</span><span>${esc(i.message)}</span></div>`).join("")}</div>`;
    }

    // Trend charts
    const charts = [];
    if (k.headcount) charts.push(chartCard("Headcount", "Employees at month end", k.headcount.trend, { fmt: (v) => num(v) }));
    if (k.turnover && !k.turnover.suppressed) charts.push(chartCard("Leavers per month", "Separations (voluntary and involuntary)", k.turnover.trend.map((t) => ({ period: t.period, value: t.separations })), { type: "bar", fmt: (v) => num(v) }));
    if (k.absenteeism && !k.absenteeism.suppressed) charts.push(chartCard("Absenteeism rate", "Unplanned absence days / scheduled days", k.absenteeism.trend, { fmt: (v) => pct(v, 1) }));
    if (k.recruitment) charts.push(chartCard("Hires per month", "Requisitions filled", k.recruitment.trend, { type: "bar", fmt: (v) => num(v) }));
    if (k.labor_costs && k.labor_costs.trend.length) charts.push(chartCard("Labour cost", "Gross pay + employer contributions per payroll month", k.labor_costs.trend, { type: "bar", fmt: money }));
    if (k.productivity && !k.productivity.suppressed && k.productivity.trend?.length) {
      const org = k.productivity.value !== null && k.productivity.value !== undefined;
      charts.push(chartCard(org ? "Revenue per employee" : "Utilisation", org ? "Monthly revenue / month-end headcount" : "Hours worked / scheduled hours", k.productivity.trend, { fmt: org ? money : (v) => pct(v) }));
    }
    html += `<div class="two-col">${charts.join("")}</div>`;

    // Department breakdown (also the table view of the charts)
    const rows = new Map();
    const add = (metric, field, key) => (k[metric]?.by_department || []).forEach((r) => {
      const row = rows.get(r.department_id) || { name: r.department_name, headcount: r.headcount, suppressed: false };
      row[key] = r.suppressed ? null : r[field];
      row.suppressed = row.suppressed || r.suppressed;
      rows.set(r.department_id, row);
    });
    add("turnover", "value", "turnover");
    add("absenteeism", "value", "absence");
    add("recruitment", "avg_time_to_fill_days", "ttf");
    add("labor_costs", "avg_cost_per_employee", "cost");
    (k.headcount?.by_department || []).forEach((r) => {
      const row = rows.get(r.department_id) || { name: r.department_name, suppressed: false };
      row.headcount = r.headcount;
      rows.set(r.department_id, row);
    });
    const cols = [["Department", null], ["Headcount", "headcount"]];
    if (k.turnover) cols.push(["Turnover", "turnover"]);
    if (k.absenteeism) cols.push(["Absenteeism", "absence"]);
    if (k.recruitment) cols.push(["Time to fill", "ttf"]);
    if (k.labor_costs) cols.push(["Cost / employee / month", "cost"]);
    const cell = (key, v, sup) => {
      if (key === "headcount") return num(v);
      if (v === null || v === undefined) return sup && key !== "ttf" ? hidden : "–";
      if (key === "turnover") return pct(v);
      if (key === "absence") return pct(v, 2);
      if (key === "ttf") return `${num(v)} d`;
      return money(v);
    };
    html += `<div class="card"><h3>By department</h3><div class="table-wrap"><table><thead><tr>${cols.map(([h]) => `<th>${esc(h)}</th>`).join("")}</tr></thead><tbody>${
      [...rows.values()].sort((a, b) => (b.headcount || 0) - (a.headcount || 0)).map((r) => `<tr><td><strong>${esc(r.name)}</strong></td>${cols.slice(1).map(([, key]) => `<td>${cell(key, r[key], r.suppressed)}</td>`).join("")}</tr>`).join("")
    }</tbody></table></div></div>`;
    return html;
  }

  // ------------------------------------------------------------------ interaction
  const tooltip = document.createElement("div");
  tooltip.className = "chart-tooltip hidden";
  document.body.appendChild(tooltip);

  document.addEventListener("mousemove", (e) => {
    const hit = e.target.closest?.(".chart-hit");
    document.querySelectorAll(".chart-cross").forEach((c) => c.classList.add("hidden"));
    if (!hit) { tooltip.classList.add("hidden"); return; }
    const cross = hit.ownerSVGElement.querySelector(".chart-cross");
    cross.setAttribute("x1", hit.dataset.x); cross.setAttribute("x2", hit.dataset.x);
    cross.classList.remove("hidden");
    tooltip.textContent = hit.dataset.tip;
    tooltip.style.left = `${e.pageX + 12}px`;
    tooltip.style.top = `${e.pageY - 34}px`;
    tooltip.classList.remove("hidden");
  });

  document.addEventListener("change", (e) => {
    const f = e.target.closest?.("[data-an-filter]");
    if (!f) return;
    if (f.dataset.anFilter === "months") state.months = Number(f.value);
    if (f.dataset.anFilter === "department") state.department = f.value;
    render();
  });

  document.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-an]");
    if (!b || !document.getElementById("analytics-root")?.contains(b)) return;
    if (b.dataset.an === "sync") {
      b.disabled = true;
      try {
        const r = await apiFetch(`${A}/sync`, { method: "POST" });
        showToast(`Analytics sync ${r.status}: Core HR ${r.sources.core_hr.status}, Talent ${r.sources.talent.status}.`);
        state.departments = null;
      } catch (err) { showToast(`Error: ${err.message}`); }
      render();
    }
  });

  document.querySelectorAll('.nav-item[data-tab="analytics"]').forEach((navBtn) => navBtn.addEventListener("click", render));
  window.renderAnalyticsPortal = render;
})();
