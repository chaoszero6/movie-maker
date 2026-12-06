// The progress dock: a panel fixed at the bottom of every page that says which film is being made, which step it is
// on, how far along it is and what happens next. It minimises to a small pill (remembered). Loaded after app.js.
"use strict";

const DOCK_STAGES = [["intake", "Story", 2], ["plan", "Plan", 6], ["refs", "References", 8], ["keyframes", "Keyframes", 20],
  ["review", "Review", 3], ["clips", "Clips", 46], ["fixes", "Fixes", 4], ["sound", "Sound", 6], ["film", "Film", 5]];
const DOCK_HINT = {
  intake: "The LLM is writing the story.", plan: "The LLM is planning the cast, locations and shots.",
  refs: "Drawing the character sheets and location plates (Qwen Image).", keyframes: "Drawing a start frame for every shot (Qwen Image).",
  review: "The vision LLM is checking the keyframes.", clips: "Animating every shot with sound (MiniMax H3) — the longest step.",
  fixes: "Re-rendering only the frames you flagged in the review.", sound: "Making the sound layers: separated voices, narration, effects.",
  film: "Joining the clips into the film and mixing the sound.",
};
const dock = { pid: null, data: {}, min: localStorage.getItem("mmDockMin") === "1", closed: {} };

function dockPercent(st) {
  if (!st) return 0;
  if (st.status === "done") return 100;
  let before = 0, total = DOCK_STAGES.reduce((a, s) => a + s[2], 0);
  for (const [k, , w] of DOCK_STAGES) {
    if (k === st.stage) { const p = st.progress && st.progress.total ? st.progress.done / st.progress.total : 0; return Math.min(99, Math.round(100 * (before + w * p) / total)); }
    before += w;
  }
  return 0;
}

function dockEta(job, pv) {
  if (!job || !job.total || job.step == null) return "";
  const per = pv && pv.avg_step_ms;
  if (per) return fmtTime(((job.total - job.step) * per) / 1000);
  if (job.started && job.step) return fmtTime(((Date.now() / 1000 - job.started) / job.step) * (job.total - job.step));
  return "";
}

// which project the dock follows: the running one, else the first queued, else one that just needs attention
async function dockPick() {
  const st = S.status || {};
  let pid = st.current || (st.queue || [])[0] || null;
  if (!pid && dock.pid && !dock.closed[dock.pid]) pid = dock.pid;      // keep showing how the last run ended
  if (pid && pid !== dock.pid) dock.data[pid] = null;
  dock.pid = pid;
  if (pid && !dock.data[pid]) {
    try { const p = await API.get(`/api/projects/${pid}`); dock.data[pid] = { title: p.title || p.plan?.title || pid, state: p.state, job: p.job }; } catch { dock.pid = null; }
  }
  dockDraw();
}

function dockDraw() {
  let el = $("#dock");
  if (!el) { el = h("div", { id: "dock" }); document.body.append(el); }
  const pid = dock.pid, d = pid && dock.data[pid];
  if (!d) { el.className = "hidden"; document.body.classList.remove("has-dock"); return; }
  const st = d.state || {};
  const job = live.job[pid] || null;
  const pv = live.preview[pid];
  const pct = dockPercent(st);
  const active = ["running", "queued"].includes(st.status);
  const stageIdx = DOCK_STAGES.findIndex(([k]) => k === st.stage);
  const label = (STATUS[st.status] || [st.status || ""])[0];
  const kind = st.status === "error" || st.status === "refused" ? "err" : st.status === "waiting_approval" ? "acc" : st.status === "paused" ? "warn" : st.status === "done" ? "ok" : "run";
  const queued = (S.status?.queue || []).filter((q) => q !== pid).length;
  const stageName = stageIdx >= 0 ? DOCK_STAGES[stageIdx][1] : "";
  const counter = st.progress && st.progress.total ? `${st.progress.done} / ${st.progress.total}` : "";
  const open = () => (location.hash = `#/p/${pid}`);
  el.innerHTML = "";
  const small = dock.min || location.hash.includes("/review");      // the review editor needs the whole height
  el.className = `dock ${small ? "min" : ""} ${kind}`;
  document.body.classList.toggle("has-dock", !small);
  const toggle = (e) => { e.stopPropagation(); dock.min = !dock.min; localStorage.setItem("mmDockMin", dock.min ? "1" : "0"); dockDraw(); };

  if (small) {
    el.append(h("div", { class: "pill", onclick: (e) => { if (location.hash.includes("/review")) { e.stopPropagation(); location.hash = `#/p/${pid}`; } else toggle(e); }, title: "show the progress panel" },
      active ? h("span", { class: "dot run" }) : h("span", { class: `dot ${kind === "ok" ? "ok" : ""}` }),
      h("b", {}, d.title), h("span", { class: "muted" }, active ? `${stageName}${counter ? " " + counter : ""}` : label),
      h("div", { class: "bar" }, h("i", { style: { width: pct + "%" } })), h("b", {}, `${pct}%`), h("span", { class: "chev" }, "▴")));
    return;
  }
  const steps = h("div", { class: "dock-steps" }, DOCK_STAGES.map(([k, l], i) => h("span", {
    class: st.status === "done" || i < stageIdx ? "done" : i === stageIdx ? (active ? "now" : `now ${kind}`) : "" }, st.status === "done" || i < stageIdx ? "✓ " : "", l)));
  const jobLine = job ? h("div", { class: "dock-job" },
    h("span", {}, job.label || "working"), job.pass ? h("span", { class: "badge acc" }, job.pass) : null,
    job.total ? h("div", { class: "bar thin" }, h("i", { style: { width: Math.round(100 * (job.step || 0) / job.total) + "%" } })) : null,
    h("span", { class: "muted" }, job.total ? `step ${job.step ?? 0} / ${job.total}` : "starting…"),
    dockEta(job, pv) ? h("span", { class: "muted" }, `· about ${dockEta(job, pv)} left for this job`) : null) : null;
  const message = st.error ? h("div", { class: "dock-msg err" }, st.error)
    : st.status === "waiting_approval" ? h("div", { class: "dock-msg acc" }, st.message || "waiting for your approval", " — open the film to look and approve.")
    : st.status === "paused" && st.message ? h("div", { class: "dock-msg warn" }, st.message)
    : h("div", { class: "dock-msg muted" }, active ? (DOCK_HINT[st.stage] || "") + (st.message ? ` Now: ${st.message}.` : "") : st.message || "");
  const thumb = active && pv ? h("div", { class: "dock-thumb", onclick: open }, previewEl(pv)) : null;
  const buttons = h("div", { class: "row" },
    h("button", { class: "sm", onclick: open }, "Open"),
    active ? h("button", { class: "sm", onclick: () => act(() => API.post(`/api/projects/${pid}/pause`), "Pausing after the current job") }, "❚❚ Pause") : null,
    ["paused", "error", "cancelled"].includes(st.status) ? h("button", { class: "sm primary", onclick: () => act(() => API.post(`/api/projects/${pid}/resume`), "Queued") }, "▶ Resume") : null,
    st.status === "waiting_approval" ? h("button", { class: "sm primary", onclick: open }, "Review & approve") : null,
    !active ? h("button", { class: "sm", title: "hide until the next run", onclick: () => { dock.closed[pid] = true; dock.pid = null; dockDraw(); } }, "✕") : null,
    h("button", { class: "sm", title: "minimise", onclick: toggle }, "▾"));
  el.append(h("div", { class: "dock-inner" }, thumb,
    h("div", { class: "dock-main" },
      h("div", { class: "row" }, h("b", { class: "dock-title", onclick: open }, d.title), statusBadge(st),
        h("span", { class: "muted small" }, active ? `${stageName}${counter ? ` · ${counter} done` : ""}` : ""),
        queued ? h("span", { class: "badge" }, `+${queued} waiting`) : null, h("div", { class: "grow" }),
        h("b", { class: "dock-pct" }, `${pct}%`), buttons),
      h("div", { class: "bar dock-overall" }, h("i", { style: { width: pct + "%" } })),
      steps, jobLine, message)));
}

on((m) => {
  if (!m.project) return;
  if (m.kind === "state" && m.data.state) {
    dock.closed[m.project] = false;
    if (dock.data[m.project]) dock.data[m.project].state = m.data.state;
    if (m.project !== dock.pid) { dockPick(); return; }
  }
  if (m.project === dock.pid && ["state", "job", "progress", "preview"].includes(m.kind)) dockDraw();
});
setInterval(() => { if (dock.pid && dock.data[dock.pid]) dockDraw(); }, 5000);   // keeps the ETA moving
window.addEventListener("hashchange", () => dockDraw());
window.dockPick = dockPick;
