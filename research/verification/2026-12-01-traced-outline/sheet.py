"""Side-by-side crops: source | planned colors, at given centres."""
import sys, json
import numpy as np
from PIL import Image, ImageDraw
job, out = sys.argv[1], sys.argv[2]
centres = [tuple(map(int, c.split(","))) for c in sys.argv[3:]]
src = Image.open(f"{job}/source/Gemini_Generated_Image_60zepo60zepo60ze.jpg").convert("RGB")
L = np.array(Image.open(f"{job}/colors/labels.png"))
pal = json.load(open(f"{job}/colors/colors.json"))["palette"]
rgb = np.full(L.shape + (3,), 150, np.uint8)
for p in pal:
    rgb[L == p["index"]] = p["rgb"]
OI=[p["index"] for p in json.load(open(f"{job}/colors/colors.json"))["palette"] if p["hex"]==json.load(open(f"{job}/colors/colors.json"))["outline"]["core_hex"]][0]; rgb[L == OI] = (20, 20, 20)
plan = Image.fromarray(rgb)
h = 160; z = 3
rows = []
for cx, cy in centres:
    box = (cx - h, cy - h, cx + h, cy + h)
    a = src.crop(box).resize((2 * h * z // 2, 2 * h * z // 2), Image.NEAREST)
    b = plan.crop(box).resize(a.size, Image.NEAREST)
    row = Image.new("RGB", (a.width * 2 + 10, a.height), "white")
    row.paste(a, (0, 0)); row.paste(b, (a.width + 10, 0))
    ImageDraw.Draw(row).text((5, 5), f"source  |  plan   at ({cx},{cy})", fill=(0, 0, 0))
    rows.append(row)
sheet = Image.new("RGB", (rows[0].width, sum(r.height + 10 for r in rows)), "white")
y = 0
for r in rows:
    sheet.paste(r, (0, y)); y += r.height + 10
sheet.save(out)
