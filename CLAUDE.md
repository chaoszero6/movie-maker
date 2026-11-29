# Movie Maker — the story-to-film agent

This repo is the `agent.py` pipeline: a cloud operator (`agent.py`) runs the scripts, a local model (`write_plan.py`)
turns a story into `stories/<slug>/movie.json`, and the renderer (`render_batch.sh`, `make_film.py`, `render_movie*.py`,
`make_plates.py`, `comfyui/`) makes the film. See `README.md`; settings are in `.env` (`.env.example`).

- **Adults only.** Every character must be 18 or older with a stated age. `adults_only.py` enforces this for `agent.py`
  and `write_plan.py` and has no off switch. Never add one, weaken it, or change an age or wording to get past it.
- **The hahakidstamil children's channel is not here.** Its rules, the 04:00 job, the posting scripts and its films moved
  to `/root/temp/movie-maker-job` (2026-11-29, user's request). Never make or render a channel film from this repo.
- `stories/_jobs` is a symlink to `/root/temp/movie-maker-job/jobs`, kept for old one-off units and scripts.
- movie-maker-job has its own copy of the renderer, so a renderer fix made here must be made there too.
- `render_batch.sh` here is also the GPU lock file for movie-maker-job's renders. Keep it at this path, and do not edit
  or replace it while a render is running.
- Never delete story folders or renders without asking.
