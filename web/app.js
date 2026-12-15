"use strict";

const $ = (s) => document.querySelector(s);
const LISTEN_CHECKPOINTS = [4, 7, 10]; // seconds of audio sent for recognition
const HISTORY_KEY = "soundmatch.history";
const COLORS = { bg: "#0d1117", accent: "#4493f8", muted: "#8b949e", grid: "#21262d", bar: "#3d444d", text: "#e6edf3" };

// ---------- helpers ----------
const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function fmtTime(sec) {
  if (!isFinite(sec) || sec < 0) return "0:00";
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m}:${String(s).padStart(2, "0")}`;
}

function toast(msg) {
  const el = document.createElement("div");
  el.className = "toast";
  el.textContent = msg;
  document.body.appendChild(el);
  setTimeout(() => el.remove(), 3500);
}

class ApiError extends Error {
  constructor(message, status, data) {
    super(message);
    this.status = status;
    this.data = data;
  }
}

async function api(path, opts) {
  let res;
  try {
    res = await fetch(path, opts);
  } catch {
    throw new ApiError("Server unreachable. Is it running?", 0, null);
  }
  if (res.status === 204) return null;
  let body = null;
  try { body = await res.json(); } catch {}
  if (!res.ok) {
    const d = body && body.detail;
    let msg = res.statusText || `HTTP ${res.status}`;
    if (typeof d === "string") msg = d;
    else if (d && typeof d.message === "string") msg = d.message;
    else if (Array.isArray(d) && d[0] && d[0].msg) msg = d[0].msg;
    throw new ApiError(msg, res.status, d);
  }
  return body;
}

// ---------- navigation ----------
document.querySelectorAll(".tab").forEach((btn) => btn.addEventListener("click", () => showView(btn.dataset.view)));
document.querySelectorAll("[data-goto]").forEach((btn) => btn.addEventListener("click", () => showView(btn.dataset.goto)));

function showView(name) {
  document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("active", b.dataset.view === name));
  document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${name}`));
  if (name === "library" && !library.loaded) loadLibrary(true);
  if (name === "history") renderHistory();
}

// ---------- stats ----------
const libStats = { tracks: 0 };

async function loadStats() {
  try {
    const s = await api("/api/stats");
    libStats.tracks = s.tracks;
    $("#stats").textContent = `${s.tracks.toLocaleString()} songs · ${s.hashes.toLocaleString()} hashes`;
    $("#library-count").textContent = s.tracks ? `(${s.tracks.toLocaleString()})` : "";
    $("#empty-banner").classList.toggle("hidden", s.tracks > 0);
  } catch (e) {
    $("#stats").textContent = e.message;
  }
}

// ---------- player ----------
const audio = $("#audio");
let current = null;

function setNowPlaying(track) {
  $("#np-title").textContent = track ? track.title || "Untitled" : "Nothing playing";
  $("#np-artist").textContent = track ? track.artist || "" : "";
  $("#play-btn").disabled = !track;
}

function playTrack(track, offset = 0) {
  if (!track) return;
  if (track.available === false) {
    toast("The audio file for this song is not available");
    return;
  }
  if (current && current.id === track.id) {
    audio.currentTime = offset;
    audio.play().catch(() => {});
    return;
  }
  current = track;
  audio.src = `/api/tracks/${track.id}/audio`;
  setNowPlaying(track);
  audio.addEventListener("loadedmetadata", () => { audio.currentTime = offset; }, { once: true });
  audio.play().catch(() => {});
  markPlaying();
}

function stopPlayer() {
  audio.pause();
  audio.removeAttribute("src");
  audio.load();
  current = null;
  setNowPlaying(null);
  $("#play-btn").textContent = "Play";
  markPlaying();
}

function markPlaying() {
  document.querySelectorAll(".track-row[data-id]").forEach((r) =>
    r.classList.toggle("playing", !!current && Number(r.dataset.id) === current.id)
  );
}

$("#play-btn").addEventListener("click", () => (audio.paused ? audio.play().catch(() => {}) : audio.pause()));
audio.addEventListener("play", () => ($("#play-btn").textContent = "Pause"));
audio.addEventListener("pause", () => ($("#play-btn").textContent = "Play"));
audio.addEventListener("error", () => { if (current) toast("Could not play this file"); });
audio.addEventListener("timeupdate", () => {
  $("#t-cur").textContent = fmtTime(audio.currentTime);
  $("#t-dur").textContent = fmtTime(audio.duration);
  $("#seekfill").style.width = `${(100 * audio.currentTime) / (audio.duration || 1)}%`;
});
$("#seekbar").addEventListener("click", (e) => {
  const r = e.currentTarget.getBoundingClientRect();
  if (audio.duration) audio.currentTime = ((e.clientX - r.left) / r.width) * audio.duration;
});
$("#volume").addEventListener("input", (e) => (audio.volume = Number(e.target.value)));
audio.volume = 0.8;

// ---------- track rows ----------
const trackIndex = new Map();

function trackRow(t, i, { extra = "", actions = false } = {}) {
  trackIndex.set(t.id, t);
  const middle = extra || `<span class="num muted">${(t.hashes ?? 0).toLocaleString()}</span>`;
  const acts = actions
    ? `<span class="actions">
         <button class="link" data-edit="${t.id}">Edit</button>
         <button class="link danger" data-delete="${t.id}">Delete</button>
       </span>`
    : "<span></span>";
  return `<div class="track-row" data-id="${t.id}" data-offset="${t.offset_s || 0}" title="Click to play">
    <span class="idx">${i}</span>
    <div class="t-main"><div class="title">${esc(t.title)}</div><div class="muted">${esc(t.artist) || "—"}</div></div>
    ${middle}
    <span class="num muted">${fmtTime(t.duration)}</span>
    ${acts}
  </div>`;
}

document.addEventListener("click", (e) => {
  const edit = e.target.closest("[data-edit]");
  if (edit) return editTrack(Number(edit.dataset.edit));
  const del = e.target.closest("[data-delete]");
  if (del) return deleteTrack(Number(del.dataset.delete));
  const row = e.target.closest(".track-row[data-id]");
  if (!row) return;
  const t = trackIndex.get(Number(row.dataset.id));
  if (t) playTrack(t, Number(row.dataset.offset) || 0);
});

// ---------- library ----------
const library = { offset: 0, total: 0, q: "", loaded: false, req: 0 };

async function loadLibrary(reset) {
  const req = ++library.req;
  const offset = reset ? 0 : library.offset;
  try {
    const data = await api(`/api/tracks?q=${encodeURIComponent(library.q)}&offset=${offset}&limit=50`);
    if (req !== library.req) return; // a newer search started meanwhile
    if (reset) $("#library-list").innerHTML = "";
    library.total = data.total;
    library.loaded = true;
    library.offset = offset + data.items.length;
    let html = data.items.map((t, i) => trackRow(t, offset + i + 1, { actions: true })).join("");
    if (!html && reset) {
      html = library.q
        ? '<div class="empty">No songs match your search.</div>'
        : '<div class="empty">No songs yet. Use “Add songs…” to fingerprint your first tracks.</div>';
    }
    $("#library-list").insertAdjacentHTML("beforeend", html);
    $("#load-more").classList.toggle("hidden", library.offset >= library.total);
    markPlaying();
  } catch (e) {
    if (req === library.req) $("#library-list").innerHTML = `<div class="empty">${esc(e.message)}</div>`;
  }
}

let searchTimer;
$("#search").addEventListener("input", (e) => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => { library.q = e.target.value.trim(); loadLibrary(true); }, 250);
});
$("#load-more").addEventListener("click", () => loadLibrary(false));

function refreshAll() {
  loadStats();
  library.loaded = false;
  if ($("#view-library").classList.contains("active")) loadLibrary(true);
}

// ---------- add songs ----------
const AUDIO_EXT = /\.(mp3|wav|flac|ogg|m4a)$/i;
const uploads = { queue: [], running: false };

function addFiles(fileList) {
  const files = [...fileList];
  const bad = files.filter((f) => !AUDIO_EXT.test(f.name));
  if (bad.length) toast(`Skipped ${bad.length} file(s): use MP3, WAV, FLAC, OGG or M4A`);
  const good = files.filter((f) => AUDIO_EXT.test(f.name));
  if (!good.length) return;
  const box = $("#upload-queue");
  box.classList.remove("hidden");
  for (const f of good) {
    const el = document.createElement("div");
    el.className = "upload-item";
    el.innerHTML = `<span class="name">${esc(f.name)}</span><span class="msg">waiting</span>`;
    box.appendChild(el);
    uploads.queue.push({ file: f, el });
  }
  runUploads();
}

async function runUploads() {
  if (uploads.running) return;
  uploads.running = true;
  let added = 0;
  while (uploads.queue.length) {
    const { file, el } = uploads.queue.shift();
    const msg = el.querySelector(".msg");
    msg.textContent = "fingerprinting…";
    const fd = new FormData();
    fd.append("file", file, file.name);
    try {
      const t = await api("/api/tracks", { method: "POST", body: fd });
      added++;
      el.className = "upload-item ok";
      msg.textContent = `added: ${t.artist ? t.artist + " – " : ""}${t.title} (${t.hashes.toLocaleString()} hashes)`;
    } catch (e) {
      el.className = `upload-item ${e.status === 409 ? "dup" : "err"}`;
      msg.textContent = e.message;
    }
    msg.title = msg.textContent;
  }
  uploads.running = false;
  if (added) refreshAll();
}

$("#add-input").addEventListener("change", (e) => { addFiles(e.target.files); e.target.value = ""; });
dropTarget($("#add-dropzone"), (files) => addFiles(files));

function dropTarget(el, onFiles) {
  ["dragenter", "dragover"].forEach((ev) => el.addEventListener(ev, (e) => { e.preventDefault(); el.classList.add("drag"); }));
  ["dragleave", "drop"].forEach((ev) => el.addEventListener(ev, (e) => { e.preventDefault(); el.classList.remove("drag"); }));
  el.addEventListener("drop", (e) => e.dataTransfer.files.length && onFiles(e.dataTransfer.files));
}

// ---------- edit / delete (dialog) ----------
const dialog = $("#dialog");
let dialogResolve = null;

function openDialog({ title, body, ok = "Save", danger = false }) {
  $("#dialog-title").textContent = title;
  $("#dialog-body").innerHTML = body;
  $("#dialog-ok").textContent = ok;
  $("#dialog-ok").className = `btn ${danger ? "btn-danger" : "btn-primary"}`;
  dialog.showModal();
  const first = dialog.querySelector("input");
  if (first) first.select();
  return new Promise((resolve) => { dialogResolve = resolve; });
}

function closeDialog(value) {
  if (dialog.open) dialog.close();
  if (dialogResolve) { const r = dialogResolve; dialogResolve = null; r(value); }
}

$("#dialog-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const values = {};
  dialog.querySelectorAll("input[name]").forEach((i) => (values[i.name] = i.value));
  closeDialog(values);
});
$("#dialog-cancel").addEventListener("click", () => closeDialog(null));
dialog.addEventListener("cancel", (e) => { e.preventDefault(); closeDialog(null); });

async function editTrack(id) {
  const t = trackIndex.get(id);
  if (!t) return;
  const v = await openDialog({
    title: "Edit song",
    body: `<label for="f-title">Title</label><input id="f-title" name="title" required maxlength="300" value="${esc(t.title)}" />
           <label for="f-artist">Artist</label><input id="f-artist" name="artist" maxlength="300" value="${esc(t.artist)}" />`,
  });
  if (!v) return;
  if (!v.title.trim()) return toast("Title cannot be empty");
  try {
    const updated = await api(`/api/tracks/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title: v.title.trim(), artist: v.artist.trim() }),
    });
    trackIndex.set(id, { ...t, ...updated });
    if (current && current.id === id) { current = { ...current, ...updated }; setNowPlaying(current); }
    updateHistoryEntry(updated);
    refreshAll();
  } catch (e) {
    toast(e.message);
  }
}

async function deleteTrack(id) {
  const t = trackIndex.get(id);
  if (!t) return;
  const ok = await openDialog({
    title: "Delete song?",
    body: `<p>“${esc(t.title)}” and its ${(t.hashes ?? 0).toLocaleString()} hashes will be removed from the library.</p>`,
    ok: "Delete",
    danger: true,
  });
  if (!ok) return;
  try {
    await api(`/api/tracks/${id}`, { method: "DELETE" });
    if (current && current.id === id) stopPlayer();
    removeHistoryEntry(id);
    toast("Song deleted");
    refreshAll();
  } catch (e) {
    toast(e.message);
  }
}

// ---------- history ----------
function getHistory() {
  try {
    const h = JSON.parse(localStorage.getItem(HISTORY_KEY) || "[]");
    return Array.isArray(h) ? h : [];
  } catch {
    return [];
  }
}
const saveHistory = (h) => localStorage.setItem(HISTORY_KEY, JSON.stringify(h.slice(0, 100)));

function addHistory(track) {
  const { id, title, artist, duration, hashes, offset_s } = track;
  const h = getHistory().filter((x) => x.id !== id);
  h.unshift({ id, title, artist, duration, hashes, offset_s, at: Date.now() });
  saveHistory(h);
}
function updateHistoryEntry(t) {
  saveHistory(getHistory().map((x) => (x.id === t.id ? { ...x, title: t.title, artist: t.artist } : x)));
}
function removeHistoryEntry(id) {
  saveHistory(getHistory().filter((x) => x.id !== id));
}

function renderHistory() {
  const h = getHistory();
  $("#history-list").innerHTML = h.length
    ? h.map((t, i) => trackRow(t, i + 1, { extra: `<span class="num muted small">${new Date(t.at).toLocaleDateString()}</span>` })).join("")
    : '<div class="empty">Songs you identify will appear here.</div>';
  markPlaying();
}
$("#clear-history").addEventListener("click", () => { localStorage.removeItem(HISTORY_KEY); renderHistory(); });

// ---------- result ----------
function renderResult(res, final) {
  const el = $("#result");
  el.classList.remove("hidden");
  const best = res.candidates[0];
  const facts = (items) =>
    `<dl class="facts">${items.map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join("")}</dl>`;

  if (!best) {
    $("#explain").classList.add("hidden");
    el.innerHTML = final
      ? `<div class="card result-card warn"><div class="status-warn">No match</div>
         <p class="muted">${libStats.tracks ? "None of the clip's hashes were found. Try a longer or cleaner recording." : "The library is empty: add songs first."}</p>
         ${facts([["Clip", `${res.query_seconds} s`], ["Peaks", res.n_peaks], ["Hashes", res.n_query_hashes], ["Time", `${res.ms} ms`]])}</div>`
      : "";
    if (final) renderExplain(res, null);
    return;
  }

  trackIndex.set(best.id, best);
  const status = res.matched
    ? `<div class="status-ok">Match</div>`
    : `<div class="status-warn">${final ? "Not confident — closest candidate" : "Listening… best guess so far"}</div>`;
  const others = res.candidates.slice(1);
  el.innerHTML = `
    <div class="card result-card ${res.matched ? "" : "warn"}">
      <div class="result-head">
        <div>
          ${status}
          <div class="result-title">${esc(best.title)}</div>
          <div class="muted">${esc(best.artist) || "Unknown artist"}</div>
        </div>
        <button class="btn btn-primary" data-play="${best.id}" data-offset="${best.offset_s}" ${best.available ? "" : "disabled"}>
          Play from ${fmtTime(best.offset_s)}</button>
      </div>
      ${facts([
        ["Confidence", `${Math.round(res.confidence * 100)} %`],
        ["Aligned hashes", `${best.score} / ${res.n_query_hashes}`],
        ["Position in song", fmtTime(best.offset_s)],
        ["Search time", `${res.ms} ms`],
      ])}
    </div>
    ${others.length ? `<h2>Other candidates</h2><div class="table">
      <div class="track-row head"><span>#</span><span>Title</span><span class="num">Aligned</span><span class="num">Length</span><span></span></div>
      ${others.map((c, i) => trackRow(c, i + 2, { extra: `<span class="num">${c.score}</span>` })).join("")}</div>` : ""}`;
  el.querySelector("[data-play]").addEventListener("click", (e) => {
    const b = e.currentTarget;
    playTrack(trackIndex.get(Number(b.dataset.play)), Number(b.dataset.offset));
  });
  markPlaying();
  if (final || res.matched) renderExplain(res, best);
  if (res.matched) addHistory(best);
}

// ---------- charts ----------
function axes(ctx, W, H, pad, xLabel, yLabel, xMin, xMax, yMax, xFmt) {
  ctx.clearRect(0, 0, W, H);
  ctx.fillStyle = COLORS.bg;
  ctx.fillRect(0, 0, W, H);
  ctx.strokeStyle = COLORS.grid;
  ctx.fillStyle = COLORS.muted;
  ctx.font = "13px -apple-system, Segoe UI, Roboto, sans-serif";
  ctx.lineWidth = 1;
  for (let i = 0; i <= 4; i++) {
    const y = Math.round(pad.t + ((H - pad.t - pad.b) * i) / 4) + 0.5;
    ctx.beginPath(); ctx.moveTo(pad.l, y); ctx.lineTo(W - pad.r, y); ctx.stroke();
    ctx.textAlign = "right";
    ctx.fillText(String(Math.round(yMax * (1 - i / 4))), pad.l - 6, y + 4);
  }
  ctx.textAlign = "center";
  for (let i = 0; i <= 5; i++) {
    const x = pad.l + ((W - pad.l - pad.r) * i) / 5;
    ctx.fillText(xFmt(xMin + ((xMax - xMin) * i) / 5), x, H - pad.b + 17);
  }
  ctx.fillText(xLabel, (W + pad.l - pad.r) / 2, H - 4);
  ctx.save();
  ctx.translate(14, (H - pad.b + pad.t) / 2);
  ctx.rotate(-Math.PI / 2);
  ctx.fillText(yLabel, 0, 0);
  ctx.restore();
}

function renderExplain(res, best) {
  const ex = res.explain;
  if (!ex) return;
  $("#explain").classList.remove("hidden");
  const pad = { l: 56, r: 14, t: 12, b: 40 };

  // 1. constellation map of the clip
  const c1 = $("#constellation"), g1 = c1.getContext("2d");
  const W = c1.width, H = c1.height;
  const maxT = Math.max(res.query_seconds, 1);
  const maxF = Math.min(ex.max_hz, 4000); // most peaks are below 4 kHz
  axes(g1, W, H, pad, "time in clip (s)", "frequency (Hz)", 0, maxT, maxF, (v) => v.toFixed(1));
  g1.fillStyle = COLORS.accent;
  for (const [t, f] of ex.peaks) {
    if (f > maxF) continue;
    const x = pad.l + (t / maxT) * (W - pad.l - pad.r);
    const y = H - pad.b - (f / maxF) * (H - pad.t - pad.b);
    g1.fillRect(x - 1.5, y - 1.5, 3, 3);
  }
  $("#explain-peaks").textContent = `${res.n_peaks} peaks → ${res.n_query_hashes} hashes`;

  // 2. offset histogram for the best candidate
  const c2 = $("#histogram"), g2 = c2.getContext("2d");
  const hist = best ? ex.histogram : [];
  if (!hist.length) {
    axes(g2, W, H, pad, "offset (s)", "hashes", 0, 1, 1, () => "");
    g2.fillStyle = COLORS.muted;
    g2.textAlign = "center";
    g2.fillText("No hash of this clip is in the library", W / 2, H / 2);
    $("#explain-hist").textContent = "";
    return;
  }
  const xs = hist.map((h) => h[0]);
  let xMin = Math.min(...xs), xMax = Math.max(...xs) + 0.5;
  if (xMax - xMin < 10) { xMin -= 5; xMax += 5; }
  const yMax = Math.max(...hist.map((h) => h[1]), 1);
  axes(g2, W, H, pad, `offset in "${best.title.slice(0, 32)}" (s)`, "hashes", xMin, xMax, yMax, (v) => v.toFixed(0));
  const plotW = W - pad.l - pad.r, plotH = H - pad.t - pad.b;
  const bw = Math.max(2, (0.5 / (xMax - xMin)) * plotW);
  for (const [x, n] of hist) {
    const px = pad.l + ((x - xMin) / (xMax - xMin)) * plotW;
    const ph = (n / yMax) * plotH;
    g2.fillStyle = n === yMax ? COLORS.accent : COLORS.bar;
    g2.fillRect(px, H - pad.b - ph, bw, ph);
  }
  $("#explain-hist").textContent = `max ${yMax} hashes at ${fmtTime(best.offset_s)}`;
}

// ---------- recognition ----------
async function recognizeBlob(blob, filename) {
  const fd = new FormData();
  fd.append("file", blob, filename);
  return api("/api/recognize", { method: "POST", body: fd });
}

// ---------- microphone ----------
let session = null;

$("#listen-btn").addEventListener("click", () => (session ? stopListening("Stopped") : startListening()));

function setStatus(text) { $("#status").textContent = text; }

function setListenButton(recording) {
  const b = $("#listen-btn");
  b.classList.toggle("recording", recording);
  b.setAttribute("aria-label", recording ? "Stop" : "Listen");
  b.title = recording ? "Stop" : "Listen";
}

async function startListening() {
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    toast("Microphone not available (open the app on http://localhost)");
    return;
  }
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false },
    });
  } catch {
    toast("Microphone access denied");
    return;
  }
  if (!audio.paused) audio.pause(); // don't recognize our own playback
  const ctx = new AudioContext();
  const src = ctx.createMediaStreamSource(stream);
  const analyser = ctx.createAnalyser();
  analyser.fftSize = 2048;
  const proc = ctx.createScriptProcessor(4096, 1, 1);
  const s = { stream, ctx, proc, analyser, chunks: [], samples: 0, nextCheck: 0, done: false };
  session = s;

  proc.onaudioprocess = (e) => {
    if (session !== s || s.done) return;
    const data = new Float32Array(e.inputBuffer.getChannelData(0));
    s.chunks.push(data);
    s.samples += data.length;
    const secs = s.samples / ctx.sampleRate;
    const total = LISTEN_CHECKPOINTS[LISTEN_CHECKPOINTS.length - 1];
    $("#listen-progress").style.width = `${Math.min(100, (100 * secs) / total)}%`;
    if (s.nextCheck < LISTEN_CHECKPOINTS.length && secs >= LISTEN_CHECKPOINTS[s.nextCheck]) {
      const isLast = s.nextCheck === LISTEN_CHECKPOINTS.length - 1;
      s.nextCheck++;
      checkpoint(s, isLast);
    }
  };
  src.connect(analyser);
  src.connect(proc);
  proc.connect(ctx.destination); // required for ScriptProcessor to run (outputs silence)

  setListenButton(true);
  $("#wave").classList.remove("hidden");
  setStatus("Listening…");
  $("#result").classList.add("hidden");
  $("#explain").classList.add("hidden");
  drawLevel();
}

async function checkpoint(s, isLast) {
  if (isLast) s.done = true; // stop collecting audio, wait for the final answer
  const wav = encodeWav(s.chunks, s.ctx.sampleRate);
  try {
    const res = await recognizeBlob(wav, "mic.wav");
    if (session !== s) return;
    if (res.matched || isLast) {
      renderResult(res, true);
      stopListening(res.matched ? "Match found" : "No confident match");
    } else {
      renderResult(res, false);
      setStatus("Listening… not confident yet");
    }
  } catch (e) {
    if (session !== s) return;
    toast(e.message);
    if (isLast) stopListening("Error");
  }
}

function stopListening(msg) {
  const s = session;
  if (!s) return;
  session = null;
  s.done = true;
  try { s.proc.disconnect(); } catch {}
  s.stream.getTracks().forEach((t) => t.stop());
  s.ctx.close().catch(() => {});
  setListenButton(false);
  setStatus(msg || "Ready");
  $("#listen-progress").style.width = "0";
  clearLevel();
  $("#wave").classList.add("hidden");
}

function encodeWav(chunks, sampleRate) {
  const n = chunks.reduce((a, c) => a + c.length, 0);
  const buf = new ArrayBuffer(44 + n * 2);
  const v = new DataView(buf);
  const str = (o, s) => [...s].forEach((c, i) => v.setUint8(o + i, c.charCodeAt(0)));
  str(0, "RIFF"); v.setUint32(4, 36 + n * 2, true); str(8, "WAVE");
  str(12, "fmt "); v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
  v.setUint32(24, sampleRate, true); v.setUint32(28, sampleRate * 2, true);
  v.setUint16(32, 2, true); v.setUint16(34, 16, true);
  str(36, "data"); v.setUint32(40, n * 2, true);
  let o = 44;
  for (const c of chunks)
    for (let i = 0; i < c.length; i++, o += 2) v.setInt16(o, Math.max(-1, Math.min(1, c[i])) * 0x7fff, true);
  return new Blob([buf], { type: "audio/wav" });
}

// ---------- input level (live spectrum while listening) ----------
const wave = $("#wave");
const wg = wave.getContext("2d");

function drawLevel() {
  if (!session) return;
  const data = new Uint8Array(session.analyser.frequencyBinCount);
  session.analyser.getByteFrequencyData(data);
  wg.clearRect(0, 0, wave.width, wave.height);
  const bars = 80;
  const w = wave.width / bars;
  wg.fillStyle = COLORS.bar;
  for (let i = 0; i < bars; i++) {
    const v = data[Math.floor((i / bars) * data.length * 0.5)] / 255;
    const h = Math.max(1, v * wave.height);
    wg.fillRect(i * w + 1, wave.height - h, w - 2, h);
  }
  requestAnimationFrame(drawLevel);
}
function clearLevel() { wg.clearRect(0, 0, wave.width, wave.height); }

// ---------- identify from a file ----------
$("#file-input").addEventListener("change", (e) => e.target.files[0] && identifyFile(e.target.files[0]));
dropTarget($("#view-identify .card"), (files) => identifyFile(files[0]));

async function identifyFile(file) {
  if (session) stopListening();
  setStatus(`Analyzing ${file.name}…`);
  $("#explain").classList.add("hidden");
  try {
    const res = await recognizeBlob(file, file.name);
    renderResult(res, true);
    setStatus(res.matched ? "Match found" : "No confident match");
  } catch (e) {
    setStatus("Error");
    toast(e.message);
  } finally {
    $("#file-input").value = "";
  }
}

// Don't let a file dropped outside a drop target navigate away from the app.
["dragover", "drop"].forEach((ev) => window.addEventListener(ev, (e) => e.preventDefault()));

loadStats();
