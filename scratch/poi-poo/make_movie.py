#!/usr/bin/env python3
"""Build stories/poi-solladha-poo/movie.json from the hand-written story and prompts.

Claude wrote every line and every prompt; this script only assembles the JSON and
checks that the dialogue quoted in the prompt matches the dialogue array.
"""
from __future__ import annotations

import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
STORY = ROOT / "stories" / "poi-solladha-poo"
sys.path.insert(0, str(HERE))
from timing import LINES, speech  # noqa: E402

PARAGRAPHS = [p.strip() for p in (STORY / "story.txt").read_text(encoding="utf-8").split("\n\n") if p.strip()]
assert len(PARAGRAPHS) == 6, f"expected 6 paragraphs, got {len(PARAGRAPHS)}"

STYLE = (
    "The target video is a stylised 3D computer-animated family feature film in the style of Pixar, "
    "with appealing rounded character designs, big expressive eyes, soft subsurface-scattered skin and "
    "richly detailed stylised textures. Every frame is brilliant, bright and cinematic: high-key Panguni-"
    "morning sunlight under a clear deep-blue sky, a warm golden rim light on every character, glossy "
    "highlights, sparkling reflections in the eyes, a soft luminous bloom, rich saturated festival colours "
    "and crisp contrast, with dynamic, eye-catching camera angles and a gentle shallow depth of field. "
    "Nothing is dim, dull, flat, grey or washed out. The pacing is fast and energetic: quick cuts, snappy "
    "bouncy character animation and lively camera moves. Lip-sync is exact: for every spoken line only the "
    "named speaker's mouth moves, and every other visible character's mouth stays closed and still. It is "
    "never live action or photorealistic, and it shows no on-screen text, captions or subtitles."
)

AMMU = (
    "Ammu, the 8-year-old Tamil girl in <Picture {p1}>, a stylised 3D animated character with a round "
    "face, big sparkling dark-brown eyes, warm brown skin, rosy cheeks, a small round red bindi, and black "
    "hair in two braids tied with strings of white jasmine"
)
AMMU_LOOK = (
    "She wears a two-piece outfit: a teal short-sleeved blouse and a separate turmeric-yellow silk pavadai "
    "skirt with a teal border, no saree and no pallu over the shoulder; she has small gold stud earrings, "
    "green glass bangles on both wrists, and brown leather sandals."
)
AMMU_VOICE = "Her voice is a little-girl voice, bright, high-pitched, quick and cheeky."

MUTHU = (
    "Muthu, the 9-year-old Tamil boy in <Picture {p2}>, a stylised 3D animated character with a round face, "
    "big warm brown eyes, short curly black hair, warm brown skin, and a small white vibhuthi mark on his "
    "forehead"
)
MUTHU_LOOK = (
    "He wears a two-piece outfit: a plain white short-sleeved cotton shirt and orange cotton shorts, with a "
    "red-and-white checked cloth folded on his left shoulder; he has brown leather sandals."
)
MUTHU_VOICE = "His voice is a boy voice, earnest, slightly squeaky and quick."

AACHI = (
    "Aachi, the 65-year-old Tamil flower seller in <Picture {p3}>, a stylised 3D animated character with a "
    "kind wrinkled face, warm brown eyes behind round gold-rimmed glasses, silver hair in a low bun, a "
    "small red bindi, and a maroon cotton saree with a yellow border over a yellow short-sleeved blouse; "
    "jasmine strands are wound around her left wrist, and she wears small gold stud earrings"
)
AACHI_VOICE = "Her voice is an elderly woman voice, warm, slightly husky and brisk."

GURUKKAL = (
    "Gurukkal, the 55-year-old Tamil temple priest in <Picture {p4}>, a stylised 3D animated character with "
    "a round face, a bald head with a small grey tuft at the back, bushy grey eyebrows, warm brown skin, "
    "three horizontal white vibhuthi stripes on his forehead, a thick grey moustache and a round belly"
)
GURUKKAL_LOOK = (
    "He wears a white cotton dhoti wrapped at the waist and an orange angavastram over his left shoulder, a "
    "gold chain, and brown sandals."
)
GURUKKAL_VOICE = "His voice is an adult man voice, deep, pompous and formal."

MOTTAI = (
    "Mottai, the 4-year-old bald temple monkey in <Picture {p5}>, a stylised 3D animated character: a lean "
    "bonnet macaque with a bald pink crown, a ring of short brown fur around his face, bright amber eyes, a "
    "long pink-brown tail, quick nimble fingers and a cheeky grin; he wears no clothes"
)
MOTTAI_VOICE = (
    "His voice is a cheeky monkey voice, squeaky, high-pitched and mischievous; he speaks only when the "
    "truth jasmine's magic forces the words out of him."
)

STREET = (
    "the flagstone street in front of the temple in <Picture {p6}> on Panguni festival morning: on the right "
    "a tall, brightly painted temple gopuram with carved tiers in blue, green, yellow and red, and at its "
    "base a garlanded stone doorway with a large brass bell hanging from a carved wooden beam; on the left "
    "Aachi's flower stall, a wooden table under a red-and-yellow cloth canopy with baskets of white jasmine, "
    "strings of orange marigold and banana-leaf bundles; in the centre a coconut stall with a wooden cart, a "
    "low slatted wooden roof, a brass plate of green coconuts and a pile of husks, and beside it a banana cart "
    "heaped with yellow bananas; strings of marigold and mango leaves overhead, worn grey flagstones, a clear "
    "blue sky and brilliant morning sun"
)


def ammu(p: int = 1, look: bool = True) -> str:
    return AMMU.format(p1=p) + (". " + AMMU_LOOK if look else "")


def muthu(p: int = 2, look: bool = True) -> str:
    return MUTHU.format(p2=p) + (". " + MUTHU_LOOK if look else "")


def aachi(p: int = 3, look: bool = True) -> str:
    return AACHI.format(p3=p) + ("." if look else "")


def gurukkal(p: int = 3, look: bool = True) -> str:
    return GURUKKAL.format(p4=p) + (". " + GURUKKAL_LOOK if look else "")


def mottai(p: int = 4) -> str:
    return MOTTAI.format(p5=p) + "."


def street(p: int = 5) -> str:
    return STREET.format(p6=p) + "."


# --------------------------------------------------------------------------- plates

PLATES = [
    {
        "path": "refs/ammu_face.png",
        "kind": "character",
        "character": "char_1",
        "prompt": (
            "Front-facing head-and-shoulders portrait of Ammu, an 8-year-old Tamil girl, as an appealing "
            "animated character: a round face, big sparkling dark-brown eyes, warm brown skin, rosy cheeks, "
            "a happy open smile, a small round red bindi, and black hair in two braids tied with strings of "
            "white jasmine, the teal round neckline of a short-sleeved blouse visible, small gold stud "
            "earrings, looking straight at the camera. High-quality stylised 3D CGI character render in the "
            "style of a Pixar animated family film, soft subsurface-scattered shading, glossy highlights, "
            "sparkling eye reflections, a warm golden rim light, vivid saturated colours, soft even studio "
            "lighting, eye level, plain medium-grey background, sharp focus. Not photorealistic, not a "
            "photograph, no text, no watermark."
        ),
    },
    {
        "path": "refs/muthu_face.png",
        "kind": "character",
        "character": "char_2",
        "prompt": (
            "Front-facing head-and-shoulders portrait of Muthu, a 9-year-old Tamil boy, as an appealing "
            "animated character: a round face, big warm brown eyes, short curly black hair, warm brown skin, "
            "a small white vibhuthi mark on his forehead, a shy hopeful smile, the white collar of a "
            "short-sleeved cotton shirt visible, a red-and-white checked cloth folded on his left shoulder, "
            "looking straight at the camera. High-quality stylised 3D CGI character render in the style of a "
            "Pixar animated family film, soft subsurface-scattered shading, glossy highlights, sparkling eye "
            "reflections, a warm golden rim light, vivid saturated colours, soft even studio lighting, eye "
            "level, plain medium-grey background, sharp focus. Not photorealistic, not a photograph, no text, "
            "no watermark."
        ),
    },
    {
        "path": "refs/aachi_face.png",
        "kind": "character",
        "character": "char_3",
        "prompt": (
            "Front-facing head-and-shoulders portrait of Aachi, a 65-year-old Tamil flower seller, as an "
            "appealing animated character: a kind wrinkled face, warm brown eyes behind round gold-rimmed "
            "glasses, silver hair in a low bun, a small red bindi, small gold stud earrings, a gentle knowing "
            "smile, the yellow-bordered maroon shoulder of a cotton saree visible, looking at the camera. High-quality stylised 3D CGI "
            "character render in the style of a Pixar animated family film, soft subsurface-scattered "
            "shading, glossy highlights, sparkling eye reflections, a warm golden rim light, vivid saturated "
            "colours, soft even studio lighting, eye level, plain medium-grey background, sharp focus. Not "
            "photorealistic, not a photograph, no text, no watermark."
        ),
    },
    {
        "path": "refs/gurukkal_face.png",
        "kind": "character",
        "character": "char_4",
        "prompt": (
            "Front-facing head-and-shoulders portrait of Gurukkal, a 55-year-old Tamil temple priest, as an "
            "appealing animated character: a round face, a bald head with a small grey tuft at the back, "
            "bushy grey eyebrows, warm brown skin, three horizontal white vibhuthi stripes on his forehead, a "
            "thick grey moustache, a round belly, a pompous but kind smile, an orange angavastram over the "
            "left shoulder and a gold chain visible, looking at the camera. High-quality stylised 3D CGI "
            "character render in the style of a Pixar animated family film, soft subsurface-scattered "
            "shading, glossy highlights, sparkling eye reflections, a warm golden rim light, vivid saturated "
            "colours, soft even studio lighting, eye level, plain medium-grey background, sharp focus. Not "
            "photorealistic, not a photograph, no text, no watermark."
        ),
    },
    {
        "path": "refs/mottai_monkey.png",
        "kind": "character",
        "character": "char_5",
        "prompt": (
            "Full-body front three-quarter view of Mottai, a lean bonnet macaque temple monkey, as an "
            "appealing animated character standing on all fours on a plain surface, centred in the frame: a "
            "bald pink crown, a ring of short brown fur around a pink face, bright amber eyes, a cheeky grin, "
            "a long pink-brown tail curling up behind him, quick nimble fingers, no clothes, no objects. "
            "High-quality stylised 3D CGI character render in the style of a Pixar animated family film, soft "
            "subsurface-scattered shading, glossy highlights, sparkling eye reflections, a warm golden rim "
            "light, vivid saturated colours, soft even studio lighting, eye level, plain medium-grey "
            "background, sharp focus. Not photorealistic, not a photograph, no text, no watermark."
        ),
    },
    {
        "path": "refs/temple_street.png",
        "kind": "environment",
        "character": None,
        "prompt": (
            "Vertical establishing view, completely empty of people and animals, of a bright Tamil temple "
            "festival street on Panguni morning: on the right a tall, brightly painted temple gopuram with "
            "carved tiers in blue, green, yellow and red, and at its base a garlanded stone doorway with a "
            "large brass bell hanging from a carved wooden beam; on the left a flower stall, a wooden table "
            "under a red-and-yellow cloth canopy with baskets of white jasmine, strings of orange marigold "
            "and banana-leaf bundles; in the centre a coconut stall with a wooden cart, a low slatted wooden "
            "roof, a brass plate of green coconuts and a pile of husks, and beside it a banana cart heaped "
            "with yellow bananas; strings of marigold and mango leaves overhead, worn grey flagstones, a clear "
            "deep-blue sky and brilliant golden morning sun with long soft shadows. "
            "High-quality stylised 3D CGI environment in the style of a Pixar animated family film, crisp "
            "vivid saturated colours, glossy highlights, a soft luminous bloom, high-key light, dynamic "
            "composition, eye level. Not photorealistic, not a photograph, never dim, dull, flat, grey or "
            "washed out, no text, no watermark."
        ),
    },
]


# --------------------------------------------------------------------------- prompts

PROMPTS: dict[int, str] = {}

PROMPTS[1] = f"""subject_definitions:
<Subject 1> is {ammu(1, look=False)}. In this clip she holds a fresh jasmine garland in both hands. {AMMU_LOOK} {AMMU_VOICE}
<Subject 3> is {aachi(2, look=False)}. In this clip she stands behind her flower stall. {AACHI_VOICE}
<Subject 4> is {gurukkal(3, look=False)}. In this clip he bustles along the street past the flower stall. {GURUKKAL_LOOK} {GURUKKAL_VOICE}
<Subject 6> is {street(4)}

summary:
[reference generation] The target video opens on <Subject 6>, the bright temple street, where <Subject 1>, an 8-year-old girl, proudly holds up a jasmine garland for <Subject 4>, the priest, to smell; one glowing jasmine puffs a tiny cloud of golden dust into his face and he blurts out a guilty secret; <Subject 1> asks why, and <Subject 3>, her grandmother, pulls the garland away and explains that whoever smells the flower cannot lie, across three fast shots. <Subject 1> is defined by <Picture 1>, <Subject 3> by <Picture 2>, <Subject 4> by <Picture 3> and <Subject 6> by <Picture 4>.

retention_analysis:
<Subject 1> (appears in [Shot 1], [Shot 2], [Shot 3]): fully_preserved - face, braids with jasmine and bindi follow <Picture 1>; the teal blouse and turmeric pavadai follow the description.
<Subject 3> (appears in [Shot 2], [Shot 3]): fully_preserved - face, round glasses and silver bun follow <Picture 2>; the maroon saree and jasmine wrist follow the description.
<Subject 4> (appears in [Shot 1], [Shot 3]): fully_preserved - bald head, grey moustache and vibhuthi follow <Picture 3>; the white dhoti and orange angavastram follow the description.
<Subject 6> (appears in [Shot 1], [Shot 2], [Shot 3]): partially_preserved - the gopuram, doorway, brass bell, flower stall and coconut stall follow <Picture 4>; the camera angle follows the description.

detailed_description:
{STYLE}
[Shot 1] A bright eye-level medium close-up in front of <Subject 6>, the temple street, with Aachi's flower stall on the left and the tall gopuram and brass bell behind on the right, in brilliant high-key morning sun. <Subject 1>, Ammu, an 8-year-old Tamil girl with two jasmine-tied braids, a red bindi, a teal short-sleeved blouse and a turmeric-yellow silk pavadai skirt, stands on the left holding up a fresh jasmine garland in both hands; among the small white buds one larger jasmine glows faintly gold. <Subject 4>, Gurukkal, the bald, grey-moustached priest in a white dhoti and orange angavastram, leans in from the right, nostrils flaring, and sniffs the glowing jasmine. A tiny puff of golden dust sparkles into his face. His eyes pop wide and his mouth drops open. <Subject 4> (S4), the priest, blurts in his deep, pompous, formal adult man's voice, <d>[Tamil] ஐயோ! நான் தான் தேங்காயை சாப்பிட்டேன்!</d> Only <Subject 4>'s mouth moves, lip-synced to these words; <Subject 1>, on the left, keeps her mouth closed and still and only blinks, the garland still in her hands. The camera pushes in with small amplitude at fast speed.
[Shot 2] At 00:03.600, the shot cuts to a close-up of <Subject 1>, Ammu, her eyes wide and her mouth closed. She blinks and asks in her bright, quick little-girl voice, <d>[Tamil] ஏன் ஆச்சி?</d> Only <Subject 1>'s mouth moves, lip-synced to these words; no other character is in the frame except the edge of <Subject 3>'s maroon saree and her bangled left hand entering from the left to take the garland. <Subject 1> shuts her mouth. The camera holds.
[Shot 3] At 00:05.200, the shot cuts to a medium close-up of <Subject 3>, Aachi, the wrinkled flower seller with round gold-rimmed glasses and a silver bun, standing behind the flower stall, holding the jasmine garland up in her right hand so the glowing jasmine rests beside her cheek; <Subject 1> is in the right foreground with her back three-quarters to the camera, her face turned away so her mouth is not visible; <Subject 4> is behind them on the right, red-faced, both hands clamped over his mouth. <Subject 3> (S3) says in her warm, slightly husky, brisk elderly woman's voice, <d>[Tamil] அம்மு! அது சாமி பூ. மணக்கிறவன் பொய் சொல்ல மாட்டான்.</d> Only <Subject 3>'s mouth moves, lip-synced to these words; <Subject 1>'s mouth is not visible and does not move, and <Subject 4>'s mouth stays closed and covered by his hands. The glowing jasmine pulses once with a soft gold shimmer. The camera arcs slowly around them and ends on a tight medium shot of <Subject 3> holding the garland at chest height, the glowing flower in sharp focus, <Subject 1> at her right shoulder looking up at it, and <Subject 4> behind them on the right, still covering his mouth. The shot ends on that composition with every mouth closed.

overall_soundscape:
A bright festival morning: distant temple bells, sparrows, the murmur of a festival crowd, a bicycle bell and the soft chime of glass bangles. A tiny magical sparkle and a soft puff as the golden dust leaves the jasmine, a comedic startled snort from the priest, and the rustle of jasmine garlands.

non_diegetic_music:
A fast, playful Tamil festival comedy score on thavil and urumi drums, bright nadaswaram, jingling temple bells, pizzicato strings and woodblock hits, with a cheeky plucked-veena "uh-oh" as the priest blurts and a sparkling harp glissando on the magic."""

PROMPTS[2] = f"""subject_definitions:
<Subject 1> is {ammu(1, look=False)}. At the start of this clip she stands at Aachi's shoulder; she then lifts the jasmine garland toward Muthu, and Aachi catches her wrist. {AMMU_LOOK} {AMMU_VOICE}
<Subject 2> is {muthu(2, look=False)}. In this clip he stands beside the empty brass plate at the coconut stall, a dry coconut husk in his right hand, shrinking back. {MUTHU_LOOK} {MUTHU_VOICE}
<Subject 3> is {aachi(3, look=False)}. At the start of this clip she holds the jasmine garland at chest height; she then stands beside Ammu with her left hand closed around Ammu's wrist. {AACHI_VOICE}
<Subject 4> is {gurukkal(4, look=False)}. At the start of this clip he stands behind Ammu and Aachi with both hands over his mouth; he then stomps to the empty brass plate, red-faced and angry, and points at Muthu. {GURUKKAL_LOOK} {GURUKKAL_VOICE}
<Subject 6> is {street(5)}
<Picture 6> is the first frame of [Shot 1], the last frame of the previous clip, showing a tight medium shot of Aachi holding the jasmine garland at chest height with the glowing truth jasmine in focus, Ammu at her right shoulder looking up at it, and Gurukkal behind them on the right with both hands clamped over his mouth.

summary:
[keyframe completion + reference generation] The target video continues from <Picture 6>: a brass plate clatters and <Subject 4>, the priest, finds the coconut plate empty; he accuses <Subject 2>, the 9-year-old helper, who protests his innocence; <Subject 1>, the girl, tries to raise the truth jasmine to test him, and <Subject 3>, her grandmother, catches her wrist, across three fast shots. <Subject 1> is defined by <Picture 1>, <Subject 2> by <Picture 2>, <Subject 3> by <Picture 3>, <Subject 4> by <Picture 4> and <Subject 6> by <Picture 5>; the shot begins from <Picture 6>.

retention_analysis:
<Subject 1> (appears in [Shot 1], [Shot 3]): fully_preserved - face, braids with jasmine and bindi follow <Picture 1>; the teal blouse and turmeric pavadai follow the description.
<Subject 2> (appears in [Shot 1], [Shot 2], [Shot 3]): fully_preserved - face, curly hair and vibhuthi follow <Picture 2>; the white shirt, orange shorts and shoulder cloth follow the description.
<Subject 3> (appears in [Shot 1], [Shot 3]): fully_preserved - face, glasses and silver bun follow <Picture 3>; the maroon saree follows the description.
<Subject 4> (appears in [Shot 1]): fully_preserved - bald head, grey moustache and vibhuthi follow <Picture 4>; the white dhoti and orange angavastram follow the description.
<Subject 6> (appears in [Shot 1], [Shot 3]): partially_preserved - the street, flower stall, coconut cart and gopuram follow <Picture 5>; the camera angle follows the description.
<Picture 6> ([Shot 1] first frame): fully_preserved - the shot begins from this frame.

detailed_description:
{STYLE}
[Shot 1] The shot begins from <Picture 6>: a tight medium shot of <Subject 3>, Aachi, holding the jasmine garland at chest height, the glowing truth jasmine in sharp focus, <Subject 1>, Ammu, at her right shoulder looking up at it, and <Subject 4>, Gurukkal, behind them on the right, both hands clamped over his mouth. From this exact framing, a brass plate clatters loudly on the coconut cart in the centre of the street. <Subject 4> lowers his hands, turns and stomps two steps to the cart, where the brass plate is empty except for a few dry coconut fibres. He points a trembling finger at <Subject 2>, Muthu, a 9-year-old boy in a white shirt and orange shorts, who stands beside the cart with a dry coconut husk in his right hand. <Subject 1> and <Subject 3> turn to look. <Subject 4> (S4) booms in his deep, pompous, formal adult man's voice, <d>[Tamil] தேங்காய் எல்லாம் எங்க? நீ தான் இங்க இருந்தே!</d> Only <Subject 4>'s mouth moves, lip-synced to these words; <Subject 2>, beside the cart, keeps his mouth closed and still, his eyes wide; <Subject 1> and <Subject 3> keep their mouths closed and still. The camera pushes in on the empty plate and the pointing finger.
[Shot 2] At 00:03.600, the shot cuts to a close-up of <Subject 2>, Muthu, his eyes brimming, the dry coconut husk clutched to his chest; in the left foreground only <Subject 4>'s pointing finger and orange sleeve are visible, his face out of frame. <Subject 2> (S2) protests in his earnest, slightly squeaky boy voice, <d>[Tamil] நான் எடுக்கல!</d> Only <Subject 2>'s mouth moves, lip-synced to these words; no other character's face is in the frame. He shuts his mouth and swallows hard. The camera holds close.
[Shot 3] At 00:05.300, the shot cuts to a tight two-shot of <Subject 1> and <Subject 3> beside the cart. <Subject 1> lifts the jasmine garland toward <Subject 2>, who is behind her, and says in her bright, quick little-girl voice, <d>[Tamil] பூவை மணக்கட்டும்!</d> Only <Subject 1>'s mouth moves, lip-synced to these words; <Subject 3>, beside her, keeps her mouth closed and still, her face in sharp profile. <Subject 3>'s left hand snaps out and closes around <Subject 1>'s wrist, stopping the garland halfway. <Subject 1> shuts her mouth, her eyes flashing with frustration; <Subject 3> gives a small, firm shake of her head. The camera whips to a tighter shot and ends on the raised garland, <Subject 3>'s hand on <Subject 1>'s wrist, and <Subject 2> blurred behind them; Gurukkal is out of frame to the left. All mouths are closed.

overall_soundscape:
A brass plate clattering on wood, a dry coconut husk dropping, the festival crowd, a temple bell far away, glass bangles chiming, a sharp intake of breath and jasmine leaves rustling.

non_diegetic_music:
A fast, playful Tamil festival comedy score on thavil and urumi drums, bright nadaswaram and pizzicato strings, with a comic brass "ta-da" on the accusation and a soft "uh-oh" woodblock as the wrist is caught."""

PROMPTS[3] = f"""subject_definitions:
<Subject 1> is {ammu(1, look=False)}. In this clip she stands at the coconut stall with the jasmine garland in her right hand, then sprints down the street. {AMMU_LOOK} {AMMU_VOICE}
<Subject 2> is {muthu(2, look=False)}. In this clip he stands beside Ammu at the coconut stall, then runs after her. {MUTHU_LOOK} {MUTHU_VOICE}
<Subject 3> is {aachi(3, look=False)}. At the start of this clip she stands behind Ammu with her left hand still raised from catching Ammu's wrist; she then cups a hand to her mouth and calls after Ammu from the flower stall, and she is not visible in the shot where her voice is heard. {AACHI_VOICE}
<Subject 5> is {mottai(4)} In this clip he squats on the coconut-stall roof with a green coconut under his left arm and coconut fibre on his chin, then leaps and runs down the street.
<Subject 6> is {street(5)}
<Picture 6> is the first frame of [Shot 1], the last frame of the previous clip, showing a tight shot of Ammu holding the jasmine garland up, Aachi's left hand closed around her wrist, and Muthu blurred behind them beside the empty brass plate.

summary:
[keyframe completion + reference generation] The target video continues from <Picture 6>: a green coconut thuds down and <Subject 1>, the girl, spots <Subject 5>, the bald temple monkey, squatting on the coconut-stall roof with a stolen coconut; she accuses him, <Subject 2>, the boy, spots the coconut in his hand, and the monkey bolts down the street with <Subject 1> and <Subject 2> chasing, while <Subject 3>, the grandmother, calls that the temple bell is about to ring, across three fast shots. <Subject 1> is defined by <Picture 1>, <Subject 2> by <Picture 2>, <Subject 3> by <Picture 3>, <Subject 5> by <Picture 4> and <Subject 6> by <Picture 5>; the shot begins from <Picture 6>.

retention_analysis:
<Subject 1> (appears in [Shot 1], [Shot 2], [Shot 3]): fully_preserved - face, braids with jasmine and bindi follow <Picture 1>; the teal blouse and turmeric pavadai follow the description.
<Subject 2> (appears in [Shot 1], [Shot 2], [Shot 3]): fully_preserved - face, curly hair and vibhuthi follow <Picture 2>; the white shirt and orange shorts follow the description.
<Subject 3> (appears in [Shot 1]): fully_preserved - face, glasses and silver bun follow <Picture 3>; the maroon saree follows the description.
<Subject 5> (appears in [Shot 1], [Shot 2], [Shot 3]): fully_preserved - bald pink crown, brown fur, amber eyes and long tail follow <Picture 4>; the stolen coconut and coconut fibre follow the description.
<Subject 6> (appears in [Shot 1], [Shot 2], [Shot 3]): partially_preserved - the street, stalls, gopuram and bell follow <Picture 5>; the camera angle follows the description.
<Picture 6> ([Shot 1] first frame): fully_preserved - the shot begins from this frame.

detailed_description:
{STYLE}
[Shot 1] The shot begins from <Picture 6>: <Subject 1>, Ammu, holds the jasmine garland up in her right hand, <Subject 3>, Aachi, has her left hand closed around Ammu's wrist, and <Subject 2>, Muthu, stands blurred behind them beside the empty brass plate. From this exact framing, a green coconut thuds onto the flagstones, bounces once and rolls to a stop. Everyone looks up. High on the wooden roof of the coconut stall squats <Subject 5>, Mottai, a lean bald-crowned macaque with a green coconut under his left arm and coconut fibre stuck to his chin. <Subject 1> points straight up at him and shouts in her bright, quick little-girl voice, <d>[Tamil] மொட்டை! தேங்காயைத் திருடினது நீ தானே!</d> Only <Subject 1>'s mouth moves, lip-synced to these words; <Subject 3> and <Subject 2> keep their mouths closed and still, and <Subject 5>, on the roof, keeps his lips closed around the coconut fibre. After her line ends, <Subject 5> bares his teeth in a silent screech, but no words come out, and he clamps his mouth shut. The camera tilts up to the roof and pushes in on <Subject 5>.
[Shot 2] At 00:03.600, the shot cuts to a close-up of <Subject 2>, Muthu, pointing up past the camera, his eyes wide. <Subject 2> (S2) yells in his earnest, slightly squeaky boy voice, <d>[Tamil] அவன் கையில தேங்காய்!</d> Only <Subject 2>'s mouth moves, lip-synced to these words; no other character's face is in the frame. Behind him, out of focus, <Subject 5> leaps off the roof with his lips closed. <Subject 2> shuts his mouth. The camera holds.
[Shot 3] At 00:05.700, the shot cuts to a fast low tracking shot down the temple street: <Subject 5>, Mottai, bounds over a banana cart, knocking it over and scattering yellow bananas, and sprints away down the flagstones; <Subject 1>, Ammu, races after him with the jasmine garland in her right hand, and <Subject 2>, Muthu, runs behind her. <Subject 3>, Aachi, is not visible in this shot; only her voice is heard, calling from the flower stall, <d>[Tamil] அம்மு! மணி அடிக்கப் போகுது!</d> Every on-screen character's mouth stays closed and still while her voice is heard: <Subject 1>'s mouth is closed as she runs, <Subject 2>'s mouth is closed as he runs, and <Subject 5>'s lips are closed around the coconut fibre. The camera races with them and ends on <Subject 1> sprinting past the overturned banana cart toward the gopuram and brass bell, <Subject 5> a small brown blur ahead of her, and the street stretching away. All mouths are closed.

overall_soundscape:
A heavy green coconut thudding and rolling on stone, a monkey's sharp screech, bananas thumping and scattering, running sandals slapping flagstones, the festival crowd, glass bangles, and a distant temple bell.

non_diegetic_music:
A fast, playful Tamil festival comedy score on thavil and urumi drums, bright nadaswaram and pizzicato strings, breaking into a galloping chase rhythm with woodblock footsteps and a comic slide-whistle as the monkey bolts."""

PROMPTS[4] = f"""subject_definitions:
<Subject 1> is {ammu(1, look=False)}. In this clip she sprints after Mottai with the jasmine garland in her right hand, then lunges for him. {AMMU_LOOK} {AMMU_VOICE}
<Subject 2> is {muthu(2, look=False)}. In this clip he runs behind Ammu through the festival crowd. {MUTHU_LOOK} {MUTHU_VOICE}
<Subject 3> is {aachi(3, look=False)}. In this clip she runs up behind them, her sari flying. {AACHI_VOICE}
<Subject 5> is {mottai(4)} In this clip he snatches the garland, tucks the glowing truth jasmine behind his right ear and climbs the temple bell chain.
<Subject 6> is {street(5)}
<Picture 6> is the first frame of [Shot 1], the last frame of the previous clip, showing Ammu sprinting down the temple street with the jasmine garland in her right hand, Mottai a small brown blur ahead of her near the banana cart, and Muthu running behind.

summary:
[keyframe completion + reference generation] The target video continues from <Picture 6>: <Subject 1>, the girl, chases <Subject 5>, the monkey, who twists and snatches the jasmine garland, tucking the glowing truth jasmine behind his ear; <Subject 2>, the boy, sees it, <Subject 3>, the grandmother, warns that the flower will wilt when the bell rings, and the monkey climbs the temple bell chain, across three fast shots. <Subject 1> is defined by <Picture 1>, <Subject 2> by <Picture 2>, <Subject 3> by <Picture 3>, <Subject 5> by <Picture 4> and <Subject 6> by <Picture 5>; the shot begins from <Picture 6>.

retention_analysis:
<Subject 1> (appears in [Shot 1], [Shot 2], [Shot 3]): fully_preserved - face, braids with jasmine and bindi follow <Picture 1>; the teal blouse and turmeric pavadai follow the description.
<Subject 2> (appears in [Shot 2], [Shot 3]): fully_preserved - face, curly hair and vibhuthi follow <Picture 2>; the white shirt and orange shorts follow the description.
<Subject 3> (appears in [Shot 3]): fully_preserved - face, glasses and silver bun follow <Picture 3>; the maroon saree follows the description.
<Subject 5> (appears in [Shot 1], [Shot 2], [Shot 3]): fully_preserved - bald pink crown, brown fur, amber eyes and long tail follow <Picture 4>; the garland around his neck and the truth jasmine behind his ear follow the description.
<Subject 6> (appears in [Shot 1], [Shot 2], [Shot 3]): partially_preserved - the street, stalls, gopuram and bell follow <Picture 5>; the camera angle follows the description.
<Picture 6> ([Shot 1] first frame): fully_preserved - the shot begins from this frame.

detailed_description:
{STYLE}
[Shot 1] The shot begins from <Picture 6>: a fast low tracking shot down the temple street with <Subject 1>, Ammu, sprinting left to right across the frame, the jasmine garland in her right hand, <Subject 5>, Mottai, a small brown blur ahead of her near an overturned banana cart, and <Subject 2>, Muthu, running behind her. From this exact framing, <Subject 1> lunges for the monkey; <Subject 5> twists in mid-air, snatches the jasmine garland out of her hand, loops it around his neck and tucks the glowing truth jasmine behind his right ear. Yellow bananas scatter across the flagstones. <Subject 1> (S1), the girl, yells in her bright, quick little-girl voice, <d>[Tamil] மொட்டை! பூவைக் கொடு!</d> Only <Subject 1>'s mouth moves, lip-synced to these words; <Subject 5>'s mouth stays closed in a grin and no other character's face is in the frame. The camera whips with the lunge.
[Shot 2] At 00:02.400, the shot cuts to a close-up of <Subject 2>, Muthu, skidding to a stop on the flagstones, pointing up past the camera. <Subject 2> (S2) cries in his earnest, slightly squeaky boy voice, <d>[Tamil] ஐயோ! அவன் காதுல பூ!</d> Only <Subject 2>'s mouth moves, lip-synced to these words; in the foreground only <Subject 1>'s back and swinging braid are visible, her face turned away, and in the background only <Subject 5>'s back is visible as he scampers up the bell chain, his face hidden. Both their mouths are not visible and do not move. <Subject 2> shuts his mouth. The camera holds.
[Shot 3] At 00:05.000, the shot cuts to <Subject 3>, Aachi, running up behind them, her maroon sari flying, her glasses flashing in the sun. She stops beside <Subject 2> and calls in her warm, slightly husky, brisk elderly woman's voice, <d>[Tamil] மணி அடிச்சா பூ வாடும்!</d> Only <Subject 3>'s mouth moves, lip-synced to these words; <Subject 2> keeps his mouth closed and still, his eyes wide. Behind them, a banana seller claps a hand over his own mouth, his face turned away (no line). The camera tilts up past them to the brass bell at the gopuram entrance, where <Subject 5> hangs from the chain with the jasmine glowing behind his ear, and ends on a low-angle composition with <Subject 1>'s upturned face at the bottom edge of the frame; every mouth is closed.

overall_soundscape:
Running sandals slapping flagstones, bananas thumping and scattering, the swish of a saree, a monkey's chattering breath, the festival crowd and a temple bell closer now.

non_diegetic_music:
A fast, playful Tamil festival comedy score on thavil and urumi drums and bright nadaswaram, driving a frantic chase rhythm with pizzicato strings and woodblock footsteps, then a rising brass sting as the camera tilts up to the bell."""

PROMPTS[5] = f"""subject_definitions:
<Subject 1> is {ammu(1, look=False)}. In this clip she stands below the brass bell, looking up at Mottai. {AMMU_LOOK} {AMMU_VOICE}
<Subject 2> is {muthu(2, look=False)}. In this clip he stands below the bell beside Gurukkal, his eyes shining. {MUTHU_LOOK} {MUTHU_VOICE}
<Subject 4> is {gurukkal(3, look=False)}. In this clip he has hurried up from the coconut stall and stands below the bell with one hand on Muthu's shoulder. {GURUKKAL_LOOK} {GURUKKAL_VOICE}
<Subject 5> is {mottai(4)} In this clip he hangs beside the brass bell with the jasmine garland around his neck and the glowing truth jasmine behind his right ear.
<Subject 6> is {street(5)}
<Picture 6> is the first frame of [Shot 1], the last frame of the previous clip, showing a low-angle view of Mottai hanging from the brass bell chain with the jasmine glowing behind his ear, and Ammu's upturned face at the bottom edge of the frame.

summary:
[keyframe completion + reference generation] The target video continues from <Picture 6>: <Subject 5>, the monkey, grins down and tries to lie, but the truth jasmine flashes and forces him to confess that he took the coconuts; <Subject 4>, the priest, realises <Subject 2>, the boy, is innocent and apologises, and the monkey adds that the coconuts were stale, across three fast shots. <Subject 1> is defined by <Picture 1>, <Subject 2> by <Picture 2>, <Subject 4> by <Picture 3>, <Subject 5> by <Picture 4> and <Subject 6> by <Picture 5>; the shot begins from <Picture 6>.

retention_analysis:
<Subject 1> (appears in [Shot 1], [Shot 2], [Shot 3]): fully_preserved - face, braids with jasmine and bindi follow <Picture 1>; the teal blouse and turmeric pavadai follow the description.
<Subject 2> (appears in [Shot 2], [Shot 3]): fully_preserved - face, curly hair and vibhuthi follow <Picture 2>; the white shirt and orange shorts follow the description.
<Subject 4> (appears in [Shot 2], [Shot 3]): fully_preserved - bald head, grey moustache and vibhuthi follow <Picture 3>; the white dhoti and orange angavastram follow the description.
<Subject 5> (appears in [Shot 1], [Shot 3]): fully_preserved - bald pink crown, brown fur, amber eyes and long tail follow <Picture 4>; the garland and the truth jasmine behind his ear follow the description.
<Subject 6> (appears in [Shot 1], [Shot 2], [Shot 3]): partially_preserved - the street, gopuram, doorway and bell follow <Picture 5>; the camera angle follows the description.
<Picture 6> ([Shot 1] first frame): fully_preserved - the shot begins from this frame.

detailed_description:
{STYLE}
[Shot 1] The shot begins from <Picture 6>: a low-angle close-up of <Subject 5>, Mottai, hanging from the brass bell chain beside the big bell, the jasmine garland around his neck and the glowing truth jasmine tucked behind his right ear, with <Subject 1>, Ammu's upturned face at the bottom edge of the frame. From this exact framing, <Subject 5> grins down and opens his mouth to lie; the truth jasmine flashes bright gold, and the words that come out are the truth. <Subject 5> (S5) squeaks in his cheeky, high-pitched, mischievous monkey voice, <d>[Tamil] நான் தான் தேங்காயை எடுத்தேன்!</d> Only <Subject 5>'s mouth moves, lip-synced to these words; <Subject 1>, below, keeps her mouth closed and still, her eyes wide. The camera pushes in on <Subject 5>'s guilty face.
[Shot 2] At 00:03.000, the shot cuts to a medium shot below the bell: <Subject 4>, Gurukkal, with one hand on the shoulder of <Subject 2>, Muthu, who looks up at him with shining eyes; <Subject 1> stands at the edge of the frame, her mouth closed. <Subject 4> (S4) says in his deep, pompous, formal adult man's voice, now quiet and sheepish, <d>[Tamil] முத்து! நான் தப்பா நினைச்சேன்!</d> Only <Subject 4>'s mouth moves, lip-synced to these words; <Subject 2> keeps his mouth closed and still and only his eyes shine; <Subject 1> keeps her mouth closed and still. The camera holds on the two of them.
[Shot 3] At 00:05.400, the shot cuts to a low-angle close-up of <Subject 5>, who sniffs the truth jasmine behind his ear, shrugs and grins. <Subject 5> (S5) adds in his cheeky, high-pitched monkey voice, <d>[Tamil] ஆனா அது ரொம்ப பழசு!</d> Only <Subject 5>'s mouth moves, lip-synced to these words; below, out of focus, <Subject 1> and <Subject 2> keep their mouths closed and still; they do not laugh yet. The big brass bell begins to swing beside him. The camera holds and ends on <Subject 5> hanging from the chain, the glowing flower behind his ear, the bell swinging, and <Subject 1>'s upturned face at the bottom edge of the frame; every mouth is closed.

overall_soundscape:
A monkey's startled chatter, the creak of the brass bell chain, a soft magical shimmer as the flower flashes, the festival crowd below, distant nadaswaram music and a temple bell beginning to move.

non_diegetic_music:
A fast, playful Tamil festival comedy score on thavil and urumi drums and bright nadaswaram, with a comic "ta-da" on the confession, a warm pizzicato phrase on the apology, and a cheeky bassoon-and-woodblock tag on the stale-coconut line."""

PROMPTS[6] = f"""subject_definitions:
<Subject 1> is {ammu(1, look=False)}. In this clip she snatches the truth jasmine back, returns it to the goddess's garland and apologises to Muthu. {AMMU_LOOK} {AMMU_VOICE}
<Subject 2> is {muthu(2, look=False)}. In this clip he stands at the temple doorway and forgives Ammu. {MUTHU_LOOK} {MUTHU_VOICE}
<Subject 3> is {aachi(3, look=False)}. In this clip she has followed and stands a few steps behind Ammu near the temple doorway, beaming. {AACHI_VOICE}
<Subject 5> is {mottai(4)} In this clip he drops from the bell chain, has the truth jasmine plucked from behind his ear, then catches a fresh coconut and bites into it.
<Subject 6> is {street(5)}
<Picture 6> is the first frame of [Shot 1], the last frame of the previous clip, showing a low-angle close-up of Mottai hanging from the brass bell chain with the glowing truth jasmine behind his ear and Ammu's upturned face at the bottom edge of the frame.

summary:
[keyframe completion + reference generation] The target video continues from <Picture 6>: the brass bell rings, <Subject 1>, the girl, snatches the truth jasmine from <Subject 5>, the monkey, and tucks it back into the goddess's garland in the temple doorway; <Subject 3>, her grandmother, says the moral, <Subject 1> apologises to <Subject 2>, the boy, and <Subject 5> gets a fresh coconut, across four fast shots. <Subject 1> is defined by <Picture 1>, <Subject 2> by <Picture 2>, <Subject 3> by <Picture 3>, <Subject 5> by <Picture 4> and <Subject 6> by <Picture 5>; the shot begins from <Picture 6>.

retention_analysis:
<Subject 1> (appears in [Shot 1], [Shot 2], [Shot 3], [Shot 4]): fully_preserved - face, braids with jasmine and bindi follow <Picture 1>; the teal blouse and turmeric pavadai follow the description.
<Subject 2> (appears in [Shot 3], [Shot 4]): fully_preserved - face, curly hair and vibhuthi follow <Picture 2>; the white shirt and orange shorts follow the description.
<Subject 3> (appears in [Shot 2], [Shot 4]): fully_preserved - face, glasses and silver bun follow <Picture 3>; the maroon saree follows the description.
<Subject 5> (appears in [Shot 1], [Shot 4]): fully_preserved - bald pink crown, brown fur, amber eyes and long tail follow <Picture 4>; the jasmine garland around his neck follows the description.
<Subject 6> (appears in [Shot 1], [Shot 2], [Shot 3], [Shot 4]): partially_preserved - the street, gopuram, garlanded doorway, flower stall and brass bell follow <Picture 5>; the camera angle follows the description.
<Picture 6> ([Shot 1] first frame): fully_preserved - the shot begins from this frame.

detailed_description:
{STYLE}
[Shot 1] The shot begins from <Picture 6>: a low-angle close-up of <Subject 5>, Mottai, hanging from the brass bell chain with the glowing truth jasmine behind his ear, <Subject 1>, Ammu's upturned face at the bottom edge. From this exact framing, the big brass bell swings hard and rings with a deep clang. <Subject 5> yelps and drops to the flagstones beside <Subject 1>; as he ducks past her, she plucks the glowing truth jasmine from behind his ear and sprints to the garlanded stone doorway of the temple on the right. She reaches up and tucks the flower back into the thick jasmine garland hanging around the doorway; the flower glows bright gold and stops drooping. Nobody speaks in this shot; every character's mouth stays closed and still throughout. The camera follows <Subject 1> and ends on her hand pressing the flower into the goddess's garland, <Subject 5> behind her with the empty garland around his neck, and the brass bell swinging above.
[Shot 2] At 00:02.600, the shot cuts to a close-up of <Subject 3>, Aachi, standing a few steps behind her near the temple doorway and beaming with proud eyes; <Subject 1>'s back and shoulder are in the left foreground, her face turned away so her mouth is not visible. <Subject 3> (S3) says in her warm, slightly husky, brisk elderly woman's voice, <d>[Tamil] உண்மையை அன்பா சொல்லு.</d> Only <Subject 3>'s mouth moves, lip-synced to these words; <Subject 1>'s mouth is not visible and does not move. The camera holds on Aachi's warm smile.
[Shot 3] At 00:04.300, the shot cuts to a medium two-shot at the temple doorway: <Subject 1>, Ammu, facing <Subject 2>, Muthu, who holds a fresh green coconut. <Subject 1> (S1) says in her bright, quick little-girl voice, <d>[Tamil] முத்து, நான் உன்னை நம்பல. மன்னிச்சிடு.</d> Only <Subject 1>'s mouth moves, lip-synced to these words; <Subject 2> keeps his mouth closed and still and only his eyes soften. <Subject 1> then hugs him, pressing her face against his shoulder so her mouth is hidden. <Subject 2> (S2) answers in his earnest, slightly squeaky boy voice, <d>[Tamil] பரவால்ல அம்மு!</d> Only <Subject 2>'s mouth moves, lip-synced to these words; <Subject 1>'s face is pressed against his shoulder, her mouth hidden and still. <Subject 2> tosses the fresh coconut up toward the bell chain; <Subject 5> catches it and scrambles back up onto the chain. The camera holds on the hug.
[Shot 4] At 00:08.600, the shot cuts to a low-angle medium shot of <Subject 5>, Mottai, now sitting on the bell chain with a fresh green coconut in his right hand, having scrambled back up; below, <Subject 1>, <Subject 2> and <Subject 3> look up, their mouths closed. <Subject 5> takes a big bite of the coconut and says in his cheeky, high-pitched monkey voice, <d>[Tamil] இந்தத் தேங்காய் புதுசு!</d> Only <Subject 5>'s mouth moves, lip-synced to these words; <Subject 1>, <Subject 2> and <Subject 3>, below, keep their mouths closed and still until his line ends. As soon as he finishes, they burst into laughter and he grins, the truth jasmine glowing in the goddess's garland in the background. The camera holds on the laughing group and the glowing flower, and the shot ends there.

overall_soundscape:
A deep brass temple bell clanging and swinging, sandals slapping flagstones, a monkey's startled yelp, a soft magical shimmer as the flower is returned, the festival crowd, and warm laughter at the end.

non_diegetic_music:
A fast, playful Tamil festival comedy score on thavil and urumi drums and bright nadaswaram, resolving into a warm, triumphant folk melody with bells and pizzicato strings, then a cheeky two-note woodblock-and-veena tag on the final coconut line and a round of bright laughter."""


# --------------------------------------------------------------------------- clips

SEED = 731492865027314592
FRAMES = {1: 226, 2: 192, 3: 226, 4: 192, 5: 192, 6: 260}
VOICE = {
    "S1": "little-girl voice, bright, high-pitched, quick and cheeky",
    "S2": "boy voice, earnest, slightly squeaky and quick",
    "S3": "elderly woman voice, warm, slightly husky and brisk",
    "S4": "adult man voice, deep, pompous and formal",
    "S5": "cheeky monkey voice, squeaky, high-pitched and mischievous",
}
CHAR = {"S1": "char_1", "S2": "char_2", "S3": "char_3", "S4": "char_4", "S5": "char_5"}
PEOPLE = ["char_1", "char_2", "char_3", "char_4", "char_5"]
PIC = {
    "char_1": ("refs/ammu_face.png", "Subject 1"),
    "char_2": ("refs/muthu_face.png", "Subject 2"),
    "char_3": ("refs/aachi_face.png", "Subject 3"),
    "char_4": ("refs/gurukkal_face.png", "Subject 4"),
    "char_5": ("refs/mottai_monkey.png", "Subject 5"),
}

PRESENT = {1: ["char_1", "char_3", "char_4"],
           2: ["char_1", "char_2", "char_3", "char_4"],
           3: ["char_1", "char_2", "char_3", "char_5"],
           4: ["char_1", "char_2", "char_3", "char_5"],
           5: ["char_1", "char_2", "char_4", "char_5"],
           6: ["char_1", "char_2", "char_3", "char_5"]}

NOTES = {
    1: "Opening clip; generates its own first frame. The hook is the golden dust and the priest's blurt at about 00:02.4. State: the truth jasmine is in Aachi's hand at the end, not Ammu's; Gurukkal covers his mouth; every mouth is closed.",
    2: "The empty brass plate and the accusation. Ammu lifts the garland but Aachi catches her wrist; the truth jasmine is still in Ammu's right hand at the end. Muthu is innocent. Gurukkal is out of frame at the end.",
    3: "Mottai appears on the coconut-stall roof with a green coconut and coconut fibre on his chin; the truth jasmine is still in Ammu's hand. Aachi is off-screen for her bell line. End on Ammu sprinting after Mottai, all mouths closed.",
    4: "State change: Mottai snatches the garland, loops it around his neck and tucks the glowing truth jasmine behind his right ear. Bananas scattered. End on Mottai climbing the bell chain, all mouths closed.",
    5: "The truth jasmine forces Mottai's confession. Gurukkal apologises to Muthu. The truth jasmine stays behind Mottai's ear; the garland is around his neck; the brass bell starts to swing. End with every mouth closed.",
    6: "Final clip. The bell rings, Ammu returns the truth jasmine to the goddess's garland, Aachi says the moral, Ammu apologises and hugs Muthu, and Mottai gets a fresh coconut. End on the laugh and the glowing flower.",
}

END_STATE = {
    1: {
        "char_1": {"wardrobe": "teal short-sleeved blouse and turmeric-yellow silk pavadai skirt with a teal border, brown sandals",
                   "ornaments": "two jasmine-tied braids, small round red bindi, gold stud earrings, green glass bangles",
                   "attachments": "none (the jasmine garland is in Aachi's right hand)",
                   "position": "at Aachi's right shoulder in front of the flower stall, looking up at the garland",
                   "condition": "wide-eyed, curious, unhurt"},
        "char_3": {"wardrobe": "maroon cotton saree with a yellow border over a yellow short-sleeved blouse",
                   "ornaments": "round gold-rimmed glasses, silver bun, red bindi, jasmine strands on her left wrist, gold stud earrings",
                   "attachments": "holding the jasmine garland with the glowing truth jasmine in her right hand",
                   "position": "behind the flower stall, facing Ammu",
                   "condition": "stern, protective"},
        "char_4": {"wardrobe": "white cotton dhoti, orange angavastram over the left shoulder, brown sandals",
                   "ornaments": "three white vibhuthi stripes, gold chain, grey moustache",
                   "attachments": "none",
                   "position": "behind Ammu and Aachi on the right, both hands clamped over his mouth",
                   "condition": "embarrassed, flustered, unhurt"},
    },
    2: {
        "char_1": {"wardrobe": "teal blouse, turmeric-yellow pavadai skirt, brown sandals",
                   "ornaments": "jasmine-tied braids, red bindi, gold studs, green bangles",
                   "attachments": "the jasmine garland lifted in her right hand; Aachi's left hand around her wrist",
                   "position": "at the coconut stall, facing the empty plate",
                   "condition": "indignant, protective of Muthu"},
        "char_2": {"wardrobe": "white short-sleeved cotton shirt, orange cotton shorts, checked cloth on his left shoulder, brown sandals",
                   "ornaments": "small white vibhuthi mark on his forehead",
                   "attachments": "a dry coconut husk clutched to his chest",
                   "position": "beside the empty brass plate at the coconut stall, shrinking back",
                   "condition": "scared, hurt, innocent"},
        "char_3": {"wardrobe": "maroon cotton saree with yellow border over a yellow blouse",
                   "ornaments": "round glasses, silver bun, red bindi, jasmine on her wrist, gold studs",
                   "attachments": "her left hand closed around Ammu's wrist",
                   "position": "beside Ammu at the coconut stall",
                   "condition": "firm, warning"},
        "char_4": {"wardrobe": "white dhoti, orange angavastram, brown sandals",
                   "ornaments": "three vibhuthi stripes, gold chain, grey moustache",
                   "attachments": "none",
                   "position": "at the empty brass plate, pointing at Muthu",
                   "condition": "angry, suspicious, flushed"},
    },
    3: {
        "char_1": {"wardrobe": "teal blouse, turmeric-yellow pavadai skirt, brown sandals",
                   "ornaments": "jasmine-tied braids, red bindi, gold studs, green bangles",
                   "attachments": "the jasmine garland in her right hand",
                   "position": "sprinting down the temple street after Mottai",
                   "condition": "determined, furious, unhurt"},
        "char_2": {"wardrobe": "white shirt, orange shorts, checked cloth, brown sandals",
                   "ornaments": "vibhuthi mark",
                   "attachments": "none",
                   "position": "running behind Ammu",
                   "condition": "alarmed, determined"},
        "char_3": {"wardrobe": "maroon saree with yellow border over a yellow blouse",
                   "ornaments": "round glasses, silver bun, red bindi, jasmine wrist, gold studs",
                   "attachments": "none",
                   "position": "at the flower stall, one hand cupped to her mouth, calling after Ammu",
                   "condition": "anxious, urgent"},
        "char_5": {"wardrobe": "none (bare brown fur, bald pink crown)",
                   "ornaments": "none",
                   "attachments": "a green coconut under his left arm, coconut fibre on his chin",
                   "position": "bounding down the street ahead of Ammu, near the banana cart",
                   "condition": "gleeful, cheeky"},
    },
    4: {
        "char_1": {"wardrobe": "teal blouse, turmeric-yellow pavadai skirt, brown sandals",
                   "ornaments": "jasmine-tied braids, red bindi, gold studs, green bangles",
                   "attachments": "none (the garland was snatched)",
                   "position": "at the banana cart, lunging after Mottai",
                   "condition": "shocked, determined"},
        "char_2": {"wardrobe": "white shirt, orange shorts, checked cloth, brown sandals",
                   "ornaments": "vibhuthi mark",
                   "attachments": "none",
                   "position": "skidding to a stop beside Ammu",
                   "condition": "alarmed"},
        "char_3": {"wardrobe": "maroon saree with yellow border over a yellow blouse",
                   "ornaments": "round glasses, silver bun, red bindi, jasmine wrist, gold studs",
                   "attachments": "none",
                   "position": "running up behind Ammu and Muthu",
                   "condition": "breathless, urgent"},
        "char_5": {"wardrobe": "none (bare brown fur, bald pink crown)",
                   "ornaments": "the jasmine garland around his neck, the glowing truth jasmine behind his right ear",
                   "attachments": "a green coconut under his left arm",
                   "position": "climbing the brass bell chain above the street",
                   "condition": "cheeky, cornered"},
    },
    5: {
        "char_1": {"wardrobe": "teal blouse, turmeric-yellow pavadai skirt, brown sandals",
                   "ornaments": "jasmine-tied braids, red bindi, gold studs, green bangles",
                   "attachments": "none",
                   "position": "on the flagstones below the brass bell, looking up",
                   "condition": "hopeful, determined"},
        "char_2": {"wardrobe": "white shirt, orange shorts, checked cloth, brown sandals",
                   "ornaments": "vibhuthi mark",
                   "attachments": "none",
                   "position": "below the bell beside Gurukkal",
                   "condition": "teary, relieved"},
        "char_4": {"wardrobe": "white dhoti, orange angavastram, brown sandals",
                   "ornaments": "three vibhuthi stripes, gold chain, grey moustache",
                   "attachments": "none",
                   "position": "below the bell, one hand on Muthu's shoulder",
                   "condition": "sheepish, sorry"},
        "char_5": {"wardrobe": "none (bare brown fur, bald pink crown)",
                   "ornaments": "the jasmine garland around his neck, the glowing truth jasmine behind his right ear",
                   "attachments": "a green coconut under his left arm",
                   "position": "hanging from the brass bell chain above them",
                   "condition": "caught out, cheeky"},
    },
    6: {
        "char_1": {"wardrobe": "teal blouse, turmeric-yellow pavadai skirt, brown sandals",
                   "ornaments": "jasmine-tied braids, red bindi, gold studs, green bangles",
                   "attachments": "none (the truth jasmine is back in the goddess's garland)",
                   "position": "at the temple doorway, hugging Muthu",
                   "condition": "relieved, happy"},
        "char_2": {"wardrobe": "white shirt, orange shorts, checked cloth, brown sandals",
                   "ornaments": "vibhuthi mark",
                   "attachments": "none (he tossed the fresh coconut to Mottai)",
                   "position": "at the temple doorway, hugging Ammu",
                   "condition": "happy, forgiving"},
        "char_3": {"wardrobe": "maroon saree with yellow border over a yellow blouse",
                   "ornaments": "round glasses, silver bun, red bindi, jasmine wrist, gold studs",
                   "attachments": "none",
                   "position": "beside the temple doorway, beaming at them",
                   "condition": "proud, warm"},
        "char_5": {"wardrobe": "none (bare brown fur, bald pink crown)",
                   "ornaments": "the empty jasmine garland around his neck",
                   "attachments": "a fresh green coconut in his right hand, half-eaten",
                   "position": "sitting on the brass bell chain, legs dangling",
                   "condition": "cheeky, content"},
    },
}


def build_clip(index: int) -> dict:
    present = PRESENT[index]
    refs = []
    for cid in present:
        path, defines = PIC[cid]
        refs.append({"label": "", "path": path, "role": "character_reference", "defines": defines})
    refs.append({"label": "", "path": "refs/temple_street.png", "role": "environment", "defines": "Subject 6"})
    anchor = None
    if index > 1:
        anchor = f"frames/clip_{index - 1:03d}_last.png"
        refs.append({"label": "", "path": anchor, "role": "first_frame", "defines": None})
    for n, ref in enumerate(refs, 1):
        ref["label"] = f"Picture {n}"

    frames = FRAMES[index]
    lines = LINES[index]
    dialogue = [{
        "speaker_id": spk,
        "character": CHAR[spk],
        "voice": VOICE[spk],
        "language": "Tamil",
        "line": text,
        "est_seconds": round(speech(text), 2),
    } for spk, text in lines]

    prompt = PROMPTS[index]
    for _, text in lines:
        quoted = f"<d>[Tamil] {text}</d>"
        assert quoted in prompt, f"clip {index}: line not quoted verbatim in prompt: {text}"
    for n in range(1, len(refs) + 1):
        assert f"<Picture {n}>" in prompt, f"clip {index}: <Picture {n}> is never cited"

    return {
        "index": index,
        "clip_id": f"clip_{index:03d}",
        "paragraph": index,
        "paragraph_text": PARAGRAPHS[index - 1],
        "duration_seconds": round(frames / 24, 2),
        "duration_frames": frames,
        "task_type": "reference generation" if index == 1 else "keyframe completion + reference generation",
        "inputs": {"first_frame": anchor, "reference_images": refs, "reference_audio": []},
        "characters_present": present,
        "prompt": prompt,
        "dialogue": dialogue,
        "end_state": END_STATE[index],
        "notes": NOTES[index],
    }


MOVIE = {
    "project": {
        "title": "பொய் சொல்லாத பூ",
        "aspect_ratio": "9:16",
        "resolution_mp": 0.9,
        "fps": 24,
        "frame_grid": "17n+5",
        "dialogue_language": "Tamil",
        "seed": SEED,
    },
    "master": {
        "style_prompt": (
            "Stylised 3D computer-animated family feature film in the style of Pixar: appealing rounded "
            "character designs, big expressive eyes, soft subsurface-scattered skin, richly detailed "
            "stylised textures, vivid saturated festival colours, brilliant high-key Panguni-morning sunlight "
            "under a clear deep-blue sky, a warm golden rim light on every character, glossy highlights, "
            "sparkling eye reflections, soft bloom and crisp contrast, with dynamic camera angles and fast, "
            "energetic comedy pacing. Never live action, never photorealistic, never dim, dull, flat, grey or "
            "washed out; no on-screen text, captions or subtitles."
        ),
        "soundscape_default": (
            "A bright Tamil temple festival morning: distant temple bells, sparrows, a cheerful festival "
            "crowd, nadaswaram music drifting from the temple, and jasmine garlands rustling."
        ),
        "music": (
            "A fast, playful Tamil festival comedy score on thavil and urumi drums, bright nadaswaram, "
            "jingling temple bells, pizzicato strings and woodblock hits."
        ),
        "negative_prompt": (
            "photorealistic, live action, real person, on-screen text, subtitles, captions, watermark, logo, "
            "extra limbs, distorted face, scary, horror, slow motion, dull, grey, washed out, dim, flat "
            "lighting, deformed monkey, human hands on a monkey"
        ),
    },
    "characters": [
        {
            "id": "char_1",
            "name": "Ammu",
            "label": "Subject 1",
            "speaker_id": "S1",
            "age": 8,
            "gender": "female",
            "reference_images": ["refs/ammu_face.png"],
            "prompt": (
                "<Subject 1> is Ammu, an 8-year-old Tamil girl, a stylised 3D animated character with a round "
                "face, big sparkling dark-brown eyes, warm brown skin, rosy cheeks, a small round red bindi, "
                "and black hair in two braids tied with strings of white jasmine. Voice: little-girl voice, "
                "bright, high-pitched, quick and cheeky."
            ),
        },
        {
            "id": "char_2",
            "name": "Muthu",
            "label": "Subject 2",
            "speaker_id": "S2",
            "age": 9,
            "gender": "male",
            "reference_images": ["refs/muthu_face.png"],
            "prompt": (
                "<Subject 2> is Muthu, a 9-year-old Tamil boy, a stylised 3D animated character with a round "
                "face, big warm brown eyes, short curly black hair, warm brown skin, and a small white "
                "vibhuthi mark on his forehead. Voice: boy voice, earnest, slightly squeaky and quick."
            ),
        },
        {
            "id": "char_3",
            "name": "Aachi",
            "label": "Subject 3",
            "speaker_id": "S3",
            "age": 65,
            "gender": "female",
            "reference_images": ["refs/aachi_face.png"],
            "prompt": (
                "<Subject 3> is Aachi, a 65-year-old Tamil flower seller, a stylised 3D animated character "
                "with a kind wrinkled face, warm brown eyes behind round gold-rimmed glasses, silver hair in a "
                "low bun, a small red bindi, and a maroon cotton saree with a yellow border over a yellow "
                "short-sleeved blouse; jasmine strands around her left wrist. Voice: elderly woman voice, "
                "warm, slightly husky and brisk."
            ),
        },
        {
            "id": "char_4",
            "name": "Gurukkal",
            "label": "Subject 4",
            "speaker_id": "S4",
            "age": 55,
            "gender": "male",
            "reference_images": ["refs/gurukkal_face.png"],
            "prompt": (
                "<Subject 4> is Gurukkal, a 55-year-old Tamil temple priest, a stylised 3D animated character "
                "with a round face, a bald head with a small grey tuft at the back, bushy grey eyebrows, warm "
                "brown skin, three horizontal white vibhuthi stripes on his forehead, a thick grey moustache "
                "and a round belly. Voice: adult man voice, deep, pompous and formal."
            ),
        },
        {
            "id": "char_5",
            "name": "Mottai",
            "label": "Subject 5",
            "speaker_id": "S5",
            "age": 4,
            "gender": "male",
            "reference_images": ["refs/mottai_monkey.png"],
            "prompt": (
                "<Subject 5> is Mottai, a 4-year-old bald temple monkey, a stylised 3D animated character: a "
                "lean bonnet macaque with a bald pink crown, a ring of short brown fur around his face, bright "
                "amber eyes, a long pink-brown tail, quick nimble fingers and a cheeky grin; he wears no "
                "clothes. Voice: cheeky monkey voice, squeaky, high-pitched and mischievous; he speaks only "
                "when the truth jasmine's magic forces the words out of him."
            ),
        },
    ],
    "plates": PLATES,
    "clips": [build_clip(i) for i in range(1, 7)],
}


def main() -> None:
    out = STORY / "movie.json"
    out.write_text(json.dumps(MOVIE, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    total = sum(c["duration_frames"] for c in MOVIE["clips"])
    print(f"wrote {out}")
    print(f"{len(MOVIE['clips'])} clips, {total} frames ({total / 24:.2f}s), "
          f"{sum(len(c['dialogue']) for c in MOVIE['clips'])} spoken lines")


if __name__ == "__main__":
    main()
