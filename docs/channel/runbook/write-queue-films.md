# Writing queued films (keeping the 04:00 job fed)

The 04:00 job takes the next `waiting` film from `data/channel/queue/`. When none is left the day fails with "story
queue is empty" and nothing is posted. **Refill whenever `python3 channel/jobs/daily/story_queue.py left` is 4 or less**,
up to 8-10 waiting. (Weekends use two films a day, so 8 films last about 6 days.)

Read `docs/channel/RULES.md` first: the story, Tamil, pacing, lip-sync, orientation and look rules there are the standard. This page is
the mechanics. Work from the repo root (root: `/root/temp/movie-maker`, director: `/home/director/temp/movie-maker`).
Put scratch files in `scratch/` inside the repo, not in `/tmp`.

## 0. State of the queue

```
python3 channel/jobs/daily/story_queue.py list      # draft | waiting | done | rejected | skipped | no-plan
```
`draft` = no `ready` marker yet; `no-plan` = `ready` but no `data/channel/stories/<slug>/movie.json`; `skipped` = failed twice;
`rejected` = failed the 04:00 checks. Entries are named `NN-<slug>`; only the sort order matters, numbers need not be unique
(`06b` style names are fine if you need to slot a film before an existing one). New films go at the END (next free number)
unless the owner asked for a retake or an experiment to go first.

## 1. Pick the idea

1. Read `data/channel/used_ideas.md` (every row is taken: a new film must differ in world, characters, magic rule and story
   shape) and the "Story" section of `docs/channel/RULES.md`.
2. Requirements that were learned the hard way:
   - **New characters every film**; never Kadhai Anna unless the owner asks.
   - **No "same story" shape** (ordinary street + child with a bad habit + magic catchphrase that punishes it). Mix full
     fantasy worlds with Tamil home life plus a magical visitor, and vary the shape: quest, mystery, race with a choice,
     riddle duel, odd one out saves the day, a wish that is too easy, escalation with a choice.
   - **Write for parents:** prefer an everyday Tamil home moment parents struggle with (eating, sleeping, bathing, brushing,
     waking up, shyness, sharing), a familiar saying made literally true, and an ending a parent can reuse.
   - A moral a child can say in one short line, spoken by a character near the end (unless the owner asked for fun-only).
   - Hook on frame 0: the magic is already moving, big in frame; first line shouted in a close-up at 1.0 s; something new every
     second for 5 s; the important thing outside the top quarter (the title is burned in there for 2.6 s) and outside the
     top-right corner after 2.6 s (the channel logo).
   - 14-16 spoken lines; at most 2 lines per clip, one per shot; each line at most 18 syllables.
   - Everyday spoken Tamil, one register (colloquial: எங்க, இன்னைக்கு, போறேன்), short common words. No loanwords, sound-words,
     half-words or "...". Never "ஐயோ"/"அய்யோ"/"ஐயையோ". No opening shout more than twice, no catchphrase more than twice,
     never the verb இழு. These are enforced by `lint()`.
3. Check the experiment note in `docs/channel/runbook/experiments.md`: the owner may have decided a direction.

## 2. Copy the template and write the data

```
mkdir data/channel/queue/NN-<slug> && cp data/channel/queue/15-siru-thuli/film.py data/channel/queue/NN-<slug>/film.py
```
Copy ONLY `film.py` (never the whole folder, and never delete anything: hard rule 1). Do not copy `ready`, `state` or `tamil_check.md` (the builder regenerates the check; `ready` is written last).
`06-oru-vaai-kaakka/film.py` is a second example (Tamil home moment). `01-dragon-pal-vali/film.py` is an OLD format: do not copy it.

`film.py` holds data only. Its parts (replace every one; leave nothing of the template's story):

- `LINES`: `(speaker id, Tamil line, word by word gloss, English meaning, note)`; `L = [x[1] for x in LINES]`.
  Order = order of speech in the film. This also produces `tamil_check.md`.
- `CHARS`: per character `label` ("Subject N"), `sid` ("SN"), `cid`, `name`, `age`, `gender`, `pronoun`, `pronoun_subj`,
  `ident` (look; uses `{art}` and `{pic}`), `wardrobe` (describe so it cannot be misread: "two-piece outfit: a short blouse and
  a separate long skirt, no saree drape"), `voice` (omit for a silent character), `kept`, `pose`, `path` (`refs/x.png`).
- `ENVS`: places that are left and returned to (plates).
- `BEATS`: one dict per clip: `name`, `chars`, `para` (story paragraph with the exact quoted Tamil lines), `dialogue`
  (`[(sid, line)]`, at most 2), `tl` (shot list, e.g. `[["A"], [0], [1]]`: `"A"` = a silent action beat of 0.7 s; the first
  shot of clip 1 must be `["A"]`, the 1.0 s hook; at most 4 `"A"` per clip), `detail` (one shot description per shot; the
  speaking shots use `say(n, who, how, line)`), `end_desc` (the last frame of the clip, which the next clip starts from;
  `""` for the last clip), `sound`, `music`. Optional: `join`, `state`.
- `KIT`: the posting kit, written to `data/channel/stories/<slug>/youtube.md` (see section 5).
- `FILM`: `slug`, `title`, `entry_dir=Path(__file__).resolve().parent`, `lines=LINES`, `kit=KIT`, `tamil_note`, `setting`,
  `backdrop`, `style_extra`, `no_text`, `style`, `music`, `soundscape`, `chars`, `envs`, `order`, `beats`, `notes`. Optional
  `groups`, `allow_openers`, `allow_words`.
- Every shot with a character states: who speaks (only that mouth moves, lip-synced), that every other visible character's
  mouth stays closed, the direction of travel and facing, what the camera sees (front / profile / three-quarter / behind),
  and that nobody speaks from behind. Each clip ends with "The shot ends on ...". Each clip's first shot describes the
  previous clip's last frame. Look: brilliant high-key light, golden rim light, saturated colours, never dim or dull.
  (All of this is in the `ANATOMY` and style text in `common_q.py`; `check_shot()` rejects the common omissions.)
- Pace budget (done for you by `common_q.py`): 4.8 syllables per second, 0.7 s per action beat, 0.3 s lead, 0.8 s tail. Never
  shorten a line to make it fit; if a clip is too long, split the beat into two clips.

## 3. Build and check

```
cd data/channel/queue/NN-<slug>
PLAN_MAX_FRAMES=243 python3 film.py          # lint() + asserts; writes data/channel/stories/<slug>/{story.txt,movie.json,youtube.md} and tamil_check.md
cd /root/temp/movie-maker
PLAN_MAX_FRAMES=243 python3 channel/legacy/check_plan.py data/channel/stories/<slug>              # root;  director: python3 channel/jobs/daily/check_plan_noenv.py data/channel/stories/<slug>
python3 channel/jobs/daily/check_hook.py data/channel/stories/<slug>                   # must print "[ok] hook"
```
- A "wording problems" message from `film.py` means `lint()` failed: it names the line and the reason (banned or risky word, Latin
  letters, over 18 syllables, no ending `! ? .`, repeated opener). Fix the line (do not add to `allow_words` unless the word is
  truly needed and clear when spoken).
- `channel/legacy/check_plan.py` prints `[ok] <slug>: N clips, F frames (S s), K image(s) to generate`. **S must be 40-75** or the 04:00 job
  rejects the film. Over 75: cut a story beat (not words from a line). Under 40: add a beat of fun.
- `check_hook.py` fails if shot 2 starts after 1.5 s, shot 1 speaks or is a wide shot, shot 2 is not a close-up with a line,
  or `Title overlay:` is missing, not 2-4 words or contains non-Tamil letters.
- Do not render. There is no GPU access for `director`, and the 04:00 job renders from the queue.

## 4. Tamil proofreading (two passes, fresh eyes, required)

Pass 1 right after writing; pass 2 after at least one other task, reading `data/channel/queue/NN-<slug>/tamil_check.md` and
`data/channel/stories/<slug>/youtube.md` aloud in your head. Use the checklist in `channel/jobs/daily/prompt_tamil.md`: spelling (vowel
signs, pulli, ன/ண/ந, ல/ள/ழ, ர/ற, doubling), one colloquial register, agreement and case endings, child-level words,
sentence clarity, whether the voice model will say it cleanly (short, common words, one idea per line). Rewrite a line in
`film.py` and rebuild if anything is doubtful. Add a line to `tamil_check.md`'s `tamil_note` (in `FILM`) saying both passes were done.

## 5. The kit fields the posting scripts read

`KIT` generates `youtube.md` with these parts. Keep them valid: `check_hook.py`, `post_evening.sh`, `kit_meta.py`,
`make_thumb.py` and `post_ig.sh` parse them.

- Three titles in Tamil with an English tail, each ending `#shorts`, at most 100 characters, first title's primary keyword in
  the first 45 characters; one recommended. Never "Pixar" (say "3D animation"). No banned words.
- `Title overlay:` 2-4 Tamil words (Tamil letters, digits, `! ? . , -` only): the burned-in hook.
- `## SEO keywords` (Primary / Secondary / Long-tail), used in titles, description, tags, hashtags and the IG caption
  (otherwise `post_evening.sh` has Opus rewrite them).
- `### Description` (code block, Tamil plus one English line, a like and subscribe ask), `### Hashtags` one per line (at most 10,
  the last `#shorts`, `#hahakidstamil` included), `### Tags (` code block comma-separated with no spaces (under 480 characters).
- `## Instagram Reel` / `### Caption` code block: Tamil caption ending with the moral line and 5 hashtags starting with
  `#hahakidstamil`; **include the parent line "... உங்க குட்டிக்கு இத காட்டுங்க!"** saying which child to show it to.
- Upload settings: made for kids, Film & Animation, Tamil. Table of spoken lines is generated.
- The builder asserts most of this and exits with an error naming the problem.

## 6. Final steps (in this order)

1. Add one row to the "Queued films" table in `data/channel/used_ideas.md` (queue number, slug, world, characters, story
   shape and premise, moral, last laugh). Also a film that is a retake or experiment gets a row.
2. Run once more: `film.py`, `check_plan`, `check_hook` (all must pass after your last edit).
3. **Last:** write the `ready` marker: `date '+%F %T all checks passed (builder, check_plan, check_hook, lint, two Tamil passes)' > data/channel/queue/NN-<slug>/ready`
   Without `ready` the entry stays `draft` and the 04:00 job never takes it.
4. `python3 channel/jobs/daily/story_queue.py list` should show it as `waiting`.
5. Append to `docs/channel/HANDOFF.md`: films added, their slugs and ideas. DM the owner (root) when a batch of 5 or more is done.

## 7. Retakes and replacing a film

Never edit a film that is `done`, `taken` or being rendered. To retake a film, create a NEW entry with a new slug (e.g.
`dragon-pal-vali-2`) and the fixes; the old entry stays as it is. To withdraw a waiting film the owner no longer wants, ask first
(that is a change of queue direction); the owner or root marks it `python3 channel/jobs/daily/story_queue.py reject <entry> "<why>"`.

## 8. Mistakes already made (avoid)

- Reusing characters or the same shape ("kid with a habit + punishing magic"), eleven films in a row: the owner rejected it.
- Slow, "unhurried" voice directions: the film dragged. Never write them.
- Shortening a line to fit a clip: lines must be complete; lengthen or split the clip.
- Two faces in frame during a line, a listener opening their mouth during a line, a face shown from behind.
- Putting the title area (top quarter) or the top-right corner to use for the hook.
- Anything English or emoji in `Title overlay:` (renders as empty boxes).
