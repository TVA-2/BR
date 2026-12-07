/* ============================================================
   BriefReady frontend — vanilla JS
   Routes (backend/main.py):
     POST /projects                       { prompt }
     GET  /projects/{id}
     POST /projects/{id}/answers          Decision
     GET  /projects/{id}/brief            ProjectBrief
     PUT  /projects/{id}/brief/edit       { markdown, revision }
     GET  /projects/{id}/brief/markdown
   ============================================================ */

// -------- theme ------------------------------------------------
const THEME_KEY = "briefready-theme";

function applyTheme(t) {
  document.documentElement.setAttribute("data-theme", t);
  try { localStorage.setItem(THEME_KEY, t); } catch (_) {}
}

function initTheme() {
  let stored = null;
  try { stored = localStorage.getItem(THEME_KEY); } catch (_) {}
  const prefersDark = window.matchMedia?.("(prefers-color-scheme: dark)").matches;
  applyTheme(stored || (prefersDark ? "dark" : "light"));

  const btn = document.getElementById("theme-toggle");
  if (btn) {
    btn.addEventListener("click", () => {
      const cur = document.documentElement.getAttribute("data-theme");
      applyTheme(cur === "dark" ? "light" : "dark");
    });
  }
}

// -------- state ------------------------------------------------
let currentProject = null;
let currentBrief = null;
let activeFilter = "all";
let selections = {};

const DEMO_PROMPT =
  "Build a bakery website with online cake ordering. We might offer home delivery or pickup. " +
  "Orders need a confirmation workflow. The launch date is not decided.";

function $(id) { return document.getElementById(id); }

function showError(msg) {
  const el = $("error-msg");
  if (!el) return;
  el.textContent = msg;
  el.classList.remove("hidden");
}
function clearError() {
  const el = $("error-msg");
  if (el) el.classList.add("hidden");
}

async function api(path, { method = "GET", body } = {}) {
  const res = await fetch(path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  const text = await res.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch (_) {}
  if (!res.ok) {
    const msg = (data && (data.detail || data.message)) || `Request failed (${res.status})`;
    throw new Error(msg);
  }
  return data;
}

function el(tag, attrs = {}, children = []) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null) continue;
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else if (k === "html") node.innerHTML = v;
    else if (k.startsWith("on") && typeof v === "function") {
      node.addEventListener(k.slice(2), v);
    } else {
      node.setAttribute(k, v);
    }
  }
  for (const c of children) if (c) node.appendChild(c);
  return node;
}

// -------- health ----------------------------------------------
async function checkHealth() {
  try {
    const data = await api("/health");
    const hint = $("mode-hint");
    if (!hint) return;
    hint.textContent =
      data.mode === "mock"
        ? "Offline demo — only the bakery fixture prompt works in mock mode."
        : "Live mode — Gemini is active.";
  } catch (_) { /* best-effort */ }
}

// -------- analyze ---------------------------------------------
function loadDemo() {
  const input = $("client-input");
  if (input) input.value = DEMO_PROMPT;
}

async function analyzeRequest() {
  clearError();
  const input = $("client-input");
  const prompt = input ? input.value.trim() : "";
  if (!prompt) { showError("Paste a client request first."); return; }

  const btn = $("analyze-btn");
  const original = btn.textContent;
  btn.disabled = true;
  btn.textContent = "Analyzing…";

  try {
    const state = await api("/projects", { method: "POST", body: { prompt } });
    currentProject = state;
    currentBrief = null;
    selections = {};
    activeFilter = "all";
    document.querySelectorAll(".filter-btn").forEach(b => {
      b.classList.toggle("active", b.dataset.filter === "all");
    });
    renderAll();
    await loadBrief();
  } catch (err) {
    showError(err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = original;
  }
}

// -------- load by id ------------------------------------------
async function loadProjectById() {
  const input = $("project-id-input");
  const id = input ? input.value.trim() : "";
  if (!id) return;
  clearError();
  try {
    currentProject = await api(`/projects/${encodeURIComponent(id)}`);
    currentBrief = null;
    selections = {};
    renderAll();
    await loadBrief();
  } catch (err) {
    showError(err.message);
  }
}

// -------- rendering -------------------------------------------
function renderAll() {
  if (!currentProject) return;
  renderCounts();
  renderRequirements();
  renderQuestions();
}

function renderCounts() {
  const reqs = currentProject.requirements || [];
  const set = (id, v) => { const n = $(id); if (n) n.textContent = v; };
  set("count-all", reqs.length);
  set("count-confirmed", reqs.filter(r => r.status === "confirmed").length);
  set("count-unclear", reqs.filter(r => r.status === "unclear").length);
  set("count-missing", reqs.filter(r => r.status === "missing").length);
}

function setFilter(f) {
  activeFilter = f;
  document.querySelectorAll(".filter-btn").forEach(btn => {
    btn.classList.toggle("active", btn.dataset.filter === f);
  });
  renderRequirements();
}

function renderRequirements() {
  const list = $("requirements-list");
  if (!list) return;
  const reqs = currentProject.requirements || [];
  const filtered = activeFilter === "all"
    ? reqs
    : reqs.filter(r => r.status === activeFilter);

  list.innerHTML = "";
  if (filtered.length === 0) {
    list.appendChild(el("div", { class: "empty-state", text: "No requirements in this category." }));
    return;
  }

  const notApplicable = new Set(
    (currentBrief && currentBrief.not_applicable_requirement_ids) || []
  );

  for (const r of filtered) {
    const badges = el("div", { class: "req-badges" }, [
      el("span", { class: `pill status-${r.status}`, text: r.status }),
      r.polarity && r.polarity !== "undecided"
        ? el("span", { class: `pill polarity-${r.polarity}`, text: r.polarity })
        : null,
      notApplicable.has(r.id)
        ? el("span", { class: "pill not-applicable", text: "n/a" })
        : null,
    ]);

    const top = el("div", { class: "req-top" }, [
      el("span", { class: "req-id", text: r.id }),
      badges,
    ]);

    const children = [top, el("div", { class: "req-desc", text: r.description })];

    if (r.original_evidence && r.original_evidence !== r.evidence) {
      children.push(el("div", { class: "req-evidence" }, [
        el("strong", { text: "Original" }),
        document.createTextNode(" " + r.original_evidence),
      ]));
    }
    if (r.evidence) {
      children.push(el("div", { class: "req-evidence" }, [
        el("strong", { text: "Evidence" }),
        document.createTextNode(" " + r.evidence),
      ]));
    }
    if (Array.isArray(r.unresolved) && r.unresolved.length) {
      children.push(el("div", {
        class: "req-sub",
        text: "Unresolved: " + r.unresolved.join(" · "),
      }));
    }
    if (r.decision_id) {
      children.push(el("div", { class: "req-sub", text: "Decision: " + r.decision_id }));
    }

    list.appendChild(el("div", { class: "req-row" }, children));
  }
}

function renderQuestions() {
  const list = $("questions-list");
  if (!list) return;
  list.innerHTML = "";

  const qs = (currentProject.questions || []).filter(
    q => q.status === "open" || q.status === "deferred"
  );

  if (qs.length === 0) {
    list.appendChild(el("div", { class: "empty-state small", text: "No open questions." }));
    return;
  }

  for (const q of qs) {
    list.appendChild(renderQuestionCard(q));
  }
}

function renderQuestionCard(q) {
  const kindBadge = el("span", { class: "question-meta", text: (q.kind || "").toUpperCase() });
  const priority = el("span", {
    class: "question-meta",
    text: `PRIORITY ${Number(q.priority || 0).toFixed(1)}`,
  });
  const statusBadge = el("span", {
    class: "question-meta",
    text: (q.status || "").toUpperCase(),
  });

  const top = el("div", { class: "question-top" }, [
    el("div", { class: "question-text", text: q.text }),
    el("div", { class: "req-badges" }, [kindBadge, statusBadge, priority]),
  ]);

  const children = [top];

  if (q.why) children.push(el("div", { class: "question-why", text: q.why }));

  if (q.requirement_ids && q.requirement_ids.length) {
    children.push(el("div", {
      class: "question-meta",
      text: "TARGETS " + q.requirement_ids.join(", "),
    }));
  }

  if (q.answer_type === "choice" || q.answer_type === "multi_choice") {
    const options = (q.options || []).filter(o => o.id !== "defer");
    const optsRow = el("div", { class: "question-options" });
    for (const o of options) {
      const isSel = q.answer_type === "choice"
        ? selections[q.id] === o.id
        : Array.isArray(selections[q.id]) && selections[q.id].includes(o.id);
      optsRow.appendChild(el("button", {
        class: "option-btn" + (isSel ? " selected" : ""),
        text: o.label,
        onclick: () => {
          if (q.answer_type === "choice") {
            selections[q.id] = o.id;
          } else {
            const cur = new Set(selections[q.id] || []);
            cur.has(o.id) ? cur.delete(o.id) : cur.add(o.id);
            selections[q.id] = Array.from(cur);
          }
          renderQuestions();
        },
      }));
    }
    if (optsRow.children.length) children.push(optsRow);
  } else if (q.answer_type === "text") {
    children.push(el("div", { class: "question-answer-row" }, [
      el("input", {
        type: "text",
        placeholder: "Type your answer",
        value: selections[q.id] || "",
        oninput: (e) => { selections[q.id] = e.target.value; },
      }),
    ]));
  } else if (q.answer_type === "number") {
    children.push(el("div", { class: "question-answer-row" }, [
      el("input", {
        type: "number",
        value: selections[q.id] == null ? "" : selections[q.id],
        oninput: (e) => {
          selections[q.id] = e.target.value === "" ? "" : Number(e.target.value);
        },
      }),
    ]));
  } else if (q.answer_type === "date") {
    children.push(el("div", { class: "question-answer-row" }, [
      el("input", {
        type: "date",
        value: selections[q.id] || "",
        oninput: (e) => { selections[q.id] = e.target.value; },
      }),
    ]));
  } else if (q.answer_type === "boolean") {
    const select = el("select", {
      onchange: (e) => {
        selections[q.id] = e.target.value === "" ? "" : e.target.value === "true";
      },
    }, [
      el("option", { value: "", text: "Choose…" }),
      el("option", { value: "true", text: "Yes" }),
      el("option", { value: "false", text: "No" }),
    ]);
    if (selections[q.id] === true) select.value = "true";
    else if (selections[q.id] === false) select.value = "false";
    children.push(el("div", { class: "question-answer-row" }, [select]));
  }

  children.push(el("div", { class: "brief-actions" }, [
    el("button", {
      class: "btn btn-solid",
      text: "Approve",
      onclick: () => submitAnswer(q, "approve"),
    }),
    el("button", {
      class: "btn btn-outline",
      text: "Defer",
      onclick: () => submitAnswer(q, "defer"),
    }),
    el("button", {
      class: "btn btn-outline",
      text: "Reject",
      onclick: () => submitAnswer(q, "reject"),
    }),
  ]));

  return el("div", { class: "question-row" }, children);
}

// -------- submit answer ---------------------------------------
function makeDecisionId() {
  return "DEC-" + Date.now().toString(36) + "-" +
    Math.random().toString(36).slice(2, 8).toUpperCase();
}

async function submitAnswer(question, action) {
  if (!currentProject) return;
  clearError();

  let answer = null;
  if (action === "approve") {
    answer = selections[question.id];
    const isTyped = ["text", "number", "date", "boolean"].includes(question.answer_type);
    const blank =
      answer === undefined ||
      answer === null ||
      answer === "" ||
      (Array.isArray(answer) && answer.length === 0);
    if (blank && !isTyped) {
      showError("Pick an option first (or click Defer).");
      return;
    }
    if (isTyped && blank) {
      showError("Type an answer first (or click Defer).");
      return;
    }
  } else {
    answer = null;
  }

  const decision = {
    id: makeDecisionId(),
    question_id: question.id,
    answer,
    action,
    requirement_ids: question.requirement_ids || [],
    resolution: null,
  };

  try {
    const updated = await api(
      `/projects/${encodeURIComponent(currentProject.project_id)}/answers`,
      { method: "POST", body: decision }
    );
    currentProject = updated;
    delete selections[question.id];
    renderAll();
    await loadBrief();
  } catch (err) {
    showError(err.message);
  }
}

// -------- brief -----------------------------------------------
async function loadBrief() {
  if (!currentProject) return;
  try {
    currentBrief = await api(
      `/projects/${encodeURIComponent(currentProject.project_id)}/brief`
    );
    renderBrief();
    renderRequirements();   // may flip n/a tags now that brief exists
  } catch (err) {
    const status = $("brief-status");
    if (status) status.textContent = err.message;
  }
}

function renderBrief() {
  const ta = $("brief-markdown");
  const meta = $("brief-meta");
  const status = $("brief-status");
  if (!currentBrief) return;

  const text = currentBrief.edited_markdown != null
    ? currentBrief.edited_markdown
    : currentBrief.markdown;

  if (ta) ta.value = text || "";

  if (meta) {
    meta.innerHTML = "";
    meta.appendChild(document.createTextNode(
      "PROJECT " + currentBrief.project_id + " · REV " + (currentBrief.draft_revision || "").slice(0, 12)
    ));
    if (currentBrief.edited_markdown != null) {
      meta.appendChild(document.createTextNode(" · "));
      meta.appendChild(el("span", {
        class: currentBrief.edited_markdown_stale ? "stale" : "",
        text: currentBrief.edited_markdown_stale ? "EDITED (STALE)" : "EDITED",
      }));
    }
  }

  if (status) status.textContent = "";
}

async function saveBriefEdit() {
  if (!currentProject || !currentBrief) return;
  const ta = $("brief-markdown");
  if (!ta) return;

  try {
    currentBrief = await api(
      `/projects/${encodeURIComponent(currentProject.project_id)}/brief/edit`,
      {
        method: "PUT",
        body: {
          markdown: ta.value,
          revision: currentBrief.draft_revision,
        },
      }
    );
    renderBrief();
    const status = $("brief-status");
    if (status) status.textContent = "Saved.";
  } catch (err) {
    const status = $("brief-status");
    if (status) status.textContent = err.message;
  }
}

async function resetBriefEdit() {
  if (!currentProject || !currentBrief) return;
  try {
    currentBrief = await api(
      `/projects/${encodeURIComponent(currentProject.project_id)}/brief/edit`,
      {
        method: "PUT",
        body: { markdown: null, revision: currentBrief.draft_revision },
      }
    );
    renderBrief();
    const status = $("brief-status");
    if (status) status.textContent = "Reset to generated brief.";
  } catch (err) {
    const status = $("brief-status");
    if (status) status.textContent = err.message;
  }
}

function downloadMarkdown() {
  if (!currentProject) {
    showError("Analyze a request first.");
    return;
  }
  window.location.href =
    `/projects/${encodeURIComponent(currentProject.project_id)}/brief/markdown`;
}

// -------- boot -------------------------------------------------
document.addEventListener("DOMContentLoaded", () => {
  initTheme();
  checkHealth();
});
