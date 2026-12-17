"""Cut icons / header art out of the reference rashifal photo (assets/reference.png)."""
import pathlib

import numpy as np
from PIL import Image, ImageFilter

COLS = [(15, 377), (386, 745), (752, 1110)]
ROWS = [(258, 450), (458, 628), (635, 818), (825, 995)]


def _fill_holes(mask):
    try:
        from scipy.ndimage import binary_fill_holes
        return binary_fill_holes(mask)
    except Exception:
        return mask


def gold_cutout(img, box, thr=35, gmin=0):
    """Keep only gold pixels (R much bigger than B), drop blue card background and white text."""
    c = img.crop(box).convert("RGB")
    a = np.asarray(c).astype(int)
    g = a[..., 0] - a[..., 2]
    mask = (g > thr) & (a[..., 1] > gmin)
    mask = _fill_holes(mask)
    alpha = Image.fromarray((mask * 255).astype("uint8")).filter(ImageFilter.GaussianBlur(0.8))
    out = c.convert("RGBA")
    out.putalpha(alpha)
    return out


def feather(img, box, left=0, right=0, top=0, bottom=0):
    c = img.crop(box).convert("RGBA")
    w, h = c.size
    xs = np.ones(w)
    ys = np.ones(h)
    for i in range(left):
        xs[i] = i / left
    for i in range(right):
        xs[w - 1 - i] = i / right
    for i in range(top):
        ys[i] = i / top
    for i in range(bottom):
        ys[h - 1 - i] = i / bottom
    c.putalpha(Image.fromarray((np.outer(ys, xs) * 255).astype("uint8")))
    return c


def build_assets(ref_path, out_dir):
    out = pathlib.Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    im = Image.open(ref_path).convert("RGB")
    paths = {}
    n = 0
    for (y0, y1) in ROWS:
        for (x0, _x1) in COLS:
            n += 1
            gold_cutout(im, (x0 + 11, y0 + 10, x0 + 142, y1 - 48)).save(out / f"z{n}.png")
    wheel = feather(im, (0, 0, 268, 262), right=40, bottom=25)
    wa = np.asarray(wheel).copy()
    wa[188:, 212:, 3] = 0  # date pill overlaps here
    Image.fromarray(wa).save(out / "wheel.png")
    feather(im, (962, 0, 1122, 250), left=30, bottom=25).save(out / "temple.png")
    feather(im, (24, 1022, 128, 1146), left=14, right=14, top=14, bottom=14).save(out / "lamp.png")
    gold_cutout(im, (25, 1200, 95, 1266)).save(out / "clock.png")
    gold_cutout(im, (845, 1196, 915, 1272)).save(out / "sun.png")
    gold_cutout(im, (382, 1200, 430, 1252), thr=60).save(out / "warn.png")
    for p in out.glob("*.png"):
        paths[p.stem] = p
    return paths


if __name__ == "__main__":
    import sys
    build_assets(sys.argv[1], sys.argv[2])
