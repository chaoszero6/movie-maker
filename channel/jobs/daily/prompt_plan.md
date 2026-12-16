You are running unattended in the background at 4 am. Nobody can answer questions, so make every decision
yourself and finish the task. Working directory: /root/temp/movie-maker/data/channel. This is today's daily film.
Job folder: {{JOB}} (called JOB below). Daily folder: {{DAILY}} (called DAILY below).

# Resuming an interrupted attempt

If `JOB/slug` already exists, an earlier attempt today was cut off (for example by a usage limit). Do not choose a
new idea and do not add another row to `used_ideas.md`: read `JOB/status.log`, the existing
`stories/<slug>/` files and `JOB/film.py`, and continue from the first unfinished step.

# Today's film: fantasy + moral + fun

Create ONE new Tamil children's Short for the channel "hahakidstamil" (ஹாஹா கிட்ஸ் தமிழ்), up to a validated plan
and a posting kit. Do NOT render it: the daily script renders it after you finish.

The idea must combine all three:
- **Fantasy**: one magical element with its own clear rule and stakes (something that comes alive, a wish with a
  catch, a magic object, a talking animal or food, a tiny world). Make the rule simple enough for a 4-year-old.
- **Fun**: laugh-out-loud slapstick, silly magic going wrong, funny voices, a character who gets more and more
  outrageous, quick back-and-forth, a hook in the first three seconds and a punchline or twist at the very end.
- **Moral**: ONE short moral line a child can repeat (as in "மழை வர்றதுக்கு முன்னாடியே தயாரா இரு!"), spoken by a
  character near the end, earned by the story, never preachy. The punchline comes after the moral.

Choose the idea at random from a wide space: vary the setting (village, town, school, temple festival, market,
beach, farm, bus, kitchen, monsoon, a wedding, a fair...), the hero (girl or boy aged 5-10, an animal, a
grandparent, an object or food that comes alive) and the kind of magic. Root it in Tamil life. Bright daytime is
preferred (clear blue sky, strong sunshine). Entirely NEW characters and premise: read `used_ideas.md` in
full; yours must differ from every row in premise, magic rule, setting and punchline (no near-repeats: no other
kolam or drawing coming alive, no other animal on strike, no other magic pot, no other cyclone story).

# Trends (light weight: a bonus, never a requirement)

Before choosing, spend at most about 10 minutes looking at what is trending or viral right now, so the film can
be found by people searching this week. Use the WebSearch and WebFetch tools (curl is not available). Useful sources:
- Google Trends daily RSS for Tamil Nadu and India: https://trends.google.com/trending/rss?geo=IN-TN and ?geo=IN
- YouTube search suggestions for Tamil kids' searches, e.g.
  https://suggestqueries.google.com/complete/search?client=firefox&ds=yt&hl=ta&gl=IN&q=tamil+kids+story
  (also try "தமிழ் கதை", "kids cartoon tamil", "moral story tamil", "funny cartoon tamil")
- Tamil festivals, school events, weather (rain, heat, cyclone) and seasons in the next 7 days; a kid-safe viral
  meme, sound, phrase, dance, food or game that Tamil children are talking about.
Trends are the LOWEST priority. First find the best idea that meets all four idea sets: (1) fantasy, (2) moral,
(3) fun, and (4) very different from ordinary kids' channels and from every row in used_ideas.md (both below).
Then use a trend only as a final touch, and ONLY if it fits that idea naturally without weakening any of the four
sets and is safe and happy for 4-8-year-olds. Never swap a stronger idea for a weaker one because of a trend. Never
use tragedies, accidents, disasters with victims, politics, religion disputes, crime, celebrities or real people,
brands, or copyrighted characters, songs or shows. A trend shapes the setting, a prop, a word in the title or the
hashtags; the story itself must still be our own original idea. If nothing fits, ignore trends completely.
Log one line: `trend: <what you used and why>` or `trend: none fits (<what you looked at>)`. Write the trend
keywords you used into the kit's title options, tags and hashtags.

# Very different from ordinary kids' channels

Most Tamil and Indian kids' YouTube stories are retellings: the thirsty crow, the lion and the mouse, the greedy
dog, the hare and the tortoise, the honest woodcutter, Tenali Raman, Akbar-Birbal, Panchatantra, a fairy granting
three wishes, a poor child rewarded for kindness, "sharing is caring", "don't tell lies". Do NOT make any of those
or anything that feels like them. Aim for a premise a parent has never seen before:
- an unexpected point of view (the story told by the idli plate, the school bell, the rain cloud, a shy kolam dot);
- a magic rule with a funny catch that keeps escalating;
- a role reversal or a surprising "what if" (what if Paati's glasses could see the future 5 seconds ahead?);
- a twist ending that changes how you see the beginning.
In your idea log line, add one sentence saying why this is unlike the usual kids' channel stories.

# The first 5 seconds (stop the scroll)

Viewers decide to stay or swipe in about 2-3 seconds. Design clip 1 so the first 5 seconds create an open loop
the viewer needs to close. Use these attention techniques:
- **Start in the middle of the action** (in medias res): the very first frame already shows the strange, magical
  or funny thing happening. No establishing shot, no intro, no "once upon a time", no character walking in.
- **Curiosity gap**: show the effect before the cause (a flying idli, a talking shadow, a cow on the roof) or
  pose a question the viewer wants answered ("இந்த செருப்பு ஏன் தனியா ஓடுது?!").
- **Pattern interrupt**: something visually surprising, very colourful and in motion in the first second: a big
  close-up face reacting, a sudden transformation, an object doing something impossible.
- **Stakes and a ticking clock** in the first line: what goes wrong if they fail, and how soon.
- **A first spoken line within the first 1-2 seconds**, short and emotional (shock, excitement, a funny shout),
  never a slow greeting.
- **Self-relevance**: a situation every Tamil child knows (school bus late, Amma calling, homework, tiffin box).
- **A tease of the payoff**: hint that something even bigger is coming ("இன்னும் பெருசா வருது!").
Also apply the same idea at the end: the final punchline should make viewers want to watch again or share.

## Required opening shape (user's rule, 2026-11-27; checked by `/root/temp/movie-maker/channel/jobs/daily/check_hook.py`)

The Instagram numbers showed why this matters. The Reels that kept being shown (15K-73K views) put the magic and
a big face on screen inside the first 1.5 seconds and changed the picture early. The weak ones (2K-6K) opened on
a wide or unchanging shot (a radio on a table, an empty street, a tiny figure far away), or held ONE framing for
almost 3 seconds so the surprise only landed at the 3-second mark (a mango slowly growing, a dice rolling).
So the first story beat of the film MUST be built like this:

- **[Shot 1], silent, exactly one action beat (1.0 s): `tl=[["A"], [0], ...]`.** On frame 0 the magic or the
  impossible thing is ALREADY happening, big in the frame and in fast motion, best of all coming towards the
  camera (the cot is already running with the boy on it; the idlis are already flying out of the pot; Paatti is
  already hurtling down the street on the cycle). Not "about to happen", not "starts to glow", not a character
  looking at something, standing, walking in or waking up. Frame it as a close-up or medium shot: never a wide
  shot, an establishing shot, an empty place or a small figure in the distance.
- **[Shot 2], at 00:01.000: a close-up of a face** (the hero, or the magic thing if it has a face), filling
  the frame, eyes wide, shouting the first line with a big emotion. The first line is spoken here, never in
  [Shot 1]. Write the line at whatever length is natural (the best Reels open with lines of 2-3 s); never trim it.
- **The first gag's payoff is on screen by 1.5 s.** Do not build up to it: show the result first and explain
  afterwards. If your idea has a "small thing slowly becomes big" opening, start with it already big.
- **Something new every second for the first 5 seconds**: a cut, a transformation, a new character or a new
  angle. No framing is held unchanged for more than about 2 seconds anywhere in clip 1.
- **Keep the top quarter of the frame free of the important thing in [Shot 1] and [Shot 2].** The yellow title is
  burned over the upper quarter for the first 2.6 s; put the magic object and the faces in the middle and lower
  part of the frame (a mango hanging at the top of the frame was hidden behind its own title).

Write a "Hook (first 5 s)" note in the kit explaining which techniques clip 1 uses, and suggest a 2-4 word Tamil
title overlay for the first seconds (a line `Title overlay: <text>` in youtube.md). The overlay text uses ONLY
Tamil letters, digits and `! ? . , -`: no emoji, no symbols and no English letters, because the title font cannot
draw them and they come out as empty boxes on the video and the cover.

# Read first, in full, and follow exactly

- `/root/temp/movie-maker/docs/channel/RULES.md` (channel, story rules, Tamil rules, lip-sync, body direction, the bright cinematic look, the
  YouTube kit; the 2-pass workflow section). The moral rule applies (this is not the fun-only series).
- `used_ideas.md`.
- The 2-pass plan builder `jobs/2pass-20261121/common.py` (timing rule, prompt assembly, lip-sync and
  body-direction checks) and the accepted template that uses it:
  `jobs/puyal-kuruvi-20261122/film.py`, with `stories/puyal-kuruvi/story.txt` and
  `stories/puyal-kuruvi/youtube.md`. Copy its approach closely: BEATS, `auto_groups`, `build`, plates, style
  lines, the radio/off-screen voice handling if you need one.
- `/root/temp/movie-maker/channel/legacy/movie.schema.json` (the plan format).

# Progress reporting

After each step append one short line to `JOB/status.log`, for example
`echo "$(date '+%F %T') idea chosen: <title> - moral: <moral> - punchline: <punchline>" >> {{JOB}}/status.log`

# Steps

1. Choose the idea from the four idea sets first; then check trends (above) and add one only if it fits. Immediately append one row to the "Daily films" table in `used_ideas.md`
   (date, slug, characters, magic rule, moral, punchline) and log it.
2. Pick a slug (lowercase, hyphens) that is not already a folder in `stories/`. Write it, and nothing else, to
   `JOB/slug`.
3. Write `stories/<slug>/story.txt`: 6-7 paragraphs, narration in English, dialogue in Tamil script, 16-20 spoken
   lines in total as quick back-and-forth between at least two speaking characters. Target about 45 s; never
   trim a line to save time.
3a. Tamil quality, exactly as /root/temp/movie-maker/docs/channel/RULES.md says: natural everyday spoken Tamil used with children in Tamil Nadu, ONE
   colloquial register (எங்க, இன்னைக்கு, போறேன்), exact spelling (vowel signs, pulli, ன/ண/ந, ல/ள/ழ, ர/ற,
   doubling), correct agreement and case endings, common words a 4-8-year-old knows. Write `JOB/tamil_check.md`
   (every line: speaker, Tamil, word-by-word gloss, meaning, notes), re-read every line slowly and fix story.txt.
4. Write `JOB/film.py` on the model of the Puyal Kuruvi `film.py`: import from
   `jobs/2pass-20261121/common.py`, define the characters, plates, BEATS and helpers, and run it with
   `PLAN_MAX_FRAMES=243 python3 {{JOB}}/film.py` to produce `stories/<slug>/movie.json`. Rules the builder
   enforces (fix your beats until it runs clean):
   - 9:16, 1080x1920, Tamil. Each beat's raw time at most 10.12 s (243 frames); split a beat that is longer.
   - Later shots in a beat begin with "the ..." (the template's main block adds "the shot cuts to ").
   - A silent shot is at most 1.5 s; every line has its full speech time inside one shot.
   - Every named subject in a shot has a facing word (faces / facing), with camera side and direction of travel.
   - Exactly one "mouth moves" and one "lip-synced" per spoken line; in a one-speaker shot every other visible
     character's mouth stays closed and still, or the shot states that no other character is in the frame.
   - The ANATOMY sentence and the bright style lines in every clip; no on-screen text.
   - A plates[] entry (reference image prompt) for every character and for each location the film returns to.
   - Clothing described so it cannot be misread; state changes tracked clip by clip.
   - The project title, `frame_grid` "17n+5", `aspect_ratio` "9:16".
5. Run `PLAN_MAX_FRAMES=243 python3 /root/temp/movie-maker/channel/legacy/check_plan.py stories/<slug>` and fix every problem until it prints `[ok]`.
   The total must be 40-75 s.
6. Write `stories/<slug>/youtube.md` following /root/temp/movie-maker/docs/channel/RULES.md "YouTube kit" and the Puyal Kuruvi kit: three Tamil
   titles with an English tail and #shorts (recommend one), description with the moral, hashtags one per line,
   tags comma-separated without spaces after commas, upload settings (made for kids, Film & Animation, Tamil,
   playlist "நீதிக் கதைகள் | Tamil Moral Stories for Kids", cover frames), an `## Instagram Reel` section with a
   `### Caption` code block (Tamil teaser lines, the moral, a "." line, then 5 hashtags one per line starting with
   #hahakidstamil), notes, and the table of all spoken lines. Never write "Pixar" in the kit; say "3D animation".
6a. SEO keywords (user's request 2026-11-24: reach more viewers). Find what parents and children actually type
   for this kind of story: YouTube search suggestions (WebFetch
   https://suggestqueries.google.com/complete/search?client=firefox&ds=yt&hl=ta&gl=IN&q=<seed> for 4-6 seeds from
   your story, in Tamil and English, e.g. "tamil kids story <topic>", "<topic> கதை", "tamil cartoon <topic>") and the
   trend check. Add a section `## SEO keywords` to youtube.md, right after the Hook section, with:
   - `Primary:` one Tamil and one English search phrase (the ones most likely to be searched);
   - `Secondary:` 8-12 more phrases (Tamil and English, including the moral and the magic element);
   - `Long-tail:` 4-6 longer phrases people type (e.g. "tamil moral story for kids about patience");
   - one line per phrase saying where it came from (suggest query, trend, or your judgment).
   Then USE them, naturally, never as keyword stuffing:
   - every title option starts with or contains the primary Tamil phrase within its first 40 characters;
   - the first two lines of the description contain both primary phrases in real sentences (YouTube shows only
     those lines before "more"), and secondary phrases appear in the rest of the description in natural sentences;
   - tags: primary and secondary phrases first, then long-tail, staying under 480 characters in total;
   - hashtags: at most 10, the most searched ones first (YouTube shows the first three above the title);
   - Instagram caption: the first line leads with the primary Tamil phrase (Instagram search reads the caption),
     add one short English line with the primary English phrase, and pick the 5 hashtags from the keywords.
   Log `seo: <primary Tamil> / <primary English>`.
6b. Hook check (required). Run `python3 /root/temp/movie-maker/channel/jobs/daily/check_hook.py stories/<slug>`. It reads clip 1 of movie.json
   and the `Title overlay:` line. If it prints any `[hook]` line, fix the first beat in `JOB/film.py` (or the
   overlay line), rebuild movie.json, run `check_plan.py` again and repeat until it prints `[ok] hook: ...`.
   Never edit check_hook.py. Then look at your first beat once more with fresh eyes against the "Required opening
   shape" list (the script cannot see whether frame 0 really shows the magic or whether the framing is close):
   fix anything that falls short. Log the `[ok] hook: ...` line to `JOB/status.log`.
7. Append `plan ready: stories/<slug> (<clips> clips, <seconds> s, <lines> lines)` to `JOB/status.log` and stop.

# Hard limits

- Never delete any file (no `rm`), never use git, ssh or scp, never start or stop services, never shut down.
- Do not run `render_batch.sh`, `make_film.py`, `render_movie.py`, `render_movie_2pass.py` or `make_plates.py`.
- Write only inside `stories/<slug>/`, `JOB/`, and the one row you append to `used_ideas.md`. Keep scratch
  files inside JOB, never in /tmp. Do not edit /root/temp/movie-maker/docs/channel/RULES.md, common.py or any script in the project root.
- No unlocked, uncensored, remix or NSFW model or workflow; nothing romantic or unsafe for small children.
