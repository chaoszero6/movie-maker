"""Command line.

    python -m moviemaker serve                                   the dashboard
    python -m moviemaker new "a hint or a story" [--file story.txt] [--title T] [--mode autonomous]
                             [--quality draft|final] [--orientation 9:16] [--planner claude] [--dry-run]
    python -m moviemaker new --series "a premise" [--title T] [--notes N] [--orientation 9:16] [--length 60]
                                                                 a series: its bible (style, cast, places) and pictures
    python -m moviemaker episode <series> "a hint or a story" [--title T] [--notes N] [--length 60] [--mode M]
    python -m moviemaker run <project> [--until plan|keyframes]  run (or resume) a project here
    python -m moviemaker approve <project> plan|keyframes
    python -m moviemaker restart <project> --from story|plan|refs|keyframes|clips [--same-seeds] [--no-run]
    python -m moviemaker status [<project>]
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from pathlib import Path

from . import agent, config, series as SR, workflows
from .project import Project, list_projects, new_project


def _printer(pid: str, kind: str, data: dict) -> None:
    if kind == "log":
        print(f"[{time.strftime('%H:%M:%S')}] {data.get('msg')}", flush=True)
    elif kind == "state":
        st = data["state"]
        print(f"  · {st.get('stage')}: {st.get('status')} {st.get('message') or ''} {st.get('error') or ''}",
              flush=True)


def _run(pid: str, until: str | None) -> int:
    done = threading.Event()
    w = agent.Worker(_printer)
    w.submit(agent.Task(project=pid, until=until))
    while True:
        time.sleep(1)
        if not w.queue_list() and w.current is None:
            break
    st = Project(pid).load()["state"]
    print(f"{pid}: {st['status']} — {st.get('message') or st.get('error') or ''}")
    done.set()
    return 0 if st["status"] in ("done", "idle", "waiting_approval") else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="moviemaker", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("serve")
    n = sub.add_parser("new")
    n.add_argument("text", nargs="?", default="")
    n.add_argument("--file")
    n.add_argument("--hint", action="store_true", help="treat the text as a hint (default: decided by its length)")
    n.add_argument("--title", default="")
    n.add_argument("--notes", default="")
    n.add_argument("--mode", choices=config.RUN_MODES)
    n.add_argument("--quality", choices=("draft", "final"))
    n.add_argument("--orientation", choices=("16:9", "9:16"))
    n.add_argument("--length", type=float, help="target film length in seconds")
    n.add_argument("--auto-length", action="store_true", help="let the writer choose the length")
    n.add_argument("--planner")
    n.add_argument("--series", action="store_true", help="the text is a series premise: write the series bible")
    n.add_argument("--no-run", action="store_true")
    n.add_argument("--dry-run", action="store_true", help="plan, then write the ComfyUI graphs without queuing")
    e = sub.add_parser("episode", help="add an episode to a series")
    e.add_argument("series")
    e.add_argument("text", nargs="?", default="")
    e.add_argument("--file")
    e.add_argument("--story", action="store_true", help="the text is a whole story (default: a hint)")
    e.add_argument("--title", default="")
    e.add_argument("--notes", default="")
    e.add_argument("--mode", choices=config.RUN_MODES)
    e.add_argument("--length", type=float, help="episode length in seconds")
    e.add_argument("--no-run", action="store_true")
    r = sub.add_parser("run")
    r.add_argument("project")
    r.add_argument("--until", choices=("plan", "keyframes"))
    a = sub.add_parser("approve")
    a.add_argument("project")
    a.add_argument("what", choices=("plan", "keyframes"))
    rs = sub.add_parser("restart", help="make the film again from a stage on (nothing is deleted)")
    rs.add_argument("project")
    rs.add_argument("--from", dest="stage", required=True, choices=agent.RESTART_STAGES)
    rs.add_argument("--same-seeds", action="store_true", help="keep the seeds (default: new seeds)")
    rs.add_argument("--drop-uploads", action="store_true", help="also make again the images you uploaded")
    rs.add_argument("--no-run", action="store_true")
    s = sub.add_parser("status")
    s.add_argument("project", nargs="?")
    args = ap.parse_args(argv)

    if args.cmd == "serve":
        sys.path.insert(0, str(config.ROOT))
        from server.app import main as serve
        serve()
        return 0
    if args.cmd == "new":
        text = Path(args.file).read_text(encoding="utf-8") if args.file else args.text
        if not text.strip():
            ap.error("give the story or hint as text or --file")
        st = config.load()
        render = dict(st["render"])
        if args.quality:
            render |= config.QUALITY_PRESETS[args.quality]
        if args.orientation:
            render["orientation"] = args.orientation
        if args.length:
            render["target_length_s"] = args.length
            render["length_mode"] = "fixed"
        elif getattr(args, "auto_length", False):
            render["length_mode"] = "auto"
        kind = "hint" if args.hint or len(text.split()) < st["agent"].get("hint_words", 120) else "story"
        if args.series:
            kind = "premise"
            if args.dry_run:
                ap.error("--dry-run is for films")
        p = new_project(title=args.title, input_kind=kind, text=text, notes=args.notes,
                        run_mode=args.mode or st["agent"]["run_mode"], render=render, models=st["models"],
                        llm={"planner": args.planner} if args.planner else {}, settings=st,
                        kind="series" if args.series else "movie")
        print(f"{'series' if args.series else 'project'} {p.id} ({kind}) in {p.dir}")
        if args.no_run:
            return 0
        if args.dry_run:
            code = _run(p.id, "plan")
            return code or dry_run(p)
        return _run(p.id, None)
    if args.cmd == "episode":
        sp = Project(args.series)
        if not sp.exists() or sp.load().get("kind") != "series":
            ap.error(f"{args.series} is not a series")
        if sp.load().get("refused"):
            print(f"the series was refused: {sp.load()['refused']}")
            return 1
        if sp.bible() is None:
            print(f"the series has no bible yet: run `python -m moviemaker run {sp.id}` first")
            return 1
        text = Path(args.file).read_text(encoding="utf-8") if args.file else args.text
        if not text.strip():
            ap.error("give the episode's hint or story as text or --file")
        p = SR.new_episode(sp, text=text, input_kind="story" if args.story else "hint", title=args.title,
                           notes=args.notes, run_mode=args.mode or "",
                           render={"target_length_s": args.length, "length_mode": "fixed"} if args.length else None)
        print(f"episode {p.load()['series']['number']}: {p.id} in {p.dir}")
        return 0 if args.no_run else _run(p.id, None)
    if args.cmd == "run":
        return _run(args.project, args.until)
    if args.cmd == "approve":
        Project(args.project).update(lambda d: d["approvals"].update({args.what: True}))
        print(f"{args.what} approved; run `python -m moviemaker run {args.project}` or press Resume")
        return 0
    if args.cmd == "restart":
        p = Project(args.project)
        if p.load()["state"]["status"] in ("running", "queued"):
            print("this project is running in the dashboard: use Restart there (one worker only)")
            return 1
        out = agent.restart_from(p, args.stage, new_seeds=not args.same_seeds, keep_uploads=not args.drop_uploads)
        print(f"restart from the {args.stage}: {len(out['refs'])} reference images, {len(out['keyframes'])} "
              f"keyframes, {len(out['clips'])} clips will be made again" +
              (f"; set aside {', '.join(out['moved'])}" if out["moved"] else ""))
        return 0 if args.no_run else _run(p.id, None)
    if args.cmd == "status":
        items = [Project(args.project).load()] if args.project else list_projects()
        for d in items:
            st = d["state"]
            tag = "[series] " if d.get("kind") == "series" else (f"  E{d['series']['number']:02d} " if d.get("series") else "")
            print(f"{tag}{d['id']:32} {st['status']:17} {st.get('stage', ''):10} {d.get('rating') or '':9} "
                  f"{d.get('film_file') or st.get('message') or st.get('error') or ''}")
        return 0
    return 1


def dry_run(p: Project) -> int:
    """Write every image and clip graph the plan needs to work/dry-run/, without ComfyUI."""
    st = config.load()
    d = p.load()
    plan = p.plan()
    sp = agent.specs(d, plan, st, p.dir)
    out = p.dir / "work" / "dry-run"
    out.mkdir(parents=True, exist_ok=True)
    for key, s in list(sp["refs"].items()) + list(sp["keyframes"].items()):
        refs = [f"<{k}>" for k, _ in s.get("refs", [])]
        g, _ = workflows.qwen(models=s["models"], prompt=s["prompt"], negative=s["negative"], refs=refs,
                              width=s["size"][0], height=s["size"][1], steps=s["q"][0], cfg=s["q"][1],
                              sampler=s["q"][2], scheduler=s["q"][3], seed=s["seed"], ref_resolution=s["q"][4],
                              prefix="dry", extra_loras=s["extra_loras"])
        (out / f"{key.replace(':', '_')}.json").write_text(json.dumps(g, indent=1, ensure_ascii=False))
    for sid, s in sp["clips"].items():
        g, _, _ = workflows.h3(mode=s["mode"], prompt=s["prompt"], frames=s["frames"], width=s["size"][0],
                               height=s["size"][1], first=f"<keyframe {s['first']}>" if s["first"] else None,
                               last=f"<keyframe {s['last']}>" if s["last"] else None,
                               refs=[f"<{k}>" for k, _ in s["refs"]], p1=s["p1"], p2=s["p2"], render=d["render"],
                               seed=s["seed"], seed2=s["seed2"], previews=d["previews"], prefix="dry")
        (out / f"clip_{sid}.json").write_text(json.dumps(g, indent=1, ensure_ascii=False))
    print(f"wrote {len(list(out.glob('*.json')))} graphs to {out}")
    return 0
