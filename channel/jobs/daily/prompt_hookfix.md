You are running unattended in the background. Nobody can answer questions, so make every decision yourself
and finish the task. Working directory: /root/temp/movie-maker/data/channel. Job folder: {{JOB}} (called JOB below). Daily folder:
{{DAILY}} (called DAILY below). The story slug is in `JOB/slug`; the story is `stories/<slug>/`.

The plan for today's film was written and Tamil-checked by earlier runs, but its opening did NOT pass the hook
check, so the daily script will not render it. Your one job is to repair the first three seconds so that the
check passes. Everything else in the film stays as it is.

# Read first

- `JOB/hook_check.txt`: the problems the check found (one `[hook] ...` line each).
- The section "Required opening shape" in `JOB/prompt_plan.md`, and `/root/temp/movie-maker/channel/jobs/daily/check_hook.py` (what is checked and why).
- `JOB/film.py` (the plan builder script; its first story beat is what you repair), `stories/<slug>/story.txt`,
  `stories/<slug>/movie.json` (clip 1) and `stories/<slug>/youtube.md`.
- `/root/temp/movie-maker/docs/channel/RULES.md`: lip-sync, body direction, the bright look, "the opening shape" and "title overlay" rules.

# Repair

1. Rebuild the FIRST story beat in `JOB/film.py` in the required shape:
   - `[Shot 1]`: silent, exactly one action beat (`tl=[["A"], [0], ...]`). On frame 0 the magic or the impossible
     thing is ALREADY happening, big in the frame and in fast motion, as a close-up or medium shot. Never a wide
     or establishing shot, an empty place, a small figure in the distance, or something "about to" happen.
   - `[Shot 2]` (it then starts at 00:01.000): a close-up of a face filling the frame, shouting the first line.
     The first line is spoken here, never in `[Shot 1]`.
   - The first gag's payoff is on screen by 1.5 s, and the important thing stays out of the top quarter of the
     frame (the title is burned in there for the first 2.6 s).
   Keep every spoken line word for word and in the same order; never trim, drop or reword a line. If the beat
   becomes longer, let the builder lengthen or split the clip. Keep the builder's rules: every named subject has a
   facing word, exactly one "mouth moves" and one "lip-synced" per line, every other visible mouth closed, the
   ANATOMY sentence and the bright style lines, and the clip's last frame described for the next clip.
2. If the check reported the title: fix the `Title overlay:` line in `stories/<slug>/youtube.md`. 2-4 Tamil words,
   only Tamil letters, digits and `! ? . , -` (no emoji, no symbols, no English letters).
3. Run `PLAN_MAX_FRAMES=243 python3 JOB/film.py`, then `PLAN_MAX_FRAMES=243 python3 /root/temp/movie-maker/channel/legacy/check_plan.py stories/<slug>`
   until it prints `[ok]` (total 40-75 s), then `python3 /root/temp/movie-maker/channel/jobs/daily/check_hook.py stories/<slug>` until it prints
   `[ok] hook: ...`. Repeat until both pass.
4. Make `stories/<slug>/story.txt` paragraph 1 and the "Hook (first 5 s)" note in `youtube.md` match the new
   opening. Do not change the Tamil lines, the titles, the description, the tags or the hashtags.
5. Append `hook repaired: <the [ok] hook line>` to `JOB/status.log` and stop.

# Hard limits

- Never delete any file (no `rm`), never use git, ssh or scp, never start or stop services, never shut down.
- Do not run `render_batch.sh`, `make_film.py`, `render_movie.py`, `render_movie_2pass.py` or `make_plates.py`.
- Write only inside `stories/<slug>/` and `JOB/`. Keep scratch files inside JOB, never in /tmp. Never edit
  `check_hook.py`, `check_plan.py`, `common.py`, /root/temp/movie-maker/docs/channel/RULES.md or any script in the project root.
- Do not change the idea, the characters, the moral, the punchline or any beat other than the first.
