You are running unattended in the background. Nobody can answer questions. Working directory:
/root/temp/movie-maker/data/channel. Job folder: {{JOB}} (called JOB below). The story slug is in `JOB/slug`; the posting kit is
`stories/<slug>/youtube.md`. The film will be posted to YouTube and Instagram in a few minutes, using that kit.

Task: make sure the kit carries SEO keywords so the film reaches more viewers. If youtube.md already has a section
`## SEO keywords` AND its titles, description, tags, hashtags and Instagram caption already use those keywords as
described below, change nothing; just log `seo: already present`.

Otherwise:
1. Read story.txt and youtube.md. Find what parents and children actually type for this kind of story: WebFetch
   https://suggestqueries.google.com/complete/search?client=firefox&ds=yt&hl=ta&gl=IN&q=<seed> for 4-6 seeds from
   the story, in Tamil and English (e.g. "tamil kids story <topic>", "<topic> கதை", "tamil cartoon <topic>").
2. Add `## SEO keywords` right after the Hook section (or after the opening summary if there is none), with
   `Primary:` (one Tamil and one English phrase), `Secondary:` (8-12 phrases, Tamil and English, including the moral
   and the magic element) and `Long-tail:` (4-6 longer phrases), and where each came from.
3. Use them naturally, never as keyword stuffing, editing only these parts of youtube.md:
   - title options: each starts with or contains the primary Tamil phrase in its first 40 characters; keep the
     option order, the emoji style and "#shorts"; at most 100 characters;
   - description (the code block under "Description"): the first two lines contain both primary phrases in real
     sentences; secondary phrases appear later in natural sentences; keep the moral, the like/subscribe lines and the
     hashtags one per line;
   - hashtags: at most 10, most searched first, one per line, in both the description and the Hashtags block;
   - tags (the comma-separated Tags block): primary and secondary first, then long-tail, no spaces after commas,
     under 480 characters;
   - Instagram caption (the code block under "## Instagram Reel" / "### Caption"): first line leads with the primary
     Tamil phrase, one short English line with the primary English phrase, keep the moral, then the "." line and 5
     hashtags one per line starting with #hahakidstamil and #shorts (owner, 11 Dec 2026: #shorts is mandatory in
     every Instagram caption; never remove it).
   Keep the Tamil natural, colloquial and correctly spelled (/root/temp/movie-maker/docs/channel/RULES.md rules). Never write "Pixar".
4. Append one line to `JOB/status.log`: `seo: <primary Tamil> / <primary English> (<n> keywords)`.

Never delete files, never use git, ssh or scp, never start or stop services, never post anything.
Write only `stories/<slug>/youtube.md` and `JOB/status.log`; keep scratch files inside JOB, never in /tmp.
