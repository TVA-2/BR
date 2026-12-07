/* ============================================================
   BriefReady frontend — vanilla JS
   Matches backend routes in backend/main.py:
     POST /projects                         { prompt }
     GET  /projects/{id}
     POST /projects/{id}/answers            Decision
     GET  /projects/{id}/brief              ProjectBrief
     PUT  /projects/{id}/brief/edit         { markdown, revision }
     GET  /projects/{id}/brief/markdown
   ============================================================ */

// -------- theme -------------------------------------------------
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

  document.getElementById("theme-toggle").addEventListener("click", () => {
    const current = document.documentElement.getAttribute("data-theme");
    applyTheme(current === "dark" ? "light" : "dark");
  });
}

// -------- state -------------------------------------------------
let currentProject = null;   // ProjectState from backend
let currentBrief = null;     // ProjectBrief from backend
let activeFilter = "all";
let selections = {};         // questionId -> raw answer (option id / value / array)

// -------- helpers ----------------------------------------------
const DEMO_PROMPT =
  "Build a bakery website with online cake ordering. We might offer home delivery or pickup. " +
  "Orders need a confirmation workflow. The launch date is not decided.";

function $(id) { return document.getElementById(id); }

function showError(msg) {
  const el = $("error-msg");
  el.textContent = msg;
  el.classList.remove("hidden");
}
function clearError() { $("error-msg").classList.add("hidden"); }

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
    else if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v);
  }
  for (const c of children) if (c) node.appendChild(c);
  return node;
}

// -------- header / mode ----------------------------------------
async function checkHealth() {
  try {
    const data = await api("/health");
    $("mode-hint").textContent =
      data.mode === "mock"
        ? "Offline demo — only the bakery fixtures work in mock mode."
        : `Live mode — Gemini is active.`;
  } catch (_) { /* health is best-effort */ }
}

// -------- analyze ----------------------------------------------
function loadDemo() { $("client-input").value = DEMO_PROMPT; }

async function analyzeRequest() {
  clearError();
  const prompt = $("client-input").value.trim();
  if (!prompt) { showError("Paste a client request first."); return; }

  const btn = $("analyze-btn");
  btn.disabled = true;
  const original = btn.textContent;
  btn.textContent = "Analyzing…";

  try {
    const state = await api("/projects", { method: "POST", body: { prompt } });
    currentProject = state;
    currentBrief = null;
    selections = {};
    activeFilter = "all";
    renderAll();
    await loadBrief();               // best-effort; ignores errors
  } catch (err) {
    showError(err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = original;
  }
}

// -------- load project by id -----------------------------------
async function loadProjectById() {
  const id = $("project-id-input").value.trim();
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

// -------- rendering --------------------------------------------
function renderAll() {
  if (!currentProject) return;
  renderCounts();
  renderRequirements();
  renderQuestions();
}

function renderCounts() {
  const reqs = currentProject.requirements || [];
  $("count-all").textContent = reqs.length;
  $("count-confirmed").textContent = reqs.filter(r => r.status === "confirmed").length;
  $("count-unclear").textContent = reqs.filter(r => r.status === "unclear").length;
  $("count-missing").textContent = reqs.filter(r => r.status === "missing").length;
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
  const reqs = currentProject.requirements || [];
  const filtered = activeFilter === "all" ? reqs : reqs.filter(r => r.status === activeFilter);

  list.innerHTML = "";
  if (filtered.length === 0) {
    list.appendChild(el("div", { class: "empty-state", text: "No requirements in this category." }));
    return;
  }

  const notApplicable = new Set(
    (currentBrief?.not_applicable_requirement_ids) || []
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
  const kindBadge = el("span", { class: "question-meta", text: q.kind.toUpperCase() });
  const priority = el("span", { class: "question-meta", text: `PRIORITY ${Number(q.priority || 0).toFixed(1)}` });
  const statusBadge = el("span", { class: "question-meta", text: q.status.toUpperCase() });

  const top = el("div", { class: "question-top" }, [
    el("div", { class: "question-text", text: q.text }),
    el("div", { class: "req-badges" }, [kindBadge, statusBadge, priority]),
  ]);

  const children = [top];

  if (q.why) children.push(el("div", { class: "question-why", text: q.why }));
  if (q.requirement_ids?.length) {
    children.push(el("div", {
      class: "question-meta",
      text: "TARGETS " + q.requirement_ids.join(", "),
    }));
  }

  // Answer UI depends on answer_type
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
          if (q.answer_type === "choice") selections[q.id] = o.id;
          else {
            const cur = new Set(selections[q.id] || []);
            cur.has(o.id) ? cur.delete(o.id) : cur.add(o.id);
            selections[q.id] = [...cur];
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
        value: selections[q.id] ?? "",
        oninput: (e) => { selections[q.id] = e.target.value === "" ? "" : Number(e.target.value); },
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
    children.push(el("div", { class: "question-answer-row" }, [
      el("select", {
        onchange: (e) => { selections[q.id] = e.target.value === "true"; },
      }, [
        el("option", { value: "", text: "Choose…" }),
        el("option", { value: "true", text: "Yes" }),
        el("option", { value: "false", text: "No" }),
      ]),
    ]));
  }

  // Action row
  const actions = el("div", { class: "brief-actions" }, [
    el("button", {
      class: "btn btn-solid",
      text: "Approve",
      onclick: () => submitAnswer(q, "approve"),
    }),
    el("button",