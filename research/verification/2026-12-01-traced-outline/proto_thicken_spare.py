"""Prototype for 'thicken instead of remove': quantize to the 4 colors of the
extract=4/outline_color=none run, thicken the thin parts of the line color to W along
their centre line (tdmg.color_outline.stroke_band), then emulate cleanup (each color's
own opening at the printable width; removed pixels take the nearest kept color).
Writes a tile sheet: source | cleanup today (no thickening) | thickened, at given centres,
and prints how many line-color pixels cleanup removes in each case."""
import sys
import numpy as np, cv2
from PIL import Image, ImageDraw
from scipy import ndimage
from tdmg.color import open_mask
from tdmg.color_outline import stroke_band

job, out, W_mm = sys.argv[1], sys.argv[2], float(sys.argv[3])
centres = [tuple(map(int, c.split(","))) for c in sys.argv[4:]]
MM_PER_PX = 0.03926701570680628          # colors.json mm_per_px at 60 mm
MIN_W_PX = 0.4 / MM_PER_PX               # flat.sliver.opening_width
pal = np.array([(0xdb, 0x29, 0x2c), (0x39, 0x4a, 0x3f), (0xfc, 0xfd, 0xfd), (0xfa, 0xdd, 0x1f)], np.uint8)
INK = 1
src = np.array(Image.open(f"{job}/source/Gemini_Generated_Image_60zepo60zepo60ze.jpg").convert("RGB"))
mask = np.array(Image.open(f"{job}/select/mask.png").convert("L")) > 127
lab = cv2.cvtColor(src, cv2.COLOR_RGB2LAB).astype(np.float32)
plab = cv2.cvtColor(pal[None], cv2.COLOR_RGB2LAB)[0].astype(np.float32)
lbl = ((lab[:, :, None] - plab[None, None]) ** 2).sum(-1).argmin(-1)
lbl[~mask] = 255

def cleanup(l):
    kept = np.zeros(l.shape, bool)
    for c in range(4):
        kept |= open_mask(l == c, MIN_W_PX)
    kept &= mask
    _, (iy, ix) = ndimage.distance_transform_edt(~kept, return_indices=True)
    new = l[iy, ix]; new[~mask] = 255
    return new, int(((l == INK) & ~kept).sum())

today, lost0 = cleanup(lbl)
ink = lbl == INK
thin = ink & ~open_mask(ink, MIN_W_PX)
band = stroke_band(thin, mask, W_mm / MM_PER_PX)
thick = lbl.copy(); thick[(ink | band) & mask] = INK
# Lines grow only into space a neighbour can spare: where thickening took pixels from a
# color region that cleanup kept before but would now remove, those pixels are given back.
taken = (thick == INK) & (lbl != INK) & mask
for _ in range(3):
    changed = False
    for c in (0, 2, 3):
        lost_c = (today == c) & ~open_mask(thick == c, MIN_W_PX)
        if not lost_c.any():
            continue
        near = ndimage.binary_dilation(lost_c, iterations=int(np.ceil(W_mm / MM_PER_PX)))
        give = taken & (lbl == c) & near & (thick == INK)
        if give.any():
            thick[give] = c; changed = True
    if not changed:
        break
# stroke_band also draws W along the outer edge; the drawing has its line there too
after, lost1 = cleanup(thick)
print(f"line px {int(ink.sum())}; thin line px {int(thin.sum())}")
print(f"line px removed by cleanup: today {lost0}, thickened to {W_mm} mm: {lost1}")
print(f"line px after: today {int((today==INK).sum())}, thickened {int((after==INK).sum())}")
show = np.vstack([pal, [[150, 150, 150]]]).astype(np.uint8)
def rgb(l):
    o = np.full(l.shape + (3,), 150, np.uint8)
    for c in range(4): o[l == c] = pal[c] if c != INK else (20, 20, 20)
    return o
A, B = rgb(today), rgb(after)
h, z = 160, 3
rows = []
for cx, cy in centres:
    tiles = [src[cy-h:cy+h, cx-h:cx+h], A[cy-h:cy+h, cx-h:cx+h], B[cy-h:cy+h, cx-h:cx+h]]
    tiles = [cv2.resize(t, (2*h*z, 2*h*z), interpolation=cv2.INTER_NEAREST) for t in tiles]
    row = np.full((2*h*z, 3*2*h*z + 20, 3), 255, np.uint8)
    for j, t in enumerate(tiles): row[:, j*(2*h*z+10):j*(2*h*z+10)+2*h*z] = t
    rows.append(row)
sheet = Image.fromarray(np.vstack([np.vstack([r, np.full((10, r.shape[1], 3), 255, np.uint8)]) for r in rows]))
ImageDraw.Draw(sheet).text((5, 5), "source | cleanup, no thickening | thickened", fill=(255, 255, 255))
sheet.save(out)
