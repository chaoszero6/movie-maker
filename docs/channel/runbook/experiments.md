# Experiments and performance checks

The owner wants to know what makes Reels travel. Agents read the numbers, record them, and report. **An agent never rewrites the queue or
the story formula on its own: it reports the result and a recommendation; the owner decides.**

## Reading the numbers (read-only browser task)
Reuse the task file `/opt/claude-desktop/workspace/metrics_recent_20261205.md` (or `metrics_20261205.md`, which covers every Reel plus
YouTube): copy it to a new name (`metrics_<date>.md`, same folder, `chown 1000:1000`), keep its first paragraph (select the Linux browser; READ-ONLY),
edit the date range or the list of films to what you need, and run it in X mode:
```
CHROME_MODE=x bash /root/temp/movie-maker/jobs/youtube/chrome_run.sh metrics_<date> 1800
cat /opt/claude-desktop/workspace/metrics_<date>.out
```
It reports views, reach, followers vs non-followers, likes, comments, shares, saves, watch time and skip rate per Reel, plus YouTube Shorts. Give
numbers exactly as shown. Insights are not real-time: judge a Reel only after 48-72 hours.

## Baselines (read 5 Dec 2026)
- Best Reel: "Nila Nila Odi Vaa" (17 Nov), 120,698 views, 181 saves (most others had 1-11). It made a feeding-time line every Tamil parent says literally true.
- Reels 17-23 Nov that passed 10K views were all built on an everyday Tamil family moment or phrase parents know (feeding rhyme, "மூணு விசில்",
  "இன்னும் அஞ்சு நிமிஷம்", மீசை மாமா, school auto).
- The 12 Reels since 27 Nov, including the full-fantasy queue films: 1.3K-5.4K, median about **1.9K**. 98% of views come from non-followers, mostly adults.
- YouTube Shorts: about 387 views in 28 days; new Shorts 0-10 views. Instagram account status was clean (no reach limits).
- Reels with the magic and a big face on screen in the first 1.5 s reached 15K-73K; ones that opened wide or static stayed at 2K-6K (the hook rule in docs/channel/RULES.md).

## Open experiment: oru-vaai-kaakka (queue 06b)
"காக்காவுக்கு ஒரு வாய்" comes true (Paatti, a fussy girl, a crow and other animals). It is the first film with the channel logo and tests whether "a familiar
Tamil home phrase taken literally + parent utility" beats the ~1.9K baseline. Rendered 6 Dec 04:00, posted 6 Dec 19:30 (the 12:35 post that day was thairiya-nizhal).

**Due: 8-9 Dec 2026 (48-72 h after posting).** Read its Instagram views, saves, shares and watch time, and also the views of the Reels around it
(thairiya-nizhal, vaathu-padagu-potti, kovakkaara-milagai, oorugaa-bootham) for comparison. Then write into `docs/channel/HANDOFF.md` and DM the owner:

- Its numbers against ~1.9K (and 120K for Nila).
- Rule of thumb: above about 5K views, or saves clearly above the 1-11 typical range, supports rewriting the remaining queue toward this formula; between 2K and 5K
  is inconclusive; at or below ~2K the formula did not help.
- A recommendation only. The owner asked for fantasy worlds on 30 Nov and decides whether the queue changes.

If it supports the formula, you may prepare (without ordering them ahead of the queue) a few new films of that kind as new entries, so the owner can choose.

## Result, read 11 Dec 2026: oru-vaai-kaakka WON
21,627 views (11,544 viewers, 36 saves, 16 follows) against a 1.4K-3.5K range for every fantasy-world queue film. Views per
viewer 1.87 (others 1.15-1.48). The owner judged it "went well"; queue films 16-25 lean on the formula (7 of 10).

## Open experiments (queued 11 Dec 2026; judge each at 48-72 h against the films either side)
- **16 amma-inge-vaa:** a famous rhyme comes true (the Nila Nila formula with "அம்மா இங்கே வா வா"), ending made for mothers to
  share. Watch shares and saves, not only views.
- **19 rendarai:** seamless loop (last shot = first frame). Watch views per viewer (views / "viewers" in insights): above ~1.6
  means the loop worked.
- Also note: films are now 41-44 s instead of 50-60 s. Compare views per viewer for 16-25 with 02-11.

## Other recurring checks
- Weekly (Sunday evening): the same read-only numbers for the week's films; append a 5-line summary to HANDOFF.md (best, worst, saves, notable change).
- After any change to the hook, title overlay or logo, compare the next 3 films' first-48-hour views with the previous 3.
