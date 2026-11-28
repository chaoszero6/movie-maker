#!/usr/bin/env python3
"""Adults-only gate for the agent.py / write_plan.py pipeline. It has no off switch.

    python3 adults_only.py stories/<slug>     exit 0 = passes, 1 = refused

A plan is refused when any character is under 18 or has no stated whole-number age, or when
the story, the directing notes or the plan's text states an age under 18 or names a minor.
The text is checked too because a planner can write "18" for a character the story says is
younger. Callers must stop on a refusal and never send it back to the model as a problem to
fix: the model would "fix" it by changing the number.

Messages name where the problem is and never quote the story. The hahakidstamil jobs do not
use this module: they plan with Claude and never go through agent.py or write_plan.py.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

MIN_AGE = 18
_WORDS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen "
          "fourteen fifteen sixteen seventeen").split()
_NUM = r"(?<![\d.])(\d{1,3}|" + "|".join(_WORDS) + r")"
_OLD = r"(?:years?|yrs?)[\s\-‐-―]*(?:old|of[\s-]age)"
_SEP = r"[\s\-‐-―]*"
AGE_PATTERNS = [re.compile(p, re.I) for p in (
    rf"\b{_NUM}{_SEP}{_OLD}\b",
    rf"\b{_NUM}{_SEP}(?:yo|y/o|y\.o\.)(?!\w)",
    rf"\b(?:aged|age(?:\s+of)?)\s*[:=]?\s*{_NUM}\b",
    rf"{_NUM}\s*(?:வயது|வயசு)",
)]
MONTHS_OLD = re.compile(rf"\b\w+{_SEP}(?:months?|weeks?|days?){_SEP}old\b", re.I)
MINOR_TERMS = re.compile(
    r"\b(?:under[\s-]?aged?|pre[\s-]?teens?|teen(?:s|aged?|agers?)?|minors|child(?:ren)?|kids?|"
    r"toddlers?|infants?|juveniles?|adolescents?|school[\s-]?(?:girl|boy|kid|child)(?:s|ren)?|"
    r"loli(?:s|con)?|shota(?:s|con)?)\b|குழந்தை|சிறுமி|சிறுவன்|சிறுவர்", re.I)


def text_problems(text, where: str) -> list[str]:
    if not isinstance(text, str):
        return []
    out = []
    for pattern in AGE_PATTERNS:
        for m in pattern.finditer(text):
            n = m.group(1).lower()
            if (_WORDS.index(n) if n in _WORDS else int(n)) < MIN_AGE:
                out.append(f"{where}: states an age under {MIN_AGE}")
                break
    if MONTHS_OLD.search(text):
        out.append(f"{where}: states an age in months, weeks or days")
    if MINOR_TERMS.search(text):
        out.append(f"{where}: mentions a minor")
    return list(dict.fromkeys(out))


def _strings(value, where: str, skip=()):
    if isinstance(value, str):
        yield where, value
    elif isinstance(value, dict):
        for k, v in value.items():
            if k not in skip:
                yield from _strings(v, f"{where}.{k}", skip)
    elif isinstance(value, list):
        for i, v in enumerate(value, 1):
            yield from _strings(v, f"{where}[{i}]", skip)


def plan_problems(plan) -> list[str]:
    """A whole plan or only its bible (characters, master, plates). Malformed input is refused."""
    if not isinstance(plan, dict) or not isinstance(plan.get("characters"), list):
        return ["plan: no readable list of characters"]
    out = []
    for i, ch in enumerate(plan["characters"], 1):
        age = ch.get("age") if isinstance(ch, dict) else None
        if isinstance(age, bool) or not isinstance(age, int):
            out.append(f"characters[{i}]: no stated whole-number age")
        elif age < MIN_AGE:
            out.append(f"characters[{i}]: under {MIN_AGE}")
    # negative prompts list what must NOT appear; reference paths are file names
    for where, text in _strings(plan, "plan", skip=("negative_prompt", "path", "reference_images")):
        out += text_problems(text, where)
    return out


def source_problems(story: str, direction: str = "", title: str = "") -> list[str]:
    return (text_problems(story, "story") + text_problems(direction, "directing notes")
            + text_problems(title, "title"))


def folder_problems(folder: Path) -> list[str]:
    """Everything in a story folder that a render would use. Anything unreadable is refused."""
    try:
        plan = json.loads((folder / "movie.json").read_text(encoding="utf-8"))
        texts = {n: (folder / n).read_text(encoding="utf-8") if (folder / n).is_file() else ""
                 for n in ("story.txt", "direction.txt")}
    except (OSError, ValueError):
        return ["plan: movie.json, story.txt or direction.txt cannot be read"]
    return source_problems(texts["story.txt"], texts["direction.txt"]) + plan_problems(plan)


def refusal(problems: list[str]) -> str:
    shown = "\n  - ".join(problems[:12])
    return (f"REFUSED (adults-only rule): every character must be {MIN_AGE} or older with a stated "
            f"age. This is final; retrying or changing an age is not a fix.\n  - {shown}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__.strip())
    found = folder_problems(Path(sys.argv[1]))
    if found:
        raise SystemExit(refusal(found))
    print("[ok] adults-only")
