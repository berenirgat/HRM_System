// Module 3 portal: People Analytics & Workforce Intelligence (3.2.1 Dashboard, 3.2.2 Workforce Planning, 3.2.3 Attrition).
// Self-contained like talent.js; relies on authState/apiFetch/showToast from app.js.
(function () {
  const A = "/api/analytics";
  const HR_ROLES = ["HR_ADMIN", "SYSTEM_ADMIN"];
  const FILTER_ROLES = ["HR_ADMIN", "SYSTEM_ADMIN", "PAYROLL_ADMIN"];
  let renderSeq = 0;
  const state = { section: "dashboard", months: 12, department: "", departments: null, horizon: 12, overrides: {} };
  const SECTIONS = [["dashboard", "3.2.1 HR Analytics Dashboard"], ["planning", "3.2.2 Workforce Planning"], ["attrition", "3.2.3 Attrition Risk"], ["skills", "3.2.4 Skills & Talent"], ["scenarios", "3.2.5 Scenarios"]];
  const ATTRITION_ROLES = [...HR_ROLES, "MANAGER"];
  Object.assign(state, { riskLevel: "", riskDept: "", names: null });
  const ASSUMPTIONS = [
    ["revenue_growth_pct", "Revenue growth / year (%)"],
    ["productivity_gain_pct", "Productivity gain / year (%)"],
    ["annual_attrition_pct", "Attrition / year (%)"],
    ["salary_increase_pct", "Salary review / year (%)"],
  ];
  // Categorical slots 1-2 of the validated reference palette (adjacent CVD ΔE 26.6); orange is below 3:1 contrast,
  // so the forecast chart also carries a legend, direct end labels, a dashed stroke and a table view.
  const SERIES = { actual: "#64748b", required: "#257de0", status_quo: "#f47230" };

  const role = () => authState.user.role;
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const num = (v, d = 0) => (v === null || v === undefined ? "–" : Number(v).toLocaleString("en-US", { maximumFractionDigits: d, minimumFractionDigits: d }));
  const money = (v) => {
    if (v === null || v === undefined) return "–";
    const a = Math.abs(v), sign = v < 0 ? "−" : "";
    if (a >= 1e6) return `${sign}₺${(a / 1e6).toFixed(1)}M`;
    if (a >= 1e3) return `${sign}₺${(a / 1e3).toFixed(0)}K`;
    return `${sign}₺${num(a)}`;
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
    const tabs = `<div class="row-gap section-tabs">${SECTIONS.map(([key, label]) => `<button class="btn btn-sm ${key === state.section ? "btn-primary" : "btn-outline"}" data-an="section" data-key="${key}">${esc(label)}</button>`).join("")}</div>`;
    root.innerHTML = `${tabs}<div class="card"><p class="muted">Loading workforce indicators…</p></div>`;
    const seq = ++renderSeq; // a slower, older render must not overwrite the screen the user switched to
    let html;
    try {
      if (FILTER_ROLES.includes(role()) && !state.departments) state.departments = await apiFetch(`${A}/dashboard/departments`);
      if (state.section === "attrition") {
        if (!ATTRITION_ROLES.includes(role())) throw new Error("Attrition analytics are available to HR and managers.");
        html = tabs + await attritionView();
      } else if (state.section === "scenarios") {
        if (!HR_ROLES.includes(role())) throw new Error("Scenario analysis is available to HR only.");
        html = tabs + await scenariosView();
      } else if (state.section === "skills") {
        if (!ATTRITION_ROLES.includes(role())) throw new Error("Skills analytics are available to HR and managers.");
        html = tabs + await skillsView();
      } else if (state.section === "planning") {
        const body = { horizon_months: state.horizon, ...state.overrides };
        if (state.department) body.department_id = state.department;
        const f = await apiFetch(`${A}/workforce-planning/forecast`, { method: "POST", body: JSON.stringify(body) });
        const plans = FILTER_ROLES.includes(role()) ? await apiFetch(`${A}/workforce-planning/plans`) : null;
        html = tabs + planningView(f, plans);
      } else {
        const q = new URLSearchParams({ months: state.months });
        if (state.department) q.set("department_id", state.department);
        html = tabs + view(await apiFetch(`${A}/dashboard?${q}`));
      }
    } catch (err) {
      html = `${tabs}<div class="card"><h3>People Analytics</h3><p class="alert-error">${esc(err.message)}</p>${HR_ROLES.includes(role()) ? `<button class="btn btn-primary btn-sm" data-an="sync">Sync data from Core HR &amp; Talent</button>` : ""}</div>`;
    }
    if (seq === renderSeq) root.innerHTML = html;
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


  // ------------------------------------------------------------------ 3.2.2 workforce planning
  function multiLine(labels, series, { fmt, splitIndex, title }) {
    const all = series.flatMap((s) => s.values).filter((v) => v !== null && v !== undefined);
    if (!all.length) return `<p class="muted">No data.</p>`;
    const W = 760, H = 260, L = 56, R = 96, T = 14, B = 28;
    const iw = W - L - R, ih = H - T - B;
    const pad = (Math.max(...all) - Math.min(...all)) * 0.12 || 1;
    const lo = Math.max(0, Math.min(...all) - pad), hi = Math.max(...all) + pad;
    const y = (v) => T + ih - ((v - lo) / (hi - lo)) * ih;
    const step = iw / labels.length;
    const x = (i) => L + step * i + step / 2;
    let svg = `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(title)}">`;
    [lo, (lo + hi) / 2, hi].forEach((t) => {
      svg += `<line class="chart-grid" x1="${L}" x2="${W - R}" y1="${y(t)}" y2="${y(t)}"/><text class="chart-axis" x="${L - 8}" y="${y(t) + 4}" text-anchor="end">${esc(fmt(t))}</text>`;
    });
    const every = Math.ceil(labels.length / 8);
    labels.forEach((p, i) => { if (i % every === 0 || i === labels.length - 1) svg += `<text class="chart-axis" x="${x(i)}" y="${H - 8}" text-anchor="middle">${esc(monthLabel(p))}</text>`; });
    if (splitIndex !== undefined) {
      const sx = (x(splitIndex) + x(splitIndex + 1)) / 2;
      svg += `<line class="chart-today" x1="${sx}" x2="${sx}" y1="${T}" y2="${T + ih}"/><text class="chart-axis" x="${sx + 4}" y="${T + 10}">forecast →</text>`;
    }
    const ends = [];
    series.forEach((s) => {
      let d = "", started = false, last = null;
      s.values.forEach((v, i) => {
        if (v === null || v === undefined) { started = false; return; }
        d += `${started ? "L" : "M"}${x(i)},${y(v)} `; started = true; last = [i, v];
      });
      svg += `<path d="${d}" fill="none" stroke="${s.color}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" ${s.dashed ? 'stroke-dasharray="6 4"' : ""}/>`;
      if (last) { svg += `<circle cx="${x(last[0])}" cy="${y(last[1])}" r="4" fill="${s.color}" stroke="#fff" stroke-width="2"/>`; ends.push({ y: y(last[1]), x: x(last[0]), text: `${s.name} ${fmt(last[1])}` }); }
    });
    ends.sort((a, b) => a.y - b.y).forEach((e, i, arr) => { if (i > 0 && e.y - arr[i - 1].y < 14) e.y = arr[i - 1].y + 14; });
    ends.forEach((e) => { svg += `<text class="chart-label" x="${e.x + 8}" y="${e.y + 4}">${esc(e.text)}</text>`; });
    svg += `<line class="chart-cross hidden" x1="0" x2="0" y1="${T}" y2="${T + ih}"/>`;
    labels.forEach((p, i) => {
      const parts = series.filter((s) => s.values[i] !== null && s.values[i] !== undefined).map((s) => `${s.name}: ${fmt(s.values[i])}`);
      svg += `<rect class="chart-hit" x="${L + step * i}" y="${T}" width="${step}" height="${ih}" data-x="${x(i)}" data-tip="${esc(`${monthLabel(p)} · ${parts.join(" · ") || "no data"}`)}"/>`;
    });
    const legend = series.map((s) => `<span class="legend-item"><svg width="22" height="8"><line x1="1" x2="21" y1="4" y2="4" stroke="${s.color}" stroke-width="2" ${s.dashed ? 'stroke-dasharray="5 3"' : ""}/></svg>${esc(s.name)}</span>`).join("");
    return `<div class="chart-legend">${legend}</div>${svg}</svg>`;
  }

  function planningView(f, plans) {
    const s = f.summary, a = f.assumptions, acc = f.accuracy;
    const deptOptions = (state.departments || []).map((x) => `<option value="${esc(x.id)}" ${x.id === state.department ? "selected" : ""}>${esc(x.name)}</option>`).join("");
    const source = (k) => (a.sources[k] || "").startsWith("user") ? "your input" : (a.sources[k] || "historical");
    const inputs = ASSUMPTIONS.filter(([k]) => k in a).map(([k, label]) => `<label><span>${esc(label)}</span>
      <input type="number" step="0.5" data-an-assume="${k}" value="${esc(state.overrides[k] ?? "")}" placeholder="${esc(a[k])} (${esc(source(k))})" /></label>`).join("");

    let html = `<div class="card"><div class="card-header"><div><h3>3.2.2 Workforce Planning &amp; Forecasting</h3>
      <p class="muted chart-sub">${esc(f.scope.level === "ORGANIZATION" ? "Whole organisation" : f.scope.department_name)} · next ${f.horizon_months} months from ${esc(f.as_of)}</p></div>
      <div class="row-gap">
        <select data-an-filter="horizon">${[6, 12, 18, 24].map((m) => `<option value="${m}" ${m === state.horizon ? "selected" : ""}>${m} months</option>`).join("")}</select>
        ${FILTER_ROLES.includes(role()) ? `<select data-an-filter="department"><option value="">All departments</option>${deptOptions}</select>` : ""}
      </div></div>
      <p class="muted">Business objectives. Leave a field empty to use the value measured from the last 12 months (shown in grey). Demand grows ${esc(a.demand_growth_pct)}% a year: revenue growth net of productivity gains.</p>
      <div class="form-grid">${inputs}</div>
      <div class="row-gap"><button class="btn btn-primary btn-sm" data-an="forecast">Run forecast</button><button class="btn btn-outline btn-sm" data-an="reset">Reset to historical</button>
      ${HR_ROLES.includes(role()) ? `<input id="plan-name" placeholder="Plan name, e.g. FY27 base case" /><button class="btn btn-outline btn-sm" data-an="save-plan">Save as plan</button>` : ""}</div></div>`;

    const gap = s.gap_vs_status_quo_end;
    let tiles = tile("Required headcount", num(s.required_headcount_end), `from ${num(s.current_headcount)} today`);
    tiles += tile("Hires needed", num(s.total_planned_hires), `${num(s.avg_monthly_hires_needed, 1)} / month vs ${num(s.historical_monthly_hires, 1)} historical`);
    tiles += tile("Gap at current pace", `${gap > 0 ? "+" : ""}${num(gap)}`, gap > 0 ? "more people needed than the current hiring pace delivers" : "current hiring pace covers demand");
    tiles += tile("Expected leavers", num(s.total_expected_leavers), `${pct(a.annual_attrition_pct)} attrition / year`);
    if (f.includes_cost) tiles += tile("Personnel cost", money(s.personnel_cost_total), s.personnel_cost_change_pct === null ? "over the horizon" : `next 12 months ${s.personnel_cost_change_pct >= 0 ? "+" : ""}${pct(s.personnel_cost_change_pct)} vs last 12`);
    if (f.cost_suppressed) tiles += tile("Personnel cost", hidden, "department below privacy threshold");
    tiles += tile("Capacity (final month)", s.capacity_hours_end === null ? "–" : `${num(s.capacity_hours_end)} h`, a.utilization_pct === null ? "" : `at ${pct(a.utilization_pct)} utilisation`);
    tiles += tile("Model accuracy", acc.headcount_mape_pct === null ? "–" : `${pct(acc.headcount_mape_pct)} error`, acc.backtest_months ? `headcount MAPE, ${acc.backtest_months}-month backtest${acc.cost_mape_pct != null ? ` · cost ${pct(acc.cost_mape_pct)}` : ""}` : "not enough history");
    html += `<div class="kpi-grid">${tiles}</div>`;

    const labels = [...f.history.map((h) => h.period), ...f.forecast.map((r) => r.period)];
    const n = f.history.length, lastActual = f.history[n - 1]?.headcount;
    const pad = (arr) => [...Array(n - 1).fill(null), lastActual, ...arr];
    html += `<div class="card"><h3>Headcount: demand vs. current pace</h3><p class="muted chart-sub">Actual month-end headcount, then the headcount the business objectives require and what the current attrition and hiring pace would deliver.</p>${multiLine(labels, [
      { name: "Actual", color: SERIES.actual, values: [...f.history.map((h) => h.headcount), ...f.forecast.map(() => null)] },
      { name: "Required", color: SERIES.required, values: pad(f.forecast.map((r) => r.required_headcount)) },
      { name: "Current pace", color: SERIES.status_quo, dashed: true, values: pad(f.forecast.map((r) => r.status_quo_headcount)) },
    ], { fmt: (v) => num(v), splitIndex: n - 1, title: "Headcount forecast" })}</div>`;

    const charts = [chartCard("Hiring plan", "Hires per month to meet demand (replacements + growth)", f.forecast.map((r) => ({ period: r.period, value: r.planned_hires })), { type: "bar", fmt: (v) => num(v, 1) })];
    if (f.includes_cost) charts.push(chartCard("Personnel cost forecast", "Planned headcount × cost per employee (Jan raise, Jun/Dec bonus)", f.forecast.map((r) => ({ period: r.period, value: r.personnel_cost })), { type: "bar", fmt: money }));
    html += `<div class="two-col">${charts.join("")}</div>`;

    const costCols = f.includes_cost;
    html += `<div class="card"><h3>Monthly plan</h3><div class="table-wrap"><table><thead><tr><th>Month</th><th>Required</th><th>Planned</th><th>Current pace</th><th>Hires</th><th>Leavers</th><th>Capacity (h)</th>${costCols ? "<th>Personnel cost</th>" : ""}</tr></thead><tbody>${
      f.forecast.map((r) => `<tr><td>${esc(monthLabel(r.period))}</td><td>${num(r.required_headcount, 1)}</td><td>${num(r.planned_headcount, 1)}</td><td>${num(r.status_quo_headcount, 1)}</td><td>${num(r.planned_hires, 1)}</td><td>${num(r.expected_leavers, 1)}</td><td>${num(r.capacity_hours)}</td>${costCols ? `<td>${money(r.personnel_cost)}</td>` : ""}</tr>`).join("")
    }</tbody></table></div></div>`;

    if (f.by_department.length) {
      html += `<div class="card"><h3>By department</h3><div class="table-wrap"><table><thead><tr><th>Department</th><th>Today</th><th>Required</th><th>Current pace</th><th>Hires needed</th><th>Attrition / year</th>${costCols ? "<th>Personnel cost</th>" : ""}</tr></thead><tbody>${
        f.by_department.map((d) => `<tr><td><strong>${esc(d.department_name)}</strong></td><td>${num(d.current_headcount)}</td><td>${num(d.required_headcount_end)}</td><td>${num(d.status_quo_headcount_end)}</td><td>${num(d.total_planned_hires)}</td><td>${pct(d.annual_attrition_pct)}${d.attrition_source.startsWith("organisation") ? ' <span class="muted" title="Department below privacy threshold: organisation rate used">(org)</span>' : ""}</td>${costCols ? `<td>${d.personnel_cost_total === null ? hidden : money(d.personnel_cost_total)}</td>` : ""}</tr>`).join("")
      }</tbody></table></div></div>`;
    }
    if (plans) {
      html += `<div class="card"><h3>Saved workforce plans</h3><div class="table-wrap"><table><thead><tr><th>Name</th><th>Scope</th><th>Horizon</th><th>Required</th><th>Hires</th>${costCols ? "<th>Cost</th>" : ""}<th>By</th><th>Saved</th></tr></thead><tbody>${
        plans.map((p) => `<tr><td><strong>${esc(p.name)}</strong></td><td>${esc(p.department_id || "Organisation")}</td><td>${p.horizon_months} m</td><td>${num(p.summary.required_headcount_end)}</td><td>${num(p.summary.total_planned_hires)}</td>${costCols ? `<td>${money(p.summary.personnel_cost_total)}</td>` : ""}<td>${esc(p.created_by)}</td><td>${esc(p.created_at.slice(0, 10))}</td></tr>`).join("") || `<tr><td colspan="8" class="muted">No saved plans yet.</td></tr>`
      }</tbody></table></div></div>`;
    }
    return html;
  }

  // ------------------------------------------------------------------ 3.2.3 attrition risk
  const LEVEL_LABEL = { HIGH: "High", MEDIUM: "Medium", LOW: "Low" };
  const levelBadge = (lvl) => `<span class="risk-badge risk-${esc(lvl.toLowerCase())}">${lvl === "HIGH" ? "▲" : lvl === "MEDIUM" ? "●" : "▽"} ${esc(LEVEL_LABEL[lvl])}</span>`;
  const FACTOR_NAME = {
    tenure_months: "Short tenure", salary_ratio: "Pay below peers", last_rating: "Low rating", has_rating: "No review yet",
    rating_change: "Rating trend", dept_overtime_share: "Team overtime", dept_absence_rate: "Team absence",
    department_id: "Department", work_arrangement: "Work arrangement", log_tenure: "Tenure (log)", first_year: "First year",
  };

  async function employeeNames() {
    if (state.names) return state.names;
    state.names = {};
    try { (await apiFetch("/api/core-hr/employees")).forEach((e) => { state.names[e.id] = `${e.first_name} ${e.last_name}`; }); } catch (_) { /* names are optional */ }
    return state.names;
  }

  function weightsChart(weights) {
    const rows = weights.filter((w) => Math.abs(w.weight) >= 0.05).slice(0, 10);
    const max = Math.max(...rows.map((w) => Math.abs(w.weight)), 0.01);
    return `<div class="weights">${rows.map((w) => {
      const label = `${FACTOR_NAME[w.feature] || w.feature}${w.category ? `: ${w.category}` : ""}`;
      const width = (Math.abs(w.weight) / max) * 48;
      const up = w.weight > 0;
      return `<div class="weight-row" title="${esc(label)}: ${w.weight}"><span class="weight-label">${esc(label)}</span><span class="weight-track"><span class="weight-bar ${up ? "weight-up" : "weight-down"}" style="width:${width}%;${up ? "left:50%" : `left:${50 - width}%`}"></span></span><span class="weight-value">${up ? "raises" : "lowers"} risk</span></div>`;
    }).join("")}</div>`;
  }

  async function attritionView() {
    const hr = HR_ROLES.includes(role());
    const q = new URLSearchParams(); if (state.riskDept) q.set("department_id", state.riskDept);
    const s = await apiFetch(`${A}/attrition/summary?${q}`);
    let html = `<div class="card"><div class="card-header"><div><h3>3.2.3 Employee Retention &amp; Attrition Prediction</h3>
      <p class="muted chart-sub">${esc(s.scope.level === "ORGANIZATION" ? "Whole organisation" : s.scope.department_name)} · voluntary exits in the next ${s.horizon_months} months · model ${esc(s.model.algorithm.replace("_", " "))}, out-of-time ROC AUC ${esc(s.model.test_roc_auc)}</p></div>
      ${hr ? `<div class="row-gap"><select data-an-filter="riskDept"><option value="">All departments</option>${(state.departments || []).map((x) => `<option value="${esc(x.id)}" ${x.id === state.riskDept ? "selected" : ""}>${esc(x.name)}</option>`).join("")}</select>
      <button class="btn btn-outline btn-sm" data-an="retrain">Retrain model</button></div>` : ""}</div>
      <p class="hint-banner">${esc(s.disclaimer)}</p></div>`;

    if (s.suppressed) return html + `<div class="card"><p class="muted">Your team has ${s.employees} people, below the privacy threshold, so no attrition figures are shown.</p></div>`;
    html += `<div class="kpi-grid">${[
      tile("Expected voluntary leavers", num(s.expected_voluntary_leavers, 1), `of ${num(s.employees)} employees · next ${s.horizon_months} months`),
      tile("Expected exit rate", pct(s.expected_exit_rate_pct), "sum of individual probabilities"),
      tile("High risk", num(s.risk_levels.HIGH), "employees"),
      tile("Medium risk", num(s.risk_levels.MEDIUM), "employees"),
      tile("Low risk", num(s.risk_levels.LOW), "employees"),
    ].join("")}</div>`;

    html += `<div class="card"><h3>What drives the risk</h3><p class="muted chart-sub">Most frequent reasons among medium- and high-risk employees, with the suggested retention action.</p>${
      s.top_drivers.length ? `<div class="table-wrap"><table><thead><tr><th>Driver</th><th>Employees</th><th>Suggested action</th></tr></thead><tbody>${
        s.top_drivers.map((d) => `<tr><td><strong>${esc(FACTOR_NAME[d.factor] || d.factor)}</strong></td><td>${num(d.employees)}</td><td>${esc(d.action)}</td></tr>`).join("")}</tbody></table></div>` : `<p class="muted">No employee is above the low-risk level.</p>`
    }</div>`;

    if (s.by_department.length) {
      html += `<div class="card"><h3>By department</h3><div class="table-wrap"><table><thead><tr><th>Department</th><th>Employees</th><th>Expected leavers</th><th>Expected exit rate</th><th>High risk</th></tr></thead><tbody>${
        s.by_department.map((d) => `<tr><td><strong>${esc(d.department_name)}</strong></td><td>${num(d.employees)}</td><td>${d.suppressed ? hidden : num(d.expected_voluntary_leavers, 1)}</td><td>${d.suppressed ? hidden : pct(d.expected_exit_rate_pct)}</td><td>${d.suppressed ? hidden : num(d.high_risk)}</td></tr>`).join("")}</tbody></table></div></div>`;
    }
    if (!hr) return html + `<div class="card"><p class="muted">Individual scores are visible to HR only. Use the drivers above to plan team-level retention actions.</p></div>`;

    const rq = new URLSearchParams({ limit: 25 }); if (state.riskDept) rq.set("department_id", state.riskDept); if (state.riskLevel) rq.set("risk_level", state.riskLevel);
    const [risk, names, card] = await Promise.all([apiFetch(`${A}/attrition/risk?${rq}`), employeeNames(), apiFetch(`${A}/attrition/model`)]);
    html += `<div class="card"><div class="card-header"><div><h3>Employees to talk to</h3><p class="muted chart-sub">Highest scores first (${num(risk.employees.length)} of ${num(risk.total_matching)}). Each view is recorded in the audit log.</p></div>
      <select data-an-filter="riskLevel"><option value="">All risk levels</option>${["HIGH", "MEDIUM", "LOW"].map((l) => `<option value="${l}" ${l === state.riskLevel ? "selected" : ""}>${LEVEL_LABEL[l]}</option>`).join("")}</select></div>
      <div class="table-wrap"><table><thead><tr><th>Employee</th><th>Department</th><th>Risk</th><th>Why</th><th>Suggested actions</th></tr></thead><tbody>${
        risk.employees.map((e) => `<tr><td><strong>${esc(names[e.employee_id] || e.employee_id)}</strong>${e.source === "SYNTHETIC_BASELINE" ? '<br><span class="muted">baseline record</span>' : ""}</td><td>${esc(e.department_name)}</td>
          <td>${levelBadge(e.risk_level)}<br><span class="muted">${pct(e.risk_score * 100)} chance</span></td>
          <td><ul class="clean-list">${e.top_factors.map((f) => `<li>${esc(f.description)}</li>`).join("") || '<li class="muted">No single strong factor</li>'}</ul></td>
          <td><ul class="clean-list">${e.recommended_actions.map((a) => `<li>${esc(a)}</li>`).join("")}</ul></td></tr>`).join("") || `<tr><td colspan="5" class="muted">No employees match.</td></tr>`
      }</tbody></table></div></div>`;

    const bench = Object.entries(card.benchmark);
    html += `<div class="two-col"><div class="card"><h3>Model card</h3><ul class="clean-list">
      <li><strong>Target:</strong> ${esc(card.target)}</li><li><strong>Trained:</strong> ${esc(card.trained_at.slice(0, 16).replace("T", " "))} by ${esc(card.trained_by)} on ${num(card.training_rows)} snapshots (${num(card.training_exits)} exits)</li>
      <li><strong>Evaluation:</strong> ${esc(card.evaluation.method)}; test ${num(card.evaluation.test_rows)} rows, ${num(card.evaluation.test_positives)} exits</li>
      <li><strong>Risk levels:</strong> high ${esc(card.risk_levels.high)}; medium ${esc(card.risk_levels.medium)}</li>
      <li><strong>Data not used:</strong> ${esc(card.excluded_data)}</li></ul>
      <div class="table-wrap"><table><thead><tr><th>Algorithm</th><th>ROC AUC</th><th>Avg precision</th><th>Leavers caught in top 20%</th><th>Brier</th></tr></thead><tbody>${
        bench.map(([name, m]) => `<tr><td>${name === card.deployed_algorithm ? "<strong>" : ""}${esc(name.replace("_", " "))}${name === card.deployed_algorithm ? " (deployed)</strong>" : ""}</td><td>${esc(m.roc_auc)}</td><td>${esc(m.average_precision)}</td><td>${m.recall_top_20pct === null ? "–" : pct(m.recall_top_20pct * 100, 0)}</td><td>${esc(m.brier)}</td></tr>`).join("")}</tbody></table></div>
      <p class="muted">${esc(card.selection_rationale)}</p></div>
      <div class="card"><h3>What the model learned</h3><p class="muted chart-sub">Standardised weights of the deployed model: bars right of centre raise the risk, bars left of it lower it.</p>${weightsChart(card.weights)}</div></div>`;
    return html;
  }

  // ------------------------------------------------------------------ 3.2.4 skills & talent intelligence
  const READINESS = {
    READY_NOW: ["risk-ready", "✓", "Ready now"],
    READY_SOON: ["risk-medium", "●", "Ready soon"],
    DEVELOP: ["risk-low", "▽", "Develop"],
  };
  const readyBadge = (r) => `<span class="risk-badge ${READINESS[r][0]}">${READINESS[r][1]} ${READINESS[r][2]}</span>`;
  const MOVE = { PROMOTION: "promotion", LATERAL: "lateral move", MOVE: "move" };
  const HEAT = ["#eef5fe", "#cfe2fa", "#9fc4f3", "#5f9ee8", "#1d63b3"]; // shortfall: light = few below the bar, dark = many
  const heatCell = (cell) => {
    if (!cell || cell.share_meeting_pct === null) return `<td class="heat-cell heat-na" title="Not required by any role here">–</td>`;
    const short = 100 - cell.share_meeting_pct;
    const i = Math.min(4, Math.floor(short / 15));
    return `<td class="heat-cell" style="background:${HEAT[i]};${i === 4 ? "color:#fff" : ""}" title="${num(cell.share_meeting_pct)}% of ${cell.required_by} people meet the requirement">${num(cell.share_meeting_pct)}%</td>`;
  };
  const inBar = (value, max, label) => `<div class="in-bar"><span class="in-bar-track"><span class="in-bar-fill" style="width:${max ? (value / max) * 100 : 0}%"></span></span><span class="in-bar-label">${label}</span></div>`;
  const gapList = (gaps) => gaps.length ? `<ul class="clean-list">${gaps.map((g) => `<li>${esc(g.competency)}: <span class="nowrap">${g.current_level ?? "not assessed"} → ${g.required_level}</span></li>`).join("")}</ul>` : '<span class="muted">None</span>';
  const planList = (plan) => plan.length ? `<ul class="clean-list">${plan.map((p) => `<li>${esc(p.title)} <span class="muted">(${num(p.duration_hours)} h)</span></li>`).join("")}</ul>` : '<span class="muted">–</span>';

  async function skillsView() {
    const hr = HR_ROLES.includes(role());
    const q = new URLSearchParams(); if (state.skillDept) q.set("department_id", state.skillDept);
    const o = await apiFetch(`${A}/skills/overview?${q}`);
    let html = `<div class="card"><div class="card-header"><div><h3>3.2.4 Skills &amp; Talent Intelligence</h3>
      <p class="muted chart-sub">${esc(o.scope.level === "ORGANIZATION" ? "Whole organisation" : o.scope.department_name)} · competency levels 1-5 against each role's requirements · ${num(o.employees)} active employees</p></div>
      ${hr ? `<select data-an-filter="skillDept"><option value="">All departments</option>${(state.departments || []).map((x) => `<option value="${esc(x.id)}" ${x.id === state.skillDept ? "selected" : ""}>${esc(x.name)}</option>`).join("")}</select>` : ""}</div></div>`;
    if (o.suppressed) return html + `<div class="card"><p class="muted">This group has ${o.employees} people, below the privacy threshold of ${o.privacy.min_group_size}, so no skill figures are shown.</p></div>`;

    const c = o.coverage;
    const top = o.skill_gaps.find((g) => g.gap_points > 0);
    const shortages = o.expert_coverage.filter((e) => e.shortage);
    html += `<div class="kpi-grid">${[
      tile("Skills assessed", pct(c.assessed_pct, 0), `${num(c.assessed)} of ${num(o.employees)} employees`),
      tile("Meet all role requirements", pct(c.meeting_all_requirements_pct, 0), `of ${num(c.measured_against_role)} measured against their role`),
      tile("Average role fit", pct(c.avg_role_fit_pct, 0), "requirement points met"),
      tile("Biggest gap", top ? esc(top.competency) : "None", top ? `${num(top.below_requirement)} people below the bar` : "every requirement met"),
      tile("Expert shortages", num(shortages.length), shortages.length ? esc(shortages.map((e) => e.competency).join(", ")) : "enough experts everywhere"),
    ].join("")}</div>`;

    const maxPts = Math.max(...o.skill_gaps.map((g) => g.gap_points), 1);
    html += `<div class="card"><h3>Organisational skill gaps</h3><p class="muted chart-sub">Gap points = levels missing against role requirements, summed over everyone whose role needs the skill. Open-role demand counts open requisitions that need it.</p>
      <div class="table-wrap"><table><thead><tr><th>Competency</th><th style="min-width:200px">Gap points</th><th>Below requirement</th><th>Meeting requirement</th><th>Experts (level 4+)</th><th>Open-role demand</th><th>Programmes that build it</th></tr></thead><tbody>${
        o.skill_gaps.map((g) => `<tr><td><strong>${esc(g.competency)}</strong><br><span class="muted">${esc(g.category.toLowerCase())}</span></td><td>${inBar(g.gap_points, maxPts, num(g.gap_points))}</td>
          <td>${num(g.below_requirement)} of ${num(g.required_by)}</td><td>${pct(g.share_meeting_pct, 0)}</td><td>${num(g.experts)}</td><td>${num(g.open_role_demand)}</td>
          <td>${g.programs.length ? esc(g.programs.join(", ")) : '<span class="muted">none: hire or create one</span>'}</td></tr>`).join("")}</tbody></table></div></div>`;

    if (o.heatmap) {
      html += `<div class="card"><h3>Where the gaps are</h3><p class="muted chart-sub">Share of the people whose role requires the skill who meet the requirement. Darker = more people below the bar; "–" = no role there requires it.</p>
        <div class="chart-legend"><span class="legend-item">Meeting the requirement:</span>${["100–86%", "85–71%", "70–56%", "55–41%", "40% or less"].map((l, i) => `<span class="legend-item"><span class="heat-swatch" style="background:${HEAT[i]}"></span>${l}</span>`).join("")}</div>
        <div class="table-wrap"><table class="heatmap"><thead><tr><th>Department</th>${o.heatmap.competencies.map((x) => `<th>${esc(x.competency)}</th>`).join("")}</tr></thead><tbody>${
          o.heatmap.rows.map((r) => `<tr><td><strong>${esc(r.department_name)}</strong><br><span class="muted">${num(r.employees)} employees</span></td>${
            r.suppressed ? `<td colspan="${o.heatmap.competencies.length}">${hidden}</td>` : o.heatmap.competencies.map((x) => heatCell(r.cells[x.competency_id])).join("")}</tr>`).join("")}</tbody></table></div></div>`;
    }

    html += `<div class="two-col"><div class="card"><h3>Training priorities</h3><p class="muted chart-sub">Programmes ranked by the requirement gap points they would close here.</p>
      <div class="table-wrap"><table><thead><tr><th>Programme</th><th>Builds</th><th>Employees</th><th>Gap points closed</th><th>Training hours</th></tr></thead><tbody>${
        o.training_priorities.map((p) => `<tr><td><strong>${esc(p.title)}</strong></td><td>${esc(p.competencies.join(", "))}</td><td>${num(p.employees_benefiting)}</td><td>${num(p.gap_points_closed)}</td><td>${num(p.training_hours)}</td></tr>`).join("") || `<tr><td colspan="5" class="muted">No open requirement gaps.</td></tr>`
      }</tbody></table></div></div>
      <div class="card"><h3>Expert coverage</h3><p class="muted chart-sub">People at level 4+ against the seats whose role needs that level. Below 1.0 the organisation depends on too few experts.</p>
      <div class="table-wrap"><table><thead><tr><th>Competency</th><th>Experts</th><th>Seats needing one</th><th>Coverage</th></tr></thead><tbody>${
        o.expert_coverage.map((e) => `<tr><td><strong>${esc(e.competency)}</strong><br><span class="muted">${esc(e.roles.join(", "))}</span></td><td>${num(e.experts)}</td><td>${num(e.seats_needing_expert)}</td>
          <td>${num(e.coverage_ratio, 2)} ${e.shortage ? '<span class="risk-badge risk-high">▲ Shortage</span>' : '<span class="risk-badge risk-ready">✓ Covered</span>'}</td></tr>`).join("") || `<tr><td colspan="4" class="muted">No role here needs expert level.</td></tr>`
      }</tbody></table></div></div></div>`;

    html += `<div class="card"><h3>Internal bench</h3><p class="muted chart-sub">For each role: people elsewhere in ${o.scope.level === "ORGANIZATION" ? "the organisation" : "the department"} who already meet its requirements, or are one programme away. Step-down moves are not counted.</p>
      <div class="table-wrap"><table><thead><tr><th>Role</th><th>Grade</th><th>Incumbents</th><th>Open requisitions</th><th>${readyBadge("READY_NOW")}</th><th>${readyBadge("READY_SOON")}</th></tr></thead><tbody>${
        o.internal_bench.map((b) => `<tr><td><strong>${esc(b.title)}</strong></td><td>${esc(b.grade || "–")}</td><td>${num(b.incumbents)}</td><td>${num(b.open_requisitions)}</td><td>${num(b.ready_now)}</td><td>${num(b.ready_soon)}</td></tr>`).join("")}</tbody></table></div></div>`;

    if (!hr) return html + `<div class="card"><p class="muted">Individual matches are visible to HR. You can open the skills profile of someone in your team through the API (<code>/api/analytics/skills/employees/{id}</code>).</p></div>`;

    const roles = await apiFetch(`${A}/skills/roles`);
    if (!state.skillRole || !roles.some((r) => r.role_id === state.skillRole)) state.skillRole = roles[0]?.role_id;
    const [m, names] = await Promise.all([apiFetch(`${A}/skills/roles/${encodeURIComponent(state.skillRole)}/matches?limit=15`), employeeNames()]);
    html += `<div class="card"><div class="card-header"><div><h3>Internal candidates for a role</h3><p class="muted chart-sub">Fit = requirement points met. ${num(m.summary.READY_NOW)} ready now, ${num(m.summary.READY_SOON)} ready soon of ${num(m.total_candidates)} candidates. Each view is recorded in the audit log.</p></div>
      <select data-an-filter="skillRole">${roles.map((r) => `<option value="${esc(r.role_id)}" ${r.role_id === state.skillRole ? "selected" : ""}>${esc(r.title)}${r.open_requisitions ? ` (${r.open_requisitions} open)` : ""}</option>`).join("")}</select></div>
      <p class="muted">Requires: ${m.role.requirements.map((r) => `${esc(r.competency)} ${r.level}`).join(" · ")}</p>
      <div class="table-wrap"><table><thead><tr><th>Employee</th><th>Now</th><th style="min-width:150px">Fit</th><th>Readiness</th><th>Gaps</th><th>Development plan</th><th></th></tr></thead><tbody>${
        m.candidates.map((x) => `<tr><td><strong>${esc(names[x.employee_id] || x.employee_id)}</strong><br><span class="muted">${esc(x.department_name)}</span></td>
          <td>${esc(x.current_role || "–")}<br><span class="muted">${esc(MOVE[x.move] || "")}</span></td><td>${inBar(x.fit_pct, 100, pct(x.fit_pct, 0))}</td><td>${readyBadge(x.readiness)}</td>
          <td>${gapList(x.gaps)}</td><td>${planList(x.development_plan)}</td><td><button class="btn btn-outline btn-sm" data-an="skill-profile" data-key="${esc(x.employee_id)}">Profile</button></td></tr>`).join("") || `<tr><td colspan="7" class="muted">No assessed candidates outside this role.</td></tr>`
      }</tbody></table></div></div>`;

    if (state.skillEmployee) {
      try {
        const p = await apiFetch(`${A}/skills/employees/${encodeURIComponent(state.skillEmployee)}`);
        html += `<div class="card" id="skill-profile"><div class="card-header"><div><h3>${esc(names[p.employee_id] || p.employee_id)}: skills profile</h3>
          <p class="muted chart-sub">${esc(p.role.title || "No role profile")} · ${esc(p.department_name)} · fit with current role ${pct(p.role_fit.fit_pct, 0)} ${readyBadge(p.role_fit.readiness)}</p></div>
          <button class="btn btn-outline btn-sm" data-an="skill-profile" data-key="">Close</button></div>
          <div class="two-col"><div><div class="table-wrap"><table><thead><tr><th>Competency</th><th>Level</th><th>Role requires</th></tr></thead><tbody>${
            p.skills.map((s) => `<tr><td>${esc(s.competency)}</td><td>${s.level ? `${"●".repeat(s.level)}<span class="muted">${"○".repeat(5 - s.level)}</span> ${s.level}` : '<span class="muted">not assessed</span>'}</td><td>${s.required_level ?? "–"}${s.required_level && (s.level || 0) < s.required_level ? ' <span class="risk-badge risk-medium">▲ gap</span>' : ""}</td></tr>`).join("")}</tbody></table></div>
            <h4>Development plan for the current role</h4>${p.role_fit.gaps.length ? planList(p.development_plan) : '<p class="muted">Meets every requirement of the current role.</p>'}</div>
          <div><h4>Career options</h4><div class="table-wrap"><table><thead><tr><th>Role</th><th>Fit</th><th>Readiness</th><th>Missing</th></tr></thead><tbody>${
            p.career_options.map((r) => `<tr><td><strong>${esc(r.title)}</strong><br><span class="muted">${esc(MOVE[r.move] || "")}</span></td><td>${pct(r.fit_pct, 0)}</td><td>${readyBadge(r.readiness)}</td><td>${gapList(r.gaps)}</td></tr>`).join("")}</tbody></table></div></div></div></div>`;
      } catch (err) { html += `<div class="card"><p class="alert-error">${esc(err.message)}</p></div>`; }
    }
    return html;
  }

  // ------------------------------------------------------------------ 3.2.5 scenario analysis
  const blankScenario = () => ({ horizon_months: 12, revenue_growth_pct: null, productivity_gain_pct: null, workforce_changes: [], recruitment_plans: [], restructurings: [], compensation_changes: [], pay_equity: null });
  const LEVERS = {
    workforce_changes: { label: "Workforce change", hint: "Reduce (negative) or grow a department in one month.", blank: { department_id: "dept-eng", change: -5, month: 1, severance_months: null },
      fields: [["department_id", "dept", "Department"], ["change", "int", "Change (− = reduction)"], ["month", "int", "Month"], ["severance_months", "num", "Severance months (empty = estimate)"]] },
    recruitment_plans: { label: "Recruitment plan", hint: "Fixed pace (0 = freeze) or hire to meet demand, after the time to fill.", blank: { department_id: "dept-eng", mode: "FIXED", monthly_hires: 0, time_to_fill_months: 2, cost_per_hire: null },
      fields: [["department_id", "dept", "Department"], ["mode", "mode", "Mode"], ["monthly_hires", "num", "Hires / month (fixed)"], ["time_to_fill_months", "int", "Time to fill (months)"], ["cost_per_hire", "num", "Cost per hire (empty = estimate)"]] },
    restructurings: { label: "Restructuring", hint: "Move people and their work; remove duplicate positions.", blank: { from_department_id: "dept-hr", to_department_id: "dept-fin", employees: null, month: 3, eliminated_positions: 0, productivity_loss_pct: 15 },
      fields: [["from_department_id", "dept", "From"], ["to_department_id", "dept", "Into"], ["employees", "int", "People (empty = everyone)"], ["month", "int", "Month"], ["eliminated_positions", "int", "Positions removed"], ["productivity_loss_pct", "num", "Productivity loss % (3 months)"]] },
    compensation_changes: { label: "Pay raise", hint: "One-off raise on top of the January review.", blank: { department_id: null, raise_pct: 5, month: 1 },
      fields: [["department_id", "deptAll", "Department"], ["raise_pct", "num", "Raise %"], ["month", "int", "Month"]] },
  };
  const SEVERITY = { HIGH: ["risk-high", "▲", "High"], MEDIUM: ["risk-medium", "●", "Medium"], LOW: ["risk-low", "▽", "Low"] };
  const sevBadge = (s) => `<span class="risk-badge ${SEVERITY[s][0]}">${SEVERITY[s][1]} ${SEVERITY[s][2]}</span>`;
  const signed = (v, f = money) => (v > 0 ? `+${f(v)}` : f(v));
  const SC_COLORS = { required: "#64748b", baseline: "#f47230", scenario: "#257de0" };

  function leverField(list, i, [key, type, label], value) {
    const path = `${list}.${i}.${key}`;
    const depts = state.departments || [];
    let input;
    if (type === "dept" || type === "deptAll") {
      input = `<select data-sc="${path}">${type === "deptAll" ? `<option value="" ${!value ? "selected" : ""}>Everyone</option>` : ""}${depts.map((x) => `<option value="${esc(x.id)}" ${x.id === value ? "selected" : ""}>${esc(x.name)}</option>`).join("")}</select>`;
    } else if (type === "mode") {
      input = `<select data-sc="${path}">${[["FIXED", "Fixed pace"], ["MEET_DEMAND", "Meet demand"]].map(([v, l]) => `<option value="${v}" ${v === value ? "selected" : ""}>${l}</option>`).join("")}</select>`;
    } else {
      input = `<input type="number" step="${type === "int" ? 1 : "any"}" data-sc="${path}" data-type="${type}" value="${value ?? ""}">`;
    }
    return `<label><span>${esc(label)}</span>${input}</label>`;
  }

  function scenarioEditor() {
    const r = state.sc;
    let html = `<div class="form-grid">
      <label><span>Horizon</span><select data-sc="horizon_months">${[6, 12, 18, 24].map((h) => `<option value="${h}" ${h === r.horizon_months ? "selected" : ""}>${h} months</option>`).join("")}</select></label>
      <label><span>Revenue growth % / year (empty = historical)</span><input type="number" step="any" data-sc="revenue_growth_pct" data-type="num" value="${r.revenue_growth_pct ?? ""}"></label>
      <label><span>Productivity gain % / year (empty = historical)</span><input type="number" step="any" data-sc="productivity_gain_pct" data-type="num" value="${r.productivity_gain_pct ?? ""}"></label></div>`;
    Object.entries(LEVERS).forEach(([list, def]) => {
      r[list].forEach((lever, i) => {
        html += `<div class="lever"><div class="lever-head"><strong>${esc(def.label)}</strong><span class="muted">${esc(def.hint)}</span><button class="btn btn-outline btn-sm" data-an="sc-remove" data-key="${list}.${i}" aria-label="Remove ${esc(def.label)}">Remove</button></div>
          <div class="form-grid">${def.fields.map((f) => leverField(list, i, f, lever[f[0]])).join("")}</div></div>`;
      });
    });
    if (r.pay_equity) {
      html += `<div class="lever"><div class="lever-head"><strong>Pay equity</strong><span class="muted">Raise everyone below the target share of their department median; the attrition model estimates the retention effect.</span><button class="btn btn-outline btn-sm" data-an="sc-remove" data-key="pay_equity">Remove</button></div>
        <div class="form-grid"><label><span>Target % of median</span><input type="number" step="any" data-sc="pay_equity.target_pct" data-type="num" value="${r.pay_equity.target_pct}"></label>
        ${leverField("pay_equity", "x", ["department_id", "deptAll", "Department"], r.pay_equity.department_id).replace('data-sc="pay_equity.x.department_id"', 'data-sc="pay_equity.department_id"')}</div></div>`;
    }
    html += `<div class="row-gap">${Object.entries(LEVERS).map(([list, def]) => `<button class="btn btn-outline btn-sm" data-an="sc-add" data-key="${list}">+ ${esc(def.label)}</button>`).join("")}
      ${r.pay_equity ? "" : `<button class="btn btn-outline btn-sm" data-an="sc-add" data-key="pay_equity">+ Pay equity</button>`}
      <button class="btn btn-primary btn-sm" data-an="sc-run">Run scenario</button><button class="btn btn-outline btn-sm" data-an="sc-clear">Clear</button></div>`;
    return html;
  }

  function scenarioRequest() {
    const clean = (o) => Object.fromEntries(Object.entries(o).filter(([, v]) => v !== null && v !== "" && v !== undefined));
    const r = state.sc;
    const body = clean({ horizon_months: r.horizon_months, revenue_growth_pct: r.revenue_growth_pct, productivity_gain_pct: r.productivity_gain_pct });
    Object.keys(LEVERS).forEach((list) => { body[list] = r[list].map(clean); });
    if (r.pay_equity) body.pay_equity = clean(r.pay_equity);
    return body;
  }

  function scenarioResult(res) {
    const im = res.impact, b = res.baseline, s = res.scenario;
    const better = im.net_financial_impact >= 0;
    let html = `<div class="card"><div class="card-header"><div><h3>Business impact</h3><p class="muted chart-sub">${esc(res.headline)}</p></div>
      <span class="risk-badge ${better ? "risk-ready" : "risk-high"}">${better ? "▲ Better than now" : "▼ Worse than now"}</span></div>
      <p class="hint-banner">${esc(res.disclaimer)}</p></div>`;
    html += `<div class="kpi-grid">${[
      tile("Net financial impact", signed(im.net_financial_impact), "cost saved + revenue at risk avoided"),
      tile("Change in total cost", signed(im.total_cost), `${money(s.total_cost)} in the scenario, incl. one-off costs`),
      tile("Change in revenue at risk", signed(im.revenue_at_risk_total), `${num(s.shortfall_fte_months)} FTE-months below demand`),
      tile("Headcount at the end", num(s.headcount_end), `${signed(im.headcount_end, num)} against ${num(b.headcount_end)}; demand ${num(s.required_headcount_end)}`),
      tile("One-off costs", money(s.severance_cost_total + s.recruitment_cost_total), `severance ${money(s.severance_cost_total)} · recruiting ${money(s.recruitment_cost_total)}`),
      tile("Expected leavers", num(s.expected_leavers, 1), `${signed(im.expected_leavers, (v) => num(v, 1))} against the baseline`),
    ].join("")}</div>`;
    if (res.warnings.length) {
      html += `<div class="card"><h3>Decision support</h3><ul class="clean-list warnings">${res.warnings.map((w) => `<li>${sevBadge(w.severity)} ${esc(w.message)}</li>`).join("")}</ul></div>`;
    }
    const labels = res.monthly.map((m) => m.period);
    html += `<div class="two-col"><div class="card"><h3>Headcount</h3><p class="muted chart-sub">Month-end headcount in the scenario and if nothing changes, against the headcount demand requires.</p>${multiLine(labels, [
        { name: "Demand", color: SC_COLORS.required, dashed: true, values: res.monthly.map((m) => m.required_headcount) },
        { name: "Baseline", color: SC_COLORS.baseline, values: res.monthly.map((m) => m.baseline_headcount) },
        { name: "Scenario", color: SC_COLORS.scenario, values: res.monthly.map((m) => m.scenario_headcount) },
      ], { fmt: (v) => num(v), title: "Headcount: scenario vs baseline vs demand" })}</div>
      <div class="card"><h3>Monthly personnel cost</h3><p class="muted chart-sub">Payroll with employer contributions, the January review and payroll seasonality (bonus months); one-off costs excluded.</p>${multiLine(labels, [
        { name: "Baseline", color: SC_COLORS.baseline, values: res.monthly.map((m) => m.baseline_cost) },
        { name: "Scenario", color: SC_COLORS.scenario, values: res.monthly.map((m) => m.scenario_cost) },
      ], { fmt: money, title: "Monthly personnel cost: scenario vs baseline" })}</div></div>`;
    const ROWS = [["Headcount at the end", "headcount_end", num], ["Hires", "total_hires", num], ["Expected leavers", "expected_leavers", (v) => num(v, 1)],
      ["Personnel cost", "personnel_cost_total", money], ["Severance", "severance_cost_total", money], ["Recruitment cost", "recruitment_cost_total", money],
      ["Total cost", "total_cost", money], ["Capacity (hours)", "capacity_hours_total", num], ["Shortfall (FTE-months)", "shortfall_fte_months", (v) => num(v, 1)],
      ["Revenue at risk", "revenue_at_risk_total", money]];
    html += `<div class="two-col"><div class="card"><h3>Scenario vs baseline</h3><div class="table-wrap"><table><thead><tr><th>Over ${res.horizon_months} months</th><th>Baseline</th><th>Scenario</th><th>Change</th></tr></thead><tbody>${
      ROWS.map(([l, k, f]) => `<tr><td>${l}</td><td>${f(b[k])}</td><td>${f(s[k])}</td><td><strong>${signed(im[k], f)}</strong></td></tr>`).join("")}</tbody></table></div></div>
      <div class="card"><h3>By department</h3><div class="table-wrap"><table><thead><tr><th>Department</th><th>Now</th><th>End: baseline</th><th>End: scenario</th><th>Demand</th><th>Cost change</th></tr></thead><tbody>${
      res.by_department.map((d) => `<tr><td><strong>${esc(d.department_name)}</strong></td><td>${num(d.headcount_now)}</td><td>${num(d.baseline_headcount_end)}</td><td>${num(d.scenario_headcount_end)}</td><td>${num(d.required_headcount_end)}</td><td>${signed(d.personnel_cost_change)}</td></tr>`).join("")}</tbody></table></div>
      ${res.pay_equity ? `<h4>Pay equity</h4><p>${num(res.pay_equity.employees_raised)} employees raised to ${num(res.pay_equity.target_pct)}% of their department median, ${money(res.pay_equity.monthly_cost)} a month. The attrition model expects ${num(res.pay_equity.expected_leavers_avoided_6m, 1)} fewer voluntary leavers in six months.</p><p class="muted">${esc(res.pay_equity.method)}</p>` : ""}</div></div>`;
    html += `<div class="card"><h3>Save this scenario</h3><div class="row-gap"><input id="sc-name" placeholder="Scenario name" maxlength="120"><button class="btn btn-primary btn-sm" data-an="sc-save">Save</button></div></div>`;
    return html;
  }

  async function scenariosView() {
    if (!state.sc) state.sc = blankScenario();
    const [templates, saved] = await Promise.all([state.scTemplates || apiFetch(`${A}/scenarios/templates`), apiFetch(`${A}/scenarios`)]);
    state.scTemplates = templates;
    let html = `<div class="card"><h3>3.2.5 Scenario Analysis &amp; Decision Support</h3>
      <p class="muted chart-sub">Combine workforce changes, recruitment plans, restructuring and compensation, then compare the business impact with carrying on as now. Start from a template or add levers.</p>
      <div class="row-gap template-row">${templates.map((t) => `<button class="btn btn-outline btn-sm" data-an="sc-template" data-key="${esc(t.key)}" title="${esc(t.description)}">${esc(t.name)}</button>`).join("")}</div>
      ${scenarioEditor()}</div>`;
    if (state.scResult) html += scenarioResult(state.scResult);
    html += `<div class="card"><h3>Saved scenarios</h3>${saved.length ? `<p class="muted chart-sub">Tick 2-4 scenarios to compare them on today's data.</p><div class="table-wrap"><table><thead><tr><th></th><th>Scenario</th><th>Saved</th><th>Net impact when saved</th><th></th></tr></thead><tbody>${
      saved.map((x) => `<tr><td><input type="checkbox" data-sc-pick="${esc(x.id)}" ${(state.scPick || []).includes(x.id) ? "checked" : ""} aria-label="Compare ${esc(x.name)}"></td><td><strong>${esc(x.name)}</strong></td><td>${esc(x.created_at.slice(0, 16).replace("T", " "))} by ${esc(x.created_by)}</td>
        <td>${signed(x.saved_result.impact.net_financial_impact)}</td><td><button class="btn btn-outline btn-sm" data-an="sc-load" data-key="${esc(x.id)}">Open</button></td></tr>`).join("")}</tbody></table></div>
      <button class="btn btn-primary btn-sm" data-an="sc-compare">Compare selected</button>` : '<p class="muted">No saved scenarios yet.</p>'}</div>`;
    if (state.scCompare) {
      const c = state.scCompare;
      const cols = [["Net financial impact", (x) => signed(x.impact.net_financial_impact)], ["Total cost", (x) => money(x.scenario.total_cost)], ["Revenue at risk", (x) => money(x.scenario.revenue_at_risk_total)],
        ["Headcount at the end", (x) => num(x.scenario.headcount_end)], ["One-off costs", (x) => money(x.scenario.severance_cost_total + x.scenario.recruitment_cost_total)], ["Warnings", (x) => ["HIGH", "MEDIUM"].filter((l) => x.warnings[l]).map((l) => `${sevBadge(l)} ${x.warnings[l]}`).join(" ") || "–"]];
      html += `<div class="card" id="sc-compare"><h3>Comparison</h3><ul class="clean-list">${c.recommendation.notes.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>
        <div class="table-wrap"><table><thead><tr><th></th><th>Baseline</th>${c.scenarios.map((x) => `<th>${x.scenario_id === c.recommendation.best_scenario_id ? "✓ " : ""}${esc(x.name)}</th>`).join("")}</tr></thead><tbody>${
        cols.map(([l, f]) => `<tr><td>${l}</td><td>${l === "Net financial impact" ? "–" : l === "Warnings" ? "–" : l === "Total cost" ? money(c.baseline.total_cost) : l === "Revenue at risk" ? money(c.baseline.revenue_at_risk_total) : l === "Headcount at the end" ? num(c.baseline.headcount_end) : money(c.baseline.severance_cost_total + c.baseline.recruitment_cost_total)}</td>${c.scenarios.map((x) => `<td>${f(x)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>
        <p class="muted">${esc(c.disclaimer)}</p></div>`;
    }
    return html;
  }

  document.addEventListener("input", (e) => {
    const f = e.target.closest?.("[data-sc]");
    if (!f || !state.sc) return;
    const parts = f.dataset.sc.split(".");
    let v = f.value;
    if (f.dataset.type === "int") v = v === "" ? null : parseInt(v, 10);
    else if (f.dataset.type === "num") v = v === "" ? null : Number(v);
    else if (parts[0] === "horizon_months") v = Number(v);
    else if (v === "") v = null;
    let target = state.sc;
    parts.slice(0, -1).forEach((p) => { target = target[/^\d+$/.test(p) ? Number(p) : p]; });
    target[parts[parts.length - 1]] = v;
  });

  async function scenarioAction(b) {
    const a = b.dataset.an;
    if (a === "sc-add") {
      if (b.dataset.key === "pay_equity") state.sc.pay_equity = { target_pct: 90, department_id: null };
      else state.sc[b.dataset.key].push({ ...LEVERS[b.dataset.key].blank });
      return render();
    }
    if (a === "sc-remove") {
      const [list, i] = b.dataset.key.split(".");
      if (list === "pay_equity") state.sc.pay_equity = null; else state.sc[list].splice(Number(i), 1);
      return render();
    }
    if (a === "sc-clear") { state.sc = blankScenario(); state.scResult = null; return render(); }
    if (a === "sc-template") {
      const t = state.scTemplates.find((x) => x.key === b.dataset.key);
      state.sc = { ...blankScenario(), ...JSON.parse(JSON.stringify(t.request)) };
      state.scName = t.name;
    }
    if (a === "sc-load") {
      const saved = await apiFetch(`${A}/scenarios/${encodeURIComponent(b.dataset.key)}`);
      state.sc = { ...blankScenario(), ...saved.saved.request };
      state.scResult = saved; state.scName = saved.saved.name;
      await render();
      return;
    }
    if (a === "sc-template" || a === "sc-run") {
      b.disabled = true;
      try { state.scResult = await apiFetch(`${A}/scenarios/simulate`, { method: "POST", body: JSON.stringify(scenarioRequest()) }); }
      catch (err) { showToast(`Error: ${err.message}`); }
      await render();
      if (state.scName) { const n = document.getElementById("sc-name"); if (n) n.value = state.scName; }
      return;
    }
    if (a === "sc-save") {
      const name = document.getElementById("sc-name")?.value.trim();
      if (!name) { showToast("Give the scenario a name first."); return; }
      try { await apiFetch(`${A}/scenarios`, { method: "POST", body: JSON.stringify({ ...scenarioRequest(), name }) }); showToast(`Scenario "${name}" saved.`); }
      catch (err) { showToast(`Error: ${err.message}`); }
      return render();
    }
    if (a === "sc-compare") {
      const ids = [...document.querySelectorAll("[data-sc-pick]:checked")].map((x) => x.dataset.scPick);
      state.scPick = ids;
      if (ids.length < 2 || ids.length > 4) { showToast("Tick between 2 and 4 saved scenarios."); return; }
      try { state.scCompare = await apiFetch(`${A}/scenarios/compare`, { method: "POST", body: JSON.stringify({ scenario_ids: ids }) }); }
      catch (err) { showToast(`Error: ${err.message}`); return; }
      await render();
      document.getElementById("sc-compare")?.scrollIntoView({ behavior: "smooth" });
    }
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
    if (f.dataset.anFilter === "horizon") state.horizon = Number(f.value);
    if (f.dataset.anFilter === "riskLevel") state.riskLevel = f.value;
    if (f.dataset.anFilter === "riskDept") state.riskDept = f.value;
    if (f.dataset.anFilter === "skillDept") state.skillDept = f.value;
    if (f.dataset.anFilter === "skillRole") { state.skillRole = f.value; state.skillEmployee = ""; }
    render();
  });

  document.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-an]");
    if (!b || !document.getElementById("analytics-root")?.contains(b)) return;
    if (b.dataset.an === "section") { state.section = b.dataset.key; return render(); }
    if (b.dataset.an.startsWith("sc-")) return scenarioAction(b);
    if (b.dataset.an === "skill-profile") {
      state.skillEmployee = b.dataset.key;
      await render();
      if (state.skillEmployee) document.getElementById("skill-profile")?.scrollIntoView({ behavior: "smooth" });
      return;
    }
    if (b.dataset.an === "retrain") {
      b.disabled = true;
      try { const m = await apiFetch(`${A}/attrition/model/train`, { method: "POST" }); showToast(`Model retrained: out-of-time ROC AUC ${m.benchmark[m.deployed_algorithm].roc_auc}.`); }
      catch (err) { showToast(`Error: ${err.message}`); }
      return render();
    }
    if (b.dataset.an === "forecast" || b.dataset.an === "reset" || b.dataset.an === "save-plan") {
      state.overrides = {};
      if (b.dataset.an !== "reset") {
        document.querySelectorAll("[data-an-assume]").forEach((i) => { if (i.value !== "") state.overrides[i.dataset.anAssume] = Number(i.value); });
      }
      if (b.dataset.an === "save-plan") {
        const name = document.getElementById("plan-name")?.value.trim();
        if (!name) { showToast("Give the plan a name first."); return; }
        const body = { name, horizon_months: state.horizon, ...state.overrides };
        if (state.department) body.department_id = state.department;
        try { await apiFetch(`${A}/workforce-planning/plans`, { method: "POST", body: JSON.stringify(body) }); showToast(`Workforce plan "${name}" saved.`); }
        catch (err) { showToast(`Error: ${err.message}`); }
      }
      return render();
    }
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
