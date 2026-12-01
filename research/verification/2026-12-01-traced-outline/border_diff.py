"""Compare the source's drawn outline with the planned outline band (label 1)."""
import sys
import numpy as np
from PIL import Image
from scipy import ndimage


job, out = sys.argv[1], sys.argv[2]
src = np.array(Image.open(f"{job}/source/Gemini_Generated_Image_60zepo60zepo60ze.jpg").convert("RGB")).astype(int)
m = np.array(Image.open(f"{job}/select/mask.png").convert("L")) > 127
L = np.array(Image.open(f"{job}/colors/labels.png"))
r, g, b = src[..., 0], src[..., 1], src[..., 2]
dark = (r + g + b < 300) & (g >= r - 5)          # dark green / dark ink
src_line = ndimage.binary_opening(dark & m, iterations=1) | (dark & m & ~(m ^ ndimage.binary_erosion(m, iterations=3)))
src_line = dark & m
import json as _j; _d0=_j.load(open(f"{job}/colors/colors.json")); OI=[p["index"] for p in _d0["palette"] if p["hex"]==_d0["outline"]["core_hex"]][0]; band = L == OI
# outer edge counts as a source border too (the drawing has an outline there)
d_to_band = ndimage.distance_transform_edt(~band)
d_to_src = ndimage.distance_transform_edt(~src_line)
_d = ndimage.distance_transform_edt(src_line); skel = src_line & (_d >= ndimage.maximum_filter(_d, 3)) & (_d >= 2)
missing = skel & (d_to_band > 4)
bleed = band & (d_to_src > 4)
print("source line px", src_line.sum(), "band px", band.sum())
print("source centre-line px", skel.sum(), "of them with no band within 4 px:", missing.sum(),
      f"({100*missing.sum()/skel.sum():.1f}%)")
print("band px more than 4 px from any source line:", bleed.sum(), f"({100*bleed.sum()/band.sum():.1f}%)")
lab, n = ndimage.label(ndimage.binary_dilation(missing, iterations=3))
sz = ndimage.sum(missing, lab, range(1, n + 1))
big = np.argsort(sz)[::-1][:8]
for i in big:
    ys, xs = np.nonzero(lab == i + 1)
    print("missing run", int(sz[i]), "px near", int(xs.mean()), int(ys.mean()))
lab2, n2 = ndimage.label(bleed)
sz2 = ndimage.sum(bleed, lab2, range(1, n2 + 1))
for i in np.argsort(sz2)[::-1][:8]:
    ys, xs = np.nonzero(lab2 == i + 1)
    print("bleed blob", int(sz2[i]), "px near", int(xs.mean()), int(ys.mean()))
# overlay: source grey, band dark, missing red, bleed blue
vis = np.full(src.shape, 255, np.uint8)
vis[m] = 225
vis[band] = (60, 60, 60)
vis[ndimage.binary_dilation(missing, iterations=2)] = (230, 0, 0)
vis[bleed] = (0, 90, 255)
Image.fromarray(vis).save(out)
