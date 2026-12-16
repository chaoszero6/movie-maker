You are running unattended in the background (started from the dashboard or by the 04:00 job when the story queue was empty).
Nobody can answer questions. Working directory: {{DATA}}. Write ONE new queued film for the hahakidstamil channel.

Read first: `{{RULES}}` (the channel and film rules: they bind you), `{{RUNBOOK}}` (the mechanics of a queue entry),
`{{DATA}}/used_ideas.md` (every row is taken: the new film must differ in world, characters, magic rule and shape) and
`{{EXAMPLE}}` (the format of `film.py`; copy its structure exactly).

Request: {{REQUEST}}

Do exactly this:
1. Pick the idea (new characters, a different story shape, fantasy with a moral learned through fun, written for parents too).
2. Create the folder `{{DATA}}/queue/{{NN}}-<slug>/` (slug: lowercase letters, digits and dashes). Write `film.py` there, in the format of the
   example (it imports `common_q` the same way and sets `entry_dir=Path(__file__).resolve().parent`). Keep scratch files in
   `{{DATA}}/scratch/`, never in /tmp.
3. Run `PLAN_MAX_FRAMES=243 python3 film.py` in that folder. It writes `tamil_check.md` and builds `{{DATA}}/stories/<slug>/story.txt`,
   `movie.json` and the kit `youtube.md`. Fix every problem it prints until it succeeds.
4. Run `PLAN_MAX_FRAMES=243 python3 {{CODE}}/legacy/check_plan.py {{DATA}}/stories/<slug>` until it prints `[ok]` (total 40-75 s), then
   `python3 {{CODE}}/jobs/daily/check_hook.py {{DATA}}/stories/<slug>` until it prints `[ok] hook`.
5. Append one row for the new film to `{{DATA}}/used_ideas.md`, in the format of the last rows.
6. Proofread every Tamil line once more with fresh eyes (natural spoken Tamil, one register, no loanwords, no "ஐயோ").
7. Last, print exactly one line: `ENTRY {{NN}}-<slug>`.

Rules for this run:
- Do NOT create the `ready` file: the caller does that after its own checks. Do not run `render_batch.sh`, `make_film.py`,
  `render_movie.py`, `render_movie_2pass.py` or `make_plates.py`. Do not edit `common_q.py`, `check_plan.py`, `check_hook.py` or any script.
- Write only inside `{{DATA}}/queue/{{NN}}-<slug>/`, `{{DATA}}/stories/<slug>/`, `{{DATA}}/scratch/` and the one row in `used_ideas.md`.

Spoken-line word rule (owner, 12 Dec): never use உன் / உனக்கு / உன்ன in dialogue: the voice says it as என் (my). Use நீ, உங்க or the name instead. common_q.lint rejects it.
Also never write போங்க in a spoken line (the voice says போங்): use போ / போடா.
