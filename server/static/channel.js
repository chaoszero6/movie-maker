// Channel tab: runs the hahakidstamil pipeline from the dashboard (status, stories, schedule, posting, analytics, cleanup, settings).
// Loaded before app.js; uses its helpers (h, API, field, txt, area, chk, sel, num, toast, act, modal, confirmBox, segmented, cleanup) at call time.
"use strict";

const CH_TABS = [["overview", "Overview"], ["stories", "Stories"], ["schedule", "Schedule"], ["posting", "Posting"], ["analytics", "Analytics"], ["cleanup", "Cleanup"], ["settings", "Settings"]];
const CH_STATE = { done: ["✓", "ok", "done"], running: ["●", "acc", "running"], failed: ["✕", "err", "failed"], pending: ["○", "", "waiting"], paused: ["Ⅱ", "warn", "paused"], skipped: ["–", "warn", "skipped"], stopped: ["■", "warn", "stopped"],
  waiting: ["○", "info", "waiting"], draft: ["✎", "", "draft"], held: ["Ⅱ", "warn", "held"], rejected: ["✕", "err", "rejected"], skippedq: ["–", "warn", "skipped"], "no-plan": ["!", "warn", "no plan"] };
const chBadge = (state, label) => { const [ico, cls, word] = CH_STATE[state] || ["?", "", state]; return h("span", { class: `badge ${cls}` }, `${ico} ${label || word}`); };
const chLink = (url, text) => (url ? h("a", { href: url, target: "_blank", rel: "noopener" }, text) : h("span", { class: "faint" }, "–"));
// One page works on one channel: CH.id is set when the page opens, and another channel means a full reload (chUse), so a task that is still
// waiting in this page can never act on the other channel.
const CH = { id: "", main: "hahakidstamil", list: [] };
const chIsMain = () => !CH.id || CH.id === CH.main;
const chTab = (tab, id = CH.id) => `#/channel/${id || CH.main}/${tab}`;
const chU = (u) => (chIsMain() || !/^\/api\/channel(\/|$)/.test(u) ? u : `${u}${u.includes("?") ? "&" : "?"}channel=${encodeURIComponent(CH.id)}`);
const CAPI = { get: (u) => API.get(chU(u)), post: (u, b) => API.post(chU(u), b), put: (u, b) => API.put(chU(u), b), patch: (u, b) => API.patch(chU(u), b), del: (u) => API.del(chU(u)) };
const chImg = (path, u = chU(path)) => (API.token ? `${u}${u.includes("?") ? "&" : "?"}token=${encodeURIComponent(API.token)}` : u);

// Polling that stops when the page is hidden and slows down when nobody touches it.
function chPoller(fn, seconds) {
  let last = Date.now(), timer = null, dead = false;
  const bump = () => (last = Date.now());
  ["pointerdown", "keydown", "scroll"].forEach((e) => window.addEventListener(e, bump, { passive: true }));
  const tick = async () => {
    if (dead) return;
    if (document.visibilityState === "visible") { try { await fn(); } catch (e) { /* shown by the page */ } }
    const idle = Date.now() - last > 5 * 60 * 1000;
    timer = setTimeout(tick, (idle ? Math.max(30, seconds) : seconds) * 1000);
  };
  tick();
  cleanup.push(() => { dead = true; clearTimeout(timer); ["pointerdown", "keydown", "scroll"].forEach((e) => window.removeEventListener(e, bump)); });
  return { refresh: () => { clearTimeout(timer); tick(); } };
}
// A background job started by the server (browser tasks take minutes): poll until it is done, then call back.
const CH_JOB_LABEL = { analytics: "Reading the Instagram and YouTube numbers", preflight: "Checking the accounts", detect: "Looking at the signed-in accounts", "poster-test": "Testing the browser", "cleanup-scan": "Scanning for files to clean up",
  "cleanup-delete": "Deleting the selected files", ideas: "Thinking of story ideas", judge: "Judging experiments", branding: "Drawing the preview" };
const CH_JOB_HINT = { analytics: "A read-only browser task: it opens each post's insights page. 5-15 minutes.", preflight: "A read-only browser task. 2-5 minutes.", detect: "A read-only browser task. 2-4 minutes.", "poster-test": "A read-only browser task. 1-3 minutes." };
const CH_BROWSER_ICON = { queued: "⏳", starting: "●", running: "●", finished: "✓" };

// A card for a background job: steps, elapsed time, where its browser task is (waiting / working / finished) and, while the browser works, its picture.
// Polls every 2 s until the job ends. `host` = where to show it (default: the Channel page's job area, else the toast corner).
function chJobCard(jobId, kind, label) {
  const card = h("div", { class: "card ch-livecard ch-jobcard", "aria-live": "polite" });
  let img = null, note = null, shotOpen = true, last = null;
  const draw = (j) => {
    last = j;
    const b = j.browser, run = j.state === "running";
    card.className = `card ch-livecard ch-jobcard ch-live-${run ? "running" : j.state === "done" ? "done" : "failed"}`;
    const head = h("div", { class: "row between" }, h("b", {}, label || CH_JOB_LABEL[kind] || kind), run ? h("span", { class: "badge acc" }, `● ${chAgo(j.elapsed_s)}`) : chBadge(j.state === "done" ? "done" : "failed"));
    const kids = [head];
    if (run && CH_JOB_HINT[kind]) kids.push(h("div", { class: "small muted" }, CH_JOB_HINT[kind]));
    if (j.info?.asked) kids.push(h("div", { class: "small" }, `Reading ${j.info.asked} posts (${j.info.instagram} Instagram, ${j.info.youtube} YouTube)${j.info.found != null ? ` · ${j.info.found} numbers found in the report` : ""}`));
    if (j.steps?.length) kids.push(h("ol", { class: "ch-steps" }, j.steps.map((x) => h("li", { class: `ch-step ${x.state}` }, h("span", { class: "ch-stepico", "aria-hidden": "true" }, CH_STEP_ICON[x.state] || "○"),
      h("span", { class: "ch-steptext" }, h("b", {}, x.label), x.note ? h("span", { class: "small muted ch-stepnote" }, ` ${x.note}`) : null, x.at ? h("span", { class: "small faint" }, ` ${x.at.slice(0, 5)}`) : null)))));
    if (b) kids.push(h("div", { class: `ch-headline ${b.phase === "queued" ? "warn-text" : ""}` }, `${CH_BROWSER_ICON[b.phase] || "●"} ${b.detail}${b.since_s != null ? ` (${chAgo(b.since_s)} since the task was created)` : ""}`));
    if (!run && j.state === "failed") kids.push(h("div", { class: "notice err" }, j.error || "the job failed"));
    if (!run && j.state === "done" && j.result && typeof j.result === "object" && "ok" in j.result) kids.push(h("div", { class: `notice ${j.result.ok ? "" : "err"}` }, j.result.ok ? `Done${j.result.rows != null ? `: ${j.result.rows} of ${j.result.asked} numbers saved` : ""}` : `Finished without a result: ${j.result.detail || "no detail"}`));
    if (run && j.task) {
      if (!img) { note = h("div", { class: "small muted" }, "loading the picture…"); img = chLivePicture((st) => { note.textContent = st.ok ? (st.age > 8 ? `picture is ${st.age} s old` : "live") : st.msg; note.className = `small ${st.ok ? "muted" : "warn-text"}`; }); img.classList.add("ch-livescreen"); }
      const d = h("details", { open: shotOpen }, h("summary", { class: "small" }, "What the browser shows now (view only)"), img, note);
      d.addEventListener("toggle", () => { shotOpen = d.open; });
      kids.push(d);
    }
    card.replaceChildren(...kids);
  };
  draw({ state: "running", elapsed_s: 0, steps: [], started: "" });
  return { card, draw, get last() { return last; } };
}

async function chWatch(job, label, onDone) {
  const host = document.querySelector(".ch .ch-jobs") || $("#toasts");
  const c = chJobCard(job.id, job.kind, label && label.length < 60 ? null : null);
  const hasHost = host && host.classList.contains("ch-jobs");
  (hasHost ? host : $("#toasts")).append(c.card);
  try {
    let j = job;
    while (j.state === "running") { j = await CAPI.get(`/api/channel/jobs/${j.id}`); c.draw(j); if (j.state !== "running") break; await new Promise((r) => setTimeout(r, 2000)); }
    c.draw(j);
    if (j.state === "failed") toast(`${CH_JOB_LABEL[j.kind] || label}: ${j.error}`, "err"); else { toast(`${CH_JOB_LABEL[j.kind] || label}: done`, "ok"); if (onDone) await onDone(j.result); }
    await new Promise((r) => setTimeout(r, 12000));          // leave the finished card visible for a while
  } finally { c.card.remove(); }
}
function chBtn(label, fn, cls = "", title = "") {
  const b = h("button", { class: cls, title, onclick: async () => { b.disabled = true; try { await fn(); } catch (e) { toast(e.message, "err"); } finally { b.disabled = false; } } }, label);
  return b;
}
const chDisabled = (b, why) => { b.disabled = true; b.title = why; return h("span", { class: "ch-why" }, b, h("small", { class: "muted" }, why)); };
const chDate = (d) => new Date(d + "T00:00:00").toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });
const chMB = (b) => (b >= 1e9 ? (b / 1e9).toFixed(1) + " GB" : (b / 1e6).toFixed(0) + " MB");
const chLeft = (s) => { if (s == null) return ""; if (s < 0) return "due now"; const m = Math.round(s / 60); return m < 90 ? `in ${m} min` : m < 2880 ? `in ${(m / 60).toFixed(1)} h` : `in ${Math.round(m / 1440)} days`; };

const CH_OTHER_TABS = [["overview", "Overview"], ["films", "Films"], ["schedule", "Schedule"], ["posting", "Posting"], ["analytics", "Analytics"], ["cleanup", "Cleanup"], ["settings", "Settings"]];
async function channelPage(main, a, b) {
  const known = CH_TABS.concat(CH_OTHER_TABS).some(([k]) => k === a), id = a && !known ? a : CH.main;      // an old "#/channel/posting" is the first channel
  if (CH.id && CH.id !== id) { location.reload(); return; }
  CH.id = id;
  if (!a || known) history.replaceState(null, "", chTab(a || "overview", id));      // every address names its channel
  const turn = (CH.turn = (CH.turn || 0) + 1), at = location.hash;
  CH.list = await API.get("/api/channels");
  if (turn !== CH.turn || at !== location.hash) return;      // another page was opened meanwhile
  const me = CH.list.find((c) => c.id === id);
  if (!me) { CH.id = ""; throw new Error(`There is no channel “${id}”.`); }
  const tabs = chIsMain() ? CH_TABS : CH_OTHER_TABS;
  let tab = known ? a : b; tab = tabs.some(([k]) => k === tab) ? tab : "overview";
  const body = h("div", { class: "ch" });
  body.append(h("div", { class: "ch-jobs" }));
  const pick = CH.list.filter((c) => !c.archived || c.id === id);
  main.append(h("div", { class: "page-head" }, h("h1", {}, "Channel"),
    h("div", { class: "ch-picker", role: "group", "aria-label": "Channel" }, pick.map((c) => h("a", { href: chTab((c.main ? CH_TABS : CH_OTHER_TABS).some(([k]) => k === tab) ? tab : "overview", c.id), class: c.id === id ? "on" : "", "aria-current": c.id === id ? "page" : null }, c.name)),
      h("button", { class: "sm", onclick: chAdd }, "＋ Add channel"))),
    h("div", { class: "tabs ch-tabs" }, tabs.map(([k, l]) => h("a", { href: chTab(k), class: k === tab ? "on" : "" }, l))), body);
  if (me.archived) body.append(h("div", { class: "notice warn" }, "This channel is archived. Bring it back in Settings."));
  chLiveChip(main.querySelector(".page-head"));
  chSignins(body);
  chBusy(body);
  CAPI.get("/api/channel/jobs").then((js) => js.filter((j) => j.state === "running" && j.kind !== "cleanup-delete" && !j.kind.startsWith("llm-test")).forEach((j) => chWatch(j, CH_JOB_LABEL[j.kind] || j.kind))).catch(() => {});
  await ({ overview: chOverview, stories: chStories, films: chFilms, schedule: chIsMain() ? chSchedule : chOtherSchedule, posting: chPosting, analytics: chAnalytics, cleanup: chCleanup, settings: chIsMain() ? chSettings : chOtherSettings }[tab])(body);
}

// The Claude sign-ins end on a fixed date; posting stops when the container's has ended. Shown on every Channel tab.
function chSignins(body) {
  const box = h("div", {});
  body.prepend(box);
  CAPI.get("/api/channel/signins").then((rows) => box.replaceChildren(...rows.map((r) => {
    const day = r.expires ? new Date(r.expires).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "";
    const left = r.days === null ? "" : ` (${r.days} day${r.days === 1 ? "" : "s"} left)`;
    const text = r.level === "expired" ? `Claude sign-in has ended${day ? ` (${day})` : ""}` : `Claude sign-in ends ${day || "at an unknown date"}${left}`;
    return h("div", { class: r.level === "ok" ? "small muted" : `notice ${r.level === "expired" ? "err" : "warn"}` }, h("b", {}, `${r.label}: `), text,
      r.level === "ok" ? null : h("div", { class: "small" }, "Sign in again with ", h("code", { class: "mono" }, r.fix)));
  }))).catch(() => {});
}

// The posting browser and the film maker are shared: say which channel has them, so a waiting job is no surprise.
function chBusy(body) {
  const box = h("div", { "aria-live": "polite" });
  body.prepend(box);
  chPoller(async () => {
    const b = await API.get("/api/channels/busy");
    box.replaceChildren(...[["browser", "using the posting browser", "posts"], ["film", "making a film", "films"]].filter(([k]) => b[k]).map(([k, doing, what]) => {
      const own = b[k].channel === CH.id;
      return h("div", { class: `notice ${own ? "acc" : "warn"}` }, own ? `This channel is ${doing} now.` : [`${b[k].name || "Another job"} is ${doing} now. This channel's ${what} wait until it is done. `,
        b[k].name ? h("a", { href: chTab("overview", b[k].channel) }, "See its progress") : null]);
    }));
  }, 5);
}

async function chAdd() {
  const v = { name: "", instagram: "", youtube: "", series: "" };
  const series = (await API.get("/api/projects")).filter((p) => p.kind === "series");
  const put = (k, ph) => h("input", { type: "text", placeholder: ph, oninput: (e) => (v[k] = e.target.value) });
  modal("Add a channel", h("div", { class: "col" }, field("Name", put("name", "Small Penguin Problems")),
    field("Instagram link (can be added later)", put("instagram", "https://www.instagram.com/…")), field("YouTube link (can be added later)", put("youtube", "https://www.youtube.com/@…")),
    series.length ? field("Series whose episodes it posts", sel([["", "none"], ...series.map((p) => [p.id, p.title || p.id])], "", (x) => (v.series = x))) : null,
    h("p", { class: "muted small" }, "The channel gets its own films, schedule, accounts and numbers. It posts nothing until you press Post or choose posting days.")),
    [["Add", async () => { const c = await act(() => API.post("/api/channels", v), "Channel added"); if (!c) return false; location.hash = chTab("settings", c.id); }, "primary"]]);
}
const CH_PLAT = { instagram: "Instagram", youtube: "YouTube", pinterest: "Pinterest" };

// ============================================================================================ films of a channel that is not the first one
function chKitForm(kit) {
  const n = h("span", { class: "muted small" }), count = () => (n.textContent = `${kit.title.length} of 100 characters`);
  count();
  return h("div", { class: "col" }, field("Title (YouTube)", h("div", {}, h("input", { type: "text", maxlength: 100, value: kit.title, oninput: (e) => { kit.title = e.target.value; count(); } }), n)),
    field("Instagram caption with its hashtags", area(kit.caption, (x) => (kit.caption = x), { rows: 4 })), field("YouTube description", area(kit.description, (x) => (kit.description = x), { rows: 4 })),
    field("YouTube tags, separated by commas", area(kit.tags, (x) => (kit.tags = x), { rows: 2 })));
}

async function chFilms(body) {
  const list = h("div", {}), add = h("div", {}), live = h("div", {});
  body.append(live, h("h2", {}, "Films of this channel"), list, h("h2", {}, "Add a finished film"), add);
  const liveBox = chLiveBox(live, { quiet: true, onFinish: () => load() });
  let F = null;
  const ready = () => F.platforms.instagram === "on" || F.platforms.youtube === "on";
  async function postNow(f) {
    const where = Object.keys(CH_PLAT).filter((p) => F.platforms[p] === "on").map((p) => CH_PLAT[p]).join(" and ");
    if (!(await confirmBox(`Post “${f.title}” now?`, `It is published on ${where} for everyone. The browser first checks that this channel's account is open, and switches to it if needed.`, "Post now"))) return;
    const r = await act(() => CAPI.post("/api/channel/films/post", { entry: f.entry }), "Started: the progress is at the top"); if (r) liveBox.watch(r.day, r.slot); await load();
  }
  function later(f) {
    const d = new Date(Date.now() + 86400e3); d.setMinutes(0, 0, 0);
    const inp = h("input", { type: "datetime-local", value: new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16) });
    modal("Post later", h("div", { class: "col" }, h("p", { class: "muted" }, `“${f.title}” is published at this time. Home Assistant switches the PC on for it.`), inp),
      [["Schedule", async () => { const r = await act(() => CAPI.post("/api/channel/films/post", { entry: f.entry, at: inp.value.replace("T", " ") }), "Scheduled"); await load(); return r ? undefined : false; }, "primary"]]);
  }
  function edit(f) {
    const kit = clone(f.kit);
    modal(f.title, chKitForm(kit), [["Save", async () => { const r = await act(() => CAPI.put(`/api/channel/films/${encodeURIComponent(f.slug)}/kit`, kit), "Saved"); await load(); return r ? undefined : false; }, "primary"]], true);
  }
  function addFilm(a) {
    const kit = { title: a.title, caption: "", description: "", tags: "" };
    modal(`Add “${a.title}”`, h("div", { class: "col" }, chKitForm(kit), h("p", { class: "muted small" }, "The film is copied into the channel and waits there. Nothing is posted yet.")),
      [["Add to the channel", async () => { const r = await act(() => CAPI.post("/api/channel/films", { project: a.project, kit }), "Added"); await load(); return r ? undefined : false; }, "primary"]], true);
  }
  function draw() {
    list.innerHTML = ""; add.innerHTML = "";
    if (!ready()) list.append(h("div", { class: "notice warn" }, "No account is linked yet, so nothing can be posted. ", h("a", { href: chTab("settings") }, "Add the Instagram or YouTube link")));
    if (F.today_posts === 2) list.append(h("div", { class: "notice" }, "Today has two posts."));
    const order = F.films.filter((f) => f.state === "waiting").map((f) => f.entry);
    const grid = h("div", { class: "ch-queue" });
    for (const f of F.films) {
      const i = order.indexOf(f.entry), waiting = f.state === "waiting", held = f.state === "held", p = f.posted || {};
      const links = [["Instagram", p.ig], ["YouTube", p.yt]].filter(([, u]) => u);
      const move = async (dir) => { const n = [...order]; [n[i], n[i + dir]] = [n[i + dir], n[i]]; await act(() => CAPI.put("/api/channel/schedule/order", { order: n })); await load(); };
      const today = F.today_slot ? "" : F.today_posts === 2 ? "Today already has its two films" : "Today already has a film";
      const post = chBtn("Post now…", () => postNow(f), "sm primary");
      const why = !ready() ? "No account is linked" : today;
      grid.append(h("div", { class: "card ch-q" }, h("div", { class: "row between" }, h("b", { class: "ch-slug" }, f.title), waiting ? h("span", { class: "badge acc" }, `waiting · ${i + 1}`) : held ? h("span", { class: "badge warn" }, "on hold") : f.post_state ? chBadge(f.post_state === "done" ? "done" : f.post_state, f.post_state === "done" ? "posted" : f.post_state === "pending" ? "planned" : undefined) : h("span", { class: "badge" }, f.state)),
        f.day ? h("div", { class: "small muted" }, chDate(f.day)) : null,
        f.review ? h("div", { class: `small ${f.review.passed ? "muted" : "warn-text"}` }, f.review.passed ? "✓ passed the check" : f.review.error ? `Check could not run: ${f.review.error}` : `Check failed: ${f.review.faults.filter((x) => x.severity === "serious").map((x) => x.text).join("; ")}`) : null, links.length ? h("div", { class: "row small" }, links.map(([l, u]) => chLink(u, `✓ ${l}`))) : null,
        h("div", { class: "row" }, h("button", { class: "sm", onclick: () => chPlay(f.slug, f.title) }, "▶ Watch"), h("button", { class: "sm", onclick: () => edit(f) }, "Texts"),
          waiting ? [i > 0 ? h("button", { class: "sm ghost", "aria-label": "earlier", title: "earlier", onclick: () => move(-1) }, "↑") : null, i < order.length - 1 ? h("button", { class: "sm ghost", "aria-label": "later", title: "later", onclick: () => move(1) }, "↓") : null] : null,
          waiting || held ? chBtn(held ? "Release" : "Hold", async () => { await act(() => CAPI.post("/api/channel/schedule/hold", { entry: f.entry, held: !held })); await load(); }, "sm") : null,
          ["failed", "stopped"].includes(f.post_state) ? h("a", { href: chTab("posting") }, h("button", { class: "sm primary" }, "Fix the post…")) : null),
        waiting ? h("div", { class: "row" }, why ? chDisabled(post, why) : post, ready() ? h("button", { class: "sm", onclick: () => later(f) }, "Post later…") : null) : null));
    }
    list.append(F.films.length ? grid : h("div", { class: "empty" }, "No films yet. Add a finished one below."));
    const av = F.available.filter((a) => !a.added);
    add.append(h("p", { class: "muted small" }, F.series ? "Episodes of this channel's series come first. Only finished films are listed." : "Every finished movie-maker film is listed. Link a series in Settings to see its episodes first."),
      av.length ? h("div", { class: "card" }, av.map((a) => h("div", { class: "row between ch-addrow" }, h("span", { class: "ch-slug" }, a.title, " ", a.own_series ? h("span", { class: "badge acc" }, "this series") : null, h("small", { class: "muted" }, ` ${Math.round(a.seconds)} s`)),
        h("button", { class: "sm", onclick: () => addFilm(a) }, "Add…")))) : h("div", { class: "empty" }, "No finished film is left to add."));
  }
  async function load() { F = await CAPI.get("/api/channel/films"); draw(); }
  await load();
}

// What Home Assistant holds for the PC plug: rebuilt from every channel's schedule on Apply, a reschedule, or Refresh.
function chHaCard() {
  const box = h("div", { class: "card" }), list = h("div", {}), state = h("div", { class: "small muted" });
  const DAY = { mon: "Mon", tue: "Tue", wed: "Wed", thu: "Thu", fri: "Fri", sat: "Sat", sun: "Sun" };
  const show = (jobs) => list.replaceChildren(...[...jobs].sort((a, b) => (a.date + a.on).localeCompare(b.date + b.on)).map((j) => h("div", { class: "ch-allnote small", style: { marginTop: "8px" } },
    h("div", {}, h("b", {}, `On ${j.on}`), ` · ${j.label} at ${j.time} · ${j.date || (j.days.length === 7 ? "every day" : j.days.map((d) => DAY[d]).join(", "))}`),
    h("div", { class: "mono muted", style: { wordBreak: "break-all" } }, "Switch-off: ", j.webhook || "made at the next refresh"))));
  const load = async () => { const r = await CAPI.get("/api/channel/ha/schedule"); show(r.jobs); state.textContent = r.enabled ? `Kept up to date on ${r.host}.` : "Sync is OFF (hahakidstamil → Settings → Home Assistant): the PC will not wake at new times."; };
  box.append(h("h2", {}, "Home Assistant: PC switch-on and switch-off"), state, list,
    h("div", { class: "row", style: { marginTop: "10px" } }, chBtn("Refresh on Home Assistant", async () => { const r = await act(() => CAPI.post("/api/channel/ha/refresh")); if (!r) return; toast(r.skipped || r.detail, r.ok ? "ok" : "err"); await load(); }, "primary")));
  box.reload = load;
  load().catch((e) => (state.textContent = e.message));
  return box;
}
const chHaSays = (x) => { if (x) toast(x.ok ? `Home Assistant: ${x.detail}` : `Home Assistant was NOT updated: ${x.error || x.skipped}`, x.ok ? "ok" : "err"); };

// Every channel's film and post times; two jobs at the same time run one after the other (film lock, browser lock).
function chAllChannels(rows) {
  return h("div", { class: "card" }, h("h2", {}, "All channels"),
    h("p", { class: "muted small" }, "Only one film is made at a time and only one channel uses the posting browser at a time. When two channels pick the same time, the second one waits and then runs."),
    h("div", { class: "ch-allch" }, h("div", { class: "ch-allrow head small muted" }, h("span", {}, "Channel"), h("span", {}, "Film"), h("span", {}, "Post")),
      rows.map((r) => h("div", { class: `ch-allrow${r.id === CH.id ? " on" : ""}` }, h("b", {}, r.name),
        h("span", {}, r.film.label), h("span", {}, r.posts.length ? r.posts.map((p) => p.label).join(" · ") : "only when you press Post"),
        r.notes.length ? h("div", { class: "ch-allnote small" }, r.notes.map((n) => h("div", {}, "↳ ", n))) : null))));
}

async function chOtherSchedule(body) {
  const [R, D, ALL, G, L] = await Promise.all([CAPI.get("/api/channel/settings"), API.get("/api/defaults"), API.get("/api/channels/schedule"), API.get("/api/guides"), API.get("/api/settings")]);
  const guideList = G.guides || G, llmNames = Object.keys(L.llm.profiles);
  const s = R.settings, v = clone({ schedule: s.schedule, making: s.making, platforms: s.platforms });
  const DAYS = [["mon", "Mon"], ["tue", "Tue"], ["wed", "Wed"], ["thu", "Thu"], ["fri", "Fri"], ["sat", "Sat"], ["sun", "Sun"]];
  const mainFilm = (ALL.find((r) => r.main) || { film: { time: "04:00" } }).film.time;
  v.schedule.post_days = v.schedule.post_days || [];
  const perDay = (k) => (!v.schedule.post_days.includes(k) ? 0 : v.schedule.films_per_day[k] === 2 ? 2 : 1);
  const setPerDay = (k, n) => { v.schedule.post_days = [...v.schedule.post_days.filter((d) => d !== k), ...(n ? [k] : [])]; v.schedule.films_per_day[k] = n === 2 ? 2 : 1; draw(); };
  const card = h("div", { class: "card" }), out = h("div", {}), haCard = chHaCard(), allCard = h("div", {}, chAllChannels(ALL));
  body.append(card, out, haCard, allCard);
  const days = (list, set) => h("div", { class: "ch-days" }, DAYS.map(([k, l]) => h("div", { class: "col ch-daypick" }, h("b", {}, l),
    segmented([["off", "Off"], ["on", "On"]], list().includes(k) ? "on" : "off", (x) => set(x === "on" ? [...list().filter((d) => d !== k), k] : list().filter((d) => d !== k))))));
  const presets = Object.keys(D.quality_presets || {});
  function draw() {
    const m = v.making, on = m.when !== "off";
    card.innerHTML = "";
    card.append(h("h2", {}, "When things run"),
      h("div", { class: "ch-form" },
        h("div", { class: "ch-wide" }, field("Make a film", segmented([["off", "Off"], ["after_main", `After hahakidstamil's ${mainFilm} film`], ["time", "At a set time"]], m.when, (x) => { m.when = x; draw(); }),
          m.when === "after_main" ? "Starts as soon as hahakidstamil's morning job has finished. On a Home Assistant boot the PC stays on until this film is made too." : m.when === "time" ? "Home Assistant switches the PC on for it." : "Films are added by hand in Films.")),
        m.when === "time" ? field("Film (render starts)", h("input", { type: "time", value: m.time, onchange: (e) => (m.time = e.target.value) })) : null,
        field("Post at", h("input", { type: "time", value: v.schedule.evening_time, onchange: (e) => (v.schedule.evening_time = e.target.value) }), "Home Assistant switches the PC on for it. If another channel is posting, this one waits for it."),
        DAYS.some(([k]) => perDay(k) === 2) ? field("Second post (days with two posts)", h("input", { type: "time", value: v.schedule.noon_time, onchange: (e) => (v.schedule.noon_time = e.target.value) })) : null),
      on ? [h("h3", {}, "Make a film on"), days(() => m.days, (x) => (m.days = x))] : null,
      h("h3", {}, "Posts per day"), h("div", { class: "ch-days" }, DAYS.map(([k, l]) => h("div", { class: "col ch-daypick" }, h("b", {}, l), segmented([[0, "Off"], [1, "1"], [2, "2"]], perDay(k), (x) => setPerDay(k, Number(x)))))),
      h("p", { class: "muted small" }, "Each post takes the next waiting film in Films. On a day with two posts, film making makes two films. With every day off, nothing is posted until you press Post now."),
      h("h3", {}, "Post to"), h("div", { class: "row" }, Object.entries(CH_PLAT).map(([p, l]) => chk(l, v.platforms[p], (x) => (v.platforms[p] = x)))),
      on ? whatCard() : null,
      h("div", { class: "row", style: { marginTop: "12px" } }, chBtn("Preview changes", preview, "primary")));
  }
  function whatCard() {
    const m = v.making;
    return [h("h3", {}, "What the film is"),
      h("p", { class: "muted small" }, s.series ? `Each film is the next episode of the series “${s.series}”: its cast, places and look stay the same.` : "Each film is a new movie-maker film. Its idea is the first line of the list below."),
      h("div", { class: "ch-form" },
        m.prepared.length ? h("div", { class: "ch-wide" }, field(`Planned films, rendered first (${m.prepared.length})`, h("div", { class: "col" }, m.prepared.map((x) => h("div", { class: "row between small" }, h("a", { href: `#/p/${x.project}` }, x.title || x.project), h("button", { class: "sm ghost", onclick: () => { m.prepared = m.prepared.filter((y) => y !== x); draw(); } }, "Remove"))))), "Already written and planned: film making only renders them.") : null,
        h("div", { class: "ch-wide" }, field("Films to make (one idea per line; the first one is made next and then removed)", area(m.ideas.join("\n"), (x) => (m.ideas = x.split("\n").map((l) => l.trim()).filter(Boolean)), { rows: 4, placeholder: "A biker jumps the drawbridge just as it opens, lands on a moving ferry and waves at the captain." }))),
        h("div", { class: "ch-wide" }, field("When the list is empty", segmented([["auto", s.series ? "The AI makes up the next episode on today's trends" : "The AI makes up a new idea on today's trends"], ["skip", "Make nothing"]], m.when_empty, (x) => (m.when_empty = x)),
          "The writer AI (set in hahakidstamil → Settings) reads “What this channel is” in this channel's Settings, looks at what is trending (Claude searches the web) and avoids the channel's earlier films.")),
        field("Quality", sel([["", s.series ? "the series' own settings" : "final (default)"], ...presets.map((q) => [q, q])], m.quality, (x) => (m.quality = x))),
        s.series ? null : field("Picture", segmented([["9:16", "9:16 vertical"], ["16:9", "16:9"], ["1:1", "1:1"]], m.orientation, (x) => (m.orientation = x))),
        field("Shortest film (s)", num(m.min_s, (x) => (m.min_s = x ?? 0), { min: 0, max: 300 }), "0 = no minimum"),
        field("Longest film (s)", num(m.length_s, (x) => (m.length_s = x ?? 40), { min: 10, max: 300 })),
        chk("One continuous shot (no cuts)", m.single_shot, (x) => (m.single_shot = x)),
        h("div", { class: "ch-wide" }, field("Directing notes for every film", area(m.notes, (x) => (m.notes = x), { rows: 3 }))),
        h("div", { class: "ch-wide" }, field("Guides the writers follow", h("div", { class: "col" }, guideList.map((g) => chk(g.title, m.guides.includes(g.id), (x) => (m.guides = x ? [...m.guides, g.id] : m.guides.filter((i) => i !== g.id))))))),
        field("Check finished films with", sel([["", "no check"], ...guideList.map((g) => [g.id, g.title])], m.review_guide, (x) => (m.review_guide = x)), "A film that fails stays on hold."),
        field("Checking model", sel(llmNames.map((n) => [n, n]), m.review_llm, (x) => (m.review_llm = x)), "An LLM profile with vision"),
        chk("New films wait on hold in Films until I release them", m.hold, (x) => (m.hold = x)))];
  }
  async function preview() {
    if (!(await act(() => CAPI.put("/api/channel/settings", { schedule: { post_days: v.schedule.post_days, films_per_day: v.schedule.films_per_day, evening_time: v.schedule.evening_time, noon_time: v.schedule.noon_time }, making: v.making, platforms: v.platforms })))) return;
    const r = await CAPI.post("/api/channel/timers/preview", {});
    out.innerHTML = "";
    out.append(h("div", { class: "card" }, h("h2", {}, "What will change"), r.diff.length ? r.diff.map((d) => h("div", {}, h("b", {}, d.unit), h("pre", { class: "ch-log mono" }, d.diff))) : h("p", { class: "muted" }, "The timers already match these settings."),
      h("p", { class: "muted" }, "The settings are saved. Apply switches the timers on or off to match them."),
      h("div", { class: "row" }, chBtn("Apply", async () => {
        const pd = v.schedule.post_days;
        if (pd.length && !(await confirmBox("Post by itself on these days?", `From now on the next waiting film is published at ${v.schedule.evening_time} on: ${DAYS.filter(([k]) => pd.includes(k)).map(([, l]) => l).join(", ")}.${DAYS.some(([k]) => perDay(k) === 2) ? ` A second one at ${v.schedule.noon_time} on: ${DAYS.filter(([k]) => perDay(k) === 2).map(([, l]) => l).join(", ")}.` : ""}`, "Apply"))) return;
        const a = await act(() => CAPI.post("/api/channel/timers/apply", {}), "Applied"); if (a) chHaSays(a.ha);
        allCard.replaceChildren(chAllChannels(await API.get("/api/channels/schedule"))); await haCard.reload(); }, "primary"))));
  }
  draw();
}

async function chOtherSettings(body) {
  const R = await CAPI.get("/api/channel/settings"), v = clone(R.settings), me = CH.list.find((c) => c.id === CH.id);
  const series = (await API.get("/api/projects")).filter((p) => p.kind === "series");
  const card = (title, hint, els, patch, after) => body.append(h("div", { class: "card" }, h("h2", {}, title), hint ? h("p", { class: "muted small" }, hint) : null, h("div", { class: "ch-form" }, els),
    h("div", { class: "row" }, chBtn("Save", async () => { const r = await act(() => CAPI.put("/api/channel/settings", patch()), "Saved"); if (r && after) after(); }, "primary"))));
  const info = h("div", { class: "ch-wide" });
  card("Accounts", "Paste the links of this channel's own accounts. A platform without a link is skipped.", [
    field("Instagram link", txt(v.accounts.instagram.link, (x) => (v.accounts.instagram.link = x), { placeholder: "https://www.instagram.com/…" })),
    field("YouTube link", txt(v.accounts.youtube.link, (x) => (v.accounts.youtube.link = x), { placeholder: "https://www.youtube.com/@…" })),
    field("Pinterest username (switch Pinterest on in Schedule → Post to)", txt(v.accounts.pinterest.profile, (x) => (v.accounts.pinterest.profile = x.trim().replace(/^@/, "")))),
    field("Pinterest board (its exact name)", txt(v.accounts.pinterest.board, (x) => (v.accounts.pinterest.board = x))), info],
    () => ({ accounts: { instagram: { link: v.accounts.instagram.link }, youtube: { link: v.accounts.youtube.link }, pinterest: { profile: v.accounts.pinterest.profile, board: v.accounts.pinterest.board } } }), () => render());
  info.append(h("div", { class: "notice" }, h("div", {}, h("b", {}, "Log in once. "), "In the posting browser, add this channel's accounts next to the ones that are there: Instagram → Log into an existing account; Google → Add another account. Don't log the others out. Then check the accounts."),
    h("div", { class: "row", style: { marginTop: "8px" } }, h("a", { href: R.novnc || "http://192.168.0.207:6080", target: "_blank", rel: "noopener" }, h("button", { class: "sm" }, "Open the posting browser")), h("a", { href: chTab("posting") }, h("button", { class: "sm" }, "Check the accounts")))));
  card("What this channel is", "The AI helpers (self-heal, ideas) read this, so they know who the films are for.", [
    field("Name in messages and tasks", txt(v.posting.name, (x) => (v.posting.name = x), { placeholder: me.name })),
    field("Series whose episodes it posts", sel([["", "none"], ...series.map((p) => [p.id, p.title || p.id])], v.series || "", (x) => (v.series = x))),
    field("The channel in a few words", txt(v.about.channel, (x) => (v.about.channel = x))), field("One film in a few words", txt(v.about.film, (x) => (v.about.film = x))),
    h("div", { class: "ch-wide" }, field("Audience, humour, what to avoid", area(v.about.text, (x) => (v.about.text = x), { rows: 6 })))],
    () => ({ posting: { name: v.posting.name }, about: v.about, series: v.series || "" }));
  card("YouTube and Instagram", "", [
    h("div", { class: "ch-wide" }, field("YouTube audience", segmented([["no", "Not made for kids"], ["yes", "Made for kids"]], v.posting.made_for_kids ? "yes" : "no", (x) => (v.posting.made_for_kids = x === "yes")), "YouTube judges each video itself and can override this; the log says so when it does")),
    field("Video language on YouTube", txt(v.posting.language, (x) => (v.posting.language = x))), field("YouTube playlist (empty = none)", txt(v.accounts.youtube.playlist, (x) => (v.accounts.youtube.playlist = x))),
    field("Hashtags added to every Instagram caption", txt((v.posting.ig_tags || []).join(" "), (x) => (v.posting.ig_tags = x.split(/[\s,]+/).filter(Boolean)))), field("Line before the hashtags", txt(v.posting.ig_share_line, (x) => (v.posting.ig_share_line = x))),
     field("Lines in every new film's YouTube description, after its teaser and before the hashtags (subscribe line, fan-made note)", area(v.posting.yt_lines || "", (x) => (v.posting.yt_lines = x), { rows: 4 }))],
    () => ({ posting: { made_for_kids: v.posting.made_for_kids, language: v.posting.language, ig_tags: v.posting.ig_tags, ig_share_line: v.posting.ig_share_line, yt_lines: v.posting.yt_lines || "" }, accounts: { youtube: { playlist: v.accounts.youtube.playlist } } }));
  card("Self-heal", "", [chk("Try to fix a failed post before giving up", v.heal.enabled, (x) => (v.heal.enabled = x)), field("Attempts per platform", num(v.heal.max_attempts, (x) => (v.heal.max_attempts = x ?? 3), { min: 1, max: 6 }))], () => ({ heal: { enabled: v.heal.enabled, max_attempts: v.heal.max_attempts } }));
  const name = h("input", { type: "text", value: me.name });
  body.append(h("div", { class: "card" }, h("h2", {}, "This channel"), h("p", { class: "muted small" }, "AI models and keys are shared by all channels: ", h("a", { href: chTab("settings", CH.main) }, "change them in the first channel's Settings"), "."),
    h("div", { class: "ch-form" }, field("Name in the channel list", name)), h("div", { class: "row" },
      chBtn("Rename", async () => { if (await act(() => API.patch(`/api/channels/${CH.id}`, { name: name.value }), "Renamed")) render(); }, "sm"),
      chBtn(me.archived ? "Bring back" : "Archive…", async () => {
        if (!me.archived && !(await confirmBox(`Archive ${me.name}?`, "The channel leaves the list and its posting timer is switched off. No file and no post is deleted.", "Archive"))) return;
        if (!(await act(() => API.patch(`/api/channels/${CH.id}`, { archived: !me.archived }), me.archived ? "It is back" : "Archived"))) return;
        if (me.archived) render(); else location.hash = "#/channel"; }, "sm"))));
}



// ---- the live picture of the posting browser: ONE shared loop for every picture on the page. It never starts a request while one is still running
// (so slow screenshots are not cancelled), loads the first picture at once, and keeps the old picture when a new one fails.
const CH_PIC = { subs: new Set(), busy: false, url: "", at: 0, timer: null };
async function chPicTick() {
  CH_PIC.timer = null;
  for (const sub of [...CH_PIC.subs]) if (!sub.img.isConnected && Date.now() - sub.born > 4000) CH_PIC.subs.delete(sub);
  if (!CH_PIC.subs.size) return;
  if (document.visibilityState === "visible" && !CH_PIC.busy) {
    CH_PIC.busy = true;
    const ctl = new AbortController(), kill = setTimeout(() => ctl.abort(), 20000);
    try {
      const r = await fetch(chU(`/api/channel/screen.jpg?t=${Date.now()}`), { headers: API.token ? { "x-token": API.token } : {}, signal: ctl.signal, cache: "no-store" });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || `HTTP ${r.status}`);
      const url = URL.createObjectURL(await r.blob()), old = CH_PIC.url;
      CH_PIC.url = url; CH_PIC.at = Date.now();
      for (const sub of CH_PIC.subs) { sub.img.src = url; sub.img.classList.remove("hidden"); sub.onState?.({ ok: true, age: Number(r.headers.get("x-picture-age") || 0) }); }
      if (old) setTimeout(() => URL.revokeObjectURL(old), 5000);
    } catch (e) {
      for (const sub of CH_PIC.subs) sub.onState?.({ ok: false, msg: e.name === "AbortError" ? "the screenshot took too long" : e.message, stale: CH_PIC.url ? Math.round((Date.now() - CH_PIC.at) / 1000) : null });
    } finally { clearTimeout(kill); CH_PIC.busy = false; }
  }
  CH_PIC.timer = setTimeout(chPicTick, 2000);
}
function chLivePicture(onState) {
  const img = h("img", { class: "ch-screen", alt: "live view of the browser", onclick: () => lightbox(img.src) });
  const sub = { img, onState, born: Date.now() };
  CH_PIC.subs.add(sub);
  if (CH_PIC.url) { img.src = CH_PIC.url; onState?.({ ok: true, age: Math.round((Date.now() - CH_PIC.at) / 1000) }); }
  if (!CH_PIC.timer) CH_PIC.timer = setTimeout(chPicTick, 0);
  return img;
}

// ============================================================================================ live run: steps, headline, log, heal, browser picture
const CH_STEP_ICON = { done: "✓", running: "●", failed: "✕", skipped: "–", pending: "○" };
const chAgo = (s) => (s == null ? "" : s < 90 ? `${s} s` : s < 5400 ? `${Math.round(s / 60)} min` : `${(s / 3600).toFixed(1)} h`);
const chRunName = (r) => (!chIsMain() ? ({ make: "Film", noon: "Second post" }[r.slot] || "Post") : { film: "Film 1", film2: "Film 2", noon: "12:35 post", evening: "19:30 post" }[r.slot] || r.slot);

function chRunCard(r, opts = {}) {
  const fin = ["done", "failed", "stopped"].includes(r.state);
  const card = h("div", { class: `card ch-livecard ch-live-${r.state}`, "aria-live": "polite" });
  card.append(h("div", { class: "row between" }, h("b", {}, `${chRunName(r)} · ${chDate(r.day)}${r.slug ? " · " + r.slug : ""}`), chBadge(r.state === "waiting" ? "pending" : r.state, r.state === "waiting" ? "starting" : null)));
  card.append(h("div", { class: `ch-headline ${r.state === "failed" ? "warn-text" : ""}` }, r.headline));
  const meta = [r.started ? `started ${r.started.slice(11, 16)}` : "", r.elapsed_s ? `${fin ? "ran" : "running"} ${chAgo(r.elapsed_s)}` : "", !fin && r.last_update_s != null ? `last update ${chAgo(r.last_update_s)} ago` : "", `step ${r.step_no} of ${r.step_total}`, r.task ? `browser task: ${r.task}` : ""].filter(Boolean);
  card.append(h("div", { class: "small muted" }, meta.join(" · ")));
  if (!fin) card.append(h("div", { class: "ch-barfill-wrap", role: "progressbar", "aria-valuemin": 0, "aria-valuemax": r.step_total, "aria-valuenow": r.step_no - 1 }, h("div", { class: "ch-barfill2", style: { width: `${Math.round(((r.step_no - 1) / r.step_total) * 100)}%` } })));
  card.append(h("ol", { class: "ch-steps" }, r.steps.map((x) => h("li", { class: `ch-step ${x.state}` }, h("span", { class: "ch-stepico", "aria-hidden": "true" }, CH_STEP_ICON[x.state]),
    h("span", { class: "ch-steptext" }, h("b", {}, x.label), h("span", { class: "sr-only" }, ` ${x.state}`), x.note ? h("span", { class: "small muted ch-stepnote" }, ` ${x.note}`) : null, x.at ? h("span", { class: "small faint" }, ` ${x.at.slice(11, 16)}`) : null)))));
  if (r.unit && r.unit.result && r.unit.result !== "success" && r.unit.active === "failed") card.append(h("div", { class: "notice err" }, `systemd: the run unit failed (${r.unit.result}, exit ${r.unit.exit}).`));
  if (r.render && r.render.clips && !fin) card.append(h("div", { class: "small muted" }, `Clips: ${r.render.clips_done}/${r.render.clips} rendered`));
  if (r.heal?.length) card.append(h("div", { class: "ch-heal-list" }, r.heal.map((x) => h("div", { class: "small" }, h("b", {}, `Self-heal ${x.platform} #${x.attempt}: `), (x.diagnosis || "").slice(0, 220), x.action ? h("span", { class: "muted" }, ` → ${x.action}`) : null))));
  // The picture and the log keep their open/closed state and their element between refreshes (no flicker, no re-opening).
  const ui = opts.ui || {};
  if (r.state === "running" && r.kind === "post" && !r.waiting_browser) {
    if (!ui.img) { ui.note = h("div", { class: "small muted" }, "loading the picture…"); ui.img = chLivePicture((st) => { ui.note.textContent = st.ok ? (st.age > 8 ? `picture is ${st.age} s old` : "live") : `${st.msg}${st.stale != null ? ` (showing the picture from ${st.stale} s ago)` : ""}`; ui.note.className = `small ${st.ok ? "muted" : "warn-text"}`; }); ui.img.classList.add("ch-livescreen"); }
    const d = h("details", { open: ui.screenOpen !== false }, h("summary", { class: "small" }, "What the browser shows now (view only)"), ui.img, ui.note);
    d.addEventListener("toggle", () => { ui.screenOpen = d.open; });
    card.append(d);
  }
  const pre = h("pre", { class: "ch-log mono small" }, r.lines.map((l) => `${l.at}  ${l.msg}`).join("\n") || "(nothing logged yet)");
  const ld = h("details", { open: ui.logOpen ?? (opts.openLog || r.state === "failed") }, h("summary", { class: "small" }, "Log lines of this run"), pre);
  ld.addEventListener("toggle", () => { ui.logOpen = ld.open; });
  pre.addEventListener("scroll", () => { ui.logScroll = pre.scrollTop; });
  card.append(ld);
  if (ui.logScroll) requestAnimationFrame(() => { pre.scrollTop = ui.logScroll; });
  if (opts.actions && fin) card.append(h("div", { class: "row" }, opts.actions(r)));
  return card;
}

// Shows the runs that are going now (polls every 3 s while one runs). watch(day, slot) pins a run right after Retry/Run so it is visible at once.
function chLiveBox(host, { onFinish, actions, quiet } = {}) {
  let pinned = null, prev = {}, runs = []; const uis = {};
  const draw = () => {
    host.innerHTML = "";
    const show = runs.filter((r) => r.state === "running" || r.state === "waiting" || (pinned && r.day === pinned.day && r.slot === pinned.slot) || runs.length === 1);
    if (!show.length) return;
    host.append(h("h2", {}, show.some((r) => r.state === "running" || r.state === "waiting") ? "Running now" : "Last run"), ...show.map((r) => chRunCard(r, { actions, openLog: !!pinned, ui: (uis[`${r.day}/${r.slot}`] = uis[`${r.day}/${r.slot}`] || {}) })));
  };
  const poll = async () => {
    let list = await CAPI.get("/api/channel/live");
    if (pinned && !list.some((r) => r.day === pinned.day && r.slot === pinned.slot)) { try { list = [await CAPI.get(`/api/channel/live/${pinned.day}/${pinned.slot}`), ...list]; } catch (e) { /* not there yet */ } }
    for (const r of list) {
      const k = `${r.day}/${r.slot}`, was = prev[k];
      if (was && (was === "running" || was === "waiting") && ["done", "failed", "stopped"].includes(r.state)) { if (!quiet) toast(`${chRunName(r)}: ${r.headline}`, r.state === "failed" ? "err" : "ok"); if (onFinish) await onFinish(r); }
      prev[k] = r.state;
    }
    runs = list; draw();
  };
  const p = chPoller(async () => { await poll(); }, 3);
  return { watch(day, slot) { pinned = { day, slot }; host.scrollIntoView({ behavior: "smooth", block: "start" }); host.innerHTML = ""; host.append(h("div", { class: "notice" }, `Started ${chRunName({ slot })} at ${new Date().toTimeString().slice(0, 5)}: waiting for the first log line…`)); p.refresh(); }, refresh: () => p.refresh() };
}

// a small chip in the Channel header so progress is visible from every sub-tab
function chLiveChip(host) {
  const chip = h("a", { class: "ch-livechip hidden", href: chTab("overview") });
  host.append(chip);
  chPoller(async () => {
    const r = (await CAPI.get("/api/channel/live")).find((x) => x.state === "running");
    if (!r) {
      const j = (await CAPI.get("/api/channel/jobs")).find((x) => x.state === "running" && x.kind !== "cleanup-delete" && !x.kind.startsWith("llm-test"));
      if (!j) { chip.classList.add("hidden"); return; }
      chip.classList.remove("hidden"); chip.href = j.kind === "analytics" || j.kind === "ideas" || j.kind === "judge" ? chTab("analytics") : j.kind.startsWith("cleanup") ? chTab("cleanup") : chTab("posting");
      chip.textContent = `● ${CH_JOB_LABEL[j.kind] || j.kind} · ${chAgo(j.elapsed_s)}${j.browser ? " · " + j.browser.phase : ""}`;
      return;
    }
    chip.classList.remove("hidden"); chip.href = r.kind === "post" ? chTab("posting") : chTab("overview");
    chip.textContent = `● ${chRunName(r)} running · ${r.headline.slice(0, 60)}`;
  }, 5);
}

// ============================================================================================ overview
async function chOverview(body) {
  const top = h("div", { class: "ch-chips", "aria-live": "polite" }), next = h("div", {}), jobs = h("div", { class: "ch-grid" }), logCard = h("div", {}), stories = h("div", {}), timers = h("div", {});
  const liveHost = h("div", {});
  body.append(top, next, liveHost, jobs, logCard, timers, h("h2", {}, "Films"), stories);
  const liveBox = chLiveBox(liveHost, { quiet: false });
  let o = null, logJob = null, logOffset = 0, logText = "";
  const logPre = h("pre", { class: "ch-log mono", tabindex: 0 });
  const JOBS = chIsMain() ? [["film", "Film 1 (04:00)", "film"], ["film2", "Film 2 (weekend)", null], ["noon", "Post 12:35 (weekend)", "noon"], ["evening", "Post 19:30", "evening"]] : [["make", "Today's film", "make"], ["evening", "Today's post", "evening"], ["noon", "Today's second post", "noon"]];
  const unit = (u) => u.replace(/^hahakids-|^mmchan-/, "").replace(".timer", ""), more = () => (chIsMain() ? [chTab("stories"), "Write stories…"] : [chTab("films"), "Films…"]);

  function draw() {
    const today = o.days.find((d) => d.date === o.today) || { film: { state: "pending" }, evening: { state: "pending" }, make: chIsMain() ? null : { state: "pending" } };
    const pre = o.preflight?.results || {}, bad = Object.entries(pre).filter(([, r]) => !r.ok);
    top.innerHTML = "";
    const unset = Object.entries(o.channel.platforms).filter(([, s]) => s === "unset").map(([p]) => CH_PLAT[p]);
    if (unset.length) top.append(h("a", { class: "ch-chip", href: chTab("settings") }, h("small", { class: "muted" }, "Links"), h("span", { class: "badge warn" }, `add ${unset.join(", ")}`)));
    top.append(...JOBS.map(([k, l]) => { const j = today[k]; return j ? h("div", { class: "ch-chip" }, h("small", { class: "muted" }, l), chBadge(j.state)) : null; }),
      h("a", { class: "ch-chip", href: chTab("posting") }, h("small", { class: "muted" }, "Accounts"), !Object.keys(pre).length ? h("span", { class: "badge" }, "not checked") : bad.length ? h("span", { class: "badge err" }, `✕ ${bad.map(([p]) => p).join(", ")}`) : h("span", { class: "badge ok" }, "✓ all signed in")),
      h("a", { class: "ch-chip", href: more()[0] }, h("small", { class: "muted" }, "Queue"), h("span", { class: `badge ${o.queue_left <= o.warn_below ? "warn" : "ok"}` }, `${o.queue_left} waiting`)));
    // the one thing to do next
    next.innerHTML = "";
    const failed = JOBS.map(([k, l]) => [k, l, today[k]]).filter(([, , j]) => j && j.state === "failed");
    const nt = o.timers.find((t) => t.next);
    const msg = failed.length ? `${failed[0][1]} failed: ${failed[0][2].detail || failed[0][2].last}` : o.running.length ? `Running: ${o.running[0].split("/").pop().slice(0, 70)}` :
      o.queue_left <= o.warn_below ? chIsMain() ? `Only ${o.queue_left} films are waiting: write more stories` : o.queue_left ? "One film is waiting" : "No film is waiting" : nt ? `Next: ${unit(nt.unit)} ${chLeft(nt.left_s)} (${nt.next})` : "Nothing scheduled";
    next.append(h("div", { class: `notice ${failed.length ? "err" : o.queue_left <= o.warn_below ? "warn" : ""} ch-next` }, h("div", {}, msg),
      h("div", { class: "row" }, failed.some(([k]) => k === "evening" || k === "noon") ? [h("a", { href: chTab("posting") }, h("button", { class: "primary" }, "Fix the post…"))] : null,
        o.queue_left <= o.warn_below ? h("a", { href: more()[0] }, h("button", { class: "primary" }, more()[1])) : null)));
    // per-job cards
    jobs.innerHTML = "";
    for (const [k, l, ctl] of JOBS) {
      const j = today[k]; if (!j || (k === "make" && o.settings.making?.when === "off" && j.state === "pending")) continue;
      const running = j.state === "running";
      const c = h("div", { class: "card ch-job" }, h("div", { class: "row between" }, h("b", {}, l), chBadge(j.state)), h("div", { class: "small muted ch-clip" }, j.slug || "—"), h("div", { class: "small" }, (j.detail || j.last || "").slice(0, 140)));
      const bar = h("div", { class: "row" });
      if (ctl) {
        const paused = !!o.paused[ctl];
        bar.append(chBtn(paused ? "Resume" : "Pause", async () => { await CAPI.post("/api/channel/pause", { job: ctl, paused: !paused }); await refresh(); }, "sm", paused ? "Scheduled runs happen again" : "Skip this job when its timer fires (the PC still powers off on an HA boot)"));
        bar.append(running ? chBtn("Stop…", async () => { if (await confirmBox(`Stop ${l}?`, "The running job is stopped now. A render in progress is lost; it can be run again later with Run now.", "Stop")) { await act(() => CAPI.post("/api/channel/stop", { job: ctl }), "Stopped"); await refresh(); } }, "sm danger")
          : !chIsMain() && ctl !== "make" ? h("a", { href: chTab("films") }, h("button", { class: "sm" }, "Post a film…")) : chBtn("Run now…", async () => { if (await confirmBox(`Run ${l} now?`, "Starts the job at once, as if its timer had fired. If another channel is posting or making a film, it waits for that to finish first. It refuses when this channel is already running a job.", "Run now")) { const res = await act(() => CAPI.post("/api/channel/run", { job: ctl }), "Started: progress is shown below"); if (res?.slot) liveBox.watch(res.day, res.slot); await refresh(); } }, "sm"));
      }
      bar.append(h("button", { class: "sm ghost", onclick: () => { logJob = `${o.today}/${k}`; logOffset = 0; logText = ""; pull(); } }, "Log"));
      jobs.append(h("div", {}, c, ""), );
      c.append(bar);
    }
    logCard.innerHTML = "";
    logCard.append(progBox);
    logCard.append(h("div", { class: "card" }, h("div", { class: "row between" }, h("b", {}, logJob ? `Log: ${logJob}` : "Log"), h("span", { class: "small muted" }, logJob ? "updates while the page is open" : "tap Log on a job")), logPre));
    timers.innerHTML = "";
    timers.append(h("div", { class: "card" }, h("b", {}, "Timers"), h("div", { class: "ch-timers" }, o.timers.filter((t) => t.next).map((t) => h("div", { class: "row between small" }, h("span", {}, unit(t.unit)), h("span", { class: "muted" }, `${t.next} · ${chLeft(t.left_s)}`)))),
      h("div", { class: "small muted" }, `Disk free ${o.disk.free_gb} GB of ${o.disk.total_gb} GB`, o.disk.free_gb < 60 ? h("a", { href: chTab("cleanup"), style: { marginLeft: "8px" } }, "free some space…") : null)));
    stories.innerHTML = "";
    stories.append(chStoryTable(o.stories, Object.entries(o.channel.platforms).filter(([p, s]) => s === "on" && p !== "pinterest").map(([p]) => ({ instagram: "ig", youtube: "yt" })[p])));
  }
  const progBox = h("div", {});
  function showProgress(r, running) {
    progBox.innerHTML = "";
    if (!r || !r.clips) return;
    const pct = Math.round((r.clips_done / r.clips) * 100), n = r.latest_frame || 0;
    const img = n ? h("img", { class: "ch-prev ch-progimg", alt: `last frame of clip ${n}`, src: chImg(`/api/channel/frame/${encodeURIComponent(r.slug)}?n=${n}&t=${r.clips_done}`), onclick: () => chPlay(r.slug, `${r.slug}: ${r.film ? "film" : `clip ${r.latest_clip}`}`, r.film ? 0 : r.latest_clip) }) : h("div", { class: "ch-prev ch-progimg muted small" }, "first frame appears after clip 1");
    progBox.append(h("div", { class: "card ch-progress" }, img, h("div", { class: "col" },
      h("div", { class: "row between" }, h("b", {}, r.slug), h("span", { class: "small" }, r.film ? "film ready" : `clip ${Math.min(r.clips_done + 1, r.clips)} of ${r.clips}`)),
      h("div", { class: "ch-barfill-wrap", role: "progressbar", "aria-valuenow": pct, "aria-valuemin": 0, "aria-valuemax": 100 }, h("div", { class: "ch-barfill2", style: { width: `${pct}%` } })),
      h("div", { class: "small muted" }, `${r.clips_done}/${r.clips} clips · ${r.planned_s || "?"} s planned`, running ? " · rendering now" : ""),
      h("div", { class: "row" }, r.latest_clip ? h("button", { class: "sm", onclick: () => chPlay(r.slug, `${r.slug}: clip ${r.latest_clip}`, r.latest_clip) }, `▶ clip ${r.latest_clip}`) : null,
        r.film ? h("button", { class: "sm primary", onclick: () => chPlay(r.slug) }, "▶ whole film") : null))));
  }
  async function pull() {
    if (!logJob) return;
    try { const t = await CAPI.get(`/api/channel/tail?job=${encodeURIComponent(logJob)}&since=${logOffset}`); logOffset = t.offset; logText += t.text; logPre.textContent = logText.split("\n").slice(-40).join("\n") + (t.render ? `\n— clips ${t.render.clips_done}/${t.render.clips} ${t.render.last}` : ""); logPre.scrollTop = 1e9; showProgress(t.render, o.running.length > 0); } catch (e) { logPre.textContent = e.message; }
  }
  async function refresh() { o = await CAPI.get("/api/channel/overview"); if (!logJob) { const r = o.days.find((d) => d.date === o.today); const run = r && ["film", "film2", "noon", "evening"].find((k) => r[k]?.state === "running"); if (run) { logJob = `${o.today}/${run}`; } } draw(); await pull(); }
  await refresh();
  chPoller(refresh, 8);
}

// plays the finished film in a modal; works on a phone (inline, with controls)
function chPlay(slug, title, clip = 0) {
  const v = h("video", { class: "ch-video", controls: true, playsinline: true, preload: "metadata", autoplay: true, src: chImg(`/api/channel/video/${encodeURIComponent(slug)}${clip ? `?clip=${clip}` : ""}`) });
  const err = h("p", { class: "warn-text small hidden" }, "This film is not available (not rendered yet, or already cleaned up).");
  v.addEventListener("error", () => { err.classList.remove("hidden"); });
  modal(title || slug, h("div", { class: "col ch-player" }, v, err), [], true);
}

function chStoryTable(rows, need = ["ig", "yt"]) {          // need: the platforms this channel posts to
  if (!rows.length) return h("div", { class: "empty" }, "No films yet.");
  const t = h("table", { class: "ch-table" }, h("thead", {}, h("tr", {}, ["Date", "Film", "State", "Length", "Check", "Instagram", "YouTube", "Pinterest"].map((x) => h("th", {}, x)))));
  const tb = h("tbody", {});
  for (const r of rows) {
    const p = r.posted || {}, recent = (Date.now() - new Date(r.date + "T00:00:00").getTime()) < 3 * 86400e3, failedPost = recent && r.status === "done" && need.some((k) => !p[k]);
    tb.append(h("tr", { class: failedPost ? "bad" : "" },
      h("td", { "data-label": "Date" }, chDate(r.date)), h("td", { "data-label": "Film", class: "ch-slug" }, h("b", {}, r.slug), r.status === "done" || r.film_mb ? h("button", { class: "sm ghost ch-play", "aria-label": `play ${r.slug}`, title: "play the film", onclick: () => chPlay(r.slug) }, "▶") : null, r.slot === "film2" ? h("span", { class: "badge info" }, "film 2") : null),
      h("td", { "data-label": "State" }, chBadge(r.status), r.clips ? h("small", { class: "muted" }, ` ${r.clips_done}/${r.clips} clips`) : null),
      h("td", { "data-label": "Length" }, r.planned_s ? `${r.planned_s}s${r.film_mb ? ` · ${r.film_mb} MB` : ""}` : r.film_mb ? `${r.film_mb} MB` : "–"),
      h("td", { "data-label": "Check", class: "small" }, (r.listen || r.review || "–").slice(0, 110)),
      h("td", { "data-label": "Instagram" }, chLink(p.ig, "Reel")), h("td", { "data-label": "YouTube" }, chLink(p.yt, "Short")), h("td", { "data-label": "Pinterest" }, chLink(p.pin, "Pin"))));
  }
  t.append(tb);
  return h("div", { class: "ch-table-wrap" }, t);
}

// ============================================================================================ stories
async function chStories(body) {
  const qBox = h("div", {}), calBox = h("div", {}), wBox = h("div", {});
  body.append(h("div", { class: "card" }, h("h2", {}, "Write new stories"), wBox), h("h2", {}, "Next 21 days"), calBox, h("h2", {}, "Queue"), qBox);
  let S = null, pickEntry = null;
  const waiting = () => S.queue.filter((e) => e.state === "waiting" || e.state === "held");

  function writerForm() {
    const v = { engine: S.engine_default, hint: "", count: 1 };
    wBox.innerHTML = "";
    wBox.append(h("div", { class: "ch-form" }, field("Engine", sel([["legacy", "Legacy (film.py → 2-pass render)"], ["moviemaker", "Movie-maker project"]], v.engine, (x) => (v.engine = x))),
      field("How many", num(1, (x) => (v.count = x || 1), { min: 1, max: 5 })), field("Hint (optional)", area("", (x) => (v.hint = x), { rows: 2, placeholder: "e.g. a rhyme every mother sings, made literally true" })),
      chBtn("Write as drafts", async () => { const r = await act(() => CAPI.post("/api/channel/writer/start", v), "The writer started; the drafts appear in the queue"); await load(); }, "primary")),
      h("div", { class: "small muted" }, "Drafts are never posted until you open them and press “Approve → ready”."),
      S.writers.length ? h("div", { class: "ch-writers" }, S.writers.slice(0, 5).map((w) => h("div", { class: "row between small" }, h("span", {}, `${w.started?.slice(5, 16) || ""} · ${w.engine} · ${w.kind}`), chBadge(w.state === "done" ? "done" : w.state === "failed" ? "failed" : "running"), h("span", { class: "muted ch-clip" }, (w.message || "").slice(0, 120))))) : null);
  }
  function calendar() {
    calBox.innerHTML = "";
    if (pickEntry) calBox.append(h("div", { class: "notice acc" }, `Tap a day to run “${pickEntry}” then`, h("button", { class: "sm ghost", onclick: () => { pickEntry = null; calendar(); } }, "Cancel")));
    const grid = h("div", { class: "ch-cal" });
    for (const d of S.predict) {
      const cell = h("div", { class: `ch-day ${pickEntry ? "pickable" : ""}` }, h("div", { class: "ch-dayhead" }, chDate(d.date)));
      for (const s of d.slots) {
        const pinned = S.schedule.pins[d.date]?.[String(s.slot)];
        const row = h("div", { class: "ch-slot" }, h("small", { class: "muted" }, d.slots.length > 1 ? `#${s.slot}` : ""), h("span", { class: `ch-slotname ${s.entry ? "" : "faint"}`, title: s.reason }, pinned ? "📌 " : "", s.entry || (s.pinned ? `⚠ ${s.pinned}` : "empty")),
          h("span", { class: "ch-slotbtns" }, pinned ? h("button", { class: "sm ghost", "aria-label": "unpin", title: "unpin", onclick: async (e) => { e.stopPropagation(); await act(() => CAPI.put("/api/channel/schedule/pin", { date: d.date, slot: s.slot, entry: null })); await load(); } }, "×") : null,
            h("button", { class: "sm ghost", "aria-label": "choose the film", title: "choose the film for this slot", onclick: (e) => { e.stopPropagation(); choose(d.date, s.slot); } }, "✎")));
        row.addEventListener("click", async () => { if (pickEntry) { await act(() => CAPI.put("/api/channel/schedule/pin", { date: d.date, slot: s.slot, entry: pickEntry }), "Pinned"); pickEntry = null; await load(); } });
        cell.append(row);
        if (!s.entry && !s.pinned) cell.append(h("div", { class: "small warn-text" }, "queue empty"));
      }
      grid.append(cell);
    }
    calBox.append(grid);
  }
  function choose(date, slot) {
    const pick = sel([["", "(automatic: the next film in order)"], ...waiting().map((e) => [e.entry, `${e.entry} (${e.engine})`])], S.schedule.pins[date]?.[String(slot)] || "");
    modal(`${chDate(date)}, film ${slot}`, h("div", { class: "col" }, h("p", { class: "muted" }, "Pin a film to this date, or leave it automatic. A pinned film is not taken earlier."), pick),
      [["Save", async () => { await act(() => CAPI.put("/api/channel/schedule/pin", { date, slot, entry: pick.value || null }), "Saved"); await load(); }, "primary"]]);
  }
  function queue() {
    qBox.innerHTML = "";
    const list = h("div", { class: "ch-queue" });
    S.queue.filter((e) => !["done", "rejected"].includes(e.state)).forEach((e, i, arr) => {
      const move = async (dir) => { const names = S.queue.map((x) => x.entry); const a = names.indexOf(e.entry), b = names.indexOf(arr[i + dir]?.entry); if (b < 0) return; [names[a], names[b]] = [names[b], names[a]]; await CAPI.put("/api/channel/schedule/order", { order: names }); await load(); };
      list.append(h("div", { class: "card ch-q" }, h("div", { class: "row between" }, h("b", { class: "ch-slug" }, e.entry), h("span", { class: "row" }, e.film ? h("button", { class: "sm ghost ch-play", "aria-label": `play ${e.slug}`, title: "play the rendered film", onclick: () => chPlay(e.slug, e.entry) }, "▶") : null, h("span", { class: "badge" }, e.engine), chBadge(e.state === "skipped" ? "skippedq" : e.state))),
        e.pins.length ? h("div", { class: "small" }, "📌 ", e.pins.map((p) => p.replace("#", " film ")).join(", ")) : null,
        h("div", { class: "row" }, h("button", { class: "sm", "aria-label": "move up", disabled: i === 0, onclick: () => move(-1) }, "↑"), h("button", { class: "sm", "aria-label": "move down", disabled: i === arr.length - 1, onclick: () => move(1) }, "↓"),
          e.state === "waiting" || e.state === "held" ? [h("button", { class: "sm", onclick: () => { pickEntry = e.entry; calendar(); calBox.scrollIntoView({ behavior: "smooth" }); } }, "Pin to a date…"),
            chBtn(e.state === "held" ? "Unhold" : "Hold", async () => { await CAPI.post("/api/channel/schedule/hold", { entry: e.entry, held: e.state !== "held" }); await load(); }, "sm")] : null,
          h("button", { class: "sm", onclick: () => detail(e) }, e.state === "draft" || e.state === "no-plan" ? "Open / approve…" : "Open…"),
          e.state !== "draft" ? h("button", { class: "sm danger", onclick: async () => { const why = h("input", { type: "text", placeholder: "why" }); modal(`Reject ${e.entry}?`, h("div", { class: "col" }, h("p", { class: "muted" }, "It is never taken again (the folder stays)."), why), [["Reject", async () => { if (!why.value.trim()) { toast("Give a reason", "err"); return false; } await act(() => CAPI.post(`/api/channel/queue/${e.entry}/reject`, { reason: why.value })); await load(); }, "danger"]]); } }, "Reject…") : null)));
    });
    qBox.append(list);
  }
  async function detail(e) {
    const d = await CAPI.get(`/api/channel/queue/${e.entry}`);
    const out = h("pre", { class: "ch-log mono hidden" });
    const show = (t) => { out.classList.remove("hidden"); out.textContent = t; };
    const tabs = { Story: d.story || "(not built yet: press Build)", Kit: d.youtube_md || "–", "Tamil check": d.tamil_check || "–", [d.mm_json ? "mm.json" : "film.py"]: d.mm_json || d.film_py || "–" };
    const view = h("pre", { class: "ch-log mono", style: { maxHeight: "40vh" } }, tabs.Story);
    modal(e.entry, h("div", { class: "col" }, h("div", { class: "row" }, Object.keys(tabs).map((k) => h("button", { class: "sm", onclick: () => (view.textContent = tabs[k]) }, k))), view, out,
      h("div", { class: "row" }, !d.mm_json ? chBtn("Build", async () => { const r = await CAPI.post(`/api/channel/queue/${e.entry}/build`); show((r.ok ? "built\n" : "FAILED\n") + r.output); }, "sm") : null,
        chBtn("Run checks", async () => { const r = await CAPI.post(`/api/channel/queue/${e.entry}/checks`); show((r.ok ? "PASS\n" : "FAIL\n") + r.output); }, "sm"))),
      [["Approve → ready", async () => { await act(() => CAPI.post(`/api/channel/queue/${e.entry}/approve`), "Marked ready: it joins the queue"); await load(); }, "primary"]], true);
  }
  async function load() { S = await CAPI.get("/api/channel/schedule"); writerForm(); calendar(); queue(); }
  await load();
  chPoller(async () => { const w = await CAPI.get("/api/channel/writer"); if (w.some((x) => x.state === "running" || x.state === "queued") || JSON.stringify(w.map((x) => x.state)) !== JSON.stringify(S.writers.map((x) => x.state))) await load(); }, 10);
}

// ============================================================================================ schedule
async function chSchedule(body) {
  const R = await CAPI.get("/api/channel/settings");
  const s = R.settings, v = clone({ schedule: s.schedule, platforms: s.platforms });
  const DAYS = [["mon", "Mon"], ["tue", "Tue"], ["wed", "Wed"], ["thu", "Thu"], ["fri", "Fri"], ["sat", "Sat"], ["sun", "Sun"]];
  const time = (key, label) => field(label, h("input", { type: "time", value: v.schedule[key], onchange: (e) => (v.schedule[key] = e.target.value) }));
  const out = h("div", {}), haCard = chHaCard();
  body.append(h("div", { class: "card" }, h("h2", {}, "When things run"),
    h("div", { class: "ch-form" }, time("film_time", "Film (render starts)"), time("evening_time", "Post every day"), time("noon_time", "Second post (days with two films)"),
      field("PC power-on lead (minutes)", num(v.schedule.ha_lead_min, (x) => (v.schedule.ha_lead_min = x ?? 5), { min: 0, max: 30 }), "Home Assistant switches the PC on this long before a job")),
    h("h3", {}, "Films per day"), h("div", { class: "ch-days" }, DAYS.map(([k, l]) => h("div", { class: "col ch-daypick" }, h("b", {}, l), segmented([[1, "1"], [2, "2"]], v.schedule.films_per_day[k], (x) => (v.schedule.films_per_day[k] = Number(x)))))),
    h("p", { class: "muted small" }, "Two films on a day: the second one is made right after the first and posted at the second post time."),
    h("h3", {}, "Post to"), h("div", { class: "row" }, ["instagram", "youtube", "pinterest"].map((p) => chk(p[0].toUpperCase() + p.slice(1), v.platforms[p], (x) => (v.platforms[p] = x)))),
    h("div", { class: "row", style: { marginTop: "12px" } }, chBtn("Preview changes", preview, "primary"))), out, haCard);
  API.get("/api/channels/schedule").then((all) => { if (all.length > 1) body.append(chAllChannels(all)); }).catch(() => {});
  async function preview() {
    await act(() => CAPI.put("/api/channel/settings", { schedule: v.schedule, platforms: v.platforms }));
    const r = await CAPI.post("/api/channel/timers/preview", {});
    out.innerHTML = "";
    out.append(h("div", { class: "card" }, h("h2", {}, "What will change"), r.diff.length ? r.diff.map((d) => h("div", {}, h("b", {}, d.unit), h("pre", { class: "ch-log mono" }, d.diff))) : h("p", { class: "muted" }, "The timers already match these settings."),
      h("p", { class: r.ha.enabled ? "muted" : "warn-text" }, r.ha.enabled ? "Home Assistant's switch-on times are rebuilt to match." : "Home Assistant sync is OFF: the PC will not wake at the new times by itself (turn it on in Settings → Home Assistant)."),
      h("div", { class: "row" }, chBtn("Apply", async () => { if (!(await confirmBox("Apply the schedule?", "The systemd timers are rewritten now (backups are kept) and Home Assistant is updated.", "Apply"))) return; const a = await act(() => CAPI.post("/api/channel/timers/apply", {}), "Applied"); if (!a) return; chHaSays(a.ha); await haCard.reload(); }, "primary", "Rewrites the timers"))));
  }
}

// ============================================================================================ posting
async function chPosting(body) {
  let P = await CAPI.get("/api/channel/posting");
  const accBox = h("div", {}), screenBox = h("div", {}), runs = h("div", {});
  const liveHost = h("div", {}); let liveBox = null;
  body.append(liveHost, h("h2", {}, "Accounts"), accBox, h("h2", {}, "Live view of the posting browser"), screenBox, h("h2", {}, "Recent posts"), runs);
  const postName = (slot) => (!chIsMain() ? (slot === "noon" ? "second post" : "post") : slot === "evening" ? "19:30 post" : "12:35 post");
  const PL = [["instagram", "Instagram", [["handle", "Profile (handle)"], ["profile_url", "Profile URL"]]], ["youtube", "YouTube", [["channel_name", "Channel name"], ["handle", "Handle"], ["channel_id", "Channel id"], ["playlist", "Playlist"]]], ["pinterest", "Pinterest", [["profile", "Profile"], ["board", "Board"]]]];

  function accounts() {
    accBox.innerHTML = "";
    const res = P.preflight?.results || {};
    accBox.append(h("div", { class: "row between" }, h("span", { class: "muted small" }, P.preflight?.when ? `Last check ${P.preflight.when}` : "Never checked"),
      h("span", { class: "row" }, chBtn("Check accounts now", async () => { const j = await CAPI.post("/api/channel/preflight", {}); await chWatch(j, "Checking the accounts (a read-only browser task, about 2-5 minutes)", async () => { P = await CAPI.get("/api/channel/posting"); accounts(); }); }, "primary"),
        chBtn("Detect what Chrome is signed in to", async () => { const j = await CAPI.post("/api/channel/accounts/detect"); await chWatch(j, "Looking at the signed-in accounts", async () => { P = await CAPI.get("/api/channel/posting"); accounts(); }); }, "sm"))),
      h("p", { class: "muted small" }, CH.list.length > 1 ? "Before every post the browser checks that this channel's accounts are open, and switches to them if another channel's are. If the right account cannot be opened, nothing is posted to that platform and you get a Discord message." : "Before every post the browser checks each platform: signed in, the right channel, allowed to post. A failure is reported in the log and the Discord message. Turn on “do NOT post when the check fails” in Settings to skip that platform instead (the self-heal then tries to fix it); the others still post."));
    const grid = h("div", { class: "ch-grid" });
    for (const [key, label, fields] of PL) {
      if (!chIsMain() && P.platforms[key] !== "on") { if (P.platforms[key] === "unset") grid.append(h("div", { class: "card" }, h("div", { class: "row between" }, h("b", {}, label), h("span", { class: "badge" }, "not set up")), h("p", { class: "small muted" }, "No account link yet, so this platform is skipped."), h("a", { href: chTab("settings") }, h("button", { class: "sm" }, "Add the link")))); continue; }
      const r = res[key], a = clone(P.accounts[key]);
      const found = (P.detected?.accounts || []).filter((x) => x.platform === key);
      grid.append(h("div", { class: "card" }, h("div", { class: "row between" }, h("b", {}, label), r ? (r.ok ? h("span", { class: "badge ok" }, "✓ ready to post") : h("span", { class: "badge err" }, "✕ not ready")) : h("span", { class: "badge" }, "not checked")),
        r?.needs_login ? h("div", { class: "notice warn" }, h("b", {}, "Log in once. "), "This account is not signed in in the posting browser. Add it next to the others, then check again. ", h("a", { href: P.novnc, target: "_blank", rel: "noopener" }, "Open the posting browser")) : r && !r.ok ? h("div", { class: "small warn-text" }, r.detail || "no detail", r.account_seen ? ` (saw: ${r.account_seen})` : "") : r ? h("div", { class: "small muted" }, `Signed in as ${r.account_seen || "?"}`) : null,
        ...(chIsMain() ? fields.map(([f, l]) => field(l, txt(a[f], (x) => (a[f] = x)))) : [h("div", { class: "small" }, chLink(a.link, a.handle ? `@${a.handle.replace(/^@/, "")}` : a.channel_name || a.link)), key === "youtube" && !a.channel_id ? h("div", { class: "small muted" }, "The channel id is read in the first successful check.") : null]),
        chIsMain() && found.length ? field("Found in Chrome", sel([["", "pick to fill in…"], ...found.map((x, i) => [String(i), `${x.kind || ""} ${x.name || ""} ${x.handle || ""}`])], "", (i) => { const x = found[Number(i)]; if (!x) return; if (key === "youtube" && x.kind === "channel") Object.assign(a, { channel_name: x.name, handle: x.handle || a.handle, channel_id: x.id || a.channel_id }); else if (key === "instagram") Object.assign(a, { handle: (x.handle || x.name || "").replace(/^@/, ""), profile_url: `https://www.instagram.com/${(x.handle || x.name || "").replace(/^@/, "")}/` }); else if (key === "pinterest") (x.kind === "board" ? (a.board = x.name) : (a.profile = (x.handle || x.name).replace(/^@/, ""))); toast("Filled in: press Save to keep it"); })) : null,
        !chIsMain() ? null : chBtn("Save", async () => { await act(() => CAPI.put("/api/channel/settings", { accounts: { [key]: a } }), "Saved. Press “Check accounts now” to verify"); }, "sm")));
    }
    accBox.append(grid);
  }
  function screen() {
    screenBox.innerHTML = "";
    const info = h("div", { class: "small muted ch-clip" }), badge = h("span", { class: "badge" }, "loading…");
    const img = chLivePicture((st) => { badge.textContent = st.ok ? (st.age > 8 ? `${st.age} s old` : "live · 2 s") : "no picture"; badge.className = `badge ${st.ok ? (st.age > 8 ? "warn" : "ok") : "err"}`; if (!st.ok) info.textContent = `${st.msg}${st.stale != null ? ` (showing the picture from ${st.stale} s ago)` : ""}`; });
    const card = h("div", { class: "card" }, h("div", { class: "row between" }, h("span", { class: "small muted" }, "View only. No clicks reach the browser."), badge), img, info);
    screenBox.append(card);
    chPoller(async () => { const i = await CAPI.get("/api/channel/screen/info"); info.textContent = i.busy ? `Working: ${i.processes.join(" · ")}` : i.newest_report ? `Idle. Last report: ${i.newest_report.name} (${Math.round(i.newest_report.age_s / 60)} min ago)` : "Idle"; }, 6);
  }
  function runList() {
    runs.innerHTML = "";
    for (const r of P.runs) {
      const fail = r.state === "failed", p = r.posted || {};
      const card = h("div", { class: `card ch-run ${fail ? "bad" : ""}` }, h("div", { class: "row between" }, h("b", {}, `${chDate(r.date)} · ${postName(r.slot)}`), chBadge(r.state)),
        h("div", { class: "small muted ch-clip" }, r.slug || "—"), h("div", { class: "row small" }, [["Instagram", p.ig, "instagram"], ["YouTube", p.yt, "youtube"], ["Pinterest", p.pin, "pinterest"]].filter(([, u, k]) => u || chIsMain() || P.platforms[k] === "on").map(([l, u]) => u ? h("a", { href: u, target: "_blank", rel: "noopener" }, `✓ ${l}`) : h("span", { class: fail ? "warn-text" : "faint" }, `✕ ${l}`))),
        r.detail ? h("div", { class: "small" }, r.detail.slice(0, 200)) : null);
      if (r.heal?.length) card.append(h("details", {}, h("summary", { class: "small" }, `Self-heal: ${r.heal.length} step${r.heal.length > 1 ? "s" : ""}`), r.heal.map((x) => h("div", { class: "ch-heal" }, h("div", { class: "row small" }, h("b", {}, `${x.platform} #${x.attempt}`), h("span", { class: "badge" }, x.action), h("span", { class: "muted" }, x.result || "")), h("div", { class: "small muted" }, x.diagnosis), x.shot ? h("img", { class: "ch-shot", loading: "lazy", alt: "what the browser showed", src: chImg(`/api/channel/heal-shot?path=${encodeURIComponent(x.shot)}`), onclick: (e) => lightbox(e.target.src) }) : null))));
      if (fail || ["skipped", "pending", "stopped"].includes(r.state)) card.append(h("div", { class: "row" }, chBtn("Retry now…", async () => { if (await confirmBox("Retry now?", "Runs the post again for this film and posts only what is missing.", "Retry")) { const res = await act(() => CAPI.post("/api/channel/retry", { day: r.date, slot: r.slot }), "Started: watch the progress at the top"); liveBox.watch(res?.day || r.date, res?.slot || r.slot); } }, "sm"),
        h("button", { class: "sm primary", onclick: () => reschedule(r) }, "Reschedule…")));
      runs.append(card);
    }
    if (!P.runs.length) runs.append(h("div", { class: "empty" }, "No posts yet."));
  }
  function reschedule(r) {
    const d = new Date(Date.now() + 3600e3); d.setMinutes(0, 0, 0);
    const inp = h("input", { type: "datetime-local", value: new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16) });
    modal("Reschedule the post", h("div", { class: "col" }, h("p", { class: "muted" }, `Posts ${r.slug || "the film"} (only the platforms still missing) at the time you pick. ${chIsMain() ? "If Home Assistant sync is on, the PC is woken for it." : "The PC must be on then."}`), inp),
      [["Schedule", async () => { await act(() => CAPI.post("/api/channel/repost", { day: r.date, slot: r.slot, at: inp.value.replace("T", " ") }), "Scheduled"); }, "primary"]]);
  }
  accounts(); screen(); runList();
  const again = (r) => [chBtn("Retry now…", async () => { if (await confirmBox("Retry now?", "Runs the post again for this film and posts only what is missing.", "Retry")) { const res = await act(() => CAPI.post("/api/channel/retry", { day: r.day, slot: r.slot }), "Started: watch the progress at the top"); liveBox.watch(res?.day || r.day, res?.slot || r.slot); } }, "sm"),
    h("button", { class: "sm primary", onclick: () => reschedule({ date: r.day, slot: r.slot, slug: r.slug }) }, "Reschedule…")];
  liveBox = chLiveBox(liveHost, { onFinish: async () => { P = await CAPI.get("/api/channel/posting"); runList(); }, actions: (r) => (["failed", "stopped"].includes(r.state) && r.kind === "post" ? again(r) : null) });
  chPoller(async () => { P = await CAPI.get("/api/channel/posting"); runList(); }, 15);
}

// ============================================================================================ analytics
async function chAnalytics(body) {
  let A = await CAPI.get("/api/channel/analytics");
  const top = h("div", { class: "row" }), chart = h("div", { class: "card" }), table = h("div", {}), exps = h("div", {}), ideas = h("div", {});
  body.append(top, chart, h("h2", {}, "Experiments"), exps, h("h2", {}, "Ideas from the numbers"), ideas, h("h2", {}, "Films"), table);
  async function reload() { A = await CAPI.get("/api/channel/analytics"); draw(); }
  const fmt = (n) => (n == null ? "–" : n >= 1000 ? (n / 1000).toFixed(1) + "K" : String(n));
  function draw() {
    top.innerHTML = ""; top.append(chBtn("Sync numbers now", async () => { const j = await CAPI.post("/api/channel/analytics/sync", { scope: "recent" }); await chWatch(j, "Reading Instagram and YouTube (a read-only browser task, 5-15 minutes)", reload); }, "primary"),
      chBtn("Suggest ideas", async () => { const j = await CAPI.post("/api/channel/ideas/propose", { n: 5 }); await chWatch(j, "The analyst is thinking", reload); }, ""),
      A.due.length ? chBtn(`Judge ${A.due.length} due experiment${A.due.length > 1 ? "s" : ""}`, async () => { const j = await CAPI.post("/api/channel/experiments/judge"); await chWatch(j, "Judging", reload); }, "") : null);
    // bar chart: Instagram views per film (best first); accessible table below
    const rows = A.rows.filter((r) => r.ig.views != null).slice(0, 14), max = Math.max(1, ...rows.map((r) => r.ig.views));
    chart.innerHTML = ""; chart.append(h("b", {}, "Instagram views per film"), rows.length ? h("div", { class: "ch-bars", role: "img", "aria-label": "bar chart of Instagram views per film" }, rows.map((r) => h("div", { class: "ch-bar" }, h("span", { class: "ch-barlabel ch-clip" }, r.slug), h("span", { class: "ch-barfill", style: { width: `${Math.max(2, (r.ig.views / max) * 100)}%` } }), h("span", { class: "mono small" }, fmt(r.ig.views))))) : h("p", { class: "muted" }, "No numbers yet: press “Sync numbers now”."));
    if (!chIsMain()) {                                       // what the owner judges this channel by: did people stay, share, follow
      const pc = (x) => (x == null ? "–" : `${x}%`), sec = (x) => (x == null ? "–" : `${x} s`);
      const cols = [["Film", (r) => h("b", {}, r.slug)], ["IG views", (r) => fmt(r.ig.views)], ["IG stayed past 3 s", (r) => pc(r.ig.viewed_pct)], ["IG average watch", (r) => sec(r.ig.avg_watch_s)], ["IG shares", (r) => r.ig.shares ?? "–"], ["IG follows", (r) => r.ig.follows ?? "–"],
        ["YT views", (r) => fmt(r.yt.views)], ["YT viewed (not swiped)", (r) => pc(r.yt.viewed_pct)], ["YT average watch", (r) => sec(r.yt.avg_watch_s)], ["YT new subscribers", (r) => r.yt.follows ?? "–"]];
      table.innerHTML = ""; table.append(h("div", { class: "ch-table-wrap" }, h("table", { class: "ch-table" }, h("thead", {}, h("tr", {}, cols.map(([c]) => h("th", {}, c)))), h("tbody", {}, A.rows.map((r) => h("tr", {}, cols.map(([c, f]) => h("td", { "data-label": c }, f(r)))))))));
    }
    const t = h("table", { class: "ch-table" }, h("thead", {}, h("tr", {}, ["Film", "IG views", "Viewers", "Views/viewer", "Saves", "Shares", "Followers %", "YT views"].map((x) => h("th", {}, x)))));
    const tb = h("tbody", {}); A.rows.forEach((r) => tb.append(h("tr", {}, h("td", { "data-label": "Film", class: "ch-slug" }, h("b", {}, r.slug)), h("td", { "data-label": "IG views" }, fmt(r.ig.views)), h("td", { "data-label": "Viewers" }, fmt(r.ig.viewers)), h("td", { "data-label": "Views/viewer" }, r.views_per_viewer ?? "–"), h("td", { "data-label": "Saves" }, r.ig.saves ?? "–"), h("td", { "data-label": "Shares" }, r.ig.shares ?? "–"), h("td", { "data-label": "Followers %" }, r.ig.followers_pct ?? "–"), h("td", { "data-label": "YT views" }, fmt(r.yt.views)))));
    t.append(tb); if (chIsMain()) { table.innerHTML = ""; table.append(h("div", { class: "ch-table-wrap" }, t)); }
    exps.innerHTML = ""; exps.append(...A.experiments.map((e) => h("div", { class: "card" }, h("div", { class: "row between" }, h("b", {}, e.slug), e.verdict ? h("span", { class: `badge ${e.verdict.verdict === "supports" ? "ok" : e.verdict.verdict === "did_not_help" ? "err" : "warn"}` }, e.verdict.verdict) : A.due.includes(e.id) ? h("span", { class: "badge acc" }, "due") : h("span", { class: "badge" }, "open")),
      h("div", { class: "small" }, e.hypothesis), h("div", { class: "small muted" }, `Measure: ${e.metric}`), e.verdict ? h("div", { class: "small" }, e.verdict.summary, " ", h("i", {}, e.verdict.recommendation)) : null)));
    ideas.innerHTML = ""; const live = A.ideas.filter((i) => i.status !== "dismissed");
    ideas.append(...(live.length ? live.map((i) => h("div", { class: "card" }, h("div", { class: "row between" }, h("b", {}, i.title), i.is_experiment ? h("span", { class: "badge acc" }, "experiment") : null, i.status !== "new" ? h("span", { class: "badge" }, i.status) : null),
      h("div", { class: "small" }, i.hint), h("div", { class: "small muted" }, `Why: ${i.why_from_data || ""}`),
      i.status === "new" ? h("div", { class: "row" }, !chIsMain() ? h("button", { class: "sm primary", onclick: async () => { await navigator.clipboard?.writeText(i.hint).catch(() => {}); toast("Idea copied: paste it as the episode's hint", "ok"); } }, "Copy the idea") : chBtn("Write as a draft", async () => { await act(() => CAPI.post(`/api/channel/ideas/${i.id}/draft`, {}), "The writer started: the draft appears under Stories"); await reload(); }, "sm primary"), chBtn("Dismiss", async () => { await CAPI.post(`/api/channel/ideas/${i.id}/dismiss`); await reload(); }, "sm")) : null)) : [h("div", { class: "muted" }, "No ideas yet: press “Suggest ideas” (needs numbers from a sync).")]));
  }
  draw();
}

// ============================================================================================ cleanup
async function chCleanup(body) {
  let C = await CAPI.get("/api/channel/cleanup");
  const box = h("div", {});
  body.append(box);
  function draw() {
    box.innerHTML = "";
    const sc = C.scan || {}, films = sc.films || [], extras = sc.extras || [], picked = new Set();
    const eligible = films.filter((f) => f.eligible);
    const everything = [...eligible.flatMap((f) => f.paths), ...extras];
    const total = h("b", {}), del = h("button", { class: "danger", disabled: true }, "Delete selected…");
    const boxes = [];                                  // {el, paths}: every checkbox knows which paths it stands for
    const sync = () => {
      for (const b of boxes) { const n = b.paths.filter((p) => picked.has(p)).length; b.el.checked = n > 0 && n === b.paths.length; b.el.indeterminate = n > 0 && n < b.paths.length; }
      const sel = everything.filter((x) => picked.has(x.path)), bytes = sel.reduce((a, x) => a + x.bytes, 0);
      total.textContent = `${sel.length} of ${everything.length} files selected · ${chMB(bytes)}`; del.disabled = !sel.length;
    };
    const setPicked = (list, on) => { list.forEach((p) => (on ? picked.add(p) : picked.delete(p))); sync(); };
    const cb = (list, extra = {}) => { const el = h("input", { type: "checkbox", onchange: () => setPicked(list, el.checked), ...extra }); boxes.push({ el, paths: list }); return el; };
    const allPaths = everything.map((x) => x.path);
    box.append(h("div", { class: "card" }, h("div", { class: "row between" }, h("span", {}, `Disk free: ${C.disk.free_gb} GB of ${C.disk.total_gb} GB`), chBtn("Scan now", async () => { const j = await CAPI.post("/api/channel/cleanup/scan"); await chWatch(j, "Scanning (compares the film checksums)", async () => { C = await CAPI.get("/api/channel/cleanup"); draw(); }); }, "primary")),
      h("p", { class: "muted small" }, chIsMain() ? "Only films that are posted on every platform and copied to the storage box (checksum verified) are offered. The videos on YouTube and Instagram are never touched. Last scan: " : "Only this channel's films that are posted on every platform it posts to, and still exist in their movie-maker project (checksum verified), are offered. The posted videos and the projects are never touched. Last scan: ", sc.when || "never")));
    if (!films.length && !extras.length) return;
    if (everything.length) {
      const master = cb(allPaths, { "aria-label": "select all files" });
      box.append(h("div", { class: "card ch-selbar row between" }, h("label", { class: "row" }, master, h("b", {}, "All files")),
        h("span", { class: "row" }, h("button", { class: "sm", onclick: () => setPicked(allPaths, true) }, "Select all"), h("button", { class: "sm ghost", onclick: () => setPicked(allPaths, false) }, "Select none"),
          extras.length ? h("button", { class: "sm ghost", onclick: () => setPicked(extras.map((x) => x.path), true) }, "All old encodes") : null)));
    }
    const list = h("div", { class: "col" });
    for (const f of eligible) {
      const ps = f.paths.map((p) => p.path);
      list.append(h("div", { class: "card" }, h("label", { class: "row between" }, h("span", { class: "row" }, cb(ps, { "aria-label": `select ${f.slug}` }), h("b", {}, f.slug)), h("span", { class: "muted" }, `${f.paths.length} files · ${chMB(f.bytes)}`)),
        h("details", {}, h("summary", { class: "small muted" }, "files"), f.paths.map((p) => h("label", { class: "row small ch-fileline" }, cb([p.path]), h("span", { class: "ch-clip" }, p.path.replace("/root/temp/movie-maker/", "") + ` (${chMB(p.bytes)})`))))));
    }
    if (extras.length) list.append(h("div", { class: "card" }, h("label", { class: "row" }, cb(extras.map((x) => x.path), { "aria-label": "select all old encodes" }), h("b", {}, "Old encodes")),
      extras.map((x) => h("label", { class: "row small ch-fileline" }, cb([x.path]), h("span", { class: "ch-clip" }, `${x.path.split("/").slice(-2).join("/")} (${chMB(x.bytes)}) · ${x.why}`)))));
    list.append(h("div", { class: "card" }, h("b", { class: "muted" }, "Kept"), films.filter((f) => !f.eligible).map((f) => h("div", { class: "row between small" }, h("span", {}, f.slug), h("span", { class: "muted ch-clip" }, f.reason.slice(0, 90))))));
    del.onclick = () => { let busy = false; const msg = h("p", { class: "small", "aria-live": "polite" }); const n = picked.size, inp = h("input", { type: "text", placeholder: `DELETE ${n} files`, autocomplete: "off" }); modal("Delete these files for good?", h("div", { class: "col" }, h("p", {}, `${total.textContent}. This cannot be undone. Type the phrase to confirm:`), h("code", {}, `DELETE ${n} files`), inp, msg),
      [["Delete forever", async () => {
        if (busy) return false;
        busy = true; msg.className = "small"; msg.textContent = "Checking again that every file is still eligible, then deleting (about 20-40 seconds). Please wait…";
        const btn = $$(".modal-back:last-child .foot button").pop(); if (btn) { btn.disabled = true; btn.textContent = "Deleting…"; }
        try {
          let j = await CAPI.post("/api/channel/cleanup/delete", { paths: [...picked], confirm: inp.value.trim() });
          while (j.state === "running") { await new Promise((q) => setTimeout(q, 1500)); j = await CAPI.get(`/api/channel/jobs/${j.id}`); }
          if (j.state === "failed") throw new Error(j.error);
          const r = j.result;
          toast(`Deleted ${r.deleted} files, freed ${r.freed_mb} MB${r.already_gone ? ` (${r.already_gone} were already gone)` : ""}`, "ok");
          C = await CAPI.get("/api/channel/cleanup"); draw(); return true;
        } catch (e) { msg.className = "small warn-text"; msg.textContent = `Not deleted: ${e.message}`; if (btn) { btn.disabled = false; btn.textContent = "Delete forever"; } return false; }
        finally { busy = false; }
      }, "danger"]]); };
    box.append(list, h("div", { class: "card ch-sticky row between" }, total, del));
    sync();
  }
  draw();
}

// ============================================================================================ settings
async function chSettings(body) {
  const R = await CAPI.get("/api/channel/settings");
  const s = R.settings, sec = R.secrets;
  const backendLabel = { claude: "Claude", openai: "Cloud (OpenAI-compatible)", "llm-manager": "Local (llm-manager)" };
  const ROLE_INFO = { writer: ["Story writer", "writes new queue films"], healer: ["Self-healer", "diagnoses failed posts"], analyst: ["Analyst", "ideas and experiment verdicts"], title: ["Title overlay", "2-4 Tamil words when the kit has none"], reviewer: ["Reviewer", "frame review and SEO pass of every film"], poster: ["Poster", "the browser tasks in the container"] };
  const section = (title, hint, build, patchOf, open = false) => {
    const d = h("details", { class: "card ch-sec", open }), msg = h("span", { class: "small muted" });
    const inner = build();
    d.append(h("summary", {}, h("b", {}, title), h("span", { class: "muted small" }, ` ${hint}`)), inner, h("div", { class: "row" }, chBtn("Save", async () => { const r = await act(() => CAPI.put("/api/channel/settings", patchOf()), "Saved"); msg.textContent = "saved"; }, "primary"), msg));
    return d;
  };
  const v = clone(s);

  // ---- engine and stories
  body.append(section("Films and stories", "which engine makes films, and what happens when the queue is empty", () => h("div", { class: "ch-form" },
    h("div", { class: "ch-wide" }, field("Default engine", segmented([["legacy", "Legacy: proven 2-pass workflow"], ["moviemaker", "Movie-maker project"]], v.engine.default, (x) => (v.engine.default = x)), "A queue entry decides by what it contains (film.py or mm.json); this is used when it has neither")),
    chk("Write a film automatically when the queue is empty at 04:00", v.stories.auto_write_when_empty, (x) => (v.stories.auto_write_when_empty = x)),
    field("Warn when this few films are waiting", num(v.stories.min_queue_warn, (x) => (v.stories.min_queue_warn = x ?? 4), { min: 0 })),
    field("Movie-maker dashboard URL", txt(v.moviemaker.url, (x) => (v.moviemaker.url = x))),
    h("div", { class: "ch-wide" }, field("Notes for movie-maker projects", area(v.moviemaker.notes, (x) => (v.moviemaker.notes = x), { rows: 4 }))),
    h("div", { class: "ch-wide" }, field("Render options for movie-maker projects (JSON)", area(JSON.stringify(v.moviemaker.render, null, 1), (x) => { try { v.moviemaker.render = JSON.parse(x); } catch { toast("That is not valid JSON", "err"); } }, { rows: 6, class: "mono" }), "Values override the quality preset; see AGENTS.md section 2"))),
    () => ({ engine: v.engine, stories: v.stories, moviemaker: v.moviemaker }), true));

  // ---- LLM roles
  const modelCache = {};
  async function modelsFor(role) {
    const r = v.llm[role]; const key = `${r.backend}|${r.endpoint || ""}`;
    if (!modelCache[key]) { try { modelCache[key] = (await CAPI.get(`/api/channel/llm/models?backend=${r.backend}${r.endpoint ? "&endpoint=" + encodeURIComponent(r.endpoint) : ""}`)).models; } catch (e) { modelCache[key] = null; toast(`${backendLabel[r.backend]}: ${e.message}`, "err"); } }
    return modelCache[key];
  }
  const llmBox = h("div", { class: "col" });
  // The reviewer (frame check after rendering, SEO pass before posting) is an agent that reads pictures and edits files: Claude Code, or dsh with a local model (tested: reads a frame, writes a file).
  function reviewerCard() {
    const r = v.llm.reviewer; r.dsh = r.dsh || { profile: "headless", model: "current", effort: "high" };
    const res = h("span", { class: "small" }), detail = h("div", { class: "col" });
    const draw = () => {
      detail.innerHTML = "";
      if (r.backend === "dsh") detail.append(field("dsh model (llm-manager id, “current” = the loaded one)", txt(r.dsh.model, (x) => (r.dsh.model = x))), field("Thinking effort", sel(["off", "low", "high", "xhigh"], r.dsh.effort || "high", (x) => (r.dsh.effort = x))),
        h("p", { class: "muted small" }, "Needs a model that can see images (the frame review looks at pictures). Uses the dsh key from the Browser poster section. The Tamil proofreading and the film plan still run on Claude."));
      else detail.append(field("Model", modelSel(["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"], r.model, (x) => (r.model = x))), field("Effort", sel(["low", "medium", "high"], r.effort || "high", (x) => (r.effort = x))));
    };
    const seg = segmented([["claude", "Claude (Claude Code)"], ["dsh", "Local model (dsh)"]], r.backend, (b) => { r.backend = b; draw(); });
    draw();
    return h("div", { class: "card" }, h("div", { class: "row between" }, h("b", {}, "Reviewer"), h("small", { class: "muted" }, "checks the film's frames, and the SEO pass before posting")), seg, detail,
      h("div", { class: "row" }, chBtn("Save", async () => { await act(() => CAPI.put("/api/channel/settings", { llm: { reviewer: r } }), "Saved"); }), res));
  }
  function drawRoles() {
    llmBox.innerHTML = "";
    for (const role of R.roles.filter((x) => x !== "poster")) {
      if (role === "reviewer") { llmBox.append(reviewerCard()); continue; }
      const r = v.llm[role], [name, why] = ROLE_INFO[role], res = h("span", { class: "small" }), models = h("span", {});
      const redraw = () => drawRoles();
      const seg = segmented(Object.keys(backendLabel).map((k) => [k, backendLabel[k]]), r.backend, (b) => { r.backend = b; if (b === "claude") { r.model = r.model?.startsWith("claude") ? r.model : "claude-sonnet-5-5"; delete r.endpoint; } else if (b === "openai") { r.endpoint = Object.keys(v.llm_endpoints)[0]; r.model = ""; } else { delete r.endpoint; r.model = ""; } redraw(); });
      if (R.claude_only[role]) $$("button", seg).forEach((b, i) => { if (i) { b.disabled = true; b.title = R.claude_only[role]; } });
      const fill = async () => { const list = r.backend === "claude" ? ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"] : await modelsFor(role); models.innerHTML = ""; models.append(list ? modelSel(list, r.model, (x) => (r.model = x)) : txt(r.model, (x) => (r.model = x), { placeholder: "model id" })); };
      const card = h("div", { class: "card" }, h("div", { class: "row between" }, h("b", {}, name), h("small", { class: "muted" }, why)), seg,
        r.backend === "openai" ? field("Endpoint", Object.keys(v.llm_endpoints).length ? sel(Object.keys(v.llm_endpoints), r.endpoint, (x) => { r.endpoint = x; r.model = ""; redraw(); }) : h("span", { class: "warn-text small" }, "Add a cloud endpoint below first")) : null,
        field("Model", models), r.backend === "claude" ? field("Effort", sel(["low", "medium", "high"], r.effort || "medium", (x) => (r.effort = x))) : null,
        h("div", { class: "row" }, chBtn("Save & test", async () => { await act(() => CAPI.put("/api/channel/settings", { llm: { [role]: r } })); res.textContent = "testing…"; const j = await CAPI.post("/api/channel/llm/test", { role }); let x = j; while (x.state === "running") { await new Promise((q) => setTimeout(q, 1500)); x = await CAPI.get(`/api/channel/jobs/${j.id}`); } const t = x.result || { ok: false, detail: x.error }; res.textContent = t.ok ? `✓ answered in ${(t.ms / 1000).toFixed(1)} s` : `✕ ${t.detail}`; res.className = "small " + (t.ok ? "" : "warn-text"); }, "sm"), res));
      llmBox.append(card); fill();
    }
  }
  drawRoles();
  body.append(h("details", { class: "card ch-sec", open: true }, h("summary", {}, h("b", {}, "AI models"), h("span", { class: "muted small" }, " pick Claude, a cloud model or the local llm-manager for each job")), llmBox,
    h("p", { class: "muted small" }, "No silent fallback: if the chosen model is unreachable, that step fails and says why. Writing films with a cloud or local model works as JSON with up to 3 repair rounds; Claude works as an agent with tools.")));

  // ---- cloud endpoints and llm-manager
  const epBox = h("div", { class: "col" });
  function drawEps() {
    epBox.innerHTML = "";
    for (const [name, e] of Object.entries(v.llm_endpoints)) {
      const key = h("input", { type: "password", placeholder: sec[`llm_key:${name}`] ? "key is set (type to replace)" : "API key", autocomplete: "off" });
      epBox.append(h("div", { class: "card" }, h("div", { class: "row between" }, h("b", {}, name), h("button", { class: "sm danger", onclick: () => { delete v.llm_endpoints[name]; drawEps(); } }, "Remove")),
        field("Base URL", txt(e.base_url, (x) => (e.base_url = x), { placeholder: "https://api.example.com/v1" })), chk("Model can see images", e.vision, (x) => (e.vision = x)), field("Timeout (seconds)", num(e.timeout_s ?? 600, (x) => (e.timeout_s = x ?? 600), { min: 30 })),
        field("API key (never shown again)", h("div", { class: "row" }, key, chBtn("Save key", async () => { if (!key.value) return; await act(() => CAPI.put("/api/channel/secrets", { [`llm_key:${name}`]: key.value }), "Key saved"); key.value = ""; key.placeholder = "key is set (type to replace)"; }, "sm")))));
    }
    const nm = h("input", { type: "text", placeholder: "name, e.g. openrouter" });
    epBox.append(h("div", { class: "row" }, nm, h("button", { class: "sm", onclick: () => { const n = nm.value.trim(); if (!/^[A-Za-z0-9_-]{1,32}$/.test(n)) { toast("Use letters, digits, - or _", "err"); return; } v.llm_endpoints[n] = { base_url: "", vision: false, timeout_s: 600 }; drawEps(); } }, "Add an endpoint")));
  }
  drawEps();
  body.append(section("Cloud endpoints", "OpenAI-compatible APIs (…/v1/chat/completions)", () => epBox, () => ({ llm_endpoints: v.llm_endpoints })),
    section("Local llm-manager", "the local models on this machine", () => h("div", { class: "ch-form" }, field("Base URL", txt(v.llm_manager.base_url, (x) => (v.llm_manager.base_url = x))), chk("Model can see images", v.llm_manager.vision, (x) => (v.llm_manager.vision = x)),
      field("API key (never shown again)", (() => { const key = h("input", { type: "password", placeholder: sec["llm_key:llm-manager"] ? "key is set (type to replace)" : "leave empty if the server needs no key", autocomplete: "off" });
        return h("div", { class: "row" }, key, chBtn("Save key", async () => { if (!key.value) return; await act(() => CAPI.put("/api/channel/secrets", { "llm_key:llm-manager": key.value }), "Key saved"); key.value = ""; key.placeholder = "key is set (type to replace)"; sec["llm_key:llm-manager"] = "set"; }, "sm"),
          sec["llm_key:llm-manager"] ? chBtn("Clear key", async () => { if (await confirmBox("Clear the key?", "The local llm-manager is called without a key again.", "Clear")) { await act(() => CAPI.put("/api/channel/secrets", { "llm_key:llm-manager": "" }), "Key cleared"); key.placeholder = "leave empty if the server needs no key"; sec["llm_key:llm-manager"] = ""; } }, "sm danger") : null); })(),
        "Sent as “Authorization: Bearer …”. If a test says the server wants a key, put it here.")), () => ({ llm_manager: v.llm_manager })));

  // ---- offline: the 04:00 job and the other channels' films without the internet (channel/offline.py)
  const offStatus = h("span", { class: "small muted" });
  const offBox = h("div", { class: "ch-form" },
    h("div", { class: "ch-wide" }, field("When to work offline", segmented([["auto", "Auto: use the internet when there is one"], ["on", "Always local: no AI in the cloud"], ["off", "Off: the internet is required (as before)"]], v.offline.mode, (x) => (v.offline.mode = x)),
      "Auto checks the internet when a job starts. Offline, every AI step uses the local llm-manager below, and the Claude-only steps of the 04:00 job are skipped or run locally. Posting still needs the internet.")),
    field("Text model (llm-manager id)", txt(v.offline.model, (x) => (v.offline.model = x)), "Writing, titles, the Tamil check (through dsh) and the analyst, offline"),
    field("Picture model (llm-manager id)", txt(v.offline.vision_model, (x) => (v.offline.vision_model = x)), "Frame review, offline; must be a vision model"),
    h("div", { class: "row" }, chBtn("Check the network now", async () => { const j = await CAPI.get("/api/channel/offline-status"); offStatus.textContent = `internet ${j.internet ? "up" : "DOWN"} · LAN ${j.lan ? "up" : "DOWN"} · a job now would run ${j.active_now ? "OFFLINE" : "online"}`; }, "sm"), offStatus),
    h("p", { class: "muted small" }, "Offline is only offline if llm-manager itself stays local: turn its Cloud fallback off on its monitor page (port 8600), or its requests will leave the machine."));
  body.append(section("Offline", "run the film jobs with no internet, on the local models", () => offBox, () => ({ offline: v.offline })));

  // ---- the browser poster: Claude (extension) or dsh (local model)
  const pbox = h("div", { class: "col" });
  function drawPoster() {
    const r = v.llm.poster; r.dsh = r.dsh || { profile: "headless", timeout_s: 3600, key_env: "LLM_MANAGER_API_KEY" };
    pbox.innerHTML = "";
    const res = h("div", { class: "small" });
    const dkey = h("input", { type: "password", placeholder: sec.dsh_api_key ? "key is set (type to replace)" : "optional: leave empty to use dsh's own stored keys", autocomplete: "off" });
    pbox.append(h("p", { class: "muted small" }, "Who drives the signed-in Chrome in the container for every post, account check, self-heal and analytics read. The account check gates every post in both modes."),
      segmented([["claude", "Claude (browser extension, X control as the fallback)"], ["dsh", "dsh: local model (DeepSeek Harness)"]], r.backend, (b) => { r.backend = b; drawPoster(); }),
      r.backend === "claude" ? h("div", { class: "ch-form" }, field("Model", sel(["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"], r.model || "claude-sonnet-5-5", (x) => (r.model = x)))) :
        h("div", { class: "ch-form" }, field("dsh profile", txt(r.dsh.profile, (x) => (r.dsh.profile = x))), field("Model (llm-manager id)", txt(r.dsh.model || "current", (x) => (r.dsh.model = x || "current")), "“current” = whichever model the local llm-manager has loaded (it starts the last one used). dsh's own default, a Strata server on :8324, is usually not running"),
          field("Thinking effort", sel(["off", "low", "high", "xhigh"], (r.dsh.effort === "medium" ? "high" : r.dsh.effort) || "low", (x) => (r.dsh.effort = x))),
          field("Timeout per task (seconds)", num(r.dsh.timeout_s, (x) => (r.dsh.timeout_s = x ?? 3600), { min: 120 })),
          field("API key variable", txt(r.dsh.key_env, (x) => (r.dsh.key_env = x)), "The environment variable dsh's model provider reads; llm-manager uses LLM_MANAGER_API_KEY"),
          field("API key for dsh's model (never shown again)", h("div", { class: "row" }, dkey, chBtn("Save key", async () => { if (!dkey.value) return; await act(() => CAPI.put("/api/channel/secrets", { dsh_api_key: dkey.value }), "Key saved"); dkey.value = ""; dkey.placeholder = "key is set (type to replace)"; sec.dsh_api_key = "set"; }, "sm"),
            sec.dsh_api_key ? chBtn("Clear key", async () => { await act(() => CAPI.put("/api/channel/secrets", { dsh_api_key: "" }), "Key cleared"); sec.dsh_api_key = ""; drawPoster(); }, "sm danger") : null))),
      r.backend === "dsh" ? h("p", { class: "muted small" }, "The local model is slower than Claude and may need a retry on file-upload dialogs. It uses the same signed-in Chrome, one task at a time (never together with Claude).") : null,
      chk("When Claude hits a usage limit, run the task with dsh instead of waiting", !!r.dsh_on_limit, (x) => (r.dsh_on_limit = x)),
      h("div", { class: "row" }, chBtn("Test the browser (read-only, 1-3 minutes)", async () => { await act(() => CAPI.put("/api/channel/settings", { llm: { poster: r } })); res.textContent = "testing…"; const j = await CAPI.post("/api/channel/poster/test", { mode: r.backend === "dsh" ? "dsh" : "ext" });
        await chWatch(j, "Testing the browser", (x) => { res.textContent = `${x.ok ? "✓" : "✕"} ${x.mode}: ${x.detail} (${x.seconds} s)`; res.className = `small ${x.ok ? "" : "warn-text"}`; }); }, "sm"), res));
  }
  drawPoster();
  const posterSec = section("Browser poster", "Claude or the local dsh drives the posting browser", () => pbox, () => ({ llm: { poster: v.llm.poster } }), true);
  body.append(posterSec);

  // ---- branding with a live preview
  const pv = h("div", { class: "row" }), film = h("select", {});
  CAPI.get("/api/channel/overview").then((o) => { o.stories.forEach((r) => film.append(h("option", { value: r.slug }, r.slug))); });
  body.append(section("Logo and title", "the watermark and the Tamil title burned into every film", () => h("div", { class: "ch-form" },
    chk("Channel logo", v.branding.logo, (x) => (v.branding.logo = x)), field("Logo position", sel([["top-right", "top right"], ["top-left", "top left"], ["bottom-right", "bottom right"], ["bottom-left", "bottom left"]], v.branding.logo_pos, (x) => (v.branding.logo_pos = x))),
    field("Logo size (share of the width)", num(v.branding.logo_scale, (x) => (v.branding.logo_scale = x ?? 0.14), { step: 0.01, min: 0.05, max: 0.4 })), field("Logo opacity", num(v.branding.logo_opacity, (x) => (v.branding.logo_opacity = x ?? 1), { step: 0.05, min: 0.1, max: 1 })),
    field("Logo appears at (seconds)", num(v.branding.logo_from_s, (x) => (v.branding.logo_from_s = x ?? 2.6), { step: 0.1, min: 0 })),
    h("div", { class: "ch-wide" }, field("Title text comes from", segmented([["kit", "the kit's “Title overlay” line"], ["llm", "an AI model if the kit has none"], ["off", "no title"]], v.branding.title, (x) => (v.branding.title = x)))),
    field("Title shown for (seconds)", num(v.branding.title_secs, (x) => (v.branding.title_secs = x ?? 2.6), { step: 0.1, min: 0.5 })), field("Title size", num(v.branding.title_size, (x) => (v.branding.title_size = x ?? 1), { step: 0.1, min: 0.5, max: 2 })),
    field("Title position", sel([["top", "top"], ["center", "center"], ["bottom", "bottom"]], v.branding.title_pos, (x) => (v.branding.title_pos = x))),
    h("div", { class: "col" }, h("b", {}, "Preview"), h("div", { class: "row" }, film, chBtn("Show preview", async () => { const j = await CAPI.post("/api/channel/branding/preview", { slug: film.value, branding: v.branding }); await chWatch(j, "Drawing the preview", (r) => { pv.innerHTML = ""; r.frames.forEach((n) => pv.append(h("img", { class: "ch-prev", src: chImg(`/api/channel/preview/${n}?t=${Date.now()}`), onclick: (e) => lightbox(e.target.src), alt: "preview frame" }))); }); }, "sm")), pv)),
    () => ({ branding: v.branding })));

  // ---- heal, analytics, preflight, platforms
  body.append(section("Posting safety and numbers", "self-healing, the account check, analytics", () => h("div", { class: "ch-form" },
    chk("Self-heal failed posts with the AI before giving up", v.heal.enabled, (x) => (v.heal.enabled = x)), field("Healing attempts per platform", num(v.heal.max_attempts, (x) => (v.heal.max_attempts = x ?? 3), { min: 1, max: 6 })),
    chk("Check the accounts before every post (signed in, right channel, allowed to post)", v.accounts.preflight.enabled, (x) => (v.accounts.preflight.enabled = x)),
    chk("…and do NOT post to a platform whose check fails (otherwise it is only a warning)", v.accounts.preflight.enforce, (x) => (v.accounts.preflight.enforce = x)), field("Reuse a passing check for (minutes)", num(v.accounts.preflight.max_age_min, (x) => (v.accounts.preflight.max_age_min = x ?? 60), { min: 0 })),
    chk("Read the Instagram/YouTube numbers automatically after the morning film (a read-only browser task)", v.analytics.auto_sync, (x) => (v.analytics.auto_sync = x)), field("Judge an experiment after (hours)", num(v.analytics.judge_after_h, (x) => (v.analytics.judge_after_h = x ?? 60), { min: 24 }))),
    () => ({ heal: v.heal, accounts: { preflight: v.accounts.preflight }, analytics: v.analytics })));

  // ---- Home Assistant
  const tok = h("input", { type: "password", placeholder: sec.ha_token ? "token is set (type to replace)" : "optional", autocomplete: "off" }), haRes = h("span", { class: "small" });
  body.append(section("Home Assistant", "switches the PC on at the right times", () => h("div", { class: "ch-form" },
    chk("Keep Home Assistant's PC plug automations in step with the schedules", v.ha.enabled, (x) => (v.ha.enabled = x)), field("URL", txt(v.ha.url, (x) => (v.ha.url = x))),
    ...[["host", "SSH login"], ["config_dir", "Config folder there"], ["container", "Docker container"]].map(([k, l]) => field(l, txt(v.ha[k], (x) => (v.ha[k] = x)))),
    field("Access token (only so HA can reload without a restart)", h("div", { class: "row" }, tok, chBtn("Save token", async () => { if (!tok.value) return; await act(() => CAPI.put("/api/channel/secrets", { ha_token: tok.value }), "Token saved"); tok.value = ""; }, "sm"))),
    h("div", { class: "row" }, chBtn("Test connection", async () => { haRes.textContent = "…"; try { const r = await CAPI.post("/api/channel/ha/test"); haRes.textContent = `✓ ${r.detail}`; haRes.className = "small"; } catch (e) { haRes.textContent = `✕ ${e.message}`; haRes.className = "small warn-text"; } }, "sm"), haRes)),
    () => ({ ha: v.ha })));
}
