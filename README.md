# Movie Maker

Story or hint in, film out. An LLM writes the story (from a hint) and the shot plan. **Qwen Image 2.1** draws the
character sheets, location plates and a start keyframe for every shot. **MiniMax H3** (2-pass, in ComfyUI) animates
each shot with sound. ffmpeg assembles `<Film Title>.mp4`. A web dashboard runs and edits everything, including a
review editor where you comment on the finished film's timeline and only the frames you flag are regenerated.

## Run

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env          # optional: first-run defaults; everything is editable in the dashboard
.venv/bin/python -m moviemaker serve        # http://127.0.0.1:8620
```

Command line, without the dashboard:

```bash
python -m moviemaker new "a hint or a story" [--file story.txt] [--title T] [--mode autonomous]
                         [--quality draft|final] [--orientation 9:16] [--length 60] [--planner claude] [--dry-run]
python -m moviemaker new --series "a premise" [--title T] [--notes N] [--orientation 9:16] [--length 60]
python -m moviemaker episode <series> "a hint or a story" [--story] [--length 60] [--mode pause_after_keyframes]
python -m moviemaker run <project> [--until plan|keyframes]
python -m moviemaker approve <project> plan|keyframes
python -m moviemaker status [<project>]
```

`--dry-run` plans the film, then writes every ComfyUI graph to `projects/<id>/work/dry-run/` without queuing.

## Example film

`projects/a-curious-grandmother-teaches-her-teenag/` is a finished project, so the dashboard shows a complete film
on first start: *The Second Dosa*, 12 s, made from the one-line hint *"A curious grandmother teaches her teenage
grandson to make dosa on a rainy evening; the first one sticks to the pan, the second one is perfect."* It holds the
story the LLM wrote, the shot plan, the character sheets and location plate, the keyframes, each shot's clip and
the assembled `The Second Dosa.mp4` (draft quality: 480p, 12 steps, no pass 2).

## Movies and series

**New → Movie** makes one film. **New → Series** starts from a premise. The LLM writes the *series bible*: the
series title and logline, one visual style, the main cast (each with an age) and the main places. Their character
sheets and location plates are painted once. After that you add **episodes** whenever you like, from a hint or a
whole story:

- Every episode uses the series' people and places, with the same pictures, so faces, outfits and places match
  from episode to episode. The episode's writer and planner also know the earlier episodes.
- An episode may bring in new people or places. They join the series once you approve that episode's keyframes,
  and later episodes reuse them.
- The series page has the cast and places (edit them, add more, regenerate or upload a picture), the episodes, and
  the defaults new episodes copy (render options, models, guides, notes). The orientation is the same for the
  whole series.
- Inside an episode, series characters and places are locked; you change them on the series page. An episode keeps
  the pictures it was made with, so changing the series art later never changes a finished episode.
- Each episode is saved as `<Series title> – E01 – <Episode title>.mp4`.

## Channels (posting to Instagram and YouTube)

The **Channel** tab posts finished films. It can hold several channels: pick one at the top, or press **Add channel** and give it a name and its
Instagram and YouTube links (they can be added later). Each channel has its own films, texts, schedule, accounts and numbers. All of them post
through one browser: before each post it checks that the channel's own account is open and switches to it if not. You sign in to each account once.
A new channel posts only when you press **Post now**, until you choose posting days.

## Pipeline

1. **Story**: a hint (under `hint_words` words) is expanded into a story.
2. **Plan**: the cast (each with an age, height, build and voice), locations, style, scenes and shots, checked by rules (H3's 5+17n frame grid,
   ids, at most 16 references per keyframe, continuity only inside a scene). In an episode, the series' characters,
   places and style are kept as the series has them. Every shot also lists *blocking* (where each person is, what they
   hold, who they touch) that starts from where the previous shot ended, and the cast goes into every keyframe and
   video prompt, so heights, seats and held things carry from shot to shot. Warnings flag a prop that vanishes or two
   people who swap sides. A *pace* setting (slow, normal, fast) shapes dialogue and action per shot; new series
   default to slow. **Length**: set a target, or let the writer decide (the default for new films), optionally
   under a limit. **Start and end state**: each shot also records every person at its last frame (where, posture,
   held things, clothes, how much of them is in view, whether the face shows); the video prompt is told where each
   one must end up, and the next shot must start from there.
3. **Rating** from the cast: *all-ages* unless every character is 18 or over. All-ages films get a content check on
   every prompt and may only use LoRAs rated all-ages. A minor in sexual content is refused, and the refusal sticks.
4. **References**: character sheets and location plates (Qwen 2.1). For new films a character sheet is
   a close-up of the face; the body and the clothes are written into every keyframe and clip prompt (*Character pictures
   show* in the project's render settings switches back to the full body in the usual outfit).
5. **Keyframes**: with *one keyframe per scene* (the default for new films) Qwen paints only the first frame of each
   scene, from the references (`<imageN>`), plus any shot the plan marks as a new keyframe. With *one per shot* every
   shot gets one. Shots where people touch get extra care against fused bodies (real CFG, more steps, no turbo,
   several candidates, a stronger negative prompt, and a reviewer check that counts heads and limbs). You can upload
   a pose picture for a shot. An optional vision LLM reviews each keyframe and redoes the failures. *Images per
   keyframe* (1–4) sets how many candidates are painted; touching shots can use their own number. When a face only
   comes into view during a shot (the camera tilts up from the feet), the shot's last frame is painted too, face
   visible, and appears beside the first as "last frame".
6. **Clips**: H3 per shot. Each shot of a scene says how it starts: `continue` (the clip begins from the previous
   clip's last 22 frames and their sound, through H3's guide input; the overlap is trimmed from the film; character
   sheets are added only for people new to the shot), `cut` (the previous clip's last frame is re-shot from a new
   camera angle by the Qwen multi-angle LoRA, then animated) or `keyframe`. Redoing one clip redoes the ones that
   continue from it, and the dashboard says so first. With one keyframe per shot the old hybrid applies: i2va, or
   fl2va into the next shot's keyframe when marked continuous. A shot with a painted last frame runs first-to-last
   (fl2va) and gets the revealed person's sheet, so the face matches. With *video references* on (the default for new
   films) every clip also gets the pictures of everyone in the shot, the place and the props (objects the plan says
   matter, each painted once), and a frame the plan sets inside a shot can be painted and locked at that second. Pass 2 (latent upscale + turbo refine) is optional.
7. **Review fixes**: patches and trims from the review editor (below).
8. **Sound** (only when the film has sound layers): each clip's voices are separated from its other sounds
   (MelBandRoFormer), narration is spoken by OmniVoice (a designed voice, a copied voice, or a library voice),
   sound effects come from MMAudio (optionally following the shot's picture), and re-voiced shots are made.
9. **Film**: `<Film Title>.mp4` plus a poster. A new assembly never overwrites an old one: it writes ` (2)`, ` (3)`, …

Run modes: `autonomous`, `pause_after_keyframes`, and `pause_after_plan_and_keyframes` (approve the plan, then
the keyframes). Everything is resumable. An edit makes stale only what depends on it, and the dashboard says what
will be redone before you apply a change.

## Review editor (Project → Review film)

- A player with frame stepping, playback speed and loop-selection.
- A zoomable timeline with tracks for the film strip, the shots (with their clip mode and any patches), the
  final mix, and one row per sound source: dialogue, the clips' own effects, narration, sound effects and music,
  each with its items labelled. Click an item (a narration line, an effect, a shot's dialogue) to select exactly
  its stretch and point a comment at it. Your comments are shown on that row.
- Drag on the timeline (or press `I` / `O`) to select a stretch, press `C`, and write what is wrong. Give the
  comment a category, and say whether it is about the picture, the sound or both. Each comment records which shots
  and which frames of their clips it covers.
- **Plan fixes**: the planner LLM reads the comments, the shots' prompts and frames grabbed from the film (when the
  profile has vision), and proposes the smallest fix for each comment:
  - **patch**: regenerate frames *a–b* of one clip only. The stretch is widened to a valid H3 length (5+17n, at
    least 22 frames) and rendered as fl2va between the clip's own frames at both ends, so it joins seamlessly. Then
    it is spliced back in. *Keep* chooses new picture and sound, new picture with the old sound, or new sound only.
  - **trim**: cut frames out, with no rendering.
  - **reshoot** or **new keyframe**: rewrite that shot's prompt and render just that shot again.
  - **sound**: change one sound layer (volume, timing, words, effect, or drop it); only that layer is made again.
  - **re-voice**: say a shot's lines again in the voice from another shot; the picture stays.
- You can edit every proposed fix (frames, prompt, keep), switch it off or watch its stretch, then **Run**. Only those
  frames or shots are rendered, and the film is reassembled.

## Sound (Project → Sound)

- **Sound from the clips**: everything H3 made, dialogue only, effects only (for narration-led films), or off.
- **Music**: uploaded tracks, each starting at a shot plus an offset, with volume, fades, length and loop. Music
  dips under dialogue and narration.
- **Narration**: lines anchored to shots. The voice is designed (gender, age including child, pitch, whisper,
  accent), copied from an uploaded recording or a stretch of a clip (its words are transcribed by llm-manager's
  whisper when left empty), a library voice, or your own recording. Child and teenage voices are not used in
  adult-rated films.
- **Sound effects**: described in words (MMAudio) or uploaded files.
- **Re-voice a shot**: when a character sounds different from one shot to the next, the shot's lines are said
  again, with the same words and timing, in the voice from another shot. Only the sound changes.
- One ffmpeg pass mixes everything after the picture is assembled, with ducking and loudness normalisation.
  Only stale sounds are made again. A sound engine is used only when its model files are already on disk:
  nothing is downloaded.

## Edit pictures (Project → Images → ✎ Edit)

Any keyframe, character sheet or location plate can be changed without redoing it all:
- **Paint & change:** paint the area, say what it should become ("remove the extra limb", "turn her head slightly
  left", "she smiles"). Only the painted area is redrawn; the rest of the picture is copied back unchanged. Pick
  who is in the area and their sheet goes along, so the face stays theirs. Presets, strength, edge softness,
  undo, and the keys `[` `]` (size), `E` (eraser), `Ctrl+Z`.
- **Whole picture**, **Camera angle** (wider, closer, lower, higher, from the side, over the shoulder; Qwen
  multi-angle LoRA) and **Zoom out / in**.
- Every edit is a new candidate next to the old one: click the old thumbnail to undo. Clips that used the picture
  are redone on resume.

## Pose library (Guides page → Poses)

16 named arrangements of two people (hug, kiss, cuddle; adult positions only in adult films), drawn once as grey
mannequins and shared by all films. The planner names one in a shot's `pose_id`; Qwen arranges the people as posed
while faces, bodies and clothes come from their own pictures. Edit the wording, or use your own picture.

## Guides (Guides page)

Markdown files of instructions for the writer (`data/guides/`): title, description (when to use it), rating,
the steps it applies to (story, plan, shots, director chat, review fixes) and tags. A film uses a guide for the
whole film, or puts it in its scene pool, and the planner assigns it to the scenes it fits; the plan editor
shows each scene's guides. A guide can list suggested screen times (`durations:` in its front matter, or a table
in its body) that the planner uses to size shots. The director chat keeps its history with the project. Import as many `.md` files as you like (drag and drop works). Adult guides are used
only when every character is 18 or older with a stated age. Archiving moves a guide to `data/guides/archive/`.

## Dashboard

- **Projects**: status, rating, queue position and thumbnail. One GPU worker runs projects one after another.
- **New film**: the story or hint, run mode, the planner and reviewer LLMs, every render option up front (quality
  preset, orientation, resolution, 2-pass, steps, shot lengths, clip mode, seeds, keyframe options, audio and music,
  transitions, codec, title card), and a live summary of the output size, number of shots and GPU time. It also has
  **Models & LoRAs** for all five stages: character sheets, location plates, keyframes, video pass 1 and video
  pass 2.
- **Project**: a stepper; a live preview of the image or clip being sampled (step, sigma, ETA); a story editor;
  a plan editor (cast and ages, locations, every shot's prompts, timing, continuity, per-shot mode, seed, pass 2 and
  models); image galleries (approve, pick a candidate, regenerate with other models, upload your own); clips
  (render again); the film; per-project settings; a director chat (plain-language edits, shown before they apply);
  and the log.
- **Settings**:
  - LLM profiles (Anthropic or OpenAI-compatible: base URL, model list, masked API key or key file, effort,
    vision, extra headers, a Test button), and which profiles plan and review;
  - connections;
  - default models and LoRAs, and saved model presets;
  - the LoRA library (engine, trigger words, default strength, rating);
  - render defaults; prompt editors (reset keeps your copy as `.bak`); agent and preview options;
  - the dashboard host, port and token.

Settings are saved to `data/settings.json` (mode 0600). API keys never go back to the browser in full. The
dashboard listens on 127.0.0.1, and needs a token before it can listen anywhere else.

## Delete a project

Project → Settings → **Delete project…** (a series: Defaults tab) removes the whole project folder from the disk: story,
plan, pictures, clips and films. You type the project id to confirm. It can't be undone, a running or queued
project must be cancelled first, and a series is deleted only together with its episodes. Deletions are listed in
`data/deleted_projects.jsonl`.

## Progress and safety

A progress panel sits at the bottom of every page. It shows the film being made, its stage, an overall
percentage, the current job's step and time left, and a live preview. It also shows when a film needs your
approval, has paused, or failed. Minimise it to a small pill; the choice is remembered.

Before every ComfyUI job the worker checks free disk and RAM (**Settings → Agent**, 30 GB and 8 GB by default),
and pauses the project with a message when either is low. While a job runs, it interrupts its own job if either
falls below half of those limits. The sidebar shows both.

## GPU

The worker takes `data/gpu.lock` (flock) for each GPU session and asks llm-manager to start ComfyUI
(`POST /api/comfyui/start?force=true&wait=true`). LLM work happens between sessions. The lock file is listed in
llm-manager's `media_hold_files`, so it doesn't hand the GPU to an LLM in the middle of a session (`render_lock_files`
would also refuse our own ComfyUI start).

## Layout

```
moviemaker/   config, schema, project, llm, comfy, gpu, workflows (ComfyUI graphs built in code), rating,
              planner, keyframes, reviewer, render, assemble, agent (state machine + worker), series (bible,
              episodes, shared pictures), cli
server/       app.py (FastAPI, REST + SSE) and static/ (index.html, app.js, review.js, series.js, style.css; no build
              step)
prompts/      default LLM prompts (edited copies live in data/prompts/)
projects/     one folder per film: project.json, story.txt, plan.json, refs/, keyframes/, clips/, <Title>.mp4
tests/        pytest (graphs, frame grid, rating, LLM JSON repair, assembly timeline, splicing, review API)
```

## Credits

Several review and acting ideas come from [Filmworkbench](https://github.com/Mithoslol/Filmworkbench) (MIT), another
MiniMax H3 film tool whose docs report what helped across many test films: one voice sample per speaker, sizing talking
shots from their words, quieter acting with the eyes leading a reaction, two views of every room, a pause list, a story
check that watches the film before reading the plan, and smoothed ambience at clip joins. The code here is our own.
