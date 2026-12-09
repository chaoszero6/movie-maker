"""Qwen Image 2.1 jobs: character sheets, location plates, shot keyframes."""
from __future__ import annotations

from pathlib import Path
from typing import Callable

from . import workflows
from .comfy import Comfy
from .schema import Character, Location, Plan, Scene, Shot


class GraphRefused(RuntimeError):
    """A graph names a missing model, or a LoRA this project may not use. Not queued."""


def character_prompt(plan: Plan, c: Character, rev: int = 1) -> str:
    age = f"{c.age}-year-old " if c.age is not None else ""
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


def location_prompt(plan: Plan, loc: Location) -> str:
    return (f"{plan.style}\nEstablishing shot of {loc.name}: {loc.description}. "
            f"Empty of people, wide angle, clear view of the whole place. No text.")


def keyframe_refs(plan: Plan, scene: Scene, shot: Shot) -> list[tuple[str, str]]:
    """[(ref key, label)] in <image1>.. order: the shot's characters, then its location."""
    out = [(f"character:{cid}", plan.character(cid).name) for cid in shot.characters if plan.character(cid)]
    loc = plan.shot_location(scene, shot)
    if loc:
        out.append((f"location:{loc.id}", loc.name))
    return out[:16]


def blocking_text(b) -> str:
    """One person's starting position as a sentence fragment: 'frame left, sitting on the left end of the sofa,
    facing Arjun, holding a cup in the right hand'. Empty parts are skipped."""
    where = " ".join(x for x in (b.posture, b.place) if x)
    hold = ", ".join(x for x in (f"holding {b.holding_left} in the left hand" if b.holding_left else "",
                                 f"holding {b.holding_right} in the right hand" if b.holding_right else "") if x)
    parts = [b.frame, where, f"facing {b.facing}" if b.facing else "", hold]
    text = ", ".join(p for p in parts if p)
    return f"{text}; {b.contact}" if b.contact and text else (b.contact or text)


def is_contact(shot: Shot) -> bool:
    """True when anyone in the shot touches someone (the anatomy-risky shots)."""
    return any(b.contact.strip() for b in shot.blocking)


def _height_line(plan: Plan, shot: Shot) -> str:
    tall = sorted(((plan.character(c).height_cm, plan.character(c).name) for c in shot.characters
                   if plan.character(c) and plan.character(c).height_cm), reverse=True)
    if len(tall) < 2 or tall[0][0] == tall[-1][0]:
        return ""
    return f"{tall[0][1]} is about {tall[0][0] - tall[-1][0]} cm taller than {tall[-1][1]}."


def _attire(c: Character, b, rev: int) -> str:
    """What a person wears in this shot: the shot's own attire; else (prompt_rev 3+) their usual wardrobe."""
    if b is not None and b.attire.strip():
        return b.attire.strip().rstrip(".")
    return c.wardrobe.strip().rstrip(".") if rev >= 3 and c.wardrobe else ""


def keyframe_prompt(plan: Plan, scene: Scene, shot: Shot, text: str, triggers: str = "", rev: int = 1) -> str:
    refs = keyframe_refs(plan, scene, shot)
    lines = []
    people = [(i, lbl) for i, (k, lbl) in enumerate(refs, 1) if k.startswith("character:")]
    places = [(i, lbl) for i, (k, lbl) in enumerate(refs, 1) if k.startswith("location:")]
    blocks = {b.character: b for b in shot.blocking}
    for (i, name), cid in zip(people, [c for c in shot.characters if plan.character(c)]):
        if rev < 2:
            lines.append(f"{name} is the person in <image{i}>.")
            continue
        c = plan.character(cid)
        who = ", ".join(x for x in (f"{c.age}-year-old" if c.age is not None else "",
                                    f"{c.height_cm} cm" if c.height_cm else "", c.body) if x)
        pos = blocking_text(blocks[cid]) if cid in blocks else ""
        worn = _attire(c, blocks.get(cid), rev)
        lines.append(f"{name}{f' ({who})' if who else ''} is the person in <image{i}>{f': {pos}' if pos else ''}."
                     f"{f' {name} wears {worn}.' if worn else ''}")
    if rev >= 2 and _height_line(plan, shot):
        lines.append(_height_line(plan, shot))
    if people and any(b.attire.strip() for b in shot.blocking):
        lines.append("Keep each person's face, facial features, skin tone, hair and body exactly as in their "
                     "picture. Their clothes are exactly as written for this shot, which may differ from the "
                     "picture. Each person appears once.")
    elif people:
        lines.append("Keep each person exactly as in their picture: the same face, facial features, skin tone, "
                     "hair, body and outfit. Each person appears once.")
    for i, name in places:
        lines.append(f"The place is {name}, as shown in <image{i}>; keep its architecture, materials and colours.")
    style = f"Style: {plan.style}" if plan.style else ""
    return "\n".join(x for x in (" ".join(lines), text.strip(), style, triggers) if x)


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
        extra_loras=extra_loras, erase=bool(edit.get("erase")) and edit["kind"] == "inpaint" and not edit.get("whole"))
    problems = check_graph(graph)
    if problems:
        raise GraphRefused(f"{label}: " + "; ".join(problems))
    entry = comfy.run(graph, on_event, timeout=timeout, label=label)
    files = comfy.outputs(entry, save)
    if not files:
        raise RuntimeError(f"{label}: ComfyUI saved no image")
    return comfy.download(files[0], out)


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
