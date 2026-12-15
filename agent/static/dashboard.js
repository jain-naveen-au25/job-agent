// Job Agent dashboard. All text goes into the page via textContent, never innerHTML.
"use strict";

const PAGE_SIZE = 25;
const state = { offset: 0, total: 0, meta: null, openKey: null, polling: false, lastTaskName: "" };
const $ = (id) => document.getElementById(id);

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) if (c !== null && c !== undefined && c !== false)
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  return node;
}

async function api(path, body) {
  const opts = body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  };
  const res = await fetch(path, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `${res.status} ${res.statusText}`);
  return data;
}

function toast(msg) {
  const t = $("toast");
  t.textContent = msg;
  t.classList.remove("hidden");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => t.classList.add("hidden"), 3500);
}

function scoreClass(s) {
  if (s === null || s === undefined) return "";
  return s >= (state.meta?.min_score ?? 70) ? "good" : s >= 50 ? "mid" : "bad";
}

function fmtDate(s) {
  if (!s) return "";
  const d = new Date(s);
  return isNaN(d) ? s.slice(0, 10) : d.toLocaleDateString(undefined, { day: "numeric", month: "short" });
}

// ---------- stats + filter options
async function loadStats() {
  const m = await api("/api/stats");
  const first = !state.meta;
  state.meta = m;
  const by = m.by_status || {};
  const tiles = [
    ["All jobs", m.total, { status: "" }],
    ["New", by.new || 0, { status: "new" }],
    ["Good matches", by.scored || 0, { status: "scored" }],
    ["Prepared", by.prepared || 0, { status: "prepared" }],
    ["Gmail drafts", by.drafted || 0, { status: "drafted" }],
    ["Shortlisted", m.starred, { starred: true }],
    ["Skipped", by.skipped || 0, { status: "skipped" }],
  ];
  $("stats").replaceChildren(...tiles.map(([label, n, f]) => el("button", {
    class: "stat", type: "button",
    onclick: () => { $("f-status").value = f.status ?? ""; $("f-starred").checked = !!f.starred;
                     $("f-last").checked = false; resetAndLoad(); },
  }, el("b", { text: n }), el("span", { text: label }))));

  if (first) {
    for (const s of m.statuses) $("f-status").append(el("option", { value: s, text: s }));
    $("live-roles").value = m.config.roles.join(", ");
    $("live-locations").value = m.config.locations.join(", ");
    const box = $("live-sources");
    for (const [name, enabled] of Object.entries(m.live_sources)) {
      box.append(el("label", { class: "check" },
        el("input", { type: "checkbox", value: name, checked: enabled || name === "remotive" }),
        name, name === "linkedin" ? el("small", { text: "(slow, may get IP-blocked)" }) : null));
    }
  }
  const src = $("f-source"), cur = src.value;
  src.replaceChildren(el("option", { value: "", text: "All sources" }),
    ...m.sources.map((s) => el("option", { value: s, text: s })));
  src.value = cur;
  $("f-last").parentElement.title = `${m.last_search_count} jobs from your latest live search`;
}

// ---------- job list
function filters() {
  const p = new URLSearchParams({ sort: $("f-sort").value, limit: PAGE_SIZE, offset: state.offset });
  const q = $("f-q").value.trim();
  if (q) p.set("q", q);
  if ($("f-status").value) p.set("status", $("f-status").value);
  if ($("f-source").value) p.set("source", $("f-source").value);
  if ($("f-score").value) p.set("min_score", $("f-score").value);
  if ($("f-starred").checked) p.set("starred", "1");
  if ($("f-last").checked) p.set("last_search", "1");
  return p;
}

async function loadJobs() {
  const data = await api(`/api/jobs?${filters()}`);
  state.total = data.total;
  $("count").textContent = `${data.total} job${data.total === 1 ? "" : "s"}`;
  const list = $("results");
  if (!data.jobs.length) {
    list.replaceChildren(el("li", { class: "empty",
      text: state.meta?.total ? "No jobs match these filters." : "No jobs yet. Use “Search job boards” above to find some." }));
  } else {
    list.replaceChildren(...data.jobs.map(jobRow));
  }
  const page = Math.floor(state.offset / PAGE_SIZE) + 1, pages = Math.max(1, Math.ceil(data.total / PAGE_SIZE));
  $("page").textContent = `Page ${page} of ${pages}`;
  $("prev").disabled = state.offset === 0;
  $("next").disabled = state.offset + PAGE_SIZE >= data.total;
}

function starButton(j, onChange) {
  return el("button", {
    class: `star${j.starred ? " on" : ""}`, type: "button",
    title: j.starred ? "Remove from shortlist" : "Shortlist",
    "aria-label": j.starred ? "Remove from shortlist" : "Shortlist",
    onclick: async (e) => {
      e.stopPropagation();
      try {
        await api("/api/job/star", { key: j.key, starred: !j.starred });
        await refresh();
        onChange?.();
      } catch (err) { toast(err.message); }
    },
  }, j.starred ? "★" : "☆");
}

function jobRow(j) {
  return el("li", { class: "job", tabindex: "0", onclick: () => openJob(j.key),
                    onkeydown: (e) => { if (e.key === "Enter") openJob(j.key); } },
    starButton(j),
    el("span", { class: `score ${scoreClass(j.score)}`, title: j.score_reason || "Not scored yet",
                 text: j.score ?? "–" }),
    el("div", {},
      el("h3", { text: j.title }),
      el("div", { class: "meta", text: [j.company, j.location].filter(Boolean).join(" · ") }),
      el("div", { class: "snippet", text: j.score_reason || j.description })),
    el("div", { class: "right" },
      el("span", { class: `chip ${j.status}`, text: j.status }),
      el("span", { class: "meta", text: [j.source, fmtDate(j.posted_at)].filter(Boolean).join(" · ") })));
}

// ---------- detail drawer
async function openJob(key) {
  state.openKey = key;
  let j;
  try { j = await api(`/api/job?${new URLSearchParams({ key })}`); }
  catch (err) { toast(err.message); return; }
  const busy = state.polling;
  const fileUrl = (name) => `/api/job/file?${new URLSearchParams({ key, name })}`;
  const skipped = j.status === "skipped";

  $("drawer-body").replaceChildren(
    el("h2", { text: j.title }),
    el("div", { class: "meta", text: [j.company, j.location].filter(Boolean).join(" · ") }),
    el("div", { class: "actions" },
      starButton(j, () => openJob(key)),
      j.url ? el("a", { class: "btn", href: j.url, target: "_blank", rel: "noopener noreferrer", text: "Open posting ↗" }) : null,
      el("button", { class: "btn primary", type: "button", disabled: busy,
        title: busy ? "Wait for the running task to finish" : "Tailor resume, find recruiter, draft email",
        text: ["prepared", "drafted"].includes(j.status) ? "Prepare again" : "Prepare application",
        onclick: () => startTask("/api/job/prepare", { key }, `Preparing ${j.title} @ ${j.company}`) }),
      el("button", { class: "btn", type: "button", text: skipped ? "Restore" : "Skip",
        onclick: async () => {
          try { await api("/api/job/skip", { key, skip: !skipped }); await refresh(); openJob(key); }
          catch (err) { toast(err.message); }
        } })),
    el("dl", {},
      el("dt", { text: "Score" }), el("dd", {},
        el("span", { class: `score ${scoreClass(j.score)}`, text: j.score ?? "–" }), " ", j.score_reason || "Not scored yet"),
      el("dt", { text: "Status" }), el("dd", {}, el("span", { class: `chip ${j.status}`, text: j.status }), " ", j.note || ""),
      el("dt", { text: "Source" }), el("dd", { text: j.source }),
      el("dt", { text: "Posted" }), el("dd", { text: fmtDate(j.posted_at) || "unknown" }),
      j.contact_email ? [el("dt", { text: "Contact" }),
        el("dd", { text: `${j.contact_name ? j.contact_name + " · " : ""}${j.contact_email}` })] : null,
      j.files.length ? [el("dt", { text: "Files" }), el("dd", { class: "files" },
        j.files.map((f) => el("a", { href: fileUrl(f), target: "_blank", rel: "noopener", text: f })))] : null),
    el("h3", { text: "Job description" }),
    el("div", { class: "desc", text: j.description || "No description." }));
  $("drawer").classList.remove("hidden");
}

function closeDrawer() { state.openKey = null; $("drawer").classList.add("hidden"); }

// ---------- background tasks
async function startTask(path, body, title) {
  try {
    await api(path, body);
    showTask(title, true);
    poll();
  } catch (err) { toast(err.message); }
}

function showTask(title, running) {
  $("task").classList.remove("hidden");
  $("task-title").replaceChildren(running ? el("span", { class: "spinner" }) : "", title);
  $("score-btn").disabled = running;
  document.querySelector("#live-form button[type=submit]").disabled = running;
}

async function poll() {
  if (state.polling) return;
  state.polling = true;
  try {
    for (;;) {
      const t = await api("/api/task");
      $("task-log").textContent = t.log.join("\n");
      $("task-log").scrollTop = 1e9;
      if (!t.running) { finishTask(t); break; }
      showTask(taskLabel(t.name), true);
      await new Promise((r) => setTimeout(r, 1500));
    }
  } catch (err) { toast(err.message); }
  finally { state.polling = false; }
}

function taskLabel(name) {
  return { search: "Searching job boards…", score: "Scoring with Claude…", prepare: "Preparing application…" }[name] || "Working…";
}

async function finishTask(t) {
  let msg = "Done.";
  if (t.error) msg = `Failed: ${t.error}`;
  else if (t.name === "search" && t.result) msg = `Search done: ${t.result.found} results, ${t.result.new} new.`;
  else if (t.name === "score") msg = "Scoring done.";
  else if (t.name === "prepare" && t.result) msg = `Application ${t.result.status}.`;
  showTask(msg, false);
  if (t.name === "search" && !t.error) {
    $("f-last").checked = true; $("f-status").value = ""; $("f-starred").checked = false;
    state.offset = 0;
  }
  await refresh();
  if (state.openKey) openJob(state.openKey);
  toast(msg);
}

// ---------- wiring
async function refresh() {
  try { await Promise.all([loadStats(), loadJobs()]); }
  catch (err) { toast(err.message); }
}

function resetAndLoad() { state.offset = 0; loadJobs().catch((e) => toast(e.message)); }

function debounce(fn, ms) { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; }

$("f-q").addEventListener("input", debounce(resetAndLoad, 300));
for (const id of ["f-status", "f-source", "f-score", "f-sort", "f-starred", "f-last"])
  $(id).addEventListener("change", resetAndLoad);
$("prev").addEventListener("click", () => {
  state.offset = Math.max(0, state.offset - PAGE_SIZE); loadJobs().catch((e) => toast(e.message)); });
$("next").addEventListener("click", () => {
  state.offset += PAGE_SIZE; loadJobs().catch((e) => toast(e.message)); });
$("drawer-close").addEventListener("click", closeDrawer);
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeDrawer(); });
$("task-toggle").addEventListener("click", () => {
  const log = $("task-log");
  log.classList.toggle("hidden");
  $("task-toggle").textContent = log.classList.contains("hidden") ? "Show log" : "Hide log";
});
$("score-btn").addEventListener("click", () =>
  startTask("/api/score", {}, "Scoring with Claude…"));
$("live-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const sources = [...document.querySelectorAll("#live-sources input:checked")].map((i) => i.value);
  startTask("/api/search", { roles: $("live-roles").value, locations: $("live-locations").value, sources },
    "Searching job boards…");
});

(async () => {
  await refresh();
  const t = await api("/api/task").catch(() => null);
  if (t?.running) { showTask(taskLabel(t.name), true); poll(); }
})();
