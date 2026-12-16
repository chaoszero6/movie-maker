// The Share button: puts a film, or a series' finished episodes, on the review page friends can open.
// Loaded before app.js; uses its helpers at call time.
"use strict";

window.shareButton = function shareButton(pid, P) {
  return h("button", { title: "put it on the page your friends can open", onclick: () => window.shareDialog(pid, P) }, "↗ Share");
};

window.shareDialog = async function shareDialog(pid, P) {
  const series = P.kind === "series";
  const films = series ? P.episode_list.map((e) => ({ id: e.id, title: `E${String(e.number).padStart(2, "0")} · ${e.title}`, file: e.film, ready: !!e.film }))
    : [{ id: pid, title: P.title || pid, file: P.film?.file, ready: !!P.film?.file }];
  let S;
  try { S = await API.get("/api/share"); } catch (e) { return toast(e.message, "err"); }
  const pick = new Set(films.filter((f) => f.ready).map((f) => f.id));
  const bg = h("div", { class: "modal-back" }), box = h("div", { class: "modal" });
  const close = () => bg.remove();
  bg.addEventListener("mousedown", (e) => { if (e.target === bg) close(); });
  bg.append(box); $("#modal-root").append(bg);
  const busy = { on: false };
  async function run(fn) { busy.on = true; draw(); try { S = await fn(); } catch (e) { toast(e.message, "err"); } busy.on = false; draw(); }
  function row(f) {
    const it = S.items.find((x) => x.project === f.id);
    const state = it ? (it.file === f.file ? ["On the page", "ok"] : ["Older version on the page", "warn"]) : f.ready ? ["Not shared", ""] : ["No film yet", ""];
    const tick = h("input", { type: "checkbox", disabled: !f.ready || busy.on });
    tick.checked = pick.has(f.id); tick.addEventListener("change", () => { tick.checked ? pick.add(f.id) : pick.delete(f.id); draw(); });
    return h("div", { class: "row", style: { padding: "8px 0", borderTop: "1px solid var(--line)" } },
      h("label", { class: "row grow", style: { gap: "10px" } }, tick, f.title), h("span", { class: `badge ${state[1]}` }, state[0]),
      it ? h("button", { class: "sm ghost", disabled: busy.on, onclick: () => run(() => API.del(`/api/share/${it.id}`)) }, "Take off") : null);
  }
  function draw() {
    const n = [...pick].length;
    const link = h("input", { value: S.url, placeholder: "https://…", style: { flex: 1 } });
    box.replaceChildren(h("h2", { style: { marginTop: 0 } }, "Share for review"),
      h("p", { class: "muted" }, "What you share is public at once: anyone with the link can watch it. Sharing a film again replaces the older version."),
      ...films.map(row),
      h("label", { class: "f", style: { marginTop: "14px" } }, "Public link for your friends",
        h("div", { class: "row" }, link, h("button", { type: "button", disabled: busy.on, onclick: () => run(() => API.put("/api/share", { url: link.value })) }, "Save link")),
        h("span", { class: "hint" }, "Your tunnel's address. Point the tunnel at port 8621: that port shows only this page, never the dashboard.")),
      h("div", { class: "foot" },
        h("a", { href: S.url || "/share/", target: "_blank", rel: "noopener" }, h("button", {}, "Open the page")),
        h("div", { class: "grow" }), h("button", { onclick: close }, "Close"),
        h("button", { class: "primary", disabled: !n || busy.on, onclick: () => run(() => API.post(`/api/projects/${pid}/share`, series ? { episodes: [...pick] } : {})) },
          busy.on ? "Preparing…" : series ? `Share ${n} episode${n === 1 ? "" : "s"}` : "Share this film")));
  }
  draw();
};
