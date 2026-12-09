/* Image editor: paint an area and say what it should become (fix anatomy, turn a face, change an expression...),
   redo the whole picture, change the camera angle, or zoom out / in. Uses helpers from app.js. */
"use strict";

// [text, suggested strength, erase the painted area first]. Erasing is for removing or rebuilding something; leave it off
// when the thing must stay recognisable (turning a head, an expression).
const EDIT_PRESETS = [
  ["Fix", [["remove the extra limb", 0.95, true], ["complete the missing arm or leg naturally", 0.95, true],
    ["separate the two bodies so each person is whole", 0.95, true], ["fix the hand: five fingers, natural pose", 0.9, true],
    ["remove this object", 0.98, true]]],
  ["Face", [["turn {name}'s head slightly to the left", 0.9, false], ["turn {name}'s head slightly to the right", 0.9, false],
    ["{name} looks at the camera", 0.7, false], ["{name} looks at the other person", 0.7, false], ["{name} looks down", 0.7, false],
    ["{name} smiles", 0.65, false], ["{name} laughs", 0.65, false], ["{name} looks sad", 0.65, false], ["{name} looks surprised", 0.65, false],
    ["{name} looks angry", 0.65, false], ["{name} looks shy", 0.65, false], ["{name}'s eyes are closed", 0.65, false],
    ["{name}'s mouth is open", 0.6, false], ["{name}'s mouth is closed", 0.6, false], ["match the face to the reference sheet", 0.75, false]]],
  ["Body", [["raise the arm", 0.9, false], ["lower the arm", 0.9, false], ["the hand holds a cup", 0.85, false], ["relax the posture", 0.85, false]]],
  ["Look", [["change the clothing to ", 0.85, false], ["cover the body with clothing", 0.85, false], ["change the hair to ", 0.8, false],
    ["add ", 0.95, false]]],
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
  const S = { mode: "paint", tool: "brush", size: 40, strength: 0.85, erase: false, grow: 16, feather: 12, zoom: 1.3, zoomDir: "zoom_out",
    cam: ["front view", "eye-level shot", "wide shot"], character: "", showMask: true };
  const undo = [];
  const img = new Image();
  const base = h("canvas", {}), mask = h("canvas", {});
  const stage = h("div", { class: "ed-stage" }, base, mask);
  const instr = h("textarea", { rows: 3, placeholder: "What should the painted area become? e.g. “turn her head slightly to the left, smiling”" });
  const controls = h("div", { class: "col" });
  const tabs = [["paint", "Paint & change"], ["whole", "Whole picture"], ...(kind === "keyframe" ? [["camera", "Camera angle"]] : []), ["zoom", "Zoom out / in"]];
  const tabBar = segmented(tabs, S.mode, (v) => { S.mode = v; draw(); });
  const mctx = () => mask.getContext("2d", { willReadFrequently: true });

  img.onload = () => {
    base.width = mask.width = img.naturalWidth; base.height = mask.height = img.naturalHeight;
    base.getContext("2d").drawImage(img, 0, 0);
    draw();
  };
  img.src = opts.src;

  const pt = (e) => { const r = mask.getBoundingClientRect(); return [(e.clientX - r.left) * mask.width / r.width, (e.clientY - r.top) * mask.height / r.height]; };
  let drawing = false, last = null;
  mask.addEventListener("pointerdown", (e) => {
    if (S.mode !== "paint") return;
    mask.setPointerCapture(e.pointerId); drawing = true; last = pt(e);
    undo.push(mctx().getImageData(0, 0, mask.width, mask.height)); if (undo.length > 20) undo.shift();
    stroke(last, last);
  });
  mask.addEventListener("pointermove", (e) => { if (!drawing) return; const p = pt(e); stroke(last, p); last = p; });
  const stop = () => { drawing = false; };
  mask.addEventListener("pointerup", stop); mask.addEventListener("pointercancel", stop);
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
  const slider = (label, key, min, max, step, hint) => {
    const out = h("b", {}, String(S[key]));
    const i = h("input", { type: "range", min, max, step, value: S[key] });
    i.addEventListener("input", () => { S[key] = Number(i.value); out.textContent = i.value; });
    i.dataset.key = key;
    return h("label", { class: "f" }, h("span", {}, label + " ", out), i, hint ? h("span", { class: "hint" }, hint) : null);
  };
  function chips() {
    return h("div", { class: "col" }, EDIT_PRESETS.map(([group, list]) => h("div", { class: "row", style: { flexWrap: "wrap", gap: "4px" } },
      h("span", { class: "small muted", style: { width: "44px" } }, group),
      list.map(([text, st, er]) => h("span", { class: "chip", onclick: () => {
        instr.value = text.replaceAll("{name}", who()); S.strength = st; S.erase = er; draw(); instr.focus();
      } }, text.replaceAll("{name}", "…"))))));
  }

  function draw() {
    mask.style.opacity = S.showMask && S.mode === "paint" ? 0.55 : 0;
    mask.style.cursor = S.mode === "paint" ? "crosshair" : "default";
    controls.replaceChildren();
    const picker = kind === "keyframe" && (opts.characters || []).length ? field("Who is in the painted area?",
      sel([["", "— nobody in particular —"], ...opts.characters.map((c) => [c.id, c.name])], S.character, (v) => { S.character = v; draw(); }),
      "their reference sheet is sent along, so the face and identity stay theirs") : null;
    if (S.mode === "paint") {
      controls.append(
        h("div", { class: "row" },
          segmented([["brush", "Brush"], ["eraser", "Eraser"]], S.tool, (v) => (S.tool = v)),
          h("button", { class: "sm", onclick: doUndo }, "↶ Undo"), h("button", { class: "sm", onclick: clearMask }, "Clear"), h("button", { class: "sm", onclick: invert }, "Invert")),
        slider("Brush size", "size", 5, 200, 1, "keys: [ ] change size, E eraser, Ctrl+Z undo"),
        chk("Show the painted area", S.showMask, (v) => { S.showMask = v; draw(); }),
        picker, field("Instruction", instr, "paint the whole head and neck to turn a head; paint just the hand to fix a hand"), chips(),
        chk("Erase the painted area first (to remove or rebuild something; leave off to turn a face or change an expression)", S.erase, (v) => (S.erase = v)),
        slider("Strength", "strength", 0.3, 1, 0.05, "lower keeps more of what is there (expressions ~0.6); higher allows bigger changes (a new limb, a turned head ~0.9)"),
        h("div", { class: "grid g2" }, slider("Grow edge (px)", "grow", 0, 64, 1), slider("Soften edge (px)", "feather", 0, 64, 1)));
    } else if (S.mode === "whole") {
      controls.append(picker, field("Instruction", instr, "applied to the whole picture, e.g. “warmer light”, “fewer people in the background”"),
        slider("Strength", "strength", 0.3, 1, 0.05, "low = same picture with small changes"));
    } else if (S.mode === "camera") {
      controls.append(h("p", { class: "muted" }, "The camera moves around what is in the picture. The angle is relative to the current view; people and place come along."),
        h("div", { class: "chips" }, EDIT_CAMERAS.map(([l, v, e, d]) => h("span", { class: "chip", onclick: () => { S.cam = [v, e, d]; draw(); } }, l))),
        h("div", { class: "grid g3" }, field("View", sel(QMA.views, S.cam[0], (v) => (S.cam[0] = v))), field("Height", sel(QMA.elevations, S.cam[1], (v) => (S.cam[1] = v))),
          field("Distance", sel(QMA.distances, S.cam[2], (v) => (S.cam[2] = v)))));
    } else {
      controls.append(segmented([["zoom_out", "Wider (zoom out)"], ["zoom_in", "Closer (zoom in)"]], S.zoomDir, (v) => { S.zoomDir = v; draw(); }),
        slider("Factor", "zoom", 1.1, 2, 0.05, S.zoomDir === "zoom_out" ? "keeps the picture in the middle and paints the new border" : "crops the middle and redraws it sharper"),
        slider("Redraw strength", "strength", 0.2, 1, 0.05, S.zoomDir === "zoom_in" ? "how much the closer picture is redrawn" : "(not used when zooming out)"),
        field("Optional note", instr, "e.g. “show the whole bed”, “include the window”"));
    }
  }

  async function send() {
    const f = new FormData();
    f.append("target", target); f.append("prompt", instr.value.trim()); f.append("strength", S.strength);
    f.append("grow", S.grow); f.append("feather", S.feather); f.append("zoom", S.zoom);
    if (S.character && ["paint", "whole"].includes(S.mode)) f.append("character", S.character);
    if (S.mode === "paint") {
      if (!hasMask()) throw new Error("paint the area to change first");
      if (!instr.value.trim()) throw new Error("say what the painted area should become");
      f.append("kind", "inpaint"); f.append("erase", S.erase || /^\s*(remove|delete|erase|get rid of|take away)\b/i.test(instr.value) ? "true" : "false"); f.append("mask", await maskBlob(), "mask.png");
    } else if (S.mode === "whole") {
      if (!instr.value.trim()) throw new Error("say what to change");
      f.append("kind", "inpaint"); f.append("whole", "true");
    } else if (S.mode === "camera") {
      f.append("kind", "camera"); f.append("view", S.cam[0]); f.append("elevation", S.cam[1]); f.append("distance", S.cam[2]);
    } else f.append("kind", S.zoomDir);
    await API.req("POST", `/api/projects/${pid}/images/edit`, undefined, f);
    toast("Edit queued — the picture appears as a new candidate (the old one stays)", "ok");
    if (opts.onDone) opts.onDone();
  }

  const body = h("div", { class: "ed" }, h("div", { class: "ed-left" }, tabBar, stage), h("div", { class: "ed-right" }, controls));
  const close = modal(`Edit ${opts.title || target}`, body, [["Make the change", send, "primary"]], true);
  draw();
  const keys = (e) => {
    if (!body.isConnected) { document.removeEventListener("keydown", keys); return; }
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
