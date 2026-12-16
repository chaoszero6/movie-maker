"""The story check (idea from Filmworkbench, MIT): a reviewer watches the finished film first WITHOUT the plan, from
still frames and what is said, and writes down the story it understood and where it stumbled; only then does it read
the plan and keep the serious faults. In Filmworkbench's tests this order found far more of the faults a director
named than a review that starts from the plan. The faults become review comments marked 'suggested': nothing is
fixed until the user keeps them and runs the usual review → plan fixes → apply loop."""
from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path
from typing import Callable, Literal, Optional

from pydantic import BaseModel, Field

from . import assemble as asm, config, sound
from .dialogue import lines
from .llm import Image, client
from .project import Project

MAX_FRAMES = 24
CATEGORIES = ("story", "continuity", "identity", "camera", "motion", "dialogue", "timing", "other")


class Stumble(BaseModel):
    at_s: float
    text: str


class StoryRead(BaseModel):
    story: str
    stumbles: list[Stumble] = Field(default_factory=list)


class Fault(BaseModel):
    at_s: float
    end_s: Optional[float] = None
    category: Literal["story", "continuity", "identity", "camera", "motion", "dialogue", "timing", "other"] = "story"
    text: str


class Verdict(BaseModel):
    summary: str = ""
    faults: list[Fault] = Field(default_factory=list)


def frame_times(duration: float, n: int = MAX_FRAMES) -> list[float]:
    """Evenly spread, every 2 s for a short film, never more than `n`."""
    step = max(2.0, duration / n)
    t, out = step / 2, []
    while t < duration and len(out) < n:
        out.append(round(t, 2))
        t += step
    return out


def heard(settings: dict, film: Path, timeline: list[dict], plan, log: Callable[[str], None]) -> list[dict]:
    """What is said in each shot: whisper on the shot's stretch of the film's sound, else the planned lines."""
    out, failed = [], False
    with tempfile.TemporaryDirectory() as tmp:
        for seg in timeline:
            text = ""
            if not failed:
                try:
                    wav = sound.extract_audio(film, Path(tmp) / f"{seg['shot']}.wav", float(seg["start"]),
                                              float(seg["duration"]))
                    text = sound.transcribe(settings, wav)
                except Exception as e:  # noqa: BLE001 - no transcriber: fall back to the script
                    failed = True
                    log(f"story check: could not transcribe ({e}); using the planned lines")
            planned = ""
            if failed and plan is not None:
                try:
                    planned = " ".join(f"“{w}”" for _, w in lines(plan, plan.shot(seg["shot"])[1]))
                except KeyError:
                    pass
            out.append({"shot": seg["shot"], "start": seg["start"], "end": seg["end"],
                        "said": text if not failed else (f"(planned) {planned}" if planned else "")})
    return out


def _plan_summary(plan) -> str:
    parts = [f"Title: {plan.title}. {plan.logline}",
             "People: " + "; ".join(f"{c.name} ({c.age}): {c.description}; wears {c.wardrobe}" for c in plan.characters)]
    for sc, sh in plan.shots():
        parts.append(f"{sh.id} ({sc.title or sc.id}): {sh.video_prompt}")
    return "\n".join(parts)


def check(llm, frames: list[tuple[float, Image]], said: list[dict], plan, log: Callable[[str], None]) -> tuple[StoryRead, Verdict]:
    system = config.prompt_text("story_check")
    listing = "\n".join(f"Frame {i}: {t:.1f} s" for i, (t, _) in enumerate(frames, 1))
    talk = "\n".join(f"{x['start']:.1f}–{x['end']:.1f} s ({x['shot']}): {x['said'] or '(no speech)'}" for x in said)
    imgs = [im for _, im in frames]
    first = llm.json(StoryRead, system, f"STEP 1 — WATCH\n\nFrames:\n{listing}\n\nWhat is said:\n{talk}",
                     images=imgs, on_wait=log)
    second = llm.json(Verdict, system,
                      f"STEP 2 — COMPARE\n\nFrames:\n{listing}\n\nWhat is said:\n{talk}\n\nYour reading from step 1:\n"
                      f"{first.model_dump_json(indent=1)}\n\nThe plan:\n{_plan_summary(plan)}",
                      images=imgs, on_wait=log)
    return first, second


def run(p: Project, settings: dict, log: Callable[[str], None]) -> dict:
    """Run the story check on the project's current film; store it in review.story_check and add 'suggested'
    comments. Returns the stored result."""
    d = p.load()
    film = d.get("film") or {}
    plan = p.plan()
    if not film.get("file") or not (p.dir / film["file"]).is_file() or plan is None:
        raise RuntimeError("the story check needs a finished film")
    name = d.get("llm", {}).get("reviewer") or settings["llm"].get("reviewer")
    prof = settings["llm"]["profiles"].get(name or "")
    if not prof or not prof.get("vision"):
        raise RuntimeError("the story check needs a reviewer LLM with vision (Settings → LLM, or the project's reviewer)")
    video = p.dir / film["file"]
    timeline = film.get("timeline") or []
    p.update(lambda x: x.setdefault("review", {}).update(story_check={"status": "running", "t": time.time(),
                                                                      "film": film["file"]}))
    try:
        log("story check: watching the film without the plan")
        frames = []
        with tempfile.TemporaryDirectory() as tmp:
            for i, t in enumerate(frame_times(asm.probe(video)["duration"])):
                f = asm.frame_at(video, t, Path(tmp) / f"f{i:03d}.png", width=640)
                frames.append((t, Image.from_file(f, 640)))
        said = heard(settings, video, timeline, plan, log)
        read, verdict = check(client(settings, name), frames, said, plan, log)
    except Exception as e:
        p.update(lambda x: x["review"]["story_check"].update(status="error", error=str(e)[:400]))
        raise
    now = time.time()
    comments = []
    for i, f in enumerate(verdict.faults[:12]):
        a = max(0.0, float(f.at_s))
        b = max(a + 0.5, float(f.end_s if f.end_s is not None else a + 1.5))
        comments.append({"id": f"sc{int(now * 1000) % 10 ** 9}{i}", "start": round(a, 3), "end": round(b, 3),
                         "text": f.text.strip(), "track": "picture" if f.category not in ("dialogue", "timing") else "both",
                         "category": f.category if f.category in CATEGORIES else "other", "layer": "",
                         "status": "suggested", "source": "story_check", "film": film["file"], "t": now,
                         "shots": asm.map_range(timeline, a, b)})
    result = {"status": "done", "t": now, "film": film["file"], "story": read.story,
              "stumbles": [s.model_dump() for s in read.stumbles], "summary": verdict.summary,
              "faults": len(comments)}

    def fn(x):
        rv = x.setdefault("review", {})
        rv["story_check"] = result
        rv.setdefault("comments", []).extend(comments)
    p.update(fn)
    log(f"story check: {len(comments)} serious fault{'s' if len(comments) != 1 else ''} suggested as review comments")
    return result
