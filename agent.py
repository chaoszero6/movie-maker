#!/usr/bin/env python3
"""The operator: a CLOUD LLM that runs the pipeline scripts for you.

Usage:
    python3 agent.py                                  # chat
    python3 agent.py "make a film from ~/tales/silver-watch.txt, vertical"   # one request

The operator model (CLOUD_LLM_* in .env) can only call the tools below. Each
tool runs one pipeline script and returns its status lines — paths, counts and
errors. It has no tool that reads a file, so it is never shown the story or
movie.json; the story is read only by the local model inside write_plan.py.
Give it the PATH of your story file rather than pasting the story.

    write_plan     story file (+ your directing notes) -> stories/<slug>/movie.json   (local LLM)
    check_plan     validate a story's plan
    start_render   images -> clips -> film.mp4, detached     (render_batch.sh)
    render_status  progress of a story's render
    list_stories   the story folders and what each one holds
"""
from __future__ import annotations

import fcntl
import json
import subprocess
import sys
from pathlib import Path

import adults_only
import config
import llm

HERE = Path(__file__).resolve().parent
STORIES = config.stories_dir().resolve()
MAX_STEPS = 12          # tool rounds per request
MAX_TOOL_OUTPUT = 3000  # characters of script output passed back to the model
MAX_TOOL_ECHO = 1500    # characters of a tool result put in the transcript (see redact())

SYSTEM = """\
You are the operator of a story-to-film pipeline on the user's machine. You work only by \
calling tools; each tool runs one pipeline script and returns its status lines.

You never see the story or the production plan (movie.json), and you must not ask the user \
for their content, guess it, or describe it. A local model inside write_plan does all the \
creative work. If the user pastes story text instead of giving a file path, ask them to save \
it to a file and give you the path.

Making a film from a story file:
1. write_plan with the file path (pass the title, aspect ratio or dialogue language only if \
the user stated them; when they do not name a language, leave dialogue_language empty — the \
planner defaults it to English). If the user says anything about HOW to film it — shot sizes, \
framing, camera, lighting, mood, pacing, style, look, or how characters should speak — pass \
those words unchanged as "direction"; never drop, shorten or reinterpret them. It creates the \
story folder and validates the plan itself. The planner splits the story into scenes and \
beats and writes one or more clips per beat at a slow, detailed pace; there is no fixed clip, \
beat or scene count.
2. start_render on the story folder it reports. The render is detached and takes a long \
time: do not wait for it. Report the story folder, the film path and the log path, then stop.

Other requests: use render_status for progress ("=== batch end (exit 0) ===" in the log means \
the film is ready); to redo part of a film use start_render with from_clip; list_stories \
shows what exists. To change how an existing film is shot, call write_plan on its story \
folder with the new direction and overwrite=true, then start_render with from_clip=1.

A REFUSED (adults-only rule) result is final: report it and stop. Never retry it, and never \
change a character's age or the wording to get past it.

If a tool fails, read its error. Re-run only when the error says a retry can help (for \
example the render was interrupted: start_render resumes and keeps finished work; a write_plan \
that stopped on a bad model reply keeps the parts it already validated, so running it again \
continues from there when those parts still match the story and settings; pass overwrite=true \
only to start the plan from scratch). Otherwise report the error to the user as it is, and if \
it is about the model's reply, quote it. Keep your replies short and factual.
"""

TOOLS = [
    {"type": "function", "function": {
        "name": "write_plan",
        "description": "Have the local model turn a story into a validated production plan. "
                       "Returns the story folder and clip counts, never the content.",
        "parameters": {"type": "object", "required": ["story"], "properties": {
            "story": {"type": "string", "description": "Path to the story text file, or an existing story folder (stories/<slug>)."},
            "title": {"type": "string", "description": "Film title; also names the story folder."},
            "aspect_ratio": {"type": "string", "enum": ["16:9", "9:16", "1:1", "4:3", "3:4"]},
            "dialogue_language": {"type": "string"},
            "direction": {"type": "string", "description": "The user's directing notes for how the film is shot or styled (framing, shot sizes, camera, lighting, mood, pacing), in their own words. Passed to the local model and applied to every clip."},
            "overwrite": {"type": "boolean", "description": "Replace an existing plan for this story."}}}}},
    {"type": "function", "function": {
        "name": "check_plan",
        "description": "Validate a story folder's plan. Returns [ok] or the list of problems.",
        "parameters": {"type": "object", "required": ["story"], "properties": {
            "story": {"type": "string", "description": "Story folder, e.g. stories/silver-watch"}}}}},
    {"type": "function", "function": {
        "name": "start_render",
        "description": "Start the detached render of a story: missing images, then clips, then "
                       "film.mp4. Resumes: finished images and clips are kept. Returns at once.",
        "parameters": {"type": "object", "required": ["story"], "properties": {
            "story": {"type": "string", "description": "Story folder, e.g. stories/silver-watch"},
            "from_clip": {"type": "integer", "description": "Re-render this clip and every clip after it."},
            "regenerate_images": {"type": "boolean", "description": "Regenerate reference images that already exist."}}}}},
    {"type": "function", "function": {
        "name": "render_status",
        "description": "Progress of a story's render: whether a batch is running, which outputs "
                       "exist, and the last lines of its log.",
        "parameters": {"type": "object", "required": ["story"], "properties": {
            "story": {"type": "string", "description": "Story folder, e.g. stories/silver-watch"}}}}},
    {"type": "function", "function": {
        "name": "list_stories",
        "description": "List the story folders and what each one holds.",
        "parameters": {"type": "object", "properties": {}}}},
]


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------
def run(cmd: list) -> str:
    """Run a pipeline script; return its exit code and the tail of its output."""
    res = subprocess.run([str(c) for c in cmd], cwd=HERE, capture_output=True, text=True)
    out = (res.stdout + res.stderr).strip()
    return f"exit {res.returncode}\n{out[-MAX_TOOL_OUTPUT:]}"


def redact(text: str) -> str:
    """What the operator sees of a tool result: first line plus a shortened status report.

    Scripts are written not to echo story text, but a failure message can quote a
    sentence of the story, so the transcript keeps only a short excerpt.
    """
    lines = text.splitlines()
    head = lines[:1]
    body = "\n".join(lines[1:])[-MAX_TOOL_ECHO:]
    return "\n".join(head + ([body] if body else []))


def story_dir(arg: str) -> Path:
    """Resolve a story folder argument; it must be a folder under stories/."""
    p = Path(arg).expanduser()
    p = (p if p.is_absolute() else HERE / p).resolve()
    if STORIES not in p.parents or not p.is_dir():
        raise ValueError(f"{arg} is not a story folder under {STORIES}")
    return p


def batch_running() -> bool:
    with open(HERE / "render_batch.sh") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return True
        return False


def describe(folder: Path) -> str:
    plan = folder / "movie.json"
    parts = ["story.txt" if (folder / "story.txt").is_file() else "no story.txt"]
    if plan.is_file():
        try:
            movie = json.loads(plan.read_text(encoding="utf-8"))
            clips, plates = movie["clips"], movie["plates"]
            parts.append(f"plan: {len(clips)} clips")
            parts.append(f"images {sum((folder / p['path']).is_file() for p in plates)}/{len(plates)}")
            parts.append(f"clips {sum((folder / 'clips' / (c['clip_id'] + '.mp4')).is_file() for c in clips)}/{len(clips)}")
        except (ValueError, KeyError, TypeError):
            parts.append("plan: unreadable")
    else:
        parts.append("no plan")
    parts.append("film.mp4 ready" if (folder / "clips" / "film.mp4").is_file() else "no film yet")
    return f"{folder}: " + ", ".join(parts)


def tool_write_plan(story: str, title: str = "", aspect_ratio: str = "",
                    dialogue_language: str = "", direction: str = "",
                    overwrite: bool = False) -> str:
    path = Path(story).expanduser()
    if not path.is_absolute():  # "stories/<slug>" as the tools report it, else relative to where you ran agent.py
        path = HERE / path if (HERE / path).exists() else Path.cwd() / path
    cmd = [sys.executable, HERE / "write_plan.py", path]
    if title:
        cmd += ["--title", title]
    if aspect_ratio:
        cmd += ["--aspect-ratio", aspect_ratio]
    if dialogue_language:
        cmd += ["--language", dialogue_language]
    if direction:
        cmd += ["--direction", direction]
    if overwrite:
        cmd += ["--force"]
    return run(cmd)


def tool_check_plan(story: str) -> str:
    return run([sys.executable, HERE / "check_plan.py", story_dir(story)])


def tool_start_render(story: str, from_clip: int | None = None,
                      regenerate_images: bool = False) -> str:
    folder = story_dir(story)
    problems = adults_only.folder_problems(folder)
    if problems:
        return "exit 1\n" + adults_only.refusal(problems)
    cmd = ["bash", HERE / "render_batch.sh", folder]
    if from_clip is not None:
        cmd += ["--from", from_clip]
    if regenerate_images:
        cmd += ["--force-images"]
    return run(cmd)


def tool_render_status(story: str) -> str:
    folder = story_dir(story)
    log = folder / "render.log"
    tail = "\n".join(log.read_text(errors="replace").splitlines()[-15:]) if log.is_file() else "(no render.log yet)"
    return (f"{describe(folder)}\nrender batch running on this machine: {'yes' if batch_running() else 'no'}"
            f"\n--- last lines of {log} ---\n{tail[-MAX_TOOL_OUTPUT:]}")


def tool_list_stories() -> str:
    folders = sorted(p for p in STORIES.iterdir() if p.is_dir()) if STORIES.is_dir() else []
    return "\n".join(describe(f) for f in folders) or "no stories yet"


DISPATCH = {"write_plan": tool_write_plan, "check_plan": tool_check_plan,
            "start_render": tool_start_render, "render_status": tool_render_status,
            "list_stories": tool_list_stories}


def call_tool(name: str, raw_args: str) -> str:
    try:
        args = json.loads(raw_args or "{}")
        return DISPATCH[name](**args)
    except KeyError:
        return f"error: unknown tool {name!r}"
    except (ValueError, TypeError) as exc:
        return f"error: {exc}"


# ---------------------------------------------------------------------------
# Conversation
# ---------------------------------------------------------------------------
def turn(messages: list, text: str) -> None:
    messages.append({"role": "user", "content": text})
    for _ in range(MAX_STEPS):
        choice = llm.chat(
            config.get("CLOUD_LLM_BASE_URL"), config.get("CLOUD_LLM_API_KEY"),
            config.get("CLOUD_LLM_MODEL"), messages, tools=TOOLS,
            effort=config.get("CLOUD_LLM_EFFORT"), timeout=config.get_int("CLOUD_LLM_TIMEOUT"),
            headers=llm.parse_headers(config.get("CLOUD_LLM_HEADERS")))
        message = choice["message"]
        messages.append(message)  # as returned: some providers need their reasoning fields echoed back
        calls = message.get("tool_calls") or []
        if not calls:
            print(llm.text_of(message), flush=True)
            return
        for call in calls:
            fn = call["function"]
            print(f"[tool] {fn['name']} {fn.get('arguments') or ''}", flush=True)
            result = call_tool(fn["name"], fn.get("arguments") or "")
            print("       " + result.splitlines()[0], flush=True)
            messages.append({"role": "tool", "tool_call_id": call["id"], "content": redact(result)})
    print(f"[agent] stopped after {MAX_STEPS} tool rounds without a final answer", flush=True)


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] in ("-h", "--help"):
        print(__doc__.strip())
        return
    missing = [k for k in ("CLOUD_LLM_BASE_URL", "CLOUD_LLM_MODEL", "CLOUD_LLM_API_KEY")
               if not config.get(k)]
    if missing:
        raise SystemExit(f"[agent] set {', '.join(missing)} in {config.ENV_FILE}")
    messages = [{"role": "system", "content": SYSTEM}]
    try:
        if len(sys.argv) > 1:
            turn(messages, " ".join(sys.argv[1:]))
            return
        print(f"operator: {config.get('CLOUD_LLM_MODEL')} — give me the path of a story file "
              "(Ctrl-D to quit)")
        while True:
            try:
                text = input("you> ").strip()
            except EOFError:
                print()
                return
            if text:
                turn(messages, text)
    except RuntimeError as exc:
        raise SystemExit(f"[agent] cloud LLM error: {exc}")


if __name__ == "__main__":
    main()
