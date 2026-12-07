async function analyzeRequest() {
  const input = document.getElementById("client-input");
  const errEl = document.getElementById("error-msg");
  const btn = document.getElementById("analyze-btn");
  const prompt = input.value.trim();
  if (!prompt) { errEl.textContent = "Paste a prompt first."; errEl.classList.remove("hidden"); return; }
  btn.disabled = true;
  btn.textContent = "Analyzing...";
  try {
    const res = await fetch("/projects", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ prompt }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "HTTP " + res.status);
    window.__lastState = data;
    console.log("OK:", data);
    errEl.textContent = "OK. Project " + data.project_id + ", " + data.requirements.length + " requirements.";
    errEl.style.color = "green";
    errEl.classList.remove("hidden");
  } catch (e) {
    errEl.textContent = "Error: " + e.message;
    errEl.classList.remove("hidden");
  } finally {
    btn.disabled = false;
    btn.textContent = "Analyze request";
  }
}

function loadDemo() {
  document.getElementById("client-input").value =
    "Build a bakery website with online cake ordering. We might offer home delivery or pickup. Orders need a confirmation workflow. The launch date is not decided.";
}