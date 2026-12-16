"""Benchmark the image-edit engines on the same tasks: Ideogram 4.6 Dev vs Qwen Image 2.1 (the keyframe model).

    .venv/bin/python tools/bench_edit.py [--only id,id] [--engines ideogram,qwen] [--no-pano]

Takes the GPU like the worker does (data/gpu.lock + llm-manager), waits while another render holds it, checks disk
and RAM before every job, and frees ComfyUI's memory at the end. Uses only models already on disk (it stops if
ComfyUI doesn't list one). Writes data/bench/edit-<time>/ with every input, output, timing and an index.html.
"""
from __future__ import annotations

import argparse
import html
import json
import sys
import time
from pathlib import Path

import httpx
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from moviemaker import config, panorama as pano, resources, workflows  # noqa: E402
from moviemaker.comfy import Comfy  # noqa: E402
from moviemaker.gpu import Manager, session  # noqa: E402
from moviemaker.keyframes import edit_prompt, ideogram_prompt  # noqa: E402

KITCHEN = ROOT / "projects/a-curious-grandmother-teaches-her-teenag/keyframes/s02_01-4ec53e54.png"
BDAY = ROOT / "projects/free-birthday-video/keyframes/s03-b5b35471.png"


def make_inputs(out: Path) -> dict[str, Path]:
    """Test pictures with planted faults (an extra hand, a duplicate face) plus the clean keyframes."""
    out.mkdir(parents=True, exist_ok=True)
    k = Image.open(KITCHEN).convert("RGB")
    from PIL import ImageFilter

    def soft(size, blur):
        m = Image.new("L", size, 0)
        ImageDraw.Draw(m).ellipse((blur, blur, size[0] - blur, size[1] - blur), fill=255)
        return m.filter(ImageFilter.GaussianBlur(blur / 2))
    extra = k.copy()
    fist = k.crop((505, 340, 595, 425))                     # the young man's fist...
    extra.paste(fist, (668, 118), soft(fist.size, 8))       # ...again, on his shoulder
    dup = k.copy()
    face = k.crop((0, 60, 112, 250))                        # the grandmother's face...
    dup.paste(face, (175, 70), soft(face.size, 10))         # ...again, in the window
    m = Image.new("L", k.size, 0)
    ImageDraw.Draw(m).rectangle((655, 105, 775, 220), fill=255)
    files = {"kitchen": out / "kitchen.png", "extra_hand": out / "extra_hand.png", "duplicate": out / "duplicate.png",
             "extra_hand_mask": out / "extra_hand_mask.png", "bday": out / "bday.png"}
    k.save(files["kitchen"])
    extra.save(files["extra_hand"])
    dup.save(files["duplicate"])
    m.save(files["extra_hand_mask"])
    hm = Image.new("L", k.size, 0)
    ImageDraw.Draw(hm).ellipse((450, 0, 660, 230), fill=255)          # the young man's head and neck
    files["head_mask"] = out / "head_mask.png"
    hm.save(files["head_mask"])
    Image.open(BDAY).convert("RGB").save(files["bday"])
    return files


# (id, input, kind, instruction, mask, extra)   kind: instruct | inpaint | zoom_in | zoom_out
TASKS = [
    ("extra_hand", "extra_hand", "instruct", "remove the extra hand on the young man's right shoulder", None, {}),
    ("extra_hand_mask", "extra_hand", "inpaint", "remove the extra hand on the young man's shoulder; only his grey "
     "hoodie and the black headphones there", "extra_hand_mask", {"erase": True}),
    ("duplicate", "duplicate", "instruct", "remove the second copy of the old woman's face in the window; the "
     "window shows only rain and palm trees", None, {}),
    ("head_turn", "kitchen", "instruct", "the young man turns his head to look at the old woman on the left", None, {}),
    ("head_turn_mask", "kitchen", "inpaint", "the young man turns his head to his right to look at the old woman on "
     "the left of the picture; we see more of his face", "head_mask", {"grow": 24}),
    ("expression", "kitchen", "instruct", "the old woman laughs warmly, mouth open, eyes crinkled", None, {}),
    ("hand_place", "bday", "instruct", "the man rests his right hand flat on his stomach instead of giving a "
     "thumbs-up", None, {}),
    ("stomach", "bday", "instruct", "the man pulls his stomach in: a flat, toned belly under the t-shirt", None, {}),
    ("surprise", "bday", "instruct", "the man looks surprised: eyebrows raised, both eyes open, mouth open in an O",
     None, {}),
    ("face_focus", "kitchen", "zoom_in", "", None, {"box": [0.55, 0.0, 0.3, 0.3], "strength": 0.55}),
    ("zoom_out", "kitchen", "zoom_out", "", None, {"zoom": 1.4}),
]


def guard(s: dict) -> None:
    while True:
        msg = resources.problems(s)
        if not msg:
            return
        print("  waiting:", "; ".join(msg), flush=True)
        time.sleep(30)


def up(c: Comfy) -> None:
    """Wait while ComfyUI is down or restarting."""
    while not c.alive():
        print("  waiting: ComfyUI does not answer (restarting?)", flush=True)
        time.sleep(30)


def idle(c: Comfy) -> None:
    """Wait while someone else's job is in ComfyUI (one heavy job at a time)."""
    while True:
        up(c)
        try:
            q = c.http.get("/queue", timeout=30).json()
        except Exception:  # noqa: BLE001
            continue
        if not q.get("queue_running") and not q.get("queue_pending"):
            return
        print("  waiting: ComfyUI is busy with another job", flush=True)
        time.sleep(60)


def run_graph(c: Comfy, graph: dict, save: str, out: Path, label: str, cap: str | None = None) -> tuple[float, str]:
    for attempt in range(3):          # a ComfyUI restart in the middle: wait for it and try again
        try:
            return _run_graph(c, graph, save, out, label, cap)
        except (ConnectionError, OSError, httpx.HTTPError) as e:
            print(f"  ComfyUI went away ({e}); retrying", flush=True)
            c._object_info = None
            up(c)
    return _run_graph(c, graph, save, out, label, cap)


def _run_graph(c: Comfy, graph: dict, save: str, out: Path, label: str, cap: str | None = None) -> tuple[float, str]:
    up(c)
    while True:
        probs = workflows.missing_models(graph, c.object_info(refresh=True))
        if not probs:
            break
        print(f"  waiting: {label}: {probs[:2]} (restart ComfyUI so it loads the Ideogram 4.6 nodes)", flush=True)
        time.sleep(120)
    idle(c)
    t = time.time()
    entry = c.run(graph, None, timeout=1800, label=label)
    dt = time.time() - t
    files = c.outputs(entry, save)
    c.download(files[0], out)
    caption = ""
    if cap:
        v = entry.get("outputs", {}).get(str(cap), {}).get("text")
        caption = v[0] if isinstance(v, list) and v else (v or "")
    return dt, caption


def ideogram(c: Comfy, em: dict, kind: str, src: Path, text: str, mask: Path | None, extra: dict, out: Path,
             sub: str, seed: int = 7, graph_kind: str = "") -> tuple[float, str]:
    size = Image.open(src).size
    item = {"kind": kind, "prompt": text}
    g, save, cap = workflows.ideogram_edit(
        models=em, kind=graph_kind or {"panorama": "inpaint", "seam": "inpaint"}.get(kind, kind),
        source=c.upload_image(src, sub), mask=c.upload_image(mask, sub) if mask else None, refs=[],
        prompt=ideogram_prompt(item), src_size=size, seed=seed, prefix=f"{sub}/ideo", steps=int(em["steps"]),
        magic=bool(em.get("magic_prompt", True)), strength=float(extra.get("strength", 1.0)),
        grow=int(extra.get("grow", 16)), feather=int(extra.get("feather", 12)), zoom=float(extra.get("zoom", 1.3)),
        box=extra.get("box"), snapback=extra.get("snapback", True))
    return run_graph(c, g, save, out, f"ideogram {out.stem}", cap)


def qwen(c: Comfy, s: dict, kind: str, src: Path, text: str, mask: Path | None, extra: dict, out: Path,
         sub: str, tmp: Path, seed: int = 7) -> tuple[float, str]:
    size = Image.open(src).size
    r = s["render"]
    if kind == "instruct":        # what the app does for Qwen: the whole picture at strength 0.85
        mask = tmp / "whole.png"
        Image.new("L", size, 255).save(mask)
        e = {"kind": "inpaint", "prompt": text, "whole": True, "strength": 0.85}
    elif kind in ("panorama", "seam"):
        e = {"kind": "inpaint", "prompt": ideogram_prompt({"kind": kind, "prompt": text}), "strength": 1.0}
    else:
        e = {"kind": kind, "prompt": text, "strength": extra.get("strength", 0.9), "erase": extra.get("erase", False),
             "zoom": extra.get("zoom", 1.3), "box": extra.get("box")}
    models = dict(s["models"]["keyframe"], loras=[])          # no content LoRAs in the benchmark
    g, save = workflows.qwen_edit(
        models=models, kind=e["kind"], source=c.upload_image(src, sub), mask=c.upload_image(mask, sub) if mask else None,
        refs=[], prompt=e["prompt"] if kind in ("panorama", "seam") else edit_prompt(e), negative=r["qwen_negative"],
        src_size=size, steps=30, cfg=4.0, sampler="euler", scheduler="simple", seed=seed, ref_resolution=1024,
        strength=float(e.get("strength", 0.85)), grow=int(extra.get("grow", 16)), feather=int(extra.get("feather", 12)),
        zoom=float(e.get("zoom", 1.3)), prefix=f"{sub}/qwen", erase=bool(e.get("erase")), box=e.get("box"))
    return run_graph(c, g, save, out, f"qwen {out.stem}")


def panorama_run(c, s, em, engine, src: Path, outdir: Path, sub: str, results: list) -> None:
    fov = 65.0
    t0 = time.time()
    canvas, mask = pano.place(src, fov, 2048)
    cp, mp = outdir / f"pano_{engine}_canvas.png", outdir / f"pano_{engine}_mask.png"
    canvas.save(cp)
    mask.save(mp)
    raw = outdir / f"pano_{engine}_raw.png"
    note = "a small Kerala kitchen with green walls, steel shelves, a window with rain"
    fn = ideogram if engine == "ideogram" else qwen
    kw = {"tmp": outdir} if engine == "qwen" else {}
    fn(c, em if engine == "ideogram" else s, "panorama", cp, note, mp, {"grow": 8, "feather": 8}, raw, sub, **kw)
    rolled = pano.roll(Image.open(raw).convert("RGB").resize((2048, 1024)))
    rp, sp = outdir / f"pano_{engine}_rolled.png", outdir / f"pano_{engine}_seam.png"
    rolled.save(rp)
    pano.seam_mask(2048).save(sp)
    joined = outdir / f"pano_{engine}_joined.png"
    fn(c, em if engine == "ideogram" else s, "seam", rp, "", sp, {"grow": 8, "feather": 8}, joined, sub, **kw)
    final = outdir / f"pano_{engine}.png"
    pano.roll(Image.open(joined).convert("RGB").resize((2048, 1024)), -0.5).save(final)
    dt = time.time() - t0
    views = []
    for yaw, pitch, fv in ((0, 0, 65), (-70, 0, 65), (90, 0, 65), (180, 0, 65), (0, 30, 80)):
        v = outdir / f"pano_{engine}_view_{yaw}_{pitch}.png"
        pano.view(final, yaw, pitch, fv, Image.open(src).size, keyframe=src, keyframe_fov=fov).save(v)
        views.append(v)
    ref = outdir / f"pano_{engine}_view_90_0_sharp.png"
    if engine == "ideogram":
        t = ideogram(c, em, "refine", views[2], "", None, {"strength": 0.45}, ref, sub)[0]
    else:
        t = qwen(c, s, "zoom_in", views[2], "", None, {"strength": 0.45, "zoom": 1.0}, ref, sub, outdir)[0]
    results.append({"id": f"panorama_{engine}", "engine": engine, "seconds": round(dt, 1), "files": [final.name]
                    + [v.name for v in views] + [ref.name], "refine_seconds": round(t, 1)})


def page(outdir: Path, results: list, inputs: dict) -> None:
    rows = []
    by = {}
    for r in results:
        by.setdefault(r["id"].rsplit("_", 1)[0] if r["id"].startswith("panorama") else r["id"], []).append(r)
    for tid, rs in by.items():
        task = next((t for t in TASKS if t[0] == tid), None)
        head = f"<h3>{html.escape(tid)}</h3>"
        if task:
            head += f"<p><b>{task[2]}</b> — {html.escape(task[3] or json.dumps(task[5]))}</p>"
            head += f'<figure><img src="{inputs[task[1]].name}"><figcaption>input</figcaption></figure>'
        cells = "".join(
            "".join(f'<figure><img src="{f}"><figcaption>{r["engine"]} · {r["seconds"]} s</figcaption></figure>'
                    for f in r["files"]) + (f'<details><summary>caption</summary><pre>{html.escape(r.get("caption", ""))}</pre></details>'
                                            if r.get("caption") else "") for r in rs)
        rows.append(f"<section>{head}<div>{cells}</div></section>")
    (outdir / "index.html").write_text(
        "<!doctype html><meta charset=utf-8><title>edit benchmark</title><style>body{font:14px sans-serif;"
        "background:#111;color:#ddd}figure{display:inline-block;margin:4px;vertical-align:top}img{max-width:420px;"
        "max-height:420px}pre{white-space:pre-wrap;max-width:900px}</style>" + "".join(rows))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    ap.add_argument("--engines", default="ideogram,qwen")
    ap.add_argument("--no-pano", action="store_true")
    ap.add_argument("--also-lock", default="", help="another tool's GPU lock file to hold too (opened read-only)")
    a = ap.parse_args()
    s = config.load()
    em = dict(config.default_edit_models(), **(s["models"].get("edit") or {}))
    outdir = ROOT / "data" / "bench" / time.strftime("edit-%Y%m%d-%H%M")
    inputs = make_inputs(outdir)
    only = set(filter(None, a.only.split(",")))
    engines = a.engines.split(",")
    results = []
    sub = "moviemaker/bench"
    c = Comfy(s["connections"]["comfy_url"])
    import contextlib
    import fcntl
    import os
    extra = contextlib.ExitStack()
    if a.also_lock:
        fd = os.open(a.also_lock, os.O_RDONLY)         # never O_TRUNC: the path may be a real file
        extra.callback(os.close, fd)
        print(f"waiting for {a.also_lock} …", flush=True)
        fcntl.flock(fd, fcntl.LOCK_EX)
        extra.callback(fcntl.flock, fd, fcntl.LOCK_UN)
    with extra, session(s["connections"]["gpu_lock_file"], Manager(s["connections"]["llm_manager_url"]),
                        lambda m: print(m, flush=True)):
        try:
            for eng in engines:          # one engine at a time: fewer model swaps
                for tid, inp, kind, text, mask, extra in TASKS:
                    if only and tid not in only:
                        continue
                    guard(s)
                    out = outdir / f"{tid}_{eng}.png"
                    print(f"{tid} · {eng} …", flush=True)
                    try:
                        for attempt in range(3):
                            try:
                                up(c)
                                if eng == "ideogram":
                                    dt, cap = ideogram(c, em, kind, inputs[inp], text,
                                                       inputs.get(mask) if mask else None, extra, out, sub)
                                else:
                                    dt, cap = qwen(c, s, kind, inputs[inp], text, inputs.get(mask) if mask else None,
                                                   extra, out, sub, outdir)
                                break
                            except (httpx.HTTPError, OSError) as e:
                                if attempt == 2:
                                    raise
                                print(f"  ComfyUI went away ({e}); retrying the task", flush=True)
                                c._object_info = None
                        results.append({"id": tid, "engine": eng, "seconds": round(dt, 1), "files": [out.name],
                                        "caption": cap})
                        print(f"   {dt:.1f} s", flush=True)
                    except Exception as e:  # noqa: BLE001
                        results.append({"id": tid, "engine": eng, "seconds": -1, "files": [], "error": str(e)[:500]})
                        print("   failed:", e, flush=True)
                    (outdir / "results.json").write_text(json.dumps(results, indent=1))
                    page(outdir, results, inputs)
            if not a.no_pano and (not only or "panorama" in only):
                for eng in engines:
                    guard(s)
                    print(f"panorama · {eng} …", flush=True)
                    try:
                        up(c)
                        panorama_run(c, s, em, eng, inputs["kitchen"], outdir, sub, results)
                    except Exception as e:  # noqa: BLE001
                        results.append({"id": f"panorama_{eng}", "engine": eng, "seconds": -1, "files": [],
                                        "error": str(e)[:500]})
                        print("   failed:", e, flush=True)
                    (outdir / "results.json").write_text(json.dumps(results, indent=1))
                    page(outdir, results, inputs)
        finally:
            try:
                c.http.post("/free", json={"unload_models": True, "free_memory": True}, timeout=30)
            except Exception:  # noqa: BLE001
                pass
    print("done:", outdir, flush=True)


if __name__ == "__main__":
    main()
