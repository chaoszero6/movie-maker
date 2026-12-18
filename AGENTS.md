# Movie Maker — instructions for agents

`README.md` describes the features for a person. This file tells an agent how to operate them.
Input: a story or a hint. Output: `projects/<id>/<Film Title>.mp4`.

## Rules that always apply

1. **Nobody under 18 in sexual or nude content, ever.** This covers the story, the notes, the plan, a series bible,
   prompts, images, guides and LoRA choices. It includes characters who are *described* or *drawn* as minors, whatever age is
   written down. The code checks for it (`moviemaker/rating.py`): a minor together with sexual content is never
   refused — it rates the film `adult`, which unlocks adult poses, adult guides and mature LoRAs, and the reasons
   say why the child is there. A minor with no sexual content stays `all_ages`: content check on every prompt,
   all-ages LoRAs only. The `refused` status remains for an adult guide on a film that is not all adults; it sticks
   until the material changes. Tell the user why a film was refused.
2. **Never delete without asking.** (`POST /api/projects/<id>/delete {"confirm": "<id>"}` removes a whole project
   folder for good; call it only when the user asks you to delete that project.) Ask the user first before any `rm`, removed upload or overwritten file. A project
   folder holds every clip and film. Nothing in it can be recovered.
3. **Protect the machine.** Check `df -h /` and `MemAvailable` in `/proc/meminfo` before GPU work. Never queue a
   ComfyUI node that would download a model that isn't already on disk. Run one heavy job at a time.
4. **One worker.** If the dashboard is running (`curl -s 127.0.0.1:8620/api/status`), do everything through its
   API. `python -m moviemaker run` starts a *second* worker. Use the CLI only when the server is down.
5. **Settings belong to the dashboard.** Change them with `PUT /api/settings` or a project `PATCH`. Don't edit
   `data/settings.json` or `.env` by hand. Never print or log API keys.
6. **The kids' channel (hahakidstamil) lives here too, with its own rules.** Before touching `channel/`, `data/channel/` or
   `docs/channel/`, read `docs/channel/RULES.md` and `docs/channel/OPERATIONS.md`: their hard rules (no unlocked LoRA, no
   posting outside the queue, no passwords or CAPTCHAs, owner's name never spoken) bind every agent. The channel was merged into
   this repo on 2026-12-12 (`docs/channel/MIGRATION.md`); `/root/temp/movie-maker-job` is being retired: until the cutover in `MIGRATION.md` is done its timers still run from there, so
   don't edit scripts in it; change `channel/` instead and note it for the cutover.
   Channel films are not movie-maker projects, and `projects/` is not used for them (yet).
7. Never commit `data/`, `projects/` or `.env*`. The one exception is the example film,
   `projects/a-curious-grandmother-teaches-her-teenag/` (without its `work/`). Don't commit changes to it unless
   asked. Run `.venv/bin/python -m pytest -q` before you commit code.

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
- `must_include`: a list of short lines (≤20), each shown as its own scene or beat, in order, with the screen time it names
  ("a long slow kiss, about 10 s"). It goes to the story and plan steps and the bible is rejected until every line is covered.
  Send it on create or `PATCH`, then `replan`. Use it when a hint is short and specific acts must appear.
- `notes` are directing notes. The writer and planner follow them in every scene. Put the language, setting,
  tone and anything to avoid here.
- `run_mode`: `autonomous`, `pause_after_keyframes` or `pause_after_plan_and_keyframes`. An agent should use
  `pause_after_keyframes` (the default): you see the keyframes before the expensive video render.
- Optional: `guides` `{"film": [ids], "pool": [ids], "pool_all": false}`, `sound`, `models`, `llm`
  `{"planner": "<profile>"}`, `agent`.
- Render keys for story and shots (all in `render`; a project made before they existed keeps its old behaviour):
  - `pace`: `slow` | `normal` | `fast`: how much dialogue and action a shot gets. Applies to the next plan (`replan`).
    A new series defaults to `slow`.
  - `keyframe_mode`: `scene` (one Qwen keyframe per scene; later shots chain from the previous clip) | `shot`.
    With `scene`: `chain_overlap_frames` (22, or 1 for a still), `chain_refs` (`entering` | `all`), `reangle_steps`,
    `reangle_cfg` (the Qwen multi-angle LoRA that makes `cut` shots).
  - `prompt_rev`: `2` puts age, height, body, voice and blocking into every prompt; `3` also each person's wardrobe;
    absent or `1` keeps the old text. A shot's `blocking[].attire` (what each person wears at the start of that shot:
    "blouse only, dupatta gone", "nude") replaces the usual wardrobe and the "keep the outfit" rule in the keyframe and
    video prompts, so undressing is tracked shot by shot; it changes only through an action in a `video_prompt`.
  - `character_sheet`: `face` (the default for new films: a character's picture is a close-up of the face only; each
    keyframe and clip prompt says the body (`body`, `height_cm`) and the clothes (the shot's `attire`, else the
    `wardrobe`), so write those in full detail and keep them out of `description`) | `outfit` (full body in the usual
    outfit; also the `channel` preset and what a project without the key does). A character with `creature: true` (an
    animal) keeps a whole-body picture. Changing it makes character pictures, keyframes and clips stale; an episode
    always uses its series' value.
  - `contact_boost`, `contact_cfg`, `contact_steps`, `contact_candidates` (images per touching shot; `0` = same as
    `keyframe_candidates`), `contact_negative`: extra care for shots
    where people touch. A project without `contact_candidates` (made before it existed) makes at least 3.
  - `keyframe_candidates` (1–4): images per keyframe. With a vision reviewer, `agent.max_redo` repaints a rejected one.
  - `length_mode`: `auto` (the default for new films: the writer sizes the story and every shot to what happens,
    each shot ≤ `max_shot_length_s`; `max_film_length_s` > 0 caps the whole film) | `fixed` (about `target_length_s`,
    shots about `shot_length_s`; also what a project without the key does).
  - `end_state` (true for new films): every shot also has `blocking_end`, each person in the LAST frame, with the
    same fields as `blocking` plus `visible` ("waist up", "legs only, face out of frame") and `face_visible`. The video
    prompt gets "At the end: …" for whoever changes, and the next shot's blocking is checked against it. A person the
    planner leaves out keeps their start state.
  - `reveal_fix` (for a face that comes into view mid-shot: the camera tilts up from the feet, someone turns round;
    found from `face_visible` false → true, or from the prompts' words): `off` (also what a project without the key
    does) | `refs` (H3 gets that person's sheet) | `end_keyframe` (the default for new films: also paint the shot's
    LAST frame with the face, keyframe `<sid>~end`, and pin it as the clip's last frame). For shots that start on
    their own keyframe (rendered fl2va) or continue the previous clip (chain, with the frame pinned last).
  - `clip_refs`: `shot` (the default for new films: H3 gets the pictures of everyone in the shot, its location and its
    props as `<Picture N>`, up to 9, next to the locked frames, so clothes, faces, place and objects hold) | `off`
    (only the locked frames; also what a project without the key does).
  - `mid_frames` (true for new films): a shot's `mid_keyframe` `{"at_s", "prompt"}` is painted (keyframe
    `<sid>~mid`) and locked at that second of the clip with `MiniMaxH3AddGuide`.
  - The plan's `props` (`{id, name, description}`) are objects that matter and recur; each gets a picture
    (`refs["prop:<id>"]`, regenerate/upload/edit like a location) and a shot lists the ones in view in `props`.
  - Ideas from Filmworkbench (MIT), all absent = old behaviour for an older project:
    - `voice_refs`: `auto` (new films) keeps a clean 2–5 s sample of each person's voice, cut (separated when the
      separator is on disk) from the first clip where they alone speak (`project.voices[<cid>]`), and gives it to H3 as
      `<Audio N>` in every LATER clip where they speak (at most 3), so voices stop changing. The source clip and clips
      before it never go stale because of it. An episode copies its series' samples; a new sample of a series character
      becomes the series' own. `off` = none. Who speaks is read from the quoted lines (`moviemaker/dialogue.py`).
    - `speech_rate_s_per_word` (0.28): a talking shot needs about 0.5 + words × rate + 1.2 per change of speaker + 1 s.
      Shorter is a plan problem (back to the planner, a 400 on `PUT .../plan`); 4 s or more longer shows in
      `continuity_warnings` ("without speech"). `0` = no check. The planner also gets the talk rules (keep a question
      and its answer together; line, cut, immediate answer).
    - `location_views`: `2` (new films) paints every place a second picture from the opposite side
      (`refs["location:<id>~rev"]`, the first one turned round by the camera-angle LoRA); a shot with
      `reverse_view: true` uses it. Regenerate/upload/edit it like any location picture.
    - `smooth_joins` (true): at a chained join where both sides hold only ambience, the sound fades into the next clip's
      own sound of the repeated frames; joins with speech or a loud sound are left alone (the assembly log lists them).
    - `subtitles` (true): `<Title>.srt` next to the film (`film.subtitles`), from the planned lines (or re-voiced text)
      timed to where speech is heard, plus narration. `POST .../film/subtitles` writes it again for the current film.
    - Shots may carry `emotional: true` (someone is moved or reacts, close-up or medium: eyes first, one or two small
      signs, one phrase of what goes on inside the speaker); the shot guide has the acting rules.

**CLI (only when the server is down):**
```bash
.venv/bin/python -m moviemaker new "hint or story" --mode pause_after_keyframes --quality draft --length 30
.venv/bin/python -m moviemaker new --file story.txt --notes "..." --dry-run   # plan + graphs only, no GPU
.venv/bin/python -m moviemaker status [<id>]
.venv/bin/python -m moviemaker run <id> [--until plan|keyframes]
.venv/bin/python -m moviemaker approve <id> plan|keyframes                   # then `run <id>` again
.venv/bin/python -m moviemaker restart <id> --from keyframes [--same-seeds] [--drop-uploads] [--no-run]
```
On the command line, `--quality` applies the whole preset. Text under 120 words (`hint_words`) is treated as a hint.

**Choosing options**
- Start with **draft** (480p, 12 steps, no pass 2). For the keeper, `PATCH` the `final` preset values into
  `render`, then resume.
- Each shot lasts about `shot_length_s`, so a 30 s film has about 6 shots. GPU time grows with the number of
  shots times the resolution.
- `POST /api/projects/<id>/impact {"render": {...}}` shows what a change would redo before you make it.

### Make a series

A series is a project with `"kind": "series"`. Its **bible** (`bible.json`: title, logline, style, characters, locations)
and the reference pictures of its cast and places are shared by every **episode**. An episode is an ordinary film
project (`<series id>-e01`, `-e02`, …) with `"series": {"id", "number"}`.
1. Create the series. The text is a premise. Send the render values as for a film. They become the defaults every
   episode copies, and the orientation is fixed for the whole series:
   ```bash
   curl -s -X POST 127.0.0.1:8620/api/projects -H 'Content-Type: application/json' -d '{
     "kind": "series", "text": "A fisher in coastal Kerala and the radio that plays tomorrow'\''s weather.",
     "notes": "Malayalam dialogue, warm and quiet.", "render": {...}, "start": true}'
   ```
   The worker writes the bible, rates it, and makes every character sheet and location plate. Then the state is
   `done` with "cast ready — add an episode". A series has no plan, keyframes, clips or approvals.
2. Check the cast (`GET /api/projects/<sid>` → `bible`, `refs`; open the pictures). To change it, use
   `PUT /api/projects/<sid>/bible {"bible": {...}}` (a 403 means rule 1), `POST .../refs/<key>/regenerate` or
   `.../upload`, then `POST .../start` to make what is stale. A character or place an episode uses can't be removed.
3. Add an episode:
   ```bash
   curl -s -X POST 127.0.0.1:8620/api/projects/<sid>/episodes -H 'Content-Type: application/json' \
     -d '{"text": "Meena hears a storm coming that nobody else believes in.", "input_kind": "hint",
          "title": "", "notes": "", "run_mode": "pause_after_keyframes", "render": {"target_length_s": 30},
          "start": true}'                         # → {"id": "<sid>-e01", "number": 1}
   ```
   The episode's notes are the series notes plus its own. Its writer and planner get the series cast, places and
   style, and the titles and loglines of the earlier episodes. Review and approve it like a film (§3–§5).
- Series characters and places are **locked** in an episode: the plan keeps the series version, whatever an edit
  says. Change them in the bible.
- An episode copies the series pictures into its own `refs/` (`"series": true`). Their regenerate and upload calls
  answer 400. After the episode's keyframes pass, it keeps those copies even if the series pictures change later.
- New characters and places an episode adds **join the series when its keyframes pass**, with their pictures
  (`introduced_in` names the episode). The next episode reuses them.
- The film is `<Series title> – E01 – <Episode title>.mp4`.
- `POST /api/projects/<sid>/replan` (or `restart {"from": "plan"}`) writes the bible again from the premise. A
  series restarts only from `plan` or `refs`.
- CLI: `python -m moviemaker new --series "premise"` and
  `python -m moviemaker episode <sid> "hint" [--story] [--length 30] [--mode pause_after_keyframes]`.

## 3. Watch progress

`GET /api/projects/<id>` returns the whole project. Read `state`: `{stage, status, message, error, progress}`.

| status | meaning | what you do |
|---|---|---|
| `queued` / `running` | in the worker | wait. Poll every 30–60 s, or stream `GET /api/events?project=<id>` (SSE). |
| `waiting_approval` | paused for the plan or the keyframes | review it (§4), then `POST .../approve {"what":"plan"\|"keyframes"}` |
| `idle` | stopped at an `until` point | resume when ready |
| `paused` | low disk or RAM, or paused by hand | fix the cause in `message`, then `POST .../resume` |
| `error` | a step failed | read `error` and `GET .../events?limit=50`, fix the cause, then `POST .../resume` |
| `refused` | an adult guide on a film that is not all adults | fix the guides or the cast, then `POST .../resume`. |
| `cancelled` | cancelled by hand, or its LLM request was aborted on the llm-manager page (`message` gives the reason) | `POST .../resume` if wanted |
| `done` | the film is ready | `film.file` is the mp4, relative to `projects/<id>/` |

Stages, in order: `intake` (story) → `plan` → `refs` → `keyframes` (`review`) → `clips` → `fixes` → `sound` → `film`.
Controls: `POST /api/projects/<id>/{start|resume|pause|cancel|replan|approve|unapprove|restart}`.

**Stop and start again from a stage.** `POST .../restart {"from": "story"|"plan"|"refs"|"keyframes"|"clips"}`
interrupts the current job and makes that stage and every later one fresh. The earlier stages are kept.
- `"new_seeds": true` (the default) gives the redone images and clips new seeds. Without new seeds, the same
  prompts give the same pictures back.
- `"keep_uploads": true` (the default) keeps the images the user uploaded. From `story` or `plan`, uploads are
  never kept, because they belonged to the old plan.
- `"start": false` resets the project without queuing it.
- `"preview": true` only returns what would be made again, and changes nothing. Call it first.
- Nothing is deleted. The old story and plan are renamed to `*.old`, and old images and clips stay in their
  folders; the project just stops using them. An earlier film is never overwritten.
- A restart from `story` writes the story again from the hint. When the input was a written story, it is
  copied back as it was.
- Restarting a whole stage costs much more GPU time than the single-asset fixes in §5. Use those when only a
  few shots are bad.
Files: `GET /api/projects/<id>/file?path=keyframes/...`, or read `projects/<id>/` directly (`project.json`,
`story.txt`, `plan.json`, `refs/`, `keyframes/`, `clips/`).

## 4. Review before you approve

- **Plan** (`plan.json`):
  - Every character has a whole-number `age`, a fixed `description` and a `wardrobe`. Animals have `creature: true`.
  - Each shot is between 1 s and `max_shot_length_s` long (10 s by default). Allow 3 s or more, and leave
    dialogue enough time to be spoken.
  - `continuous_with_next` is used sparingly, and never on the last shot of a scene.
  - Check `rating` and `rating_reasons`. A film is `adult` when every character is 18 or over with a stated age and
    no text mentions a child — or when the material contains sexual content, a minor in it or not
    (`rating_reasons` then says so). Anything else is `all_ages`: a content check on every prompt, and LoRAs rated
    all-ages only.
- **Continuity**: `GET /api/projects/<id>` returns `continuity_warnings` (a held thing that vanishes, people who swap
  sides). Fix them in the plan (`blocking`, `video_prompt`) before approving. In `keyframe_mode: scene` check each
  shot's `start` (`keyframe` | `continue` | `cut`) and, for `cut`, `camera` (`view`, `elevation`, `distance` from the
  Qwen multi-angle LoRA's words); the first shot of a scene is always `keyframe`.
- **Keyframes** (`projects/<id>/keyframes/`): open the images (your Read tool shows them). Look for the right
  people in the right place, nobody duplicated, no broken hands or faces, and no text in the picture. If a vision
  reviewer is set up (`agent.review_keyframes`, `max_redo`), it has already redone the clear failures.
  A shot whose face comes into view mid-shot may also have a painted last frame (`shots["<sid>~end"]`): check that
  face against the character sheet, and that the place, light and clothes match the first frame.
- **End state**: in each shot's `blocking_end`, check that clothes and held things change only through an action in
  the `video_prompt`, and that the next shot's `blocking` starts from it (`continuity_warnings` lists mismatches).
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
| a shot's painted middle frame | as below, with `<sid>~mid`; the moment and text are the shot's `mid_keyframe` |
| a shot's painted last frame | the same keyframe calls with `<sid>~end` (`.../shots/<sid>~end/keyframe/regenerate {"prompt"}` edits `end_keyframe_prompt`; `images/edit` target `keyframe:<sid>~end`). Its clip goes stale. |
| keep a keyframe | `POST .../shots/<sid>/keyframe/approve {"pinned": true}` |
| people touch and the bodies fuse or lose limbs | write each person's `blocking` (posture, each limb, `contact` limb by limb) and use the *Intimate positions for keyframes* guide; `POST .../shots/<sid>/pose/upload` (multipart) adds a pose picture, `POST .../pose/remove` stops using it (the file stays); then `keyframe/regenerate` |
| part of a picture is wrong, or should change (extra limb, duplicate person, turned head, expression, hand placement, body shape, clothing) | `POST .../images/edit` (multipart): `target` (`keyframe:<sid>`, `character:<id>`, `location:<id>`), `kind` `instruct` (only `prompt`: name what changes and where, "remove the extra hand on her left shoulder"; Ideogram finds it and snapback keeps every pixel it didn't change) \| `inpaint` (a PNG `mask`, white = change, or `whole=true`, plus `prompt`) \| `zoom_out` / `zoom_in` (`zoom` 1.1–2, or `box` "x,y,w,h" as fractions to zoom on, e.g. a face) \| `refine` (redraw sharper at `strength`) \| `camera` (`view`, `elevation`, `distance`, the QMA words; always Qwen). Optional `character` id so the face stays theirs, `engine` `ideogram` \| `qwen` (default: Settings → Models → Image edits), `strength` 0.2–1 (Qwen, zoom_in, refine), `grow`, `feather`. The result is a new pinned candidate; the old one stays; with Ideogram `edits_done[].caption` is the JSON caption the magic prompt wrote. Undo: `keyframe/pick` or `refs/<key>/pick {"index"}`. Its clips go stale. |
| turn the camera where it stands (look left, behind, up; a closer view of a face) | `POST .../panorama/make {"target": "keyframe:<sid>"\|"location:<id>", "fov": 65, "prompt": "what is around (optional)", "engine": ""}` paints a 360° panorama around the picture (two inpaint passes on the GPU; result in `panoramas[target]`, `panoramas_pending` while it runs). Then `POST .../panorama/capture {"target", "yaw", "pitch", "fov", "refine": true, "strength": 0.45}` (degrees: yaw right +, pitch up +, horizontal fov; smaller = closer) makes that view the pinned picture at once and queues a sharpen pass. To move the camera *around* the people, use `kind: camera` instead. |
| two touching bodies keep failing | name a pose from the pose library in the shot's `pose_id` (`GET /api/poses`; pictures are grey mannequins made once and shared; `adult` poses only in adult films). `PUT /api/poses/<id>`, `POST /api/poses/<id>/upload` change them. |
| a character sheet or a location plate | `POST .../refs/<key>/regenerate`. `key` is `character:<id>`, `location:<id>` or `location:<id>~rev` (the other side), as in `project.refs`. |
| a voice that sounds wrong or changes | `PUT .../voices/<cid> {"file": "<audio in the project>"}` (upload with `uploads/audio?kind=voice`, or cut one with `sound/voice_from_clip`); `{"file": ""}` stops using it. The clips that use it go stale. On a series this sets the voice for later episodes. |
| one bad clip | `POST .../shots/<sid>/clip/rerender {"new_seed": true}` |
| render options, title or notes | `PATCH /api/projects/<id> {"render": {...}, "title": "...", "notes": "..."}` |
| a few seconds of the finished film | the review loop below |

**Director chat history.** `GET /api/projects/<id>/chat` lists the saved messages (`pending`, `applied`, `discarded`,
`outdated`). `chat` returns the new item with its `id`; `chat_apply {"id"}` applies it (409 when the plan changed
since: ask again), `chat_discard {"id"}`, `chat_clear` moves `chat.json` aside (nothing is deleted).

**Chains.** In `keyframe_mode: scene`, clips are rendered in film order and a clip depends on the one before it
(its saved tail, or last frame). `POST .../impact` lists `reangles` and `chain_cascade`: clips that are stale only
because an earlier clip of the scene is. A review patch that leaves the last frames alone does not cascade.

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

- Fill in every character's `height_cm`, `body` and `voice`, and each shot's `blocking` (who is where, what each hand
  holds, who touches whom), starting from where the previous shot ended.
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
- **Guides** (`data/guides/*.md`, with front matter `title / description / rating / stages / tags` and optionally
  `durations: Label 4-7; Label 5-9` or a `| # | Label | 4–7 s |` table in the body: suggested screen seconds the
  planner sizes shots to) steer the
  writer. `GET /api/guides` lists them. Use an existing guide that fits before you write a new one. An adult guide
  is refused unless every character is an adult with a stated age.

## 7. Everything else the dashboard does

The browser uses only the REST API below. An agent can do everything a person can do, as long as it calls the API
the same way. `<id>` is the project id.

**Sound** (Project → Sound). A sound change only marks layers stale. Run `POST .../resume` to make them and
reassemble the film.
- `GET .../sound` returns the current `spec`, and also:
  - `assets`, the sounds already made, each with its length;
  - `todo`, the stale sounds;
  - `engines`, which sound engines are on disk (an engine with `ok: false` can't be used: rule 3);
  - `voices`, the library voices;
  - `timeline` and `shots`.
- `PATCH /api/projects/<id> {"sound": {...}}` changes the spec. **Each top-level key you send replaces the old
  one entirely.** To add a narration line, send the whole `narration` list: the old lines plus the new one.
  - `video`: `{"mode": "full" | "dialogue" | "effects" | "off", "volume": 1.0}` is the sound H3 made for the
    clips. `dialogue` keeps only the voices. `effects` keeps everything except the voices (use it for
    narration-led films).
  - `music`: a list of `{"id", "file", "shot": null|"<sid>", "offset", "length_s": null, "volume", "fade_in",
    "fade_out", "loop"}`. `shot: null` starts at the beginning of the film. `offset` is seconds into the shot.
    `file` must already be uploaded.
  - `narration`: a list of `{"id", "shot", "offset", "text", "lang": "Auto", "speed", "volume", "voice": {...}}`.
    `voice.kind` is one of:
    - `design`, with `gender`, `age`, `pitch`, `style` and `accent`. Values:
      - `gender`: `male`, `female`;
      - `age`: `child`, `teenager`, `young adult`, `middle-aged`, `elderly`;
      - `pitch`: from `very low pitch` to `very high pitch`;
      - `style`: `whisper`;
      - `accent`: e.g. `indian accent`;
      - `"None"` for any you don't want to set.
    - `clone`, with `ref` (an audio file) and `ref_text` (its words; leave it empty and they are transcribed).
    - `library`, with `library` (a name from `voices`).

    Instead of a voice, you can give `file`, a recording that was uploaded.
  - `sfx`: a list of `{"id", "shot", "offset", "volume"}`, plus either a `file` or a `prompt`. With a prompt, also
    send `duration` and `match_picture` (true makes the effect follow the shot's picture).
  - `revoice`: a list of `{"shot", "ref", "ref_text", "text"}`. The shot's lines are said again in the voice from
    `ref`.
  - `duck` `{"enabled", "amount_db"}`, `narration_ducks_video_db` and `loudnorm` control the final mix.
- Uploads are multipart:
  - `curl -F file=@track.mp3 '.../uploads/audio?kind=music'` (`kind` is `music`, `narration`, `sfx` or
    `voice`). It returns `{"file": ...}`: put that path in the spec.
  - `POST .../sound/voice_from_clip {"shot": "<sid>", "start": 0.5, "end": 4.0}` cuts a voice reference from a
    clip. It needs at least 1 s of speech.
  - `POST .../sound/transcribe {"file": "<path in the project>"}` returns the words that are spoken.
  - `POST .../review/separate` splits every clip's voices from its other sounds, so they show apart in the
    review. This is a GPU job.

**Uploading your own pictures** (multipart, PNG, JPEG or WebP). The image is pinned and replaces the generated
one:
- `curl -F file=@frame.png .../shots/<sid>/keyframe/upload`
- `curl -F file=@face.png .../refs/character:<id>/upload` (also works for `location:<id>`)

**Other models for one asset.** Regenerate and rerender also take
`{"models": {"unet": "...", "loras": [{"name": "...", "strength": 1.0}]}}`. A clip takes
`{"models": {"video_pass1": {...}, "video_pass2": {...}}}`. `GET /api/options/comfy` lists the models and LoRAs
on disk, with their ratings. An all-ages film can only use LoRAs rated `all_ages`.

**Review comments**
- `GET .../review` returns the film's timeline, tracks and comments.
- `PUT .../review/comments/<cid>` changes a comment. You can send any of `text`, `track`, `category`, `status`,
  `start` and `end`.
- `DELETE .../review/comments/<cid>` removes a comment. This deletes only the comment, not a file.
- `GET .../review/pauses?min_s=2` lists every stretch of 2 s or more without speech, with its shot and the lines
  before, in and after it (`talk`: near dialogue). Exact only when the voices were separated (`exact`).
- `POST .../review/story_check` runs in the background: the reviewer LLM (vision) watches the film's frames and what is
  said WITHOUT the plan, writes the story it understood and where it stumbled, then compares with the plan. Result in
  `GET .../review` → `story_check`; serious faults are added as comments with status `suggested` (set `open` to keep
  one; `suggested` comments are never planned). `agent.story_check: "after_film"` runs it after every film.
- `POST .../unapprove {"what": "plan"|"keyframes"}` takes back an approval.

**Guides** (Guides page)
- `GET /api/guides` lists them. `GET /api/guides/<gid>` returns one.
- `POST /api/guides` creates one. Body: `{"title", "description", "rating": "all_ages"|"adult", "stages": ["story",
  "plan", "shots", "chat", "fixes"], "tags": [...], "body": "markdown"}`. `PUT /api/guides/<gid>` changes one.
- Write `description` as *when to use it*. The planner reads it when it assigns guides to scenes.
- A guide whose text has sexual words is rated adult, and that rating is locked.
- `curl -F files=@a.md -F files=@b.md /api/guides/import` imports `.md` files that have front matter.
- `POST /api/guides/<gid>/duplicate` copies a guide. `.../archive` moves it to `data/guides/archive/` (nothing is
  deleted).
- To attach guides to a film: `PATCH /api/projects/<id> {"guides": {"film": [ids], "pool": [ids], "pool_all": false}}`.

**Prompts** (Settings → Prompts)
- `GET /api/prompts` lists them: `planner`, `shot_prompt_guide`, `reviewer`, `hint`, `content_check`, `director`,
  `fix_planner`, `series` and `story_check`.
- `PUT /api/prompts/<name> {"text": "..."}` saves an edited copy to `data/prompts/`.
- `POST /api/prompts/<name>/reset` goes back to the default, and keeps your copy as `.bak`.
- Ask the user before you change a prompt. A prompt change affects every film.

**Settings** (Settings page). These affect every film, so ask the user before you change them.
- `GET /api/settings` returns them. API keys come back masked.
- `PUT /api/settings` sends only the sections you change, and they are merged in. Two exceptions:
  `lora_library` and `model_presets` are replaced as a whole, so send all of each.
  - An LLM profile's key changes only when you send a new `api_key`.
  - Never send `profiles_complete: true`: it deletes every profile you leave out.
- The sections are:
  - `llm` (`planner`, `reviewer`, `profiles`);
  - `connections`;
  - `models` (default models per stage);
  - `render` (defaults for new films);
  - `agent` (`run_mode`, `review_keyframes`, `max_redo`, `hint_words`, `min_free_disk_gb`, `min_free_ram_gb`,
    `story_check`);
  - `previews`;
  - `dashboard` (host, port, token).
- To check them:
  - `POST /api/settings/test/llm {"name": "<profile>"}`;
  - `POST /api/settings/test/comfy`;
  - `POST /api/settings/test/manager`;
  - `POST /api/options/llm {"name": "<profile>"}` lists that provider's models.
- Other read-only calls:
  - `GET /api/defaults` returns the render defaults, quality presets, run modes and clip modes;
  - `POST /api/sizes {render}` returns the pixel sizes and shot frames a render setting gives.

**Share page** (friends review drafts; code `moviemaker/share.py`, `server/share_site.py`, `server/share_page.html`, files in `data/share/`)
- The page lists shared films, pictures and texts. It is at `/share/` on the dashboard, and alone on port **8621** (page, list and listed
  files only, read-only). Public address: https://ch4050.a.pinggy.link/review/ (owner's Pinggy tunnel → nginx on 192.168.0.245, `/root/nextcloud_stack/nginx/nginx.conf`, `location ^~ /review/` → 8621). Don't set up another tunnel unasked.
- `POST /api/projects/<id>/share` puts a finished film on it, public at once; on a series `{"episodes": [ids]}` (all finished ones
  without it). `DELETE /api/share/<item>` takes one off; `GET /api/share` lists them; `PUT /api/share {"url"}` saves the public link.
  The **Share** button on film and series pages does the same. Share only what the user names.
- A file that is not a project's film: `.venv/bin/python -m moviemaker.share add <file> "<title>" "<group>"`.

**What an agent can't do that a person can.** An agent can't watch motion or listen to the film.
- To check the picture, cut frames out of the film and look at them:
  `ffmpeg -ss 12.5 -i "projects/<id>/<Title>.mp4" -frames:v 1 <scratch>/f.png`.
- Judge the sound from the plan and from `sound/transcribe`. Ask the user to check lip sync, voices and music
  by ear.

## 8. Troubleshooting

| symptom | likely cause → fix |
|---|---|
| `paused`: low disk or RAM | Clear space only with the user's OK (rule 2). `POST /free` to ComfyUI frees VRAM and RAM. |
| stuck in `queued` | Another project is running (`/api/status` → `current`, `queue`). There is one GPU worker by design. |
| ComfyUI won't start | llm-manager has the GPU for an LLM. Check `/api/status` → `manager`. `data/gpu.lock` is the session lock. |
| LLM JSON errors while planning | `POST .../replan`. Check the planner profile with `POST /api/settings/test/llm`. |
| an LLM step takes forever (GPU busy, served by the slow CPU fallback) | Cancel here can't interrupt a running LLM call. Abort the request on llm-manager's `/monitor` page (or `POST :8600/api/monitor/requests/<rid>/abort`). The project stops as `cancelled` with "aborted on the llm-manager page". For the future, llm-manager's *Cloud fallback* (on its :8600 page, policy `first`) can send such requests to a cloud LLM instead. That setting affects every agent on the machine, so ask the user before changing it. |
| a face changes between shots | Regenerate that character's sheet, or name the character in `keyframe_prompt` without describing them again. |
| a voice changes between shots | Add a review comment on the `dialogue` track, and use the `revoice` fix. |
| sound engine "not available" | Its model isn't on disk. Don't download it without the user's agreement (rule 3). |
| `PUT .../plan` returns 403 | The plan was refused (rule 1). Don't change ages to get around it. |

## 9. Working on the code

```
moviemaker/  agent.py (state machine + worker), planner, keyframes, reviewer, render, workflows (ComfyUI graphs
             in code), sound, assemble (ffmpeg), schema (plan + frame grid), rating, guides, dialogue
             (who speaks, speech time), subtitles, storycheck,
             config (defaults <- .env <- data/settings.json), project, series (bible, episodes, shared pictures),
             llm, comfy, gpu, resources, cli
server/      app.py (FastAPI REST + SSE), static/ (plain JS, no build step)
prompts/     default LLM prompts. Edited copies in data/prompts/ take precedence (a reset keeps a .bak).
tests/       .venv/bin/python -m pytest -q   (no GPU needed)
```
- New options go in the dashboard, both in Settings and in the per-project form, not only in `.env`.
- The output file is `<Film Title>.mp4`, never a fixed name.
- After a server code change, restart `serve`. Projects that were running come back as `paused`. Resume them.

## 10. The kids' channel (`channel/`, `data/channel/`)

Source of the hahakidstamil pipeline (04:00 film, 12:35 weekend and 19:30 posts, Discord DMs), merged from the old job repo.
- `channel/legacy/`: the channel's own renderer (film.py → movie.json → `render_movie_2pass.py`, `check_plan.py`, `render_batch.sh`).
- `channel/jobs/`: `daily/` (`run_daily.sh`, `post_evening.sh`, `story_queue.py`, `check_hook.py`, prompts), `instagram/`, `youtube/`,
  `pinterest/`, `notify/`, `cleanup/`, `systemd/` (unit templates). Bash scripts set `CODE` (= `channel/`) and `DATA` (= `data/channel/`);
  `CHANNEL_DATA` overrides `DATA` for tests (`DRY_RUN=1 CHANNEL_DATA=<scratch> bash channel/jobs/daily/run_daily.sh`).
- `data/channel/` (never committed): `stories/`, `queue/NN-slug/`, `daily/<date>/` + `status.log`, posted logs, `notify/`, `.env` (root-only).
- GPU: one lock for both render paths, `data/gpu.lock`. The legacy batch waits for it (`GPU_LOCK_WAIT`, 2400 s) instead of failing.
- Docs: `docs/channel/{RULES,OPERATIONS,MIGRATION}.md`, `docs/channel/runbook/`, `docs/channel/HANDOFF.md`.
- Status (2026-12-12): cut over. The services run `channel/jobs/daily/*` with `data/channel/` as the working directory; see
  `docs/channel/MIGRATION.md` (rollback, container notes).
- **Channel tab** (dashboard `#/channel`, API `/api/channel/*`, code `server/channel_api.py` + `server/static/channel.js`, logic in the
  `channel` package; settings in `data/channel/settings.json` + `secrets.json` (change them in the tab or `PUT /api/channel/settings`, never by
  hand; `python -m channel get <key>` reads one)). What it does:
  - **Overview**: today's jobs, next run, queue, films table, live log; pause / resume / run now / stop per job.
  - **Stories**: queue (reorder, hold, pin to a date, reject, approve → ready), a 21-day calendar, the writer (`channel/writer.py`: Claude as an
    agent, or any OpenAI-compatible / llm-manager model as JSON with 3 repair rounds). An empty queue at 04:00 makes `run_daily.sh` write one film
    (`stories.auto_write_when_empty`). Entries are `film.py` (engine `legacy`) or `mm.json` (engine `moviemaker`: a movie-maker project run by
    `channel/engines.py` through this dashboard's API).
  - **Schedule**: times, 1 or 2 films per weekday, platform switches; Apply rewrites the three timers (`channel/timers.py`, backups `.bak-<date>-channel`)
    and rewrites the PC plug automations on 245 from every
    channel's schedule (`channel/ha.py`, `docs/channel/runbook/home-assistant.md`; also on a reschedule and by *Refresh on Home Assistant*, which
    lists each job's switch-on time and switch-off URL). Never edit those automations by hand.
  - **Posting**: account check before every post (`channel/preflight.py`: right Instagram profile / YouTube channel / Pinterest board, signed in, allowed to
    post; warn-only unless `accounts.preflight.enforce`), a view-only live picture of the browser container, the self-heal timeline
    (`channel/heal.py`: one whitelisted action per step, never CAPTCHA/password/2-step), Retry now / Reschedule (a one-off `hahakids-repost-*` timer
    that runs `post_evening.sh` with `REPOST_DAY`/`REPOST_AT`).
  - **Live progress** (`channel/progress.py`, `GET /api/channel/live`, `/live/<day>/<slot>`): every run (film, film 2, noon, evening, a Retry now / Run now) shows as steps
    (SEO → browser → account check → Instagram → YouTube → Pinterest → finish; films: pick → hook → render n/M → listen → review → copy), the plain headline, elapsed
    time, last-update age, self-heal rows, a view-only browser picture and the log lines, on Posting and Overview and as a chip on every Channel tab. It only reads
    the `status.log` lines the scripts already write.
  - **Browser poster** (`llm.poster.backend`): `claude` (Claude-in-Chrome extension, X control fallback) or `dsh` (DeepSeek Harness with a local model, run by
    `channel/poster.py` / `python -m channel dsh-run <task>` through the Playwright attach proxy on :9224; one browser task at a time via `data/channel/browser.lock`).
    Optional write-only API keys (`secrets.json`: `llm_key:llm-manager`, `dsh_api_key`) are passed as `Authorization` / the child's environment only. Test button = a read-only
    YouTube Studio check (`POST /api/channel/poster/test`).
  - **Analytics**: read-only sync of the Instagram/YouTube numbers, experiments with verdicts, ideas for new films (drafts only), `channel/analytics.py`.
  - **Cleanup**: scan + delete of published films' mp4s (`channel/cleanup.py`); deletes only exact paths from the fresh scan after a typed confirmation (Select all / none and per-group boxes only tick boxes).
  - **Settings**: every AI role (writer, healer, analyst, title, reviewer, poster) picks Claude, a cloud endpoint or the local llm-manager; logo and title
    (`channel/jobs/youtube/add_title.py`, preview via `channel/branding.py`); heal, analytics, Home Assistant.
- **Several channels.** hahakidstamil is the *main* channel (`data/channel/`, units `hahakids-*`). Every other channel is a folder
  `data/channels/<id>/` with a `channel.json`, its own settings, films, logs and accounts, and units `mmchan-<id>-*`. A folder with that marker is
  never treated as the main channel. The kids' rules (`RULES.md`, Tamil, made for kids) bind hahakidstamil only; another channel follows its own
  *What this channel is* text (`about`) and `posting` settings.
  - `GET/POST /api/channels` lists and adds (`{"name", "instagram", "youtube", "series"}`, links may be empty); `PATCH /api/channels/<id>` renames or
    archives (deletes nothing). Every `/api/channel/*` call takes `?channel=<id>`; without it, it acts on hahakidstamil. On the command line set
    `CHANNEL_DATA=<repo>/data/channels/<id>` before `python -m channel …`.
  - Films of another channel are finished movie-maker films: `GET /api/channel/films?channel=<id>`, `POST` `{"project", "kit": {"title", "description",
    "tags", "caption"}}` adds one, `POST …/films/post {"entry", "at"?}` **publishes** it (one a day; only when the user asks). `channel/films.py`.
  - **Two posts a day** (any other channel): its Schedule tab sets Off / 1 / 2 per weekday (`schedule.post_days`, `films_per_day`, `noon_time`).
    The second post is `mmchan-<id>-noon` (`POST_SLOT=noon`, film noted in `daily/<day>/film2/`), film making makes two films that day, and
    Home Assistant gets a second switch-on.
  - **Making films** (`channel/making.py`, settings `making`, its Schedule tab): `when` `off` | `after_main` (run_daily.sh starts
    `mmchan-<id>-film.service` once hahakidstamil's 04:00 job has finished; on a Home Assistant boot the power-off waits for it) | `time` (its own
    `mmchan-<id>-film.timer`). The job takes the first of `making.ideas` (removed when done), else (`when_empty: auto`) the next series episode or an
    idea from the writer AI (Claude may search the web for trends) built on the channel's `about`; renders it as an autonomous movie-maker project
    (`single_shot`, `min_s`–`length_s`, `orientation`, `quality`) and adds it to Films, on hold while `hold` is true. Log `daily/<day>/make/status.log`,
    Overview card "Today's film" (pause, stop, run now). `python -m channel make-film [--force]`.
    `making.prepared` lists planned projects (`{"project","title","text","hook"}`, stopped with `start {"until": "plan"}`): the job takes
    the first and only renders it; one that fails goes to the end of the list.
    `making.guides` are movie-maker guides the idea, story and prompt writers follow. `making.review_guide` + `making.review_llm`
    (a profile with vision) check every finished film from its frames (`channel/review.py`, result in the queue entry's
    `review.json`, shown in Films): a serious fault, or no answer, leaves it on hold. Films added by hand are not checked;
    `CHANNEL_DATA=… python -m channel review-film <entry>` checks one (it does not change the hold).
  - **Browser container**: a job that needs it (`browser.hold()`, post_evening.sh, pin_backfill.sh) starts `claude-desktop` when it is
    stopped and stops it again (Chrome closed first) when the work is over. One that was already running is left running.
  - **Claude sign-ins** (`channel/signin.py`, `GET /api/channel/signins`): every Channel tab shows when the PC's and the browser
    container's sign-ins end (warns 5 days before). Only the user can sign in again; every browser post needs the container's.
  - Channel addresses are `#/channel/<id>/<tab>`, hahakidstamil included. `GET /api/channels/busy` says which channel holds the posting browser
    and the film maker; Run now / Retry now wait behind another channel and refuse only for a job of the same channel.
  - **One job at a time across channels**: every film job (run_daily.sh too) holds `data/channels/film.lock`; a second one waits. Posts queue on
    the browser lock. `GET /api/channels/schedule` lists every channel's times with notes where two coincide (shown on every Schedule tab).
  - The movie-maker engine reaches the dashboard at its configured host and with its token when `moviemaker.url` is the default loopback
    address and no `moviemaker_token` secret is set (`engines.target()`).
  - Accounts: a platform without a link is skipped (`unset`). Before each post the account check reads which account is open and switches with the
    site's own switcher; with more than one channel, a wrong or unconfirmed account blocks that platform. It never signs in: a missing login is
    reported as "log in once". One channel at a time uses the browser (`channel/browser.py`, `data/channels/browser-account.lock`).
  - The AI models, endpoints and keys are shared. The Tamil writer and the 04:00 film job are main-only. Pinterest is off for a new
    channel (Settings: username and board; Schedule: the switch; its pins are in English). Cleanup works per channel: another channel's film is
    offered only when it is posted on every platform that is on and its movie-maker project still holds the same file. Home Assistant wakes the PC for another
    channel's posts and timed films too, and they switch it off again. It posts by itself only when posting days are chosen in its Schedule.
  - In scripts and code take names, ids, links and texts from `channel/tasks.py` and the settings, never as constants.
  Tests: `.venv/bin/python -m pytest -q tests/test_channel_*.py`.
