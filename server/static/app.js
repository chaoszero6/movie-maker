/* Movie Maker dashboard — vanilla JS, no build step. */
"use strict";

// ================================================================================ basics
const $ = (s, r = document) => r.querySelector(s);
// append() skips null/false/undefined and flattens arrays, so optional parts can be written inline
const _append = Element.prototype.append;
Element.prototype.append = function (...kids) { return _append.apply(this, kids.flat(Infinity).filter((k) => k !== null && k !== undefined && k !== false)); };
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "style" && typeof v === "object") { for (const [sk, sv] of Object.entries(v)) { if (sk.startsWith("--")) el.style.setProperty(sk, sv); else el.style[sk] = sv; } }
    else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
    else if (k === "html") el.innerHTML = v;
    else if (k in el && k !== "list" && typeof v !== "string") el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids.flat(Infinity)) {
    if (k === null || k === undefined || k === false) continue;
    el.append(k instanceof Node ? k : document.createTextNode(String(k)));
  }
  return el;
}
const clone = (o) => JSON.parse(JSON.stringify(o));
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
function fmtTime(s) { if (!isFinite(s)) return "–"; s = Math.max(0, s); const m = Math.floor(s / 60), r = Math.round(s % 60); return m ? `${m}m ${r}s` : `${r}s`; }
function fmtTC(s, fps = 24) { s = Math.max(0, s || 0); const m = Math.floor(s / 60), sec = Math.floor(s % 60), f = Math.floor((s % 1) * fps + 1e-6); return `${String(m).padStart(2, "0")}:${String(sec).padStart(2, "0")}:${String(f).padStart(2, "0")}`; }
function ago(t) { if (!t) return ""; const d = Date.now() / 1000 - t; if (d < 60) return "just now"; if (d < 3600) return `${Math.floor(d / 60)} min ago`; if (d < 86400) return `${Math.floor(d / 3600)} h ago`; return new Date(t * 1000).toLocaleDateString(); }
const short = (n) => String(n || "").split("/").pop().replace(/\.safetensors$/, "");

// ================================================================================ api
const API = {
  token: localStorage.getItem("mmToken") || "",
  async req(method, url, body, form) {
    const opt = { method, headers: {} };
    if (this.token) opt.headers["x-token"] = this.token;
    if (form) opt.body = form;
    else if (body !== undefined) { opt.headers["content-type"] = "application/json"; opt.body = JSON.stringify(body); }
    const r = await fetch(url, opt);
    if (r.status === 401) { askToken(); throw new Error("access token required"); }
    const text = await r.text();
    let data; try { data = text ? JSON.parse(text) : null; } catch { data = text; }
    if (!r.ok) throw new Error((data && data.detail) ? (typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail)) : `HTTP ${r.status}`);
    return data;
  },
  get(u) { return this.req("GET", u); }, post(u, b) { return this.req("POST", u, b ?? {}); },
  put(u, b) { return this.req("PUT", u, b); }, patch(u, b) { return this.req("PATCH", u, b); }, del(u) { return this.req("DELETE", u); },
  upload(u, file) { const f = new FormData(); f.append("file", file); return this.req("POST", u, undefined, f); },
  file(pid, path) { return `/api/projects/${pid}/file?path=${encodeURIComponent(path)}${this.token ? "&token=" + encodeURIComponent(this.token) : ""}`; },
};
function askToken() {
  if ($(".modal-back")) return;
  const inp = h("input", { type: "password", placeholder: "access token" });
  modal("Access token", h("div", { class: "col" }, h("p", { class: "muted" }, "This dashboard asks for its access token (Settings → Dashboard)."), inp),
    [["Save", () => { API.token = inp.value.trim(); localStorage.setItem("mmToken", API.token); location.reload(); }, "primary"]]);
}

// ================================================================================ ui helpers
function toast(msg, kind = "") {
  const t = h("div", { class: `toast ${kind}` }, msg);
  $("#toasts").append(t);
  setTimeout(() => t.remove(), kind === "err" ? 9000 : 4500);
}
async function act(fn, ok) {
  try { const r = await fn(); if (ok) toast(ok, "ok"); return r; } catch (e) { toast(e.message, "err"); throw e; }
}
// A character's voice sample (project.json voices[cid]): H3 gets it in every clip where they speak.
// opts: {pid, P, cid, name, onDone(view)}; P is the project view (voices, shots, render, series).
function voiceBox({ pid, P, cid, name, onDone }) {
  const v = (P.voices || {})[cid];
  const on = (P.render || {}).voice_refs === "auto";
  const put = (file) => act(() => API.put(`/api/projects/${pid}/voices/${encodeURIComponent(cid)}`, { file }), file ? "Voice saved" : "Voice removed").then(onDone);
  const clips = Object.entries(P.shots || {}).filter(([, st]) => st.clip?.file).map(([sid]) => sid);
  const upInp = h("input", { type: "file", accept: "audio/*", class: "hidden", onchange: async (e) => {
    const f = e.target.files[0]; if (!f) return;
    const r = await act(() => API.upload(`/api/projects/${pid}/uploads/audio?kind=voice`, f));
    await put(r.file); } });
  function fromClip() {
    const o = { shot: clips[0], start: 0, end: 4 };
    const body = h("div", { class: "grid g3" },
      field("Shot", sel(clips, o.shot, (x) => (o.shot = x))),
      field("From (s)", num(o.start, (x) => (o.start = x ?? 0), { min: 0, step: 0.1 })),
      field("To (s)", num(o.end, (x) => (o.end = x ?? 0), { min: 0, step: 0.1 }), "2–5 s where only they speak"));
    modal(`Voice of ${name} from a clip`, body, [["Use it", async () => {
      const r = await act(() => API.post(`/api/projects/${pid}/sound/voice_from_clip`, o));
      await put(r.file); }, "primary"]]);
  }
  const how = !v ? null : v.series ? "from the series" : v.user ? "your sample" : v.from ? `from ${String(v.from).replace(`${pid}-`, "").toUpperCase()}` : v.shot ? `kept from ${v.shot}` : "";
  return h("div", { class: "voicebox", title: "H3 gets this sample in every clip where they speak, so the voice stays the same" },
    h("div", { class: "small" }, h("b", {}, "Voice sample "), v ? h("span", { class: "muted" }, `${how}${v.length ? ` · ${v.length} s` : ""}`) : h("span", { class: "muted" }, on ? "kept from their first line alone" : "off for this film (Render → Voices)")),
    v ? h("audio", { controls: true, preload: "none", src: API.file(pid, v.file) }) : null,
    h("div", { class: "row", style: { gap: "4px", flexWrap: "wrap" } },
      h("label", { class: "btn sm" }, "↑ Upload voice", upInp),
      clips.length ? h("button", { class: "sm", onclick: fromClip }, "✂ From a clip") : null,
      v ? h("button", { class: "sm ghost", onclick: () => put("") }, "✕ Stop using") : null));
}
function modal(title, body, buttons = [], wide = false) {
  const back = h("div", { class: "modal-back" });
  const close = () => back.remove();
  const foot = h("div", { class: "foot" }, h("button", { class: "ghost", onclick: close }, "Cancel"),
    buttons.map(([label, fn, cls]) => h("button", { class: cls || "", onclick: async () => { try { if ((await fn()) !== false) close(); } catch (e) { toast(e.message, "err"); } } }, label)));
  back.append(h("div", { class: `modal ${wide ? "wide" : ""}` }, h("h2", {}, title), body, foot));
  back.addEventListener("mousedown", (e) => { if (e.target === back) close(); });
  $("#modal-root").append(back);
  return close;
}
function confirmBox(title, text, okLabel = "Continue") {
  return new Promise((res) => {
    const close = modal(title, h("div", { class: "muted", style: { whiteSpace: "pre-wrap" } }, text), [[okLabel, () => res(true), "primary"]]);
    $(".modal-back:last-child .ghost").addEventListener("click", () => res(false));
  });
}
// Stop the project and make it again from a chosen stage. Nothing is deleted: the server sets old files aside.
const RESTART_STAGES = [
  ["story", "Story", "Write the story again from your hint (a written story is used as it is), then a new plan and everything after it."],
  ["plan", "Plan", "Keep the story; write a new plan, then every image and clip again."],
  ["refs", "Character & location images", "Keep the plan; draw the character sheets and location plates again, then the keyframes and clips."],
  ["keyframes", "Keyframes", "Keep the plan and the character/location images; draw every keyframe again, then the clips."],
  ["clips", "Clips", "Keep everything up to the keyframes; render every clip again."]];
// Permanently deletes a project's folder (story, plan, pictures, clips, films). The user types the id to confirm.
function deleteProjectCard(pid, title, episodes) {
  const n = episodes || 0;
  return h("div", { class: "card", style: { borderColor: "var(--err)" } }, h("h2", { style: { color: "var(--err)" } }, "Delete this project"),
    h("p", { class: "muted" }, "Removes the project's whole folder from the disk: the story, plan, every picture, clip and film", n ? `, and its ${n} episode${n > 1 ? "s" : ""}` : "", ". This cannot be undone. A running project must be cancelled first."),
    h("button", { class: "danger", onclick: () => {
      const box = h("input", { type: "text", placeholder: pid, autocomplete: "off" });
      modal(`Delete ${title || pid}?`, h("div", { class: "col" }, h("p", {}, "Everything in this project is deleted for good. Type the project id to confirm:"), h("code", {}, pid), box),
        [["Delete forever", async () => {
          if (box.value.trim() !== pid) { toast("The id does not match", "err"); return false; }
          const r = await act(() => API.post(`/api/projects/${pid}/delete`, { confirm: pid, with_episodes: n > 0 }));
          toast(`Deleted ${r.deleted.length} project${r.deleted.length > 1 ? "s" : ""}, freed ${r.freed_mb} MB`, "ok");
          location.hash = "#/";
        }, "danger"]]);
    } }, "Delete project…"));
}

function restartDialog(pid, P, done) {
  const hasPlan = !!P.plan;
  let stage = hasPlan ? "keyframes" : "story";
  const opts = { new_seeds: true, keep_uploads: true };
  const scope = h("div", { class: "muted small", style: { minHeight: "1.4em", marginTop: "8px" } });
  const preview = async () => {
    scope.textContent = "…";
    try {
      const r = await API.post(`/api/projects/${pid}/restart`, { from: stage, keep_uploads: opts.keep_uploads, preview: true });
      const parts = [r.story && "the story", r.plan && "the plan", `${r.refs.length} character/location images`, `${r.keyframes.length} keyframes`, `${r.clips.length} clips`].filter(Boolean);
      scope.textContent = `Made again: ${parts.join(", ")} (plus the sound and film that depend on them). Old files stay on disk.`;
    } catch (e) { scope.textContent = e.message; }
  };
  const list = h("div", { class: "col", style: { gap: "6px" } }, RESTART_STAGES.map(([k, l, hint]) => {
    const disabled = !hasPlan && !["story", "plan"].includes(k);
    const r = h("input", { type: "radio", name: "restart-from", value: k, checked: k === stage, disabled });
    r.addEventListener("change", () => { stage = k; preview(); });
    return h("label", { class: "card", style: { margin: 0, cursor: disabled ? "default" : "pointer", opacity: disabled ? 0.5 : 1, display: "flex", gap: "10px", alignItems: "flex-start" } },
      r, h("div", {}, h("b", {}, l), h("div", { class: "small muted" }, hint)));
  }));
  const chkBox = (label, key, hint) => {
    const c = h("input", { type: "checkbox", checked: opts[key] });
    c.addEventListener("change", () => { opts[key] = c.checked; preview(); });
    return h("label", { class: "row small", title: hint }, c, label);
  };
  const running = ["running", "queued"].includes(P.state.status);
  modal("Restart from…", h("div", {},
    running ? h("div", { class: "notice warn", style: { marginBottom: "10px" } }, "The current job is stopped first.") : null,
    list,
    h("div", { class: "row", style: { marginTop: "10px", gap: "18px" } },
      chkBox("New seeds", "new_seeds", "Without new seeds the same prompts give the same pictures back"),
      chkBox("Keep images I uploaded", "keep_uploads", "Uploaded keyframes and character/location images are kept (not from the story or plan)")),
    scope), [["⟲ Restart", async () => {
      const r = await act(() => API.post(`/api/projects/${pid}/restart`, { from: stage, ...opts }), `Restarting from the ${stage}`);
      done(r.project);
    }, "primary"]]);
  preview();
}
function lightbox(src, video) {
  const back = h("div", { class: "modal-back lightbox", onclick: () => back.remove() },
    video ? h("video", { src, controls: true, autoplay: true }) : h("img", { src }));
  $("#modal-root").append(back);
}
function field(label, input, hint) { return h("label", { class: "f" }, label, input, hint ? h("span", { class: "hint" }, hint) : null); }
function sel(options, value, onchange, attrs = {}) {
  const s = h("select", attrs, options.map((o) => { const [v, l] = Array.isArray(o) ? o : [o, o]; return h("option", { value: v }, l); }));
  s.value = value ?? ""; if (onchange) s.addEventListener("change", () => onchange(s.value)); return s;
}
function modelSel(list, value, onchange) {
  const opts = [...(list || [])]; if (value && !opts.includes(value)) opts.unshift(value);
  const s = sel(opts.map((o) => [o, o + (list && !list.includes(o) ? "  (missing!)" : "")]), value, onchange);
  return s;
}
const QMA = { views: ["front view", "front-right quarter view", "right side view", "back-right quarter view", "back view", "back-left quarter view", "left side view", "front-left quarter view"],
  elevations: ["low-angle shot", "eye-level shot", "elevated shot", "high-angle shot"], distances: ["close-up", "medium shot", "wide shot"] };
function num(value, onchange, attrs = {}) { const i = h("input", { type: "number", value: value ?? "", ...attrs }); i.addEventListener("change", () => onchange(i.value === "" ? null : Number(i.value))); return i; }
function txt(value, onchange, attrs = {}) { const i = h("input", { type: "text", value: value ?? "", ...attrs }); i.addEventListener("change", () => onchange(i.value)); return i; }
function area(value, onchange, attrs = {}) { const i = h("textarea", attrs); i.value = value ?? ""; i.addEventListener("change", () => onchange(i.value)); return i; }
function chk(label, value, onchange) { const c = h("input", { type: "checkbox", checked: !!value }); c.addEventListener("change", () => onchange(c.checked)); return h("label", { class: "chk" }, c, label); }
function segmented(options, value, onchange) {
  const wrap = h("div", { class: "seg" });
  for (const o of options) { const [v, l] = Array.isArray(o) ? o : [o, o];
    wrap.append(h("button", { type: "button", class: v === value ? "on" : "", onclick: (e) => { $$("button", wrap).forEach((b) => b.classList.remove("on")); e.currentTarget.classList.add("on"); onchange(v); } }, l)); }
  return wrap;
}
const STATUS = { idle: ["Idle", ""], queued: ["Queued", "info"], running: ["Running", "acc"], paused: ["Paused", "warn"], waiting_approval: ["Needs your approval", "acc"],
  done: ["Done", "ok"], error: ["Error", "err"], refused: ["Refused", "err"], cancelled: ["Cancelled", "warn"] };
function statusBadge(st) { const [l, c] = STATUS[st?.status] || [st?.status || "?", ""]; return h("span", { class: `badge ${c}` }, st?.status === "running" ? h("span", { class: "dot run" }) : null, l); }
function ratingBadge(r, reasons) {
  if (!r) return h("span", { class: "badge" }, "rating: after planning");
  return h("span", { class: `badge ${r === "adult" ? "warn" : "ok"}`, title: (reasons || []).join("\n") || "every character is 18+" }, r === "adult" ? "Adult" : "All ages");
}

// ================================================================================ state + events
const S = { defaults: null, comfy: null, settings: null, listeners: new Set(), status: null };
function on(fn) { S.listeners.add(fn); return () => S.listeners.delete(fn); }
let es;
function connectEvents() {
  es = new EventSource(`/api/events${API.token ? "?token=" + encodeURIComponent(API.token) : ""}`);
  es.onmessage = (e) => { const m = JSON.parse(e.data); for (const fn of S.listeners) { try { fn(m); } catch (err) { console.error(err); } } };
  es.onerror = () => { es.close(); setTimeout(connectEvents, 3000); };
}
async function loadDefaults(force) { if (!S.defaults || force) S.defaults = await API.get("/api/defaults"); return S.defaults; }
async function loadComfy(refresh) { if (!S.comfy || refresh) S.comfy = await API.get(`/api/options/comfy${refresh ? "?refresh=true" : ""}`); return S.comfy; }

// ---- left status box + mini live preview
async function refreshStatus() {
  try {
    const st = await API.get("/api/status"); S.status = st;
    const m = st.manager || {};
    const comfy = m.comfyui || "?";
    const llm = (m.running || []).filter((r) => !String(r.model).includes("cpu")).map((r) => r.model).join(", ");
    $("#gpu").innerHTML = "";
    $("#gpu").append(
      h("div", { class: "row" }, h("span", {}, "ComfyUI"), h("b", {}, h("span", { class: `dot ${comfy === "running" ? "ok" : ""}` }), " ", comfy)),
      h("div", { class: "row" }, h("span", {}, "GPU LLM"), h("b", {}, llm || "none")),
      m.render ? h("div", { class: "small", style: { color: "var(--warn)" } }, "busy: ", String(m.render).slice(0, 60)) : null,
      h("div", { class: "row" }, h("span", {}, "Queue"), h("b", {}, st.current ? `${st.current}${st.queue.length ? " +" + st.queue.length : ""}` : (st.queue.length ? st.queue.join(", ") : "empty"))),
      m.ok === false ? h("div", { class: "small", style: { color: "var(--err)" } }, "llm-manager unreachable") : null,
      ...resourceRows(st.resources));
    if (window.dockPick) window.dockPick();
  } catch { /* shown by toasts elsewhere */ }
}
function resourceRows(r) {
  if (!r) return [];
  const disk = (r.disks || []).reduce((a, d) => (a && a.free_gb <= d.free_gb ? a : d), null);
  const ram = r.ram || {};
  const bad = (v, min) => v != null && v < min;
  const row = (label, text, warn) => h("div", { class: "row", title: warn ? "below the limit in Settings → Agent: new jobs wait" : "" },
    h("span", {}, label), h("b", { style: warn ? { color: "var(--err)" } : {} }, text));
  return [
    disk ? row("Disk free", `${disk.free_gb} GB`, bad(disk.free_gb, r.min_free_disk_gb)) : null,
    ram.available != null ? row("RAM free", `${ram.available} / ${ram.total} GB`, bad(ram.available, r.min_free_ram_gb)) : null,
    (r.low || []).length ? h("div", { class: "small", style: { color: "var(--err)" } }, "Low resources: renders are paused until there is room") : null];
}
const live = { job: {}, preview: {} };
on((m) => {
  if (m.kind === "job" || m.kind === "progress") { if (m.data.job) live.job[m.project] = m.data.job; else { delete live.job[m.project]; delete live.preview[m.project]; } renderMini(); }
  if (m.kind === "preview") { live.preview[m.project] = m.data; renderMini(); }
  if (m.kind === "state") refreshStatus();
});
function previewEl(p, cls) {
  if (!p) return h("div", { class: "faint small", style: { padding: "30px" } }, "waiting for the first preview…");
  const src = `data:${p.mime};base64,${p.b64}`;
  if (p.mime === "video/mp4") return h("video", { src, autoplay: true, loop: true, muted: true, playsinline: true, class: cls || "" });
  return h("img", { src, class: cls || "" });
}
function renderMini() {
  const box = $("#mini-live");
  if (window.dockPick) { box.classList.add("hidden"); return; }      // the progress dock shows it instead
  const pid = Object.keys(live.job)[0];
  const onProject = location.hash.startsWith(`#/p/${pid}`);
  if (!pid || onProject) { box.classList.add("hidden"); return; }
  const j = live.job[pid];
  box.classList.remove("hidden");
  box.innerHTML = "";
  box.onclick = () => (location.hash = `#/p/${pid}`);
  box.append(previewEl(live.preview[pid]), h("div", { class: "cap" }, `${pid}: ${j.label || ""} ${j.step != null ? `· ${j.step}/${j.total}` : ""}`));
}

// ================================================================================ router
const routes = [];
function route(re, fn) { routes.push([re, fn]); }
let cleanup = [];
async function render() {
  cleanup.forEach((f) => f()); cleanup = [];
  const hash = location.hash || "#/";
  $$("#nav a").forEach((a) => a.classList.toggle("active", hash === a.getAttribute("href") || (a.dataset.nav === "projects" && hash.startsWith("#/p/")) || (a.dataset.nav === "new" && hash.startsWith("#/new")) || (a.dataset.nav === "guides" && hash.startsWith("#/guides")) || (a.dataset.nav === "settings" && hash.startsWith("#/settings")) || (a.dataset.nav === "channel" && hash.startsWith("#/channel"))));
  const main = $("#main"); main.innerHTML = ""; main.scrollTop = 0;
  for (const [re, fn] of routes) { const m = hash.match(re); if (m) { try { await fn(main, ...m.slice(1)); } catch (e) { main.append(h("div", { class: "notice err" }, e.message)); } renderMini(); return; } }
  main.append(h("div", { class: "empty" }, "Not found"));
}
window.addEventListener("hashchange", render);
route(/^#\/channel(?:\/([a-z0-9-]+))?(?:\/(\w+))?$/, (main, a, b) => channelPage(main, a, b));   // the Channel tab (channel.js): #/channel/<tab> or #/channel/<channel id>/<tab>

// ================================================================================ projects page
route(/^#\/$/, async (main) => {
  const head = h("div", { class: "page-head" }, h("h1", {}, "Projects"), h("div", { class: "grow" }), h("a", { href: "#/new" }, h("button", { class: "primary" }, "＋ New film")), h("a", { href: "#/new/series" }, h("button", {}, "＋ New series")));
  const grid = h("div", { class: "proj-grid" });
  main.append(head, grid);
  async function load() {
    const list = await API.get("/api/projects");
    grid.innerHTML = "";
    if (!list.length) { main.append(h("div", { class: "empty" }, h("p", {}, "No films yet."), h("a", { href: "#/new" }, h("button", { class: "primary" }, "Make your first film")))); return; }
    for (const p of list.filter((x) => !x.series)) {       // episodes are listed on their series' page
      const thumb = h("div", { class: "thumb", style: p.thumb ? { backgroundImage: `url("${API.file(p.id, p.thumb)}")` } : {} }, p.thumb ? "" : (p.kind === "series" ? "▤" : "▶"));
      grid.append(h("div", { class: "proj", onclick: () => (location.hash = `#/p/${p.id}`) }, thumb,
        h("div", { class: "body" }, h("div", { class: "title" }, p.title),
          h("div", { class: "row" }, p.kind === "series" ? h("span", { class: "badge acc" }, `Series · ${p.episode_count} episode${p.episode_count === 1 ? "" : "s"}`) : null,
            statusBadge(p.state), ratingBadge(p.rating), h("span", { class: "badge" }, p.orientation || ""),
            p.queue_position ? h("span", { class: "badge info" }, `#${p.queue_position} in queue`) : null),
          h("div", { class: "small muted" }, `${p.state.stage || ""} · ${p.state.message || p.state.error || ""}`.slice(0, 110)),
          h("div", { class: "small faint" }, ago(p.updated)))));
    }
  }
  await load();
  let t; cleanup.push(on((m) => { if (m.kind === "state") { clearTimeout(t); t = setTimeout(load, 400); } }));
});

// One line per person: their state at the start → at the end of the shot (only when the plan has end states).
function stateSummary(sh, chars) {
  if (!(sh.blocking_end || []).length) return null;
  const name = (id) => (chars.find((c) => c.id === id) || {}).name || id;
  const one = (b) => b ? [b.visible, b.posture, b.place, b.holding_left && `L: ${b.holding_left}`, b.holding_right && `R: ${b.holding_right}`, b.attire, b.face_visible === false ? "face hidden" : ""].filter(Boolean).join(", ") : "—";
  const ends = Object.fromEntries((sh.blocking_end || []).map((b) => [b.character, b]));
  const ids = [...new Set([...(sh.blocking || []).map((b) => b.character), ...Object.keys(ends)])];
  return h("div", { class: "small muted state-sum" }, ids.map((id) => {
    const a = (sh.blocking || []).find((b) => b.character === id), e = ends[id];
    const same = a && e && JSON.stringify(a) === JSON.stringify(e);
    return h("div", {}, h("b", {}, name(id) + ": "), one(a), same ? " (no change)" : [" → ", one(e)]);
  }));
}

// ================================================================================ render options form
const RES_LABELS = { "480p": "480p (fast)", "544p": "544p", "768p": "768p (H3 native)", custom: "Custom" };
function estimate(r, sizes, nShots) {
  const [w1, h1] = sizes.pass1, [w2, h2] = sizes.final, fr = sizes.shot_frames;
  let clip = 0.1 * (w1 * h1 * fr / 1e6) * r.pass1_steps + 10;
  if (r.pass2_enabled) clip += 0.1 * (w2 * h2 * fr / 1e6) * r.pass2_steps * 1.15 + 6;
  const [kw, kh] = sizes.keyframe;
  const img = (kw * kh / 1e6) * r.qwen_steps * (r.qwen_cfg > 1 ? 1.0 : 0.55) + 2;
  return { clip, img, total: nShots * (clip + img * Math.max(1, r.keyframe_candidates)) };
}
function renderOptionsForm(r, onChange, opts = {}) {
  const root = h("div", { class: "col", style: { gap: "14px" } });
  const comfy = opts.comfy || {};
  const set = (k, v, rerender) => { r[k] = v; if (k !== "quality") r.quality = "custom"; onChange(r); if (rerender) draw(); else updSummary(); };
  const summary = h("div", { class: "summary-box" });
  async function updSummary() {
    try {
      const sz = await API.post("/api/sizes", r);
      const auto = r.length_mode === "auto";
      const n = auto ? Math.max(1, Math.round((r.max_film_length_s || 60) / sz.shot_seconds)) : Math.max(1, Math.round(r.target_length_s / sz.shot_seconds));
      const est = estimate(r, sz, n);
      summary.innerHTML = "";
      summary.append(
        h("div", {}, h("b", {}, `${sz.final[0]}×${sz.final[1]}`), h("span", {}, r.pass2_enabled ? `pass 1 ${sz.pass1[0]}×${sz.pass1[1]} → pass 2` : "single pass")),
        r.output_resize !== "none" ? h("div", {}, h("b", {}, `${sz.output[0]}×${sz.output[1]}`), h("span", {}, "film after resize")) : null,
        h("div", {}, h("b", {}, `${sz.keyframe[0]}×${sz.keyframe[1]}`), h("span", {}, "keyframes")),
        h("div", {}, h("b", {}, `${sz.shot_frames} frames`), h("span", {}, `= ${sz.shot_seconds}s per shot (5+17n)`)),
        auto ? h("div", {}, h("b", {}, "length"), h("span", {}, r.max_film_length_s ? `chosen by the writer, under ${r.max_film_length_s}s` : "chosen by the writer")) : h("div", {}, h("b", {}, `≈ ${n} shots`), h("span", {}, `for ${r.target_length_s}s`)),
        h("div", {}, h("b", {}, `≈ ${fmtTime(est.total)}`), h("span", {}, auto ? `GPU time ${r.max_film_length_s ? "at most" : "for every 60 s"} (rough: ${fmtTime(est.clip)}/clip)` : `GPU time (rough: ${fmtTime(est.clip)}/clip)`)));
      if (r.pass2_enabled && sz.final[0] * sz.final[1] > 2.2e6 && r.shot_length_s > 8) summary.append(h("span", { class: "badge warn" }, "large pass 2 + long shots: may run out of VRAM"));
    } catch (e) { summary.textContent = e.message; }
  }
  function draw() {
    root.innerHTML = "";
    const sizes = S.defaults?.sizes || {};
    root.append(
      h("div", { class: "row" }, h("b", {}, "Quality preset"), segmented([["draft", "Draft (fast)"], ["final", "Final"], ["channel", "Kids channel (9:16)"], ["custom", "Custom"]], r.quality || "final", (v) => {
        if (v !== "custom") Object.assign(r, S.defaults.quality_presets[v]); r.quality = v; onChange(r); draw(); }),
        h("span", { class: "muted small" }, "A preset fills every field below; change any field afterwards.")),
      h("div", { class: "card" }, h("h3", {}, "Picture"),
        h("div", { class: "grid g4" },
          field("Orientation", segmented([["16:9", "Landscape 16:9"], ["9:16", "Portrait 9:16"], ["custom", "Custom"]], r.orientation, (v) => set("orientation", v, true))),
          field("Pass-1 resolution", sel(["480p", "544p", "768p", "custom"].map((k) => [k, (RES_LABELS[k] || k) + (sizes[k] ? ` · ${r.orientation === "9:16" ? sizes[k][1] + "×" + sizes[k][0] : sizes[k][0] + "×" + sizes[k][1]}` : "")]), r.pass1_resolution, (v) => set("pass1_resolution", v, true))),
          (r.orientation === "custom" || r.pass1_resolution === "custom") ? field("Custom width", num(r.custom_width, (v) => set("custom_width", v), { step: 32 }), "snapped to ×32; H3 is trained on the listed sizes") : null,
          (r.orientation === "custom" || r.pass1_resolution === "custom") ? field("Custom height", num(r.custom_height, (v) => set("custom_height", v), { step: 32 })) : null,
          field("Final resize", sel([["none", "None"], ["1080p", "1080p"], ["4k", "4K"]], r.output_resize, (v) => set("output_resize", v))))),
      h("div", { class: "card" }, h("div", { class: "row" }, h("h3", { style: { margin: 0 } }, "Two-pass render"), h("div", { class: "grow" }), chk("Pass 2 on (latent upscale + refine)", r.pass2_enabled, (v) => set("pass2_enabled", v, true))),
        h("div", { class: "grid g4", style: { marginTop: "10px" } },
          field("Pass-1 steps", num(r.pass1_steps, (v) => set("pass1_steps", v), { min: 1, max: 60 })),
          field("Sampler", sel(comfy.samplers || [r.sampler], r.sampler, (v) => set("sampler", v))),
          field("Scheduler", sel(comfy.schedulers || [r.scheduler], r.scheduler, (v) => set("scheduler", v))),
          field("Reference size (ref2va)", sel(["match", "max"], r.ref_image_size, (v) => set("ref_image_size", v))),
          r.pass2_enabled ? field("Upscale factor", sel([[1, "1× (refine only)"], [1.4, "1.4×"], [1.5, "1.5×"], [2, "2×"]], r.pass2_scale, (v) => set("pass2_scale", Number(v)))) : null,
          r.pass2_enabled ? field("Pass-2 steps", num(r.pass2_steps, (v) => set("pass2_steps", v), { min: 1, max: 20 })) : null,
          r.pass2_enabled ? field("Pass-2 denoise", num(r.pass2_denoise, (v) => set("pass2_denoise", v), { min: 0.05, max: 1, step: 0.05 }), "0.25 keeps more of pass 1, 0.45 adds detail") : null,
          r.pass2_enabled ? field("Pass-2 LoRAs", chk("also run pass 1's LoRAs", r.pass2_inherit_loras, (v) => set("pass2_inherit_loras", v))) : null)),
      h("div", { class: "card" }, h("h3", {}, "Length & shots"),
        h("div", { class: "grid g4" },
          field("Length", segmented([["fixed", "Set it"], ["auto", "Let the writer decide"]], r.length_mode || "fixed", (v) => set("length_mode", v, true)), "the writer sizes the story and each shot to what happens"),
          r.length_mode === "auto" ? field("Longest film (s)", num(r.max_film_length_s || 0, (v) => set("max_film_length_s", v), { min: 0, step: 5 }), "0 = no limit") : null,
          r.length_mode !== "auto" ? field("Target film length (s)", num(r.target_length_s, (v) => set("target_length_s", v), { min: 5 })) : null,
          r.length_mode !== "auto" ? field("Usual shot length (s)", num(r.shot_length_s, (v) => set("shot_length_s", v), { min: 1, step: 0.5 }), "snapped to 5+17n frames") : null,
          field("Longest shot (s)", num(r.max_shot_length_s, (v) => set("max_shot_length_s", v), { min: 2, step: 0.5 })),
          field("Pace", segmented([["slow", "Slow"], ["normal", "Normal"], ["fast", "Fast"]], r.pace || "normal", (v) => set("pace", v)), "Shapes dialogue and action per shot. Applies to the next story/plan: replan to use it on an existing film."),
          field("Clip mode", sel([["auto", "Hybrid: i2va, fl2va when continuous"], ["i2va", "i2va for every shot"], ["fl2va", "fl2va for every shot"], ["ref2va", "ref2va (refs, no keyframe)"], ["t2va", "t2va (prompt only)"]], r.clip_mode, (v) => set("clip_mode", v))),
          field("Seeds", sel([["fixed", "Fixed (a redo matches)"], ["random", "Random"]], r.seed_mode, (v) => set("seed_mode", v))),
          field("Base seed", num(r.base_seed, (v) => set("base_seed", v))))),
      h("div", { class: "card" }, h("h3", {}, "Scene chaining"),
        h("div", { class: "muted small", style: { marginBottom: "6px" } }, "One Qwen keyframe per scene. Later shots continue from the previous clip's last frames (and sound), or cut to a new camera angle made by the Qwen multi-angle LoRA."),
        h("div", { class: "grid g4" },
          field("Keyframes", sel([["scene", "One per scene, chain the rest"], ["shot", "One per shot"]], r.keyframe_mode || "shot", (v) => set("keyframe_mode", v))),
          field("Overlap (frames)", num(r.chain_overlap_frames ?? 22, (v) => set("chain_overlap_frames", v), { min: 1, max: 56 }), "22 = last frames with sound; 1 = a still"),
          field("Character sheets", sel([["entering", "Only people new to the shot"], ["all", "Everyone in the shot"]], r.chain_refs || "entering", (v) => set("chain_refs", v))),
          field("New-angle steps / CFG", h("div", { class: "row" }, num(r.reangle_steps ?? 30, (v) => set("reangle_steps", v), { min: 4, max: 60 }), num(r.reangle_cfg ?? 3, (v) => set("reangle_cfg", v), { min: 1, max: 10, step: 0.5 })), "draft + turbo uses the turbo settings"))),
      h("div", { class: "card" }, h("h3", {}, "Characters through a shot"),
        h("div", { class: "grid g4" },
          field("Start & end state", chk("the plan stores each person at the start and the end of every shot", !!r.end_state, (v) => set("end_state", v)), "where they are, what they hold and wear, how much of them shows; the next shot starts from the end. Applies to the next plan."),
          field("Character pictures show", sel([["face", "Face close-up (body and clothes from the prompts)"], ["outfit", "Full body in the usual outfit"]], r.character_sheet || "outfit", (v) => set("character_sheet", v)), "face close-up: each keyframe and clip prompt says the body, height and clothes (the character's body and wardrobe, or the shot's attire). Changing it redoes the character pictures, keyframes and clips. An episode always uses its series' choice."),
          field("Video references", sel([["off", "Only the first frame (old behaviour)"], ["shot", "Everyone in the shot, the place and the props"]], r.clip_refs || "off", (v) => set("clip_refs", v)), "their pictures go to the video model, so clothes, faces, place and objects stay the same (up to 9; a little slower)"),
          field("Middle frames", chk("paint and lock a frame the plan sets inside a shot", !!r.mid_frames, (v) => set("mid_frames", v))),
          field("A face that comes into view", sel([["off", "Do nothing (old behaviour)"], ["refs", "Give the video model their picture"], ["end_keyframe", "Also paint the last frame, face visible"]], r.reveal_fix || "off", (v) => set("reveal_fix", v)), "for shots that start on the legs or the back and tilt up or turn round"),
          field("Places", sel([[1, "One picture per place (old behaviour)"], [2, "Also the opposite side, for reverse shots"]], Number(r.location_views || 1), (v) => set("location_views", Number(v))), "a reverse shot (the other side of a conversation) uses the second picture, so the room keeps its furniture and heights. Applies to the next plan for reverse shots."),
          field("Voices", sel([["off", "H3 invents each voice (old behaviour)"], ["auto", "Keep one voice sample per speaker"]], r.voice_refs || "off", (v) => set("voice_refs", v)), "a clean 2–5 s sample is cut from each person's first line spoken alone and given to the video model in every later clip where they speak (Cast → voice sample to change it)"),
          field("Speech pace (s per word)", num(r.speech_rate_s_per_word ?? 0, (v) => set("speech_rate_s_per_word", v), { min: 0, max: 1, step: 0.01 }), "talking shots get time for their words (0.28 suits English; 0 = no check). Too-short shots go back to the planner; long silences are flagged. Applies to the next plan."))),
      h("div", { class: "card" }, h("h3", {}, "Anatomy (shots where people touch)"),
        h("div", { class: "muted small", style: { marginBottom: "6px" } }, "A shot with a `contact` in its blocking gets real CFG, more steps, no turbo LoRA, a stronger negative prompt and, if set, a different number of images."),
        h("div", { class: "grid g4" },
          field("Contact boost", chk("use these settings", r.contact_boost !== false, (v) => set("contact_boost", v))),
          field("CFG", num(r.contact_cfg ?? 3, (v) => set("contact_cfg", v), { min: 1, max: 10, step: 0.5 }), "above 1 so the negative prompt works"),
          field("Steps", num(r.contact_steps ?? 20, (v) => set("contact_steps", v), { min: 4, max: 60 })),
          field("Images for these shots", sel([[0, "Same as other shots"], [1, "1"], [2, "2"], [3, "3"], [4, "4"]], r.contact_candidates ?? 3, (v) => set("contact_candidates", Number(v))), "how many pictures to paint for each shot where people touch")),
        field("Extra negative prompt", area(r.contact_negative ?? "", (v) => set("contact_negative", v), { rows: 2 }))),
      h("div", { class: "card" }, h("h3", {}, "Keyframes (Qwen Image 2.1)"),
        h("div", { class: "grid g4" },
          field("Keyframe size", sel([["auto", "Auto (~1 MP, film aspect)"], ["pass1", "Same as pass 1"], ["final", "Same as final"], ["custom", "Custom"]], r.keyframe_size, (v) => set("keyframe_size", v, true))),
          r.keyframe_size === "custom" ? field("Width", num(r.keyframe_width, (v) => set("keyframe_width", v), { step: 32 })) : null,
          r.keyframe_size === "custom" ? field("Height", num(r.keyframe_height, (v) => set("keyframe_height", v), { step: 32 })) : null,
          field("Steps", num(r.qwen_steps, (v) => set("qwen_steps", v), { min: 1, max: 80 })),
          field("CFG", num(r.qwen_cfg, (v) => set("qwen_cfg", v), { min: 1, max: 10, step: 0.5 })),
          field("Sampler", sel(comfy.samplers || [r.qwen_sampler], r.qwen_sampler, (v) => set("qwen_sampler", v))),
          field("Scheduler", sel(comfy.schedulers || [r.qwen_scheduler], r.qwen_scheduler, (v) => set("qwen_scheduler", v))),
          field("Turbo LoRA", chk("8-step turbo (faster, softer)", r.qwen_turbo, (v) => set("qwen_turbo", v))),
          field("Images per keyframe", sel([1, 2, 3, 4], r.keyframe_candidates, (v) => set("keyframe_candidates", Number(v))), "pick the best in the gallery; the reviewer may also repaint a rejected one (Redo tries)"),
          field("Reference resolution", num(r.qwen_ref_resolution, (v) => set("qwen_ref_resolution", v), { step: 32 }))),
        field("Negative prompt", area(r.qwen_negative, (v) => set("qwen_negative", v), { rows: 2 }))),
      h("div", { class: "card" }, h("h3", {}, "Sound & output"),
        h("div", { class: "grid g4" },
          field("Audio", sel([["keep", "Keep H3's sound"], ["mute", "Mute"], ["music", "Mix a music track under it"], ["music_only", "Music only"]], r.audio, (v) => set("audio", v, true))),
          r.audio?.startsWith("music") ? field("Music volume", num(r.music_volume, (v) => set("music_volume", v), { min: 0, max: 2, step: 0.05 }), opts.musicUpload ? null : "upload the track in the project after creating it") : null,
          r.audio?.startsWith("music") && opts.musicUpload ? field("Music file", opts.musicUpload) : null,
          field("Scene transition", sel([["cut", "Cut"], ["crossfade", "Crossfade"]], r.transition, (v) => set("transition", v, true))),
          r.transition === "crossfade" ? field("Crossfade (s)", num(r.crossfade_s, (v) => set("crossfade_s", v), { step: 0.1, min: 0.1 })) : null,
          field("Codec", sel([["libx264", "H.264"], ["libx265", "H.265"], ["h264_nvenc", "H.264 (NVENC)"]], r.codec, (v) => set("codec", v))),
          field("Quality (CRF)", num(r.crf, (v) => set("crf", v), { min: 0, max: 40 }), "lower = better"),
          field("Title card", chk("show the title first", r.title_card, (v) => set("title_card", v, true))),
          field("Quiet joins", chk("smooth the sound where a chained shot joins the next", !!r.smooth_joins, (v) => set("smooth_joins", v)), "only where both sides hold ambience; joins with speech, music or a loud sound stay as they are"),
          field("Subtitles", chk("write <Title>.srt next to the film", !!r.subtitles, (v) => set("subtitles", v)), "from the script's lines and the narration, timed to where speech is heard"),
          r.title_card ? field("Title card (s)", num(r.title_card_s, (v) => set("title_card_s", v), { step: 0.5 })) : null)),
      summary);
    updSummary();
  }
  draw();
  return root;
}

// ================================================================================ models & LoRAs editor
const STAGE_INFO = {
  character: ["Character sheets", "qwen"], location: ["Location plates", "qwen"], keyframe: ["Shot keyframes", "qwen"],
  video_pass1: ["Video pass 1", "h3"], video_pass2: ["Video pass 2", "h3"],
};
function loraStack(list, comfy, engine, onChange, rating) {
  const box = h("div", {});
  const loras = comfy?.loras || [];
  const ratings = comfy?.lora_ratings || {};
  const fits = (n) => { const l = n.toLowerCase(); return engine === "qwen" ? !/minimax|h3|ltx|wan/.test(l) : !/qwen|flux|krea|klein|ideogram/.test(l); };
  function draw() {
    box.innerHTML = "";
    list.forEach((l, i) => {
      const r = ratings[l.name] || {};
      const blocked = rating === "all_ages" && r.rating !== "all_ages";
      box.append(h("div", { class: "lora-row" },
        h("input", { type: "checkbox", checked: l.enabled !== false, title: "on/off", onchange: (e) => { l.enabled = e.target.checked; onChange(); } }),
        h("div", { class: "col", style: { gap: "2px" } }, modelSel(loras.filter(fits).concat(loras.filter((x) => !fits(x))), l.name, (v) => { l.name = v; onChange(); draw(); }),
          h("div", { class: "row rate" }, h("span", { class: `badge ${r.rating === "all_ages" ? "ok" : "warn"}` }, r.rating === "all_ages" ? "all-ages" : "mature"),
            blocked ? h("span", { class: "badge err" }, "not allowed in an all-ages film") : null)),
        num(l.strength ?? 1, (v) => { l.strength = v; onChange(); }, { step: 0.05, title: "strength" }),
        h("div", { class: "row", style: { gap: "2px" } },
          h("button", { class: "ghost sm", disabled: i === 0, onclick: () => { [list[i - 1], list[i]] = [list[i], list[i - 1]]; onChange(); draw(); } }, "↑"),
          h("button", { class: "ghost sm", disabled: i === list.length - 1, onclick: () => { [list[i + 1], list[i]] = [list[i], list[i + 1]]; onChange(); draw(); } }, "↓"),
          h("button", { class: "ghost sm", onclick: () => { list.splice(i, 1); onChange(); draw(); } }, "✕"))));
    });
    box.append(h("button", { class: "sm", style: { marginTop: "8px" }, onclick: () => { list.push({ name: loras.find(fits) || "", strength: 1, enabled: true }); onChange(); draw(); } }, "＋ Add LoRA"));
  }
  draw();
  return box;
}
function stageEditor(stage, m, comfy, onChange, opts = {}) {
  const [title, engine] = STAGE_INFO[stage];
  m.loras = m.loras || [];
  const ch = () => onChange();
  return h("div", { class: "stage" },
    h("div", { class: "stage-head" }, h("b", {}, title), h("span", { class: "badge" }, engine === "qwen" ? "Qwen Image 2.1" : "MiniMax H3")),
    h("div", { class: "grid g2" },
      field("Model (UNET)", modelSel(comfy.unets, m.unet, (v) => { m.unet = v; ch(); })),
      stage !== "video_pass2" ? field("Text encoder", modelSel(comfy.clips, m.clip, (v) => { m.clip = v; ch(); })) : null,
      stage !== "video_pass2" ? field(engine === "h3" ? "Video VAE" : "VAE", modelSel(comfy.vaes, m.vae, (v) => { m.vae = v; ch(); })) : null,
      stage === "video_pass1" ? field("Audio VAE", modelSel(comfy.vaes, m.audio_vae, (v) => { m.audio_vae = v; ch(); })) : null,
      stage === "video_pass2" ? field("Latent upscaler", modelSel(comfy.upscalers, m.upscaler, (v) => { m.upscaler = v; ch(); })) : null,
      stage !== "video_pass2" && opts.showClipType ? field("Encoder type", modelSel(comfy.clip_types, m.clip_type, (v) => { m.clip_type = v; ch(); })) : null),
    h("div", { class: "small muted", style: { marginTop: "10px" } }, stage === "video_pass2" ? "LoRA stack (the turbo LoRA is the first row; the text encoder and VAEs are pass 1's)" : "LoRA stack (applied in order)"),
    loraStack(m.loras, comfy, engine, ch, opts.rating));
}
function editModelsCard(m, comfy, onChange) {
  const ch = () => onChange();
  return h("div", { class: "stage" },
    h("div", { class: "stage-head" }, h("b", {}, "Image edits & panoramas"), h("span", { class: "muted small" }, "the ✎ Edit window; the camera-orbit edit always uses Qwen + the multi-angle LoRA")),
    h("div", { class: "grid g3" },
      field("Engine", sel([["ideogram", "Ideogram 4.6 Dev (instruction edits + snapback)"], ["qwen", "Qwen Image 2.1 (the keyframe model)"]], m.engine, (v) => { m.engine = v; ch(); })),
      field("Ideogram model (UNET)", modelSel(comfy.unets, m.unet, (v) => { m.unet = v; ch(); })),
      field("Text encoder (Qwen3-VL 8B)", modelSel(comfy.clips, m.clip, (v) => { m.clip = v; ch(); })),
      field("VAE", modelSel(comfy.vaes, m.vae, (v) => { m.vae = v; ch(); })),
      field("Magic prompt LoRA", modelSel(comfy.loras, m.magic_lora, (v) => { m.magic_lora = v; ch(); })),
      field("Magic prompt", chk("write the edit caption with the LoRA", m.magic_prompt !== false, (v) => { m.magic_prompt = v; ch(); }), "off = the instruction goes in a fixed JSON caption"),
      field("Steps", num(m.steps ?? 12, (v) => { m.steps = v; ch(); }, { min: 4, max: 50 }), "12 is the model's default"),
      field("Snapback", chk("keep every pixel the edit didn't change", m.snapback !== false, (v) => { m.snapback = v; ch(); })),
      field("Panorama width (px)", num(m.panorama_width ?? 2048, (v) => { m.panorama_width = v; ch(); }, { min: 1024, max: 4096, step: 512 }), "height is half; 2048 is quick, 3072 is sharper")));
}
function modelsEditor(models, comfy, onChange, opts = {}) {
  const root = h("div", { class: "col", style: { gap: "12px" } });
  const presets = opts.presets || {};
  const presetBar = h("div", { class: "row" },
    h("b", {}, "Model preset"),
    sel([["", "— apply a saved preset —"], ...Object.keys(presets).map((k) => [k, k])], "", (v) => { if (!v) return; const p = clone(presets[v]); for (const k of Object.keys(p)) models[k] = p[k]; onChange(); draw(); }),
    opts.onSavePreset ? h("button", { class: "sm", onclick: () => opts.onSavePreset(clone(models)) }, "Save these as a preset…") : null);
  function draw() {
    root.innerHTML = "";
    root.append(presetBar,
      h("div", { class: "grid g3" }, ["character", "location", "keyframe"].map((s) => stageEditor(s, models[s], comfy, onChange, opts))),
      h("div", { class: "grid g2" }, ["video_pass1", "video_pass2"].map((s) => stageEditor(s, models[s], comfy, onChange, opts))),
      h("div", { class: "stage" }, h("div", { class: "stage-head" }, h("b", {}, "Qwen turbo LoRA"), h("span", { class: "muted small" }, "used on every image stage when “Turbo LoRA” is on")),
        h("div", { class: "grid g2" }, field("LoRA", modelSel(comfy.loras, models.qwen_turbo_lora?.name, (v) => { models.qwen_turbo_lora = { ...(models.qwen_turbo_lora || {}), name: v }; onChange(); })),
          field("Strength", num(models.qwen_turbo_lora?.strength ?? 1, (v) => { models.qwen_turbo_lora.strength = v; onChange(); }, { step: 0.05 })))),
      models.edit ? editModelsCard(models.edit, comfy, onChange) : null);
  }
  draw();
  return root;
}

// ================================================================================ new film page
route(/^#\/new(?:\/(series))?$/, async (main, kindArg) => {
  const isSeries = kindArg === "series";
  const [d, comfy, library] = await Promise.all([loadDefaults(true), loadComfy(), guidesLibrary(true)]);
  const form = { kind: isSeries ? "series" : "movie", input_kind: "hint", text: "", title: "", notes: "", must_include: [], run_mode: d.run_mode, llm: { planner: d.llm.planner, reviewer: d.llm.reviewer },
    render: Object.assign(clone(d.render), isSeries ? { pace: "slow" } : {}), models: clone(d.models), guides: { film: [], pool: [], pool_all: false }, start: true };
  const profiles = Object.keys(d.llm.profiles);
  const kindSwitch = segmented([["movie", "Movie"], ["series", "Series"]], form.kind, (v) => (location.hash = v === "series" ? "#/new/series" : "#/new"));
  const text = area("", (v) => (form.text = v), { rows: 10, placeholder: isSeries ? "The premise: what the show is about, its main people and places, its tone. The agent writes the series bible (style, cast, places) and paints them once; every episode reuses them." : "A few words — the agent writes the story…" });
  text.addEventListener("input", () => (form.text = text.value));
  const fileInp = h("input", { type: "file", accept: ".txt,.md", onchange: async (e) => { const f = e.target.files[0]; if (!f) return; text.value = form.text = await f.text(); form.input_kind = "story"; kindSeg.replaceWith(kindSeg = mkKind()); } });
  let kindSeg = mkKind();
  function mkKind() { return segmented([["hint", "A hint or idea"], ["story", "A full story"]], form.input_kind, (v) => { form.input_kind = v; text.placeholder = v === "hint" ? "A few words — the agent writes the story…" : "Paste the whole story. # SCENE headings and - beats are welcome but optional."; }); }
  const runModes = [["autonomous", "Autonomous", "Story in, film out. The agent reviews its own keyframes."],
    ["pause_after_keyframes", "Pause after keyframes", "Stops before the long video render so you can check the keyframes."],
    ["pause_after_plan_and_keyframes", "Pause after plan and keyframes", "Two stops: approve the shot list, then the keyframes."]];
  const modeBox = h("div", { class: "grid g3" });
  function drawModes() { modeBox.innerHTML = ""; for (const [v, l, hint] of runModes) modeBox.append(h("div", { class: "card", style: { cursor: "pointer", borderColor: form.run_mode === v ? "var(--accent)" : "" }, onclick: () => { form.run_mode = v; drawModes(); } }, h("b", {}, l), h("div", { class: "small muted" }, hint))); }
  drawModes();
  const sections = h("div", {});
  main.append(
    h("div", { class: "page-head" }, h("h1", {}, isSeries ? "New series" : "New film"), h("div", { class: "grow" }), kindSwitch),
    h("div", { class: "card" }, h("div", { class: "row", style: { marginBottom: "10px" } }, h("h2", { style: { margin: 0 } }, isSeries ? "1 · Premise" : "1 · Story"), h("div", { class: "grow" }), isSeries ? null : kindSeg, h("label", { class: "btn" }, "Load a .txt", h("span", { class: "hidden" }, fileInp))),
      text,
      h("div", { class: "grid g2", style: { marginTop: "10px" } },
        field("Title (optional)", txt("", (v) => (form.title = v), { placeholder: "the agent chooses one if empty" }), isSeries ? "episodes are saved as <Series> – E01 – <Episode>.mp4" : "the film is saved as <Title>.mp4"),
        isSeries ? null : field("Must include (optional)", area("", (v) => (form.must_include = v.split("\n").map((x) => x.trim()).filter(Boolean)), { rows: 3, placeholder: "one per line, in order, e.g.\na long slow kiss, about 10 s\nshe sits astride him, facing him, about 8 s" }), "each line becomes its own scene or beat in the story and the plan; the plan is checked for every one"),
        field(isSeries ? "Series directing notes (optional)" : "Directing notes (optional)", area("", (v) => (form.notes = v), { rows: 2, placeholder: "e.g. only close-ups and 3/4 shots, warm evening light, Tamil dialogue" }), isSeries ? "copied into every episode" : null))),
    isSeries ? h("div", { class: "notice", style: { margin: "0 0 12px" } }, "The settings below are the defaults every new episode copies. The orientation is fixed for the whole series.") : null,
    h("div", { class: "card" }, h("h2", {}, "2 · How the agent runs"), isSeries ? null : modeBox,
      h("div", { class: "grid g3", style: { marginTop: "12px" } },
        field("Planner LLM", sel(profiles.map((p) => [p, `${p} · ${d.llm.profiles[p].model}`]), form.llm.planner, (v) => (form.llm.planner = v))),
        field("Keyframe reviewer (vision)", sel([["", "No review"], ...profiles.filter((p) => d.llm.profiles[p].vision).map((p) => [p, `${p} · ${d.llm.profiles[p].model}`])], form.llm.reviewer, (v) => (form.llm.reviewer = v)), "only profiles marked “vision”"),
        field("Change profiles", h("a", { href: "#/settings" }, h("button", { class: "sm" }, "Settings → LLM profiles"))))),
    h("div", { class: "card" }, h("h2", {}, "3 · Guides"), h("p", { class: "muted small" }, "Your own instructions for the writer. Tick a guide for the whole film, or put it in the scene pool and the planner gives it to the scenes it fits (you can change that in the plan)."),
      guidePicker(form.guides, library, () => {})),
    h("div", { class: "card" }, h("h2", {}, "4 · Render options"), renderOptionsForm(form.render, () => {}, { comfy })),
    h("div", { class: "card" }, h("h2", {}, "5 · Models & LoRAs"), h("p", { class: "muted small" }, "Defaults come from Settings. Change any stage for this film only."),
      modelsEditor(form.models, comfy, () => {}, { presets: d.model_presets })),
    sections,
    h("div", { class: "row", style: { marginTop: "18px" } }, h("div", { class: "grow" }),
      h("button", { onclick: () => create(false) }, "Create without starting"),
      h("button", { class: "primary", onclick: () => create(true) }, isSeries ? "Create & write the bible ▶" : "Create & start ▶")));
  async function create(start) {
    form.text = text.value;
    if (!form.text.trim()) { toast(isSeries ? "Write the premise first" : "Write a story or a hint first", "err"); return; }
    const r = await act(() => API.post("/api/projects", { ...form, start }));
    location.hash = `#/p/${r.id}`;
  }
});

// ================================================================================ guides
route(/^#\/guides(?:\/([\w-]+))?$/, async (main, gid) => window.renderGuides(main, gid));

// ================================================================================ project workspace
const STAGES = [["intake", "Story"], ["plan", "Plan"], ["refs", "References"], ["keyframes", "Keyframes"], ["review", "Review"], ["clips", "Clips"], ["fixes", "Fixes"], ["sound", "Sound"], ["film", "Film"]];
route(/^#\/p\/([\w.-]+)(?:\/(\w+))?$/, async (main, pid, tab = "overview") => {
  if (tab === "review") return window.renderReview(main, pid);
  let P = await API.get(`/api/projects/${pid}`);
  const comfy = await loadComfy().catch(() => ({}));
  if (P.kind === "series") return window.renderSeries(main, pid, tab, P, comfy);
  const SI = P.series_info;                                      // an episode: its series
  const seriesKeys = new Set(SI?.keys || []);
  const header = h("div", {}); const body = h("div", {});
  main.append(header, body);
  const isPortrait = () => P.render.orientation === "9:16";
  const fileUrl = (f) => (f ? API.file(pid, f) : "");

  function drawHeader() {
    header.innerHTML = "";
    const st = P.state; const s = st.status;
    const idx = STAGES.findIndex(([k]) => k === st.stage);
    const titleInp = h("input", { value: P.title || P.plan?.title || pid, style: { fontSize: "20px", fontWeight: 600, background: "transparent", border: "1px solid transparent", padding: "2px 6px", width: "auto", minWidth: "min(260px, 100%)", maxWidth: "100%" } });
    titleInp.addEventListener("focus", () => (titleInp.style.borderColor = "var(--line2)"));
    titleInp.addEventListener("blur", () => (titleInp.style.borderColor = "transparent"));
    titleInp.addEventListener("change", async () => { P = await act(() => API.patch(`/api/projects/${pid}`, { title: titleInp.value }), "Title saved — the film file follows it"); drawHeader(); });
    const ctl = h("div", { class: "row" });
    if (["idle", "paused", "error", "cancelled", "done"].includes(s)) ctl.append(h("button", { class: "primary", onclick: () => act(() => API.post(`/api/projects/${pid}/resume`), "Queued") }, s === "idle" && st.stage === "intake" ? "▶ Start" : s === "done" ? "▶ Update film" : "▶ Resume"));
    if (["running", "queued"].includes(s)) ctl.append(h("button", { onclick: () => act(() => API.post(`/api/projects/${pid}/pause`), "Pausing after the current job") }, "❚❚ Pause"), h("button", { class: "danger", onclick: () => act(() => API.post(`/api/projects/${pid}/cancel`), "Cancelled") }, "■ Cancel"));
    if (s === "waiting_approval") {
      const what = !P.approvals.plan && P.run_mode === "pause_after_plan_and_keyframes" && ["plan", "intake"].includes(st.stage) ? "plan" : "keyframes";
      ctl.append(h("button", { class: "primary", onclick: () => act(() => API.post(`/api/projects/${pid}/approve`, { what }), "Approved — continuing") }, what === "plan" ? "✓ Approve plan" : "✓ Approve keyframes & render"));
    }
    if (s !== "refused") ctl.append(h("button", { onclick: () => restartDialog(pid, P, (np) => { P = np; drawHeader(); }) }, "⟲ Restart from…"));
    if (P.film?.file) ctl.append(window.shareButton(pid, P));
    if (P.film?.file) ctl.append(h("a", { href: `#/p/${pid}/review` }, h("button", { class: "primary" }, "▶ Review film")));
    header.append(
      h("div", { class: "page-head" }, SI ? h("a", { href: `#/p/${SI.id}/episodes`, class: "muted" }, `← ${SI.title} · E${String(SI.number).padStart(2, "0")}`) : h("a", { href: "#/", class: "muted" }, "← Projects"), titleInp, statusBadge(st), ratingBadge(P.rating, P.rating_reasons), h("div", { class: "grow" }), ctl),
      h("div", { class: "stepper" }, STAGES.map(([k, l], i) => h("div", { class: s === "done" || i < idx ? "done" : i === idx ? "now" : "" }, s === "done" || i < idx ? "✓" : "", l))),
      st.error ? h("div", { class: "notice err", style: { marginBottom: "12px" } }, st.error) : null,
      s === "refused" ? h("div", { class: "notice err", style: { marginBottom: "12px" } }, "Refused: ", st.message) : null,
      s === "waiting_approval" ? h("div", { class: "notice acc", style: { marginBottom: "12px" } }, st.message, " — look through the ", h("a", { href: `#/p/${pid}/${st.stage === "plan" ? "plan" : "images"}` }, st.stage === "plan" ? "plan" : "keyframes"), ", change anything you like, then approve.") : null,
      st.message && !["waiting_approval", "refused"].includes(s) && !st.error ? h("div", { class: "muted small", style: { marginBottom: "10px" } }, st.message, st.progress ? ` · ${st.progress.done}/${st.progress.total}` : "") : null,
      h("div", { class: "tabs" }, [["overview", "Overview"], ["story", "Story"], ["plan", "Plan"], ["images", "Images"], ["clips", "Clips"], ["sound", "Sound"], ["film", "Film"], ["settings", "Settings"], ["chat", "Director chat"], ["log", "Log"]]
        .map(([k, l]) => h("a", { href: `#/p/${pid}/${k}`, class: k === tab ? "on" : "" }, l, k === "images" && P.impact?.keyframes?.length ? h("span", { class: "badge" }, P.impact.keyframes.length) : k === "sound" && P.impact?.sound?.length ? h("span", { class: "badge" }, P.impact.sound.length) : null))));
  }

  // ---- overview: live panel + summary
  function liveBox() {
    const job = live.job[pid] || P.job;
    const pv = live.preview[pid];
    const screen = h("div", { class: `screen ${isPortrait() ? "portrait" : ""}` }, job ? previewEl(pv) : (P.film?.poster ? h("img", { src: fileUrl(P.film.poster) }) : h("div", { class: "faint" }, "Nothing rendering")),
      job ? h("span", { class: "tag badge acc" }, h("span", { class: "dot run" }), job.pass ? `${job.pass}` : "rendering") : null);
    let pct = 0, eta = "";
    if (job && job.total) { pct = Math.round(100 * (job.step || 0) / job.total); const per = pv?.avg_step_ms; if (per) eta = fmtTime(((job.total - (job.step || 0)) * per) / 1000); else if (job.started && job.step) eta = fmtTime(((Date.now() / 1000 - job.started) / job.step) * (job.total - job.step)); }
    const prog = P.state.progress;
    return h("div", { class: "live" }, screen,
      h("div", { class: "card" }, h("h3", {}, "Now"),
        job ? h("div", { class: "col" }, h("b", {}, job.label), h("div", { class: "bar" }, h("i", { style: { width: pct + "%" } })),
          h("dl", { class: "kv" }, h("dt", {}, "Step"), h("dd", {}, job.step != null ? `${job.step} / ${job.total}` : "starting…"), h("dt", {}, "Pass"), h("dd", {}, job.pass || "–"),
            h("dt", {}, "ETA (this job)"), h("dd", {}, eta || "–"), pv?.sigma != null ? [h("dt", {}, "Sigma"), h("dd", {}, Number(pv.sigma).toFixed(3))] : null,
            prog ? [h("dt", {}, "Stage"), h("dd", {}, `${prog.done} / ${prog.total} done`)] : null))
          : h("div", { class: "muted" }, P.state.status === "done" ? "The film is ready." : P.state.message || "Idle."),
        h("hr", { style: { border: 0, borderTop: "1px solid var(--line)", margin: "14px 0" } }),
        h("dl", { class: "kv" },
          h("dt", {}, "Run mode"), h("dd", {}, P.run_mode.replaceAll("_", " ")),
          h("dt", {}, "Size"), h("dd", {}, `${P.sizes.final.join("×")}${P.render.pass2_enabled ? " (2-pass)" : " (1 pass)"}`),
          h("dt", {}, "Shots"), h("dd", {}, P.plan ? `${P.plan.scenes.reduce((a, s) => a + s.shots.length, 0)} in ${P.plan.scenes.length} scenes` : "not planned yet"),
          h("dt", {}, "To do"), h("dd", {}, P.impact?.plan ? "plan" : `${P.impact?.refs?.length || 0} refs · ${P.impact?.keyframes?.length || 0} keyframes · ${P.impact?.clips?.length || 0} clips${P.impact?.sound?.length ? ` · ${P.impact.sound.length} sounds` : ""}${P.impact?.film ? " · film" : ""}`),
          h("dt", {}, "LLM"), h("dd", {}, `${P.llm.planner} plans${P.llm.reviewer ? `, ${P.llm.reviewer} reviews` : ""}`))));
  }

  const tabs = {
    overview() {
      const box = h("div", {}, liveBox());
      if (P.film?.file) box.append(h("div", { class: "card", style: { marginTop: "14px" } }, h("div", { class: "row" }, h("h3", { style: { margin: 0 } }, "Film"), h("div", { class: "grow" }), h("a", { href: `#/p/${pid}/review` }, h("button", { class: "sm primary" }, "Open the review editor"))),
        h("div", { class: "muted small", style: { margin: "6px 0" } }, P.film.file)));
      const ev = h("div", { class: "log", style: { marginTop: "14px", maxHeight: "220px" } });
      API.get(`/api/projects/${pid}/events?limit=40`).then((list) => { list.reverse().forEach((e) => ev.append(logLine(e))); });
      box.append(h("h3", { style: { marginTop: "18px" } }, "Recent activity"), ev);
      return box;
    },
    story() {
      const t = area(P.story || P.input.text, null, { rows: 22 });
      return h("div", { class: "col" }, h("div", { class: "notice" }, P.story ? "This is the story the plan is made from. After editing it, press “Re-plan” to write a new plan (the old one is kept as a file)." : "The agent hasn't written the story yet; this is your input."),
        t, h("div", { class: "row" }, h("button", { class: "primary", onclick: () => act(() => API.put(`/api/projects/${pid}/story`, { story: t.value }), "Story saved") }, "Save story"),
          h("button", { onclick: async () => { if (await confirmBox("Re-plan", "Write a new plan from the story? Keyframes and clips of shots that change will be made again.", "Re-plan")) act(() => API.post(`/api/projects/${pid}/replan`), "Re-planning"); } }, "Re-plan from the story")),
        h("h3", { style: { marginTop: "14px" } }, "Must include"), (() => { const m = area((P.must_include || []).join("\n"), null, { rows: 3, placeholder: "one per line, in order" }); return h("div", { class: "col" }, h("div", { class: "muted small" }, "Each line must appear as its own scene or beat, in this order, with the screen time it names. Applies the next time the story or plan is written (Re-plan)."), m, h("button", { onclick: () => act(() => API.patch(`/api/projects/${pid}`, { must_include: m.value.split("\n").map((x) => x.trim()).filter(Boolean) }), "Saved") }, "Save")); })(),
        h("h3", { style: { marginTop: "14px" } }, "Directing notes"), (() => { const n = area(P.notes, null, { rows: 3 }); return h("div", { class: "col" }, n, h("button", { onclick: () => act(() => API.patch(`/api/projects/${pid}`, { notes: n.value }), "Notes saved") }, "Save notes")); })());
    },
    plan() { return planEditor(); },
    images() { return imagesTab(); },
    clips() { return clipsTab(); },
    sound() { return renderSoundTab(pid, P, fileUrl); },
    film() {
      if (!P.film?.file) return h("div", { class: "empty" }, "The film isn't assembled yet.");
      const subs = P.film.subtitles;
      return h("div", { class: "col" }, h("video", { src: fileUrl(P.film.file), controls: true, style: { width: "100%", maxHeight: "70vh", background: "#000", borderRadius: "10px" } }),
        h("div", { class: "row" }, h("b", {}, P.film.file), h("div", { class: "grow" }), h("a", { href: fileUrl(P.film.file), download: P.film.file.split("/").pop() }, h("button", {}, "↓ Download")),
          subs ? h("a", { href: fileUrl(subs), download: subs.split("/").pop(), title: "subtitles from the script's lines and the narration, timed to the speech" }, h("button", {}, "↓ Subtitles (.srt)")) : null,
          h("button", { class: "ghost", title: "write the subtitles again from the current plan and sound", onclick: async () => { await act(() => API.post(`/api/projects/${pid}/film/subtitles`), "Subtitles written"); reload(); } }, subs ? "↻ Subtitles" : "Make subtitles"),
          window.shareButton(pid, P),
          h("a", { href: `#/p/${pid}/review` }, h("button", { class: "primary" }, "Review with timeline & comments"))));
    },
    settings() { return projectSettings(); },
    chat() { return chatTab(); },
    log() { const box = h("div", { class: "log", style: { maxHeight: "70vh" } }); API.get(`/api/projects/${pid}/events?limit=500`).then((l) => { l.forEach((e) => box.append(logLine(e))); box.scrollTop = 1e9; });
      cleanup.push(on((m) => { if (m.project === pid && m.kind === "log") { box.append(logLine(m.data)); box.scrollTop = 1e9; } })); return box; },
  };

  // ---- plan editor
  function planEditor() {
    if (!P.plan) return h("div", { class: "empty" }, "No plan yet. ", P.state.status === "idle" ? h("button", { class: "primary", onclick: () => act(() => API.post(`/api/projects/${pid}/start`, { until: "plan" }), "Planning…") }, "Write the plan") : "It appears here as soon as the planner finishes.");
    const plan = clone(P.plan);
    let dirty = false, library = window._guides || null;
    if (!library) guidesLibrary(true).then((l) => { library = l; drawScenes(); });
    if (!window._poseList) API.get("/api/poses").then((r) => { window._poseList = r.poses; drawScenes(); }).catch(() => {});
    const saveBar = h("div", { class: "summary-box hidden" }, h("b", {}, "Unsaved changes"), h("div", { class: "grow" }),
      h("button", { onclick: () => render() }, "Discard"), h("button", { class: "primary", onclick: save }, "Save plan"));
    const mark = () => { dirty = true; saveBar.classList.remove("hidden"); };
    async function save() {
      const imp = await act(() => API.post(`/api/projects/${pid}/impact`, { plan }));
      const msg = `This will make again: ${imp.refs.length} reference images, ${imp.keyframes.length} keyframes, ${imp.clips.length} clips${imp.film ? ", and the film" : ""}.`;
      if (!(await confirmBox("Save the plan?", msg, "Save"))) return;
      P = await act(() => API.put(`/api/projects/${pid}/plan`, { plan }), "Plan saved"); dirty = false; render();
    }
    const chars = plan.characters, locs = plan.locations;
    const lockAttr = (kind, id) => (seriesKeys.has(`${kind}:${id}`) ? { disabled: true, title: "from the series: edit it on the series page" } : {});
    const seriesTag = (kind, id) => (seriesKeys.has(`${kind}:${id}`) ? h("span", { class: "badge acc", style: { marginLeft: "4px" } }, "series") : null);
    const charTable = h("table", { class: "shot-table" }, h("tr", {}, ["Name", "Age · height", "Look (face, hair, marks)", "Body", "Wardrobe", "Voice"].map((t) => h("th", {}, t))),
      chars.map((c) => { const la = lockAttr("character", c.id); return h("tr", {}, h("td", { style: { width: "150px" } }, txt(c.name, (v) => { c.name = v; mark(); }, la), h("div", { class: "faint small mono" }, c.id, seriesTag("character", c.id))),
        h("td", { style: { width: "90px" } }, num(c.age, (v) => { c.age = v; mark(); }, { min: 0, ...la }), num(c.height_cm, (v) => { c.height_cm = v; mark(); }, { min: 50, max: 250, placeholder: "cm", ...la }),
          h("div", { title: "an animal or other non-human character: its picture shows the whole body instead of a face close-up" }, seriesKeys.has(`character:${c.id}`) ? (c.creature ? h("span", { class: "faint small" }, "animal / creature") : null) : chk("animal / creature", !!c.creature, (v) => { c.creature = v; mark(); }))),
        h("td", {}, area(c.description, (v) => { c.description = v; mark(); }, { rows: 3, ...la })),
        h("td", {}, area(c.body || "", (v) => { c.body = v; mark(); }, { rows: 3, placeholder: "build, proportions, posture", ...la })), h("td", {}, area(c.wardrobe, (v) => { c.wardrobe = v; mark(); }, { rows: 3, ...la })),
        h("td", { style: { width: "180px" } }, area(c.voice, (v) => { c.voice = v; mark(); }, { rows: 3, ...la }))); }));
    const locTable = h("table", { class: "shot-table" }, h("tr", {}, ["Name", "Description"].map((t) => h("th", {}, t))),
      locs.map((l) => { const la = lockAttr("location", l.id); return h("tr", {}, h("td", { style: { width: "200px" } }, txt(l.name, (v) => { l.name = v; mark(); }, la), h("div", { class: "faint small mono" }, l.id, seriesTag("location", l.id))), h("td", {}, area(l.description, (v) => { l.description = v; mark(); }, { rows: 2, ...la }))); }));
    plan.props = plan.props || [];
    const propTable = h("table", { class: "shot-table" }, h("tr", {}, ["Name", "Description (shape, size, colour, material)"].map((t) => h("th", {}, t))),
      plan.props.map((x) => h("tr", {}, h("td", { style: { width: "200px" } }, txt(x.name, (v) => { x.name = v; mark(); }), h("div", { class: "faint small mono" }, x.id)), h("td", {}, area(x.description, (v) => { x.description = v; mark(); }, { rows: 2 })))));
    const scenesBox = h("div", {});
    function shotRow(sc, sh, i) {
      sh.overrides = sh.overrides || {};
      const chipBox = h("div", { class: "chips" }, chars.map((c) => h("span", { class: `chip ${sh.characters.includes(c.id) ? "on" : ""}`, onclick: (e) => { const on = sh.characters.includes(c.id); sh.characters = on ? sh.characters.filter((x) => x !== c.id) : [...sh.characters, c.id]; e.target.classList.toggle("on", !on); mark(); } }, c.name)));
      const frames = 5 + 17 * Math.max(1, Math.round((sh.duration_s * 24 - 5) / 17));
      const kf = P.shots[sh.id]?.keyframe;
      return h("tr", {},
        h("td", { style: { width: "120px" } }, h("div", { class: "mono small" }, sh.id),
          kf ? h("img", { src: fileUrl(kf.file), style: { width: "110px", borderRadius: "6px", marginTop: "6px", cursor: "zoom-in" }, onclick: () => lightbox(fileUrl(kf.file)) }) : null,
          h("div", { class: "row", style: { gap: "2px", marginTop: "6px" } },
            h("button", { class: "ghost sm", title: "move up", disabled: i === 0, onclick: () => { [sc.shots[i - 1], sc.shots[i]] = [sc.shots[i], sc.shots[i - 1]]; mark(); drawScenes(); } }, "↑"),
            h("button", { class: "ghost sm", title: "move down", disabled: i === sc.shots.length - 1, onclick: () => { [sc.shots[i + 1], sc.shots[i]] = [sc.shots[i], sc.shots[i + 1]]; mark(); drawScenes(); } }, "↓"),
            h("button", { class: "ghost sm", title: "delete shot", onclick: () => { sc.shots.splice(i, 1); mark(); drawScenes(); } }, "✕"))),
        h("td", { style: { width: "160px" } }, field("Seconds", num(sh.duration_s, (v) => { sh.duration_s = v; mark(); drawScenes(); }, { step: 0.5, min: 1 }), `${frames} frames`),
          field("Characters", chipBox),
          (plan.props || []).length ? field("Props", h("div", { class: "chips" }, plan.props.map((x) => h("span", { class: `chip ${(sh.props || []).includes(x.id) ? "on" : ""}`, onclick: (e) => { const on = (sh.props || []).includes(x.id); sh.props = on ? sh.props.filter((y) => y !== x.id) : [...(sh.props || []), x.id]; e.target.classList.toggle("on", !on); mark(); } }, x.name)))) : null,
          field("Location", sel([["", "scene's"], ...locs.map((l) => [l.id, l.name])], sh.location_id || "", (v) => { sh.location_id = v || null; mark(); })),
          (window._poseList || []).length ? field("Pose", sel([["", "— none —"], ...window._poseList.filter((e) => e.rating !== "adult" || P.rating === "adult").map((e) => [e.id, `${e.title}${e.rating === "adult" ? " (adult)" : ""}`])], sh.pose_id || "", (v) => { sh.pose_id = v; mark(); }), "its picture fixes who is where in the keyframe (people touching)") : null,
          P.render.keyframe_mode === "scene" && i > 0 ? field("Starts as", sel([["keyframe", "new keyframe"], ["continue", "continues previous clip"], ["cut", "cut to new angle"]], sh.start || "keyframe", (v) => { sh.start = v; if (v === "cut" && !sh.camera) sh.camera = { view: "front view", elevation: "eye-level shot", distance: "medium shot" }; mark(); drawScenes(); })) : null,
          P.render.keyframe_mode === "scene" && i > 0 && sh.start === "cut" && sh.camera ? h("div", { class: "col" },
            sel(QMA.views, sh.camera.view, (v) => { sh.camera.view = v; mark(); }), sel(QMA.elevations, sh.camera.elevation, (v) => { sh.camera.elevation = v; mark(); }), sel(QMA.distances, sh.camera.distance, (v) => { sh.camera.distance = v; mark(); })) : null,
          P.render.keyframe_mode === "scene" ? null : chk("continues into next", sh.continuous_with_next, (v) => { sh.continuous_with_next = v; mark(); }),
          h("span", { title: "someone is moved or reacts in a close-up or medium shot: the video prompt writes the reaction as it unfolds, eyes first" }, chk("emotional moment", !!sh.emotional, (v) => { sh.emotional = v; mark(); }))),
        h("td", {}, field("Keyframe prompt (first frame)", area(sh.keyframe_prompt, (v) => { sh.keyframe_prompt = v; mark(); }, { rows: 5 })),
          h("details", {}, h("summary", { class: "small muted" }, `Blocking (${(sh.blocking || []).length})`),
            h("div", { class: "muted small" }, "Per person: character, frame, place, posture, facing, holding_left, holding_right, contact (JSON)"),
            area(JSON.stringify(sh.blocking || [], null, 1), (v) => { try { sh.blocking = JSON.parse(v || "[]"); mark(); } catch (e) { toast("Blocking is not valid JSON", "err"); } }, { rows: 6, class: "mono" })),
          stateSummary(sh, chars)),
        h("td", {}, field("Video prompt (action, camera, dialogue, sound)", area(sh.video_prompt, (v) => { sh.video_prompt = v; mark(); }, { rows: 5 })),
          (sh.blocking_end || []).length || P.render.end_state ? h("details", {}, h("summary", { class: "small muted" }, `End state (${(sh.blocking_end || []).length})`),
            h("div", { class: "muted small" }, "Each person in the LAST frame, same fields as Blocking plus visible / face_visible (JSON). The next shot starts from here."),
            area(JSON.stringify(sh.blocking_end || [], null, 1), (v) => { try { sh.blocking_end = JSON.parse(v || "[]"); mark(); } catch (e) { toast("End state is not valid JSON", "err"); } }, { rows: 6, class: "mono" }),
            field("End keyframe prompt (last frame, for a face revealed mid-shot)", area(sh.end_keyframe_prompt || "", (v) => { sh.end_keyframe_prompt = v; mark(); }, { rows: 3 }))) : null,
          h("details", {}, h("summary", { class: "small muted" }, sh.mid_keyframe ? `Middle frame at ${sh.mid_keyframe.at_s}s` : "Middle frame (none)"),
            h("div", { class: "muted small" }, "A painted frame locked at a set second inside the shot. Leave the text empty for none."),
            field("At (seconds)", num(sh.mid_keyframe?.at_s ?? "", (v) => { if (v == null) { sh.mid_keyframe = null; } else { sh.mid_keyframe = { at_s: v, prompt: sh.mid_keyframe?.prompt || "" }; } mark(); }, { step: 0.5, min: 0.3 })),
            field("What that frame shows", area(sh.mid_keyframe?.prompt || "", (v) => { sh.mid_keyframe = v.trim() ? { at_s: sh.mid_keyframe?.at_s ?? Math.round(sh.duration_s / 2), prompt: v } : null; mark(); }, { rows: 3 })))),
        h("td", { style: { width: "170px" } },
          field("Mode", sel([["", "project's"], "i2va", "fl2va", "ref2va", "t2va"], sh.overrides.mode || "", (v) => { sh.overrides.mode = v || null; mark(); })),
          field("Pass 2", sel([["", "project's"], ["on", "on"], ["off", "off"]], sh.overrides.pass2_enabled == null ? "" : sh.overrides.pass2_enabled ? "on" : "off", (v) => { sh.overrides.pass2_enabled = v === "" ? null : v === "on"; mark(); })),
          field("Seed", num(sh.overrides.seed, (v) => { sh.overrides.seed = v; mark(); }, { placeholder: "auto" })),
          field("Painted last frame", sel([["", "project's"], ["on", "always"], ["off", "never"]], sh.overrides.end_frame == null ? "" : sh.overrides.end_frame ? "on" : "off", (v) => { sh.overrides.end_frame = v === "" ? null : v === "on"; mark(); }), "never: the clip finds its own ending (use it when the painted last frame keeps getting the clothes wrong)"),
          h("button", { class: "sm", style: { marginTop: "6px" }, onclick: () => shotModels(sh, mark) }, "Models for this shot…",
            (sh.overrides.keyframe_models || sh.overrides.video_pass1_models || sh.overrides.video_pass2_models) ? " ●" : "")));
    }
    function drawScenes() {
      scenesBox.innerHTML = "";
      plan.scenes.forEach((sc) => {
        const total = sc.shots.reduce((a, s) => a + (5 + 17 * Math.max(1, Math.round((s.duration_s * 24 - 5) / 17))) / 24, 0);
        scenesBox.append(h("div", { class: "scene-head" }, h("h2", { style: { margin: 0 } }, sc.title || sc.id), h("span", { class: "badge" }, sc.id), h("span", { class: "muted small" }, `${sc.shots.length} shots · ${total.toFixed(1)}s`),
          h("div", { class: "grow" }), field("", sel([["", "no location"], ...locs.map((l) => [l.id, l.name])], sc.location_id || "", (v) => { sc.location_id = v || null; mark(); })),
          h("button", { class: "sm", onclick: () => { const n = sc.shots.length + 1; sc.shots.push({ id: `${sc.id}_${String(n).padStart(2, "0")}${sc.shots.some((s) => s.id === `${sc.id}_${String(n).padStart(2, "0")}`) ? "b" : ""}`, duration_s: P.render.shot_length_s, characters: [], location_id: null, keyframe_prompt: "", video_prompt: "", continuous_with_next: false, overrides: {} }); mark(); drawScenes(); } }, "＋ Shot")),
          h("div", { class: "muted small", style: { marginBottom: "6px" } }, sc.summary),
          library ? sceneGuideChips(sc, library, mark) : null,
          h("table", { class: "shot-table" }, h("tr", {}, ["Shot", "Timing & cast", "Keyframe", "Video", "Overrides"].map((t) => h("th", {}, t))), sc.shots.map((sh, i) => shotRow(sc, sh, i))));
      });
    }
    drawScenes();
    return h("div", {},
      h("div", { class: "card" }, h("div", { class: "grid g3" }, field("Title", txt(plan.title, (v) => { plan.title = v; mark(); })), field("Logline", txt(plan.logline, (v) => { plan.logline = v; mark(); })), field("Visual style (every image and clip)", area(plan.style, (v) => { plan.style = v; mark(); }, { rows: 2 })))),
      (P.continuity_warnings || []).length ? h("div", { class: "notice warn" }, h("b", {}, "Continuity: "), (P.continuity_warnings || []).join(" · ")) : null,
      h("div", { class: "card" }, h("h3", {}, "Characters"), h("div", { class: "muted small", style: { marginBottom: "6px" } }, "Ages set the film's rating: all-ages unless every character is 18 or over.", SI ? h("span", {}, " Characters and places marked “series” are edited on the ", h("a", { href: `#/p/${SI.id}/cast` }, "series page"), ".") : null), charTable),
      h("div", { class: "card" }, h("h3", {}, "Locations"), locTable),
      plan.props.length ? h("div", { class: "card" }, h("h3", {}, "Props"), h("div", { class: "muted small" }, "Objects that matter; each has a picture, given to the keyframes and the video model of every shot that lists it."), propTable) : null,
      scenesBox, saveBar);
  }
  function shotModels(sh, mark) {
    const ov = sh.overrides;
    const box = h("div", { class: "col" });
    const mk = (key, stage, title) => {
      const cur = ov[key] || { unet: null, loras: null };
      const use = chk(`Override ${title}`, !!ov[key], (v) => { ov[key] = v ? { unet: P.models[stage].unet, loras: clone(P.models[stage].loras || []) } : null; draw(); });
      const inner = ov[key] ? h("div", { class: "grid g2" }, field("Model", modelSel(comfy.unets, ov[key].unet, (v) => (ov[key].unet = v))),
        h("div", {}, h("div", { class: "small muted" }, "LoRAs"), loraStack(ov[key].loras = ov[key].loras || [], comfy, STAGE_INFO[stage][1], () => {}, P.rating))) : null;
      return h("div", { class: "stage" }, use, inner);
    };
    function draw() { box.innerHTML = ""; box.append(mk("keyframe_models", "keyframe", "keyframe model"), mk("video_pass1_models", "video_pass1", "video pass 1"), mk("video_pass2_models", "video_pass2", "video pass 2")); }
    draw();
    modal(`Models for shot ${sh.id}`, box, [["Done", () => { mark(); }, "primary"]], true);
  }

  // ---- images (refs + keyframes)
  const editing = (target) => (P.edits_pending || []).some((e) => e.target === target);
  function editBtn(target, e, title, kind, characters) {
    if (!e) return null;
    return h("button", { class: "sm", title: "paint an area and say what it should become, change the camera angle, zoom", onclick: () => openImageEditor({ pid, target, src: fileUrl(e.file), title, kind, characters, onDone: reload }) }, "✎ Edit");
  }
  function candStrip(e, pick) {
    return e?.candidates?.length > 1 ? h("div", { class: "cands" }, e.candidates.map((c, i) => h("img", { src: fileUrl(c), class: c === e.file ? "on" : "", title: `${(e.edits || []).some((x) => c.includes("-edit-" + x.id)) ? "edited" : "candidate"} ${i + 1}`, onclick: () => act(() => pick(i), "Picked").then((r) => { P = r; render(); }) }))) : null;
  }
  const poseUrl = (e) => `/api/poses/${e.id}/image?t=${e.sig || 0}${API.token ? "&token=" + encodeURIComponent(API.token) : ""}`;
  function poseOf(sh) {      // what this keyframe is arranged by: the user's upload, else the library pose
    const up = P.shots[sh.id]?.pose;
    if (up) return { title: "your pose picture", src: fileUrl(up.file), note: "uploaded for this shot" };
    if (!sh.pose_id) return null;
    const e = (window._poseList || []).find((x) => x.id === sh.pose_id);
    if (!e) return { title: sh.pose_id, src: "", note: "loading…" };
    const barred = e.rating === "adult" && P.rating !== "adult";
    return { title: e.title, src: e.has_image && !barred ? poseUrl(e) : "", note: barred ? "adult pose: not used, this film is not adult" : (e.has_image ? "from the pose library" : "picture not made yet (drawn when the keyframe is made)"), adult: e.rating === "adult" };
  }
  function imagesTab() {
    if (!P.plan) return h("div", { class: "empty" }, "Images appear after planning.");
    if (Date.now() - (window._poseAt || 0) > 5000) { window._poseAt = Date.now(); API.get("/api/poses").then((r) => { const had = !!window._poseList; window._poseList = r.poses; if (!had) render(); }).catch(() => {}); }
    const wrap = h("div", {});
    const refsGrid = h("div", { class: "media-grid" });
    const twoViews = Number(P.render.location_views || 1) >= 2;
    const items = [...P.plan.characters.map((c) => ["character", c.id, c.name, `${c.age ?? "?"} y · ${c.description}`]), ...P.plan.locations.flatMap((l) => [["location", l.id, l.name, l.description], ...(twoViews ? [["location", `${l.id}~rev`, `${l.name} · other side`, "the same place from the opposite side, for reverse shots (made from the picture before it)"]] : [])]), ...(P.plan.props || []).map((x) => ["prop", x.id, x.name, x.description])];
    for (const [kind, id, name, desc] of items) {
      const key = `${kind}:${id}`, e = P.refs[key];
      const stale = P.impact?.refs?.includes(key);
      refsGrid.append(h("div", { class: "media" },
        h("div", { class: `pic ${kind === "character" || kind === "prop" ? "sq" : (isPortrait() ? "portrait" : "")}`, onclick: () => e && lightbox(fileUrl(e.file)) }, e ? h("img", { src: fileUrl(e.file), loading: "lazy" }) : h("span", { class: "faint" }, "not made yet"),
          h("div", { class: "over" }, h("span", { class: "badge" }, kind), e?.series ? h("span", { class: "badge acc" }, "series") : e?.user ? h("span", { class: "badge info" }, "uploaded") : null, e?.edits?.length ? h("span", { class: "badge acc" }, "edited") : null, editing(key) ? h("span", { class: "badge warn" }, "editing…") : null, stale ? h("span", { class: "badge warn" }, e ? "will be redone" : "to do") : null)),
        h("div", { class: "info" }, h("b", {}, name), h("div", { class: "muted clamp" }, desc), candStrip(e, (i) => API.post(`/api/projects/${pid}/refs/${encodeURIComponent(key)}/pick`, { index: i })),
          kind === "character" ? voiceBox({ pid, P, cid: id, name, onDone: (r) => { P = r; render(); } }) : null),
        h("div", { class: "actions" }, e?.series ? h("a", { href: `#/p/${SI?.id}/cast` }, h("button", { class: "sm" }, "Change on the series page")) : [
          editBtn(key, e, name, kind),
          h("button", { class: "sm", onclick: () => regenDialog(`Regenerate ${name}`, kind, (models) => API.post(`/api/projects/${pid}/refs/${encodeURIComponent(key)}/regenerate`, { models })) }, "↻ Regenerate"),
          uploadBtn(`/api/projects/${pid}/refs/${encodeURIComponent(key)}/upload`, "↑ Use my image")])));
    }
    const kfGrid = h("div", { class: "media-grid" });
    for (const sc of P.plan.scenes) for (const sh of sc.shots) {
      const st = P.shots[sh.id] || {}; const kf = st.keyframe; const rv = kf?.review;
      const sceneMode = P.render.keyframe_mode === "scene", start = sc.shots[0].id === sh.id ? "keyframe" : (sh.start || "keyframe");
      if (sceneMode && (start === "continue" || (start === "cut" && !kf))) continue;     // those start from the previous clip
      const stale = P.impact?.keyframes?.includes(sh.id);
      const cands = candStrip(kf, (i) => API.post(`/api/projects/${pid}/shots/${sh.id}/keyframe/pick`, { index: i }));
      kfGrid.append(h("div", { class: "media" },
        h("div", { class: `pic ${isPortrait() ? "portrait" : ""}`, onclick: () => kf && lightbox(fileUrl(kf.file)) }, kf ? h("img", { src: fileUrl(kf.file), loading: "lazy" }) : h("span", { class: "faint" }, "not made yet"),
          h("div", { class: "over" }, h("span", { class: "badge" }, sh.id), kf?.pinned ? h("span", { class: "badge ok" }, "approved") : null, kf?.user ? h("span", { class: "badge info" }, "uploaded") : null, kf?.edits?.length ? h("span", { class: "badge acc" }, "edited") : null, editing(`keyframe:${sh.id}`) ? h("span", { class: "badge warn" }, "editing…") : null, kf?.derived ? h("span", { class: "badge acc", title: "the previous clip's last frame from a new camera angle" }, "from previous clip") : null,
            rv ? h("span", { class: `badge ${rv.passed ? "ok" : "warn"}`, title: (rv.problems || []).join("\n") }, `review ${rv.score}/10`) : null, stale ? h("span", { class: "badge warn" }, kf ? "will be redone" : "to do") : null)),
        h("div", { class: "info" }, cands, (() => { const po = poseOf(sh); return po ? h("div", { class: "row", style: { gap: "8px", alignItems: "center" } },
          po.src ? h("img", { src: po.src, title: "pose reference: click to enlarge", style: { height: "44px", borderRadius: "4px", cursor: "zoom-in", background: "#fff" }, onclick: () => lightbox(po.src) }) : h("span", { class: "faint", style: { fontSize: "11px", border: "1px dashed var(--line2)", borderRadius: "4px", padding: "6px" } }, "no picture"),
          h("div", { class: "small" }, h("b", {}, "Pose: "), po.title, h("div", { class: "muted" }, po.note))) : null; })(),
        h("div", { class: "clamp" }, sh.keyframe_prompt), rv && !rv.passed && rv.problems?.length ? h("div", { class: "small", style: { color: "var(--warn)" } }, rv.problems.join("; ")) : null),
        h("div", { class: "actions" },
          kf ? h("button", { class: "sm", onclick: () => act(() => API.post(`/api/projects/${pid}/shots/${sh.id}/keyframe/approve`, { pinned: !kf.pinned })).then(reload) }, kf.pinned ? "Unapprove" : "✓ Approve") : null,
          editBtn(`keyframe:${sh.id}`, kf, sh.id, "keyframe", sh.characters.map((c) => ({ id: c, name: P.plan.characters.find((x) => x.id === c)?.name || c }))),
          kf?.derived ? null : h("button", { class: "sm", onclick: () => kfRegen(sh) }, "↻ Regenerate…"),
          uploadBtn(`/api/projects/${pid}/shots/${sh.id}/keyframe/upload`, "↑ Upload"),
          P.shots[sh.id]?.pose ? h("span", { class: "row" }, h("img", { src: fileUrl(P.shots[sh.id].pose.file), title: "pose reference", style: { height: "28px", borderRadius: "4px" } }),
            h("button", { class: "sm ghost", title: "stop using the pose picture (the file stays)", onclick: () => act(() => API.post(`/api/projects/${pid}/shots/${sh.id}/pose/remove`, {})).then(reload) }, "✕ pose"))
            : uploadBtn(`/api/projects/${pid}/shots/${sh.id}/pose/upload`, "↑ Pose ref"))));
      for (const [suffix, what, tip] of [["~mid", sh.mid_keyframe ? `frame at ${sh.mid_keyframe.at_s}s` : "middle frame", "a painted frame locked at this moment inside the clip"], ["~end", "last frame", "the face comes into view during this shot, so its last frame is painted too and the clip runs from the first frame to this one"]]) {
      const eid = `${sh.id}${suffix}`, ek = P.shots[eid]?.keyframe, erv = ek?.review;
      if (ek || P.impact?.keyframes?.includes(eid)) kfGrid.append(h("div", { class: "media" },   // a face revealed mid-shot: its painted last frame
        h("div", { class: `pic ${isPortrait() ? "portrait" : ""}`, onclick: () => ek && lightbox(fileUrl(ek.file)) }, ek ? h("img", { src: fileUrl(ek.file), loading: "lazy" }) : h("span", { class: "faint" }, "not made yet"),
          h("div", { class: "over" }, h("span", { class: "badge" }, sh.id), h("span", { class: "badge acc", title: tip }, what), ek?.pinned ? h("span", { class: "badge ok" }, "approved") : null, ek?.user ? h("span", { class: "badge info" }, "uploaded") : null, editing(`keyframe:${eid}`) ? h("span", { class: "badge warn" }, "editing…") : null,
            erv ? h("span", { class: `badge ${erv.passed ? "ok" : "warn"}`, title: (erv.problems || []).join("\n") }, `review ${erv.score}/10`) : null, P.impact?.keyframes?.includes(eid) ? h("span", { class: "badge warn" }, ek ? "will be redone" : "to do") : null)),
        h("div", { class: "info" }, candStrip(ek, (i) => API.post(`/api/projects/${pid}/shots/${eid}/keyframe/pick`, { index: i })), h("div", { class: "clamp" }, suffix === "~mid" ? sh.mid_keyframe?.prompt : (sh.end_keyframe_prompt || `Last frame, after: ${sh.video_prompt}`))),
        h("div", { class: "actions" },
          ek ? h("button", { class: "sm", onclick: () => act(() => API.post(`/api/projects/${pid}/shots/${eid}/keyframe/approve`, { pinned: !ek.pinned })).then(reload) }, ek.pinned ? "Unapprove" : "✓ Approve") : null,
          editBtn(`keyframe:${eid}`, ek, `${sh.id} ${what}`, "keyframe", sh.characters.map((c) => ({ id: c, name: P.plan.characters.find((x) => x.id === c)?.name || c }))),
          h("button", { class: "sm", onclick: () => act(() => API.post(`/api/projects/${pid}/shots/${eid}/keyframe/regenerate`, { new_seed: true }), "Queued") }, "↻ Regenerate"),
          uploadBtn(`/api/projects/${pid}/shots/${eid}/keyframe/upload`, "↑ Upload"))));
      }
    }
    const pendingKf = P.impact?.keyframes?.length || 0, pendingRefs = P.impact?.refs?.length || 0;
    wrap.append(
      (pendingKf || pendingRefs) ? h("div", { class: "notice warn", style: { marginBottom: "12px" } }, `${pendingRefs} reference images and ${pendingKf} keyframes are waiting to be made. `,
        h("button", { class: "sm primary", onclick: () => act(() => API.post(`/api/projects/${pid}/start`, { until: "keyframes" }), "Queued") }, "Make them now")) : null,
      h("h2", {}, "Reference images"), refsGrid, h("h2", { style: { marginTop: "22px" } }, "Shot keyframes"), kfGrid);
    return wrap;
  }
  function uploadBtn(url, label) {
    const inp = h("input", { type: "file", accept: "image/*", class: "hidden", onchange: async (e) => { const f = e.target.files[0]; if (!f) return; P = await act(() => API.upload(url, f), "Uploaded"); render(); } });
    return h("label", { class: "btn sm" }, label, inp);
  }
  function regenDialog(title, stage, send, extra) {
    const models = { unet: P.models[stage].unet, loras: clone(P.models[stage].loras || []) };
    let custom = false;
    const inner = h("div", { class: "grid g2" }, field("Model", modelSel(comfy.unets, models.unet, (v) => (models.unet = v))), h("div", {}, h("div", { class: "small muted" }, "LoRAs"), loraStack(models.loras, comfy, STAGE_INFO[stage][1], () => {}, P.rating)));
    inner.style.display = "none";
    const body = h("div", { class: "col" }, extra || null, h("p", { class: "muted" }, "A new seed is used. Leave the models as they are, or pick different ones for this one redo (the result is then kept as is)."),
      chk("Use different models for this redo", false, (v) => { custom = v; inner.style.display = v ? "" : "none"; }), inner);
    modal(title, body, [["Regenerate", async () => { await act(() => send(custom ? models : null), "Queued"); }, "primary"]], true);
  }
  function kfRegen(sh) {
    const prompt = area(sh.keyframe_prompt, null, { rows: 5 });
    regenDialog(`Regenerate keyframe ${sh.id}`, "keyframe", (models) => API.post(`/api/projects/${pid}/shots/${sh.id}/keyframe/regenerate`, { models, prompt: prompt.value !== sh.keyframe_prompt ? prompt.value : null }), field("Keyframe prompt", prompt));
  }

  // ---- clips
  function clipsTab() {
    if (!P.plan) return h("div", { class: "empty" }, "Clips appear after planning.");
    const grid = h("div", { class: "media-grid" });
    for (const sc of P.plan.scenes) for (const sh of sc.shots) {
      const c = P.shots[sh.id]?.clip; const stale = P.impact?.clips?.includes(sh.id);
      const pic = h("div", { class: `pic ${isPortrait() ? "portrait" : ""}` });
      if (c) { const v = h("video", { src: fileUrl(c.file), poster: c.poster ? fileUrl(c.poster) : "", preload: "none", controls: true }); pic.append(v); pic.style.cursor = "default"; }
      else pic.append(h("span", { class: "faint" }, "not rendered yet"));
      pic.append(h("div", { class: "over" }, h("span", { class: "badge" }, sh.id), c ? h("span", { class: "badge" }, c.mode) : null, c?.fixes?.length ? h("span", { class: "badge info" }, `${c.fixes.length} fix${c.fixes.length > 1 ? "es" : ""}`) : null, stale ? h("span", { class: "badge warn" }, c ? "will be redone" : "to do") : null));
      grid.append(h("div", { class: "media" }, pic, h("div", { class: "info" }, h("div", { class: "clamp" }, sh.video_prompt)),
        h("div", { class: "actions" }, h("button", { class: "sm", onclick: () => regenDialog(`Render clip ${sh.id} again`, "video_pass1", (models) => API.post(`/api/projects/${pid}/shots/${sh.id}/clip/rerender`, { models: models ? { video_pass1: models } : null })) }, "↻ Render again…"))));
    }
    return grid;
  }

  // ---- per-project settings
  function guidesCard() {
    const conf = clone(P.guides || { film: [], pool: [], pool_all: false });
    const card = h("div", { class: "card" }, h("h2", {}, "Guides"), h("div", { class: "faint small" }, "loading…"));
    const btn = h("button", { class: "primary sm", disabled: true, onclick: async () => { P = await act(() => API.patch(`/api/projects/${pid}`, { guides: conf }), "Guides saved"); btn.disabled = true; } }, "Save guides");
    guidesLibrary(true).then((lib) => {
      card.lastChild.remove();
      card.append(h("p", { class: "muted small" }, P.plan ? "The plan is already written: these apply to the director chat, review fixes and the next re-plan. Scene guides are edited per scene in the Plan tab." : "Used when the agent writes the story and the plan."),
        guidePicker(conf, lib, () => (btn.disabled = false), { rating: P.rating }), h("div", { class: "row", style: { marginTop: "8px" } }, h("div", { class: "grow" }), btn));
    });
    return card;
  }
  function projectSettings() {
    const r = clone(P.render), models = clone(P.models);
    const prev = clone(P.previews), ag = clone(P.agent);
    const box = h("div", {});
    const applyBtn = h("button", { class: "primary", onclick: async () => {
      const imp = await act(() => API.post(`/api/projects/${pid}/impact`, { render: r, models }));
      const msg = `With these settings the next run makes again: ${imp.refs.length} reference images, ${imp.keyframes.length} keyframes, ${imp.clips.length} clips${imp.film ? " and the film" : ""}.\n(Approved, uploaded and one-off results are kept unless their size changes.)`;
      if (!(await confirmBox("Apply settings?", msg, "Apply"))) return;
      P = await act(() => API.patch(`/api/projects/${pid}`, { render: r, models, previews: prev, agent: ag }), "Settings saved"); render(); } }, "Apply…");
    const music = h("label", { class: "btn sm" }, P.render.music_file ? `♪ ${P.render.music_file.split("/").pop()}` : "↑ Upload music", h("input", { type: "file", accept: "audio/*", class: "hidden", onchange: async (e) => { P = await act(() => API.upload(`/api/projects/${pid}/uploads/music`, e.target.files[0]), "Music uploaded"); r.music_file = P.render.music_file; } }));
    box.append(
      h("div", { class: "card" }, h("h2", {}, "Run"), h("div", { class: "grid g3" },
        field("Run mode", sel([["autonomous", "Autonomous"], ["pause_after_keyframes", "Pause after keyframes"], ["pause_after_plan_and_keyframes", "Pause after plan and keyframes"]], P.run_mode, (v) => act(() => API.patch(`/api/projects/${pid}`, { run_mode: v }), "Run mode saved"))),
        field("Keyframe review", chk("the vision LLM checks every keyframe", ag.review_keyframes, (v) => (ag.review_keyframes = v))),
        field("Redo tries", num(ag.max_redo, (v) => (ag.max_redo = v), { min: 0, max: 5 })),
        field("Story check", sel([["off", "Only when I ask (Review page)"], ["after_film", "After every film"]], ag.story_check || "off", (v) => (ag.story_check = v)), "the vision LLM watches the finished film without the plan, says what story it saw and where it stumbled; serious faults become suggested review comments"))),
      guidesCard(),
      h("div", { class: "card" }, h("h2", {}, "Render options"), renderOptionsForm(r, () => {}, { comfy, musicUpload: music })),
      h("div", { class: "card" }, h("h2", {}, "Models & LoRAs"), modelsEditor(models, comfy, () => {}, { rating: P.rating, presets: S.defaults?.model_presets })),
      h("div", { class: "card" }, h("h2", {}, "Live previews"), previewSettings(prev)),
      deleteProjectCard(pid, P.title, 0),
      h("div", { class: "summary-box" }, h("span", { class: "muted" }, "Changes apply to this film only. You'll see what gets redone before anything is applied."), h("div", { class: "grow" }), applyBtn));
    return box;
  }

  // ---- director chat
  function chatTab() {
    const log = h("div", { class: "chat" });
    const key = `chat:${pid}`;
    const input = area(sessionStorage.getItem(key) || "", null, { rows: 2, placeholder: "e.g. make shot s02_03 a close-up and add rain to scene s02" });
    input.addEventListener("input", () => sessionStorage.setItem(key, input.value));
    const opText = (o) => `${o.op} ${o.shot_id || o.scene_id || o.character_id || o.location_id || ""} ${Object.keys(o.fields || {}).join(", ")}`;
    function bubble(it) {
      const status = h("div", {});
      const setStatus = (t, cls) => status.replaceChildren(h("span", { class: "badge " + (cls || "") }, t));
      if (it.status === "pending" && it.ops.length) {
        const running = ["running", "queued"].includes(P.state?.status);
        const apply = (restart) => async () => {
          try { P = await act(() => API.post(`/api/projects/${pid}/chat_apply`, { id: it.id, restart }), restart ? "Applied; work restarted" : "Applied to the plan"); setStatus("applied", "ok"); }
          catch (e) { setStatus("outdated"); }
        };
        status.append(h("div", { class: "row" },
          h("button", { class: "sm primary", onclick: apply(false) }, "Apply"),
          running ? h("button", { class: "sm", title: "stops the current job, applies the change and starts again; finished images and clips that the change doesn't touch are kept", onclick: apply(true) }, "Apply & restart now") : null,
          h("button", { class: "sm ghost", onclick: async () => { await API.post(`/api/projects/${pid}/chat_discard`, { id: it.id }); setStatus("discarded"); } }, "Discard")));
      } else if (it.ops.length) setStatus(it.status, it.status === "applied" ? "ok" : "");
      const imp = it.impact || { keyframes: [], clips: [] };
      return [h("div", { class: "bubble me" }, it.text),
        h("div", { class: "bubble ai" }, h("div", {}, it.summary),
          it.ops.length ? h("div", { class: "ops" }, it.ops.map(opText).join("\n")) : null,
          it.ops.length ? h("div", { class: "small muted", style: { margin: "6px 0" } }, `Redoes ${imp.keyframes.length} keyframes, ${imp.clips.length} clips`) : null,
          status)];
    }
    API.get(`/api/projects/${pid}/chat`).then((r) => { log.replaceChildren(...r.items.flatMap(bubble)); });
    const send = h("button", { class: "primary", onclick: async () => {
      const msg = input.value.trim(); if (!msg) return;
      log.append(h("div", { class: "bubble me" }, msg)); input.value = ""; sessionStorage.removeItem(key); send.disabled = true;
      const wait = h("div", { class: "bubble ai muted" }, "thinking…"); log.append(wait);
      try {
        const r = await API.post(`/api/projects/${pid}/chat`, { message: msg });
        wait.previousSibling.remove(); wait.remove();
        log.append(...bubble(r));
      } catch (e) { wait.textContent = e.message; wait.classList.add("err"); }
      send.disabled = false;
    } }, "Send");
    const clear = h("button", { class: "sm ghost", onclick: async () => { await API.post(`/api/projects/${pid}/chat_clear`, {}); log.replaceChildren(); } }, "Clear history");
    return h("div", { class: "col" }, h("div", { class: "notice" }, "Tell the director what to change in words. The LLM turns it into plan edits; you see them and what they'd redo before anything changes. The history is kept with the project."), log, h("div", { class: "row" }, h("div", { class: "grow" }, input), send), h("div", {}, clear));
  }

  function logLine(e) { return h("div", { class: e.level }, `${new Date(e.t * 1000).toLocaleTimeString()}  ${e.msg}`); }
  async function reload() { P = await API.get(`/api/projects/${pid}`); render(); }
  function render() { drawHeader(); body.innerHTML = ""; body.append((tabs[tab] || tabs.overview)()); }
  render();

  // live updates
  let t;
  cleanup.push(on((m) => {
    if (m.project !== pid) return;
    if (m.kind === "preview" || m.kind === "job" || m.kind === "progress") { if (tab === "overview") { const box = $(".live", body); if (box) box.replaceWith(liveBox()); } return; }
    if (["state", "asset", "plan", "project"].includes(m.kind)) {
      clearTimeout(t); t = setTimeout(async () => {
        P = await API.get(`/api/projects/${pid}`); drawHeader();
        const editing = document.activeElement && body.contains(document.activeElement) && ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName);
        if (!editing && ["overview", "images", "clips", "film"].includes(tab)) { body.innerHTML = ""; body.append(tabs[tab]()); }
      }, 500);
    }
  }));
});
function previewSettings(p) {
  return h("div", { class: "grid g4" },
    field("Live previews", chk("show previews while generating", p.enabled, (v) => (p.enabled = v))),
    field("Max size (px)", num(p.max_resolution, (v) => (p.max_resolution = v), { step: 32 })),
    field("Frames per video preview", num(p.preview_frames, (v) => (p.preview_frames = v), { min: 1, max: 32 }), "1 = still frame, more = moving preview"),
    field("Preview fps", num(p.preview_fps, (v) => (p.preview_fps = v), { min: 1, max: 30 })),
    field("JPEG quality", num(p.jpeg_quality, (v) => (p.jpeg_quality = v), { min: 30, max: 100 })));
}

// ================================================================================ settings page
route(/^#\/settings(?:\/(\w+))?$/, async (main, section = "llm") => {
  let s = await API.get("/api/settings");
  const comfy = await loadComfy().catch(() => ({}));
  const sections = [["llm", "LLM profiles"], ["connections", "Connections"], ["models", "Models & LoRAs"], ["render", "Render defaults"], ["loras", "LoRA library"], ["presets", "Model presets"], ["prompts", "Prompts"], ["agent", "Agent & previews"], ["dashboard", "Dashboard"]];
  const body = h("div", {});
  main.append(h("div", { class: "page-head" }, h("h1", {}, "Settings"), h("div", { class: "grow" }), h("span", { class: "muted small" }, "Saved settings apply to new films; each film keeps its own copy.")),
    h("div", { class: "tabs" }, sections.map(([k, l]) => h("a", { href: `#/settings/${k}`, class: k === section ? "on" : "" }, l))), body);
  const save = async (patch, msg = "Saved") => { s = await act(() => API.put("/api/settings", patch), msg); await loadDefaults(true); return s; };
  const saveBar = (fn) => h("div", { class: "summary-box" }, h("div", { class: "grow" }), h("button", { class: "primary", onclick: fn }, "Save"));

  const views = {
    llm() {
      const profiles = clone(s.llm.profiles);
      const roles = { planner: s.llm.planner, reviewer: s.llm.reviewer };
      const box = h("div", { class: "col", style: { gap: "14px" } });
      function draw() {
        box.innerHTML = "";
        box.append(h("div", { class: "card" }, h("h2", {}, "Roles"), h("div", { class: "grid g2" },
          field("Planner (story, plan, content check, director chat, fix planning)", sel(Object.keys(profiles), roles.planner, (v) => (roles.planner = v))),
          field("Keyframe reviewer (needs vision)", sel([["", "No review"], ...Object.keys(profiles).filter((k) => profiles[k].vision)], roles.reviewer, (v) => (roles.reviewer = v))))));
        for (const [name, p] of Object.entries(profiles)) box.append(profileCard(name, p));
        box.append(h("div", { class: "row" }, h("button", { onclick: () => { let n = "profile", i = 2; while (profiles[n]) n = `profile${i++}`; profiles[n] = { provider: "openai", base_url: "", model: "", api_key_file: "", vision: false, effort: "", max_tokens: 16000, timeout: 900, refusal_fallback: false, fallback: "", _new: true }; draw(); } }, "＋ Add profile"),
          h("div", { class: "grow" }), h("button", { class: "primary", onclick: async () => {
            const out = {}; for (const [n, p] of Object.entries(profiles)) { const q = { ...p }; delete q._new; out[p._name || n] = { ...q, _old_name: n }; delete out[p._name || n]._name; }
            await save({ llm: { profiles: out, profiles_complete: true, planner: roles.planner, reviewer: roles.reviewer } }); render(); } }, "Save LLM settings")));
      }
      function profileCard(name, p) {
        const status = h("span", { class: "small" });
        const modelList = h("datalist", { id: `ml-${name}` });
        const modelInp = h("input", { value: p.model || "", list: `ml-${name}`, onchange: (e) => (p.model = e.target.value) });
        const keyInp = h("input", { type: "password", placeholder: p.api_key_masked ? `saved: ${p.api_key_masked} — type to replace` : "paste an API key", onchange: (e) => (p.api_key = e.target.value) });
        async function loadModels() {
          status.textContent = "loading models…";
          const r = await API.post("/api/options/llm", { name, _old_name: name, profile: p });
          if (!r.ok) { status.textContent = r.error; status.style.color = "var(--err)"; return; }
          modelList.innerHTML = ""; r.models.forEach((m) => modelList.append(h("option", { value: m.id }, m.status ? `${m.id} (${m.status})` : m.name)));
          status.textContent = `${r.models.length} models`; status.style.color = "var(--ok)";
        }
        return h("div", { class: "card" },
          h("div", { class: "row" }, h("input", { value: p._name || name, style: { width: "180px", fontWeight: 600 }, onchange: (e) => (p._name = e.target.value) }),
            h("span", { class: "badge" }, p.provider === "anthropic" ? "Anthropic API" : p.provider === "claude_code" ? "Claude Code login" : "OpenAI-compatible"),
            roles.planner === name ? h("span", { class: "badge acc" }, "planner") : null, roles.reviewer === name ? h("span", { class: "badge acc" }, "reviewer") : null,
            h("div", { class: "grow" }), status,
            h("button", { class: "sm", onclick: async () => { status.textContent = "testing…"; status.style.color = ""; const r = await API.post("/api/settings/test/llm", { name, _old_name: name, profile: p });
              status.textContent = r.ok ? `✓ ${r.reply} (${r.seconds}s)${r.vision_reply ? ` · vision: ${r.vision_reply}` : ""}` : `✕ ${r.error}`; status.style.color = r.ok ? "var(--ok)" : "var(--err)"; } }, "Test"),
            h("button", { class: "sm danger", onclick: () => { delete profiles[name]; draw(); } }, "Delete")),
          h("div", { class: "grid g3", style: { marginTop: "12px" } },
            field("Provider", sel([["anthropic", "Anthropic (Claude)"], ["claude_code", "Claude Code login (claude CLI, no key)"], ["openai", "OpenAI-compatible (OpenAI, llm-manager, others)"]], p.provider, (v) => { p.provider = v; draw(); })),
            field("Base URL", txt(p.base_url, (v) => (p.base_url = v), { placeholder: p.provider === "anthropic" ? "empty = api.anthropic.com" : "http://127.0.0.1:8600/v1" })),
            field("Model", h("div", { class: "row", style: { flexWrap: "nowrap" } }, modelInp, modelList, h("button", { class: "sm", onclick: loadModels }, "List"))),
            field("API key", h("div", { class: "row", style: { flexWrap: "nowrap" } }, keyInp, p.api_key_masked ? h("button", { class: "sm ghost", onclick: () => { p.api_key_clear = true; keyInp.placeholder = "will be cleared on save"; } }, "Clear") : null), "never shown again after saving"),
            field("…or key file", txt(p.api_key_file, (v) => (p.api_key_file = v), { placeholder: "/etc/llm-manager/api-key" })),
            field("Effort", sel([["", "default"], "low", "medium", "high", "xhigh", "max"], p.effort || "", (v) => (p.effort = v))),
            field("Max output tokens", num(p.max_tokens, (v) => (p.max_tokens = v))),
            field("Timeout (s)", num(p.timeout, (v) => (p.timeout = v)), "local models may wait for the GPU"),
            field("Extra headers", txt(p.headers, (v) => (p.headers = v), { placeholder: "Name: value; Other: value" }), "for gateways that need them"),
            field("Fallback profile", sel([["", "none"], ...Object.keys(profiles).filter((k) => k !== (p._name || name))], p.fallback || "", (v) => (p.fallback = v)),
              "if this profile fails (rate limit, timeout, server error), the fallback tries once and the event log says so"),
            field("Capabilities", h("div", { class: "col" }, chk("Vision (can review images)", p.vision, (v) => (p.vision = v)),
              p.provider === "anthropic" ? chk("Refusal fallback (server-side)", p.refusal_fallback, (v) => (p.refusal_fallback = v)) : null))));
      }
      draw();
      return box;
    },
    connections() {
      const c = clone(s.connections);
      const st1 = h("span", { class: "small" }), st2 = h("span", { class: "small" });
      return h("div", {}, h("div", { class: "card" }, h("div", { class: "grid g2" },
        field("ComfyUI URL", h("div", { class: "row", style: { flexWrap: "nowrap" } }, txt(c.comfy_url, (v) => (c.comfy_url = v)), h("button", { class: "sm", onclick: async () => { const r = await API.post("/api/settings/test/comfy", { url: c.comfy_url }); st1.textContent = r.ok ? "✓ answering" : "✕ not answering (it starts when a render needs it)"; } }, "Test"), st1)),
        field("llm-manager URL", h("div", { class: "row", style: { flexWrap: "nowrap" } }, txt(c.llm_manager_url, (v) => (c.llm_manager_url = v)), h("button", { class: "sm", onclick: async () => { const r = await API.post("/api/settings/test/manager", { url: c.llm_manager_url }); st2.textContent = r.ok ? `✓ ComfyUI ${r.comfyui}` : `✕ ${r.error}`; } }, "Test"), st2)),
        field("GPU lock file", txt(c.gpu_lock_file, (v) => (c.gpu_lock_file = v)), "held for a whole render; add it to llm-manager's media_hold_files"),
        field("Clip timeout (s)", num(c.clip_timeout_s, (v) => (c.clip_timeout_s = v))),
        field("ComfyUI folder", txt(c.comfy_dir || "", (v) => (c.comfy_dir = v)), "its disk is watched; sound engines are used only when their models are already here"))), saveBar(() => save({ connections: c })));
    },
    models() {
      const models = clone(s.models);
      return h("div", {}, h("div", { class: "row", style: { marginBottom: "10px" } }, h("span", { class: "muted small" }, `Model lists from ${comfy.source === "comfyui" ? "ComfyUI" : "the model folders"}${comfy.cached_at ? `, read ${ago(comfy.cached_at)}` : ""}.`),
        h("button", { class: "sm", onclick: async () => { await act(() => loadComfy(true), "Lists refreshed"); render(); } }, "Refresh from ComfyUI")),
        modelsEditor(models, comfy, () => {}, { showClipType: true, presets: s.model_presets, onSavePreset: (m) => savePreset(m) }), saveBar(() => save({ models })));
    },
    render() { const r = clone(s.render); return h("div", {}, renderOptionsForm(r, () => {}, { comfy }), saveBar(() => save({ render: r }))); },
    loras() {
      const lib = clone(s.lora_library || {});
      const list = comfy.loras || [];
      const filter = h("input", { placeholder: "filter…", style: { width: "260px" } });
      const table = h("table", { class: "shot-table" });
      function draw() {
        const q = filter.value.toLowerCase();
        table.innerHTML = "";
        table.append(h("tr", {}, ["LoRA", "Fits", "Trigger words", "Default strength", "Rating", "Notes"].map((t) => h("th", {}, t))));
        for (const n of list.filter((x) => x.toLowerCase().includes(q))) {
          const e = lib[n] = lib[n] || { engine: "any", triggers: "", default_strength: 1, notes: "", rating: "mature" };
          const locked = comfy.lora_ratings?.[n]?.locked;
          table.append(h("tr", {}, h("td", { class: "mono small", style: { maxWidth: "340px", wordBreak: "break-all" } }, n),
            h("td", {}, sel([["any", "any"], ["qwen", "Qwen"], ["h3", "H3"]], e.engine, (v) => (e.engine = v))),
            h("td", {}, txt(e.triggers, (v) => (e.triggers = v), { placeholder: "added to prompts" })),
            h("td", { style: { width: "90px" } }, num(e.default_strength, (v) => (e.default_strength = v), { step: 0.05 })),
            h("td", { style: { width: "150px" } }, locked ? h("span", { class: "badge warn", title: "its name marks it as for unlocked/NSFW output" }, "mature (fixed)") : sel([["mature", "Mature"], ["all_ages", "All ages"]], e.rating, (v) => (e.rating = v))),
            h("td", {}, txt(e.notes, (v) => (e.notes = v)))));
        }
      }
      filter.addEventListener("input", draw); draw();
      return h("div", {}, h("div", { class: "notice", style: { marginBottom: "12px" } }, "All-ages films (any character under 18 or without an age) may only use LoRAs rated “All ages”. Unrated LoRAs count as mature."),
        h("div", { class: "row", style: { marginBottom: "8px" } }, filter, h("span", { class: "muted small" }, `${list.length} LoRAs`)), h("div", { class: "card" }, table), saveBar(() => save({ lora_library: lib })));
    },
    presets() {
      const p = clone(s.model_presets || {});
      const box = h("div", { class: "col" });
      const draw = () => { box.innerHTML = ""; if (!Object.keys(p).length) box.append(h("div", { class: "empty" }, "No presets yet. Save one from Settings → Models & LoRAs.")); for (const [k, m] of Object.entries(p)) box.append(h("div", { class: "card row" }, h("b", {}, k), h("span", { class: "muted small grow" }, `${short(m.keyframe?.unet)} · ${short(m.video_pass1?.unet)} · ${[...(m.keyframe?.loras || []), ...(m.video_pass1?.loras || [])].length} LoRAs`), h("button", { class: "sm danger", onclick: () => { delete p[k]; draw(); } }, "Delete"))); };
      draw();
      return h("div", {}, box, saveBar(() => save({ model_presets: p })));
    },
    prompts() {
      const box = h("div", {});
      API.get("/api/prompts").then((all) => {
        const names = Object.keys(all); let cur = names[0];
        const ta = h("textarea", { rows: 26, class: "mono", style: { fontSize: "12.5px" } });
        const badge = h("span", { class: "badge" });
        const pick = (n) => { cur = n; ta.value = all[n].text; badge.textContent = all[n].custom ? "edited" : "default"; badge.className = `badge ${all[n].custom ? "acc" : ""}`; };
        box.append(h("div", { class: "row", style: { marginBottom: "10px" } }, sel(names, cur, pick), badge, h("div", { class: "grow" }),
          h("button", { onclick: async () => { const r = await act(() => API.post(`/api/prompts/${cur}/reset`), "Back to the default (your copy is kept as .bak)"); all[cur] = r; pick(cur); } }, "Reset to default"),
          h("button", { class: "primary", onclick: async () => { await act(() => API.put(`/api/prompts/${cur}`, { text: ta.value }), "Prompt saved"); all[cur] = { text: ta.value, custom: true }; pick(cur); } }, "Save prompt")),
          h("div", { class: "muted small", style: { marginBottom: "8px" } }, "{{target_length}}, {{shot_length}}, {{max_shot}}, {{pace}}, {{chain}}, {{orientation}}, {{task}} and {{guide}} are filled in by the agent."), ta);
        pick(cur);
      });
      return box;
    },
    agent() {
      const a = clone(s.agent), p = clone(s.previews);
      return h("div", {}, h("div", { class: "card" }, h("h2", {}, "Agent"), h("div", { class: "grid g4" },
        field("Default run mode", sel([["autonomous", "Autonomous"], ["pause_after_keyframes", "Pause after keyframes"], ["pause_after_plan_and_keyframes", "Pause after plan and keyframes"]], a.run_mode, (v) => (a.run_mode = v))),
        field("Keyframe review", chk("vision LLM reviews keyframes", a.review_keyframes, (v) => (a.review_keyframes = v))),
        field("Redo tries per keyframe", num(a.max_redo, (v) => (a.max_redo = v), { min: 0, max: 5 })),
        field("Story check", sel([["off", "Only when asked (Review page)"], ["after_film", "After every film"]], a.story_check || "off", (v) => (a.story_check = v)), "new films: the vision LLM watches the finished film without the plan, then compares; serious faults become suggested review comments"),
        field("Hint length", num(a.hint_words, (v) => (a.hint_words = v)), "inputs shorter than this many words are expanded into a story"))),
        h("div", { class: "card" }, h("h2", {}, "Keep the computer responsive"),
          h("p", { class: "muted small" }, "A ComfyUI job starts only when there is at least this much free disk (on the disks with projects, data and ComfyUI) and available RAM. Otherwise the project pauses with a message and Resume carries on. While a job runs, our job is interrupted if either drops below half of these."),
          h("div", { class: "grid g4" },
            field("Minimum free disk (GB)", num(a.min_free_disk_gb ?? 30, (v) => (a.min_free_disk_gb = v), { min: 5, max: 2000 })),
            field("Minimum available RAM (GB)", num(a.min_free_ram_gb ?? 8, (v) => (a.min_free_ram_gb = v), { min: 2, max: 512 })))),
        h("div", { class: "card" }, h("h2", {}, "Live previews"), previewSettings(p)), saveBar(() => save({ agent: a, previews: p })));
    },
    dashboard() {
      const d = clone(s.dashboard);
      return h("div", {}, h("div", { class: "card" }, h("div", { class: "grid g3" },
        field("Host", txt(d.host, (v) => (d.host = v)), "127.0.0.1 = this machine only"), field("Port", num(d.port, (v) => (d.port = v))),
        field("Access token", txt(d.token, (v) => (d.token = v), { type: "password" }), "required when the host is not 127.0.0.1")),
        h("p", { class: "muted small" }, "Host and port take effect when the dashboard restarts.")), saveBar(async () => { await save({ dashboard: d }); if (d.token) { API.token = d.token; localStorage.setItem("mmToken", d.token); } }));
    },
  };
  async function savePreset(m) {
    const name = h("input", { placeholder: "e.g. cartoon kids" });
    modal("Save model preset", field("Name", name), [["Save", async () => { const p = { ...(s.model_presets || {}), [name.value.trim()]: m }; await save({ model_presets: p }, "Preset saved"); }, "primary"]]);
  }
  function render() { body.innerHTML = ""; body.append(views[section]()); }
  render();
});

// ================================================================================ boot
(async function boot() {
  connectEvents();
  refreshStatus(); setInterval(refreshStatus, 10000);
  try { await loadDefaults(); } catch (e) { /* token prompt */ }
  render();
})();

// Phones show each table row as a card: give every cell its column's name so the card still says what each field is.
(function labelTableCells() {
  const run = () => document.querySelectorAll("table.shot-table").forEach((t) => {
    const head = t.querySelector("tr");
    if (!head || !head.querySelector("th")) return;
    const names = [...head.children].map((c) => c.textContent.trim());
    t.querySelectorAll("tr").forEach((tr) => {
      if (tr === head) return;
      [...tr.children].forEach((td, i) => { if (td.tagName === "TD" && !td.dataset.label && names[i]) td.dataset.label = names[i]; });
    });
  });
  let queued = false;
  new MutationObserver(() => { if (!queued) { queued = true; requestAnimationFrame(() => { queued = false; run(); }); } })
    .observe(document.getElementById("main"), { childList: true, subtree: true });
})();
