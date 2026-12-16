#!/usr/bin/env python3
"""Dry run of the published-film mp4 cleanup (docs/runbook/recovery.md, section E).

READ-ONLY: this script never deletes, moves or edits anything. It lists, per film, whether its .mp4 files
may be deleted under the owner's standing OK, and which exact paths and how many bytes that would free.

A film is ELIGIBLE only when ALL of these hold:
  1. its slug is in jobs/instagram/posted.log, jobs/youtube/uploads_ok.txt and jobs/pinterest-posted.log
     (a platform the owner skipped on purpose can be waived with --waive NAME; see HANDOFF.md);
  2. clips/film.mp4 is on 245 (/storage/ChaosWares2/Videos/tamil-stories/<slug>/<slug>.mp4) with the SAME sha256
     (needs the ssh key to 245: root only; as `director` every film is UNVERIFIED and nothing is eligible);
  3. it is not on the protected list below, and its film.mp4 is at least --min-age-days old (default 2);
  4. no render / daily / post job is running.

Usage (repo root):
  python3 jobs/cleanup/dry_run_mp4.py                    # table + totals
  python3 jobs/cleanup/dry_run_mp4.py --paths out.txt    # also write the exact eligible paths, one per line
  python3 jobs/cleanup/dry_run_mp4.py --slug thairiya-nizhal -v
Exit code 0 always, unless the checks could not run at all (2).
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))   # repo root, for `channel`
from channel import paths as CH, registry, settings
ROOT = CH.DATA   # stories/ and the posted logs live under data/channel
HOST = "root@192.168.0.245"
REMOTE_BASE = "/storage/ChaosWares2/Videos/tamil-stories"
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15"]
WORKSPACE = Path("/opt/claude-desktop/workspace")

# Never eligible, whatever the logs say. Keep in step with AGENTS.md hard rule 3 and docs/runbook/experiments.md.
PROTECTED = {
    "dragon-pal-vali": "owner: retake pending, never post the 1 Dec render",
    "oru-vaai-kaakka": "formula experiment, judge Instagram views 8-9 Dec first (remove from this list once recorded in HANDOFF.md)",
    "haha-kids-intro": "intro film, no log entry",
}

LOGS = {
    "instagram": CH.INSTAGRAM / "posted.log",
    "youtube": CH.YOUTUBE / "uploads_ok.txt",
    "pinterest": CH.PINTEREST_LOG,
}


def tokens_by_log():
    """platform -> set of whitespace-separated tokens that appear on any line (slugs are whole tokens)."""
    out = {}
    for name, path in LOGS.items():
        toks = set()
        if path.is_file():
            for line in path.read_text(errors="replace").splitlines():
                toks.update(line.split())
        out[name] = toks
    return out


def every_slug():
    """Film names of all channels: the browser workspace is shared, so 'sunset' must never take 'sunset-2' of another channel."""
    out = set()
    for c in registry.channels(archived=True):
        d = registry.folder(c["id"]) / "stories"
        if d.is_dir():
            out |= {p.name for p in d.iterdir() if p.is_dir()}
    return out


def project_copy(slug):
    """Another channel's backup: the movie-maker project its film was copied from. None when that film is gone."""
    for f in CH.QUEUE.glob("*/mm.json") if CH.QUEUE.is_dir() else []:
        if f.parent.name.split("-", 1)[-1] == slug:
            try:
                mm = json.loads(f.read_text(encoding="utf-8"))
                film = CH.REPO / "projects" / Path(mm["project"]).name / Path(mm["film"]).name
            except (OSError, ValueError, KeyError, TypeError):
                return None
            return film if film.is_file() else None
    return None


def running_jobs():
    r = subprocess.run(["pgrep", "-fa", "run_daily|render_batch|render_movie|post_evening|post_ig|channel make-film"],
                       capture_output=True, text=True)
    me = str(os.getpid())
    lines = []
    for ln in r.stdout.splitlines():
        pid = ln.split(" ", 1)[0]
        if pid == me or "dry_run_mp4" in ln or "pgrep" in ln:
            continue
        lines.append(ln)
    return lines


def sha256(path, buf=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(buf)
            if not b:
                return h.hexdigest()
            h.update(b)


def remote_hashes():
    """{slug: sha256} of <slug>/<slug>.mp4 on 245 in ONE ssh call, or None if 245 cannot be reached."""
    cmd = f"cd '{REMOTE_BASE}' && for f in */*.mp4; do sha256sum \"$f\"; done"
    try:
        r = subprocess.run(SSH + [HOST, cmd], capture_output=True, text=True, timeout=1800)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode not in (0, 1) or not r.stdout.strip():
        return None
    out = {}
    for ln in r.stdout.splitlines():
        m = re.match(r"([0-9a-f]{64})\s+\*?([^/]+)/([^/]+)\.mp4$", ln.strip())
        if m and m.group(2) == m.group(3):
            out[m.group(2)] = m.group(1)
    return out


def film_files(slug, all_slugs):
    """Exact mp4 paths that belong to this film (longest-slug match wins, so 'puyal-kuruvi' never takes
    'puyal-kuruvi-full' files)."""
    files = [p for p in (ROOT / "stories" / slug).rglob("*.mp4")] if (ROOT / "stories" / slug).is_dir() else []
    pat = re.compile(rf"^{re.escape(slug)}([-_.].*)?\.mp4$")
    longer = [s for s in set(all_slugs) | every_slug() if s != slug and s.startswith(slug + "-")]
    extra = []
    roots = [CH.DATA / "archive", CH.DATA / "daily", CH.DATA / "instagram", CH.DATA / "youtube", CH.DATA / "pinterest"] + ([WORKSPACE] if WORKSPACE.is_dir() else [])
    for base in roots:
        for p in base.rglob("*.mp4"):
            if "/stories/" in str(p) or not pat.match(p.name):
                continue
            if any(re.match(rf"^{re.escape(s)}([-_.].*)?\.mp4$", p.name) for s in longer):
                continue
            extra.append(p)
    return sorted(set(files) | set(extra))


def human(n):
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--slug", action="append", help="only this film (repeatable)")
    ap.add_argument("--waive", action="append", default=[], choices=list(LOGS),
                    help="treat this platform as not required (owner skipped it on purpose)")
    ap.add_argument("--min-age-days", type=float, default=2.0)
    ap.add_argument("--paths", help="write the eligible paths (one per line) to this file")
    ap.add_argument("--no-remote", action="store_true", help="skip the 245 check (everything stays UNVERIFIED)")
    ap.add_argument("-v", "--verbose", action="store_true", help="list every file path")
    a = ap.parse_args()

    stories = ROOT / "stories"
    if not stories.is_dir():
        print(f"no stories folder at {stories}", file=sys.stderr)
        return 2
    all_slugs = sorted(p.name for p in stories.iterdir() if p.is_dir())
    slugs = [s for s in all_slugs if not a.slug or s in a.slug]
    logs = tokens_by_log()
    busy = running_jobs()
    main_channel = CH.is_main()
    remote = None if a.no_remote or not main_channel else remote_hashes()
    # hahakidstamil: all three platforms; another channel: the ones it posts to (none switched on = nothing is eligible)
    need = list(LOGS) if main_channel else [n for n in LOGS if settings.platform_state(n) == "on"]

    print(f"dry run, nothing is deleted. repo {ROOT}   {time.strftime('%F %T')}   whoami={os.environ.get('USER', '?')}")
    if busy:
        print("JOBS RUNNING (nothing is eligible while these run):")
        for ln in busy:
            print("   ", ln[:150])
    if not main_channel:
        print(f"backup check: each film against its movie-maker project; must be posted on: {', '.join(need) or '(no platform is on)'}")
    elif remote is None:
        print("245 NOT CHECKED (no ssh key or host down): every film below is UNVERIFIED, none is eligible. Run as root.")
    else:
        print(f"245 reachable: {len(remote)} film.mp4 hashes read")
    print()

    rows, eligible_paths, total_all = [], [], 0
    for slug in slugs:
        files = film_files(slug, all_slugs)
        size = sum(p.stat().st_size for p in files if p.exists())
        total_all += size
        if not files:
            continue
        film = stories / slug / "clips" / "film.mp4"
        why = []
        if slug in PROTECTED:
            why.append("PROTECTED: " + PROTECTED[slug])
        missing = [n for n in need if n not in a.waive and slug not in logs[n]]
        if not need:
            why.append("no platform is switched on")
        if missing:
            why.append("not logged on " + "/".join(missing))
        if not film.is_file():
            why.append("no clips/film.mp4 (cannot verify a copy)")
        else:
            age = (time.time() - film.stat().st_mtime) / 86400
            if age < a.min_age_days:
                why.append(f"film.mp4 only {age:.1f} days old")
            if not main_channel:
                src = project_copy(slug)
                if src is None:
                    why.append("the movie-maker project's film is gone: this is the only copy")
                elif sha256(film) != sha256(src):
                    why.append("the project's film differs: this is the only copy of the posted one")
            elif remote is None:
                why.append("UNVERIFIED on 245")
            elif slug not in remote:
                why.append("no <slug>.mp4 on 245")
            elif sha256(film) != remote[slug]:
                why.append("245 copy has a DIFFERENT sha256")
        if busy:
            why.append("jobs running")
        ok = not why
        rows.append((slug, ok, why, files, size))
        if ok:
            eligible_paths += [str(p) for p in files]

    w = max((len(r[0]) for r in rows), default=10)
    for slug, ok, why, files, size in rows:
        print(f"{'ELIGIBLE' if ok else 'keep    '}  {slug:<{w}}  {len(files):>3} mp4  {human(size):>9}  {'' if ok else '; '.join(why)}")
        if a.verbose:
            for p in files:
                print(f"            {p}  {human(p.stat().st_size)}")

    e = [r for r in rows if r[1]]
    e_size = sum(r[4] for r in e)
    print()
    print(f"{len(e)} of {len(rows)} films eligible: {sum(len(r[3]) for r in e)} files, {human(e_size)} would be freed "
          f"(all films' mp4s: {human(total_all)}).")
    print("Not covered by this script: mp4s in jobs/bench-*, jobs/fix-*, jobs/*test*, jobs/ltx-*, which belong to no film.")
    if a.paths:
        Path(a.paths).write_text("\n".join(eligible_paths) + ("\n" if eligible_paths else ""))
        print(f"eligible paths written to {a.paths} (this script still deleted nothing)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
