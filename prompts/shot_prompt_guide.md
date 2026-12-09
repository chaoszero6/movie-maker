How to write each shot

`keyframe_prompt` — the still first frame, written for an image model:
- Start with the shot size and angle (extreme wide / wide / medium / medium close-up / close-up; eye level,
  low angle, over-the-shoulder...).
- Name every character in the shot by name, and say where each one is in the frame, their pose, gaze and
  expression. Do not re-describe their face or outfit: the reference pictures carry that.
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
Never put clothes back on that came off earlier unless an action shows it. The character's sheet shows the usual
wardrobe only.

{{chain}}`continuous_with_next` — true only when the next shot in the same scene must start exactly where this one ends
(an unbroken action across a cut). The clip then ends on the next shot's keyframe, so this shot's video_prompt
must move toward that frame. Use it sparingly; most cuts are ordinary cuts.

`characters` — the ids of everyone visible in the keyframe. `location_id` only when the shot is somewhere other
than the scene's location.

`duration_s` — between 3 and {{max_shot}} seconds; dialogue needs enough time to be spoken.
