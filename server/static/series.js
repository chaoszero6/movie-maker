// Series workspace: the series bible (style, cast, places and their pictures), the episodes, and the defaults new
// episodes copy. Loaded before app.js; uses its helpers at call time.
"use strict";

window.renderSeries = async function renderSeries(main, pid, tab, P, comfy) {
  const header = h("div", {}); const body = h("div", {});
  main.append(header, body);
  const fileUrl = (f) => (f ? API.file(pid, f) : "");
  const isPortrait = () => P.render.orientation === "9:16";
  if (!["overview", "cast", "episodes", "defaults", "log"].includes(tab)) tab = "overview";

  async function reload() { P = await API.get(`/api/projects/${pid}`); draw(); }

  function drawHeader() {
    header.innerHTML = "";
    const st = P.state, s = st.status;
    const titleInp = h("input", { value: P.title || P.bible?.title || pid, style: { fontSize: "20px", fontWeight: 600, background: "transparent", border: "1px solid transparent", padding: "2px 6px", width: "auto", minWidth: "min(260px, 100%)", maxWidth: "100%" } });
    titleInp.addEventListener("focus", () => (titleInp.style.borderColor = "var(--line2)"));
    titleInp.addEventListener("blur", () => (titleInp.style.borderColor = "transparent"));
    titleInp.addEventListener("change", async () => { P = await act(() => API.patch(`/api/projects/${pid}`, { title: titleInp.value }), "Title saved"); drawHeader(); });
    const ctl = h("div", { class: "row" });
    const todo = P.impact?.refs?.length || 0;
    if (["idle", "paused", "error", "cancelled", "done"].includes(s) && (!P.bible || todo || s !== "done"))
      ctl.append(h("button", { class: "primary", onclick: () => act(() => API.post(`/api/projects/${pid}/resume`), "Queued") }, !P.bible ? "▶ Write the series bible" : todo ? `▶ Make ${todo} picture${todo > 1 ? "s" : ""}` : "▶ Resume"));
    if (["running", "queued"].includes(s)) ctl.append(h("button", { onclick: () => act(() => API.post(`/api/projects/${pid}/pause`), "Pausing after the current job") }, "❚❚ Pause"), h("button", { class: "danger", onclick: () => act(() => API.post(`/api/projects/${pid}/cancel`), "Cancelled") }, "■ Cancel"));
    if (P.episode_list.some((e) => e.film)) ctl.append(window.shareButton(pid, P));
    if (P.bible && s !== "refused") ctl.append(h("a", { href: `#/p/${pid}/episodes` }, h("button", { class: s === "done" ? "primary" : "" }, "＋ New episode")));
    header.append(
      h("div", { class: "page-head" }, h("a", { href: "#/", class: "muted" }, "← Projects"), titleInp, h("span", { class: "badge acc" }, "Series"), statusBadge(st), ratingBadge(P.rating, P.rating_reasons), h("div", { class: "grow" }), ctl),
      st.error ? h("div", { class: "notice err", style: { marginBottom: "12px" } }, st.error) : null,
      s === "refused" ? h("div", { class: "notice err", style: { marginBottom: "12px" } }, "Refused: ", st.message) : null,
      st.message && s !== "refused" && !st.error ? h("div", { class: "muted small", style: { marginBottom: "10px" } }, st.message, st.progress ? ` · ${st.progress.done}/${st.progress.total}` : "") : null,
      h("div", { class: "tabs" }, [["overview", "Overview"], ["cast", "Cast & places"], ["episodes", `Episodes (${P.episode_list.length})`], ["defaults", "Defaults"], ["log", "Log"]]
        .map(([k, l]) => h("a", { href: `#/p/${pid}/${k}`, class: k === tab ? "on" : "" }, l, k === "cast" && todo ? h("span", { class: "badge" }, todo) : null))));
  }

  function logLine(e) { return h("div", { class: e.level }, `${new Date(e.t * 1000).toLocaleTimeString()}  ${e.msg}`); }

  const tabs = {
    overview() {
      const job = live.job[pid] || P.job;
      const notes = area(P.notes, null, { rows: 3 });
      const ev = h("div", { class: "log", style: { marginTop: "8px", maxHeight: "220px" } });
      API.get(`/api/projects/${pid}/events?limit=40`).then((list) => { list.reverse().forEach((e) => ev.append(logLine(e))); });
      const b = P.bible;
      return h("div", {},
        job ? h("div", { class: "notice acc", style: { marginBottom: "12px" } }, h("span", { class: "dot run" }), ` ${job.label}`, job.total ? ` · step ${job.step ?? 0}/${job.total}` : "") : null,
        h("div", { class: "grid g2" },
          h("div", { class: "card" }, h("h3", {}, "Premise"), h("div", { style: { whiteSpace: "pre-wrap" } }, P.input.text),
            b ? h("dl", { class: "kv", style: { marginTop: "12px" } }, h("dt", {}, "Logline"), h("dd", {}, b.logline || "–"), h("dt", {}, "Style"), h("dd", {}, b.style || "–"),
              h("dt", {}, "Cast"), h("dd", {}, b.characters.map((c) => `${c.name} (${c.age ?? "?"})`).join(", ") || "–"),
              h("dt", {}, "Places"), h("dd", {}, b.locations.map((l) => l.name).join(", ") || "–")) : h("p", { class: "muted" }, "The series bible isn't written yet. Press “Write the series bible”.")),
          h("div", { class: "card" }, h("h3", {}, "Series directing notes"), h("p", { class: "muted small" }, "Copied into every new episode's notes, ahead of the episode's own."), notes,
            h("div", { class: "row", style: { marginTop: "8px" } }, h("button", { onclick: () => act(() => API.patch(`/api/projects/${pid}`, { notes: notes.value }), "Notes saved") }, "Save notes"), h("div", { class: "grow" }),
              P.bible ? h("button", { onclick: async () => { if (await confirmBox("Write the bible again?", "The LLM writes a new series bible from the premise and new pictures are made. Episodes already made keep their own copies of the old pictures. The old bible is kept as a file.", "Rewrite")) { await act(() => API.post(`/api/projects/${pid}/replan`), "Rewriting the series bible"); reload(); } } }, "⟲ Rewrite the bible") : null))),
        h("h3", { style: { marginTop: "18px" } }, "Recent activity"), ev);
    },
    cast() { return castTab(); },
    episodes() { return episodesTab(); },
    defaults() { return defaultsTab(); },
    log() {
      const box = h("div", { class: "log", style: { maxHeight: "70vh" } });
      API.get(`/api/projects/${pid}/events?limit=500`).then((l) => { l.forEach((e) => box.append(logLine(e))); box.scrollTop = 1e9; });
      cleanup.push(on((m) => { if (m.project === pid && m.kind === "log") { box.append(logLine(m.data)); box.scrollTop = 1e9; } }));
      return box;
    },
  };

  // ---- cast & places: the bible, editable, with each picture
  function uploadBtn(url, label) {
    const inp = h("input", { type: "file", accept: "image/*", class: "hidden", onchange: async (e) => { const f = e.target.files[0]; if (!f) return; P = await act(() => API.upload(url, f), "Uploaded"); draw(); } });
    return h("label", { class: "btn sm" }, label, inp);
  }
  // hashtags of the series: a channel that posts its episodes puts them in the caption, description and tags
  function hashtagCard() {
    let tags = (P.hashtags || []).join(" ");
    const count = h("span", { class: "muted small" }, `${(P.hashtags || []).length} of 30`);
    return h("div", { class: "card" }, h("h3", {}, "Hashtags for posting"),
      h("p", { class: "muted small" }, "Every episode a channel posts gets these: in the Instagram caption, the YouTube description (the first three show above the title) and the YouTube tags. Separate them with spaces."),
      h("div", { class: "row" }, h("input", { type: "text", class: "grow", value: tags, placeholder: "#Gaming #CarStunts #Shorts", oninput: (e) => { tags = e.target.value; count.textContent = `${tags.split(/\s+/).filter(Boolean).length} of 30`; } }), count,
        h("button", { class: "primary", onclick: async () => { const r = await act(() => API.patch(`/api/projects/${pid}`, { hashtags: tags }), "Hashtags saved"); if (r) { P = r; draw(); } } }, "Save")));
  }
  function castTab() {
    if (!P.bible) return h("div", { class: "empty" }, "The cast appears once the series bible is written.");
    const b = clone(P.bible);
    const known = new Set([...P.bible.characters.map((c) => `character:${c.id}`), ...P.bible.locations.map((l) => `location:${l.id}`)]);
    const saveBar = h("div", { class: "summary-box hidden" }, h("b", {}, "Unsaved changes"), h("div", { class: "grow" }),
      h("button", { onclick: () => draw() }, "Discard"), h("button", { class: "primary", onclick: save }, "Save the bible"));
    const mark = () => saveBar.classList.remove("hidden");
    async function save() {
      P = await act(() => API.put(`/api/projects/${pid}/bible`, { bible: b }), "Bible saved");
      const todo = P.impact?.refs?.length || 0;
      if (todo && await confirmBox("Make the pictures?", `${todo} picture${todo > 1 ? "s" : ""} changed or are new. Make them now?`, "Make them")) await act(() => API.post(`/api/projects/${pid}/start`), "Queued");
      draw();
    }
    const grid = (items, kind) => {
      const g = h("div", { class: "media-grid" });
      items.forEach((it, i) => {
        const key = `${kind}:${it.id}`, e = P.refs[key], saved = known.has(key);
        const stale = P.impact?.refs?.includes(key);
        const fields = kind === "character"
          ? [h("div", { class: "grid g2" }, field("Name", txt(it.name, (v) => { it.name = v; mark(); })), field("Age", num(it.age, (v) => { it.age = v; mark(); }, { min: 0 }))),
            field("Look (face, hair, build)", area(it.description, (v) => { it.description = v; mark(); }, { rows: 3 })),
            field("Wardrobe", area(it.wardrobe, (v) => { it.wardrobe = v; mark(); }, { rows: 2 })),
            h("div", { title: "an animal or other non-human character: its picture shows the whole body instead of a face close-up" }, chk("animal / creature", !!it.creature, (v) => { it.creature = v; mark(); })),
            field("Voice", txt(it.voice, (v) => { it.voice = v; mark(); })),
            saved ? voiceBox({ pid, P, cid: it.id, name: it.name, onDone: (r) => { P = r; draw(); } }) : null]
          : [field("Name", txt(it.name, (v) => { it.name = v; mark(); })), field("Description", area(it.description, (v) => { it.description = v; mark(); }, { rows: 3 })),
            saved && P.refs[`${key}~rev`] ? h("div", { class: "row", style: { gap: "8px", alignItems: "center" } },
              h("img", { src: fileUrl(P.refs[`${key}~rev`].file), title: "seen from the opposite side (for reverse shots): click to enlarge", style: { height: "54px", borderRadius: "4px", cursor: "zoom-in" }, onclick: () => lightbox(fileUrl(P.refs[`${key}~rev`].file)) }),
              h("div", { class: "small muted grow" }, "Other side"),
              h("button", { class: "sm", onclick: () => act(() => API.post(`/api/projects/${pid}/refs/${encodeURIComponent(key + "~rev")}/regenerate`, {}), "Queued") }, "↻"),
              uploadBtn(`/api/projects/${pid}/refs/${encodeURIComponent(key + "~rev")}/upload`, "↑")) : null];
        g.append(h("div", { class: "media" },
          h("div", { class: `pic ${kind === "character" ? "sq" : (isPortrait() ? "portrait" : "")}`, onclick: () => e && lightbox(fileUrl(e.file)) }, e ? h("img", { src: fileUrl(e.file), loading: "lazy" }) : h("span", { class: "faint" }, saved ? "not made yet" : "save to make it"),
            h("div", { class: "over" }, h("span", { class: "badge" }, it.id), it.introduced_in ? h("span", { class: "badge info", title: "added by this episode" }, `from ${it.introduced_in.replace(`${pid}-`, "").toUpperCase()}`) : null,
              e?.user && !e?.from ? h("span", { class: "badge info" }, "uploaded") : null, stale ? h("span", { class: "badge warn" }, e ? "will be redone" : "to do") : null)),
          h("div", { class: "info" }, saved ? null : field("Id (lowercase, never changes)", txt(it.id, (v) => { it.id = v.toLowerCase().replace(/[^a-z0-9_-]+/g, "_"); mark(); })), ...fields),
          h("div", { class: "actions" },
            saved ? h("button", { class: "sm", onclick: () => act(() => API.post(`/api/projects/${pid}/refs/${encodeURIComponent(key)}/regenerate`, {}), "Queued") }, "↻ Regenerate") : null,
            saved ? uploadBtn(`/api/projects/${pid}/refs/${encodeURIComponent(key)}/upload`, "↑ Use my image") : null,
            h("button", { class: "sm ghost", title: "remove from the series (only when no episode uses it)", onclick: () => { (kind === "character" ? b.characters : b.locations).splice(i, 1); mark(); redraw(); } }, "✕ Remove"))));
      });
      return g;
    };
    const box = h("div", {});
    function newId(prefix, list) { let n = list.length + 1; while (list.some((x) => x.id === `${prefix}${n}`)) n++; return `${prefix}${n}`; }
    function redraw() {
      box.innerHTML = "";
      box.append(hashtagCard(),
        h("div", { class: "card" }, h("div", { class: "grid g3" }, field("Series title", txt(b.title, (v) => { b.title = v; mark(); })), field("Logline", txt(b.logline, (v) => { b.logline = v; mark(); })),
          field("Visual style (every episode)", area(b.style, (v) => { b.style = v; mark(); }, { rows: 2 })))),
        h("div", { class: "notice", style: { margin: "10px 0" } }, "Every episode uses these people and places with exactly these pictures. Episodes copy a picture when they're made, so changing one here changes only the episodes still before their keyframes. New people and places an episode adds join here once its keyframes are approved."),
        h("div", { class: "row" }, h("h2", { style: { margin: 0 } }, "Characters"), h("div", { class: "grow" }), h("button", { class: "sm", onclick: () => { b.characters.push({ id: newId("person", b.characters), name: "", age: null, description: "", wardrobe: "", voice: "", introduced_in: "" }); mark(); redraw(); } }, "＋ Character")),
        grid(b.characters, "character"),
        h("div", { class: "row", style: { marginTop: "22px" } }, h("h2", { style: { margin: 0 } }, "Places"), h("div", { class: "grow" }), h("button", { class: "sm", onclick: () => { b.locations.push({ id: newId("place", b.locations), name: "", description: "", introduced_in: "" }); mark(); redraw(); } }, "＋ Place")),
        grid(b.locations, "location"), saveBar);
    }
    redraw();
    return box;
  }

  // ---- episodes: the list, and a new one
  function episodesTab() {
    const list = h("div", { class: "proj-grid" });
    for (const e of P.episode_list) {
      const thumb = h("div", { class: "thumb", style: e.thumb ? { backgroundImage: `url("${API.file(e.id, e.thumb)}")` } : {} }, e.thumb ? "" : "▶");
      list.append(h("div", { class: "proj", onclick: () => (location.hash = `#/p/${e.id}`) }, thumb,
        h("div", { class: "body" }, h("div", { class: "title" }, `E${String(e.number).padStart(2, "0")} · ${e.title}`),
          h("div", { class: "row" }, statusBadge(e.state), ratingBadge(e.rating)),
          h("div", { class: "small muted" }, `${e.state.stage || ""} · ${e.state.message || e.state.error || ""}`.slice(0, 110)),
          h("div", { class: "small faint" }, ago(e.updated)))));
    }
    const form = { input_kind: "hint", text: "", title: "", notes: "", run_mode: "pause_after_keyframes", render: { target_length_s: P.render.target_length_s, length_mode: P.render.length_mode || "fixed", max_film_length_s: P.render.max_film_length_s || 0 } };
    const lenIn = num(form.render.length_mode === "auto" ? form.render.max_film_length_s : form.render.target_length_s, (v) => { if (form.render.length_mode === "auto") form.render.max_film_length_s = v; else form.render.target_length_s = v; }, { min: 0, step: 5 });
    const text = area("", (v) => (form.text = v), { rows: 6, placeholder: "What happens in this episode — a few words, or the whole story…" });
    text.addEventListener("input", () => (form.text = text.value));
    const n = P.episode_list.length + 1;
    const disabled = !P.bible || P.state.status === "refused";
    const card = h("div", { class: "card", style: { marginTop: "18px" } },
      h("div", { class: "row", style: { marginBottom: "10px" } }, h("h2", { style: { margin: 0 } }, `New episode · E${String(n).padStart(2, "0")}`), h("div", { class: "grow" }),
        segmented([["hint", "A hint or idea"], ["story", "A full story"]], form.input_kind, (v) => (form.input_kind = v))),
      disabled ? h("div", { class: "notice warn" }, P.state.status === "refused" ? "This series was refused." : "Write the series bible first.") : null,
      text,
      h("div", { class: "grid g3", style: { marginTop: "10px" } },
        field("Title (optional)", txt("", (v) => (form.title = v), { placeholder: "the agent chooses one" }), `saved as “${P.title || "Series"} – E${String(n).padStart(2, "0")} – <Title>.mp4”`),
        field("Length", h("div", { class: "row" }, segmented([["fixed", "Set it"], ["auto", "Writer decides"]], form.render.length_mode, (v) => { form.render.length_mode = v; lenIn.placeholder = v === "auto" ? "limit (0 = none)" : ""; lenIn.value = v === "auto" ? form.render.max_film_length_s : form.render.target_length_s; }), lenIn), "seconds; with “Writer decides” the number is a limit (0 = none)"),
        field("Run mode", sel([["autonomous", "Autonomous"], ["pause_after_keyframes", "Pause after keyframes"], ["pause_after_plan_and_keyframes", "Pause after plan and keyframes"]], form.run_mode, (v) => (form.run_mode = v)))),
      field("Episode notes (optional)", area("", (v) => (form.notes = v), { rows: 2, placeholder: "added after the series notes, for this episode only" })),
      h("div", { class: "muted small" }, "The episode knows the series cast, places and style, and the earlier episodes. It may add new people or places; they join the series once you approve its keyframes."),
      h("div", { class: "row", style: { marginTop: "12px" } }, h("div", { class: "grow" }),
        h("button", { disabled, onclick: () => create(false) }, "Create without starting"),
        h("button", { class: "primary", disabled, onclick: () => create(true) }, "Create & start ▶")));
    async function create(start) {
      form.text = text.value;
      if (!form.text.trim()) { toast("Write what happens in the episode first", "err"); return; }
      const r = await act(() => API.post(`/api/projects/${pid}/episodes`, { ...form, start }));
      location.hash = `#/p/${r.id}`;
    }
    return h("div", {}, P.episode_list.length ? list : h("div", { class: "empty" }, "No episodes yet."), card);
  }

  // ---- defaults new episodes copy
  function defaultsTab() {
    const r = clone(P.render), models = clone(P.models), conf = clone(P.guides || { film: [], pool: [], pool_all: false });
    const guideBox = h("div", {}, h("div", { class: "faint small" }, "loading…"));
    guidesLibrary(true).then((lib) => { guideBox.innerHTML = ""; guideBox.append(guidePicker(conf, lib, () => {}, { rating: P.rating })); });
    return h("div", {},
      h("div", { class: "notice", style: { marginBottom: "12px" } }, "New episodes copy these settings when they're created; episodes already made keep theirs. The orientation is the series' own: changing it remakes the location pictures."),
      h("div", { class: "card" }, h("h2", {}, "Guides"), guideBox),
      h("div", { class: "card" }, h("h2", {}, "Render options"), renderOptionsForm(r, () => {}, { comfy })),
      h("div", { class: "card" }, h("h2", {}, "Models & LoRAs"), modelsEditor(models, comfy, () => {}, {})),
      h("div", { class: "row" }, h("div", { class: "grow" }), h("button", { class: "primary", onclick: async () => {
        const imp = await act(() => API.post(`/api/projects/${pid}/impact`, { render: r, models }));
        if (imp.refs.length && !(await confirmBox("Save the defaults?", `This makes ${imp.refs.length} series picture${imp.refs.length > 1 ? "s" : ""} again on the next run.`, "Save"))) return;
        P = await act(() => API.patch(`/api/projects/${pid}`, { render: r, models, guides: conf }), "Defaults saved"); draw();
      } }, "Save defaults")),
      deleteProjectCard(pid, P.title, (P.episode_list || []).length));
  }

  function draw() { drawHeader(); body.innerHTML = ""; body.append(tabs[tab]()); }
  draw();
  let t;
  cleanup.push(on((m) => {
    if (m.project === pid && ["state", "project", "plan", "asset"].includes(m.kind)) { clearTimeout(t); t = setTimeout(reload, 400); }
    else if (P.episode_list.some((e) => e.id === m.project) && m.kind === "state" && tab === "episodes") { clearTimeout(t); t = setTimeout(reload, 800); }
  }));
};
