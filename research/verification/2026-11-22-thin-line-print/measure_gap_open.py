"""thin_lines gap on the roadie-thanksgiving job (docs/plans/2026-11-23-gap-lines.md, Task 4;
README, "Addendum, 2026-11-24").

Reads jobs/roadie-thanksgiving/ (select/, job.yaml) only, copying select/ into a scratch
folder outside the repository, then remakes the plan there with thin_lines gap and the
job's other colors settings, runs tdmg flat --colors and tdmg slice (both faces) with the
pinned slicers, and prints one table row per face. The plan's regions.png and the build's
top.png are left in OUT_DIR/colors/ and OUT_DIR/colored_flat/ for review.

    uv run python research/verification/2026-11-22-thin-line-print/measure_gap_open.py \\
        WIDTH OUT_DIR

WIDTH: "default" leaves gap_width_mm to its rule (color.lines.gap_width); a number in mm
sets it. OUT_DIR must be outside the repository and must not exist yet; it is created,
and nothing is deleted. The slicers: artifacts/tools/orcaslicer-2.5.0 and
artifacts/tools/prusaslicer-2.9.7. A sibling of measure_line_coverage.py, which the
README's addendum of 2026-11-23 cites and which is kept as it is.
"""

import shutil
import sys
import tempfile
from pathlib import Path

import yaml

from tdmg.color_slicing import make_color_slice
from tdmg.colored_flat import make_colored_flat
from tdmg.colors import COLORS_PRINTER, make_colors
from tdmg.job_runner import COLOR_FLAG_KEYS, COLORS_CONFIG_NAME, colors_config
from tdmg.profiles import load_printer
from tdmg.rules import load_rules

REPO = Path(__file__).resolve().parents[3]
JOB = REPO / "jobs" / "roadie-thanksgiving"
ORCA = REPO / "artifacts" / "tools" / "orcaslicer-2.5.0"
PRUSA = REPO / "artifacts" / "tools" / "prusaslicer-2.9.7"


def _status(face: dict, check_id: str) -> dict:
    return next(c for c in face["checks"] if c["id"] == check_id)


def main(width: str, out: Path) -> None:
    out = out.resolve()
    if out == REPO or REPO in out.parents or out in REPO.parents:
        raise SystemExit(f"OUT_DIR must be outside the repository: {out}")
    if out.exists():
        raise SystemExit(f"OUT_DIR must not exist yet (nothing is deleted): {out}")
    if not JOB.is_dir():
        raise SystemExit(f"{JOB} is missing: this script runs only while the job exists")
    out.mkdir(parents=True)
    shutil.copytree(JOB / "select", out / "select")
    job = yaml.safe_load((JOB / "job.yaml").read_text(encoding="utf-8"))
    p = {"gap_width_mm": None, **job["stages"]["colors"], "thin_lines": "gap",
         "line_width_mm": None}
    if width != "default":
        p["gap_width_mm"] = float(width)
    with tempfile.TemporaryDirectory() as tmp:
        config = Path(tmp) / COLORS_CONFIG_NAME
        config.write_bytes(colors_config(p))
        plan = make_colors(out / "select", out / "colors", width_mm=p["width_mm"],
                           flags={k: p[k] for k in COLOR_FLAG_KEYS}, config_path=config,
                           rules=load_rules(), printer=load_printer(COLORS_PRINTER))
    cf = job["stages"]["colored_flat"]
    flat = make_colored_flat(out / "select", out / "colors", out / "colored_flat",
                             thickness_mm=cf["thickness_mm"], width_mm=cf["width_mm"],
                             printer=cf["printer"])
    lines = flat["lines"]
    rec = make_color_slice(out / "colored_flat", out / "slice", slicer_dir=ORCA,
                           prusaslicer_dir=PRUSA, face="both")
    items = plan["lines"]["items"]
    print(f"plan: {len(items)} line(s) found, {sum(it['cut'] for it in items)} cut; "
          f"palette {[e['hex'] for e in plan['palette']]}; model: {lines['cut']} groove(s), "
          f"{flat['regions'].get('gap', {}).get('area_mm2', 0.0):.2f} mm^2; glue built: "
          f"{flat['glue']['built']}")
    print("| Groove width | Face | F3.gap_open | Worst | Where | Samples failing "
          "| F3.edge_overprint | Face verdict | Required checks not PASS |")
    print("|---|---|---|---|---|---|---|---|---|")
    for face, f in rec["faces"].items():
        c = _status(f, "F3.gap_open")
        m = c["measured"] or {}
        w = m.get("worst") or {}
        worst = (f"{w['distance_mm']:.3f} mm vs need {w['need_mm']:.3f}" if w
                 and w["distance_mm"] is not None else "no plastic" if w else "-")
        where = (f"layer {w['layer']} (z {w['z']:g}), item {w['item']}, T{w['tool']}, "
                 f"colored.json ({w['at_colored_mm'][0]:.2f}, {w['at_colored_mm'][1]:.2f})"
                 if w else "-")
        not_pass = sorted(x["id"] for x in f["checks"]
                          if x["id"] in f["required_checks"] and x["status"] != "PASS")
        print(f"| {lines['width_mm']:g} mm ({lines['cut']} grooves) | {face} | "
              f"{c['status']} | {worst} | {where} | {m.get('samples_failing', '-')} | "
              f"{_status(f, 'F3.edge_overprint')['status']} | {f['verdict']} | "
              f"{', '.join(not_pass) or 'none'} |")
    print(f"preferred face: {rec.get('preferred_face')}")
    print(f"regions.png: {out / 'colors' / 'regions.png'}")
    print(f"top.png: {out / 'colored_flat' / 'top.png'}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    main(sys.argv[1], Path(sys.argv[2]))
