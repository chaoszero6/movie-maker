"""logo.py: the channel logo as a round, see-through badge for watermarking videos and thumbnails (user's request,
2026-12-05: put the channel logo on every video and image so a downloaded copy still shows where it came from).
Source: brand/haha_logo.jpg (800x800, the logo on a white square); the white corners are cut away with a circle."""
import os
from PIL import Image, ImageDraw

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "haha_logo.jpg")

def badge(size, opacity=0.85):
    """RGBA image size x size: the round logo with a thin white ring and a soft shadow, at the given opacity."""
    big = 4 * size
    logo = Image.open(SRC).convert("RGBA").resize((big, big), Image.LANCZOS)
    m = Image.new("L", (big, big), 0)
    ImageDraw.Draw(m).ellipse((int(big * 0.006), int(big * 0.006), big - int(big * 0.006), big - int(big * 0.006)), fill=255)
    logo.putalpha(m)
    logo = logo.resize((size, size), Image.LANCZOS)
    logo.putalpha(logo.getchannel("A").point(lambda v: int(v * opacity)))
    return logo
