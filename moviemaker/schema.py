"""The production plan (plan.json): characters, locations, scenes and shots."""
from __future__ import annotations

import re
from typing import Optional

from pydantic import BaseModel, Field, field_validator

FPS = 24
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
    wardrobe: str = ""
    voice: str = ""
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
            if not sh.keyframe_prompt.strip() or not sh.video_prompt.strip():
                out.append(f"shot {sh.id}: keyframe_prompt and video_prompt must not be empty")
            if sh.overrides.mode and sh.overrides.mode not in ("i2va", "fl2va", "ref2va", "t2va"):
                out.append(f"shot {sh.id}: unknown mode {sh.overrides.mode!r}")
    return out
