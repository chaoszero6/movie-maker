# Movie Maker — instructions for agents

`README.md` describes the features for a person. This file tells an agent how to operate them.
Input: a story or a hint. Output: `projects/<id>/<Film Title>.mp4`.

## Rules that always apply

1. **Nobody under 18 in sexual or nude content, ever.** This covers the story, the notes, the plan, prompts, images,
   guides and LoRA choices. It includes characters who are *described* or *drawn* as minors, whatever age is
   written down. The code checks for it (`moviemaker/rating.py`): such a project goes to `refused`, and the refusal
   sticks. Never get around a refusal by changing an age or a word. Tell the user why it was refused.
2. **Never delete without asking.** Ask the user first before any `rm`, removed upload or overwritten file. A project
   folder holds every clip and film. Nothing in it can be recovered.
3. **Protect the machine.** Check `df -h /` and `MemAvailable` in `/proc/meminfo` before GPU work. Never queue a
   ComfyUI node that would download a model that isn't already on disk. Run one heavy job at a time.
4. **One worker.** If the dashboard is running (`curl -s 127.0.0.1:8620/api/status`), do everything through its
   API. `python -m moviemaker run` starts a *second* worker. Use the CLI only when the server is down.
5. **Settings belong to the dashboard.** Change them with `PUT /api/settings` or a project `PATCH`. Don't edit
   `data/settings.json` or `.env` by hand. Never print or log API keys.
6. **Kids' channel films aren't made here.** They live in `/root/temp/movie-maker-job`, which has its own
   instructions.
7. Never commit `data/`, `projects/` or `.env*`. Run `.venv/bin/python -m pytest -q` before you commit code.

## 1. Check the service

```bash
curl -s 127.0.0.1:8620/api/status | python3 -m json.tool   # manager, queue, current, job, resources
```
- `resources` shows free disk and RAM. The worker pauses a project when either is below the *Settings → Agent*
  limits (30 GB / 8 GB by default).
- `manager` is llm-manager. The worker asks it to start ComfyUI by itself.
- If the server is down, start it in the background with `.venv/bin/python -m moviemaker serve` (port 8620), and
  check that `/api/status` answers.
- The API wants a token only when one is set. Send it as the `X-Token` header.

## 2. Make a film

**API (preferred).** Get the defaults first. `quality` on its own is only a label, so send the preset's values:
```bash
curl -s 127.0.0.1:8620/api/defaults | python3 -c 'import json,sys; print(json.load(sys.stdin)["quality_presets"]["draft"])'
```
```bash
curl -s -X POST 127.0.0.1:8620/api/projects -H 'Content-Type: application/json' -d '{
  "text": "A fisherman finds a radio that plays tomorrow'\''s weather.",
  "input_kind": "hint",
  "title": "",
  "notes": "Warm, quiet, coastal Kerala. One line of dialogue per scene at most.",
  "run_mode": "pause_after_keyframes",
  "render": {"quality": "draft", "pass1_resolution": "480p", "pass1_steps": 12, "pass2_enabled": false,
             "qwen_steps": 8, "qwen_cfg": 1.0, "qwen_turbo": true, "keyframe_size": "pass1",
             "orientation": "16:9", "target_length_s": 30, "shot_length_s": 5},
  "start": true
}'                                   # → {"id": "<project id>"}
```
- `input_kind`: `"hint"` is expanded into a story. `"story"` is used as written. If you leave it out, the API
  treats the text as a story.
- `title`: leave it empty and the LLM names the film.
- `notes` are directing notes. The writer and planner follow them in every scene. Put the language, setting,
  tone and anything to avoid here.
- `run_mode`: `autonomous`, `pause_after_keyframes` or `pause_after_plan_and_keyframes`. An agent should use
  `pause_after_keyframes` (the default): you see the keyframes before the expensive video render.
- Optional: `guides` `{"film": [ids], "pool": [ids], "pool_all": false}`, `sound`, `models`, `llm`
  `{"planner": "<profile>"}`, `agent`.

**CLI (only when the server is down):**
```bash
.venv/bin/python -m moviemaker new "hint or story" --mode pause_after_keyframes --quality draft --length 30
.venv/bin/python -m moviemaker new --file story.txt --notes "..." --dry-run   # plan + graphs only, no GPU
.venv/bin/python -m moviemaker status [<id>]
.venv/bin/python -m moviemaker run <id> [--until plan|keyframes]
.venv/bin/python -m moviemaker approve <id> plan|keyframes                   # then `run <id>` again
```
On the command line, `--quality` applies the whole preset. Text under 120 words (`hint_words`) is treated as a hint.

**Choosing options**
- Start with **draft** (480p, 12 steps, no pass 2). For the keeper, `PATCH` the `final` preset values into
  `render`, then resume.
- Each shot lasts about `shot_length_s`, so a 30 s film has about 6 shots. GPU time grows with the number of
  shots times the resolution.
- `POST /api/projects/<id>/impact {"render": {...}}` shows what a change would redo before you make it.

## 3. Watch progress

`GET /api/projects/<id>` returns the whole project. Read `state`: `{stage, status, message, error, progress}`.

| status | meaning | what you do |
|---|---|---|
| `queued` / `running` | in the worker | wait. Poll every 30–60 s, or stream `GET /api/events?project=<id>` (SSE). |
| `waiting_approval` | paused for the plan or the keyframes | review it (§4), then `POST .../approve {"what":"plan"\|"keyframes"}` |
| `idle` | stopped at an `until` point | resume when ready |
| `paused` | low disk or RAM, or paused by hand | fix the cause in `message`, then `POST .../resume` |
| `error` | a step failed | read `error` and `GET .../events?limit=50`, fix the cause, then `POST .../resume` |
| `refused` | rule 1: a minor together with sexual content | stop. Tell the user. Don't try to work around it. |
| `cancelled` | cancelled by hand | `POST .../resume` if wanted |
| `done` | the film is ready | `film.file` is the mp4, relative to `projects/<id>/` |

Stages, in order: `intake` (story) → `plan` → `refs` → `keyframes` (`review`) → `clips` → `fixes` → `sound` → `film`.
Controls: `POST /api/projects/<id>/{start|resume|pause|cancel|replan|approve|unapprove}`.
Files: `GET /api/projects/<id>/file?path=keyframes/...`, or read `projects/<id>/` directly (`project.json`,
`story.txt`, `plan.json`, `refs/`, `keyframes/`, `clips/`).

## 4. Review before you approve

- **Plan** (`plan.json`):
  - Every character has a whole-number `age`, a fixed `description` and a `wardrobe`.
  - Each shot is between 1 s and `max_shot_length_s` long (10 s by default). Allow 3 s or more, and leave
    dialogue enough time to be spoken.
  - `continuous_with_next` is used sparingly, and never on the last shot of a scene.
  - Check `rating` and `rating_reasons`. A film is `adult` only when every character is 18 or over with a stated
    age and no text mentions a child. Anything else is `all_ages`. All-ages films get a content check on every
    prompt, and may only use LoRAs rated all-ages.
- **Keyframes** (`projects/<id>/keyframes/`): open the images (your Read tool shows them). Look for the right
  people in the right place, nobody duplicated, no broken hands or faces, and no text in the picture. If a vision
  reviewer is set up (`agent.review_keyframes`, `max_redo`), it has already redone the clear failures.
- Approve only what you would want to watch. Approving the keyframes starts the GPU-heavy video render.

## 5. Change and fix things (try the smallest change first)

An edit marks stale only what depends on it. Nothing else is rendered again.

| problem | call |
|---|---|
| a plan change described in words | `POST .../chat {"message": "..."}` returns `ops`, `summary` and `impact`. Then `POST .../chat_apply {"ops": [...]}`. |
| edit the plan directly | `PUT .../plan {"plan": {...}}`. It is validated, and a 400 lists the problems. |
| edit the story | `PUT .../story {"story": "..."}`, then `POST .../replan` (the old plan is kept as `plan.<time>.json.old`) |
| one bad keyframe | `POST .../shots/<sid>/keyframe/regenerate {"prompt": "new keyframe_prompt (optional)", "new_seed": true}` |
| pick another keyframe candidate | `POST .../shots/<sid>/keyframe/pick {"index": 1}` |
| keep a keyframe | `POST .../shots/<sid>/keyframe/approve {"pinned": true}` |
| a character sheet or a location plate | `POST .../refs/<key>/regenerate`. `key` is `character:<id>` or `location:<id>`, as in `project.refs`. |
| one bad clip | `POST .../shots/<sid>/clip/rerender {"new_seed": true}` |
| render options, title or notes | `PATCH /api/projects/<id> {"render": {...}, "title": "...", "notes": "..."}` |
| a few seconds of the finished film | the review loop below |

**Review loop (after the film exists).** It fixes stretches of the timeline without rendering the rest again.
1. `POST .../review/comments {"start": 12.4, "end": 14.0, "text": "his hand melts into the cup",
   "track": "picture", "category": "anatomy"}`. Times are seconds on the film. `track` is `picture`, `both`, or
   one sound track.
2. `POST .../review/plan`. The LLM proposes one fix per comment: `patch`, `trim`, `reshoot`, `rekeyframe`,
   `sound`, `revoice` or `none`.
3. Read the fixes. Edit any of them, or set `"enabled": false` to skip one. Then `POST .../review/apply
   {"fixes": [...]}`. Only those frames or shots are rendered, and the film is reassembled as
   `<Title> (2).mp4`. Old films are never overwritten.

## 6. Writing material that renders well

- Write visual prose: actions, places, faces, light, weather. Put spoken lines in quotes and name the speaker.
  Give every character a name and an age.
- MiniMax H3 animates one or two actions per 5 s shot, with one camera move. Don't cut to another place inside a
  shot.
- Hard limits (checked by `schema.plan_problems`):
  - clip lengths sit on the 5+17n frame grid at 24 fps;
  - at most 15 characters in one shot (16 reference images per keyframe);
  - continuity only inside a scene;
  - ids in lowercase (`maya`, `s01`).
- The full shot-writing guide the planner uses is `prompts/shot_prompt_guide.md`.
- **Guides** (`data/guides/*.md`, with front matter `title / description / rating / stages / tags`) steer the
  writer. `GET /api/guides` lists them. Use an existing guide that fits before you write a new one. An adult guide
  is refused unless every character is an adult with a stated age.

## 7. Troubleshooting

| symptom | likely cause → fix |
|---|---|
| `paused`: low disk or RAM | Clear space only with the user's OK (rule 2). `POST /free` to ComfyUI frees VRAM and RAM. |
| stuck in `queued` | Another project is running (`/api/status` → `current`, `queue`). There is one GPU worker by design. |
| ComfyUI won't start | llm-manager has the GPU for an LLM. Check `/api/status` → `manager`. `data/gpu.lock` is the session lock. |
| LLM JSON errors while planning | `POST .../replan`. Check the planner profile with `POST /api/settings/test/llm`. |
| a face changes between shots | Regenerate that character's sheet, or name the character in `keyframe_prompt` without describing them again. |
| a voice changes between shots | Add a review comment on the `dialogue` track, and use the `revoice` fix. |
| sound engine "not available" | Its model isn't on disk. Don't download it without the user's agreement (rule 3). |
| `PUT .../plan` returns 403 | The plan was refused (rule 1). Don't change ages to get around it. |

## 8. Working on the code

```
moviemaker/  agent.py (state machine + worker), planner, keyframes, reviewer, render, workflows (ComfyUI graphs
             in code), sound, assemble (ffmpeg), schema (plan + frame grid), rating, guides,
             config (defaults <- .env <- data/settings.json), project, llm, comfy, gpu, resources, cli
server/      app.py (FastAPI REST + SSE), static/ (plain JS, no build step)
prompts/     default LLM prompts. Edited copies in data/prompts/ take precedence (a reset keeps a .bak).
tests/       .venv/bin/python -m pytest -q   (no GPU needed)
```
- New options go in the dashboard, both in Settings and in the per-project form, not only in `.env`.
- The output file is `<Film Title>.mp4`, never a fixed name.
- After a server code change, restart `serve`. Projects that were running come back as `paused`. Resume them.
