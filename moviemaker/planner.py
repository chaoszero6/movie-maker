"""Story or hint -> plan.json, in parts so a long story never has to fit in one answer.

  1. hint -> story (when the input is a hint, or a story too thin for the target length)
  2. story -> bible: title, logline, style, characters (with ages), locations, scenes (no shots yet)
  3. one scene at a time -> its shots
Each part is checked with pydantic and the plan rules, and repaired by the model up to three times.
"""
from __future__ import annotations

import json
import re
from typing import Callable, Optional

from pydantic import BaseModel, Field

from . import config
from . import guides as G
from . import poses
from .llm import Client
from .schema import (QMA_DISTANCES, QMA_ELEVATIONS, QMA_VIEWS, Character, Location, Plan, Scene, SeriesBible,
                     Shot, plan_problems)


class StoryOut(BaseModel):
    title: str
    story: str


class SceneBrief(BaseModel):
    id: str
    title: str
    location_id: Optional[str] = None
    time_of_day: str = ""
    summary: str = Field(description="What happens in this scene, in order, with the dialogue that matters.")
    target_seconds: float = Field(description="Screen time for this scene.")
    guides: list[str] = Field(default_factory=list, description="ids of the scene guides that fit this scene")
    covers: list[int] = Field(default_factory=list, description="Numbers of the REQUIRED items this scene shows "
                              "(when the user gave a required list); empty otherwise.")


class BibleOut(BaseModel):
    title: str
    logline: str
    style: str
    characters: list[Character]
    locations: list[Location]
    scenes: list[SceneBrief]


class SeriesBibleOut(BaseModel):
    title: str
    logline: str
    style: str
    characters: list[Character]
    locations: list[Location]


class ShotsOut(BaseModel):
    shots: list[Shot]


CHAIN_TEXT = (
    "`start` — one Qwen keyframe is painted per SCENE, and later shots chain from the previous clip. The first shot of "
    "a scene always has `start: \"keyframe\"`. For the others choose: `continue` (the same take goes on: the video "
    "starts from the previous clip's last frames and sound; its video_prompt begins from where the previous shot "
    "ended; `keyframe_prompt` may be empty), `cut` (a cut to a new camera angle of the same moment: give `camera` "
    "with `view` (front view, front-right quarter view, right side view, back-right quarter view, back view, "
    "back-left quarter view, left side view, front-left quarter view), `elevation` (low-angle shot, eye-level shot, "
    "elevated shot, high-angle shot) and `distance` (close-up, medium shot, wide shot), all relative to the "
    "previous shot's camera; `keyframe_prompt` may be empty) or `keyframe` (a new painted first frame: only after a "
    "time jump or a move to another place inside the scene; write its `keyframe_prompt`). Most shots are `continue` "
    "or `cut`. List in `ref_characters` anyone who enters the frame in this shot or whose face the previous shot "
    "did not show (their sheet is given to the video model). Do not use `continuous_with_next` in this mode.\n\n")


def _fill(template: str, **values) -> str:
    for k, v in values.items():
        template = template.replace("{{" + k + "}}", str(v))
    return template


def _ctx(render: dict) -> dict:
    return {"target_length": int(render.get("target_length_s", 60)),
            "shot_length": f"{float(render.get('shot_length_s', 5)):g}",
            "max_shot": f"{float(render.get('max_shot_length_s', 10)):g}",
            "chain": CHAIN_TEXT if render.get("keyframe_mode", "shot") == "scene" else "",
            "pace": config.PACES.get(render.get("pace", "normal"), config.PACES["normal"])["text"],
            "orientation": {"16:9": "landscape 16:9", "9:16": "vertical 9:16 (phone screen)"}.get(
                render.get("orientation"), f"custom {render.get('custom_width')}x{render.get('custom_height')}")}


def needs_story(kind: str, text: str, hint_words: int) -> bool:
    return kind == "hint" or len(text.split()) < hint_words


def clean_required(items) -> list[str]:
    """The user's 'must include' list: short non-empty lines, at most 20."""
    out = []
    for x in items or []:
        x = " ".join(str(x).split())[:300]
        if x:
            out.append(x)
    return out[:20]


def required_block(items: list[str]) -> str:
    """Appended to the directing notes of the story and plan steps."""
    items = clean_required(items)
    if not items:
        return ""
    rows = "\n".join(f"{i}. {t}" for i, t in enumerate(items, 1))
    return ("\n\nREQUIRED - the film must include every item below, in this order, each as its own clear scene or "
            "beat (shown, not implied, not skipped). When an item names a duration, give that scene or beat that "
            f"much screen time. Do not write the word REQUIRED in any scene text; only list the item's number in the "
            f"scene's `covers`.\n{rows}")


def write_story(llm: Client, hint: str, notes: str, render: dict, log: Callable[[str], None],
                extra: str = "") -> StoryOut:
    system = _fill(config.prompt_text("hint"), **_ctx(render)) + extra
    user = f"Hint:\n{hint.strip()}\n\nDirecting notes:\n{notes.strip() or '(none)'}"
    log("writing the story from the hint")
    return llm.json(StoryOut, system, user, on_wait=log)


def write_series_bible(llm: Client, premise: str, title: str, notes: str, render: dict,
                       log: Callable[[str], None], extra: str = "") -> SeriesBible:
    """Premise -> the series bible: title, logline, style, the main cast (with ages) and the main places."""
    system = _fill(config.prompt_text("series"), **_ctx(render)) + extra
    user = (f"Title the user chose: {title or '(none — choose one)'}\n\nDirecting notes:\n{notes.strip() or '(none)'}"
            f"\n\nPremise:\n{premise.strip()}")

    def check(b: SeriesBibleOut) -> list[str]:
        probs = [f"character {c.id}: give a whole-number age" for c in b.characters if c.age is None]
        for items, what in ((b.characters, "character"), (b.locations, "location")):
            ids = [x.id for x in items]
            if len(ids) != len(set(ids)):
                probs.append(f"{what} ids must be unique")
        if not b.characters:
            probs.append("the series needs at least one character")
        return probs

    log("writing the series bible: style, cast and places")
    out = llm.json(SeriesBibleOut, system, user, extra_check=check, on_wait=log)
    b = SeriesBible.model_validate(out.model_dump())
    for x in b.characters + b.locations:
        x.introduced_in = ""
    if title.strip():
        b.title = title.strip()
    return b


def write_bible(llm: Client, story: str, title: str, notes: str, render: dict,
                log: Callable[[str], None], extra: str = "", pool_ids: set[str] | None = None,
                more_check: Callable[[BibleOut], list[str]] | None = None,
                required: list[str] | None = None) -> BibleOut:
    ctx = _ctx(render)
    required = clean_required(required)
    task = ("read the story and write the film's bible: title, logline, visual style, characters, locations, and "
            "the list of scenes (each with its location, time of day, what happens, and its screen time; the "
            "screen times add up to about the film length). No shots yet.")
    system = _fill(config.prompt_text("planner"), task=task, guide="", **ctx) + extra
    pool_ids = pool_ids or set()
    user = (f"Title the user chose: {title or '(none — choose one)'}\n\nDirecting notes:\n{notes.strip() or '(none)'}"
            f"\n\nStory:\n{story}")

    def check(b: BibleOut) -> list[str]:
        probs = []
        loc_ids = {l.id for l in b.locations}
        if not b.scenes:
            probs.append("there are no scenes")
        for c in b.characters:
            if c.age is None:
                probs.append(f"character {c.id}: give a whole-number age")
        for s in b.scenes:
            if s.location_id and s.location_id not in loc_ids:
                probs.append(f"scene {s.id}: location_id {s.location_id!r} is not one of the locations")
        for s in b.scenes:
            bad = [g for g in s.guides if g not in pool_ids]
            if bad:
                probs.append(f"scene {s.id}: guides {bad} are not in the list of scene guides")
        ids = [s.id for s in b.scenes]
        if len(ids) != len(set(ids)):
            probs.append("scene ids must be unique")
        covered = {n for s in b.scenes for n in s.covers}
        for n, text in enumerate(required, 1):
            if n not in covered:
                probs.append(f"REQUIRED item {n} ({text!r}) is not shown by any scene: add a scene for it and put "
                             f"{n} in that scene's `covers`")
        if more_check:
            probs += more_check(b)
        return probs

    log("planning characters, locations and scenes")
    return llm.json(BibleOut, system, user, extra_check=check, on_wait=log)


def write_shots(llm: Client, story: str, bible: BibleOut, scene: SceneBrief, notes: str, render: dict,
                log: Callable[[str], None], prev_shots: list[Shot], extra: str = "",
                guide_durations: list[dict] | None = None, pose_ids: set[str] | None = None) -> list[Shot]:
    ctx = _ctx(render)
    task = (f"write the shots of scene {scene.id} ('{scene.title}'), about {scene.target_seconds:g} seconds of "
            f"screen time in total. Shot ids are '{scene.id}_01', '{scene.id}_02', ...")
    if scene.covers:
        task += (f" This scene is where REQUIRED item(s) {', '.join(map(str, scene.covers))} of the directing notes "
                 f"must be shown: make them the clear, visible content of its shots.")
    dur_lo = dur_hi = None
    if guide_durations:
        dur_lo = min(d["min_s"] for d in guide_durations)
        dur_hi = max(d["max_s"] for d in guide_durations)
        labels = "; ".join(f"{d['label']} {d['min_s']:g}–{d['max_s']:g} s" for d in guide_durations)
        task += (f" This scene follows guides with suggested screen times ({labels}): size each shot's duration_s "
                 f"to the technique it shows.")
    guide = _fill(config.prompt_text("shot_prompt_guide"), **ctx)
    system = _fill(config.prompt_text("planner"), task=task, guide=guide, **ctx) + extra
    bible_json = bible.model_dump(mode="json")
    prev = [{"id": s.id, "video_prompt": s.video_prompt, "blocking": [b.model_dump() for b in s.blocking]}
            for s in prev_shots[-2:]]
    user = (f"Directing notes:\n{notes.strip() or '(none)'}\n\nFilm bible:\n{json.dumps(bible_json, ensure_ascii=False)}"
            f"\n\nThe two shots before this scene (for continuity):\n{json.dumps(prev, ensure_ascii=False)}"
            f"\n\nThe scene to shoot now:\n{scene.model_dump_json()}\n\nThe whole story, for reference:\n{story}")
    char_ids = {c.id for c in bible.characters}
    loc_ids = {l.id for l in bible.locations}
    max_len = float(render.get("max_shot_length_s", 10))
    wps = config.PACES.get(render.get("pace", "normal"), config.PACES["normal"])["wps"]

    def check(out: ShotsOut) -> list[str]:
        probs = []
        if not out.shots:
            probs.append("the scene has no shots")
        for i, sh in enumerate(out.shots):
            for cid in sh.characters:
                if cid not in char_ids:
                    probs.append(f"shot {sh.id}: character id {cid!r} is not in the bible")
            if sh.location_id and sh.location_id not in loc_ids:
                probs.append(f"shot {sh.id}: location_id {sh.location_id!r} is not in the bible")
            if sh.pose_id and pose_ids is not None and sh.pose_id not in pose_ids:
                probs.append(f"shot {sh.id}: pose_id {sh.pose_id!r} is not in the pose library list "
                             f"({', '.join(sorted(pose_ids)) or 'none'}); leave it empty if none fits")
            if render.get("keyframe_mode", "shot") == "scene":
                if i == 0 and sh.start != "keyframe":
                    probs.append(f"shot {sh.id}: the first shot of a scene must have start 'keyframe'")
                if sh.start == "keyframe" and not sh.keyframe_prompt.strip():
                    probs.append(f"shot {sh.id}: a shot with start 'keyframe' needs a keyframe_prompt")
                if sh.start == "cut" and sh.camera is None:
                    probs.append(f"shot {sh.id}: a 'cut' shot needs camera (view, elevation, distance)")
                if sh.camera:
                    for v, allowed, what in ((sh.camera.view, QMA_VIEWS, "view"), (sh.camera.elevation, QMA_ELEVATIONS,
                                                                                   "elevation"),
                                             (sh.camera.distance, QMA_DISTANCES, "distance")):
                        if v not in allowed:
                            probs.append(f"shot {sh.id}: camera {what} {v!r} must be one of {', '.join(allowed)}")
            words = sum(len(q.split()) for q in re.findall(r'"([^"]+)"', sh.video_prompt))
            if words > wps * sh.duration_s + 1:
                probs.append(f"shot {sh.id}: {words} spoken words don't fit {sh.duration_s:g} s at this pace; "
                             f"shorten the line or lengthen the shot")
            if dur_lo is not None and not (dur_lo - 1 <= sh.duration_s <= dur_hi + 1) and \
                    1 <= sh.duration_s <= max_len and dur_lo <= max_len:
                probs.append(f"shot {sh.id}: the guides suggest {dur_lo:g}–{min(dur_hi, max_len):g} s per shot, "
                             f"not {sh.duration_s:g} s")
            if not 1 <= sh.duration_s <= max_len:
                probs.append(f"shot {sh.id}: duration_s must be 1..{max_len:g}")
            if sh.continuous_with_next and i == len(out.shots) - 1:
                probs.append(f"shot {sh.id}: the last shot of a scene cannot be continuous_with_next")
        return probs                  # continuity is only a warning (shown on the plan), never a reason to retry

    return llm.json(ShotsOut, system, user, extra_check=check, on_wait=log).shots


class Guides:
    """What the planner needs to know about the user's guides for one film."""

    def __init__(self, film: list[str] | None = None, pool: list[dict] | None = None, allow_adult: bool = False,
                 vet: Callable[[Plan], bool] | None = None):
        self.film = list(film or [])
        self.pool = list(pool or [])
        self.allow_adult = allow_adult          # before the cast is known: no minor in the story or notes
        self.vet = vet                          # given the cast: may adult guides be used? (may raise)

    def film_has_adult(self) -> bool:
        return any((G.get(i) or {}).get("rating") == "adult" for i in self.film)

    def rule(self, allow: bool) -> str:
        return G.ADULT_RULE if allow and self.film_has_adult() else ""


def make_plan(llm: Client, story: str, title: str, notes: str, render: dict, log: Callable[[str], None],
              existing_bible: dict | None = None, done_scenes: dict | None = None,
              save_part: Callable[[str, dict], None] | None = None, guides: Guides | None = None,
              series_extra: str = "", more_check: Callable[[BibleOut], list[str]] | None = None,
              series_bible: SeriesBible | None = None,
              status: Callable[[str, int, int], None] | None = None, required: list[str] | None = None) -> Plan:
    """The whole plan. `existing_bible`/`done_scenes` resume a plan whose parts were saved earlier.
    For a series episode, `series_extra` describes the series and `more_check` adds its checks to the bible's."""
    gd = guides or Guides()
    pool = [g for g in gd.pool if gd.allow_adult or g["rating"] != "adult"]
    if existing_bible:
        bible = BibleOut.model_validate(existing_bible)
    else:
        extra = G.block(gd.film, "plan", gd.allow_adult) + G.catalogue(pool, gd.allow_adult) + gd.rule(gd.allow_adult)
        bible = write_bible(llm, story, title, notes, render, log, extra=extra + series_extra,
                            pool_ids={g["id"] for g in pool}, more_check=more_check, required=required)
    for sb in bible.scenes:       # the word is the prompt's, not part of the scene
        sb.summary = re.sub(r"^\s*REQUIRED\s*[-—:]*\s*", "", sb.summary)
    if save_part and not existing_bible:
        save_part("bible", bible.model_dump(mode="json"))
    if series_bible is not None:
        # the series' characters, places and style win before any shot is written
        from .series import lock
        sketch = Plan(title=bible.title, style=bible.style, characters=bible.characters, locations=bible.locations)
        changed = lock(sketch, series_bible)
        if changed:
            bible.characters, bible.locations, bible.style = sketch.characters, sketch.locations, sketch.style
            log("kept the series version of: " + ", ".join(changed))
    if title.strip():
        bible.title = title.strip()
    # now the cast is known: adult guides only for an all-adult cast
    allow = gd.allow_adult
    if gd.vet:
        sketch = Plan(title=bible.title, logline=bible.logline, style=bible.style, characters=bible.characters,
                      locations=bible.locations,
                      scenes=[Scene(id=sb.id, title=sb.title, location_id=sb.location_id, summary=sb.summary,
                                    guides=sb.guides) for sb in bible.scenes])
        allow = gd.vet(sketch)
    if not allow:
        for sb in bible.scenes:
            kept = [g for g in sb.guides if (G.get(g) or {}).get("rating") != "adult"]
            if kept != sb.guides:
                log(f"scene {sb.id}: adult guides left out (the cast is not all adults)")
                sb.guides = kept
    scenes: list[Scene] = []
    all_shots: list[Shot] = []
    done_scenes = done_scenes or {}
    total = len(bible.scenes)
    for n, sb in enumerate(bible.scenes, 1):
        if status:      # one clear line: which scene is being written, out of how many
            status(f"Planning shots: scene {n} of {total} ({sb.title or sb.id}), {len(all_shots)} shots so far", n - 1,
                   total)
        if sb.id in done_scenes:
            shots = [Shot.model_validate(s) for s in done_scenes[sb.id]]
        else:
            extra = G.block(gd.film + [g for g in sb.guides if g not in gd.film], "shots", allow) + gd.rule(allow)
            extra += poses.catalogue(allow)
            if sb.guides:
                log(f"scene {sb.id} guides: {', '.join(sb.guides)}")
            used = [G.get(g) or {} for g in gd.film + [g for g in sb.guides if g not in gd.film]]
            durs = [d for g in used if "shots" in g.get("stages", ()) and (allow or g.get("rating") != "adult")
                    for d in g.get("durations", [])]
            shots = write_shots(llm, story, bible, sb, notes, render, log, all_shots, extra=extra,
                                guide_durations=durs, pose_ids={e["id"] for e in poses.list_all() if poses.allowed(e, allow)})
            if save_part:
                save_part(f"scene_{sb.id}", {"shots": [s.model_dump(mode="json") for s in shots]})
        # shot ids must be unique across the film
        seen = {s.id for s in all_shots}
        for i, sh in enumerate(shots, 1):
            if sh.id in seen:
                sh.id = f"{sb.id}_{i:02d}"
        all_shots += shots
        scenes.append(Scene(id=sb.id, title=sb.title, location_id=sb.location_id, time_of_day=sb.time_of_day,
                            summary=sb.summary, target_seconds=sb.target_seconds, guides=sb.guides, shots=shots))
    plan = Plan(title=bible.title, logline=bible.logline, style=bible.style, characters=bible.characters,
                locations=bible.locations, scenes=scenes)
    if status:
        status(f"Plan written: {total} scenes, {len(all_shots)} shots", total, total)
    probs = plan_problems(plan, render)
    if probs:
        log("plan check: " + "; ".join(probs[:6]))
    return plan
