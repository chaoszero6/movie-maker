"""The check before posting: a local vision model looks at frames of a finished film and lists what is broken.

The instructions are a guide (settings `making.review_guide`, edited on the Guides page); the model is a movie-maker LLM
profile (`making.review_llm`). A film passes only when the model answers and reports no serious fault: anything else,
including an error, keeps it on hold.

    python -m channel review-film <queue entry>
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from moviemaker import assemble, config, guides
from moviemaker.llm import Image, client

from . import paths, settings, status

STEP_S, MAX_FRAMES = 0.7, 20


class Fault(BaseModel):
    at_s: float = 0
    severity: Literal["serious", "minor"] = "serious"
    text: str


class Verdict(BaseModel):
    seen: str = Field(description="what happens, frame by frame, with how many of each person, vehicle and prop")
    faults: list[Fault] = Field(default_factory=list)


def frame_times(duration: float) -> list[float]:
    n = max(4, min(MAX_FRAMES, int(duration / STEP_S)))
    return [round(duration * (i + 0.5) / n, 2) for i in range(n)]


def _planned(project: str) -> str:
    plan = status._read_json(paths.REPO / "projects" / project / "plan.json") if project else {}
    return "\n".join(str(s.get("video_prompt", "")) for sc in plan.get("scenes", []) for s in sc.get("shots", []))


class Second(BaseModel):
    seen: str = Field(description="what is really in these frames at the place the report is about")
    real: bool = Field(description="true only if the frames clearly show the reported fault")


CONFIRM = ("Another reviewer reported one fault in a short video. Check it against these larger frames, taken around that moment. "
           "Reviewers often get this wrong: a thing seen from another side, turned, partly hidden or out of frame has not "
           "vanished or changed shape. Say real=true only when a viewer would clearly see the fault. When the report is that "
           "something promised never happens, real=true if these frames do not show it either.")


def confirm(llm, video: Path, duration: float, fault: Fault) -> bool:
    """A second look at one serious fault, at higher resolution."""
    with tempfile.TemporaryDirectory() as tmp:
        times = sorted({round(min(max(fault.at_s + d, 0), duration - 0.1), 2) for d in (-2.0, -1.0, -0.4, 0, 0.4, 1.0, 2.0)})
        images = [Image.from_file(assemble.frame_at(video, t, Path(tmp) / f"c{i}.png", width=768), 1344) for i, t in enumerate(times)]
    listing = ", ".join(f"{t:.1f} s" for t in times)
    return llm.json(Second, CONFIRM, f"Frames at {listing}.\nThe report (at {fault.at_s:.1f} s): {fault.text}", images=images).real


def judge(video: Path, project: str = "") -> Verdict:
    m = settings.get("making", {})
    guide = guides.get(m.get("review_guide", ""))
    if not guide:
        raise ValueError(f"the review guide {m.get('review_guide')!r} does not exist")
    llm = client(config.load(), m.get("review_llm") or "local")
    if not llm.vision:
        raise ValueError(f"the review model {m.get('review_llm')!r} has no vision")
    with tempfile.TemporaryDirectory() as tmp:
        duration = assemble.probe(video)["duration"]
        times = frame_times(duration)
        images = [Image.from_file(assemble.frame_at(video, t, Path(tmp) / f"f{i:02d}.png", width=640), 640) for i, t in enumerate(times)]
    listing = "\n".join(f"Frame {i}: {t:.1f} s" for i, t in enumerate(times, 1))
    plan = _planned(project)
    user = f"Frames:\n{listing}\n" + (f"\nWhat the film was meant to show:\n{plan}\n" if plan else "")
    v = llm.json(Verdict, guide["body"], user, images=images)
    for f in v.faults:
        if f.severity == "serious" and not confirm(llm, video, duration, f):
            f.severity, f.text = "minor", f"(not confirmed on a second look) {f.text}"
    return v


def check(entry: str, log=print) -> bool:
    """`review`, for a job: the units run the system Python, which lacks the model clients, so hand it to the project's."""
    venv = paths.REPO / ".venv" / "bin" / "python"
    if importlib.util.find_spec("openai") or not venv.is_file():
        return review(entry, log)
    r = subprocess.run([str(venv), "-m", "channel", "review-film", entry], cwd=paths.CODE.parent, env=paths.env(),
                       capture_output=True, text=True, timeout=3600)
    for line in r.stdout.splitlines():
        log(line)
    if r.returncode and not r.stdout:
        log(f"review could not run: {r.stderr.strip()[-200:]}")
    return r.returncode == 0


def review(entry: str, log=print) -> bool:
    """Judge a film of the queue, write review.json beside its entry, and say whether it passed."""
    folder = paths.QUEUE / entry
    mm = status._read_json(folder / "mm.json")
    if not mm:
        raise ValueError(f"no such film: {entry}")
    slug = entry.split("-", 1)[1]
    log("reviewing the finished film with the local model")
    out: dict = {"t": time.strftime("%F %T"), "passed": False, "faults": [], "seen": "", "error": ""}
    try:
        v = judge(paths.STORIES / slug / "clips" / "film.mp4", mm.get("project", ""))
        out.update(seen=v.seen, faults=[f.model_dump() for f in v.faults], passed=not any(f.severity == "serious" for f in v.faults))
    except Exception as e:                                  # noqa: BLE001  no verdict must never let a film through
        out["error"] = str(e)[:400]
    (folder / "review.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    serious = [f for f in out["faults"] if f["severity"] == "serious"]
    log("review passed" if out["passed"] else f"review could not run: {out['error'][:200]}" if out["error"]
        else f"review found {len(serious)} serious fault(s): " + "; ".join(f["text"] for f in serious)[:300])
    return out["passed"]
