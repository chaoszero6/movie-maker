import pytest

from moviemaker import workflows as wf


def classes(g):
    return [n["class_type"] for n in g.values()]


def p1p2(models, p2_on=True, scale=1.5):
    p1 = dict(models["video_pass1"])
    p2 = dict(models["video_pass2"], enabled=p2_on, scale=scale, steps=4, denoise=0.35, inherit_loras=True)
    return p1, p2


@pytest.mark.parametrize("mode", ["t2va", "i2va", "fl2va", "ref2va"])
def test_h3_modes(mode, models, render, object_info):
    p1, p2 = p1p2(models)
    g, save, prev = wf.h3(mode=mode, prompt="a cat turns", frames=39, width=864, height=480,
                          first="a.png" if mode in ("i2va", "fl2va") else None,
                          last="b.png" if mode == "fl2va" else None, refs=["r.png"] if mode == "ref2va" else [],
                          p1=p1, p2=p2, render=render, seed=1, seed2=2, previews={"enabled": True}, prefix="t")
    c = classes(g)
    loads = c.count("LoadImage")
    assert loads == {"t2va": 0, "i2va": 1, "fl2va": 2, "ref2va": 1}[mode]
    guides = [n for n in g.values() if n["class_type"] == "MiniMaxH3AddGuide"]
    if mode == "fl2va":
        assert sorted(n["inputs"]["frame_idx"] for n in guides) in ([-1, -1, 0, 0], [-1, 0])
    assert "MiniMaxH3LatentUpscaleWithModel" in c
    assert c.count("SamplerCustomAdvanced") == 2
    assert set(prev.values()) == {"pass 1", "pass 2"}
    assert save in g
    assert not wf.missing_models(g, object_info)


def test_h3_pass2_off_and_no_previews(models, render):
    p1, p2 = p1p2(models, p2_on=False)
    g, _, prev = wf.h3(mode="i2va", prompt="x", frames=22, width=864, height=480, first="a.png", last=None, refs=[],
                       p1=p1, p2=p2, render=render, seed=1, seed2=2, previews={"enabled": False}, prefix="t")
    c = classes(g)
    assert "MiniMaxH3LatentUpscaleWithModel" not in c and c.count("SamplerCustomAdvanced") == 1
    assert "ModelPreviewOverrideKJ" not in c and prev == {}


@pytest.mark.parametrize("n", [0, 1, 3])
def test_lora_chain(n, models, render):
    p1, p2 = p1p2(models)
    p1["loras"] = [{"name": f"l{i}.safetensors", "strength": 0.5 + i / 10, "enabled": True} for i in range(n)]
    p1["loras"].append({"name": "off.safetensors", "strength": 1, "enabled": False})
    g, _, _ = wf.h3(mode="t2va", prompt="x", frames=22, width=864, height=480, first=None, last=None, refs=[],
                    p1=p1, p2=p2, render=render, seed=1, seed2=2, previews=None, prefix="t")
    names = [v["inputs"]["lora_name"] for v in g.values() if v["class_type"] == "LoraLoaderModelOnly"]
    # same UNET on both passes: pass 2 continues from pass 1's LoRA chain, then adds its turbo LoRA
    assert names.count("off.safetensors") == 0
    assert sum(1 for x in names if x.startswith("l")) == n
    assert any("turbo" in x for x in names)
    # a different pass-2 UNET gets its own copy of the inherited stack
    p2["unet"] = "other_h3.safetensors"
    g, _, _ = wf.h3(mode="t2va", prompt="x", frames=22, width=864, height=480, first=None, last=None, refs=[],
                    p1=p1, p2=p2, render=render, seed=1, seed2=2, previews=None, prefix="t")
    names = [v["inputs"]["lora_name"] for v in g.values() if v["class_type"] == "LoraLoaderModelOnly"]
    assert sum(1 for x in names if x.startswith("l")) == 2 * n


def test_sizes(render):
    r = dict(render, orientation="9:16", pass1_resolution="480p", pass2_enabled=True, pass2_scale=2)
    assert wf.pass1_size(r) == (480, 864)
    assert wf.final_size(r) == (960, 1728)
    r2 = dict(r, pass2_enabled=False)
    assert wf.final_size(r2) == (480, 864)
    w, h = wf.keyframe_size(dict(render, orientation="16:9", keyframe_size="auto"))
    assert w > h and w % 32 == 0 and h % 32 == 0


def test_qwen_graph(models, object_info):
    g, save = wf.qwen(models=models["keyframe"], prompt="<image1> on a beach", negative="", refs=["a.png", "b.png"],
                      width=1024, height=576, steps=8, cfg=1, sampler="euler", scheduler="simple", seed=3,
                      ref_resolution=1024, prefix="t", extra_loras=[{"name": models["qwen_turbo_lora"]["name"],
                                                                      "strength": 1, "enabled": True}])
    enc = next(n for n in g.values() if n["class_type"] == "TextEncodeQwenImage21")
    assert "images.image_1" in enc["inputs"] and "images.image_2" in enc["inputs"]
    assert not wf.missing_models(g, object_info)


def test_missing_model_reported(models, object_info):
    m = dict(models["keyframe"], unet="nope.safetensors")
    g, _ = wf.qwen(models=m, prompt="x", negative="", refs=[], width=512, height=512, steps=1, cfg=1,
                   sampler="euler", scheduler="simple", seed=1, ref_resolution=512, prefix="t")
    assert any("nope.safetensors" in x for x in wf.missing_models(g, object_info))


def test_sfx_is_never_shorter_than_mmaudio_can_make():
    """MMAudio dies on less than 16 frames at 25 fps (0.64 s); 0.5 s is a duration the sound editor accepts."""
    m = {"sfx_model": "m.safetensors", "sfx_vae": "v.safetensors", "sfx_synchformer": "s.safetensors",
         "sfx_clip": "c.safetensors"}
    def made(seconds):
        g, _ = wf.sfx(prompt="pop", negative="", duration=seconds, models=m, seed=1, prefix="x")
        return next(n["inputs"]["duration"] for n in g.values() if n["class_type"] == "MMAudioSampler")
    assert made(0.5) == wf.SFX_MIN_S and made(0.6) == wf.SFX_MIN_S
    assert made(2.5) == 2.5
    assert wf.SFX_MIN_S * 25 >= 16
