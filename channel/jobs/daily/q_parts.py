# Shared wording for the queued films written on 2026-12-11 (16-25): shot sentences and the standard kit parts, so each
# film.py stays data. Uses common_q.say for every spoken line (lip-sync wording) and keeps the check_shot() phrases.
from common_q import say

FRONT = "seen from the front and facing the camera"
TQF = "in three-quarter front view, facing the camera"
ALONE = "no other character is in the frame"


class Shots:
    """bg: the blurred background sentence for close-ups in this film."""
    def __init__(self, bg):
        self.bg = bg

    def line(self, n, desc, role, action, voice, line, end=None, frame="a close-up", view=FRONT, others=None):
        """A speaking shot: <frame> of <desc>, <view>, <action>, background; alone, or others with closed mouths.
        desc: "<Subject n>, Name, the ..." ; role: "the little girl" (goes into the say() sentence)."""
        company = (others + ", their mouths closed and still for the whole line") if others else ALONE
        s = f"{frame} of {desc}, {view}, {action}, {self.bg}; {company}. " + say(n, role, voice, line)
        if end:
            s += " The shot ends on " + end + "."
        return s

    @staticmethod
    def act(text, end=None):
        s = text.rstrip(".") + ". Nobody speaks."
        if end:
            s += " The shot ends on " + end + "."
        return s


STD_SECONDARY = [("நீதிக் கதைகள்", "YouTube suggest (30 November)"), ("சிறுவர் நீதிக் கதைகள்", "YouTube suggest (30 November)"),
                 ("தமிழ் கதைகள்", "YouTube suggest (30 November)"), ("tamil moral story", "YouTube suggest (30 November)"),
                 ("funny cartoon tamil", "YouTube suggest (30 November)")]
STD_LONGTAIL = [("tamil moral story for kids", "my judgment"),
                ("குழந்தைகளுக்கான நீதிக் கதைகள்", "YouTube suggest (30 November)")]


def hashtags(*own):
    """At most 10, #hahakidstamil included, #shorts last (YouTube Description and Instagram caption both need it)."""
    tags = list(own) + ["#tamilkidsstory", "#tamilcartoon", "#நீதிக்கதைகள்", "#hahakidstamil", "#3danimation", "#shorts"]
    out = list(dict.fromkeys(tags))
    assert len(out) <= 10, out
    return out


def style(place):
    return ("Stylised 3D computer-animated family feature film: appealing rounded cartoon characters with big expressive "
            "eyes. Bright, rich and cinematic: " + place + ", warm golden rim light, glossy highlights, soft bloom, rich "
            "saturated colours, crisp contrast. Fast, rubbery cartoon slapstick pacing; every spoken line clear and "
            "lively. Never dim, dull, flat, grey or washed out; never live action or photorealistic; no on-screen text.")
