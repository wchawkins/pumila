// smolcoder web UI: Chat (no files). agent.js is the Agent page. No build step, no dependencies.

// Preferred model when a chat has none and nothing was picked before (if installed).
const DEFAULT_MODEL = "qwen3.5:9b";
const AGENT_NUM_CTX = 16384;     // core/config.py's default: what a model loaded for the agent should use

// Suggested models come from the server (core/models/catalog.py), the same list `smolcoder setup` uses.
let SUGGESTED = [];

const $ = (id) => document.getElementById(id);
const state = { convs: [], conv: null, models: [], controller: null, ollamaOk: false, activateSeq: 0 };

// ---------------- helpers ----------------

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...opts,
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  if (!res.ok) {
    let msg = res.statusText;
    try { msg = (await res.json()).detail || msg; } catch {}
    throw new Error(msg);
  }
  return res.json();
}

// Read an NDJSON streaming response, calling onObj for each line.
async function readNdjson(res, onObj) {
  const reader = res.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf("\n")) >= 0) {
      const line = buf.slice(0, i).trim();
      buf = buf.slice(i + 1);
      if (line) onObj(JSON.parse(line));
    }
  }
  if (buf.trim()) onObj(JSON.parse(buf));
}

const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

function fmtBytes(n) {
  if (!n) return "";
  const u = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return `${n.toFixed(i >= 3 ? 1 : 0)} ${u[i]}`;
}

// ---------------- tiny markdown renderer ----------------
// Escapes all HTML first, so model output can never inject markup.

function inlineMd(s) {
  return s
    .replace(/`([^`]+)`/g, (_, c) => `<code>${c}</code>`)
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^*])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>")
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
}

function renderMarkdown(src) {
  const blocks = [];
  // Pull out fenced code (also an unterminated trailing fence while streaming).
  src = src.replace(/```([\w+-]*)\n?([\s\S]*?)(```|$)/g, (_, lang, code) => {
    blocks.push(`<pre><button class="copy" type="button">Copy</button><code>${esc(code.replace(/\n$/, ""))}</code></pre>`);
    return `\u0000${blocks.length - 1}\u0000`;
  });
  const lines = esc(src).split("\n");
  let html = "", list = null, para = [];
  const flushPara = () => { if (para.length) { html += `<p>${inlineMd(para.join("<br>"))}</p>`; para = []; } };
  const closeList = () => { if (list) { html += `</${list}>`; list = null; } };
  for (const line of lines) {
    let m;
    if ((m = line.match(/^\u0000(\d+)\u0000$/))) { flushPara(); closeList(); html += blocks[+m[1]]; }
    else if ((m = line.match(/^(#{1,6})\s+(.*)/))) { flushPara(); closeList(); const n = Math.min(m[1].length + 1, 6); html += `<h${n}>${inlineMd(m[2])}</h${n}>`; }
    else if ((m = line.match(/^\s*[-*+]\s+(.*)/))) { flushPara(); if (list !== "ul") { closeList(); html += "<ul>"; list = "ul"; } html += `<li>${inlineMd(m[1])}</li>`; }
    else if ((m = line.match(/^\s*\d+[.)]\s+(.*)/))) { flushPara(); if (list !== "ol") { closeList(); html += "<ol>"; list = "ol"; } html += `<li>${inlineMd(m[1])}</li>`; }
    else if (/^\s*(---|\*\*\*)\s*$/.test(line)) { flushPara(); closeList(); html += "<hr>"; }
    else if (!line.trim()) { flushPara(); closeList(); }
    else { closeList(); para.push(line); }
  }
  flushPara(); closeList();
  // Code placeholders that ended up inline (rare) get swapped too.
  return html.replace(/\u0000(\d+)\u0000/g, (_, i) => blocks[+i]);
}

// ---------------- health ----------------

async function checkHealth() {
  let h;
  try { h = await api("/api/health"); } catch { h = { ok: false, error: "Backend not reachable" }; }
  const was = state.ollamaOk;
  state.ollamaOk = h.ok;
  $("status-dot").className = "dot " + (h.ok ? "ok" : "bad");
  $("status-text").textContent = h.ok ? `Ollama ${h.version}` : "Ollama not running";
  if (h.ok) refreshInMemory(); else { $("in-memory").textContent = ""; renderMemBox(); }
  const banner = $("banner");
  if (h.ok) banner.classList.add("hidden");
  else {
    banner.textContent = "Can't reach Ollama. Start the Ollama app, then wait a few seconds. " +
      "Not installed yet? Run smolcoder setup in a terminal.";
    banner.classList.remove("hidden");
  }
  if (h.ok !== was) { renderModelSelect(); if (!state.conv?.messages?.length) renderMessages(); }
  if (h.ok && !was) loadModels();
}

// ---------------- models ----------------

async function loadModels() {
  try { state.models = await api("/api/models"); } catch { state.models = []; }
  if (!SUGGESTED.length) {
    try { SUGGESTED = await api("/api/models/suggested"); } catch { SUGGESTED = []; }
  }
  state.models.sort((a, b) => a.name.localeCompare(b.name));
  renderModelSelect();
  renderInstalled();
}

function renderModelSelect() {
  const sel = $("model-select");
  const current = state.conv?.model || localStorage.getItem("lastModel") || "";
  sel.innerHTML = "";
  if (!state.models.length) {
    sel.innerHTML = state.ollamaOk ? `<option value="">No models installed yet</option>`
                                   : `<option value="">Ollama isn't running</option>`;
    return;
  }
  const names = state.models.map((m) => m.name);
  if (current && !names.includes(current)) names.unshift(current); // keep a deleted model visible
  for (const n of names) {
    const o = document.createElement("option");
    o.value = n;
    o.textContent = state.models.some((m) => m.name === n) ? n : `${n} (not installed)`;
    sel.appendChild(o);
  }
  sel.value = names.includes(current) ? current : names.includes(DEFAULT_MODEL) ? DEFAULT_MODEL : names[0];
}

function renderInstalled() {
  const ul = $("installed");
  ul.innerHTML = "";
  if (!state.models.length) { ul.innerHTML = `<li class="hint">Nothing installed yet.</li>`; }
  for (const m of state.models) {
    const li = document.createElement("li");
    const d = m.details || {};
    const loaded = (state.running || []).includes(m.name);
    const tested = SUGGESTED.some((s) => s.name === m.name && s.tested);
    const caps = m.capabilities || [];
    li.dataset.name = m.name;
    li.classList.toggle("loaded", loaded);
    li.innerHTML = `<span class="name">${esc(m.name)}</span>
      <span class="meta">${fmtBytes(m.size)}${d.parameter_size ? " · " + esc(d.parameter_size) : ""}${d.quantization_level ? " · " + esc(d.quantization_level) : ""}</span>
      <span class="tags">${loaded ? '<span class="tag on" title="Loaded in memory now">in memory</span>' : ""}`
      + (tested ? '<span class="tag" title="Measured on smolcoder\'s eval ladder">tested</span>' : "")
      + (m.capabilities && !caps.includes("tools") ? '<span class="tag warn" title="It can\'t call tools, so it can\'t run the agent">Chat only</span>' : "")
      + ["thinking", "vision"].filter((c) => caps.includes(c)).map((c) => `<span class="tag plain">${c}</span>`).join("") + "</span>";
    const acts = document.createElement("span");
    acts.className = "acts";
    const load = document.createElement("button");
    load.textContent = loaded ? "Unload" : "Load";
    load.title = loaded ? "Free its memory now. It loads again when it's next needed"
      : "Load it into memory now (unloading any other), and use it on this page";
    load.disabled = !state.ollamaOk || !!state.loading;
    load.onclick = () => (loaded ? unloadModels() : loadModelHere(m.name));
    acts.appendChild(load);
    const del = document.createElement("button");
    del.className = "ghost";
    del.textContent = "Delete";
    del.onclick = async () => {
      if (del.dataset.armed !== "1") { del.dataset.armed = "1"; del.textContent = "Confirm?"; del.className = "danger"; return; }
      del.disabled = true;
      try { await api(`/api/models/${encodeURIComponent(m.name)}`, { method: "DELETE" }); }
      catch (e) { alertInline(e.message); }
      loadModels();
    };
    acts.appendChild(del);
    li.appendChild(acts);
    ul.appendChild(li);
  }
  if (!state.models.length) $("pull-box").open = true;
  const dl = $("suggestions"), chips = $("suggest-chips");
  dl.innerHTML = ""; chips.innerHTML = "";
  for (const s of SUGGESTED) {
    const note = esc(`${s.size_gb} GB · ${s.note}`);
    dl.insertAdjacentHTML("beforeend", `<option value="${esc(s.name)}">${note}</option>`);
    if (state.models.some((m) => m.name === s.name)) continue;
    const b = document.createElement("button");
    b.type = "button";
    b.innerHTML = `${esc(s.name)} <small>${note}</small>`;
    b.onclick = () => { $("pull-name").value = s.name; };
    chips.appendChild(b);
  }
}

// ---------------- right panel ----------------
// Models, then (Agent, with a session open) context, commands and tips. Open by default on wide windows;
// on narrow ones it floats over the page when asked for.

const narrow = () => matchMedia("(max-width: 1150px)").matches;
const railShown = () => narrow() ? document.body.classList.contains("rail-on") : !document.body.classList.contains("rail-off");

function toggleRail() {
  const b = document.body;
  if (narrow()) b.classList.toggle("rail-on");
  else {
    b.classList.toggle("rail-off");
    localStorage.setItem("railOff", b.classList.contains("rail-off") ? "1" : "");
  }
}

function showRail(cardId) {
  const b = document.body;
  if (narrow()) b.classList.add("rail-on");
  else { b.classList.remove("rail-off"); localStorage.setItem("railOff", ""); }
  const card = $(cardId);
  card.scrollIntoView({ block: "nearest" });
  card.classList.remove("flash"); void card.offsetWidth; card.classList.add("flash");
}

function alertInline(msg) { $("pull-status").textContent = msg; $("pull-progress").classList.remove("hidden"); }

async function pullModel(e) {
  e.preventDefault();
  const name = $("pull-name").value.trim();
  if (!name) return;
  const btn = $("pull-btn"), bar = $("pull-bar"), status = $("pull-status");
  btn.disabled = true;
  $("pull-progress").classList.remove("hidden");
  bar.style.width = "0%";
  status.textContent = `Starting download of ${name}…`;
  let failed = false;
  try {
    const res = await fetch("/api/models/pull", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }),
    });
    await readNdjson(res, (o) => {
      if (o.error) { failed = true; status.textContent = "Error: " + o.error; return; }
      if (o.total && o.completed != null) {
        const pct = (o.completed / o.total) * 100;
        bar.style.width = pct.toFixed(1) + "%";
        status.textContent = `${o.status}: ${fmtBytes(o.completed)} / ${fmtBytes(o.total)} (${pct.toFixed(0)}%)`;
      } else if (o.status) {
        status.textContent = o.status;
      }
    });
    if (!failed) {
      bar.style.width = "100%";
      status.textContent = `${name} is ready.`;
      $("pull-name").value = "";
      localStorage.setItem("lastModel", name);
    }
  } catch (err) {
    status.textContent = "Error: " + err.message;
  }
  btn.disabled = false;
  await loadModels();
  if (!failed && state.conv && !state.conv.messages?.length) setConvModel(name);
}

// ---------------- conversations ----------------

async function loadConvs() {
  state.convs = await api("/api/conversations");
  renderConvList();
}

function renderConvList() {
  const ul = $("conv-list");
  ul.innerHTML = "";
  for (const c of state.convs) {
    const li = document.createElement("li");
    if (state.conv?.id === c.id) li.classList.add("active");
    const title = document.createElement("span");
    title.className = "title";
    title.textContent = c.title;
    title.title = c.title;
    const acts = document.createElement("span");
    acts.className = "acts";
    const ren = document.createElement("button");
    ren.textContent = "✎"; ren.title = "Rename";
    const del = document.createElement("button");
    del.textContent = "✕"; del.title = "Delete";
    acts.append(ren, del);
    li.append(title, acts);
    li.tabIndex = 0;
    li.onclick = () => openConv(c.id);
    li.onkeydown = (e) => { if (e.key === "Enter" && e.target === li) openConv(c.id); };
    ren.setAttribute("aria-label", `Rename ${c.title}`);
    del.setAttribute("aria-label", `Delete ${c.title}`);
    ren.onclick = (e) => {
      e.stopPropagation();
      const inp = document.createElement("input");
      inp.value = c.title;
      inp.style.flex = "1";
      title.replaceWith(inp);
      inp.focus(); inp.select();
      inp.onclick = (ev) => ev.stopPropagation();
      const done = async (save) => {
        const t = inp.value.trim();
        if (save && t && t !== c.title) await api(`/api/conversations/${c.id}`, { method: "PATCH", body: { title: t } });
        await loadConvs();
      };
      inp.onkeydown = (ev) => { if (ev.key === "Enter") done(true); if (ev.key === "Escape") done(false); };
      inp.onblur = () => done(true);
    };
    del.onclick = async (e) => {
      e.stopPropagation();
      if (del.dataset.armed !== "1") { del.dataset.armed = "1"; del.textContent = "Delete?"; del.style.color = "var(--danger)"; return; }
      await api(`/api/conversations/${c.id}`, { method: "DELETE" });
      if (state.conv?.id === c.id) { state.conv = null; renderMessages(); }
      await loadConvs();
    };
    ul.appendChild(li);
  }
}

async function openConv(id) {
  if (state.controller) return; // don't switch mid-stream
  state.conv = await api(`/api/conversations/${id}`);
  renderConvList();
  renderModelSelect();
  syncSettingsUI();
  renderMessages();
  $("input").focus();
}

async function newChat() {
  if (state.controller) return;
  const model = $("model-select").value || null;
  const think = $("think-toggle").checked;
  const conv = await api("/api/conversations", { method: "POST", body: { model, think } });
  state.conv = { ...conv, messages: [] };
  await loadConvs();
  syncSettingsUI();
  renderMessages();
  $("input").focus();
}

async function patchConv(fields) {
  if (!state.conv) return;
  const updated = await api(`/api/conversations/${state.conv.id}`, { method: "PATCH", body: fields });
  state.conv = { ...state.conv, ...updated };
}

async function setConvModel(name) {
  localStorage.setItem("lastModel", name);
  if (state.conv) await patchConv({ model: name });
  renderModelSelect();
  await activateModel(name);
}

// Unload every other model and load `name` now, so the first message is instant
// and two models never share memory. Rapid re-selections: only the latest wins.
async function activateModel(name) {
  if (!name || !state.models.some((m) => m.name === name)) return;
  const seq = ++state.activateSeq;
  const status = $("model-status");
  status.textContent = `Loading ${name}…`;
  try {
    const r = await api("/api/models/activate", {
      method: "POST",
      body: { name, num_ctx: state.conv?.num_ctx ?? +$("num-ctx").value },
    });
    if (seq !== state.activateSeq || r.skipped) return;
    status.textContent = r.load_seconds >= 0.5 ? `Loaded in ${r.load_seconds}s` : "Ready";
    setTimeout(() => { if (seq === state.activateSeq) status.textContent = ""; }, 4000);
  } catch (e) {
    if (seq === state.activateSeq) status.textContent = `Couldn't load: ${e.message}`;
  }
  refreshInMemory();
}

async function refreshInMemory() {
  let running = [];
  try { running = await api("/api/models/running"); } catch {}
  $("in-memory").textContent = running.length
    ? "In memory: " + running.map((m) => `${m.name} (${fmtBytes(m.size_vram || m.size)})`).join(", ")
    : "In memory: none";
  const names = running.map((m) => m.name);
  const changed = names.join() !== (state.running || []).join();
  state.running = names;
  state.runningInfo = running;
  renderMemBox();
  if (changed) renderInstalled();
}

// "In memory": what's loaded, its size and context, and Unload. smolcoder keeps one model in memory.
function renderMemBox() {
  const box = $("mem-box");
  if (state.loading) {
    box.innerHTML = `<span class="lbl">In memory</span><span class="ag-working">Loading ${esc(state.loading)}…</span>`;
    return;
  }
  const m = (state.runningInfo || [])[0];
  if (!state.ollamaOk) { box.innerHTML = '<span class="lbl">In memory</span><span class="hint">Ollama isn\'t running.</span>'; return; }
  if (!m) {
    box.innerHTML = '<span class="lbl">In memory</span><span class="hint">Nothing. A model loads when a task starts, or load one below.</span>';
    return;
  }
  const ctx = m.context_length ? ` · ${Math.round(m.context_length / 1024)}K context` : "";
  box.innerHTML = `<span class="lbl">In memory</span><b>${esc(m.name)}</b>
    <span class="hint">${fmtBytes(m.size_vram || m.size)}${ctx}</span>`;
  const b = document.createElement("button");
  b.className = "small"; b.textContent = "Unload";
  b.title = "Free its memory now. It loads again when it's next needed";
  b.onclick = unloadModels;
  box.appendChild(b);
}

const pageBusy = () => !!state.controller || (typeof AG !== "undefined" && !!AG.abort);

// Load a model into memory and use it here: in the open agent session, in this chat, or (nothing
// open) at the agent's context, ready for the next folder.
async function loadModelHere(name) {
  if (pageBusy()) { alertInline("Wait for the current task to finish, or stop it, first."); return; }
  state.loading = name;
  renderMemBox(); renderInstalled();
  const agent = localStorage.getItem("uiMode") !== "chat";
  try {
    if (agent && typeof AG !== "undefined" && AG.cur) {
      $("agent-model").value = name;
      await $("agent-model").onchange({ target: $("agent-model") });
    } else if (!agent) {
      await setConvModel(name);
    } else {
      await api("/api/models/activate", { method: "POST", body: { name, num_ctx: AGENT_NUM_CTX } });
    }
  } catch (e) { alertInline(e.message); }
  state.loading = null;
  await refreshInMemory();
  renderInstalled();
}

async function unloadModels() {
  if (pageBusy()) { alertInline("Wait for the current task to finish, or stop it, first."); return; }
  try { await api("/api/models/unload", { method: "POST" }); } catch (e) { alertInline(e.message); }
  await refreshInMemory();
}

function syncSettingsUI() {
  const c = state.conv;
  $("think-toggle").checked = c ? c.think : localStorage.getItem("think") === "1";
  $("system-prompt").value = c?.system_prompt ?? "";
  $("temperature").value = c?.temperature ?? 0.7;
  $("temp-val").textContent = (+$("temperature").value).toFixed(2);
  $("num-ctx").value = String(c?.num_ctx ?? 16384);
}

// ---------------- messages ----------------

function msgEl(role) {
  const div = document.createElement("div");
  div.className = `msg ${role}`;
  div.innerHTML = `<div class="role">${role === "user" ? "You" : esc(state.conv?.model || "Assistant")}</div>`;
  return div;
}

function thinkingEl(text, open) {
  const d = document.createElement("details");
  d.className = "thinking";
  d.open = open;
  d.innerHTML = `<summary>Thinking</summary><div class="tbody"></div>`;
  d.querySelector(".tbody").textContent = text;
  return d;
}

function renderMessages() {
  const box = $("messages");
  box.innerHTML = "";
  const msgs = state.conv?.messages || [];
  if (!msgs.length) {
    const lead = !state.ollamaOk ? "Ollama isn't running. Start the Ollama app, then wait a few seconds."
      : state.models.length ? "Ask the model anything. It answers from what it knows: it can't open, run or change anything on your computer."
      : `No models yet. Download one in the <b>Models</b> panel on the right (${esc(DEFAULT_MODEL)} is the tested default).`;
    box.innerHTML = `<div class="empty"><h1>Chat (no files)</h1><p class="lead">${lead}</p>
      <p class="other">To work on a project, use <button type="button" class="linkish" data-go="agent">Agent</button>.</p></div>`;
    box.querySelector("[data-go]").onclick = () => setUiMode("agent");
    return;
  }
  for (const m of msgs) {
    const el = msgEl(m.role);
    if (m.thinking) el.appendChild(thinkingEl(m.thinking, false));
    const body = document.createElement("div");
    body.className = "body";
    if (m.role === "user") body.textContent = m.content;
    else body.innerHTML = renderMarkdown(m.content);
    el.appendChild(body);
    box.appendChild(el);
  }
  box.scrollTop = box.scrollHeight;
}

function setStreaming(on) {
  $("send").classList.toggle("hidden", on);
  $("stop").classList.toggle("hidden", !on);
  $("model-select").disabled = on;
}

async function send(e) {
  e?.preventDefault();
  const input = $("input");
  const text = input.value.trim();
  if (!text || state.controller) return;
  const model = $("model-select").value;
  if (!model || !state.models.some((m) => m.name === model)) {
    showRail("models-card");
    return;
  }
  if (!state.conv) await newChat();
  if (state.conv.model !== model) await patchConv({ model });

  input.value = ""; autoGrow();
  const box = $("messages");
  if (!state.conv.messages.length) box.innerHTML = "";
  state.conv.messages.push({ role: "user", content: text });
  const u = msgEl("user");
  u.insertAdjacentHTML("beforeend", `<div class="body"></div>`);
  u.querySelector(".body").textContent = text;
  box.appendChild(u);

  const a = msgEl("assistant");
  const body = document.createElement("div");
  body.className = "body cursor";
  a.appendChild(body);
  box.appendChild(a);
  const stick = () => { if (box.scrollHeight - box.scrollTop - box.clientHeight < 120) box.scrollTop = box.scrollHeight; };
  box.scrollTop = box.scrollHeight;

  let answer = "", thinking = "", thinkBox = null, pending = false;
  const paint = () => {
    pending = false;
    if (thinkBox) thinkBox.querySelector(".tbody").textContent = thinking;
    body.innerHTML = renderMarkdown(answer);
    stick();
  };
  const schedule = () => { if (!pending) { pending = true; requestAnimationFrame(paint); } };

  state.controller = new AbortController();
  setStreaming(true);
  try {
    const res = await fetch(`/api/conversations/${state.conv.id}/chat`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ content: text }), signal: state.controller.signal,
    });
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || res.statusText);
    await readNdjson(res, (o) => {
      if (o.thinking) {
        if (!thinkBox) { thinkBox = thinkingEl("", true); a.insertBefore(thinkBox, body); }
        thinking += o.thinking; schedule();
      }
      if (o.content) {
        if (thinkBox && thinkBox.open && !answer) thinkBox.open = false; // collapse once the answer starts
        answer += o.content; schedule();
      }
      if (o.notice) a.insertAdjacentHTML("beforeend", `<div class="notice">${esc(o.notice)}</div>`);
      if (o.error) a.insertAdjacentHTML("beforeend", `<div class="err">Error: ${esc(o.error)}</div>`);
      if (o.done && o.stats?.eval_count && o.stats?.eval_duration) {
        const tps = o.stats.eval_count / (o.stats.eval_duration / 1e9);
        a.insertAdjacentHTML("beforeend", `<div class="stats">${o.stats.eval_count} tokens · ${tps.toFixed(1)} tok/s</div>`);
      }
    });
  } catch (err) {
    if (err.name === "AbortError") a.insertAdjacentHTML("beforeend", `<div class="notice">Stopped.</div>`);
    else a.insertAdjacentHTML("beforeend", `<div class="err">Error: ${esc(err.message)}</div>`);
  }
  paint();
  body.classList.remove("cursor");
  if (answer || thinking) state.conv.messages.push({ role: "assistant", content: answer, thinking });
  state.controller = null;
  setStreaming(false);
  loadConvs(); // title / ordering may have changed
  input.focus();
}

function autoGrow() {
  const t = $("input");
  t.style.height = "auto";
  t.style.height = Math.min(t.scrollHeight, 240) + "px";
}

// ---------------- wiring ----------------

$("composer").addEventListener("submit", send);
$("input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
});
$("input").addEventListener("input", autoGrow);
$("stop").onclick = () => state.controller?.abort();
$("new-chat").onclick = newChat;
$("model-select").onchange = (e) => setConvModel(e.target.value);
$("think-toggle").onchange = async (e) => {
  localStorage.setItem("think", e.target.checked ? "1" : "0");
  await patchConv({ think: e.target.checked });
};
$("open-settings").onclick = () => { syncSettingsUI(); $("settings").classList.toggle("hidden"); };
$("rail-strip").onclick = () => { loadModels(); refreshInMemory(); showRail("models-card"); };
$("rail-close").onclick = () => { if (railShown()) toggleRail(); };    // » always hides
$("temperature").oninput = (e) => { $("temp-val").textContent = (+e.target.value).toFixed(2); };
$("save-settings").onclick = async () => {
  const fields = {
    system_prompt: $("system-prompt").value,
    temperature: +$("temperature").value,
    num_ctx: +$("num-ctx").value,
  };
  if (!state.conv) await newChat();
  const ctxChanged = state.conv.num_ctx !== fields.num_ctx;
  await patchConv(fields);
  $("settings").classList.add("hidden");
  if (ctxChanged) activateModel(state.conv.model); // reload now at the new context length
};
document.querySelectorAll("[data-close]").forEach((b) => {
  b.onclick = () => $(b.dataset.close).classList.add("hidden");
});
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  $("settings").classList.add("hidden");
  document.body.classList.remove("rail-on");        // the floating panel on narrow windows
});
document.querySelector("main").addEventListener("click", (e) => {   // a click beside the floating panel closes it
  if (!e.target.closest("#rail-strip, #ctx-mini")) document.body.classList.remove("rail-on");
});
if (localStorage.getItem("railOff")) document.body.classList.add("rail-off");
$("pull-form").addEventListener("submit", pullModel);
$("theme-select").value = localStorage.getItem("theme") || "system";
$("theme-select").onchange = (e) => {         // theme.js applies it on the next load, before the page draws
  const t = e.target.value;
  localStorage.setItem("theme", t);
  if (t === "system") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = t;
};
$("messages").addEventListener("click", (e) => {
  if (!e.target.classList.contains("copy")) return;
  navigator.clipboard.writeText(e.target.nextElementSibling.textContent);
  e.target.textContent = "Copied";
  setTimeout(() => (e.target.textContent = "Copy"), 1200);
});

(async function init() {
  syncSettingsUI();
  await checkHealth();
  await loadModels();
  await loadConvs();
  if (state.convs.length) await openConv(state.convs[0].id);
  else renderMessages();
  setInterval(checkHealth, 10000);
})();
