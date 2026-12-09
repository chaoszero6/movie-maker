"""The production plan (plan.json): characters, locations, scenes and shots."""
from __future__ import annotations

import re
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

FPS = 24
# camera words of the Qwen Image 2.1 multi-angle LoRA (QMA): "<qma> {view} {elevation} {distance}"
QMA_VIEWS = ("front view", "front-right quarter view", "right side view", "back-right quarter view", "back view",
             "back-left quarter view", "left side view", "front-left quarter view")
QMA_ELEVATIONS = ("low-angle shot", "eye-level shot", "elevated shot", "high-angle shot")
QMA_DISTANCES = ("close-up", "medium shot", "wide shot")
ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")


def frames_for(seconds: float) -> int:
    """The nearest valid MiniMax H3 length: 5 + 17n frames at 24 fps, n >= 1."""
    n = max(1, round((float(seconds) * FPS - 5) / 17))
    return 5 + 17 * n


def seconds_for(frames: int) -> float:
    return frames / FPS


def _slug_id(v: str) -> str:
    v = re.sub(r"[^a-z0-9_-]+", "_", str(v).strip().lower()).strip("_")[:40]
    return v or "x"


class Character(BaseModel):
    id: str
    name: str
    age: Optional[int] = Field(default=None, description="Whole years. Required; null means not stated.")
    description: str = Field(description="Face, hair, build, skin, distinctive features — what a portrait shows.")
    height_cm: Optional[int] = Field(default=None, description="Height in whole centimetres, so people keep their "
                                                               "relative heights.")
    body: str = Field(default="", description="Build, proportions and posture (e.g. slim, narrow shoulders, "
                                              "slightly stooped).")
    wardrobe: str = ""
    voice: str = Field(default="", description="How they sound: timbre, pitch, pace, accent.")
    introduced_in: str = Field(default="", description="Series only: the episode that added this character "
                                                       "(empty for the series bible). Leave empty.")

    @field_validator("id")
    @classmethod
    def _clean_id(cls, v):
        return _slug_id(v)


class Location(BaseModel):
    id: str
    name: str
    description: str
    introduced_in: str = Field(default="", description="Series only: the episode that added this location "
                                                       "(empty for the series bible). Leave empty.")

    @field_validator("id")
    @classmethod
    def _clean_id(cls, v):
        return _slug_id(v)


class ModelOverride(BaseModel):
    unet: Optional[str] = None
    loras: Optional[list[dict]] = None


class Blocking(BaseModel):
    """Where one person is at the START of a shot (the keyframe), so seats, sides and held things carry on."""
    character: str
    frame: str = Field(default="", description="Where in the frame: left / center / right, foreground / background.")
    place: str = Field(default="", description="Where in the room: 'left end of the sofa', 'behind the counter'.")
    posture: str = Field(default="", description="sitting, standing, lying on the back, kneeling ...")
    facing: str = Field(default="", description="Who or what they face: 'towards Arjun', 'the camera'.")
    holding_left: str = ""
    holding_right: str = ""
    contact: str = Field(default="", description="Body contact with another person, limb by limb ('her head on his "
                                                  "right shoulder'). Empty when nobody touches.")
    attire: str = Field(default="", description="What they wear at the START of the shot when it differs from their "
                        "usual wardrobe or changes in the story ('maroon lehenga, no dupatta', 'unbuttoned sherwani, "
                        "bare chest', 'nude'). Empty = their usual wardrobe. It carries on from where the previous "
                        "shot ended; clothes change only through an action in the video_prompt.")


class CameraAngle(BaseModel):
    view: str = "front view"
    elevation: str = "eye-level shot"
    distance: str = "medium shot"


class ShotOverrides(BaseModel):
    mode: Optional[str] = None                 # i2va | fl2va | ref2va | t2va
    seed: Optional[int] = None
    pass2_enabled: Optional[bool] = None
    pass2_denoise: Optional[float] = None
    keyframe_models: Optional[ModelOverride] = None
    video_pass1_models: Optional[ModelOverride] = None
    video_pass2_models: Optional[ModelOverride] = None


class Shot(BaseModel):
    id: str
    duration_s: float = 5.0
    characters: list[str] = Field(default_factory=list, description="ids of the characters visible in the shot")
    location_id: Optional[str] = None          # defaults to the scene's location
    keyframe_prompt: str = Field(description="The still first frame: shot size, framing, who is where, pose, "
                                             "expression, setting, light, style.")
    video_prompt: str = Field(description="What happens over the clip: action, camera move, dialogue, sound.")
    continuous_with_next: bool = False
    blocking: list[Blocking] = Field(default_factory=list, description="Per person: where, posture, what they hold, "
                                     "touch. Starts from where the previous shot ended.")
    start: Literal["keyframe", "continue", "cut"] = Field(
        default="keyframe", description="How the shot begins when keyframes are made once per scene: keyframe = a "
        "new painted first frame; continue = from the previous clip's last frames; cut = a new camera angle on "
        "the previous clip's last frame.")
    camera: Optional[CameraAngle] = Field(default=None, description="For start=cut: the new angle, relative to the "
                                          "previous shot's camera.")
    ref_characters: list[str] = Field(default_factory=list, description="Characters whose sheet is given to the "
                                      "video model: anyone entering the frame or whose face was hidden.")
    pose_id: str = Field(default="", description="A pose from the pose library when the shot shows one of its "
                         "arrangements of two people; its picture fixes who is where.")
    overrides: ShotOverrides = Field(default_factory=ShotOverrides)

    @field_validator("id")
    @classmethod
    def _clean_id(cls, v):
        return _slug_id(v)

    @property
    def frames(self) -> int:
        return frames_for(self.duration_s)


class Scene(BaseModel):
    id: str
    title: str = ""
    location_id: Optional[str] = None
    time_of_day: str = ""
    summary: str = ""
    target_seconds: Optional[float] = None
    guides: list[str] = Field(default_factory=list, description="ids of the user's guides that apply to this scene")
    shots: list[Shot] = Field(default_factory=list)

    @field_validator("id")
    @classmethod
    def _clean_id(cls, v):
        return _slug_id(v)


class Plan(BaseModel):
    title: str
    logline: str = ""
    style: str = Field(default="", description="One visual style for every image and clip.")
    characters: list[Character] = Field(default_factory=list)
    locations: list[Location] = Field(default_factory=list)
    scenes: list[Scene] = Field(default_factory=list)

    def shots(self) -> list[tuple[Scene, Shot]]:
        return [(sc, sh) for sc in self.scenes for sh in sc.shots]

    def shot(self, shot_id: str) -> tuple[Scene, Shot]:
        for sc, sh in self.shots():
            if sh.id == shot_id:
                return sc, sh
        raise KeyError(shot_id)

    def character(self, cid: str) -> Optional[Character]:
        return next((c for c in self.characters if c.id == cid), None)

    def location(self, lid: Optional[str]) -> Optional[Location]:
        return next((l for l in self.locations if l.id == lid), None)

    def shot_location(self, scene: Scene, shot: Shot) -> Optional[Location]:
        return self.location(shot.location_id or scene.location_id)

    def all_text(self) -> list[tuple[str, str]]:
        """Every free-text field with where it sits, for the rating check."""
        out = [("title", self.title), ("logline", self.logline), ("style", self.style)]
        for c in self.characters:
            out += [(f"character {c.id}", f"{c.name}. {c.description}. {c.wardrobe}. {c.voice}")]
        for l in self.locations:
            out += [(f"location {l.id}", f"{l.name}. {l.description}")]
        for sc in self.scenes:
            out += [(f"scene {sc.id}", f"{sc.title}. {sc.summary}")]
            for sh in sc.shots:
                out += [(f"shot {sh.id} keyframe", sh.keyframe_prompt), (f"shot {sh.id} video", sh.video_prompt)]
                for b in sh.blocking:        # who is where, holding what, wearing what: all of it is checked too
                    text = ". ".join(x for x in (b.posture, b.place, b.contact, b.attire) if x)
                    if text:
                        out.append((f"shot {sh.id} blocking {b.character}", text))
        return out


class SeriesBible(BaseModel):
    """What every episode of a series shares: the style, the cast and the places."""
    title: str
    logline: str = ""
    style: str = Field(default="", description="One visual style for every episode.")
    characters: list[Character] = Field(default_factory=list)
    locations: list[Location] = Field(default_factory=list)

    def as_plan(self) -> Plan:
        return Plan(title=self.title, logline=self.logline, style=self.style, characters=self.characters,
                    locations=self.locations, scenes=[])


def bible_problems(b: SeriesBible) -> list[str]:
    out: list[str] = []
    for ids, what in (([c.id for c in b.characters], "character"), ([l.id for l in b.locations], "location")):
        dup = {i for i in ids if ids.count(i) > 1}
        if dup:
            out.append(f"duplicate {what} ids: {sorted(dup)}")
    for c in b.characters:
        if c.age is None:
            out.append(f"character {c.id}: give a whole-number age")
    if not b.characters and not b.locations:
        out.append("the series has no characters and no locations")
    return out


MAX_REFS_PER_KEYFRAME = 16


def plan_problems(plan: Plan, render: dict | None = None) -> list[str]:
    """Rule checks beyond the schema. Returned as plain sentences (they go back to the planner to fix)."""
    render = render or {}
    max_len = float(render.get("max_shot_length_s", 12))
    out: list[str] = []
    char_ids = [c.id for c in plan.characters]
    loc_ids = [l.id for l in plan.locations]
    for ids, what in ((char_ids, "character"), (loc_ids, "location")):
        dup = {i for i in ids if ids.count(i) > 1}
        if dup:
            out.append(f"duplicate {what} ids: {sorted(dup)}")
    if not plan.characters and not plan.locations:
        out.append("the plan has no characters and no locations")
    for c in plan.characters:
        if c.age is None:
            out.append(f"character {c.id}: give a whole-number age")
    shot_ids = [sh.id for _, sh in plan.shots()]
    dup = {i for i in shot_ids if shot_ids.count(i) > 1}
    if dup:
        out.append(f"duplicate shot ids: {sorted(dup)}")
    if not shot_ids:
        out.append("the plan has no shots")
    for sc in plan.scenes:
        if sc.location_id and sc.location_id not in loc_ids:
            out.append(f"scene {sc.id}: unknown location_id {sc.location_id!r}")
        if not sc.shots:
            out.append(f"scene {sc.id}: has no shots")
        for i, sh in enumerate(sc.shots):
            for cid in sh.characters:
                if cid not in char_ids:
                    out.append(f"shot {sh.id}: unknown character id {cid!r}")
            if sh.location_id and sh.location_id not in loc_ids:
                out.append(f"shot {sh.id}: unknown location_id {sh.location_id!r}")
            if len(sh.characters) + 1 > MAX_REFS_PER_KEYFRAME:
                out.append(f"shot {sh.id}: at most {MAX_REFS_PER_KEYFRAME - 1} characters in one shot")
            if not 1.0 <= sh.duration_s <= max_len + 0.01:
                out.append(f"shot {sh.id}: duration_s must be between 1 and {max_len:g}")
            if sh.continuous_with_next and i == len(sc.shots) - 1:
                out.append(f"shot {sh.id}: continuous_with_next is only allowed when the next shot is in the "
                           f"same scene")
            scene_kf = render.get("keyframe_mode", "shot") == "scene" and i > 0 and sh.start != "keyframe"
            if (not sh.keyframe_prompt.strip() and not scene_kf) or not sh.video_prompt.strip():
                out.append(f"shot {sh.id}: keyframe_prompt and video_prompt must not be empty")
            for b in sh.blocking:
                if b.character not in sh.characters:
                    out.append(f"shot {sh.id}: blocking names {b.character!r}, who is not in the shot")
            for cid in sh.ref_characters:
                if cid not in sh.characters:
                    out.append(f"shot {sh.id}: ref_characters names {cid!r}, who is not in the shot")
            if sh.camera:
                for v, allowed, what in ((sh.camera.view, QMA_VIEWS, "view"), (sh.camera.elevation, QMA_ELEVATIONS, "elevation"),
                                         (sh.camera.distance, QMA_DISTANCES, "distance")):
                    if v not in allowed:
                        out.append(f"shot {sh.id}: camera {what} {v!r} must be one of {', '.join(allowed)}")
            if render.get("keyframe_mode", "shot") == "scene" and i == 0 and sh.start != "keyframe":
                out.append(f"shot {sh.id}: the first shot of a scene must have start 'keyframe'")
            if sh.overrides.mode and sh.overrides.mode not in ("i2va", "fl2va", "ref2va", "t2va"):
                out.append(f"shot {sh.id}: unknown mode {sh.overrides.mode!r}")
    return out


_CLOTHES = re.compile(r"\b(remov\w*|undress\w*|unbutton\w*|unfasten\w*|unhook\w*|untie\w*|unwrap\w*|unzip\w*|"
                      r"off|dress\w*|puts?\s+on|putting\s+on|pulls?\s+on|button\w*|fasten\w*|tie[sd]?|wrap\w*|"
                      r"drap\w*|bare[sd]?|exposes?|shed\w*|discard\w*|naked|nude|clothes|garment\w*|"
                      r"slides?\s+down|pushe?s?\s+down|peel\w*|strip\w*)\b", re.I)
_MOVES = re.compile(r"\b(walk|walks|move|moves|swap|swaps|cross|crosses|stand up|stands up|sit down|sits down|"
                    r"turn|turns|rise|rises|get up|gets up|step|steps)\b", re.I)


def _side(frame: str) -> str:
    f = frame.lower()
    return "left" if "left" in f else "right" if "right" in f else ""


def continuity_problems(plan: Plan, before: Shot | None = None) -> list[str]:
    """Warnings (not errors): a thing in someone's hand that vanishes between two shots of a scene, or two people
    who swap sides of the frame with no movement written. `before` is the shot ahead of the first scene's first."""
    out: list[str] = []
    for sc in plan.scenes:
        prev = before if sc is plan.scenes[0] else None
        for sh in sc.shots:
            if prev is not None:
                out += _pair_problems(plan, prev, sh)
            prev = sh
    return out


def _pair_problems(plan: Plan, a: Shot, b: Shot) -> list[str]:
    out = []
    text = f"{a.video_prompt} {b.video_prompt}".lower()
    bmap = {x.character: x for x in b.blocking}
    for x in a.blocking:
        y = bmap.get(x.character)
        if y is None:
            continue
        name = (plan.character(x.character).name if plan.character(x.character) else x.character)
        for hand in ("holding_left", "holding_right"):
            item = getattr(x, hand).strip()
            if item.lower().startswith(("nothing", "none", "empty", "no ", "-", "n/a")) or len(item.split()) > 6:
                continue                   # not a held thing ('nothing', or a description of touch)
            if item and item.lower() not in (y.holding_left.lower(), y.holding_right.lower()):
                noun = item.lower().split()[-1]
                if noun not in text:
                    out.append(f"{b.id}: {name}'s {item} (held in {a.id}) is gone with no action that explains it")
    if not _CLOTHES.search(a.video_prompt):
        for x in a.blocking:
            y = bmap.get(x.character)
            if y and x.attire.strip() and y.attire.strip() and x.attire.strip().lower() != y.attire.strip().lower():
                name = (plan.character(x.character).name if plan.character(x.character) else x.character)
                out.append(f"{b.id}: {name}'s clothes change ({x.attire.strip()!r} → {y.attire.strip()!r}) but "
                           f"{a.id} shows no one dressing or undressing")
    if not _MOVES.search(a.video_prompt):
        for i, x in enumerate(a.blocking):
            for x2 in a.blocking[i + 1:]:
                y, y2 = bmap.get(x.character), bmap.get(x2.character)
                if not (y and y2):
                    continue
                if _side(x.frame) and _side(x2.frame) and _side(y.frame) and _side(y2.frame) and \
                        _side(x.frame) != _side(x2.frame) and _side(x.frame) == _side(y2.frame) and \
                        _side(x2.frame) == _side(y.frame):
                    out.append(f"{b.id}: {x.character} and {x2.character} swap sides of the frame, but {a.id} "
                               f"shows no movement")
    return out
