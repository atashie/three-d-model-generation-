"""Byte identity of outlines drop and keep, thin_lines widen and gap, against an earlier
commit (traced outline, docs/plans/2026-12-01-traced-outline-and-hole.md, Task 7; the
evidence Task 12 cites that the trace leaves every other setting unchanged).

Builds the same plans with this checkout's tdmg and with REV's (extracted by git archive),
in two subprocesses, and compares every output file byte for byte:

    uv run python research/verification/2026-12-01-traced-outline/compare_drop_keep_bytes.py \\
        REV OUT_DIR

The images: tests/selection_fixtures.py's lined_disc (18.1 mm wide) and roadie_like
(60 mm); the cartoon of tests/test_color_outline.py (11 mm, keep_at (30, 70)); and the same
cartoon in dark and light green (11 mm, keep_at (30, 70)). Both cartoons are made inline
with numpy, so REV needs no new fixture. Each image is built (tdmg colors: colors.json, labels.png,
regions.png) with no config file, thin_lines: remove, widen, widen with outlines: keep, and
gap, outlines: drop, keep, and keep with outline_color: [2]. tdmg flat --colors (3.0 mm
thick, no hole: every colored_flat output) is built for lined_disc's none, widen and gap
plans and for each cartoon's none, keep and drop plans. A build that raises writes its
error text as a file, which is compared like the others (lined_disc has 2 colors, so its
outline_color: [2] build raises; in both cartoons auto finds the black as index 2).

OUT_DIR must be outside the repository and must not exist yet. It prints each differing
file and the number compared; exit 1 if any differs or the file lists differ.
"""

import io
import os
import subprocess
import sys
import tarfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]

BUILD = r'''
import sys
from pathlib import Path
out, tests, src = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]).resolve()
sys.path.insert(0, tests)
sys.path.insert(0, str(src))
import tdmg
where = Path(tdmg.__file__).resolve()
print(f"tdmg from {where}")
assert src in where.parents, f"tdmg was imported from {where}, not from {src}"
import numpy as np
from selection_fixtures import lined_disc, roadie_like
from tdmg.colored_flat import make_colored_flat
from tdmg.colors import make_colors
from tdmg.profiles import load_printer
from tdmg.rules import load_rules
from tdmg.selection import Intake, SelectionSpec, pixels_sha256, select_subject, write_selection
RULES, A1 = load_rules(), load_printer("bambu-a1")
NO = {"colors": None, "edges": None, "base": None}
configs = {"none": None, "remove": b"thin_lines: remove\n", "widen": b"thin_lines: widen\n",
           "widen_keep": b"thin_lines: widen\noutlines: keep\n", "gap": b"thin_lines: gap\n",
           "drop": b"outlines: drop\n", "keep": b"outlines: keep\n",
           "keep_list": b"outlines: keep\noutline_color: [2]\n"}
FLAT = {("lined", "none"), ("lined", "widen"), ("lined", "gap"),
        ("cartoon", "none"), ("cartoon", "keep"), ("cartoon", "drop"),
        ("cartoon_green", "none"), ("cartoon_green", "keep"), ("cartoon_green", "drop")}
def rgba(rgb, mask):
    return np.dstack([rgb, np.where(mask, 255, 0).astype(np.uint8)])
def cartoon():
    # tests/test_color_outline.py's cartoon(): red and white halves, a 2 px black middle
    # line with a 1 px dark red fringe, a 2 px black ring and a 12 x 12 black pupil.
    red, white, black, darkred = (200, 30, 30), (240, 240, 240), (10, 10, 10), (110, 20, 20)
    top, bottom, left, right = 5, 95, 5, 115
    rgb = np.zeros((100, 120, 3), np.uint8)
    mask = np.zeros((100, 120), bool)
    mask[top:bottom, left:right] = True
    rgb[top:bottom, left:59] = red
    rgb[top:bottom, 61:right] = white
    rgb[top:bottom, 59:61] = black
    rgb[top + 2:bottom - 2, 58] = darkred
    ring = mask & ~np.pad(np.ones((bottom - top - 4, right - left - 4), bool),
                          ((top + 2, 100 - bottom + 2), (left + 2, 120 - right + 2)))
    rgb[ring] = black
    rgb[40:52, 25:37] = black
    return rgba(rgb, mask)
def cartoon_green():
    # cartoon() with dark and light green halves in place of red and white.
    rgb = np.zeros((100, 120, 3), np.uint8)
    mask = np.zeros((100, 120), bool)
    mask[5:95, 5:115] = True
    rgb[5:95, 5:59] = (37, 86, 27)
    rgb[5:95, 61:115] = (72, 168, 53)
    rgb[5:95, 59:61] = (10, 10, 10)
    rgb[7:93, 58] = (110, 20, 20)
    ring = mask & ~np.pad(np.ones((86, 106), bool), ((7, 7), (7, 7)))
    rgb[ring] = (10, 10, 10)
    rgb[40:52, 25:37] = (10, 10, 10)
    return rgba(rgb, mask)
images = {"lined": (lined_disc(), 18.1, SelectionSpec()),
          "roadie": (roadie_like(), 60.0, SelectionSpec()),
          "cartoon": (cartoon(), 11.0, SelectionSpec(keep_at=((30, 70),))),
          "cartoon_green": (cartoon_green(), 11.0, SelectionSpec(keep_at=((30, 70),)))}
for name, (image, width, spec) in images.items():
    sel = out / name / "sel"
    intake = Intake(image, "f" * 64, pixels_sha256(image), False, "x.png")
    write_selection(intake, select_subject(intake, spec), sel)
    for cname, text in configs.items():
        cfg = None
        if text is not None:
            cfg = out / name / f"{cname}.yaml"
            cfg.write_bytes(text)
        try:
            make_colors(sel, out / name / cname, width_mm=width, flags=dict(NO),
                        config_path=cfg, rules=RULES, printer=A1)
        except Exception as e:
            (out / name / f"{cname}.error.txt").write_text(f"{type(e).__name__}: {e}")
            continue
        if (name, cname) in FLAT:
            try:
                make_colored_flat(sel, out / name / cname, out / name / f"{cname}_flat",
                                  thickness_mm=3.0)
            except Exception as e:
                (out / name / f"{cname}_flat.error.txt").write_text(
                    f"{type(e).__name__}: {e}")
'''


def _files(root: Path) -> list[str]:
    return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file())


def main(rev: str, out: Path) -> int:
    out = out.resolve()
    if out == REPO or REPO in out.parents or out in REPO.parents:
        raise SystemExit(f"OUT_DIR must be outside the repository: {out}")
    if out.exists():
        raise SystemExit(f"OUT_DIR must not exist yet (nothing is deleted): {out}")
    if rev.startswith("-"):
        raise SystemExit(f"REV must be a commit, not an option: {rev!r}")
    commit = subprocess.run(["git", "-C", str(REPO), "rev-parse", "--verify", "--quiet",
                             f"{rev}^{{commit}}"], capture_output=True, text=True)
    if commit.returncode:
        raise SystemExit(f"REV {rev!r} is not a commit of this repository")
    commit_id = commit.stdout.strip()
    print(f"comparing against {rev} ({commit_id})", flush=True)
    (out / "tree").mkdir(parents=True)
    archive = subprocess.run(["git", "-C", str(REPO), "archive", commit_id, "src", "rules",
                              "profiles", "tests/selection_fixtures.py", "uv.lock",
                              "pyproject.toml"], check=True, capture_output=True).stdout
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(out / "tree", filter="data")
    script = out / "build.py"
    script.write_text(BUILD, encoding="utf-8")
    old, new = out / "old", out / "new"
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    subprocess.run([sys.executable, str(script), str(old), str(out / "tree" / "tests"),
                    str(out / "tree" / "src")], check=True, env=env)
    subprocess.run([sys.executable, str(script), str(new), str(REPO / "tests"),
                    str(REPO / "src")], check=True, env=env)
    a, b = _files(old), _files(new)
    if a != b:
        print("the file lists differ:", sorted(set(a) ^ set(b)))
        return 1
    differ = [f for f in a if (old / f).read_bytes() != (new / f).read_bytes()]
    for f in differ:
        print("DIFF", f)
    print(f"compared {len(a)} files against {rev}: {len(differ)} differ")
    return 1 if differ else 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    sys.exit(main(sys.argv[1], Path(sys.argv[2])))
