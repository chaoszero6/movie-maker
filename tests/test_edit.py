"""Image edits: the graph, the prompt, the endpoint and the runner step that makes a new candidate."""
import sys
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from moviemaker import agent, config
from moviemaker import keyframes as kf
from moviemaker import workflows as wf
from moviemaker.schema import Character, Plan

MODELS = {"unet": "u", "clip": "c", "vae": "v", "loras": []}


def graph(kind, **kw):
    args = dict(models=MODELS, kind=kind, source="a.png", mask="m.png" if kind == "inpaint" else None, refs=["s.png"],
                prompt="p", negative="", src_size=(640, 360), steps=8, cfg=1.0, sampler="euler",
                scheduler="simple", seed=1, ref_resolution=1024, strength=0.8, grow=16, feather=12, zoom=1.5,
                prefix="x/edit")
    g, save = wf.qwen_edit(**(args | kw))
    return g, save, {n["class_type"]: n for n in g.values()}


def test_inpaint_graph_keeps_the_rest():
    g, save, by = graph("inpaint")
    for c in ("LoadImageMask", "GrowMask", "FeatherMask", "DifferentialDiffusion", "SetLatentNoiseMask",
              "ImageCompositeMasked", "TextEncodeQwenImage21"):
        assert c in by, c
    comp = by["ImageCompositeMasked"]["inputs"]
    assert g[comp["destination"][0]]["class_type"] == "ImageScale"       # the (resized) original is the destination
    assert g[save]["inputs"]["images"][0] in g
    assert by["KSampler"]["inputs"]["denoise"] == 0.8
    enc = by["TextEncodeQwenImage21"]["inputs"]
    assert "images.image_1" in enc and "images.image_2" in enc


def test_zoom_out_graph_paints_the_border():
    _, _, by = graph("zoom_out")
    pad = by["ImagePadForOutpaint"]["inputs"]
    assert pad["left"] == pad["right"] == 160 and pad["top"] == pad["bottom"] == 90      # (1.5-1)/2 of 640x360
    assert by["KSampler"]["inputs"]["denoise"] == 1.0 and "SetLatentNoiseMask" in by


def test_zoom_in_graph_has_no_mask():
    _, _, by = graph("zoom_in", zoom=2.0)
    crop = by["ImageCrop"]["inputs"]
    assert (crop["width"], crop["height"], crop["x"], crop["y"]) == (320, 180, 160, 90)
    assert "SetLatentNoiseMask" not in by and "ImageCompositeMasked" not in by
    assert by["KSampler"]["inputs"]["denoise"] == 0.8


def test_inpaint_needs_a_mask():
    with pytest.raises(ValueError):
        graph("inpaint", mask=None)


def test_edit_prompt():
    ann = Character(id="a", name="Ann", age=30, description="short black hair")
    t = kf.edit_prompt({"kind": "inpaint", "prompt": "turn her head left"}, ann)
    assert "only inside the marked area: turn her head left" in t and "Ann (30-year-old, short black hair)" in t
    assert "<image2>" in t
    assert "<image2>" not in kf.edit_prompt({"kind": "inpaint", "prompt": "x"})
    assert "further back" in kf.edit_prompt({"kind": "zoom_out", "prompt": ""})
    assert "closer" in kf.edit_prompt({"kind": "zoom_in", "prompt": ""})


# --------------------------------------------------------------------------------------------- API + runner
@pytest.fixture
def env(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from moviemaker.project import new_project
    monkeypatch.setattr(config, "PROJECTS", tmp_path / "projects")
    import server.app as appmod
    queued = []
    monkeypatch.setattr(appmod.worker, "submit", lambda task: queued.append(task))
    s = config.load()
    p = new_project(title="T", input_kind="story", text="x", notes="", run_mode="autonomous",
                    render=config.default_render(), models=s["models"], llm={"planner": "local"}, settings=s)
    p.write_plan(Plan.model_validate({"title": "T", "logline": "", "style": "s",
        "characters": [{"id": "a", "name": "Ann", "age": 30, "description": "d"}],
        "locations": [{"id": "room", "name": "Room", "description": "a room"}],
        "scenes": [{"id": "s1", "title": "", "summary": "", "location_id": "room", "shots": [
            {"id": "a1", "duration_s": 2, "characters": ["a"], "keyframe_prompt": "k", "video_prompt": "v"}]}]}))
    (p.dir / "keyframes").mkdir(exist_ok=True)
    Image.new("RGB", (64, 32), "grey").save(p.dir / "keyframes" / "a1.png")
    p.update(lambda d: d["shots"].setdefault("a1", {}).update(
        keyframe={"file": "keyframes/a1.png", "candidates": ["keyframes/a1.png"], "sig": "x", "hard": "h",
                  "pinned": False}))
    return TestClient(appmod.app), p, queued


def mask_png(tmp_path):
    f = tmp_path / "m.png"
    Image.new("L", (64, 32), 255).save(f)
    return f


def test_edit_endpoint_queues(env, tmp_path):
    c, p, queued = env
    r = c.post(f"/api/projects/{p.id}/images/edit",
               data={"target": "keyframe:a1", "kind": "inpaint", "prompt": "five fingers", "character": "a"},
               files={"mask": ("m.png", mask_png(tmp_path).read_bytes(), "image/png")})
    assert r.status_code == 200, r.text
    e = p.load()["edits_pending"][0]
    assert e["target"] == "keyframe:a1" and e["source"] == "keyframes/a1.png" and e["character"] == "a"
    assert (p.dir / e["mask"]).is_file() and queued and queued[0].until == "keyframes"


def test_edit_endpoint_validation(env, tmp_path):
    c, p, _ = env
    url = f"/api/projects/{p.id}/images/edit"
    assert c.post(url, data={"target": "keyframe:a1", "kind": "inpaint", "prompt": "x"}).status_code == 400   # no mask
    assert c.post(url, data={"target": "keyframe:zz", "kind": "zoom_in"}).status_code == 404
    assert c.post(url, data={"target": "keyframe:a1", "kind": "zoom_in", "zoom": 5}).status_code == 400
    assert c.post(url, data={"target": "keyframe:a1", "kind": "camera", "view": "x", "elevation": "y",
                             "distance": "z"}).status_code == 400
    assert c.post(url, data={"target": "keyframe:a1", "kind": "zoom_in", "character": "nobody"}).status_code == 400
    ok = c.post(url, data={"target": "keyframe:a1", "kind": "inpaint", "prompt": "x", "whole": "true"})
    assert ok.status_code == 200 and Image.open(p.dir / p.load()["edits_pending"][0]["mask"]).size == (64, 32)


def test_runner_adds_a_pinned_candidate(env, tmp_path, monkeypatch):
    c, p, _ = env
    c.post(f"/api/projects/{p.id}/images/edit", data={"target": "keyframe:a1", "kind": "zoom_in", "engine": "qwen"})
    seen = {}

    def fake_edit(comfy, **kw):
        seen.update(kw)
        Image.new("RGB", (64, 32), "white").save(kw["out"])
        return kw["out"]
    monkeypatch.setattr(agent, "edit_job", fake_edit)
    run = agent.Runner.__new__(agent.Runner)
    run.p, run.settings, run.task = p, config.load(), agent.Task(project=p.id)
    run.comfy, run.job, run.emit_raw = None, {}, lambda *a, **k: None
    run.emit = lambda *a, **k: None
    run.log = lambda *a, **k: None
    run._set_job = lambda **j: setattr(run, "job", j)
    run.check_stop = lambda: None
    run._on_comfy = run._check_graph = None
    run._gpu = lambda fn: fn()
    run._edits(p.plan())
    d = p.load()
    k = d["shots"]["a1"]["keyframe"]
    assert k["file"].startswith("keyframes/keyframe_a1-edit-") and k["pinned"] and k["sig"].startswith("edit:")
    assert k["candidates"][0] == "keyframes/a1.png" and len(k["candidates"]) == 2      # the old picture stays
    assert k["edits"][0]["kind"] == "zoom_in"
    assert not d["edits_pending"] and d["edits_done"][0]["status"] == "done"
    assert seen["edit"]["kind"] == "zoom_in" and "closer" in seen["prompt"]


def test_erase_smears_the_painted_area_before_the_model_sees_it():
    g, _, by = graph("inpaint", erase=True)
    smear = [n for n in g.values() if n["_meta"]["title"] == "Painted area smeared away"][0]["inputs"]
    assert g[smear["source"][0]]["class_type"] == "ImageScale"          # the shrunk-and-enlarged picture
    enc = by["TextEncodeQwenImage21"]["inputs"]["images.image_1"][0]
    assert g[enc]["_meta"]["title"] == "Painted area smeared away"       # the model sees the smeared picture...
    vae = [n for n in g.values() if n["class_type"] == "VAEEncode"][0]["inputs"]["pixels"][0]
    assert vae == enc                                                    # ...and starts from it
    final = by["ImageCompositeMasked"] if False else [n for n in g.values() if n["_meta"]["title"] == "Keep the rest"][0]
    assert g[final["inputs"]["destination"][0]]["_meta"]["title"] == "Picture size"    # the rest is the true original
    _, _, plain = graph("inpaint")
    assert len([n for n in plain.values() if n["class_type"] == "ImageCompositeMasked"]) == 1


def test_erase_prompt():
    t = kf.edit_prompt({"kind": "inpaint", "prompt": "remove the extra hand", "erase": True})
    assert "blurred region" in t and "Do not bring back" in t
