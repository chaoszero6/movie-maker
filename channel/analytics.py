"""Instagram/YouTube numbers (read-only browser task), experiments with verdicts, and story ideas from the data."""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from pathlib import Path

from . import browser, jobprog, llm, paths, preflight, registry, settings, status

METRIC = re.compile(r"METRIC\s+(\{.*\})")
RULE = ("Rule of thumb from the runbook: the baseline for the fantasy-world queue films is 1.4K-3.5K Instagram views (median about 1.9K, 98% of views from "
        "non-followers, mostly adults); the best Reel ever (a feeding-time line made literally true) reached 120K with 181 saves. Above about 5K views, or saves "
        "clearly above the typical 1-11, supports the hypothesis; 2K-5K is inconclusive; at or below ~2K it did not help. Judge views per viewer too "
        "(typical 1.15-1.48; above ~1.6 means people watched twice). Insights are not real-time: judge only after 48-72 hours.")


def parse(text: str) -> list[dict]:
    rows = []
    for m in METRIC.finditer(text.replace("`", "").replace("**", "")):
        try:
            rows.append(json.loads(m.group(1)))
        except ValueError:
            pass
    return rows


def _jload(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def latest() -> dict:
    return _jload(paths.ANALYTICS / "latest.json", {})


def history(slug: str | None = None) -> list[dict]:
    f = paths.ANALYTICS / "history.jsonl"
    rows = []
    for ln in (f.read_text(encoding="utf-8").splitlines() if f.is_file() else []):
        try:
            r = json.loads(ln)
        except ValueError:
            continue
        if slug is None or r.get("slug") == slug:
            rows.append(r)
    return rows


def task_text(items: list[dict]) -> str:
    lines = [preflight._head(), "Report the numbers of each post below, exactly as shown (never estimate). Insights are under 'View insights' (Instagram) and "
             "Studio > Content > the video > Analytics (YouTube). Open each link and read it.\n"]
    for it in items:
        lines.append(f"- {it['slug']} ({it['platform']}): {it['url']}")
    lines.append('\nFinish with one line per post, nothing else on the line:\nMETRIC {"slug":"...","platform":"ig|yt","url":"...","views":0,"viewers":0,"reach":0,"likes":0,"comments":0,'
                 '"shares":0,"saves":0,"avg_watch_s":0,"followers_pct":0,"posted":"YYYY-MM-DD"' + ("" if paths.is_main() else ',"viewed_pct":0,"follows":0') +
                 '}\nUse null for a number the page does not show.' + ("" if paths.is_main() else " viewed_pct is YouTube's \"Viewed\" share of \"Viewed vs swiped away\" "
                 "(Instagram: the share that kept watching past the first 3 seconds, if shown); follows is how many followed or subscribed from this post."))
    return "\n".join(lines) + "\n"


def sync(scope: str = "recent", mode: str | None = None) -> dict:
    items = _items(scope)
    ni, ny = sum(1 for i in items if i["platform"] == "ig"), sum(1 for i in items if i["platform"] == "yt")
    if not items:
        jobprog.step("plan", "Choose the posts to read", "failed", "no posted films in the last 14 days")
        return {"ok": False, "detail": "no posted films to read", "rows": 0}
    jobprog.step("plan", "Choose the posts to read", "done", f"{len(items)} posts: {ni} Instagram, {ny} YouTube (last {'60' if scope == 'all' else '14'} days)")
    jobprog.info(asked=len(items), instagram=ni, youtube=ny)
    name = f"metrics_{time.strftime('%Y%m%d_%H%M%S')}"
    with browser.hold():
        if registry.multi():                                 # insights are only shown to the owner: open this channel's accounts first
            jobprog.step("account", "Open this channel's accounts", "running", "checks the open account and switches if it is another channel's")
            res = preflight.check(tuple({"ig": "instagram", "yt": "youtube"}[k] for k in ("ig", "yt") if any(i["platform"] == k for i in items)), mode=mode)
            good = {"ig": res.get("instagram", {}).get("matches"), "yt": res.get("youtube", {}).get("matches")}
            bad = "; ".join(f"{p}: {r['detail']}" for p, r in res.items() if not r["matches"])
            items = [i for i in items if good[i["platform"]]]
            jobprog.step("account", "Open this channel's accounts", "done" if items else "failed", bad)
            if not items:
                return {"ok": False, "detail": "this channel's accounts are not open in the browser: " + bad, "rows": 0}
        text = preflight._run_task(name, task_text(items), 1800, mode)
    return store(text, items, name)


def _items(scope: str) -> list[dict]:
    post = status.posted()
    items = []
    for r in status.stories(60 if scope == "all" else 14):
        for key in ("ig", "yt"):
            url = post.get(r["slug"], {}).get(key)
            if url:
                items.append({"slug": r["slug"], "platform": key, "url": url})
    return items


def store(text: str, items: list[dict], name: str) -> dict:
    """Parse the browser task's report and save the numbers (also used to rescue a report whose job was interrupted)."""
    jobprog.step("parse", "Read the report", "running", "looking for one METRIC line per post")
    got = parse(text)
    jobprog.info(found=len(got))
    jobprog.step("save", "Save the numbers", "running", f"{len(got)} lines read")
    paths.ANALYTICS.mkdir(parents=True, exist_ok=True)
    cur = latest()
    now = time.strftime("%F %T")
    known = {(i["slug"], i["platform"]) for i in items}
    kept = 0
    with open(paths.ANALYTICS / "history.jsonl", "a", encoding="utf-8") as fh:
        for r in got:
            slug, plat = r.get("slug"), r.get("platform")
            if (slug, plat) not in known:
                continue
            r["read_at"] = now
            cur.setdefault(slug, {})[plat] = r
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
            kept += 1
    (paths.ANALYTICS / "latest.json").write_text(json.dumps(cur, indent=1, ensure_ascii=False), encoding="utf-8")
    (paths.ANALYTICS / f"{name}.txt").write_text(text[-8000:], encoding="utf-8")
    jobprog.step("save", "Save the numbers", "done" if kept else "failed", f"{kept} of {len(items)} posts saved")
    return {"ok": kept > 0, "rows": kept, "asked": len(items), "detail": "" if kept else "the browser task returned no METRIC lines"}


# ------------------------------------------------------------------------------------------------ experiments
def experiments() -> list[dict]:
    d = _jload(paths.EXPERIMENTS, None)
    if d is None:
        d = seed() if paths.is_main() else []
    return d


def _save_exps(d: list[dict]) -> None:
    paths.EXPERIMENTS.parent.mkdir(parents=True, exist_ok=True)
    paths.EXPERIMENTS.write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8")


def seed() -> list[dict]:
    d = [{"id": "amma-inge-vaa", "entry": "16-amma-inge-vaa", "slug": "amma-inge-vaa", "hypothesis": "A famous rhyme made literally true (Nila Nila formula) with an ending for mothers to share beats the ~1.9K baseline",
          "metric": "shares and saves, then views", "compare_to": [], "verdict": None, "judged_at": None},
         {"id": "rendarai", "entry": "19-rendarai", "slug": "rendarai", "hypothesis": "A seamless loop (last shot = first frame) raises views per viewer above ~1.6",
          "metric": "views per viewer", "compare_to": [], "verdict": None, "judged_at": None}]
    _save_exps(d)
    return d


def add_experiment(entry: str, slug: str, hypothesis: str, metric: str) -> dict:
    d = experiments()
    e = {"id": slug, "entry": entry, "slug": slug, "hypothesis": hypothesis, "metric": metric, "compare_to": [], "verdict": None, "judged_at": None}
    d = [x for x in d if x["id"] != slug] + [e]
    _save_exps(d)
    return e


def posted_at(slug: str) -> float | None:
    """When the film was first posted (from the Instagram log time)."""
    f = paths.INSTAGRAM / "posted.log"
    for ln in (f.read_text(encoding="utf-8").splitlines() if f.is_file() else []):
        if f" {slug} " in ln + " ":
            try:
                return time.mktime(time.strptime(ln[:19], "%Y-%m-%d %H:%M:%S"))
            except ValueError:
                return None
    return None


def due(now: float | None = None) -> list[dict]:
    now = now or time.time()
    hours = float(settings.get("analytics.judge_after_h", 60))
    out = []
    for e in experiments():
        t = posted_at(e["slug"])
        if e.get("verdict") or not t or (now - t) < hours * 3600:
            continue
        if latest().get(e["slug"], {}).get("ig"):
            out.append(e)
    return out


def judge(e: dict) -> dict:
    lat = latest()
    near = [s for s in (e.get("compare_to") or []) if s in lat] or [r["slug"] for r in status.stories(8) if r["slug"] != e["slug"] and r["slug"] in lat][:5]
    data = {"experiment": e, "its_numbers": lat.get(e["slug"]), "other_films": {s: lat.get(s) for s in near}}
    v = llm.ask("analyst", f"You judge one experiment of {settings.get('about.channel')} from its numbers. Answer JSON: "
                '{"verdict": "supports|inconclusive|did_not_help", "summary": "3 sentences with the exact numbers", "recommendation": "one sentence, a recommendation only; the owner decides"}.',
                (RULE if paths.is_main() else settings.get("about.text")) + "\n\n" + json.dumps(data, ensure_ascii=False))
    exps = experiments()
    for x in exps:
        if x["id"] == e["id"]:
            x["verdict"], x["judged_at"] = v, time.strftime("%F %T")
    _save_exps(exps)
    line = f"- {time.strftime('%F %H:%M')} experiment {e['slug']}: {v.get('verdict')}. {v.get('summary')} Recommendation: {v.get('recommendation')}\n"
    with open(paths.HANDOFF if paths.is_main() else paths.DATA / "notes.md", "a", encoding="utf-8") as fh:
        fh.write(line)
    notify(f"Experiment result: {e['slug']} {v.get('verdict')}. {v.get('summary')} {v.get('recommendation')}")
    return v


def notify(text: str) -> None:
    sh = paths.CODE / "jobs" / "notify" / "notify.sh"
    try:
        subprocess.run(["bash", str(sh), "report", "success", text[:1500], "", ""], env=paths.env(), timeout=300, capture_output=True, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        pass


# ------------------------------------------------------------------------------------------------ ideas
def ideas() -> list[dict]:
    return _jload(paths.IDEAS, [])


OTHER_IDEAS = ("You suggest new episodes for {channel}, from what its numbers show. Answer JSON: a list of {n} objects {{\"title\", \"hint\" (one line: what the "
               "character wants, how it goes wrong, the turn at the end), \"why_from_data\", \"is_experiment\" (bool), \"hypothesis\" (if experiment), \"metric\", "
               "\"engine\": \"moviemaker\"}}. Every idea must differ from the films already made. Drop an idea when the joke needs words, when only one country would "
               "understand it, or when the ending can be guessed after the first seconds.")


def propose(n: int = 5) -> list[dict]:
    lat = latest()
    films = []
    for slug, d in lat.items():
        ig = d.get("ig") or {}
        if ig.get("views") is not None:
            films.append({"slug": slug, **{k: ig.get(k) for k in ("views", "viewers", "saves", "shares", "avg_watch_s", "followers_pct")},
                          **({} if paths.is_main() else {"viewed_pct": ig.get("viewed_pct"), "follows": ig.get("follows"), "youtube": d.get("yt") or {}})})
    films.sort(key=lambda f: f.get("views") or 0, reverse=True)
    used = (paths.USED_IDEAS.read_text(encoding="utf-8") if paths.USED_IDEAS.is_file() else "")[-9000:]
    exps = [e for e in experiments() if not e.get("verdict")]
    if not paths.is_main():
        made = sorted(status.slugs() | {str(i.get("title")) for i in ideas()})
        out = llm.ask("analyst", OTHER_IDEAS.format(channel=settings.get("about.channel"), n=n),
                      f"# The channel\n{settings.get('about.text') or settings.get('posting.name')}\n\n# Numbers (best first)\n{json.dumps(films, ensure_ascii=False)}\n\n"
                      f"# Films made and ideas already suggested\n{json.dumps(made, ensure_ascii=False)}")
    else:
        rules = (paths.REPO / "docs" / "channel" / "RULES.md").read_text(encoding="utf-8")
        out = llm.ask("analyst", "You suggest new films for a Tamil kids' 3D-animation channel, from what its numbers show. Answer JSON: a list of "
                      f"{n} objects {{\"title\", \"hint\" (2-3 sentences the story writer can build on), \"why_from_data\", \"is_experiment\" (bool), "
                      "\"hypothesis\" (if experiment), \"metric\", \"engine\": \"legacy\"}. Every idea must differ from the ideas already used.",
                      f"# Numbers (Instagram, best first)\n{json.dumps(films[:8] + films[-5:], ensure_ascii=False)}\n\n# Open experiments\n{json.dumps(exps, ensure_ascii=False)}\n\n"
                      f"# Ideas already used\n{used}\n\n# Channel rules (story, Tamil, hook, parents)\n{rules[:14000]}\n\n{RULE}")
    if not isinstance(out, list):
        raise llm.LLMError("the analyst did not return a list")
    cur = ideas()
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for i, it in enumerate(out[:n]):
        cur.append({"id": f"{stamp}-{i}", "status": "new", "created": time.strftime("%F %T"), **{k: it.get(k) for k in ("title", "hint", "why_from_data", "is_experiment", "hypothesis", "metric", "engine")}})
    paths.IDEAS.parent.mkdir(parents=True, exist_ok=True)
    paths.IDEAS.write_text(json.dumps(cur, indent=1, ensure_ascii=False), encoding="utf-8")
    return cur


def set_idea(idea_id: str, **kw) -> dict:
    cur = ideas()
    for it in cur:
        if it["id"] == idea_id:
            it.update(kw)
            paths.IDEAS.write_text(json.dumps(cur, indent=1, ensure_ascii=False), encoding="utf-8")
            return it
    raise KeyError(idea_id)
