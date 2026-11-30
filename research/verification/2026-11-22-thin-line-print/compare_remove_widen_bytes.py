"""Byte identity of thin_lines remove and widen against an earlier commit (gap lines,
docs/plans/2026-11-23-gap-lines.md; README, "Addendum, 2026-11-24").

Builds the same plans with this checkout's tdmg and with REV's (extracted by git archive),
in two subprocesses, and compares every output file byte for byte:

    uv run python research/verification/2026-11-22-thin-line-print/compare_remove_widen_bytes.py \\
        REV OUT_DIR

The plans: tests/selection_fixtures.py's lined_disc (18.1 mm wide) and roadie_like (60 mm),
each with no config file, thin_lines: remove, thin_lines: widen, and widen with
outlines: keep (tdmg colors: colors.json, labels.png, regions.png); and tdmg flat --colors
of lined_disc's no-config and widen plans (3.0 mm thick: every colored_flat output). OUT_DIR
must be outside the repository and must not exist yet. It prints each differing file and
the number compared; exit 1 if any differs or the file lists differ.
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
from selection_fixtures import lined_disc, roadie_like
from tdmg.colored_flat import make_colored_flat
from tdmg.colors import make_colors
from tdmg.profiles import load_printer
from tdmg.rules import load_rules
from tdmg.selection import Intake, SelectionSpec, pixels_sha256, select_subject, write_selection
RULES, A1 = load_rules(), load_printer("bambu-a1")
NO = {"colors": None, "edges": None, "base": None}
configs = {"none": None, "remove": b"thin_lines: remove\n", "widen": b"thin_lines: widen\n",
           "widen_keep": b"thin_lines: widen\noutlines: keep\n"}
for name, (rgba, width) in {"lined": (lined_disc(), 18.1), "roadie": (roadie_like(), 60.0)}.items():
    sel = out / name / "sel"
    intake = Intake(rgba, "f" * 64, pixels_sha256(rgba), False, "x.png")
    write_selection(intake, select_subject(intake, SelectionSpec()), sel)
    for cname, text in configs.items():
        cfg = None
        if text is not None:
            cfg = out / name / f"{cname}.yaml"
            cfg.write_bytes(text)
        make_colors(sel, out / name / cname, width_mm=width, flags=dict(NO), config_path=cfg,
                    rules=RULES, printer=A1)
        if name == "lined" and cname in ("widen", "none"):
            make_colored_flat(sel, out / name / cname, out / name / f"{cname}_flat",
                              thickness_mm=3.0)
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
