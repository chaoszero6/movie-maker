You are running unattended in the background. Nobody can answer questions. Working directory:
/root/temp/movie-maker/data/channel. Job folder: {{JOB}} (called JOB below). The story slug is in `JOB/slug`.

The film for that story has just been rendered. Review it and write the result; change nothing else.

1. Read `stories/<slug>/story.txt`, `stories/<slug>/movie.json` (clip notes and dialogue) and
   `stories/<slug>/contact_sheet.png` (one frame every 2.5 seconds for the whole film, left to right, top to
   bottom). If you need more frames, extract them into `JOB/frames/`, never into /tmp.
2. Run `ffprobe` on `stories/<slug>/clips/film.mp4` for duration and audio, and measure each clip's loudness:
   `ffmpeg -v info -i stories/<slug>/clips/clip_00N.mp4 -af volumedetect -vn -f null - 2>&1 | grep -E "mean_volume|max_volume"`
3. Write `stories/<slug>/review.md` with:
   - the film path, duration, resolution and whether it has audio, and per-clip loudness (flag any clip more
     than 3 dB louder or quieter than the others);
   - a table of story beats: clearly visible, partly visible, or missing;
   - character consistency across clips, and whether the look is bright and vivid (not dull);
   - body direction (/root/temp/movie-maker/docs/channel/RULES.md "Body direction and orientation"): check frames from every clip, and extract
     extra frames at 4 fps in chases and walking shots. Flag any head turned backwards over the back, a face where
     the back of the head should be, a character running or walking backwards, limbs bending the wrong way, or
     screen direction flipping between cuts of one action. Give the clip, the time and the prompt fix for each;
   - problems worth a re-render, each with the clip number and the suggested prompt change;
   - a "Listening check" section: if `stories/<slug>/listen.md` exists (speech recognition of every clip, made by
     `channel/jobs/daily/listen_check.py`), copy its summary line and list every line it marks "unclear" or "NOT HEARD" and every clip
     that ends less than 0.4 s after its last word, with the clip number; say that it is a guide, not proof;
   - a note that audio and lip-sync were not checked by ear and must be watched once by a person.
4. Append one line to `JOB/status.log`: `review written: stories/<slug>/review.md - <one-sentence verdict>`.

Never delete files, never use git, ssh or scp, never start or stop services, and do not re-render anything.
Write only `stories/<slug>/review.md`, `JOB/status.log` and files inside `JOB/frames/`.
