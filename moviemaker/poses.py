"""Pose library: reference pictures of two bodies in a named arrangement, for shots where people touch.

A pose picture shows two plain grey wooden artist's mannequins (no faces, no hair, no clothes), so it carries only
the arrangement of the bodies; the characters' faces, bodies and clothes still come from their own pictures. A shot
names a pose with `pose_id`; the keyframe step sends the picture as one more reference ("arrange the people exactly
as posed in <imageN>"). A pose picture is made once (by Qwen, the first time a shot needs it) and shared by every
film. Poses rated `adult` are offered and used only in films rated adult.

Files: data/poses/poses.json (the entries; seeded from SEED on first use) and data/poses/<id>.png.
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

from . import config
from .project import file_hash
from .schema import QMA_DISTANCES, QMA_ELEVATIONS, QMA_VIEWS

_ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,40}$")

_CAR_IN = ("inside a plain grey line outline of a car cut open at the side, drawn full size: the car is much bigger "
           "than the figures, its seats are wide and deep, the roof is only a head above a seated figure; no other "
           "people, white background")
_CAR_OUT = ("beside a plain grey line outline of a full-size car seen from the side, about 4.5 metres long: the "
            "car's roof is only as high as the standing figures' shoulders and its wheels are as tall as their knees, "
            "so the car looks large next to the two small figures; the figures stand right at the car, same scale "
            "as the car; no other people, white floor and background")

_COUNTER = "beside a plain grey line outline of a kitchen counter at real size (the counter top is as high as the standing figure's hips), white floor and background"
_WALL = "against a plain grey tiled wall outline with a shower head (the wall is taller than the figures), white floor and background"
_BED = "on a plain grey line outline of a full-size bed (a flat mattress and a headboard), white background"
_CHAIR = "next to a plain grey line outline of a full-size simple chair (its seat is as high as the figures' knees), white floor and background"

SEED_REV = 2        # raise when the seed wording is improved: unedited entries are updated, their picture set aside

SEED = [
    # ---- romantic and everyday closeness (all ages)
    {"id": "standing-embrace", "title": "Standing embrace", "rating": "all_ages",
     "blocking": "Two figures stand face to face, close together. Each has both arms around the other: A's arms "
                 "wrap around B's back, B's arms wrap around A's waist. Their heads rest side by side, A's chin on "
                 "B's shoulder. Feet planted, slightly apart.",
     "camera": ["front-right quarter view", "eye-level shot", "medium shot"]},
    {"id": "standing-kiss", "title": "Standing kiss", "rating": "all_ages",
     "blocking": "Two figures stand facing each other in profile, almost touching. A's left hand rests on B's "
                 "cheek and A's right hand on B's waist; B's hands rest on A's upper arms. Heads tilted towards "
                 "each other so the faces meet.",
     "camera": ["right side view", "eye-level shot", "medium shot"]},
    {"id": "sofa-cuddle", "title": "Cuddling on a sofa", "rating": "all_ages",
     "blocking": "Both figures sit side by side on a plain low bench. A sits upright at the left end; B leans "
                 "sideways against A's chest, head on A's shoulder. A's right arm is around B's shoulders; B's left "
                 "hand rests on A's knee. Legs side by side, feet on the floor.",
     "camera": ["front view", "eye-level shot", "medium shot"]},
    {"id": "lap-hug", "title": "Sitting on a lap, face to face", "rating": "all_ages",
     "blocking": "A sits upright on a plain chair, both feet on the floor. B sits across A's lap facing A, B's bent "
                 "knees on either side of A's hips, B's shins resting on the seat. B's arms are around A's neck; A's "
                 "arms are around B's waist. Chests touching, foreheads close. Each figure has exactly two legs.",
     "camera": ["right side view", "eye-level shot", "medium shot"]},
    {"id": "lying-side-by-side", "title": "Lying side by side", "rating": "all_ages",
     "blocking": "Both figures lie on their backs on a plain flat mat, side by side, shoulders and hips touching, heads "
                 "turned towards each other. A's right hand and B's left hand are joined between them. Each "
                 "figure's two legs lie straight and together.",
     "camera": ["front view", "elevated shot", "wide shot"]},
    {"id": "spooning-rest", "title": "Resting, one curled behind the other", "rating": "all_ages",
     "blocking": "Both figures lie on their left sides on a plain mat, facing the same way. B lies in front, knees "
                 "slightly bent. A lies close behind, chest against B's back, A's right arm over B's waist, A's "
                 "knees tucked behind B's knees. Heads on the same level.",
     "camera": ["front view", "elevated shot", "medium shot"]},
    # ---- adult
    {"id": "missionary", "title": "Face to face, one on top", "rating": "adult",
     "blocking": "B lies on the back on a plain flat mat, knees bent and apart, feet on the mat. A kneels between "
                 "B's legs and leans forward over B, weight on A's forearms placed either side of B's shoulders. "
                 "Chests close, faces close, both heads clearly visible. B's arms around A's back.",
     "camera": ["right side view", "elevated shot", "medium shot"]},
    {"id": "cowgirl", "title": "Sitting astride, facing", "rating": "adult",
     "blocking": "B lies on the back on a plain flat mat. A sits astride B's hips facing B, knees on the mat either "
                 "side of B's waist, torso upright. A's hands rest on B's chest; B's hands hold A's hips.",
     "camera": ["right side view", "eye-level shot", "medium shot"]},
    {"id": "reverse-cowgirl", "title": "Sitting astride, facing away", "rating": "adult",
     "blocking": "B lies on the back on a plain flat mat. A sits astride B's hips facing away from B, knees on the "
                 "mat either side of B, back upright, hands resting on B's shins or on the mat. B's hands hold A's "
                 "hips.",
     "camera": ["front-right quarter view", "eye-level shot", "medium shot"]},
    {"id": "from-behind-kneeling", "title": "Kneeling, one behind the other", "rating": "adult",
     "blocking": "A kneels on hands and knees on a plain flat mat, back level, head up. B kneels upright directly "
                 "behind A, thighs against the back of A's thighs, both hands on A's hips.",
     "camera": ["right side view", "eye-level shot", "wide shot"]},
    {"id": "standing-from-behind", "title": "Standing, one behind the other", "rating": "adult",
     "blocking": "A stands bent forward at the waist, both hands braced flat on a plain wall in front, feet apart. "
                 "B stands directly behind A, one hand on A's hip, the other on A's shoulder, knees slightly bent.",
     "camera": ["right side view", "eye-level shot", "wide shot"]},
    {"id": "spooning", "title": "Lying on their sides, one behind the other", "rating": "adult",
     "blocking": "Both figures lie on their left sides on a plain flat mat, facing the same way. A lies close behind "
                 "B, chest against B's back, A's right arm over B's waist, A's hips against B's hips, A's top knee "
                 "over B's thigh. Both heads visible.",
     "camera": ["front view", "elevated shot", "medium shot"]},
    {"id": "side-by-side-head-to-toe", "title": "Lying head to toe", "rating": "adult",
     "blocking": "Both figures lie on their sides on a plain flat mat, head to toe: A's head by B's hips and B's "
                 "head by A's hips. Each one's arms rest around the other's thighs. Both complete bodies are "
                 "clearly visible and separate.",
     "camera": ["front view", "elevated shot", "wide shot"]},
    {"id": "kneeling-over-face", "title": "One kneeling over the other's head", "rating": "adult",
     "blocking": "B lies on the back on a plain flat mat, head on a pillow. A kneels above B's head, one knee on "
                 "each side of B's head, torso leaning forward, hands on the wall or headboard ahead. B's hands "
                 "rest on A's thighs.",
     "camera": ["right side view", "eye-level shot", "wide shot"]},
    {"id": "seated-embrace", "title": "Seated, wrapped around each other", "rating": "adult",
     "blocking": "A sits cross-legged on a plain flat mat, back upright. B sits on A's lap facing A, legs wrapped "
                 "around A's waist, arms around A's shoulders; A's arms hold B's back. Faces side by side.",
     "camera": ["right side view", "eye-level shot", "medium shot"]},
    {"id": "face-down", "title": "Lying face down, one on top", "rating": "adult",
     "blocking": "B lies face down on a plain flat mat, legs together, head turned to the side on the cheek, arms "
                 "stretched above the head. A lies on top of B lengthways, weight on A's forearms either side of "
                 "B's shoulders, A's legs outside B's legs. Both heads visible.",
     "camera": ["right side view", "elevated shot", "medium shot"]},
    # ---- more everyday closeness (all ages)
    {"id": "hug-from-behind", "title": "Hug from behind", "rating": "all_ages",
     "blocking": "A stands facing forward, relaxed. B stands directly behind A, both arms wrapped around A's waist, "
                 "chin resting on A's shoulder, cheek against A's cheek. A's hands rest on B's forearms.",
     "camera": ["front-right quarter view", "eye-level shot", "medium shot"]},
    {"id": "slow-dance", "title": "Slow dance", "rating": "all_ages",
     "blocking": "Two figures stand very close, chest almost touching, facing each other. A's right hand holds B's left "
                 "hand out to the side at shoulder height; A's left hand rests on B's waist; B's right hand rests on "
                 "A's shoulder. Heads tilted towards each other, A's feet between B's feet.",
     "camera": ["front view", "eye-level shot", "wide shot"]},
    {"id": "bridal-carry", "title": "Carrying in the arms", "rating": "all_ages",
     "blocking": "A stands upright on the floor, feet apart, holding B across the arms: one arm under B's knees, the "
                 "other behind B's back. B is lifted off the floor, B's legs hang over A's arm, B's near arm around "
                 "A's neck, B's head near A's shoulder. No stand, no pole.",
     "camera": ["right side view", "eye-level shot", "wide shot"]},
    {"id": "piggyback", "title": "Piggyback", "rating": "all_ages",
     "blocking": "A stands leaning slightly forward, hands holding B's thighs. B is on A's back, arms around A's "
                 "shoulders, legs wrapped around A's hips, head beside A's head.",
     "camera": ["right side view", "eye-level shot", "wide shot"]},
    {"id": "kiss-lying-down", "title": "Kiss lying down", "rating": "all_ages",
     "blocking": "A lies flat on the back on a plain flat mat, legs straight and together. B lies on one side right "
                 "next to A, body touching A's side, propped on one elbow, legs straight and together, the other hand "
                 "on A's chest. Heads close and tilted so the faces meet.",
     "camera": ["front view", "elevated shot", "medium shot"]},
    {"id": "wall-kiss", "title": "Kiss against a wall", "rating": "all_ages",
     "blocking": "A stands with the back against a plain wall. B stands facing A, close, one hand flat on the wall "
                 "beside A's head, the other hand on A's waist. A's hands rest on B's shoulders. Heads tilted "
                 "towards each other.",
     "camera": ["right side view", "eye-level shot", "medium shot"]},
    # ---- more settings (adult)
    {"id": "counter-seated", "title": "Sitting on a counter, one standing between", "rating": "adult",
     "setting": _COUNTER,
     "blocking": "A sits on the counter edge, knees apart, feet hanging, arms around B's shoulders. B stands "
                 "between A's knees facing A, body touching A, hands on A's hips.",
     "camera": ["right side view", "eye-level shot", "medium shot"]},
    {"id": "wall-lifted", "title": "Standing against a wall, one lifted", "rating": "adult",
     "setting": _WALL,
     "blocking": "A's back is against the wall, A's legs wrapped around B's waist, arms around B's shoulders. B "
                 "stands facing A, holding A's thighs, feet apart, knees slightly bent.",
     "camera": ["right side view", "eye-level shot", "wide shot"]},
    {"id": "bed-edge", "title": "At the edge of a bed", "rating": "adult",
     "setting": _BED,
     "blocking": "A lies on the back at the edge of the bed, legs over the edge, knees bent, feet on the floor, "
                 "arms above the head. B stands at the edge between A's legs, leaning forward, hands on A's hips.",
     "camera": ["right side view", "elevated shot", "wide shot"]},
    {"id": "chair-bent-over", "title": "Bent over a chair, one behind", "rating": "adult",
     "setting": _CHAIR,
     "blocking": "A stands bent forward at the waist, forearms on the chair back, feet apart. B stands directly "
                 "behind A, B's body touching A's back and hips, one hand on A's hip, the other on A's shoulder, "
                 "knees slightly bent. The chair is full size and stands in front of A.",
     "camera": ["right side view", "eye-level shot", "wide shot"]},
    {"id": "kneeling-standing", "title": "One kneeling in front of the other standing", "rating": "adult",
     "blocking": "B stands upright with the back against a plain wall, feet apart, one hand resting on A's head. A "
                 "kneels on both knees directly in front of B, close, A's body touching B's legs, A's face at the level "
                 "of B's hips, A's hands on B's thighs. Both heads and all limbs clearly visible and separate.",
     "camera": ["right side view", "eye-level shot", "medium shot"]},
    # ---- in and around a car (adult). `setting` replaces the plain white floor in the picture prompt.
    {"id": "car-front-seat-astride", "title": "Car: astride on the driver's seat, facing", "rating": "adult",
     "setting": _CAR_IN,
     "blocking": "B sits upright in the driver's seat, back against it, hands on A's hips. A sits astride B's lap "
                 "facing B, A's two knees on the seat either side of B's thighs, A's head bent under the roof, A's "
                 "hands on the seat back either side of B's head. Exactly two figures: four legs in total, two "
                 "belonging to each.",
     "camera": ["right side view", "eye-level shot", "medium shot"]},
    {"id": "car-front-seat-facing-away", "title": "Car: on the lap, facing the windshield", "rating": "adult",
     "setting": _CAR_IN,
     "blocking": "B sits in the driver's seat, back against it, hands on A's waist. A sits on B's lap facing away "
                 "from B, towards the windshield, feet on the floor either side of B's knees, one hand on the "
                 "dashboard, the other behind B's neck.",
     "camera": ["front-right quarter view", "eye-level shot", "medium shot"]},
    {"id": "car-back-seat-lying", "title": "Car: lying on the back seat, one on top", "rating": "adult",
     "setting": _CAR_IN,
     "blocking": "B lies on the back along the rear bench, head on the armrest, one knee bent up, the other foot "
                 "on the floor. A kneels on the bench between B's legs, leaning forward, weight on one forearm "
                 "beside B's shoulder, the other hand on the door.",
     "camera": ["right side view", "elevated shot", "medium shot"]},
    {"id": "car-back-seat-astride", "title": "Car: sitting astride on the back seat", "rating": "adult",
     "setting": _CAR_IN,
     "blocking": "B sits upright on the rear bench, back against it, hands on A's hips. A sits astride B's lap "
                 "facing B, knees on the bench either side of B, head bent under the roof, hands on the seat back "
                 "behind B's shoulders.",
     "camera": ["right side view", "eye-level shot", "medium shot"]},
    {"id": "car-back-seat-spooning", "title": "Car: lying on their sides on the back seat", "rating": "adult",
     "setting": _CAR_IN,
     "blocking": "Both figures lie on their sides on the rear bench facing the same way, knees bent. A lies close "
                 "behind B, chest against B's back, A's arm over B's waist. Both heads visible, resting on the "
                 "armrest.",
     "camera": ["front-right quarter view", "elevated shot", "medium shot"]},
    {"id": "car-hood-bent-over", "title": "Car: bent over the hood, one behind", "rating": "adult",
     "setting": _CAR_OUT,
     "blocking": "A stands bent forward at the waist with both forearms flat on the car's bonnet (hood), which is "
                 "waist high, feet apart, head up. B stands directly behind A, B's body touching A's back and hips, one "
                 "hand on A's hip, the other on A's back, knees slightly bent.",
     "camera": ["right side view", "eye-level shot", "wide shot"]},
    {"id": "car-door-standing", "title": "Car: standing against the car door", "rating": "adult",
     "setting": _CAR_OUT,
     "blocking": "A stands with the back against the car door, one foot on the ground, the other leg bent "
                 "around B's hip. B stands facing A, pressed close, one hand on the car beside A's head, the other "
                 "hand under A's raised thigh. A's arms around B's shoulders.",
     "camera": ["right side view", "eye-level shot", "wide shot"]},
]


def folder() -> Path:
    f = config.DATA / "poses"
    f.mkdir(parents=True, exist_ok=True)
    if not (f / "poses.json").is_file():
        _write(f, [_entry(e) for e in SEED])
    else:        # poses added to SEED in a newer version are appended; nothing already there is touched
        entries = json.loads((f / "poses.json").read_text(encoding="utf-8"))
        have = {e["id"] for e in entries}
        new = [_entry(e) for e in SEED if e["id"] not in have]
        seeds = {e["id"]: e for e in SEED}
        changed = False
        for e in entries:        # better seed wording reaches entries the user never edited
            sd = seeds.get(e["id"])
            if sd and not e.get("edited") and int(e.get("rev", 1)) < SEED_REV:
                e.update(_entry(sd) | {"rev": SEED_REV})
                _set_aside(f, e["id"])
                changed = True
        if new or changed:
            _write(f, entries + new)
    return f


def _set_aside(f: Path, pid: str) -> None:
    img = f / f"{pid}.png"
    if img.is_file():                # the old picture is kept, never deleted
        shutil.move(str(img), str(f / f"{pid}.{int(img.stat().st_mtime)}.png.old"))


def _entry(e: dict) -> dict:
    return dict(e, camera=dict(zip(("view", "elevation", "distance"), e["camera"])), people=2, notes="", sig="",
                rev=SEED_REV)


def _write(f: Path, entries: list[dict]) -> None:
    tmp = f / "poses.json.tmp"
    tmp.write_text(json.dumps(entries, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(f / "poses.json")


def list_all() -> list[dict]:
    f = folder()
    out = []
    for e in json.loads((f / "poses.json").read_text(encoding="utf-8")):
        e["has_image"] = image(e["id"]) is not None
        out.append(e)
    return out


def get(pid: str) -> dict | None:
    return next((e for e in list_all() if e["id"] == pid), None)


def image(pid: str) -> Path | None:
    p = folder() / f"{pid}.png"
    return p if p.is_file() else None


NEGATIVE = ("extra limbs, extra arms, extra legs, extra hands, extra feet, third figure, third mannequin, extra "
            "person, duplicate head, merged bodies, fused bodies, floating limbs, display stand, pole, human skin, "
            "human face, hair, clothes, text, watermark")


def prompt(e: dict) -> str:
    c = e.get("camera") or {}
    people = int(e.get("people", 2) or 2)
    return ("Pose reference: exactly two plain light-grey wooden artist's mannequins with smooth featureless heads "
            "and jointed limbs, no faces, no hair, no clothes, no anatomical detail, "
            f"{e.get('setting') or 'on a plain white floor against a white background'}. {e['blocking']} "
            f"Exactly {people} figures and no other figure. Each figure has exactly one head, two arms and two legs: "
            f"{2 * people} arms and {2 * people} legs in total, all clearly visible and separate. The two bodies "
            "are close together and touch at every contact point described, with no gap between them. "
            f"Camera: {c.get('view', 'front view')}, {c.get('elevation', 'eye-level shot')}, "
            f"{c.get('distance', 'medium shot')}. Even studio light. No text.")


def review_prompt(e: dict) -> str:
    """What the vision reviewer checks a drawn pose picture against."""
    return (prompt(e) + "\nCheck: exactly two mannequins (no third figure, no display stand); each has one head, two "
            "arms and two legs (count them); the bodies touch where described; the furniture or car is drawn at a "
            "believable size next to the figures (a car is far bigger than a person).")


def allowed(e: dict, adult_film: bool) -> bool:
    return e.get("rating") != "adult" or adult_film


def catalogue(adult_film: bool) -> str:
    """The planner's list of poses it may name in a shot's pose_id."""
    rows = [f"- {e['id']}: {e['title']} — {e['blocking'].split('.')[0]}." for e in list_all()
            if allowed(e, adult_film)]
    if not rows:
        return ""
    return ("\n\nPose library. When a shot shows one of these arrangements of two people, set the shot's `pose_id` to "
            "its id (the pose picture then fixes who is where). Still write each person's blocking and contact.\n"
            + "\n".join(rows))


def problems(e: dict) -> list[str]:
    out = []
    if not _ID.match(str(e.get("id", ""))):
        out.append("id: lowercase letters, digits and dashes (2-41 characters)")
    if e.get("rating") not in ("all_ages", "adult"):
        out.append("rating must be all_ages or adult")
    if len(str(e.get("blocking", "")).strip()) < 20:
        out.append("blocking: describe the arrangement (torso, each limb, where they touch)")
    c = e.get("camera") or {}
    if c.get("view") not in QMA_VIEWS or c.get("elevation") not in QMA_ELEVATIONS or c.get("distance") not in QMA_DISTANCES:
        out.append("camera: pick a view, an elevation and a distance from the lists")
    return out


def save(entry: dict) -> dict:
    """Add or change an entry. A changed arrangement or camera drops the old picture's claim (it is made again)."""
    f = folder()
    entries = json.loads((f / "poses.json").read_text(encoding="utf-8"))
    old = next((e for e in entries if e["id"] == entry.get("id")), None)
    e = {"id": entry["id"], "title": entry.get("title") or entry["id"], "rating": entry.get("rating", "all_ages"),
         "people": 2, "blocking": entry.get("blocking", "").strip(), "camera": entry.get("camera") or {},
         "notes": entry.get("notes", ""), "sig": (old or {}).get("sig", ""), "edited": True,
         "rev": (old or {}).get("rev", SEED_REV)}
    if (old or {}).get("review"):
        e["review"] = old["review"]
    if entry.get("setting", (old or {}).get("setting")):
        e["setting"] = entry.get("setting", (old or {}).get("setting"))
    probs = problems(e)
    if probs:
        raise ValueError("; ".join(probs))
    if old and old.get("rating") == "adult":
        e["rating"] = "adult"                       # an adult pose stays adult
    if old and (old["blocking"] != e["blocking"] or old.get("camera") != e["camera"]
                or old.get("setting") != e.get("setting")):
        e["sig"] = ""
        img = f / f"{e['id']}.png"
        if img.is_file():                           # keep the old picture aside, never delete it
            shutil.move(str(img), str(f / f"{e['id']}.{int(img.stat().st_mtime)}.png.old"))
    entries = [x for x in entries if x["id"] != e["id"]] + [e]
    _write(f, entries)
    return e


def save_image(pid: str, src: Path, review: dict | None = None) -> Path:
    f = folder()
    dst = f / f"{pid}.png"
    if dst.is_file():
        shutil.move(str(dst), str(f / f"{pid}.{int(dst.stat().st_mtime)}.png.old"))
    shutil.copyfile(src, dst)
    entries = json.loads((f / "poses.json").read_text(encoding="utf-8"))
    for e in entries:
        if e["id"] == pid:
            e["sig"] = file_hash(dst)
            e["review"] = review
    _write(f, entries)
    return dst
