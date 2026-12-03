"""Build roadie-holiday-ornament's plan at one outline_width_mm in a scratch folder, as
tdmg.job_runner does (colors -> colored_flat -> color slice), with the job's settings
(outlines: trace, extract 4, outline_color [1], 60 mm, 3.0 mm thick, a 5 mm hole). It
copies jobs/roadie-holiday-ornament/select/ into OUTROOT and never writes in jobs/.
OUTROOT must be outside the repository.

    uv run python research/verification/2026-12-01-traced-outline/run_width.py \
        WIDTH OUTROOT [--no-slice]

Copied from the investigation's scratch script (2026-12-02); only this docstring, REPO and
the OUTROOT guard changed.
"""
import json
import shutil
import sys
import time
from pathlib import Path

import yaml

from tdmg.color_slicing import make_color_slice
from tdmg.colored_flat import make_colored_flat
from tdmg.colors import COLORS_PRINTER, make_colors
from tdmg.profiles import load_printer
from tdmg.rules import load_rules

REPO = Path(__file__).resolve().parents[3]
JOB = REPO / "jobs" / "roadie-holiday-ornament"

width = float(sys.argv[1])
root = Path(sys.argv[2]).resolve() / f"w{width:g}"
if REPO in root.parents:
    sys.exit("OUTROOT must be outside the repository")
no_slice = "--no-slice" in sys.argv
if root.exists():
    shutil.rmtree(root)
root.mkdir(parents=True)
sel = root / "select"
shutil.copytree(JOB / "select", sel)
cfg = root / "colors-config.yaml"
cfg.write_bytes(yaml.safe_dump({"outline_color": [1], "outline_width_mm": width},
                               sort_keys=True, default_flow_style=False,
                               allow_unicode=False, indent=2, line_break="\n").encode())
t0 = time.time()
flags = {"colors": None, "extract": 4, "edges": None, "base": None, "outlines": "trace"}
make_colors(sel, root / "colors", config_path=cfg, width_mm=60.0, flags=flags,
            rules=load_rules(), printer=load_printer(COLORS_PRINTER))
print("colors done", round(time.time() - t0), flush=True)
rec = make_colored_flat(sel, root / "colors", root / "colored_flat", thickness_mm=3.0,
                        width_mm=None, printer=None, hole_mm=5.0)
print("colored_flat done", round(time.time() - t0), rec.get("verdict"), rec.get("trace"),
      flush=True)
if not no_slice:
    rec = make_color_slice(root / "colored_flat", root / "slice",
                           slicer_dir=REPO / "artifacts/tools/orcaslicer-2.5.0",
                           prusaslicer_dir=REPO / "artifacts/tools/prusaslicer-2.9.7",
                           face="auto")
    print("slice done", round(time.time() - t0), json.dumps(rec["verdicts"]), flush=True)
