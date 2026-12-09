// Guides: the user's markdown files that steer the LLM while it writes the story, the plan and the shots.
// Loaded before app.js; uses its helpers (h, API, field, txt, area, chk, toast, act, confirmBox) at call time.
"use strict";

const GUIDE_STAGES = [["story", "Story"], ["plan", "Plan"], ["shots", "Shots"], ["chat", "Director chat"], ["fixes", "Review fixes"]];
const GUIDE_TEMPLATE = `# What this guide is for

- One instruction per line works best: what to show, how the camera moves, what is heard.
- Say when it applies (which kind of scene) in the description above; the planner reads it to pick scenes.
`;

async function guidesLibrary(force) {
  if (!window._guides || force) window._guides = await API.get("/api/guides");
  return window._guides;
}

function guideRatingBadge(g) {
  return g.rating === "adult"
    ? h("span", { class: "badge warn", title: g.rating_locked ? "its text has sexual words, so it is always adult" : "rated adult" }, "adult", g.rating_locked ? " 🔒" : "")
    : h("span", { class: "badge ok" }, "all ages");
}

async function importGuides(files) {
  if (!files || !files.length) return [];
  const f = new FormData();
  for (const file of files) f.append("files", file);
  const out = await act(() => API.req("POST", "/api/guides/import", undefined, f), `${files.length} guide${files.length > 1 ? "s" : ""} imported`);
  await guidesLibrary(true);
  return out;
}

// ------------------------------------------------------------------------------------------ the pose library
// Reference pictures of two bodies in a named arrangement. A shot's `pose_id` sends the picture to Qwen so the
// bodies are arranged right. Pictures are made once, the first time a shot needs them, and shared by all films.
async function posesPanel() {
  let data = await API.get("/api/poses");
  const box = h("div", { class: "poses" });
  const img = (e) => API.token ? `/api/poses/${e.id}/image?token=${encodeURIComponent(API.token)}&t=${e.sig || 0}` : `/api/poses/${e.id}/image?t=${e.sig || 0}`;
  function editor(e) {
    const isNew = !e;
    const v = e ? JSON.parse(JSON.stringify(e)) : { id: "", title: "", rating: "all_ages", blocking: "", camera: { view: "front view", elevation: "eye-level shot", distance: "medium shot" } };
    const body = h("div", { class: "col" },
      isNew ? field("Id (lowercase, dashes)", txt(v.id, (x) => (v.id = x.trim()))) : null,
      field("Title", txt(v.title, (x) => (v.title = x))),
      field("Rating", sel([["all_ages", "All ages"], ["adult", "Adult (adult films only)"]], v.rating, (x) => (v.rating = x), e?.rating === "adult" ? { disabled: true } : {})),
      field("Arrangement", area(v.blocking, (x) => (v.blocking = x), { rows: 6 }), "torso direction, each limb, where they touch; both people complete and separate"),
      h("div", { class: "grid g3" }, field("View", sel(data.views, v.camera.view, (x) => (v.camera.view = x))), field("Height", sel(data.elevations, v.camera.elevation, (x) => (v.camera.elevation = x))), field("Distance", sel(data.distances, v.camera.distance, (x) => (v.camera.distance = x)))),
      e ? h("p", { class: "muted small" }, "Changing the arrangement or camera puts the old picture aside; a new one is made the next time a shot uses this pose.") : null);
    modal(isNew ? "New pose" : `Edit pose: ${e.title}`, body, [["Save", async () => {
      await act(() => (isNew ? API.post("/api/poses", v) : API.put(`/api/poses/${e.id}`, v)), "Saved"); await refresh();
    }, "primary"]], true);
  }
  async function refresh() { data = await API.get("/api/poses"); draw(); }
  let host = "", projects = [];
  async function drawMissing(redoIds) {
    if (!projects.length) projects = (await API.get("/api/projects")).filter((p) => p.kind !== "series");
    const pick = sel(projects.map((p) => [p.id, p.title || p.id]), host || projects[0]?.id, (v) => (host = v));
    modal(redoIds ? (redoIds.length ? `Draw ${redoIds.length} pose picture(s) again` : "Draw all pose pictures again") : "Draw the missing pose pictures", h("div", { class: "col" },
      h("p", { class: "muted" }, "Pictures are drawn with the image models of a project (its film is not changed). Use an adult project to draw the adult poses too (they use the adult Qwen LoRA). Each picture is checked by the vision reviewer and drawn again (up to 3 tries) if it has extra limbs or a third figure. The old picture is kept aside. Only one job runs at a time: this waits if a project is rendering."), field("Use the models of", pick)),
      [["Draw", async () => { host = pick.value; const r = await act(() => API.post("/api/poses/make", redoIds ? { project: host, ids: redoIds.length ? redoIds : undefined, redo: true } : { project: host }), "Queued"); if (!r.ids.length) toast("Every pose already has a picture", "ok"); }, "primary"]]);
  }
  function draw() {
    box.replaceChildren(h("div", { class: "page-head", style: { marginTop: "26px" } }, h("h2", {}, "Poses"), h("span", { class: "muted small" }, `${data.poses.length} in the library`), h("div", { class: "grow" }),
      h("button", { onclick: () => drawMissing() }, "Draw missing pictures"), h("button", { onclick: () => drawMissing([]) }, "Redraw all"), h("button", { onclick: () => editor(null) }, "＋ New pose")),
      h("p", { class: "muted small", style: { marginTop: "-6px" } }, "For shots where two people touch. The planner names a pose in the shot; its picture (grey mannequins, no faces) fixes who is where, while faces, bodies and clothes still come from the characters' own pictures. Pictures are drawn once, the first time a shot needs one. Adult poses are used only in adult films."),
      h("div", { class: "media-grid" }, data.poses.map((e) => h("div", { class: "media" },
        h("div", { class: "pic", onclick: () => e.has_image && lightbox(img(e)) }, e.has_image ? h("img", { src: img(e), loading: "lazy" }) : h("span", { class: "faint" }, "not made yet"),
          h("div", { class: "over" }, h("span", { class: `badge ${e.rating === "adult" ? "warn" : "ok"}` }, e.rating === "adult" ? "adult" : "all ages"), e.review ? h("span", { class: `badge ${e.review.passed ? "ok" : "warn"}`, title: (e.review.problems || []).join("\n") }, `review ${e.review.score}/10`) : null)),
        h("div", { class: "info" }, h("b", {}, e.title), h("div", { class: "muted small", style: { fontFamily: "monospace" } }, e.id), h("div", { class: "muted clamp" }, e.blocking)),
        h("div", { class: "actions" }, h("button", { class: "sm", onclick: () => editor(e) }, "Edit"), h("button", { class: "sm", onclick: () => drawMissing([e.id]) }, "↻ Redraw"),
          h("label", { class: "btn sm" }, "↑ Use my picture", h("input", { type: "file", accept: "image/*", class: "hidden", onchange: async (ev) => { const f = ev.target.files[0]; if (!f) return; await act(() => API.upload(`/api/poses/${e.id}/upload`, f), "Uploaded"); await refresh(); } })))))));
  }
  draw();
  return box;
}

// ------------------------------------------------------------------------------------------ the Guides page
window.renderGuides = async function renderGuides(main, gid) {
  let list = await guidesLibrary(true);
  let query = "", ratingFilter = "", stageFilter = "";
  const listBox = h("div", { class: "guide-list" });
  const editor = h("div", { class: "guide-editor" });
  const search = h("input", { type: "search", placeholder: "Search title, description, tags…" });
  search.addEventListener("input", () => { query = search.value.toLowerCase(); drawList(); });
  const picker = h("input", { type: "file", accept: ".md,.markdown,.txt", multiple: true, class: "hidden",
    onchange: async (e) => { const out = await importGuides(e.target.files); list = window._guides; e.target.value = ""; if (out.length) location.hash = `#/guides/${out[0].id}`; else drawList(); } });

  main.append(
    h("div", { class: "page-head" }, h("h1", {}, "Guides"), h("span", { class: "muted small" }, `${list.length} in the library`), h("div", { class: "grow" }),
      h("label", { class: "btn" }, "↑ Import .md files", picker),
      h("button", { class: "primary", onclick: () => (location.hash = "#/guides/new") }, "＋ New guide")),
    h("p", { class: "muted small", style: { marginTop: "-6px" } },
      "A guide is a markdown file of instructions the LLM follows while it writes. Use a guide for the ", h("b", {}, "whole film"),
      ", or put it in a film's ", h("b", {}, "scene pool"), " and the planner gives it to the scenes its description fits. ",
      "Adult guides are used only when every character is 18 or older with a stated age."),
    h("div", { class: "guides-layout" }, h("div", { class: "col" }, search,
      h("div", { class: "row" },
        sel([["", "Any rating"], ["all_ages", "All ages"], ["adult", "Adult"]], "", (v) => { ratingFilter = v; drawList(); }),
        sel([["", "Any stage"], ...GUIDE_STAGES], "", (v) => { stageFilter = v; drawList(); })),
      listBox), editor));

  main.append(await posesPanel());

  // drop .md files anywhere on the page
  main.addEventListener("dragover", (e) => { e.preventDefault(); main.classList.add("dropping"); });
  main.addEventListener("dragleave", () => main.classList.remove("dropping"));
  main.addEventListener("drop", async (e) => { e.preventDefault(); main.classList.remove("dropping"); const out = await importGuides([...e.dataTransfer.files]); list = window._guides; if (out.length) location.hash = `#/guides/${out[0].id}`; });

  function drawList() {
    listBox.innerHTML = "";
    const shown = list.filter((g) => (!ratingFilter || g.rating === ratingFilter) && (!stageFilter || g.stages.includes(stageFilter)) &&
      (!query || `${g.title} ${g.description} ${g.tags.join(" ")} ${g.id}`.toLowerCase().includes(query)));
    if (!shown.length) listBox.append(h("div", { class: "faint small", style: { padding: "14px" } }, list.length ? "No guide matches." : "No guides yet: write one or import .md files."));
    for (const g of shown) {
      listBox.append(h("a", { href: `#/guides/${g.id}`, class: `guide-item ${g.id === gid ? "on" : ""}` },
        h("div", { class: "row" }, h("b", {}, g.title), h("div", { class: "grow" }), guideRatingBadge(g)),
        h("div", { class: "small muted" }, g.description || "(no description — the planner can't tell when to use it)"),
        h("div", { class: "chips", style: { marginTop: "4px" } }, g.tags.map((t) => h("span", { class: "chip" }, t)),
          h("span", { class: "faint small" }, `${g.chars.toLocaleString()} chars · ${ago(g.updated)}`))));
    }
  }
  drawList();

  if (gid === "new") drawEditor({ id: null, title: "", description: "", rating: "all_ages", stages: GUIDE_STAGES.map(([k]) => k), tags: [], body: GUIDE_TEMPLATE });
  else if (gid) drawEditor(await API.get(`/api/guides/${gid}`));
  else editor.append(h("div", { class: "empty" }, "Pick a guide on the left, write a new one, or drop .md files here."));

  function drawEditor(g) {
    const m = { title: g.title, description: g.description, rating: g.rating, stages: [...g.stages], tags: [...g.tags], body: g.body, durations: (g.durations || []).map((d) => ({ ...d })) };
    let dirty = false;
    const status = h("span", { class: "muted small" });
    const mark = () => { dirty = true; status.textContent = "unsaved changes"; };
    const body = h("textarea", { class: "guide-body", spellcheck: true }); body.value = m.body;
    const count = h("span", { class: "faint small" });
    const recount = () => (count.textContent = `${body.value.length.toLocaleString()} characters · about ${Math.round(body.value.length / 4).toLocaleString()} tokens per use`);
    body.addEventListener("input", () => { m.body = body.value; mark(); recount(); }); recount();
    const ratingSeg = segmented([["all_ages", "All ages"], ["adult", "Adult"]], m.rating, (v) => { m.rating = v; mark(); });
    const stageChips = h("div", { class: "chips" });
    const drawStages = () => { stageChips.innerHTML = ""; for (const [k, l] of GUIDE_STAGES) stageChips.append(h("span", { class: `chip ${m.stages.includes(k) ? "on" : ""}`, onclick: () => { m.stages = m.stages.includes(k) ? m.stages.filter((x) => x !== k) : [...m.stages, k]; mark(); drawStages(); } }, l)); };
    drawStages();
    const durBox = h("div", { class: "col" });
    const drawDur = () => {
      durBox.innerHTML = "";
      m.durations.forEach((d, i) => durBox.append(h("div", { class: "row" },
        txt(d.label, (v) => { d.label = v; mark(); }, { placeholder: "technique or beat" }),
        num(d.min_s, (v) => { d.min_s = v; mark(); }, { min: 1, step: 0.5, style: { width: "80px" } }), h("span", { class: "muted" }, "–"),
        num(d.max_s, (v) => { d.max_s = v; mark(); }, { min: 1, step: 0.5, style: { width: "80px" } }), h("span", { class: "muted" }, "s"),
        h("button", { class: "sm ghost", onclick: () => { m.durations.splice(i, 1); mark(); drawDur(); } }, "✕"))));
      durBox.append(h("div", {}, h("button", { class: "sm", onclick: () => { m.durations.push({ label: "", min_s: 4, max_s: 7 }); mark(); drawDur(); } }, "＋ Suggested duration")));
    };
    drawDur();
    async function save() {
      if (!m.title.trim()) { toast("Give the guide a title", "err"); return; }
      if (!m.stages.length) { toast("Pick at least one stage", "err"); return; }
      const saved = await act(() => (g.id ? API.put(`/api/guides/${g.id}`, m) : API.post("/api/guides", m)), "Guide saved");
      dirty = false; await guidesLibrary(true);
      if (!g.id) location.hash = `#/guides/${saved.id}`; else { list = window._guides; drawList(); drawEditor(saved); }
      if (saved.rating_locked && m.rating !== "adult") toast("Its text has sexual words, so it is rated adult", "warn");
    }
    body.addEventListener("keydown", (e) => { if ((e.ctrlKey || e.metaKey) && e.key === "s") { e.preventDefault(); save(); } });
    editor.innerHTML = "";
    editor.append(h("div", { class: "card" },
      h("div", { class: "grid g2" },
        field("Title", txt(m.title, (v) => { m.title = v; mark(); }, { placeholder: "e.g. Foreplay pacing" })),
        field("Tags", txt(m.tags.join(", "), (v) => { m.tags = v.split(",").map((t) => t.trim()).filter(Boolean); mark(); }, { placeholder: "comma separated" }))),
      field("Description — when to use it", txt(m.description, (v) => { m.description = v; mark(); }, { placeholder: "e.g. Intimate scenes between adult partners: build-up before a kiss" }),
        "the planner reads this to decide which scenes get the guide"),
      h("div", { class: "grid g2" },
        field("Rating", ratingSeg, g.rating_locked ? "its text has sexual words, so it is always adult" : "adult guides are used only with an all-adult cast with stated ages"),
        field("Used while writing", stageChips, "the steps of the film this guide is sent to")),
      field("Suggested durations (seconds on screen)", durBox, "the planner sizes shots to these; leave empty for none"),
      field("Guide (markdown)", body), count,
      h("div", { class: "row", style: { marginTop: "12px" } }, status, h("div", { class: "grow" }),
        g.id ? h("a", { href: `/api/guides/${g.id}`, download: `${g.id}.md`, onclick: (e) => { e.preventDefault(); const b = new Blob([`# ${m.title}\n\n${m.body}`], { type: "text/markdown" }); const a = h("a", { href: URL.createObjectURL(b), download: `${g.id}.md` }); a.click(); } }, h("button", {}, "↓ Download")) : null,
        g.id ? h("button", { onclick: async () => { const c = await act(() => API.post(`/api/guides/${g.id}/duplicate`), "Duplicated"); await guidesLibrary(true); location.hash = `#/guides/${c.id}`; } }, "Duplicate") : null,
        g.id ? h("button", { class: "danger", onclick: async () => { if (!(await confirmBox("Archive this guide?", "It moves to data/guides/archive/ and is no longer offered to films. Films that used it stop using it at their next run. Nothing is deleted.", "Archive"))) return; await act(() => API.post(`/api/guides/${g.id}/archive`), "Archived"); await guidesLibrary(true); location.hash = "#/guides"; } }, "Archive") : null,
        h("button", { class: "primary", onclick: save }, g.id ? "Save" : "Create guide"))));
    const leave = (e) => { if (dirty) { e.preventDefault(); e.returnValue = ""; } };
    window.addEventListener("beforeunload", leave);
    cleanup.push(() => window.removeEventListener("beforeunload", leave));
  }
};

// ------------------------------------------------------------------------------------------ choosing guides for a film
// conf = {film: [...ids], pool: [...ids], pool_all: bool}; edited in place, onChange() after each change.
window.guidePicker = function guidePicker(conf, library, onChange, opts = {}) {
  conf.film = conf.film || []; conf.pool = conf.pool || [];
  let query = "";
  const box = h("div", { class: "col" });
  const table = h("div", { class: "guide-pick" });
  const search = h("input", { type: "search", placeholder: "Search guides…", style: { maxWidth: "280px" } });
  search.addEventListener("input", () => { query = search.value.toLowerCase(); draw(); });
  const poolAll = chk("let the planner pick from the whole library", conf.pool_all, (v) => { conf.pool_all = v; onChange(); draw(); });
  const picker = h("input", { type: "file", accept: ".md,.markdown,.txt", multiple: true, class: "hidden",
    onchange: async (e) => { const out = await importGuides(e.target.files); library = window._guides; for (const g of out) if (!conf.film.includes(g.id)) conf.film.push(g.id); onChange(); draw(); } });
  const summary = h("div", { class: "small muted" });
  function draw() {
    table.innerHTML = "";
    table.append(h("div", { class: "gp-row gp-head" }, h("span", {}, "Guide"), h("span", { title: "sent with every step of this film" }, "Whole film"), h("span", { title: "the planner gives it to the scenes it fits" }, "Scene pool")));
    const shown = library.filter((g) => !query || `${g.title} ${g.description} ${g.tags.join(" ")}`.toLowerCase().includes(query));
    if (!library.length) table.append(h("div", { class: "faint small", style: { padding: "10px" } }, "The library is empty. ", h("a", { href: "#/guides/new" }, "Write a guide"), " or import .md files."));
    for (const g of shown) {
      const inFilm = conf.film.includes(g.id), inPool = conf.pool_all || conf.pool.includes(g.id);
      const filmBox = h("input", { type: "checkbox", checked: inFilm, onchange: () => { conf.film = inFilm ? conf.film.filter((x) => x !== g.id) : [...conf.film, g.id]; if (!inFilm) conf.pool = conf.pool.filter((x) => x !== g.id); onChange(); draw(); } });
      const poolBox = h("input", { type: "checkbox", checked: inPool && !inFilm, disabled: conf.pool_all || inFilm, onchange: () => { conf.pool = conf.pool.includes(g.id) ? conf.pool.filter((x) => x !== g.id) : [...conf.pool, g.id]; onChange(); draw(); } });
      table.append(h("div", { class: `gp-row ${inFilm || (inPool && !inFilm) ? "on" : ""}` },
        h("div", {}, h("div", { class: "row" }, h("a", { href: `#/guides/${g.id}`, target: "_blank" }, h("b", {}, g.title)), guideRatingBadge(g)), h("div", { class: "small muted" }, g.description)),
        h("span", {}, filmBox), h("span", {}, poolBox)));
    }
    const adult = library.filter((g) => g.rating === "adult" && (conf.film.includes(g.id) || conf.pool_all || conf.pool.includes(g.id)));
    summary.innerHTML = "";
    summary.append(`${conf.film.length} for the whole film · ${conf.pool_all ? "the whole library" : conf.pool.length} in the scene pool`,
      adult.length ? h("div", { style: { color: "var(--warn)", marginTop: "4px" } }, `Adult guides (${adult.map((g) => g.title).join(", ")}) are used only if every character is 18 or older with a stated age; with a minor in the story the film is refused.`) : null,
      opts.rating === "all_ages" && adult.length ? h("div", { style: { color: "var(--err)" } }, "This film is rated all ages, so its adult guides are not used.") : null);
  }
  draw();
  box.append(h("div", { class: "row" }, search, h("div", { class: "grow" }), poolAll, h("label", { class: "btn sm" }, "↑ Import", picker), h("a", { href: "#/guides", target: "_blank" }, h("button", { class: "sm" }, "Manage guides"))), table, summary);
  return box;
};

// ------------------------------------------------------------------------------------------ guides of one scene (plan editor)
window.sceneGuideChips = function sceneGuideChips(sc, library, onChange) {
  sc.guides = sc.guides || [];
  const box = h("div", { class: "chips scene-guides" });
  const byId = Object.fromEntries(library.map((g) => [g.id, g]));
  function draw() {
    box.innerHTML = "";
    box.append(h("span", { class: "faint small" }, "Guides:"));
    for (const id of sc.guides) {
      const g = byId[id];
      box.append(h("span", { class: `chip on ${g?.rating === "adult" ? "adult" : ""}`, title: g ? g.description : "this guide is no longer in the library" },
        g ? g.title : `${id} (missing)`, h("b", { style: { marginLeft: "6px", cursor: "pointer" }, onclick: () => { sc.guides = sc.guides.filter((x) => x !== id); onChange(); draw(); } }, "×")));
    }
    const left = library.filter((g) => !sc.guides.includes(g.id));
    if (left.length) {
      const s = sel([["", "＋ guide"], ...left.map((g) => [g.id, `${g.title}${g.rating === "adult" ? " (adult)" : ""}`])], "", (v) => { if (v) { sc.guides = [...sc.guides, v]; onChange(); draw(); } });
      s.classList.add("sm"); box.append(s);
    }
  }
  draw();
  return box;
};
