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
    creature: bool = Field(default=False, description="True for an animal or other non-human character: the reference "
                                                     "picture shows the whole body instead of a face close-up.")
    voice: str = Field(default="", description="How they sound: timbre, pitch, pace, accent.")
    introduced_in: str = Field(default="", description="Series only: the episode that added this character "
                                                       "(empty for the series bible). Leave empty.")

    @field_validator("id")
    @classmethod
    def _clean_id(cls, v):
        return _slug_id(v)


class Prop(BaseModel):
    """An object that matters to the story and must look the same in every shot (a water pot, a radio, a ring)."""
    id: str
    name: str
    description: str = Field(description="What a product photo shows: shape, size, colour, material, wear.")

    @field_validator("id")
    @classmethod
    def _clean_id(cls, v):
        return _slug_id(v)


class MidFrame(BaseModel):
    at_s: float = Field(description="Seconds into the shot where this frame must appear.")
    prompt: str = Field(description="The still frame at that moment, written like keyframe_prompt.")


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
    visible: str = Field(default="", description="How much of them the frame shows: 'whole body', 'waist up', "
                         "'face close-up', 'legs only, face out of frame', 'from behind'.")
    face_visible: Optional[bool] = Field(default=None, description="False when their face is not in the frame "
                                         "(out of frame, turned away, hidden). Empty = not said.")


class CameraAngle(BaseModel):
    view: str = "front view"
    elevation: str = "eye-level shot"
    distance: str = "medium shot"


class ShotOverrides(BaseModel):
    mode: Optional[str] = None                 # i2va | fl2va | ref2va | t2va
    seed: Optional[int] = None
    pass2_enabled: Optional[bool] = None
    pass2_denoise: Optional[float] = None
    end_frame: Optional[bool] = None           # False: never paint/lock this shot's last frame; True: always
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
    blocking_end: list[Blocking] = Field(default_factory=list, description="Per person: the same things at the END "
                                         "of the shot (its last frame), after the video_prompt's actions. The next "
                                         "shot's blocking starts from here.")
    end_keyframe_prompt: str = Field(default="", description="Only when the last frame looks very different from "
                                     "the first (the camera tilts or pans to reveal a face, a big move): the still "
                                     "LAST frame, written like keyframe_prompt.")
    start: Literal["keyframe", "continue", "cut"] = Field(
        default="keyframe", description="How the shot begins when keyframes are made once per scene: keyframe = a "
        "new painted first frame; continue = from the previous clip's last frames; cut = a new camera angle on "
        "the previous clip's last frame.")
    camera: Optional[CameraAngle] = Field(default=None, description="For start=cut: the new angle, relative to the "
                                          "previous shot's camera.")
    ref_characters: list[str] = Field(default_factory=list, description="Characters whose sheet is given to the "
                                      "video model: anyone entering the frame or whose face was hidden.")
    props: list[str] = Field(default_factory=list, description="ids of the props visible in the shot")
    mid_keyframe: Optional[MidFrame] = Field(default=None, description="Rarely: a frame that must appear at a set "
                                             "moment inside the shot (a face turning to camera at 2 s).")
    pose_id: str = Field(default="", description="A pose from the pose library when the shot shows one of its "
                         "arrangements of two people; its picture fixes who is where.")
    reverse_view: bool = Field(default=False, description="True when the camera looks at the place from the opposite "
                               "side to its establishing picture (a reverse shot in a conversation, the view back "
                               "toward the door): the keyframe then uses the place's second picture.")
    emotional: bool = Field(default=False, description="True only for a moment where someone is moved or reacts, in a "
                            "close-up or medium shot: its video_prompt writes the reaction as it unfolds, eyes first.")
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
    props: list[Prop] = Field(default_factory=list, description="Objects that matter and recur; each gets a picture.")
    scenes: list[Scene] = Field(default_factory=list)

    def prop(self, pid: str) -> Optional[Prop]:
        return next((x for x in self.props if x.id == pid), None)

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
        for x in self.props:
            out += [(f"prop {x.id}", f"{x.name}. {x.description}")]
        for sc in self.scenes:
            out += [(f"scene {sc.id}", f"{sc.title}. {sc.summary}")]
            for sh in sc.shots:
                out += [(f"shot {sh.id} keyframe", sh.keyframe_prompt), (f"shot {sh.id} video", sh.video_prompt)]
                if sh.end_keyframe_prompt:
                    out.append((f"shot {sh.id} end keyframe", sh.end_keyframe_prompt))
                if sh.mid_keyframe:
                    out.append((f"shot {sh.id} middle keyframe", sh.mid_keyframe.prompt))
                for what, blocks in (("blocking", sh.blocking), ("end state", sh.blocking_end)):
                    for b in blocks:     # who is where, holding what, wearing what: all of it is checked too
                        text = ". ".join(x for x in (b.posture, b.place, b.contact, b.attire, b.visible) if x)
                        if text:
                            out.append((f"shot {sh.id} {what} {b.character}", text))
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
    prop_ids = [x.id for x in plan.props]
    for ids, what in ((char_ids, "character"), (loc_ids, "location"), (prop_ids, "prop")):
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
            for what, blocks in (("blocking", sh.blocking), ("blocking_end", sh.blocking_end)):
                for b in blocks:
                    if b.character not in sh.characters:
                        out.append(f"shot {sh.id}: {what} names {b.character!r}, who is not in the shot")
            for cid in sh.ref_characters:
                if cid not in sh.characters:
                    out.append(f"shot {sh.id}: ref_characters names {cid!r}, who is not in the shot")
            for pid in sh.props:
                if pid not in prop_ids:
                    out.append(f"shot {sh.id}: prop {pid!r} is not in the plan's props")
            if sh.mid_keyframe and not 0.3 <= sh.mid_keyframe.at_s <= sh.duration_s - 0.3:
                out.append(f"shot {sh.id}: mid_keyframe.at_s must be inside the shot (0.3 to {sh.duration_s - 0.3:g})")
            if sh.camera:
                for v, allowed, what in ((sh.camera.view, QMA_VIEWS, "view"), (sh.camera.elevation, QMA_ELEVATIONS, "elevation"),
                                         (sh.camera.distance, QMA_DISTANCES, "distance")):
                    if v not in allowed:
                        out.append(f"shot {sh.id}: camera {what} {v!r} must be one of {', '.join(allowed)}")
            if render.get("keyframe_mode", "shot") == "scene" and i == 0 and sh.start != "keyframe":
                out.append(f"shot {sh.id}: the first shot of a scene must have start 'keyframe'")
            if sh.overrides.mode and sh.overrides.mode not in ("i2va", "fl2va", "ref2va", "t2va"):
                out.append(f"shot {sh.id}: unknown mode {sh.overrides.mode!r}")
    from .dialogue import speech_problems    # talking shots long enough for their words (render.speech_rate_s_per_word)
    out += speech_problems(plan, render)[0]
    return out


_CLOTHES = re.compile(r"\b(remov\w*|undress\w*|unbutton\w*|unfasten\w*|unhook\w*|untie\w*|unwrap\w*|unzip\w*|"
                      r"off|dress\w*|puts?\s+on|putting\s+on|pulls?\s+on|button\w*|fasten\w*|tie[sd]?|wrap\w*|"
                      r"drap\w*|bare[sd]?|exposes?|shed\w*|discard\w*|naked|nude|clothes|garment\w*|"
                      r"slides?\s+down|pushe?s?\s+down|peel\w*|strip\w*|hooks?|open\w*|loosen\w*|drops?|"
                      r"falls?|let\w*\s+(?:it|them|the\s+\w+)\s+(?:fall|drop|slide)|shrug\w*|lift\w*\s+off)\b", re.I)
_MOVES = re.compile(r"\b(walk|walks|move|moves|swap|swaps|cross|crosses|stand up|stands up|sit down|sits down|"
                    r"turn|turns|rise|rises|get up|gets up|step|steps)\b", re.I)


def _side(frame: str) -> str:
    f = frame.lower()
    return "left" if "left" in f else "right" if "right" in f else ""


def _inside_problems(plan: Plan, sh: Shot) -> list[str]:
    """A change between a shot's start and end state that its video_prompt does not show."""
    out = []
    start = {x.character: x for x in sh.blocking}
    for y in sh.blocking_end:
        x = start.get(y.character)
        if not x:
            continue
        name = plan.character(y.character).name if plan.character(y.character) else y.character
        if x.attire.strip() and y.attire.strip() and not _same(x.attire, y.attire, True) and \
                not _CLOTHES.search(sh.video_prompt):
            out.append(f"{sh.id}: {name}'s clothes change during the shot but its video_prompt shows no one "
                       f"dressing or undressing")
        for hand in ("holding_left", "holding_right"):
            u, v = getattr(x, hand).strip(), getattr(y, hand).strip()
            if u and len(u.split()) <= 6 and _norm(u) != _norm(v) and not (_words(u) & _words(sh.video_prompt)) and not u.lower().startswith(("nothing", "none", "empty", "no ")):
                out.append(f"{sh.id}: {name}'s {u} is gone by the end of the shot with no action that explains it")
    return out


def continuity_problems(plan: Plan, before: Shot | None = None) -> list[str]:
    """Warnings (not errors): a thing in someone's hand that vanishes between two shots of a scene, or two people
    who swap sides of the frame with no movement written. `before` is the shot ahead of the first scene's first."""
    out: list[str] = []
    last = before
    for sc in plan.scenes:
        prev = before if sc is plan.scenes[0] else None
        if last is not None and sc.shots and sc is not plan.scenes[0]:
            out += _scene_change_problems(plan, last, sc.shots[0])
        if sc.shots:
            last = sc.shots[-1]
        for sh in sc.shots:
            out += _inside_problems(plan, sh)
            if prev is not None:
                out += _pair_problems(plan, prev, sh)
            prev = sh
    return out


def carried_attire_problem(plan: Plan, a: Shot, b: Shot) -> list[str]:
    """Across a scene change only clothes carry over (places and poses start afresh): a person who ended `a` in
    named clothes must start `b` in the same named clothes, or in other named clothes when time has passed. An empty
    attire would put their usual wardrobe back on."""
    out = []
    ends = {x.character: x for x in end_blocking(a) if x.attire.strip()}
    starts = {x.character: x for x in b.blocking}
    for cid in b.characters:
        x = ends.get(cid)
        if x is None:
            continue
        y = starts.get(cid)
        name = plan.character(cid).name if plan.character(cid) else cid
        if y is None or not y.attire.strip():
            out.append(f"{b.id}: {name} ended {a.id} in {x.attire.strip()!r} but {b.id} names no attire, so the "
                       f"usual wardrobe would come back; write the attire they start {b.id} in")
    return out


def _scene_change_problems(plan: Plan, a: Shot, b: Shot) -> list[str]:
    out = carried_attire_problem(plan, a, b)
    ends = {x.character: x for x in end_blocking(a) if x.attire.strip()}
    for y in b.blocking:
        x = ends.get(y.character)
        if x and y.attire.strip() and not _same(x.attire, y.attire, True):
            name = plan.character(y.character).name if plan.character(y.character) else y.character
            out.append(f"{b.id}: {name} starts the scene wearing {y.attire.strip()!r} but the last scene ended in "
                       f"{x.attire.strip()!r} (fine only if time has passed and they changed)")
    return out


def end_blocking(shot: Shot) -> list[Blocking]:
    """Each person's state at the end of the shot: their blocking_end entry, else their start (nothing changed)."""
    ends = {x.character: x for x in shot.blocking_end}
    out = [ends.get(x.character, x) for x in shot.blocking]
    return out + [x for x in shot.blocking_end if x.character not in {y.character for y in shot.blocking}]


def _norm(s: str) -> str:
    return " ".join(s.lower().replace(",", " ").split())


_STOP = {"the", "a", "an", "and", "of", "on", "in", "at", "her", "his", "their", "with", "only", "to", "by", "is",
         "beside", "near", "into", "from", "its", "it", "them", "she", "he", "plain", "still"}


GARMENTS = ("saree", "sari", "pallu", "dupatta", "blouse", "choli", "lehenga", "underskirt", "petticoat", "skirt",
            "kurta", "kurti", "shirt", "t-shirt", "top", "dress", "gown", "shawl", "jacket", "coat", "sweater",
            "sherwani", "dhoti", "veshti", "lungi", "mundu", "trousers", "pants", "jeans", "shorts", "vest",
            "bra", "panties", "underwear", "briefs", "salwar", "kameez", "nightie", "towel", "robe")
_GONE_AFTER = r"(?:\s+\w+){0,2}?\s+(?:gone|off|removed|fallen|dropped|pooled|heaped|discarded|lies|lying|on the floor)\b"


def worn_garments(attire: str) -> set[str]:
    """The garments an attire says are worn: 'sari, dupatta gone' -> {sari}; 'no saree' and 'nude' remove them."""
    text = (attire or "").split(";")[0].lower()
    if re.search(r"\b(nude|naked)\b", text):
        return set()
    out = set()
    for g in GARMENTS:
        for m in re.finditer(rf"\b{re.escape(g)}\b", text):
            before = text[max(0, m.start() - 20):m.start()]
            if re.search(r"\b(no|without)\s+(?:\w+\s+)?$", before):
                continue
            if re.match(_GONE_AFTER, text[m.end():]):
                continue
            out.add(g)
    return out


_OFF = {"no", "gone", "off", "removed", "without", "undone", "unhooked", "unbuttoned", "open", "gaping", "topless",
        "nude", "naked", "bare", "fallen", "dropped", "loose", "untied", "hanging", "pooled", "heaped", "heap",
        "floor", "feet", "unwound", "unwrapped", "slipping"}


def _words(s: str) -> set[str]:
    return {w.rstrip("s") for w in re.findall(r"[a-z]+", s.lower()) if w not in _STOP}


def _same(a: str, b: str, part_only: bool = False) -> bool:
    """Two wordings of one state ('saree heaped at her feet' / 'saree pooled on the mat'): equal enough when most
    of the shorter one's words are in the other. For attire, only what is worn (before ';') counts."""
    if part_only:
        a, b = a.split(";")[0], b.split(";")[0]
        if worn_garments(a) != worn_garments(b):         # a garment taken off or put on is always a change
            return False
    u, v = _words(a), _words(b)
    if not u or not v:
        return True
    if bool(u & _OFF) != bool(v & _OFF):         # 'dupatta gone', 'blouse undone', 'topless' change the state
        return False
    u, v = u - _OFF, v - _OFF
    if not u or not v:
        return True
    return len(u & v) / min(len(u), len(v)) >= 0.5


_POSTURES = ("standing", "sitting", "seated", "kneeling", "lying", "squatting", "crouching", "walking", "leaning",
             "bending", "bent")


def _main_posture(s: str) -> str:
    return next((p for p in _POSTURES if p in s.lower()), "")


def _pair_problems(plan: Plan, a: Shot, b: Shot) -> list[str]:
    out = []
    text = f"{a.video_prompt} {b.video_prompt}".lower()
    bmap = {x.character: x for x in b.blocking}
    if a.blocking_end:              # the next shot starts from where this one ENDED
        for x in end_blocking(a):
            y = bmap.get(x.character)
            if not y:
                continue
            name = plan.character(x.character).name if plan.character(x.character) else x.character
            for f in ("posture", "place"):
                u, v = _norm(getattr(x, f)), _norm(getattr(y, f))
                if f == "posture":           # only the main position counts; arms and weight shift between shots
                    u, v = _main_posture(u), _main_posture(v)
                if u and v and not _same(u, v) and u not in v and v not in u and not _MOVES.search(b.video_prompt):
                    out.append(f"{b.id}: {name} starts {f} {getattr(y, f)!r} but {a.id} ended {getattr(x, f)!r}")
            if x.attire.strip() and y.attire.strip() and not _same(x.attire, y.attire, True):
                out.append(f"{b.id}: {name} starts wearing {y.attire.strip()!r} but {a.id} ended in "
                           f"{x.attire.strip()!r}")
        a = a.model_copy(update={"blocking": end_blocking(a), "video_prompt": ""})
    ended = bool(a.blocking_end)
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
    if not ended and not _CLOTHES.search(a.video_prompt):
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
