/* Review editor: player + multi-track timeline + timed comments + LLM fix plan. Uses helpers from app.js. */
"use strict";

window.renderReview = async function renderReview(main, pid) {
  const FPS = 24;
  let TRACKS = [];
  const AUDIO_COLORS = { dialogue: "#5aa9ff", clip: "#4d8fd8", effects: "#b48cff", narration: "#3ccf8e", sfx: "#f7c948", music: "#ff8a5c" };
  const COLORS = { open: "#f5a524", planned: "#5aa9ff", fixing: "#f7c948", fixed: "#3ccf8e", wontfix: "#646b7c", suggested: "#b48cff" };
  const CATS = [["picture", "Picture glitch / artefact"], ["identity", "Face / identity / outfit"], ["motion", "Motion / action"], ["camera", "Camera / framing"],
    ["audio", "Sound / music"], ["dialogue", "Dialogue / voice"], ["lipsync", "Lip sync"], ["continuity", "Continuity"], ["timing", "Timing / pacing"], ["other", "Other"]];

  let R = await API.get(`/api/projects/${pid}/review`);
  const audioTracks = () => R.audio_tracks || [];
  TRACKS = [["ruler", "", 24], ["thumbs", "Picture", 54], ["shots", "Shots", 38], ["audio", "Final mix", audioTracks().length ? 44 : 64],
    ...audioTracks().map((t) => [`a:${t.id}`, t.label, 40]), ["comments", "Comments", 34]];
  const TRACK_OPTS = [["both", "Picture + sound"], ["video", "Picture only"], ["audio", "Sound (all)"], ...audioTracks().map((t) => [t.id, `Sound: ${t.label}`])];
  const trackName = (id) => (TRACK_OPTS.find((x) => x[0] === id) || [, id])[1];
  let target = { track: null, layer: "" };   // set by clicking a sound track or one of its items
  let pps = 0;                       // pixels per second (zoom)
  let selA = null, selB = null;      // selection in seconds
  let selectedComment = null;
  let sideTab = "comments";
  let loopSel = false;
  let fixDraft = R.fix_plan ? JSON.parse(JSON.stringify(R.fix_plan)) : null;
  const thumbImgs = [];
  let pauses = null, pausesBusy = false, pausesAll = false;
  let cutDraft = JSON.parse(JSON.stringify(R.cuts || { shots: [], ranges: [] }));

  // ---------------------------------------------------------------------------- layout
  const video = h("video", { src: API.file(pid, R.film), preload: "auto", playsinline: true });
  const player = h("div", { class: "rv-player" }, video);
  const side = h("div", { class: "rv-side" });
  const tc = h("div", { class: "tc" }, "00:00:00");
  const where = h("span", { class: "small muted" });
  const selInfo = h("span", { class: "small" });
  const zoom = h("input", { type: "range", min: 0, max: 100, value: 0, style: { width: "130px" } });
  const playBtn = h("button", { title: "Play / pause (Space)", onclick: () => toggle() }, "▶");
  const bar = h("div", { class: "rv-bar" },
    h("button", { class: "sm", title: "Previous shot", onclick: () => jumpShot(-1) }, "|◂ shot"),
    h("button", { class: "sm", title: "Back one frame (←)", onclick: () => step(-1) }, "◂ 1f"),
    playBtn,
    h("button", { class: "sm", title: "Forward one frame (→)", onclick: () => step(1) }, "1f ▸"),
    h("button", { class: "sm", title: "Next shot", onclick: () => jumpShot(1) }, "shot ▸|"),
    tc, where, h("div", { class: "grow" }),
    h("button", { class: "sm", title: "Mark in (I)", onclick: () => markIn() }, "[ In"),
    h("button", { class: "sm", title: "Mark out (O)", onclick: () => markOut() }, "Out ]"),
    selInfo,
    h("button", { class: "sm ghost", title: "Clear selection (Esc)", onclick: () => { selA = selB = null; selectedComment = null; draw(); drawSide(); } }, "✕"),
    h("button", { class: "sm", title: "Play the selection", onclick: () => playSel() }, "▶ sel"),
    h("button", { class: "sm", title: "Cut the selected stretch out of the film (X). Nothing is rendered again; Cuts tab puts it back", onclick: () => cutSel() }, "✂ Cut"),
    chk("Loop", false, (v) => (loopSel = v)),
    sel([[0.25, "0.25×"], [0.5, "0.5×"], [1, "1×"], [1.5, "1.5×"], [2, "2×"]], 1, (v) => (video.playbackRate = Number(v)), { style: { width: "auto" }, title: "Playback speed" }),
    h("span", { class: "row", style: { flexWrap: "nowrap", gap: "6px" } }, h("span", { class: "small muted" }, "Zoom"), zoom));
  const labels = h("div", { class: "rv-labels" }, TRACKS.map(([k, l, ht]) => h("div", { style: { "--h": ht + "px" }, title: k.startsWith("a:") ? (audioTracks().find((t) => `a:${t.id}` === k)?.note || "") : "" },
    k.startsWith("a:") ? h("span", { class: "dot", style: { background: AUDIO_COLORS[k.slice(2)] || "#888", marginRight: "6px" } }) : null, l,
    k === "a:clip" ? h("button", { class: "ghost sm", title: "Separate each clip's voices from its other sounds to see dialogue and effects on their own rows (the film is not changed)",
      onclick: async () => { await act(() => API.post(`/api/projects/${pid}/review/separate`), "Separating the voices — the Dialogue and Clip effects rows appear when it finishes"); } }, "Split") : null,
    k.startsWith("a:") && !audioTracks().find((t) => `a:${t.id}` === k)?.in_film ? h("span", { class: "faint small", style: { marginLeft: "4px" }, title: "this track is not used in the film (see Sound → Sound from the clips)" }, "· off") : null,
    k === "audio" ? h("button", { class: "ghost sm", title: "Mute / unmute", onclick: (e) => { video.muted = !video.muted; e.target.textContent = video.muted ? "unmute" : "mute"; draw(); } }, "mute") : null)));
  const canvas = h("canvas", {});
  const scroll = h("div", { class: "rv-scroll" }, canvas);
  const tl = h("div", { class: "rv-tl" }, labels, scroll);
  const header = h("div", { class: "page-head" },
    h("a", { href: `#/p/${pid}`, class: "muted" }, "← Project"), h("h1", {}, "Review"), h("span", { class: "badge" }, R.film),
    h("span", { class: "muted small" }, `${R.width}×${R.height} · ${R.duration.toFixed(1)}s · ${R.timeline.length} shots`),
    h("div", { class: "grow" }),
    h("span", { class: "small faint" }, h("kbd", {}, "Space"), " play ", h("kbd", {}, "←→"), " frame ", h("kbd", {}, "⇧←→"), " 1s ", h("kbd", {}, "I"), h("kbd", {}, "O"), " in/out ", h("kbd", {}, "C"), " comment ", h("kbd", {}, "X"), " cut"),
    h("a", { href: API.file(pid, R.film), download: R.film.split("/").pop() }, h("button", { class: "sm" }, "↓ Download")));
  main.append(header, h("div", { class: "rv" }, h("div", { class: "rv-top" }, player, side), bar, tl));

  // ---------------------------------------------------------------------------- data helpers
  const segAt = (t) => R.timeline.find((s) => t >= s.start && t < s.end) || (t >= R.duration - 1e-3 ? R.timeline[R.timeline.length - 1] : null);
  const frameIn = (seg, t) => Math.max(0, Math.min(seg.frames - 1, Math.floor((t - seg.start) * FPS + 1e-4)));
  const filmTime = (shot, frame) => { const s = R.timeline.find((x) => x.shot === shot); return s ? s.start + frame / FPS : 0; };
  const selRange = () => (selA == null ? null : [Math.min(selA, selB ?? selA), Math.max(selA, selB ?? selA)]);
  const seek = (t) => { video.currentTime = Math.max(0, Math.min(R.duration - 0.001, t)) + 0.0005; tick(); };
  function step(n) { video.pause(); seek(Math.round(video.currentTime * FPS + n) / FPS); }
  function toggle() { if (video.paused) video.play(); else video.pause(); }
  function jumpShot(dir) {
    const t = video.currentTime, cur = segAt(t);
    const i = cur ? R.timeline.indexOf(cur) : 0;
    const target = dir < 0 && cur && t - cur.start > 0.3 ? cur : R.timeline[Math.max(0, Math.min(R.timeline.length - 1, i + dir))];
    if (target) seek(target.start);
  }
  function markIn() { selA = video.currentTime; if (selB == null || selB < selA) selB = Math.min(R.duration, selA + 1); draw(); drawSide(); }
  function markOut() { selB = video.currentTime; if (selA == null || selA > selB) selA = Math.max(0, selB - 1); draw(); drawSide(); }
  function playSel() { const r = selRange(); if (!r) return; seek(r[0]); video.play(); }

  // ---------------------------------------------------------------------------- canvas timeline
  const totalH = TRACKS.reduce((a, t) => a + t[2], 0);
  const trackY = {}; { let y = 0; for (const [k, , ht] of TRACKS) { trackY[k] = [y, ht]; y += ht; } }
  function fitPps() { return Math.max(20, (scroll.clientWidth - 20) / Math.max(1, R.duration)); }
  function setZoom() { const min = fitPps(); pps = min * Math.pow(400 / min > 1 ? 400 / min : 1, zoom.value / 100); layout(); }
  function layout() {
    const dpr = window.devicePixelRatio || 1;
    const w = Math.max(scroll.clientWidth, Math.ceil(R.duration * pps) + 20);
    canvas.width = w * dpr; canvas.height = totalH * dpr; canvas.style.width = w + "px"; canvas.style.height = totalH + "px";
    canvas.getContext("2d").setTransform(dpr, 0, 0, dpr, 0, 0);
    draw();
  }
  function niceStep() { const want = 80 / pps; for (const s of [1 / FPS, 0.25, 0.5, 1, 2, 5, 10, 15, 30, 60, 120]) if (s >= want) return s; return 300; }
  function draw() {
    const ctx = canvas.getContext("2d");
    const W = canvas.width / (window.devicePixelRatio || 1);
    ctx.clearRect(0, 0, W, totalH);
    ctx.font = "11px system-ui, sans-serif"; ctx.textBaseline = "middle";
    // track backgrounds
    for (const [k, , ht] of TRACKS) { const [y] = trackY[k]; ctx.fillStyle = k === "ruler" ? "#121419" : "#16181e"; ctx.fillRect(0, y, W, ht); ctx.fillStyle = "#2a2e39"; ctx.fillRect(0, y + ht - 1, W, 1); }
    // ruler
    { const [y, ht] = trackY.ruler; const st = niceStep(); ctx.fillStyle = "#9097a7";
      for (let t = 0; t <= R.duration + 1e-6; t += st) { const x = Math.round(t * pps) + 0.5; ctx.fillRect(x, y + ht - 8, 1, 8); ctx.fillText(st < 1 ? fmtTC(t) : `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, "0")}`, x + 3, y + 9); }
      if (pps * (1 / FPS) > 5) { ctx.fillStyle = "#3a3f4c"; for (let f = 0; f < R.duration * FPS; f++) ctx.fillRect(Math.round(f / FPS * pps), y + ht - 4, 1, 4); } }
    // thumbnails
    { const [y, ht] = trackY.thumbs; const th = ht - 6; const every = R.thumb_every;
      const aspect = R.width / R.height; const tw = th * aspect; const stepN = Math.max(1, Math.ceil(tw / (pps * every)));
      for (let i = 0; i < thumbImgs.length; i += stepN) { const im = thumbImgs[i]; if (!im.complete || !im.naturalWidth) continue;
        const x0 = i * every * pps, x1 = Math.min(R.duration * pps, (i + stepN) * every * pps);   // repeat the frame across its slot
        ctx.save(); ctx.beginPath(); ctx.rect(x0, y + 3, x1 - x0 - 1, th); ctx.clip();
        for (let x = x0; x < x1; x += tw) ctx.drawImage(im, x, y + 3, tw, th);
        ctx.restore(); } }
    // shots
    { const [y, ht] = trackY.shots; let lastScene = null, hue = 0;
      R.timeline.forEach((s, i) => { if (s.scene !== lastScene) { hue = (hue + 1) % 2; lastScene = s.scene; }
        const x = s.start * pps, w = Math.max(1, (s.end - s.start) * pps);
        ctx.fillStyle = hue ? "#2b3550" : "#3a2f4a"; ctx.fillRect(x + 1, y + 4, w - 2, ht - 8);
        const has = R.comments.some((c) => (c.shots || []).some((m) => m.shot === s.shot) && c.status !== "fixed");
        if (has) { ctx.fillStyle = "#f5a524"; ctx.fillRect(x + 1, y + 4, w - 2, 3); }
        (s.fixes || []).forEach((f) => { ctx.fillStyle = "rgba(60,207,142,.45)"; ctx.fillRect(x + (f.a / FPS) * pps, y + ht - 9, Math.max(2, ((f.b - f.a + 1) / FPS) * pps), 4); });
        ctx.fillStyle = "#e7e9ee"; ctx.save(); ctx.beginPath(); ctx.rect(x + 4, y, w - 8, ht); ctx.clip();
        ctx.fillText(`${s.shot}${s.mode ? " · " + s.mode : ""}`, x + 6, y + ht / 2); ctx.restore(); }); }
    // audio waveform
    { const [y, ht] = trackY.audio; const mid = y + ht / 2; const pk = R.peaks; const per = R.peaks_per_second; const norm = Math.max(0.05, ...pk.slice(0, 200000));
      ctx.fillStyle = video.muted ? "#3a3f4c" : "#4d8fd8";
      if (pk.length) for (let x = 0; x < R.duration * pps; x++) { const a = Math.floor((x / pps) * per), b = Math.max(a + 1, Math.floor(((x + 1) / pps) * per)); let m = 0; for (let k = a; k < b && k < pk.length; k++) m = Math.max(m, pk[k]); const hh = Math.max(1, (m / norm) * (ht / 2 - 4)); ctx.fillRect(x, mid - hh, 1, hh * 2); }
      else { ctx.fillStyle = "#646b7c"; ctx.fillText("no audio track", 8, mid); } }
    // one row per sound source, with its items
    audioTracks().forEach((t) => {
      if (!trackY[`a:${t.id}`]) return;
      const [y, ht] = trackY[`a:${t.id}`]; const mid = y + ht / 2 + 4; const pk = t.peaks || []; const per = 50;
      let norm = 0.05; for (let i = 0; i < pk.length; i++) if (pk[i] > norm) norm = pk[i];
      const col = AUDIO_COLORS[t.id] || "#888";
      ctx.globalAlpha = t.in_film ? 1 : 0.35;
      (t.items || []).forEach((it) => { const x = it.start * pps, w = Math.max(3, (it.end - it.start) * pps);
        const on = target.layer === it.id;
        ctx.fillStyle = on ? "rgba(245,165,36,.22)" : "rgba(255,255,255,.04)"; ctx.fillRect(x + 1, y + 2, w - 2, ht - 4);
        ctx.strokeStyle = on ? "#f5a524" : it.ready === false ? "#646b7c" : "rgba(255,255,255,.14)"; ctx.setLineDash(it.ready === false ? [4, 3] : []);
        ctx.strokeRect(x + 1.5, y + 2.5, w - 3, ht - 5); ctx.setLineDash([]); });
      ctx.fillStyle = col;
      for (let x = 0; x < R.duration * pps; x++) { const a = Math.floor((x / pps) * per), b = Math.max(a + 1, Math.floor(((x + 1) / pps) * per)); let m = 0; for (let k = a; k < b && k < pk.length; k++) m = Math.max(m, pk[k]); if (m < 0.004) continue; const hh = Math.max(1, (m / norm) * (ht / 2 - 8)); ctx.fillRect(x, mid - hh, 1, hh * 2); }
      ctx.fillStyle = "#e7e9ee";
      (t.items || []).forEach((it) => { const x = it.start * pps, w = (it.end - it.start) * pps; if (w < 24) return;
        ctx.save(); ctx.beginPath(); ctx.rect(x + 3, y, w - 6, ht); ctx.clip();
        ctx.fillText(`${it.label}${it.muted ? " (muted)" : ""}${it.ready === false ? " (to be made)" : ""}${it.revoiced ? " · re-voiced" : ""}`, x + 6, y + 10); ctx.restore(); });
      ctx.globalAlpha = 1;
      // comments about this track
      R.comments.filter((c) => c.track === t.id && c.status !== "fixed").forEach((c) => { ctx.fillStyle = "rgba(245,165,36,.5)"; ctx.fillRect(c.start * pps, y + ht - 5, Math.max(4, (c.end - c.start) * pps), 3); });
    });
    // comments
    { const [y, ht] = trackY.comments;
      R.comments.forEach((c) => { const x = c.start * pps, w = Math.max(5, (c.end - c.start) * pps);
        ctx.fillStyle = COLORS[c.status] || "#f5a524"; ctx.globalAlpha = c.id === selectedComment ? 1 : 0.75; ctx.fillRect(x, y + 5, w, ht - 10); ctx.globalAlpha = 1;
        if (c.id === selectedComment) { ctx.strokeStyle = "#fff"; ctx.lineWidth = 1.5; ctx.strokeRect(x + 0.5, y + 5.5, w - 1, ht - 11); }
        ctx.fillStyle = "#111"; ctx.save(); ctx.beginPath(); ctx.rect(x, y, w, ht); ctx.clip(); ctx.fillText(c.text, x + 4, y + ht / 2); ctx.restore(); }); }
    // selection
    const r = selRange();
    if (r) { const x = r[0] * pps, w = Math.max(2, (r[1] - r[0]) * pps); ctx.fillStyle = "rgba(245,165,36,.14)"; ctx.fillRect(x, 0, w, totalH);
      ctx.fillStyle = "#f5a524"; ctx.fillRect(x, 0, 2, totalH); ctx.fillRect(x + w - 2, 0, 2, totalH); }
    // playhead
    const px = video.currentTime * pps; ctx.fillStyle = "#ff5d6c"; ctx.fillRect(px - 0.5, 0, 2, totalH);
    ctx.beginPath(); ctx.moveTo(px - 6, 0); ctx.lineTo(px + 7, 0); ctx.lineTo(px + 0.5, 8); ctx.fill();
  }

  // mouse: click = seek, drag = select, click a comment = select it
  let drag = null;
  let touchy = false;            // a finger, not a mouse: one tap on a shot selects it (no shift or double-click on phones)
  canvas.addEventListener("pointerdown", (e) => { touchy = e.pointerType === "touch"; });
  canvas.addEventListener("mousedown", (e) => {
    const rect = canvas.getBoundingClientRect(); const x = e.clientX - rect.left, y = e.clientY - rect.top; const t = Math.max(0, Math.min(R.duration, x / pps));
    const [cy, ch] = trackY.comments;
    if (y >= cy && y < cy + ch) { const c = R.comments.find((c) => t >= c.start - 4 / pps && t <= Math.max(c.end, c.start + 5 / pps)); if (c) { pickComment(c); return; } }
    const row = TRACKS.find(([k]) => { const [ty, th] = trackY[k]; return y >= ty && y < ty + th; });
    if (row && row[0].startsWith("a:")) {
      const t0 = audioTracks().find((x) => `a:${x.id}` === row[0]);
      const it = (t0.items || []).find((i) => t >= i.start && t <= i.end);
      target = { track: t0.id, layer: it ? it.id : "" };
      if (it && !e.shiftKey) { selA = it.start; selB = it.end; selectedComment = null; video.pause(); seek(it.start); draw(); drawSide(); return; }
    } else if (row && ["thumbs", "shots"].includes(row[0])) target = { track: "video", layer: "" };
    const [sy, sh] = trackY.shots;
    if (y >= sy && y < sy + sh && (e.detail === 2 || touchy)) { const s = segAt(t); if (s) { selA = s.start; selB = s.end; draw(); drawSide(); } return; }
    if (e.shiftKey && selA != null) { selB = t; draw(); drawSide(); return; }
    drag = { t0: t, moved: false }; video.pause(); seek(t);
  });
  window.addEventListener("mousemove", onMove); window.addEventListener("mouseup", onUp);
  function onMove(e) { if (!drag) return; const rect = canvas.getBoundingClientRect(); const t = Math.max(0, Math.min(R.duration, (e.clientX - rect.left) / pps));
    if (Math.abs(t - drag.t0) * pps > 3) { drag.moved = true; selA = drag.t0; selB = t; selectedComment = null; draw(); updSelInfo(); } }
  function onUp() { if (drag && drag.moved) drawSide(); drag = null; }
  scroll.addEventListener("wheel", (e) => { if (!e.ctrlKey && !e.metaKey) return; e.preventDefault(); const rect = scroll.getBoundingClientRect(); const anchor = (scroll.scrollLeft + e.clientX - rect.left) / pps;
    zoom.value = Math.max(0, Math.min(100, Number(zoom.value) - Math.sign(e.deltaY) * 6)); setZoom(); scroll.scrollLeft = anchor * pps - (e.clientX - rect.left); }, { passive: false });
  zoom.addEventListener("input", () => { const c = video.currentTime; setZoom(); scroll.scrollLeft = c * pps - scroll.clientWidth / 2; });

  // ---------------------------------------------------------------------------- playback loop
  let raf;
  function tick() {
    const t = video.currentTime;
    tc.textContent = fmtTC(t, FPS);
    const s = segAt(t);
    where.textContent = s ? `${s.shot} · frame ${frameIn(s, t)}/${s.frames - 1}${s.scene_title ? " · " + s.scene_title : ""}` : "";
    playBtn.textContent = video.paused ? "▶" : "❚❚";
    const r = selRange();
    if (loopSel && r && !video.paused && t >= r[1]) video.currentTime = r[0];
    if (!video.paused) { const px = t * pps; if (px < scroll.scrollLeft || px > scroll.scrollLeft + scroll.clientWidth - 30) scroll.scrollLeft = px - 40; }
    draw();
    if (sideTab === "shot" && s && s.shot !== lastShotShown) drawSide();
  }
  let lastShotShown = null;
  function loop() { tick(); if (!video.paused) raf = requestAnimationFrame(loop); }
  video.addEventListener("play", () => { cancelAnimationFrame(raf); loop(); });
  video.addEventListener("pause", tick); video.addEventListener("seeked", tick); video.addEventListener("loadedmetadata", () => { setZoom(); tick(); });
  const ro = new ResizeObserver(() => setZoom()); ro.observe(scroll);

  // keyboard
  function onKey(e) {
    if (["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName) || $(".modal-back")) return;
    const k = e.key;
    if (k === " ") { e.preventDefault(); toggle(); }
    else if (k === "ArrowLeft") { e.preventDefault(); e.shiftKey ? seek(video.currentTime - 1) : step(-1); }
    else if (k === "ArrowRight") { e.preventDefault(); e.shiftKey ? seek(video.currentTime + 1) : step(1); }
    else if (k === "i" || k === "I") markIn();
    else if (k === "o" || k === "O") markOut();
    else if (k === "x" || k === "X") { e.preventDefault(); cutSel(); }
    else if (k === "c" || k === "C") { e.preventDefault(); sideTab = "comments"; if (selA == null) { selA = Math.max(0, video.currentTime - 0.5); selB = Math.min(R.duration, video.currentTime + 0.5); draw(); } drawSide(); setTimeout(() => $("#rv-comment-text")?.focus(), 0); }
    else if (k === "Escape") { selA = selB = null; selectedComment = null; draw(); drawSide(); }
    else if (k === "Home") seek(0);
    else if (k === "End") seek(R.duration);
  }
  document.addEventListener("keydown", onKey);
  cleanup.push(() => { document.removeEventListener("keydown", onKey); window.removeEventListener("mousemove", onMove); window.removeEventListener("mouseup", onUp); ro.disconnect(); cancelAnimationFrame(raf); video.pause(); });

  // ---------------------------------------------------------------------------- side panel
  function updSelInfo() { const r = selRange(); selInfo.textContent = r ? `${fmtTC(r[0])} → ${fmtTC(r[1])} (${(r[1] - r[0]).toFixed(2)}s)` : "no selection"; }
  function pickComment(c) { selectedComment = c.id; selA = c.start; selB = c.end; seek(c.start); sideTab = "comments"; draw(); drawSide();
    setTimeout(() => $(`[data-cid="${c.id}"]`, side)?.scrollIntoView({ block: "nearest" }), 0); }
  function shotsIn(r) { return R.timeline.filter((s) => r[1] > s.start && r[0] < s.end).map((s) => {
    const a = frameIn(s, Math.max(r[0], s.start)), b = Math.max(a, Math.min(s.frames - 1, Math.ceil((Math.min(r[1], s.end) - s.start) * FPS) - 1)); return `${s.shot} f${a}–${b}`; }); }
  function drawSide() {
    updSelInfo();
    side.innerHTML = "";
    const open = R.comments.filter((c) => ["open", "planned"].includes(c.status)).length;
    const suggested = R.comments.filter((c) => c.status === "suggested").length;
    side.append(h("div", { class: "tabs" }, [["comments", `Comments`, R.comments.length], ["shot", "Shot", null], ["fixes", "Fixes", (fixDraft?.fixes?.length || 0) + R.fixes_pending.length], ["checks", "Checks", suggested || null], ["cuts", "Cuts", (R.cuts?.shots?.length || 0) + (R.cuts?.ranges?.length || 0) || null]].map(([k, l, n]) =>
      h("a", { href: "javascript:void 0", class: sideTab === k ? "on" : "", onclick: () => { sideTab = k; drawSide(); } }, l, n ? h("span", { class: "badge" }, n) : null))));
    const pane = h("div", { class: "pane" });
    side.append(pane);
    if (sideTab === "comments") pane.append(commentsPane(open));
    else if (sideTab === "shot") pane.append(shotPane());
    else if (sideTab === "checks") pane.append(checksPane());
    else if (sideTab === "cuts") pane.append(cutsPane());
    else pane.append(fixesPane());
  }
  function commentsPane(open) {
    const r = selRange();
    const box = h("div", { class: "col" });
    const text = h("textarea", { id: "rv-comment-text", rows: 3, placeholder: r ? "What's wrong here? e.g. “her face changes at 0:04”, “the door slam is missing”, “cut this stutter”" : "Drag on the timeline (or press I and O) to select the part you mean, then write here." });
    let track = target.track || "both", cat = ["dialogue", "clip"].includes(track) ? "dialogue" : track === "video" || track === "both" ? "other" : "audio";
    const layer = target.layer;
    text.addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) add(); });
    async function add() {
      const rr = selRange() || [video.currentTime, video.currentTime + 1 / FPS];
      if (!text.value.trim()) { toast("Write what's wrong first", "err"); return; }
      const c = await act(() => API.post(`/api/projects/${pid}/review/comments`, { start: rr[0], end: rr[1], text: text.value, track, category: cat, layer: track === target.track ? layer : "" }), "Comment added");
      R.comments.push(c); selectedComment = c.id; text.value = ""; draw(); drawSide();
    }
    box.append(h("div", { class: "card", style: { padding: "10px" } },
      h("div", { class: "small muted", style: { marginBottom: "6px" } }, r ? h("span", {}, h("b", { style: { color: "var(--accent2)" } }, `${fmtTC(r[0])} → ${fmtTC(r[1])}`), "  ", shotsIn(r).join(", ")) : `At the playhead: ${fmtTC(video.currentTime)}`),
      layer && track === target.track ? h("div", { class: "row small", style: { marginBottom: "6px", gap: "6px" } }, h("span", { class: "muted" }, "About:"),
        h("span", { class: "badge acc" }, layer.replace(":", " · ")), h("button", { class: "ghost sm", onclick: () => { target = { track: null, layer: "" }; draw(); drawSide(); } }, "✕")) : null,
      text,
      h("div", { class: "row", style: { marginTop: "6px" } },
        sel(CATS, cat, (v) => { cat = v; if (["audio", "dialogue", "lipsync"].includes(v) && ["both", "video"].includes(track)) { track = audioTracks().some((t) => t.id === "dialogue") && v !== "audio" ? "dialogue" : "audio"; trackSel.value = track; } }, { style: { width: "auto", flex: 1 } }),
        (window.trackSel = sel(TRACK_OPTS, track, (v) => (track = v), { style: { width: "auto" } })),
        h("button", { class: "primary sm", onclick: add, title: "Ctrl+Enter" }, "Add"))));
    const trackSel = window.trackSel;
    const list = [...R.comments].sort((a, b) => a.start - b.start);
    if (!list.length) box.append(h("div", { class: "muted small", style: { padding: "10px 2px" } }, "No comments yet. Play the film, select the stretch that has a problem, and describe it. The LLM then decides the smallest fix: regenerate just those frames, swap only the sound, trim, or reshoot one shot."));
    for (const c of list) {
      box.append(h("div", { class: `comment-item ${c.id === selectedComment ? "sel" : ""}`, "data-cid": c.id, onclick: () => pickComment(c) },
        h("div", { class: "meta" }, h("span", { class: "dot", style: { background: COLORS[c.status] } }), h("b", {}, `${fmtTC(c.start)} → ${fmtTC(c.end)}`), h("span", {}, (CATS.find((x) => x[0] === c.category) || [, c.category])[1]),
          c.track !== "both" ? h("span", { class: "badge" }, trackName(c.track)) : null, c.layer ? h("span", { class: "badge acc" }, c.layer.replace(":", " · ")) : null, h("div", { class: "grow" }), h("span", { class: "badge" }, c.status)),
        h("div", {}, c.text),
        h("div", { class: "small faint", style: { marginTop: "3px" } }, (c.shots || []).map((m) => `${m.shot} f${m.start_frame}–${m.end_frame}`).join(", ")),
        h("div", { class: "row", style: { marginTop: "6px", gap: "4px" } },
          h("button", { class: "ghost sm", onclick: (e) => { e.stopPropagation(); editComment(c); } }, "Edit"),
          selRange() && c.id === selectedComment ? null : null,
          h("button", { class: "ghost sm", title: "Use the current selection as this comment's range", disabled: !selRange(), onclick: async (e) => { e.stopPropagation(); const rr = selRange(); await act(() => API.put(`/api/projects/${pid}/review/comments/${c.id}`, { start: rr[0], end: rr[1] }), "Range updated"); await reload(); } }, "Set range"),
          c.status === "suggested" ? h("button", { class: "sm", title: "a fault the story check found: keep it, then plan fixes as usual", onclick: async (e) => { e.stopPropagation(); await act(() => API.put(`/api/projects/${pid}/review/comments/${c.id}`, { status: "open" }), "Kept"); await reload(); } }, "✓ Keep") : null,
          c.status !== "fixed" ? h("button", { class: "ghost sm", onclick: async (e) => { e.stopPropagation(); await act(() => API.put(`/api/projects/${pid}/review/comments/${c.id}`, { status: c.status === "wontfix" ? "open" : "wontfix" })); await reload(); } }, c.status === "wontfix" ? "Reopen" : "Won't fix") : null,
          h("button", { class: "ghost sm danger", onclick: async (e) => { e.stopPropagation(); if (await confirmBox("Delete comment", c.text, "Delete")) { await act(() => API.del(`/api/projects/${pid}/review/comments/${c.id}`)); await reload(); } } }, "Delete"))));
    }
    const planBtn = h("button", { class: "primary", disabled: !open, onclick: async () => {
      planBtn.disabled = true; planBtn.textContent = "The LLM is reading your comments…";
      try { fixDraft = await API.post(`/api/projects/${pid}/review/plan`, {}); await reload(false); sideTab = "fixes"; drawSide(); toast("Fix plan ready — check it before running", "ok"); }
      catch (e) { toast(e.message, "err"); planBtn.disabled = false; planBtn.textContent = "Plan fixes"; }
    } }, `🧠 Plan fixes for ${open} open comment${open === 1 ? "" : "s"}`);
    box.append(h("div", { style: { position: "sticky", bottom: "-12px", background: "var(--panel)", padding: "10px 0" } }, planBtn));
    return box;
  }
  function editComment(c) {
    const t = area(c.text, null, { rows: 4 }); let cat = c.category, track = c.track;
    modal("Edit comment", h("div", { class: "col" }, t, h("div", { class: "row" }, sel(CATS, cat, (v) => (cat = v)), sel(TRACK_OPTS, track, (v) => (track = v)))),
      [["Save", async () => { await act(() => API.put(`/api/projects/${pid}/review/comments/${c.id}`, { text: t.value, category: cat, track })); await reload(); }, "primary"]]);
  }
  function shotPane() {
    const s = segAt(video.currentTime); lastShotShown = s?.shot;
    if (!s) return h("div", { class: "muted" }, "Move the playhead onto a shot.");
    const f = frameIn(s, video.currentTime);
    return h("div", { class: "col" },
      h("div", { class: "row" }, h("b", {}, s.shot), h("span", { class: "badge" }, s.mode || "?"), h("span", { class: "muted small" }, s.scene_title || s.scene)),
      h("div", { class: "small muted" }, `film ${fmtTC(s.start)} → ${fmtTC(s.end)} · ${s.frames} frames shown${s.trimmed_last ? " (last frame of the clip dropped at the join)" : ""} · playhead on frame ${f}`),
      s.keyframe ? h("img", { src: API.file(pid, s.keyframe), style: { width: "100%", borderRadius: "8px", cursor: "zoom-in" }, onclick: () => lightbox(API.file(pid, s.keyframe)) }) : null,
      s.characters?.length ? h("div", { class: "chips" }, s.characters.map((c) => h("span", { class: "chip on" }, c))) : null,
      h("h3", { style: { marginTop: "6px" } }, "Video prompt"), h("div", { class: "small", style: { whiteSpace: "pre-wrap" } }, s.video_prompt || "–"),
      h("h3", {}, "Keyframe prompt"), h("div", { class: "small muted", style: { whiteSpace: "pre-wrap" } }, s.keyframe_prompt || "–"),
      s.fixes?.length ? [h("h3", {}, "Patches in this clip"), h("div", { class: "small" }, s.fixes.map((x) => `${x.action} frames ${x.a}–${x.b}`).join(" · "))] : null,
      h("div", { class: "row", style: { marginTop: "8px" } },
        h("button", { class: "sm", onclick: () => { selA = s.start; selB = s.end; draw(); sideTab = "comments"; drawSide(); } }, "Select whole shot"),
        h("a", { href: `#/p/${pid}/plan` }, h("button", { class: "sm" }, "Edit in plan")),
        s.keyframe ? h("button", { class: "sm", title: "paint, camera angle, zoom; the clip is redone when you resume", onclick: () => openImageEditor({ pid, target: `keyframe:${s.shot}`, src: API.file(pid, s.keyframe), title: `keyframe ${s.shot}`, kind: "keyframe",
          characters: (s.characters || []).map((c) => ({ id: c, name: c })), onDone: () => toast("The shot's clip is redone when you resume the project", "ok") }) }, "✎ Edit keyframe") : null,
        h("button", { class: "sm", onclick: async () => { if (await confirmBox("Render the whole shot again?", `Shot ${s.shot} is rendered again from its keyframe with a new seed, then the film is reassembled. For a local problem, a comment and a patch is faster.`, "Render again")) act(() => API.post(`/api/projects/${pid}/shots/${s.shot}/clip/rerender`, {}), "Queued"); } }, "↻ Render shot again")));
  }
  // ---- checks: pauses without speech, and the story check (both ideas from Filmworkbench)
  function thumbAt(t) { const i = Math.max(0, Math.min(R.thumbs.length - 1, Math.floor(t / (R.thumb_every || 1)))); return R.thumbs[i] ? API.file(pid, R.thumbs[i]) : ""; }
  function selectRange(a, b) { selA = a; selB = b; seek(a); draw(); updSelInfo(); }
  async function findPauses() {
    pausesBusy = true; drawSide();
    try { pauses = await API.get(`/api/projects/${pid}/review/pauses`); } catch (e) { toast(e.message, "err"); }
    pausesBusy = false; drawSide();
  }
  async function cutSel() {
    const r = selRange();
    if (!r || r[1] - r[0] < 1 / FPS) { toast("Select the stretch to cut first: drag on the timeline, or press I and O", "warn"); return; }
    if (!confirm(`Cut ${fmtTC(r[0])} → ${fmtTC(r[1])} (${(r[1] - r[0]).toFixed(1)} s) out of the film?\n\n${shotsIn(r).join(", ")}\n\nA shot covered whole is left out; nothing is rendered again and the old film is kept. The Cuts tab puts it back.`)) return;
    await act(() => API.post(`/api/projects/${pid}/review/cut`, { start: r[0], end: r[1] }), "Cut — the film is being put together again");
    selA = selB = null; sideTab = "cuts"; await reload(); waitFilm();
  }
  async function waitFilm() {            // the worker puts the film together again; show it when it is ready
    const before = R.film;
    for (let i = 0; i < 60; i++) {
      await new Promise((r) => setTimeout(r, 5000));
      if (!document.body.contains(side)) return;
      const st = (await API.get(`/api/projects/${pid}`)).state;
      if (st.status === "error") { toast("Putting the film together failed: " + (st.error || ""), "err"); return; }
      if (["done", "idle", "waiting_approval", "paused", "cancelled"].includes(st.status)) { await reload(); if (R.film === before) toast("The film is unchanged", "warn"); return; }
    }
  }
  // a frame as shown in the film → the same frame in its clip (the trimmed start and earlier cuts skipped)
  function clipFrame(seg, f) {
    let c = f + (seg.trimmed_first || 0);
    for (const [a, b] of [...(seg.cuts || [])].sort((x, y) => x[0] - y[0])) if (a <= c) c += b - a + 1;
    return c;
  }
  function addSel(r) {
    const total = R.scenes.reduce((n, sc) => n + sc.shots.length, 0);
    for (const seg of R.timeline.filter((s) => r[1] > s.start && r[0] < s.end)) {
      const whole = Math.min(r[1], seg.end) - Math.max(r[0], seg.start) >= seg.duration - 1.5 / FPS;
      if (whole && cutDraft.shots.length + 1 < total) { cutDraft.shots = [...new Set([...cutDraft.shots, seg.shot])]; continue; }
      if (whole) { toast(`${seg.shot} is the only shot left: a film keeps at least one shot, so cut a part of it instead`, "warn"); continue; }
      const a = frameIn(seg, Math.max(r[0], seg.start));
      const b = Math.max(a, Math.min(seg.frames - 1, Math.ceil((Math.min(r[1], seg.end) - seg.start) * FPS) - 1));
      cutDraft.ranges = [...cutDraft.ranges, { shot: seg.shot, a: clipFrame(seg, a), b: Math.min((seg.clip_frames || 1e9) - 1, clipFrame(seg, b)) }];
    }
    selA = selB = null; draw(); drawSide();
  }
  function cutsPane() {
    const box = h("div", { class: "col" });
    const out = new Set(cutDraft.shots);
    const changed = JSON.stringify(cutDraft) !== JSON.stringify(R.cuts || { shots: [], ranges: [] });
    const total = R.scenes.reduce((n, sc) => n + sc.shots.length, 0);
    const toggle = (ids, keep) => {
      cutDraft.shots = keep ? cutDraft.shots.filter((x) => !ids.includes(x)) : [...new Set([...cutDraft.shots, ...ids])];
      if (cutDraft.shots.length >= total) { toast(total === 1 ? "This film has one shot, and a film keeps at least one: select a part of it on the timeline and add it instead" : "Keep at least one shot in the film", "warn"); cutDraft.shots = cutDraft.shots.filter((x) => !ids.includes(x)); }
      drawSide();
    };
    box.append(h("div", { class: "small muted" }, "Untick a scene or a shot to leave it out of the film. To cut part of a shot, select it on the timeline and press ✂ Cut. The film is put together again from the clips already made: nothing is rendered again, nothing is deleted, and the old film is kept."));
    for (const sc of R.scenes) {
      const ids = sc.shots.map((s) => s.id), kept = ids.filter((i) => !out.has(i)).length;
      const scBox = h("input", { type: "checkbox", checked: kept > 0, onchange: (e) => toggle(ids, e.target.checked) });
      scBox.indeterminate = kept > 0 && kept < ids.length;
      box.append(h("div", { class: "card", style: { padding: "8px 10px" } },
        h("label", { class: "row", style: { fontWeight: 600 } }, scBox, `${sc.id} · ${sc.title || ""}`, h("span", { class: "muted small" }, `${kept}/${ids.length} shots`)),
        sc.shots.map((s) => h("label", { class: "cut-shot" + (out.has(s.id) ? " out" : "") },
          h("input", { type: "checkbox", checked: !out.has(s.id), onchange: (e) => toggle([s.id], e.target.checked) }),
          s.poster ? h("img", { src: API.file(pid, s.poster) }) : null,
          h("span", { class: "sid" }, s.id), h("span", { class: "muted small" }, `${Number(s.duration).toFixed(1)} s`),
          h("div", { class: "grow" }),
          R.timeline.find((x) => x.shot === s.id) ? h("button", { class: "ghost sm", title: "Go to this shot", onclick: (e) => { e.preventDefault(); video.currentTime = R.timeline.find((x) => x.shot === s.id).start + 1e-3; } }, "▶") : null))));
    }
    const r = selRange();
    box.append(h("div", { class: "card", style: { padding: "8px 10px" } },
      h("div", { class: "row" }, h("b", {}, "Timeline selection"), h("span", { class: "small muted" }, r ? `${fmtTC(r[0])} → ${fmtTC(r[1])} (${(r[1] - r[0]).toFixed(1)} s)` : "none")),
      r ? h("button", { class: "sm", style: { marginTop: "6px" }, onclick: () => addSel(r) }, "＋ Add the selection to the cuts")
        : h("div", { class: "small faint" }, "Drag on the timeline (or press I and O) to select a stretch, then add it here.")));
    box.append(h("h3", {}, "Stretches cut inside shots"));
    if (!cutDraft.ranges.length) box.append(h("div", { class: "small faint" }, "None. Select part of the timeline and press ✂ Cut."));
    for (const r of cutDraft.ranges)
      box.append(h("div", { class: "row small" }, h("b", {}, r.shot), `clip frames ${r.a}–${r.b} (${((r.b - r.a + 1) / FPS).toFixed(2)} s)`,
        out.has(r.shot) ? h("span", { class: "faint" }, "· shot left out") : null, h("div", { class: "grow" }),
        h("button", { class: "ghost sm", onclick: () => { cutDraft.ranges = cutDraft.ranges.filter((x) => x !== r); drawSide(); } }, "Put back")));
    box.append(h("div", { class: "row", style: { marginTop: "8px" } },
      h("button", { class: "primary sm", disabled: !changed, onclick: async () => {
        await act(() => API.put(`/api/projects/${pid}/cuts`, cutDraft), "The film is being put together again"); await reload(); waitFilm(); } }, "Apply cuts"),
      changed ? null : h("span", { class: "small faint" }, "nothing to apply yet: untick a shot or add a selection"),
      h("button", { class: "ghost sm", disabled: !changed, onclick: () => { cutDraft = JSON.parse(JSON.stringify(R.cuts || { shots: [], ranges: [] })); drawSide(); } }, "Undo changes"),
      (R.cuts?.shots?.length || R.cuts?.ranges?.length) ? h("button", { class: "ghost sm", onclick: () => { cutDraft = { shots: [], ranges: [] }; drawSide(); } }, "Put everything back") : null));
    return box;
  }
  function checksPane() {
    const box = h("div", { class: "col" });
    const sc = R.story_check;
    const running = sc?.status === "running";
    const scBtn = h("button", { class: "primary sm", disabled: running, onclick: async () => {
      await act(() => API.post(`/api/projects/${pid}/review/story_check`), "Story check started"); await reload(); } }, running ? "Watching the film…" : sc ? "↻ Run the story check again" : "Run the story check");
    box.append(h("div", { class: "card", style: { padding: "10px" } },
      h("div", { class: "row" }, h("b", {}, "Story check"), h("div", { class: "grow" }), scBtn),
      h("div", { class: "small muted", style: { margin: "4px 0" } }, "The vision LLM watches the film's frames and what is said without the plan, writes the story it understood and where it stumbled, then reads the plan and keeps the serious faults. They appear in Comments as suggested: keep the ones you agree with, then plan fixes."),
      sc?.status === "error" ? h("div", { class: "notice warn" }, sc.error || "the story check failed") : null,
      sc?.story ? [h("h3", {}, "What it understood"), h("div", { class: "small", style: { whiteSpace: "pre-wrap" } }, sc.story)] : null,
      sc?.stumbles?.length ? [h("h3", {}, "Where it stumbled (before reading the plan)"), ...sc.stumbles.map((x) => h("div", { class: "small comment-item", onclick: () => selectRange(x.at_s, Math.min(R.duration, x.at_s + 1.5)) }, h("b", {}, fmtTC(x.at_s)), " ", x.text))] : null,
      sc?.summary ? [h("h3", {}, "After reading the plan"), h("div", { class: "small" }, sc.summary, ` · ${sc.faults || 0} suggested comment${sc.faults === 1 ? "" : "s"}`)] : null));
    if (running) setTimeout(() => { if (sideTab === "checks") reload().catch(() => {}); }, 6000);
    const list = (pauses?.pauses || []).filter((x) => pausesAll || x.talk);
    box.append(h("div", { class: "card", style: { padding: "10px" } },
      h("div", { class: "row" }, h("b", {}, "Pauses without speech"), h("div", { class: "grow" }),
        h("button", { class: "sm", disabled: pausesBusy, onclick: findPauses }, pausesBusy ? "Listening…" : pauses ? "↻ Find again" : "Find pauses of 2 s or more")),
      h("div", { class: "small muted", style: { margin: "4px 0" } }, "The video model says a line and people then stand still. For each pause: what sets it off, what we see because of it, and when the last new thing happens. Trim it, or give the people something to do."),
      pauses && !pauses.exact ? h("div", { class: "small", style: { color: "var(--warn)" } }, "Measured on the clips' whole sound: loud ambience can hide a pause. Separate the voices (Sound) for exact results.") : null,
      pauses ? chk("also pauses away from any talk", pausesAll, (v) => { pausesAll = v; drawSide(); }) : null,
      pauses && !list.length ? h("div", { class: "small muted" }, "No pauses of 2 s or more where people talk.") : null,
      ...list.map((x) => h("div", { class: "comment-item", onclick: () => selectRange(x.start, x.end) },
        h("div", { class: "meta" }, h("b", {}, `${fmtTC(x.start)} → ${fmtTC(x.end)}`), h("span", { class: "badge" }, `${x.length.toFixed(1)} s`), h("span", { class: "badge" }, x.shot)),
        h("div", { class: "row", style: { gap: "4px", margin: "4px 0" } }, h("img", { src: thumbAt(x.start + 0.1), style: { height: "44px", borderRadius: "3px" } }), h("img", { src: thumbAt(Math.max(x.start, x.end - 0.2)), style: { height: "44px", borderRadius: "3px" } })),
        x.before ? h("div", { class: "small muted" }, "Before: ", x.before) : null,
        x.lines?.length ? h("div", { class: "small" }, "In the shot: ", x.lines.join(" · ")) : null,
        x.after ? h("div", { class: "small muted" }, "After: ", x.after) : null,
        h("button", { class: "ghost sm", style: { marginTop: "4px" }, onclick: async (e) => { e.stopPropagation();
          const c = await act(() => API.post(`/api/projects/${pid}/review/comments`, { start: x.start, end: x.end, track: "both", category: "timing", text: `${x.length.toFixed(1)} s without speech in ${x.shot}: trim it, or give the people an action that carries it` }), "Comment added");
          R.comments.push(c); draw(); } }, "＋ Comment: trim this pause")))));
    return box;
  }
  function fixesPane() {
    const box = h("div", { class: "col" });
    if (R.fixes_pending.length) box.append(h("div", { class: "notice warn" }, `${R.fixes_pending.length} fix${R.fixes_pending.length > 1 ? "es are" : " is"} queued or running. The film is reassembled when they finish.`));
    if (!fixDraft || !fixDraft.fixes?.length) {
      box.append(h("div", { class: "muted small" }, "No fix plan yet. Add comments, then press “Plan fixes” in the Comments tab."));
    } else {
      box.append(h("div", { class: "notice" }, fixDraft.summary));
      const commentText = (id) => R.comments.find((c) => c.id === id)?.text || id;
      fixDraft.fixes.forEach((f) => {
        const s = R.timeline.find((x) => x.shot === f.shot_id);
        const n = s?.clip_frames || f.clip_frames || 0;
        const len = Math.max(22, f.end_frame - f.start_frame + 1); const patchLen = 5 + 17 * Math.max(1, Math.ceil((len - 5) / 17));
        const cost = f.action === "patch" ? `regenerates ${patchLen} of ${n} frames (${(patchLen / FPS).toFixed(1)}s instead of ${(n / FPS).toFixed(1)}s)` : f.action === "trim" ? `removes ${f.end_frame - f.start_frame + 1} frames, no rendering` : f.action === "reshoot" ? `renders the whole shot again (${(n / FPS).toFixed(1)}s)` : f.action === "rekeyframe" ? "makes a new keyframe, then renders the whole shot" : f.action === "sound" ? "changes one sound layer; only it is made again, then the sound is re-mixed" : f.action === "revoice" ? "says the shot's lines again in the voice from the reference shot; the picture stays" : "no change";
        const card = h("div", { class: `fix ${f.enabled === false ? "off" : ""}` },
          h("div", { class: "row" }, h("input", { type: "checkbox", checked: f.enabled !== false, onchange: (e) => { f.enabled = e.target.checked; card.classList.toggle("off", !f.enabled); } }),
            h("b", {}, f.action === "sound" ? (f.layer || "–").replace(":", " · ") : f.shot_id || "–"), h("div", { class: "grow" }),
            sel([["patch", "Patch frames"], ["trim", "Trim frames"], ["reshoot", "Reshoot shot"], ["rekeyframe", "New keyframe + reshoot"], ["sound", "Change a sound layer"], ["revoice", "Re-voice the shot"], ["none", "No change"]], f.action, (v) => { f.action = v; drawSide(); }, { style: { width: "auto" } })),
          h("div", { class: "small muted", style: { margin: "6px 0" } }, "“", commentText(f.comment_id), "”"),
          f.reason ? h("div", { class: "small" }, f.reason) : null,
          ["patch", "trim"].includes(f.action) ? h("div", { class: "grid g2", style: { marginTop: "6px" } },
            field("From frame", num(f.start_frame, (v) => { f.start_frame = v; drawSide(); }, { min: 0, max: n - 1 })),
            field("To frame", num(f.end_frame, (v) => { f.end_frame = v; drawSide(); }, { min: 0, max: n - 1 }))) : null,
          f.action === "patch" ? field("Keep", sel([["both", "New picture and sound"], ["video", "New picture, keep the old sound"], ["audio", "New sound, keep the picture"]], f.keep, (v) => (f.keep = v))) : null,
          f.action === "sound" ? h("div", { class: "col" },
            field("Layer", sel([["", "choose…"], ...audioTracks().filter((t) => ["narration", "sfx", "music"].includes(t.id)).flatMap((t) => t.items.map((i) => [i.id, i.label]))], f.layer || "", (v) => (f.layer = v))),
            h("div", { class: "grid g2" }, ...["volume", "offset", "text", "prompt", "duration", "muted"].filter((k) => k in (f.changes || {}) || ["volume", "offset"].includes(k)).map((k) =>
              field(k, k === "muted" ? chk("drop it", f.changes[k], (v) => (f.changes[k] = v)) : ["text", "prompt"].includes(k) ? txt(f.changes[k], (v) => (f.changes[k] = v)) : num(f.changes[k], (v) => { f.changes = f.changes || {}; if (v == null) delete f.changes[k]; else f.changes[k] = v; }, { step: 0.1, placeholder: "unchanged" }))))) : null,
          f.action === "revoice" ? h("div", { class: "grid g2" }, field("Shot to re-voice", sel(R.timeline.map((x) => [x.shot, x.shot]), f.shot_id, (v) => (f.shot_id = v))),
            field("Voice from shot", sel([["", "choose…"], ...R.timeline.filter((x) => x.shot !== f.shot_id).map((x) => [x.shot, x.shot])], f.ref_shot || "", (v) => (f.ref_shot = v)))) : null,
          ["patch", "reshoot", "rekeyframe"].includes(f.action) ? field(f.action === "patch" ? "What happens in these frames" : f.action === "reshoot" ? "New video prompt" : "New keyframe prompt", area(f.prompt, (v) => (f.prompt = v), { rows: 4 })) : null,
          h("div", { class: "row", style: { marginTop: "6px" } }, h("span", { class: "small faint grow" }, cost),
            s && ["patch", "trim"].includes(f.action) ? h("button", { class: "sm", onclick: () => { selA = filmTime(f.shot_id, f.start_frame); selB = filmTime(f.shot_id, f.end_frame + 1); draw(); playSel(); } }, "▶ Watch") : null));
        box.append(card);
      });
      const run = h("button", { class: "primary", onclick: async () => {
        const chosen = fixDraft.fixes.filter((f) => f.enabled !== false && f.action !== "none");
        if (!chosen.length) { toast("No fixes chosen", "err"); return; }
        const sum = chosen.reduce((a, f) => { a[f.action] = (a[f.action] || 0) + 1; return a; }, {});
        if (!(await confirmBox("Run these fixes?", `${Object.entries(sum).map(([k, v]) => `${v} × ${k}`).join(", ")}.\nOnly these frames and shots are rendered; then the film is reassembled under the same title.`, "Run fixes"))) return;
        await act(() => API.post(`/api/projects/${pid}/review/apply`, { fixes: chosen }), "Fixes queued — watch the progress on the project page");
        fixDraft = null; await reload();
      } }, "▶ Run the chosen fixes");
      box.append(h("div", { class: "row" }, h("button", { class: "ghost", onclick: () => { fixDraft = null; drawSide(); } }, "Discard plan"), h("div", { class: "grow" }), run));
    }
    if (R.fixes_done.length) box.append(h("h3", { style: { marginTop: "14px" } }, "Done"), ...R.fixes_done.slice().reverse().slice(0, 12).map((f) => h("div", { class: "small muted" }, `${f.status === "done" ? "✓" : "–"} ${f.action} ${f.action === "sound" ? (f.layer || "").replace(":", " · ") : f.action === "revoice" ? `${f.shot_id} in the voice of ${f.ref_shot}` : `${f.shot_id} f${f.start_frame}–${f.end_frame}`}${f.note ? " · " + f.note : ""}`)));
    return box;
  }

  async function reload(keepDraft = true) {
    const film = R.film, ids = audioTracks().map((t) => t.id).join();
    R = await API.get(`/api/projects/${pid}/review`);
    if (audioTracks().map((t) => t.id).join() !== ids) return render();   // the sound tracks changed: lay the page out again
    cutDraft = JSON.parse(JSON.stringify(R.cuts || { shots: [], ranges: [] }));
    if (!keepDraft || (!fixDraft && R.fix_plan)) fixDraft = R.fix_plan ? JSON.parse(JSON.stringify(R.fix_plan)) : null;
    if (R.film !== film) { const t = video.currentTime; video.src = API.file(pid, R.film); video.currentTime = t; loadThumbs(); toast("The film was updated", "ok"); }
    draw(); drawSide();
  }
  function loadThumbs() { thumbImgs.length = 0; R.thumbs.forEach((p) => { const im = new Image(); im.onload = () => draw(); im.src = API.file(pid, p); thumbImgs.push(im); }); }

  loadThumbs();
  drawSide();
  setTimeout(setZoom, 0);
  let t;
  cleanup.push(on((m) => {
    if (m.project !== pid) return;
    if (m.kind === "review") { clearTimeout(t); t = setTimeout(() => reload(), 300); }
    if (m.kind === "state" && ["done", "error"].includes(m.data.state?.status)) { clearTimeout(t); t = setTimeout(() => reload().catch(() => {}), 800); }
  }));
};
