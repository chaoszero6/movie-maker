"""Does the panorama continue a person the keyframe cuts off? Compares, on one keyframe:
  A: the panorama inpaint as the app does it (prompt asks to continue cut-off people);
  B: first widen the picture in its own perspective (Ideogram inpaints a border around it, where a cut-off body is
     continued at its normal size), then paint the panorama around the wider picture.

    .venv/bin/python tools/pano_body_test.py KEYFRAME [--fov 65] [--also-lock PATH]
Holds data/gpu.lock like the worker; writes data/bench/pano-body-<time>/.
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import math
import os
import sys
import time
from pathlib import Path

from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from bench_edit import guard, ideogram, up  # noqa: E402
from moviemaker import config, panorama as pano  # noqa: E402
from moviemaker.comfy import Comfy  # noqa: E402
from moviemaker.gpu import Manager, session  # noqa: E402


NOTE = ("Continue the cut-off people's own bodies, arms and legs beyond the edges. The border shows only the place "
        "around them: no other people, no second copy of anyone, no new faces.")


def widen(src: Path, factor: float, out: Path, margin: int = 16) -> tuple[Path, Path]:
    """The picture shrunk into the middle of a same-size canvas (the same lens, `factor` times wider), and a mask
    of the border to paint (overlapping the picture's edge by `margin` px)."""
    im = Image.open(src).convert("RGB")
    W, H = im.size
    w, h = round(W / factor), round(H / factor)
    x, y = (W - w) // 2, (H - h) // 2
    canvas = Image.new("RGB", (W, H), (128, 128, 128))
    canvas.paste(im.resize((w, h), Image.LANCZOS), (x, y))
    mask = Image.new("L", (W, H), 255)
    mask.paste(0, (x + margin, y + margin, x + w - margin, y + h - margin))
    cp, mp = out / "wide_canvas.png", out / "wide_mask.png"
    canvas.save(cp)
    mask.save(mp)
    return cp, mp


def panorama(c, em, src: Path, fov: float, out: Path, tag: str, sub: str) -> Path:
    canvas, mask = pano.place(src, fov, 2048)
    cp, mp = out / f"{tag}_canvas.png", out / f"{tag}_mask.png"
    canvas.save(cp)
    mask.save(mp)
    raw = out / f"{tag}_raw.png"
    ideogram(c, em, "panorama", cp, "", mp, {"grow": 8, "feather": 8}, raw, sub)
    rolled = pano.roll(Image.open(raw).convert("RGB").resize((2048, 1024)))
    rp, sp = out / f"{tag}_rolled.png", out / f"{tag}_seam.png"
    rolled.save(rp)
    pano.seam_mask(2048).save(sp)
    joined = out / f"{tag}_joined.png"
    ideogram(c, em, "seam", rp, "", sp, {"grow": 8, "feather": 8}, joined, sub)
    final = out / f"{tag}.png"
    pano.roll(Image.open(joined).convert("RGB").resize((2048, 1024)), -0.5).save(final)
    return final


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("keyframe")
    ap.add_argument("--fov", type=float, default=65.0, help="lens across the longer side, as the editor asks")
    ap.add_argument("--factor", type=float, default=1.8)
    ap.add_argument("--also-lock", default="")
    ap.add_argument("--skip-a", action="store_true")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    src = Path(a.keyframe)
    s = config.load()
    em = dict(config.default_edit_models(), **(s["models"].get("edit") or {}))
    out = Path(a.out) if a.out else ROOT / "data" / "bench" / time.strftime("pano-body-%Y%m%d-%H%M")
    out.mkdir(parents=True, exist_ok=True)
    W, H = Image.open(src).size
    hf = pano.hfov(W, H, a.fov)
    sub = "moviemaker/bench"
    c = Comfy(s["connections"]["comfy_url"])
    extra = contextlib.ExitStack()
    if a.also_lock:
        fd = os.open(a.also_lock, os.O_RDONLY)
        extra.callback(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        extra.callback(fcntl.flock, fd, fcntl.LOCK_UN)
    with extra, session(s["connections"]["gpu_lock_file"], Manager(s["connections"]["llm_manager_url"]),
                        lambda m: print(m, flush=True)):
        try:
            up(c)
            guard(s)
            t = time.time()
            pa = out / "A.png"
            if not a.skip_a:
                pa = panorama(c, em, src, hf, out, "A", sub)
                print(f"A: {time.time() - t:.0f} s", flush=True)
            guard(s)
            t = time.time()
            cp, mp = widen(src, a.factor, out)
            wide = out / "wide.png"
            ideogram(c, em, "zoom_out", cp, NOTE, mp, {"grow": 8, "feather": 12}, wide, sub, graph_kind="inpaint")
            wide_fov = math.degrees(2 * math.atan(a.factor * math.tan(math.radians(hf) / 2)))
            pb = panorama(c, em, wide, wide_fov, out, "B", sub)
            print(f"B: {time.time() - t:.0f} s (wide fov {wide_fov:.0f}°)", flush=True)
        finally:
            with contextlib.suppress(Exception):
                c.http.post("/free", json={"unload_models": True, "free_memory": True}, timeout=30)
    for tag, p in (("A", pa), ("B", pb)) if pa.is_file() else (("B", pb),):
        for yaw, pitch, fv in ((0, 0, hf), (-12, -11, hf), (0, -30, hf * 1.4), (0, 0, hf * 2)):
            pano.view(p, yaw, pitch, fv, (W, H), keyframe=src, keyframe_fov=hf).save(
                out / f"{tag}_view_{yaw}_{pitch}_{fv:.0f}.png")
    print("done:", out, flush=True)


if __name__ == "__main__":
    main()
