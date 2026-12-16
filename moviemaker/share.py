"""The review page that friends can open: a list of shared films, pictures and texts (data/share/).

`add` makes a small web copy and puts it on the list; server/share_site.py serves the page, the list and the listed files,
so what is on the list is on the page at once. page.json holds the public address (the owner's tunnel to that site, port 8621).

  python -m moviemaker.share                                       what is on the page
  python -m moviemaker.share add <file> "<title>" "<group>"        a file that is not a project's film
  python -m moviemaker.share remove <id>

items.json is public (the page reads it); state.json is ours: which project and file an item came from."""
from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import config

_lock = threading.RLock()
FILM, PICTURE, TEXT = {".mp4", ".mov", ".webm", ".mkv"}, {".png", ".jpg", ".jpeg", ".webp"}, {".md", ".txt"}


def folder() -> Path:
    return config.DATA / "share"


def _read(name: str, default):
    f = folder() / name
    return json.loads(f.read_text(encoding="utf-8")) if f.is_file() else default


def _write(name: str, value) -> None:
    folder().mkdir(parents=True, exist_ok=True)
    text = ("[\n" + ",\n".join(json.dumps(x, ensure_ascii=False) for x in value) + "\n]\n" if isinstance(value, list)
            else json.dumps(value, ensure_ascii=False, indent=1))
    tmp = folder() / (name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(folder() / name)


def items() -> list[dict]:
    return _read("items.json", [])


def _run(*cmd: str) -> str:
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError((r.stderr or "ffmpeg failed").strip()[-300:])
    return r.stdout


def _convert(src: Path, stem: str) -> dict:
    """A copy the page can play, without the original's metadata. Every version has its own file name."""
    root, ext = folder(), src.suffix.lower()
    (root / "media").mkdir(parents=True, exist_ok=True)
    if ext in FILM:
        out, poster = f"media/{stem}.mp4", f"media/{stem}.jpg"
        _run("ffmpeg", "-v", "error", "-y", "-i", str(src), "-map", "0:v:0", "-map", "0:a:0?", "-map_metadata", "-1",
             "-vf", "scale='if(gt(iw,ih),min(1280,iw),-2)':'if(gt(iw,ih),-2,min(1280,ih))'", "-c:v", "libx264", "-crf", "23",
             "-preset", "slow", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(root / out))
        p = json.loads(_run("ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                            "stream=width,height:format=duration", "-of", "json", str(root / out)))
        sec = float(p["format"]["duration"])
        _run("ffmpeg", "-v", "error", "-y", "-ss", f"{sec * 0.9:.2f}", "-i", str(root / out), "-frames:v", "1",
             "-vf", "scale=540:-2", "-q:v", "4", str(root / poster))
        return {"kind": "film", "src": out, "poster": poster, "w": p["streams"][0]["width"],
                "h": p["streams"][0]["height"], "sec": round(sec, 1)}
    if ext in PICTURE:
        out = f"media/{stem}.jpg"
        _run("ffmpeg", "-v", "error", "-y", "-i", str(src), "-map_metadata", "-1", "-vf", "scale='min(1600,iw)':-2",
             "-q:v", "3", str(root / out))
        return {"kind": "picture", "src": out, "poster": out}
    if ext in TEXT:
        out = f"media/{stem}.txt"
        (root / out).write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
        return {"kind": "text", "src": out}
    raise ValueError(f"cannot share {ext or 'this file'}: give a film, a picture, or a .md/.txt text")


def add(src: Path, title: str, group: str, status: str = "Draft", project: str = "") -> dict:
    """Put a file on the list, or a new version of it when the project or the title is already there."""
    with _lock:
        lst, st = items(), _read("state.json", {})
        iid = next((i for i, s in st.items() if project and s.get("project") == project), "") or \
            (re.sub(r"[^a-z0-9]+", "-", (project or title).lower()).strip("-")[:60] or "item")
        old = next((x for x in lst if x["id"] == iid), None)
        prev = st.get(iid, {})
        mtime = src.stat().st_mtime
        if old and prev.get("file") == str(src) and prev.get("mtime") == mtime:
            new = {**old, "title": title, "group": group, "status": status}       # same film: no new copy
        else:
            v = int(prev.get("v") or (old or {}).get("v") or 0) + 1
            new = {"id": iid, "title": title, "group": group, "status": status, "v": v, "date": time.strftime("%Y-%m-%d"),
                   **_convert(src, f"{iid}-v{v}")}
        _write("items.json", [new if x["id"] == iid else x for x in lst] if old else lst + [new])
        st[iid] = {**prev, "project": project, "file": str(src), "mtime": mtime, "v": new["v"]}
        _write("state.json", st)
        return new


def remove(iid: str) -> None:
    """Take an item off the page. Its files stay in data/share/media but are no longer served."""
    with _lock:
        _write("items.json", [x for x in items() if x["id"] != iid])


def set_url(url: str) -> None:
    """The public address of the page (the owner's tunnel), shown in the Share window. Empty removes it."""
    url = url.strip()
    if url and not re.fullmatch(r"https?://[^\s\"'<>]+", url):
        raise ValueError("the link must start with http:// or https://")
    with _lock:
        _write("page.json", {"url": url})


def files() -> set[str]:
    """The only files the public page may serve."""
    return {x[k] for x in items() for k in ("src", "poster") if x.get(k)}


def overview() -> dict:
    """The list for the dashboard. `file` is the film that is on the page (the project may have a newer one)."""
    with _lock:
        st = _read("state.json", {})
        out = [{**x, "project": st.get(x["id"], {}).get("project", ""), "file": Path(st.get(x["id"], {}).get("file", "")).name}
               for x in items()]
        return {"url": _read("page.json", {}).get("url", ""), "items": out}


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["add"] and len(a) == 4:
        add(Path(a[1]).resolve(), a[2], a[3])
    elif a[:1] == ["remove"] and len(a) == 2:
        remove(a[1])
    elif a:
        sys.exit(__doc__)
    print(json.dumps(overview(), indent=1, ensure_ascii=False))
