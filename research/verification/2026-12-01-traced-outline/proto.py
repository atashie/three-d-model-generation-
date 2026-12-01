"""Prototype: smooth lines from the source itself.
Upsample the source crop (bicubic), give each pixel the nearest of five reference colors
(ink, red, white, yellow, background) in Lab, then optionally widen the ink to a minimum
width. Compare: source | today's plan | prototype."""
import sys, json
import numpy as np, cv2
from PIL import Image, ImageDraw
job, out, widen_px = sys.argv[1], sys.argv[2], float(sys.argv[3])
centres = [tuple(map(int, c.split(","))) for c in sys.argv[4:]]
src = np.array(Image.open(f"{job}/source/Gemini_Generated_Image_60zepo60zepo60ze.jpg").convert("RGB"))
L = np.array(Image.open(f"{job}/colors/labels.png"))
d = json.load(open(f"{job}/colors/colors.json"))
OI = [p["index"] for p in d["palette"] if p["hex"] == d["outline"]["core_hex"]][0]
rgb = np.full(L.shape + (3,), 150, np.uint8)
for p in d["palette"]:
    rgb[L == p["index"]] = p["rgb"]
rgb[L == OI] = (20, 20, 20)
refs = {"ink": (48, 76, 65), "red": (223, 38, 42), "white": (252, 253, 253),
        "yellow": (250, 221, 31), "bg": (59, 48, 44)}
show = {"ink": (20, 20, 20), "red": (223, 38, 42), "white": (252, 253, 253),
        "yellow": (250, 221, 31), "bg": (150, 150, 150)}
names = list(refs)
ref_lab = cv2.cvtColor(np.array([list(refs.values())], np.uint8), cv2.COLOR_RGB2LAB)[0].astype(np.float32)
h, z = 160, 3
rows = []
for cx, cy in centres:
    crop = src[cy - h:cy + h, cx - h:cx + h]
    up = cv2.resize(crop, (2 * h * z, 2 * h * z), interpolation=cv2.INTER_CUBIC)
    lab = cv2.cvtColor(up, cv2.COLOR_RGB2LAB).astype(np.float32)
    dist = ((lab[:, :, None, :] - ref_lab[None, None]) ** 2).sum(-1)
    k = dist.argmin(-1)
    if widen_px > 0:
        ink = (k == 0).astype(np.uint8)
        r = int(round(widen_px * z))
        ink = cv2.dilate(ink, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)))
        # widen only into the drawing, not into the background
        k = np.where((ink > 0) & (k != 4), 0, k)
    proto = np.zeros(up.shape, np.uint8)
    for i, n in enumerate(names):
        proto[k == i] = show[n]
    a = Image.fromarray(cv2.resize(crop, up.shape[1::-1], interpolation=cv2.INTER_NEAREST))
    b = Image.fromarray(cv2.resize(rgb[cy - h:cy + h, cx - h:cx + h], up.shape[1::-1], interpolation=cv2.INTER_NEAREST))
    c = Image.fromarray(proto)
    row = Image.new("RGB", (a.width * 3 + 20, a.height), "white")
    for j, im in enumerate((a, b, c)):
        row.paste(im, (j * (a.width + 10), 0))
    ImageDraw.Draw(row).text((5, 5), "source | today's plan | prototype", fill=(0, 0, 0))
    rows.append(row)
sheet = Image.new("RGB", (rows[0].width, sum(r.height + 10 for r in rows)), "white")
y = 0
for r in rows:
    sheet.paste(r, (0, y)); y += r.height + 10
sheet.save(out)
