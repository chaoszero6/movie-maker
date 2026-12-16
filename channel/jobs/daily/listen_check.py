#!/usr/bin/env python3
"""listen_check.py stories/<slug> : listen to a rendered film with speech recognition (user's request, 2026-11-30).

The user heard the generated voice say words wrong, skip lines and cut lines short, and Claude cannot hear. This
transcribes every clip with faster-whisper (large-v3, Tamil, on the CPU: about 5 s a clip) and compares what is heard
with dialogue[] in movie.json. It writes stories/<slug>/listen.md: every line as heard / unclear / NOT HEARD, when it
was spoken, how long it took against its budget, and how much time was left after each clip's last word. The last
line printed is a one-line summary for status.log.

It is a report, not a gate: speech recognition of cartoon voices is not exact, so "unclear" means "listen to this
one". It never changes the film. The model is kept in <project>/../whisper-models (about 3 GB, downloaded once).
"""
import difflib, json, re, subprocess, sys
from pathlib import Path

import numpy as np

HEARD, UNCLEAR = 0.8, 0.5        # similarity of the heard words to the scripted line
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))   # repo root, for `channel`
from channel import paths as CH
ROOT = CH.DATA
MODELS = CH.REPO.parent / "whisper-models"


def norm(s):
    return re.sub(r"[^஀-௿]", "", s)


def best_match(line, words, start):
    target, best = norm(line), (0.0, None, None)
    for i in range(start, len(words)):
        acc = ""
        for j in range(i, min(len(words), i + 16)):
            acc += norm(words[j].word)
            if len(acc) > len(target) * 1.6:
                break
            r = difflib.SequenceMatcher(None, target, acc).ratio()
            if r > best[0]:
                best = (r, i, j)
    return best


def main():
    story = Path(sys.argv[1])
    plan = json.loads((story / "movie.json").read_text(encoding="utf-8"))
    from faster_whisper import WhisperModel
    kw = dict(device="cpu", compute_type="int8", cpu_threads=16, download_root=str(MODELS))
    try:        # the copy on disk, without asking the network
        model = WhisperModel("large-v3", local_files_only=True, **kw)
    except Exception:
        model = WhisperModel("large-v3", **kw)
    rows, tails, n_all, n_heard, flagged = [], [], 0, 0, []
    who = {ch["id"]: ch["name"] for ch in plan.get("characters", [])}
    for c in plan["clips"]:
        f = story / "clips" / f"{c['clip_id']}.mp4"
        if not f.is_file():
            continue
        pcm = subprocess.run(["ffmpeg", "-v", "error", "-i", str(f), "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
                             capture_output=True, check=True).stdout
        segs, _ = model.transcribe(np.frombuffer(pcm, dtype=np.float32), language="ta", beam_size=5,
                                   word_timestamps=True, condition_on_previous_text=False)
        words = [w for s in segs for w in (s.words or [])]
        everything = "".join(w.word for w in words).strip()
        pos, last_end = 0, None
        for k, d in enumerate(c["dialogue"], 1):
            r, i, j = best_match(d["line"], words, pos)
            n_all += 1
            if r >= UNCLEAR:
                pos, s, e = j + 1, words[i].start, words[j].end
                last_end = e
                heard = "".join(w.word for w in words[i:j + 1]).strip()
                took = f"{e - s:.1f} s (budget {d['est_seconds']:.1f})"
                when = f"{s:.1f}-{e:.1f}"
            else:
                heard, took, when = "", "", ""
            verdict = "heard" if r >= HEARD else "unclear" if r >= UNCLEAR else "NOT HEARD"
            n_heard += verdict == "heard"
            if verdict != "heard":
                flagged.append(f"clip {c['index']} line {k} {verdict.lower()}")
            rows.append(f"| {c['index']} | {who.get(d['character'], d['character'])} | {d['line']} | {heard} | {verdict} ({r:.2f}) | {when} | {took} |")
        if c["dialogue"]:
            left = c["duration_seconds"] - last_end if last_end is not None else None
            tails.append((c["index"], left))
            if left is not None and left < 0.4:
                flagged.append(f"clip {c['index']} ends {left:.1f} s after its last word")
        rows.append(f"| {c['index']} | (all that was heard) | | {everything} | | | |")
    summary = f"{n_heard} of {n_all} lines heard clearly" + (": " + "; ".join(flagged) if flagged else "; nothing flagged")
    out = [f"# Listening check: {story.name}", "",
           "Made by `channel/jobs/daily/listen_check.py` with speech recognition (faster-whisper large-v3, Tamil). It is a guide",
           "to where to listen, not proof: \"unclear\" means the words heard differ from the script, which is sometimes the",
           "recogniser and sometimes the voice.", "", f"**{summary}**", "",
           "| Clip | Speaker | Script | Heard | Verdict (similarity) | Spoken at (s) | Time taken |", "|---|---|---|---|---|---|---|"]
    out += rows + ["", "Time left after each clip's last word: " +
                   ", ".join(f"clip {i}: {'?' if t is None else f'{t:.1f} s'}" for i, t in tails) + "."]
    (story / "listen.md").write_text("\n".join(out) + "\n", encoding="utf-8")
    print(summary)


if __name__ == "__main__":
    main()
