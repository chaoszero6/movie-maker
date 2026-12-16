"""Qwen Image 2.1 jobs: character sheets, location plates, shot keyframes."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Callable

from . import workflows
from .comfy import Comfy
from .schema import Character, Location, Plan, Scene, Shot, end_blocking


class GraphRefused(RuntimeError):
    """A graph names a missing model, or a LoRA this project may not use. Not queued."""


_SCENE_WORDS = {"light", "lit", "lighting", "lamp", "lamps", "lantern", "candle", "candles", "fire", "flame",
                "flames", "sun", "sunlight", "moon", "moonlight", "window", "windows", "room", "interior", "exterior",
                "shadow", "shadows", "bedroom", "kitchen", "street", "village", "courtyard", "house", "home"}


def _look_only(style: str, plan: Plan | None = None) -> str:
    """The film style for a studio reference picture: its look only. Sentences that name a light, a place or one of
    the film's props or locations are left out, so a lamp or a room in the style is not painted into a sheet."""
    names = set()
    if plan is not None:
        for x in list(plan.locations) + list(getattr(plan, "props", [])):
            names |= {w for w in re.findall(r"[a-z]+", x.name.lower()) if len(w) > 3}
    keep = []
    for part in re.split(r"[.;:,](?:\s+|$)", style or ""):
        words = set(re.findall(r"[a-z]+", part.lower()))
        if part.strip() and not words & (_SCENE_WORDS | names):
            keep.append(part.strip())
    return (", ".join(keep) + ".") if keep else ""


def face_sheet(c: Character | None, on: bool) -> bool:
    """This person's sheet is a face close-up and the prompts say their body and clothes (render.character_sheet=face).
    An animal or other creature keeps a whole-body sheet: its body is its look."""
    return bool(on and c is not None and not c.creature)


def character_prompt(plan: Plan, c: Character, rev: int = 1, look_only: bool = False, face_only: bool = False) -> str:
    age = f"{c.age}-year-old " if c.age is not None else ""
    if look_only:
        plan = plan.model_copy(update={"style": _look_only(plan.style, plan)})
    if c.creature:                   # an animal: no "person", no age, no arms at the sides
        size = (f", {c.height_cm} cm tall" if c.height_cm else "") + (f", {c.body}" if c.body else "")
        return (f"{plan.style}\nCharacter reference picture of {c.name}: {c.description.rstrip('.')}{size}. "
                f"{f'Wearing only {c.wardrobe.rstrip(chr(46))}. ' if c.wardrobe else ''}Standing upright in a natural resting pose, facing the "
                f"camera, the whole body from head to feet in the frame, relaxed neutral expression. Plain light grey studio background, soft "
                f"even lighting, sharp focus. Only this one character in the picture. No text.")
    if face_sheet(c, face_only):     # no body, height or wardrobe here: those come from the keyframe prompts
        return (f"{plan.style}\nExtreme close-up portrait photo of the face of {c.name}, a {age}person: {c.description}. "
                f"The face fills the whole frame, from the top of the hair to just below the chin, facing the camera, "
                f"eyes open, relaxed neutral expression. The frame ends at the neck: no shoulders, no body, no hands, no "
                f"jewellery. Plain light grey studio background, soft even lighting, sharp focus on the eyes and skin. "
                f"Only this one person in the picture. No text.")
    if rev >= 2:      # height and body are fixed too, and the whole body is shown so proportions are seen
        size = (f", {c.height_cm} cm tall" if c.height_cm else "") + (f", {c.body}" if c.body else "")
        return (f"{plan.style}\nCharacter reference portrait of {c.name}, a {age}person: {c.description}{size}. "
                f"Wearing {c.wardrobe or 'their everyday clothes'}. Standing, facing the camera, full body from "
                f"head to feet, relaxed neutral expression, arms at the sides. Plain light grey studio background, "
                f"soft even lighting, sharp focus on the face. Only this one person in the picture. No text.")
    return (f"{plan.style}\nCharacter reference portrait of {c.name}, a {age}person: {c.description}. "
            f"Wearing {c.wardrobe or 'their everyday clothes'}. Standing, facing the camera, framed from the head "
            f"to the knees, relaxed neutral expression, arms at the sides. Plain light grey studio background, soft "
            f"even lighting, sharp focus on the face. Only this one person in the picture. No text.")


REV = "~rev"          # the key suffix of a place's second picture, seen from the opposite side


def reverse_location_prompt(loc: Location) -> str:
    """The second picture of a place: the first one turned round by the Qwen multi-angle LoRA, so a reverse shot keeps
    the same room (furniture, heights, materials, light) instead of inventing one (idea from Filmworkbench, MIT)."""
    return (f"<qma> back view eye-level shot wide shot\nThe same place, {loc.name}, seen from the opposite side: the "
            f"same furniture at the same heights, the same materials, colours and light. Empty of people. No text.")


def location_prompt(plan: Plan, loc: Location) -> str:
    return (f"{plan.style}\nEstablishing shot of {loc.name}: {loc.description}. "
            f"Empty of people, wide angle, clear view of the whole place. No text.")


def prop_prompt(plan: Plan, prop) -> str:
    return (f"Product reference photo of {prop.name}: {prop.description}. Only this one object in the picture, whole "
            f"and centred, on a plain light grey studio background, soft even light, sharp focus. Nothing else: no "
            f"other objects, no furniture, no people, no hands. No text.\n{_look_only(plan.style, plan)}")


def keyframe_refs(plan: Plan, scene: Scene, shot: Shot) -> list[tuple[str, str]]:
    """[(ref key, label)] in <image1>.. order: the shot's characters, its location, then its props."""
    out = [(f"character:{cid}", plan.character(cid).name) for cid in shot.characters if plan.character(cid)]
    loc = plan.shot_location(scene, shot)
    if loc and getattr(shot, "reverse_view", False):      # the other side of the place (render.location_views 2)
        out.append((f"location:{loc.id}{REV}", f"{loc.name}, seen from the other side"))
    elif loc:
        out.append((f"location:{loc.id}", loc.name))
    out += [(f"prop:{x}", plan.prop(x).name) for x in getattr(shot, "props", []) if plan.prop(x)]
    return out[:16]


def blocking_text(b) -> str:
    """One person's starting position as a sentence fragment: 'frame left, sitting on the left end of the sofa,
    facing Arjun, holding a cup in the right hand'. Empty parts are skipped."""
    where = " ".join(x for x in (b.posture, b.place) if x)
    hold = ", ".join(x for x in (f"holding {b.holding_left} in the left hand" if b.holding_left else "",
                                 f"holding {b.holding_right} in the right hand" if b.holding_right else "") if x)
    parts = [b.frame, f"seen {b.visible}" if getattr(b, "visible", "") else "", where,
             f"facing {b.facing}" if b.facing else "", hold]
    text = ", ".join(p for p in parts if p)
    return f"{text}; {b.contact}" if b.contact and text else (b.contact or text)


_HIDDEN = re.compile(r"\b(legs|feet|shoes|knees|from behind|back to (?:the )?camera|face (?:is )?(?:hidden|out of "
                     r"(?:the )?frame|not visible))\b", re.I)
_REVEAL = re.compile(r"\b(tilts? up|tilting up|pans? up|panning up|cranes? up|rises? (?:up )?to|reveal\w*|"
                     r"turns? (?:a)?round to (?:face )?the camera)\b", re.I)


def reveals(plan: Plan, shot: Shot) -> list[str]:
    """Ids of the people whose face is not in the first frame but comes into view during the shot (the camera tilts
    up from the legs, someone turns round). Uses face_visible when the plan sets it, else the words of the prompts."""
    ends = {b.character: b for b in shot.blocking_end}
    flagged = [b for b in shot.blocking if b.face_visible is not None]
    if flagged:
        return [b.character for b in flagged if b.face_visible is False and b.character in shot.characters
                and (ends.get(b.character) is None or ends[b.character].face_visible is not False)
                and plan.character(b.character)]
    start = " ".join([shot.keyframe_prompt] + [f"{b.visible} {b.posture}" for b in shot.blocking])
    if _REVEAL.search(shot.video_prompt) and _HIDDEN.search(start):
        return [c for c in shot.characters if plan.character(c)]
    return []


def end_text(shot: Shot) -> str:
    """What the last frame shows: the planner's end_keyframe_prompt, else the shot's action."""
    return shot.end_keyframe_prompt.strip() or (f"The last frame of the shot, after this action: "
                                                f"{shot.video_prompt.strip()}")


def end_keyframe_prompt(plan: Plan, scene: Scene, shot: Shot, text: str, triggers: str = "", rev: int = 2,
                        same_shot: bool = True, at_s: float | None = None, clothes_first: bool = False,
                        with_frame: bool = True, face_only: bool = False) -> str:
    """The prompt of a shot's painted LAST frame (or, with `at_s`, a frame that many seconds in): everyone where
    blocking_end puts them, faces from their sheets, and the shot's first frame (the last picture given) for the
    place, light and clothes."""
    blocks = end_blocking(shot) if at_s is None else shot.blocking
    end_shot = shot.model_copy(update={"blocking": blocks, "keyframe_prompt": text})
    n = len(keyframe_refs(plan, scene, shot)) + 1
    names = [plan.character(c).name for c in reveals(plan, shot)] if at_s is None else []
    face = (f" {' and '.join(names)}'s face is fully visible now, exactly as in their picture." if names else "")
    moment = "at the END of the shot" if at_s is None else f"{at_s:g} seconds into the shot"
    changed = clothes_first and any(gs for _, _, gs in changed_clothes(plan, shot, blocks))
    keep = ("keep its place, light and colours, but NOT its clothes: the clothes are now as written above"
            if changed else "keep its place, light, colours and everyone's clothes")
    if not with_frame:
        return (keyframe_prompt(plan, scene, end_shot, text, triggers, max(rev, 2), clothes_first, face_only) +
                f"\nShow the moment {moment}.{face}")
    return (keyframe_prompt(plan, scene, end_shot, text, triggers, max(rev, 2), clothes_first, face_only) +
            (f"\n<image{n}> is the FIRST frame of this same shot" if same_shot else
             f"\n<image{n}> is an earlier frame of this same scene") +
            f": {keep}; show the moment {moment}.{face}")


def is_contact(shot: Shot) -> bool:
    """True when anyone in the shot touches someone (the anatomy-risky shots)."""
    return any(b.contact.strip() for b in shot.blocking)


def _height_line(plan: Plan, shot: Shot) -> str:
    tall = sorted(((plan.character(c).height_cm, plan.character(c).name) for c in shot.characters
                   if plan.character(c) and plan.character(c).height_cm), reverse=True)
    if len(tall) < 2 or tall[0][0] == tall[-1][0]:
        return ""
    return f"{tall[0][1]} is about {tall[0][0] - tall[-1][0]} cm taller than {tall[-1][1]}."


def _attire(c: Character, b, rev: int, face_only: bool = False) -> str:
    """What a person wears in this shot: the shot's own attire; else (prompt_rev 3+) their usual wardrobe. With a
    face sheet the text is the only source of the clothes, so there is always an answer."""
    if b is not None and b.attire.strip():
        return b.attire.strip().rstrip(".")
    if face_sheet(c, face_only):
        return c.wardrobe.strip().rstrip(".") or "their everyday clothes"
    return c.wardrobe.strip().rstrip(".") if rev >= 3 and c.wardrobe else ""


from .schema import GARMENTS as _GARMENTS, worn_garments  # noqa: E402


def _garments(text: str) -> list[str]:
    words = re.findall(r"[a-z-]+", (text or "").lower())
    return [g for g in _GARMENTS if g in words]


def removed_garments(c: Character, attire: str) -> list[str]:
    """Garments of the usual wardrobe that the shot's attire no longer has (or says 'no X' / 'without X' about)."""
    worn = (attire or "").split(";")[0].lower()
    gone = set(re.findall(r"\b(?:no|without)\s+(?:the\s+|her\s+|his\s+)?([a-z-]+)", worn))
    keep = worn_garments(attire)
    out = [g for g in _garments(c.wardrobe) if g not in keep]
    return list(dict.fromkeys(out + [g for g in gone if g in _GARMENTS]))


def worn_only(text: str, gone) -> str:
    """`text` without the clauses that name a removed garment ('…, the saree pooled at her feet')."""
    kept = [p for p in re.split(r",\s*|;\s*|\band\b(?=\s+(?:the|her|his|a)\b)", text or "")
            if p.strip() and not set(_garments(p)) & set(gone)]
    return ", ".join(p.strip() for p in kept) or "nothing"


def changed_clothes(plan: Plan, shot: Shot, blocks=None, face_only: bool = False) -> list[tuple[Character, str, list[str]]]:
    """(person, what they wear, garments they no longer wear) for everyone whose clothes differ from their sheet:
    those with an attire, and with face sheets everybody (in their usual wardrobe when there is no attire)."""
    out = []
    for b in (shot.blocking if blocks is None else blocks):
        c = plan.character(b.character)
        if c and b.attire.strip() and b.character in shot.characters:
            out.append((c, b.attire.strip().rstrip("."), removed_garments(c, b.attire)))
    said = {c.id for c, _, _ in out}
    for cid in shot.characters if face_only else []:
        c = plan.character(cid)
        if face_sheet(c, face_only) and cid not in said:
            out.append((c, _attire(c, None, 3, True), []))
    return out


def clothes_line(plan: Plan, shot: Shot, blocks=None, face_only: bool = False) -> str:
    """Said right after the framing, when clothes differ from the sheets (the usual outfit, or none at all)."""
    parts = []
    for c, worn, gone in changed_clothes(plan, shot, blocks, face_only):
        if gone:     # name only what is still worn; a clause about a removed garment would paint it back on
            worn = worn_only(worn, gone)
            parts.append(f"{c.name} wears {worn}; the {', the '.join(gone)} {'is' if len(gone) == 1 else 'are'} "
                         f"OFF the body" + ("." if face_sheet(c, face_only) else f" — not the outfit in {c.name}'s picture."))
        elif face_sheet(c, face_only):     # their picture shows no outfit to warn about
            parts.append(f"{c.name} wears {worn}.")
        else:
            parts.append(f"{c.name} wears {worn} — not the outfit in {c.name}'s picture.")
    return ("Clothes in this picture: " + " ".join(parts)) if parts else ""


_SIZES = [  # (words the planner wrote, what to tell the image model first)
    (r"extreme close[- ]?up", "Extreme close-up: only part of the face or one detail fills the whole frame."),
    (r"medium close[- ]?up", "Medium close-up: head and shoulders fill the frame, the chest cut off by the bottom edge."),
    (r"close[- ]?up", "Close-up framing: the faces and upper bodies fill the frame, tight and near. No full-body "
                      "view, no wide room, no feet."),
    (r"medium (wide|full)", "Medium-wide framing: the people from the knees up, with some of the room around them."),
    (r"medium shot|waist[- ]up", "Medium shot framing: the people from the waist up fill the frame."),
    (r"(extreme |very )?wide|long shot|full[- ]body|establishing",
     "Wide framing: both people in full, small in the frame, with the room around them."),
]


def framing_line(shot: Shot, text: str) -> str:
    """The shot size, said FIRST in the keyframe prompt (the model weighs the start most): from the shot's camera
    when it has one, else from the size the planner wrote at the start of its keyframe_prompt."""
    head = text.strip()[:140].lower()
    if shot.camera is not None and shot.start == "cut":
        head = shot.camera.distance.lower() + " " + head
    best = None                                    # the size named first wins ("Medium shot ... closer in")
    for pat, line in _SIZES:
        m = re.search(pat, head)
        if m and (best is None or m.start() < best[0]):
            best = (m.start(), line)
    return best[1] if best else ""


def keyframe_prompt(plan: Plan, scene: Scene, shot: Shot, text: str, triggers: str = "", rev: int = 1,
                    clothes_first: bool = False, face_only: bool = False) -> str:
    refs = keyframe_refs(plan, scene, shot)
    if face_only:         # the sheets show no body and no outfit: both must be in the text
        rev = max(rev, 3)
    first = clothes_line(plan, shot, face_only=face_only) if clothes_first else ""
    if clothes_first:   # the person lines must not name a garment that is off the body, even "pooled at her feet"
        clean = []
        for b in shot.blocking:
            c = plan.character(b.character)
            gone = removed_garments(c, b.attire) if c and b.attire.strip() else []
            if gone:
                b = b.model_copy(update={f: worn_only(getattr(b, f), gone) for f in
                                         ("attire", "posture", "place", "holding_left", "holding_right", "contact")
                                         if getattr(b, f)})
            clean.append(b)
        shot = shot.model_copy(update={"blocking": clean})
    lines = []
    people = [(i, lbl) for i, (k, lbl) in enumerate(refs, 1) if k.startswith("character:")]
    places = [(i, lbl) for i, (k, lbl) in enumerate(refs, 1) if k.startswith("location:")]
    blocks = {b.character: b for b in shot.blocking}
    for (i, name), cid in zip(people, [c for c in shot.characters if plan.character(c)]):
        c = plan.character(cid)
        kind = "character" if c.creature else "person"
        if rev < 2:
            lines.append(f"{name} is the {kind} in <image{i}>.")
            continue
        who = ", ".join(x for x in (f"{c.age}-year-old" if c.age is not None and not c.creature else "",
                                    f"{c.height_cm} cm" if c.height_cm else "", c.body) if x)
        pos = blocking_text(blocks[cid]) if cid in blocks else ""
        worn = _attire(c, blocks.get(cid), rev, face_only)
        lines.append(f"{name}{f' ({who})' if who else ''} is the {kind} in <image{i}>{f': {pos}' if pos else ''}."
                     f"{f' {name} wears {worn}.' if worn else ''}")
    if rev >= 2 and _height_line(plan, shot):
        lines.append(_height_line(plan, shot))
    faces = [plan.character(cid).name for cid in shot.characters if face_sheet(plan.character(cid), face_only)]
    if people and all(plan.character(c).creature for c in shot.characters if plan.character(c)):
        lines.append("Keep the character exactly as in its picture: the same face, eyes, colours, body shape, proportions and outfit. "
                     "It appears once." if len(people) == 1 else
                     "Keep each character exactly as in its picture: the same face, eyes, colours, body shape, proportions and outfit. "
                     "Each character appears once.")
    elif faces:
        one = len(faces) == 1
        lines.append(f"The picture{'' if one else 's'} of {' and '.join(faces)} show{'s' if one else ''} only the face: keep "
                     "that face, its facial features, skin tone and hair exactly. The body, build and height are as "
                     "written here, with the same skin tone, and the clothes are exactly as written for this shot. Frame "
                     "the shot as described, not as a close-up like the picture. Each person appears once.")
        if len(faces) < len(people):
            lines.append("Keep everyone else exactly as in their picture.")
    elif people and any(b.attire.strip() for b in shot.blocking):
        lines.append("Keep each person's face, facial features, skin tone, hair and body exactly as in their "
                     "picture. Their clothes are exactly as written for this shot, which may differ from the "
                     "picture. Each person appears once.")
    elif people:
        lines.append("Keep each person exactly as in their picture: the same face, facial features, skin tone, "
                     "hair, body and outfit. Each person appears once.")
    for i, name in places:
        lines.append(f"The place is {name}, as shown in <image{i}>; keep its architecture, materials and colours.")
    gone = {g for _, _, gs in (changed_clothes(plan, shot) if clothes_first else []) for g in gs}
    for i, (k, name) in enumerate(refs, 1):
        if k.startswith("prop:"):
            off = gone & set(_garments(name))
            lines.append(f"{name} is the object in <image{i}>: keep its shape, size, colour and material." +
                         (" Nobody is wearing it now: it lies apart, off the body." if off else ""))
    style = f"Style: {plan.style}" if plan.style else ""
    return "\n".join(x for x in (framing_line(shot, text), first, " ".join(lines), text.strip(), style, triggers) if x)


def edit_prompt(edit: dict, who: Character | None = None) -> str:
    """The text of an image edit: what to change, and that the rest (and the person's identity) stays as it is."""
    text = (edit.get("prompt") or "").strip()
    kind = edit.get("kind", "inpaint")
    if kind == "zoom_out":
        return ("The same scene seen from further back: extend the surroundings naturally beyond the edges. "
                "Keep everything already in <image1> exactly as it is. " + text).strip()
    if kind == "zoom_in":
        return ("The same scene, closer. Keep every face, body and object exactly as in <image1>; redraw them "
                "sharper and in more detail. " + text).strip()
    if edit.get("erase"):     # the painted area was smeared away in <image1>: say so, so it is filled naturally
        line = (f"In <image1> a region was smeared into soft blurred colour. Repaint that blurred region so it looks "
                f"natural and sharp: {text}. Do not bring back what was there before. Everything outside the "
                f"blurred region stays exactly as it is.")
    else:
        line = f"Edit <image1> only inside the marked area: {text}. Everything else stays exactly as it is."
    if who is not None:
        look = ", ".join(x for x in (f"{who.age}-year-old" if who.age is not None else "", who.description) if x)
        line += (f" The person in the marked area is {who.name}{f' ({look})' if look else ''}, as in <image2>: "
                 f"keep the same face, identity, skin tone and hair; change only what was asked.")
    return line


def edit_job(comfy: Comfy, *, models: dict, edit: dict, prompt: str, negative: str, source: Path, mask: Path | None,
             refs: list[Path], steps: int, cfg: float, sampler: str, scheduler: str, seed: int, ref_resolution: int,
             extra_loras: list[dict], out: Path, label: str, on_event: Callable[[str, dict], None],
             check_graph: Callable[[dict], list[str]], subfolder: str, timeout: float = 1800) -> Path:
    """Run one inpaint / zoom edit (see workflows.qwen_edit) and save the result at `out`."""
    from PIL import Image
    with Image.open(source) as im:
        size = im.size
    src = comfy.upload_image(source, subfolder)
    msk = comfy.upload_image(mask, subfolder) if mask else None
    uploaded = [comfy.upload_image(p, subfolder) for p in refs]
    graph, save = workflows.qwen_edit(
        models=models, kind=edit["kind"], source=src, mask=msk, refs=uploaded, prompt=prompt, negative=negative,
        src_size=size, steps=steps, cfg=cfg, sampler=sampler, scheduler=scheduler, seed=seed,
        ref_resolution=ref_resolution, strength=float(edit.get("strength", 0.85)), grow=int(edit.get("grow", 16)),
        feather=int(edit.get("feather", 12)), zoom=float(edit.get("zoom", 1.3)), prefix=f"{subfolder}/edit",
        extra_loras=extra_loras, erase=bool(edit.get("erase")) and edit["kind"] == "inpaint" and not edit.get("whole"),
        box=edit.get("box"))
    problems = check_graph(graph)
    if problems:
        raise GraphRefused(f"{label}: " + "; ".join(problems))
    entry = comfy.run(graph, on_event, timeout=timeout, label=label)
    files = comfy.outputs(entry, save)
    if not files:
        raise RuntimeError(f"{label}: ComfyUI saved no image")
    return comfy.download(files[0], out)


def ideogram_prompt(edit: dict, who: Character | None = None) -> str:
    """The instruction for an Ideogram 4.6 edit. The magic prompt sees the picture (image 1) and any reference
    (image 2 = the person's sheet) but not the mask, so the instruction must name what changes."""
    text = (edit.get("prompt") or "").strip().rstrip(".")
    kind = edit.get("kind", "inpaint")
    if kind == "zoom_out":
        line = ("Fill the plain grey border around the picture by extending the same scene naturally beyond its edges: "
                "the same place, light and perspective, with no frame, border or seam. Keep the middle of the picture "
                "exactly as it is. Do not add any new people and do not repeat anyone already in the picture.")
    elif kind in ("zoom_in", "refine"):
        line = ("Make this picture sharp and finely detailed: crisp faces, eyes, hair, skin, hands and fabric. Keep the "
                "composition, every person, their pose, expression and clothing, and every object exactly as they are.")
    elif kind == "panorama":
        line = ("This is a 360-degree equirectangular panorama of one room in which only the middle is painted; the rest "
                "is plain grey. The painted middle is not a picture, a screen or a window: it is simply the part of the "
                "same room straight ahead. Paint the grey area by continuing that room all the way around the viewer: "
                "carry its walls, floor, ceiling, counters and light outward seamlessly from the painted part, with no "
                "frame, border or arch around it, one level horizon and correct equirectangular perspective. Vary what "
                "is on each wall; do not repeat the same shelf or object. Keep the painted part exactly as it is. "
                "Where the edge of the painted part cuts through a person or an object, continue them beyond it: the "
                "rest of each person's body, arms, legs, hands and clothes, in proportion, so nobody ends at that edge. "
                "Do not add any other people.")
    elif kind == "fill_view":
        line = ("Paint the plain grey area around the picture by continuing the same scene in the same perspective, "
                "light and style, with no frame, border or seam. Where the grey area cuts through a person, continue "
                "that same person: the rest of their body, arms, legs, hands and clothes, in proportion, so nobody "
                "ends at the edge. Keep the painted part exactly as it is.")
        line += f" {edit['people']}" if edit.get("people") else " Do not add any people who are not already in it."
    elif kind == "seam":
        line = ("This is a 360-degree equirectangular panorama with a visible vertical join in the middle. Blend the "
                "join so the scene continues seamlessly; keep everything else exactly as it is.")
    else:
        line = f"{text[:1].upper()}{text[1:]}." if text else ""
        line += " Keep everything else exactly as it is: the other people, faces, bodies, clothes, place and light."
    if text and kind in ("zoom_out", "zoom_in", "refine", "panorama", "seam", "fill_view"):
        line += f" {text[:1].upper()}{text[1:]}."
    if who is not None:
        look = ", ".join(x for x in (f"{who.age}-year-old" if who.age is not None else "", who.description) if x)
        line += (f" The person being changed is {who.name}{f' ({look})' if look else ''}, shown in image 2: keep "
                 f"their face, identity, skin tone and hair.")
    return line.strip()


def ideogram_job(comfy: Comfy, *, models: dict, kind: str, prompt: str, source: Path, mask: Path | None,
                 refs: list[Path], seed: int, strength: float, grow: int, feather: int, zoom: float,
                 box: list[float] | None, out: Path, label: str, on_event: Callable[[str, dict], None],
                 check_graph: Callable[[dict], list[str]], subfolder: str, timeout: float = 1800,
                 snapback: bool | None = None) -> tuple[Path, str]:
    """Run one Ideogram 4.6 edit (see workflows.ideogram_edit); (saved picture, the caption it was given)."""
    from PIL import Image
    with Image.open(source) as im:
        size = im.size
    src = comfy.upload_image(source, subfolder)
    msk = comfy.upload_image(mask, subfolder) if mask else None
    uploaded = [comfy.upload_image(p, subfolder) for p in refs]
    graph, save, cap = workflows.ideogram_edit(
        models=models, kind=kind, source=src, mask=msk, refs=uploaded, prompt=prompt, src_size=size, seed=seed,
        prefix=f"{subfolder}/edit", steps=int(models.get("steps", 12)), magic=bool(models.get("magic_prompt", True)),
        strength=strength, grow=grow, feather=feather, zoom=zoom, box=box,
        snapback=bool(models.get("snapback", True)) if snapback is None else snapback)
    problems = check_graph(graph)
    if problems:
        raise GraphRefused(f"{label}: " + "; ".join(problems))
    entry = comfy.run(graph, on_event, timeout=timeout, label=label)
    files = comfy.outputs(entry, save)
    if not files:
        raise RuntimeError(f"{label}: ComfyUI saved no image")
    caption = ""
    if cap:
        t = entry.get("outputs", {}).get(str(cap), {}).get("text")
        caption = (t[0] if isinstance(t, list) and t else t or "") if t else ""
    if not caption:
        caption = workflows.ideogram_caption(prompt) if not models.get("magic_prompt", True) else ""
    return comfy.download(files[0], out), caption


def image_job(comfy: Comfy, *, models: dict, prompt: str, negative: str, refs: list[Path], size: tuple[int, int],
              steps: int, cfg: float, sampler: str, scheduler: str, seed: int, ref_resolution: int,
              extra_loras: list[dict], out: Path, label: str, on_event: Callable[[str, dict], None],
              check_graph: Callable[[dict], list[str]], subfolder: str, timeout: float = 1800) -> Path:
    uploaded = [comfy.upload_image(p, subfolder) for p in refs]
    graph, save = workflows.qwen(models=models, prompt=prompt, negative=negative, refs=uploaded, width=size[0],
                                 height=size[1], steps=steps, cfg=cfg, sampler=sampler, scheduler=scheduler,
                                 seed=seed, ref_resolution=ref_resolution, prefix=f"{subfolder}/img",
                                 extra_loras=extra_loras)
    problems = check_graph(graph)
    if problems:
        raise GraphRefused(f"{label}: " + "; ".join(problems))
    entry = comfy.run(graph, on_event, timeout=timeout, label=label)
    files = comfy.outputs(entry, save)
    if not files:
        raise RuntimeError(f"{label}: ComfyUI saved no image")
    return comfy.download(files[0], out)
