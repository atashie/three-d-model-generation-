"""The outer edge (addendum "The outer edge (2026-12-02)" of README.md): for every
silhouette edge sample of F3.edge_coverage on the first multicolor layer face up and the
first two face down, which body owns the edge (T1, the line, when the sample is within
0.01 mm of T1's section, else the nearest section), the local width of that body's band
(2 x the largest inscribed disc touching the sample, on a 0.01 mm raster, searched within
1 mm), and whether the sample's gap is over the allowance. Prints and writes the share of
samples over the allowance per owner and width bin, and writes every sample over the
allowance under "_over" (point, gap, owner, width).

    uv run python research/verification/2026-12-01-traced-outline/edge_widths.py \
        COLORED_DIR SLICE_DIR OUT_JSON

COLORED_DIR: a tdmg flat --colors folder; SLICE_DIR: its tdmg slice folder (both faces,
the pinned OrcaSlicer 2.5.0 in artifacts/tools/orcaslicer-2.5.0). Copied from the
investigation's scratch script widths2.py (2026-12-02); only this docstring and REPO
changed. The bins, the 0.01 mm raster and the 1 mm search are measuring choices, not
thresholds.
"""
import json
import sys
from pathlib import Path

import numpy as np
import shapely
from PIL import Image, ImageDraw
from scipy.ndimage import distance_transform_edt, maximum_filter

from tdmg.color_gcode import PLACEMENT_ANGLE, _mesh, layer_sets, read_multicolor, sorted_segments
from tdmg.color_slicing import ams_shells, read_colored
from tdmg.orca_input import turn_over
from tdmg.printed import Alignment, edge_gaps, footprint, model_section
from tdmg.slicing import prepare

REPO = Path(__file__).resolve().parents[3]
colored_dir, slice_dir, out_json = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
ctx = prepare(REPO / "artifacts/tools/orcaslicer-2.5.0", None, False, None, portability=False)
record, raw, files = read_colored(colored_dir)
shells_up = ams_shells(record, files)
PX = 0.01


def raster(geom, x0, y0, nx, ny):
    img = Image.new("L", (nx, ny), 0)
    d = ImageDraw.Draw(img)

    def tr(c):
        return [((cx - x0) / PX, (cy - y0) / PX) for cx, cy in c]
    for part in getattr(geom, "geoms", [geom]):
        if part.geom_type != "Polygon" or part.is_empty:
            continue
        d.polygon(tr(part.exterior.coords), fill=255)
        for r in part.interiors:
            d.polygon(tr(r.coords), fill=0)
    return np.asarray(img) > 0


def band_width(mask, pts, x0, y0):
    """2 x the largest distance-transform value among pixels q with |q - p| <= dt(q) + 1.5
    px (the largest inscribed disc touching p), searched within 1 mm."""
    dt = distance_transform_edt(mask)
    out = np.zeros(len(pts))
    R = int(1.0 / PX)
    ny, nx = mask.shape
    for i, (x, y) in enumerate(pts):
        cx, cy = (x - x0) / PX, (y - y0) / PX
        ix, iy = int(round(cx)), int(round(cy))
        xa, xb, ya, yb = max(ix - R, 0), min(ix + R + 1, nx), max(iy - R, 0), min(iy + R + 1, ny)
        w = dt[ya:yb, xa:xb]
        yy, xx = np.mgrid[ya:yb, xa:xb]
        dist = np.hypot(xx - cx, yy - cy)
        ok = (w > 0) & (dist <= w + 1.5)
        out[i] = 2 * w[ok].max() * PX if ok.any() else 0.0
    return out


res = {}
for face in ("up", "down"):
    shells = shells_up if face == "up" else turn_over(shells_up)
    folder = slice_dir / ("face-up" if face == "up" else "face-down")
    gp = folder / "plate_1.gcode"
    if not gp.exists():
        gp = folder / "plate_1.gcode.failed"
    mc = read_multicolor(gp.read_text("utf-8"), ctx.plate, ctx.flow)
    sets = layer_sets(mc.layers, shells)
    n = len(shells)
    meshes = [_mesh(s) for s in shells]
    allv = np.concatenate([np.asarray(m.vertices) for m in meshes])
    lo, hi = allv.min(axis=0), allv.max(axis=0)
    centre = (float(lo[0] + hi[0]) / 2, float(lo[1] + hi[1]) / 2)
    al = Alignment(PLACEMENT_ANGLE, centre, ctx.plate.centre)
    skin = [k for k in range(len(mc.layers)) if len(sets[k]) > 1][:2] if face == "down" else [k for k in range(len(mc.layers)) if len(sets[k]) > 1][:1]
    fres = {}
    for k in skin:
        lay = mc.layers[k]
        allowance = ctx.tolerance + ctx.elephant if k == 0 else ctx.tolerance
        secs = [model_section(meshes[t], lay.mid_z) if t in sets[k] else shapely.Polygon()
                for t in range(n)]
        sil = shapely.union_all([g for g in secs if not g.is_empty])
        printed = footprint([s for segs in mc.model[k].values() for s in sorted_segments(segs)])
        mp, bp, d = edge_gaps(sil, printed, al)
        P = shapely.points(mp)
        dist = np.stack([shapely.distance(P, g) if not g.is_empty else np.full(len(mp), 1e9)
                         for g in secs], axis=1)
        owner = np.where(dist[:, 1] < 0.01, 1, dist.argmin(axis=1))
        x0, y0 = lo[0] - 1, lo[1] - 1
        nx, ny = int((hi[0] - lo[0] + 2) / PX), int((hi[1] - lo[1] + 2) / PX)
        widths = np.zeros(len(mp))
        for t in range(n):
            sel = owner == t
            if sel.any() and not secs[t].is_empty:
                widths[sel] = band_width(raster(secs[t], x0, y0, nx, ny), mp[sel], x0, y0)
        bad = d > allowance
        # Every sample over the allowance: model mm (as F3 reports them), gap, owner, width.
        over_list = [{"x": float(mp[i][0]), "y": float(mp[i][1]), "gap": float(d[i]),
                      "owner": int(owner[i]), "width": float(widths[i])}
                     for i in range(len(d)) if bad[i]]
        fres.setdefault("_over", {})[f"z{lay.z:g}"] = over_list
        bins = [0, 0.3, 0.4, 0.45, 0.5, 0.55, 0.6, 0.65, 0.7, 0.8, 0.9, 1.0, 1.5, 99]
        table = {}
        for t in range(n):
            sel = owner == t
            if not sel.any():
                continue
            rows = []
            for a, b in zip(bins[:-1], bins[1:]):
                m = sel & (widths >= a) & (widths < b)
                if m.any():
                    rows.append({"w": f"{a}-{b}", "n": int(m.sum()),
                                 "over_share": round(float(bad[m].mean()), 3)})
            table[f"T{t}"] = {"samples": int(sel.sum()), "over": int((sel & bad).sum()),
                              "by_width": rows}
        fres[f"z{lay.z:g}"] = {"allowance": allowance, "samples": int(len(d)),
                               "over": int(bad.sum()), "by_owner": table,
                               "min_dist_owner_mm_p99": float(np.percentile(dist.min(axis=1), 99))}
        print(face, lay.z, json.dumps(fres[f"z{lay.z:g}"]), flush=True)
    res[face] = fres
out_json.write_text(json.dumps(res, indent=1))
