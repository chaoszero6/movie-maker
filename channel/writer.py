"""Write new queue films with the writer LLM: from a hint, from an analytics idea, or automatically when the queue is empty.

Engines: `legacy` (queue/NN-slug/film.py, built by common_q) and `moviemaker` (queue/NN-slug/mm.json + youtube.md, run as a movie-maker project).
Backends: Claude runs as an agent with tools; OpenAI-compatible and llm-manager answer JSON, and the code writes and checks the files
(up to 3 repair rounds with the checker output). `ready` is written by THIS module, only after its checks pass and only if auto_ready.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path

from . import llm, paths, settings

REPO = paths.REPO
RULES = REPO / "docs" / "channel" / "RULES.md"
RUNBOOK = REPO / "docs" / "channel" / "runbook" / "write-queue-films.md"


def _example() -> Path:
    return paths.QUEUE / "15-siru-thuli" / "film.py"


SLUG_RE = re.compile(r"^[a-z][a-z0-9-]{2,40}$")
ENTRY_RE = re.compile(r"^(\d\d)-([a-z0-9-]+)$")
BANNED = ("ஐயோ", "அய்யோ", "ஐயையோ")


def _status(rid: str, **kw) -> dict:
    d = paths.WRITER / rid
    d.mkdir(parents=True, exist_ok=True)
    f = d / "status.json"
    cur = json.loads(f.read_text()) if f.is_file() else {}
    cur.update(kw)
    f.write_text(json.dumps(cur, indent=1, ensure_ascii=False), encoding="utf-8")
    return cur


def list_requests(n: int = 12) -> list[dict]:
    out = []
    for d in sorted(paths.WRITER.glob("*"), reverse=True)[:n] if paths.WRITER.is_dir() else []:
        try:
            out.append({"id": d.name, **json.loads((d / "status.json").read_text())})
        except (OSError, ValueError):
            pass
    return out


def next_nn() -> str:
    nums = [int(m.group(1)) for p in paths.QUEUE.iterdir() if (m := ENTRY_RE.match(p.name))] if paths.QUEUE.is_dir() else []
    nn = max(nums, default=0) + 1
    if nn > 99:
        raise RuntimeError("the queue has used all numbers 01-99; ask the owner to renumber it")
    return f"{nn:02d}"


def start(kind: str = "hint", engine: str | None = None, hint: str = "", count: int = 1, auto_ready: bool = False, idea: dict | None = None) -> dict:
    """Start a detached writer run (systemd-run, so it survives this server). Returns {"id"}."""
    engine = engine or settings.get("engine.default", "legacy")
    if engine not in ("legacy", "moviemaker"):
        raise ValueError("engine must be legacy or moviemaker")
    count = max(1, min(int(count), 5))
    rid = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
    (paths.WRITER / rid).mkdir(parents=True, exist_ok=True)
    (paths.WRITER / rid / "request.json").write_text(json.dumps(
        {"kind": kind, "engine": engine, "hint": hint, "count": count, "auto_ready": auto_ready, "idea": idea}, ensure_ascii=False), encoding="utf-8")
    _status(rid, state="queued", message="starting", entries=[], started=time.strftime("%F %T"), kind=kind, engine=engine)
    cmd = [sys.executable, "-m", "channel", "writer-run", rid]
    env = paths.env(PYTHONPATH=str(REPO))
    try:
        subprocess.run(["systemd-run", "--quiet", "--collect", f"--unit=hahakids-writer-{rid}", f"--working-directory={paths.DATA}",
                        f"--setenv=PYTHONPATH={REPO}", f"--setenv=CHANNEL_DATA={paths.DATA}", f"--setenv=HOME={os.environ.get('HOME', '/root')}", *cmd],
                       check=True, capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        subprocess.Popen(cmd, cwd=str(paths.DATA), env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    return {"id": rid}


def _request_text(req: dict) -> str:
    bits = []
    if req.get("idea"):
        bits.append("Build the film from this idea (found in the analytics): " + json.dumps(req["idea"], ensure_ascii=False))
    if req.get("hint"):
        bits.append(f"The owner's hint: {req['hint']}")
    if not bits:
        bits.append("No hint: choose a fresh idea yourself" + (" (the queue is empty, so this film is made for tomorrow's 04:00 run)" if req.get("kind") == "auto" else "") + ".")
    return " ".join(bits)


# --------------------------------------------------------------------------------------------------- checks
def _run(cmd: list[str], cwd: Path, timeout: int = 600, **env) -> tuple[int, str]:
    r = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, timeout=timeout,
                       env=paths.env(PYTHONPATH=str(REPO), PLAN_MAX_FRAMES="243", **env))
    return r.returncode, ((r.stdout or "") + (r.stderr or ""))[-3500:]


def check_entry(entry: Path) -> tuple[bool, str]:
    """The same checks run_daily.sh makes before a render (or the moviemaker entry's own)."""
    slug = ENTRY_RE.match(entry.name).group(2) if ENTRY_RE.match(entry.name) else entry.name
    if (entry / "mm.json").is_file():
        return check_mm(entry)
    story = paths.STORIES / slug
    if not (story / "movie.json").is_file():
        return False, f"stories/{slug}/movie.json was not built (run film.py)"
    rc, out = _run([sys.executable, str(paths.CODE / "legacy" / "check_plan.py"), str(story)], paths.DATA)
    if rc != 0:
        return False, "check_plan.py: " + out
    try:
        m = json.loads((story / "movie.json").read_text(encoding="utf-8"))
        secs = round(sum(c["duration_frames"] for c in m["clips"]) / 24)
    except (OSError, ValueError, KeyError) as e:
        return False, f"movie.json unreadable: {e}"
    if not 40 <= secs <= 75:
        return False, f"the plan is {secs} s, outside 40-75 s"
    rc, out = _run([sys.executable, str(paths.CODE / "jobs" / "daily" / "check_hook.py"), str(story)], paths.DATA)
    if rc != 0 and "[hook]" in out:
        return False, "check_hook.py: " + out
    return True, f"[ok] plan {secs} s; hook ok"


def check_mm(entry: Path) -> tuple[bool, str]:
    try:
        mm = json.loads((entry / "mm.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return False, f"mm.json unreadable: {e}"
    bad = []
    text = str(mm.get("text", ""))
    if len(text) < 200 or not re.search(r"[஀-௿]", text):
        bad.append("mm.json text: needs a full story with Tamil dialogue (at least 200 characters)")
    for w in BANNED:
        if w in text:
            bad.append(f"the story uses {w}, which the channel never uses")
    kit = entry / "youtube.md"
    if not kit.is_file() or "#shorts" not in kit.read_text(encoding="utf-8"):
        bad.append("youtube.md is missing or lacks #shorts")
    return (not bad), ("[ok] mm entry" if not bad else "; ".join(bad))


# --------------------------------------------------------------------------------------------------- legacy, Claude (agent)
def _fill(text: str, **kw) -> str:
    for k, v in kw.items():
        text = text.replace("{{" + k + "}}", str(v))
    return text


def _legacy_agent(rid: str, req: dict, nn: str) -> Path | None:
    tpl = (paths.CODE / "jobs" / "daily" / "prompt_write_queue.md").read_text(encoding="utf-8")
    pf = paths.WRITER / rid / f"prompt_{nn}.md"
    pf.write_text(_fill(tpl, DATA=paths.DATA, CODE=paths.CODE, RULES=RULES, RUNBOOK=RUNBOOK, EXAMPLE=_example(), NN=nn,
                        REQUEST=_request_text(req)), encoding="utf-8")
    before = {p.name for p in paths.QUEUE.iterdir()}
    rc = llm.agent("writer", str(pf), str(paths.DATA), str(paths.WRITER / rid / f"transcript_{nn}.jsonl"))
    new = sorted(p for p in paths.QUEUE.iterdir() if p.name not in before and ENTRY_RE.match(p.name))
    if rc != 0 and not new:
        raise llm.LLMError(f"the writer agent failed (exit {rc}); see writer/{rid}/transcript_{nn}.jsonl")
    return new[0] if new else None


# --------------------------------------------------------------------------------------------------- legacy, JSON backends
def _legacy_json(rid: str, req: dict, nn: str) -> Path | None:
    rules = RULES.read_text(encoding="utf-8")
    runbook = RUNBOOK.read_text(encoding="utf-8") if RUNBOOK.is_file() else ""
    ex = _example()
    example = ex.read_text(encoding="utf-8") if ex.is_file() else ""
    used = (paths.USED_IDEAS.read_text(encoding="utf-8") if paths.USED_IDEAS.is_file() else "")[-12000:]
    system = ("You write queued films for the hahakidstamil channel. Answer with ONE JSON object only: "
              '{"slug": "lowercase-dashes", "title": "...", "film_py": "<the COMPLETE text of film.py>", "idea_row": "| NN | slug | setting | cast | shape |"}. '
              "film_py must follow the example's structure exactly (same imports and `from common_q import make_film, say`, "
              "`entry_dir=Path(__file__).resolve().parent`). Never write the `ready` file.")
    user = (f"# Channel rules\n{rules}\n\n# Mechanics\n{runbook}\n\n# Ideas already used\n{used}\n\n# Example film.py\n{example}\n\n"
            f"# Request\n{_request_text(req)}\nThe entry number is {nn}.")
    answer = llm.ask("writer", system, user, timeout=1800)
    entry: Path | None = None
    for attempt in range(1, 4):
        slug = str(answer.get("slug", "")).strip()
        if not SLUG_RE.match(slug):
            raise llm.LLMError(f"the writer returned a bad slug {slug!r}")
        entry = paths.QUEUE / f"{nn}-{slug}"
        entry.mkdir(parents=True, exist_ok=True)
        (entry / "film.py").write_text(str(answer.get("film_py", "")), encoding="utf-8")
        _status(rid, message=f"{entry.name}: checking (round {attempt})")
        rc, out = _run([sys.executable, "film.py"], entry, timeout=600)
        problems = out if rc != 0 else ""
        if rc == 0:
            ok, detail = check_entry(entry)
            problems = "" if ok else detail
        if not problems:
            row = str(answer.get("idea_row", "")).strip()
            if row.startswith("|"):
                with open(paths.USED_IDEAS, "a", encoding="utf-8") as fh:
                    fh.write(row + "\n")
            return entry
        if attempt == 3:
            (paths.WRITER / rid / f"last_error_{nn}.txt").write_text(problems, encoding="utf-8")
            return entry
        answer = llm.ask("writer", system, user + f"\n\n# Your previous film.py failed these checks (round {attempt}); return the complete corrected JSON\n{problems}\n\n"
                         f"# Previous film.py\n{answer.get('film_py', '')}", timeout=1800)
    return entry


# --------------------------------------------------------------------------------------------------- moviemaker entries
def _mm_entry(rid: str, req: dict, nn: str) -> Path | None:
    rules = RULES.read_text(encoding="utf-8")
    used = (paths.USED_IDEAS.read_text(encoding="utf-8") if paths.USED_IDEAS.is_file() else "")[-8000:]
    system = ("You write stories for the hahakidstamil channel's Tamil kids' films, made as movie-maker projects. Answer with ONE JSON object: "
              '{"slug": "lowercase-dashes", "title": "English title", "story": "the full story, prose with the Tamil dialogue in quotes, naming every speaker, '
              'several paragraphs, 14-16 short spoken lines", "notes": "directing notes for the planner", "youtube_md": "the posting kit", "idea_row": "| NN | slug | ... |"}. '
              "youtube_md has three Tamil titles with an English tail and #shorts, a Tamil description with a like/subscribe ask, one hashtag per line "
              "ending with #shorts, a 'Title overlay:' line of 2-4 Tamil words, and a line telling parents which child to show it to.")
    user = f"# Channel rules\n{rules}\n\n# Ideas already used\n{used}\n\n# Request\n{_request_text(req)}"
    answer = llm.ask("writer", system, user, timeout=1800)
    slug = str(answer.get("slug", "")).strip()
    if not SLUG_RE.match(slug):
        raise llm.LLMError(f"the writer returned a bad slug {slug!r}")
    entry = paths.QUEUE / f"{nn}-{slug}"
    entry.mkdir(parents=True, exist_ok=True)
    (entry / "mm.json").write_text(json.dumps({"title": answer.get("title", ""), "text": answer.get("story", ""), "input_kind": "story",
                                               "notes": answer.get("notes", ""), "render": {}}, indent=1, ensure_ascii=False), encoding="utf-8")
    (entry / "youtube.md").write_text(str(answer.get("youtube_md", "")), encoding="utf-8")
    row = str(answer.get("idea_row", "")).strip()
    if row.startswith("|"):
        with open(paths.USED_IDEAS, "a", encoding="utf-8") as fh:
            fh.write(row + "\n")
    return entry


# --------------------------------------------------------------------------------------------------- the run
def make_one(rid: str, req: dict) -> dict:
    nn = next_nn()
    engine = req["engine"]
    backend = llm.cfg_for("writer")["backend"]          # llm-manager while offline (channel/offline.py): the JSON path, not the Claude agent
    _status(rid, message=f"writing entry {nn} ({engine}, {backend})")
    if engine == "moviemaker":
        entry = _mm_entry(rid, req, nn)
    elif backend == "claude":
        entry = _legacy_agent(rid, req, nn)
    else:
        entry = _legacy_json(rid, req, nn)
    if entry is None or not entry.is_dir():
        raise llm.LLMError("the writer made no queue entry")
    ok, detail = check_entry(entry)
    ready = False
    if ok and req.get("auto_ready"):
        (entry / "ready").write_text(time.strftime("%F %T") + " written by the channel writer\n", encoding="utf-8")
        ready = True
    return {"entry": entry.name, "ok": ok, "ready": ready, "detail": detail[-400:]}


def run(rid: str) -> int:
    req = json.loads((paths.WRITER / rid / "request.json").read_text(encoding="utf-8"))
    _status(rid, state="running", message="working")
    entries, fails = [], 0
    for _ in range(req.get("count", 1)):
        try:
            r = make_one(rid, req)
        except Exception as e:                              # noqa: BLE001
            fails += 1
            _status(rid, message=f"failed: {e}"[:300])
            entries.append({"entry": None, "ok": False, "ready": False, "detail": str(e)[:300]})
            continue
        entries.append(r)
        _status(rid, entries=entries)
        if not r["ok"]:
            fails += 1
    ok = fails == 0
    _status(rid, state="done" if ok else "failed", entries=entries, finished=time.strftime("%F %T"),
            message="; ".join(f"{e['entry']}: {'ready' if e['ready'] else 'draft' if e['ok'] else 'FAILED ' + e['detail'][:100]}" for e in entries))
    return 0 if ok else 1


def run_sync(kind: str, engine: str | None, hint: str = "", auto_ready: bool = True) -> tuple[int, str | None]:
    """Used by run_daily.sh when the queue is empty: write one ready film now and wait for it."""
    rid = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
    (paths.WRITER / rid).mkdir(parents=True, exist_ok=True)
    (paths.WRITER / rid / "request.json").write_text(json.dumps(
        {"kind": kind, "engine": engine or settings.get("engine.default", "legacy"), "hint": hint, "count": 1, "auto_ready": auto_ready, "idea": None}), encoding="utf-8")
    rc = run(rid)
    st = json.loads((paths.WRITER / rid / "status.json").read_text())
    ent = next((e["entry"] for e in st.get("entries", []) if e.get("ready")), None)
    return rc, ent
