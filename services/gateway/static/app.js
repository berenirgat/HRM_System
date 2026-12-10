let authState = { token: null, user: null, challengeToken: null };
let selectedEmployeeId = null;

function showToast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  setTimeout(() => el.classList.add("hidden"), 3200);
}

function toggleEl(id) {
  document.getElementById(id).classList.toggle("hidden");
}

async function apiFetch(path, options = {}) {
  const headers = { "Content-Type": "application/json", ...(options.headers || {}) };
  if (authState.token) headers["Authorization"] = `Bearer ${authState.token}`;
  const resp = await fetch(path, { ...options, headers });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
  return data;
}

// Demo account quick-fill buttons
document.querySelectorAll(".btn-chip").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.getElementById("login-username").value = btn.dataset.user;
    document.getElementById("login-password").value = btn.dataset.pass;
  });
});

document.getElementById("login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const errBox = document.getElementById("login-error");
  errBox.classList.add("hidden");
  try {
    const res = await apiFetch("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({
        username: document.getElementById("login-username").value.trim(),
        password: document.getElementById("login-password").value,
      }),
    });
    if (res.mfa_required) {
      authState.challengeToken = res.mfa_challenge_token;
      document.getElementById("mfa-box").classList.remove("hidden");
      const hintEl = document.getElementById("mfa-hint");
      if (res.prototype_totp_hint) {
        hintEl.textContent = `Prototype TOTP Code Hint: ${res.prototype_totp_hint}`;
        hintEl.classList.remove("hidden");
        document.getElementById("mfa-code").value = res.prototype_totp_hint;
      }
      return;
    }
    completeLogin(res.access_token, res.user);
  } catch (err) {
    errBox.textContent = err.message;
    errBox.classList.remove("hidden");
  }
});

document.getElementById("mfa-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const errBox = document.getElementById("login-error");
  errBox.classList.add("hidden");
  try {
    const res = await apiFetch("/api/auth/mfa/verify", {
      method: "POST",
      body: JSON.stringify({
        mfa_challenge_token: authState.challengeToken,
        totp_code: document.getElementById("mfa-code").value.trim(),
      }),
    });
    completeLogin(res.access_token, res.user);
  } catch (err) {
    errBox.textContent = err.message;
    errBox.classList.remove("hidden");
  }
});

function completeLogin(token, user) {
  authState = { token, user, challengeToken: null };
  document.getElementById("login-screen").classList.add("hidden");
  document.getElementById("app-shell").classList.remove("hidden");
  document.getElementById("current-user-name").textContent = user.username;
  document.getElementById("current-user-role").textContent = user.role;
  const avatarEl = document.getElementById("current-user-avatar");
  if (avatarEl) avatarEl.textContent = (user.username || "U")[0].toUpperCase();

  const isPrivileged = ["HR_ADMIN", "PAYROLL_ADMIN", "SYSTEM_ADMIN"].includes(user.role);
  document.getElementById("nav-payroll").classList.toggle("hidden", !isPrivileged);
  document.getElementById("nav-ops").classList.toggle("hidden", !isPrivileged);
  document.getElementById("btn-show-add-emp").classList.toggle("hidden", !["HR_ADMIN", "SYSTEM_ADMIN"].includes(user.role));

  loadAllData();
}

document.getElementById("logout-btn").addEventListener("click", () => {
  authState = { token: null, user: null, challengeToken: null };
  document.getElementById("mfa-box").classList.add("hidden");
  document.getElementById("app-shell").classList.add("hidden");
  document.getElementById("login-screen").classList.remove("hidden");
});

document.querySelectorAll(".nav-item").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".nav-item").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    const tab = btn.dataset.tab;
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.add("hidden"));
    document.getElementById(`tab-${tab}`).classList.remove("hidden");
    document.getElementById("page-title").textContent = btn.textContent.trim();
  });
});

async function loadAllData() {
  try {
    const [employees, depts, positions, tree, leaves, attendance, ess] = await Promise.all([
      apiFetch("/api/core-hr/employees"),
      apiFetch("/api/core-hr/org/departments"),
      apiFetch("/api/core-hr/org/positions"),
      apiFetch("/api/core-hr/org/tree"),
      apiFetch("/api/core-hr/leave/requests"),
      apiFetch("/api/core-hr/attendance"),
      apiFetch("/api/core-hr/ess/me"),
    ]);

    renderOverview(employees, depts, leaves);
    renderEmployees(employees, depts, positions);
    renderOrganization(tree, positions);
    renderAttendanceAndLeave(attendance, leaves);
    renderEss(ess);

    if (["HR_ADMIN", "PAYROLL_ADMIN", "SYSTEM_ADMIN"].includes(authState.user.role)) {
      await loadPayrollAndOps();
    }
    if (["MANAGER", "HR_ADMIN", "SYSTEM_ADMIN"].includes(authState.user.role)) {
      const team = await apiFetch("/api/core-hr/ess/team");
      document.getElementById("ess-team-card").classList.remove("hidden");
      document.getElementById("ess-team-json").textContent = JSON.stringify(team, null, 2);
    }
  } catch (err) {
    showToast(`Error: ${err.message}`);
  }
}

function renderOverview(employees, depts, leaves) {
  const pending = leaves.filter((l) => l.status === "PENDING").length;
  document.getElementById("overview-kpis").innerHTML = `
    <div class="kpi-card"><div class="kpi-label">Visible Employees</div><div class="kpi-value">${employees.length}</div></div>
    <div class="kpi-card"><div class="kpi-label">Departments</div><div class="kpi-value">${depts.length}</div></div>
    <div class="kpi-card"><div class="kpi-label">Pending Leave Requests</div><div class="kpi-value">${pending}</div></div>
    <div class="kpi-card"><div class="kpi-label">Active Role</div><div class="kpi-value" style="font-size:1.1rem;">${authState.user.role}</div></div>
  `;
}

function renderEmployees(employees, depts, positions) {
  document.getElementById("emp-dept-select").innerHTML = depts.map((d) => `<option value="${d.id}">${d.name}</option>`).join("");
  document.getElementById("emp-pos-select").innerHTML = positions.map((p) => `<option value="${p.id}">${p.title} (${p.filled_count}/${p.headcount_limit})</option>`).join("");

  document.getElementById("employees-tbody").innerHTML = employees.map((e) => {
    const pii = e.iban ? `${e.national_id || "-"} / ${e.iban}` : `${e.national_id_masked || "-"} / ${e.iban_masked || "-"}`;
    return `<tr>
      <td>${e.employee_number}</td>
      <td><strong>${e.first_name} ${e.last_name}</strong><br><small class="muted">${e.email}</small></td>
      <td>${e.department_name || "-"}</td>
      <td>${e.position_title || "-"}</td>
      <td>${e.work_arrangement}</td>
      <td><code>${pii}</code></td>
      <td><button class="btn btn-outline btn-sm" onclick="inspectEmployee('${e.id}')">Inspect</button></td>
    </tr>`;
  }).join("");
}

async function inspectEmployee(id) {
  selectedEmployeeId = id;
  const detail = await apiFetch(`/api/core-hr/employees/${id}`);
  document.getElementById("employee-detail-card").classList.remove("hidden");
  document.getElementById("detail-emp-title").textContent = `${detail.first_name} ${detail.last_name} (${detail.employee_number})`;
  document.getElementById("employee-detail-json").textContent = JSON.stringify(detail, null, 2);
}

async function createEmployee(e) {
  e.preventDefault();
  const fd = new FormData(e.target);
  const body = Object.fromEntries(fd.entries());
  body.base_salary = Number(body.base_salary);
  try {
    await apiFetch("/api/core-hr/employees", { method: "POST", body: JSON.stringify(body) });
    showToast("Employee onboarded & EmployeeCreated event emitted.");
    e.target.reset();
    e.target.classList.add("hidden");
    loadAllData();
  } catch (err) {
    showToast(err.message);
  }
}

async function exportDsar() {
  if (!selectedEmployeeId) return;
  const res = await apiFetch(`/api/core-hr/employees/${selectedEmployeeId}/dsar-export`);
  document.getElementById("employee-detail-json").textContent = JSON.stringify(res, null, 2);
  showToast("DSAR personal data export generated (PRI-05).");
}

async function anonymizeSelected() {
  if (!selectedEmployeeId) return;
  try {
    await apiFetch(`/api/core-hr/employees/${selectedEmployeeId}/anonymize`, { method: "POST" });
    showToast("Employee PII anonymized (statutory payroll ledger preserved).");
    loadAllData();
  } catch (err) {
    showToast(err.message);
  }
}

function renderTreeNode(node) {
  const childrenHtml = (node.children || []).map(renderTreeNode).join("");
  return `<div class="tree-node">
    <strong>${node.code} &mdash; ${node.name}</strong> <span class="muted">(${node.headcount} active, ${node.cost_center})</span>
    ${childrenHtml}
  </div>`;
}

function renderOrganization(tree, positions) {
  document.getElementById("org-tree-view").innerHTML = tree.map(renderTreeNode).join("");
  document.getElementById("positions-tbody").innerHTML = positions.map((p) => `
    <tr>
      <td>${p.code}</td>
      <td>${p.title} (${p.grade})</td>
      <td>${p.department_name || "-"}</td>
      <td>${p.filled_count} / ${p.headcount_limit}</td>
    </tr>
  `).join("");
}

function renderAttendanceAndLeave(attendance, leaves) {
  const canDecide = ["HR_ADMIN", "MANAGER", "SYSTEM_ADMIN"].includes(authState.user.role);
  document.getElementById("leave-tbody").innerHTML = leaves.map((l) => `
    <tr>
      <td>${l.employee_id}</td>
      <td>${l.leave_type}</td>
      <td>${l.start_date} &rarr; ${l.end_date}</td>
      <td>${l.days_requested}</td>
      <td><strong>${l.status}</strong></td>
      <td>${canDecide && l.status === "PENDING"
        ? `<button class="btn btn-primary btn-sm" onclick="decideLeave('${l.id}','APPROVED')">Approve</button>
           <button class="btn btn-danger btn-sm" onclick="decideLeave('${l.id}','REJECTED')">Reject</button>`
        : (l.reviewed_by || "-")}</td>
    </tr>
  `).join("");

  document.getElementById("attendance-tbody").innerHTML = attendance.map((a) => `
    <tr>
      <td>${a.employee_id}</td><td>${a.work_date}</td><td>${a.work_mode}</td>
      <td>${a.hours_worked}h</td><td>${a.overtime_hours}h</td><td>${a.status}</td>
    </tr>
  `).join("");
}

async function clockIn() {
  try {
    await apiFetch("/api/core-hr/attendance/clock-in", {
      method: "POST",
      body: JSON.stringify({
        employee_id: authState.user.employee_id,
        work_mode: document.getElementById("quick-work-mode").value,
      }),
    });
    showToast("Clocked in successfully.");
    loadAllData();
  } catch (err) {
    showToast(err.message);
  }
}

async function clockOut() {
  try {
    await apiFetch("/api/core-hr/attendance/clock-out", {
      method: "POST",
      body: JSON.stringify({ employee_id: authState.user.employee_id, hours_override: 8.5 }),
    });
    showToast("Clocked out (0.5h overtime recorded).");
    loadAllData();
  } catch (err) {
    showToast(err.message);
  }
}

async function submitLeave(e) {
  e.preventDefault();
  try {
    await apiFetch("/api/core-hr/ess/me/leave-requests", {
      method: "POST",
      body: JSON.stringify({
        leave_type: document.getElementById("leave-type").value,
        start_date: document.getElementById("leave-start").value,
        end_date: document.getElementById("leave-end").value,
        days_requested: Number(document.getElementById("leave-days").value),
        reason: document.getElementById("leave-reason").value,
      }),
    });
    showToast("Leave request submitted & LeaveRequestSubmitted event published.");
    loadAllData();
  } catch (err) {
    showToast(err.message);
  }
}

async function decideLeave(id, decision) {
  try {
    await apiFetch(`/api/core-hr/leave/requests/${id}/decision`, {
      method: "POST",
      body: JSON.stringify({ decision }),
    });
    showToast(`Leave request ${decision}.`);
    loadAllData();
  } catch (err) {
    showToast(err.message);
  }
}

async function loadPayrollAndOps() {
  const [plans, runs, ops] = await Promise.all([
    apiFetch("/api/core-hr/payroll/benefits"),
    apiFetch("/api/core-hr/payroll/runs"),
    apiFetch("/api/core-hr/ops/observability"),
  ]);
  document.getElementById("benefits-list").innerHTML = plans.map((p) =>
    `<li><strong>${p.name}</strong> (${p.category}) — Employer: ${p.monthly_employer_contribution} TRY, Employee: ${p.monthly_employee_deduction} TRY</li>`
  ).join("");
  document.getElementById("payroll-runs-tbody").innerHTML = runs.map((r) => `
    <tr>
      <td>${r.period}</td><td><strong>${r.status}</strong></td><td>${r.employee_count}</td>
      <td>${r.total_gross}</td><td>${r.total_net}</td>
      <td><small>${r.bank_ref || "-"} / ${r.sgk_ref || "-"}</small></td>
    </tr>
  `).join("");
  document.getElementById("audit-chain-badge").textContent = `Hash Chain Integrity Verified: ${ops.audit_chain_valid}`;
  document.getElementById("ops-audit-json").textContent = JSON.stringify(ops.recent_audit, null, 2);
  document.getElementById("ops-events-json").textContent = JSON.stringify({
    events: ops.recent_events,
    cache_stats: ops.cache_stats,
    adapters: ops.adapters,
  }, null, 2);
}

async function triggerPayrollRun(e) {
  e.preventDefault();
  try {
    const queued = await apiFetch("/api/core-hr/payroll/runs", {
      method: "POST",
      body: JSON.stringify({ period: document.getElementById("payroll-period").value, bonuses: {} }),
    });
    document.getElementById("payroll-job-status").textContent = `Queued job ${queued.job_id} (HTTP 202 Accepted)...`;
    setTimeout(async () => {
      const job = await apiFetch(`/api/core-hr/payroll/jobs/${queued.job_id}`);
      document.getElementById("payroll-job-status").textContent = `Job ${job.job_id}: ${job.status}`;
      showToast("Async payroll batch completed!");
      loadAllData();
    }, 350);
  } catch (err) {
    showToast(err.message);
  }
}

function renderEss(ess) {
  document.getElementById("ess-phone").value = ess.profile.phone || "";
  document.getElementById("ess-emergency").value = ess.profile.emergency_contact || "";
  document.getElementById("ess-arrangement").value = ess.profile.work_arrangement || "HYBRID";
  document.getElementById("ess-balances").innerHTML = ess.leave_balances.map((b) =>
    `<div><strong>${b.leave_type}:</strong> ${b.remaining_days} / ${b.total_days} days remaining</div>`
  ).join("");
  document.getElementById("ess-payslips-tbody").innerHTML = ess.payslips.map((s) => `
    <tr><td>${s.period}</td><td>${s.gross_salary}</td><td>${s.income_tax}</td><td>${s.sgk_employee}</td><td><strong>${s.net_salary}</strong></td></tr>
  `).join("");
}

async function updateMyEss(e) {
  e.preventDefault();
  try {
    await apiFetch("/api/core-hr/ess/me", {
      method: "PATCH",
      body: JSON.stringify({
        phone: document.getElementById("ess-phone").value,
        emergency_contact: document.getElementById("ess-emergency").value,
        work_arrangement: document.getElementById("ess-arrangement").value,
      }),
    });
    showToast("Self-service profile updated.");
    loadAllData();
  } catch (err) {
    showToast(err.message);
  }
}

