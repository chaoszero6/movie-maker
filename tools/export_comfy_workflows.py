"""Export the app's Ideogram 4.6 edit graphs (moviemaker/workflows.py) as ComfyUI *UI* workflows, so they can be
opened, changed and tested on the ComfyUI canvas (R&D). The files are written to ComfyUI's user workflow folder as
`moviemaker_ideogram_<kind>.json`; an existing file is never overwritten unless --force.

    .venv/bin/python tools/export_comfy_workflows.py [--dir /opt/comfyui/user/default/workflows] [--force]

The API graph the app queues is converted with the node definitions of the running ComfyUI (/object_info):
widgets keep their order, dynamic image inputs (images.imageN) become the node's autogrow slots, seeds get
"fixed" so a run repeats. Nothing is queued."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import httpx
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from moviemaker import config, panorama as pano, workflows  # noqa: E402
from moviemaker.keyframes import ideogram_prompt  # noqa: E402

WIDGET_TYPES = {"INT", "FLOAT", "STRING", "BOOLEAN", "COMBO"}
COLORS = {"UNETLoader": "#223", "CLIPLoader": "#223", "VAELoader": "#223", "Ideogram46MagicPrompt": "#322",
          "ReferenceMultiLatent": "#322", "Ideogram46Snapback": "#232", "SaveImage": "#233", "LoadImage": "#353"}


def is_widget(spec) -> bool:
    t = spec[0]
    return isinstance(t, list) or t in WIDGET_TYPES or t == "COMFY_DYNAMICCOMBO_V3"


def convert(api: dict, info: dict, title: str) -> dict:
    ids = list(api)
    # column = longest chain of links before the node
    depth: dict[str, int] = {}

    def d(n):
        if n in depth:
            return depth[n]
        ups = [v[0] for v in api[n]["inputs"].values() if isinstance(v, list) and len(v) == 2 and v[0] in api]
        depth[n] = 1 + max([d(u) for u in ups], default=-1)
        return depth[n]

    for n in ids:
        d(n)
    rows: dict[int, int] = {}
    links, nodes, outs_links = [], {}, {}
    link_id = 0
    order = sorted(ids, key=lambda n: (depth[n], int(n)))
    for k, nid in enumerate(order):
        a = api[nid]
        ct = a["class_type"]
        spec = info[ct]
        inputs_def = {**spec["input"].get("required", {}), **spec["input"].get("optional", {})}
        names = list(spec["input_order"].get("required", [])) + list(spec["input_order"].get("optional", []))
        ins, widgets, named = [], [], {}
        vals = a["inputs"]
        dyn = {key: v for key, v in vals.items() if "." in key}
        for name in names:
            sp = inputs_def[name]
            t = sp[0]
            if t == "COMFY_AUTOGROW_V3":
                prefix = name
                used = sorted((k_ for k_ in dyn if k_.startswith(prefix + ".")),
                              key=lambda s: int(''.join(c for c in s.split(".")[1] if c.isdigit()) or 0))
                for key in used:
                    ins.append({"name": key, "shape": 7, "type": "IMAGE", "link": None, "_v": dyn[key]})
                tmpl_names = (sp[1].get("template") or {}).get("names")
                if tmpl_names:             # one spare empty slot, like the canvas shows
                    spare = next((n_ for n_ in (f"{prefix}.{x}" for x in tmpl_names) if n_ not in used), None)
                    if spare:
                        ins.append({"name": spare, "shape": 7, "type": "IMAGE", "link": None})
                ins.append({"name": name, "type": "COMFY_AUTOGROW_V3", "link": None})
                continue
            v = vals.get(name)
            linked = isinstance(v, list) and len(v) == 2 and str(v[0]) in api
            if t == "COMFY_DYNAMICCOMBO_V3":
                widgets.append(v)
                named[name] = v
                continue
            if is_widget(sp):
                e = {"name": name, "type": t if isinstance(t, str) else "COMBO", "widget": {"name": name},
                     "link": None, "_v": v if linked else None}
                force = bool((sp[1] if len(sp) > 1 else {}).get("forceInput"))
                if linked:
                    ins.append(e)
                    if not force:
                        widgets.append(None)
                elif force:               # socket only, no widget value (the magic prompt's width / height)
                    continue
                else:
                    widgets.append(v if v is not None else (sp[1].get("default") if len(sp) > 1 else None))
                named[name] = v
                if len(sp) > 1 and sp[1].get("control_after_generate"):
                    widgets.append("fixed")
                continue
            if name in vals:
                ins.append({"name": name, "type": t, "link": None, "_v": v})
            elif sp and len(sp) > 1 and sp[1].get("shape") != 7 and name in spec["input"].get("required", {}):
                ins.append({"name": name, "type": t, "link": None})
        node = {"id": int(nid), "type": ct, "pos": [60 + depth[nid] * 420, 60 + rows.setdefault(depth[nid], 0)],
                "size": [380, 120 + 26 * len(widgets)], "flags": {}, "order": k, "mode": 0, "inputs": ins,
                "outputs": [{"name": n, "type": t, "links": [], "slot_index": i}
                            for i, (n, t) in enumerate(zip(spec["output_name"], spec["output"]))],
                "properties": {"Node name for S&R": ct}, "widgets_values": widgets}
        if a.get("_meta", {}).get("title") not in (None, "", ct):
            node["title"] = a["_meta"]["title"]
        if ct in COLORS:
            node["color"], node["bgcolor"] = COLORS[ct], {"#223": "#335", "#322": "#533", "#232": "#353",
                                                          "#233": "#355", "#353": "#575"}[COLORS[ct]]
        rows[depth[nid]] += node["size"][1] + 70
        nodes[nid] = node
    # links
    for nid, node in nodes.items():
        for slot, e in enumerate(node["inputs"]):
            v = e.pop("_v", None)
            if isinstance(v, list) and len(v) == 2 and str(v[0]) in api:
                src, so = str(v[0]), int(v[1])
                link_id += 1
                links.append([link_id, int(src), so, int(nid), slot, nodes[src]["outputs"][so]["type"]])
                e["link"] = link_id
                nodes[src]["outputs"][so]["links"].append(link_id)
    for n in nodes.values():
        for o in n["outputs"]:
            if not o["links"]:
                o["links"] = None
    return {"id": title, "revision": 0, "last_node_id": max(int(i) for i in ids), "last_link_id": link_id,
            "nodes": [nodes[i] for i in sorted(nodes, key=int)], "links": links, "groups": [], "config": {},
            "extra": {"frontendVersion": "1.61.17"}, "version": 0.4}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="/opt/comfyui/user/default/workflows")
    ap.add_argument("--comfy", default="http://127.0.0.1:8188")
    ap.add_argument("--input", default="/opt/comfyui/input")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    em = config.default_edit_models()
    info = httpx.get(a.comfy + "/object_info", timeout=60).json()
    inp = Path(a.input)
    src = "studio_portrait_young.png"
    mask = "studio_portrait_mask.png"
    for f in (src, mask):
        if not (inp / f).exists():
            sys.exit(f"missing example picture {inp / f}")
    size = Image.open(inp / src).size
    # panorama example inputs (new files; never overwrites)
    canvas, pmask = pano.place(inp / src, 65.0, 2048)
    for fn, im in (("moviemaker_pano_canvas.png", canvas), ("moviemaker_pano_mask.png", pmask)):
        if not (inp / fn).exists():
            im.save(inp / fn)
    jobs = {
        "instruct": dict(kind="instruct", source=src, mask=None, src_size=size,
                         prompt=ideogram_prompt({"kind": "instruct", "prompt": "Make her smile softly"})),
        "inpaint": dict(kind="inpaint", source=src, mask=mask, src_size=size,
                        prompt=ideogram_prompt({"kind": "inpaint", "prompt": "Change the red blouse to a green one"})),
        "zoom_out": dict(kind="zoom_out", source=src, mask=None, src_size=size, zoom=1.3,
                         prompt=ideogram_prompt({"kind": "zoom_out", "prompt": ""})),
        "zoom_in": dict(kind="zoom_in", source=src, mask=None, src_size=size, zoom=1.5,
                        prompt=ideogram_prompt({"kind": "zoom_in", "prompt": ""})),
        "refine": dict(kind="refine", source=src, mask=None, src_size=size, strength=0.45,
                       prompt=ideogram_prompt({"kind": "refine", "prompt": ""})),
        "panorama": dict(kind="inpaint", source="moviemaker_pano_canvas.png", mask="moviemaker_pano_mask.png",
                         src_size=canvas.size, grow=8, feather=8,
                         prompt=ideogram_prompt({"kind": "panorama", "prompt": "a small Kerala kitchen with green walls"})),
    }
    out = Path(a.dir)
    out.mkdir(parents=True, exist_ok=True)
    for name, kw in jobs.items():
        g, _save, _cap = workflows.ideogram_edit(models=em, refs=[], seed=7, prefix=f"moviemaker/ideogram_{name}",
                                                 steps=int(em["steps"]), magic=True, snapback=True, **kw)
        ui = convert(g, info, f"moviemaker_ideogram_{name}")
        p = out / f"moviemaker_ideogram_{name}.json"
        if p.exists() and not a.force:
            print("exists, kept:", p)
            continue
        p.write_text(json.dumps(ui, ensure_ascii=False, indent=1))
        print("wrote", p, f"({len(ui['nodes'])} nodes, {len(ui['links'])} links)")


if __name__ == "__main__":
    main()
