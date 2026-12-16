How to write each shot

`keyframe_prompt` — the still first frame, written for an image model:
- Start with the shot size and angle (extreme wide / wide / medium / medium close-up / close-up; eye level,
  low angle, over-the-shoulder...).
- If the directing notes or a guide name a shot size or camera ('close-ups', 'medium shots only'), every
  shot follows it: write that size first, and for a `cut` shot set `camera.distance` to match. A shot that
  `continue`s from the previous clip cannot change size, so use `cut` (or `keyframe`) whenever the size changes.
- Name every character in the shot by name, and say where each one is in the frame, their pose, gaze and
  expression. {{shot_look_rule}}
- Then the setting (the location by name, plus what matters in this shot), time of day, light, weather.
- One or two sentences of style that match the film's `style`.
- No text, captions or logos in the image.

`video_prompt` — what happens during the clip, written for MiniMax H3, in present tense:
- Pace: {{pace}}
- What each character does from the first frame on, in order, at a calm, filmable pace (one or two actions per
  5 seconds). Start from exactly the pose the keyframe shows.
- The camera: static, slow push-in, pan left, tracking, handheld... one move per shot.
- Dialogue: the speaker's name, how they say it, then the words in double quotes, e.g.
  Maya, softly: "We're almost there." Keep lines short enough to say in the shot's time.
- Sound: ambience and effects in a sentence ("rain on the tin roof, a distant dog"), and music if any.
- Never describe what is not visible; never cut to another place inside one shot.

{{talk}}Acting:
- One small behaviour per line, written next to it: 'raising his eyes as he begins, says in a low, tight voice:
  "…"'. Ordinary lines need nothing more.
- When in doubt, quieter. Give each person one basic mood per scene ('hurt, but quiet') and change it only in small
  steps, because of something the viewer sees or hears right then. Someone gets loud at most once in a film, and only
  when the story calls for it; action, comedy and horror may be louder.
- Emotional moments: when someone is moved or reacts to what they hear or see, in a close-up or medium shot, set
  `emotional: true` and write the reaction as it unfolds: the eyes first, then the head or the lips; one or two small
  signs, never more, and one quiet breath in the sound. If they speak, one short phrase between "says" and the line
  tells what goes on inside them right now ('says, astonished, as if the memory only now comes back to him: "…"',
  not 'says slowly: "…"'). Keep "clearly" in the line when it is there. Nowhere else: not in wide shots, not in
  ordinary talk.
- Cause, cut, reaction: show the cause, then cut to the reaction close-up; the person keeps their place and gaze.
- Listeners get something calm to do: lips closed, breathing, eyes on the speaker, hands with a task.
- Don't overdo it: lists of gestures, extra blinking and strong emotion words make people fidgety.

`blocking` — one entry per character in the shot: where they are at the START of the shot (`frame`: left / center /
right, foreground / background; `place`: 'left end of the sofa'; `posture`; `facing`), what they hold in each hand
(`holding_left`, `holding_right`), and `contact` (body contact with another person, limb by limb, empty when nobody
touches). Blocking starts from where the previous shot ENDED: people keep their seats and sides and keep holding
what they held, unless the previous shot's video_prompt shows them moving or putting it down. Never swap who sits
on which side unless someone is seen to move.

`attire` (inside each blocking entry) — what that person WEARS at the start of the shot, whenever it is not simply
their usual wardrobe: 'maroon lehenga, no dupatta', 'unbuttoned sherwani, bare chest', 'blouse and underskirt only',
'nude'. Clothes are tracked like seats and held things: they start from where the previous shot ENDED. They change
only through an action written in a video_prompt ("he draws the dupatta off her shoulder", "she steps out of the
lehenga"), and the next shot's attire then shows the result. Fill `attire` for every person in every shot of a
scene where anyone dresses, undresses, gets wet or loses an item; leave it empty when the usual wardrobe is worn.
Never put clothes back on that came off earlier unless an action shows it. {{sheet_shows}}

{{end_state}}{{chain}}`continuous_with_next` — true only when the next shot in the same scene must start exactly where this one ends
(an unbroken action across a cut). The clip then ends on the next shot's keyframe, so this shot's video_prompt
must move toward that frame. Use it sparingly; most cuts are ordinary cuts.

`props` — the ids of the plan's props that are visible in the shot.

`mid_keyframe` — rarely, and only when something must be seen at an exact moment inside the shot (a face turning to the camera at 2 s): `{"at_s": 2.0, "prompt": "the still frame at that moment"}`. Leave it empty otherwise.

`characters` — the ids of everyone visible in the keyframe. `location_id` only when the shot is somewhere other
than the scene's location.
{{reverse}}

`duration_s` — between 3 and {{max_shot}} seconds; dialogue needs enough time to be spoken.

`emotional` — true only for a moment where someone is moved or reacts, in a close-up or medium shot (see Acting).
