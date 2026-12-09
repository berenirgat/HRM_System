// Module 3 portal: People Analytics & Workforce Intelligence (3.2.1 Dashboard, 3.2.2 Workforce Planning, 3.2.3 Attrition).
// Self-contained like talent.js; relies on authState/apiFetch/showToast from app.js.
(function () {
  const A = "/api/analytics";
  const HR_ROLES = ["HR_ADMIN", "SYSTEM_ADMIN"];
  const FILTER_ROLES = ["HR_ADMIN", "SYSTEM_ADMIN", "PAYROLL_ADMIN"];
  let renderSeq = 0;
  const state = { section: "dashboard", months: 12, department: "", departments: null, horizon: 12, overrides: {} };
  const SECTIONS = [["dashboard", "3.2.1 HR Analytics Dashboard"], ["planning", "3.2.2 Workforce Planning"], ["attrition", "3.2.3 Attrition Risk"]];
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
    const tabs = `<div class="row-gap section-tabs">${SECTIONS.map(([key, label]) => `<button class="btn btn-sm ${key === state.section ? "btn-primary" : "btn-outline"}" data-an="section" data-key="${key}">${esc(label)}</button>`).join("")}</div>`;
    root.innerHTML = `${tabs}<div class="card"><p class="muted">Loading workforce indicators…</p></div>`;
    const seq = ++renderSeq; // a slower, older render must not overwrite the screen the user switched to
    let html;
    try {
      if (FILTER_ROLES.includes(role()) && !state.departments) state.departments = await apiFetch(`${A}/dashboard/departments`);
      if (state.section === "attrition") {
        if (!ATTRITION_ROLES.includes(role())) throw new Error("Attrition analytics are available to HR and managers.");
        html = tabs + await attritionView();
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
    render();
  });

  document.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-an]");
    if (!b || !document.getElementById("analytics-root")?.contains(b)) return;
    if (b.dataset.an === "section") { state.section = b.dataset.key; return render(); }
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
