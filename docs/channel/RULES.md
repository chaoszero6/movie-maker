# Movie Maker — instructions for making a film

> **Paths changed on 2026-12-12 (the channel was merged into movie-maker; see `docs/channel/MIGRATION.md`).** Code is `channel/`, data is
> `data/channel/`, docs are `docs/channel/`. Commands here run from `/root/temp/movie-maker`. This file was rewritten mechanically: if a
> path is wrong, fix it and tell the owner. Until the live cutover is done (MIGRATION.md), the timers still run from the old repo.

**Operating the channel (daily check, recovery, posting, refilling the story queue, reporting) is in `docs/channel/OPERATIONS.md` and
`docs/channel/runbook/`; any agent (Claude, dsh, codex) must read it. `docs/channel/HANDOFF.md` is the shared notebook.**

This repo was split from `/root/temp/movie-maker` on 2026-11-29 (user's request): `agent.py` stays there, and the
hahakidstamil jobs, films and a copy of the renderer are here. Films are in `data/channel/stories/`, jobs in `jobs/`. Both repos'
`channel/legacy/render_batch.sh` lock the same file (`GPU_LOCK_FILE` in `.env`). Never set `VIDEO_UNLOCK_LORA` in this repo's `.env`.

These are the user's standing requirements for every new story. They were learned on the first two films
(`data/channel/stories/meenu-kutti-megam`, rejected; `data/channel/stories/kola-puli`, accepted).

## The channel

- Channel: **hahakidstamil**, spoken as "ஹாஹா கிட்ஸ் தமிழ்" (YouTube and Instagram).
- Mission, in the user's words: "I truly believe that storytelling has the power to brighten anyone's day,
  especially for our young dreamers."
- **Every story should be fun and carry a moral** a child can say in one short line.
- Exception (user's request, 2026-11-20): a **fun-only series** with no moral, watched just for laughs. All the
  other story rules apply; do not use Kola Puli or any earlier film as a style reference. Those films come
  from `jobs/batch-20261120-fun/`.
- Tagline used in the intro film: "சிரிக்க ஒரு கதை, கத்துக்க ஒரு நீதி!"
- Host character: **Kadhai Anna** (கதை அண்ணா), a young Pixar-style version of the user in a maroon round-neck
  t-shirt and jeans, who arrives on the "story cart" (a yellow bicycle with a painted peep-box). His face
  reference is `data/channel/stories/haha-kids-intro/refs/storyteller_face.png`; copy it into a new story's `refs/` when he
  appears. His introduction line, in the user's own wording: "நான் தான் உங்களுக்குக் கதைகள் சொல்லப் போறேன்!"
  The user's real name is never spoken.
- Do not reuse characters from earlier films in a new one unless the user asks; each film gets new characters.

## Who writes what

- **Claude writes the story and every clip prompt itself.** Do not use the local model (`write_plan.py`) or the
  cloud operator (`agent.py`) for planning; both are in the movie-maker repo only.
- Write `data/channel/stories/<slug>/story.txt` (one paragraph per clip), then build `data/channel/stories/<slug>/movie.json` by hand in the
  format of `movie.schema.json` / `example.movie.json`. A generator script is fine, but keep it in the scratchpad:
  a story folder holds data only.
- Queued daily films (from 2026-11-30) are built with `data/channel/queue/common_q.py`: the film script
  `data/channel/queue/NN-<slug>/film.py` holds only data (characters, places, style words, BEATS) and
  `make_film()` writes `story.txt` and `movie.json`. Copy `queue/15-siru-thuli/film.py` for a new one (`01-dragon-pal-vali` is the old
  format and does not write the Tamil check or the kit); the steps are in `docs/channel/runbook/write-queue-films.md`.
- Validate with `python3 channel/legacy/check_plan.py data/channel/stories/<slug>`, then render with `bash channel/legacy/render_batch.sh data/channel/stories/<slug>`.
  The render stops the local LLM and TTS services and restarts them when it ends.
- When the user says to execute, carry on through the render and report when the film is ready.

## Story

- Default format: Tamil dialogue, Pixar-style 3D animation, for children, vertical 9:16, about 45 seconds.
  45 s = 1084 frames across 6 clips (for example 192, 175, 192, 175, 158, 192); the stitch drops one frame per
  clip after the first.
- **Never shorten dialogue to fit the timeline** (user's rule, 2026-11-18). 45 s is a target, not a limit:
  lengthen a clip (up to 15.79 s) when its lines or actions need the time, and split a paragraph into two
  clips if even that is not enough. Size each clip from its lines: Tamil speech time = syllables / 5.5 s,
  where syllables = independent vowels (U+0B85-U+0B94) + consonants (U+0B95-U+0BB9) NOT followed by the pulli
  U+0BCD, +2 per English word; add 0.3 s per "!" "?" "...", 0.3 s between lines, 1.0 s per action beat that
  cannot overlap speech (at most 4 per clip), and a 0.5 s buffer; snap up to the grid. Recompute the shot cut
  times so every line has its full time inside one shot. A first version of this rule (consonants with pulli
  counted, 4 syllables/s, 1.5 s per beat) doubled Seval Strike to 122 s; full lines plus fast pacing came to
  about 60 s, so a total far above that means the counting is wrong.
- **Unique and impressive.** A generic "child meets cute magical creature" story was rejected. Build on one fresh
  idea with its own rule and stakes, preferably rooted in Tamil life (kolam, festivals, food, village streets).
- **Fast paced.** Two or three quick cuts per clip, a chase or a ticking clock, no slow establishing shots, and a
  hook (the magic or the surprise) inside the first three seconds. End on a punchline or twist.
- **The opening shape** (user's rule, 2026-11-27, from the Instagram numbers: Reels with the magic and a big face
  on screen inside 1.5 s reached 15K-73K views; Reels that opened wide, static, or held one framing for 3 s
  stayed at 2K-6K). Clip 1 starts with a silent shot of about 1 s in which the magic is ALREADY happening on
  frame 0, big in the frame and moving (never "about to happen", never a wide or establishing shot, never a
  small figure far away), then cuts at about 00:01.000 to a close-up of a face shouting the first line. The
  first gag's payoff is on screen by 1.5 s, something new happens every second for the first 5 s, and the
  important thing stays out of the top quarter of the frame, where the title is burned in for 2.6 s. Check
  every plan with `python3 channel/jobs/daily/check_hook.py data/channel/stories/<slug>` until it prints `[ok] hook`.
- **Title overlay** (`Title overlay:` in `youtube.md`): 2-4 Tamil words, using only Tamil letters, digits and
  `! ? . , -`. The title font has no emoji and no English letters; they came out as empty boxes on three Reels.
  `add_title.py` and `make_thumb.py` now drop such characters.
- **Dialogue heavy.** About three short spoken lines per clip (18–20 in the film), as quick back-and-forth between
  at least two speaking characters. Short, punchy lines suit the pacing, but write each line as a child
  would really say it and give it the time it needs; never trim a line to make it fit.
- Write narration in English and dialogue in Tamil script, verbatim in both the story and the prompt.
- **Tamil must be clear and right** (user's rule). Natural everyday spoken Tamil used with children in Tamil
  Nadu, ONE register for the whole film (colloquial எங்க, இன்னைக்கு, போறேன் throughout; no mixing in formal
  எங்கே, இன்று, போகிறேன்), exact spelling (vowel signs, pulli, ன/ண/ந, ல/ள/ழ, ர/ற, doubling), correct agreement
  and case endings, common words a 4-8-year-old knows. Think through every line, and proofread all lines once
  more with fresh eyes before rendering. Batch films do this in a separate `prompt_tamil.md` pass.
- **No more "same story" films** (user's complaint, 2026-11-30, about the daily films Opus 5.5 planned: weak
  ideas, the same idea in every video). Eleven films in a row were one shape: an ordinary Tamil street, a child
  with a bad habit, one magic thing with a catchphrase that punishes the habit, the child says the moral, a
  grown-up repeats the mistake. Do not write that shape again. The user wants **fantasy with a moral learned
  through fun**: a mix of full fantasy worlds (dragons, undersea school, talking-animal forest, toy world, sky
  world, vegetable kingdom) and Tamil life with a magical visitor, and a different story shape each time
  (quest, mystery, race with a choice, riddle duel, the odd one out saves the day, a wish that is too easy).
- **Write for parents too** (user, 2026-12-05, from the Instagram numbers: 98% of views come from non-followers,
  mostly adults; the 120K Reel "Nila Nila Odi Vaa" was built on a feeding-time line every Tamil parent says, made
  literally true, and had 181 saves against 1-11 for most Reels). Prefer an everyday Tamil home moment parents
  struggle with (eating, sleeping, bathing, brushing, waking up, shyness, sharing) and an ending a parent can use with
  their child. Every Instagram caption has a line saying which child to show it to ("... உங்க குட்டிக்கு இத
  காட்டுங்க!"); `post_ig.sh` adds a save-and-share line for parents.
- **Never use "ஐயோ"** (or அய்யோ, ஐயையோ): the user noticed it in every video (30 of about 200 lines began with it).
  No opening shout more than twice in a film, no catchphrase more than twice.
- **Write for the generated voice** (user, 2026-11-30: the voice says words wrong, skips lines, cuts lines short
  or rushes them). Measured that day with speech recognition on 33 clips (73 lines): the voice speaks at about
  4.2 syllables a second, so with the 5.5 budget two thirds of the lines ran over their time and half of the
  clips ended less than 0.5 s after the last word; every garbled line had an English loanword (ப்ராமிஸ், சூப்பர்,
  பீச்சு), a stretched sound-word (ஹைய்யா, ஹி ஹி), a half-word with "..." or more than 20 syllables; and the verb
  இழு (pull) was heard as "இடு" five times out of five. So, for every new film: budget 4.8 syllables a second
  and 0.15 s per "!" or "?", 0.3 s between lines, 0.3 s of picture before a clip's first line, 0.8 s after its
  last line; at most two lines a clip and one a shot; no line over 18 syllables; 14-16 lines a film (this replaces "18-20 lines");
  short common Tamil words only, no loanwords, sound-words or half-words, no இழு; direct every line "clearly,
  at a lively natural pace". `common_q.py` enforces all of this (`lint()`); films come to 50-60 s.
- **Do not slow the voice down to make it clear** (user, 2026-12-01: the first queued film, dragon-pal-vali,
  "looks very slow paced"). It was built with a 4.0 budget and every line directed "unhurried", and the voice
  spoke at 3.1 syllables a second instead of 4.2. The voice fills whatever time a shot gives it (time taken is
  about 1.05-1.1 x the budget at any budget), so the budget IS the speaking rate: 4.8 gives about 4.3. Never
  write "unhurried" or "slowly" in a voice direction. Protect lines with the silent tail and one line per shot.
  User, 2026-12-02: "i want the movie fast paced, time can be shrinked for that": shorter films are fine, so a
  silent action shot is 0.7 s (`BEAT` in `common_q.py`; only clip 1's opening hook shot keeps 1.0 s).
  The user's rule, same day, in their words: **"lines can be hurried but not half spoken"**. A fast line is
  fine; a line cut off before its last word is not. Do not budget faster than about 4.8 either: the voice tops
  out near 4.2-4.6 syllables a second, and with the old 5.5 budget lines ran past their shots.
- Background `claude -p` runs use `--model claude-opus-5-5 --effort high`.

## Clip prompts

### Whose mouth moves (lip-sync) — required for every spoken line

In the Kola Puli film the wrong character's mouth sometimes moved: the girl's lips moved while the tiger spoke.
For every line, the prompt must say who is speaking and who is not:

- Name the speaker by subject, speaker ID and position in the frame, and state that **only that character's mouth
  moves**, lip-synced to the line.
- Name every other character visible in the shot and state that **their mouth stays closed and still** for the
  whole line; they react with eyes, eyebrows, head or body only.
- Example: `<Subject 2> (S2), the tiger cub on the right, says in a squeaky cub voice, <d>[Tamil] ...</d> Only
  <Subject 2>'s mouth moves, lip-synced to these words; <Subject 1>, on the left, keeps her mouth closed and
  still and only widens her eyes.`
- Prefer giving each line its own shot framed on the speaker alone, or over the listener's shoulder with the
  listener's face turned away from the camera. Avoid two faces in frame during a line when a cut can separate them.
- Never give a listener an open-mouth action during someone else's line (gasping, laughing, shouting, yawning,
  eating). Put that reaction before or after the line.
- When two characters speak in the same shot, write them as separate sentences in order, each with its own
  "only X's mouth moves, Y's mouth is closed" statement.
- For an off-screen voice, state that the speaker is not visible and that every on-screen character's mouth stays
  closed while the voice is heard.
- When characters speak together, say so explicitly and give the compound ID, e.g. `(S1,S2)`.
- Do not end a clip on an open mouth if the next clip opens with a different character speaking; the next clip
  starts from that exact frame.

### Body direction and orientation — required for every shot with a character

The user saw renders where a child seen from behind had the head twisted round to face the camera, so the child
looked as if running backwards. The video model fills in anything the prompt leaves open, and it likes to show
faces, so it twists heads. For every character in every shot, write the orientation explicitly:

- **Direction of travel and facing, together.** Say where the character moves in frame terms and that the whole
  body faces that way: "Kuyil runs from left to right across the frame; her face, chest, knees and toes all point
  to the right, the way she is running." Never write only "runs" or "chases".
- **Camera side.** Say what the camera sees: "seen from the front", "in right-facing profile", "three-quarter
  front view", or "seen from behind". For a shot from behind, say what is visible and what is not: "we see the
  back of her head (the braid and jasmine), her back and the backs of her legs; her face is not visible in this
  shot". Never ask for a face, an expression, a smile or speech in a shot from behind.
- **The head turns with the body.** Add to every clip's style lines: "Natural anatomy at all times: every
  character's head faces the same way as their chest, knees bend forward, feet point the way they walk; nobody's
  head is ever turned backwards over their back, and nobody walks or runs backwards unless the script says so."
- **Looking back.** If a running character must look back, write it as a brief profile glance: "turns her head
  sideways to show her profile for a moment, shoulders and body still facing forward, then looks ahead again".
  Better still, cut to a separate shot.
- **Turning around.** Write a full-body turn ("turns her whole body around to face the camera"), never just the
  head.
- **Chases and walking shots.** Prefer the camera in front of the runner, moving backwards so she runs towards
  the lens, or a side tracking shot in profile. These are the most stable. Use a shot from behind only for a
  short moment with no face needed.
- **Speaking shots.** The speaker faces the camera, or is in three-quarter front view. Nobody speaks while seen
  from behind.
- **Screen direction stays consistent** across the cuts of one action (the 180-degree rule). If a chase goes
  left to right, every shot of that chase goes left to right, unless a shot shows the turn.
- **Clear words.** Avoid ambiguous words such as "runs back" (back to where?). Write "runs towards the house,
  away from the camera".
- **Animals, vehicles and objects that come alive** follow the same rules: a goat walks head first, and a bus
  drives with its front leading.
- **Each clip's start.** Clip N starts on clip N-1's last frame. Write each character's position and facing in
  that frame at the start of `[Shot 1]` ("Kuyil on the right of frame, facing left towards Paatti").
- **The frame review checks this** for every clip: heads turned backwards, backward running, limbs bending
  the wrong way, and a face appearing where the back should be.

### Look: bright, cinematic, attractive

The user found Kola Puli and Nila Nila Odi Vaa "good but a little dull". Every film must look bright and
eye-catching:

- Put the look in the style sentence that opens every clip's `detailed_description`, and in every plate prompt:
  brilliant high-key light, a warm golden rim light on every character, glossy highlights, sparkling eye
  reflections, soft bloom, rich saturated colours, crisp contrast, dynamic camera angles, and an explicit
  "never dim, dull, flat, grey or washed out".
- Prefer bright daytime settings with a clear blue sky. If a story needs night or dusk, light it richly (glowing
  lamps, bright moonlight, colourful light sources) so faces and colours still pop.
- The video workflow runs at cfg 1.0, so `master.negative_prompt` has no effect on clips; brightness has to be
  asked for in the positive prompt. The negative prompt does apply to plates.

### Other prompt rules

- Each clip starts on the previous clip's last frame, so describe that frame exactly at the start of `[Shot 1]`
  and choose every clip's final composition deliberately.
- Add an environment plate for any location the film leaves and returns to (the house front in Kola Puli); the
  anchor chain alone cannot remember it.
- Track state changes in every later clip (a swallowed laddu, a lost and redrawn tail, an object set down).
- Describe clothing so it cannot be misread. "Blouse and pavadai skirt" was rendered as a draped saree; say
  "two-piece outfit: a short blouse and a separate long skirt, no saree drape, no pallu over the shoulder".
- State in the style lines: no on-screen text, captions or subtitles.
- A character based on a real photo: stylise the photo with Qwen Image Edit 2511 in ComfyUI (models
  `qwen_image_edit_2511_fp8mixed`, `qwen_2.5_vl_7b_fp8_scaled`, `qwen_image_vae`, plus the 2511 Lightning
  4-step LoRA), make three candidates, and get the user's choice before rendering. Save the chosen one in
  `refs/` and leave it out of `plates[]` so it is not regenerated.

## Video LoRAs

- **Never render with the unlocked LoRA** (`minimax/M3_Unlocked_V3.1_B.safetensors`, user's rule 2026-11-20).
  `VIDEO_UNLOCK_LORA` is empty in `.env` and `config.py`, and the batch runners export it empty. The render
  log must say `unlock=off` for every clip. The turbo LoRA (`lora=on`, 8-step speed LoRA) stays.

## 2-pass workflow (user's request, 2026-11-21)

- `comfyui/minimax_h3_2pass_ref2va.json`, built from `VRGDG_MiniMaxH3_2Pass_MusicVideo_Shareable` (its adult-content
  DeepSeek prompt node removed; Claude writes every prompt). Pass 1: full model, no LoRA, res_multistep/simple
  25 steps at half size; learned 3D latent upscaler x2; pass 2: fl2v turbo 8-step LoRA, 4 steps, denoise 0.35; H3's
  own audio; the previous clip's last frame pinned on both passes (AddGuide). No unlocked LoRA anywhere.
- Render with `RENDERER=2pass PLAN_MAX_FRAMES=362 TWOPASS_SAMPLE=1600x900 bash channel/legacy/render_batch.sh data/channel/stories/<slug>`
  (make_film.py then calls `render_movie_2pass.py`; channel/legacy/check_plan.py takes the ceiling from PLAN_MAX_FRAMES).
- Benchmark (`jobs/bench-2pass-20261121/bench.md`): with pass 2 at 1920x1080 a clip can be at most about
  10 s (243 frames; 12 s and longer run out of memory in pass 2's attention, ComfyUI runs --lowvram --reserve-vram
  25). With pass 2 sampled at about 1600x900 and upscaled to 1080p by RTX VSR, 15.08 s (362 frames) fits (30.3 GB
  peak) and 17.2 s does not. 15.1 s is also the model's trained maximum, so **the clip ceiling is 362 frames**.
  Plan stories in beats of up to 15 s; a beat that is longer is split. Speed: about 63 s of render per second of
  video at this setting (15.9 min for a 15 s clip).

## After the render

- Probe `clips/film.mp4` for duration and an audio track, and look at a contact sheet (a frame every 2.5 s) to
  confirm every story beat is on screen and the characters stay consistent.
- Claude cannot hear the audio. Say so, and ask the user to listen once for dropped or wrong lines and for
  lip-sync. Re-render from a clip with `bash channel/legacy/render_batch.sh data/channel/stories/<slug> --from N` after editing its prompt.
- `python3 channel/jobs/daily/listen_check.py data/channel/stories/<slug>` listens instead (faster-whisper large-v3 on the CPU,
  model in `../whisper-models`, about 5 s a clip) and writes `data/channel/stories/<slug>/listen.md`: every scripted line as
  heard / unclear / NOT HEARD, the time it took, and the time left after each clip's last word. A guide to
  where to listen, not proof. The 04:00 job runs it after every render and puts the result in the Discord message.
- Never delete story folders or renders without asking.

## Background story jobs

- Unattended films run from `jobs/<job>/` via `run.sh`, started with `setsid nohup` so they survive a
  closed session: a headless `claude -p` writes the story, plan and kit (`prompt_plan.md`), the script renders
  it, and a second `claude -p` reviews the frames (`prompt_review.md`).
- Status: `jobs/<job>/status.log` (last line `DONE ...` or `FAILED ...`); the story slug is in
  `slug`, the runner's process id in `pid`, Claude's transcripts in `claude_*.jsonl`, the render in
  `data/channel/stories/<slug>/render.log`, the review in `data/channel/stories/<slug>/review.md`.
- When the user asks for status, read the newest job's `status.log` (and the render log if rendering).
- Batches: `jobs/batch-<date>/run_batch.sh <batch> <count>` makes films one after another (plan,
  render, contact sheet, review, copy to 245 for each). Batch status is `<batch>/status.log`, each film's
  details are in `<batch>/film-NN/`, and `<batch>/used_ideas.md` lists every idea used so far, so new films do
  not repeat one. To stop after the current film, create `<batch>/STOP`. Running the script again resumes,
  skipping films that are DONE. Use `run_batch_v2.sh`: on a Claude usage limit it waits and retries every
  15 minutes for up to 12 hours instead of failing the film (the background `claude -p` runs share the user's
  subscription limits). Never edit a batch script while it is running; write a new version and hand over at
  the STOP check (`handoff.sh`).
- A scheduled resume runs from a systemd timer (`hahakids-batch-resume.timer`, started at 04:30 on 2026-11-20).
  It runs `batch-20261118/resume_at.sh`, which finishes films 9-10 and then starts the fun-only batch
  (`batch-20261120-fun`, status in its own `status.log`, its own `STOP`). The fun batch has NO film limit
  (user's rule): it makes films one after another until the user says pause or stop (create its `STOP`). It
  stops by itself only if 3 films in a row fail.
- The daily job (`channel/jobs/daily/run_daily.sh`, 04:00 timer) makes one film a day; `post_evening.sh` posts
  it at 19:30. **From 2026-11-30 it no longer asks a model for a story** (user's request): it renders the
  next ready-made film from the story queue, `data/channel/queue/NN-<slug>/` (`film.py`, `tamil_check.md`, a
  `ready` marker written last, a `state` file), whose plan and kit are already in `data/channel/stories/<slug>/`. Claude
  writes the films ahead of time in a session with the user, about ten at a time. `python3
  channel/jobs/daily/story_queue.py list` shows the queue; the job checks each plan (`channel/legacy/check_plan.py`, 40-75 s,
  `check_hook.py`), renders, runs the listening check, the Opus frame review and the copy as before. When the
  queue is empty the day fails with "story queue is empty" and no film is made (user's choice); the Discord
  message warns when 2 or fewer are left. `STORY_SOURCE=opus` runs the old Opus planning for one manual run.
  The sessions that write the films run as user `director` (no root, `.env` unreadable, no ComfyUI), so they
  cannot test-render; `channel/legacy/check_plan.py` is run there with
  `python3 channel/jobs/daily/check_plan_noenv.py data/channel/stories/<slug>` (skips `.env`).
  **On Saturday and Sunday it makes two films** (user's rule, 2026-11-28): film 1 as usual, then film 2
  in `data/channel/daily/<date>/film2/`. Film 2 is posted at 12:35 by `hahakids-noon-post.timer` (`post_evening.sh` with
  `POST_SLOT=noon`, status in `<date>/noon/status.log`), which ends with a Discord update, the one-off Home Assistant
  webhook (`/root/temp/pc-oneoff-webhook.url`) and the power-off, only when Home Assistant switched the PC on for it
  (boot 12:10-12:50). The timer is installed once as root with `channel/jobs/daily/install_noon_post.sh`.
- Contact sheets: size the tile grid from the film's duration (`tile=6xROWS`, ROWS = ceil(ceil(duration/2.5)/6));
  a fixed `6x3` grid stops at 45 s and hid two clips of Seval Strike.
- Headless review and timing runs must keep scratch files inside the job folder, not `/tmp`; say so in their
  prompts.
- After DONE, a separate `channel/legacy/copy_to_245.sh` watcher copies the film, `youtube.md` and `review.md` to
  `/storage/ChaosWares2/Videos/tamil-stories/<slug>/` on 192.168.0.245 and verifies checksums.

## YouTube kit

Write `data/channel/stories/<slug>/youtube.md` with every film:

- Three title options in Tamil with an English tail and `#shorts`; recommend one.
- Description in Tamil plus one English line, a like and subscribe ask, and hashtags.
- **Hashtags one per line** (they merged when given on one line). They go in the Description box.
- **The Description ends with `#shorts`** (owner, 9 Dec 2026: "dont forget to add #shorts in the description").
  Every kit's hashtag list in the Description block carries `#shorts`, like the titles do; `kit_meta.py` passes the
  block through to the upload text unchanged.
- **`#shorts` is mandatory in every Instagram caption** (owner, 11 Dec 2026: "never remove it"). `common_q.py` puts it
  second in the kit's IG hashtags, after `#hahakidstamil`; `post_ig.sh` always keeps it in the 5 it posts; the SEO
  pass (`prompt_seo.md`) must keep it. Any new posting path must keep it too.
- **Write "இல்லை", never "இல்ல"** in spoken lines (owner, 11 Dec 2026): the voice drops the last vowel and says
  "ill". `lint()` rejects இல்ல and இல்லன்னா (write இல்லைன்னா); இல்லாம is fine.
- **Never write உன் / உனக்கு / உன்ன in a spoken line** (owner, 12 Dec 2026): the voice says it as என் ("my"). Measured: 8 of 20 such lines heard as
  என்-forms; 0 of 11 with நீ, 0 of 3 with உங்க. `lint()` rejects any word starting with உன; say it with நீ, உங்க or the name ("அம்மா மாதிரி ..." not
  "உன்ன மாதிரி ..."). A film that must keep it lists "உன்" in `allow_words`.
- **Never write போங்க in a spoken line** (owner, 12 Dec: the voice says "போங்" and drops the last க). Use போ / போடா; a film that must keep it lists "போங்க" in `allow_words`. `common_q.lint` rejects it.
- **Tags comma-separated with no spaces after the commas**; the Tags box splits only on commas. Give the hashtag
  words in this form too.
- Upload settings: made for kids (this turns off comments), category Film & Animation, language Tamil, playlist,
  and a suggested cover frame.
- Never use "Pixar" in the title, description or tags; say "3D animation".
- A table of all spoken lines by clip and speaker, for checking the audio or making captions.
- **Instagram gets the full-quality video** (user, 2026-12-05). `channel/jobs/instagram/post_ig.sh` posts
  `<slug>-ig-full.mp4` (about 8-10 Mbps) in X control (`xfile.sh` types the path into Chrome's file dialog; the
  extension's upload tool stops at 10 MB and cannot open that dialog). If that run does not post, it posts the
  <10 MB copy through the extension. `posted.log` notes which one was used. The full-quality copy is deleted from the
  container workspace once the reel is confirmed posted (user, 2026-12-05).
- **Channel logo on every posted video and image** (user's request, 2026-12-05, so downloaded copies show where
  they came from). `channel/jobs/youtube/add_title.py` puts the round logo (`channel/jobs/youtube/brand/`) top-right from 2.6 s,
  after the title fades out, and `make_thumb.py` puts it bottom-right on the thumbnail. YouTube, Instagram and
  Pinterest all post these files. Only films whose `film.mp4` was rendered from 2026-12-06 get it (user: "Don't
  add logo in existing videos"); `LOGO=0` turns it off, `LOGO=1` forces it. Keep the top-right corner of the frame free of anything
  important after 2.6 s.
