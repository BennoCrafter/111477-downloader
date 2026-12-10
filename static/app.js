import { prepare, search } from "./search.js";

const CHUNK = 100; // rows added per scroll step; keeps every keystroke cheap
const $ = (id) => document.getElementById(id);
let entries = [], results = [], rendered = 0, fetched = 0, jobs = [], byPath = new Map();

const esc = (s) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const currentPath = () => decodeURIComponent(location.hash.slice(1)) || "/";
const icon = (id) => `<svg><use href="#i-${id}"/></svg>`;

function formatSize(bytes) {
  if (bytes < 0) return "";
  const units = ["B", "KB", "MB", "GB", "TB"];
  const i = bytes ? Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1) : 0;
  return `${+(bytes / 1024 ** i).toFixed(i > 2 ? 1 : 0)} ${units[i]}`;
}

function ago(t) {
  const s = Date.now() / 1000 - t;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} d ago`;
}

function renderCrumbs(path) {
  const parts = path.split("/").filter(Boolean);
  $("crumbs").innerHTML = parts.map((p, i) => {
    const to = "/" + parts.slice(0, i + 1).join("/") + "/";
    const label = esc(decodeURIComponent(p));
    return i === parts.length - 1 ? label : `<a href="#${esc(to)}">${label}</a>`;
  }).join(" / ");
}

const folderTag = (e) => (e.folder ? `<span class="folder">${esc(e.folder)}</span>` : "");

// Main page only: the listings of every top-level folder, loaded on the first search there.
let everything, everythingLoading, failedFolders = 0;
function loadEverything() {
  const folders = entries.filter((e) => e.dir);
  everythingLoading ??= Promise.allSettled(folders.map(async (f) => {
    const res = await fetch(`/api/list?path=${encodeURIComponent(decodeURIComponent(f.path))}`);
    const body = await res.json();
    if (!res.ok) throw new Error(body.error);
    return body.entries.map((e) => ({ ...e, folder: f.name }));
  })).then((lists) => {
    failedFolders = lists.filter((l) => l.status === "rejected").length;
    everything = prepare([...folders, ...lists.flatMap((l) => l.value || [])]);
    if (shownPath === "/") render();
  });
}

function row(e, i) {
  if (e.dir) return `<li class="dir" style="--i:${i}"><a class="entry" href="#${esc(e.path)}">${icon("folder")}<span class="name">${esc(e.name)}</span>${folderTag(e)}</a><span></span><span></span></li>`;
  return `<li style="--i:${i}"><div class="entry">${icon("file")}<span class="name">${esc(e.name)}</span>${folderTag(e)}</div>
    <span class="size">${formatSize(e.bytes)}</span>
    <button class="dl" type="button" data-path="${esc(e.path)}" data-bytes="${e.bytes}" aria-label="Download ${esc(e.name)}">${icon("down")}<span>Download</span></button></li>`;
}

function renderMore() {
  if (rendered >= results.length) return;
  $("list").insertAdjacentHTML("beforeend", results.slice(rendered, rendered + CHUNK).map(row).join(""));
  rendered += CHUNK;
  paintButtons();
}

function render() {
  const q = $("q").value;
  const global = q && shownPath === "/";
  if (global && !everything) loadEverything();
  const pool = global && everything ? everything : entries;
  results = search(q, pool);
  rendered = 0;
  $("list").innerHTML = "";
  renderMore();
  $("status").textContent = !q ? `${entries.length.toLocaleString()} items`
    : global && !everything ? "Loading all folders… (the first time fetches each one from the site)"
    : `${results.length.toLocaleString()} of ${pool.length.toLocaleString()} match${global ? ` across all folders${failedFolders ? ` (${failedFolders} failed to load)` : ""}` : ""}`;
  $("updated").textContent = fetched ? `Updated ${ago(fetched)}` : "";
}

const LINES = [
  "Bribing Cloudflare…", "Rewinding the VHS…", "Asking the projectionist…", "Microwaving popcorn…",
  "Skipping the trailers…", "Adjusting the tracking…", "Finding a seat in the dark…", "Silencing phones…",
  "Untangling film reels…", "Reading the end credits…", "Waiting for the post-credits scene…", "Blowing on the cartridge…",
];
let gifs, lineTimer;

function showLoader() {
  $("list").hidden = true;
  $("loader").hidden = false;
  gifs ??= fetch("/api/gifs").then((r) => r.json()).catch(() => []);
  gifs.then((g) => {
    $("gif").hidden = !g.length;
    $("popcorn").hidden = !!g.length;
    if (g.length) $("gif").src = "gifs/" + encodeURIComponent(g[Math.floor(Math.random() * g.length)]);
  });
  const bar = $("loadbar");
  bar.style.transition = "none";
  bar.style.width = "0%";
  bar.offsetWidth; // flush so the slow creep below starts from 0
  bar.style.transition = "";
  bar.style.width = "70%"; // shortcut: fake creep while the server scrapes; it reports no progress
  let n = Math.floor(Math.random() * LINES.length);
  $("line").textContent = LINES[n];
  clearInterval(lineTimer);
  lineTimer = setInterval(() => {
    $("line").style.opacity = 0;
    setTimeout(() => { $("line").textContent = LINES[++n % LINES.length]; $("line").style.opacity = 1; }, 250);
  }, 2600);
}

function hideLoader() {
  clearInterval(lineTimer);
  $("loader").hidden = true;
  $("list").hidden = false;
}

function showSkeleton() {
  $("list").innerHTML = Array.from({ length: 8 }, (_, i) => `<li class="skel"><span style="--w:${30 + ((i * 37) % 45)}%"></span></li>`).join("");
}

// Reads the body chunk by chunk so the loader bar can follow the real transfer from 70% to 100%.
async function readJson(res) {
  const total = +res.headers.get("Content-Length");
  if (!total || !res.body) return res.json();
  const reader = res.body.getReader(), chunks = [];
  let got = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    chunks.push(value);
    got += value.length;
    $("loadbar").style.transition = "width .2s";
    $("loadbar").style.width = `${70 + (30 * got) / total}%`;
  }
  return JSON.parse(await new Blob(chunks).text());
}

const depth = (p) => p.split("/").filter(Boolean).length;
let ctrl, shownPath;

async function load(refresh = false) {
  const path = currentPath();
  ctrl?.abort(); // a newer navigation wins; the old request can't land on this folder
  const me = (ctrl = new AbortController());
  renderCrumbs(path);
  $("update").disabled = true;
  $("update").classList.add("spinning");
  let slow;
  try {
    const q = `?path=${encodeURIComponent(path)}`;
    const cached = !refresh && (await (await fetch(`/api/cached${q}`, { signal: me.signal })).json()).cached;
    $("status").textContent = cached ? "Loading…" : refresh ? "Updating from the site…" : "Fetching from the site…";
    // keep the old list up for fast cached loads; skeleton only if it drags, the GIF screen for real scrapes
    if (cached) slow = setTimeout(showSkeleton, 300);
    else showLoader();
    const res = await fetch(`/api/list${q}${refresh ? "&refresh=1" : ""}`, { signal: me.signal });
    const body = await readJson(res);
    if (!res.ok) throw new Error(body.error);
    clearTimeout(slow);
    entries = prepare(body.entries);
    fetched = body.fetched;
    document.documentElement.style.setProperty("--dir", shownPath ? Math.sign(depth(path) - depth(shownPath)) : 0);
    const swap = () => {
      hideLoader();
      $("list").classList.add("cascade");
      shownPath = path; // before render: it decides whether to search all folders
      render();
      if (!refresh) window.scrollTo(0, 0);
    };
    document.startViewTransition ? document.startViewTransition(swap) : swap();
    setTimeout(() => $("list").classList.remove("cascade"), 800);
  } catch (err) {
    if (err.name === "AbortError") return;
    clearTimeout(slow);
    hideLoader();
    if (!refresh) { entries = []; results = []; $("list").innerHTML = ""; } // a failed update keeps the old list
    $("status").innerHTML = `<span class="error">${esc(String(err.message || err))}</span>`;
  } finally {
    if (ctrl === me) {
      $("update").disabled = false;
      $("update").classList.remove("spinning");
    }
  }
}

const post = async (url, body = {}) => {
  const res = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const out = await res.json();
  if (!res.ok) throw new Error(out.error);
  return out;
};
const pct = (j) => (j.total ? Math.min(100, (100 * j.done) / j.total) : 0);
const active = (j) => j.status === "queued" || j.status === "running";

function buttonState(j) {
  if (!j || j.status === "cancelled") return ["", icon("down") + "<span>Download</span>"];
  if (j.status === "queued") return ["queued", "<span>Queued</span>"];
  if (j.status === "running") return ["running", `<span>${pct(j).toFixed(0)}%</span>`];
  if (j.status === "done") return ["done", icon("check") + "<span>Saved</span>"];
  return ["error", icon("refresh") + "<span>Retry</span>"];
}

function paintButtons() {
  for (const b of $("list").querySelectorAll("button.dl")) {
    const j = byPath.get(b.dataset.path);
    const [cls, html] = buttonState(j);
    const finished = cls === "done" && /running|queued/.test(b.className);
    b.className = "dl " + cls + (finished ? " pop" : "");
    b.style.setProperty("--p", j ? pct(j) + "%" : "0%");
    if (b.innerHTML !== html) b.innerHTML = html;
    b.title = j?.status === "error" ? j.error : "";
  }
}

function jobMeta(j) {
  const size = (n) => formatSize(n || 0);
  if (j.status === "running") return `${size(j.done)}${j.total ? " of " + size(j.total) : ""}${j.speed ? " · " + size(j.speed) + "/s" : ""}`;
  if (j.status === "done") return `Saved to ${esc(j.dest || "")}`;
  return { queued: "Waiting…", cancelled: "Cancelled", error: "Failed" }[j.status];
}

function renderJobs() {
  $("badge").textContent = jobs.filter(active).length || "";
  $("jobs").innerHTML = jobs.length ? jobs.map((j) => `
    <div class="job ${j.status}">
      <div class="job-name">${esc(j.name)}</div>
      <div class="bar"><i style="width:${j.status === "done" ? 100 : pct(j)}%"></i></div>
      <div class="job-meta"><span>${jobMeta(j)}</span>
        ${active(j) ? `<button data-act="cancel" data-id="${j.id}">Cancel</button>` : ""}
        ${j.status === "error" || j.status === "cancelled" ? `<button data-act="retry" data-id="${j.id}">Retry</button>` : ""}
        ${!active(j) ? `<button data-act="remove" data-id="${j.id}">Remove</button>` : ""}
      </div>
      ${j.status === "error" ? `<div class="error">${esc(j.error || "")}</div>` : ""}
    </div>`).join("") : `<div class="empty">No downloads yet</div>`;
}

let pollTimer;
async function poll() {
  clearTimeout(pollTimer);
  try {
    jobs = await (await fetch("/api/jobs")).json();
    byPath = new Map();
    for (const j of jobs) if (!byPath.has(j.path)) byPath.set(j.path, j); // newest job per file wins
    paintButtons();
    renderJobs();
  } catch {}
  // shortcut: polling instead of server-sent events; fine for a handful of jobs on localhost
  pollTimer = setTimeout(poll, jobs.some(active) ? 700 : 5000);
}

$("list").addEventListener("click", async (ev) => {
  const b = ev.target.closest("button.dl");
  if (!b) return;
  const j = byPath.get(b.dataset.path);
  try {
    if (j?.status === "error") await post(`/api/jobs/${j.id}/retry`);
    else if (!j || j.status === "cancelled") await post("/api/jobs", { path: b.dataset.path, bytes: +b.dataset.bytes });
    else $("drawer").classList.add("open");
  } catch (err) { alert(err.message); }
  poll();
});
$("jobs").addEventListener("click", async (ev) => {
  const b = ev.target.closest("button[data-act]");
  if (!b) return;
  await post(`/api/jobs/${b.dataset.id}/${b.dataset.act}`).catch((err) => alert(err.message));
  poll();
});
$("downloads").addEventListener("click", () => $("drawer").classList.toggle("open"));
$("close").addEventListener("click", () => $("drawer").classList.remove("open"));
$("clear").addEventListener("click", async () => { await post("/api/jobs/clear"); poll(); });

let saved; // settings as the server last returned them
function renderCfSummary(cloudflare) {
  const c = saved.cf_clearance;
  const rows = [
    ["Cookie", c ? `${esc(c.slice(0, 8))}…${esc(c.slice(-6))}${saved.cookie_saved ? ` · saved ${ago(saved.cookie_saved)}` : ""}` : "none"],
    ["User agent", esc(saved.user_agent || "default")],
  ];
  if (cloudflare) rows.push(["Check", cloudflare === "ok" ? '<span class="ok">✓ Gets past Cloudflare</span>'
    : `<span class="error">⚠ ${esc(cloudflare)}</span>`]);
  $("cfSummary").innerHTML = rows.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("");
}

$("settings").addEventListener("click", async () => {
  saved = await (await fetch("/api/settings")).json();
  const f = $("settingsForm");
  f.download_dir.value = saved.download_dir;
  f.concurrency.value = saved.concurrency;
  f.connections.value = saved.connections;
  f.cf_clearance.value = ""; // the summary shows what is stored; an empty field keeps it
  renderCfSummary();
  $("settingsError").textContent = "";
  $("settingsDialog").showModal();
});
$("settingsCancel").addEventListener("click", () => $("settingsDialog").close());
$("settingsForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const f = ev.target, pasted = f.cf_clearance.value.trim();
  $("settingsSave").disabled = true;
  $("settingsError").textContent = "";
  try {
    const out = await post("/api/settings", { download_dir: f.download_dir.value, concurrency: +f.concurrency.value,
      connections: +f.connections.value, cf_clearance: pasted || saved.cf_clearance,
      user_agent: pasted ? navigator.userAgent : saved.user_agent });
    saved = out;
    f.cf_clearance.value = "";
    renderCfSummary(out.cloudflare);
    if (out.cloudflare === "ok") setTimeout(() => $("settingsDialog").close(), 1200);
  } catch (err) { $("settingsError").textContent = err.message; }
  finally { $("settingsSave").disabled = false; }
});

let queued = false;
$("q").addEventListener("input", () => {
  if (queued) return;
  queued = true;
  requestAnimationFrame(() => { queued = false; render(); window.scrollTo(0, 0); });
});
$("q").addEventListener("keydown", (ev) => {
  if (ev.key === "Enter") document.querySelector("#list a")?.click();
});
document.addEventListener("keydown", (ev) => {
  if (ev.key === "/" && document.activeElement !== $("q")) { ev.preventDefault(); $("q").focus(); }
});
$("update").addEventListener("click", () => load(true));
new IntersectionObserver((seen) => seen[0].isIntersecting && renderMore(), { rootMargin: "800px" }).observe($("more"));
document.addEventListener("keydown", (ev) => { if (ev.key === "Escape") $("drawer").classList.remove("open"); });
window.addEventListener("hashchange", () => { $("q").value = ""; load(); });
load();
poll();
