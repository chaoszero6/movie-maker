// Sound tab: the clips' own sound (whole / voices only / effects only / off) plus music, narration and sound-effect
// layers anchored to shots. Loaded before app.js; uses its helpers at call time.
"use strict";

const VOICE_OPTS = {
  gender: ["None", "male", "female"],
  age: ["None", "child", "teenager", "young adult", "middle-aged", "elderly"],
  pitch: ["None", "very low pitch", "low pitch", "moderate pitch", "high pitch", "very high pitch"],
  style: ["None", "whisper"],
  accent: ["None", "american accent", "british accent", "australian accent", "canadian accent", "indian accent", "chinese accent", "korean accent"],
};
const VIDEO_MODES = [["full", "Everything", "H3's whole track: dialogue, effects and ambience"],
  ["dialogue", "Dialogue only", "keeps the voices, removes H3's effects and music (separated per clip)"],
  ["effects", "Effects only", "removes the voices, keeps effects and ambience — for narration-led films"],
  ["off", "Off", "no clip sound: only your layers"]];

function newId(prefix, list) { let i = list.length + 1; while (list.some((x) => x.id === `${prefix}${i}`)) i++; return `${prefix}${i}`; }
function pct(v) { return `${Math.round((v ?? 1) * 100)}%`; }
function slider(value, onchange, { min = 0, max = 2, step = 0.05 } = {}) {
  const out = h("span", { class: "small muted", style: { minWidth: "42px", display: "inline-block" } }, pct(value));
  const i = h("input", { type: "range", min, max, step, value: value ?? 1 });
  i.addEventListener("input", () => { out.textContent = pct(Number(i.value)); });
  i.addEventListener("change", () => onchange(Number(i.value)));
  return h("span", { class: "row", style: { gap: "6px" } }, i, out);
}

window.renderSoundTab = function renderSoundTab(pid, P, fileUrl) {
  const box = h("div", { class: "col" }, h("div", { class: "faint" }, "loading…"));
  API.get(`/api/projects/${pid}/sound`).then((st) => draw(st)).catch((e) => { box.innerHTML = ""; box.append(h("div", { class: "notice err" }, e.message)); });

  function draw(st) {
    const spec = clone(st.spec);
    let dirty = false;
    const bar = h("div", { class: "summary-box hidden" }, h("b", {}, "Unsaved sound changes"), h("div", { class: "grow" }),
      h("button", { onclick: () => draw(st) }, "Discard"), h("button", { class: "primary", onclick: () => save(false) }, "Save"),
      h("button", { class: "primary", onclick: () => save(true) }, "Save & update the film ▶"));
    const mark = () => { dirty = true; bar.classList.remove("hidden"); };
    const shotSel = (item) => sel([["", "film start"], ...st.shots.map((s) => [s.id, `shot ${s.id}`])], item.shot || "", (v) => { item.shot = v || null; mark(); });
    const at = (item) => h("span", { class: "row", style: { gap: "6px" } }, shotSel(item), h("span", { class: "small muted" }, "+"),
      num(item.offset ?? 0, (v) => { item.offset = v || 0; mark(); }, { step: 0.1, style: { width: "80px" } }), h("span", { class: "small muted" }, "s"));
    const player = (f) => (f ? h("audio", { src: fileUrl(f), controls: true, preload: "none", style: { height: "32px", maxWidth: "260px" } }) : null);
    const asset = (key) => st.assets[key];
    const pending = (key) => st.todo.includes(key);
    const adult = st.rating === "adult";

    async function save(run) {
      const r = await act(() => API.patch(`/api/projects/${pid}`, { sound: spec }), "Sound saved");
      Object.assign(P, r); dirty = false;
      if (run) await act(() => API.post(`/api/projects/${pid}/resume`), "Queued: the sounds are made, then the film is mixed again");
      st = await API.get(`/api/projects/${pid}/sound`); draw(st);
    }
    async function upload(kind, files) {
      const out = [];
      for (const f of files) out.push(await act(() => API.req("POST", `/api/projects/${pid}/uploads/audio?kind=${kind}`, undefined, (() => { const fd = new FormData(); fd.append("file", f); return fd; })())));
      return out;
    }

    // ---- engines
    const eng = st.engines;
    const engineNote = Object.entries(eng).filter(([, e]) => !e.ok).map(([k, e]) => h("div", { class: "small", style: { color: "var(--warn)" } }, `${k}: ${e.why}`));

    // ---- clip sound
    const modeBox = h("div", { class: "grid g4" });
    const drawModes = () => { modeBox.innerHTML = ""; for (const [v, l, hint] of VIDEO_MODES) modeBox.append(h("div", { class: "card", style: { cursor: "pointer", margin: 0, borderColor: spec.video.mode === v ? "var(--accent)" : "" }, onclick: () => { spec.video.mode = v; mark(); drawModes(); } }, h("b", {}, l), h("div", { class: "small muted" }, hint))); };
    drawModes();
    const clipCard = h("div", { class: "card" }, h("h2", {}, "Sound from the clips"), modeBox,
      h("div", { class: "row", style: { marginTop: "10px" } }, field("Clip sound level", slider(spec.video.volume, (v) => { spec.video.volume = v; mark(); }))),
      (["dialogue", "effects"].includes(spec.video.mode) && !eng.separator.ok) ? h("div", { class: "notice err" }, "The voice separator can't run: ", eng.separator.why) : null);

    // ---- music
    const musicList = h("div", { class: "col" });
    const drawMusic = () => {
      musicList.innerHTML = "";
      if (!spec.music.length) musicList.append(h("div", { class: "faint small" }, "No music yet. Upload a track (it loops to the end unless you set a length)."));
      spec.music.forEach((m, i) => musicList.append(h("div", { class: `layer ${m.muted ? "muted" : ""}` },
        h("div", { class: "row" }, h("b", {}, m.label || m.file.split("/").pop()), player(m.file), h("div", { class: "grow" }),
          chk("mute", m.muted, (v) => { m.muted = v; mark(); drawMusic(); }), h("button", { class: "sm danger", onclick: () => { spec.music.splice(i, 1); mark(); drawMusic(); } }, "Remove")),
        h("div", { class: "grid g4" }, field("Starts at", at(m)), field("Length (s)", num(m.length_s, (v) => { m.length_s = v || null; mark(); }, { placeholder: "to the end", min: 0 })),
          field("Volume", slider(m.volume, (v) => { m.volume = v; mark(); })),
          field("Fade in / out (s)", h("span", { class: "row" }, num(m.fade_in, (v) => { m.fade_in = v || 0; mark(); }, { min: 0, step: 0.5, style: { width: "70px" } }), num(m.fade_out, (v) => { m.fade_out = v || 0; mark(); }, { min: 0, step: 0.5, style: { width: "70px" } }))),
          field("", chk("loop", m.loop, (v) => { m.loop = v; mark(); }))))));
    };
    drawMusic();
    const musicUp = h("input", { type: "file", accept: "audio/*", multiple: true, class: "hidden", onchange: async (e) => {
      for (const u of await upload("music", e.target.files)) spec.music.push({ id: newId("m", spec.music), file: u.file, label: u.name, shot: null, offset: 0, length_s: null, volume: 0.35, fade_in: 1, fade_out: 2, loop: true });
      e.target.value = ""; mark(); drawMusic(); } });

    // ---- narration
    const narrList = h("div", { class: "col" });
    const drawNarr = () => {
      narrList.innerHTML = "";
      if (!spec.narration.length) narrList.append(h("div", { class: "faint small" }, "No narration. Add a line: the voice is designed (gender, age, pitch…), copied from a recording or a clip, or you upload the recording itself."));
      spec.narration.forEach((n, i) => {
        n.voice = n.voice || { kind: "design" };
        const v = n.voice;
        const a = asset(`narration:${n.id}`);
        const voiceBox = h("div", {});
        const drawVoice = () => {
          voiceBox.innerHTML = "";
          if (v.kind === "design") {
            voiceBox.append(h("div", { class: "grid g5" }, Object.entries(VOICE_OPTS).map(([k, opts]) => field(k[0].toUpperCase() + k.slice(1),
              sel(opts.filter((o) => !(adult && k === "age" && ["child", "teenager"].includes(o))).map((o) => [o, o === "None" ? "any" : o]), v[k] || "None", (x) => { v[k] = x; mark(); })))),
              h("div", { class: "small muted" }, "OmniVoice designs a voice only from these choices; the speed and the text set the mood."),
              adult ? h("div", { class: "small muted" }, "Child and teenage voices are not used in adult-rated films.") : null);
          } else if (v.kind === "clone") {
            const shotPick = { shot: st.shots[0]?.id || "", start: 0, end: 4 };
            voiceBox.append(h("div", { class: "row", style: { flexWrap: "wrap" } },
              v.ref ? h("span", { class: "row" }, h("span", { class: "small" }, "Voice to copy:"), player(v.ref)) : h("span", { class: "small", style: { color: "var(--warn)" } }, "Choose the voice to copy:"),
              h("label", { class: "btn sm" }, "↑ Upload a recording", h("input", { type: "file", accept: "audio/*", class: "hidden", onchange: async (e) => { const [u] = await upload("voice", e.target.files); v.ref = u.file; v.ref_text = ""; mark(); drawVoice(); } })),
              h("span", { class: "small muted" }, "or cut it from"), sel(st.shots.map((s) => [s.id, `shot ${s.id}`]), shotPick.shot, (x) => (shotPick.shot = x)),
              num(0, (x) => (shotPick.start = x || 0), { step: 0.1, style: { width: "64px" }, title: "from (s)" }), num(4, (x) => (shotPick.end = x || 0), { step: 0.1, style: { width: "64px" }, title: "to (s)" }),
              h("button", { class: "sm", onclick: async () => { const r = await act(() => API.post(`/api/projects/${pid}/sound/voice_from_clip`, shotPick), "Voice cut from the clip"); v.ref = r.file; v.ref_text = ""; mark(); drawVoice(); } }, "Cut")),
              field("What the voice says (its words help the copy)", h("div", { class: "row" }, txt(v.ref_text, (x) => { v.ref_text = x; mark(); }, { placeholder: "left empty: transcribed automatically" }),
                v.ref ? h("button", { class: "sm", onclick: async () => { const r = await act(() => API.post(`/api/projects/${pid}/sound/transcribe`, { file: v.ref }), "Transcribed"); v.ref_text = r.text; mark(); drawVoice(); } }, "Transcribe") : null)));
          } else {
            voiceBox.append(field("Voice", sel([["", "choose…"], ...st.voices.map((x) => [x, x.split("/").pop().replace(/\.\w+$/, "")])], v.library || "", (x) => { v.library = x; mark(); }), st.voices.length ? "" : "ComfyUI is stopped: the list appears when it runs"));
          }
        };
        drawVoice();
        narrList.append(h("div", { class: `layer ${n.muted ? "muted" : ""}` },
          h("div", { class: "row" }, h("b", {}, n.id), n.file ? h("span", { class: "badge info" }, "your recording") : a ? h("span", { class: `badge ${pending(`narration:${n.id}`) ? "warn" : "ok"}` }, pending(`narration:${n.id}`) ? "changed: made again" : `ready · ${a.duration ?? "?"} s`) : h("span", { class: "badge warn" }, "to be made"),
            player(n.file || a?.file), h("div", { class: "grow" }), field("", at(n)), chk("mute", n.muted, (x) => { n.muted = x; mark(); }),
            h("button", { class: "sm danger", onclick: () => { spec.narration.splice(i, 1); mark(); drawNarr(); } }, "Remove")),
          area(n.text, (x) => { n.text = x; mark(); }, { rows: 2, placeholder: "What the narrator says" }),
          n.file ? h("div", { class: "row" }, h("span", { class: "small muted" }, "Your uploaded recording is used as it is."), h("button", { class: "sm", onclick: () => { n.file = ""; mark(); drawNarr(); } }, "Use a generated voice instead"))
            : h("div", { class: "col" }, h("div", { class: "row" }, segmented([["design", "Design a voice"], ["clone", "Copy a voice"], ["library", "Library voice"]], v.kind, (x) => { v.kind = x; mark(); drawVoice(); }),
              h("div", { class: "grow" }), field("Language", txt(n.lang || "Auto", (x) => { n.lang = x || "Auto"; mark(); }, { style: { width: "110px" } })),
              field("Speed", num(n.speed ?? 1, (x) => { n.speed = x || 1; mark(); }, { min: 0.5, max: 2, step: 0.05, style: { width: "70px" } })),
              field("Seed", num(n.seed ?? 1, (x) => { n.seed = x ?? 1; mark(); }, { style: { width: "90px" } })),
              field("Volume", slider(n.volume, (x) => { n.volume = x; mark(); })),
              h("label", { class: "btn sm" }, "↑ Use my recording", h("input", { type: "file", accept: "audio/*", class: "hidden", onchange: async (e) => { const [u] = await upload("narration", e.target.files); n.file = u.file; mark(); drawNarr(); } }))), voiceBox)));
      });
    };
    drawNarr();

    // ---- sound effects
    const sfxList = h("div", { class: "col" });
    const drawSfx = () => {
      sfxList.innerHTML = "";
      if (!spec.sfx.length) sfxList.append(h("div", { class: "faint small" }, "No sound effects. Describe one (MMAudio makes it, optionally following the picture) or upload a file."));
      spec.sfx.forEach((s, i) => {
        const a = asset(`sfx:${s.id}`);
        sfxList.append(h("div", { class: `layer ${s.muted ? "muted" : ""}` },
          h("div", { class: "row" }, h("b", {}, s.id), s.file ? h("span", { class: "badge info" }, "your file") : a ? h("span", { class: `badge ${pending(`sfx:${s.id}`) ? "warn" : "ok"}` }, pending(`sfx:${s.id}`) ? "changed: made again" : "ready") : h("span", { class: "badge warn" }, "to be made"),
            player(s.file || a?.file), h("div", { class: "grow" }), field("", at(s)), chk("mute", s.muted, (x) => { s.muted = x; mark(); }),
            h("button", { class: "sm danger", onclick: () => { spec.sfx.splice(i, 1); mark(); drawSfx(); } }, "Remove")),
          s.file ? h("div", { class: "row" }, h("span", { class: "small muted" }, s.file.split("/").pop()), field("Volume", slider(s.volume, (x) => { s.volume = x; mark(); })), h("button", { class: "sm", onclick: () => { s.file = ""; mark(); drawSfx(); } }, "Generate instead"))
            : h("div", { class: "grid g4" }, field("Sound", txt(s.prompt, (x) => { s.prompt = x; mark(); }, { placeholder: "e.g. a steel ladle clinks on a pan" })),
              field("Avoid", txt(s.negative ?? "speech, music", (x) => { s.negative = x; mark(); })),
              field("Length (s)", num(s.duration ?? 4, (x) => { s.duration = x || 4; mark(); }, { min: 0.5, max: 30, step: 0.5 })),
              field("Volume", slider(s.volume, (x) => { s.volume = x; mark(); })),
              field("", chk("follow the picture of its shot", s.match_picture, (x) => { s.match_picture = x; mark(); })),
              field("Seed", num(s.seed ?? 1, (x) => { s.seed = x ?? 1; mark(); })),
              h("label", { class: "btn sm" }, "↑ Use my file", h("input", { type: "file", accept: "audio/*", class: "hidden", onchange: async (e) => { const [u] = await upload("sfx", e.target.files); s.file = u.file; mark(); drawSfx(); } })))));
      });
    };
    drawSfx();

    // ---- re-voice
    spec.revoice = spec.revoice || [];
    const rvList = h("div", { class: "col" });
    const drawRv = () => {
      rvList.innerHTML = "";
      if (!spec.revoice.length) rvList.append(h("div", { class: "faint small" }, "When a character sounds different from one shot to the next, re-voice the odd shot: its lines are said again, same words and timing, in the voice from a shot where it sounds right. The picture stays."));
      spec.revoice.forEach((r, i) => {
        const a = asset(`revoice:${r.shot}`);
        const pick = { shot: st.shots.find((x) => x.id !== r.shot)?.id || "", start: 0, end: 0 };
        rvList.append(h("div", { class: "layer" },
          h("div", { class: "row" }, h("span", { class: "small muted" }, "Shot"), sel(st.shots.map((x) => [x.id, x.id]), r.shot, (v) => { r.shot = v; mark(); }),
            a ? h("span", { class: `badge ${pending(`revoice:${r.shot}`) ? "warn" : "ok"}` }, pending(`revoice:${r.shot}`) ? "changed: made again" : "ready") : h("span", { class: "badge warn" }, "to be made"),
            a ? player(a.file) : null, h("div", { class: "grow" }), h("button", { class: "sm danger", onclick: () => { spec.revoice.splice(i, 1); mark(); drawRv(); } }, "Remove")),
          h("div", { class: "row" }, r.ref ? h("span", { class: "row" }, h("span", { class: "small" }, "Voice to use:"), player(r.ref)) : h("span", { class: "small", style: { color: "var(--warn)" } }, "Choose the right voice:"),
            h("span", { class: "small muted" }, "take it from shot"), sel(st.shots.map((x) => [x.id, x.id]), pick.shot, (v) => (pick.shot = v)),
            h("button", { class: "sm", onclick: async () => { const x = await act(() => API.post(`/api/projects/${pid}/sound/voice_from_clip`, pick), "Voice taken from the shot"); r.ref = x.file; r.ref_text = ""; mark(); drawRv(); } }, "Use"),
            h("label", { class: "btn sm" }, "↑ or upload", h("input", { type: "file", accept: "audio/*", class: "hidden", onchange: async (e) => { const [u] = await upload("voice", e.target.files); r.ref = u.file; r.ref_text = ""; mark(); drawRv(); } }))),
          field("The shot's words (left empty: transcribed)", txt(r.text, (v) => { r.text = v; mark(); }, { placeholder: a?.text || "" }))));
      });
    };
    drawRv();
    const rvCard = h("div", { class: "card" }, h("div", { class: "row" }, h("h2", { style: { margin: 0 } }, "Re-voice a shot"), h("div", { class: "grow" }),
      h("button", { class: "sm", onclick: () => { spec.revoice.push({ shot: st.shots.find((x) => !spec.revoice.some((r) => r.shot === x.id))?.id || st.shots[0]?.id, ref: "", ref_text: "", text: "", lang: "Auto", seed: 1 }); mark(); drawRv(); } }, "＋ Re-voice")),
      eng.separator.ok && eng.narration.ok ? null : h("div", { class: "small", style: { color: "var(--warn)" } }, "Needs the voice separator and OmniVoice."), rvList);

    const mixCard = h("div", { class: "card" }, h("h2", {}, "Mix"), h("div", { class: "grid g4" },
      field("", chk("music dips under dialogue and narration", spec.duck.enabled, (v) => { spec.duck.enabled = v; mark(); })),
      field("How much the music dips (dB)", num(spec.duck.amount_db, (v) => { spec.duck.amount_db = v ?? 12; mark(); }, { min: 0, max: 30 })),
      field("Clip sound dips under narration (dB)", num(spec.narration_ducks_video_db, (v) => { spec.narration_ducks_video_db = v ?? 6; mark(); }, { min: 0, max: 30 })),
      field("", chk("even out the loudness (−16 LUFS)", spec.loudnorm, (v) => { spec.loudnorm = v; mark(); }))));

    box.innerHTML = "";
    box.append(
      st.todo.length ? h("div", { class: "notice acc" }, `${st.todo.length} sound${st.todo.length > 1 ? "s" : ""} to make at the next run (${st.todo.join(", ")}).`) : null,
      engineNote.length ? h("div", { class: "card" }, h("b", {}, "Engines that can't run here"), ...engineNote, h("div", { class: "small muted" }, "Nothing is downloaded automatically.")) : null,
      clipCard,
      h("div", { class: "card" }, h("div", { class: "row" }, h("h2", { style: { margin: 0 } }, "Music"), h("div", { class: "grow" }), h("label", { class: "btn sm" }, "↑ Upload music", musicUp)), musicList),
      h("div", { class: "card" }, h("div", { class: "row" }, h("h2", { style: { margin: 0 } }, "Narration"), h("div", { class: "grow" }),
        h("button", { class: "sm", onclick: () => { spec.narration.push({ id: newId("n", spec.narration), text: "", shot: st.shots[0]?.id || null, offset: 0, volume: 1, speed: 1, seed: 1, lang: "Auto", voice: { kind: "design", gender: "None", age: "None", pitch: "None", style: "None", accent: "None" } }); mark(); drawNarr(); } }, "＋ Narration")),
        eng.narration.ok ? null : h("div", { class: "small", style: { color: "var(--warn)" } }, eng.narration.why), narrList),
      h("div", { class: "card" }, h("div", { class: "row" }, h("h2", { style: { margin: 0 } }, "Sound effects"), h("div", { class: "grow" }),
        h("button", { class: "sm", onclick: () => { spec.sfx.push({ id: newId("fx", spec.sfx), prompt: "", negative: "speech, music", duration: 4, shot: st.shots[0]?.id || null, offset: 0, volume: 1, seed: 1, match_picture: false }); mark(); drawSfx(); } }, "＋ Sound effect")),
        eng.sfx.ok ? null : h("div", { class: "small", style: { color: "var(--warn)" } }, eng.sfx.why), sfxList),
      rvCard, mixCard, bar);
    const leave = (e) => { if (dirty) { e.preventDefault(); e.returnValue = ""; } };
    window.addEventListener("beforeunload", leave); cleanup.push(() => window.removeEventListener("beforeunload", leave));
  }
  return box;
};
