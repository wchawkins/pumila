// Agent mode: one session per project folder. Renders the engine's event stream
// (the same events the CLI shows) and handles approvals. Uses helpers from app.js.

const AG = { sessions: [], cur: null, abort: null, block: null, blockText: "", cards: {}, asked: {} };
const APPROVAL_PAUSE_MS = 600;   // approval buttons wake up after this, so a stray key can't approve

// ---------- mode switch ----------

function setUiMode(mode) {
  const agent = mode === "agent";
  localStorage.setItem("uiMode", mode);
  $("tab-chat").classList.toggle("active", !agent);
  $("tab-agent").classList.toggle("active", agent);
  $("tab-chat").setAttribute("aria-selected", String(!agent));
  $("tab-agent").setAttribute("aria-selected", String(agent));
  for (const id of ["messages", "composer", "chat-controls", "conv-list", "open-settings"]) $(id).classList.toggle("hidden", agent);
  for (const id of ["agent-view", "agent-list"]) $(id).classList.toggle("hidden", !agent);
  $("new-chat").textContent = agent ? "+ Open folder" : "+ New chat";
  document.title = agent ? "smolcoder" : "smolcoder · Chat";
  if (agent) loadSessions();
}

// ---------- sessions ----------

async function loadSessions() {
  try { AG.sessions = await api("/api/agent/sessions"); } catch { AG.sessions = []; }
  renderSessionList();
  if (!AG.cur) showOpenForm();
}

function renderSessionList() {
  const ul = $("agent-list");
  ul.innerHTML = "";
  for (const s of AG.sessions) {
    const li = document.createElement("li");
    if (AG.cur?.id === s.id) li.classList.add("active");
    li.innerHTML = `<span class="title" title="${esc(s.workspace)}">${esc(s.name)}</span>
      <span class="acts"><button title="Close session: stops its background jobs and forgets its conversation"
        aria-label="Close ${esc(s.name)}">✕</button></span>`;
    li.tabIndex = 0;
    li.onclick = () => openSession(s.id);
    li.onkeydown = (e) => { if (e.key === "Enter" && e.target === li) openSession(s.id); };
    const close = li.querySelector("button");
    close.onclick = async (e) => {
      e.stopPropagation();
      if (close.dataset.armed !== "1") {      // two clicks: closing stops its servers and loses its history
        close.dataset.armed = "1"; close.textContent = "Close?"; close.style.color = "var(--danger)"; return;
      }
      await api(`/api/agent/sessions/${s.id}`, { method: "DELETE" });
      if (AG.cur?.id === s.id) { AG.cur = null; }
      loadSessions();
    };
    ul.appendChild(li);
  }
}

function showOpenForm() {
  if (AG.abort) return;
  AG.cur = null;
  $("agent-open").classList.remove("hidden");
  $("agent-session").classList.add("hidden");
  const recent = JSON.parse(localStorage.getItem("agentRecent") || "[]");
  $("agent-recent").innerHTML = recent.length ? "<span class='hint'>Recent:</span> " : "";
  for (const p of recent) {
    const b = document.createElement("button");
    b.type = "button"; b.className = "chip"; b.textContent = p; b.title = p;
    b.onclick = () => { $("agent-path").value = p; };
    $("agent-recent").appendChild(b);
  }
  renderSessionList();
  $("agent-path").focus();
}

async function createSession(e) {
  e.preventDefault();
  const workspace = $("agent-path").value.trim();
  if (!workspace) return;
  $("agent-open-error").textContent = "";
  try {
    const last = localStorage.getItem("agentModel");
    const model = last === "auto" || state.models.some((m) => m.name === last) ? last : null;
    const s = await api("/api/agent/sessions", { method: "POST", body: { workspace, model, mode: $("agent-open-mode").value } });
    const recent = [workspace, ...JSON.parse(localStorage.getItem("agentRecent") || "[]").filter((p) => p !== workspace)].slice(0, 5);
    localStorage.setItem("agentRecent", JSON.stringify(recent));
    AG.sessions = await api("/api/agent/sessions");
    await openSession(s.id);
    for (const n of s.notes || []) logLine("notice", n);
  } catch (err) {
    $("agent-open-error").textContent = err.message;
  }
}

async function openSession(id) {
  if (AG.abort) return;
  AG.cur = await api(`/api/agent/sessions/${id}`);
  $("agent-open").classList.add("hidden");
  $("agent-session").classList.remove("hidden");
  $("agent-log").innerHTML = "";
  AG.block = null; AG.cards = {}; AG.asked = {};
  if (AG.cur.last_task) {
    logLine("notice", `Working in ${AG.cur.workspace}. Earlier output from this session isn't shown after a reload, but the agent remembers the conversation.`);
  } else showWelcome();
  renderBar();
  renderSessionList();
  $("agent-input").focus();
}

const EXAMPLES = ["Explain how this project is laid out", "Find and fix the failing test", "Add a --version flag"];

function showWelcome() {
  const div = document.createElement("div");
  div.className = "ag-hello";
  div.innerHTML = `<h2>What should smolcoder do in ${esc(AG.cur.name)}?</h2>
    <p>Describe a task in plain words. It reads the code, edits files and runs commands here, and you can undo every turn.</p>
    <div class="examples"></div>`;
  for (const ex of EXAMPLES) {
    const b = document.createElement("button");
    b.type = "button"; b.textContent = ex;
    b.onclick = () => { $("agent-input").value = ex; $("agent-input").focus(); };
    div.querySelector(".examples").appendChild(b);
  }
  appendLog(div);
}

function renderBar() {
  const s = AG.cur;
  $("agent-where").textContent = s.name;
  $("agent-where").title = s.workspace;
  const sel = $("agent-model");
  sel.innerHTML = "";
  const names = state.models.map((m) => m.name);
  if (!names.includes(s.model)) names.unshift(s.model);
  sel.insertAdjacentHTML("beforeend", `<option value="auto">Auto${s.auto ? ` (last: ${esc(s.model)})` : ""}</option>`);
  for (const n of names) sel.insertAdjacentHTML("beforeend", `<option value="${esc(n)}">${esc(n)}</option>`);
  sel.value = s.auto ? "auto" : s.model;
  $("agent-mode").value = s.mode;
  $("full-auto-warning").classList.toggle("hidden", s.mode !== "full-auto");
  $("agent-think").checked = s.think;
  $("agent-undo").disabled = !s.can_undo;
}

async function patchSession(fields) {
  try {
    AG.cur = await api(`/api/agent/sessions/${AG.cur.id}`, { method: "PATCH", body: fields });
  } catch (e) { logLine("err", e.message); }
  renderBar();
}

// ---------- event log ----------

function logLine(kind, text) {
  const div = document.createElement("div");
  div.className = `ag-${kind}`;
  div.textContent = text;
  appendLog(div);
  return div;
}

function appendLog(el) {
  const log = $("agent-log");
  const stick = log.scrollHeight - log.scrollTop - log.clientHeight < 120;
  log.appendChild(el);
  if (stick) log.scrollTop = log.scrollHeight;
}

function diffHtml(text) {
  return text.split("\n").map((l) => {
    const cls = l.startsWith("+++") || l.startsWith("---") ? "d-file" : l.startsWith("+") ? "d-add"
      : l.startsWith("-") ? "d-del" : l.startsWith("@@") ? "d-hunk" : "";
    return `<span class="${cls}">${esc(l)}</span>`;
  }).join("\n");
}

function shortArgs(name, a) {
  if (name === "run_command") return a.command || "";
  if (a.path && name !== "search") return a.path + (a.start_line ? ` :${a.start_line}-${a.end_line || ""}` : "");
  if (name === "search") return `/${a.pattern || ""}/` + (a.path ? ` in ${a.path}` : "");
  return Object.keys(a).length ? JSON.stringify(a).slice(0, 100) : "";
}

function renderEvent(ev) {
  if (ev.type !== "content" && ev.type !== "thinking") AG.block = null;
  switch (ev.type) {
    case "thinking": {
      if (!AG.block || AG.block.kind !== "thinking") {
        const d = document.createElement("details");
        d.className = "thinking"; d.open = true;
        d.innerHTML = "<summary>Thinking</summary><div class='tbody'></div>";
        appendLog(d);
        AG.block = { kind: "thinking", el: d.querySelector(".tbody"), details: d };
      }
      AG.block.el.textContent += ev.text;
      break;
    }
    case "content": {
      if (AG.block?.kind === "thinking") AG.block.details.open = false;
      if (!AG.block || AG.block.kind !== "content") {
        const div = document.createElement("div");
        div.className = "ag-content msg";
        appendLog(div);
        AG.block = { kind: "content", el: div, text: "" };
      }
      AG.block.text += ev.text;
      AG.block.el.innerHTML = renderMarkdown(AG.block.text);
      break;
    }
    case "tool_call": {
      const card = document.createElement("div");
      card.className = "ag-tool";
      card.innerHTML = `<div class="tool-head"><span class="tool-icon">●</span> <b>${esc(ev.name)}</b> <code>${esc(shortArgs(ev.name, ev.args))}</code></div>`;
      AG.cards[ev.id] = card;
      appendLog(card);
      break;
    }
    case "approval_request": {
      const card = document.createElement("div");
      card.className = "ag-approval";
      card.innerHTML = `<div class="approval-title">${esc(ev.summary)}</div>
        ${ev.preview ? `<pre class="diff">${diffHtml(ev.preview)}</pre>` : ""}
        <div class="approval-actions">
          <button class="primary" data-d="allow" disabled>Allow</button>
          <button data-d="always" disabled>Always allow ${esc(ev.name)}</button>
          <button data-d="deny" disabled>Deny</button>
          <input class="feedback" placeholder="Optional: why not / what to do instead">
        </div>`;
      card.querySelectorAll("button").forEach((b) => {
        b.onclick = () => decide(ev.id, b.dataset.d, card);
      });
      AG.asked[ev.id] = card;
      appendLog(card);
      // Never focus Allow, and wake the buttons only after a pause: a key or click meant for something
      // else (the Enter of the next task) must not approve a change nobody has read. The CLI does the
      // same with drop_pending_keys.
      setTimeout(() => card.querySelectorAll("button[data-d]").forEach((b) => {
        if (!card.dataset.decided) b.disabled = false;
      }), APPROVAL_PAUSE_MS);
      break;
    }
    case "tool_result": {
      const card = AG.cards[ev.id];
      const lines = ev.output.split("\n");
      const det = document.createElement("details");
      det.className = "tool-out" + (ev.ok ? "" : " failed");
      det.innerHTML = `<summary>${esc(lines[0].slice(0, 160))}${lines.length > 1 ? ` <span class="hint">· ${lines.length} lines of output</span>` : ""}</summary><pre></pre>`;
      det.querySelector("pre").innerHTML = /^(Edited|---)/.test(ev.output) ? diffHtml(ev.output) : esc(ev.output);
      if (card) {
        card.querySelector(".tool-icon").textContent = ev.ok ? "✓" : "✗";
        card.classList.add(ev.ok ? "ok" : "failed");
      }
      const asked = AG.asked[ev.id];
      if (asked) {                          // the result goes under the approval it followed, not above it
        det.classList.add("after-approval");
        asked.after(det);
      } else if (card) card.appendChild(det);
      else appendLog(det);
      break;
    }
    case "notice": logLine("notice", ev.text); break;
    case "route": logLine("route", `→ ${ev.model}: ${ev.reason}`); break;
    case "error": logLine("err", ev.message); break;
    case "done": {
      const s = ev.stats || {};
      const rate = s.eval_seconds ? ` · ${(s.eval_count / s.eval_seconds).toFixed(0)} tok/s` : "";
      const label = { complete: "✓ done", step_limit: "■ step limit reached", stopped: "■ stopped", error: "■ stopped on error" }[ev.reason] || ev.reason;
      logLine(`done ${ev.reason}`, `${label} · ${ev.steps} steps · ${s.eval_count || 0} tokens${rate}`);
      break;
    }
  }
}

async function decide(callId, choice, card) {
  card.dataset.decided = "1";
  const feedback = card.querySelector(".feedback").value.trim();
  card.querySelectorAll("button, input").forEach((el) => { el.disabled = true; });
  try {
    await api(`/api/agent/sessions/${AG.cur.id}/approve`, {
      method: "POST",
      body: { call_id: callId, allow: choice !== "deny", always: choice === "always", feedback },
    });
    card.classList.add(choice === "deny" ? "denied" : "allowed");
    card.querySelector(".approval-actions").innerHTML = `<span class="hint">${choice === "deny" ? "Declined" : "Allowed"}${feedback ? ": " + esc(feedback) : ""}</span>`;
  } catch (e) {
    logLine("err", e.message);
  }
}

// ---------- running ----------

async function runTask(e) {
  e?.preventDefault();
  const input = $("agent-input");
  const task = input.value.trim();
  if (!task || !AG.cur || AG.abort) return;
  input.value = "";
  const you = document.createElement("div");
  you.className = "ag-user msg";
  you.textContent = task;
  appendLog(you);
  $("agent-log").scrollTop = $("agent-log").scrollHeight;

  AG.abort = new AbortController();
  setAgentBusy(true);
  const working = logLine("working", AG.cur.auto ? "Starting…" : `Starting ${AG.cur.model}…`);
  const started = Date.now();
  const tick = setInterval(() => {
    const secs = Math.round((Date.now() - started) / 1000);
    working.textContent = `${AG.cur.auto ? "Starting" : `Starting ${AG.cur.model}`}… ${secs} s (loading a model takes a few seconds)`;
  }, 1000);
  const stopWorking = () => { clearInterval(tick); working.remove(); };
  try {
    const res = await fetch(`/api/agent/sessions/${AG.cur.id}/run`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ task }), signal: AG.abort.signal,
    });
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || res.statusText);
    await readNdjson(res, (ev) => { stopWorking(); renderEvent(ev); });
  } catch (err) {
    if (err.name === "AbortError") renderEvent({ type: "done", reason: "stopped", steps: 0, stats: {} });
    else logLine("err", err.message);
  }
  stopWorking();
  AG.abort = null;
  setAgentBusy(false);
  AG.cur = await api(`/api/agent/sessions/${AG.cur.id}`).catch(() => AG.cur);
  renderBar();
  refreshInMemory();
  input.focus();
}

function setAgentBusy(on) {
  $("agent-run").classList.toggle("hidden", on);
  $("agent-stop").classList.toggle("hidden", !on);
  $("agent-stop").title = "Stop (Esc)";
  for (const id of ["agent-model", "agent-mode", "agent-think", "agent-undo", "agent-clear"]) $(id).disabled = on;
}

// ---------- wiring ----------

$("tab-chat").onclick = () => setUiMode("chat");
$("tab-agent").onclick = () => setUiMode("agent");
$("new-chat").addEventListener("click", (e) => {
  if (localStorage.getItem("uiMode") === "agent") { e.stopImmediatePropagation(); showOpenForm(); }
}, true);
$("agent-open-form").addEventListener("submit", createSession);
$("agent-composer").addEventListener("submit", runTask);
$("agent-input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); runTask(); }
});
document.addEventListener("keydown", (e) => {      // Esc stops a run, unless a dialog is open to close
  if (e.key !== "Escape" || !AG.abort) return;
  if (!$("models").classList.contains("hidden") || !$("settings").classList.contains("hidden")) return;
  $("agent-stop").click();
});
document.querySelectorAll("[data-go]").forEach((b) => { b.onclick = () => setUiMode(b.dataset.go); });
$("agent-stop").onclick = async () => {
  if (AG.cur) await api(`/api/agent/sessions/${AG.cur.id}/stop`, { method: "POST" }).catch(() => {});
};
$("agent-model").onchange = async (e) => {
  await patchSession({ model: e.target.value });
  if (e.target.value === "auto") { localStorage.setItem("agentModel", "auto"); return; }     // the router picks (and loads) a model when a task starts
  localStorage.setItem("agentModel", e.target.value);
  const st = $("model-status");
  st.textContent = `Loading ${e.target.value}…`;
  try {
    const r = await api("/api/models/activate", { method: "POST", body: { name: e.target.value, num_ctx: AG.cur.num_ctx } });
    st.textContent = r.load_seconds >= 0.5 ? `Loaded in ${r.load_seconds}s` : "Ready";
  } catch (err) { st.textContent = `Couldn't load: ${err.message}`; }
  setTimeout(() => { st.textContent = ""; }, 4000);
  refreshInMemory();
};
$("agent-mode").onchange = (e) => patchSession({ mode: e.target.value });
$("agent-think").onchange = (e) => patchSession({ think: e.target.checked });
$("agent-undo").onclick = async () => {
  try {
    const r = await api(`/api/agent/sessions/${AG.cur.id}/undo`, { method: "POST" });
    logLine("notice", r.restored.length ? `Restored: ${r.restored.join(", ")}` : "Nothing had changed since that checkpoint.");
  } catch (e) { logLine("err", e.message); }
  AG.cur = await api(`/api/agent/sessions/${AG.cur.id}`);
  renderBar();
};
$("agent-clear").onclick = async () => {
  const b = $("agent-clear");
  if (b.dataset.armed !== "1") {              // two clicks: the agent forgets this conversation
    b.dataset.armed = "1"; b.textContent = "Clear the conversation?"; b.classList.add("danger");
    setTimeout(() => { b.dataset.armed = ""; b.textContent = "Clear"; b.classList.remove("danger"); }, 4000);
    return;
  }
  b.dataset.armed = ""; b.textContent = "Clear"; b.classList.remove("danger");
  await api(`/api/agent/sessions/${AG.cur.id}/clear`, { method: "POST" });
  $("agent-log").innerHTML = "";
  logLine("notice", "Started a new conversation in this folder.");
  showWelcome();
};

setUiMode(localStorage.getItem("uiMode") === "chat" ? "chat" : "agent");   // Agent is the main page
