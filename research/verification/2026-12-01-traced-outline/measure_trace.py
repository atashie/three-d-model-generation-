"""outlines: trace, as built, measured on a real job (traced outline,
docs/plans/2026-12-01-traced-outline-and-hole.md, Task 8).

    uv run python research/verification/2026-12-01-traced-outline/measure_trace.py \\
        JOB OUT_DIR [EXTRACT] [--merge J,I ...] [--flat]

JOB is a job folder (jobs/NAME); it is only read. OUT_DIR must be outside the repository
and must not exist yet. --merge J,I adds the merge pair [J, I] to the settings (may be
repeated). If the plan is not ready, step 3 rebuilds the preview's map from labels.png
instead (verify_colors refuses such a plan) and --flat is skipped. The script:

1. copies JOB/select/ to OUT_DIR/select/;
2. runs tdmg.colors.make_colors into OUT_DIR/colors/ with outlines: trace,
   outline_color: [1], width 60 mm and extract EXTRACT (default 6); every other setting is
   the default (outline_width_mm 0.5);
3. rebuilds the traced fine map as tdmg flat --colors does: verify_colors (which gives the
   rebuild's trace maps), smooth_labels, model_region and traced_fine;
4. measures it at fine scale with the definitions of this folder's README (v2.py):
   - missing: reference line points at least 2 source px deep (distance to the nearest
     non-reference pixel, every such point as v2.py counts them, not only ridge points)
     with no traced line pixel within 1 source px;
   - bleed: traced line pixels more than e + 2 source px from a reference pixel, e being
     the trace block's grow_px;
   two references are used: "dark", the source's dark pixels (r + g + b < 300,
   g >= r - 5, inside the selection mask; nearest-upsampled to the fine grid), and
   "classified", the fine pixels inside S that the trace classifies as line (before
   growth), which is what v2.py measured against;
   - line pixels the cleanup changed: fine pixels inside S that hold the line after the
     growth and another label after the cleanup (v2.py counted the line pixels the
     opening did not keep, before the nearest-kept fill);
   each over three crops (centre +-170 source px, 30 px trimmed after processing, as
   v2.py) and over the whole of S;
5. writes crops (source | traced | traced with missing in magenta and bleed in blue
   against "dark") at (990,400), (1230,700) and (1064,1010), and a whole-bird view
   (source | traced), as PNGs in OUT_DIR;
6. with --flat, runs tdmg.colored_flat.make_colored_flat at 3.0 mm into OUT_DIR/flat/ in a
   child process under cProfile, and prints the cumulative time of its main steps and the
   child's peak memory.

It prints the times (colors stage, verify_colors, smooth_labels, traced_fine) and, if
psutil is installed, the process's peak working set (Windows) or maximum RSS.
"""

import cProfile
import json
import pstats
import shutil
import subprocess
import sys
import time
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
from scipy import ndimage

REPO = Path(__file__).resolve().parents[3]
CENTRES = [(990, 400), (1230, 700), (1064, 1010)]
HALF, TRIM = 170, 30          # crop half size and trimmed margin, source px (as v2.py)
WHOLE = ((1064, 1010), 990)   # the whole-bird view: centre and half size (README)
LINE_RGB = (20, 20, 20)       # the line's display color (as v2.py)
OUT_RGB = 150                 # display gray outside S (as v2.py)


def peak_mb() -> str:
    try:
        import psutil
    except ImportError:
        return "n/a"
    m = psutil.Process().memory_info()
    peak = getattr(m, "peak_wset", None)
    if peak is None:
        import resource
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
    return f"{peak / 2**20:.0f} MB"


def outside_repo(path: Path) -> Path:
    path = path.resolve()
    if path == REPO or REPO in path.parents:
        sys.exit(f"OUT_DIR must be outside the repository: {path}")
    if path.exists():
        sys.exit(f"OUT_DIR exists already: {path}")
    return path


def edt(a: np.ndarray) -> np.ndarray:
    return ndimage.distance_transform_edt(a)


def measure(line: np.ndarray, ref: np.ndarray, inside: np.ndarray, s: int, e_px: float):
    """missing, reference points (>= 2 source px deep), bleed, line pixels: on arrays of
    one window."""
    core = (edt(ref) >= 2 * s) & inside
    miss = core & (edt(~line) > 1 * s)
    bleed = line & (edt(~ref) > (e_px + 2) * s)
    return miss, core, bleed


def render(fine: np.ndarray, inside: np.ndarray, pal: np.ndarray, li: int) -> np.ndarray:
    lut = pal.copy()
    lut[li] = LINE_RGB
    out = lut[fine]
    out[~inside] = OUT_RGB
    return out


def flat_child(selection: str, colors: str, out: str) -> None:
    """make_colored_flat at 3.0 mm under cProfile: the main steps' cumulative times.

    out is checked here (outside_repo), so the guard holds whether the parent process or
    a direct "_flat" call gives it (Codex review 2026-12-01,
    research/reviews/2026-12-01-traced-outline-and-hole/, finding 3)."""
    dest = outside_repo(Path(out))
    from tdmg.colored_flat import make_colored_flat
    prof = cProfile.Profile()
    t = time.perf_counter()
    prof.enable()
    rec = make_colored_flat(selection, colors, dest, thickness_mm=3.0)
    prof.disable()
    total = time.perf_counter() - t
    stats = pstats.Stats(prof).stats
    steps = ["verify_colors", "read_flat_selection", "silhouette", "smooth_labels",
             "traced_fine", "trace_line", "color_regions", "color_cells", "ams_bodies",
             "ams_checks", "export_3mf_check", "write_multishell_3mf", "top_image",
             "write_outputs"]
    found = {}
    for (file, _, name), (_, _, _, cum, _) in stats.items():
        if name in steps and "tdmg" in file.replace("\\", "/"):
            found[name] = max(found.get(name, 0.0), cum)
    verdict = rec.get("verdict")
    if isinstance(verdict, dict):
        verdict = verdict.get("status")
    print(f"make_colored_flat: {total:.1f} s, peak {peak_mb()}, verdict {verdict}")
    for name in steps:
        if name in found:
            print(f"  {name}: {found[name]:.1f} s (cumulative, under cProfile)")


def main(argv: list[str]) -> None:
    if argv[:1] == ["_flat"]:
        flat_child(*argv[1:4])
        return
    flat = "--flat" in argv
    merge = []
    args = []
    it = iter(argv)
    for a in it:
        if a == "--merge":
            pair = next(it, None)
            if pair is None:
                sys.exit(f"--merge needs a pair J,I after it\n\n{__doc__}")
            merge.append([int(v) for v in pair.split(",")])
        elif a != "--flat":
            args.append(a)
    if len(args) not in (2, 3):
        sys.exit(__doc__)
    job = Path(args[0])
    out = outside_repo(Path(args[1]))
    extract = int(args[2]) if len(args) == 3 else 6

    from tdmg.color import OUTSIDE
    from tdmg.color_trace import grow_line, model_region, trace_maps, traced_fine
    from tdmg.colors import COLORS_PRINTER, LABELS_OUTSIDE, make_colors
    from tdmg.colors_verify import verify_colors
    from tdmg.profiles import load_printer
    from tdmg.rules import load_rules
    from tdmg.selection import read_selection
    from tdmg.smoothing import smooth_labels

    out.mkdir(parents=True)
    shutil.copytree(job / "select", out / "select")
    rules, printer = load_rules(), load_printer(COLORS_PRINTER)
    flags = {"outlines": "trace", "outline_color": [1], "extract": extract}
    if merge:
        flags["merge"] = merge
    print(f"job {job}, extract {extract}, flags {flags}, width 60 mm")

    t = time.perf_counter()
    rec = make_colors(out / "select", out / "colors", width_mm=60.0, flags=flags,
                      config_path=None, rules=rules, printer=printer)
    t_colors = time.perf_counter() - t
    print(f"colors stage (make_colors): {t_colors:.1f} s, peak {peak_mb()}")
    tr = rec["trace"]
    print("trace block:", json.dumps({k: tr[k] for k in (
        "line_index", "line_hex", "core", "appended", "traced_width_px", "width_percentile",
        "traced_width_mm", "width_mm", "grow_mm", "grow_px", "blur_px", "opening_px")}))
    print("palette:", [p["hex"] for p in rec["palette"]], "ready", rec["ready"],
          "mm_per_px", rec.get("mm_per_px"))

    mask = np.asarray(Image.open(out / "select" / "mask.png").convert("L")) > 127
    region, transform = model_region(mask, rec["width_mm"], rules,
                                     load_printer(rec["identity"]["printer"]))
    pal = np.array([p["rgb"] for p in rec["palette"]], np.uint8)
    s = int(rec["smoothing"]["supersample"])
    if rec["ready"]:
        # As tdmg flat --colors: verify_colors' rebuild gives the trace maps.
        t = time.perf_counter()
        plan = verify_colors(out / "colors", out / "select", rules=rules)
        t_verify = time.perf_counter() - t
        labels, sigma, cutout_rgb = plan.labels, plan.sigma_px, plan.cutout_rgb
        maps = plan.trace_maps
        print(f"verify_colors (with the trace maps): {t_verify:.1f} s")
    else:
        # verify_colors refuses a plan that is not ready; rebuild the preview's map
        # (regions.png) from labels.png as tdmg.colors does, making the maps here.
        print("the plan is not ready: measuring the preview's map (labels.png, "
              "smooth_labels, traced_fine with maps made here); no flat build")
        flat = False
        lab8 = np.asarray(Image.open(out / "colors" / "labels.png"))
        labels = np.where(lab8 == LABELS_OUTSIDE, OUTSIDE, lab8.astype(np.int32))
        sigma = float(rec["smoothing"]["sigma_px"])
        cutout_rgb = read_selection(out / "select", cutout=True).cutout_rgb
        t = time.perf_counter()
        maps = trace_maps(cutout_rgb, mask, s, pal, tr["blur_px"], region, transform)
        print(f"trace_maps: {time.perf_counter() - t:.1f} s")
    t = time.perf_counter()
    fine = smooth_labels(labels, sigma, s).fine
    t_smooth = time.perf_counter() - t
    t = time.perf_counter()
    traced = traced_fine(fine, s, tr, cutout_rgb=cutout_rgb, mask=mask,
                         region_mm=region, transform=transform, palette_rgb=pal,
                         maps=maps)
    t_trace = time.perf_counter() - t
    print(f"smooth_labels {t_smooth:.1f} s; traced_fine (maps given): {t_trace:.1f} s; "
          f"peak {peak_mb()}")
    print(f"Traced: drawn {traced.drawn_px}, grown {traced.grown_px}, cleaned "
          f"{traced.cleaned_px} fine px")

    li, e_px = tr["line_index"], tr["grow_px"]
    inside = maps.inside
    tf = traced.fine
    line = (tf == li) & inside
    drawn = (maps.classified == li) & inside
    pre = (np.asarray(fine) == li) | grow_line(drawn, e_px * s)
    changed = pre & inside & ~line
    del pre
    print("fine px per final color inside S after the trace:",
          {rec["palette"][i]["hex"]: int(n) for i, n in
           enumerate(np.bincount(tf[inside], minlength=len(pal)))})
    cut = cutout_rgb.astype(np.int32)
    dark_src = ((cut.sum(2) < 300) & (cut[..., 1] >= cut[..., 0] - 5) & mask)
    dark = np.repeat(np.repeat(dark_src, s, 0), s, 1)

    # The crops' left panel is the job's source image; without it, the cutout.
    import yaml
    src_file = None
    try:
        src_file = job / yaml.safe_load((job / "job.yaml").read_text())["source"]["file"]
    except (OSError, yaml.YAMLError, KeyError, TypeError) as e:
        print(f"note: the job's source image is not readable from job.yaml "
              f"({type(e).__name__}: {e}); the crops show the cutout instead")
    if src_file is not None and not src_file.exists():
        print(f"note: the job's source image {src_file} does not exist; the crops show the "
              "cutout instead")
        src_file = None
    src = (np.asarray(Image.open(src_file).convert("RGB")) if src_file is not None
           else cutout_rgb)

    rows = []
    for (cx, cy) in CENTRES:
        y0, y1, x0, x1 = (cy - HALF) * s, (cy + HALF) * s, (cx - HALF) * s, (cx + HALF) * s
        win = (slice(y0, y1), slice(x0, x1))
        trim = (slice(TRIM * s, -TRIM * s), slice(TRIM * s, -TRIM * s))
        res = {}
        for name, ref in (("dark", dark), ("classified", drawn)):
            miss, core, bleed = measure(line[win], ref[win], inside[win], s, e_px)
            res[name] = (miss[trim], core[trim], bleed[trim])
        ch = int(changed[win][trim].sum())
        rows.append(((cx, cy), {k: tuple(int(a.sum()) for a in v) for k, v in res.items()}, ch))
        print(f"crop ({cx},{cy}): " + "; ".join(
            f"{k}: missing {m} of {c}, bleed {b}" for k, (m, c, b) in rows[-1][1].items())
            + f"; line px changed by cleanup {ch}")
        a = src[cy - HALF + TRIM:cy + HALF - TRIM, cx - HALF + TRIM:cx + HALF - TRIM]
        a = cv2.resize(a, None, fx=s, fy=s, interpolation=cv2.INTER_CUBIC)
        b = render(tf[win][trim], inside[win][trim], pal, li)
        dbg = b.copy()
        miss, _, bleed = res["dark"]
        dbg[ndimage.binary_dilation(miss, iterations=3)] = (255, 0, 255)
        dbg[bleed] = (0, 160, 255)
        gap = np.full((a.shape[0], 8, 3), 255, np.uint8)
        Image.fromarray(np.hstack([a, gap, b, gap, dbg])).save(
            out / f"crop_{cx}_{cy}_extract{extract}.png")

    # The whole of S, on its bounding box plus a margin.
    rr, cc = np.flatnonzero(inside.any(1)), np.flatnonzero(inside.any(0))
    m = 4 * s
    box = (slice(max(rr[0] - m, 0), rr[-1] + m + 1), slice(max(cc[0] - m, 0), cc[-1] + m + 1))
    for name, ref in (("dark", dark), ("classified", drawn)):
        miss, core, bleed = measure(line[box], ref[box], inside[box], s, e_px)
        print(f"whole S, {name}: missing {int(miss.sum())} of {int(core.sum())}, bleed "
              f"{int(bleed.sum())}")
        del miss, core, bleed
    print(f"whole S: line px {int(line.sum())}, line px changed by cleanup "
          f"{int(changed.sum())}")

    (cx, cy), h = WHOLE
    a = src[cy - h:cy + h, cx - h:cx + h]
    win = (slice((cy - h) * s, (cy + h) * s), slice((cx - h) * s, (cx + h) * s))
    b = render(tf[win], inside[win], pal, li)
    size = (2 * h * 2, 2 * h * 2)     # 2 display px per source px
    a = cv2.resize(a, size, interpolation=cv2.INTER_CUBIC)
    b = cv2.resize(b, size, interpolation=cv2.INTER_AREA)
    gap = np.full((a.shape[0], 8, 3), 255, np.uint8)
    Image.fromarray(np.hstack([a, gap, b])).save(out / f"whole_extract{extract}.png")
    print(f"peak {peak_mb()}")

    if flat:
        del tf, line, drawn, changed, dark, traced, fine, maps
        try:
            subprocess.run([sys.executable, __file__, "_flat", str(out / "select"),
                            str(out / "colors"), str(out / "flat")], check=True)
        except subprocess.CalledProcessError as e:
            sys.exit(f"make_colored_flat failed ({e.returncode})")


if __name__ == "__main__":
    main(sys.argv[1:])
