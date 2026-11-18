# Movie Maker — instructions for making a film

These are the user's standing requirements for every new story. They were learned on the first two films
(`stories/meenu-kutti-megam`, rejected; `stories/kola-puli`, accepted).

## The channel

- Channel: **hahakidstamil**, spoken as "ஹாஹா கிட்ஸ் தமிழ்" (YouTube and Instagram).
- Mission, in the user's words: "I truly believe that storytelling has the power to brighten anyone's day,
  especially for our young dreamers."
- **Every story should be fun and carry a moral** a child can say in one short line.
- Tagline used in the intro film: "சிரிக்க ஒரு கதை, கத்துக்க ஒரு நீதி!"
- Host character: **Kadhai Anna** (கதை அண்ணா), a young Pixar-style version of the user in a maroon round-neck
  t-shirt and jeans, who arrives on the "story cart" (a yellow bicycle with a painted peep-box). His face
  reference is `stories/haha-kids-intro/refs/storyteller_face.png`; copy it into a new story's `refs/` when he
  appears. His introduction line, in the user's own wording: "நான் தான் உங்களுக்குக் கதைகள் சொல்லப் போறேன்!"
  The user's real name is never spoken.
- Do not reuse characters from earlier films in a new one unless the user asks; each film gets new characters.

## Who writes what

- **Claude writes the story and every clip prompt itself.** Do not use the local model (`write_plan.py`) or the
  cloud operator (`agent.py`) for planning.
- Write `stories/<slug>/story.txt` (one paragraph per clip), then build `stories/<slug>/movie.json` by hand in the
  format of `movie.schema.json` / `example.movie.json`. A generator script is fine, but keep it in the scratchpad:
  a story folder holds data only.
- Validate with `python3 check_plan.py stories/<slug>`, then render with `bash render_batch.sh stories/<slug>`.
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
- **Dialogue heavy.** About three short spoken lines per clip (18–20 in the film), as quick back-and-forth between
  at least two speaking characters. Short, punchy lines suit the pacing, but write each line as a child
  would really say it and give it the time it needs; never trim a line to make it fit.
- Write narration in English and dialogue in Tamil script, verbatim in both the story and the prompt.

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

## After the render

- Probe `clips/film.mp4` for duration and an audio track, and look at a contact sheet (a frame every 2.5 s) to
  confirm every story beat is on screen and the characters stay consistent.
- Claude cannot hear the audio. Say so, and ask the user to listen once for dropped or wrong lines and for
  lip-sync. Re-render from a clip with `bash render_batch.sh stories/<slug> --from N` after editing its prompt.
- Never delete story folders or renders without asking.

## Background story jobs

- Unattended films run from `stories/_jobs/<job>/` via `run.sh`, started with `setsid nohup` so they survive a
  closed session: a headless `claude -p` writes the story, plan and kit (`prompt_plan.md`), the script renders
  it, and a second `claude -p` reviews the frames (`prompt_review.md`).
- Status: `stories/_jobs/<job>/status.log` (last line `DONE ...` or `FAILED ...`); the story slug is in
  `slug`, the runner's process id in `pid`, Claude's transcripts in `claude_*.jsonl`, the render in
  `stories/<slug>/render.log`, the review in `stories/<slug>/review.md`.
- When the user asks for status, read the newest job's `status.log` (and the render log if rendering).
- Batches: `stories/_jobs/batch-<date>/run_batch.sh <batch> <count>` makes films one after another (plan,
  render, contact sheet, review, copy to 245 for each). Batch status is `<batch>/status.log`, each film's
  details are in `<batch>/film-NN/`, and `<batch>/used_ideas.md` lists every idea used so far, so new films do
  not repeat one. To stop after the current film, create `<batch>/STOP`. Running the script again resumes,
  skipping films that are DONE. Use `run_batch_v2.sh`: on a Claude usage limit it waits and retries every
  15 minutes for up to 12 hours instead of failing the film (the background `claude -p` runs share the user's
  subscription limits). Never edit a batch script while it is running; write a new version and hand over at
  the STOP check (`handoff.sh`).
- Contact sheets: size the tile grid from the film's duration (`tile=6xROWS`, ROWS = ceil(ceil(duration/2.5)/6));
  a fixed `6x3` grid stops at 45 s and hid two clips of Seval Strike.
- Headless review and timing runs must keep scratch files inside the job folder, not `/tmp`; say so in their
  prompts.
- After DONE, a separate `copy_to_245.sh` watcher copies the film, `youtube.md` and `review.md` to
  `/storage/ChaosWares2/Videos/tamil-stories/<slug>/` on 192.168.0.245 and verifies checksums.

## YouTube kit

Write `stories/<slug>/youtube.md` with every film:

- Three title options in Tamil with an English tail and `#shorts`; recommend one.
- Description in Tamil plus one English line, a like and subscribe ask, and hashtags.
- **Hashtags one per line** (they merged when given on one line). They go in the Description box.
- **Tags comma-separated with no spaces after the commas**; the Tags box splits only on commas. Give the hashtag
  words in this form too.
- Upload settings: made for kids (this turns off comments), category Film & Animation, language Tamil, playlist,
  and a suggested cover frame.
- Never use "Pixar" in the title, description or tags; say "3D animation".
- A table of all spoken lines by clip and speaker, for checking the audio or making captions.
