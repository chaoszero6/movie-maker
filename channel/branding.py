"""Logo/title preview: runs the real add_title.py on the first 5 seconds of a film with the settings being edited (not yet saved)."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

from . import paths, settings

FRAMES = ("1.0", "3.5")


def hook_for(slug: str) -> str:
    kit = paths.STORIES / slug / "youtube.md"
    try:
        for ln in kit.read_text(encoding="utf-8").splitlines():
            if ln.startswith("Title overlay:"):
                return ln.split(":", 1)[1].strip().strip("`") or "தலைப்பு"
    except OSError:
        pass
    return "தலைப்பு"


ALLOWED = re.compile(r"[^\u0b80-\u0bff0-9!?.,\- ]")


def make_title(slug: str) -> str:
    """2-4 Tamil words for the overlay when the kit has no 'Title overlay:' line (branding.title = llm). Prints nothing on failure."""
    from . import llm
    story = (paths.STORIES / slug / "story.txt")
    text = story.read_text(encoding="utf-8")[:6000] if story.is_file() else ""
    d = llm.ask("title", "You write the big on-screen hook of a Tamil kids' short film: 2-4 Tamil words, using only Tamil letters, digits and ! ? . , - "
                'no English letters, no emoji. A funny question or a shout that makes people stay. Answer JSON: {"title": "..."}.', text)
    t = " ".join(ALLOWED.sub("", str(d.get("title", ""))).split())
    return t if 1 <= len(t.split()) <= 5 else ""


def preview(slug: str, branding: dict) -> dict:
    if not re.match(r"^[a-z0-9][a-z0-9-]{1,60}$", slug) or not (paths.STORIES / slug / "clips" / "film.mp4").is_file():
        raise ValueError("pick a film that has been rendered")
    merged = {**settings.get("branding"), **branding}
    paths.PREVIEW.mkdir(parents=True, exist_ok=True)
    env = {**paths.env(), "PREVIEW_DIR": str(paths.PREVIEW), "PREVIEW_FRAMES": ",".join(FRAMES), "BRANDING_JSON": json.dumps(merged),
           "LOGO": "1" if merged.get("logo") else "0", "CHANNEL_DATA": str(paths.DATA)}
    r = subprocess.run([sys.executable, str(paths.CODE / "jobs" / "youtube" / "add_title.py"), slug, hook_for(slug), str(paths.PREVIEW / f"{slug}_preview.mp4")],
                       capture_output=True, text=True, timeout=600, env=env)
    if r.returncode != 0:
        raise RuntimeError("the preview failed: " + (r.stderr or r.stdout)[-300:])
    return {"frames": [f"{slug}_{t}.png" for t in FRAMES]}
