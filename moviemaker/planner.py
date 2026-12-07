"""Story or hint -> plan.json, in parts so a long story never has to fit in one answer.

  1. hint -> story (when the input is a hint, or a story too thin for the target length)
  2. story -> bible: title, logline, style, characters (with ages), locations, scenes (no shots yet)
  3. one scene at a time -> its shots
Each part is checked with pydantic and the plan rules, and repaired by the model up to three times.
"""
from __future__ import annotations

import json
from typing import Callable, Optional

from pydantic import BaseModel, Field

from . import config
from . import guides as G
from .llm import Client
from .schema import Character, Location, Plan, Scene, SeriesBible, Shot, plan_problems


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


def _fill(template: str, **values) -> str:
    for k, v in values.items():
        template = template.replace("{{" + k + "}}", str(v))
    return template


def _ctx(render: dict) -> dict:
    return {"target_length": int(render.get("target_length_s", 60)),
            "shot_length": f"{float(render.get('shot_length_s', 5)):g}",
            "max_shot": f"{float(render.get('max_shot_length_s', 10)):g}",
            "orientation": {"16:9": "landscape 16:9", "9:16": "vertical 9:16 (phone screen)"}.get(
                render.get("orientation"), f"custom {render.get('custom_width')}x{render.get('custom_height')}")}


def needs_story(kind: str, text: str, hint_words: int) -> bool:
    return kind == "hint" or len(text.split()) < hint_words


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
                more_check: Callable[[BibleOut], list[str]] | None = None) -> BibleOut:
    ctx = _ctx(render)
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
        if more_check:
            probs += more_check(b)
        return probs

    log("planning characters, locations and scenes")
    return llm.json(BibleOut, system, user, extra_check=check, on_wait=log)


def write_shots(llm: Client, story: str, bible: BibleOut, scene: SceneBrief, notes: str, render: dict,
                log: Callable[[str], None], prev_shots: list[Shot], extra: str = "") -> list[Shot]:
    ctx = _ctx(render)
    task = (f"write the shots of scene {scene.id} ('{scene.title}'), about {scene.target_seconds:g} seconds of "
            f"screen time in total. Shot ids are '{scene.id}_01', '{scene.id}_02', ...")
    guide = _fill(config.prompt_text("shot_prompt_guide"), **ctx)
    system = _fill(config.prompt_text("planner"), task=task, guide=guide, **ctx) + extra
    bible_json = bible.model_dump(mode="json")
    prev = [{"id": s.id, "video_prompt": s.video_prompt} for s in prev_shots[-2:]]
    user = (f"Directing notes:\n{notes.strip() or '(none)'}\n\nFilm bible:\n{json.dumps(bible_json, ensure_ascii=False)}"
            f"\n\nThe two shots before this scene (for continuity):\n{json.dumps(prev, ensure_ascii=False)}"
            f"\n\nThe scene to shoot now:\n{scene.model_dump_json()}\n\nThe whole story, for reference:\n{story}")
    char_ids = {c.id for c in bible.characters}
    loc_ids = {l.id for l in bible.locations}
    max_len = float(render.get("max_shot_length_s", 10))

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
            if not 1 <= sh.duration_s <= max_len:
                probs.append(f"shot {sh.id}: duration_s must be 1..{max_len:g}")
            if sh.continuous_with_next and i == len(out.shots) - 1:
                probs.append(f"shot {sh.id}: the last shot of a scene cannot be continuous_with_next")
        return probs

    log(f"writing the shots of scene {scene.id}")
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
              series_bible: SeriesBible | None = None) -> Plan:
    """The whole plan. `existing_bible`/`done_scenes` resume a plan whose parts were saved earlier.
    For a series episode, `series_extra` describes the series and `more_check` adds its checks to the bible's."""
    gd = guides or Guides()
    pool = [g for g in gd.pool if gd.allow_adult or g["rating"] != "adult"]
    if existing_bible:
        bible = BibleOut.model_validate(existing_bible)
    else:
        extra = G.block(gd.film, "plan", gd.allow_adult) + G.catalogue(pool, gd.allow_adult) + gd.rule(gd.allow_adult)
        bible = write_bible(llm, story, title, notes, render, log, extra=extra + series_extra,
                            pool_ids={g["id"] for g in pool}, more_check=more_check)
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
    for sb in bible.scenes:
        if sb.id in done_scenes:
            shots = [Shot.model_validate(s) for s in done_scenes[sb.id]]
        else:
            extra = G.block(gd.film + [g for g in sb.guides if g not in gd.film], "shots", allow) + gd.rule(allow)
            if sb.guides:
                log(f"scene {sb.id} guides: {', '.join(sb.guides)}")
            shots = write_shots(llm, story, bible, sb, notes, render, log, all_shots, extra=extra)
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
    probs = plan_problems(plan, render)
    if probs:
        log("plan check: " + "; ".join(probs[:6]))
    return plan
