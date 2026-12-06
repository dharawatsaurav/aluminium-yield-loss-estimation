/* ListenUp frontend - plain JS, no build step. */
"use strict";

const $ = (id) => document.getElementById(id);
const LS_RECENT = "listenup.recent";
const LS_SETTINGS = "listenup.settings";
const LS_THEME = "listenup.theme";
const MAX_RECENT = 10;
const PREFETCH_AHEAD = 2;
const BASE_CPS = 15; // characters per second at 1x, refined while listening
const ACCENT_FILTERS = [
  ["all", "All accents"], ["en-US", "🇺🇸 US"], ["en-GB", "🇬🇧 UK"], ["en-IN", "🇮🇳 India"],
  ["en-AU", "🇦🇺 Australia"], ["other", "🌍 Other"],
];
const SILENT_MP3 =
  "data:audio/mpeg;base64,//NkxAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA//NkxAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA//NkxAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA//NkxAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA";

const state = {
  config: null,
  voices: [],
  settings: { voice: "en-US-AriaNeural", emotion: "warm", speed: 1 },
  filters: { accent: "all", gender: "all" },
  doc: null,
  idx: 0,
  playing: false,
  loading: false,
  lastFile: null,
  audioCache: new Map(), // key -> Promise<objectURL>
  playToken: 0,
  measured: { chars: 0, secs: 0, rate: 1 },
  exportJob: null,
};

const audio = new Audio();
audio.preload = "auto";
const previewAudio = new Audio();
let audioUnlocked = false;

/* ======================= utilities ======================= */

async function api(path, opts = {}) {
  let res;
  try {
    res = await fetch(path, opts);
  } catch (e) {
    throw new Error("Can't reach the ListenUp server. Is it still running?");
  }
  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    try { const j = await res.json(); if (j.detail) msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch (_) {}
    const err = new Error(msg); err.status = res.status; throw err;
  }
  return res;
}

function toast(msg, ms = 2600) {
  const t = $("toast");
  t.textContent = msg;
  t.classList.remove("hidden");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => t.classList.add("hidden"), ms);
}

function fmtTime(sec) {
  if (!isFinite(sec) || sec < 0) return "—";
  sec = Math.round(sec);
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
  if (h) return `${h} h ${m} min`;
  if (m >= 10) return `${m} min`;
  return `${m}:${String(s).padStart(2, "0")}`;
}

function escapeHtml(s) {
  return s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function show(view) {
  for (const v of ["homeView", "setupView", "playerView"]) $(v).classList.toggle("hidden", v !== view);
  const inPlayer = view === "playerView";
  $("playerBar").classList.toggle("hidden", !inPlayer);
  document.body.classList.toggle("has-bar", inPlayer);
  $("newDocBtn").classList.toggle("hidden", view === "homeView");
  if (view === "homeView") renderRecent();
  // don't leave keyboard focus on a button that just got hidden (Space would "click" it)
  if (document.activeElement && document.activeElement !== document.body) document.activeElement.blur();
  window.scrollTo({ top: 0 });
}

function chunkChars(c) { return (c.heading || "").length + c.paras.reduce((a, p) => a + p.length, 0); }

function emotionInfo(id) { return state.config.emotions.find((e) => e.id === id) || state.config.emotions[0]; }
function voiceInfo(id) { return state.voices.find((v) => v.id === id); }
function voiceLabel(id) { const v = voiceInfo(id); return v ? `${v.name} (${v.accent} ${v.gender.toLowerCase()})` : id; }

function effectiveRate() {
  return (1 + (emotionInfo(state.settings.emotion).rate || 0) / 100) * state.settings.speed;
}

function saveSettings() { localStorage.setItem(LS_SETTINGS, JSON.stringify(state.settings)); }

/* ======================= theme ======================= */

$("themeBtn").addEventListener("click", () => {
  const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = next;
  localStorage.setItem(LS_THEME, next);
});

/* ======================= recent documents ======================= */

function getRecent() {
  try { return JSON.parse(localStorage.getItem(LS_RECENT)) || []; } catch (_) { return []; }
}
function setRecent(list) { localStorage.setItem(LS_RECENT, JSON.stringify(list.slice(0, MAX_RECENT))); }

function rememberDoc() {
  if (!state.doc) return;
  const list = getRecent().filter((r) => r.id !== state.doc.id);
  list.unshift({
    id: state.doc.id, title: state.doc.title, total: state.doc.chunks.length,
    position: state.idx, updated: Date.now(), ...state.settings,
  });
  setRecent(list);
}

function renderRecent() {
  const list = getRecent();
  $("recentWrap").classList.toggle("hidden", !list.length);
  const ul = $("recentList");
  ul.innerHTML = "";
  for (const r of list) {
    const li = document.createElement("li");
    li.className = "recent-item";
    const pct = r.total ? Math.round(((r.position || 0) / r.total) * 100) : 0;
    const when = new Date(r.updated).toLocaleDateString(undefined, { month: "short", day: "numeric" });
    li.innerHTML = `
      <button class="recent-main" aria-label="Resume ${escapeHtml(r.title)}">
        <div class="recent-title">${escapeHtml(r.title)}</div>
        <div class="muted small">Paragraph ${(r.position || 0) + 1} of ${r.total} · ${pct}% · ${when}</div>
        <div class="recent-bar"><div style="width:${pct}%"></div></div>
      </button>
      <button class="btn primary resume">▶ Resume</button>
      <button class="icon-btn remove" aria-label="Remove ${escapeHtml(r.title)} from recent">✕</button>`;
    const resume = () => resumeDoc(r);
    li.querySelector(".recent-main").onclick = resume;
    li.querySelector(".resume").onclick = resume;
    li.querySelector(".remove").onclick = () => { setRecent(getRecent().filter((x) => x.id !== r.id)); renderRecent(); };
    ul.appendChild(li);
  }
}

async function resumeDoc(r) {
  hideHomeError();
  try {
    const doc = await (await api(`/api/doc/${r.id}`)).json();
    if (r.voice) state.settings = { voice: r.voice, emotion: r.emotion || state.settings.emotion, speed: r.speed || 1 };
    openPlayer(doc, Math.min(r.position || 0, doc.chunks.length - 1));
  } catch (e) {
    showHomeError(e.status === 404
      ? `"${r.title}" is no longer stored on this server. Upload the same file again and ListenUp will resume from your saved position.`
      : e.message, null);
  }
}

/* ======================= upload ======================= */

const dz = $("dropZone");
$("browseBtn").addEventListener("click", (e) => { e.stopPropagation(); $("fileInput").click(); });
dz.addEventListener("click", () => { if (!dz.classList.contains("busy")) $("fileInput").click(); });
dz.addEventListener("keydown", (e) => { if ((e.key === "Enter" || e.key === " ") && e.target === dz) { e.preventDefault(); $("fileInput").click(); } });
$("fileInput").addEventListener("change", (e) => { const f = e.target.files[0]; e.target.value = ""; if (f) uploadFile(f); });
["dragenter", "dragover"].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add("drag"); }));
["dragleave", "drop"].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.remove("drag"); }));
dz.addEventListener("drop", (e) => { const f = e.dataTransfer.files[0]; if (f) uploadFile(f); });
// avoid the browser opening a file dropped outside the zone
window.addEventListener("dragover", (e) => e.preventDefault());
window.addEventListener("drop", (e) => e.preventDefault());

function showHomeError(msg, retryFile) {
  $("homeErrorMsg").textContent = msg;
  $("homeError").classList.remove("hidden");
  state.lastFile = retryFile;
  $("homeRetryBtn").textContent = retryFile ? "Try again" : "Choose another file";
}
function hideHomeError() { $("homeError").classList.add("hidden"); }
$("homeRetryBtn").addEventListener("click", () => { hideHomeError(); state.lastFile ? uploadFile(state.lastFile) : $("fileInput").click(); });

function setBusy(busy, label) {
  dz.classList.toggle("busy", busy);
  dz.querySelector(".dz-idle").classList.toggle("hidden", busy);
  dz.querySelector(".dz-busy").classList.toggle("hidden", !busy);
  if (label) $("uploadStatus").textContent = label;
}

function uploadFile(file) {
  hideHomeError();
  const ext = (file.name.split(".").pop() || "").toLowerCase();
  if (!["pdf", "docx", "txt"].includes(ext)) {
    showHomeError(ext === "doc" ? "Old .doc files aren't supported. Save it as .docx in Word and try again." : "Please choose a PDF, DOCX or TXT file.", null);
    return;
  }
  const maxMb = state.config ? state.config.max_upload_mb : 25;
  if (file.size > maxMb * 1024 * 1024) { showHomeError(`That file is ${(file.size / 1048576).toFixed(1)} MB. The limit is ${maxMb} MB.`, null); return; }

  setBusy(true, `Uploading ${file.name}…`);
  $("uploadBar").style.width = "0%";
  const form = new FormData();
  form.append("file", file);
  const xhr = new XMLHttpRequest();
  xhr.open("POST", "/api/upload");
  xhr.upload.onprogress = (e) => {
    if (e.lengthComputable) {
      const pct = (e.loaded / e.total) * 100;
      $("uploadBar").style.width = `${pct * 0.8}%`;
      if (pct >= 100) $("uploadStatus").textContent = "Extracting and cleaning text…";
    }
  };
  xhr.onload = () => {
    setBusy(false);
    let body = null;
    try { body = JSON.parse(xhr.responseText); } catch (_) {}
    if (xhr.status === 200 && body) {
      const prev = getRecent().find((r) => r.id === body.id);
      if (prev && prev.voice) state.settings = { voice: prev.voice, emotion: prev.emotion || state.settings.emotion, speed: prev.speed || 1 };
      if (prev && prev.position > 0) { openPlayer(body, Math.min(prev.position, body.chunks.length - 1)); toast("Welcome back — resuming where you left off"); }
      else openSetup(body);
    } else {
      showHomeError((body && body.detail) || `Upload failed (${xhr.status}).`, xhr.status >= 500 || xhr.status === 0 ? file : null);
    }
  };
  xhr.onerror = () => { setBusy(false); showHomeError("Couldn't reach the ListenUp server. Make sure it's running.", file); };
  xhr.send(form);
}

/* ======================= setup ======================= */

function openSetup(doc) {
  state.doc = doc;
  $("setupTitle").textContent = doc.title;
  const mins = doc.chars / BASE_CPS / 60;
  $("setupStats").textContent = `${doc.chunks.length} paragraphs · ${doc.headings} headings · about ${fmtTime(mins * 60)} at 1×`;
  renderEmotions();
  renderSpeed();
  renderVoiceFilters();
  loadVoices();
  updateSetupChoice();
  show("setupView");
}

function renderEmotions() {
  const grid = $("emotionGrid");
  grid.innerHTML = "";
  for (const e of state.config.emotions) {
    const b = document.createElement("button");
    b.className = "emotion";
    b.setAttribute("role", "radio");
    b.setAttribute("aria-checked", String(e.id === state.settings.emotion));
    b.innerHTML = `<span class="e-icon" aria-hidden="true">${e.icon}</span><span><span class="e-label">${escapeHtml(e.label)}</span><span class="e-desc">${escapeHtml(e.desc)}</span></span>`;
    b.onclick = () => { state.settings.emotion = e.id; saveSettings(); renderEmotions(); updateSetupChoice(); stopPreview(); };
    grid.appendChild(b);
  }
}

function renderSpeed() {
  $("speedRange").value = state.settings.speed;
  $("speedVal").textContent = `${Number(state.settings.speed).toFixed(2)}×`;
}
$("speedRange").addEventListener("input", (e) => {
  state.settings.speed = parseFloat(e.target.value);
  saveSettings(); renderSpeed(); updateSetupChoice();
});

function renderVoiceFilters() {
  const mk = (wrap, items, key) => {
    wrap.innerHTML = "";
    for (const [val, label] of items) {
      const c = document.createElement("button");
      c.className = "chip";
      c.textContent = label;
      c.setAttribute("aria-pressed", String(state.filters[key] === val));
      c.onclick = () => { state.filters[key] = val; renderVoiceFilters(); renderVoices(); };
      wrap.appendChild(c);
    }
  };
  mk($("accentChips"), ACCENT_FILTERS, "accent");
  mk($("genderChips"), [["all", "Any gender"], ["Female", "Female"], ["Male", "Male"]], "gender");
}

async function loadVoices(force = false) {
  if (state.voices.length && !force) { renderVoices(); return; }
  const status = $("voiceStatus");
  $("voiceList").innerHTML = '<div class="skeleton"></div><div class="skeleton"></div><div class="skeleton"></div>';
  status.innerHTML = '<span class="muted small">Loading voices from Microsoft Edge…</span>';
  try {
    const data = await (await api("/api/voices")).json();
    state.voices = data.voices;
    status.innerHTML = "";
    if (!voiceInfo(state.settings.voice)) {
      state.settings.voice = (voiceInfo("en-US-AriaNeural") || state.voices[0]).id;
    }
    renderVoices();
    fillPlayerSelects();
    updateSetupChoice();
  } catch (e) {
    $("voiceList").innerHTML = "";
    status.innerHTML = `<div class="alert compact" role="alert"><div class="alert-body"><p>${escapeHtml(e.message)}</p></div><button class="btn" id="voiceRetry">Retry</button></div>`;
    $("voiceRetry").onclick = () => loadVoices(true);
  }
}

function voiceMatches(v) {
  const a = state.filters.accent, g = state.filters.gender;
  const main = ["en-US", "en-GB", "en-IN", "en-AU"];
  if (a === "other" && main.includes(v.locale)) return false;
  if (a !== "all" && a !== "other" && v.locale !== a) return false;
  if (g !== "all" && v.gender !== g) return false;
  return true;
}

function renderVoices() {
  const list = $("voiceList");
  list.innerHTML = "";
  const groups = new Map();
  for (const v of state.voices.filter(voiceMatches)) {
    const key = `${v.accent} · ${v.gender}`;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(v);
  }
  if (!groups.size) { list.innerHTML = '<p class="muted" style="padding:12px">No voices match these filters.</p>'; return; }
  for (const [title, voices] of groups) {
    const g = document.createElement("div");
    g.className = "voice-group";
    g.innerHTML = `<h3>${escapeHtml(title)} (${voices.length})</h3>`;
    for (const v of voices) {
      const row = document.createElement("div");
      row.className = "voice";
      row.setAttribute("role", "radio");
      row.tabIndex = 0;
      row.dataset.voice = v.id;
      row.setAttribute("aria-checked", String(v.id === state.settings.voice));
      row.innerHTML = `
        <span class="v-radio" aria-hidden="true"></span>
        <span class="v-main"><span class="v-name">${escapeHtml(v.name)}</span><span class="v-tag">${escapeHtml(v.locale)}</span>
          <div class="v-desc">${escapeHtml(v.description)}</div></span>
        <button class="btn preview-btn" aria-label="Preview ${escapeHtml(v.name)}">▶ Preview</button>`;
      const select = () => {
        state.settings.voice = v.id; saveSettings();
        list.querySelectorAll(".voice").forEach((r) => r.setAttribute("aria-checked", String(r.dataset.voice === v.id)));
        updateSetupChoice();
      };
      row.onclick = select;
      row.onkeydown = (e) => { if ((e.key === "Enter" || e.key === " ") && e.target === row) { e.preventDefault(); select(); } };
      const pb = row.querySelector(".preview-btn");
      pb.onclick = (e) => { e.stopPropagation(); select(); preview(v, pb); };
      g.appendChild(row);
    }
    list.appendChild(g);
  }
}

function updateSetupChoice() {
  if (!state.config) return;
  $("setupChoice").textContent = `${emotionInfo(state.settings.emotion).label} · ${voiceLabel(state.settings.voice)} · ${Number(state.settings.speed).toFixed(2)}×`;
}

let previewBtn = null;
function stopPreview() {
  previewAudio.pause();
  if (previewBtn) { previewBtn.classList.remove("playing"); previewBtn.textContent = "▶ Preview"; previewBtn.disabled = false; }
  previewBtn = null;
}
async function preview(v, btn) {
  if (previewBtn === btn) { stopPreview(); return; }
  stopPreview();
  if (state.playing) pause();
  previewBtn = btn;
  btn.disabled = true;
  btn.innerHTML = '<span class="spinner" aria-hidden="true"></span> Loading';
  const s = state.settings;
  const url = `/api/preview?voice=${encodeURIComponent(v.id)}&emotion=${s.emotion}&speed=${s.speed}&name=${encodeURIComponent(v.name.split(" ")[0])}`;
  try {
    const blob = await (await api(url)).blob();
    if (previewBtn !== btn) return;
    previewAudio.src = URL.createObjectURL(blob);
    await previewAudio.play();
    btn.disabled = false;
    btn.classList.add("playing");
    btn.textContent = "■ Stop";
  } catch (e) {
    stopPreview();
    toast(`Preview failed: ${e.message}`, 5000);
  }
}
previewAudio.addEventListener("ended", stopPreview);

$("startBtn").addEventListener("click", () => { unlockAudio(); openPlayer(state.doc, 0, true); });

/* ======================= player ======================= */

function fillPlayerSelects() {
  if (!state.config) return;
  const em = $("pEmotion");
  em.innerHTML = state.config.emotions.map((e) => `<option value="${e.id}">${e.icon} ${escapeHtml(e.label)}</option>`).join("");
  em.value = state.settings.emotion;
  const vs = $("pVoice");
  const groups = new Map();
  for (const v of state.voices) {
    const k = `${v.accent} · ${v.gender}`;
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k).push(v);
  }
  vs.innerHTML = [...groups].map(([k, arr]) =>
    `<optgroup label="${escapeHtml(k)}">${arr.map((v) => `<option value="${v.id}">${escapeHtml(v.name)} (${v.locale})</option>`).join("")}</optgroup>`).join("");
  if (!state.voices.length) vs.innerHTML = `<option value="${state.settings.voice}">${state.settings.voice}</option>`;
  vs.value = state.settings.voice;
  $("pSpeed").value = state.settings.speed;
  $("pSpeedVal").textContent = `${Number(state.settings.speed).toFixed(2)}×`;
}

function onSettingChanged() {
  saveSettings();
  rememberDoc();
  updateStats();
  toast("New setting applies from the next paragraph");
  prefetch(state.idx + 1);
}
$("pEmotion").addEventListener("change", (e) => { state.settings.emotion = e.target.value; onSettingChanged(); });
$("pVoice").addEventListener("change", (e) => { state.settings.voice = e.target.value; onSettingChanged(); });
$("pSpeed").addEventListener("input", (e) => { state.settings.speed = parseFloat(e.target.value); $("pSpeedVal").textContent = `${state.settings.speed.toFixed(2)}×`; });
$("pSpeed").addEventListener("change", onSettingChanged);
$("settingsBtn").addEventListener("click", () => {
  const p = $("settingsPanel");
  p.classList.toggle("hidden");
  $("settingsBtn").setAttribute("aria-expanded", String(!p.classList.contains("hidden")));
});

function openPlayer(doc, idx = 0, autoplay = false) {
  stopPreview();
  stopAudio();
  clearAudioCache();
  state.doc = doc;
  state.idx = idx;
  state.measured = { chars: 0, secs: 0, rate: 1 };
  $("playerTitle").textContent = doc.title;
  $("downloadPanel").classList.add("hidden");
  hidePlayError();
  renderChunks();
  fillPlayerSelects();
  if (!state.voices.length) loadVoices().catch(() => {});
  show("playerView");
  setCurrent(idx, true);
  rememberDoc();
  updateMediaSession();
  if (autoplay) playChunk(idx);
  else prefetch(idx);
}

function renderChunks() {
  const list = $("chunkList");
  list.innerHTML = "";
  const frag = document.createDocumentFragment();
  state.doc.chunks.forEach((c, i) => {
    const el = document.createElement("article");
    el.className = "chunk";
    el.id = `chunk-${i}`;
    el.tabIndex = -1;
    el.innerHTML = `<span class="c-num">${i + 1}</span>` +
      (c.heading ? c.heading.split("\n").map((h) => `<h3>${escapeHtml(h)}</h3>`).join("") : "") +
      c.paras.map((p) => `<p>${escapeHtml(p)}</p>`).join("");
    el.addEventListener("click", () => { unlockAudio(); playChunk(i); });
    frag.appendChild(el);
  });
  list.appendChild(frag);
}

function setCurrent(idx, instant = false) {
  const prevEl = document.querySelector(".chunk.current");
  if (prevEl) prevEl.classList.remove("current", "loading");
  document.querySelectorAll(".chunk").forEach((el, i) => el.classList.toggle("played", i < idx));
  const el = $(`chunk-${idx}`);
  if (el) {
    el.classList.add("current");
    el.scrollIntoView({ behavior: instant ? "auto" : "smooth", block: "center" });
  }
  updateStats();
}

function updateStats() {
  if (!state.doc) return;
  const n = state.doc.chunks.length, i = state.idx;
  const dur = audio.duration, cur = audio.currentTime;
  const within = isFinite(dur) && dur > 0 && audio.dataset.idx == i ? cur / dur : 0;
  const pct = ((i + within) / n) * 100;
  $("progressFill").style.width = `${pct}%`;
  $("progress").setAttribute("aria-valuenow", String(Math.round(pct)));
  $("chunkCounter").textContent = `Paragraph ${i + 1} of ${n}`;
  // characters per second: measured from real audio, scaled to the current settings
  const m = state.measured;
  const cps = m.secs > 5 ? (m.chars / m.secs) * (effectiveRate() / m.rate) : BASE_CPS * effectiveRate();
  let rest = 0;
  for (let k = i + 1; k < n; k++) rest += chunkChars(state.doc.chunks[k]);
  let left = rest / cps;
  left += within ? dur - cur : chunkChars(state.doc.chunks[i]) / cps;
  $("timeLeft").textContent = `${fmtTime(left)} left`;
  $("playerStats").textContent = `${emotionInfo(state.settings.emotion).label} · ${voiceLabel(state.settings.voice)} · ${state.settings.speed.toFixed(2)}×`;
}

/* ---- audio fetching / caching ---- */

function audioKey(idx, s = state.settings) { return `${state.doc.id}|${idx}|${s.voice}|${s.emotion}|${s.speed}`; }
function audioUrl(idx, s = state.settings) {
  return `/api/doc/${state.doc.id}/chunk/${idx}/audio?voice=${encodeURIComponent(s.voice)}&emotion=${s.emotion}&speed=${s.speed}`;
}

function getAudio(idx) {
  const key = audioKey(idx);
  if (!state.audioCache.has(key)) {
    const url = audioUrl(idx);
    const p = (async () => {
      let lastErr;
      for (let attempt = 0; attempt < 2; attempt++) { // the server already retries with backoff
        try { return URL.createObjectURL(await (await api(url)).blob()); }
        catch (e) { lastErr = e; if (e.status && e.status < 500) break; await new Promise((r) => setTimeout(r, 1500)); }
      }
      throw lastErr;
    })();
    p.catch(() => state.audioCache.delete(key));
    state.audioCache.set(key, p);
  }
  return state.audioCache.get(key);
}

function prefetch(fromIdx) {
  if (!state.doc) return;
  for (let k = fromIdx; k < Math.min(fromIdx + PREFETCH_AHEAD, state.doc.chunks.length); k++) {
    getAudio(k).catch(() => {}); // errors are surfaced when that chunk is played
  }
  pruneAudioCache();
}

function pruneAudioCache() {
  const keep = new Set();
  for (let k = state.idx - 1; k <= state.idx + PREFETCH_AHEAD; k++) keep.add(audioKey(k));
  for (const [key, p] of state.audioCache) {
    if (!keep.has(key)) {
      state.audioCache.delete(key);
      p.then((u) => { if (audio.src !== u) URL.revokeObjectURL(u); }).catch(() => {});
    }
  }
}

function clearAudioCache() {
  for (const p of state.audioCache.values()) p.then((u) => URL.revokeObjectURL(u)).catch(() => {});
  state.audioCache.clear();
}

/* ---- playback ---- */

function unlockAudio() {
  // iOS/Safari only allow audio started from a user gesture: prime the element now.
  if (audioUnlocked) return;
  audioUnlocked = true;
  audio.src = SILENT_MP3;
  audio.play().catch(() => {});
}

function setLoading(on) {
  state.loading = on;
  const btn = $("playBtn");
  btn.querySelector(".spinner").classList.toggle("hidden", !on);
  btn.querySelector(".play-icon").classList.toggle("hidden", on);
  const el = $(`chunk-${state.idx}`);
  if (el) el.classList.toggle("loading", on);
}

function setPlaying(on) {
  state.playing = on;
  $("playBtn").querySelector(".play-icon").textContent = on ? "⏸" : "▶";
  $("playBtn").setAttribute("aria-label", on ? "Pause (Space)" : "Play (Space)");
  if ("mediaSession" in navigator) navigator.mediaSession.playbackState = on ? "playing" : "paused";
}

async function playChunk(idx) {
  if (!state.doc || idx < 0 || idx >= state.doc.chunks.length) return;
  const token = ++state.playToken;
  hidePlayError();
  audio.pause();
  state.idx = idx;
  setCurrent(idx);
  rememberDoc();
  setPlaying(true);
  setLoading(true);
  try {
    const url = await getAudio(idx);
    if (token !== state.playToken) return;
    audio.dataset.idx = idx;
    audio.dataset.chars = chunkChars(state.doc.chunks[idx]);
    audio.dataset.rate = effectiveRate();
    audio.src = url;
    await audio.play();
    setLoading(false);
    prefetch(idx + 1);
    updateMediaSession();
  } catch (e) {
    if (token !== state.playToken) return;
    setLoading(false);
    setPlaying(false);
    if (e.name === "NotAllowedError") { toast("Press play to start listening"); return; }
    showPlayError(e.message || "Couldn't play this paragraph.");
  }
}

function pause() { audio.pause(); setPlaying(false); }

function togglePlay() {
  unlockAudio();
  if (state.loading) { state.playToken++; setLoading(false); setPlaying(false); return; }
  if (state.playing) { pause(); return; }
  if (audio.dataset.idx == state.idx && audio.src && !audio.ended && audio.currentTime > 0) {
    audio.play().then(() => setPlaying(true)).catch((e) => showPlayError(e.message));
  } else playChunk(state.idx);
}

function stopAudio() {
  state.playToken++;
  audio.pause();
  audio.removeAttribute("src");
  delete audio.dataset.idx;
  setPlaying(false);
  setLoading(false);
}

function next() { if (state.doc && state.idx < state.doc.chunks.length - 1) state.playing || state.loading ? playChunk(state.idx + 1) : jumpTo(state.idx + 1); }
function prev() {
  if (!state.doc) return;
  if (audio.currentTime > 3 && audio.dataset.idx == state.idx && state.playing) { audio.currentTime = 0; return; }
  if (state.idx > 0) state.playing || state.loading ? playChunk(state.idx - 1) : jumpTo(state.idx - 1);
}
function jumpTo(idx) { // move without playing
  stopAudio(); state.idx = idx; setCurrent(idx); rememberDoc(); prefetch(idx);
}

audio.addEventListener("ended", () => {
  if (audio.dataset.idx === undefined) return;
  const chars = parseFloat(audio.dataset.chars), rate = parseFloat(audio.dataset.rate);
  if (isFinite(audio.duration) && audio.duration > 1) {
    // keep a running average of characters per second, normalised to rate 1
    const m = state.measured;
    m.chars += chars / rate; m.secs += audio.duration; m.rate = 1;
  }
  if (state.idx < state.doc.chunks.length - 1) playChunk(state.idx + 1);
  else { setPlaying(false); state.idx = state.doc.chunks.length - 1; rememberDoc(); toast("🎉 Finished! That's the end of the document.", 4000); }
});
audio.addEventListener("timeupdate", () => { if (audio.dataset.idx !== undefined) updateStats(); });
audio.addEventListener("pause", () => { if (!state.loading && audio.dataset.idx !== undefined && !audio.ended) setPlaying(false); });
audio.addEventListener("play", () => { if (audio.dataset.idx !== undefined) setPlaying(true); });

function showPlayError(msg) {
  $("playErrorMsg").textContent = msg;
  $("playError").classList.remove("hidden");
}
function hidePlayError() { $("playError").classList.add("hidden"); }
$("playRetryBtn").addEventListener("click", () => { hidePlayError(); state.audioCache.delete(audioKey(state.idx)); playChunk(state.idx); });

$("playBtn").addEventListener("click", togglePlay);
$("nextBtn").addEventListener("click", next);
$("prevBtn").addEventListener("click", prev);

function seekFraction(f) {
  const idx = Math.max(0, Math.min(state.doc.chunks.length - 1, Math.floor(f * state.doc.chunks.length)));
  state.playing || state.loading ? playChunk(idx) : jumpTo(idx);
}
$("progress").addEventListener("click", (e) => {
  const r = e.currentTarget.getBoundingClientRect();
  seekFraction((e.clientX - r.left) / r.width);
});

function isShortcutTarget(e) {
  if ($("playerView").classList.contains("hidden")) return false;
  const t = e.target;
  if (t.closest && t.closest("input, select, textarea, [contenteditable]")) return false;
  return !(e.ctrlKey || e.metaKey || e.altKey);
}
document.addEventListener("keydown", (e) => {
  if (!isShortcutTarget(e)) return;
  if (e.code === "Space" || e.key === " ") { e.preventDefault(); if (!e.repeat) togglePlay(); }
  else if (e.key === "ArrowRight") { e.preventDefault(); next(); }
  else if (e.key === "ArrowLeft") { e.preventDefault(); prev(); }
});
// a focused button would otherwise also be "clicked" by Space on key release
document.addEventListener("keyup", (e) => {
  if ((e.code === "Space" || e.key === " ") && isShortcutTarget(e)) e.preventDefault();
});

function updateMediaSession() {
  if (!("mediaSession" in navigator) || !state.doc) return;
  navigator.mediaSession.metadata = new MediaMetadata({
    title: `${state.doc.title} — paragraph ${state.idx + 1}`, artist: voiceLabel(state.settings.voice), album: "ListenUp",
  });
  const ms = navigator.mediaSession;
  try {
    ms.setActionHandler("play", togglePlay);
    ms.setActionHandler("pause", pause);
    ms.setActionHandler("nexttrack", next);
    ms.setActionHandler("previoustrack", prev);
  } catch (_) {}
}

/* ======================= download ======================= */

$("downloadBtn").addEventListener("click", startExport);
$("dlRetryBtn").addEventListener("click", startExport);
$("dlCloseBtn").addEventListener("click", () => $("downloadPanel").classList.add("hidden"));

async function startExport() {
  const panel = $("downloadPanel");
  panel.classList.remove("hidden");
  $("dlRetryBtn").classList.add("hidden");
  $("dlSpinner").classList.remove("hidden");
  $("dlTitle").textContent = "Preparing audiobook…";
  $("dlDetail").textContent = "Generating every paragraph. Already-played paragraphs are reused from the cache.";
  $("dlBar").style.width = "0%";
  $("downloadBtn").disabled = true;
  try {
    const s = state.settings;
    const job = await (await api("/api/export", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ doc_id: state.doc.id, voice: s.voice, emotion: s.emotion, speed: s.speed }),
    })).json();
    state.exportJob = job.id;
    pollExport(job.id);
  } catch (e) { exportFailed(e.message); }
}

async function pollExport(id) {
  if (state.exportJob !== id) return;
  try {
    const job = await (await api(`/api/export/${id}`)).json();
    const pct = job.total ? (job.done / job.total) * 95 : 0;
    $("dlBar").style.width = `${job.stage === "done" ? 100 : pct}%`;
    if (job.status === "error") return exportFailed(job.error);
    if (job.status === "done") {
      $("dlSpinner").classList.add("hidden");
      $("dlTitle").textContent = "✅ Audiobook ready";
      $("dlDetail").innerHTML = `${(job.size / 1048576).toFixed(1)} MB MP3 — your download should start now. ` +
        `<a href="/api/export/${id}/file" download>Download again</a>`;
      $("downloadBtn").disabled = false;
      const a = document.createElement("a");
      a.href = `/api/export/${id}/file`;
      a.download = "";
      document.body.appendChild(a); a.click(); a.remove();
      return;
    }
    $("dlTitle").textContent = job.stage === "combining" ? "Combining into one MP3…" : `Generating audio: ${job.done} of ${job.total} paragraphs`;
    setTimeout(() => pollExport(id), 1000);
  } catch (e) { exportFailed(e.message); }
}

function exportFailed(msg) {
  $("dlSpinner").classList.add("hidden");
  $("dlTitle").textContent = "Download failed";
  $("dlDetail").textContent = msg;
  $("dlRetryBtn").classList.remove("hidden");
  $("downloadBtn").disabled = false;
}

/* ======================= navigation / init ======================= */

function goHome() { stopAudio(); stopPreview(); state.exportJob = null; show("homeView"); }
$("brand").addEventListener("click", goHome);
$("newDocBtn").addEventListener("click", goHome);

(async function init() {
  try { Object.assign(state.settings, JSON.parse(localStorage.getItem(LS_SETTINGS)) || {}); } catch (_) {}
  state.settings.speed = Math.min(1.5, Math.max(0.75, Number(state.settings.speed) || 1));
  try {
    state.config = await (await api("/api/config")).json();
    if (!state.config.emotions.find((e) => e.id === state.settings.emotion)) state.settings.emotion = state.config.default_emotion;
  } catch (e) {
    showHomeError(e.message, null);
    $("homeRetryBtn").textContent = "Reload";
    $("homeRetryBtn").onclick = () => location.reload();
  }
  show("homeView");
  // warm up the voice list in the background
  if (state.config) api("/api/voices").then((r) => r.json()).then((d) => { state.voices = d.voices; }).catch(() => {});
})();
