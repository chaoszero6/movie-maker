"""Pose library: seed, adult gate, planner catalogue, keyframe spec, picture generation."""
import pytest
from PIL import Image

from moviemaker import agent, config, poses
from moviemaker.schema import Plan
from tests.test_chain import base


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA", tmp_path / "data")


def test_seed():
    es = poses.list_all()
    assert len(es) == 34 and sum(e["rating"] == "adult" for e in es) == 22
    assert all(not poses.problems(e) for e in es)
    assert all(not e["has_image"] for e in es)


def test_catalogue_hides_adult():
    allages, adult = poses.catalogue(False), poses.catalogue(True)
    assert "standing-embrace" in allages and "missionary" not in allages
    assert "missionary" in adult and "standing-embrace" in adult


def test_prompt_is_mannequins():
    t = poses.prompt(poses.get("standing-embrace"))
    assert "mannequins" in t and "no faces" in t and "Camera: front-right quarter view" in t


def test_save_changed_pose_keeps_old_picture(tmp_path):
    f = tmp_path / "p.png"
    Image.new("RGB", (8, 8)).save(f)
    poses.save_image("standing-embrace", f)
    assert poses.image("standing-embrace")
    e = poses.get("standing-embrace")
    poses.save(dict(e, blocking=e["blocking"] + " Slightly closer."))
    assert poses.image("standing-embrace") is None                       # made again next time
    assert list((config.DATA / "poses").glob("standing-embrace.*.png.old"))    # the old one is kept


def test_adult_stays_adult():
    e = poses.get("missionary")
    assert poses.save(dict(e, rating="all_ages"))["rating"] == "adult"


def spec_with(tmp_path, pose_id, rating, make_image=True):
    p, s, d = base(tmp_path, keyframe_mode="shot")
    p.scenes[0].shots[0].pose_id = pose_id
    d["rating"] = rating
    if make_image:
        f = tmp_path / "pose.png"
        Image.new("RGB", (8, 8), "grey").save(f)
        poses.save_image(pose_id, f)
    return agent.specs(d, p, s, tmp_path)["keyframes"]["s1_01"]


def test_library_pose_in_keyframe_spec(tmp_path):
    k = spec_with(tmp_path, "standing-embrace", "all_ages")
    assert k["pose"] and "posed in <image" in k["prompt"]


def test_adult_pose_needs_adult_film(tmp_path):
    assert spec_with(tmp_path, "missionary", "all_ages")["pose"] is None
    assert spec_with(tmp_path, "missionary", "adult")["pose"]


def test_uploaded_pose_wins(tmp_path):
    p, s, d = base(tmp_path, keyframe_mode="shot")
    p.scenes[0].shots[0].pose_id = "standing-embrace"
    (tmp_path / "up.png").write_bytes(b"x")
    d["shots"] = {"s1_01": {"pose": {"file": "up.png"}}}
    k = agent.specs(d, p, s, tmp_path)["keyframes"]["s1_01"]
    assert k["pose"] == "up.png"


def test_planner_rejects_unknown_pose():
    from moviemaker.llm import Client
    from moviemaker import planner
    from moviemaker.planner import BibleOut, SceneBrief
    seen = {}

    def fake_json(self, model, system, user, images=None, extra_check=None, on_wait=None):
        out = model.model_validate({"shots": [{"id": "s1_01", "duration_s": 3, "characters": [],
            "keyframe_prompt": "k", "video_prompt": "v", "pose_id": "nope"}]})
        seen["probs"] = extra_check(out)
        return out
    Client.json, orig = fake_json, Client.json
    try:
        llm = Client({"provider": "openai", "base_url": "http://x/v1", "model": "m", "api_key": "k"}, "t")
        bible = BibleOut(title="T", logline="", style="s", characters=[],
                         locations=[{"id": "r", "name": "R", "description": "d"}], scenes=[])
        scene = SceneBrief(id="s1", title="t", summary="s", location_id="r", target_seconds=3)
        planner.write_shots(llm, "story", bible, scene, "", config.default_render(), lambda m: None, [],
                            pose_ids={"standing-embrace"})
    finally:
        Client.json = orig
    assert any("pose_id 'nope'" in p for p in seen["probs"])


def test_runner_makes_missing_pose(tmp_path, monkeypatch):
    from moviemaker.project import new_project
    monkeypatch.setattr(config, "PROJECTS", tmp_path / "projects")
    s = config.load()
    pr = new_project(title="T", input_kind="story", text="x", notes="", run_mode="autonomous",
                     render=config.default_render(), models=s["models"], llm={"planner": "local"}, settings=s)
    plan, _, _ = base(tmp_path)
    plan.scenes[0].shots[0].pose_id = "standing-embrace"
    pr.update(lambda d: d["agent"].update(review_keyframes=False))        # no real LLM in tests
    calls = []

    def fake_image(comfy, **kw):
        calls.append(kw["prompt"])
        Image.new("RGB", (8, 8)).save(kw["out"])
        return kw["out"]
    monkeypatch.setattr(agent, "image_job", fake_image)
    run = agent.Runner.__new__(agent.Runner)
    run.p, run.settings, run.task = pr, s, agent.Task(project=pr.id)
    run.comfy, run.job = None, {}
    run.emit = run.log = lambda *a, **k: None
    run._set_job = lambda **j: None
    run.check_stop = lambda: None
    run._on_comfy = run._check_graph = None
    run._gpu = lambda fn: fn()
    run._poses(plan)
    assert poses.image("standing-embrace") and "mannequins" in calls[0]
    run._poses(plan)
    assert len(calls) == 1                         # made once, shared


def test_poses_api(tmp_path):
    from fastapi.testclient import TestClient
    import server.app as appmod
    c = TestClient(appmod.app)
    r = c.get("/api/poses").json()
    assert len(r["poses"]) == 34 and "front view" in r["views"]
    assert c.get("/api/poses/standing-embrace/image").status_code == 404
    e = r["poses"][0]
    assert c.put(f"/api/poses/{e['id']}", json=dict(e, blocking="short")).status_code == 400
    assert c.put(f"/api/poses/{e['id']}", json=dict(e, title="Hug")).json()["title"] == "Hug"
    new = dict(e, id="my-pose", title="Mine")
    assert c.post("/api/poses", json=new).status_code == 200 and len(c.get("/api/poses").json()["poses"]) == 35
    f = tmp_path / "u.png"
    Image.new("RGB", (8, 8)).save(f)
    assert c.post("/api/poses/my-pose/upload", files={"file": ("u.png", f.read_bytes(), "image/png")}).status_code == 200
    assert c.get("/api/poses/my-pose/image").status_code == 200


def test_car_poses_and_new_seed_merge():
    t = poses.prompt(poses.get("car-front-seat-astride"))
    assert "outline of a car" in t and "plain white floor" not in t
    assert all(e["rating"] == "adult" for e in poses.list_all() if e["id"].startswith("car-"))
    # an older poses.json without the car poses gets them appended, nothing else changes
    import json
    f = config.DATA / "poses" / "poses.json"
    kept = [e for e in json.loads(f.read_text()) if not e["id"].startswith("car-")]
    f.write_text(json.dumps(kept))
    assert len(poses.list_all()) == 34


def test_pose_pictures_job_leaves_the_project_alone(tmp_path, monkeypatch):
    from moviemaker.project import new_project
    monkeypatch.setattr(config, "PROJECTS", tmp_path / "projects")
    s = config.load()
    pr = new_project(title="T", input_kind="story", text="x", notes="", run_mode="autonomous",
                     render=config.default_render(), models=s["models"], llm={"planner": "local"}, settings=s)
    pr.update(lambda d: (d["state"].update(status="done", message="film ready"), d["agent"].update(review_keyframes=False)))
    monkeypatch.setattr(agent, "image_job", lambda comfy, **kw: (Image.new("RGB", (8, 8)).save(kw["out"]), kw["out"])[1])
    run = agent.Runner.__new__(agent.Runner)
    run.p, run.settings = pr, s
    run.task = agent.Task(project=pr.id, once={"poses": ["standing-embrace", "missionary"]})
    run.comfy, run.job = None, {}
    run.emit = run.log = lambda *a, **k: None
    run._set_job = lambda **j: None
    run.check_stop = lambda: None
    run._on_comfy = run._check_graph = None
    run._gpu = lambda fn: fn()
    run.run()
    assert poses.image("standing-embrace") and not poses.image("missionary")      # the project is not adult
    st = pr.load()["state"]
    assert st["status"] == "done" and st["message"] == "film ready"


def test_prompt_counts_and_contact():
    t = poses.prompt(poses.get("standing-embrace"))
    assert "Exactly 2 figures" in t and "4 arms and 4 legs" in t and "no gap between them" in t
    assert "extra legs" in poses.NEGATIVE and "third figure" in poses.NEGATIVE
    assert "car is far bigger" in poses.review_prompt(poses.get("car-hood-bent-over"))


def test_car_scale_is_stated():
    assert "roof is only as high as the standing figures' shoulders" in poses.get("car-door-standing")["setting"]


def test_old_seed_entries_are_updated_but_edited_ones_are_not(tmp_path):
    import json
    f = config.DATA / "poses"
    poses.list_all()
    entries = json.loads((f / "poses.json").read_text())
    for e in entries:                                   # an older library: revision 1, old wording
        e["rev"] = 1
        e["blocking"] = "OLD WORDING OLD WORDING"
        if e["id"] == "slow-dance":
            e["edited"] = True
    (f / "poses.json").write_text(json.dumps(entries))
    Image.new("RGB", (8, 8)).save(f / "wall-kiss.png")
    es = {e["id"]: e for e in poses.list_all()}
    assert "OLD WORDING" not in es["wall-kiss"]["blocking"] and es["wall-kiss"]["rev"] == poses.SEED_REV
    assert es["slow-dance"]["blocking"] == "OLD WORDING OLD WORDING"      # the user's edit stays
    assert poses.image("wall-kiss") is None and list(f.glob("wall-kiss.*.png.old"))   # old picture kept aside


def runner(tmp_path, monkeypatch, settings_patch=None):
    from moviemaker.project import new_project
    monkeypatch.setattr(config, "PROJECTS", tmp_path / "projects")
    s = config.load()
    pr = new_project(title="T", input_kind="story", text="x", notes="", run_mode="autonomous",
                     render=config.default_render(), models=s["models"], llm={"planner": "local"}, settings=s)
    pr.update(lambda d: d["agent"].update(review_keyframes=False))        # no real LLM in tests
    run = agent.Runner.__new__(agent.Runner)
    run.p, run.settings, run.task = pr, s, agent.Task(project=pr.id)
    run.comfy, run.job = None, {}
    run.emit = run.log = run.state = lambda *a, **k: None
    run._set_job = lambda **j: None
    run.check_stop = lambda: None
    run._on_comfy = run._check_graph = None
    run._gpu = lambda fn: fn()
    return run, pr, s


def test_adult_poses_get_the_adult_lora_and_all_ages_never(tmp_path, monkeypatch):
    run, pr, s = runner(tmp_path, monkeypatch)
    s["lora_library"] = {"q/nsfw.safetensors": {"engine": "qwen", "rating": "mature", "default_strength": 1.0}}
    d = pr.load()
    adult = run._pose_models(d, poses.get("missionary"))
    assert [l["name"] for l in adult["loras"] if l["name"] == "q/nsfw.safetensors"] == ["q/nsfw.safetensors"]
    d["models"]["keyframe"]["loras"].append({"name": "q/nsfw.safetensors", "strength": 1, "enabled": True})
    clean = run._pose_models(d, poses.get("standing-embrace"))
    assert all(l["name"] != "q/nsfw.safetensors" for l in clean["loras"])


def test_bad_pictures_are_drawn_again_and_the_best_is_kept(tmp_path, monkeypatch):
    run, pr, s = runner(tmp_path, monkeypatch)
    pr.update(lambda d: (d["agent"].update(review_keyframes=True), d["llm"].update(reviewer="rv")))
    s["llm"]["profiles"]["rv"] = {"vision": True}
    monkeypatch.setattr(agent, "client", lambda settings, name: object())
    seeds, scores = [], iter([3, 5, 9])

    def fake_image(comfy, **kw):
        seeds.append((kw["steps"], kw["cfg"], "extra legs" in kw["negative"]))
        Image.new("RGB", (8, 8), (len(seeds) * 20, 0, 0)).save(kw["out"])
        return kw["out"]
    monkeypatch.setattr(agent, "image_job", fake_image)
    from moviemaker import reviewer

    def fake_review(llm, **kw):
        n = next(scores)
        return reviewer.Review(score=n, passed=n >= 7, problems=[] if n >= 7 else ["extra leg"])
    monkeypatch.setattr(agent, "review_keyframe", fake_review)
    run._draw_poses([poses.get("standing-embrace")])
    assert len(seeds) == 3 and all(x[0] >= 20 and x[1] >= 3 and x[2] for x in seeds)     # real guidance + negative
    e = poses.get("standing-embrace")
    assert e["review"]["score"] == 9 and Image.open(poses.image("standing-embrace")).getpixel((0, 0))[0] == 60
