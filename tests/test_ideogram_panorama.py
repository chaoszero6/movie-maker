"""Ideogram 4.6 edits (graph, prompt, runner choice) and 360° panoramas (projection, endpoints)."""
import json
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from moviemaker import agent, config
from moviemaker import keyframes as kf
from moviemaker import panorama as pa
from moviemaker import workflows as wf
from moviemaker.schema import Character
from tests.test_edit import env, mask_png  # noqa: F401 - fixtures

EM = config.default_edit_models()


def igraph(kind, **kw):
    args = dict(models=EM, kind=kind, source="a.png", mask="m.png" if kind == "inpaint" else None, refs=["s.png"],
                prompt="remove the extra hand", src_size=(640, 360), seed=3, prefix="x/edit")
    g, save, cap = wf.ideogram_edit(**(args | kw))
    return g, save, cap, {n["class_type"]: n for n in g.values()}


def test_instruct_graph_matches_the_official_template():
    g, save, cap, by = igraph("instruct")
    assert by["UNETLoader"]["inputs"]["unet_name"] == EM["unet"]
    assert by["CLIPLoader"]["inputs"]["type"] == "ideogram4"
    lora = by["LoraLoader"]["inputs"]
    assert lora["strength_model"] == 0.0 and lora["strength_clip"] == 1.0       # the LoRA is only for the caption
    mp = by["Ideogram46MagicPrompt"]["inputs"]
    assert mp["clip"][0] in g and g[mp["clip"][0]]["class_type"] == "LoraLoader"
    assert "images.image1" in mp and "images.image2" in mp                      # picture, then the sheet
    enc = by["CLIPTextEncode"]["inputs"]
    assert g[enc["clip"][0]]["class_type"] == "CLIPLoader"                      # encoded WITHOUT the LoRA
    rl = by["ReferenceMultiLatent"]["inputs"]
    assert rl["resolution"] == "keep resolution" and "images.image0" in rl and "images.image1" in rl
    assert rl["images.image0"] == mp["images.image1"]                           # same order in both
    sca = by["SamplerCustomAdvanced"]["inputs"]
    assert sca["latent_image"] == [[k for k, n in g.items() if n["class_type"] == "ReferenceMultiLatent"][0], 2]
    sch = by["Ideogram4Scheduler"]["inputs"]
    assert (sch["steps"], sch["mu"], sch["std"], sch["alpha"]) == (12, 1.25, 2.25, 0.25)
    assert (sch["width"], sch["height"]) == (640, 352)
    assert "Ideogram46Snapback" in by and "mask" not in by["Ideogram46Snapback"]["inputs"]
    assert g[cap]["class_type"] == "PreviewAny"
    assert g[save]["inputs"]["images"][0] in g


def test_inpaint_graph_masks_the_latent_and_the_snapback():
    _, _, _, by = igraph("inpaint")
    assert "SetLatentNoiseMask" in by and "GrowMask" in by and "FeatherMask" in by
    assert "mask" in by["Ideogram46Snapback"]["inputs"]
    with pytest.raises(ValueError):
        igraph("inpaint", mask=None)


def test_zoom_in_box_and_refine_strength():
    _, _, _, by = igraph("zoom_in", box=[0.5, 0.25, 0.25, 0.25], strength=0.5)
    c = by["ImageCrop"]["inputs"]
    assert (c["x"], c["y"], c["width"], c["height"]) == (320, 90, 160, 90)
    assert by["SplitSigmasDenoise"]["inputs"]["denoise"] == 0.5
    assert "Ideogram46Snapback" not in by                                        # a redraw must not snap back
    _, _, _, by = igraph("refine", strength=1.0)
    assert "SplitSigmasDenoise" not in by and "ImageCrop" not in by


def test_box_outside_is_clamped():
    _, _, _, by = igraph("zoom_in", box=[0.9, 0.9, 0.5, 0.5])
    c = by["ImageCrop"]["inputs"]
    assert c["x"] + c["width"] <= 640 and c["y"] + c["height"] <= 360


def test_without_magic_prompt_our_caption_is_sent():
    g, _, cap, by = igraph("instruct", magic=False)
    assert cap is None and "Ideogram46MagicPrompt" not in by and "LoraLoader" not in by
    cap_json = json.loads(by["CLIPTextEncode"]["inputs"]["text"])
    assert cap_json["instruction_caption"]["high_level_instruction"] == "remove the extra hand"


def test_qwen_zoom_box():
    g, _ = wf.qwen_edit(models={"unet": "u", "clip": "c", "vae": "v", "loras": []}, kind="zoom_in", source="a",
                        mask=None, refs=[], prompt="p", negative="", src_size=(640, 360), steps=8, cfg=1,
                        sampler="euler", scheduler="simple", seed=1, ref_resolution=1024, strength=0.5, grow=0,
                        feather=0, zoom=1.5, prefix="x", box=[0, 0, 0.5, 0.5])
    c = [n for n in g.values() if n["class_type"] == "ImageCrop"][0]["inputs"]
    assert (c["x"], c["y"], c["width"], c["height"]) == (0, 0, 320, 180)


def test_ideogram_prompt():
    ann = Character(id="a", name="Ann", age=30, description="short black hair")
    t = kf.ideogram_prompt({"kind": "instruct", "prompt": "remove the extra hand on her shoulder"}, ann)
    assert t.startswith("Remove the extra hand on her shoulder.") and "image 2" in t and "Ann (30-year-old" in t
    assert "<image" not in t
    assert "grey border" in kf.ideogram_prompt({"kind": "zoom_out", "prompt": ""})
    assert "equirectangular" in kf.ideogram_prompt({"kind": "panorama", "prompt": "a fridge behind"})
    assert "a fridge behind" in kf.ideogram_prompt({"kind": "panorama", "prompt": "a fridge behind"}).lower()


def test_edit_models_fall_back_to_settings():
    s = config.load()
    m = agent.edit_models({"models": {}}, s)                       # a project made before edits had models
    assert m["engine"] in ("ideogram", "qwen") and m["magic_lora"]
    m = agent.edit_models({"models": {"edit": {"engine": "qwen"}}}, s)
    assert m["engine"] == "qwen" and m["unet"] == s["models"]["edit"]["unet"]


def test_magic_lora_is_all_ages():
    from moviemaker import rating
    lib = rating.seed_library({})
    g, *_ = igraph("instruct")
    assert rating.check_graph_loras(g, "all_ages", lib) == []


# ----------------------------------------------------------------------------------------------- panorama
def _picture(tmp_path, w=320, h=180):
    a = np.zeros((h, w, 3), np.uint8)
    a[..., 0] = np.linspace(0, 255, w)[None, :]
    a[..., 1] = np.linspace(0, 255, h)[:, None]
    f = tmp_path / "k.png"
    Image.fromarray(a).save(f)
    return f


def test_place_then_view_gives_the_picture_back(tmp_path):
    f = _picture(tmp_path)
    canvas, mask = pa.place(f, 60, 1024)
    assert canvas.size == (1024, 512) and mask.size == (1024, 512)
    m = np.asarray(mask)
    assert m[256, 512] == 0 and m[256, 0] == 255 and m[10, 512] == 255           # the middle is kept, behind is not
    canvas.save(tmp_path / "p.png")
    v = np.asarray(pa.view(tmp_path / "p.png", 0, 0, 60, (320, 180)), float)
    assert np.abs(v - np.asarray(Image.open(f), float))[10:-10, 10:-10].mean() < 12
    v2 = np.asarray(pa.view(tmp_path / "p.png", 0, 0, 60, (320, 180), keyframe=f, keyframe_fov=60), float)
    assert np.abs(v2 - np.asarray(Image.open(f), float))[10:-10, 10:-10].mean() < 2


def test_turning_right_moves_the_picture_left(tmp_path):
    f = _picture(tmp_path)
    canvas, _ = pa.place(f, 60, 1024)
    canvas.save(tmp_path / "p.png")
    v = np.asarray(pa.view(tmp_path / "p.png", 20, 0, 60, (320, 180)))
    grey = np.all(np.abs(v.astype(int) - 128) < 3, -1)
    assert grey[:, -40:].mean() > 0.9 and grey[:, :40].mean() < 0.1               # the right edge is now unpainted


def test_roll_and_hfov():
    a = Image.fromarray(np.arange(8, dtype=np.uint8).reshape(1, 8).repeat(2, 0))
    assert np.asarray(pa.roll(pa.roll(a), -0.5)).tolist() == np.asarray(a).tolist()
    assert pa.hfov(1600, 900, 65) == 65 and pa.hfov(900, 1600, 65) < 40


def test_panorama_endpoints(env, tmp_path):     # noqa: F811
    c, p, queued = env
    assert c.post(f"/api/projects/{p.id}/panorama/make", json={"target": "character:a"}).status_code == 400
    assert c.post(f"/api/projects/{p.id}/panorama/make", json={"target": "keyframe:a1", "fov": 200}).status_code == 400
    r = c.post(f"/api/projects/{p.id}/panorama/make", json={"target": "keyframe:a1", "fov": 60, "prompt": "a door"})
    assert r.status_code == 200, r.text
    d = p.load()
    item = d["panoramas_pending"][0]
    assert item["target"] == "keyframe:a1" and item["fov"] == 60 and queued[-1].until == "keyframes"
    assert c.post(f"/api/projects/{p.id}/panorama/capture", json={"target": "keyframe:a1"}).status_code == 404
    (p.dir / "panoramas").mkdir()
    Image.new("RGB", (1024, 512), "blue").save(p.dir / "panoramas" / "x.png")
    p.update(lambda x: x.setdefault("panoramas", {}).update({"keyframe:a1": {
        "id": "x", "file": "panoramas/x.png", "fov": 60.0, "source": "keyframes/a1.png", "size": [1024, 512]}}))
    r = c.post(f"/api/projects/{p.id}/panorama/capture",
               json={"target": "keyframe:a1", "yaw": 180, "pitch": 0, "fov": 60, "refine": True})
    assert r.status_code == 200, r.text
    d = p.load()
    k = d["shots"]["a1"]["keyframe"]
    assert k["file"] == r.json()["file"] and k["pinned"] and k["candidates"][0] == "keyframes/a1.png"
    assert Image.open(p.dir / k["file"]).size == (64, 32)
    assert np.asarray(Image.open(p.dir / k["file"]))[..., 2].mean() > 200          # behind = the blue panorama
    e = d["edits_pending"][-1]
    assert e["kind"] == "refine" and e["source"] == k["file"] and e["strength"] == 0.45
    r = c.post(f"/api/projects/{p.id}/panorama/capture", json={"target": "keyframe:a1", "refine": False})
    assert r.status_code == 200 and len(p.load()["edits_pending"]) == 1
    # half the keyframe still in view: the rest is repainted in perspective around it (not the panorama's painting)
    r = c.post(f"/api/projects/{p.id}/panorama/capture", json={"target": "keyframe:a1", "yaw": 15, "pitch": 0, "fov": 60})
    assert r.status_code == 200, r.text
    e = p.load()["edits_pending"][-1]
    assert e["kind"] == "fill_view" and r.json()["edit"] == e["id"] and 0.1 < r.json()["fill"] < 0.5
    src = np.asarray(Image.open(p.dir / e["source"]).convert("RGB"))
    m = np.asarray(Image.open(p.dir / e["mask"]))
    assert m.shape == src.shape[:2] and m[:, -1].min() == 255 and m[12:20, 0].max() == 0   # paint the right, keep the left
    assert (src[:, -1] == 128).all()
    from moviemaker.keyframes import ideogram_prompt
    assert "grey area" in ideogram_prompt(e) and "continue" in ideogram_prompt(e)


def test_instruct_and_box_endpoint(env):     # noqa: F811
    c, p, _ = env
    url = f"/api/projects/{p.id}/images/edit"
    assert c.post(url, data={"target": "keyframe:a1", "kind": "instruct"}).status_code == 400          # no text
    r = c.post(url, data={"target": "keyframe:a1", "kind": "instruct", "prompt": "remove the extra hand",
                          "engine": "ideogram"})
    assert r.status_code == 200, r.text
    e = p.load()["edits_pending"][-1]
    assert e["kind"] == "instruct" and e["engine"] == "ideogram" and (p.dir / e["mask"]).is_file()
    assert c.post(url, data={"target": "keyframe:a1", "kind": "zoom_in", "box": "0.9,0,0.5,0.5"}).status_code == 400
    assert c.post(url, data={"target": "keyframe:a1", "kind": "zoom_in", "engine": "x"}).status_code == 400
    r = c.post(url, data={"target": "keyframe:a1", "kind": "zoom_in", "box": "0.25,0.25,0.5,0.5"})
    assert r.status_code == 200 and p.load()["edits_pending"][-1]["box"] == [0.25, 0.25, 0.5, 0.5]


def test_runner_uses_ideogram_and_keeps_the_caption(env, monkeypatch):     # noqa: F811
    c, p, _ = env
    c.post(f"/api/projects/{p.id}/images/edit", data={"target": "keyframe:a1", "kind": "instruct",
                                                      "prompt": "Ann smiles", "character": "a", "engine": "ideogram"})
    seen = {}

    def fake(comfy, **kw):
        seen.update(kw)
        Image.new("RGB", (64, 32), "white").save(kw["out"])
        return kw["out"], '{"instruction_caption":{}}'
    monkeypatch.setattr(agent, "ideogram_job", fake)
    monkeypatch.setattr(agent, "edit_job", lambda *a, **k: pytest.fail("Qwen was used"))
    run = agent.Runner.__new__(agent.Runner)
    run.p, run.settings, run.task = p, config.load(), agent.Task(project=p.id)
    run.comfy, run.job = None, {}
    run.emit = run.log = lambda *a, **k: None
    run._set_job = lambda **j: setattr(run, "job", j)
    run.check_stop = lambda: None
    run._on_comfy = run._check_graph = None
    run._gpu = lambda fn: fn()
    run._ideogram_ready = lambda em: True
    run._edits(p.plan())
    d = p.load()
    assert seen["kind"] == "instruct" and seen["mask"] is None and "Ann smiles" in seen["prompt"]
    assert d["edits_done"][-1]["caption"].startswith('{"instruction_caption"')
    assert d["shots"]["a1"]["keyframe"]["file"].startswith("keyframes/keyframe_a1-edit-")


def test_runner_falls_back_to_qwen_without_ideogram_nodes(env, monkeypatch):     # noqa: F811
    c, p, _ = env
    c.post(f"/api/projects/{p.id}/images/edit", data={"target": "keyframe:a1", "kind": "instruct",
                                                      "prompt": "Ann smiles", "engine": "ideogram"})
    seen = {}

    def fake_qwen(comfy, **kw):
        seen.update(kw)
        Image.new("RGB", (64, 32), "white").save(kw["out"])
        return kw["out"]
    monkeypatch.setattr(agent, "edit_job", fake_qwen)
    monkeypatch.setattr(agent, "ideogram_job", lambda *a, **k: pytest.fail("Ideogram was used"))

    class FakeComfy:
        def object_info(self):
            return {}
    run = agent.Runner.__new__(agent.Runner)
    run.p, run.settings, run.task = p, config.load(), agent.Task(project=p.id)
    run.comfy, run.job = FakeComfy(), {}
    logs = []
    run.emit = lambda *a, **k: None
    run.log = lambda *a, **k: logs.append(a[0])
    run._set_job = lambda **j: setattr(run, "job", j)
    run.check_stop = lambda: None
    run._on_comfy = run._check_graph = None
    run._gpu = lambda fn: fn()
    run._edits(p.plan())
    assert seen["edit"]["kind"] == "inpaint" and seen["edit"]["whole"]           # instruct -> whole redo on Qwen
    assert any("Qwen instead" in m for m in logs)
