(() => {
  const root = document.getElementById("ai-workflow-root");
  const base = "/api/ai-workflow";
  const get = (path) => apiFetch(base + path);
  const post = (path, body = {}) => apiFetch(base + path, { method: "POST", body: JSON.stringify(body) });

  function element(tag, content, className) {
    const node = document.createElement(tag);
    if (content != null) node.textContent = content;
    if (className) node.className = className;
    return node;
  }

  function action(label, handler) {
    const button = element("button", label, "btn btn-outline btn-sm");
    button.type = "button";
    button.addEventListener("click", async () => {
      button.disabled = true;
      try {
        await handler();
      } catch (error) {
        showToast(error.message);
      } finally {
        button.disabled = false;
      }
    });
    return button;
  }

  function render() {
    const { role, employee_id: employeeId } = authState.user;
    const hr = ["HR_ADMIN", "SYSTEM_ADMIN"].includes(role);
    const supervisor = hr || ["MANAGER", "PAYROLL_ADMIN"].includes(role);
    root.innerHTML = `
      <div class="card">
        <h3>HR Copilot</h3>
        <form id="ai-question" class="form-grid">
          <label>Ask about policies, leave, payroll, or benefits
            <input name="question" placeholder="How many days of leave do I have?" maxlength="500" required>
          </label>
          <button class="btn btn-primary">Ask Copilot</button>
        </form>
        <label id="ai-openai-option" class="hidden">
          <input type="checkbox" form="ai-question" name="use_openai">
          Send my question to OpenAI for interpretation. Leave personal details out.
        </label>
        <small id="ai-gemma-status" class="hidden">Gemma runs locally.</small>
        <p id="ai-answer" role="status"></p>
        <small id="ai-source"></small>
      </div>
      <div class="two-col">
        <div class="card">
          <h3>Workflows</h3>
          <div id="ai-workflow-actions"></div>
          <div id="ai-workflow-results" aria-live="polite"></div>
        </div>
        <div class="card">
          <h3>Decision Support</h3>
          <form id="ai-recommendation" class="form-grid">
            <label>Recommendation
              <select name="kind">
                <option value="development">Employee development</option>
                ${supervisor ? '<option value="workforce_allocation">Workforce allocation</option>' : ""}
                ${hr || role === "MANAGER" ? '<option value="recruitment">Recruitment review</option>' : ""}
                ${hr ? '<option value="talent_matching">Internal talent matching</option>' : ""}
              </select>
            </label>
            <label id="ai-target">Employee ID (optional)
              <input name="target_id" maxlength="64">
            </label>
            <button class="btn btn-primary">Get recommendations</button>
          </form>
          <div id="ai-recommendation-result" aria-live="polite"></div>
        </div>
      </div>
      <div class="two-col">
        <div class="card">
          <h3>Engagement Surveys</h3>
          ${hr ? `<form id="ai-survey" class="form-grid">
            <label>Survey title<input name="title" maxlength="120" required></label>
            <label>Question<input name="question" maxlength="500" required></label>
            <button class="btn btn-primary">Open survey</button>
          </form>` : ""}
          <div id="ai-surveys"></div>
        </div>
        ${employeeId ? `<div class="card">
          <h3>Peer Recognition</h3>
          <form id="ai-recognition" class="form-grid">
            <label>Coworker’s employee ID<input name="recipient_employee_id" maxlength="64" required></label>
            <label>Message<textarea name="message" maxlength="500" required></textarea></label>
            <button class="btn btn-primary">Send recognition</button>
          </form>
          <div id="ai-recognition-feed"></div>
        </div>` : ""}
      </div>`;

    const token = authState.token;
    const find = (id) => root.querySelector("#" + id);
    function bind(id, handler) {
      const form = find(id);
      form?.addEventListener("submit", async (event) => {
        event.preventDefault();
        const button = form.querySelector('button:not([type="button"])');
        button.disabled = true;
        try {
          await handler(Object.fromEntries(new FormData(form)), form);
        } catch (error) {
          if (authState.token === token) showToast(error.message);
        } finally {
          button.disabled = false;
        }
      });
    }

    const answerBox = find("ai-answer");
    const sourceBox = find("ai-source");
    const openaiOption = find("ai-openai-option");
    const gemmaStatus = find("ai-gemma-status");
    get("/copilot/settings").then(({ openai_enabled, gemma_enabled }) => {
      openaiOption.classList.toggle("hidden", !openai_enabled);
      gemmaStatus.classList.toggle("hidden", !gemma_enabled);
    }).catch(() => {});
    bind("ai-question", async (data) => {
      answerBox.textContent = "Looking up HR information…";
      sourceBox.textContent = "";
      let result;
      try {
        result = await post("/copilot", { question: data.question, use_openai: data.use_openai === "on" });
      } catch (error) {
        answerBox.textContent = "";
        throw error;
      }
      answerBox.textContent = result.answer;
      const modes = {
        openai: "Interpreted with OpenAI",
        gemma: "Answered by Gemma locally",
        gemma_intent: "Interpreted with Gemma locally",
        local: "Local question matching",
      };
      const mode = modes[result.mode];
      sourceBox.textContent = [result.source, mode].filter(Boolean).join(" · ");
    });

    const recommendationForm = find("ai-recommendation");
    const targetInput = recommendationForm.elements.target_id;
    const targetLabel = find("ai-target");
    const output = find("ai-recommendation-result");
    const targetLabels = {
      development: "Employee ID (optional)",
      workforce_allocation: "Department ID (optional)",
      recruitment: "Requisition ID",
      talent_matching: "Role ID",
    };
    if (!supervisor) targetLabel.classList.add("hidden");
    recommendationForm.elements.kind.addEventListener("change", () => {
      const kind = recommendationForm.elements.kind.value;
      targetLabel.firstChild.textContent = targetLabels[kind] + " ";
      targetInput.required = ["recruitment", "talent_matching"].includes(kind);
      targetInput.value = "";
      output.replaceChildren();
    });
    bind("ai-recommendation", async (data) => {
      output.replaceChildren();
      const result = await post("/recommendations", { kind: data.kind, target_id: data.target_id.trim() || null });
      const rows = result.recommendations;
      output.append(element("p", result.explanation), element("p", "Human review required."));
      if (Array.isArray(rows) && !rows.length) {
        output.append(element("p", "No recommendations available."));
      } else if (data.kind === "recruitment") {
        rows.forEach((row) => output.append(element("p", `${row.id} · ${row.screening_score} · ${row.screening_notes}`)));
      } else if (data.kind === "development") {
        rows.forEach((row) => output.append(element("p", `${row.title || row.name} · ${row.gap_points_closed} gap points addressed`)));
      } else if (data.kind === "talent_matching") {
        output.append(element("h4", rows.role.title));
        if (!rows.candidates.length) output.append(element("p", "No internal matches found."));
        rows.candidates.forEach((row) => {
          const gaps = row.gaps.map((gap) => gap.competency).join(", ");
          output.append(element("p", `${row.employee_id} · ${row.fit_pct}% fit · ${row.readiness.replaceAll("_", " ").toLowerCase()}`));
          if (gaps) output.append(element("small", `Competencies to develop: ${gaps}`));
        });
      } else {
        output.append(element("h4", rows.scope.department_name || "Organization-wide forecast"));
        const summary = rows.summary;
        output.append(element("p", `Over ${rows.horizon_months} months: ${summary.required_headcount_end} required staff, ${summary.status_quo_headcount_end} projected without hiring, ${summary.total_planned_hires} planned hires.`));
        rows.by_department.forEach((row) => {
          output.append(element("p", `${row.department_name} · ${row.total_planned_hires} planned hires`));
        });
      }
    });

    const workflowActions = find("ai-workflow-actions");
    const workflowResults = find("ai-workflow-results");
    async function listWorkflow(path, display, empty) {
      const rows = await get(path);
      workflowResults.replaceChildren();
      if (!rows.length) workflowResults.append(element("p", empty));
      rows.forEach(display);
    }
    const leaveQueue = () => listWorkflow("/workflows/leave", (row) => {
      const item = element("div", null, "card");
      item.append(element("p", `${row.employee_id} · ${row.leave_type} · ${row.start_date} to ${row.end_date} · ${row.days_requested} days · ${row.status}`));
      if (row.can_review) {
        for (const [label, decision] of [["Approve", "APPROVED"], ["Reject", "REJECTED"]]) {
          item.append(action(label, async () => {
            await post(`/workflows/leave/${row.id}/decision`, { decision });
            await leaveQueue();
          }));
        }
      }
      workflowResults.append(item);
    }, "No leave requests.");
    if (hr || employeeId) workflowActions.append(action("Leave requests", leaveQueue));
    if (employeeId) workflowActions.append(action("Request leave", () => {
      workflowResults.innerHTML = `<form id="ai-leave" class="form-grid">
        <label>Leave type<select name="leave_type">
          <option value="ANNUAL">Annual</option><option value="SICK">Sick</option><option value="UNPAID">Unpaid</option>
        </select></label>
        <label>From<input name="start_date" type="date" required></label>
        <label>To<input name="end_date" type="date" required></label>
        <label>Days requested<input name="days_requested" type="number" min="0.5" step="0.5" required></label>
        <button class="btn btn-primary">Submit leave request</button>
      </form>`;
      bind("ai-leave", async (data) => {
        await post("/workflows/leave", { ...data, days_requested: Number(data.days_requested) });
        await leaveQueue();
      });
    }));
    if (supervisor) {
      const onboarding = () => listWorkflow("/workflows/onboarding", (row) => {
        const card = element("div", null, "card");
        card.append(element("h4", row.subject_name), element("p", `Due ${row.target_date} · ${row.progress} tasks complete`));
        row.tasks.forEach((task) => {
          card.append(element("p", `${task.owner_department} · ${task.title} · ${task.status}`));
          if (task.status !== "DONE") card.append(action("Complete task", async () => {
            await post(`/workflows/onboarding/tasks/${task.id}/complete`);
            await onboarding();
          }));
        });
        workflowResults.append(card);
      }, "No onboarding cases.");
      workflowActions.append(action("Onboarding", onboarding));
    }
    if (hr || employeeId) {
      const labels = {
        CandidateHired: "Onboarding started",
        LeaveRequestSubmitted: "Leave request submitted",
        LeaveRequestApproved: "Leave request approved",
      };
      workflowActions.append(action("Notifications", () => listWorkflow("/workflows/notifications", (row) => {
        workflowResults.append(element("p", `${labels[row.type]} · ${new Date(row.occurred_at).toLocaleString()}`));
      }, "No workflow notifications.")));
    }
    if (employeeId) workflowActions.append(action("File a document", () => {
      workflowResults.innerHTML = `<form id="ai-document" class="form-grid">
        <label>Document title<input name="title" maxlength="120" required></label>
        <label>Storage reference<input name="storage_ref" maxlength="500" required></label>
        <label>Document type<select name="doc_type">
          <option value="">Auto-classify from title</option>
          <option>CONTRACT</option><option>CERTIFICATE</option><option>IDENTITY</option>
          <option>PAYROLL</option><option>OTHER</option>
        </select></label>
        <button class="btn btn-primary">File in Self-Service</button>
      </form>`;
      const form = find("ai-document");
      const preview = action("Suggest document type", async () => {
        const titleInput = form.elements.title;
        if (!titleInput.reportValidity()) return;
        const result = await post("/workflows/documents/classify", { title: titleInput.value });
        form.elements.doc_type.value = result.suggested_type;
      });
      form.querySelector("button").before(preview);
      bind("ai-document", async (data, form) => {
        await post("/workflows/documents", { ...data, doc_type: data.doc_type || null });
        form.reset();
        showToast("Document filed in Self-Service.");
      });
    }));

    const surveyList = find("ai-surveys");
    async function surveys() {
      const rows = await get("/engagement/surveys");
      surveyList.replaceChildren();
      if (!rows.length) surveyList.append(element("p", "No surveys available."));
      for (const row of rows) {
        const item = element("div", null, "card");
        item.append(element("h4", row.title), element("p", row.question));
        if (row.is_open && employeeId) {
          const form = element("form", null, "form-grid");
          form.id = `survey-${row.id}`;
          form.innerHTML = `<label>Rating (1–5)<input name="rating" type="number" min="1" max="5" required></label>
            <label>Optional feedback<textarea name="comment" maxlength="2000"></textarea></label>
            <button class="btn btn-primary">Submit response</button>`;
          item.append(form);
          surveyList.append(item);
          bind(form.id, async (data) => {
            await post(`/engagement/surveys/${row.id}/responses`, { ...data, rating: Number(data.rating) });
            form.replaceWith(element("p", "Response submitted."));
          });
        } else {
          surveyList.append(item);
        }
        if (hr && row.is_open) item.append(action("Close survey", async () => {
          await post(`/engagement/surveys/${row.id}/close`);
          await surveys();
        }));
        if (hr && !row.is_open) {
          const resultBox = element("p");
          item.append(action("View results", async () => {
            const result = await get(`/engagement/surveys/${row.id}/results`);
            const counts = result.sentiment_counts;
            resultBox.textContent = counts
              ? `${result.response_count} responses · Average rating ${result.average_rating}/5 · ${counts.positive} positive, ${counts.neutral} neutral, ${counts.negative} negative`
              : `Results require at least ${result.minimum_responses} responses.`;
          }), resultBox);
        }
      }
    }
    bind("ai-survey", async (data, form) => {
      await post("/engagement/surveys", data);
      form.reset();
      await surveys();
    });
    surveys().catch((error) => { surveyList.textContent = error.message; });

    const recognitionFeed = find("ai-recognition-feed");
    async function recognition() {
      const rows = await get("/engagement/recognition");
      recognitionFeed.replaceChildren();
      if (!rows.length) recognitionFeed.append(element("p", "No recognition messages."));
      rows.forEach((row) => {
        const label = row.sender === employeeId ? `To ${row.recipient}` : `From ${row.sender}`;
        recognitionFeed.append(element("p", `${label} · ${row.message}`));
      });
    }
    bind("ai-recognition", async (data, form) => {
      await post("/engagement/recognition", data);
      form.reset();
      await recognition();
    });
    if (recognitionFeed) recognition().catch((error) => { recognitionFeed.textContent = error.message; });
  }

  document.querySelector('[data-tab="ai-workflow"]').addEventListener("click", render);
  document.getElementById("logout-btn").addEventListener("click", () => {
    if (!root.closest(".tab-panel").classList.contains("hidden")) {
      document.querySelector('[data-tab="overview"]').click();
    }
    root.replaceChildren();
  });
})();
