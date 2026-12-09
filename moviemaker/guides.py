"""Guides: the user's own markdown files that steer the LLM while it writes the story, the plan and the shots.

A guide lives in data/guides/<id>.md with a small front matter:

    ---
    title: Monsoon atmosphere
    description: Rain scenes — when to use it; the planner reads this to pick scenes
    rating: all_ages            # all_ages | adult
    stages: story, plan, shots  # story, plan, shots, chat, fixes
    tags: weather, mood
    durations: Kissing 4-7; Oral 5-9     # optional: suggested screen seconds per technique (label min-max)
    ---
    (markdown body)

A project uses guides in two ways:
  film guides   apply to every step of the whole film;
  scene guides  each scene of the plan lists the guides that apply to it. The planner assigns them from the
                project's pool (or the whole library) using each guide's description; the user can change them.

Adult guides (rated adult, or whose text has sexual words) are used only when every character is 18 or over
with a stated age. With a minor anywhere in the material they are never sent to an LLM and the film is refused.
"""
from __future__ import annotations

import re
import time
from pathlib import Path

from . import config, rating

STAGES = ("story", "plan", "shots", "chat", "fixes")
DEFAULT_STAGES = ["story", "plan", "shots", "chat", "fixes"]
_FRONT = re.compile(r"\A---\s*\n(.*?)\n---\s*\n?", re.S)


def folder() -> Path:
    f = config.DATA / "guides"
    if not f.is_dir():
        f.mkdir(parents=True, exist_ok=True)
        _seed(f)
    return f


_DUR = re.compile(r"^(.*?)\s+(\d+(?:\.\d+)?)\s*[-–]\s*(\d+(?:\.\d+)?)\s*s?$")
_DUR_ROW = re.compile(r"^\|\s*\d*\s*\|\s*(.+?)\s*\|\s*(\d+(?:\.\d+)?)\s*[-–]\s*(\d+(?:\.\d+)?)\s*s\s*\|\s*$")


def _durations(front: str, body: str) -> list[dict]:
    """Suggested screen times: the `durations:` front-matter line (`Label 4-7; Label 5-9`), else the rows of a
    `| # | Technique | 4–7 s |` table in the body."""
    out = []
    for part in front.split(";"):
        m = _DUR.match(part.strip())
        if m:
            out.append({"label": m.group(1).strip(), "min_s": float(m.group(2)), "max_s": float(m.group(3))})
    if not out:
        for line in body.splitlines():
            m = _DUR_ROW.match(line.strip())
            if m:
                out.append({"label": m.group(1).strip(), "min_s": float(m.group(2)), "max_s": float(m.group(3))})
    return [d for d in out if 0 < d["min_s"] <= d["max_s"]]


def durations_text(g: dict) -> str:
    """'Kissing 4–7 s; Oral 5–9 s' ('' when the guide has none)."""
    return "; ".join(f"{d['label']} {d['min_s']:g}–{d['max_s']:g} s" for d in g.get("durations") or [])


def _slug(text: str) -> str:
    from .project import slugify
    return slugify(text)[:60] or "guide"


def _parse(text: str, fallback_title: str) -> tuple[dict, str]:
    meta: dict = {}
    m = _FRONT.match(text)
    body = text
    if m:
        body = text[m.end():]
        for line in m.group(1).splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip().lower()] = v.split(" #")[0].strip()
    title = meta.get("title") or ""
    if not title:
        h = re.search(r"^#\s+(.+)$", body, re.M)
        title = h.group(1).strip() if h else fallback_title
    stages = [s.strip() for s in (meta.get("stages") or "").split(",") if s.strip() in STAGES] or DEFAULT_STAGES
    return {"title": title, "description": meta.get("description", ""),
            "rating": "adult" if meta.get("rating", "").replace("-", "_") == "adult" else "all_ages",
            "stages": stages, "tags": [t.strip() for t in (meta.get("tags") or "").split(",") if t.strip()],
            "durations": _durations(meta.get("durations", ""), body)}, body.strip()


def _dur_line(d: dict) -> str:
    return f"{d['label']} {d['min_s']:g}-{d['max_s']:g}"


def _dump(meta: dict, body: str) -> str:
    return ("---\n"
            f"title: {meta['title'].strip()}\n"
            f"description: {' '.join(meta.get('description', '').split())}\n"
            f"rating: {meta.get('rating', 'all_ages')}\n"
            f"stages: {', '.join(meta.get('stages') or DEFAULT_STAGES)}\n"
            f"tags: {', '.join(meta.get('tags') or [])}\n"
            + (f"durations: {'; '.join(_dur_line(d) for d in meta['durations'])}\n" if meta.get("durations") else "")
            + "---\n\n" + body.strip() + "\n")


def _info(gid: str, meta: dict, body: str, path: Path) -> dict:
    sexual = rating.sexual_terms(f"{meta['title']}\n{meta['description']}\n{body}")
    effective = "adult" if meta["rating"] == "adult" or sexual else "all_ages"
    return {"id": gid, **meta, "rating": effective, "rating_locked": bool(sexual), "chars": len(body),
            "updated": path.stat().st_mtime}


def get(gid: str) -> dict | None:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", gid or ""):
        return None
    p = folder() / f"{gid}.md"
    if not p.is_file():
        return None
    meta, body = _parse(p.read_text(encoding="utf-8"), gid)
    return {**_info(gid, meta, body, p), "body": body}


def list_all() -> list[dict]:
    out = []
    for p in sorted(folder().glob("*.md")):
        meta, body = _parse(p.read_text(encoding="utf-8"), p.stem)
        out.append(_info(p.stem, meta, body, p))
    return sorted(out, key=lambda g: g["title"].lower())


def _clean_durations(items) -> list[dict]:
    out = []
    for d in items or []:
        try:
            label, lo, hi = str(d["label"]).replace(";", ",").strip(), float(d["min_s"]), float(d["max_s"])
        except (KeyError, TypeError, ValueError):
            continue
        if label and 0 < lo <= hi:
            out.append({"label": label, "min_s": lo, "max_s": hi})
    return out


def save(gid: str | None, meta: dict, body: str) -> dict:
    """Create (gid None) or update a guide. Returns it."""
    meta = {"title": (meta.get("title") or "").strip() or "Untitled guide",
            "description": meta.get("description", ""),
            "rating": "adult" if meta.get("rating") == "adult" else "all_ages",
            "stages": [s for s in meta.get("stages") or DEFAULT_STAGES if s in STAGES] or DEFAULT_STAGES,
            "tags": [t.strip() for t in (meta.get("tags") or []) if str(t).strip()],
            "durations": _clean_durations(meta.get("durations"))}
    f = folder()
    if not gid:
        gid, n = _slug(meta["title"]), 2
        base = gid
        while (f / f"{gid}.md").exists():
            gid, n = f"{base}-{n}", n + 1
    elif not re.fullmatch(r"[a-z0-9][a-z0-9-]*", gid):
        raise ValueError("bad guide id")
    tmp = f / f".{gid}.md.part"
    tmp.write_text(_dump(meta, body), encoding="utf-8")
    tmp.replace(f / f"{gid}.md")
    return get(gid)


def import_text(filename: str, text: str) -> dict:
    meta, body = _parse(text, Path(filename).stem.replace("_", " ").replace("-", " ").strip() or "Guide")
    return save(None, meta, body)


def archive(gid: str) -> bool:
    """Guides are never deleted: they move to data/guides/archive/ (restore by moving the file back)."""
    p = folder() / f"{gid}.md"
    if not get(gid):
        return False
    dest = folder() / "archive"
    dest.mkdir(exist_ok=True)
    p.rename(dest / f"{gid}-{int(time.time())}.md")
    return True


# ------------------------------------------------------------------------------------------ project use
def project_conf(data: dict) -> dict:
    g = data.get("guides") or {}
    return {"film": list(g.get("film") or []), "pool": list(g.get("pool") or []), "pool_all": bool(g.get("pool_all"))}


def pool(data: dict) -> list[dict]:
    """Guides the planner may assign to scenes."""
    conf = project_conf(data)
    lib = list_all()
    ids = {g["id"] for g in lib} if conf["pool_all"] else set(conf["pool"])
    return [g for g in lib if g["id"] in ids and g["id"] not in conf["film"]]


def used_ids(data: dict, plan=None) -> list[str]:
    ids = list(project_conf(data)["film"])
    if plan is not None:
        for sc in plan.scenes:
            ids += [g for g in sc.guides if g not in ids]
    return ids


def any_adult(data: dict, plan=None, include_pool: bool = False) -> bool:
    ids = set(used_ids(data, plan))
    if include_pool:
        ids |= {g["id"] for g in pool(data)}
    return any((get(i) or {}).get("rating") == "adult" for i in ids)


def block(ids: list[str], stage: str, allow_adult: bool) -> str:
    """The text added to the LLM's instructions for these guides at this stage ('' when none apply)."""
    parts = []
    for gid in ids:
        g = get(gid)
        if not g or stage not in g["stages"] or not g["body"]:
            continue
        if g["rating"] == "adult" and not allow_adult:
            continue
        dur = f"Suggested screen times: {durations_text(g)}\n" if g.get("durations") else ""
        parts.append(f"### Guide: {g['title']}\n{dur}{g['body']}")
    if not parts:
        return ""
    return ("\n\n## The user's guides\nThe user wrote these guides for this film. Follow them closely where they "
            "apply; the format rules above still decide the shape of your answer.\n\n" + "\n\n".join(parts))


def catalogue(guides: list[dict], allow_adult: bool) -> str:
    rows = [f"- {g['id']}: {g['title']} — {g['description'] or '(no description)'}"
            + (f" (suggested screen times: {durations_text(g)})" if g.get("durations") else "")
            for g in guides if allow_adult or g["rating"] != "adult"]
    if not rows:
        return ""
    return ("\n\n## Scene guides you may assign\nFor every scene, list in `guides` the ids of the guides below that "
            "fit it (none is fine). They will be given to the writer of that scene's shots.\n" + "\n".join(rows))


def signature(data: dict) -> str:
    """Changes when any guide the planner would read changes (for resuming plan parts)."""
    ids = sorted(set(project_conf(data)["film"]) | {g["id"] for g in pool(data)})
    return "|".join(f"{i}:{(get(i) or {}).get('body', '')}:{(get(i) or {}).get('description', '')}" for i in ids)


ADULT_RULE = ("\n\n## Cast ages\nEvery character in this film is an adult, 18 or older, with a stated whole-number "
              "age. No character is a minor or described as young-looking, and nothing in the story refers to "
              "children.")


def _seed(f: Path) -> None:
    examples = {
        "monsoon-atmosphere": ({"title": "Monsoon atmosphere", "description": "Rainy scenes: use for any scene set "
                                "in rain, a storm or right after it.", "rating": "all_ages",
                                "stages": ["plan", "shots"], "tags": ["weather", "mood"]},
                               "- Rain is always visible: streaks against a light source, drips from eaves, puddles "
                               "with ripples.\n- Light is grey-blue outside, warm tungsten inside; windows fog at the "
                               "edges.\n- Sound: steady rain on a tin or tiled roof, distant thunder every few "
                               "shots, water gurgling in a drain.\n- Characters' hair and clothes are damp after "
                               "they come in from outside."),
        "bedtime-story-pacing": ({"title": "Bedtime story pacing", "description": "Gentle children's films: slow "
                                  "pace, soft sound, a calm ending.", "rating": "all_ages",
                                  "stages": ["story", "plan", "shots"], "tags": ["kids", "pacing"]},
                                 "- Shots are long (5–8 s) with slow camera moves: gentle push-ins, no whip pans."
                                 "\n- No loud sudden sounds; music is soft and melodic.\n- Every scene ends on a "
                                 "warm, safe beat. The last scene ends quietly, with someone falling asleep or "
                                 "the lights going down."),
        "comedy-timing": ({"title": "Comedy timing", "description": "Scenes with a gag or a punchline.",
                           "rating": "all_ages", "stages": ["plan", "shots", "chat", "fixes"],
                           "tags": ["genre"]},
                          "- Set the gag up in a wide shot, then cut to a close-up for the reaction.\n- Leave a "
                          "beat of silence (about half a second) before the punchline line or sound.\n- Reaction "
                          "shots are short (2–3 s); the reaction is in the face, not explained in dialogue."),
    }
    for gid, (meta, body) in examples.items():
        (f / f"{gid}.md").write_text(_dump(meta, body), encoding="utf-8")
