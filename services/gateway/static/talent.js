// Module 2 portal: Talent Acquisition & Development (2.2.1 - 2.2.5).
// Self-contained so the Module 1 portal code (app.js) stays untouched; relies on authState/apiFetch/showToast from app.js.
(function () {
  const T = "/api/talent";
  const HR_ROLES = ["HR_ADMIN", "SYSTEM_ADMIN"];
  const SUP_ROLES = ["HR_ADMIN", "SYSTEM_ADMIN", "MANAGER"];
  const SECTIONS = [
    ["recruitment", "2.2.1 Recruitment (ATS)"],
    ["onboarding", "2.2.2 Onboarding & Offboarding"],
    ["performance", "2.2.3 Performance & Goals"],
    ["learning", "2.2.4 Learning & Development"],
    ["career", "2.2.5 Career & Succession"],
  ];
  const state = { section: "recruitment", requisitionId: null, interviewer: "emp-003", salary: 90000 };

  const role = () => authState.user.role;
  const isHr = () => HR_ROLES.includes(role());
  const isSup = () => SUP_ROLES.includes(role());
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const pill = (txt) => `<span class="role-pill">${esc(txt)}</span>`;
  const table = (heads, rows) =>
    `<div class="table-wrap"><table><thead><tr>${heads.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead><tbody>${rows.join("") || `<tr><td colspan="${heads.length}" class="muted">No records.</td></tr>`}</tbody></table></div>`;
  const btn = (act, label, data = {}, cls = "btn-primary") =>
    `<button class="btn ${cls} btn-sm" data-act="${act}" ${Object.entries(data).map(([k, v]) => `data-${k}="${esc(v)}"`).join(" ")}>${esc(label)}</button>`;
  const post = (path, body) => apiFetch(`${T}${path}`, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });

  async function safe(fn) {
    try { await fn(); } catch (err) { showToast(`Error: ${err.message}`); }
    await render();
  }

  // ------------------------------------------------------------------ 2.2.1
  async function recruitmentView() {
    const reqs = await apiFetch(`${T}/recruitment/requisitions${isHr() ? "?include_closed=true" : ""}`);
    let html = `<div class="card"><div class="card-header"><h3>Job Requisitions ${isHr() ? "" : "(Internal Job Board)"}</h3></div>` +
      table(["Title", "Position", "Headcount", "Skills", "Status", ""], reqs.map((r) => `<tr>
        <td><strong>${esc(r.title)}</strong></td><td>${esc(r.position_id)}</td><td>${r.hired_count}/${r.headcount}</td>
        <td>${esc(r.required_skills.join(", "))}</td><td>${pill(r.status)}</td>
        <td>${isSup() ? btn("pipeline", "Pipeline", { id: r.id }, "btn-outline") : ""}</td></tr>`)) + `</div>`;
    if (isHr()) {
      html += `<div class="card"><h3>Open a Requisition</h3><form id="req-form" class="form-grid">
        <input name="title" placeholder="Job title" required /><input name="position_id" placeholder="Core HR position id (e.g. pos-swe)" required />
        <input name="headcount" type="number" min="1" value="1" /><input name="skills" placeholder="Required skills, comma separated" />
        <button class="btn btn-primary" type="submit">Create Requisition</button></form></div>`;
    }
    if (state.requisitionId && isSup()) {
      const apps = await apiFetch(`${T}/recruitment/requisitions/${state.requisitionId}/applications`);
      html += `<div class="card"><div class="card-header"><h3>Application Pipeline</h3><div>` +
        (isHr() ? btn("screen", "Run CV Screening (async)", { id: state.requisitionId }) : "") + `</div></div>`;
      if (isHr()) {
        html += `<div class="form-grid"><label><span>Interviewer employee id</span><input id="iv-id" value="${esc(state.interviewer)}" /></label>
          <label><span>Offer salary (TRY)</span><input id="offer-salary" type="number" value="${esc(state.salary)}" /></label></div>`;
      }
      html += table(["Candidate", "Contact", "Stage", "Match", "Interviews", "Actions"], apps.map((a) => {
        const open = a.interviews.find((i) => i.status === "SCHEDULED");
        let actions = "";
        if (isHr() && ["APPLIED", "SCREENED", "INTERVIEW"].includes(a.stage)) actions += btn("interview", "Schedule interview", { id: a.id });
        if (open) actions += " " + btn("iv-feedback", "Record feedback (5/5)", { id: open.id }, "btn-outline");
        if (isHr() && a.stage === "INTERVIEW") actions += " " + btn("offer", "Make offer", { id: a.id });
        if (isHr() && a.stage === "OFFER") actions += " " + btn("hire", "Hire", { id: a.id });
        if (isHr() && !["HIRED", "REJECTED"].includes(a.stage)) actions += " " + btn("reject", "Reject", { id: a.id }, "btn-danger");
        return `<tr><td>${esc(a.candidate.first_name)} ${esc(a.candidate.last_name)}</td>
          <td>${esc(a.candidate.email)}<br><small class="muted">${esc(a.candidate.phone || "hidden (PRI-02)")}</small></td>
          <td>${pill(a.stage)}</td><td>${a.screening_score ?? "-"}<br><small class="muted">${esc(a.screening_notes || "")}</small></td>
          <td>${a.interviews.length}</td><td>${actions}</td></tr>`;
      })) + `</div>`;
    }
    return html;
  }

  // ------------------------------------------------------------------ 2.2.2
  async function onboardingView() {
    if (!["HR_ADMIN", "SYSTEM_ADMIN", "MANAGER", "PAYROLL_ADMIN"].includes(role())) {
      return `<div class="card"><p class="muted">Onboarding and offboarding checklists are visible to HR, managers and payroll.</p></div>`;
    }
    const cases = await apiFetch(`${T}/onboarding/cases`);
    let html = "";
    if (isHr()) {
      html += `<div class="card"><h3>Start Offboarding</h3><form id="off-form" class="form-grid">
        <input name="employee_id" placeholder="Employee id (e.g. emp-005)" required /><input name="last_working_date" type="date" required />
        <select name="reason"><option>RESIGNATION</option><option>TERMINATION</option><option>RETIREMENT</option></select>
        <button class="btn btn-primary" type="submit">Start Offboarding</button></form></div>`;
    }
    html += cases.map((c) => `<div class="card"><div class="card-header"><h3>${esc(c.case_type)} — ${esc(c.subject_name)}</h3>
      <div>${pill(c.status)} <span class="muted">${esc(c.progress)} tasks · target ${esc(c.target_date)}</span></div></div>` +
      table(["Task", "Owner", "Status", ""], c.tasks.map((t) => `<tr><td>${esc(t.title)}</td><td>${esc(t.owner_department)}</td><td>${pill(t.status)}</td>
        <td>${t.status === "PENDING" ? btn("task", "Complete", { id: t.id }, "btn-outline") : esc(t.completed_by || "")}</td></tr>`)) + `</div>`).join("");
    return html || `<div class="card"><p class="muted">No cases yet. Hiring a candidate opens an onboarding case automatically.</p></div>`;
  }

  // ------------------------------------------------------------------ 2.2.3
  async function performanceView() {
    const me = authState.user.employee_id || "";
    const [goals, cycles, evals] = await Promise.all([
      apiFetch(`${T}/performance/goals`), apiFetch(`${T}/performance/cycles`), apiFetch(`${T}/performance/evaluations`),
    ]);
    let html = `<div class="card"><h3>My KPIs &amp; OKRs</h3>` + table(["Type", "Goal", "Progress", "Status", "Update"], goals.map((g) => `<tr>
      <td>${esc(g.goal_type)}</td><td>${esc(g.title)}</td><td>${g.current_value}/${g.target_value} ${esc(g.unit)} (${g.progress_pct}%)</td><td>${pill(g.status)}</td>
      <td><input type="number" class="goal-input" data-id="${esc(g.id)}" value="${g.current_value}" style="width:90px" /> ${btn("goal", "Save", { id: g.id }, "btn-outline")}</td></tr>`)) +
      `<form id="goal-form" class="form-grid" style="margin-top:12px"><select name="goal_type"><option>OKR</option><option>KPI</option></select>
      <input name="title" placeholder="Goal title" required /><input name="target_value" type="number" step="any" placeholder="Target" required />
      <input name="unit" placeholder="Unit" value="%" /><button class="btn btn-primary" type="submit">Add Goal</button></form></div>`;
    html += `<div class="card"><h3>My Final Appraisals</h3>` + table(["Cycle", "Manager rating", "Overall (60% manager + 40% 360°)", "Status"],
      evals.map((e) => `<tr><td>${esc(e.cycle_id)}</td><td>${e.rating}</td><td><strong>${e.overall_rating ?? "-"}</strong></td><td>${pill(e.status)}</td></tr>`)) + `</div>`;
    html += `<div class="card"><h3>360° &amp; Continuous Feedback</h3><form id="fb-form" class="form-grid">
      <select name="cycle_id">${cycles.map((c) => `<option value="${esc(c.id)}">${esc(c.name)}</option>`).join("")}</select>
      <input name="employee_id" placeholder="Employee id" value="${esc(me)}" required />
      <select name="relationship_type"><option>PEER</option><option>SELF</option><option>DIRECT_REPORT</option></select>
      <input name="rating" type="number" min="1" max="5" value="4" required /><input name="comment" placeholder="Comment" />
      <button class="btn btn-primary" type="submit">Submit Feedback</button></form></div>`;
    if (isSup()) {
      html += `<div class="card"><h3>Manager Appraisal (direct reports; publishes PerformanceEvaluationCompleted)</h3><form id="eval-form" class="form-grid">
        <select name="cycle_id">${cycles.map((c) => `<option value="${esc(c.id)}">${esc(c.name)}</option>`).join("")}</select>
        <input name="employee_id" placeholder="Direct report id (e.g. emp-004)" required /><input name="rating" type="number" min="1" max="5" value="4" required />
        <input name="comments" placeholder="Comments" /><button class="btn btn-primary" type="submit">Submit &amp; Complete Appraisal</button></form></div>`;
    }
    return html;
  }

  // ------------------------------------------------------------------ 2.2.4
  async function learningView() {
    const me = authState.user.employee_id;
    const [programs, comps] = await Promise.all([apiFetch(`${T}/learning/programs`), apiFetch(`${T}/learning/competencies`)]);
    const compName = Object.fromEntries(comps.map((c) => [c.id, c.name]));
    let html = `<div class="card"><h3>Training Catalog</h3>` + table(["Program", "Category", "Hours", "Develops", "Certification", ""], programs.map((p) => `<tr>
      <td><strong>${esc(p.title)}</strong></td><td>${esc(p.category)}</td><td>${p.duration_hours}</td>
      <td>${esc(p.competency_ids.map((c) => compName[c] || c).join(", "))}</td><td>${esc(p.certification_name || "-")}</td>
      <td>${me ? btn("enroll", "Enroll me", { id: p.id }) : ""}</td></tr>`)) + `</div>`;
    if (me) {
      const [gaps, recs, enrolls, certs] = await Promise.all([
        apiFetch(`${T}/learning/skill-gaps/${me}`), apiFetch(`${T}/learning/recommendations/${me}`),
        apiFetch(`${T}/learning/enrollments/${me}`), apiFetch(`${T}/learning/certifications/${me}`),
      ]);
      html += `<div class="two-col"><div class="card"><h3>My Skill Gaps</h3>` + table(["Competency", "Current", "Target", "Gap"],
        gaps.map((g) => `<tr><td>${esc(g.competency)}</td><td>${g.current_level}</td><td>${g.target_level}</td><td><strong>${g.gap}</strong></td></tr>`)) + `</div>
        <div class="card"><h3>Recommended for Me</h3>` + table(["Program", "Gap points closed"], recs.map((r) => `<tr><td>${esc(r.title)}</td><td>${r.gap_points_closed}</td></tr>`)) + `</div></div>`;
      html += `<div class="two-col"><div class="card"><h3>My Enrollments</h3>` + table(["Program", "Status", "Score"],
        enrolls.map((e) => `<tr><td>${esc(e.program)}</td><td>${pill(e.status)}</td><td>${e.score ?? "-"}</td></tr>`)) + `</div>
        <div class="card"><h3>My Certifications</h3>` + table(["Certification", "Issued", "Expires"], certs.map((c) => `<tr><td>${esc(c.name)}</td><td>${esc(c.issued_at)}</td><td>${esc(c.expires_at || "-")}</td></tr>`)) + `</div></div>`;
    }
    if (isSup()) {
      html += `<div class="card"><h3>Assess Competency (direct reports)</h3><form id="assess-form" class="form-grid">
        <input name="employee_id" placeholder="Employee id" required />
        <select name="competency_id">${comps.map((c) => `<option value="${esc(c.id)}">${esc(c.name)}</option>`).join("")}</select>
        <input name="current_level" type="number" min="1" max="5" value="2" /><input name="target_level" type="number" min="1" max="5" value="4" />
        <button class="btn btn-primary" type="submit">Save Assessment</button></form>
        <form id="complete-form" class="form-grid" style="margin-top:12px"><input name="enrollment_id" placeholder="Enrollment id" required />
        <input name="score" type="number" min="0" max="100" value="85" /><button class="btn btn-outline" type="submit">Complete Training</button></form></div>`;
    }
    return html;
  }

  // ------------------------------------------------------------------ 2.2.5
  async function careerView() {
    const me = authState.user.employee_id;
    const [paths, mobility, positions] = await Promise.all([
      apiFetch(`${T}/career/paths`), apiFetch(`${T}/career/mobility`), apiFetch("/api/core-hr/org/positions"),
    ]);
    let html = `<div class="card"><h3>Career Paths</h3>` + table(["Path", "Steps", "My readiness for next step"], await Promise.all(paths.map(async (p) => {
      let ready = "-";
      if (me && p.steps.length > 1) {
        try { const r = await apiFetch(`${T}/career/paths/${p.id}/readiness/${me}?target_step=1`); ready = `${r.readiness_pct}% for ${esc(r.target_step)}`; } catch (e) { ready = "-"; }
      }
      return `<tr><td><strong>${esc(p.name)}</strong></td><td>${esc(p.steps.map((s) => s.title).join(" → "))}</td><td>${ready}</td></tr>`;
    }))) + `</div>`;
    html += `<div class="card"><h3>Internal Mobility</h3>` + table(["Employee", "Target position", "Status", ""], mobility.map((m) => `<tr>
      <td>${esc(m.employee_id)}</td><td>${esc(m.target_position_title)}</td><td>${pill(m.status)}</td>
      <td>${isHr() && m.status === "PENDING" ? btn("mob-yes", "Approve", { id: m.id }) + " " + btn("mob-no", "Reject", { id: m.id }, "btn-danger") : ""}</td></tr>`)) +
      `<form id="mob-form" class="form-grid" style="margin-top:12px"><select name="target_position_id">${positions.map((p) => `<option value="${esc(p.id)}">${esc(p.title)}</option>`).join("")}</select>
      <input name="reason" placeholder="Why this move?" /><button class="btn btn-primary" type="submit">Request Mobility</button></form></div>`;
    if (isHr()) {
      const [plans, hipos] = await Promise.all([apiFetch(`${T}/career/succession-plans`), apiFetch(`${T}/career/high-potentials`)]);
      html += `<div class="two-col"><div class="card"><h3>Succession Plans</h3>` + table(["Position", "Criticality", "Successors"], plans.map((p) => `<tr>
        <td>${esc(p.position_title)}</td><td>${pill(p.criticality)}</td><td>${esc(p.successors.map((s) => `${s.employee_id} (${s.readiness})`).join(", ") || "none")}</td></tr>`)) + `
        <form id="plan-form" class="form-grid" style="margin-top:12px"><select name="position_id">${positions.map((p) => `<option value="${esc(p.id)}">${esc(p.title)}</option>`).join("")}</select>
        <input name="incumbent_employee_id" placeholder="Incumbent id" /><button class="btn btn-primary" type="submit">Create Plan</button></form></div>
        <div class="card"><h3>High-Potential Employees</h3>` + table(["Employee", "Performance", "Potential"], hipos.map((h) => `<tr><td>${esc(h.employee_id)}</td><td>${h.performance_rating}</td><td>${h.potential_rating}</td></tr>`)) + `</div></div>`;
    }
    if (isSup()) {
      html += `<div class="card"><h3>Assess Potential</h3><form id="pot-form" class="form-grid"><input name="employee_id" placeholder="Direct report id" required />
        <input name="potential_rating" type="number" min="1" max="5" value="4" /><button class="btn btn-primary" type="submit">Save</button></form></div>`;
    }
    return html;
  }

  const VIEWS = { recruitment: recruitmentView, onboarding: onboardingView, performance: performanceView, learning: learningView, career: careerView };

  async function render() {
    const root = document.getElementById("talent-root");
    if (!root || !authState.user) return;
    const nav = `<div class="card"><div class="card-header"><div>${SECTIONS.map(([k, label]) =>
      btn("section", label, { key: k }, k === state.section ? "btn-primary" : "btn-outline")).join(" ")}</div></div></div>`;
    try {
      root.innerHTML = nav + (await VIEWS[state.section]());
    } catch (err) {
      root.innerHTML = nav + `<div class="alert alert-error">${esc(err.message)}</div>`;
    }
  }

  const form = (e) => Object.fromEntries(new FormData(e.target).entries());
  const num = (v) => Number(v);

  document.addEventListener("submit", (e) => {
    const id = e.target.id;
    const handlers = {
      "req-form": () => { const f = form(e); return post("/recruitment/requisitions", { title: f.title, position_id: f.position_id, headcount: num(f.headcount), required_skills: f.skills.split(",").map((s) => s.trim()).filter(Boolean) }); },
      "off-form": () => post("/onboarding/offboarding", form(e)),
      "goal-form": () => { const f = form(e); return post("/performance/goals", { goal_type: f.goal_type, title: f.title, target_value: num(f.target_value), unit: f.unit }); },
      "fb-form": () => { const f = form(e); return post("/performance/feedback", { ...f, rating: num(f.rating) }); },
      "eval-form": async () => { const f = form(e); const ev = await post("/performance/evaluations", { ...f, rating: num(f.rating) }); await post(`/performance/evaluations/${ev.id}/complete`); showToast("Appraisal completed; PerformanceEvaluationCompleted published."); },
      "assess-form": () => { const f = form(e); return post("/learning/assessments", { ...f, current_level: num(f.current_level), target_level: num(f.target_level) }); },
      "complete-form": () => { const f = form(e); return post(`/learning/enrollments/${f.enrollment_id}/complete`, { score: num(f.score) }); },
      "mob-form": () => post("/career/mobility", form(e)),
      "plan-form": () => { const f = form(e); return post("/career/succession-plans", { position_id: f.position_id, incumbent_employee_id: f.incumbent_employee_id || null }); },
      "pot-form": () => { const f = form(e); return post("/career/talent-profiles/potential", { employee_id: f.employee_id, potential_rating: num(f.potential_rating) }); },
    };
    if (handlers[id]) { e.preventDefault(); safe(handlers[id]); }
  });

  document.addEventListener("click", (e) => {
    const b = e.target.closest("[data-act]");
    if (!b || !document.getElementById("talent-root")?.contains(b)) return;
    const id = b.dataset.id;
    const act = b.dataset.act;
    const iv = () => document.getElementById("iv-id")?.value || state.interviewer;
    const salary = () => num(document.getElementById("offer-salary")?.value || state.salary);
    const actions = {
      section: async () => { state.section = b.dataset.key; },
      pipeline: async () => { state.requisitionId = id; },
      screen: async () => { const q = await post(`/recruitment/requisitions/${id}/screen`); const job = await apiFetch(`${T}/recruitment/jobs/${q.job_id}`); showToast(`CV screening ${job.status}: ${JSON.stringify(job.result)}`); },
      interview: async () => { state.interviewer = iv(); await post(`/recruitment/applications/${id}/interviews`, { interviewer_employee_id: state.interviewer, scheduled_at: "2026-12-15T10:00" }); },
      "iv-feedback": async () => apiFetch(`${T}/recruitment/interviews/${id}/feedback`, { method: "PATCH", body: JSON.stringify({ score: 5, feedback: "Strong interview" }) }),
      offer: async () => { state.salary = salary(); await post(`/recruitment/applications/${id}/offer`, { offered_salary: state.salary }); },
      hire: async () => { const r = await post(`/recruitment/applications/${id}/decision`, { decision: "HIRE" }); showToast(`Hired — CandidateHired published, onboarding case ${r.onboarding_case_id.slice(0, 8)} opened.`); },
      reject: async () => post(`/recruitment/applications/${id}/decision`, { decision: "REJECT", reason: "Not selected" }),
      task: async () => post(`/onboarding/tasks/${id}/complete`),
      goal: async () => { const v = document.querySelector(`.goal-input[data-id="${id}"]`).value; await apiFetch(`${T}/performance/goals/${id}/progress`, { method: "PATCH", body: JSON.stringify({ current_value: num(v) }) }); },
      enroll: async () => post("/learning/enrollments", { program_id: id }),
      "mob-yes": async () => post(`/career/mobility/${id}/decision`, { approve: true }),
      "mob-no": async () => post(`/career/mobility/${id}/decision`, { approve: false }),
    };
    if (actions[act]) safe(actions[act]);
  });

  // Wire the sidebar tab (added in index.html) without touching app.js
  document.querySelectorAll('.nav-item[data-tab="talent"]').forEach((navBtn) => navBtn.addEventListener("click", render));
  window.renderTalentPortal = render;
})();
