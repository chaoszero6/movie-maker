#!/usr/bin/env python3
"""Validate a story's movie.json before any GPU time is spent on it.

Usage:
    python3 check_plan.py stories/<slug>          (or a path to a movie.json)

Runs movie.schema.json (when jsonschema is installed) and then the rules a
schema cannot express: the 17n+5 frame grid, <Picture N> numbering, the
frame-anchor rules, and that every referenced file either exists in the story
folder or is listed in plates[] for the pipeline to generate.

The frame-anchor rule follows .env FIRST_FRAME_LOCK (read through config.py);
a plan must match the mode it was written in:
  first   (default) FIRST-FRAME ANCHOR: clips 2+ list the previous clip's last
          frame as their LAST reference with role "first_frame" and
          inputs.first_frame names it.
  prompt  NO-FIRST-FRAME ANCHOR: no first_frame reference at all after clip 1,
          inputs.first_frame is null; the prompt states the scene start.
  fl2va   FL2VA ANCHOR (state chain): the pipeline generates one image per
          clip's END state (frames/clip_NNN_end.png, from the clip's
          end_image_prompt) plus the film's opening image (clip 1's
          start_image_prompt, or a user-supplied opening image). Every clip
          lists the previous image in the chain as its first_frame reference
          and its own end image as its last_frame reference (the last two
          references, in that order); inputs.first_frame / inputs.last_frame
          name them, and the clip is pinned from its start state to its end
          state, clip N+1 opening on exactly the image clip N closed on.

Exit code 0 = the plan is renderable; 1 = problems are listed on stderr.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import config

HERE = Path(__file__).resolve().parent
SCHEMA = HERE / "movie.schema.json"
FPS = 24
MIN_FRAMES, MAX_FRAMES = 90, int(__import__("os").environ.get("PLAN_MAX_FRAMES", "379"))        # 3.75 s .. 15.79 s on the 17n+5 grid
# PLAN_MAX_FRAMES raises the ceiling for the 2-pass renderer (render_movie_2pass.py), set from its benchmark.
MAX_PICTURES, MAX_AUDIO = 9, 3          # MiniMaxH3ReferenceToVideo limits
SECTIONS = ["subject_definitions:", "summary:", "retention_analysis:",
            "detailed_description:", "overall_soundscape:", "non_diegetic_music:"]
# A section header as the model may still write it: "**summary**:", "# Detailed Description:",
# "Summary: A shot." (any case). Group 1 is the name, group 2 whatever follows the colon.
HEADER = re.compile(r"^[ \t]*(?:#{1,6}[ \t]*|[-*\u2022][ \t]*|\d+[.)][ \t]*)?\**[ \t]*"
                    r"([A-Za-z][A-Za-z_ ]*?)[ \t]*\**[ \t]*:[ \t]*\**(.*)$")


def normalize_prompt(prompt: str) -> str:
    """Write every six-section header in MiniMax's canonical form, when that is unambiguous.

    The model sometimes marks a section "**summary**:", writes "# Detailed Description:",
    bullets it, or puts text on the header line. The workflow reads the exact lowercase
    "name:" headers, so a cosmetic difference would make it silently ignore that section.
    A line is rewritten only when it STARTS with one of the six section names (ignoring
    case, markdown and a colon): the markdown is dropped and text after the colon is kept
    on the next line. Anything else is left exactly as it is; a section that is really
    missing stays missing, for check() to report.
    """
    if not isinstance(prompt, str):
        return prompt
    by_name = {section.rstrip(":").replace("_", " "): section for section in SECTIONS}
    out: list[str] = []
    for line in prompt.splitlines():
        m = HEADER.match(line)
        name = by_name.get(re.sub(r"[\s_]+", " ", m.group(1).strip().lower())) if m else None
        if name is None:
            out.append(line.rstrip())
            continue
        if out and out[-1].strip():
            out.append("")
        out.append(name)
        rest = m.group(2).strip().strip("*").strip()
        if rest:
            out.append(rest)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def movie_path(arg) -> Path:
    """A story folder or a movie.json path -> the movie.json path."""
    p = Path(arg)
    return p / "movie.json" if p.is_dir() else p


def load(arg) -> tuple[dict, Path]:
    """Return (plan, story folder). Every path in the plan is relative to that folder."""
    path = movie_path(arg)
    if not path.is_file():
        raise SystemExit(f"[error] movie plan not found: {path}")
    try:
        movie = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SystemExit(f"[error] {path} is not valid JSON: {exc}")
    return movie, path.resolve().parent


def anchor_path(index: int) -> str:
    """Where the pipeline saves the last frame of clip `index`."""
    return f"frames/clip_{index:03d}_last.png"


def start_path(index: int) -> str:
    """Where the pipeline saves the generated opening image of the film (fl2va state-chain plans)."""
    return f"frames/clip_{index:03d}_start.png"


def end_path(index: int) -> str:
    """Where the pipeline saves the generated end-state image of clip `index` (fl2va state-chain plans)."""
    return f"frames/clip_{index:03d}_end.png"


# Pipeline-written frames: a chain anchor (the previous clip's decoded last frame), an
# fl2va opening image, or an fl2va end-state image. They never exist at plan time and
# are never plates[] entries.
CHAIN_ANCHOR_RE = re.compile(r"^frames/clip_\d+_last\.png$")
PIPELINE_FRAME_RE = re.compile(r"^frames/clip_\d+_(?:last|start|end)\.png$")


def resolve(story: Path, rel: str) -> Path:
    p = Path(rel)
    return p if p.is_absolute() else story / p


def schema_errors(movie: dict, keys: tuple = ()) -> list[str]:
    """Schema problems of the whole plan, or of just the top-level sections named in `keys`."""
    wanted = keys or ("project", "master", "characters", "plates", "clips")
    missing = [f"missing top-level key '{k}'" for k in wanted if k not in movie]
    try:
        import jsonschema
    except ImportError:
        return missing
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    if MAX_FRAMES != 379:  # 2-pass renderer: raise the schema's clip-length ceiling to the benchmarked one
        txt = json.dumps(schema).replace('"maximum": 15.79', f'"maximum": {MAX_FRAMES / FPS:.2f}').replace(
            '"maximum": 379', f'"maximum": {MAX_FRAMES}')
        schema = json.loads(txt)
    if not keys:
        found = jsonschema.Draft7Validator(schema).iter_errors(movie)
        paths = [(list(e.absolute_path), e) for e in found]
    else:
        if missing:
            return missing
        paths = [([k, *e.absolute_path], e) for k in keys
                 for e in jsonschema.Draft7Validator(schema["properties"][k]).iter_errors(movie[k])]
    paths.sort(key=lambda pe: [str(x) for x in pe[0]])
    return [f"{'/'.join(str(x) for x in path) or '<root>'}: {_describe(e)}" for path, e in paths]


def _describe(error) -> str:
    """A schema error without the offending value: the output must never echo story text."""
    if error.validator in ("required", "additionalProperties"):
        return error.message  # names properties only
    return f"must satisfy {error.validator}: {json.dumps(error.validator_value)[:120]}"


def check(movie: dict, story: Path) -> list[str]:
    """Every problem that would break or silently corrupt a render; [] when clean."""
    errors = schema_errors(movie)
    if errors:
        return errors
    try:
        return _check_rules(movie, story)
    except (KeyError, TypeError) as exc:  # only reachable without jsonschema
        return [f"malformed plan ({exc!r}); pip install jsonschema for a full report"]


def check_bible(bible: dict, story: Path) -> list[str]:
    """check() for the film-wide part of a plan only: master, characters and plates (no clips yet)."""
    errors = schema_errors(bible, ("master", "characters", "plates"))
    if errors:
        return errors
    try:
        return _check_rules({**bible, "clips": []}, story)
    except (KeyError, TypeError) as exc:
        return [f"malformed plan ({exc!r}); pip install jsonschema for a full report"]


def _check_rules(movie: dict, story: Path) -> list[str]:
    errors: list[str] = []
    mode = config.first_frame_lock()  # the plan's anchor mode: first | prompt | fl2va
    chars = {c["id"]: c for c in movie["characters"]}
    labels = {c["label"] for c in movie["characters"]}

    plates = {}
    for plate in movie["plates"]:
        path = Path(plate["path"])
        if path.is_absolute() or ".." in path.parts or path.parts[:1] != ("refs",):
            errors.append(f"plates: {plate['path']} must be a relative path under refs/")
        if plate["path"] in plates:
            errors.append(f"plates: {plate['path']} is listed twice")
        if plate["kind"] == "character" and plate["character"] not in chars:
            errors.append(f"plates: {plate['path']} names unknown character {plate['character']!r}")
        plates[plate["path"]] = plate

    def need(rel: str, what: str, generated_ok: bool = True) -> None:
        if resolve(story, rel).is_file() or (generated_ok and rel in plates):
            return
        hint = " and is not listed in plates[]" if generated_ok else ""
        errors.append(f"{what}: {rel} does not exist in the story folder{hint}")

    for ch in movie["characters"]:
        need(ch["reference_images"][0], f"{ch['id']} reference image")

    for pos, clip in enumerate(sorted(movie["clips"], key=lambda c: c["index"]), 1):
        cid = clip["clip_id"]

        def err(msg: str) -> None:
            errors.append(f"{cid}: {msg}")

        if clip["index"] != pos or cid != f"clip_{pos:03d}":
            err(f"clips must be numbered 1..N without gaps (expected index {pos}, clip_{pos:03d})")

        if not (all(k in clip for k in ("scene", "beat", "beat_text"))
                or all(k in clip for k in ("paragraph", "paragraph_text"))):
            err("needs the beat fields (scene, beat, beat_text) or the legacy "
                "paragraph fields (paragraph, paragraph_text)")

        frames = clip["duration_frames"]
        if (frames - 5) % 17 or not MIN_FRAMES <= frames <= MAX_FRAMES:
            err(f"duration_frames {frames} is not on the 17n+5 grid within {MIN_FRAMES}..{MAX_FRAMES}")
        elif abs(clip["duration_seconds"] - frames / FPS) > 0.02:
            err(f"duration_seconds {clip['duration_seconds']} does not match "
                f"{frames} frames ({frames / FPS:.2f}s)")

        refs = clip["inputs"]["reference_images"]
        if len(refs) > MAX_PICTURES:
            err(f"{len(refs)} reference images; ref2va allows at most {MAX_PICTURES}")
        for k, ref in enumerate(refs, 1):
            if ref["label"] != f"Picture {k}":
                err(f"reference_images[{k - 1}] is labelled {ref['label']!r}; list order makes it 'Picture {k}'")

        anchors = [r for r in refs if r["role"] == "first_frame"]
        first = clip["inputs"]["first_frame"]
        if mode == "first" and pos > 1:
            want = anchor_path(pos - 1)
            if len(anchors) != 1 or anchors[0]["path"] != want or refs[-1] is not anchors[0]:
                err(f"must list {want} as its LAST reference image with role first_frame")
            if first != want:
                err(f"inputs.first_frame must be {want}")
        elif mode == "prompt" and pos > 1:
            if anchors:
                err("must not list a first_frame anchor: the plan mode is 'prompt', the "
                    "scene state is stated in the prompt's own text")
            if first is not None:
                err(f"inputs.first_frame must be null (the plan mode is 'prompt', got {first!r})")
        elif mode == "fl2va":
            # State chain: first frame = the previous image in the chain (clip 1: the
            # opening image — a user-supplied file, or the generated clip_001_start),
            # last frame = this clip's own generated end image.
            opening = pos == 1 and anchors and not PIPELINE_FRAME_RE.fullmatch(anchors[0]["path"])
            want = anchors[0]["path"] if opening else (start_path(1) if pos == 1 else end_path(pos - 1))
            ends = [r for r in refs if r["role"] == "last_frame"]
            want_end = end_path(pos)
            if len(anchors) != 1 or anchors[0]["path"] != want or not refs[-2:-1] or refs[-2] is not anchors[0]:
                err(f"must list {want} as its SECOND-TO-LAST reference image with role first_frame")
            if len(ends) != 1 or ends[0]["path"] != want_end or refs[-1] is not ends[0]:
                err(f"must list {want_end} as its LAST reference image with role last_frame")
            if first != want:
                err(f"inputs.first_frame must be {want}")
            if clip["inputs"].get("last_frame") != want_end:
                err(f"inputs.last_frame must be {want_end}")
            if not str(clip.get("end_image_prompt") or "").strip():
                err("end_image_prompt must be a non-empty text-to-image prompt for the clip's "
                    "end-state image")
            if pos == 1:
                if want == start_path(1) and not str(clip.get("start_image_prompt") or "").strip():
                    err("start_image_prompt must be a non-empty text-to-image prompt for the "
                        "film's opening image")
            elif str(clip.get("start_image_prompt") or "").strip():
                err("start_image_prompt belongs to clip 1 only in a state-chain plan")
        elif len(anchors) > 1 or (anchors[0]["path"] if anchors else None) != first:
            err("inputs.first_frame must mirror the first_frame reference image (null when there is none)")

        for ref in refs:
            if (ref["role"] in ("first_frame", "last_frame") and mode == "fl2va"
                    and ref["path"] in (start_path(1) if pos == 1 else end_path(pos - 1), end_path(pos))):
                continue  # a pipeline state image: generated at render time, never at plan time
            if ref["role"] == "first_frame" and pos > 1 and ref["path"] == anchor_path(pos - 1):
                continue  # a chain anchor: written by the pipeline at render time
            need(ref["path"], f"{cid} {ref['label']}")
            if ref["role"] == "character_reference" and ref["defines"] not in labels:
                err(f"{ref['label']} defines {ref['defines']!r}, which is not a character label")

        audio = clip["inputs"]["reference_audio"]
        if len(audio) > MAX_AUDIO:
            err(f"{len(audio)} reference audio files; ref2va allows at most {MAX_AUDIO}")
        for ref in audio:
            need(ref["path"], f"{cid} {ref['label']}", generated_ok=False)

        for char_id in clip["characters_present"]:
            if char_id not in chars:
                err(f"characters_present names unknown character {char_id!r}")
            elif not any(r["role"] == "character_reference" and r["defines"] == chars[char_id]["label"]
                         for r in refs):
                err(f"{char_id} is present but has no character_reference image "
                    f"defining {chars[char_id]['label']}")

        prompt = clip["prompt"]
        at = 0
        for section in SECTIONS:
            m = re.compile(rf"^{re.escape(section)}[ \t]*$", re.M).search(prompt, at)
            if not m:
                have = [ln.rstrip(":") for ln in re.findall(rf"^({re.escape(section.rstrip(':'))})", prompt, re.M | re.I)]
                hint = (" — the header must be alone on its own line as exactly "
                        f"'{section}'" if have else "")
                err(f"prompt is missing the '{section}' section, or its sections are out of order{hint}")
                break
            at = m.end()
        for tag, have in (("Picture", len(refs)), ("Audio", len(audio))):
            cited = {int(n) for n in re.findall(rf"<{tag} (\d+)>", prompt)}
            bad = sorted(n for n in cited if not 1 <= n <= have)
            if bad:
                err(f"prompt cites <{tag} {bad[0]}> but the clip passes {have} {tag.lower()} input(s)")

    return errors


def main() -> None:
    if len(sys.argv) != 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__.strip())
        sys.exit(2)
    movie, story = load(sys.argv[1])
    errors = check(movie, story)
    if errors:
        print(f"[error] {len(errors)} problem(s) in {movie_path(sys.argv[1])}:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        sys.exit(1)
    frames = sum(c["duration_frames"] for c in movie["clips"])
    to_make = sum(1 for p in movie["plates"] if not resolve(story, p["path"]).is_file())
    print(f"[ok] {story.name}: {len(movie['clips'])} clips, {frames} frames "
          f"({frames / FPS:.2f}s), {to_make} image(s) to generate")


if __name__ == "__main__":
    main()
