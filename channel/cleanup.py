"""Free disk: published films' mp4s (the owner's standing rule, runbook E) plus old encodes. Deletes ONLY exact paths from the latest scan,
and only when the owner confirms in the dashboard by typing the number of files. Platforms' own copies (YouTube, Instagram) are never touched."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import paths

ROW = re.compile(r"^(ELIGIBLE|keep)\s+(\S+)\s+(\d+) mp4\s+([\d.]+) (B|KB|MB|GB)\s*(.*)$")
UNIT = {"B": 1, "KB": 1024, "MB": 1024**2, "GB": 1024**3}


def _scan_file():
    return paths.CLEANUP / "scan.json"


def _size(p: Path) -> int:
    try:
        return p.stat().st_size
    except OSError:
        return 0


def scan() -> dict:
    paths.CLEANUP.mkdir(parents=True, exist_ok=True)
    tmp = paths.CLEANUP / "eligible.txt"
    r = subprocess.run([sys.executable, str(paths.CODE / "jobs" / "cleanup" / "dry_run_mp4.py"), "--paths", str(tmp)],
                       capture_output=True, text=True, timeout=600, cwd=str(paths.DATA), env=paths.env())
    films: dict[str, dict] = {}
    for ln in r.stdout.splitlines():
        m = ROW.match(ln.strip())
        if m:
            films[m.group(2)] = {"slug": m.group(2), "eligible": m.group(1) == "ELIGIBLE", "files": int(m.group(3)),
                                 "bytes": int(float(m.group(4)) * UNIT[m.group(5)]), "reason": m.group(6).strip(), "paths": []}
    elig = [Path(x) for x in tmp.read_text().splitlines() if x.strip()] if tmp.is_file() else []
    for p in elig:
        slug = next((s for s in sorted(films, key=len, reverse=True) if f"/stories/{s}/" in str(p) or p.name.startswith(s)), None)
        if slug:
            films[slug]["paths"].append({"path": str(p), "bytes": _size(p)})
    extras = []
    cutoff = time.time() - 7 * 86400
    if paths.INSTAGRAM.is_dir():
        for d in paths.INSTAGRAM.glob("enc.*"):
            if d.is_dir() and d.stat().st_mtime < cutoff:
                for f in d.rglob("*"):
                    if f.is_file():
                        extras.append({"path": str(f), "bytes": _size(f), "why": f"encode folder {d.name}, older than 7 days"})
    snap = {"when": time.strftime("%F %T"), "films": sorted(films.values(), key=lambda f: (not f["eligible"], f["slug"])), "extras": extras,
            "eligible_bytes": sum(x["bytes"] for f in films.values() if f["eligible"] for x in f["paths"]),
            "extra_bytes": sum(e["bytes"] for e in extras), "free_gb": round(shutil.disk_usage("/").free / 1e9, 1)}
    _scan_file().write_text(json.dumps(snap, indent=1, ensure_ascii=False), encoding="utf-8")
    return snap


def last_scan() -> dict:
    try:
        return json.loads(_scan_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def delete(selected: list[str], confirm: str) -> dict:
    """Delete exactly `selected` (each must be in the latest scan and, for films, still eligible after a fresh scan)."""
    if len(selected) == 0:
        raise ValueError("nothing selected")
    if confirm != f"DELETE {len(selected)} files":
        raise ValueError(f'type exactly "DELETE {len(selected)} files" to confirm')
    if any(any(c in p for c in "*?[") for p in selected):
        raise ValueError("globs are not allowed")
    before = shutil.disk_usage("/").free
    fresh = scan()                                          # re-check eligibility now, not from an old screen
    allowed = {x["path"] for f in fresh["films"] if f["eligible"] for x in f["paths"]} | {e["path"] for e in fresh["extras"]}
    gone = [p for p in selected if p not in allowed and not Path(p).exists()]      # already deleted (a post cleaned it up, or an earlier click)
    bad = [p for p in selected if p not in allowed and p not in gone]
    if bad:
        raise ValueError(f"{len(bad)} file(s) are no longer eligible (for example a film that is not fully posted yet): {Path(bad[0]).name}. "
                         "Press Scan now, tick again and retry. Nothing was deleted.")
    done, freed = [], 0
    for p in selected:
        f = Path(p)
        if p in allowed and f.is_file():
            freed += _size(f)
            f.unlink()
            done.append(p)
    slugs = sorted({f["slug"] for f in fresh["films"] if any(x["path"] in done for x in f["paths"])})
    after = shutil.disk_usage("/").free
    note = (f"- {time.strftime('%F %H:%M')} (dashboard cleanup, owner confirmed in the Channel tab): deleted {len(done)} files "
            f"({', '.join(slugs) or 'old encodes'}), freed {freed / 1e6:.0f} MB; free {before / 1e9:.1f} -> {after / 1e9:.1f} GB\n")
    with open(paths.HANDOFF if paths.is_main() else paths.DATA / "notes.md", "a", encoding="utf-8") as fh:
        fh.write(note)
    gone_set = set(done) | set(gone)                        # keep the saved scan in step without another 20 s scan
    for f in fresh["films"]:
        f["paths"] = [x for x in f["paths"] if x["path"] not in gone_set]
        f["bytes"] = sum(x["bytes"] for x in f["paths"]) if f["paths"] else 0
    fresh["extras"] = [e for e in fresh["extras"] if e["path"] not in gone_set]
    fresh["eligible_bytes"] = sum(x["bytes"] for f in fresh["films"] if f["eligible"] for x in f["paths"])
    fresh["extra_bytes"] = sum(e["bytes"] for e in fresh["extras"])
    try:
        paths.CLEANUP.mkdir(parents=True, exist_ok=True)
        _scan_file().write_text(json.dumps(fresh, indent=1, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return {"deleted": len(done), "already_gone": len(gone), "freed_mb": round(freed / 1e6), "free_gb": round(after / 1e9, 1)}
