"""A series: one bible (style, cast, places, their reference pictures) shared by every episode.

The series is a project folder with kind "series" and a bible.json. An episode is an ordinary film project with
"series": {"id", "number"}. Episodes copy the series' reference pictures into their own refs/ (so an episode never
changes when the series art changes later), and the characters and places an episode adds join the series once the
episode's keyframes pass.
"""
from __future__ import annotations

import copy
import hashlib
import json
import shutil
import time

from . import config, rating
from .project import Project, file_hash, list_projects, new_project
from .schema import Character, Location, Plan, SeriesBible


def series_id(data: dict) -> str | None:
    s = data.get("series")
    return s.get("id") if isinstance(s, dict) else None


def series_of(data: dict) -> Project | None:
    """The series an episode belongs to, when it still exists."""
    sid = series_id(data)
    if not sid:
        return None
    try:
        p = Project(sid)
    except ValueError:
        return None
    return p if p.exists() else None


def episodes(sid: str) -> list[dict]:
    """The episode projects of a series, in episode order."""
    out = [d for d in list_projects() if series_id(d) == sid]
    return sorted(out, key=lambda d: d["series"].get("number", 0))


def next_number(sid: str) -> int:
    return max((d["series"].get("number", 0) for d in episodes(sid)), default=0) + 1


def episode_id(sid: str, number: int) -> str:
    return f"{sid[:56]}-e{number:02d}"


# what an episode keeps from its series' settings, and what it may not change
SOUND_KEYS = ("video", "duck", "narration_ducks_video_db", "loudnorm")
# the frame, and what the shared character sheets show (an episode's prompts must match the series' pictures)
LOCKED_RENDER = ("orientation", "custom_width", "custom_height", "character_sheet")


def new_episode(series: Project, *, text: str, input_kind: str = "hint", title: str = "", notes: str = "",
                run_mode: str = "", render: dict | None = None, settings: dict | None = None) -> Project:
    """The next episode of a series. It copies the series' settings; its orientation is the series'.
    The caller checks that the series has a bible and was not refused."""
    sd = series.load()
    s = settings or config.load()
    r = copy.deepcopy(sd["render"]) | {k: v for k, v in (render or {}).items() if k not in LOCKED_RENDER}
    notes = "\n\n".join(x for x in (sd.get("notes", "").strip(), (notes or "").strip()) if x)
    with series.lock:
        n = next_number(series.id)
        p = new_project(title=title, input_kind=input_kind if input_kind in ("hint", "story") else "hint", text=text,
                        notes=notes, run_mode=run_mode, render=r, models=copy.deepcopy(sd["models"]),
                        llm=copy.deepcopy(sd["llm"]), settings=s, series={"id": series.id, "number": n},
                        pid=episode_id(series.id, n))

    def fn(d):
        d["guides"] = copy.deepcopy(sd.get("guides") or d["guides"])
        d["agent"] = copy.deepcopy(sd["agent"])
        d["previews"] = copy.deepcopy(sd["previews"])
        d["sound"] = config.default_sound() | {k: copy.deepcopy(v) for k, v in (sd.get("sound") or {}).items()
                                               if k in SOUND_KEYS}
    p.update(fn)
    series.log(f"episode {n} added: {p.id}")
    return p


def bible_sig(b: SeriesBible | None) -> str:
    if b is None:
        return ""
    return hashlib.sha256(b.model_dump_json().encode()).hexdigest()[:16]


def rate(series: Project) -> tuple[str, list[str]]:
    """The series' rating from its bible and premise (rule 1 refusals are the caller's to raise)."""
    d = series.load()
    b = series.bible()
    plan = b.as_plan() if b else None
    return rating.rate(plan, d["input"]["text"], d.get("notes", ""))


def refusal(series_data: dict, b: SeriesBible | None) -> str | None:
    return rating.refusal(b.as_plan() if b else None, series_data["input"]["text"], series_data.get("notes", ""))


# ----------------------------------------------------------------------------------------------- planner context
def context(series_data: dict, b: SeriesBible, number: int, earlier: list[dict]) -> str:
    """What the episode's writer and planner must know about the series."""
    lines = [f"\n\n---\nThis film is episode {number} of the series \"{b.title}\". {b.logline}".rstrip(),
             f"Series premise: {series_data['input']['text'].strip()}"]
    if b.style:
        lines.append(f"Series style (every episode): {b.style}")
    if b.characters:
        lines.append("Series characters (their reference pictures fix how they look):")
        for c in b.characters:
            age = f", {c.age}" if c.age is not None else ""
            size = (f" {c.height_cm} cm tall." if c.height_cm else "") + (f" Body: {c.body}." if c.body else "")
            lines.append(f"- {c.id}: {c.name}{age}. {c.description}{size}"
                         + (f" Wears {c.wardrobe}." if c.wardrobe else "") + (f" Voice: {c.voice}." if c.voice else ""))
    if b.locations:
        lines.append("Series locations:")
        for l in b.locations:
            lines.append(f"- {l.id}: {l.name}. {l.description}")
    prev = [e for e in earlier if e.get("number", 0) < number]
    if prev:
        lines.append("Earlier episodes (don't repeat them; you may follow on from them):")
        for e in prev[-8:]:
            lines.append(f"- E{e['number']:02d} \"{e.get('title', '')}\": {e.get('logline') or e.get('summary', '')}"[:600])
    return "\n".join(lines)


STORY_RULE = ("\nWrite this episode with the series characters and places where they fit. Keep their names, ages and "
              "looks. Add a new character or place only when the episode needs one the series doesn't have.")

PLAN_RULE = ("\nIn this episode's bible, list only the characters and locations the episode uses. For a series "
             "character or location use exactly its series id and copy its name, age, height_cm, body, description, wardrobe and voice "
             "unchanged. Give a new character or location a new id that is not a series id. Use the series style.")


def name_clashes(characters: list[Character], locations: list[Location], b: SeriesBible) -> list[str]:
    """A new character or place that is really a series one under another id."""
    probs = []
    for items, series_items, what in ((characters, b.characters, "character"), (locations, b.locations, "location")):
        by_name = {x.name.strip().lower(): x.id for x in series_items}
        ids = {x.id for x in series_items}
        for it in items:
            sid = by_name.get(it.name.strip().lower())
            if it.id not in ids and sid:
                probs.append(f"{what} {it.id}: {it.name} is already in the series as id {sid!r}; use that id")
    return probs


def lock(plan: Plan, b: SeriesBible) -> list[str]:
    """Series characters, places and style win over whatever the episode's plan says. Returns what changed."""
    changed = []
    chars = {c.id: c for c in b.characters}
    locs = {l.id: l for l in b.locations}
    for i, c in enumerate(plan.characters):
        s = chars.get(c.id)
        if s and s.model_dump() != c.model_dump():
            plan.characters[i] = s.model_copy(deep=True)
            changed.append(f"character {c.id}")
    for i, l in enumerate(plan.locations):
        s = locs.get(l.id)
        if s and s.model_dump() != l.model_dump():
            plan.locations[i] = s.model_copy(deep=True)
            changed.append(f"location {l.id}")
    if b.style and plan.style != b.style:
        plan.style = b.style
        changed.append("style")
    return changed


# --------------------------------------------------------------------------------------------- reference pictures
def _keys(plan_or_bible) -> list[str]:
    """Every picture key a series shares; a place's second picture (~rev) only exists with location_views 2."""
    return ([f"character:{c.id}" for c in plan_or_bible.characters] +
            [f"location:{l.id}" for l in plan_or_bible.locations] +
            [f"location:{l.id}~rev" for l in plan_or_bible.locations])


def link_refs(episode: Project, series: Project, plan: Plan) -> list[str]:
    """Copy the series' pictures of the series characters and places this episode uses into the episode.
    Only while the episode's keyframes are not approved: a finished episode keeps the pictures it was made with."""
    b = series.bible()
    if b is None:
        return []
    ep = episode.load()
    if ep.get("approvals", {}).get("keyframes"):
        return []
    sref = series.load().get("refs", {})
    own = set(_keys(b))
    linked = []
    updates = {}
    for key in _keys(plan):
        if key not in own:
            continue
        se = sref.get(key)
        if not se or not se.get("file") or not (series.dir / se["file"]).is_file():
            continue
        src = series.dir / se["file"]
        h = file_hash(src)
        cur = ep["refs"].get(key) or {}
        if cur.get("series") and cur.get("sig") == f"series:{h}" and (episode.dir / cur.get("file", "")).is_file():
            continue
        dst = episode.dir / "refs" / f"{key.replace(':', '_')}-series-{h[:8]}.png"
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not dst.is_file():
            shutil.copy2(src, dst)
        updates[key] = {"file": episode.rel(dst), "sig": f"series:{h}", "hard": "", "pinned": True, "user": True,
                        "series": True, "t": time.time()}
        linked.append(key)
    if updates:
        episode.update(lambda d: d["refs"].update(updates))
    return linked


def promote(episode: Project, series: Project, plan: Plan, hard: dict[str, str]) -> list[str]:
    """The episode's new characters and places join the series, with their pictures; series characters still
    without a picture get the episode's. `hard` maps a ref key to the series' size signature for it.
    Running it twice changes nothing."""
    added = []
    with series.lock:
        b = series.bible()
        if b is None:
            return []
        cids = {c.id for c in b.characters}
        lids = {l.id for l in b.locations}
        for c in plan.characters:
            if c.id not in cids:
                b.characters.append(c.model_copy(update={"introduced_in": episode.id}, deep=True))
                added.append(f"character:{c.id}")
        for l in plan.locations:
            if l.id not in lids:
                b.locations.append(l.model_copy(update={"introduced_in": episode.id}, deep=True))
                added.append(f"location:{l.id}")
        if added:
            series.write_bible(b)
        ep_refs = episode.load().get("refs", {})
        own = set(_keys(b))
        copies = {}
        sref = series.load().get("refs", {})
        for key in _keys(plan):
            if key not in own:
                continue
            se = sref.get(key)
            if se and se.get("file") and (series.dir / se["file"]).is_file():
                continue
            e = ep_refs.get(key)
            if not e or e.get("series") or not e.get("file") or not (episode.dir / e["file"]).is_file():
                continue
            src = episode.dir / e["file"]
            h = file_hash(src)
            dst = series.dir / "refs" / f"{key.replace(':', '_')}-{episode.id}-{h[:8]}.png"
            dst.parent.mkdir(parents=True, exist_ok=True)
            if not dst.is_file():
                shutil.copy2(src, dst)
            copies[key] = {"file": series.rel(dst), "sig": f"episode:{episode.id}:{h}", "hard": hard.get(key, ""),
                           "pinned": True, "user": True, "from": episode.id, "t": time.time()}
        if copies:
            series.update(lambda d: d.setdefault("refs", {}).update(copies))
        if added or copies:
            value, reasons = rate(series)
            series.update(lambda d: d.update(rating=value, rating_reasons=reasons))
    if added:
        series.log(f"from episode {episode.id}: added {', '.join(added)}")
    if copies:
        series.log(f"from episode {episode.id}: pictures for {', '.join(copies)}")
    return added + [k for k in copies if k not in added]


def record_episode(series: Project, ep: dict, plan: Plan) -> None:
    """Keep the episode's title and logline in the series, for the next episodes' "previously"."""
    entry = {"id": ep["id"], "number": ep["series"]["number"], "title": ep.get("title") or plan.title,
             "logline": plan.logline, "summary": " ".join(sc.summary for sc in plan.scenes)[:1500]}

    def fn(d):
        eps = [e for e in d.get("episodes", []) if e.get("id") != ep["id"]] + [entry]
        d["episodes"] = sorted(eps, key=lambda e: e.get("number", 0))
    series.update(fn)


def film_title(ep: dict, plan: Plan) -> str:
    """'<Series title> – E01 – <Episode title>' for an episode, else the film's title."""
    title = ep.get("title") or plan.title
    s = series_of(ep)
    if not s:
        return title
    sd = s.load()
    b = s.bible()
    stitle = sd.get("title") or (b.title if b else "") or s.id
    return f"{stitle} – E{int(ep['series']['number']):02d} – {title}"


def summary(series: Project) -> dict:
    """For the dashboard: the episodes with their state and picture."""
    out = []
    for d in episodes(series.id):
        film = d.get("film") or {}
        thumb = film.get("poster") or next((st.get("keyframe", {}).get("file") for st in d.get("shots", {}).values()
                                            if st.get("keyframe")), None)
        out.append({"id": d["id"], "number": d["series"]["number"], "title": d.get("title") or d["id"],
                    "state": d["state"], "film": film.get("file"), "thumb": thumb, "updated": d.get("updated"),
                    "rating": d.get("rating")})
    return {"episodes": out}


def used_by_episodes(sid: str, key: str) -> list[str]:
    """Episodes whose plan uses a series character or place (it may not be removed from the bible then)."""
    kind, _, item = key.partition(":")
    out = []
    for d in episodes(sid):
        f = Project(d["id"]).dir / "plan.json"
        if not f.is_file():
            continue
        try:
            plan = json.loads(f.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        items = plan.get("characters" if kind == "character" else "locations", [])
        if any(x.get("id") == item for x in items):
            out.append(d["id"])
    return out
