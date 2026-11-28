# Story → `story.txt` guide

This file tells you how to turn **your idea** into a `story.txt` that the Movie Maker
pipeline films automatically. The pipeline does **not** write the story for you — it only
reads the story and splits it into video clips. So **all the detail must already be in your
story**. Write the story well and the film is detailed; write a thin summary and the film is
thin.

---

## 1. The one rule that matters

The film is made from **BEATS**, not paragraphs.

- A **beat** = one small moment: one action, one look, one line of dialogue, one change.
- A **scene** = one place and one time; a scene holds any number of beats.
- The pipeline turns **each beat into one or more clips**, paced **slowly**, so every
  moment is shown and explained.

So: **write many small beats.** If one sentence contains "she does X, then Y, then says Z",
that is three beats, not one.

---

## 2. The `story.txt` format

Optional but recommended — you mark the structure yourself so you stay in control. If you
don't, the planner splits plain text into scenes/beats for you.

```text
# SCENE 1 — <where / when>

- <one action or moment>
- <next action or moment>
- <a spoken line, on its own beat>

# SCENE 2 — <where / when>

- ...
```

- A line starting with `#` (or `##`) starts a **scene**.
- A line starting with `-` (also `*`, `•`, or `1.`) starts a **beat**.
- Any number of scenes; any number of beats per scene. There is no length limit.
- Narration in **English**, dialogue in **Tamil** (or whatever language your film uses),
  written exactly as it should be spoken.

---

## 3. Writing rules (for a detailed, slow-paced film)

1. **One beat = one idea.** Split actions apart. "He runs, slips, and falls" → three beats.
2. **Each spoken line gets its own beat**, and say **who** is speaking.
3. **Describe what is SEEN and HEARD** — what a character does with their hands and face,
   what is in the frame, what sound happens — not a summary of what "happens".
4. **Keep state visible:** if something changes (a dropped object, a torn shirt, a closed
   door), say so in its own beat so later beats keep it changed.
5. **End on a punchline, twist, or the moral** in its own beat — a satisfying last image.
6. **Every beat must be filmable as one continuous moment.** If two things can't happen in
   one shot, they are two beats.

---

## 4. Story settings (edit these to match your film)

| Setting | Default for this channel | Notes |
|---|---|---|
| Audience | children (4–8) | keep words small and clear |
| Dialogue language | Tamil (colloquial) | one register for the whole film |
| Narration | English | the planner writes narration in English |
| Style | bright, colourful, fun | 3D animation look |
| Length | as long as the detail needs | no fixed clip/beat count |
| Ending | fun **and** a one-line moral (or fun-only) | a child should be able to repeat the moral |

---

## 5. Worked example

**Idea:** a little boy drops his umbrella in a puddle and a frog returns it.

**`story.txt`:**

```text
# SCENE 1 — A rainy village street

- A little boy, Kuttan, walks home in the rain, holding his blue umbrella.
- He stops at a big puddle and peeks at his reflection in it.
- A passing cart splashes the puddle, and the umbrella slips from his hand.
- The umbrella falls into the puddle and floats away.
- Kuttan cries, <d>[Tamil] ஐயோ! என் குடை!</d>

# SCENE 2 — The same street, a minute later

- The umbrella drifts and snags on a stone at the edge of the puddle.
- A small green frog hops out of the reeds and looks at the umbrella.
- The frog grips the umbrella handle in its mouth and hops back to the boy.
- The frog holds the umbrella up to Kuttan.
- Kuttan smiles and says, <d>[Tamil] நன்றி, தவளை!</d>
- Kuttan lifts the frog onto his shoulder and they walk home together under the umbrella.
```

This becomes roughly 11 beats → about 11+ clips, each slow and simple, instead of one
rushed clip per paragraph.

---

## 6. Turn an idea into a story with AI (copy-paste prompt)

Replace `[YOUR IDEA]` with your idea and paste the whole block into any AI:

```text
Turn this idea into a story.txt for a children's film, using the format below.

IDEA: [YOUR IDEA]

FORMAT RULES:
- Start a SCENE with a "# " heading: "# SCENE 1 — <where / when>".
- Start a BEAT with "- " (one beat per line). Any number of scenes and beats.
- ONE beat = ONE small moment or ONE spoken line. Split actions apart; do not combine
  several actions into one line.
- Write narration in English and dialogue in Tamil, as it should be spoken, inside <d>...</d>.
- Be slow and detailed: describe what is seen and heard, keep every change of state visible,
  and end on a punchline or a one-line moral a child can repeat.
- Output ONLY the story.txt, nothing else.

Write it now.
```

---

## 7. After you have `story.txt`

```bash
# 1. plan (story -> clips) and render in one go, via the operator:
python3 agent.py "make a film from /path/to/story.txt, vertical"

# or plan first, then render:
python3 write_plan.py /path/to/story.txt --aspect-ratio 9:16
bash render_batch.sh stories/<slug>
```

The plan lands in `stories/<slug>/movie.json`; the finished film in
`stories/<slug>/clips/film.mp4`.
