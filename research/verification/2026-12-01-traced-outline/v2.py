"""Iteration v2: work on a fine grid (supersample SS), classify each fine pixel to the
nearest of the 4 colors after a bicubic upsample (smooth, sub-pixel borders where drawn),
thicken the line color uniformly by e = (W - drawn)/2 with a disc (smooth, centred, no
ridge spurs or end blobs), then cleanup (each color's opening at the printable width,
removed pixels to the nearest kept color). Evaluates and renders crops.
usage: v2.py JOB OUT W_MM E_PX(source px, or auto) SIGMA cx,cy ..."""
import sys
import time

import cv2
import numpy as np
from PIL import Image
from scipy import ndimage

from tdmg.color import open_mask

job, out, W_mm, E, SIG = sys.argv[1], sys.argv[2], float(sys.argv[3]), sys.argv[4], float(sys.argv[5])
centres = [tuple(map(int, c.split(","))) for c in sys.argv[6:]]
import os; SS = int(os.environ.get("SS", "4"))
MM = 0.03926701570680628                 # mm per source px at 60 mm (colors.json)
OPEN_PX = 0.4 / MM * SS                  # cleanup opening width (flat.sliver.opening_width), fine px
pal = np.array([(0xdb, 0x29, 0x2c), (0x39, 0x4a, 0x3f), (0xfc, 0xfd, 0xfd), (0xfa, 0xdd, 0x1f)], np.uint8)
INK = 1
src_full = np.array(Image.open(f"{job}/source/Gemini_Generated_Image_60zepo60zepo60ze.jpg").convert("RGB"))
mask_full = np.array(Image.open(f"{job}/select/mask.png").convert("L")) > 127
plab = cv2.cvtColor(pal[None], cv2.COLOR_RGB2LAB)[0].astype(np.float32)
DRAWN_PX = 10.0                          # measured median drawn line width, source px
e_src = max(0.0, (W_mm / MM - DRAWN_PX) / 2) if E == "auto" else float(E)
e = e_src * SS
H = int(os.environ.get("H", "170"))  # crop half size, source px
M = 30                                   # margin trimmed after processing, source px


def classify(src):
    if SIG > 0:
        src = cv2.GaussianBlur(src, (0, 0), SIG)
    up = cv2.resize(src, None, fx=SS, fy=SS, interpolation=cv2.INTER_CUBIC)
    lab = cv2.cvtColor(up, cv2.COLOR_RGB2LAB).astype(np.float32)
    return np.argmin(((lab[:, :, None] - plab[None, None]) ** 2).sum(-1), -1).astype(np.uint8)


def fine_mask(m):
    m = cv2.resize(m.astype(np.float32), None, fx=SS, fy=SS, interpolation=cv2.INTER_LINEAR)
    return cv2.GaussianBlur(m, (0, 0), 2.5 * SS / 2) > 0.5


def cleanup(lbl, m):
    kept = np.zeros(lbl.shape, bool)
    for c in range(4):
        kept |= open_mask(lbl == c, OPEN_PX)
    kept &= m
    _, (iy, ix) = ndimage.distance_transform_edt(~kept, return_indices=True)
    fin = lbl[iy, ix]
    fin[~m] = 255
    return fin, kept


def process(cx, cy):
    y0, y1, x0, x1 = cy - H, cy + H, cx - H, cx + H
    m = fine_mask(mask_full[y0:y1, x0:x1])
    lbl = classify(src_full[y0:y1, x0:x1])
    lbl[~m] = 255
    drawn = lbl == INK
    thick = lbl.copy()
    if e > 0:
        d = ndimage.distance_transform_edt(~drawn)
        thick[(d <= e) & m] = INK
    fin, kept = cleanup(thick, m)
    sl = (slice(M * SS, -M * SS), slice(M * SS, -M * SS))
    return src_full[y0:y1, x0:x1][M:-M, M:-M], drawn[sl], fin[sl], (thick[sl] == INK) & ~kept[sl]


def rgb(lbl):
    o = np.full(lbl.shape + (3,), 150, np.uint8)
    for c in range(4):
        o[lbl == c] = pal[c] if c != INK else (20, 20, 20)
    return o


rows, tot = [], {"miss": 0, "core": 0, "bleed": 0, "ink": 0, "lost_ink": 0}
for cx, cy in centres:
    t = time.time()
    s, drawn, fin, lost = process(cx, cy)
    ink = fin == INK
    core = ndimage.distance_transform_edt(drawn) >= 2 * SS
    miss = core & (ndimage.distance_transform_edt(~ink) > 1 * SS)
    bleed = ink & (ndimage.distance_transform_edt(~drawn) > e + 2 * SS)
    for k, v in (("miss", miss.sum()), ("core", core.sum()), ("bleed", bleed.sum()),
                 ("ink", ink.sum()), ("lost_ink", lost.sum())):
        tot[k] += int(v)
    a = cv2.resize(s, fin.shape[::-1], interpolation=cv2.INTER_CUBIC)
    b = rgb(fin)
    dbg = b.copy()
    dbg[ndimage.binary_dilation(miss, iterations=3)] = (255, 0, 255)
    dbg[bleed] = (0, 160, 255)
    gap = np.full((a.shape[0], 8, 3), 255, np.uint8)
    rows.append(np.hstack([a, gap, b, gap, dbg]))
    print(f"crop ({cx},{cy}) {time.time() - t:.1f}s miss {int(miss.sum())}/{int(core.sum())} "
          f"bleed {int(bleed.sum())} lost_ink {int(lost.sum())}", flush=True)
print(f"W {W_mm} mm, e {e_src:.2f} src px, sigma {SIG}: TOTAL", tot)
sheet = np.vstack([np.vstack([r, np.full((8, r.shape[1], 3), 255, np.uint8)]) for r in rows])
f = int(os.environ.get("OUTW", "1800")) / sheet.shape[1]
Image.fromarray(cv2.resize(sheet, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)).save(out)
