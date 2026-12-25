// Agent mode: one session per project folder. Renders the engine's event stream
// (the same events the CLI shows) and handles approvals. Uses helpers from app.js.

const AG = { sessions: [], cur: null, abort: null, block: null, blockText: "", cards: {}, asked: {}, menuSel: 0 };
const APPROVAL_PAUSE_MS = 600;   // approval buttons wake up after this, so a stray key can't approve

// ---------- mode switch ----------

function setUiMode(mode) {
  const agent = mode === "agent";
  localStorage.setItem("uiMode", mode);
  $("tab-chat").classList.toggle("active", !agent);
  $("tab-agent").classList.toggle("active", agent);
  $("tab-chat").setAttribute("aria-selected", String(!agent));
  $("tab-agent").setAttribute("aria-selected", String(agent));
  for (const id of ["messages", "composer", "chat-controls", "conv-list", "open-settings", "new-chat"]) $(id).classList.toggle("hidden", agent);
  for (const id of ["agent-view", "agent-list", "open-panel", "projects-h"]) $(id).classList.toggle("hidden", !agent);
  markSession();
  document.title = agent ? "pumila" : "pumila · Chat";
  if (agent) loadSessions();
}

// ---------- sessions ----------

async function loadSessions() {
  try { AG.sessions = await api("/api/agent/sessions"); } catch { AG.sessions = []; }
  renderSessionList();
  if (!AG.cur) showOpenForm();
}

// The session cards in the right panel (context, commands, tips) show only with a session open.
function markSession() {
  document.body.classList.toggle("has-session", localStorage.getItem("uiMode") !== "chat" && !!AG.cur);
}

function renderSessionList() {
  const ul = $("agent-list");
  ul.innerHTML = "";
  $("projects-h").classList.toggle("hidden", !AG.sessions.length || localStorage.getItem("uiMode") === "chat");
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
  markSession();
  $("agent-open").classList.remove("hidden");
  $("agent-session").classList.add("hidden");
  $("open-panel").open = true;
  const recent = JSON.parse(localStorage.getItem("agentRecent") || "[]");
  $("agent-recent").innerHTML = recent.length ? "<span class='hint'>Recent:</span> " : "";
  for (const p of recent) {
    const b = document.createElement("button");
    b.type = "button"; b.className = "chip"; b.textContent = p.replace(/[\\/]+$/, "").split(/[\\/]/).pop() || p; b.title = p;
    b.onclick = () => { reveal(p).catch((e) => { $("agent-open-error").textContent = e.message; }); };
    $("agent-recent").appendChild(b);
  }
  renderSessionList();
  const start = $("agent-path").value.trim() || recent[0];      // the last project, selected: Open reopens it
  (start ? reveal(start) : browse("")).catch(() => browse(""));
  $("agent-path").focus();
}

// ---------- folder browser ----------
// A tree like VS Code's explorer. A browser can't give a page the full path of a folder, so the server
// lists folder names (only), one folder at a time, as they're opened. Click a folder to select it and
// fold it open or shut; double-click or Enter opens it as the project. The tree's top is home (or the
// folder above the last project); ↑ and the path above it move the top.

const baseName = (p) => p.replace(/[\\/]+$/, "").split(/[\\/]/).pop() || p;
const FOLDER_SVG = '<svg class="ico" width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><path fill="currentColor" d="M1.5 3.5A1.5 1.5 0 0 1 3 2h3.2l1.6 1.6H13A1.5 1.5 0 0 1 14.5 5v7.5A1.5 1.5 0 0 1 13 14H3a1.5 1.5 0 0 1-1.5-1.5z"/></svg>';
const CHEVRON_SVG = '<svg class="chev" width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><path d="M4.2 2.5 7.8 6 4.2 9.5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>';

const TREE = { root: null, lists: new Map(), open: new Set(), selected: null };

async function listing(path) {             // a folder's listing, fetched once
  if (!TREE.lists.has(path)) TREE.lists.set(path, await api("/api/fs/dirs" + (path ? `?path=${encodeURIComponent(path)}` : "")));
  return TREE.lists.get(path);
}

// Make `path` the top of the tree (""/null: home). Throws if it can't be listed.
async function browse(path, select) {
  let r;
  try {
    r = await listing(path || "");
  } catch (e) {
    if (path) throw e;                 // the caller falls back to the home folder
    setBrowserNote(e.message, true);
    return;
  }
  if (!path) TREE.lists.set(r.path, r);
  TREE.root = r;
  AG.browsed = r;
  TREE.open.clear();
  renderCrumbs(r);
  $("browser-up").disabled = !r.parent;
  if (select) await selectFolder(select);
  else { TREE.selected = null; showSelection(r); }
  renderTree();
}

// Show a project folder: the tree's top is the folder above it, and it's selected (Open opens it).
async function reveal(path) {
  const r = await listing(path);
  await browse(r.parent || r.path, r.parent ? r.path : null);
}

function renderCrumbs(r) {
  const crumbs = $("browser-crumbs");
  crumbs.innerHTML = "";
  r.crumbs.forEach((c, i) => {
    if (i > 1 || (i === 1 && !/[\\/]$/.test(r.crumbs[0].name))) crumbs.insertAdjacentHTML("beforeend", '<span class="sep">/</span>');
    const b = document.createElement("button");
    b.type = "button"; b.textContent = c.name; b.title = c.path;
    b.onclick = () => browse(c.path).catch((err) => setBrowserNote(err.message, true));
    crumbs.appendChild(b);
  });
  crumbs.scrollLeft = crumbs.scrollWidth;      // the current folder, not the root, when the path is long
}

// The rows on show, in order: [{dir, level, parent}], with notes and "more" rows as {text, level}.
function visibleRows() {
  const rows = [];
  const walk = (r, level, parent) => {
    for (const d of r.dirs) {
      rows.push({ dir: d, level, parent });
      if (!TREE.open.has(d.path)) continue;
      const sub = TREE.lists.get(d.path);
      if (!sub) rows.push({ text: "Loading…", level: level + 1 });
      else {
        if (sub.error) rows.push({ text: sub.error, level: level + 1, err: true });
        walk(sub, level + 1, d.path);
        if (sub.more) rows.push({ text: `…and ${sub.more} more. Type the path above to reach one.`, level: level + 1 });
      }
    }
  };
  walk(TREE.root, 0, null);
  return rows;
}

function renderTree() {
  const ul = $("browser-list");
  const r = TREE.root;
  ul.innerHTML = "";
  ul.removeAttribute("aria-activedescendant");
  if (!r) return;
  if (r.error) ul.insertAdjacentHTML("beforeend", `<li class="empty err">${esc(r.error)}</li>`);
  for (const row of visibleRows()) {
    const li = document.createElement("li");
    li.style.paddingLeft = `${6 + row.level * 14}px`;
    if (row.text) {
      li.className = "empty" + (row.err ? " err" : "");
      li.style.paddingLeft = `${26 + row.level * 14}px`;
      li.textContent = row.text;
      ul.appendChild(li);
      continue;
    }
    const d = row.dir;
    const sub = TREE.lists.get(d.path);
    const open = TREE.open.has(d.path);
    const leaf = sub && !sub.dirs.length && !sub.error;
    li.dataset.path = d.path;
    li.id = `tree-${ul.children.length}`;
    li.title = d.path;
    li.setAttribute("role", "treeitem");
    li.setAttribute("aria-level", row.level + 1);
    li.setAttribute("aria-selected", String(d.path === TREE.selected));
    if (!leaf) li.setAttribute("aria-expanded", String(open));
    li.classList.toggle("selected", d.path === TREE.selected);
    li.classList.toggle("open", open);
    li.innerHTML = `<span class="twisty${leaf ? " leaf" : ""}">${CHEVRON_SVG}</span>${FOLDER_SVG}`
      + `<span class="name">${esc(d.name)}</span>${(sub ? sub.git : d.git) ? '<span class="badge">git</span>' : ""}`;
    li.onclick = () => { ul.focus(); clickFolder(d.path); };
    li.ondblclick = (e) => { e.preventDefault(); openSelected(); };
    ul.appendChild(li);
    if (d.path === TREE.selected) ul.setAttribute("aria-activedescendant", li.id);
  }
  if (!r.dirs.length && !r.error) ul.insertAdjacentHTML("beforeend", `<li class="empty">No folders inside${r.can_open ? ". Open it with the button below." : "."}</li>`);
  if (r.more) ul.insertAdjacentHTML("beforeend", `<li class="empty">…and ${r.more} more. Type the path above to reach one.</li>`);
}

function focusSelected() {             // the list keeps the focus; the selected row is scrolled into view
  $("browser-list").querySelector("li.selected")?.scrollIntoView({ block: "nearest" });
}

async function selectFolder(path) {
  TREE.selected = path;
  renderTree();
  if (!TREE.lists.has(path)) $("agent-path").value = "";      // Open waits for the folder's own listing
  try {
    showSelection(await listing(path));
  } catch (err) {
    setBrowserNote(err.message, true);
  }
  renderTree();
}

async function setOpen(path, open) {
  if (open) {
    TREE.open.add(path);
    renderTree();
    try { await listing(path); } catch (err) { TREE.open.delete(path); setBrowserNote(err.message, true); }
  } else TREE.open.delete(path);
  renderTree();
}

async function clickFolder(path) {          // VS Code: a click selects a folder and folds it open or shut
  const wasOpen = TREE.open.has(path);
  await selectFolder(path);
  await setOpen(path, !wasOpen);
  focusSelected();
}

function openSelected() {
  if ($("agent-path").value.trim()) $("agent-open-form").requestSubmit();
}

// Keys go to the list, not the rows (which are redrawn), so quick presses aren't lost.
async function treeKey(e) {
  const rows = visibleRows().filter((x) => x.dir);
  let i = rows.findIndex((x) => x.dir.path === TREE.selected);
  if (i < 0) {                                 // nothing selected yet: the first key selects the first row
    if (rows.length && ["ArrowDown", "ArrowUp", "Home", "End"].includes(e.key)) {
      e.preventDefault();
      await selectFolder(rows[e.key === "End" || e.key === "ArrowUp" ? rows.length - 1 : 0].dir.path);
      focusSelected();
    }
    return;
  }
  const row = rows[i];
  const path = row.dir.path;
  const sub = TREE.lists.get(path);
  const go = async (p) => { if (p) { await selectFolder(p); focusSelected(); } };
  switch (e.key) {
    case "ArrowDown": await go(rows[i + 1]?.dir.path); break;
    case "ArrowUp": await go(rows[i - 1]?.dir.path); break;
    case "ArrowRight":
      if (!TREE.open.has(path)) { await setOpen(path, true); focusSelected(); }
      else if (sub?.dirs.length) await go(sub.dirs[0].path);
      break;
    case "ArrowLeft":
      if (TREE.open.has(path)) { await setOpen(path, false); focusSelected(); }
      else await go(row.parent);
      break;
    case "Home": await go(rows[0]?.dir.path); break;
    case "End": await go(rows[rows.length - 1]?.dir.path); break;
    case " ": await setOpen(path, !TREE.open.has(path)); focusSelected(); break;
    case "Enter": openSelected(); break;
    default: return;
  }
  e.preventDefault();
}

// The folder Open will open: the selected one, or the top of the tree when nothing is selected.
function showSelection(r) {
  setBrowserNote(r.note, false);
  $("agent-path").value = r.can_open ? r.path : "";
  updateOpenButton();
}

function updateOpenButton() {
  const path = $("agent-path").value.trim();
  const b = $("agent-open-btn");
  b.disabled = !path;
  b.textContent = path ? `Open ${baseName(path)}` : "Open folder";
  b.title = path || "Too broad to open: choose a project folder in the tree";
}

function setBrowserNote(text, isError) {
  const n = $("browser-note");
  n.textContent = text || "";
  n.classList.toggle("hidden", !text);
  n.classList.toggle("err", !!isError);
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
  markSession();
  $("open-panel").open = false;               // the conversation gets the room; the panel reopens on a click
  $("agent-open").classList.add("hidden");
  $("agent-session").classList.remove("hidden");
  $("agent-log").innerHTML = "";
  AG.block = null; AG.cards = {}; AG.asked = {};
  if (AG.cur.last_task) {
    logLine("notice", `Working in ${AG.cur.workspace}. Earlier output from this session isn't shown after a reload, but the agent remembers the conversation.`);
  } else showWelcome();
  renderBar();
  renderSessionList();
  refreshContext();
  $("agent-input").focus();
}

const EXAMPLES = ["Explain how this project is laid out", "Find and fix the failing test", "Add a --version flag"];

function showWelcome() {
  const div = document.createElement("div");
  div.className = "ag-hello";
  div.innerHTML = `<h2>What should pumila do in ${esc(AG.cur.name)}?</h2>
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

// ---------- context meter ----------
// Measured as the trimmer measures it (GET .../context), so the bar reaches the end exactly when a
// trim happens. Refreshed after each tool result and at the end of a run.

const CTX_PARTS = [["instructions", "pumila's instructions"], ["project", "project file"], ["user", "your messages"],
  ["replies", "the model's replies and calls"], ["tool_results", "tool output"], ["summary", "summary of earlier steps"]];
const fmtK = (n) => n >= 10000 ? `${(n / 1000).toFixed(1)}K` : n.toLocaleString();

async function refreshContext() {
  if (!AG.cur) return;
  if (AG.ctxBusy) { AG.ctxAgain = true; return; }
  AG.ctxBusy = true;
  const id = AG.cur.id;
  try {
    const c = await api(`/api/agent/sessions/${id}/context`);
    if (AG.cur?.id === id) renderContext(c);
  } catch { /* the session may be gone; the next refresh tries again */ }
  AG.ctxBusy = false;
  if (AG.ctxAgain) { AG.ctxAgain = false; refreshContext(); }
}

function renderContext(c) {
  AG.ctx = c;
  const pct = Math.min(100, Math.round(c.used / c.budget * 100));
  $("ctx-numbers").textContent = `${fmtK(c.used)} of ${fmtK(c.budget)}`;
  $("ctx-budget-label").textContent = `trims at ${fmtK(c.budget)}`;
  const segs = $("ctx-bar").querySelector(".segs");
  segs.innerHTML = "";
  let left = 100;
  for (const [k, label] of CTX_PARTS) {
    const w = Math.min(left, c.parts[k] / c.budget * 100);
    if (w <= 0) continue;
    left -= w;
    segs.insertAdjacentHTML("beforeend", `<i class="c-${k}" style="width:${w}%" title="${esc(label)}: ${c.parts[k].toLocaleString()} tokens"></i>`);
  }
  $("ctx-bar").querySelector(".trim-to").style.left = `${c.trim_to / c.budget * 100}%`;
  $("ctx-bar").setAttribute("aria-label", `Context ${pct}% full: ${c.used} of ${c.budget} tokens`);
  $("ctx-legend").innerHTML = CTX_PARTS.filter(([k]) => c.parts[k] > 0).map(([k, label]) =>
    `<li><span><span class="sw c-${k}"></span>${esc(label)}${k === "project" && c.project_file ? ` (${esc(c.project_file)})` : ""}</span>
     <span class="n">${c.parts[k].toLocaleString()}</span></li>`).join("");
  $("ctx-explain").textContent = `The window holds ${c.num_ctx.toLocaleString()} tokens: ${c.tools.toLocaleString()} for tool `
    + `definitions, ${c.reserve.toLocaleString()} kept free for the reply, and ${c.budget.toLocaleString()} for the conversation. `
    + `When the conversation fills its share, old tool output is cut back to the line (${fmtK(c.trim_to)}); `
    + "if that isn't enough, earlier steps are summarised. Counts are estimates, corrected by Ollama's own count after each reply.";
  const items = $("ctx-items");
  items.classList.toggle("hidden", !c.items.length);
  items.querySelector("ul").innerHTML = c.items.map((i) =>
    `<li title="${esc(i.label)}">${i.tokens.toLocaleString()} · ${esc(i.label)}</li>`).join("");
  $("ctx-mini").querySelector(".mini-bar span").style.width = `${pct}%`;
  $("ctx-mini").querySelector(".mini-pct").textContent = `${pct}%`;
  $("ctx-mini").classList.toggle("high", pct >= 80);
  $("ctx-mini").title = `Context window ${pct}% full (${c.used.toLocaleString()} of ${c.budget.toLocaleString()} tokens). Click for details`;
}

// ---------- commands ----------
// Typed as "/name args" in the task box, like the CLI and editors. Only a known first word is a
// command: a task may start with a path.

const WEB_COMMANDS = [
  ["/undo", "", "restore files to before the agent's last turn"],
  ["/clear", "", "start a new conversation (keeps undo history)"],
  ["/compact", "[focus]", "summarise the conversation so far to free space"],
  ["/context", "[size]", "show what fills the context window, or set its size (/context 32k)"],
  ["/btw", "question", "ask about the conversation so far; the answer isn't kept in it"],
  ["/mode", "[mode]", "show or set approvals: read-only, ask, auto-edit or full-auto"],
  ["/model", "[name]", "show or switch the model; /model auto lets the router choose"],
  ["/think", "", "turn thinking on or off (slower, often better for tricky tasks)"],
  ["/help", "", "list commands and tips"],
];
const ANYTIME = new Set(["/context", "/help"]);

function renderCommandList() {
  $("cmd-list").innerHTML = "";
  for (const [name, args, desc] of WEB_COMMANDS) {
    const li = document.createElement("li");
    li.innerHTML = `<button type="button" title="Put ${esc(name)} in the task box">${esc(name)}${args ? " " + esc(args) : ""}</button><span>${esc(desc)}</span>`;
    li.querySelector("button").onclick = () => {
      $("agent-input").value = name + (args ? " " : "");
      $("agent-input").focus();
      updateSlashMenu();
    };
    $("cmd-list").appendChild(li);
  }
}

function slashMatches() {
  const v = $("agent-input").value;
  if (!v.startsWith("/") || v.includes("\n")) return [];
  const word = v.split(/\s/)[0];
  if (/\s/.test(v)) return WEB_COMMANDS.filter(([n, a]) => n === word && a);    // show the argument hint
  return WEB_COMMANDS.filter(([n]) => n.startsWith(word));
}

function updateSlashMenu() {
  const menu = $("slash-menu");
  const found = slashMatches();
  menu.classList.toggle("hidden", !found.length);
  AG.menuSel = Math.min(AG.menuSel, Math.max(0, found.length - 1));
  menu.innerHTML = "";
  found.forEach(([name, args, desc], i) => {
    const row = document.createElement("div");
    row.setAttribute("role", "option");
    row.className = i === AG.menuSel ? "sel" : "";
    row.innerHTML = `<b>${esc(name)}${args ? " " + esc(args) : ""}</b><span>${esc(desc)}</span>`;
    row.onmousedown = (e) => { e.preventDefault(); completeSlash(name, args); };
    menu.appendChild(row);
  });
}

function completeSlash(name, args) {
  $("agent-input").value = name + (args ? " " : "");
  AG.menuSel = 0;
  updateSlashMenu();
  $("agent-input").focus();
}

async function runCommand(name, arg) {
  const echo = logLine("cmd", `${name}${arg ? " " + arg : ""}`);
  echo.classList.add("ag-user", "msg");
  if (AG.abort && !(ANYTIME.has(name) && !(name === "/context" && arg))) { logLine("err", "Wait for the task to finish, or stop it, first."); return; }
  switch (name) {
    case "/undo": return doUndo();
    case "/clear": return doClear();
    case "/compact": return doCompact(arg);
    case "/btw": return doBtw(arg);
    case "/context": {
      if (arg) {
        try {
          const r = await api(`/api/agent/sessions/${AG.cur.id}/context`, { method: "POST", body: { size: arg } });
          AG.cur = r;
          renderBar();
          logLine("notice", r.message);
        } catch (e) { logLine("err", e.message); }
        refreshContext();
        return;
      }
      showRail("ctx-card");
      await refreshContext();
      const c = AG.ctx;
      if (c) logLine("notice", `Context: ${c.used.toLocaleString()} of ${c.budget.toLocaleString()} tokens (${Math.round(c.used / c.budget * 100)}%). Details are in the panel.`);
      return;
    }
    case "/help": showRail("cmd-card"); return;
    case "/think":
      await patchSession({ think: !AG.cur.think });
      logLine("notice", `Thinking is ${AG.cur.think ? "on" : "off"}.`);
      return;
    case "/mode": {
      const modes = [...$("agent-mode").options].map((o) => o.value);
      if (!arg) { logLine("notice", `Mode: ${AG.cur.mode}. Choose one of: ${modes.join(", ")}.`); return; }
      if (!modes.includes(arg)) { logLine("err", `No mode "${arg}". Choose one of: ${modes.join(", ")}.`); return; }
      await patchSession({ mode: arg });
      refreshContext();
      logLine("notice", `Mode: ${AG.cur.mode}.`);
      return;
    }
    case "/model": {
      const names = ["auto", ...state.models.map((m) => m.name)];
      if (!arg) { logLine("notice", `Model: ${AG.cur.auto ? `auto (last: ${AG.cur.model})` : AG.cur.model}. Installed: ${names.slice(1).join(", ") || "none"}.`); return; }
      if (!names.includes(arg)) { logLine("err", `"${arg}" isn't installed. Installed: ${names.slice(1).join(", ") || "none"}.`); return; }
      $("agent-model").value = arg;
      await $("agent-model").onchange({ target: $("agent-model") });
      logLine("notice", `Model: ${arg}.`);
      return;
    }
  }
}

// ---------- what's new ----------

async function loadWhatsNew() {
  let n;
  try { n = await api("/api/whats-new"); } catch { return; }
  if (!n.version) return;
  const fresh = localStorage.getItem("seenVersion") !== n.version;
  const items = n.sections.flatMap((s) => s.items.map((t) => ({ kind: s.title, t })));
  const li = (x) => `<li><b>${esc(x.kind)}:</b> ${inlineMd(esc(x.t))}</li>`;
  const html = `<summary><h3><span>What's new <span class="ver">in ${esc(n.version)}</span></span>`
    + `${fresh ? '<span class="new-dot" title="New since you last looked"></span>' : ""}</h3></summary>`
    + `<ul>${items.slice(0, 3).map(li).join("")}</ul>`
    + (items.length > 3 ? `<details><summary class="hint">${items.length - 3} more</summary><ul>${items.slice(3).map(li).join("")}</ul></details>` : "")
    + '<p class="hint"><a href="https://github.com/wchawkins/pumila/blob/main/CHANGELOG.md" target="_blank" rel="noopener">Full changelog</a></p>';
  document.querySelectorAll(".whats-new").forEach((el) => { el.innerHTML = html; el.classList.remove("hidden"); });
  localStorage.setItem("seenVersion", n.version);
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
  if (name === "read_web") return (a.url || "") + (a.part ? ` (part ${a.part})` : "");
  if (name === "browser") return [a.action, a.url || a.ref, a.text && JSON.stringify(a.text)].filter(Boolean).join(" ").slice(0, 100);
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
          <button data-d="always" disabled>Always allow ${esc(ev.name)}${ev.always_for ? ` on ${esc(ev.always_for)}` : ""}</button>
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
      refreshContext();
      break;
    }
    case "notice": logLine("notice", ev.text); refreshContext(); break;
    case "route": logLine("route", `→ ${ev.model}: ${ev.reason}`); break;
    case "error": logLine("err", ev.message); break;
    case "done": {
      const s = ev.stats || {};
      const rate = s.eval_seconds ? ` · ${(s.eval_count / s.eval_seconds).toFixed(0)} tok/s` : "";
      const label = { complete: "✓ done", step_limit: "■ step limit reached", stopped: "■ stopped", error: "■ stopped on error" }[ev.reason] || ev.reason;
      // A run stopped from the page ends without the server's counts: don't show "0 steps · 0 tokens".
      const counts = ev.stats && Object.keys(ev.stats).length ? ` · ${ev.steps} steps · ${s.eval_count || 0} tokens${rate}` : "";
      logLine(`done ${ev.reason}`, `${label}${counts}`);
      // An approval still waiting is over too: its buttons would only say "No pending approval".
      for (const card of Object.values(AG.asked)) {
        if (card.dataset.decided) continue;
        card.dataset.decided = "1";
        card.classList.add("denied");
        card.querySelector(".approval-actions").innerHTML = `<span class="hint">Not run: the task ${ev.reason === "complete" ? "ended" : "was stopped"} first</span>`;
      }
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
  if (!task || !AG.cur) return;
  const word = task.split(/\s/)[0];
  if (WEB_COMMANDS.some(([n]) => n === word)) {
    input.value = "";
    updateSlashMenu();
    await runCommand(word, task.slice(word.length).trim());
    return;
  }
  if (AG.abort) return;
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
  refreshContext();
  input.focus();
}

function setAgentBusy(on) {
  $("agent-run").classList.toggle("hidden", on);
  $("agent-stop").classList.toggle("hidden", !on);
  $("agent-stop").title = "Stop (Esc)";
  for (const id of ["agent-model", "agent-mode", "agent-think", "agent-undo", "agent-clear", "ctx-compact"]) $(id).disabled = on;
}

async function doCompact(focus) {
  setAgentBusy(true);                           // no Stop: a summary can't be stopped halfway
  $("agent-stop").classList.add("hidden");
  $("agent-run").classList.remove("hidden");
  $("agent-run").disabled = true;
  const working = logLine("working", "Summarising the conversation…");
  try {
    const r = await api(`/api/agent/sessions/${AG.cur.id}/compact`, { method: "POST", body: { focus: focus || "" } });
    logLine("notice", r.compacted
      ? `Compacted: about ${r.before.toLocaleString()} → ${r.after.toLocaleString()} tokens.`
      : "There's too little conversation to summarise yet.");
  } catch (e) { logLine("err", e.message); }
  working.remove();
  setAgentBusy(false);
  $("agent-run").disabled = false;
  refreshContext();
}

async function doBtw(question) {
  if (!question) {
    logLine("notice", "Usage: /btw your question. It's answered from the conversation so far, without tools, and the answer isn't kept in it.");
    return;
  }
  AG.abort = new AbortController();             // Stop and Esc work as for a task
  setAgentBusy(true);
  const working = logLine("working", "Thinking…");
  let failed = false, stopped = false;
  try {
    const res = await fetch(`/api/agent/sessions/${AG.cur.id}/btw`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question }), signal: AG.abort.signal,
    });
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || res.statusText);
    await readNdjson(res, (ev) => {
      working.remove();
      if (ev.type === "done") { stopped = true; return; }        // only sent when it was stopped
      failed ||= ev.type === "error";
      renderEvent(ev);
    });
  } catch (err) {
    if (err.name === "AbortError") stopped = true;
    else { failed = true; logLine("err", err.message); }
  }
  working.remove();
  AG.block = null;
  if (stopped) logLine("notice", "Stopped.");
  else if (!failed) logLine("notice", "A side answer: it isn't kept in the conversation.");
  AG.abort = null;
  setAgentBusy(false);
  $("agent-input").focus();
}

async function doUndo() {
  try {
    const r = await api(`/api/agent/sessions/${AG.cur.id}/undo`, { method: "POST" });
    logLine("notice", r.restored.length ? `Restored: ${r.restored.join(", ")}` : "Nothing had changed since that checkpoint.");
    if (r.note) logLine("notice", r.note);
  } catch (e) { logLine("err", e.message); }
  AG.cur = await api(`/api/agent/sessions/${AG.cur.id}`);
  renderBar();
  refreshContext();
}

async function doClear() {
  await api(`/api/agent/sessions/${AG.cur.id}/clear`, { method: "POST" });
  $("agent-log").innerHTML = "";
  logLine("notice", "Started a new conversation in this folder.");
  showWelcome();
  refreshContext();
}

// ---------- wiring ----------

$("tab-chat").onclick = () => setUiMode("chat");
$("tab-agent").onclick = () => setUiMode("agent");
$("agent-open-form").addEventListener("submit", createSession);
$("agent-composer").addEventListener("submit", runTask);
$("agent-input").addEventListener("input", updateSlashMenu);
$("agent-input").addEventListener("blur", () => $("slash-menu").classList.add("hidden"));
$("agent-input").addEventListener("keydown", (e) => {
  const open = !$("slash-menu").classList.contains("hidden");
  const found = open ? slashMatches() : [];
  if (open && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
    e.preventDefault();
    AG.menuSel = (AG.menuSel + (e.key === "ArrowDown" ? 1 : found.length - 1)) % found.length;
    updateSlashMenu();
    return;
  }
  if (open && e.key === "Tab" && found.length) {
    e.preventDefault();
    completeSlash(found[AG.menuSel][0], found[AG.menuSel][1]);
    return;
  }
  if (open && e.key === "Escape") { e.preventDefault(); e.stopPropagation(); $("slash-menu").classList.add("hidden"); return; }
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    const word = $("agent-input").value.trim().split(/\s/)[0];
    if (open && found.length && !WEB_COMMANDS.some(([n]) => n === word)) {
      // Fill in the command only: a habitual Enter after "/" must not run /undo or /clear unseen.
      completeSlash(found[AG.menuSel][0], found[AG.menuSel][1]);
      return;
    }
    runTask();
  }
});
document.addEventListener("keydown", (e) => {      // Esc stops a run, unless a dialog is open to close
  if (e.key !== "Escape" || !AG.abort) return;
  if (!$("settings").classList.contains("hidden")) return;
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
$("agent-mode").onchange = async (e) => { await patchSession({ mode: e.target.value }); refreshContext(); };
$("agent-think").onchange = (e) => patchSession({ think: e.target.checked });
$("agent-undo").onclick = doUndo;
$("agent-clear").onclick = async () => {
  const b = $("agent-clear");
  if (b.dataset.armed !== "1") {              // two clicks: the agent forgets this conversation
    b.dataset.armed = "1"; b.textContent = "Clear the conversation?"; b.classList.add("danger");
    setTimeout(() => { b.dataset.armed = ""; b.textContent = "Clear"; b.classList.remove("danger"); }, 4000);
    return;
  }
  b.dataset.armed = ""; b.textContent = "Clear"; b.classList.remove("danger");
  await doClear();
};
$("ctx-mini").onclick = toggleRail;
$("agent-path").addEventListener("input", updateOpenButton);
$("agent-path").addEventListener("change", (e) => {     // a typed path: show it in the browser too
  if (e.target.value.trim()) reveal(e.target.value.trim()).catch((err) => setBrowserNote(err.message, true));
});
$("ctx-compact").onclick = () => doCompact("");
$("browser-list").tabIndex = 0;
$("browser-list").onkeydown = treeKey;
$("browser-up").onclick = () => AG.browsed?.parent && browse(AG.browsed.parent, AG.browsed.path)
  .catch((err) => setBrowserNote(err.message, true));
renderCommandList();
loadWhatsNew();

setUiMode(localStorage.getItem("uiMode") === "chat" ? "chat" : "agent");   // Agent is the main page
