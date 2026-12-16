"""360° panoramas made from a keyframe, and pictures taken from them at any angle.

A panorama is an equirectangular picture (width = 2 x height; x = longitude -180..180°, y = latitude 90..-90°).
The keyframe sits in it looking straight ahead (yaw 0, pitch 0) with a horizontal field of view `fov` (degrees):
`place()` puts it there and returns the mask of everything still to paint (Ideogram / Qwen inpaint does that),
`seam_mask()` + `roll()` repaint the left/right join, `view()` takes a perspective picture in any direction,
using the keyframe's own pixels where it can see them (sharper than the panorama).

Camera convention: x right, y up, z forward; yaw turns right, pitch tilts up.
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter


def hfov(width: int, height: int, long_fov: float) -> float:
    """Horizontal field of view of a picture whose longer side spans `long_fov` degrees."""
    if width >= height:
        return float(long_fov)
    t = math.tan(math.radians(long_fov) / 2) * width / height
    return math.degrees(2 * math.atan(t))


def _rot(yaw: float, pitch: float) -> np.ndarray:
    """Camera-to-world rotation: pitch about x (up is positive), then yaw about y (right is positive)."""
    y, p = math.radians(yaw), math.radians(pitch)
    rx = np.array([[1, 0, 0], [0, math.cos(p), math.sin(p)], [0, -math.sin(p), math.cos(p)]])
    ry = np.array([[math.cos(y), 0, math.sin(y)], [0, 1, 0], [-math.sin(y), 0, math.cos(y)]])
    return ry @ rx


def _rays(w: int, h: int, fov: float, yaw: float, pitch: float) -> np.ndarray:
    """World direction (h, w, 3) of every pixel of a perspective camera."""
    t = math.tan(math.radians(fov) / 2)
    xs = (2 * (np.arange(w) + 0.5) / w - 1) * t
    ys = -(2 * (np.arange(h) + 0.5) / h - 1) * t * h / w
    gx, gy = np.meshgrid(xs, ys)
    d = np.stack([gx, gy, np.ones_like(gx)], -1)
    d /= np.linalg.norm(d, axis=-1, keepdims=True)
    return d @ _rot(yaw, pitch).T


def _sample(img: np.ndarray, x: np.ndarray, y: np.ndarray, wrap: bool) -> np.ndarray:
    """Bilinear sample of img (H, W, C) at float pixel positions; x wraps around for a panorama."""
    H, W = img.shape[:2]
    x0 = np.floor(x).astype(np.int64)
    y0 = np.floor(y).astype(np.int64)
    fx, fy = (x - x0)[..., None], (y - y0)[..., None]
    if wrap:
        xa, xb = x0 % W, (x0 + 1) % W
    else:
        xa, xb = np.clip(x0, 0, W - 1), np.clip(x0 + 1, 0, W - 1)
    ya, yb = np.clip(y0, 0, H - 1), np.clip(y0 + 1, 0, H - 1)
    top = img[ya, xa] * (1 - fx) + img[ya, xb] * fx
    bot = img[yb, xa] * (1 - fx) + img[yb, xb] * fx
    return top * (1 - fy) + bot * fy


def _to_lonlat(d: np.ndarray, W: int, H: int) -> tuple[np.ndarray, np.ndarray]:
    lon = np.arctan2(d[..., 0], d[..., 2])
    lat = np.arcsin(np.clip(d[..., 1], -1, 1))
    return (lon / (2 * math.pi) + 0.5) * W - 0.5, (0.5 - lat / math.pi) * H - 0.5


def _project(d: np.ndarray, w: int, h: int, fov: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Pixel position in a forward-looking (yaw 0, pitch 0) perspective picture of world directions d, and whether
    the direction is inside it."""
    t = math.tan(math.radians(fov) / 2)
    z = d[..., 2]
    ok = z > 1e-6
    zs = np.where(ok, z, 1)
    u = (d[..., 0] / zs / t + 1) / 2 * w - 0.5
    v = (1 - d[..., 1] / zs / (t * h / w)) / 2 * h - 0.5
    ok &= (u >= -0.5) & (u <= w - 0.5) & (v >= -0.5) & (v <= h - 0.5)
    return u, v, ok


def _equirect_dirs(W: int, H: int) -> np.ndarray:
    lon = ((np.arange(W) + 0.5) / W - 0.5) * 2 * math.pi
    lat = (0.5 - (np.arange(H) + 0.5) / H) * math.pi
    glon, glat = np.meshgrid(lon, lat)
    return np.stack([np.cos(glat) * np.sin(glon), np.sin(glat), np.cos(glat) * np.cos(glon)], -1)


def place(picture: Path, fov: float, width: int, margin: int = 24) -> tuple[Image.Image, Image.Image]:
    """(canvas, mask): the picture placed in an empty `width` x `width/2` panorama, the rest mid-grey; the mask is
    white where the panorama is still to be painted (with `margin` px of the picture's edge, so the join is redrawn)."""
    W, H = int(width), int(width) // 2
    with Image.open(picture) as im:
        src = np.asarray(im.convert("RGB"), dtype=np.float32)
    h, w = src.shape[:2]
    u, v, ok = _project(_equirect_dirs(W, H), w, h, fov)
    canvas = np.full((H, W, 3), 128.0, np.float32)
    canvas[ok] = _sample(src, u[ok], v[ok], wrap=False)
    mask = Image.fromarray(np.where(ok, 0, 255).astype(np.uint8), "L")
    if margin:
        mask = mask.filter(ImageFilter.MaxFilter(2 * (margin // 2) + 1))
    return Image.fromarray(canvas.clip(0, 255).astype(np.uint8)), mask


def roll(img: Image.Image, frac: float = 0.5) -> Image.Image:
    """Turn the panorama around by `frac` of a full turn (the left/right join moves to the middle)."""
    a = np.asarray(img)
    return Image.fromarray(np.roll(a, int(round(a.shape[1] * frac)), axis=1))


def seam_mask(width: int, frac: float = 1 / 12) -> Image.Image:
    """A vertical band in the middle of a rolled panorama: the old left/right join, to be redrawn."""
    W, H = int(width), int(width) // 2
    m = np.zeros((H, W), np.uint8)
    half = int(W * frac / 2)
    m[:, W // 2 - half:W // 2 + half] = 255
    return Image.fromarray(m, "L")


def pole_mask(width: int, frac: float = 0.08) -> Image.Image:
    """The top and bottom rows (straight up and down), which equirectangular pictures often smear."""
    W, H = int(width), int(width) // 2
    m = np.zeros((H, W), np.uint8)
    n = int(H * frac)
    m[:n] = m[H - n:] = 255
    return Image.fromarray(m, "L")


def view(pano: Path, yaw: float, pitch: float, fov: float, size: tuple[int, int],
         keyframe: Path | None = None, keyframe_fov: float | None = None, feather: float = 0.1) -> Image.Image:
    """The perspective picture of `size` seen from the middle of the panorama looking at (yaw, pitch) with horizontal
    field of view `fov`. Where the keyframe (at yaw 0, pitch 0, `keyframe_fov`) can see, its own pixels are used,
    blended in over `feather` of its width so there is no visible edge."""
    w, h = size
    with Image.open(pano) as im:
        P = np.asarray(im.convert("RGB"), dtype=np.float32)
    d = _rays(w, h, fov, yaw, pitch)
    x, y = _to_lonlat(d, P.shape[1], P.shape[0])
    out = _sample(P, x, y, wrap=True)
    if keyframe is not None and keyframe_fov:
        with Image.open(keyframe) as im:
            K = np.asarray(im.convert("RGB"), dtype=np.float32)
        kh, kw = K.shape[:2]
        u, v, ok = _project(d, kw, kh, keyframe_fov)
        if ok.any():
            a = _kf_alpha(u, v, ok, kw, kh, feather)[..., None]
            ks = np.zeros_like(out)
            ks[ok] = _sample(K, u[ok], v[ok], wrap=False)
            out = out * (1 - a) + ks * a
    return Image.fromarray(out.clip(0, 255).astype(np.uint8))


def _kf_alpha(u, v, ok, kw: int, kh: int, feather: float) -> np.ndarray:
    edge = np.minimum.reduce([u + 0.5, kw - 0.5 - u, v + 0.5, kh - 0.5 - v]) / max(1.0, feather * kw)
    return np.where(ok, np.clip(edge, 0, 1), 0).astype(np.float32)


def keyframe_alpha(yaw: float, pitch: float, fov: float, size: tuple[int, int], keyframe_size: tuple[int, int],
                   keyframe_fov: float, feather: float = 0.1) -> np.ndarray:
    """How much of each pixel of the view (yaw, pitch, fov, size) is the keyframe's own picture (1) rather than the
    painted panorama (0), as view() blends them."""
    w, h = size
    kw, kh = keyframe_size
    u, v, ok = _project(_rays(w, h, fov, yaw, pitch), kw, kh, keyframe_fov)
    return _kf_alpha(u, v, ok, kw, kh, feather)


def fill_inputs(captured: Image.Image, alpha: np.ndarray, keep: float = 0.5, redo: float = 0.97
                ) -> tuple[Image.Image, Image.Image]:
    """For repainting a captured view around the keyframe in its own perspective: the picture with everything that
    is not the keyframe made plain grey, and the mask of what to paint (white), which also takes the keyframe's
    blended edge so the join is drawn again."""
    a = np.asarray(captured.convert("RGB"), dtype=np.float32)
    kept = (alpha >= keep)[..., None]
    src = np.where(kept, a, 128.0)
    mask = np.where(alpha < redo, 255, 0).astype(np.uint8)
    return Image.fromarray(src.astype(np.uint8)), Image.fromarray(mask, "L")


def view_scale(pano_width: int, fov: float, out_width: int) -> float:
    """How many panorama pixels one output pixel covers (< 1 = the capture is blurrier than the panorama allows,
    so a refine pass helps)."""
    return pano_width * fov / 360 / out_width
