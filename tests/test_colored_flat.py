"""tdmg.colored_flat.make_colored_flat and `tdmg flat --colors`
(docs/plans/2026-11-12-color-geometry.md, Decisions 1, 2, 9, 10 and Task 6)."""

import dataclasses
import hashlib
import inspect
import io
import json
import math
import re
import shutil
import zipfile

import numpy as np
import pytest
import shapely
import trimesh
from lxml import etree
from PIL import Image
from selection_fixtures import LINE_COLS, LINE_ROWS, lined_disc, roadie_like
from typer.testing import CliRunner

import tdmg.color_trace as ct
import tdmg.colored_flat as cf
from tdmg.checks import CheckResult, merge_exact
from tdmg.cli import app
from tdmg.color_geometry import GAP, fine_regions_px, snap_move_mm, tube_area_bound
from tdmg.color_geometry import color_cells as cf_color_cells
from tdmg.color_lines import GAPS_METHOD, centre_line
from tdmg.color_slicing import read_colored
from tdmg.colored_flat import (
    BORDER_PX,
    COLORED_REQUIRED_CHECKS,
    GLUE_ONLY_CHECKS,
    RECORD_NAME,
    ColoredFlatError,
    body_file,
    colorflat_id,
    colorflat_identity,
    label_boxes,
    make_colored_flat,
    number_label,
    paint_cells,
)
from tdmg.colors import (
    GAP_DISPLAY_RGB,
    LINES_SMOOTH_RULE,
    MARGIN_PX,
    PREVIEW_SCALE,
    ROW_PX,
    STRIP_BACKGROUND,
    STRIP_TEXT,
    SWATCH_PX,
    background,
    make_colors,
)
from tdmg.flat import FlatError, apply_transform, to_model
from tdmg.profiles import load_printer
from tdmg.records import png_bytes
from tdmg.rules import load_rules
from tdmg.selection import (
    Intake,
    SelectionSpec,
    pixels_sha256,
    read_selection,
    select_subject,
    write_selection,
)

RULES = load_rules()
A1 = load_printer("bambu-a1")
SKIN = RULES["color.skin.depth_mm"].default
NO_FLAGS = {"colors": None, "edges": None, "base": None}
P = PREVIEW_SCALE
runner = CliRunner(env={"NO_COLOR": "1", "FORCE_COLOR": None, "COLUMNS": "200"})
ANSI = re.compile(r"\x1b\[[0-9;]*m")


def _plain(text: str) -> str:
    """Output without escape codes, box-drawing characters or line breaks (test_cli)."""
    text = ANSI.sub("", text)
    text = "".join(" " if 0x2500 <= ord(c) <= 0x257F else c for c in text)
    return " ".join(text.split())


def write_sel(folder, rgba=None, spec=None):
    rgba = roadie_like() if rgba is None else rgba
    intake = Intake(rgba, "f" * 64, pixels_sha256(rgba), False, "x.png")
    write_selection(intake, select_subject(intake, spec or SelectionSpec()), folder)
    return folder


def write_plan(sel, out, **flags):
    return make_colors(sel, out, width_mm=60.0, flags={**NO_FLAGS, **flags},
                       config_path=None, rules=RULES, printer=A1)


def five_stripes() -> np.ndarray:
    """Five flat colors in vertical stripes (tests/test_colors.py): with --colors 4 and
    exact edges the plan is not ready."""
    rgba = np.zeros((80, 120, 4), np.uint8)
    x = 10
    for rgb, width in [((200, 30, 30), 30), ((30, 30, 200), 25), ((30, 200, 30), 20),
                       ((240, 240, 240), 15), ((20, 20, 20), 10)]:
        rgba[10:70, x:x + width] = (*rgb, 255)
        x += width
    return rgba


@pytest.fixture(scope="module")
def plan(tmp_path_factory):
    root = tmp_path_factory.mktemp("plan")
    sel = write_sel(root / "sel")
    rec = write_plan(sel, root / "colors")
    assert rec["ready"] is True
    return sel, root / "colors", rec


@pytest.fixture(scope="module")
def made(plan, tmp_path_factory):
    """One run, with the gated STL bytes and the glue geometry captured on the way."""
    sel, colors, _ = plan
    captured = {}

    def capture(name, fn):
        def wrapped(*a, **kw):
            result = fn(*a, **kw)
            captured[name] = result
            return result
        return wrapped

    out = tmp_path_factory.mktemp("made") / "out"
    with pytest.MonkeyPatch.context() as mp:
        for name in ("ams_checks", "glue_checks", "glue_geometry", "color_cells"):
            mp.setattr(cf, name, capture(name, getattr(cf, name)))
        rec = make_colored_flat(sel, colors, out, thickness_mm=3.0)
    return rec, out, captured, sel


# --- refusals ------------------------------------------------------------------------


def _tampered(colors, tmp_path):
    d = tmp_path / "tampered"
    shutil.copytree(colors, d)
    record = json.loads((d / "colors.json").read_bytes())
    record["identity"]["width_mm"] = 61.0
    (d / "colors.json").write_bytes(json.dumps(record).encode())
    return d


@pytest.mark.parametrize("case, message", [
    ("tampered", "colors_id"),
    ("other_selection", "was made from another selection"),
    ("width", "width_mm 59.0 differs from the plan's width_mm 60.0"),
    ("width_close", "width_mm 60.0000001 differs from the plan's width_mm 60.0"),
    ("printer", "differs from the plan's printer 'bambu-a1'"),
    ("smooth", "--smooth-px cannot be used with --colors"),
    ("smooth_default", "--smooth-px cannot be used with --colors"),
    ("thin", rf"thickness_mm \({SKIN:g}\) must be above the skin depth {SKIN:g} mm"),
    ("thinner", r"thickness_mm \(0.5\) must be above the skin depth"),
    ("zero", "thickness_mm must be a finite number above 0"),
])
def test_refusals_write_nothing(plan, tmp_path, case, message):
    sel, colors, _ = plan
    kw = {"thickness_mm": 3.0}
    if case == "tampered":
        colors = _tampered(colors, tmp_path)
    elif case == "other_selection":
        sel = write_sel(tmp_path / "other",
                        spec=SelectionSpec(instructions="", keep_at=((100, 100),)))
    elif case == "width":
        kw["width_mm"] = 59.0
    elif case == "width_close":
        kw["width_mm"] = 60.0000001
    elif case == "printer":
        kw["printer"] = "another-printer"
    elif case == "smooth":
        kw["smooth_px"] = 0
    elif case == "smooth_default":
        kw["smooth_px"] = RULES["flat.smooth.sigma_px"].default
    elif case == "thin":
        kw["thickness_mm"] = SKIN
    elif case == "thinner":
        kw["thickness_mm"] = SKIN - 0.1
    elif case == "zero":
        kw["thickness_mm"] = 0
    out = tmp_path / "out"
    with pytest.raises(ColoredFlatError, match=message):
        make_colored_flat(sel, colors, out, **kw)
    assert not out.exists()
    assert issubclass(ColoredFlatError, FlatError)


def test_checks_that_need_no_plan_come_before_verify_colors(plan, tmp_path):
    sel, colors, _ = plan
    tampered = _tampered(colors, tmp_path)
    with pytest.raises(ColoredFlatError, match="must be above the skin depth"):
        make_colored_flat(sel, tampered, tmp_path / "a", thickness_mm=SKIN)
    with pytest.raises(ColoredFlatError, match="--smooth-px cannot be used"):
        make_colored_flat(sel, tampered, tmp_path / "a", thickness_mm=3.0, smooth_px=1)
    with pytest.raises(ColoredFlatError, match="fdm.hole.min_diameter"):
        make_colored_flat(sel, tampered, tmp_path / "a", thickness_mm=3.0, hole_mm=1.0)
    out = tmp_path / "busy"
    out.mkdir()
    (out / "x.txt").write_text("mine")
    with pytest.raises(ColoredFlatError, match="is not empty"):
        make_colored_flat(sel, tampered, out, thickness_mm=3.0)


def test_a_not_ready_plan_is_refused(tmp_path):
    sel = write_sel(tmp_path / "sel5", five_stripes())
    rec = write_plan(sel, tmp_path / "colors", extract=5, colors=4, edges="exact")
    assert rec["ready"] is False
    with pytest.raises(ColoredFlatError, match="not ready"):
        make_colored_flat(sel, tmp_path / "colors", tmp_path / "out", thickness_mm=3.0)
    assert not (tmp_path / "out").exists()


def test_a_non_empty_output_folder_is_refused(plan, tmp_path):
    sel, colors, _ = plan
    out = tmp_path / "out"
    out.mkdir()
    (out / "x.txt").write_text("mine")
    with pytest.raises(ColoredFlatError, match="is not empty"):
        make_colored_flat(sel, colors, out, thickness_mm=3.0)
    assert [p.name for p in out.iterdir()] == ["x.txt"]


def test_the_plans_own_width_and_printer_are_accepted(plan, made, tmp_path):
    sel, colors, _ = plan
    rec = make_colored_flat(sel, colors, tmp_path / "out", thickness_mm=3.0, width_mm=60.0,
                            printer="bambu-a1")
    assert rec["colorflat_id"] == made[0]["colorflat_id"]


# --- outputs and record --------------------------------------------------------------


def test_files_and_their_hashes(made):
    rec, out = made[:2]
    names = sorted(p.name for p in out.iterdir())
    assert names == sorted([*rec["outputs"], RECORD_NAME])
    for name, digest in rec["outputs"].items():
        assert hashlib.sha256((out / name).read_bytes()).hexdigest() == digest
    assert json.loads((out / RECORD_NAME).read_bytes()) == rec
    palette = {p["index"]: p["hex"][1:] for p in rec["palette"]}
    base = rec["base_index"]
    inlays = sorted(set(range(len(palette))) - {base})
    expected_ams = ["ams-base.stl"] + [f"ams-color-{i}-{palette[i]}.stl" for i in inlays
                                       if any(b["index"] == i and b["route"] == "ams"
                                              for b in rec["bodies"])]
    glued = [c["index"] for c in rec["glue"]["report"]["colors"]]
    expected_glue = ["glue-base.stl"] + [f"glue-color-{i}-{palette[i]}.stl" for i in glued]
    # The record is key-sorted JSON, so outputs come back sorted by name.
    assert list(rec["outputs"]) == sorted(expected_ams + expected_glue
                                          + ["top.png", "parts.png", "model.3mf",
                                             "palette.json"])
    assert len(expected_ams) >= 3 and len(expected_glue) >= 2    # the fixture has inlays
    assert [b["file"] for b in rec["bodies"]] == expected_ams + expected_glue


def test_the_recipe_registry_reads_a_real_record(made):
    """tdmg.recipes names the files a finished R2 print holds; on a real colored.json
    each route's files are among the written outputs, and the glue route lists every
    glue plate."""
    from tdmg.recipes import recipe

    rec, out = made[:2]
    r2 = recipe("R2")
    ams = r2.route("ams").required_files()
    glue = r2.route("glue").required_files(json.loads((out / RECORD_NAME).read_bytes()))
    assert set(ams) <= set(rec["outputs"])
    assert glue == tuple(b["file"] for b in rec["bodies"] if b["route"] == "glue")
    assert set(glue) == {n for n in rec["outputs"] if n.startswith("glue-")}
    assert glue[0] == "glue-base.stl" and len(glue) >= 2
    for name in (*ams, *glue):
        assert (out / name).is_file()


def test_written_stl_bytes_are_exactly_the_gated_ones(made):
    rec, out, captured = made[:3]
    for route, key in (("ams", "ams_checks"), ("glue", "glue_checks")):
        stl = captured[key]["stl"]
        rows = [b for b in rec["bodies"] if b["route"] == route]
        assert len(rows) == len(stl)
        for row in rows:
            name = "base" if row["role"] == "base" else f"color-{row['index']}"
            assert (out / row["file"]).read_bytes() == stl[name]
            mesh = merge_exact(trimesh.load(io.BytesIO(stl[name]), file_type="stl",
                                            process=False))
            assert row["triangles"] == len(mesh.faces)


def test_record_identity_and_params(made):
    rec = made[0]
    assert rec["schema"] == "tdmg.colorflat/1" and rec["algorithm"] == "colorflat-3"
    ident = rec["identity"]
    assert set(ident) == {"algorithm", "colors_id", "selection_id", "mask_pixels_sha256",
                          "params"}
    assert rec["colorflat_id"] == colorflat_id(ident)
    p = ident["params"]
    assert p["width_mm"] == 60.0 and p["thickness_mm"] == 3.0 and p["printer"] == "bambu-a1"
    for key, rule in (("skin_mm", "color.skin.depth_mm"),
                      ("clearance_mm", "color.glue.clearance_mm"),
                      ("min_piece_side_mm", "color.glue.min_piece_side_mm"),
                      ("opening_mm", "flat.sliver.opening_width")):
        assert p[key] == {"value": RULES[rule].default, "rule": rule}
    assert p["min_island_mm2"]["value"] == (RULES["flat.island.min_square_side"].default
                                            * A1.nozzle_diameter_mm) ** 2
    assert p["smoothing"] == {"sigma_px": {"value": RULES["flat.smooth.sigma_px"].default,
                                           "rule": "flat.smooth.sigma_px"}}
    assert p["supersample"] == 4 and p["grid_mm"] == rec["cells"]["grid_mm"]
    assert p["labels_sigma_px"]["rule"] == "flat.smooth.sigma_px"


def test_colorflat_id_changes_with_each_identity_input():
    params = {"width_mm": 60.0, "thickness_mm": 3.0, "printer": "bambu-a1",
              "skin_mm": {"value": 0.6, "rule": "r"}, "grid_mm": 2.0 ** -18}
    base = {"colors_id": "a" * 64, "selection_id": "b" * 64,
            "mask_pixels_sha256": "c" * 64, "params": params}
    ids = {colorflat_id(colorflat_identity(**base))}
    for key in ("colors_id", "selection_id", "mask_pixels_sha256"):
        ids.add(colorflat_id(colorflat_identity(**{**base, key: "d" * 64})))
    for key, value in (("width_mm", 61.0), ("thickness_mm", 2.0), ("printer", "x"),
                       ("skin_mm", {"value": 0.8, "rule": "r"}), ("grid_mm", 2.0 ** -17)):
        ids.add(colorflat_id(colorflat_identity(**{**base,
                                                   "params": {**params, key: value}})))
    assert len(ids) == 9
    with pytest.raises(ColoredFlatError, match="cannot be hashed"):
        colorflat_id(colorflat_identity(**{**base, "params": {"x": float("nan")}}))


def test_repeat_runs_are_byte_identical_and_the_environment_is_not_in_the_id(
        plan, made, tmp_path, monkeypatch):
    sel, colors, _ = plan
    rec, out = made[:2]
    again = tmp_path / "again"
    make_colored_flat(sel, colors, again, thickness_mm=3.0)
    for name in [*rec["outputs"], RECORD_NAME]:
        assert (again / name).read_bytes() == (out / name).read_bytes(), name
    monkeypatch.setattr(cf, "colored_environment", lambda: {"python": "0.0"})
    other = make_colored_flat(sel, colors, tmp_path / "env", thickness_mm=3.0)
    assert other["environment"] == {"python": "0.0"}
    assert other["colorflat_id"] == rec["colorflat_id"]
    monkeypatch.undo()
    thicker = make_colored_flat(sel, colors, tmp_path / "thick", thickness_mm=4.0)
    assert thicker["colorflat_id"] != rec["colorflat_id"]


def test_verdict_is_not_certified_with_f6_unknown(made):
    rec = made[0]
    assert rec["verdict"] == "NOT CERTIFIED"
    ids = {c["id"] for b in rec["bodies"] for c in b["checks"]}
    ids |= {c["id"] for cs in rec["assembly"].values() for c in cs}
    assert ids == COLORED_REQUIRED_CHECKS
    for route in ("ams", "glue"):
        f6 = [c for c in rec["assembly"][route] if c["id"] == "F6.slicer"]
        assert [c["status"] for c in f6] == ["UNKNOWN"]
    for b in rec["bodies"]:
        thin = [c for c in b["checks"] if c["id"] == "F3.thin_regions"]
        assert [c["status"] for c in thin] == ["UNKNOWN"], b["name"]
        assert all(c["status"] == "PASS" for c in b["checks"]
                   if c["id"] != "F3.thin_regions"), b["name"]
    for route, cs in rec["assembly"].items():
        assert all(c["status"] == "PASS" for c in cs if c["id"] != "F6.slicer"), route
    assert all(CheckResult(**c) for b in rec["bodies"] for c in b["checks"])


# --- previews ------------------------------------------------------------------------


def _png(path) -> np.ndarray:
    return np.asarray(Image.open(path).convert("RGB"))


def _preview_px(point, transform):
    s, x0, y1 = transform["scale_mm_per_px"], transform["x0_px"], transform["y1_px"]
    return int((y1 - point[1] / s) * P), int((point[0] / s + x0) * P)


def _centre_mm(row, col, transform):
    s, x0, y1 = transform["scale_mm_per_px"], transform["x0_px"], transform["y1_px"]
    return ((col + 0.5) / P - x0) * s, (y1 - (row + 0.5) / P) * s


def test_top_png_matches_the_cells_at_probe_pixels(made):
    rec, out, captured = made[:3]
    cells = captured["color_cells"]
    top = _png(out / "top.png")
    h, w = read_selection(made[3]).mask.shape
    assert top.shape[1] == w * P and top.shape[0] > h * P
    rgb = {p["index"]: tuple(p["rgb"]) for p in rec["palette"]}
    transform = rec["transform"]
    probed = 0
    for label in sorted(set(cells.labels)):
        cell = max(cells.of(label), key=lambda c: c.area)
        inner = cell.buffer(-0.5)
        point = shapely.point_on_surface(inner if not inner.is_empty else cell)
        row, col = _preview_px((point.x, point.y), transform)
        assert cell.contains(shapely.Point(_centre_mm(row, col, transform)))
        assert tuple(top[row, col]) == rgb[label], label
        probed += 1
    assert probed >= 3
    assert (top[:4, :4] == background(h * P, w * P)[:4, :4]).all()     # outside S


def test_parts_png_has_a_number_box_per_piece(made):
    rec, out, captured = made[:3]
    glue = captured["glue_geometry"]
    parts = _png(out / "parts.png")
    h, w = read_selection(made[3]).mask.shape
    assert parts.shape[1] == w * P and parts.shape[0] > h * P
    rgb = {p["index"]: tuple(p["rgb"]) for p in rec["palette"]}
    layout = paint_cells(list(glue.cells.cells), list(glue.cells.labels), rgb,
                         rec["transform"], (h, w))
    boxes = label_boxes(rec["glue"]["report"]["pieces"], rec["transform"], (h, w))
    assert len(boxes) == len(rec["glue"]["report"]["pieces"]) >= 2
    covered = np.zeros((h * P, w * P), bool)
    for number, top, left, bottom, right in boxes:
        # One number per piece: no two boxes overlap (on this fixture), and each box is
        # exactly that piece's number label.
        assert not covered[top:bottom, left:right].any()
        label = number_label(str(number))
        assert (bottom - top, right - left) == label.shape[:2]      # not clipped here
        assert (parts[top:bottom, left:right] == label).all()
        covered[top:bottom, left:right] = True
    image = parts[:h * P]
    assert (image[~covered] == layout[~covered]).all()


def test_number_labels_and_swatches_are_framed(made):
    label = number_label("12")
    assert (label[0] == STRIP_TEXT).all() and (label[:, -1] == STRIP_TEXT).all()
    assert (label == STRIP_BACKGROUND).all(axis=2).any()
    rec, out = made[:2]
    h = read_selection(made[3]).mask.shape[0]
    top = _png(out / "top.png")
    base = next(b for b in rec["bodies"] if b["file"] == "ams-base.stl")
    y = h * P + P * ((ROW_PX - SWATCH_PX) // 2)          # the first legend row's swatch
    x = P * MARGIN_PX
    assert tuple(top[y, x]) == STRIP_TEXT
    assert tuple(top[y + P * SWATCH_PX - BORDER_PX, x + P * SWATCH_PX - BORDER_PX]) \
        == STRIP_TEXT
    middle = (y + P * SWATCH_PX // 2, x + P * SWATCH_PX // 2)
    assert tuple(top[middle]) == tuple(next(p["rgb"] for p in rec["palette"]
                                            if p["index"] == base["index"]))


# --- CLI -----------------------------------------------------------------------------


def _cli(sel, colors, out, *extra):
    return runner.invoke(app, ["flat", str(sel), "--colors", str(colors), "--thickness-mm",
                               "3", "--out", str(out), *extra])


def test_cli_writes_and_reports(plan, made, tmp_path):
    sel, colors, _ = plan
    out = tmp_path / "out"
    r = _cli(sel, colors, out)
    assert r.exit_code == 0, r.output
    rec = json.loads((out / RECORD_NAME).read_bytes())
    text = r.stdout
    lines = text.splitlines()
    assert lines[0] == "verdict NOT CERTIFIED"
    assert "  ams: F6.slicer UNKNOWN: not measured here" in text
    assert "  glue: F6.slicer UNKNOWN: not measured here" in text
    assert "  ams-base: F3.thin_regions UNKNOWN - measured area_mm2=" in text
    for b in rec["bodies"]:
        assert f"{b['name']}: color {b['index']} {b['hex']} ({b['role']}), " \
               f"{b['triangles']} triangles" in text
    assert f"colorflat_id {rec['colorflat_id']}" in lines
    assert rec["colorflat_id"] == made[0]["colorflat_id"]
    for name in [*rec["outputs"], RECORD_NAME]:
        assert f"wrote {out / name}" in lines
    assert lines[-1] == ("open top.png and parts.png; then open model.3mf in your slicer "
                         "and give each color a filament (palette.json)")
    assert all(line.startswith("warning: ") for line in r.stderr.splitlines())


@pytest.mark.parametrize("extra, message", [
    (["--smooth-px", "2.5"], "error: --smooth-px cannot be used with --colors"),
    (["--width-mm", "59"], "error: width_mm 59.0 differs from the plan's width_mm 60.0"),
    (["--printer", "x"], "error: printer 'x' differs from the plan's printer"),
    (["--hole-mm", "1"], ("error: colored_flat.hole_mm is 1 mm, below the 2 mm of rule "
                          "fdm.hole.min_diameter")),
])
def test_cli_refusals_exit_2(plan, tmp_path, extra, message):
    sel, colors, _ = plan
    r = _cli(sel, colors, tmp_path / "out", *extra)
    assert r.exit_code == 2, r.output
    assert _plain(r.stderr).startswith(message)
    assert "Traceback" not in r.output and not (tmp_path / "out").exists()


def test_cli_hole_mm_needs_colors(plan, tmp_path):
    sel = plan[0]
    r = runner.invoke(app, ["flat", str(sel), "--width-mm", "60", "--thickness-mm", "3",
                            "--out", str(tmp_path / "o"), "--hole-mm", "5"])
    assert r.exit_code == 2 and "--hole-mm needs --colors" in _plain(r.output)
    assert not (tmp_path / "o").exists()


@pytest.mark.parametrize("bad", [1.0, 0.0, -5.0, float("nan"), True, "5"])
def test_a_hole_below_the_rule_is_refused_before_writing(plan, tmp_path, bad):
    # Hanging hole, Task 10: hole_mm is checked (tdmg.hanging_hole.check_hole_mm) before
    # anything is written.
    sel, colors, _ = plan
    with pytest.raises(ColoredFlatError, match="colored_flat.hole_mm"):
        make_colored_flat(sel, colors, tmp_path / "o", thickness_mm=3.0, hole_mm=bad)
    assert not (tmp_path / "o").exists()


def test_cli_exits_1_when_a_check_fails_but_still_writes(plan, tmp_path, monkeypatch):
    sel, colors, _ = plan
    rules = load_rules()
    rule_id = "slicer.orca.max_triangles_per_plate"
    rules[rule_id] = rules[rule_id].model_copy(update={"default": 4})
    monkeypatch.setattr(cf, "load_rules", lambda: rules)
    out = tmp_path / "out"
    r = _cli(sel, colors, out)
    assert r.exit_code == 1, r.output
    assert "  ams: F5.triangles FAIL - measured " in r.stdout
    assert "glue-base: F5.triangles FAIL" in r.stdout
    assert (out / RECORD_NAME).exists() and (out / "top.png").exists()


def test_cli_flat_help_mentions_colors_and_keeps_lines_short():
    text = _plain(runner.invoke(app, ["flat", "--help"], prog_name="tdmg").output)
    assert "--colors" in text and "colored.json" in text and "model.3mf" in text
    # Rich keeps the line breaks of every paragraph after the first, so those lines must
    # be under 76 characters (as tests/test_cli.py checks for the exit codes).
    from tdmg.cli import flat
    lines = inspect.cleandoc(flat.__doc__).splitlines()[1:]
    assert any("--colors" in line for line in lines)
    assert all(len(line) < 76 for line in lines)


def test_slice_takes_a_colored_folder(made, tmp_path, monkeypatch):
    """tdmg slice sends a colored folder to tdmg.color_slicing (tests/test_color_slice.py);
    without a slicer it is refused as any slice is, with nothing written."""
    monkeypatch.delenv("TDMG_ORCASLICER_DIR", raising=False)
    out = made[1]
    r = runner.invoke(app, ["slice", str(out), "--out", str(tmp_path / "s")])
    assert r.exit_code == 2, r.output
    assert "no slicer folder" in _plain(r.stderr)
    assert not (tmp_path / "s").exists()


# --- review additions ----------------------------------------------------------------


def test_body_file_names():
    assert body_file("ams", 0, "#AbCdEf", 0) == "ams-base.stl"
    assert body_file("ams", 2, "#AbCdEf", 0) == "ams-color-2-abcdef.stl"
    assert body_file("glue", 0, "#123456", 1) == "glue-color-0-123456.stl"
    assert body_file("glue", 1, "#123456", 1) == "glue-base.stl"


def test_a_plan_with_base_1(plan, tmp_path):
    sel = plan[0]
    rec_plan = write_plan(sel, tmp_path / "colors", base=1)
    assert rec_plan["ready"] is True and rec_plan["base_index"] == 1
    rec = make_colored_flat(sel, tmp_path / "colors", tmp_path / "out", thickness_mm=3.0)
    hex_of = {p["index"]: p["hex"][1:] for p in rec["palette"]}
    base_rows = [b for b in rec["bodies"] if b["role"] == "base"]
    assert [(b["file"], b["index"]) for b in base_rows] == [("ams-base.stl", 1),
                                                            ("glue-base.stl", 1)]
    assert "ams-color-0-" + hex_of[0] + ".stl" in rec["outputs"]
    assert not any(f"color-1-{hex_of[1]}" in name for name in rec["outputs"])


def test_glue_rows_have_their_footprint_area(made):
    rec = made[0]
    pieces = {}
    for row in rec["glue"]["report"]["pieces"]:
        pieces[row["index"]] = pieces.get(row["index"], 0.0) + row["area_mm2"]
    for b in rec["bodies"]:
        if b["route"] == "glue" and b["role"] == "pieces":
            assert b["footprint_area_mm2"] == pytest.approx(pieces[b["index"]], rel=1e-12)
        if b["role"] == "base":
            assert b["footprint_area_mm2"] == pytest.approx(
                rec["regions"]["silhouette_area_mm2"], rel=1e-6)
        if b["role"] == "inlay":
            assert b["footprint_area_mm2"] == b["top_area_mm2"]


def _rules_with(**values):
    rules = load_rules()
    for rule_id, value in values.items():
        rules[rule_id] = rules[rule_id].model_copy(update={"default": value})
    return rules


def test_a_color_with_no_glue_piece_is_reported(plan, made, tmp_path, monkeypatch):
    sel, colors, _ = plan
    largest = {}
    for row in made[0]["glue"]["report"]["pieces"]:
        largest[row["index"]] = max(largest.get(row["index"], 0.0), row["area_mm2"])
    (small, a1), (_, a2) = sorted(largest.items(), key=lambda kv: kv[1])[:2]
    side = ((a1 + a2) / 2) ** 0.5              # folds the smallest color only
    rules = _rules_with(**{"color.glue.min_piece_side_mm": side})
    monkeypatch.setattr(cf, "load_rules", lambda: rules)
    out = tmp_path / "out"
    rec = make_colored_flat(sel, colors, out, thickness_mm=3.0)
    hex_ = next(p["hex"] for p in rec["palette"] if p["index"] == small)
    assert not any(b["route"] == "glue" and b["index"] == small for b in rec["bodies"])
    assert any(b["route"] == "ams" and b["index"] == small for b in rec["bodies"])
    assert any(w.startswith(f"color {small} {hex_} has no glue piece")
               for w in rec["warnings"])
    assert all(p["index"] != small for p in rec["glue"]["report"]["pieces"])


@pytest.mark.parametrize("rule_id, value, param", [
    ("color.glue.clearance_mm", 0.25, "clearance_mm"),
    ("color.glue.min_piece_side_mm", 1.5, "min_piece_side_mm"),
    ("flat.sliver.opening_width", 0.3, "opening_mm"),
    ("flat.island.min_square_side", 1.5, "min_island_mm2"),
    ("flat.smooth.sigma_px", 2.0, "smoothing"),
])
def test_colorflat_id_moves_with_each_rule_value(plan, made, tmp_path, monkeypatch, rule_id,
                                                 value, param):
    """Each rule value used reaches the identity through make_colored_flat. The plan was
    made under the registry's values, and verify_colors refuses a plan whose cleanup
    rules differ from the rules it is given, so verify_colors gets the registry here
    while the rest of the run gets the changed value."""
    sel, colors, _ = plan
    rules = _rules_with(**{rule_id: value})
    monkeypatch.setattr(cf, "load_rules", lambda: rules)
    real = cf.verify_colors
    monkeypatch.setattr(cf, "verify_colors",
                        lambda *a, rules=None, **kw: real(*a, rules=None, **kw))
    rec = make_colored_flat(sel, colors, tmp_path / "out", thickness_mm=3.0)
    before, after = made[0]["identity"]["params"], rec["identity"]["params"]
    assert after[param] != before[param]
    assert rec["colorflat_id"] != made[0]["colorflat_id"]
    assert rec["colorflat_id"] == colorflat_id(rec["identity"])


def test_cli_reports_an_os_error_while_writing_with_exit_2(plan, tmp_path, monkeypatch):
    sel, colors, _ = plan

    def full_disk(*a, **kw):
        raise OSError(28, "No space left on device", str(tmp_path / "out" / "x.stl"))

    monkeypatch.setattr(cf, "write_outputs", full_disk)
    r = _cli(sel, colors, tmp_path / "out")
    assert r.exit_code == 2, r.output
    assert r.stderr.startswith("error: No space left on device")
    assert "Traceback" not in r.output


# --- owner decision (Task 7 review): no glue route for a plan with outlines: keep ----------


@pytest.fixture(scope="module")
def keep(plan, tmp_path_factory):
    sel = plan[0]
    root = tmp_path_factory.mktemp("keep")
    rec_plan = write_plan(sel, root / "colors", outlines="keep")
    assert rec_plan["ready"] is True
    assert rec_plan["identity"]["settings"]["outlines"] == "keep"
    out = root / "out"
    return make_colored_flat(sel, root / "colors", out, thickness_mm=3.0), out, root


def test_record_says_the_glue_route_was_built(made):
    glue = made[0]["glue"]
    assert set(glue) == {"built", "reason", "report"}
    assert glue["built"] is True and glue["reason"] is None and glue["report"]["pieces"]
    assert made[0]["required_checks"] == sorted(COLORED_REQUIRED_CHECKS)


def test_outlines_keep_builds_no_glue_route(keep):
    rec, out, _ = keep
    names = sorted(p.name for p in out.iterdir())
    assert names == sorted([*rec["outputs"], RECORD_NAME])
    assert all(n.startswith("ams-") for n in rec["outputs"] if n.endswith(".stl"))
    assert "ams-base.stl" in names and "top.png" in names
    assert "parts.png" not in names and not any(n.startswith("glue-") for n in names)
    glue = rec["glue"]
    assert set(glue) == {"built", "reason", "report"}
    assert glue["built"] is False and glue["report"] is None
    assert "outlines: keep" in glue["reason"]
    assert all(b["route"] == "ams" for b in rec["bodies"])
    assert rec["assembly"]["glue"] == []
    assert any(w.startswith("glue version not built:") and "outlines: drop" in w
               for w in rec["warnings"])
    assert rec["required_checks"] == sorted(COLORED_REQUIRED_CHECKS - GLUE_ONLY_CHECKS)
    ids = {c["id"] for b in rec["bodies"] for c in b["checks"]}
    ids |= {c["id"] for cs in rec["assembly"].values() for c in cs}
    assert ids == COLORED_REQUIRED_CHECKS - GLUE_ONLY_CHECKS
    assert rec["verdict"] == "NOT CERTIFIED"
    assert "parts.png" not in rec["review"]


def test_cli_outlines_keep_says_why_and_opens_top_png_only(plan, keep, tmp_path):
    sel = plan[0]
    out = tmp_path / "out"
    r = _cli(sel, keep[2] / "colors", out)
    assert r.exit_code == 0, r.output
    lines = r.stdout.splitlines()
    assert any(line.startswith("glue: not built - the plan keeps the outline (outlines: "
                               "keep with an outline family") for line in lines)
    assert lines[-1] == ("open top.png; then open model.3mf in your slicer and give each "
                         "color a filament (palette.json)")
    assert (out / "model.3mf").exists() and (out / "palette.json").exists()
    assert not (out / "parts.png").exists()
    assert "warning: glue version not built:" in r.stderr


def test_keep_with_no_outline_family_still_builds_the_glue_route(plan, keep, tmp_path):
    """Only a drawn band skips the glue route: keep with outline_color none has no family
    (keep_width null, KEEP_NO_EFFECT_NOTE), so the glue route is built as usual."""
    sel = plan[0]
    rec_plan = write_plan(sel, tmp_path / "colors", outlines="keep", outline_color="none")
    assert rec_plan["ready"] is True
    assert rec_plan["outline"]["family"] == [] and rec_plan["outline"]["keep_width"] is None
    rec = make_colored_flat(sel, tmp_path / "colors", tmp_path / "out", thickness_mm=3.0)
    assert rec["glue"]["built"] is True and rec["glue"]["report"]["pieces"]
    assert "parts.png" in rec["outputs"] and "glue-base.stl" in rec["outputs"]
    assert rec["required_checks"] == sorted(COLORED_REQUIRED_CHECKS)
    assert not any(w.startswith("glue version not built") for w in rec["warnings"])
    # The keep fixture's plan did draw a band: that is what skipped its glue route.
    keep_plan = json.loads((keep[2] / "colors" / "colors.json").read_bytes())
    assert keep_plan["outline"]["family"] and keep_plan["outline"]["keep_width"] is not None


# --- model.3mf and palette.json (docs/plans/2026-11-12-color-3mf.md, Task 4) -----------


def test_model_3mf_is_built_from_exactly_the_gated_meshes(made):
    rec, out, captured = made[:3]
    meshes = captured["ams_checks"]["meshes"]
    ams = [b for b in rec["bodies"] if b["route"] == "ams"]
    names = ["base" if b["role"] == "base" else f"color-{b['index']}" for b in ams]
    with zipfile.ZipFile(out / "model.3mf") as z:
        root = etree.fromstring(z.read("3D/3dmodel.model"))
    q = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"
    v = np.array([[np.float32(e.get(k)) for k in "xyz"] for e in root.iter(f"{q}vertex")])
    f = np.array([[int(e.get(k)) for k in ("v1", "v2", "v3")]
                  for e in root.iter(f"{q}triangle")])
    want_v = np.vstack([np.asarray(meshes[n].vertices, np.float32) for n in names])
    offsets = np.cumsum([0] + [len(meshes[n].vertices) for n in names[:-1]])
    want_f = np.vstack([np.asarray(meshes[n].faces) + o
                        for n, o in zip(names, offsets, strict=True)])
    assert np.array_equal(v, want_v) and np.array_equal(f, want_f)
    assert rec["model_3mf"]["shells"] == [b["name"] for b in ams]
    assert rec["model_3mf"]["file"] == "model.3mf"
    assert "format.3mf.self_intersection_is_warning" in rec["model_3mf"]["note"]


def test_the_3mf_check_is_an_ams_assembly_check_and_required(made, keep):
    for rec in (made[0], keep[0]):
        ids = [c["id"] for c in rec["assembly"]["ams"]]
        assert ids == ["F4.color_partition", "F4.filaments", "F2.fits_build_volume",
                       "F5.triangles", "F2.export_3mf_matches_bodies", "F6.slicer"]
        check = rec["assembly"]["ams"][4]
        assert check["status"] == "PASS", check["measured"]
        assert [s["name"] for s in check["measured"]["shells"]] == rec["model_3mf"]["shells"]
        assert "F2.export_3mf_matches_bodies" in rec["required_checks"]
        assert not any(c["id"] == "F2.export_3mf_matches_bodies"
                       for c in rec["assembly"]["glue"])


def test_palette_json_matches_the_record_and_the_3mf(made):
    rec, out = made[:2]
    palette = json.loads((out / "palette.json").read_bytes())
    model = (out / "model.3mf").read_bytes()
    assert palette["model_3mf_sha256"] == hashlib.sha256(model).hexdigest()
    assert palette["colorflat_id"] == rec["colorflat_id"]
    ams = [b for b in rec["bodies"] if b["route"] == "ams"]
    assert [s["body"] for s in palette["shells"]] == [b["name"] for b in ams]
    t0 = 0
    for s, b in zip(palette["shells"], ams, strict=True):
        assert (s["role"], s["index"], s["hex"]) == (b["role"], b["index"], b["hex"])
        assert s["top_area_mm2"] == b["top_area_mm2"] and s["volume_mm3"] == b["volume_mm3"]
        assert s["triangles"] == [t0, t0 + b["triangles"]]
        t0 += b["triangles"]
    assert "slot" not in json.dumps(palette["shells"])


def test_a_3mf_that_drops_a_shell_fails_the_run_and_still_writes(plan, tmp_path,
                                                                 monkeypatch):
    sel, colors, _ = plan
    real = cf.write_multishell_3mf
    monkeypatch.setattr(cf, "write_multishell_3mf", lambda shells: real(shells[:-1]))
    out = tmp_path / "out"
    r = _cli(sel, colors, out)
    assert r.exit_code == 1, r.output
    assert "  ams: F2.export_3mf_matches_bodies FAIL" in r.stdout
    rec = json.loads((out / RECORD_NAME).read_bytes())
    assert rec["verdict"] == "NOT CERTIFIED" and (out / "model.3mf").exists()


def test_environment_records_the_zlib_that_deflates_model_3mf(made):
    """zipfile deflates with Python's zlib, which can differ from Pillow's ("zlib")."""
    import zlib
    env = made[0]["environment"]
    assert env["zlib_python"] == zlib.ZLIB_RUNTIME_VERSION
    assert {"zlib", "python", "lxml", "lib3mf"} <= set(env)


# --- widen lines, Task 5: the drawn lines in the 3D build --------------------------------

LINED_WIDTH_MM = 18.1     # lined_disc at 0.1 mm/px (tests/test_colors.py)


def _config_plan(sel, out, text, width_mm=60.0):
    cfg = out.parent / f"{out.name}.yaml"
    cfg.write_bytes(text)
    return make_colors(sel, out, width_mm=width_mm, flags=dict(NO_FLAGS), config_path=cfg,
                       rules=RULES, printer=A1)


def test_thin_lines_remove_written_out_builds_the_same_files(plan, made, tmp_path):
    """Byte-identical when off: a plan with thin_lines: remove written out has the left-out
    plan's colors_id, so tdmg flat --colors writes the same bytes, record included."""
    sel, _, rec = plan
    colors = tmp_path / "colors"
    assert _config_plan(sel, colors, b"thin_lines: remove\n")["colors_id"] == rec["colors_id"]
    out = tmp_path / "out"
    flat = make_colored_flat(sel, colors, out, thickness_mm=3.0)
    assert "lines" not in flat
    assert sorted(p.name for p in out.iterdir()) == sorted(p.name for p in made[1].iterdir())
    for p in made[1].iterdir():
        assert (out / p.name).read_bytes() == p.read_bytes(), p.name


@pytest.fixture(scope="module")
def lined(tmp_path_factory):
    root = tmp_path_factory.mktemp("lined")
    sel = write_sel(root / "sel", lined_disc())
    rec = _config_plan(sel, root / "colors", b"thin_lines: widen\n", width_mm=LINED_WIDTH_MM)
    captured = {}

    def capture(*a, **kw):
        captured["cells"] = cells = cf_color_cells(*a, **kw)
        return cells
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(cf, "color_cells", capture)
        flat = make_colored_flat(sel, root / "colors", root / "out", thickness_mm=3.0)
    return sel, root / "colors", rec, flat, captured["cells"]


def test_a_widen_plan_draws_its_line_in_the_ams_inlay(lined):
    _, _, rec, flat, cells = lined
    (item,) = rec["lines"]["items"]
    red = item["color_final"]
    t = flat["transform"]
    s, x0, y1 = t["scale_mm_per_px"], t["x0_px"], t["y1_px"]
    # The inlay of the line's color holds a long thin polygon along the line (image rows
    # 120-122, columns 40-149), apart from the garnish disc.
    parts = shapely.union_all(list(cells.of(red)))
    parts = list(getattr(parts, "geoms", [parts]))
    centre_y = (y1 - (LINE_ROWS[0] + LINE_ROWS[1]) / 2) * s
    line = [g for g in parts if g.bounds[1] < centre_y < g.bounds[3]
            and g.bounds[2] - g.bounds[0] > 5.0]
    assert len(line) == 1
    (g,) = line
    assert g.bounds[0] < (LINE_COLS[0] + 3 - x0) * s
    assert g.bounds[2] > (LINE_COLS[1] - 3 - x0) * s
    # Its width, area / length (length from the perimeter, as for a long strip), is about
    # line_width_mm: the line is drawn at 0.41 mm on the model's scale (the smoothed
    # outline's, about 1% larger here than the plan's 0.1 mm/px).
    length = (g.length + math.sqrt(g.length ** 2 - 16 * g.area)) / 4
    width = g.area / length
    assert width == pytest.approx(rec["lines"]["width_mm"], abs=0.03)
    # The glue route is not built, and the record says why and how many lines it drew.
    assert flat["glue"]["built"] is False
    assert "thin_lines: widen; 1 drawn at 0.41 mm" in flat["glue"]["reason"]
    assert any("glue version not built: the plan draws thin lines" in w
               for w in flat["warnings"])
    assert {k: v for k, v in flat["lines"].items() if k != "centre_lines"} == {
        "drawn": 1, "width_mm": 0.41, "width_px": 0.41 / s,
        "method": rec["lines"]["method"], "centre_method": cf.CENTRE_LINES_METHOD}
    assert flat["required_checks"] == sorted(COLORED_REQUIRED_CHECKS - GLUE_ONLY_CHECKS)
    assert not any(b["route"] == "glue" for b in flat["bodies"])


def _body_with_spur() -> np.ndarray:
    """Codex review 2026-11-19, finding 2: a 120 px brown body with a 1 x 100 px spur that
    silhouette smoothing removes, so the model's scale (the smoothed outline's extent) is
    far from the plan's (the mask's), with a red garnish and a 3 px red line."""
    img = np.zeros((200, 260, 4), np.uint8)
    img[40:160, 20:140] = (130, 85, 45, 255)
    img[100:101, 140:240] = (130, 85, 45, 255)
    yy, xx = np.mgrid[0:200, 0:260]
    img[(yy - 70) ** 2 + (xx - 110) ** 2 <= 15 ** 2] = (200, 30, 30, 255)
    img[120:123, 30:100] = (200, 30, 30, 255)
    return img


def test_a_line_is_drawn_at_line_width_mm_on_the_models_scale(tmp_path):
    sel = write_sel(tmp_path / "sel", _body_with_spur())
    rec = _config_plan(sel, tmp_path / "colors", b"thin_lines: widen\n", width_mm=22.0)
    captured = {}

    def capture(*a, **kw):
        captured["cells"] = cells = cf_color_cells(*a, **kw)
        return cells
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(cf, "color_cells", capture)
        flat = make_colored_flat(sel, tmp_path / "colors", tmp_path / "out", thickness_mm=3.0)
    scale = flat["transform"]["scale_mm_per_px"]
    assert scale > 1.5 * rec["mm_per_px"]          # the scales differ a lot here
    (item,) = [it for it in rec["lines"]["items"] if it["drawn"]]
    parts = shapely.union_all(list(captured["cells"].of(item["color_final"])))
    parts = list(getattr(parts, "geoms", [parts]))
    g = max(parts, key=lambda p: (p.bounds[2] - p.bounds[0]) / (p.bounds[3] - p.bounds[1]))
    length = (g.length + math.sqrt(g.length ** 2 - 16 * g.area)) / 4
    # Within one fine pixel of the model (scale / supersample).
    assert g.area / length == pytest.approx(0.41, abs=scale / rec["smoothing"]["supersample"])
    assert flat["lines"]["width_px"] == 0.41 / scale


def _body_with_lined_projection() -> np.ndarray:
    """Codex review of the fixes, 2026-11-19, finding 2: a 200 px brown body with an
    attached 7 x 340 px projection that holds a 1 x 300 px red line, and a red square on
    the body (so red stays a final color). Built 27 mm wide, the outline's cleanup removes
    the projection, so the line, recorded as drawn, is not in the model."""
    img = np.zeros((220, 560, 4), np.uint8)
    img[10:210, 10:210] = (130, 85, 45, 255)
    img[106:113, 210:550] = (130, 85, 45, 255)
    img[109:110, 230:530] = (200, 30, 30, 255)
    img[40:70, 40:70] = (200, 30, 30, 255)
    return img


def test_a_recorded_line_that_is_not_in_the_model_is_warned_about(tmp_path):
    """The plan's paint test (cleaned labels, plan scale) and the model can disagree:
    here the line is painted on the fine map but lies outside the smoothed outline, so
    no part of it is in the final cells. The record and the CLI warn, naming the line,
    the line is not counted as drawn, and the glue route is built."""
    sel = write_sel(tmp_path / "sel", _body_with_lined_projection())
    rec = _config_plan(sel, tmp_path / "colors", b"thin_lines: widen\n", width_mm=27.0)
    [(k, item)] = [(k, it) for k, it in enumerate(rec["lines"]["items"]) if it["drawn"]]
    flat = make_colored_flat(sel, tmp_path / "colors", tmp_path / "out", thickness_mm=3.0)
    want = (f"1 of the plan's 1 drawn line(s) are not in the model (at 0.41 mm on the "
            f"model's scale, after smoothing and the clipping to the outline): items[{k}] "
            f"({item['color_hex']} in {item['host_hex']})")
    assert want in flat["warnings"]
    assert flat["lines"]["drawn"] == 0 and flat["glue"]["built"] is True
    assert flat["lines"]["centre_lines"] == []
    r = _cli(sel, tmp_path / "colors", tmp_path / "cli")
    assert f"warning: {want}" in _plain(r.stderr)


def test_a_widen_plan_with_no_drawn_line_still_builds_glue(tmp_path):
    sel = write_sel(tmp_path / "sel", lined_disc(garnish=False))
    # outline_color none: red, thin everywhere without the garnish, would otherwise be
    # the outline family, and lines are found only outside it.
    rec = _config_plan(sel, tmp_path / "colors", b"thin_lines: widen\noutline_color: none\n",
                       width_mm=LINED_WIDTH_MM)
    assert [it["drawn"] for it in rec["lines"]["items"]] == [False]
    flat = make_colored_flat(sel, tmp_path / "colors", tmp_path / "out", thickness_mm=3.0)
    assert flat["glue"]["built"] is True
    assert flat["lines"]["drawn"] == 0
    assert flat["lines"]["centre_lines"] == []


def test_a_widen_plan_with_an_edited_ridge_is_refused(lined, tmp_path):
    sel, colors, *_ = lined
    d = tmp_path / "colors"
    shutil.copytree(colors, d)
    record = json.loads((d / "colors.json").read_bytes())
    r, c = record["lines"]["items"][0]["ridge"][-1]
    record["lines"]["items"][0]["ridge"][-1] = [r, c + 1]
    (d / "colors.json").write_bytes(json.dumps(record).encode())
    with pytest.raises(ColoredFlatError, match="lines"):
        make_colored_flat(sel, d, tmp_path / "out", thickness_mm=3.0)
    assert not (tmp_path / "out").exists()


# --- gap lines, Task 3: the grooves in the 3D build ----------------------------------------
# docs/plans/2026-11-23-gap-lines.md. lined_disc's red line, cut as a groove 0.41 mm wide.

THICKNESS = 3.0
SKIN = RULES["color.skin.depth_mm"].default


@pytest.fixture(scope="module")
def grooved(tmp_path_factory):
    root = tmp_path_factory.mktemp("grooved")
    sel = write_sel(root / "sel", lined_disc())
    rec = _config_plan(sel, root / "colors", b"thin_lines: gap\n", width_mm=LINED_WIDTH_MM)
    captured = {}

    def capture(*a, **kw):
        captured["cells"] = cells = cf_color_cells(*a, **kw)
        return cells
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(cf, "color_cells", capture)
        flat = make_colored_flat(sel, root / "colors", root / "out", thickness_mm=THICKNESS)
    return sel, root, rec, flat, captured["cells"]


def _stl_mesh(path):
    return merge_exact(trimesh.load(io.BytesIO(path.read_bytes()), file_type="stl",
                                    process=False))


def test_a_gap_plan_builds_its_groove_and_records_it(grooved):
    _, root, rec, flat, cells = grooved
    assert GAP in cells.labels
    (item,) = rec["lines"]["items"]
    t = flat["transform"]
    s = t["scale_mm_per_px"]
    assert {k: v for k, v in flat["lines"].items() if k != "centre_lines"} == {
        "mode": "gap", "cut": 1, "width_mm": 0.41, "width_px": 0.41 / s,
        "method": GAPS_METHOD, "centre_method": cf.CENTRE_LINES_METHOD}
    (row,) = flat["lines"]["centre_lines"]
    assert sorted(row) == ["edges", "host", "item", "points_mm"]
    assert (row["item"], row["host"]) == (0, item["host_final"])
    # The groove is no body, no palette entry and no 3MF color.
    assert all(b["index"] != GAP for b in flat["bodies"])
    assert all(p["index"] != GAP for p in flat["palette"])
    palette = json.loads((root / "out" / cf.PALETTE_NAME).read_bytes())
    assert GAP not in [sh["index"] for sh in palette["shells"]]
    # Every gated check passes; the verdict waits for the slicer, as for every plan.
    for b in flat["bodies"]:
        assert {c["status"] for c in b["checks"] if c["id"] != "F3.thin_regions"} == \
            {"PASS"}, b["name"]
    assert {c["status"] for c in flat["assembly"]["ams"] if c["id"] != "F6.slicer"} == \
        {"PASS"}
    part = next(c for c in flat["assembly"]["ams"] if c["id"] == "F4.color_partition")
    assert part["measured"]["groove_volume_mm3"] == pytest.approx(
        sum(c.area for c in cells.of(GAP)) * SKIN)
    assert flat["regions"]["gap"]["area_mm2"] > 0
    # No glue route: the record says why.
    assert flat["glue"]["built"] is False
    assert "thin_lines: gap; 1 cut at 0.41 mm" in flat["glue"]["reason"]
    assert flat["required_checks"] == sorted(COLORED_REQUIRED_CHECKS - GLUE_ONLY_CHECKS)
    assert not any(b["route"] == "glue" for b in flat["bodies"])


def test_the_groove_is_empty_from_the_skin_floor_up_and_clipped_to_the_model(grooved):
    _, root, _, flat, cells = grooved
    groove = shapely.union_all(cells.of(GAP))
    # Clipped to the model: the groove lies inside the gridded S.
    assert groove.difference(cells.silhouette).area == 0
    inner = groove.buffer(-1e-4)
    z0 = THICKNESS - SKIN
    for b in flat["bodies"]:
        mesh = _stl_mesh(root / "out" / b["file"])
        c = mesh.triangles_center
        inside = shapely.contains_xy(inner, c[:, 0], c[:, 1])
        if b["role"] == "base":
            assert inside.any() and (c[inside, 2] <= z0 + 1e-5).all()
        else:
            assert not inside.any(), b["name"]     # no inlay covers the groove
    # Its width, area / length as for a long strip, is about gap_width_mm.
    parts = list(getattr(groove, "geoms", [groove]))
    g = max(parts, key=lambda p: p.area)
    length = (g.length + math.sqrt(g.length ** 2 - 16 * g.area)) / 4
    assert g.area / length == pytest.approx(0.41, abs=0.03)


def test_top_png_shows_the_groove_in_the_display_color(grooved):
    _, root, rec, flat, _ = grooved
    im = np.asarray(Image.open(root / "out" / "top.png").convert("RGB"))
    p = PREVIEW_SCALE
    row = int(((LINE_ROWS[0] + LINE_ROWS[1]) / 2) * p)
    cols = [int(c * p) for c in (60, 95, 130)]
    for col in cols:
        assert tuple(im[row, col]) == GAP_DISPLAY_RGB, (row, col)
        # Above the groove, the host's color shows: the groove is only the line.
        host = flat["palette"][rec["lines"]["items"][0]["host_final"]]["rgb"]
        assert list(im[row - 3 * p, col]) == host, (row - 3 * p, col)


def test_a_groove_not_in_the_model_is_warned_and_glue_is_built(tmp_path, monkeypatch):
    # The cut is made to reach no pixel (as when smoothing and the clipping leave nothing
    # of it): the record warns, has no centre line, and the glue route is built.
    sel = write_sel(tmp_path / "sel", lined_disc())
    _config_plan(sel, tmp_path / "colors", b"thin_lines: gap\n", width_mm=LINED_WIDTH_MM)
    real = cf.cut_lines

    def nothing(fine, *a, **kw):
        _, counts, owner = real(fine, *a, **kw)
        return fine.copy(), tuple(0 for _ in counts), np.full_like(owner, -1)
    monkeypatch.setattr(cf, "cut_lines", nothing)
    flat = make_colored_flat(sel, tmp_path / "colors", tmp_path / "out", thickness_mm=3.0)
    assert flat["lines"]["cut"] == 0 and flat["lines"]["centre_lines"] == []
    assert any("1 of the plan's 1 cut line(s) are not in the model" in w
               for w in flat["warnings"])
    assert flat["glue"]["built"] is True


# --- widen lines, Task 5b: the centre lines F3.line_coverage measures ---------------------


def test_a_widen_record_gives_each_drawn_lines_centre_line_in_model_mm(lined):
    """colored.json's lines.centre_lines: for each drawn line in the model, the points
    draw_lines paints around (tdmg.color_lines.centre_line), mapped to model mm by the
    regions' transform, with its edges, its plan item and its color."""
    _, _, rec, flat, cells = lined
    (item,) = rec["lines"]["items"]
    (row,) = flat["lines"]["centre_lines"]
    assert sorted(row) == ["edges", "hex", "host", "index", "item", "points_mm"]
    assert row["host"] == item["host_final"] != row["index"]
    hex_code = next(p["hex"] for p in flat["palette"] if p["index"] == item["color_final"])
    assert (row["item"], row["index"], row["hex"]) == (0, item["color_final"], hex_code)
    points, edges = centre_line(item["ridge"], rec["lines"]["rules"][LINES_SMOOTH_RULE])
    t = flat["transform"]
    s, x0, y1 = t["scale_mm_per_px"], t["x0_px"], t["y1_px"]
    want = np.column_stack([(points[:, 1] - x0) * s, (y1 - points[:, 0]) * s])
    assert np.array_equal(np.array(row["points_mm"]), want)
    assert row["edges"] == edges.tolist()
    # The centre line lies in the line's inlay (the model's cells of its color).
    red = shapely.union_all(list(cells.of(item["color_final"])))
    inside = shapely.intersects_xy(red, want[:, 0], want[:, 1])
    assert inside.mean() > 0.95
    assert flat["lines"]["drawn"] == len(flat["lines"]["centre_lines"])



# --- gap lines, spec review of Tasks 3-4: grooves at S's edge -----------------------------

def _sliver_cells():
    """Real cells with a GAP sliver whose fine pixels have no centre inside S: an 8 x 8 px
    image at 1 mm per px, supersample 4, fine pixels of image columns 5 to 6 cut (GAP), and
    S the image box cut at x = 5.1 mm, so S keeps a 0.1 mm strip of them, less than half a
    fine pixel (0.125 mm)."""
    s = 4
    fine = np.zeros((8 * s, 8 * s), np.uint8)
    fine[:, 5 * s:6 * s] = GAP
    owner = np.where(fine == GAP, 0, -1).astype(np.int64)
    _, transform = to_model(shapely.box(0, 0, 8, 8), 8.0)
    silhouette = shapely.box(0, 0, 5.1, 8)
    regions = cf.color_regions(fine, s, transform, silhouette, n_colors=1, base_index=0,
                               thin_width_mm=0.4)
    cells = cf_color_cells(regions, silhouette, 0)
    return owner, cells, transform, s


def _vertical(x):
    """A centre line along x = x mm, the whole image height (model mm)."""
    return (np.array([[x, 0.0], [x, 8.0]]), np.array([[0, 1]]))


def test_a_groove_kept_when_its_centre_line_meets_the_groove_cells():
    owner, cells, transform, s = _sliver_cells()
    assert GAP in cells.labels
    assert sum(c.area for c in cells.of(GAP)) == pytest.approx(0.8, abs=1e-4)   # grid snap
    # The pixel-centre test misses the sliver; its centre line (x 5.05 mm) meets it.
    assert not cf._line_in_cells(owner, 0, GAP, cells, transform, s)
    assert cf.grooves_in_model(owner, [_vertical(5.05)], cells, transform, s) == (
        [True], [False])


def test_a_groove_sliver_off_its_centre_line_is_refused():
    # Quality review, finding 1 (option b): the groove's centre line (x 5.5 mm) lies
    # outside S, so F3.gap_open would have no sample of it; the sliver is far over the
    # grid's bound, so the build is refused rather than left unmeasurable.
    owner, cells, transform, s = _sliver_cells()
    with pytest.raises(ColoredFlatError, match=r"no recorded cut line's centre line meets "
                                               r"\(slivers of cut lines 0"):
        cf.grooves_in_model(owner, [_vertical(5.5)], cells, transform, s)


def test_groove_cells_with_no_recorded_groove_are_refused():
    owner, cells, transform, s = _sliver_cells()
    with pytest.raises(ColoredFlatError, match="no recorded cut line's centre line meets"):
        cf.grooves_in_model(np.full_like(owner, -1), [_vertical(5.5)], cells, transform, s)
    # Without groove cells nothing is in the model, and nothing is refused.
    cells_no_gap = cf_color_cells(cf.color_regions(
        np.zeros((32, 32), np.uint8), s, transform, shapely.box(0, 0, 5.1, 8), n_colors=1,
        base_index=0, thin_width_mm=0.4), shapely.box(0, 0, 5.1, 8), 0)
    assert cf.grooves_in_model(owner, [_vertical(5.05)], cells_no_gap, transform, s) == (
        [False], [False])


def _edge_line_disc():
    """lined_disc with its line run left to the disc's edge (image columns 13 to 149 of
    rows 120 to 122; the disc's edge on row 121 is at x 12.5), so the groove's round end
    reaches past the mask into smooth_labels' filled border."""
    img = lined_disc()
    (r0, r1), (_, c1) = LINE_ROWS, LINE_COLS
    img[r0:r1, 13:c1] = img[r0, c1 - 1]
    return img


def test_a_groove_past_the_mask_edge_is_clipped_to_the_model(tmp_path):
    sel = write_sel(tmp_path / "sel", _edge_line_disc())
    rec = _config_plan(sel, tmp_path / "colors", b"thin_lines: gap\n",
                       width_mm=LINED_WIDTH_MM)
    assert [it["cut"] for it in rec["lines"]["items"]] == [True]
    captured = {}
    real_regions, real_cells = cf.color_regions, cf.color_cells

    def regions(fine, s, transform, silhouette, **kw):
        captured.update(fine=np.array(fine), s=s, transform=transform, S=silhouette)
        captured["regions"] = r = real_regions(fine, s, transform, silhouette, **kw)
        return r

    def cells(*a, **kw):
        captured["cells"] = c = real_cells(*a, **kw)
        return c
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(cf, "color_regions", regions)
        mp.setattr(cf, "color_cells", cells)
        flat = make_colored_flat(sel, tmp_path / "colors", tmp_path / "out",
                                 thickness_mm=3.0)
    S, t = captured["S"], captured["transform"]
    cut = apply_transform(fine_regions_px(captured["fine"], captured["s"], labels=[GAP])[GAP],
                          t)
    # The cut reaches past S (into the filled border), and the groove is exactly cut x S.
    assert shapely.difference(cut, S).area > 1e-3
    groove = shapely.union_all(captured["regions"].gaps)
    assert shapely.symmetric_difference(groove, shapely.intersection(cut, S)).area < 1e-9
    assert flat["regions"]["gap"]["area_mm2"] == pytest.approx(groove.area)
    # No cell and no body lies outside S (to the storage grid).
    cells = captured["cells"]
    grid = cells.grid_mm
    # Snapping S to the storage grid moves its boundary by at most snap_move_mm: the
    # cells outside S lie within that tube (tube_area_bound), as F4.color_partition bounds.
    outside = shapely.difference(shapely.union_all(cells.cells), S).area
    assert outside <= tube_area_bound([S], snap_move_mm(grid))
    for b in flat["bodies"]:
        mesh = _stl_mesh(tmp_path / "out" / b["file"])
        xy = np.asarray(mesh.vertices)[:, :2]
        assert shapely.contains_xy(S.buffer(4 * grid + 1e-9), xy[:, 0], xy[:, 1]).all(), \
            b["name"]
    assert flat["lines"]["cut"] == 1 and flat["glue"]["built"] is False


# --- traced outline (docs/plans/2026-12-01-traced-outline-and-hole.md, Task 6) -------------


@pytest.fixture(scope="module")
def traced_build(tmp_path_factory):
    """A trace plan (tests/test_colors.py's soft_cartoon with no pupil, so the line color
    is appended, at TRACE_CONFIG) and its colored flat, with every trace_line call
    (preview, then build) and every classify_fine call captured. Both stages reach
    trace_line through tdmg.color_trace.traced_fine, which looks it up in the module, and
    classify_fine through trace_maps (or trace_line without maps), the same way."""
    from test_colors import TRACE_CONFIG, soft_cartoon
    root = tmp_path_factory.mktemp("traced")
    sel = write_sel(root / "sel", soft_cartoon(pupil=False),
                    SelectionSpec(keep_at=((30, 70),)))
    cfg = root / "c.yaml"
    cfg.write_bytes(TRACE_CONFIG)
    maps, classified = [], []
    real_line, real_classify = ct.trace_line, ct.classify_fine

    def line(*a, **k):
        maps.append(real_line(*a, **k))
        return maps[-1]

    def classify(*a, **k):
        classified.append(real_classify(*a, **k))
        return classified[-1]
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(ct, "trace_line", line)
        mp.setattr(ct, "classify_fine", classify)
        plan = make_colors(sel, root / "colors", width_mm=11.0, flags=dict(NO_FLAGS),
                           config_path=cfg, rules=RULES, printer=A1)
        n_plan = len(classified)
        rec = make_colored_flat(sel, root / "colors", root / "out", thickness_mm=3.0)
    # classified: the calls during make_colored_flat alone.
    return plan, rec, root, maps, classified[n_plan:]


def test_the_build_uses_exactly_the_previewed_fine_map(traced_build):
    _, _, _, maps, _ = traced_build
    preview, build = maps
    assert np.array_equal(preview.fine, build.fine)
    assert (preview.drawn_px, preview.grown_px, preview.edge_px, preview.cleaned_px) == \
        (build.drawn_px, build.grown_px, build.edge_px, build.cleaned_px)


def test_the_build_reuses_the_verify_rebuilds_maps(traced_build):
    # During make_colored_flat: one classification, verify_colors' rebuild's; the build
    # adds none (it takes the rebuild's maps, VerifiedColors.trace_maps).
    _, _, _, _, classified = traced_build
    assert len(classified) == 1


def test_a_trace_error_in_the_build_is_refused(traced_build, tmp_path):
    _, _, root, _, _ = traced_build

    def fail(*a, **k):
        raise ct.TraceError("made up")
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(cf, "traced_fine", fail)
        with pytest.raises(ColoredFlatError, match=r"^outlines: trace: made up$"):
            make_colored_flat(root / "sel", root / "colors", tmp_path / "out",
                              thickness_mm=3.0)
    assert not (tmp_path / "out").exists()


def test_a_trace_plan_verified_without_maps_is_refused(traced_build, tmp_path):
    # A wiring fault (verify_colors keeps its rebuild's maps under trace) is refused, not
    # repaired by making the maps again.
    _, _, root, _, _ = traced_build
    real = cf.verify_colors
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(cf, "verify_colors",
                   lambda *a, **k: dataclasses.replace(real(*a, **k), trace_maps=None))
        with pytest.raises(ColoredFlatError, match="verify_colors gave no trace maps"):
            make_colored_flat(root / "sel", root / "colors", tmp_path / "out",
                              thickness_mm=3.0)


def test_the_traced_line_is_an_inlay_and_there_is_no_glue_route(traced_build):
    plan, rec, root, maps, _ = traced_build
    li = plan["trace"]["line_index"]
    assert plan["trace"]["appended"] is True
    bodies = {b["index"]: b for b in rec["bodies"] if b["route"] == "ams"}
    assert li in bodies and bodies[li]["top_area_mm2"] > 0
    assert rec["glue"]["built"] is False and "outlines: trace" in rec["glue"]["reason"]
    assert rec["glue"]["reason"] == cf.TRACE_GLUE_NOT_BUILT
    assert "parts.png" not in rec["outputs"]
    assert not list((root / "out").glob("glue-*"))
    assert rec["required_checks"] == sorted(cf.COLORED_REQUIRED_CHECKS - cf.GLUE_ONLY_CHECKS)
    build = maps[1]
    assert rec["trace"] == {
        "method": plan["trace"]["method"], "line_index": li,
        "line_hex": plan["trace"]["line_hex"],
        "traced_width_mm": plan["trace"]["traced_width_mm"],
        "grow_mm": plan["trace"]["grow_mm"],
        "edge_width_mm": plan["trace"]["edge_width_mm"], "drawn_px": build.drawn_px,
        "grown_px": build.grown_px, "edge_px": build.edge_px,
        "cleaned_px": build.cleaned_px}
    assert rec["trace"]["drawn_px"] > 0
    # The cartoon's black outline runs along the model's edge, so the edge widens it.
    assert rec["trace"]["edge_px"] > 0


def test_top_png_shows_the_line_where_regions_png_does(traced_build):
    plan, _, root, _, _ = traced_build
    line = tuple(plan["palette"][plan["trace"]["line_index"]]["rgb"])
    top = _png(root / "out" / "top.png")
    for row in (30, 50, 70):
        assert tuple(top[row * P + 1, 60 * P + 1]) == line


def test_a_record_without_trace_has_no_trace_block(tmp_path):
    sel = write_sel(tmp_path / "sel")
    write_plan(sel, tmp_path / "colors")
    rec = make_colored_flat(sel, tmp_path / "colors", tmp_path / "out", thickness_mm=3.0)
    assert "trace" not in rec


# --- hanging hole (docs/plans/2026-12-01-traced-outline-and-hole.md, Task 11) --------------

@pytest.fixture(scope="module")
def holed(plan, tmp_path_factory):
    """One run with hole_mm 5, with the region color_regions was given captured."""
    sel, colors, _ = plan
    out = tmp_path_factory.mktemp("holed") / "out"
    captured = {}
    regions = cf.color_regions

    def capture(fine, supersample, transform, region, **kw):
        captured["region"] = region
        return regions(fine, supersample, transform, region, **kw)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(cf, "color_regions", capture)
        rec = make_colored_flat(sel, colors, out, thickness_mm=3.0, hole_mm=5.0)
    return rec, out, captured


def test_the_hole_is_recorded_and_in_the_identity(holed, made):
    rec, _, _ = holed
    h = rec["hole"]
    assert h["diameter_mm"] == 5.0 and h["clearance_mm"] >= 0.9
    assert h["centre_mm"][1] > h["balance_point_mm"][1]
    assert h["centre_mm"][0] == pytest.approx(h["balance_point_mm"][0], abs=1e-9)
    assert rec["identity"]["params"]["hole"]["diameter_mm"] == 5.0
    assert rec["identity"]["params"]["hole"]["wall_mm"] == {
        "value": RULES["fdm.wall.min_thickness"].default, "rule": "fdm.wall.min_thickness"}
    # The rule's depth conditions are recorded with it (Codex review 2026-12-01, round 3,
    # research/reviews/2026-12-01-traced-outline-and-hole/, finding 1).
    cond = RULES["fdm.hole.min_diameter"].conditions
    assert rec["identity"]["params"]["hole"]["min_diameter_mm"] == {
        "value": RULES["fdm.hole.min_diameter"].default, "rule": "fdm.hole.min_diameter",
        "conditions": {"hole_depth_min_mm": float(cond["hole_depth_min_mm"]),
                       "hole_depth_max_mm": float(cond["hole_depth_max_mm"])}}
    assert "hole" not in made[0] and "hole" not in made[0]["identity"]["params"]
    assert rec["colorflat_id"] != made[0]["colorflat_id"]
    # The centre and the balance point in source pixels, by the record's transform.
    t = rec["transform"]
    s, x0, y1 = t["scale_mm_per_px"], t["x0_px"], t["y1_px"]
    for mm, px in ((h["centre_mm"], h["centre_px"]),
                   (h["balance_point_mm"], h["balance_point_px"])):
        assert px == pytest.approx([mm[0] / s + x0, y1 - mm[1] / s])
    assert h["rules"] == {"fdm.wall.min_thickness": 0.9, "fdm.hole.min_diameter": 2.0}
    assert h["segments"] == cf.HOLE_SEGMENTS and h["method"] == "balance-vertical/1"


def test_the_hole_is_cut_from_the_region_before_the_colors(holed):
    rec, _, captured = holed
    region = captured["region"]
    centre = shapely.Point(rec["hole"]["centre_mm"])
    assert not region.intersects(centre)
    assert any(shapely.Polygon(r).contains(centre)
               for p in shapely.get_parts(region) for r in p.interiors)


def test_every_body_has_the_hole_and_the_hole_checks_pass(holed, made):
    rec, out, _ = holed
    centre = rec["hole"]["centre_mm"]
    assert _covers_xy(_stl_mesh(made[1] / "ams-base.stl"), centre)      # without the hole
    for b in rec["bodies"]:
        # No triangle of any body covers the centre seen from above (trimesh's contains
        # needs rtree, which is not installed): every body is a prism, so the centre is in
        # no body.
        assert not _covers_xy(_stl_mesh(out / b["file"]), centre), b["file"]
    checks = {c["id"]: c for c in rec["assembly"]["ams"]}
    assert checks["F2.hole_diameter"]["status"] == "PASS"
    assert checks["F2.hole_diameter"]["measured"] >= 5.0
    assert checks["F2.hole_diameter"]["rule"] == "fdm.hole.min_diameter"
    assert checks["F3.hole_wall"]["status"] == "PASS"
    assert checks["F3.hole_wall"]["measured"] >= 0.9
    assert checks["F3.hole_wall"]["rule"] == "fdm.wall.min_thickness"
    assert {"F2.hole_diameter", "F3.hole_wall"} <= set(rec["required_checks"])
    assert rec["required_checks"] == sorted(cf.colored_required_checks(True, True))
    assert not {"F2.hole_diameter", "F3.hole_wall"} & {
        c["id"] for c in rec["assembly"]["glue"]}


def _covers_xy(mesh, point):
    """Whether some triangle of mesh, projected on the xy plane, holds point (closed)."""
    tri = np.asarray(mesh.triangles)[:, :, :2]
    p = np.asarray(point, dtype=np.float64)
    a, b, c = tri[:, 0], tri[:, 1], tri[:, 2]

    def cross(u, v, w):
        return (v[:, 0] - u[:, 0]) * (w[1] - u[:, 1]) - (v[:, 1] - u[:, 1]) * (w[0] - u[:, 0])

    d1, d2, d3 = cross(a, b, p), cross(b, c, p), cross(c, a, p)
    area = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    flat = area != 0
    inside = ((d1 >= 0) & (d2 >= 0) & (d3 >= 0)) | ((d1 <= 0) & (d2 <= 0) & (d3 <= 0))
    return bool((flat & inside).any())


def test_covers_xy_sees_a_body():
    box = trimesh.creation.box(extents=(2, 2, 1))
    assert _covers_xy(box, (0.5, 0.5)) and not _covers_xy(box, (1.5, 0.0))


def test_the_required_set_adds_the_hole_checks_only_with_a_hole():
    for glue in (True, False):
        base = COLORED_REQUIRED_CHECKS if glue else COLORED_REQUIRED_CHECKS - GLUE_ONLY_CHECKS
        assert cf.colored_required_checks(glue, False) == base
        assert cf.colored_required_checks(glue, True) == base | cf.HOLE_CHECKS
    assert cf.HOLE_CHECKS == {"F2.hole_diameter", "F3.hole_wall"}


def test_a_hole_outside_the_rules_depth_is_unknown(plan, tmp_path):
    sel, colors, _ = plan
    rec = make_colored_flat(sel, colors, tmp_path / "o", thickness_mm=1.5, hole_mm=5.0)
    checks = {c["id"]: c for c in rec["assembly"]["ams"]}
    assert checks["F2.hole_diameter"]["status"] == "UNKNOWN"
    assert checks["F2.hole_diameter"]["measured"] >= 5.0
    assert "1.5 mm deep" in checks["F2.hole_diameter"]["note"]
    assert checks["F3.hole_wall"]["status"] == "PASS"
    assert rec["verdict"] == "NOT CERTIFIED"


def test_a_hole_too_big_is_refused_naming_the_largest(plan, tmp_path):
    # The test plan's outline is about 60 mm square, so the largest hole that fits is
    # about 57.9 mm (measured 2026-12-02); the plan's 55 mm fits.
    sel, colors, _ = plan
    with pytest.raises(ColoredFlatError, match="the hanging hole: .*largest that fits there is"):
        make_colored_flat(sel, colors, tmp_path / "o", thickness_mm=3.0, hole_mm=59.0)
    assert not (tmp_path / "o").exists()


@dataclasses.dataclass(frozen=True)
class _Cells:
    """What hole_checks reads of a Cells: the gridded silhouette."""
    silhouette: object


def _ring_cells(hole_radius, centre=(0.0, 0.0)):
    """A 20 mm square with a round hole of hole_radius at centre."""
    hole = shapely.Point(centre).buffer(hole_radius, quad_segs=16)
    return _Cells(shapely.box(-10, -10, 10, 10).difference(hole))


@dataclasses.dataclass(frozen=True)
class _Placement:
    """What hole_checks reads of a HolePlacement."""
    centre_mm: tuple = (0.0, 0.0)
    diameter_mm: float = 5.0


def _placement(centre=(0.0, 0.0)):
    return _Placement(centre)


def test_hole_checks_measure_the_gridded_silhouette():
    checks = {c.id: c for c in cf.hole_checks(_ring_cells(3.0), _placement(), 3.0, RULES)}
    assert checks["F2.hole_diameter"].status == "PASS"
    assert checks["F2.hole_diameter"].measured == pytest.approx(6.0, abs=0.02)
    assert checks["F2.hole_diameter"].threshold == 2.0
    assert checks["F3.hole_wall"].status == "PASS"
    assert checks["F3.hole_wall"].measured == pytest.approx(7.0, abs=0.02)
    assert checks["F3.hole_wall"].threshold == 0.9


def test_hole_checks_fail_a_thin_wall_and_a_small_hole():
    thin = {c.id: c for c in cf.hole_checks(_ring_cells(3.0, (6.5, 0.0)),
                                            _placement((6.5, 0.0)), 3.0, RULES)}
    assert thin["F3.hole_wall"].status == "FAIL"
    assert thin["F3.hole_wall"].measured == pytest.approx(0.5, abs=0.02)
    small = {c.id: c for c in cf.hole_checks(_ring_cells(0.9), _placement(), 3.0, RULES)}
    assert small["F2.hole_diameter"].status == "FAIL"


@pytest.mark.parametrize("depth, status", [(1.99, "UNKNOWN"), (2.0, "PASS"), (6.0, "PASS"),
                                           (6.01, "UNKNOWN")])
def test_hole_diameter_is_unknown_outside_the_rules_depths(depth, status):
    checks = {c.id: c for c in cf.hole_checks(_ring_cells(3.0), _placement(), depth, RULES)}
    assert checks["F2.hole_diameter"].status == status
    assert checks["F3.hole_wall"].status == "PASS"


def test_hole_checks_use_the_conditions_they_are_given():
    # The conditions recorded in identity.params.hole decide, not today's rule.
    cond = {"hole_depth_min_mm": 3.5, "hole_depth_max_mm": 6.0}
    checks = {c.id: c for c in cf.hole_checks(_ring_cells(3.0), _placement(), 3.0, RULES,
                                              conditions=cond)}
    assert checks["F2.hole_diameter"].status == "UNKNOWN"
    assert "3.5 to 6 mm" in checks["F2.hole_diameter"].note


def test_a_hole_not_in_the_model_fails_both_checks():
    cells = _Cells(shapely.box(-10, -10, 10, 10))
    checks = cf.hole_checks(cells, _placement(), 3.0, RULES)
    assert [(c.id, c.status) for c in checks] == [("F2.hole_diameter", "FAIL"),
                                                  ("F3.hole_wall", "FAIL")]
    assert all("the hole is not in the model" in c.note for c in checks)


def test_top_png_shows_the_hole_as_background(holed, made):
    rec, out, _ = holed
    row, col = _preview_px(rec["hole"]["centre_mm"], rec["transform"])
    top = _png(out / "top.png")
    assert tuple(top[int(row), int(col)]) in {(112,) * 3, (144,) * 3}   # BACKGROUND_SHADES
    # The same pixel of the model without the hole (same plan, same transform) is a color.
    assert made[0]["transform"] == rec["transform"]
    plain = _png(made[1] / "top.png")
    assert tuple(plain[int(row), int(col)]) in {tuple(p["rgb"]) for p in rec["palette"]}


def test_top_png_has_a_hole_row_only_with_a_hole(made, holed, monkeypatch):
    rows = []
    strip = cf._with_strip
    monkeypatch.setattr(cf, "_with_strip", lambda image, r, w: rows.append(r) or
                        strip(image, r, w))
    rec, out, captured, sel = made
    shape = read_selection(sel).mask.shape
    ams = [b for b in rec["bodies"] if b["route"] == "ams"]
    plain = cf.top_image(captured["color_cells"], rec["palette"], rec["transform"], shape,
                         ams, SKIN)
    assert png_bytes(plain) == (out / "top.png").read_bytes()
    h = holed[0]["hole"]
    cf.top_image(captured["color_cells"], rec["palette"], rec["transform"], shape, ams,
                 SKIN, hole=h)
    text = cf.HOLE_ROW.format(d=5.0, x=h["centre_mm"][0], y=h["centre_mm"][1],
                              c=h["clearance_mm"], w=0.9)
    assert (None, text) not in rows[0] and rows[1][-2] == (None, text)
    assert text.startswith("hanging hole: 5 mm through, centre (")


def test_slice_accepts_a_holed_record(holed):
    # tdmg slice's read_colored accepts the required set with the hole checks
    # (tests/test_color_slice.py slices a holed folder with the fake slicer).
    record, _, _ = read_colored(holed[1])
    assert {"F2.hole_diameter", "F3.hole_wall"} <= set(record["required_checks"])


# --- the hole's rim (docs/plans/2026-12-01-hanging-hole-design.md, "Addendum 2026-12-02:
# the colors at the hole's edge") ---------------------------------------------------------

def _rim_run(sel, colors, out, hole_mm):
    """make_colored_flat with every clean_rim call's input fine map and result captured."""
    calls = []
    real = cf.clean_rim

    def capture(fine, *a, **k):
        calls.append((np.array(fine), real(fine, *a, **k)))
        return calls[-1][1]
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(cf, "clean_rim", capture)
        rec = make_colored_flat(sel, colors, out, thickness_mm=3.0, hole_mm=hole_mm)
    return rec, calls


def test_the_rim_is_cleaned_near_the_hole_only_and_recorded(plan, tmp_path):
    sel, colors, _ = plan
    rec, calls = _rim_run(sel, colors, tmp_path / "out", 5.0)
    assert len(calls) == 1
    before, rim = calls[0]
    r0, r1, c0, c1 = rim.window
    changed = rim.fine != before
    assert not changed[:r0].any() and not changed[r1:].any()
    assert not changed[:, :c0].any() and not changed[:, c1:].any()
    block = rec["hole"]["rim"]
    # The rim's opening is the larger of flat.sliver.opening_width and
    # color.outline.trace_edge_width, for every plan (controller's decision 2026-12-02);
    # the halo's is flat.sliver.opening_width.
    opening = max(RULES["flat.sliver.opening_width"].default,
                  RULES["color.outline.trace_edge_width"].default)
    assert opening == 0.55
    mm_per_px = _plan_mm_per_px(colors)
    assert block == {"method": "hole-rim/1", "opening_mm": opening,
                     "opening_px": opening / mm_per_px, "halo_opening_px": 0.4 / mm_per_px,
                     "edge_width_px": None, "reach_px": rim.reach_px,
                     "halo_px": rim.halo_px, "halo_cleaned_px": rim.halo_cleaned_px,
                     "widened_px": 0, "cleaned_px": rim.cleaned_px, "checked": True}
    # The rim's method and what binds its pixel widths (Codex's review, Medium 2).
    assert rec["identity"]["params"]["hole"]["rim"] == {
        "method": "hole-rim/1", "mm_per_px": mm_per_px,
        "supersample": rec["identity"]["params"]["supersample"],
        "opening_mm": {"value": opening,
                       "rules": {"flat.sliver.opening_width": 0.4,
                                 "color.outline.trace_edge_width": 0.55}},
        "halo_opening_mm": {"value": 0.4, "rule": "flat.sliver.opening_width"}}


def test_no_rim_without_a_hole(plan, tmp_path):
    sel, colors, _ = plan
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(cf, "clean_rim", lambda *a, **k: pytest.fail("clean_rim called"))
        rec = make_colored_flat(sel, colors, tmp_path / "out", thickness_mm=3.0)
    assert "hole" not in rec


def _plan_mm_per_px(colors):
    import json
    return json.loads((colors / "colors.json").read_bytes())["mm_per_px"]


def test_a_traced_line_meeting_the_hole_is_widened_at_the_rim(traced_build, tmp_path):
    plan, _, root, _, _ = traced_build
    seen = []
    real = cf.clean_rim

    def capture(fine, *a, **k):
        seen.append(k)
        return real(fine, *a, **k)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(cf, "clean_rim", capture)
        rec = make_colored_flat(root / "sel", root / "colors", tmp_path / "out",
                                thickness_mm=3.0, hole_mm=2.0)
    (kw,) = seen
    assert kw["line_index"] == plan["trace"]["line_index"]
    assert kw["edge_px"] == plan["trace"]["edge_width_px"]
    block = rec["hole"]["rim"]
    assert block["edge_width_px"] == plan["trace"]["edge_width_px"]
    assert block["widened_px"] > 0          # the cartoon's outline meets this hole
    assert rec["trace"]["edge_width_mm"] == 0.55


def test_top_png_away_from_the_hole_is_the_unholed_build_s(traced_build, tmp_path):
    # top.png equals regions.png's map away from the hole: it equals the build without a
    # hole (whose top.png shows the previewed map) beyond the rim's halo.
    _, _, root, _, _ = traced_build
    rec = make_colored_flat(root / "sel", root / "colors", tmp_path / "out",
                            thickness_mm=3.0, hole_mm=2.0)
    height = Image.open(root / "sel" / "mask.png").size[1]    # the legend strip is below
    a = _png(root / "out" / "top.png")[:height * P]
    b = _png(tmp_path / "out" / "top.png")[:height * P]
    assert a.shape == b.shape
    differ = (a != b).any(axis=2)
    assert differ.any()
    h = rec["hole"]
    cx, cy = h["centre_px"]
    s = rec["identity"]["params"]["supersample"]
    # + 1 source px for the storage grid and the display sampling.
    reach_src = (h["circumradius_mm"] / rec["transform"]["scale_mm_per_px"]
                 + h["rim"]["halo_px"] / s + 1.0)
    yy, xx = np.nonzero(differ)
    assert (np.hypot((xx + 0.5) / P - cx, (yy + 0.5) / P - cy) <= reach_src).all()


def test_a_rim_that_fails_its_postcondition_is_refused_in_plain_words(plan, tmp_path):
    # tdmg.hole_rim.check_thin (Codex's second review of the fixes; the controller's
    # decision 2026-12-03): the build stops, nothing is written, and the message says
    # where in model mm and what to try.
    from tdmg.hole_rim import RimCheckError
    sel, colors, _ = plan

    def fail(fine, s, **kw):
        raise RimCheckError("made up", (400, 800))
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(cf, "clean_rim", fail)
        with pytest.raises(ColoredFlatError) as e:
            make_colored_flat(sel, colors, tmp_path / "out", thickness_mm=3.0, hole_mm=5.0)
    msg = str(e.value)
    assert msg.startswith("the cleanup around the hanging hole would leave a color piece "
                          "too thin to print, at (")
    assert msg.endswith(" mm; try another hole diameter")
    assert not (tmp_path / "out").exists()
