#!/usr/bin/env python3
"""Turn a story into stories/<slug>/movie.json with the LOCAL LLM (settings in .env).

Usage:
    python3 write_plan.py path/to/story.txt [--title "Silver Watch"]
    python3 write_plan.py stories/<slug>            # folder that already holds story.txt
                          [--aspect-ratio 16:9] [--language Tamil] [--force]
                          [--direction "use only close-up and 3/4 shots"]

Given a text file, it creates stories/<slug>/ and copies the story there as
story.txt. Put your own face images, an opening frame or voice audio in
stories/<slug>/refs/ first if you have any; everything else is generated.

--direction gives the planner your directing notes (framing, camera, mood,
pacing). They are saved as stories/<slug>/direction.txt and reused whenever the
plan for that story is written again.

The plan is written in small parts, so a long story never has to fit in one
model response:

    stories/<slug>/plan/bible.json        master style, characters, plates   (1 call)
    stories/<slug>/plan/structure.json    the story split into scenes -> beats (parsed or 1 call)
    stories/<slug>/plan/clips_bNNN.json   the clip(s) of story beat NNN      (1 call each)
    stories/<slug>/movie.json             the parts combined

The story is split into BEATS (the smallest units of story — one action, one
moment, one short exchange), grouped into SCENES (one place and time). Each beat
becomes one or more clips: the planner expands a beat into as many clips as its
detail needs, and the pacing is SLOW so every moment is shown and explained.
There is no fixed number of clips, beats or scenes.

Each part is validated as soon as it is written (check_plan.py) and problems
are sent back to the model, up to PLAN_ATTEMPTS times per part. A run that
stops half-way resumes from the parts already on disk. If the model spends its
whole token budget thinking, that part is retried at the next lower effort.

The model is LOCAL_LLM_* in .env (LOCAL_LLM_EFFORT is its reasoning effort).
The planning rules are the creative sections of
movie-maker-preset/cordis.patch.yml, so the preset stays the single source of
truth for the prompt format.

This script prints paths, counts and status only — never story or plan text —
so its output is safe to show to the cloud operator (agent.py).
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import math
import re
import secrets
import subprocess
import sys
import time
from pathlib import Path

import adults_only
import config
import llm
from check_plan import (FPS, MAX_FRAMES, MIN_FRAMES, SECTIONS, anchor_path, check, check_bible,
                        normalize_prompt)

HERE = Path(__file__).resolve().parent
PRESET = HERE / "movie-maker-preset" / "cordis.patch.yml"
ASPECT_RATIOS = ["16:9", "9:16", "1:1", "4:3", "3:4"]
EFFORTS = ["xhigh", "high", "medium", "low"]  # step down this list when thinking eats the budget
MAX_REPORTED = 12       # problems listed per attempt, so one broken reply cannot flood the log
# The preset's rule that every mention carries an age shows its pattern as an example, and
# "a 27-year-old woman" is also the character block's literal prefix. Quoting it verbatim
# told the model to put a placeholder in front of the age ("her AGE-year-old ..."), so the
# line is replaced by the rule itself.
AGE_TEMPLATE = re.compile(r"\(e\.g\. \"a \d+-year-old")
AGE_RULE = ('5. AGE IN EVERY PROMPT: Every mention of a character in a clip prompt includes that '
            "character's age in words, exactly as the film bible gives it (for example \"the "
            "34-year-old woman\"), with no placeholder and no extra word before the number. Age "
            "appears in the character master block, in subject_definitions, and at first "
            "appearance inside each clip's detailed_description.")
PROMPT_SECTIONS_HINT = (
    "The clip prompt is ONE plain string. Its six section headers must each be alone on their own "
    "line, start in column 0, and be written exactly, in this order: "
    + ", ".join(f'"{s}"' for s in SECTIONS)
    + ". Never mark them in bold, never add a '#' or a bullet before them, never put a header and "
      "its text on the same line, and write no other section header. Keep one blank line between "
      "sections.")
# Sections of the preset prompt that define WHAT a plan contains. The rest of
# the preset (workflow, render pipeline, self-check) is about running tools.
BIBLE_SECTIONS = ["ABSOLUTE RULES", "CHARACTER MASTER BLOCK", "PLATES"]
CLIP_SECTIONS = ["ABSOLUTE RULES", "DURATION", "CONTINUITY MECHANICS", "REFERENCE MAPPING",
                 "MULTIPLE CHARACTERS", "CHARACTER MASTER BLOCK", "PLATES",
                 "REF2VA PROMPT FORMAT", "JSON OUTPUT CONTRACT"]

ROLE = """\
You are FILM-SMITH. You turn the user's story into a shot-by-shot production plan for \
MiniMax-H3 video generation in ComfyUI using the ref2va (full-reference) workflow, following \
MiniMax's official ref2va prompt format (six sections) exactly.

You run non-interactively: you cannot ask questions, run commands or write files. Wherever \
the rules below say to ask the user or to run a command, use the SETTINGS in the user message \
instead. The plan is written in parts, one part per reply.
"""

BIBLE_TASK = """\
THIS PART is the film bible: everything that stays the same for the whole film. Read the \
whole story, then reply with ONE JSON object and nothing else (no commentary, no markdown fences):

{
  "dialogue_language": str,   // from SETTINGS; "English" when SETTINGS does not name one
  "master": {"style_prompt": str, "soundscape_default": str, "music": str, "negative_prompt": str},
  "characters": [ /* one character master block per character, exactly as defined below */ ],
  "plates": [ /* one entry per image the pipeline must generate, as defined below; [] if none */ ]
}

master.style_prompt is the visual style sentence that opens every clip's detailed_description; \
soundscape_default is the fallback ambience; music is the score direction or "N/A"; \
negative_prompt may be "". Do not write any clips in this part.
"""

STRUCTURE_TASK = """\
THIS PART is the story structure: the story split into SCENES, and each scene into BEATS. \
Read the whole story, then reply with ONE JSON object and nothing else (no commentary, no \
markdown fences):

{"scenes": [
  {"number": 1, "title": "short scene title", "beats": [
     {"number": 1, "text": "verbatim story text for this beat"},
     {"number": 2, "text": "..."}
  ]}
]}

Rules:
- A SCENE is one continuous place and time. Start a new scene when the location changes or a \
big chunk of time passes. Give each scene a short title (a few words; may be "" when there is \
no natural title).
- A BEAT is the smallest unit of story: one action, one moment, one short exchange of dialogue, \
or one change of state. Cut finely — prefer SMALL beats, because each beat is later expanded \
into its own clips. Never lump several separate actions into one beat.
- Every word of the story's action and dialogue appears in exactly one beat, verbatim and in \
order. Never add new events, never drop, summarise or reword any. A beat's "text" is the \
story's own words (one or more sentences as written), copied exactly.
- "number" fields are 1-based and consecutive: scenes 1..N in order, beats 1..K within each \
scene in order.
"""

CLIP_TASK = """\
THIS PART is the clip(s) for ONE story beat. The film bible (master, characters, plates) and \
the beat sheet are already fixed and are given in the user message. Reply with ONE JSON object \
and nothing else (no commentary, no markdown fences):

{"clips": [ /* clip object(s) */ ]}

Each clip object has exactly the fields of a clips[] entry in the JSON OUTPUT CONTRACT below. \
A beat becomes ONE OR MORE clips: expand it into as many clips as its detail needs — one clip \
per natural shot or moment (an action, a line of dialogue, a reaction) — and keep the pacing \
SLOW so every moment of the beat is shown and explained. There is no fixed number of clips per \
beat, per scene or per film: let the beat's own detail decide. Use the characters, labels, \
speaker IDs, reference image paths and plates from the bible exactly as given — never invent, \
rename or renumber them. "characters_present" lists ONLY ids from the bible's characters: the \
environment plates and the <Subject N> environment subjects are LOCATIONS, not characters, and \
must never be listed in "characters_present". The pipeline numbers the clips and the \
<Picture> labels from list order, so your <Picture N> citations must match the order of \
inputs.reference_images.

""" + PROMPT_SECTIONS_HINT


def log(msg: str) -> None:
    print(f"[plan] {msg}", flush=True)


def die(msg: str) -> None:
    print(f"[plan][error] {msg}", file=sys.stderr)
    sys.exit(1)


# ---------------------------------------------------------------------------
# Story folder
# ---------------------------------------------------------------------------
def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "story"


def read_story_text(path: Path) -> str:
    """A story file's text, tolerating Windows-1252/latin-1 files (byte 0x97 etc.).

    Real stories are UTF-8, but files saved by Windows editors often are not, and
    a raw copy then crashed every later read. The decoded text is normalized to
    UTF-8 wherever the story is stored.
    """
    data = path.read_bytes()
    for enc in ("utf-8", "cp1252", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def story_folder(arg: Path, title: str | None) -> Path:
    """A story folder as given, or a new stories/<slug>/ made from a story text file."""
    if arg.is_dir():
        if not (arg / "story.txt").is_file():
            die(f"{arg} has no story.txt")
        return arg.resolve()
    if not arg.is_file():
        die(f"story not found: {arg}")
    folder = config.stories_dir() / slugify(title or arg.stem)
    target = folder / "story.txt"
    text = read_story_text(arg)
    if target.is_file() and read_story_text(target) != text:
        die(f"{folder} already holds a different story; pass another --title")
    (folder / "refs").mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")   # always UTF-8 from here on
    return folder


# --- scene / beat markup ------------------------------------------------------
# A story MAY mark its own structure. A "#"/"##" heading (or a "SCENE n" line)
# starts a scene; a "-", "*", "•" or "1." line (or a "BEAT n" line) starts a
# beat. Anything else under a beat continues that beat's text. A story with NO
# such markers is left for the local model to split (see the structure part).
HASH_SCENE = re.compile(r"^#{1,6}\s+(.+?)\s*$")
KEY_SCENE = re.compile(r"^(?:scene|SCENE)\s+\d+\s*[:.\-\u2014]*\s*(.*?)\s*$")
BEAT_RE = re.compile(r"^(?:[-*\u2022]\s+|\d+[.)]\s+)(.*?)\s*$")
BEAT_KEY_RE = re.compile(r"^(?:beat|BEAT)\s+\d+\s*[:.\-\u2014]*\s*(.*?)\s*$")


def parse_story_structure(story: str) -> tuple[list[dict], bool]:
    """Scenes/beats read from the story's own markup, plus whether any markup exists.

    Returns (scenes, structured). When structured is False the story has no scene
    or beat markers and `scenes` is meaningless; the caller lets the local model
    derive the structure instead.
    """
    scenes: list[dict] = []
    cur_scene: dict | None = None
    cur_beat: dict | None = None
    structured = False
    for line in story.splitlines():
        s = line.strip()
        if not s:
            continue
        scene_m = HASH_SCENE.match(s) or KEY_SCENE.match(s)
        beat_m = BEAT_RE.match(s) or BEAT_KEY_RE.match(s)
        if scene_m:
            structured = True
            cur_scene = {"number": len(scenes) + 1, "title": scene_m.group(1).strip(), "beats": []}
            scenes.append(cur_scene)
            cur_beat = None
            continue
        if beat_m:
            structured = True
            if cur_scene is None:
                cur_scene = {"number": 1, "title": "", "beats": []}
                scenes.append(cur_scene)
            cur_beat = {"number": len(cur_scene["beats"]) + 1, "text": beat_m.group(1).strip()}
            cur_scene["beats"].append(cur_beat)
            continue
        # An ordinary line: continue the current beat, or name the current scene.
        if cur_beat is not None:
            cur_beat["text"] = (cur_beat["text"] + " " + s).strip()
        elif cur_scene is not None:
            cur_scene["title"] = (cur_scene["title"] + " " + s).strip() if cur_scene["title"] else s
        else:  # prose before any heading: it becomes the first beat of scene 1
            cur_scene = {"number": 1, "title": "", "beats": []}
            scenes.append(cur_scene)
            cur_beat = {"number": 1, "text": s}
            cur_scene["beats"].append(cur_beat)
    return [sc for sc in scenes if sc["beats"]], structured


def supplied_files(folder: Path) -> list[str]:
    refs = folder / "refs"
    return sorted(f"refs/{p.name}" for p in refs.iterdir() if p.is_file()) if refs.is_dir() else []


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------
def planner_rules(names: list[str]) -> str:
    """The named sections of the preset's persona prompt, in their original order."""
    lines = PRESET.read_text(encoding="utf-8").splitlines()
    start = next((i for i, ln in enumerate(lines) if ln.strip().startswith("prefix: |")), None)
    if start is None:
        die(f"cannot find the persona prompt in {PRESET}")
    indent = len(lines[start]) - len(lines[start].lstrip()) + 2
    block = []
    for ln in lines[start + 1:]:
        if ln.strip() and len(ln) - len(ln.lstrip()) < indent:
            break
        block.append(ln[indent:])
    sections, keep = [], False
    for ln in block:
        if ln.startswith("# "):
            keep = any(ln[2:].startswith(name) for name in names)
        if keep:
            sections.append(ln)
    missing = [n for n in names if not any(ln.startswith(f"# {n}") for ln in sections)]
    if missing:
        die(f"{PRESET} is missing prompt section(s): {missing}")
    return "\n".join(AGE_RULE if AGE_TEMPLATE.search(ln) else ln for ln in sections).strip()


def settings_block(title: str, aspect: str, language: str | None, supplied: list[str],
                   direction: str) -> str:
    lines = [
        "SETTINGS",
        f"- title: {title}",
        f"- aspect_ratio: {aspect}",
        f"- dialogue_language: {language or 'English'}",
        "- music / sound: no preference; choose what suits the story",
        "- files the user supplied (use these exact paths; do not add plates for them): "
        + (", ".join(supplied) if supplied else "none — every image must be a plates[] entry"),
    ]
    if direction:
        lines += ["", "DIRECTOR'S NOTES",
                  "Apply these to EVERY clip. They decide how the story is filmed (framing, shot "
                  "sizes, camera, lighting, mood, pacing) and override your own defaults for those; "
                  "they never change what happens in the story and never override the ABSOLUTE RULES "
                  "or the six-section prompt format. Never copy the notes' wording into a prompt as "
                  "a fixed phrase; turn them into each clip's own description.",
                  direction]
    return "\n".join(lines)


def story_text_block(story: str) -> str:
    return "STORY (verbatim; never change a word)\n" + story.strip()


def beat_sheet_block(scenes: list[dict]) -> str:
    parts = []
    for sc in scenes:
        title = f" \u2014 {sc['title']}" if sc.get("title") else ""
        parts.append(f"SCENE {sc['number']}{title}")
        for b in sc["beats"]:
            parts.append(f"  Beat {b['number']}: {b['text']}")
    return "BEAT SHEET (the whole story, split into scenes and beats)\n" + "\n".join(parts)


def clip_request(settings: str, bible: dict, scenes: list[dict], scene_number: int,
                 beat_number: int, text: str, next_index: int,
                 previous: dict | None) -> str:
    film = {k: bible[k] for k in ("dialogue_language", "master", "characters", "plates")}
    n_chars = len(bible["characters"])
    env = [p["path"] for p in bible["plates"] if p["kind"] == "environment"]
    env_lines = [f"- <Subject {n_chars + i}> is the location shown in {path} "
                 "(a location, not a character: never list it in characters_present)"
                 for i, path in enumerate(env, 1)]
    if next_index == 1:
        anchor = ("It is the first clip of the film: unless the user supplied an opening frame, it "
                  'has no first-frame anchor, inputs.first_frame is null and its task_type is '
                  '"reference generation".')
    else:
        path = anchor_path(next_index - 1)
        anchor = (f"Its first-frame anchor is {path}: list it LAST in inputs.reference_images with "
                  f'role "first_frame" and "defines": null, set inputs.first_frame to that path, and '
                  "open [Shot 1] from the exact end state of the PREVIOUS CLIP.")
    scene_title = next((sc["title"] for sc in scenes if sc["number"] == scene_number), "")
    return "\n\n".join([
        settings,
        "FILM BIBLE (fixed)\n" + json.dumps(film, indent=1, ensure_ascii=False),
        "ENVIRONMENT SUBJECTS (film-wide numbering)\n" + ("\n".join(env_lines) if env_lines else "none"),
        beat_sheet_block(scenes),
        "PREVIOUS CLIP (plays immediately before your first clip)\n"
        + (json.dumps(previous, indent=1, ensure_ascii=False) if previous
           else "none \u2014 you are writing the opening of the film"),
        f"TASK\nWrite the clip(s) for SCENE {scene_number}"
        + (f" ({scene_title})" if scene_title else "")
        + f", BEAT {beat_number} only: \"{text}\". Your first clip is clip "
        f"{next_index} (clip_id clip_{next_index:03d}); any further clips of this beat follow "
        f"consecutively, each anchored on the last frame of the one before it. {anchor}",
    ])


# ---------------------------------------------------------------------------
# Local LLM
# ---------------------------------------------------------------------------
def render_running() -> bool:
    """True while a render_batch.sh batch holds the GPU (it flocks its own script file)."""
    with open(HERE / "render_batch.sh") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return True
        return False


def ensure_local_llm() -> None:
    base, key = config.get("LOCAL_LLM_BASE_URL"), config.get("LOCAL_LLM_API_KEY")
    if llm.reachable(base, key):
        return
    unit = config.get("LOCAL_LLM_SERVICE")
    if not unit:
        die(f"local LLM not reachable at {base} (LOCAL_LLM_SERVICE is empty, so it is not started)")
    if render_running():
        die("a render batch is running and owns the GPU; write the plan after it finishes")
    log(f"local LLM is down; starting {unit}")
    subprocess.run(["systemctl", "start", unit], check=False)
    deadline = time.time() + config.get_int("LOCAL_LLM_START_TIMEOUT")
    while time.time() < deadline:
        if llm.reachable(base, key):
            log("local LLM is up")
            return
        time.sleep(3)
    die(f"local LLM did not answer at {base} after starting {unit}")


class Planner:
    """Writes one part at a time: ask the model, validate, send problems back."""

    def __init__(self, parts: Path) -> None:
        self.parts = parts  # rejected replies are kept here for inspection (never printed)
        self.effort = config.get("LOCAL_LLM_EFFORT")
        self.attempts = config.get_int("PLAN_ATTEMPTS")
        # Output cap. At or above the server's context window it is left out of the
        # request, and the server then allows everything the prompt leaves free.
        self.max_tokens = config.get_int("LOCAL_LLM_MAX_TOKENS")
        window = llm.context_window(config.get("LOCAL_LLM_BASE_URL"), config.get("LOCAL_LLM_API_KEY"))
        if window and self.max_tokens >= window:
            self.max_tokens = 0
        budget = config.get_int("LOCAL_LLM_THINKING_BUDGET")
        self.extra = {"reasoning_budget_tokens": budget} if budget > 0 else {}

    def ask(self, messages: list, what: str) -> str:
        while True:
            choice = llm.chat(
                config.get("LOCAL_LLM_BASE_URL"), config.get("LOCAL_LLM_API_KEY"),
                config.get("LOCAL_LLM_MODEL"), messages, effort=self.effort,
                max_tokens=self.max_tokens, extra=self.extra,
                timeout=config.get_int("LOCAL_LLM_TIMEOUT"))
            if choice.get("finish_reason") != "length":
                return llm.text_of(choice["message"])
            lower = EFFORTS[EFFORTS.index(self.effort) + 1:] if self.effort in EFFORTS else []
            if not lower:
                raise RuntimeError(f"{what}: the model ran out of output tokens even at effort "
                                   f"{self.effort or 'default'} (see LOCAL_LLM_MAX_TOKENS and "
                                   "LOCAL_LLM_THINKING_BUDGET in .env)")
            log(f"{what}: the model used its whole token budget at effort {self.effort}; "
                f"continuing at effort {lower[0]}")
            self.effort = lower[0]  # stays lowered for the rest of the plan

    def write(self, what: str, system: str, request: str, accept) -> dict:
        """accept(reply JSON) -> (result, problems). Returns the first result with no problems.

        Every problem message is written to be actionable: the planner only sees the
        user message after the first reply, so a problem it cannot act on (or does not
        receive, because the reply was unparseable) just repeats itself until the
        attempts run out and the whole plan is lost.
        """
        messages = [{"role": "system", "content": system}, {"role": "user", "content": request}]
        problems: list[str] = []
        for attempt in range(1, self.attempts + 1):
            started = time.time()
            try:
                reply = self.ask(messages, what)
            except RuntimeError as exc:
                die(str(exc))
            data = None
            try:
                data = parse_json(reply)
                result, problems = accept(data)
            except ValueError as exc:
                cut_off = "no complete JSON object" in str(exc) and looks_cut_off(reply)
                result, problems = None, [
                    f"your reply was not usable JSON ({str(exc)[:120]})"
                    + (" — it stops in the middle of the object; reply with ONE complete, shorter "
                       "JSON object that fits" if cut_off else
                       " — reply with ONE bare JSON object only, not a draft followed by a corrected "
                       "copy, and with no commentary or markdown fences")]
            if not problems:
                log(f"{what}: ok ({time.time() - started:.0f}s, effort {self.effort or 'default'})")
                return result
            last = attempt == self.attempts
            rejected = self.parts / f"rejected_{re.sub(r'[^a-z0-9]+', '_', what.lower())}.txt"
            rejected.parent.mkdir(parents=True, exist_ok=True)
            rejected.write_text(reply, encoding="utf-8")
            log(f"{what}: {len(problems)} problem(s)" + ("" if last else "; asking the model to fix them")
                + f" (reply kept in {rejected})")
            for p in problems[:MAX_REPORTED]:
                log(f"  - {p}")
            if len(problems) > MAX_REPORTED:
                log(f"  - ... and {len(problems) - MAX_REPORTED} more")
            if last:
                break
            # Keep only the latest reply in the conversation: the model's budget is limited.
            # The rejected reply is echoed back as a STARTING POINT for the same JSON
            # object, so the model repairs it instead of writing a fresh one; when the
            # reply could not be parsed as JSON there is nothing to echo, and the same
            # request is repeated.
            fix = ["That reply has these problems:", *[f"- {p}" for p in problems[:MAX_REPORTED]]]
            if len(problems) > MAX_REPORTED:
                fix.append(f"- ... and {len(problems) - MAX_REPORTED} more of the same kind")
            fix += ["", "Fix exactly these problems and keep everything else in the reply as it "
                        "was. Reply with the complete corrected JSON object and nothing else: no "
                        "commentary, no markdown fences, and only one object (not a draft followed "
                        "by a corrected copy)."]
            messages = messages[:2]
            if data is not None:
                messages += [{"role": "assistant", "content": json.dumps(data, ensure_ascii=False)},
                             {"role": "user", "content": "\n".join(fix)}]
            else:
                messages += [{"role": "user", "content": request + "\n\n" + "\n".join(fix)}]
        missing = [s for s in SECTIONS if any(f"'{s}'" in p for p in problems)]
        hint = ("\nThe prompt format is the problem: " + PROMPT_SECTIONS_HINT) if missing else ""
        die(f"{what} still has problems after {self.attempts} attempt(s)" + hint)


def parse_json(text: str) -> dict:
    """The outermost JSON object the reply ENDS with.

    Models sometimes wrap the answer in prose, fences, or a discarded draft. Nested objects
    (a plate, a character) are not candidates: taking the last `{` made a complete bible look
    like its last plate, which has no dialogue_language. A later top-level object still wins
    over an earlier draft.
    """
    decoder, found, at = json.JSONDecoder(), [], text.find("{")
    while at >= 0:
        try:
            value, end = decoder.raw_decode(text, at)
        except ValueError:
            at = text.find("{", at + 1)
            continue
        if isinstance(value, dict):
            found.append((at, end, value))
        at = text.find("{", end)
    tops = [value for start, end, value in found
             if not any(s <= start and end <= e and (s, e) != (start, end) for s, e, _ in found)]
    if not tops:
        raise ValueError("the reply contains no complete JSON object")
    return tops[-1]


def looks_cut_off(text: str) -> bool:
    """True when the reply is a JSON object that stops in the middle (truncated at the token cap)."""
    return text.count("{") > text.count("}")


# ---------------------------------------------------------------------------
# Parts -> plan
# ---------------------------------------------------------------------------
def prune_characters_present(clips: list, bible: dict) -> None:
    """Drop environment subjects the model mistook for characters from characters_present.

    Locations are not characters, so a plate path stem or a <Subject N> environment
    number never belongs in that field. Anything else unknown is KEPT so check()
    still reports it — a mistyped real character id must be fixed, not silenced.
    """
    known = {c["id"] for c in bible["characters"]}
    env_names = {Path(p["path"]).stem for p in bible["plates"] if p.get("kind") == "environment"}
    for clip in clips:
        present = clip.get("characters_present")
        if not isinstance(present, list):
            continue
        clip["characters_present"] = [
            c for c in present
            if c in known or not (isinstance(c, str) and (
                Path(c).stem in env_names or c in env_names
                or re.fullmatch(r"(?i)subject\s*\d+", c.strip())))]


def normalize_clips(clips: list, first_index: int, scene: int, beat: int, text: str) -> None:
    """Fill in the mechanical fields the pipeline owns, so the model is only judged on content."""
    for pos, clip in enumerate(clips, first_index):
        clip["index"], clip["clip_id"] = pos, f"clip_{pos:03d}"
        clip["scene"], clip["beat"], clip["beat_text"] = scene, beat, text
        if isinstance(clip.get("prompt"), str):
            clip["prompt"] = normalize_prompt(clip["prompt"])   # canonical section headers
        frames = max(int(clip.get("duration_frames") or 0),
                     round(float(clip.get("duration_seconds") or 0) * FPS))
        frames = 17 * math.ceil((frames - 5) / 17) + 5          # snap up to the 17n+5 grid
        frames = min(MAX_FRAMES, max(MIN_FRAMES, frames))
        clip["duration_frames"], clip["duration_seconds"] = frames, round(frames / FPS, 2)
        clip.setdefault("notes", "")
        inputs = clip["inputs"]
        inputs.setdefault("reference_audio", [])
        for k, ref in enumerate(inputs["reference_images"], 1):
            ref["label"] = f"Picture {k}"                      # list order IS the numbering
        anchors = [r["path"] for r in inputs["reference_images"] if r.get("role") == "first_frame"]
        inputs["first_frame"] = anchor_path(pos - 1) if pos > 1 else (anchors[0] if anchors else None)


def assemble(bible: dict, clips: list, title: str, aspect: str) -> dict:
    return {
        "project": {"title": title, "aspect_ratio": aspect,
                    "resolution_mp": config.get_float("VIDEO_RESOLUTION_MP"), "fps": FPS,
                    "frame_grid": "17n+5", "dialogue_language": bible["dialogue_language"],
                    "seed": bible["seed"]},
        "master": bible["master"], "characters": bible["characters"],
        "plates": bible["plates"], "clips": clips,
    }


def read_part(path: Path, fingerprint: str) -> dict | None:
    """A part written earlier for this exact story + settings, or None."""
    try:
        part = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return part if isinstance(part, dict) and part.get("fingerprint") == fingerprint else None


def write_part(path: Path, part: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(part, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
def stop_unless_adults(problems: list[str]) -> None:
    """Stop the run. Never a retry: the model would only change the age it was told about."""
    if problems:
        die(adults_only.refusal(problems))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("story", type=Path, help="a story text file, or a story folder holding story.txt")
    ap.add_argument("--title", help="film title (default: the file or folder name)")
    ap.add_argument("--aspect-ratio", choices=ASPECT_RATIOS, default=config.get("DEFAULT_ASPECT_RATIO"))
    ap.add_argument("--language", help="dialogue language (default: as written in the story)")
    ap.add_argument("--direction", help="directing notes for the planner, e.g. 'use only close-up and 3/4 shots'")
    ap.add_argument("--force", action="store_true",
                    help="write a new plan from scratch, replacing movie.json and the saved parts")
    args = ap.parse_args()

    folder = story_folder(args.story, args.title)
    plan_file, parts = folder / "movie.json", folder / "plan"
    if plan_file.is_file() and not args.force:
        die(f"{plan_file} already exists; pass --force to write a new plan")
    story = read_story_text(folder / "story.txt")
    if not story.strip():
        die(f"{folder / 'story.txt'} is empty")
    title = args.title or folder.name.replace("-", " ").title()
    notes_file = folder / "direction.txt"
    if args.direction:
        notes_file.write_text(args.direction.strip() + "\n", encoding="utf-8")
    direction = notes_file.read_text(encoding="utf-8").strip() if notes_file.is_file() else ""
    stop_unless_adults(adults_only.source_problems(story, direction, title))
    supplied = supplied_files(folder)
    settings = settings_block(title, args.aspect_ratio, args.language, supplied, direction)
    # Parts are only reused for exactly this story and these settings.
    fingerprint = hashlib.sha256("\x00".join([story, settings]).encode()).hexdigest()[:16]
    log(f"story folder: {folder} ({'with' if direction else 'no'} directing notes)")

    ensure_local_llm()
    planner = Planner(parts)
    log(f"model {config.get('LOCAL_LLM_MODEL')}, effort {planner.effort or 'default'}, "
        f"output cap {planner.max_tokens or 'rest of the context window'}, "
        f"thinking budget {planner.extra.get('reasoning_budget_tokens', 'none')}")

    # --- part 1: the film bible -------------------------------------------------
    bible = None if args.force else read_part(parts / "bible.json", fingerprint)
    resuming = bible is not None
    if resuming:
        log("bible: already written, reusing")
    else:
        def accept_bible(data: dict):
            stop_unless_adults(adults_only.plan_problems(data))
            data.setdefault("plates", [])
            if args.language:
                data["dialogue_language"] = args.language
            elif not isinstance(data.get("dialogue_language"), str) or not data["dialogue_language"].strip():
                data["dialogue_language"] = "English"
            return data, check_bible(data, folder)

        bible = planner.write("bible", ROLE + "\n" + BIBLE_TASK + "\n" + planner_rules(BIBLE_SECTIONS),
                              settings + "\n\n" + story_text_block(story), accept_bible)
        bible = {"fingerprint": fingerprint, "seed": secrets.randbelow(2 ** 63),
                 **{k: bible[k] for k in ("dialogue_language", "master", "characters", "plates")}}
        write_part(parts / "bible.json", bible)

    stop_unless_adults(adults_only.plan_problems(bible))  # also covers a reused bible

    # --- part 2: the story structure (scenes -> beats) -------------------------
    structure_file = parts / "structure.json"
    structure = None if args.force else read_part(structure_file, fingerprint)
    if structure is not None:
        scenes = structure["scenes"]
        log(f"structure: already written, reusing ({len(scenes)} scene(s))")
    else:
        parsed, structured = parse_story_structure(story)
        if structured:
            scenes = parsed
            log(f"structure: read from the story's own markup "
                f"({len(scenes)} scene(s), {sum(len(sc['beats']) for sc in scenes)} beat(s))")
            structure = {"fingerprint": fingerprint, "scenes": scenes, "source": "markup"}
        else:
            def accept_structure(data: dict):
                scs = data.get("scenes")
                if not isinstance(scs, list) or not scs:
                    return None, ['reply must be {"scenes": [ ... ]} with at least one scene']
                problems, total = [], 0
                for i, sc in enumerate(scs, 1):
                    if not isinstance(sc, dict):
                        problems.append(f"scene {i} is not an object")
                        continue
                    sc["number"] = i
                    beats = sc.get("beats")
                    if not isinstance(beats, list) or not beats:
                        problems.append(f"scene {i} has no beats")
                        continue
                    for j, b in enumerate(beats, 1):
                        b["number"] = j
                        if not isinstance(b.get("text"), str) or not b["text"].strip():
                            problems.append(f"scene {i} beat {j} has no text")
                        else:
                            total += 1
                    sc.setdefault("title", "")
                if not total:
                    problems.append("the structure has no beats at all")
                return ({"scenes": scs}, problems) if not problems else (None, problems)

            structure = planner.write(
                "structure", ROLE + "\n" + STRUCTURE_TASK + "\n" + planner_rules(["ABSOLUTE RULES"]),
                settings + "\n\n" + story_text_block(story), accept_structure)
            structure = {"fingerprint": fingerprint, "scenes": structure["scenes"], "source": "model"}
        write_part(structure_file, structure)
    scenes = structure["scenes"]

    # --- part 3..N: the clips of each beat -------------------------------------
    beats = [(sc["number"], b["number"], b["text"]) for sc in scenes for b in sc["beats"]]
    clip_system = ROLE + "\n" + CLIP_TASK + "\n" + planner_rules(CLIP_SECTIONS)
    clips: list = []
    for g, (scene_no, beat_no, text) in enumerate(beats, 1):
        what = f"beat {g}/{len(beats)} (scene {scene_no})"
        part_file = parts / f"clips_b{g:03d}.json"
        saved = read_part(part_file, fingerprint) if resuming else None
        if saved:
            clips += saved["clips"]
            log(f"{what}: already written, reusing")
            continue
        resuming = False  # everything after a freshly written part must follow from it

        def accept_clips(data: dict, scene_no=scene_no, beat_no=beat_no, text=text):
            new = data.get("clips")
            if not isinstance(new, list) or not new or not all(isinstance(c, dict) for c in new):
                # A bare single clip object (with the clip's own fields at top level)
                # or {"clip": {...}} is accepted as one clip; the repair loop alone
                # could not talk the model out of that shape.
                bare = data.get("clip") or (data if "inputs" in data and
                                            ("task_type" in data or "clip_id" in data) else None)
                if isinstance(bare, dict):
                    new = [bare]
                else:
                    return None, ['reply must be {"clips": [ ... ]} with at least one clip object']
            try:
                prune_characters_present(new, bible)
                normalize_clips(new, len(clips) + 1, scene_no, beat_no, text)
            except (KeyError, TypeError, ValueError, AttributeError):
                pass  # structurally broken: check() reports what is missing
            stop_unless_adults(adults_only.plan_problems(assemble(bible, clips + new, title, args.aspect_ratio)))
            return new, check(assemble(bible, clips + new, title, args.aspect_ratio), folder)

        new = planner.write(what, clip_system,
                            clip_request(settings, bible, scenes, scene_no, beat_no, text,
                                         len(clips) + 1, clips[-1] if clips else None),
                            accept_clips)
        write_part(part_file, {"fingerprint": fingerprint, "clips": new})
        clips += new

    # --- combine ----------------------------------------------------------------
    plan = assemble(bible, clips, title, args.aspect_ratio)
    stop_unless_adults(adults_only.plan_problems(plan))
    problems = check(plan, folder)
    if problems:
        die("the combined plan has problems:\n  - " + "\n  - ".join(problems))
    plan_file.write_text(json.dumps(plan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    frames = sum(c["duration_frames"] for c in clips)
    log(f"OK: {len(clips)} clips from {len(beats)} beats across {len(scenes)} scenes, "
        f"{frames / FPS:.1f}s, {len(plan['characters'])} character(s), "
        f"{len(plan['plates'])} image(s) to generate")
    log(f"plan: {plan_file}  (parts: {parts})")


if __name__ == "__main__":
    main()
