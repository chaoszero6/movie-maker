/* Image editor: say what to change (Ideogram 4.6 finds it and keeps every other pixel), or paint an area and say
   what it becomes; zoom out / in on a box; sharpen; change the camera angle (Qwen multi-angle LoRA); or paint a 360°
   panorama around the picture, look around it (drag, scroll to zoom) and capture a view. Uses helpers from app.js. */
"use strict";

// [text, suggested strength, erase the painted area first (Qwen only)]
const EDIT_PRESETS = [
  ["Fix", [["remove the extra hand", 0.95, true], ["remove the extra arm", 0.95, true], ["remove the second copy of {name}; keep only one {name}", 0.95, true],
    ["fix {name}'s hands: five fingers each, natural pose", 0.9, true], ["complete the missing arm or leg naturally", 0.95, true],
    ["separate the two bodies so each person is whole", 0.95, true], ["remove this object", 0.98, true], ["remove the text and logos", 0.95, true]]],
  ["Face", [["turn {name}'s head slightly to the left", 0.9, false], ["turn {name}'s head slightly to the right", 0.9, false],
    ["{name} turns to look at the other person", 0.85, false], ["{name} looks at the camera", 0.7, false], ["{name} looks down", 0.7, false],
    ["{name} smiles", 0.65, false], ["{name} laughs", 0.65, false], ["{name} looks sad", 0.65, false], ["{name} looks surprised", 0.65, false],
    ["{name} looks angry", 0.65, false], ["{name} looks shy", 0.65, false], ["{name}'s eyes are closed", 0.65, false],
    ["{name}'s mouth is open", 0.6, false], ["{name}'s mouth is closed", 0.6, false], ["match {name}'s face to the reference sheet", 0.75, false]]],
  ["Body", [["{name}'s stomach is pulled in, flat and toned", 0.8, false], ["{name} stands up straight, shoulders back", 0.85, false],
    ["{name}'s right hand rests on ", 0.9, false], ["{name}'s left hand rests on ", 0.9, false], ["{name} raises the right arm", 0.9, false],
    ["{name} lowers the arms to the sides", 0.9, false], ["{name}'s hand holds ", 0.85, false], ["relax {name}'s posture", 0.85, false],
    ["{name} is slimmer", 0.8, false], ["{name} is more muscular", 0.8, false]]],
  ["Look", [["change {name}'s clothing to ", 0.85, false], ["cover {name}'s body with clothing", 0.85, false], ["change {name}'s hair to ", 0.8, false],
    ["add ", 0.95, false], ["warmer evening light", 0.7, false], ["blur the background, focus on {name}'s face", 0.7, false]]],
];
const EDIT_CAMERAS = [
  ["Wider", "front view", "eye-level shot", "wide shot"], ["Closer", "front view", "eye-level shot", "close-up"],
  ["Lower angle", "front view", "low-angle shot", "medium shot"], ["Higher angle", "front view", "high-angle shot", "medium shot"],
  ["Left side", "left side view", "eye-level shot", "medium shot"], ["Right side", "right side view", "eye-level shot", "medium shot"],
  ["Over the shoulder", "back-right quarter view", "eye-level shot", "medium shot"],
];

/* opts: {pid, target, src, title, kind: "keyframe"|"character"|"location", characters: [{id, name}], onDone} */
window.openImageEditor = function openImageEditor(opts) {
  const { pid, target, kind } = opts;
  const S = { mode: "describe", tool: "brush", size: 40, strength: 0.85, erase: false, grow: 16, feather: 12, zoom: 1.3, zoomDir: "zoom_out",
    cam: ["front view", "eye-level shot", "wide shot"], character: "", showMask: true, engine: "ideogram", box: null,
    pano: { fov: 65, prompt: "", rec: null, pending: false, refine: true, strength: 0.45, viewer: null } };
  const undo = [];
  const img = new Image();
  const base = h("canvas", {}), mask = h("canvas", {}), boxc = h("canvas", {});
  const stage = h("div", { class: "ed-stage" }, base, mask, boxc);
  const panoBox = h("div", { class: "ed-pano" });
  const left = h("div", { class: "ed-left" });
  const instr = h("textarea", { rows: 3, placeholder: "What should change? e.g. “remove the extra hand on her shoulder”, “he turns his head to look at her, smiling”" });
  const controls = h("div", { class: "col" });
  const canPano = kind === "keyframe" || kind === "location";
  const tabs = [["describe", "Describe"], ["paint", "Paint & change"], ["zoom", "Zoom / sharpen"],
    ...(kind === "keyframe" ? [["camera", "Orbit (camera angle)"]] : []), ...(canPano ? [["pano", "360° panorama"]] : [])];
  const tabBar = segmented(tabs, S.mode, (v) => { S.mode = v; draw(); });
  const mctx = () => mask.getContext("2d", { willReadFrequently: true });

  // ------------------------------------------------------------------ progress of what this editor queued
  // Every edit, panorama and sharpen pass sent from here is followed in the editor itself: live steps from the
  // worker's events, a preview while ComfyUI draws, then the result is put in the editor to keep working on.
  const prog = h("div", { class: "ed-prog" });
  const T = { items: [], job: null, preview: null, state: null, timer: null, tick: null, queue: null };
  const kindName = { instruct: "Edit", inpaint: "Paint & change", zoom_out: "Zoom out", zoom_in: "Zoom in", refine: "Sharpen",
    camera: "New camera angle", panorama: "360° panorama", fill_view: "Repainting around the picture" };
  function track(item) {      // {id, kind, what: "edit"|"panorama", then?(P, file)}
    T.items.push(Object.assign({ t0: Date.now(), status: "queued" }, item));
    drawProg(); poll();
    clearInterval(T.tick); T.tick = setInterval(() => { if (!body.isConnected) return stopTracking(); drawProg(); }, 1000);
  }
  function stopTracking() { clearInterval(T.tick); clearTimeout(T.timer); offEvents(); }
  const offEvents = on((m) => {
    if (!body.isConnected) return stopTracking();
    if (m.project !== pid || !T.items.some((i) => i.status === "queued" || i.status === "running")) return;
    if (m.kind === "job" || m.kind === "progress") {
      const j = m.data.job;
      T.job = j && j.target === target ? j : null;
      if (!T.job) T.preview = null;
      drawProg();
    } else if (m.kind === "preview" && m.data.job?.target === target) { T.preview = m.data; drawProg(); }
    else if (m.kind === "state" || m.kind === "asset") poll(400);
  });
  async function poll(delay = 0) {
    clearTimeout(T.timer);
    T.timer = setTimeout(async () => {
      if (!body.isConnected) return stopTracking();
      let P;
      try { P = await API.req("GET", `/api/projects/${pid}`); } catch { T.timer = setTimeout(poll, 4000); return; }
      try { const st = await API.req("GET", "/api/status"); T.queue = st.current && st.current !== pid ? st.current : null; } catch { /* optional */ }
      T.state = P.state;
      for (const it of T.items) {
        if (it.status !== "queued" && it.status !== "running") continue;
        if (it.what === "panorama") {
          const waiting = (P.panoramas_pending || []).some((q) => q.id === it.id);
          const rec = (P.panoramas || {})[target];
          if (!waiting) {
            if (rec && rec.id === it.id && rec.file) finishItem(it, "done", P, rec.file);
            else finishItem(it, "error", P, null, rec?.error || "the panorama was not made");
          }
        } else {
          const waiting = (P.edits_pending || []).some((q) => q.id === it.id);
          if (!waiting) {
            const done = (P.edits_done || []).find((q) => q.id === it.id);
            if (done && done.status === "done") finishItem(it, "done", P, currentFile(P));
            else finishItem(it, "error", P, null, done ? `the edit was ${done.status}` : "the edit did not finish");
          } else if (P.state.status === "error") { it.status = "error"; it.error = P.state.error || P.state.message; }
          else if (P.state.status === "paused" || P.state.status === "cancelled") it.hold = P.state.message || P.state.status;
          else it.hold = "";
        }
      }
      drawProg();
      if (T.items.some((i) => i.status === "queued" || i.status === "running")) T.timer = setTimeout(poll, 3000);
    }, delay);
  }
  const entryOf = (P) => (target.startsWith("keyframe:") ? P.shots?.[target.slice(9)]?.keyframe : P.refs?.[target]);
  const currentFile = (P) => entryOf(P)?.file || null;
  function finishItem(it, status, P, file, error) {
    it.status = status; it.t1 = Date.now(); it.error = error || ""; it.file = file;
    if (status === "done") {
      if (it.then) it.then(P, file);
      else if (file) setPicture(file);
      if (opts.onDone) opts.onDone();
    }
  }
  function setPicture(file) {      // the result becomes the picture in the editor (the old one stays a candidate)
    S.box = null; undo.length = 0;
    img.src = API.file(pid, file) + `&t=${Date.now()}`;
  }
  async function undoTo(it) {
    const P = await API.req("GET", `/api/projects/${pid}`);
    const c = entryOf(P)?.candidates || [];
    const i = c.indexOf(it.file);
    if (i < 1) return toast("nothing to go back to", "err");
    const url = target.startsWith("keyframe:") ? `/api/projects/${pid}/shots/${target.slice(9)}/keyframe/pick` : `/api/projects/${pid}/refs/${target}/pick`;
    await API.req("POST", url, { index: i - 1 });
    setPicture(c[i - 1]); it.undone = true; drawProg(); if (opts.onDone) opts.onDone();
  }
  const secs = (ms) => { const s = Math.round(ms / 1000); return s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${s % 60} s`; };
  function drawProg() {
    const live = T.items.filter((i) => i.status === "queued" || i.status === "running");
    const recent = T.items.filter((i) => !live.includes(i)).slice(-2);
    prog.replaceChildren();
    prog.classList.toggle("hidden", !live.length && !recent.length);
    live.forEach((it, n) => {
      const j = n === 0 ? T.job : null;          // the worker does one job at a time, in the order they were sent
      let pct = null, step = "";
      if (j && j.total) {
        const frac = Math.min(1, (j.step || 0) / j.total);
        if (it.what === "panorama") { const second = /join/i.test(j.label || ""); pct = (second ? 50 : 0) + frac * 50; step = second ? "pass 2 of 2 · joining the ends" : "pass 1 of 2 · painting all around"; }
        else pct = frac * 100;
        step = `${step ? step + " · " : ""}step ${j.step}/${j.total}`;
      }
      if (j) it.status = "running";
      const wait = it.hold ? `stopped: ${it.hold} (resume the project to go on)` :
        j ? (step || "starting on the GPU…") :
        T.queue ? `waiting for “${T.queue}” to finish on the GPU` :
        /GPU/i.test(T.state?.message || "") ? "waiting for the GPU…" : n ? "queued after the one above" : "queued — starting soon…";
      prog.append(h("div", { class: `ed-prog-item ${j ? "run" : "wait"}` },
        h("div", { class: "ed-prog-top" },
          h("span", { class: "ed-spin" }),
          h("b", {}, kindName[it.kind] || it.kind),
          h("span", { class: "muted small grow" }, wait),
          h("span", { class: "small mono" }, (pct != null ? `${Math.round(pct)}% · ` : "") + secs(Date.now() - it.t0))),
        h("div", { class: `ed-prog-bar ${pct == null ? "indet" : ""}` }, h("i", { style: { width: pct == null ? "" : pct + "%" } })),
        n === 0 && T.preview ? h("div", { class: "ed-prog-pv" }, previewEl(T.preview)) : null));
    });
    for (const it of recent) {
      const ok = it.status === "done";
      prog.append(h("div", { class: `ed-prog-item ${ok ? "ok" : "err"}` },
        h("div", { class: "ed-prog-top" },
          h("b", {}, ok ? "✓ " : "✕ ", kindName[it.kind] || it.kind),
          h("span", { class: "muted small grow" }, ok ? (it.undone ? "undone — the earlier picture is back" :
            it.what === "panorama" ? "ready — look around below" : "done — this is the picture now; keep editing it") : (it.error || "failed")),
          h("span", { class: "small mono" }, it.t1 ? secs(it.t1 - it.t0) : ""),
          ok && it.what !== "panorama" && !it.undone && it.file ? h("button", { class: "sm", onclick: () => undoTo(it).catch((e) => toast(e.message, "err")) }, "↶ Undo") : null,
          h("button", { class: "sm ghost", title: "hide", onclick: () => { T.items = T.items.filter((x) => x !== it); drawProg(); } }, "×"))));
    }
  }

  API.req("GET", "/api/defaults").then((d) => { const e = d?.models?.edit?.engine; if (e) { S.engine = e; draw(); } }).catch(() => {});

  img.onload = () => {
    for (const c of [base, mask, boxc]) { c.width = img.naturalWidth; c.height = img.naturalHeight; }
    base.getContext("2d").drawImage(img, 0, 0);
    draw();
  };
  img.src = opts.src;

  const pt = (e) => { const r = mask.getBoundingClientRect(); return [(e.clientX - r.left) * mask.width / r.width, (e.clientY - r.top) * mask.height / r.height]; };
  let drawing = false, last = null, boxStart = null;
  boxc.addEventListener("pointerdown", (e) => {
    if (S.mode === "paint") {
      boxc.setPointerCapture(e.pointerId); drawing = true; last = pt(e);
      undo.push(mctx().getImageData(0, 0, mask.width, mask.height)); if (undo.length > 20) undo.shift();
      stroke(last, last);
    } else if (S.mode === "zoom" && S.zoomDir === "zoom_in") {
      boxc.setPointerCapture(e.pointerId); boxStart = pt(e);
    }
  });
  boxc.addEventListener("pointermove", (e) => {
    if (drawing) { const p = pt(e); stroke(last, p); last = p; return; }
    if (boxStart) { setBox(boxStart, pt(e)); }
  });
  const stop = () => { drawing = false; if (boxStart) { boxStart = null; draw(); } };
  boxc.addEventListener("pointerup", stop); boxc.addEventListener("pointercancel", stop);
  function setBox(a, b) {       // a box with the picture's own aspect, so the closer picture is not stretched
    const W = boxc.width, H = boxc.height, ar = W / H;
    let w = Math.abs(b[0] - a[0]), hh = Math.abs(b[1] - a[1]);
    if (w / Math.max(1, hh) > ar) hh = w / ar; else w = hh * ar;
    w = Math.max(W * 0.1, Math.min(W, w)); hh = w / ar;
    let x = b[0] < a[0] ? a[0] - w : a[0], y = b[1] < a[1] ? a[1] - hh : a[1];
    x = Math.max(0, Math.min(W - w, x)); y = Math.max(0, Math.min(H - hh, y));
    S.box = [x / W, y / H, w / W, hh / H];
    drawBox();
  }
  function drawBox() {
    const c = boxc.getContext("2d"); c.clearRect(0, 0, boxc.width, boxc.height);
    if (S.mode !== "zoom" || S.zoomDir !== "zoom_in" || !S.box) return;
    const [x, y, w, hh] = [S.box[0] * boxc.width, S.box[1] * boxc.height, S.box[2] * boxc.width, S.box[3] * boxc.height];
    c.fillStyle = "rgba(0,0,0,.55)"; c.fillRect(0, 0, boxc.width, boxc.height); c.clearRect(x, y, w, hh);
    c.strokeStyle = "#4da3ff"; c.lineWidth = Math.max(2, boxc.width / 400); c.strokeRect(x, y, w, hh);
  }
  function stroke(a, b) {
    const c = mctx();
    c.globalCompositeOperation = S.tool === "eraser" ? "destination-out" : "source-over";
    c.strokeStyle = "#ff3c3c"; c.lineWidth = S.size; c.lineCap = c.lineJoin = "round";
    c.beginPath(); c.moveTo(a[0], a[1]); c.lineTo(b[0], b[1]); c.stroke();
  }
  const doUndo = () => { const s = undo.pop(); if (s) mctx().putImageData(s, 0, 0); };
  const clearMask = () => { undo.push(mctx().getImageData(0, 0, mask.width, mask.height)); mctx().clearRect(0, 0, mask.width, mask.height); };
  const invert = () => {
    const c = mctx(), d = c.getImageData(0, 0, mask.width, mask.height); undo.push(c.getImageData(0, 0, mask.width, mask.height));
    for (let i = 0; i < d.data.length; i += 4) { const on = d.data[i + 3] > 0; d.data[i] = 255; d.data[i + 1] = 60; d.data[i + 2] = 60; d.data[i + 3] = on ? 0 : 255; }
    c.putImageData(d, 0, 0);
  };
  const hasMask = () => { const d = mctx().getImageData(0, 0, mask.width, mask.height).data; for (let i = 3; i < d.length; i += 4) if (d[i] > 0) return true; return false; };
  function maskBlob() {      // white where painted, black elsewhere, at the picture's own size
    const d = mctx().getImageData(0, 0, mask.width, mask.height), out = document.createElement("canvas");
    out.width = mask.width; out.height = mask.height;
    const oc = out.getContext("2d"), o = oc.createImageData(mask.width, mask.height);
    for (let i = 0; i < d.data.length; i += 4) { const v = d.data[i + 3] > 127 ? 255 : 0; o.data[i] = o.data[i + 1] = o.data[i + 2] = v; o.data[i + 3] = 255; }
    oc.putImageData(o, 0, 0);
    return new Promise((res) => out.toBlob(res, "image/png"));
  }

  const who = () => (opts.characters || []).find((c) => c.id === S.character)?.name || "the person";
  const slider = (label, key, min, max, step, hint, obj = S) => {
    const out = h("b", {}, String(obj[key]));
    const i = h("input", { type: "range", min, max, step, value: obj[key] });
    i.addEventListener("input", () => { obj[key] = Number(i.value); out.textContent = i.value; });
    return h("label", { class: "f" }, h("span", {}, label + " ", out), i, hint ? h("span", { class: "hint" }, hint) : null);
  };
  function chips() {
    return h("div", { class: "col" }, EDIT_PRESETS.map(([group, list]) => h("div", { class: "row", style: { flexWrap: "wrap", gap: "4px" } },
      h("span", { class: "small muted", style: { width: "44px" } }, group),
      list.map(([text, st, er]) => h("span", { class: "chip", onclick: () => {
        instr.value = text.replaceAll("{name}", who()); S.strength = st; S.erase = er; draw(); instr.focus();
        instr.setSelectionRange(instr.value.length, instr.value.length);
      } }, text.replaceAll("{name}", "…"))))));
  }
  const ideo = () => S.engine === "ideogram";
  const pickerEl = () => kind === "keyframe" && (opts.characters || []).length ? field("Who is being changed?",
    sel([["", "— nobody in particular —"], ...opts.characters.map((c) => [c.id, c.name])], S.character, (v) => { S.character = v; draw(); }),
    "their reference sheet is sent along, so the face and identity stay theirs") : null;
  const engineSel = () => field("Engine", segmented([["ideogram", "Ideogram 4.6"], ["qwen", "Qwen Image 2.1"]], S.engine, (v) => { S.engine = v; draw(); }),
    ideo() ? "follows instructions, finds what you name, keeps every untouched pixel (snapback)" : "the keyframe model; needs a painted area, uses Strength");

  function draw() {
    const onPano = S.mode === "pano";
    const make = left.closest(".modal")?.querySelector(".foot .primary");      // the panorama tab has its own Capture button
    if (make) make.classList.toggle("hidden", onPano);
    left.replaceChildren(tabBar, prog, onPano ? panoBox : stage);
    mask.style.opacity = S.showMask && S.mode === "paint" ? 0.55 : 0;
    boxc.style.cursor = S.mode === "paint" ? "crosshair" : S.mode === "zoom" && S.zoomDir === "zoom_in" ? "cell" : "default";
    drawBox();
    controls.replaceChildren();
    const picker = pickerEl();
    if (S.mode === "describe") {
      controls.append(engineSel(),
        h("p", { class: "muted small" }, ideo() ? "Name what to change and where (“the extra hand on her left shoulder”, “the man on the right”). Nothing else moves." :
          "Qwen redoes the whole picture at the strength below; for a local fix use Paint & change, or switch to Ideogram."),
        picker, field("Instruction", instr), chips(),
        ideo() ? null : slider("Strength", "strength", 0.3, 1, 0.05, "low = same picture with small changes"));
    } else if (S.mode === "paint") {
      controls.append(engineSel(),
        h("div", { class: "row" },
          segmented([["brush", "Brush"], ["eraser", "Eraser"]], S.tool, (v) => (S.tool = v)),
          h("button", { class: "sm", onclick: doUndo }, "↶ Undo"), h("button", { class: "sm", onclick: clearMask }, "Clear"), h("button", { class: "sm", onclick: invert }, "Invert")),
        slider("Brush size", "size", 5, 200, 1, "keys: [ ] change size, E eraser, Ctrl+Z undo"),
        chk("Show the painted area", S.showMask, (v) => { S.showMask = v; draw(); }),
        picker, field("Instruction", instr, "paint the head and neck to turn a head; paint the hand and where it should go to move a hand"), chips(),
        ideo() ? h("p", { class: "muted small" }, "Ideogram repaints the painted area from scratch, guided by the picture and the instruction.") :
          chk("Erase the painted area first (to remove or rebuild something; leave off to turn a face or change an expression)", S.erase, (v) => (S.erase = v)),
        ideo() ? null : slider("Strength", "strength", 0.3, 1, 0.05, "lower keeps more of what is there (expressions ~0.6); higher allows bigger changes (a new limb, a turned head ~0.9)"),
        h("div", { class: "grid g2" }, slider("Grow edge (px)", "grow", 0, 64, 1), slider("Soften edge (px)", "feather", 0, 64, 1)));
    } else if (S.mode === "camera") {
      controls.append(h("p", { class: "muted" }, "The camera moves around what is in the picture (Qwen multi-angle LoRA). The angle is relative to the current view; people and place come along. To turn the camera where it stands, use the 360° panorama."),
        h("div", { class: "chips" }, EDIT_CAMERAS.map(([l, v, e, d]) => h("span", { class: "chip", onclick: () => { S.cam = [v, e, d]; draw(); } }, l))),
        h("div", { class: "grid g3" }, field("View", sel(QMA.views, S.cam[0], (v) => (S.cam[0] = v))), field("Height", sel(QMA.elevations, S.cam[1], (v) => (S.cam[1] = v))),
          field("Distance", sel(QMA.distances, S.cam[2], (v) => (S.cam[2] = v)))));
    } else if (S.mode === "zoom") {
      controls.append(engineSel(),
        segmented([["zoom_out", "Wider (zoom out)"], ["zoom_in", "Closer (zoom in)"], ["refine", "Sharpen"]], S.zoomDir, (v) => { S.zoomDir = v; draw(); }),
        S.zoomDir === "zoom_in" ? h("p", { class: "muted small" }, S.box ? "Drag on the picture to move the box. " : "Drag a box on the picture (e.g. around a face) — or leave it and the middle is used. ",
          S.box ? h("a", { href: "#", onclick: (e) => { e.preventDefault(); S.box = null; draw(); } }, "clear the box") : null) : null,
        S.zoomDir === "refine" ? null : slider("Factor", "zoom", 1.1, 2, 0.05, S.zoomDir === "zoom_out" ? "keeps the picture in the middle and paints the new border" : "used when no box is drawn"),
        S.zoomDir === "zoom_out" ? null : slider("Redraw strength", "strength", 0.2, 1, 0.05, "how much the closer / sharper picture is redrawn (0.4–0.6 keeps it the same)"),
        field("Optional note", instr, "e.g. “show the whole bed”, “her eyes in sharp focus”"));
    } else if (S.mode === "pano") panoControls();
  }

  // ------------------------------------------------------------------------------------------- panorama
  async function panoLoad() {
    const P = await API.req("GET", `/api/projects/${pid}`);
    S.pano.rec = (P.panoramas || {})[target] || null;
    S.pano.pending = (P.panoramas_pending || []).some((q) => q.target === target);
    return P;
  }
  function trackPano(id) {
    S.pano.viewer = null;
    track({ id, kind: "panorama", what: "panorama", then: (P) => { S.pano.rec = (P.panoramas || {})[target]; S.pano.pending = false; S.pano.viewer = null; draw(); } });
  }
  // anything already on its way for this picture (sent before the editor was opened) is followed too
  API.req("GET", `/api/projects/${pid}`).then((P) => {
    for (const q of P.edits_pending || []) if (q.target === target) track({ id: q.id, kind: q.kind, what: "edit", t0: (q.t || 0) * 1000 || Date.now() });
    for (const q of P.panoramas_pending || []) if (q.target === target) { S.pano.pending = true; trackPano(q.id); T.items[T.items.length - 1].t0 = (q.t || 0) * 1000 || Date.now(); }
  }).catch(() => {});
  function panoControls() {
    const { pano } = S;
    if (!pano.loaded) { pano.loaded = true; panoLoad().then(draw).catch((e) => toast(e.message, "err")); controls.append(h("p", { class: "muted" }, "loading…")); return; }
    const rec = pano.rec?.file ? pano.rec : null;
    if (rec && !pano.viewer && !img.naturalWidth) { panoBox.replaceChildren(h("div", { class: "ed-pano-empty" }, "loading…")); return; }   // img.onload draws again
    if (rec && !pano.viewer) {
      pano.viewer = panoViewer(API.file(pid, rec.file), { aspect: img.naturalWidth / img.naturalHeight || 16 / 9, fov: rec.fov,
        keyframe: rec.source ? API.file(pid, rec.source) : null, keyframeFov: rec.fov, keyframeAspect: img.naturalWidth / img.naturalHeight });
    }
    panoBox.replaceChildren(rec ? pano.viewer.el : h("div", { class: "ed-pano-empty" }, pano.pending ? "The panorama is being painted — see the progress above." : "No panorama yet."));
    const make = h("div", { class: "col" },
      h("p", { class: "muted small" }, "The picture is put in a 360° sphere looking straight ahead, and Ideogram 4.6 paints the rest of the place around it. Then drag to look around, scroll or pinch to zoom, and capture any view as a new candidate."),
      field("Field of view of this picture (°)", num(pano.fov, (v) => (pano.fov = v || 65), { min: 30, max: 120 }), "how wide the lens was across the longer side: 65 most shots, 80–90 wide shots, 40 close-ups"),
      field("What is around (optional)", area(pano.prompt, (v) => (pano.prompt = v), { rows: 2, placeholder: "e.g. behind the camera: the kitchen door and an old fridge; a ceiling fan above" })),
      h("button", { class: rec ? "sm" : "primary", disabled: pano.pending, onclick: async () => {
        try {
          const r = await API.req("POST", `/api/projects/${pid}/panorama/make`, { target, fov: pano.fov, prompt: pano.prompt, engine: "ideogram" });
          pano.pending = true; trackPano(r.panorama); draw();
        } catch (e) { toast(e.message, "err"); }
      } }, pano.pending ? "Painting…" : rec ? "Paint it again" : "Make the panorama"));
    if (!rec) { controls.append(make); return; }
    const v = pano.viewer;
    const readout = h("div", { class: "small muted" });
    const advice = h("div", { class: "notice warn small hidden" });
    v.onChange = (c) => {
      const cv = v.cover ? v.cover() : 0;
      readout.textContent = `yaw ${c.yaw.toFixed(0)}° · pitch ${c.pitch.toFixed(0)}° · field of view ${c.fov.toFixed(0)}° · the original picture is ${Math.round(cv * 100)}% of this frame`;
      const people = kind === "keyframe" && (opts.characters || []).length;
      advice.classList.toggle("hidden", !(people && cv > 0 && cv < 0.5));
      advice.textContent = cv >= 0.5 ? "" : "Less than half of this frame is the original picture, so the capture keeps the panorama's painting here — people may be cut off (no legs, a body ending at a counter). For a whole-body or looking-down view of the people, use Orbit (camera angle): Wide shot or High angle redraws the whole person.";
    };
    v.onChange(v.get());
    const jump = (l, yaw, pitch, fov) => h("span", { class: "chip", onclick: () => v.set({ yaw, pitch, fov: fov ?? v.get().fov }) }, l);
    controls.append(
      h("p", { class: "muted small" }, "Drag to turn the camera, scroll (or pinch) to zoom. The frame is what will be captured. While the original picture is at least half of the frame, the capture repaints everything around it in that view, so people cut off at its edge are continued (the preview may still show them cut)."), readout, advice,
      h("div", { class: "chips" }, jump("The keyframe view", 0, 0, rec.fov), jump("Left 45°", -45, 0), jump("Right 45°", 45, 0), jump("Left 90°", -90, 0), jump("Right 90°", 90, 0),
        jump("Behind", 180, 0), jump("Look up", 0, 35), jump("Look down", 0, -35), jump("Closer", v.get().yaw, v.get().pitch, rec.fov / 2)),
      chk("Sharpen after capture (redraws the capture at the picture's full detail; the panorama has fewer pixels away from the keyframe)", pano.refine, (x) => { pano.refine = x; draw(); }),
      pano.refine ? slider("Sharpen strength", "strength", 0.2, 0.9, 0.05, "0.35–0.5 keeps the capture as it is; higher redraws more", pano) : null,
      pano.refine ? h("div", { class: "col" }, pickerEl(), field("Note for the sharpen pass (optional)", instr, "e.g. “the fridge is white”")) : null,
      h("button", { class: "primary", onclick: async () => {
        const c = v.get();
        try {
          const r = await API.req("POST", `/api/projects/${pid}/panorama/capture`, { target, yaw: c.yaw, pitch: c.pitch, fov: c.fov, refine: pano.refine, strength: pano.strength, prompt: instr.value.trim(), engine: S.engine });
          setPicture(r.file);
          toast(r.fill != null ? "Captured — everything around the original picture is being repainted in this view (progress above)" :
            r.edit ? "Captured — this view is the picture now; the sharper version follows above" : "Captured — this view is the picture now", "ok");
          if (r.edit) track({ id: r.edit, kind: r.fill != null ? "fill_view" : "refine", what: "edit" });
          if (opts.onDone) opts.onDone(r);
        } catch (e) { toast(e.message, "err"); }
      } }, "📷 Capture this view"),
      h("details", {}, h("summary", { class: "small muted" }, "Paint the panorama again"), make));
  }

  async function send() {
    if (S.mode === "pano") throw new Error("use “Capture this view” in the panorama");
    const f = new FormData();
    f.append("target", target); f.append("prompt", instr.value.trim()); f.append("strength", S.strength);
    f.append("grow", S.grow); f.append("feather", S.feather); f.append("zoom", S.zoom);
    if (S.mode !== "camera") f.append("engine", S.engine);
    if (S.character && ["paint", "describe"].includes(S.mode)) f.append("character", S.character);
    if (S.mode === "describe") {
      if (!instr.value.trim()) throw new Error("say what to change");
      f.append("kind", "instruct");
    } else if (S.mode === "paint") {
      if (!hasMask()) throw new Error("paint the area to change first");
      if (!instr.value.trim()) throw new Error("say what the painted area should become");
      f.append("kind", "inpaint"); f.append("erase", S.erase || /^\s*(remove|delete|erase|get rid of|take away)\b/i.test(instr.value) ? "true" : "false"); f.append("mask", await maskBlob(), "mask.png");
    } else if (S.mode === "camera") {
      f.append("kind", "camera"); f.append("view", S.cam[0]); f.append("elevation", S.cam[1]); f.append("distance", S.cam[2]);
    } else {
      f.append("kind", S.zoomDir);
      if (S.zoomDir === "zoom_in" && S.box) f.append("box", S.box.map((x) => x.toFixed(4)).join(","));
    }
    const r = await API.req("POST", `/api/projects/${pid}/images/edit`, undefined, f);
    track({ id: r.edit, kind: f.get("kind"), what: "edit" });
    prog.scrollIntoView({ block: "nearest", behavior: "smooth" });
    return false;          // stay open: the progress and then the result show here
  }

  const body = h("div", { class: "ed" }, left, h("div", { class: "ed-right" }, controls));
  const close = modal(`Edit ${opts.title || target}`, body, [["Make the change", send, "primary"]], true);
  draw();
  const keys = (e) => {
    if (!body.isConnected) { document.removeEventListener("keydown", keys); stopTracking(); return; }
    if (["TEXTAREA", "INPUT", "SELECT"].includes(e.target.tagName) || S.mode !== "paint") return;
    if (e.key === "[") S.size = Math.max(5, S.size - 5); else if (e.key === "]") S.size = Math.min(200, S.size + 5);
    else if (e.key.toLowerCase() === "e") S.tool = S.tool === "eraser" ? "brush" : "eraser";
    else if (e.key.toLowerCase() === "z" && (e.ctrlKey || e.metaKey)) { doUndo(); e.preventDefault(); return; }
    else return;
    draw();
  };
  document.addEventListener("keydown", keys);
  return close;
};

/* A WebGL look-around viewer of an equirectangular panorama. The canvas has the capture's aspect, so what is in it is
   what is captured. The keyframe the panorama was made from is drawn over its own view (as the server does), so the
   capture matches. Returns {el, get() -> {yaw, pitch, fov}, set({yaw, pitch, fov}), onChange}. */
window.panoViewer = function panoViewer(url, o) {
  const cv = h("canvas", { class: "pano-cv" });
  const msg = h("div", { class: "pano-msg" }, h("span", { class: "ed-spin" }), h("span", {}, "Loading the panorama…"), h("div", { class: "ed-prog-bar indet" }, h("i")));
  const wrap = h("div", { class: "pano-wrap" }, cv, msg);
  const V = { yaw: 0, pitch: 0, fov: o.fov || 65, onChange: null };
  const gl = cv.getContext("webgl", { preserveDrawingBuffer: true });
  if (!gl) { wrap.append(h("p", { class: "muted" }, "This browser has no WebGL; the panorama can't be shown.")); return { el: wrap, get: () => V, set() {} }; }
  const vs = "attribute vec2 p; varying vec2 v; void main(){ v = p; gl_Position = vec4(p, 0., 1.); }";
  const fs = `precision highp float; varying vec2 v; uniform sampler2D pano, kf; uniform float yaw, pitch, t, ar, kt, kar, haskf;
    const float PI = 3.14159265;
    void main(){
      vec3 d = normalize(vec3(v.x * t, v.y * t / ar, 1.));
      float cp = cos(pitch), sp = sin(pitch); d = vec3(d.x, d.y * cp + d.z * sp, -d.y * sp + d.z * cp);
      float cy = cos(yaw), sy = sin(yaw); d = vec3(d.x * cy + d.z * sy, d.y, -d.x * sy + d.z * cy);
      vec2 uv = vec2(atan(d.x, d.z) / (2. * PI) + .5, .5 - asin(clamp(d.y, -1., 1.)) / PI);
      vec4 c = texture2D(pano, uv);
      if (haskf > .5 && d.z > 1e-4) {
        vec2 k = vec2(d.x / d.z / kt, d.y / d.z / (kt / kar));
        if (abs(k.x) < 1. && abs(k.y) < 1.) {
          float a = clamp(min(1. - abs(k.x), (1. - abs(k.y)) / kar) / .2, 0., 1.);
          c = mix(c, texture2D(kf, vec2((k.x + 1.) / 2., (1. - k.y) / 2.)), a);
        }
      }
      gl_FragColor = c;
    }`;
  const sh = (type, src) => { const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s); return s; };
  const pr = gl.createProgram(); gl.attachShader(pr, sh(gl.VERTEX_SHADER, vs)); gl.attachShader(pr, sh(gl.FRAGMENT_SHADER, fs)); gl.linkProgram(pr); gl.useProgram(pr);
  const buf = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, buf);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
  const loc = gl.getAttribLocation(pr, "p"); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
  const U = (n) => gl.getUniformLocation(pr, n);
  let ready = 0, hasKf = 0;
  // The panorama is a few MB: fetch it with a progress readout (a slow phone connection showed only black before).
  async function fetchImage(src, onPct) {
    const res = await fetch(src);
    if (!res.ok) throw new Error(`the panorama could not be loaded (${res.status})`);
    const total = Number(res.headers.get("content-length")) || 0;
    if (!res.body || !total) return URL.createObjectURL(await res.blob());
    const reader = res.body.getReader(), parts = []; let got = 0;
    for (;;) { const { done, value } = await reader.read(); if (done) break; parts.push(value); got += value.length; onPct(got / total, got, total); }
    return URL.createObjectURL(new Blob(parts, { type: res.headers.get("content-type") || "image/png" }));
  }
  function tex(unit, src, wrapS, done) {
    const im = new Image();
    im.onerror = () => { if (unit === 0) msg.replaceChildren(h("span", {}, "The panorama could not be shown. Close the editor and open it again.")); };
    if (unit === 0) {
      const bar = msg.querySelector(".ed-prog-bar"), label = msg.children[1];
      fetchImage(src, (f, got, total) => { bar.classList.remove("indet"); bar.firstChild.style.width = (f * 100).toFixed(0) + "%";
        label.textContent = `Loading the panorama… ${(got / 1e6).toFixed(1)} of ${(total / 1e6).toFixed(1)} MB`; })
        .then((u) => { im.src = u; }).catch((e) => msg.replaceChildren(h("span", {}, e.message)));
    }
    im.onload = () => {
      if (unit === 0) msg.remove();
      const t = gl.createTexture(); gl.activeTexture(gl.TEXTURE0 + unit); gl.bindTexture(gl.TEXTURE_2D, t);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, im);
      const pot = (x) => (x & (x - 1)) === 0;
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, wrapS && pot(im.width) && pot(im.height) ? gl.REPEAT : gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      done(); render();
    };
    if (unit !== 0) { im.crossOrigin = "anonymous"; im.src = src; }
  }
  tex(0, url, true, () => (ready = 1));
  if (o.keyframe) tex(1, o.keyframe, false, () => (hasKf = 1));
  const aspect = o.aspect || 16 / 9;
  function size() {
    const w = Math.max(200, wrap.clientWidth || 800), hh = Math.round(w / aspect), maxH = window.innerHeight * 0.68;
    const cw = hh > maxH ? Math.round(maxH * aspect) : w, ch = Math.round(cw / aspect);
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    if (cv.width !== Math.round(cw * dpr)) { cv.width = Math.round(cw * dpr); cv.height = Math.round(ch * dpr); cv.style.width = cw + "px"; cv.style.height = ch + "px"; }
  }
  function render() {
    size();
    if (!ready) return;
    gl.viewport(0, 0, cv.width, cv.height);
    gl.uniform1i(U("pano"), 0); gl.uniform1i(U("kf"), 1);
    gl.uniform1f(U("yaw"), V.yaw * Math.PI / 180); gl.uniform1f(U("pitch"), V.pitch * Math.PI / 180);
    gl.uniform1f(U("t"), Math.tan(V.fov * Math.PI / 360)); gl.uniform1f(U("ar"), aspect);
    gl.uniform1f(U("kt"), Math.tan((o.keyframeFov || o.fov || 65) * Math.PI / 360)); gl.uniform1f(U("kar"), o.keyframeAspect || aspect);
    gl.uniform1f(U("haskf"), hasKf);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  }
  // How much of the frame is the original picture (the shader's own math on a 32×32 grid of rays): below half, a
  // capture keeps the panorama's painting, which may cut people off.
  function cover() {
    if (!o.keyframeFov) return 0;
    const t = Math.tan(V.fov * Math.PI / 360), kt = Math.tan(o.keyframeFov * Math.PI / 360), kar = o.keyframeAspect || aspect;
    const cp = Math.cos(V.pitch * Math.PI / 180), sp = Math.sin(V.pitch * Math.PI / 180), cy = Math.cos(V.yaw * Math.PI / 180), sy = Math.sin(V.yaw * Math.PI / 180);
    let n = 0; const N = 32;
    for (let i = 0; i < N; i++) for (let j = 0; j < N; j++) {
      const x = ((i + 0.5) / N) * 2 - 1, y = ((j + 0.5) / N) * 2 - 1;
      let dx = x * t, dy = y * t / aspect, dz = 1;
      [dy, dz] = [dy * cp + dz * sp, -dy * sp + dz * cp];
      [dx, dz] = [dx * cy + dz * sy, -dx * sy + dz * cy];
      if (dz > 1e-4 && Math.abs(dx / dz / kt) < 1 && Math.abs(dy / dz / (kt / kar)) < 1) n++;
    }
    return n / (N * N);
  }
  const api = {
    el: wrap,
    cover,
    get: () => ({ yaw: ((V.yaw % 360) + 540) % 360 - 180, pitch: V.pitch, fov: V.fov }),
    set(c) { Object.assign(V, c); V.pitch = Math.max(-89, Math.min(89, V.pitch)); V.fov = Math.max(15, Math.min(120, V.fov)); render(); api.onChange?.(api.get()); },
    onChange: null,
  };
  let drag = null; const pts = new Map(); let pinch = null;
  cv.addEventListener("pointerdown", (e) => { cv.setPointerCapture(e.pointerId); pts.set(e.pointerId, [e.clientX, e.clientY]); drag = [e.clientX, e.clientY]; });
  cv.addEventListener("pointermove", (e) => {
    if (!pts.has(e.pointerId)) return;
    pts.set(e.pointerId, [e.clientX, e.clientY]);
    if (pts.size === 2) {
      const [a, b] = [...pts.values()], d = Math.hypot(a[0] - b[0], a[1] - b[1]);
      if (pinch) api.set({ fov: V.fov * pinch / d });
      pinch = d; return;
    }
    if (!drag) return;
    const k = V.fov / cv.clientWidth;      // degrees per screen pixel
    api.set({ yaw: V.yaw - (e.clientX - drag[0]) * k, pitch: V.pitch + (e.clientY - drag[1]) * k });
    drag = [e.clientX, e.clientY];
  });
  const up = (e) => { pts.delete(e.pointerId); pinch = null; drag = pts.size ? [...pts.values()][0] : null; };
  cv.addEventListener("pointerup", up); cv.addEventListener("pointercancel", up);
  cv.addEventListener("wheel", (e) => { e.preventDefault(); api.set({ fov: V.fov * Math.pow(1.0015, e.deltaY) }); }, { passive: false });
  new ResizeObserver(render).observe(wrap);
  return api;
};
