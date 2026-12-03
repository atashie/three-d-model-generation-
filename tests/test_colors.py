"""tdmg.colors.make_colors and the shared selection reader
(docs/plans/2026-11-11-color-palette.md, Decisions 1, 2, 6, 7 and Task 6)."""

import copy
import dataclasses
import hashlib
import json
import math
import re
import shutil
import time

import cv2
import numpy as np
import pytest
from PIL import Image
from scipy import ndimage
from selection_fixtures import LINE_COLS, LINE_ROWS, lined_disc, roadie_like

import tdmg.color_plan
import tdmg.colors
from tdmg.color import (
    CLEANUP_METHOD,
    METHOD,
    OUTSIDE,
    clean_regions,
    printable_limits_px,
    quantize,
)
from tdmg.color_lines import GAPS_METHOD, LINES_METHOD
from tdmg.color_outline import (
    KEEP_NO_EFFECT_NOTE,
    KEEP_RATIO_RULE,
    KEEP_WIDTH_RULE,
    OUTLINE_METHOD,
    SHADE_CHROMA_RULE,
    SHADE_HUE_RULE,
    SHADE_METHOD,
    THIN_SHARE_RULE,
    handle_outlines,
)
from tdmg.color_trace import BLUR_RULE, EDGE_RULE, TRACE_METHOD, WIDTH_PERCENTILE_RULE
from tdmg.colors import (
    COLORS_ALGORITHM_VERSION,
    GAP_DISPLAY_RGB,
    GAPS_NONE_FOUND,
    GAPS_NOTE,
    LABELS_OUTSIDE,
    OUTER_OUTLINE,
    OUTPUT_FILES,
    PREVIEW_SCALE,
    REMOVE_RECORD_SCHEMA,
    ROW_PX,
    UNRENDERED_FIELDS,
    ColorsError,
    colors_id,
    colors_identity,
    cut_recorded_lines,
    draw_recorded_lines,
    extracted_swatch_box,
    lines_legend,
    lines_notice,
    make_colors,
    mask_mm_per_px,
    not_ready_reason,
    swatch_box,
    trace_legend,
)
from tdmg.colors_verify import VerifiedColors, verify_colors
from tdmg.flat import mask_outline, to_model
from tdmg.profiles import load_printer
from tdmg.rules import load_rules
from tdmg.selection import (
    Intake,
    SelectionError,
    SelectionSpec,
    pixels_sha256,
    read_selection,
    select_subject,
    write_selection,
)
from tdmg.smoothing import LABELS_METHOD, SUPERSAMPLE, smooth_labels

RULES = load_rules()
A1 = load_printer("bambu-a1")
NO_FLAGS = {"colors": None, "edges": None, "base": None}
TOP_KEYS = {"schema", "tdmg_version", "algorithm", "colors_id", "identity", "input",
            "settings", "regions_pixels_sha256",
            "width_mm", "mm_per_px", "printer", "limits", "palette", "base_index",
            "quantize", "cleanup", "smoothing", "methods", "preview", "outputs",
            "environment", "review",
            "ready", "not_ready_reason", "extraction", "outline", "merges", "shade_pairs"}
# The settings at their defaults, as recorded, and their sources.
DEFAULT_SETTINGS = {"colors": 4, "extract": 6, "edges": "smooth", "base": "auto",
                    "outlines": "drop", "outline_color": "auto", "merge": [],
                    "outline_width_mm": 0.5}
DEFAULT_SOURCES = {"colors": "profile", "extract": "rule", "edges": "default",
                   "base": "default", "outlines": "default", "outline_color": "default",
                   "merge": "default", "outline_width_mm": "rule"}


def write_sel(folder, rgba=None, spec=None):
    rgba = roadie_like() if rgba is None else rgba
    intake = Intake(rgba, "f" * 64, pixels_sha256(rgba), False, "x.png")
    write_selection(intake, select_subject(intake, spec or SelectionSpec()), folder)
    return folder


def run(sel, out, *, width_mm=60.0, flags=None, config_path=None, rules=RULES, printer=A1,
        **kw):
    return make_colors(sel, out, width_mm=width_mm, flags={**NO_FLAGS, **(flags or {})},
                       config_path=config_path, rules=rules, printer=printer, **kw)


@pytest.fixture(scope="module")
def sel(tmp_path_factory):
    return write_sel(tmp_path_factory.mktemp("sel") / "roadie")


@pytest.fixture(scope="module")
def done(sel, tmp_path_factory):
    out = tmp_path_factory.mktemp("colors") / "out"
    return run(sel, out), out


# --- the shared selection reader ------------------------------------------------------

def test_read_selection_returns_the_verified_record_mask_and_cutout(sel):
    v = read_selection(sel, cutout=True)
    rgba = np.array(Image.open(sel / "cutout.png"))
    assert v.record == json.loads((sel / "selection.json").read_bytes())
    assert v.record_sha256 == hashlib.sha256((sel / "selection.json").read_bytes()).hexdigest()
    assert v.mask.dtype == np.bool_ and (v.mask == (rgba[..., 3] == 255)).all()
    assert (v.cutout_rgb == rgba[..., :3]).all()
    assert v.cutout_pixels_sha256 == pixels_sha256(rgba)
    assert not v.mask.flags.writeable and not v.cutout_rgb.flags.writeable


def test_read_selection_without_cutout_does_not_read_it(sel, tmp_path):
    d = _copy(sel, tmp_path)
    (d / "cutout.png").unlink()
    v = read_selection(d)
    assert v.cutout_rgb is None and v.cutout_pixels_sha256 is None
    with pytest.raises(SelectionError, match="cutout.png not found"):
        read_selection(d, cutout=True)


def _copy(src, tmp_path, name="sel"):
    return shutil.copytree(src, tmp_path / name)


def test_tampered_cutout_is_refused(sel, tmp_path):
    d = _copy(sel, tmp_path)
    rgba = np.array(Image.open(d / "cutout.png"))
    rgba[100, 100, :3] = (1, 2, 3)
    Image.fromarray(rgba).save(d / "cutout.png")
    with pytest.raises(SelectionError, match="cutout.png does not match selection.json"):
        read_selection(d, cutout=True)
    with pytest.raises(ColorsError, match="cutout.png does not match selection.json"):
        run(d, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_cutout_whose_alpha_differs_from_the_mask_is_refused(sel, tmp_path):
    # The record's outputs hash is edited to match, so only the alpha check can catch it.
    d = _copy(sel, tmp_path)
    rgba = np.array(Image.open(d / "cutout.png"))
    rgba[0, 0, 3] = 255 - rgba[0, 0, 3]
    Image.fromarray(rgba).save(d / "cutout.png")
    rec = json.loads((d / "selection.json").read_bytes())
    rec["outputs"]["cutout.png"] = hashlib.sha256((d / "cutout.png").read_bytes()).hexdigest()
    (d / "selection.json").write_bytes(json.dumps(rec).encode())
    with pytest.raises(SelectionError, match="cutout.png's transparency does not match"):
        read_selection(d, cutout=True)


def test_tampered_mask_is_refused(sel, tmp_path):
    d = _copy(sel, tmp_path)
    m = np.array(Image.open(d / "mask.png"))
    m[0, 0] = 255 - m[0, 0]
    Image.fromarray(m).save(d / "mask.png")
    with pytest.raises(ColorsError, match="mask.png does not match selection.json"):
        run(d, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_edited_record_is_refused(sel, tmp_path):
    d = _copy(sel, tmp_path)
    rec = json.loads((d / "selection.json").read_bytes())
    rec["controls"]["alpha_min"]["value"] = 200
    (d / "selection.json").write_bytes(json.dumps(rec).encode())
    with pytest.raises(ColorsError, match="selection_id does not match"):
        run(d, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_record_without_a_cutout_hash_is_refused(sel, tmp_path):
    d = _copy(sel, tmp_path)
    rec = json.loads((d / "selection.json").read_bytes())
    del rec["outputs"]["cutout.png"]
    (d / "selection.json").write_bytes(json.dumps(rec).encode())
    with pytest.raises(SelectionError, match="outputs.cutout.png"):
        read_selection(d, cutout=True)
    read_selection(d)          # flat's path does not need it


def test_not_a_selection_folder_is_refused(tmp_path):
    (tmp_path / "empty").mkdir()
    with pytest.raises(ColorsError, match="selection.json"):
        run(tmp_path / "empty", tmp_path / "out")


# --- the record -----------------------------------------------------------------------

def test_outputs_and_record_schema(done, sel):
    rec, out = done
    assert sorted(p.name for p in out.iterdir()) == sorted([*OUTPUT_FILES, "colors.json"])
    assert json.loads((out / "colors.json").read_bytes()) == rec
    assert set(rec) == TOP_KEYS
    assert rec["schema"] == REMOVE_RECORD_SCHEMA == "tdmg.colors/4"
    assert rec["algorithm"] == COLORS_ALGORITHM_VERSION == "colors-2"
    for name in OUTPUT_FILES:
        assert rec["outputs"][name] == hashlib.sha256((out / name).read_bytes()).hexdigest()
    assert set(rec["outputs"]) == set(OUTPUT_FILES)
    regions = np.array(Image.open(out / "regions.png"))
    assert rec["regions_pixels_sha256"] == pixels_sha256(regions)
    v = read_selection(sel, cutout=True)
    assert rec["input"] == {
        "selection_id": v.record["selection_id"], "selection_json_sha256": v.record_sha256,
        "cutout_pixels_sha256": v.cutout_pixels_sha256,
        "mask_pixels_sha256": v.record["mask_pixels_sha256"],
        "width_px": v.mask.shape[1], "height_px": v.mask.shape[0]}
    assert rec["settings"] == {"settings": DEFAULT_SETTINGS, "sources": DEFAULT_SOURCES,
                               "config_sha256": None}
    assert rec["width_mm"] == 60.0
    assert rec["printer"] == "bambu-a1"
    assert set(rec["limits"]) == {"min_width_px", "min_area_px", "mm_per_px",
                                  "opening_width_mm", "island_area_mm2",
                                  "nozzle_diameter_mm", "opening_rule", "island_rule"}
    assert rec["limits"]["opening_rule"] == "flat.sliver.opening_width"
    assert rec["limits"]["mm_per_px"] == rec["mm_per_px"]
    assert rec["methods"] == {"colors": "colors-2", "quantize": METHOD,
                              "outline": OUTLINE_METHOD, "shade": SHADE_METHOD,
                              "cleanup": CLEANUP_METHOD, "labels": LABELS_METHOD}
    assert set(rec["quantize"]) == {"iterations", "converged", "n_requested",
                                    "n_distinct_colors", "dropped", "palette_hex"}
    assert set(rec["cleanup"]) == {"passes", "cap_hit", "thin_pixels_reassigned",
                                   "thin_pixels_left", "thin_returned", "no_core",
                                   "pieces_merged", "pixels_changed", "moved", "dropped_hex",
                                   "kept_pieces", "kept_area_px"}
    assert rec["smoothing"] == {"sigma_px": 2.5, "edge_rule": "flat.smooth.sigma_px",
                                "supersample": SUPERSAMPLE,
                                "vanished": []}
    assert rec["base_index"] == 0
    pal = rec["palette"]
    assert [p["index"] for p in pal] == list(range(len(pal)))
    assert [p["base"] for p in pal] == [True] + [False] * (len(pal) - 1)
    assert set(pal[0]) == {"index", "hex", "rgb", "lab", "share", "count", "base"}
    assert math.isclose(sum(p["share"] for p in pal), 1.0)
    assert sum(p["count"] for p in pal) == int(v.mask.sum())
    counts = [p["count"] for p in pal]
    assert counts == sorted(counts, reverse=True)
    assert "python" in rec["environment"] and "scipy" in rec["environment"]
    assert "regions.png" in rec["review"]
    assert rec["preview"]["outer_outline"] == OUTER_OUTLINE


def test_preview_legend_says_the_outline_is_smoothed_and_how_to_choose_the_base():
    assert OUTER_OUTLINE.startswith("outer outline: smoothed as the model will be built")
    assert "grey checker: background" in OUTER_OUTLINE
    assert tdmg.colors.BASE_HINT == ("base: auto = the largest color (index 0); set base: N "
                                     "in the config file to choose another")
    assert tdmg.colors.legend_rows("smooth")[1:] == [OUTER_OUTLINE, tdmg.colors.BASE_HINT,
                                                     tdmg.colors.FINAL_HEADING]


def test_the_record_matches_the_library_functions(done, sel):
    rec, out = done
    v = read_selection(sel, cutout=True)
    q = quantize(v.cutout_rgb, v.mask, 6)
    limits = printable_limits_px(rec["mm_per_px"], RULES, A1)
    outlined, _ = handle_outlines(q, outline_color="auto", outlines="drop", limits=limits,
                                  rules=RULES)
    cleaned, log = clean_regions(outlined, limits)
    assert [p["hex"] for p in rec["palette"]] == list(cleaned.hex)
    assert rec["quantize"]["palette_hex"] == list(q.hex)
    assert rec["cleanup"]["pixels_changed"] == log.pixels_changed
    assert rec["cleanup"]["moved"] == [list(m) for m in log.moved]
    labels = np.array(Image.open(out / "labels.png"))
    assert labels.dtype == np.uint8 and labels.shape == v.mask.shape
    want = np.where(cleaned.labels == OUTSIDE, LABELS_OUTSIDE, cleaned.labels)
    assert (labels == want).all()
    assert ((labels == LABELS_OUTSIDE) == ~v.mask).all()


def test_mm_per_px_is_flats_exact_outline_scale(sel):
    v = read_selection(sel)
    _, transform = to_model(mask_outline(v.mask), 60.0)
    assert mask_mm_per_px(v.mask, 60.0) == transform["scale_mm_per_px"]
    m = np.zeros((5, 9), bool)
    m[1, 2] = m[3, 6] = True
    assert mask_mm_per_px(m, 10.0) == 10.0 / 5


@pytest.mark.parametrize("width", [0, -1, math.nan, math.inf, True, "60"])
def test_bad_width_is_refused(sel, tmp_path, width):
    with pytest.raises(ColorsError, match="width_mm"):
        run(sel, tmp_path / "out", width_mm=width)
    assert not (tmp_path / "out").exists()


def test_existing_non_empty_out_is_refused(sel, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "x.txt").write_text("x")
    with pytest.raises(ColorsError, match="not empty"):
        run(sel, out)
    assert sorted(p.name for p in out.iterdir()) == ["x.txt"]


def test_empty_out_folder_is_used(sel, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    run(sel, out)
    assert (out / "colors.json").is_file()


# --- colors_id ------------------------------------------------------------------------

def _id(sel, tmp_path, name, monkeypatch=None, **kw):
    if monkeypatch is None:
        return run(sel, tmp_path / name, **kw)["colors_id"]
    # A different outline method (as Task 7c will bring) changes the id.
    real = tdmg.color_plan.handle_outlines

    def other(q, **k):
        out, res = real(q, **k)
        return out, dataclasses.replace(res, method="outline-other/1")
    with monkeypatch.context() as m:
        m.setattr(tdmg.color_plan, "handle_outlines", other)
        return run(sel, tmp_path / name, **kw)["colors_id"]


def test_colors_id_is_reproducible_and_recomputable(done, sel, tmp_path):
    rec, _ = done
    assert _id(sel, tmp_path, "again") == rec["colors_id"]
    assert len(rec["colors_id"]) == 64


def test_colors_id_changes_with_each_identity_input(done, sel, tmp_path, monkeypatch):
    base = done[0]["colors_id"]
    rules = copy.deepcopy(RULES)
    rid = "flat.sliver.opening_width"
    # Below the default outline_width_mm (0.5 mm) and line_width_mm (0.41 mm), which must
    # stay wider than it.
    rules[rid] = rules[rid].model_copy(update={"default": 0.405})
    sigma_rules = copy.deepcopy(RULES)
    sid = "flat.smooth.sigma_px"
    sigma_rules[sid] = sigma_rules[sid].model_copy(update={"default": 2.0})
    other_sel = write_sel(tmp_path / "other",
                          spec=SelectionSpec(instructions="", keep_at=((100, 100),)))
    ids = {
        "colors": _id(sel, tmp_path, "c3", flags={"colors": 3}),
        "edges": _id(sel, tmp_path, "furry", flags={"edges": "furry"}),
        "base": _id(sel, tmp_path, "b1", flags={"base": 1}),
        "width": _id(sel, tmp_path, "w50", width_mm=50.0),
        "selection": _id(other_sel, tmp_path, "osel"),
        "rule": _id(sel, tmp_path, "rule", rules=rules),
        "sigma rule": _id(sel, tmp_path, "sigma", rules=sigma_rules),
        "supersample": _id(sel, tmp_path, "s2", supersample=2),
        "extract": _id(sel, tmp_path, "e5", flags={"extract": 5}),
        "outlines": _id(sel, tmp_path, "keep", flags={"outlines": "keep"}),
        "outline_color": _id(sel, tmp_path, "none", flags={"outline_color": "none"}),
        "merge": _id(sel, tmp_path, "m", flags={"merge": [[3, 0]]}),
        "outline width": _id(sel, tmp_path, "ow", flags={"outline_width_mm": 0.6}),
        "thin_lines": _id(sel, tmp_path, "tl", flags={"thin_lines": "widen"}),
        "line width": _id(sel, tmp_path, "lw", flags={"thin_lines": "widen",
                                                     "line_width_mm": 0.45}),
        "outline method": _id(sel, tmp_path, "om", monkeypatch=monkeypatch),
    }
    assert base not in ids.values()
    assert len(set(ids.values())) == len(ids), ids


def test_colors_id_ignores_the_environment_and_setting_sources(done, sel, tmp_path,
                                                               monkeypatch):
    rec = done[0]
    # The same values from a flag instead of the profile/default give the same plan.
    same = run(sel, tmp_path / "flags", flags={"colors": 4, "edges": "smooth", "base": "auto",
                                               "extract": 6, "outlines": "drop",
                                               "outline_color": "auto", "merge": []})
    assert same["colors_id"] == rec["colors_id"]
    assert same["settings"]["sources"] != rec["settings"]["sources"]
    monkeypatch.setattr(tdmg.colors, "environment", lambda: {"python": "0.0"})
    env = run(sel, tmp_path / "env")
    assert env["environment"] != rec["environment"]
    assert env["colors_id"] == rec["colors_id"]


def test_colors_id_is_the_hash_of_the_stored_identity(done):
    rec = done[0]
    ident = rec["identity"]
    assert colors_id(ident) == rec["colors_id"]
    assert rec["colors_id"] == hashlib.sha256(json.dumps(
        ident, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
    # Built from explicit inputs; the duplicated record fields agree with it.
    assert ident == colors_identity(
        methods=rec["methods"], selection_id=rec["input"]["selection_id"],
        cutout_pixels_sha256=rec["input"]["cutout_pixels_sha256"],
        mask_pixels_sha256=rec["input"]["mask_pixels_sha256"],
        settings=rec["settings"]["settings"], width_mm=rec["width_mm"],
        printer=rec["printer"], nozzle_diameter_mm=rec["limits"]["nozzle_diameter_mm"],
        rules=ident["rules"], supersample=rec["smoothing"]["supersample"])
    assert set(ident) == {"methods", "selection_id", "cutout_pixels_sha256",
                          "mask_pixels_sha256", "settings", "width_mm", "printer",
                          "nozzle_diameter_mm", "rules", "supersample"}
    # One value per rule used, from the registry: both cleanup rules (the island rule's
    # own value, not the derived area), the edges rule, the thin share (outline_color is
    # auto), the wide-area ratio (there is a family) and the two shade rules. Sigma is
    # hashed only here. The keep width rule only gives settings.outline_width_mm its
    # default, so it is hashed there.
    lim, sm = rec["limits"], rec["smoothing"]
    assert ident["rules"] == {
        r: RULES[r].default for r in (lim["opening_rule"], lim["island_rule"],
                                      sm["edge_rule"], THIN_SHARE_RULE, KEEP_RATIO_RULE,
                                      SHADE_HUE_RULE, SHADE_CHROMA_RULE)}
    assert KEEP_WIDTH_RULE not in ident["rules"]
    assert ident["settings"]["outline_width_mm"] == RULES[KEEP_WIDTH_RULE].default
    assert ident["rules"][sm["edge_rule"]] == sm["sigma_px"]


def test_colors_id_refuses_nan():
    with pytest.raises(ColorsError, match="identity"):
        colors_id({"width_mm": math.nan})


# --- verify_colors --------------------------------------------------------------------

def test_verify_colors_accepts_a_good_folder(done, sel):
    rec, out = done
    labels8 = np.array(Image.open(out / "labels.png"))
    for check_preview in (True, False):
        v = verify_colors(out, sel, check_preview=check_preview)
        assert isinstance(v, VerifiedColors)
        assert v.record == rec
        assert v.palette == rec["palette"] and v.settings == rec["settings"]["settings"]
        assert v.sigma_px == rec["smoothing"]["sigma_px"]
        assert v.supersample == rec["smoothing"]["supersample"]
        assert v.width_mm == rec["width_mm"] and v.base_index == rec["base_index"]
        assert v.mm_per_px == rec["mm_per_px"]
        assert v.labels.dtype == np.int32 and not v.labels.flags.writeable
        want = np.where(labels8 == LABELS_OUTSIDE, OUTSIDE, labels8.astype(np.int32))
        assert (v.labels == want).all()


def test_verify_colors_requires_the_selection():
    with pytest.raises(TypeError):
        verify_colors("somewhere")       # the selection is a required argument


def _edit_record(d, change):
    rec = json.loads((d / "colors.json").read_bytes())
    change(rec)
    (d / "colors.json").write_bytes(json.dumps(rec).encode())


def _swap_counts(r):
    p = r["palette"]
    p[0]["count"], p[1]["count"] = p[1]["count"], p[0]["count"]


@pytest.mark.parametrize("change, message", [
    (lambda r: r.update(width_mm=50.0), "width_mm does not match the identity"),
    (lambda r: r["settings"]["settings"].update(colors=3), "settings.settings"),
    (lambda r: r["input"].update(selection_id="0" * 64), "input.selection_id"),
    (lambda r: r.update(printer="other"), "printer"),
    (lambda r: r["smoothing"].update(sigma_px=1.0), "smoothing.sigma_px"),
    (lambda r: r["smoothing"].update(supersample=2), "smoothing.supersample"),
    (lambda r: r["smoothing"].update(edge_rule="color.edges.furry_sigma_px"),
     "smoothing.edge_rule"),
    (lambda r: r["methods"].update(quantize="x"), "methods"),
    (lambda r: r["limits"].update(opening_width_mm=0.5), "limits.opening_width_mm"),
    (lambda r: r["limits"].update(island_area_mm2=1.0), "limits.island_area_mm2"),
    (lambda r: r["limits"].update(island_rule="x"), "limits.island_rule"),
    (lambda r: r["limits"].update(mm_per_px=0.3), "limits.mm_per_px is not"),
    (lambda r: r.update(mm_per_px=0.3), "mm_per_px is not"),
    (lambda r: r["limits"].update(min_width_px=1.0), "limits.min_width_px is not"),
    (lambda r: r["limits"].update(min_area_px=1.0), "limits.min_area_px is not"),
    (lambda r: r["identity"].update(width_mm=50.0), "colors_id does not match"),
    (lambda r: r["identity"]["rules"].update({"flat.sliver.opening_width": 0.5}),
     "colors_id does not match"),
    (lambda r: r.pop("identity"), "identity"),
    (lambda r: r.update(schema="tdmg.colors/1"),
     "not a tdmg.colors/4, tdmg.colors/5 or tdmg.colors/6 record"),
    (lambda r: r["palette"].pop(), "final_index is not the final palette entry"),
    (lambda r: r["palette"][1].update(index=5), "palette indices are not 0..k-1"),
    (lambda r: r["palette"][0].update(hex="#000000"), "is not its rgb"),
    (lambda r: r["palette"][0].update(rgb=[256, 0, 0]), "three ints 0..255"),
    (lambda r: r["palette"][0].update(rgb=[1.0, 0, 0]), "three ints 0..255"),
    (lambda r: r["palette"][-1].update(count=r["palette"][-1]["count"] - 1), "pixel counts"),
    (_swap_counts, "palette counts increase"),
    (lambda r: r["palette"][0].update(share=0.5), "shares are not its counts"),
    (lambda r: r.update(base_index=1), "base_index and the palette's base flags"),
    (lambda r: [p.update(base=p["index"] == 1) for p in r["palette"]],
     "base_index and the palette's base flags"),
    (lambda r: r.update(regions_pixels_sha256="0" * 64),
     "regions.png's pixels do not match"),
    (lambda r: r["outputs"].update({"extra.png": "0" * 64}), "outputs must be exactly"),
    (lambda r: r["outputs"].pop("regions.png"), "outputs must be exactly"),
])
def test_verify_colors_refuses_an_edited_record(done, sel, tmp_path, change, message):
    d = _copy(done[1], tmp_path, "colors")
    _edit_record(d, change)
    with pytest.raises(ColorsError, match=message):
        verify_colors(d, sel)


def _edit_identity(change):
    """An identity edit with colors_id recomputed, so only the type checks can catch it."""
    def edit(r):
        change(r["identity"])
        r["colors_id"] = colors_id(r["identity"])
    return edit


@pytest.mark.parametrize("change, message", [
    (lambda i: i.update(supersample="4"), "supersample must be an integer"),
    (lambda i: i.update(supersample=True), "supersample must be an integer"),
    (lambda i: i.update(supersample=0), "supersample must be at least 1"),
    (lambda i: i.update(width_mm=-1.0), "width_mm must be a finite number above 0"),
    (lambda i: i.update(width_mm=True), "width_mm must be a number"),
    (lambda i: i["rules"].update({"flat.smooth.sigma_px": -1.0}),
     "sigma_px must be a finite number of at least 0"),
    (lambda i: i["rules"].update({"flat.smooth.sigma_px": "2.5"}), "must be a finite number"),
    (lambda i: i["rules"].pop("flat.smooth.sigma_px"), "identity.rules must hold exactly"),
    (lambda i: i["settings"].update(base=True), "identity.settings.base"),
    (lambda i: i["settings"].update(base="first"), "identity.settings.base"),
    (lambda i: i["settings"].update(edges="fuzzy"), "identity.settings.edges"),
    (lambda i: i["settings"].pop("base"), "identity.settings must hold exactly"),
])
def test_verify_colors_checks_identity_types(done, sel, tmp_path, change, message):
    d = _copy(done[1], tmp_path, "colors")
    _edit_record(d, _edit_identity(change))
    with pytest.raises(ColorsError, match=message):
        verify_colors(d, sel)


def test_verify_colors_refuses_an_identity_that_cannot_be_hashed(done, sel, tmp_path):
    d = _copy(done[1], tmp_path, "colors")
    rec = json.loads((d / "colors.json").read_bytes())
    rec["identity"]["width_mm"] = math.inf
    (d / "colors.json").write_text(json.dumps(rec))     # json writes Infinity
    with pytest.raises(ColorsError, match="identity cannot be hashed"):
        verify_colors(d, sel)


def test_verify_colors_maps_arithmetic_errors(done, sel, tmp_path):
    # A huge island rule overflows the island area (a float ** 2): ColorsError, not a crash.
    d = _copy(done[1], tmp_path, "colors")
    _edit_record(d, _edit_identity(
        lambda i: i["rules"].update({"flat.island.min_square_side": 1e300})))
    with pytest.raises(ColorsError, match="cannot be computed"):
        verify_colors(d, sel)


def test_verify_colors_refuses_a_nozzle_other_than_the_profiles(done, sel, tmp_path):
    d = _copy(done[1], tmp_path, "colors")
    _edit_record(d, _edit_identity(lambda i: i.update(nozzle_diameter_mm=0.6)))
    with pytest.raises(ColorsError, match="not the bambu-a1 profile's nozzle"):
        verify_colors(d, sel)


def test_verify_colors_check_preview_false_skips_the_decode_only(done, sel, tmp_path):
    d = _copy(done[1], tmp_path, "colors")
    _edit_record(d, lambda r: r.update(regions_pixels_sha256="0" * 64))
    verify_colors(d, sel, check_preview=False)
    with pytest.raises(ColorsError, match="regions_pixels_sha256"):
        verify_colors(d, sel)
    data = bytearray((d / "regions.png").read_bytes())
    data[-20] ^= 1
    (d / "regions.png").write_bytes(bytes(data))
    with pytest.raises(ColorsError, match="regions.png does not match colors.json"):
        verify_colors(d, sel, check_preview=False)


def test_verify_colors_refuses_tampered_images(done, sel, tmp_path):
    d = _copy(done[1], tmp_path, "labels")
    labels = np.array(Image.open(d / "labels.png"))
    labels[tuple(np.argwhere(labels == LABELS_OUTSIDE)[0])] = 0
    Image.fromarray(labels).save(d / "labels.png")
    with pytest.raises(ColorsError, match="labels.png does not match colors.json"):
        verify_colors(d, sel)
    d = _copy(done[1], tmp_path, "regions")
    data = bytearray((d / "regions.png").read_bytes())
    data[-20] ^= 1
    (d / "regions.png").write_bytes(bytes(data))
    with pytest.raises(ColorsError, match="regions.png does not match colors.json"):
        verify_colors(d, sel)
    d = _copy(done[1], tmp_path, "gone")
    (d / "labels.png").unlink()
    with pytest.raises(ColorsError, match="labels.png not found"):
        verify_colors(d, sel)


def _rewrite_labels(d, change):
    """Edit labels.png and update its hash in colors.json, so only deeper checks catch it."""
    labels = np.array(Image.open(d / "labels.png"))
    change(labels)
    Image.fromarray(labels).save(d / "labels.png")
    digest = hashlib.sha256((d / "labels.png").read_bytes()).hexdigest()
    _edit_record(d, lambda r: r["outputs"].update({"labels.png": digest}))


def test_verify_colors_refuses_labels_out_of_range_even_with_a_matching_hash(done, sel,
                                                                            tmp_path):
    d = _copy(done[1], tmp_path, "colors")
    _rewrite_labels(d, lambda a: a.__setitem__(tuple(np.argwhere(a == 0)[0]), 7))
    with pytest.raises(ColorsError, match="labels.png has values other than"):
        verify_colors(d, sel)


def test_verify_colors_refuses_another_selection(done, tmp_path):
    other = write_sel(tmp_path / "other",
                      spec=SelectionSpec(instructions="", keep_at=((100, 100),)))
    with pytest.raises(ColorsError, match="was made from another selection"):
        verify_colors(done[1], other)


def test_verify_colors_refuses_labels_outside_the_selection_mask(done, sel, tmp_path):
    # labels.png, its hash, the counts and the shares are made consistent, and the scale is
    # kept (the pixel is inside the mask's columns), but it labels a pixel outside the mask.
    d = _copy(done[1], tmp_path, "colors")
    labels = np.array(Image.open(d / "labels.png"))
    cols = np.flatnonzero((labels != LABELS_OUTSIDE).any(axis=0))
    outside = np.argwhere(labels == LABELS_OUTSIDE)
    y, x = next(p for p in outside if cols[0] <= p[1] <= cols[-1])
    _rewrite_labels(d, lambda a: a.__setitem__((y, x), 0))

    def recount(r):
        r["palette"][0]["count"] += 1
        total = sum(p["count"] for p in r["palette"])
        for p in r["palette"]:
            p["share"] = p["count"] / total
    _edit_record(d, recount)
    with pytest.raises(ColorsError, match="outside the selection's mask"):
        verify_colors(d, sel)


# --- settings -------------------------------------------------------------------------

def test_config_file_and_flag_precedence_end_to_end(sel, tmp_path):
    cfg = tmp_path / "c.yaml"
    cfg.write_bytes(b"colors: 3\nedges: furry\n")
    rec = run(sel, tmp_path / "a", config_path=cfg)
    assert rec["settings"]["settings"] == {**DEFAULT_SETTINGS, "colors": 3, "edges": "furry"}
    assert rec["settings"]["sources"] == {**DEFAULT_SOURCES, "colors": "config",
                                          "edges": "config"}
    assert rec["settings"]["config_sha256"] == hashlib.sha256(cfg.read_bytes()).hexdigest()
    assert rec["quantize"]["n_requested"] == 6          # extract, not colors
    assert rec["smoothing"]["sigma_px"] == 1.0
    assert rec["smoothing"]["edge_rule"] == "color.edges.furry_sigma_px"
    rec = run(sel, tmp_path / "b", config_path=cfg, flags={"colors": 2})
    assert rec["settings"]["settings"]["colors"] == 2
    assert rec["settings"]["sources"]["colors"] == "flag"
    assert rec["settings"]["sources"]["edges"] == "config"
    assert rec["quantize"]["n_requested"] == 6


def test_bad_config_is_refused(sel, tmp_path):
    cfg = tmp_path / "c.yaml"
    cfg.write_bytes(b"colours: 3\n")
    with pytest.raises(ColorsError, match="unknown key 'colours'"):
        run(sel, tmp_path / "out", config_path=cfg)
    assert not (tmp_path / "out").exists()


def test_exact_edges_have_no_rule(sel, tmp_path):
    rec = run(sel, tmp_path / "out", flags={"edges": "exact"})
    assert rec["smoothing"]["sigma_px"] == 0.0 and rec["smoothing"]["edge_rule"] is None


def test_numeric_base_is_marked(sel, tmp_path):
    rec = run(sel, tmp_path / "out", flags={"base": 1})
    assert rec["base_index"] == 1
    assert [p["base"] for p in rec["palette"]][:2] == [False, True]


def test_base_out_of_range_after_cleanup_is_refused(tmp_path):
    # Two colors: a large square and a speck below the island area, which cleanup merges.
    # At 5 mm over 50 px (0.1 mm/px) the island area is 64 px and the opening 4 px.
    rgba = np.zeros((60, 60, 4), np.uint8)
    rgba[5:55, 5:55] = (200, 30, 30, 255)
    rgba[30, 30] = (30, 30, 200, 255)
    sel = write_sel(tmp_path / "sel", rgba)
    # The speck is thin, so auto would take it as an outline color; none leaves it to
    # cleanup, which this test is about.
    rec = run(sel, tmp_path / "ok", width_mm=5.0, flags={"colors": 2, "outline_color": "none"})
    assert len(rec["palette"]) == 1 and rec["cleanup"]["dropped_hex"]
    with pytest.raises(ColorsError, match=r"base 1 is not a color index of a 1-color palette"):
        run(sel, tmp_path / "out", width_mm=5.0,
            flags={"colors": 2, "base": 1, "outline_color": "none"})
    # Under auto the speck is an outline color, dropped by the outline step instead.
    rec = run(sel, tmp_path / "auto", width_mm=5.0, flags={"colors": 2})
    assert len(rec["palette"]) == 1 and rec["outline"]["family"] == [1]
    assert not (tmp_path / "out").exists()


def test_fewer_distinct_colors_than_requested(tmp_path):
    rgba = np.zeros((40, 40, 4), np.uint8)
    rgba[5:35, 5:20] = (200, 30, 30, 255)
    rgba[5:35, 20:35] = (30, 30, 200, 255)
    rec = run(write_sel(tmp_path / "sel", rgba), tmp_path / "out")
    assert rec["quantize"]["n_distinct_colors"] == 2
    assert rec["quantize"]["n_requested"] == 6
    assert len(rec["palette"]) == 2


# --- the preview ----------------------------------------------------------------------

def test_regions_png_size_swatches_and_same_process_repeat(done, sel, tmp_path):
    # "Repeat" means two runs in one process and environment give the same bytes; it is
    # not a comparison across machines.
    rec, out = done
    img = np.array(Image.open(out / "regions.png"))
    h, w = rec["input"]["height_px"], rec["input"]["width_px"]
    assert img.dtype == np.uint8 and img.shape[2] == 3
    assert img.shape[1] == 2 * PREVIEW_SCALE * w
    assert img.shape[0] > PREVIEW_SCALE * h
    for p in rec["palette"]:
        top, left, bottom, right = swatch_box(p["index"], h)
        assert (img[top:bottom, left:right] == p["rgb"]).all(), p
    # Every palette color appears in the right panel; the left panel is the cutout.
    right = img[:PREVIEW_SCALE * h, PREVIEW_SCALE * w:]
    for p in rec["palette"]:
        assert (right == p["rgb"]).all(axis=-1).any(), p["hex"]
    cutout = np.array(Image.open(sel / "cutout.png"))
    left = img[:PREVIEW_SCALE * h, :PREVIEW_SCALE * w]
    big = np.repeat(np.repeat(cutout, PREVIEW_SCALE, 0), PREVIEW_SCALE, 1)
    inside = big[..., 3] == 255
    assert (left[inside] == big[..., :3][inside]).all()
    again = tmp_path / "again"
    run(sel, again)
    for name in OUTPUT_FILES:
        assert (again / name).read_bytes() == (out / name).read_bytes()


def test_changed_pixels_are_outlined(tmp_path):
    # A 1-px line of blue across a red square: cleanup reassigns it (opening 4 px at
    # 0.1 mm/px), so it is outlined.
    rgba = np.zeros((60, 60, 4), np.uint8)
    rgba[5:55, 5:55] = (200, 30, 30, 255)
    rgba[30, 10:50] = (30, 30, 200, 255)
    out = tmp_path / "out"
    rec = run(write_sel(tmp_path / "sel", rgba), out, width_mm=5.0,
              flags={"colors": 2, "edges": "exact", "outline_color": "none"})
    assert rec["cleanup"]["pixels_changed"] == 40
    img = np.array(Image.open(out / "regions.png"))
    s = PREVIEW_SCALE
    band = img[30 * s:31 * s, 60 * s + 10 * s:60 * s + 50 * s]
    colors = {tuple(c) for c in band.reshape(-1, 3)}
    assert colors <= {(0, 0, 0), (255, 255, 255)} and len(colors) == 2
    plain = img[20 * s:21 * s, 60 * s + 10 * s:60 * s + 50 * s]
    assert (plain == rec["palette"][0]["rgb"]).all()


def test_supersample_one_and_three_work(sel, tmp_path):
    for s in (1, 3):
        rec = run(sel, tmp_path / f"s{s}", supersample=s)
        assert rec["smoothing"]["supersample"] == s


# --- the owner's images ---------------------------------------------------------------

# The cleaned palettes at N = 4, 60 mm, from the comment above OWNER_SHARES_TOL in
# tests/test_smooth_labels.py (measured on the Windows PC, 2026-11-11). Since Task 7b the
# default extraction is 6 (test_owner_images_at_the_default_extraction); this test sets
# extract 4, the setting of the owner's first review, and still gives the Task 6 pins.
OWNER_PALETTE = {"roadie-tol30": ["#ed0707", "#ededed", "#eeef0a", "#5c271b"],
                 "oddie": ["#234c1a", "#4c708b", "#48a835", "#dc4f47"]}


@pytest.mark.parametrize("name", ["roadie-tol30", "oddie"])
def test_owner_images(name, owner_selection_dir, tmp_path):
    from test_color_cleanup import OWNER_CLEANUP
    from test_smooth_labels import OWNER_FINE_SHA, PARITY

    from tdmg.smoothing import smooth_labels

    selection = owner_selection_dir(name)     # skips if absent, fails if not the Task 1 files
    out = tmp_path / name
    t0 = time.perf_counter()
    # outline_color none: the Task 6 pins were measured with no outline handling.
    rec = run(selection, out, flags={"colors": 4, "extract": 4, "edges": "smooth",
                                             "outline_color": "none"})
    dt = time.perf_counter() - t0
    labels = np.array(Image.open(out / "labels.png")).astype(np.int32)
    labels[labels == LABELS_OUTSIDE] = OUTSIDE
    digest = hashlib.sha256(labels.tobytes()).hexdigest()[:16]
    log = rec["cleanup"]
    assert (log["passes"], log["pixels_changed"], digest) == OWNER_CLEANUP[name]
    assert rec["smoothing"]["vanished"] == []
    # labels.png and the recorded sigma reproduce the pinned fine map (Decision 7).
    fine = smooth_labels(labels, rec["smoothing"]["sigma_px"],
                         rec["smoothing"]["supersample"]).fine
    assert hashlib.sha256(np.ascontiguousarray(fine).tobytes()).hexdigest()[:16] == (
        OWNER_FINE_SHA[name]), PARITY
    assert [p["hex"] for p in rec["palette"]] == OWNER_PALETTE[name]
    shares = [f"{p['share']:.1%}" for p in rec["palette"]]
    print(f"\n{name}: make_colors {dt:.2f} s; palette {OWNER_PALETTE[name]} shares "
          f"{shares}; colors_id {rec['colors_id']}")


# --- Task 7b: extraction, merges, the outline seam and the ready flag -------------------

STRIPES = [((200, 30, 30), 30), ((30, 30, 200), 25), ((30, 200, 30), 20),
           ((240, 240, 240), 15), ((20, 20, 20), 10)]


def five_stripes() -> np.ndarray:
    """Five well-separated flat colors in vertical stripes of distinct widths (largest
    first), wide enough to survive cleanup at 60 mm."""
    rgba = np.zeros((80, 120, 4), np.uint8)
    x = 10
    for rgb, width in STRIPES:
        rgba[10:70, x:x + width] = (*rgb, 255)
        x += width
    return rgba


@pytest.fixture(scope="module")
def sel5(tmp_path_factory):
    return write_sel(tmp_path_factory.mktemp("sel5") / "five", five_stripes())


@pytest.fixture(scope="module")
def not_ready(sel5, tmp_path_factory):
    out = tmp_path_factory.mktemp("nr") / "out"
    return run(sel5, out, flags={"extract": 5, "colors": 4, "edges": "exact"}), out


def test_record_extraction_outline_merges_and_ready(done):
    rec = done[0]
    assert rec["ready"] is True and rec["not_ready_reason"] is None
    ext = rec["extraction"]
    assert set(ext) == {"extract", "n_extracted", "palette"}
    assert ext["extract"] == 6 and ext["n_extracted"] == len(ext["palette"]) == 4
    assert [e["hex"] for e in ext["palette"]] == rec["quantize"]["palette_hex"]
    assert set(ext["palette"][0]) == {"index", "hex", "rgb", "lab", "share", "count",
                                      "fate", "final_index", "merged_into"}
    for e in ext["palette"]:
        assert e["merged_into"] is None and e["fate"] == "final"
        assert rec["palette"][e["final_index"]]["hex"] == e["hex"]
    # The test selection's white (its shoes and a 1 px ring) is mostly thin, so auto takes
    # it as the outline family; its wide shoe areas stay, as the core.
    out = rec["outline"]
    assert out["family"] == [2] and out["core"] == 2 and out["family_hex"] == ["#f0f0f0"]
    assert out["core_hex"] == "#f0f0f0" and out["found_by"] == "auto"
    assert out["thresholds"] == {THIN_SHARE_RULE: 0.38, KEEP_RATIO_RULE: 2.0}
    assert out["keep_width"] is None and out["specks_not_drawn"] is None
    assert [i for i, t in enumerate(out["thinness"]) if t > 0.38] == [2]
    assert out["method"] == OUTLINE_METHOD and len(out["notes"]) == 1
    assert out["notes"][0].startswith("outlines: drop: ")
    assert rec["merges"] == [] and rec["shade_pairs"] == []
    assert rec["identity"]["settings"] == DEFAULT_SETTINGS


def test_not_ready_plan_is_written_and_says_why(not_ready, sel5):
    rec, out = not_ready
    assert sorted(p.name for p in out.iterdir()) == sorted([*OUTPUT_FILES, "colors.json"])
    assert rec["ready"] is False
    assert len(rec["palette"]) == 5
    assert rec["not_ready_reason"] == not_ready_reason(5, 4, 0, 4)
    assert rec["not_ready_reason"].startswith(
        "5 colors remain after cleanup, but colors allows at most 4")
    assert [e["final_index"] for e in rec["extraction"]["palette"]] == [0, 1, 2, 3, 4]
    with pytest.raises(ColorsError, match="this color plan is not ready, so it cannot be "
                                          "built: 5 colors remain"):
        verify_colors(out, sel5)


def test_one_merge_makes_it_ready(not_ready, sel5, tmp_path):
    ext = not_ready[0]["extraction"]["palette"]
    cfg = tmp_path / "m.yaml"
    cfg.write_bytes(b"merge: [[4, 3]]\n")            # black stripe into the grey-white one
    out = tmp_path / "out"
    rec = run(sel5, out, flags={"extract": 5, "colors": 4, "edges": "exact"},
              config_path=cfg)
    assert rec["ready"] is True and rec["not_ready_reason"] is None
    assert len(rec["palette"]) == 4
    assert rec["merges"] == [{"from": 4, "from_hex": ext[4]["hex"], "into": 3,
                              "into_hex": ext[3]["hex"]}]
    got = rec["extraction"]["palette"]
    assert (got[4]["fate"], got[4]["final_index"], got[4]["merged_into"]) == (
        "merged", None, 3)
    assert rec["palette"][got[3]["final_index"]]["count"] == ext[3]["count"] + ext[4]["count"]
    labels = np.array(Image.open(out / "labels.png"))
    assert (labels[10:70, 100:110] == got[3]["final_index"]).all()   # the black stripe
    verify_colors(out, sel5)
    assert rec["colors_id"] != not_ready[0]["colors_id"]


def test_base_is_checked_against_the_final_palette_ready_or_not(sel5, tmp_path):
    rec = run(sel5, tmp_path / "ok", flags={"extract": 5, "colors": 4, "base": 3})
    assert rec["ready"] is False and rec["base_index"] == 3
    # Three merges leave 2 final colors, so base 3 (below colors 4) is refused.
    with pytest.raises(ColorsError, match="base 3 is not a color index of a 2-color palette"):
        run(sel5, tmp_path / "refused", flags={"extract": 5, "colors": 4, "base": 3,
                                               "merge": [[2, 0], [3, 0], [4, 1]]})
    assert not (tmp_path / "refused").exists()


def test_not_ready_preview_lists_extracted_colors_and_the_reason(not_ready):
    rec, out = not_ready
    img = np.array(Image.open(out / "regions.png"))
    h = rec["input"]["height_px"]
    k = len(rec["palette"])
    for e in rec["extraction"]["palette"]:
        top, left, bottom, right = extracted_swatch_box(e["index"], h, k)
        assert (img[top:bottom, left:right] == e["rgb"]).all(), e
    for p in rec["palette"]:
        top, left, bottom, right = swatch_box(p["index"], h)
        assert (img[top:bottom, left:right] == p["rgb"]).all(), p
    # Rows: legend (3), final colors, the extraction heading, extracted colors, then the
    # wrapped merge hint, flagged pairs and not-ready reason.
    rows = (len(tdmg.colors.legend_rows("")) + k + 1 + len(rec["extraction"]["palette"])
            + tail_rows(rec))
    assert tail_rows(rec) > 2                 # the hint and the reason wrap at this width
    assert img.shape[0] == PREVIEW_SCALE * (h + ROW_PX * rows)


def test_ready_preview_has_no_reason_row(done):
    rec, out = done
    img = np.array(Image.open(out / "regions.png"))
    h = rec["input"]["height_px"]
    rows = (len(tdmg.colors.legend_rows("")) + len(rec["palette"]) + 1
            + len(rec["extraction"]["palette"]) + tail_rows(rec))
    assert img.shape[0] == PREVIEW_SCALE * (h + ROW_PX * rows)


def tail_rows(rec) -> int:
    """The strip's rows after the extracted colors: wrapped to the strip's width."""
    texts = [tdmg.colors.MERGE_HINT, *tdmg.colors.shade_pair_lines(rec["shade_pairs"])]
    if not rec["ready"]:
        texts.append(tdmg.colors.not_ready_line(
            rec["not_ready_reason"].split(tdmg.colors.FLAGGED)[0]))
    width = 2 * rec["input"]["width_px"] - 2 * tdmg.colors.MARGIN_PX
    return sum(len(tdmg.colors.wrap_text(t, width)) for t in texts)


def test_wrapped_rows_are_never_wider_than_the_strip():
    from PIL import ImageFont
    font = ImageFont.load_default_imagefont()
    text = ("5 colors remain after outline handling and cleanup, but colors allows at most 4 "
            "(the printer's palette); add merge pairs (by extraction index, from regions.png) "
            "to the config file; " + "x" * 120)
    for width in (60, 120, 240, 400, 2000):
        lines = tdmg.colors.wrap_text(text, width, font)
        assert all(font.getlength(line) <= width for line in lines), width
        assert "".join(line.strip() for line in lines).replace(" ", "") == (
            text.replace(" ", ""))
    assert tdmg.colors.wrap_text("short", 400) == ["short"]


def test_each_flagged_pair_has_its_own_preview_row(cartoon_done, tmp_path):
    rec = run(cartoon_done[2], tmp_path / "c2", width_mm=11.0, flags={"colors": 2})
    lines = tdmg.colors.shade_pair_lines(rec["shade_pairs"])
    p = rec["shade_pairs"][0]
    assert lines == [(f"shade pair (flagged, never merged for you): 0 {p['hex_i']} and 1 "
                     f"{p['hex_j']}; consider merge: [[1, 0]]")]
    img = np.array(Image.open(tmp_path / "c2" / "regions.png"))
    h, k = rec["input"]["height_px"], len(rec["palette"])
    rows = (len(tdmg.colors.legend_rows("")) + k + 1 + len(rec["extraction"]["palette"])
            + tail_rows(rec))
    assert img.shape[0] == PREVIEW_SCALE * (h + ROW_PX * rows)


def test_merge_index_beyond_the_extraction_is_refused(sel, tmp_path):
    # The test selection has 4 distinct colors, so extract 6 gives indices 0..3 only.
    with pytest.raises(ColorsError, match=r"merge \[5, 0\]: 5 is not an extraction index: "
                                          "the extraction has 4 colors"):
        run(sel, tmp_path / "out", flags={"merge": [[5, 0]]})
    assert not (tmp_path / "out").exists()


def test_an_explicit_outline_list_is_the_family(sel, tmp_path):
    out = tmp_path / "out"
    rec = run(sel, out, flags={"outline_color": [3]})
    o = rec["outline"]
    assert (o["found_by"], o["family"], o["core"], o["thresholds"]) == (
        "config", [3], 3, {KEEP_RATIO_RULE: 2.0})
    assert THIN_SHARE_RULE not in rec["identity"]["rules"]
    verify_colors(out, sel)


def test_outline_none_and_keep_are_recorded(sel, tmp_path):
    rec = run(sel, tmp_path / "out", flags={"outline_color": "none", "outlines": "keep"})
    o = rec["outline"]
    assert (o["outlines"], o["outline_color"], o["found_by"], o["family"], o["core"],
            o["keep_width"], o["thresholds"], o["notes"]) == (
        "keep", "none", "none", [], None, None, {}, [KEEP_NO_EFFECT_NOTE])
    assert KEEP_WIDTH_RULE not in rec["identity"]["rules"]
    assert (o["stroke_width_px"], o["wide_components"], o["specks_not_drawn"]) == (
        None, [], None)
    out = tmp_path / "auto"
    rec = run(sel, out, flags={"outlines": "keep"})
    o = rec["outline"]
    assert o["keep_width"] == {"mm": 0.5, "px": 0.5 / rec["mm_per_px"]}
    assert o["thresholds"] == {THIN_SHARE_RULE: 0.38, KEEP_RATIO_RULE: 2.0}
    assert KEEP_WIDTH_RULE not in rec["identity"]["rules"]
    assert rec["identity"]["settings"]["outline_width_mm"] == 0.5
    assert set(o["specks_not_drawn"]) == {"count", "px"}
    assert o["notes"][1].startswith("outlines: keep: a 0.5 mm (")
    verify_colors(out, sel)


def _set_ready(r):
    r["ready"], r["not_ready_reason"] = True, None


@pytest.mark.parametrize("change, message", [
    (lambda r: r["extraction"].update(extract=5), "extraction.extract"),
    (lambda r: r["quantize"].update(n_requested=5), "quantize.n_requested"),
    (lambda r: r["outline"].update(outlines="keep"), "outline.outlines"),
    (lambda r: r["outline"].update(outline_color="none"), "outline.outline_color"),
    (lambda r: r["outline"].update(method="x"), "outline.method"),
    (lambda r: r["merges"].append({"from": 3, "from_hex": "#000000", "into": 0,
                                   "into_hex": "#000000"}), "merges"),
    (lambda r: r.update(ready="yes"), "ready must be true or false"),
    (lambda r: r.update(not_ready_reason="x"), "ready is true but there is a"),
    (lambda r: r["extraction"].update(n_extracted=3), "extraction indices are not 0..n-1"),
    (lambda r: r["extraction"]["palette"][1].update(index=7),
     "extraction indices are not 0..n-1"),
    (lambda r: r["extraction"]["palette"][0].update(hex="#000000"),
     "not quantize.palette_hex"),
    (lambda r: r["extraction"]["palette"][1].update(merged_into=0),
     "merged_into is not the merge setting's"),
    (lambda r: r["extraction"]["palette"][1].update(final_index=0),
     "final_index is not the final palette entry"),
    (lambda r: r["extraction"]["palette"][1].update(final_index=True),
     "final_index is not the final palette entry"),
    (lambda r: r.pop("extraction"), "missing or has an invalid field"),
    (lambda r: r["extraction"]["palette"][1].update(fate="merged", final_index=None),
     "fate 'merged' but merged_into is not set"),
    (lambda r: r["extraction"]["palette"][1].update(fate="cleanup"),
     "fate 'cleanup'"),
    (lambda r: r["extraction"]["palette"][1].update(fate="outline", final_index=None),
     "fate 'outline' but it is not in outline.family"),
    (lambda r: r["extraction"]["palette"][1].update(fate="gone"), "fate 'gone'"),
    (lambda r: r["extraction"]["palette"][1].update(fate="final", final_index=None),
     "fate 'final' but final_index is not set"),
    (lambda r: r["outline"].update(family=[9]), "outline.family"),
    (lambda r: r["outline"].update(family=[1, 1]), "outline.family"),
    (lambda r: r["outline"].update(family=[2, 1]), "outline.family"),
    (lambda r: r["outline"].update(found_by="config"), "outline.found_by"),
])
def test_verify_colors_refuses_edited_extraction_fields(done, sel, tmp_path, change, message):
    d = _copy(done[1], tmp_path, "colors")
    _edit_record(d, change)
    with pytest.raises(ColorsError, match=message):
        verify_colors(d, sel)


def _two_final_colors_share_one_extraction(r):
    # Final entry 1 is no longer any extraction entry's final index (entry 1 now says 0).
    e = r["extraction"]["palette"][1]
    e["final_index"], e["hex"] = 0, r["palette"][0]["hex"]
    e["rgb"], e["lab"] = r["palette"][0]["rgb"], r["palette"][0]["lab"]
    r["quantize"]["palette_hex"][1] = e["hex"]


def test_verify_colors_requires_every_final_color_to_come_from_an_extracted_one(
        done, sel, tmp_path):
    d = _copy(done[1], tmp_path, "colors")
    _edit_record(d, _two_final_colors_share_one_extraction)
    with pytest.raises(ColorsError, match="final color 1 .* is not the final_index of an "
                                          "extraction entry"):
        verify_colors(d, sel)


def test_verify_colors_checks_merge_hexes_and_cleanup_fates(sel5, tmp_path):
    cfg = tmp_path / "m.yaml"
    cfg.write_bytes(b"merge: [[4, 3]]\n")
    out = tmp_path / "out"
    run(sel5, out, flags={"extract": 5, "colors": 4, "edges": "exact"}, config_path=cfg)
    verify_colors(out, sel5)
    for change, message in (
            (lambda r: r["merges"][0].update(from_hex="#000001"), "merges' from_hex"),
            (lambda r: r["merges"][0].update(into_hex="#000001"), "merges' into_hex"),
            (lambda r: r["extraction"]["palette"][4].update(fate="final"),
             "fate 'final' but final_index is not set"),
            (lambda r: r["extraction"]["palette"][4].update(fate="cleanup"),
             "merged_into is set")):
        d = _copy(out, tmp_path, f"c{abs(hash(message))}")
        _edit_record(d, change)
        with pytest.raises(ColorsError, match=message):
            verify_colors(d, sel5)


def test_verify_colors_refuses_a_not_ready_plan_marked_ready(not_ready, sel5, tmp_path):
    d = _copy(not_ready[1], tmp_path, "colors")
    _edit_record(d, _set_ready)
    with pytest.raises(ColorsError, match="ready is true but the palette has 5 colors, more "
                                          "than colors 4"):
        verify_colors(d, sel5)


@pytest.mark.parametrize("change, message", [
    (lambda i: i["settings"].update(extract=1), "identity.settings.extract"),
    (lambda i: i["settings"].update(extract=True), "identity.settings.extract"),
    (lambda i: i["settings"].update(outlines="hide"), "identity.settings.outlines"),
    (lambda i: i["settings"].update(outline_color=[]), "identity.settings.outline_color"),
    (lambda i: i["settings"].update(merge=[[1, 1]]), "identity.settings.merge"),
    (lambda i: i["settings"].pop("extract"), "identity.settings must hold exactly"),
    (lambda i: i["settings"].update(extract=3), "extract 3 is below colors 4"),
    (lambda i: i["settings"].update(merge=[[7, 0]]), "7 is not an extraction index"),
    (lambda i: (i["settings"].update(outline_color=[9]), i["rules"].pop(THIN_SHARE_RULE)),
     "outline_color 9"),
])
def test_verify_colors_checks_the_new_identity_types(done, sel, tmp_path, change, message):
    d = _copy(done[1], tmp_path, "colors")
    _edit_record(d, _edit_identity(change))
    with pytest.raises(ColorsError, match=message):
        verify_colors(d, sel)


# The owner's images at 60 mm with the defaults (extract 6, colors 4, smooth, outline_color
# auto, outlines drop, no merges), and three variants. Measured on the Windows PC,
# 2026-11-11 (Task 7c; the Roadie runs and Oddie keep re-measured in Task 7e-b, outline
# method /3, outline_width_mm 0.5). The extracted palettes equal the N = 6 rows of the
# Task 7a record (outline-shade.txt), and so do the thinness values to the 0.1% shown
# there.
# - Roadie, drop: the outline family is the core #451812 and its red and grey fringes; the
#   thin strokes and the fringes' wide pixels go; of the core's 22 wide areas only the
#   pupil (421 px, 18.87 px across against 2 x the 6.0 px stroke width) stays: 4 colors,
#   ready, the core 0.6%.
# - Roadie, keep: the same drop, then (after the merges) a 0.5 mm (4.99 px) band in the
#   core along the drawn lines (31 specks, 102 px, not drawn) and inside the outer edge.
#   Red is the largest color again (39.1%; the core 32.2%). Cleanup removes 412 of the
#   band's 23808 px (1.7%; 13.6% at 0.45 mm: band-survival.txt in the research folder).
# - Oddie, default: the black lines are the family (thin 100%, no wide area): 5 colors, not
#   ready, and both shade pairs flagged (greens 0-2, blues 1-3).
# - Oddie with merge [[3, 1]] (the blue shadow into the blue body): 4 colors, ready; the
#   green pair is still flagged.
# - Oddie, keep with merge [[3, 1]]: the lines (leaf edges and veins, arms, feet) come back
#   as a 6.69 px (0.5 mm) band in the black core, with no line on the old shading border;
#   the black is a fifth color, so it is not ready. Cleanup removes 130 of the band's
#   42073 px (0.3%; 28.6% at 0.45 mm).
OWNER_RUNS = {
    "roadie-drop": ("roadie-tol30", {}, {
        "family": [2, 3, 5], "core": 3,
        "final": ["#f60606", "#f5f5f5", "#f0f10a", "#451812"],
        "to_final": [0, 1, None, 3, 2, None],
        "cleanup": (3, 57, "4ccd3620d07f982d"), "ready": True, "pairs": [],
        "kept_wide": [421], "stroke_width_px": 6.0, "n_wide": 22, "specks": None}),
    "roadie-keep": ("roadie-tol30", {"outlines": "keep"}, {
        "family": [2, 3, 5], "core": 3,
        "final": ["#f60606", "#451812", "#f5f5f5", "#f0f10a"],
        "to_final": [0, 2, None, 1, 3, None],
        "cleanup": (5, 751, "3c8835b97735bc7c"), "ready": True, "pairs": [],
        "kept_wide": [421], "stroke_width_px": 6.0, "n_wide": 22,
        "specks": {"count": 31, "px": 102}}),
    "oddie-default": ("oddie", {}, {
        "family": [4], "core": 4,
        "final": ["#25561b", "#48a835", "#547e9d", "#395266", "#dd4f47"],
        "to_final": [0, 2, 1, 3, None, 4],
        "cleanup": (5, 10259, "a8b7de8a6d3cc898"), "ready": False,
        "pairs": [[0, 2], [1, 3]], "stroke_width_px": 4.0, "n_wide": 0, "specks": None}),
    "oddie-merge-blues": ("oddie", {"merge": [[3, 1]]}, {
        "family": [4], "core": 4,
        "final": ["#25561b", "#547e9d", "#48a835", "#dd4f47"],
        "to_final": [0, 1, 2, None, None, 3],
        "cleanup": (3, 7660, "1b10c29696824627"), "ready": True, "pairs": [[0, 2]],
        "stroke_width_px": 4.0, "n_wide": 0, "specks": None}),
    "oddie-keep-merge-blues": ("oddie", {"merge": [[3, 1]], "outlines": "keep"}, {
        "family": [4], "core": 4,
        "final": ["#25561b", "#547e9d", "#48a835", "#0d100d", "#dd4f47"],
        "to_final": [0, 1, 2, None, 3, 4],
        "cleanup": (4, 512, "6c7b3e398a91d877"), "ready": False, "pairs": [[0, 2]],
        "stroke_width_px": 4.0, "n_wide": 0, "specks": {"count": 0, "px": 0}}),
}
OWNER_EXTRACTED = {
    "roadie-tol30": ["#f60606", "#f5f5f5", "#960a0a", "#451812", "#f0f10a", "#746c5b"],
    "oddie": ["#25561b", "#547e9d", "#48a835", "#395266", "#0d100d", "#dd4f47"],
}


@pytest.mark.parametrize("run_name", list(OWNER_RUNS))
def test_owner_images_at_the_default_extraction(run_name, owner_selection_dir, tmp_path):
    from test_smooth_labels import PARITY

    name, flags, want = OWNER_RUNS[run_name]
    selection = owner_selection_dir(name)     # skips if absent, fails if not the Task 1 files
    out = tmp_path / run_name
    t0 = time.perf_counter()
    rec = run(selection, out, flags=flags)
    dt = time.perf_counter() - t0
    ext = rec["extraction"]["palette"]
    o = rec["outline"]
    assert [e["hex"] for e in ext] == OWNER_EXTRACTED[name], PARITY
    assert (o["family"], o["core"]) == (want["family"], want["core"]), PARITY
    assert [p["hex"] for p in rec["palette"]] == want["final"], PARITY
    assert [e["final_index"] for e in ext] == want["to_final"], PARITY
    labels = np.array(Image.open(out / "labels.png")).astype(np.int32)
    labels[labels == LABELS_OUTSIDE] = OUTSIDE
    digest = hashlib.sha256(labels.tobytes()).hexdigest()[:16]
    log = rec["cleanup"]
    assert (log["passes"], log["pixels_changed"], digest) == want["cleanup"], PARITY
    assert [[p["i"], p["j"]] for p in rec["shade_pairs"]] == want["pairs"], PARITY
    # Task 7e-b: on Roadie only the pupil keeps the core's color; Oddie has no wide area.
    assert [c["area_px"] for c in o["wide_components"] if c["kept"]] == (
        want.get("kept_wide", [])), PARITY
    assert (o["stroke_width_px"], len(o["wide_components"]), o["specks_not_drawn"]) == (
        want["stroke_width_px"], want["n_wide"], want["specks"]), PARITY
    assert rec["ready"] is want["ready"]
    if want["ready"]:
        verify_colors(out, selection)
    else:
        pairs = rec["shade_pairs"]
        assert rec["not_ready_reason"] == not_ready_reason(
            len(want["final"]), 4, len(flags.get("merge", [])), 4, outline=True,
            suggestions=[(p["j"], p["i"], p["hex_j"], p["hex_i"]) for p in pairs])
        if run_name == "oddie-default":
            assert ("consider merge: [[3, 1]] (#395266 into #547e9d)"
                    in rec["not_ready_reason"])
        with pytest.raises(ColorsError, match="not ready"):
            verify_colors(out, selection)
    thin = [f"{e['hex']} {t:.1%}" for e, t in zip(ext, o["thinness"], strict=True)]
    print(f"\n{run_name}: make_colors {dt:.2f} s; thinness {thin}; final {want['final']}; "
          f"ready {rec['ready']}; {rec['not_ready_reason']}; colors_id {rec['colors_id']}")


def test_not_ready_reason_advises_raising_colors_only_below_the_cap():
    at_cap = not_ready_reason(6, 4, 0, 4)
    assert at_cap == ("6 colors remain after cleanup, but colors allows at most 4 (the "
                      "printer's palette); add merge pairs (by extraction index, from "
                      "regions.png) to the config file")
    assert "raise colors" not in at_cap
    below = not_ready_reason(5, 3, 1, 4)
    assert below.startswith("5 colors remain after 1 merge(s) and cleanup, but colors allows "
                            "at most 3; add merge pairs")
    assert below.endswith("or raise colors up to the printer's palette (4)")


def test_not_ready_at_and_below_the_cap_end_to_end(not_ready, sel5, tmp_path):
    assert "raise colors" not in not_ready[0]["not_ready_reason"]       # colors 4 = cap
    rec = run(sel5, tmp_path / "c3", flags={"extract": 5, "colors": 3, "edges": "exact"})
    assert rec["ready"] is False
    assert rec["not_ready_reason"] == not_ready_reason(5, 3, 0, 4)
    assert "or raise colors up to the printer's palette (4)" in rec["not_ready_reason"]


def test_not_ready_reason_names_the_outline_step_when_it_ran():
    assert not_ready_reason(5, 4, 2, 4, outline=True).startswith(
        "5 colors remain after outline handling, 2 merge(s) and cleanup, but")
    assert not_ready_reason(5, 4, 0, 4, outline=True).startswith(
        "5 colors remain after outline handling and cleanup, but")
    assert not_ready_reason(5, 4, 0, 4).startswith("5 colors remain after cleanup, but")


def test_cleanup_fate_is_recorded(tmp_path):
    # A one-pixel color that cleanup merges into its neighbour.
    rgba = np.zeros((60, 60, 4), np.uint8)
    rgba[5:55, 5:55] = (200, 30, 30, 255)
    rgba[30, 30] = (30, 30, 200, 255)
    sel = write_sel(tmp_path / "sel", rgba)
    out = tmp_path / "out"
    rec = run(sel, out, width_mm=5.0, flags={"colors": 2, "outline_color": "none"})
    ext = rec["extraction"]["palette"]
    assert [(e["fate"], e["final_index"]) for e in ext] == [("final", 0), ("cleanup", None)]
    assert ext[1]["hex"] in rec["cleanup"]["dropped_hex"]
    verify_colors(out, sel)
    d = _copy(out, tmp_path, "edited")
    _edit_record(d, lambda r: r["cleanup"].update(dropped_hex=[]))
    with pytest.raises(ColorsError, match="fate 'cleanup' but its hex is not in "
                                          "cleanup.dropped_hex"):
        verify_colors(d, sel)


# --- Task 7c: the outline block, shade pairs, the preview's flags ---------------------------

def green_cartoon() -> np.ndarray:
    """tests/test_color_outline.py's cartoon (a thin black line and ring, a dark red fringe,
    a wide black pupil) with two greens of one hue as its fills: an outline family of two
    colors and one shade pair. At 11 mm over 110 px, 0.1 mm/px."""
    from test_color_outline import cartoon
    rgb, mask = cartoon()
    rgb[(rgb == (200, 30, 30)).all(-1)] = (37, 86, 27)
    rgb[(rgb == (240, 240, 240)).all(-1)] = (72, 168, 53)
    return np.dstack([rgb, np.where(mask, 255, 0).astype(np.uint8)])


@pytest.fixture(scope="module")
def cartoon_done(tmp_path_factory):
    d = tmp_path_factory.mktemp("cartoon")
    sel = write_sel(d / "sel", green_cartoon(), SelectionSpec(keep_at=((30, 70),)))
    out = d / "out"
    return run(sel, out, width_mm=11.0), out, sel


def test_cartoon_record_has_the_family_core_and_a_flagged_pair(cartoon_done):
    rec, out, sel = cartoon_done
    ext = rec["extraction"]["palette"]
    hexes = [e["hex"] for e in ext]
    black, fringe = hexes.index("#0a0a0a"), hexes.index("#6e1414")
    o = rec["outline"]
    assert o["family"] == sorted([black, fringe]) and o["core"] == black
    assert o["family_hex"] == [hexes[i] for i in o["family"]] and o["core_hex"] == "#0a0a0a"
    assert ext[fringe]["fate"] == "outline" and ext[black]["fate"] == "final"
    assert rec["ready"] is True and len(rec["palette"]) == 3
    p = rec["shade_pairs"]
    assert [(x["i"], x["j"], x["merge"]) for x in p] == [(0, 1, [1, 0])]
    assert set(p[0]) == {"i", "hex_i", "j", "hex_j", "dh_deg", "chroma_i", "chroma_j", "dl",
                         "merge"}
    assert rec["methods"]["shade"] == SHADE_METHOD
    assert rec["identity"]["rules"][SHADE_HUE_RULE] == 5.5
    assert rec["identity"]["rules"][SHADE_CHROMA_RULE] == 8.5
    verify_colors(out, sel)


def test_extracted_text_marks_outline_members_core_and_shade_partners(cartoon_done):
    rec = cartoon_done[0]
    ext = rec["extraction"]["palette"]
    o, shade = rec["outline"], rec["shade_pairs"]
    texts = [tdmg.colors.extracted_text(e, o, shade, ext) for e in ext]
    core, fringe = o["core"], next(i for i in o["family"] if i != o["core"])
    assert texts[core] == (f"outline core (thin {o['thinness'][core]:.1%}), kept as final "
                           f"{ext[core]['final_index']}")
    assert texts[fringe] == "outline (thin 100.0%)"
    assert texts[0] == f"final {ext[0]['final_index']}; shade pair with 1"
    assert texts[1].endswith("; shade pair with 0")
    gone = {**ext[core], "fate": "outline", "final_index": None}
    assert tdmg.colors.extracted_text(gone, o, shade, ext).endswith("no wide area left")
    # A merge into a color that cleanup then removed says so.
    fake = [{**e} for e in ext]
    fake[0]["fate"], fake[0]["final_index"] = "cleanup", None
    merged = {**ext[1], "fate": "merged", "final_index": None, "merged_into": 0}
    assert tdmg.colors.extracted_text(merged, o, [], fake) == (
        "merged into 0 (then removed by cleanup)")


def test_preview_ends_the_extraction_panel_with_the_merge_hint():
    assert "add merge: [[from, into]] to the config file" in tdmg.colors.MERGE_HINT
    assert "never merged for you" in tdmg.colors.MERGE_HINT


def test_not_ready_reason_lists_the_flagged_pairs_as_merges():
    r = not_ready_reason(5, 4, 0, 4, outline=True,
                         suggestions=[(2, 0, "#48a835", "#25561b"), (3, 1, "#395266", "#547e9d")])
    assert r == ("5 colors remain after outline handling and cleanup, but colors allows at "
                 "most 4 (the printer's palette); add merge pairs (by extraction index, from "
                 "regions.png) to the config file; flagged shade pairs: consider merge: "
                 "[[2, 0]] (#48a835 into #25561b); consider merge: [[3, 1]] (#395266 into "
                 "#547e9d)")


def test_not_ready_cartoon_suggests_the_flagged_pair(cartoon_done, tmp_path):
    rec = run(cartoon_done[2], tmp_path / "c2", width_mm=11.0, flags={"colors": 2})
    p = rec["shade_pairs"][0]
    assert rec["ready"] is False
    assert rec["not_ready_reason"].endswith(
        f"; flagged shade pairs: consider merge: [[1, 0]] ({p['hex_j']} into {p['hex_i']})")


def _fringe(r):
    o = r["outline"]
    return next(i for i in o["family"] if i != o["core"])


@pytest.mark.parametrize("change, message", [
    (lambda r: r["outline"]["thinness"].__setitem__(0, 0.9), "whose thinness is above"),
    (lambda r: r["outline"]["thinness"].pop(), "outline.thinness must hold"),
    (lambda r: r["outline"]["thinness"].__setitem__(0, 1.5), "outline.thinness must hold"),
    (lambda r: r["outline"].update(family_hex=["#000000", "#000000"]), "outline.family_hex"),
    # Caught first by the fates: the real core (final) is now a non-core member.
    (lambda r: r["outline"].update(core=_fringe(r)), "member other than the core"),
    (lambda r: r["outline"].update(core=0), "outline.core is not in outline.family"),
    (lambda r: r["outline"].update(core_hex="#000000"), "outline.core_hex"),
    (lambda r: r["outline"].update(thresholds={}), "outline.thresholds"),
    (lambda r: r["outline"].update(keep_width={"mm": 0.6, "px": 6.0}), "outline.keep_width"),
    (lambda r: r["extraction"]["palette"][0]["lab"].__setitem__(0, 40.0),
     "lab is not the CIELAB of its rgb"),
    (lambda r: r["extraction"]["palette"][0].update(rgb=[1, 2, 3]), "rgb is not three ints"),
    (lambda r: r["extraction"]["palette"][_fringe(r)].update(fate="cleanup"),
     "an outline-family member other than the core"),
    (lambda r: r["shade_pairs"][0].update(dh_deg=1.0), "shade_pairs are not the pairs"),
    (lambda r: r["shade_pairs"].clear(), "shade_pairs are not the pairs"),
    (lambda r: r["shade_pairs"].append(dict(r["shade_pairs"][0])), "shade_pairs are not"),
])
def test_verify_colors_refuses_edited_outline_and_shade_fields(cartoon_done, tmp_path, change,
                                                                message):
    d = _copy(cartoon_done[1], tmp_path, "colors")
    _edit_record(d, change)
    with pytest.raises(ColorsError, match=message):
        verify_colors(d, cartoon_done[2])


@pytest.mark.parametrize("change, message", [
    (lambda i: i["rules"].pop(SHADE_HUE_RULE), "identity.rules must hold exactly"),
    (lambda i: i["rules"].pop(THIN_SHARE_RULE), "identity.rules must hold exactly"),
    (lambda i: i["rules"].update({KEEP_WIDTH_RULE: 0.6}), "identity.rules must hold exactly"),
    (lambda i: i["rules"].update({SHADE_HUE_RULE: 0.1}), "shade_pairs are not the pairs"),
    (lambda i: i["rules"].update({THIN_SHARE_RULE: 0.99}), "outline.thresholds"),
    (lambda i: i["methods"].update(shade="x"), "methods"),
])
def test_verify_colors_checks_the_outline_and_shade_rules_in_the_identity(
        cartoon_done, tmp_path, change, message):
    d = _copy(cartoon_done[1], tmp_path, "colors")
    _edit_record(d, _edit_identity(change))
    with pytest.raises(ColorsError, match=message):
        verify_colors(d, cartoon_done[2])


def test_verify_colors_checks_the_kept_band_width(cartoon_done, tmp_path):
    out = tmp_path / "keep"
    rec = run(cartoon_done[2], out, width_mm=11.0, flags={"outlines": "keep"})
    assert rec["outline"]["keep_width"] == {"mm": 0.5, "px": 0.5 / rec["mm_per_px"]}
    verify_colors(out, cartoon_done[2])
    for change, message in (
            (lambda r: r["outline"]["keep_width"].update(px=6.5), "outline.keep_width.px"),
            (lambda r: r["outline"]["keep_width"].update(mm=0.7), "outline.keep_width"),
            (lambda r: r["outline"].update(keep_width=None), "outline.keep_width")):
        d = _copy(out, tmp_path, f"k{abs(hash(message + str(id(change))))}")
        _edit_record(d, change)
        with pytest.raises(ColorsError, match=message):
            verify_colors(d, cartoon_done[2])


def test_verify_colors_checks_the_core_is_the_darkest_member(tmp_path):
    # Without the pupil the core keeps no wide area, so every member's fate is outline and
    # only the darkest-member check can catch a wrong core.
    from test_color_outline import PUPIL
    rgba = green_cartoon()
    rgba[PUPIL] = (37, 86, 27, 255)
    sel = write_sel(tmp_path / "sel", rgba, SelectionSpec(keep_at=((30, 70),)))
    out = tmp_path / "out"
    rec = run(sel, out, width_mm=11.0)
    o = rec["outline"]
    assert len(o["family"]) == 2
    assert all(rec["extraction"]["palette"][i]["fate"] == "outline" for i in o["family"])
    verify_colors(out, sel)
    d = _copy(out, tmp_path, "edited")
    _edit_record(d, _fringe_as_core)
    with pytest.raises(ColorsError, match="outline.core is not the darkest family member"):
        verify_colors(d, sel)


def _fringe_as_core(r):
    o = r["outline"]
    o["core"] = _fringe(r)
    o["core_hex"] = r["extraction"]["palette"][o["core"]]["hex"]


def test_verify_colors_allows_last_digit_lab_differences_only(cartoon_done, tmp_path):
    # srgb_to_lab's float powers may differ in the last bits between C libraries, so the
    # recorded Lab is compared to LAB_ABS_TOL (1e-9) per component.
    from tdmg.colors_verify import LAB_ABS_TOL
    assert LAB_ABS_TOL == 1e-9
    d = _copy(cartoon_done[1], tmp_path, "tiny")
    _edit_record(d, lambda r: r["extraction"]["palette"][2]["lab"].__setitem__(
        0, r["extraction"]["palette"][2]["lab"][0] + 1e-12))
    verify_colors(d, cartoon_done[2])
    d = _copy(cartoon_done[1], tmp_path, "big")
    _edit_record(d, lambda r: r["extraction"]["palette"][2]["lab"].__setitem__(
        0, r["extraction"]["palette"][2]["lab"][0] + 1e-6))
    with pytest.raises(ColorsError, match="lab is not the CIELAB of its rgb"):
        verify_colors(d, cartoon_done[2])


def test_keep_merge_into_a_core_with_no_wide_area_is_recorded_and_verified(tmp_path):
    from test_color_outline import PUPIL
    rgba = green_cartoon()
    rgba[PUPIL] = (37, 86, 27, 255)
    sel = write_sel(tmp_path / "sel", rgba, SelectionSpec(keep_at=((30, 70),)))
    core = run(sel, tmp_path / "probe", width_mm=11.0)["outline"]["core"]
    out = tmp_path / "out"
    with pytest.raises(ColorsError, match="the outline core, has no pixel left"):
        run(sel, tmp_path / "drop", width_mm=11.0, flags={"merge": [[1, core]]})
    rec = run(sel, out, width_mm=11.0, flags={"outlines": "keep", "merge": [[1, core]]})
    ext = rec["extraction"]["palette"]
    assert ext[1]["fate"] == "merged" and ext[core]["fate"] == "final"
    assert rec["ready"] is True
    verify_colors(out, sel)


# --- Task 7e-b: the drop's wide areas in the record; the preview ----------------------------

def test_cartoon_record_has_the_stroke_width_and_the_wide_components(cartoon_done):
    rec = cartoon_done[0]
    o = rec["outline"]
    assert o["method"] == "outline-thin-share/3"
    assert isinstance(o["stroke_width_px"], float) and o["stroke_width_px"] > 0
    comps = o["wide_components"]
    assert [c["kept"] for c in comps] == [True]                  # the pupil only
    c = comps[0]
    assert set(c) == {"area_px", "inscribed_px", "centroid", "kept"}
    assert c["inscribed_px"] >= RULES[KEEP_RATIO_RULE].default * o["stroke_width_px"]
    assert abs(c["centroid"][0] - 45.5) < 1 and abs(c["centroid"][1] - 30.5) < 1
    assert o["specks_not_drawn"] is None and o["keep_width"] is None
    assert "1 at least 2 x the stroke width" in o["notes"][0]


def _wide(r):
    return r["outline"]["wide_components"]


@pytest.mark.parametrize("change, message", [
    (lambda r: _wide(r)[0].update(kept=False), r"wide_components\[0\].kept"),
    (lambda r: _wide(r)[0].update(inscribed_px=1.0), r"wide_components\[0\].kept"),
    (lambda r: r["outline"].update(stroke_width_px=100.0), r"wide_components\[0\].kept"),
    (lambda r: r["outline"].update(stroke_width_px=None), r"wide_components\[0\].kept"),
    (lambda r: r["outline"].update(stroke_width_px=-1.0), "stroke_width_px must be null"),
    (lambda r: r["outline"].update(stroke_width_px=True), "stroke_width_px must be null"),
    (lambda r: _wide(r)[0].pop("centroid"), r"wide_components\[0\] must hold"),
    (lambda r: _wide(r)[0].update(area_px=0), r"wide_components\[0\] must hold"),
    (lambda r: _wide(r)[0].update(kept=1), r"wide_components\[0\] must hold"),
    (lambda r: _wide(r)[0].update(centroid=[1.0]), r"wide_components\[0\] must hold"),
    (lambda r: _wide(r)[0].update(centroid=["x", 1.0]), r"wide_components\[0\] must hold"),
    (lambda r: _wide(r)[0].update(centroid=[True, 1.0]), r"wide_components\[0\] must hold"),
    (lambda r: _wide(r)[0].update(centroid=None), r"wide_components\[0\] must hold"),
    (lambda r: _wide(r).append({**_wide(r)[0], "area_px": 10 ** 6}), "largest first"),
    (lambda r: r["outline"].update(wide_components={}), "must be a list"),
    (lambda r: r["outline"].update(specks_not_drawn={"count": 0, "px": 0}),
     "specks_not_drawn"),
    (lambda r: r["outline"].update(keep_width={"mm": 0.45, "px": 4.5}), "outline.keep_width"),
])
def test_verify_colors_checks_the_wide_components(cartoon_done, tmp_path, change, message):
    d = _copy(cartoon_done[1], tmp_path, "colors")
    _edit_record(d, change)
    with pytest.raises(ColorsError, match=message):
        verify_colors(d, cartoon_done[2])


@pytest.mark.parametrize("change, message", [
    (lambda i: i["rules"].pop(KEEP_RATIO_RULE), "identity.rules must hold exactly"),
    (lambda i: i["rules"].update({KEEP_RATIO_RULE: 100.0}), "outline.thresholds"),
    (lambda i: i["settings"].update(outline_width_mm=0.4),
     "must be wider than flat.sliver.opening_width"),
    (lambda i: i["settings"].update(outline_width_mm="0.5"),
     "identity.settings.outline_width_mm is invalid"),
    (lambda i: i["settings"].pop("outline_width_mm"), "identity.settings must hold exactly"),
])
def test_verify_colors_checks_the_ratio_rule_and_the_outline_width(cartoon_done, tmp_path,
                                                                   change, message):
    d = _copy(cartoon_done[1], tmp_path, "colors")
    _edit_record(d, _edit_identity(change))
    with pytest.raises(ColorsError, match=message):
        verify_colors(d, cartoon_done[2])


def test_keep_records_the_specks_and_the_width_from_the_config(cartoon_done, tmp_path):
    cfg = tmp_path / "c.yaml"
    cfg.write_bytes(b"outlines: keep\noutline_width_mm: 0.8\n")
    out = tmp_path / "keep"
    rec = run(cartoon_done[2], out, width_mm=11.0, config_path=cfg)
    o = rec["outline"]
    assert rec["identity"]["settings"]["outline_width_mm"] == 0.8
    assert rec["settings"]["sources"]["outline_width_mm"] == "config"
    assert o["keep_width"] == {"mm": 0.8, "px": 0.8 / rec["mm_per_px"]}
    # The pupil's four rounded-off corners are thin, so they are specks (not redrawn).
    assert o["specks_not_drawn"] == {"count": 4, "px": 12}
    verify_colors(out, cartoon_done[2])
    for change, message in (
            (lambda r: r["outline"].update(specks_not_drawn=None), "specks_not_drawn"),
            (lambda r: r["outline"]["specks_not_drawn"].update(px=0), "specks_not_drawn"),
            (lambda r: r["outline"]["specks_not_drawn"].update(count=-1), "specks_not_drawn"),
            (lambda r: r["outline"]["keep_width"].update(mm=0.45), "outline.keep_width")):
        d = _copy(out, tmp_path, f"s{abs(hash(message + str(id(change))))}")
        _edit_record(d, change)
        with pytest.raises(ColorsError, match=message):
            verify_colors(d, cartoon_done[2])


def test_the_preview_background_is_a_mid_grey_checker():
    from tdmg.colors import BACKGROUND_SHADES, background
    from tdmg.selection import CHECKER_CELL_PX, CHECKER_SHADES
    assert BACKGROUND_SHADES == (112, 144)
    # Far from white (the owner's white is 245) and from tdmg select's light checker
    # (200/235). The 50 grey levels are a display margin chosen for this test, not a rule:
    # the lighter background shade (144) is 56 below select's darker one (200).
    assert max(BACKGROUND_SHADES) < min(CHECKER_SHADES) - 50
    b = background(20, 20)
    assert b.shape == (20, 20, 3) and (b[..., 0] == b[..., 2]).all()
    assert tuple(b[0, 0]) == (144,) * 3 and tuple(b[0, CHECKER_CELL_PX]) == (112,) * 3
    assert tuple(b[CHECKER_CELL_PX, CHECKER_CELL_PX]) == (144,) * 3


def test_regions_png_shows_the_background_outside_the_subject(done):
    rec, out = done
    img = np.array(Image.open(out / "regions.png"))
    h, w = rec["input"]["height_px"], rec["input"]["width_px"]
    p = PREVIEW_SCALE
    board = tdmg.colors.background(h * p, w * p)
    left, right = img[:h * p, :w * p], img[:h * p, w * p:2 * w * p]
    assert np.array_equal(left[0, 0], board[0, 0]) and np.array_equal(right[0, 0], board[0, 0])
    assert rec["preview"]["background"] == {"checker_shades": [112, 144], "cell_px": 8}
    assert rec["preview"]["outer_outline_smoothing"] == {"rule": "flat.smooth.sigma_px",
                                                         "sigma_px": 2.5}


def test_the_smoothed_outer_outline_keeps_a_straight_edge_and_rounds_a_corner():
    from tdmg.colors import outline_preview_mask
    mask = np.zeros((60, 80), bool)
    mask[10:50, 10:70] = True
    m = outline_preview_mask(mask, 2.5)
    p = PREVIEW_SCALE
    assert m.shape == (60 * p, 80 * p)
    big = np.repeat(np.repeat(mask, p, axis=0), p, axis=1)
    # Along the middle of each straight edge, exactly the enlarged mask.
    assert np.array_equal(m[20 * p:40 * p, :], big[20 * p:40 * p, :])     # image rows 20..39
    assert np.array_equal(m[:, 25 * p:55 * p], big[:, 25 * p:55 * p])     # columns 25..54
    # The corner is rounded: the corner pixel of the mask is outside the smoothed outline.
    assert big[10 * p, 10 * p] and not m[10 * p, 10 * p]
    assert (m & ~big).sum() == 0               # a convex shape only loses its corners


def test_the_preview_outline_is_flats_uncleaned_smoothed_outline():
    # The preview samples smooth_outline at the preview pixel centres. tdmg flat (at its
    # default smooth_px) builds from the same outline through to_model and checks it with
    # rasterise. Scaled by PREVIEW_SCALE about the origin, rasterise's pixel centres are
    # the preview's, so the two agree before flat's clean (which also rounds convex
    # corners and drops islands, not shown in the preview).
    from shapely import affinity

    from tdmg.colors import outline_preview_mask
    from tdmg.flat import rasterise, to_model
    from tdmg.smoothing import smooth_outline
    yy, xx = np.mgrid[0:70, 0:90]
    mask = ((yy - 35) ** 2 / 25 ** 2 + (xx - 40) ** 2 / 30 ** 2 <= 1) | (
        (yy >= 30) & (yy < 40) & (xx >= 60) & (xx < 88))
    mask[35, 50] = False                        # a one-pixel hole the blur closes
    p = PREVIEW_SCALE
    geom = affinity.scale(smooth_outline(mask, 2.5), p, p, origin=(0, 0))
    model, transform = to_model(geom, 60.0)
    parts = list(getattr(model, "geoms", [model]))
    want = rasterise(parts, transform, (70 * p, 90 * p))
    got = outline_preview_mask(mask, 2.5)
    assert want.sum() > 0 and np.array_equal(got, want)


def test_the_right_panel_fills_a_notch_the_smoothing_closes(tmp_path):
    # A 1 px notch in the subject's edge: smoothing at 2.5 px closes it, so the right panel
    # shows a color there (the nearest one), not the background, while the left panel
    # (the cutout) still shows the background.
    rgba = np.zeros((80, 120, 4), np.uint8)
    rgba[10:70, 10:110] = (200, 30, 30, 255)
    rgba[10:70, 60:110] = (30, 30, 200, 255)
    rgba[30, 109] = 0                          # one pixel of the right edge removed
    sel = write_sel(tmp_path / "sel", rgba, SelectionSpec(keep_at=((40, 40),)))
    rec = run(sel, tmp_path / "out", flags={"outline_color": "none"})
    mask = read_selection(sel).mask
    r, c = 30, 109
    assert not mask[r, c]
    img = np.array(Image.open(tmp_path / "out" / "regions.png"))
    h, w = mask.shape
    p = PREVIEW_SCALE
    right = img[:h * p, w * p:2 * w * p]
    left = img[:h * p, :w * p]
    board = tdmg.colors.background(h * p, w * p)
    y, x = r * p, c * p
    assert np.array_equal(left[y, x], board[y, x])
    blue = next(e["rgb"] for e in rec["palette"] if e["hex"] == "#1e1ec8")
    assert right[y, x].tolist() == blue


# --- Task 8 Codex review: what verify_colors must refuse ---------------------------------

def _set_setting(key, value):
    """Change a resolved setting in the identity and its record copy, colors_id recomputed."""
    def edit(r):
        r["identity"]["settings"][key] = value
        r["settings"]["settings"][key] = value
        r["colors_id"] = colors_id(r["identity"])
    return edit


def test_verify_colors_refuses_colors_above_the_printers_cap(not_ready, sel5, tmp_path):
    # A not-ready 5-color plan made "ready" by raising colors to 5 (above the A1's 4).
    d = _copy(not_ready[1], tmp_path, "colors")

    def make_ready(r):
        _set_setting("colors", 5)(r)
        r.update(ready=True, not_ready_reason=None)
    _edit_record(d, make_ready)
    with pytest.raises(ColorsError, match=r"identity.settings.colors .*palette cap"):
        verify_colors(d, sel5)


@pytest.mark.parametrize("base, message", [
    (4, "base 4 is not a color index"), (None, "identity.settings.base is null")])
def test_verify_colors_refuses_a_base_outside_the_palette(done, sel, tmp_path, base, message):
    d = _copy(done[1], tmp_path, "colors")

    def edit(r):
        _set_setting("base", base)(r)
        r["base_index"] = base
        for p in r["palette"]:
            p["base"] = False
    _edit_record(d, edit)
    with pytest.raises(ColorsError, match=message):
        verify_colors(d, sel)


def test_verify_colors_refuses_an_unsupported_method(done, sel, tmp_path):
    d = _copy(done[1], tmp_path, "colors")

    def edit(r):
        for m in (r["identity"]["methods"], r["methods"]):
            m["labels"] = "unknown-future-method/999"
        r["colors_id"] = colors_id(r["identity"])
    _edit_record(d, edit)
    with pytest.raises(ColorsError, match="not the methods this version implements"):
        verify_colors(d, sel)


def test_verify_colors_refuses_labels_moved_by_hand(done, sel, tmp_path):
    # The foreground labels shifted cyclically (the counts stay), labels.png's hash updated:
    # every earlier check passes, the rebuild does not.
    d = _copy(done[1], tmp_path, "colors")
    labels = np.array(Image.open(d / "labels.png"))
    inside = labels != LABELS_OUTSIDE
    labels[inside] = np.roll(labels[inside], 1000)
    Image.fromarray(labels).save(d / "labels.png")
    digest = hashlib.sha256((d / "labels.png").read_bytes()).hexdigest()
    _edit_record(d, lambda r: r["outputs"].update({"labels.png": digest}))
    with pytest.raises(ColorsError, match="labels.png differs from the plan rebuilt"):
        verify_colors(d, sel)


def test_verify_colors_refuses_a_record_field_changed_by_hand(done, sel, tmp_path):
    d = _copy(done[1], tmp_path, "colors")
    _edit_record(d, lambda r: r["quantize"].update(iterations=r["quantize"]["iterations"] + 1))
    with pytest.raises(ColorsError, match="rebuilt from its identity at quantize.iterations"):
        verify_colors(d, sel)


def test_verify_colors_ignores_only_the_unrendered_fields(done, sel, tmp_path):
    d = _copy(done[1], tmp_path, "colors")

    def edit(r):
        r["tdmg_version"] = "0.0.0-other"
        r["environment"] = {name: "other" for name in r["environment"]}   # form checked
        r["smoothing"]["vanished"] = [{"index": 0, "hex": r["palette"][0]["hex"]}]
        r["settings"]["sources"]["colors"] = "config"
    _edit_record(d, edit)
    verify_colors(d, sel)


def test_a_color_the_kept_band_covers_has_fate_band(cartoon_done, tmp_path):
    # A 5 mm band on the 11 mm cartoon paints over two whole colors. Before the fix, their
    # fate was cleanup with no cleanup entry, and verify_colors refused a ready plan.
    sel = cartoon_done[2]
    cfg = tmp_path / "wide.yaml"
    cfg.write_bytes(b"outlines: keep\noutline_width_mm: 5.0\n")
    rec = run(sel, tmp_path / "out", width_mm=11.0, config_path=cfg)
    fates = [e["fate"] for e in rec["extraction"]["palette"]]
    assert fates.count("band") == 2 and rec["ready"]
    assert all(e["final_index"] is None for e in rec["extraction"]["palette"]
               if e["fate"] == "band")
    verify_colors(tmp_path / "out", sel)
    d = _copy(tmp_path / "out", tmp_path, "drop")

    def as_drop(r):
        _set_setting("outlines", "drop")(r)
        r["outline"]["outlines"] = "drop"
    _edit_record(d, as_drop)
    with pytest.raises(ColorsError, match="covered by the kept band"):
        verify_colors(d, sel)


OPENING = "flat.sliver.opening_width"


def test_verify_colors_refuses_rule_values_other_than_the_registrys(sel, tmp_path):
    # Reviewer I-1: a lowered printability limit, with the record kept consistent.
    lax = {**RULES, OPENING: RULES[OPENING].model_copy(update={"default": 0.3})}
    run(sel, tmp_path / "lax", rules=lax)
    verify_colors(tmp_path / "lax", sel, rules=lax)          # consistent with its own rules
    with pytest.raises(ColorsError, match=r"other rule values .*flat.sliver.opening_width"):
        verify_colors(tmp_path / "lax", sel)


@pytest.mark.parametrize("change", [
    lambda r: r["palette"][0].update(count=float(r["palette"][0]["count"])),
    lambda r: r["input"].update(width_px=float(r["input"]["width_px"])),
    lambda r: r["quantize"].update(iterations=r["quantize"]["iterations"] + 1e-10),
], ids=["count", "width_px", "iterations"])
def test_verify_colors_refuses_an_int_written_as_a_float(done, sel, tmp_path, change):
    # Reviewer I-2: 200.0 == 200 in Python, but a record field keeps its type.
    d = _copy(done[1], tmp_path, "colors")
    _edit_record(d, change)
    with pytest.raises(ColorsError):
        verify_colors(d, sel)


def test_verify_colors_refuses_a_settings_copy_of_another_type(done, sel, tmp_path):
    d = _copy(done[1], tmp_path, "colors")
    _edit_record(d, lambda r: r["settings"]["settings"].update(colors=4.0))
    with pytest.raises(ColorsError, match="settings.settings"):
        verify_colors(d, sel)


@pytest.mark.parametrize("vanished", ["anything", [{"index": 9, "hex": "#000000"}],
                                      [{"index": 0}]])
def test_verify_colors_checks_the_form_of_vanished(done, sel, tmp_path, vanished):
    d = _copy(done[1], tmp_path, "colors")
    _edit_record(d, lambda r: r["smoothing"].update(vanished=vanished))
    with pytest.raises(ColorsError, match="smoothing.vanished"):
        verify_colors(d, sel)


@pytest.mark.parametrize("change", [
    lambda b: b.update(config_sha256="zz"),
    lambda b: b.update(extra=1),
    lambda b: b["sources"].update(colors="chat"),
    lambda b: b["sources"].pop("edges"),
], ids=["hash", "extra key", "unknown source", "missing source"])
def test_verify_colors_checks_the_form_of_the_settings_block(done, sel, tmp_path, change):
    d = _copy(done[1], tmp_path, "colors")
    _edit_record(d, lambda r: change(r["settings"]))
    with pytest.raises(ColorsError, match="settings must hold settings, sources"):
        verify_colors(d, sel)


@pytest.mark.parametrize("change", [
    lambda r: r.pop("tdmg_version"),
    lambda r: r.update(tdmg_version=7),
    lambda r: r.update(tdmg_version=""),
    lambda r: r.pop("environment"),
    lambda r: r.update(environment=[]),
    lambda r: r["environment"].pop("numpy"),
    lambda r: r["environment"].update(numpy=2),
    lambda r: r["environment"].update(extra="1"),
], ids=["no version", "int version", "empty version", "no environment", "list environment",
        "missing library", "int library version", "extra library"])
def test_verify_colors_checks_the_form_of_the_software_fields(done, sel, tmp_path, change):
    # Codex review 2 (research/reviews/2026-11-11-color-palette), finding 2: these are
    # not rebuilt (they may name an older version), so their form is checked instead.
    d = _copy(done[1], tmp_path, "colors")
    _edit_record(d, change)
    with pytest.raises(ColorsError, match="tdmg_version must be a version string"):
        verify_colors(d, sel)


def test_verify_colors_accepts_an_older_tdmg_version(done, sel, tmp_path):
    d = _copy(done[1], tmp_path, "colors")
    _edit_record(d, lambda r: r.update(tdmg_version="0.0.1"))
    verify_colors(d, sel)


def test_verify_colors_refuses_a_png_pillow_will_not_decode(done, sel, tmp_path):
    # Codex review 2 (research/reviews/2026-11-11-color-palette), finding 1: a compressed
    # text chunk over Pillow's MAX_TEXT_CHUNK made Image.open raise ValueError, which
    # escaped as a raw ValueError.
    from PIL import PngImagePlugin
    d = _copy(done[1], tmp_path, "colors")
    labels = np.array(Image.open(d / "labels.png"))
    info = PngImagePlugin.PngInfo()
    info.add_text("k", "x" * (PngImagePlugin.MAX_TEXT_CHUNK + 1), zip=True)
    Image.fromarray(labels).save(d / "labels.png", pnginfo=info)
    digest = hashlib.sha256((d / "labels.png").read_bytes()).hexdigest()
    _edit_record(d, lambda r: r["outputs"].update({"labels.png": digest}))
    with pytest.raises(ColorsError, match="labels.png is not a readable image"):
        verify_colors(d, sel)


# --- widen lines, Task 2: thin_lines remove leaves the plan as it was ----------------------

# Computed on 2026-11-19 (Windows PC) with the code of commit 6d22cd5, before the
# thin_lines and line_width_mm settings existed: `git worktree add <tmp> 6d22cd5`, then,
# with PYTHONPATH=<tmp>/src, make_colors on this file's `sel` fixture (roadie_like, the
# default SelectionSpec) at 60 mm with no flags, without a config file ("default") and
# with a config file holding b"outline_width_mm: 0.6\n" ("config"). On that machine the
# whole colors.json, labels.png and regions.png were also byte-identical before and after
# the change (docs/plans/2026-11-19-widen-lines.md, "byte-identical when off").
# colors_id hashes the identity: the selection's hashes (pinned on every CI platform by
# tests/test_selection.py's golden test), the settings, the rule values and the methods.
# The record and labels hold quantize's and cleanup's float results. Pinned by hash, they
# differed between the PC and the Windows CI runner (CI run for 844165b), so they are not
# pinned; test_thin_lines_remove_written_out_is_the_plan_left_out compares two builds
# instead.
BEFORE_THIN_LINES = {
    "default": {"colors_id": "10a973984603cb6cf8e1fc5a2cd0fee64cb98efbe9a60aa9afce1b98ae1ecb69"},
    "config": {"colors_id": "9375b9cdb476a68c4a1c22ca9acbaf8e50e83e2047e2496f49744965124a2a35"},
}
LINE_KEYS = ("thin_lines", "line_width_mm")


def _stable(out, drop=()):
    """colors.json without the UNRENDERED_FIELDS and the dotted fields in drop."""
    rec = json.loads((out / "colors.json").read_bytes())
    for field in (*UNRENDERED_FIELDS, *drop):
        *parents, last = field.split(".")
        d = rec
        for p in parents:
            d = d[p]
        del d[last]
    return rec


def _build(sel, out, text):
    cfg = None
    if text is not None:
        cfg = out.parent / f"{out.name}.yaml"
        cfg.write_bytes(text.encode())
    return run(sel, out, config_path=cfg)


@pytest.mark.parametrize("case, text", [("default", None),
                                        ("config", "outline_width_mm: 0.6\n")])
def test_thin_lines_remove_gives_the_plan_from_before_the_setting(sel, tmp_path, case, text):
    out = tmp_path / "out"
    rec = _build(sel, out, text)
    assert rec["colors_id"] == BEFORE_THIN_LINES[case]["colors_id"]
    for key in LINE_KEYS:
        assert key not in rec["identity"]["settings"]
        assert key not in rec["settings"]["settings"]
        assert key not in rec["settings"]["sources"]
    verify_colors(out, sel)


@pytest.mark.parametrize("text", ["thin_lines: remove\n",
                                  "thin_lines: remove\nline_width_mm: 0.5\n"])
def test_thin_lines_remove_written_out_is_the_plan_left_out(sel, tmp_path, done, text):
    # On every platform: the plan with thin_lines: remove written out (with or without a
    # line width) is the plan with no config file, but for the config file's hash.
    out = tmp_path / "out"
    rec = _build(sel, out, text)
    left_out_rec, left_out = done
    assert rec["colors_id"] == left_out_rec["colors_id"] == (
        BEFORE_THIN_LINES["default"]["colors_id"])
    assert rec["settings"]["config_sha256"] is not None
    for name in ("labels.png", "regions.png"):
        assert (np.asarray(Image.open(out / name)) ==
                np.asarray(Image.open(left_out / name))).all(), name
    drop = ("settings.config_sha256",)
    assert _stable(out, drop) == _stable(left_out, drop)
    verify_colors(out, sel)


def test_no_thin_lines_key_runs_no_line_code_and_gives_the_same_bytes(sel, tmp_path, done,
                                                                      monkeypatch):
    """Codex review of the fixes, 2026-11-19, finding 6: with no thin_lines key (no config
    file) the line step does not run at all: with every line function made to fail, the
    plan's files are byte for byte those of the plan made without that (whole colors.json
    included, config_sha256 and all). Its identity is the one from before the setting
    existed (test_thin_lines_remove_gives_the_plan_from_before_the_setting); across
    versions and machines, tdmg library verify roadie-drop compares the whole files."""
    def fail(*args, **kwargs):
        raise AssertionError("line code ran without thin_lines")
    for name in ("find_lines", "paint_lines", "draw_lines", "closing_params", "lines_block"):
        monkeypatch.setattr(tdmg.colors, name, fail)
    out = tmp_path / "out"
    run(sel, out)
    for name in ("colors.json", "labels.png", "regions.png"):
        assert (out / name).read_bytes() == (done[1] / name).read_bytes(), name


def test_thin_lines_widen_is_recorded_in_the_settings_and_the_identity(sel, tmp_path, done):
    cfg = tmp_path / "c.yaml"
    cfg.write_bytes(b"thin_lines: widen\n")
    out = tmp_path / "out"
    rec = run(sel, out, config_path=cfg)
    assert rec["identity"]["settings"]["thin_lines"] == "widen"
    assert rec["identity"]["settings"]["line_width_mm"] == 0.41
    assert rec["settings"]["settings"] == rec["identity"]["settings"]
    assert rec["settings"]["sources"]["thin_lines"] == "config"
    assert rec["settings"]["sources"]["line_width_mm"] == "rule"
    assert rec["colors_id"] != done[0]["colors_id"]
    assert verify_colors(out, sel).settings["thin_lines"] == "widen"


def _add_line_keys(r):
    extra = {"thin_lines": "remove", "line_width_mm": 0.41}
    r["identity"]["settings"].update(extra)
    r["settings"]["settings"].update(extra)
    r["settings"]["sources"].update(thin_lines="config", line_width_mm="rule")
    r["colors_id"] = colors_id(r["identity"])


def _edit_width(width):
    def change(r):
        r["identity"]["settings"]["line_width_mm"] = width
        r["settings"]["settings"]["line_width_mm"] = width
        r["colors_id"] = colors_id(r["identity"])
    return change


def _drop_width(r):
    r["identity"]["settings"].pop("line_width_mm")
    r["settings"]["settings"].pop("line_width_mm")
    r["colors_id"] = colors_id(r["identity"])


def test_verify_colors_refuses_line_keys_under_remove(done, sel, tmp_path):
    # Absent means remove; written out, the same plan would have a second colors_id.
    d = _copy(done[1], tmp_path, "colors")
    _edit_record(d, _add_line_keys)
    with pytest.raises(ColorsError, match="identity.settings must hold exactly"):
        verify_colors(d, sel)


@pytest.fixture(scope="module")
def widened(sel, tmp_path_factory):
    folder = tmp_path_factory.mktemp("widen")
    cfg = folder / "c.yaml"
    cfg.write_bytes(b"thin_lines: widen\n")
    run(sel, folder / "out", config_path=cfg)
    return folder / "out"


@pytest.mark.parametrize("change, message", [
    (_drop_width, "identity.settings must hold exactly"),
    (lambda r: r["settings"]["sources"].pop("thin_lines"),
     "settings must hold settings, sources"),
    (_edit_width(0.4), r"line_width_mm \(0.4 mm\) must be wider"),
    (_edit_width("0.5"), "identity.settings.line_width_mm is invalid"),
])
def test_verify_colors_checks_the_line_keys_under_widen(widened, sel, tmp_path, change,
                                                        message):
    d = _copy(widened, tmp_path, "colors")
    _edit_record(d, change)
    with pytest.raises(ColorsError, match=message):
        verify_colors(d, sel)



# --- widen lines, Task 5: the lines block, the preview and verify -------------------------

LINE_WIDTH_MM = 18.1      # lined_disc's disc is 181 px across: 0.1 mm/px
# The line rules a lines block records: not color.lines.width, which only gives
# line_width_mm's default (recorded as settings.line_width_mm; Codex review 2026-11-19,
# finding 5).
LINE_RULE_IDS = ("color.lines.host_share", "color.lines.min_elongation",
                 "color.lines.loop_path_factor", "color.lines.run_tolerance",
                 "color.lines.close_reach", "color.lines.ridge_smooth")


def _widen_plan(folder, rgba, text=b"thin_lines: widen\n"):
    sel = write_sel(folder / "sel", rgba)
    cfg = folder / "c.yaml"
    cfg.write_bytes(text)
    rec = run(sel, folder / "out", width_mm=LINE_WIDTH_MM, config_path=cfg)
    return sel, folder / "out", rec


@pytest.fixture(scope="module")
def lined(tmp_path_factory):
    return _widen_plan(tmp_path_factory.mktemp("lined"), lined_disc())


def _ext_index(rec, hex_code):
    return next(e["index"] for e in rec["extraction"]["palette"] if e["hex"] == hex_code)


RED_HEX, BROWN_HEX = "#c81e1e", "#82552d"


def test_widen_records_the_lines_block(lined):
    sel, out, rec = lined
    assert rec["schema"] == "tdmg.colors/5"
    assert rec["methods"]["lines"] == LINES_METHOD == rec["identity"]["methods"]["lines"]
    rules = rec["identity"]["rules"]
    assert rules["color.lines.host_share"] == RULES["color.lines.host_share"].default
    assert rules["color.lines.min_elongation"] == RULES["color.lines.min_elongation"].default
    assert "color.lines.width" not in rules          # hashed as settings.line_width_mm
    block = rec["lines"]
    assert set(block) == {"method", "width_mm", "width_px", "rules", "drawn_after", "notes",
                          "items"}
    assert block["method"] == LINES_METHOD
    assert block["width_mm"] == 0.41 == rec["identity"]["settings"]["line_width_mm"]
    assert block["width_px"] == 0.41 / rec["mm_per_px"]
    assert block["rules"] == {rid: float(RULES[rid].default) for rid in LINE_RULE_IDS}
    assert "untested" in block["notes"][0] and "opening_width" in block["notes"][0]
    (item,) = block["items"]
    red, brown = _ext_index(rec, RED_HEX), _ext_index(rec, BROWN_HEX)
    ext = rec["extraction"]["palette"]
    assert (item["color"], item["host"]) == (red, brown)
    assert (item["color_final"], item["host_final"]) == (ext[red]["final_index"],
                                                          ext[brown]["final_index"])
    assert item["drawn"] is True and item["reason"] is None
    assert item["area_px"] == 3 * 110
    ridge = np.array(item["ridge"])
    # Half pixels: the 3 px line is image rows 120-122, so half-pixel rows 240-245.
    assert ridge[:, 0].min() >= 240 and ridge[:, 0].max() <= 245
    assert ridge[:, 1].min() >= 80 and ridge[:, 1].max() < 300
    assert item["ridge"] == sorted(item["ridge"])
    verify_colors(out, sel)


def _right_panel_px(png, row, col, width_px):
    """regions.png's right-panel colour at image pixel (row, col)."""
    im = np.asarray(Image.open(png).convert("RGB"))
    p = PREVIEW_SCALE
    return tuple(int(v) for v in im[row * p + 1, width_px * p + col * p + 1])


def test_widen_draws_the_line_in_the_preview_and_remove_does_not(lined, tmp_path):
    sel, out, rec = lined
    removed = run(sel, tmp_path / "rm", width_mm=LINE_WIDTH_MM)
    assert removed["schema"] == REMOVE_RECORD_SCHEMA and "lines" not in removed
    assert "lines" not in removed["methods"]
    w = rec["input"]["width_px"]
    item = rec["lines"]["items"][0]
    red = tuple(rec["palette"][item["color_final"]]["rgb"])
    brown = tuple(rec["palette"][item["host_final"]]["rgb"])
    for col in (60, 95, 130):
        assert _right_panel_px(out / "regions.png", 121, col, w) == red
        assert _right_panel_px(tmp_path / "rm" / "regions.png", 121, col, w) == brown
    # The legend line adds strip rows (wrapped); the left panel is the remove plan's.
    a = np.asarray(Image.open(out / "regions.png"))
    b = np.asarray(Image.open(tmp_path / "rm" / "regions.png"))
    assert a.shape[0] > b.shape[0] and (a.shape[0] - b.shape[0]) % (ROW_PX * PREVIEW_SCALE) == 0
    h = rec["input"]["height_px"] * PREVIEW_SCALE
    assert (a[:h, :w * PREVIEW_SCALE] == b[:h, :w * PREVIEW_SCALE]).all()
    assert lines_legend(rec["lines"]) == (
        "lines: 1 drawn at 0.41 mm after cleanup (thin_lines: widen); untested in print")
    # labels.png is the cleaned map, without the line, as under remove.
    assert (np.asarray(Image.open(out / "labels.png"))
            == np.asarray(Image.open(tmp_path / "rm" / "labels.png"))).all()


def test_a_line_whose_color_cleanup_removed_is_recorded_not_drawn(tmp_path):
    # outline_color none: red, thin everywhere without the garnish, would otherwise be the
    # outline family, and lines are found only outside it.
    sel, out, rec = _widen_plan(tmp_path, lined_disc(garnish=False),
                                text=b"thin_lines: widen\noutline_color: none\n")
    (item,) = rec["lines"]["items"]
    assert item["color_final"] is None and item["drawn"] is False
    assert "has no final color (fate cleanup)" in item["reason"]
    assert lines_legend(rec["lines"]) == (
        "lines: 0 drawn at 0.41 mm after cleanup (thin_lines: widen), 1 found but not "
        "drawn; untested in print")
    verify_colors(out, sel)


def test_a_line_merged_into_its_host_is_recorded_not_drawn(lined, tmp_path):
    red, brown = _ext_index(lined[2], RED_HEX), _ext_index(lined[2], BROWN_HEX)
    sel, out, rec = _widen_plan(tmp_path, lined_disc(), text=(
        f"thin_lines: widen\nmerge: [[{red}, {brown}]]\n".encode()))
    (item,) = rec["lines"]["items"]
    assert item["color_final"] == item["host_final"] is not None
    assert item["drawn"] is False and "same final color" in item["reason"]
    verify_colors(out, sel)


def test_a_line_merged_into_a_color_cleanup_removed_names_the_target(tmp_path):
    # Red is only the thin line (outline_color none, so it is not the outline family) and
    # is merged into a green speck below the island area; cleanup then removes green.
    rgba = lined_disc(garnish=False)
    rgba[60:65, 60:65] = (30, 160, 60, 255)
    folder = tmp_path / "probe"
    folder.mkdir()
    probe = _widen_plan(folder, rgba, text=b"thin_lines: widen\noutline_color: none\n")[2]
    red, green = _ext_index(probe, RED_HEX), _ext_index(probe, "#1ea03c")
    sel, out, rec = _widen_plan(tmp_path, rgba, text=(
        f"thin_lines: widen\noutline_color: none\nmerge: [[{red}, {green}]]\n".encode()))
    (item,) = rec["lines"]["items"]
    assert item["color"] == red and item["color_final"] is None and not item["drawn"]
    assert f"merged into {green}, fate cleanup" in item["reason"]
    verify_colors(out, sel)


def test_a_line_whose_host_has_no_final_color_is_not_drawn(lined, tmp_path, monkeypatch):
    # A host with no final index does not arise on a small fixture (the host surrounds
    # the line, so cleanup keeps it), so the plan is patched to say cleanup removed it.
    sel, _, rec0 = lined
    host = rec0["lines"]["items"][0]["host"]
    real = tdmg.colors.plan_colors

    def patched(*a, **kw):
        plan = real(*a, **kw)
        return dataclasses.replace(
            plan, fate=tuple("cleanup" if i == host else f for i, f in enumerate(plan.fate)),
            final_index=tuple(None if i == host else f
                              for i, f in enumerate(plan.final_index)))
    monkeypatch.setattr(tdmg.colors, "plan_colors", patched)
    rec = run(sel, tmp_path / "out", width_mm=LINE_WIDTH_MM, flags={"thin_lines": "widen"})
    (item,) = rec["lines"]["items"]
    assert item["host_final"] is None and item["drawn"] is False
    assert item["reason"] == (f"its host {host} ({item['host_hex']}) has no final color "
                              "(fate cleanup)")


def _ring_image(phase=0.17):
    """Codex review 2026-11-19, finding 1: a closed red ring in brown, radius 25 px, half
    width 1.5 + 0.5 cos(angle + phase) px, with a red garnish so that red stays a final
    color."""
    img = np.zeros((200, 200, 4), np.uint8)
    cv2.circle(img, (100, 100), 90, (130, 85, 45, 255), -1)
    cv2.circle(img, (150, 50), 15, (200, 30, 30, 255), -1)
    yy, xx = np.mgrid[0:200, 0:200].astype(float)
    d = np.hypot(yy - 100, xx - 100) - 25
    half = 1.5 + 0.5 * np.cos(np.arctan2(yy - 100, xx - 100) + phase)
    img[np.abs(d) < half] = (200, 30, 30, 255)
    return img


def test_a_varying_width_ring_stays_closed(tmp_path):
    """The ring's ridge breaks into pieces; its closing gap is longer than every bridge
    the spanning tree needs. Drawn after cleanup and smoothing, the ring must still part
    the brown inside it from the brown outside it."""
    sel, out, rec = _widen_plan(tmp_path, _ring_image(),
                                text=b"thin_lines: widen\noutline_color: none\n")
    (item,) = [it for it in rec["lines"]["items"] if it["drawn"]]
    v = verify_colors(out, sel)
    s = v.supersample
    drawn = draw_recorded_lines(smooth_labels(v.labels, v.sigma_px, s).fine, s, rec["lines"])
    four = ndimage.generate_binary_structure(2, 1)
    parts, _ = ndimage.label(drawn != item["color_final"], structure=four)
    assert parts[100 * s, 100 * s] != parts[100 * s, 140 * s]


def _fringed_line():
    """Codex review 2026-11-19, finding 3: lined_disc with a 1 px black fringe above and
    below the red line, so outlines: keep redraws a band over it."""
    img = lined_disc()
    (r0, r1), (c0, c1) = LINE_ROWS, LINE_COLS
    img[r0 - 1, c0:c1] = (15, 10, 10, 255)
    img[r1, c0:c1] = (15, 10, 10, 255)
    return img


def test_a_line_the_kept_band_covers_is_recorded_not_drawn(tmp_path):
    sel, out, rec = _widen_plan(tmp_path / "keep", _fringed_line(),
                                text=b"thin_lines: widen\noutlines: keep\n")
    (item,) = [it for it in rec["lines"]["items"] if it["color_hex"] == RED_HEX]
    assert item["color_final"] is not None and item["host_final"] is not None
    assert item["color_final"] != item["host_final"]
    assert item["drawn"] is False and "paints no pixel" in item["reason"]
    assert lines_legend(rec["lines"]).startswith("lines: 0 drawn")
    v = verify_colors(out, sel)            # the rebuild gives the same block
    fine = smooth_labels(v.labels, v.sigma_px, v.supersample).fine
    assert np.array_equal(draw_recorded_lines(fine, v.supersample, rec["lines"]), fine)
    # With outlines: drop the same line is there to draw, and is drawn.
    _, _, dropped = _widen_plan(tmp_path / "drop", _fringed_line(),
                                text=b"thin_lines: widen\noutlines: drop\n")
    (item,) = [it for it in dropped["lines"]["items"] if it["color_hex"] == RED_HEX]
    assert item["drawn"] is True and item["reason"] is None


def _with_default(rule_id, value):
    rules = dict(RULES)
    rules[rule_id] = RULES[rule_id].model_copy(update={"default": value})
    return rules


def test_an_explicit_line_width_survives_a_change_to_the_unused_default(tmp_path):
    """Codex review 2026-11-19, finding 5: the width rule only gives line_width_mm's
    default, so with line_width_mm set, changing only that default leaves the record
    valid (as for outline_width_mm and color.outline.keep_width)."""
    sel, out, _ = _widen_plan(tmp_path / "lines", lined_disc(),
                              text=b"thin_lines: widen\nline_width_mm: 0.41\n")
    verify_colors(out, sel, rules=_with_default("color.lines.width", 0.45))
    sel, out, _ = _widen_plan(tmp_path / "band", lined_disc(),
                              text=b"outlines: keep\noutline_width_mm: 0.5\n")
    verify_colors(out, sel, rules=_with_default(KEEP_WIDTH_RULE, 0.6))


def _set_schema(schema):
    return lambda r: r.update(schema=schema)


def _drop_line_rule(r):
    r["identity"]["rules"].pop("color.lines.host_share")
    r["colors_id"] = colors_id(r["identity"])


def _drop_lines_method(r):
    for m in (r["identity"]["methods"], r["methods"]):
        m.pop("lines")
    r["colors_id"] = colors_id(r["identity"])


def _old_lines_method(r):
    for m in (r["identity"]["methods"], r["methods"]):
        m["lines"] = "inside-one-color-lines/1"
    r["colors_id"] = colors_id(r["identity"])


def _item(change):
    return lambda r: change(r["lines"]["items"][0])


def _move_ridge_point(it):
    r, c = it["ridge"][-1]
    it["ridge"][-1] = [r, c + 1]          # still sorted and inside the image


@pytest.mark.parametrize("change, message", [
    (_set_schema("tdmg.colors/4"),
     "is a tdmg.colors/4 record, but its settings make it a tdmg.colors/5"),
    (_drop_line_rule, "identity.rules must hold exactly"),
    (_drop_lines_method, "identity.methods are not the methods"),
    (_old_lines_method, ("identity.methods.lines is inside-one-color-lines/1, but this "
                         "version finds and draws lines with inside-one-color-lines/2")),
    (lambda r: r.pop("lines"), "a lines block must be there exactly under thin_lines widen"),
    (lambda r: r["lines"].update(extra=1), "lines must hold exactly"),
    (lambda r: r["lines"].update(method="x/1"), "lines method must be"),
    (lambda r: r["lines"].update(width_mm=0.5), "lines width_mm must be"),
    (lambda r: r["lines"].update(width_px=4), "lines width_px must be"),
    (lambda r: r["lines"]["rules"].update({"color.lines.host_share": 0.8}), "lines rules"),
    (lambda r: r["lines"].update(notes=[]), "drawn_after and notes"),
    (_item(lambda it: it.update(color=True)), "two extraction indices"),
    (_item(lambda it: it.update(host=it["color"])), "two extraction indices"),
    (_item(lambda it: it.update(color_hex="#000000")), "color_hex and host_hex"),
    (_item(lambda it: it.update(color_final=it["host_final"])), "color_final is not the"),
    (_item(lambda it: it.update(drawn=False)), "a line not drawn needs a reason"),
    (_item(lambda it: it.update(drawn=1)), "drawn must be true or false"),
    (_item(lambda it: it.update(reason="why")), "a drawn line has no reason"),
    (_item(lambda it: it.update(area_px=330.0)), "area_px must be an int"),
    (_item(lambda it: it.update(width_px=float("inf"))), "area_px must be an int"),
    (_item(lambda it: it["ridge"].__setitem__(0, [240.0, 80])), "ridge must be sorted"),
    (_item(lambda it: it["ridge"].append([400, 399])), "rows 0 to 399"),
    (_item(lambda it: it["ridge"].append([399, 400])), "columns 0 to 399"),
    (_item(lambda it: it["ridge"].insert(0, [-1, 0])), "ridge must be sorted"),
    (_item(lambda it: it["ridge"].reverse()), "ridge must be sorted"),
    (_item(lambda it: it.update(ridge=[])), "ridge must be sorted"),
    (_item(_move_ridge_point), r"rebuilt from its identity at lines\.items\[0\]\.ridge"),
    (_item(lambda it: it.update(width_px=it["width_px"] + 1e-12)),
     r"lines differ from the lines rebuilt from its identity at lines\.items\[0\]\.width_px"),
    (_item(lambda it: it.update(host_final=it["color_final"])), "host_final is not the"),
    (_item(lambda it: it.update(drawn=False, reason="")), "reason must be null or a non-empty"),
    (lambda r: r["lines"]["items"].__setitem__(0, [1, 2]), r"items\[0\] must hold exactly"),
    (lambda r: r["lines"]["rules"].update({"color.lines.width": float("nan")}),
     "lines rules"),
    (_item(lambda it: it.update(width_px=0.0)), "area_px must be an int"),
    (_item(lambda it: it.update(length_px=-1.0)), "area_px must be an int"),
], ids=["schema 4", "rule", "method", "method 1", "no block", "extra key", "block method",
        "width_mm", "width_px int", "block rules", "notes", "bool color", "host is color", "hex",
        "final", "drawn", "drawn int", "reason", "area float", "width inf", "ridge float",
        "ridge row", "ridge col", "ridge negative", "ridge order", "ridge empty", "ridge moved",
        "width last digit", "host final", "empty reason", "item not dict", "rule nan",
        "width zero", "length negative"])
def test_verify_colors_checks_the_lines(lined, tmp_path, change, message):
    sel, out, _ = lined
    d = _copy(out, tmp_path, "colors")
    _edit_record(d, change)
    with pytest.raises(ColorsError, match=message):
        verify_colors(d, sel)


def test_verify_colors_refuses_a_remove_plan_as_schema_5(done, sel, tmp_path):
    d = _copy(done[1], tmp_path, "colors")
    _edit_record(d, _set_schema("tdmg.colors/5"))
    with pytest.raises(ColorsError, match="is a tdmg.colors/5 record, but its settings make "
                                          "it a tdmg.colors/4"):
        verify_colors(d, sel)


def _rehash(r):
    r["colors_id"] = colors_id(r["identity"])


def _add_lines_method(r):
    r["identity"]["methods"]["lines"] = LINES_METHOD
    r["methods"]["lines"] = LINES_METHOD
    _rehash(r)


def _add_line_rule(r):
    r["identity"]["rules"]["color.lines.host_share"] = 0.9
    _rehash(r)


@pytest.mark.parametrize("change, message", [
    (lambda r: r.update(lines={"items": []}), "a lines block must be there exactly"),
    (_add_lines_method, "identity.methods are not the methods"),
    (_add_line_rule, "identity.rules must hold exactly"),
], ids=["block", "method", "rule"])
def test_verify_colors_refuses_line_fields_in_a_remove_plan(done, sel, tmp_path, change,
                                                            message):
    d = _copy(done[1], tmp_path, "colors")
    _edit_record(d, change)
    with pytest.raises(ColorsError, match=message):
        verify_colors(d, sel)


def _settings_not_a_mapping(r):
    r["identity"]["settings"] = ["thin_lines", "widen"]
    r["colors_id"] = colors_id(r["identity"])


def test_verify_colors_reports_settings_that_are_not_a_mapping(lined, tmp_path):
    # The schema check needs the settings; with no mapping, the identity check says why.
    sel, out, _ = lined
    d = _copy(out, tmp_path, "colors")
    _edit_record(d, _settings_not_a_mapping)
    with pytest.raises(ColorsError, match="identity.settings must be a mapping"):
        verify_colors(d, sel)


# --- gap lines, Task 2: the plan, its record, its preview and verify ----------------------
# docs/plans/2026-11-23-gap-lines.md. A gap plan finds the lines as widen does (the same
# find_lines), keeps the remove plan's cleaned map (labels.png) and records each line with
# cut true or false; the preview cuts the grooves on the fine map.

GAP_ITEM_KEYS = {"color", "color_hex", "host", "host_hex", "color_final", "host_final",
                 "area_px", "width_px", "length_px", "cut", "reason", "ridge"}


@pytest.fixture(scope="module")
def gapped(tmp_path_factory):
    return _widen_plan(tmp_path_factory.mktemp("gapped"), lined_disc(),
                       text=b"thin_lines: gap\n")


def test_gap_records_the_lines_block(gapped, lined):
    sel, out, rec = gapped
    assert rec["schema"] == "tdmg.colors/5"
    assert rec["methods"]["lines"] == GAPS_METHOD == rec["identity"]["methods"]["lines"]
    assert GAPS_METHOD != LINES_METHOD
    settings = rec["identity"]["settings"]
    assert settings["thin_lines"] == "gap" and settings["gap_width_mm"] == 0.41
    assert "line_width_mm" not in settings
    assert rec["settings"]["settings"] == settings
    assert rec["settings"]["sources"]["gap_width_mm"] == "rule"
    rules = rec["identity"]["rules"]
    assert {rid: rules[rid] for rid in LINE_RULE_IDS} == {
        rid: float(RULES[rid].default) for rid in LINE_RULE_IDS}
    assert "color.lines.gap_width" not in rules     # hashed as settings.gap_width_mm
    block = rec["lines"]
    assert set(block) == {"mode", "method", "width_mm", "width_px", "rules", "cut_after",
                          "notes", "items"}
    assert block["mode"] == "gap" and block["method"] == GAPS_METHOD
    assert block["width_mm"] == 0.41 == settings["gap_width_mm"]
    assert block["width_px"] == 0.41 / rec["mm_per_px"]
    assert block["rules"] == {rid: float(RULES[rid].default) for rid in LINE_RULE_IDS}
    assert "no plastic" in block["notes"][0]
    (item,) = block["items"]
    assert set(item) == GAP_ITEM_KEYS
    assert item["cut"] is True and item["reason"] is None
    # Found exactly as widen finds it (at the same width).
    (widened,) = lined[2]["lines"]["items"]
    for key in GAP_ITEM_KEYS - {"cut", "reason"}:
        assert item[key] == widened[key], key
    assert rec["colors_id"] != lined[2]["colors_id"]
    verify_colors(out, sel)


def _gap_fine(out, sel, rec):
    """The preview's fine map with the grooves cut, rebuilt from the verified plan."""
    v = verify_colors(out, sel)
    s = v.supersample
    fine = smooth_labels(v.labels, v.sigma_px, s).fine
    return cut_recorded_lines(fine, s, rec["lines"], len(rec["palette"])), s


def test_gap_keeps_the_remove_plans_labels_and_cuts_the_preview(gapped, tmp_path):
    sel, out, rec = gapped
    removed = run(sel, tmp_path / "rm", width_mm=LINE_WIDTH_MM)
    # labels.png is the cleaned map, as under remove: the line went to its host.
    assert (np.asarray(Image.open(out / "labels.png"))
            == np.asarray(Image.open(tmp_path / "rm" / "labels.png"))).all()
    assert rec["palette"] == removed["palette"]
    w = rec["input"]["width_px"]
    brown = tuple(rec["palette"][rec["lines"]["items"][0]["host_final"]]["rgb"])
    for col in (60, 95, 130):
        assert _right_panel_px(out / "regions.png", 121, col, w) == GAP_DISPLAY_RGB
        assert _right_panel_px(tmp_path / "rm" / "regions.png", 121, col, w) == brown
    assert rec["preview"]["gap_rgb"] == list(GAP_DISPLAY_RGB)
    assert "gap_rgb" not in removed["preview"]
    # The legend row adds strip rows; the left panel is the remove plan's.
    a = np.asarray(Image.open(out / "regions.png"))
    b = np.asarray(Image.open(tmp_path / "rm" / "regions.png"))
    assert a.shape[0] > b.shape[0] and (a.shape[0] - b.shape[0]) % (ROW_PX * PREVIEW_SCALE) == 0
    h = rec["input"]["height_px"] * PREVIEW_SCALE
    assert (a[:h, :w * PREVIEW_SCALE] == b[:h, :w * PREVIEW_SCALE]).all()
    assert lines_legend(rec["lines"]) == "gap (no plastic), 1 line, 0.41 mm (thin_lines: gap)"
    # Magenta: no filament or outline band looks like it (quality review, M2).
    assert GAP_DISPLAY_RGB == (255, 0, 255)


def test_gap_cuts_a_groove_of_the_gap_width(gapped):
    # Measured across the fine map, away from the line's ends: gap_width_mm, to one fine
    # pixel (0.025 mm at 0.1 mm/px and supersample 4).
    sel, out, rec = gapped
    cut, s = _gap_fine(out, sel, rec)
    gap = cut == len(rec["palette"])
    across = gap.sum(axis=0)
    cols = np.arange((LINE_COLS[0] + 5) * s, (LINE_COLS[1] - 5) * s)
    width_mm = across[cols] / s * rec["mm_per_px"]
    assert np.all(np.abs(width_mm - 0.41) <= rec["mm_per_px"] / s + 1e-9), width_mm
    # Centred on the found line (image rows 120-122, centre 121.5).
    rows = np.nonzero(gap[:, cols[0]])[0]
    assert abs((rows.min() + rows.max() + 1) / 2 / s - 121.5) <= 1 / s
    # A wider gap_width_mm cuts a wider groove.
    sel2, out2, rec2 = _widen_plan(out.parent.parent / "wide", lined_disc(),
                                   text=b"thin_lines: gap\ngap_width_mm: 0.8\n")
    cut2, _ = _gap_fine(out2, sel2, rec2)
    across2 = (cut2 == len(rec2["palette"])).sum(axis=0)
    assert np.all(np.abs(across2[cols] / s * rec2["mm_per_px"] - 0.8)
                  <= rec2["mm_per_px"] / s + 1e-9)


def test_a_color_used_only_by_the_line_drops_out_and_the_line_is_still_cut(tmp_path):
    # Red is only the line (no garnish, outline_color none): cleanup gives it to the brown,
    # so red leaves the palette and needs no AMS slot; the groove is still cut.
    sel, out, rec = _widen_plan(tmp_path, lined_disc(garnish=False),
                                text=b"thin_lines: gap\noutline_color: none\n")
    assert RED_HEX not in [p["hex"] for p in rec["palette"]]
    (item,) = rec["lines"]["items"]
    assert item["color_final"] is None and item["host_final"] is not None
    assert item["cut"] is True and item["reason"] is None
    assert lines_legend(rec["lines"]).startswith("gap (no plastic), 1 line,")
    verify_colors(out, sel)


def test_a_line_merged_into_its_host_is_still_cut(gapped, tmp_path):
    red, brown = _ext_index(gapped[2], RED_HEX), _ext_index(gapped[2], BROWN_HEX)
    sel, out, rec = _widen_plan(tmp_path, lined_disc(), text=(
        f"thin_lines: gap\nmerge: [[{red}, {brown}]]\n".encode()))
    (item,) = rec["lines"]["items"]
    assert item["color_final"] == item["host_final"] is not None
    assert item["cut"] is True and item["reason"] is None
    verify_colors(out, sel)


def test_a_line_under_the_kept_band_is_still_cut(tmp_path):
    # Under widen the band covers the line, which then paints no pixel; a groove is cut
    # whatever the color under it.
    sel, out, rec = _widen_plan(tmp_path, _fringed_line(),
                                text=b"thin_lines: gap\noutlines: keep\n")
    (item,) = [it for it in rec["lines"]["items"] if it["color_hex"] == RED_HEX]
    assert item["cut"] is True and item["reason"] is None
    verify_colors(out, sel)


def test_a_line_whose_host_has_no_final_color_is_not_cut(gapped, tmp_path, monkeypatch):
    sel, _, rec0 = gapped
    host = rec0["lines"]["items"][0]["host"]
    real = tdmg.colors.plan_colors

    def patched(*a, **kw):
        plan = real(*a, **kw)
        return dataclasses.replace(
            plan, fate=tuple("cleanup" if i == host else f for i, f in enumerate(plan.fate)),
            final_index=tuple(None if i == host else f
                              for i, f in enumerate(plan.final_index)))
    monkeypatch.setattr(tdmg.colors, "plan_colors", patched)
    rec = run(sel, tmp_path / "out", width_mm=LINE_WIDTH_MM, flags={"thin_lines": "gap"})
    (item,) = rec["lines"]["items"]
    assert item["host_final"] is None and item["cut"] is False
    assert item["reason"] == (f"its host {host} ({item['host_hex']}) has no final color "
                              "(fate cleanup)")
    assert lines_legend(rec["lines"]) == (
        "gap (no plastic), 0 lines, 0.41 mm (thin_lines: gap), 1 found but not cut")


def test_a_line_that_cuts_no_pixel_is_not_cut(gapped, tmp_path, monkeypatch):
    # The cut test runs on the cleaned labels at the fine map's resolution: a line whose
    # discs cover no pixel of the model there is recorded cut false (as widen's drawn).
    real = tdmg.colors.cut_lines

    def nothing(fine, *a, **kw):
        _, counts = real(fine, *a, **kw)
        return fine.copy(), tuple(0 for _ in counts)
    monkeypatch.setattr(tdmg.colors, "cut_lines", nothing)
    rec = run(gapped[0], tmp_path / "out", width_mm=LINE_WIDTH_MM,
              flags={"thin_lines": "gap"})
    (item,) = rec["lines"]["items"]
    assert item["cut"] is False and "cuts no pixel" in item["reason"]


def test_a_gap_width_outside_gap_leaves_widen_and_remove_unchanged(lined, tmp_path):
    # gap_width_mm in a widen or remove config is unused and not recorded: the plan is
    # the one made without it, but for the config file's hash.
    sel = lined[0]
    rec = _widen_plan(tmp_path / "w", lined_disc(),
                      text=b"thin_lines: widen\ngap_width_mm: 0.3\n")[2]
    assert rec["colors_id"] == lined[2]["colors_id"] and rec["lines"] == lined[2]["lines"]
    assert "gap_width_mm" not in rec["settings"]["settings"]
    removed = run(sel, tmp_path / "rm", width_mm=LINE_WIDTH_MM)
    cfg = tmp_path / "rm.yaml"
    cfg.write_bytes(b"gap_width_mm: 0.3\n")
    rec = run(sel, tmp_path / "rm2", width_mm=LINE_WIDTH_MM, config_path=cfg)
    assert rec["colors_id"] == removed["colors_id"] and "lines" not in rec


def _set_mode(mode):
    return lambda r: r["lines"].update(mode=mode)


def _gap_width(width):
    def change(r):
        r["identity"]["settings"]["gap_width_mm"] = width
        r["settings"]["settings"]["gap_width_mm"] = width
        r["colors_id"] = colors_id(r["identity"])
    return change


def _as_widen(r):
    # The gap record's settings turned into a widen plan's.
    for s in (r["identity"]["settings"], r["settings"]["settings"]):
        s["thin_lines"] = "widen"
        s["line_width_mm"] = s.pop("gap_width_mm")
    src = r["settings"]["sources"]
    src["line_width_mm"] = src.pop("gap_width_mm")
    r["colors_id"] = colors_id(r["identity"])


def _methods_lines(method):
    def change(r):
        for m in (r["identity"]["methods"], r["methods"]):
            m["lines"] = method
        r["colors_id"] = colors_id(r["identity"])
    return change


@pytest.mark.parametrize("change, message", [
    (_set_schema("tdmg.colors/4"),
     "is a tdmg.colors/4 record, but its settings make it a tdmg.colors/5"),
    (lambda r: r["lines"].pop("mode"), "lines must hold exactly"),
    (_set_mode("widen"), "lines mode must be gap"),
    (lambda r: r["lines"].update(method=LINES_METHOD), "lines method must be"),
    (lambda r: r["lines"].update(width_mm=0.5), "lines width_mm must be settings.gap_width"),
    (_gap_width(0.5), "lines width_mm must be settings.gap_width_mm"),
    (_gap_width(0.0), "identity.settings.gap_width_mm is invalid"),
    (_gap_width("0.41"), "identity.settings.gap_width_mm is invalid"),
    (lambda r: r["lines"].update(width_px=4), "lines width_px must be"),
    (lambda r: r["lines"].update(notes=[]), "cut_after and notes"),
    (_item(lambda it: it.update(cut=False, reason="why")),
     r"rebuilt from its identity at lines\.items\[0\]\.cut"),
    (_item(lambda it: it.update(cut=1)), "cut must be true or false"),
    (_item(lambda it: it.update(cut=False)), "a line not cut needs a reason"),
    (_item(lambda it: it.update(reason="why")), "a cut line has no reason"),
    (_item(lambda it: it.update(drawn=it.pop("cut"))), r"items\[0\] must hold exactly"),
    (_item(lambda it: it.update(host_final=None)), "host_final is not the"),
    (_item(_move_ridge_point), r"rebuilt from its identity at lines\.items\[0\]\.ridge"),
    (_methods_lines(LINES_METHOD), ("identity.methods.lines is inside-one-color-lines/2, "
                                    "the method of thin_lines widen, but its settings have "
                                    "thin_lines gap")),
    (_as_widen, ("identity.methods.lines is inside-one-color-gaps/1, the method of "
                 "thin_lines gap, but its settings have thin_lines widen")),
    (lambda r: (r["identity"]["settings"].update(line_width_mm=0.41), _rehash(r)),
     "identity.settings must hold exactly"),
], ids=["schema 4", "no mode", "mode widen", "block method", "width_mm", "setting width",
        "setting zero", "setting text", "width_px", "notes", "cut flipped", "cut int",
        "cut no reason", "reason", "drawn key", "host final", "ridge moved",
        "widen method", "as widen", "line width key"])
def test_verify_colors_checks_the_gap_lines(gapped, tmp_path, change, message):
    sel, out, _ = gapped
    d = _copy(out, tmp_path, "colors")
    _edit_record(d, change)
    with pytest.raises(ColorsError, match=message):
        verify_colors(d, sel)


@pytest.mark.parametrize("change, message", [
    (_set_mode("widen"), "lines must hold exactly"),
    (_set_mode("gap"), "lines must hold exactly"),
    (_methods_lines(GAPS_METHOD), ("identity.methods.lines is inside-one-color-gaps/1, the "
                                   "method of thin_lines gap, but its settings have "
                                   "thin_lines widen")),
], ids=["mode widen", "mode gap", "gap method"])
def test_verify_colors_never_reads_a_widen_record_as_gap(lined, tmp_path, change, message):
    sel, out, _ = lined
    d = _copy(out, tmp_path, "colors")
    _edit_record(d, change)
    with pytest.raises(ColorsError, match=message):
        verify_colors(d, sel)


def test_verify_colors_refuses_gap_keys_in_a_remove_plan(done, sel, tmp_path):
    def add(r):
        for s in (r["identity"]["settings"], r["settings"]["settings"]):
            s.update(thin_lines="remove", gap_width_mm=0.41)
        r["settings"]["sources"].update(thin_lines="config", gap_width_mm="rule")
        r["colors_id"] = colors_id(r["identity"])
    d = _copy(done[1], tmp_path, "colors")
    _edit_record(d, add)
    with pytest.raises(ColorsError, match="identity.settings must hold exactly"):
        verify_colors(d, sel)


def _drop_edges(r):
    for s in (r["identity"]["settings"], r["settings"]["settings"]):
        s.pop("edges")
    r["settings"]["sources"].pop("edges")
    _rehash(r)


def test_the_settings_message_names_the_line_keys_only_when_they_differ(gapped, tmp_path):
    # Quality review of gap Tasks 1-2, M5.
    sel, out, _ = gapped
    d = _copy(out, tmp_path, "colors")
    _edit_record(d, _drop_edges)
    with pytest.raises(ColorsError, match="identity.settings must hold exactly") as e:
        verify_colors(d, sel)
    assert "only under thin_lines" not in str(e.value)
    d = _copy(out, tmp_path, "colors2")
    _edit_record(d, lambda r: (r["identity"]["settings"].update(line_width_mm=0.41),
                               _rehash(r)))
    with pytest.raises(ColorsError, match="only under thin_lines widen") as e:
        verify_colors(d, sel)


def test_a_gap_plan_that_finds_no_line_says_so_and_why(tmp_path):
    # Spec review of gap Tasks 1-2, item 2: find_lines runs at gap_width_mm, so a groove
    # width far below the drawn line finds nothing. The plan says so (lines notes, the
    # preview and the CLI's lines), and that the width sets which lines are found.
    sel, out, rec = _widen_plan(tmp_path, lined_disc(),
                                text=b"thin_lines: gap\ngap_width_mm: 0.05\n")
    block = rec["lines"]
    assert block["items"] == []
    assert block["notes"] == [GAPS_NOTE, GAPS_NONE_FOUND]
    assert "gap_width_mm" in GAPS_NONE_FOUND and "which lines are found" in GAPS_NONE_FOUND
    assert lines_notice(block) == GAPS_NONE_FOUND
    # regions.png has the notice as a row of its own.
    a = np.asarray(Image.open(out / "regions.png"))
    _, out2, rec2 = _widen_plan(tmp_path / "plain", lined_disc(),
                                   text=b"thin_lines: gap\n")
    b = np.asarray(Image.open(out2 / "regions.png"))
    assert rec2["lines"]["notes"] == [GAPS_NOTE] and lines_notice(rec2["lines"]) is None
    assert a.shape[0] > b.shape[0]
    verify_colors(out, sel)
    # The notice is this version's: a gap record whose notes leave it out is refused.
    d = _copy(out, tmp_path, "colors")
    _edit_record(d, lambda r: r["lines"].update(notes=[GAPS_NOTE]))
    with pytest.raises(ColorsError, match="cut_after and notes"):
        verify_colors(d, sel)


def test_widen_has_no_notice(lined):
    assert lines_notice(lined[2]["lines"]) is None


# --- traced outline (docs/plans/2026-12-01-traced-outline-and-hole.md, Task 5) -------------

TRACE_KEYS = ["method", "line_index", "line_hex", "core", "appended", "traced_width_px",
              "width_percentile", "traced_width_mm", "width_mm", "grow_mm", "grow_px",
              "blur_px", "opening_px", "edge_width_mm", "edge_width_px", "rules",
              "silhouette", "traced_after", "notes"]


def soft_cartoon(pupil=True):
    """green_cartoon softened like a JPEG (a blur inside the mask), black outline."""
    rgba = green_cartoon()
    if not pupil:
        from test_color_outline import PUPIL
        rgba[PUPIL][..., :3] = (37, 86, 27)
    rgb = cv2.GaussianBlur(rgba[..., :3], (0, 0), 0.7)
    return np.dstack([np.where(rgba[..., 3:] == 255, rgb, 0), rgba[..., 3]])


# The fixtures' config: outline_width_mm at its default (0.5 mm). With the outline family's
# stroke width (4.0 px here, fringe tones included) as w, the growth was 0.5 px a side and
# cleanup removed the whole 2 px line; w is now the traced line's own width at the rule's
# percentile (color.outline.trace_width_percentile, 5; tdmg.color_trace.traced_width_px),
# so the line grows past the opening.
TRACE_CONFIG = b"outlines: trace\n"
TRACE_WIDTH_MM = 0.5


def _traced(folder, rgba, text=TRACE_CONFIG):
    sel = write_sel(folder / "sel", rgba, SelectionSpec(keep_at=((30, 70),)))
    cfg = folder / "c.yaml"
    cfg.write_bytes(text)
    return sel, folder / "out", run(sel, folder / "out", width_mm=11.0, config_path=cfg)


@pytest.fixture(scope="module")
def traced(tmp_path_factory):
    return _traced(tmp_path_factory.mktemp("traced"), soft_cartoon())


@pytest.fixture(scope="module")
def traced_appended(tmp_path_factory):
    return _traced(tmp_path_factory.mktemp("traced_app"), soft_cartoon(pupil=False))


def test_trace_record_block_identity_and_schema(traced):
    sel, out, rec = traced
    assert rec["schema"] == "tdmg.colors/6"
    assert rec["methods"]["trace"] == TRACE_METHOD == rec["identity"]["methods"]["trace"]
    assert TRACE_METHOD == "traced-outline/3"          # the outer edge widened (2026-12-02)
    rules = rec["identity"]["rules"]
    assert rules[BLUR_RULE] == 0.8 and rules["flat.smooth.sigma_px"] == 2.5
    assert rules[WIDTH_PERCENTILE_RULE] == 5.0 and rules[EDGE_RULE] == 0.55
    b = rec["trace"]
    assert b["width_percentile"] == 5.0 and type(b["width_percentile"]) is float
    assert b["rules"] == {BLUR_RULE: 0.8, WIDTH_PERCENTILE_RULE: 5.0,
                          "flat.smooth.sigma_px": 2.5, EDGE_RULE: 0.55}
    assert b["edge_width_mm"] == 0.55 and type(b["edge_width_mm"]) is float
    assert b["edge_width_px"] == 0.55 / rec["mm_per_px"]
    assert sorted(b) == sorted(TRACE_KEYS)     # colors.json is written with sorted keys
    o = rec["outline"]
    assert b["line_hex"] == o["core_hex"] and b["core"] == o["core"]
    assert b["traced_width_px"] < o["stroke_width_px"]     # the fringe tones are not line
    assert b["traced_width_mm"] == b["traced_width_px"] * rec["mm_per_px"]
    assert b["width_mm"] == rec["settings"]["settings"]["outline_width_mm"] == TRACE_WIDTH_MM
    assert b["grow_mm"] == max(0.0, (TRACE_WIDTH_MM - b["traced_width_px"] * rec["mm_per_px"])
                               / 2) > 0
    assert b["grow_px"] == b["grow_mm"] / rec["mm_per_px"]
    assert b["opening_px"] == 0.4 / rec["mm_per_px"]
    assert b["appended"] is False                        # the pupil keeps the core final
    assert rec["palette"][b["line_index"]]["hex"] == b["line_hex"]
    assert o["keep_width"] is None and "lines" not in rec
    verify_colors(out, sel)


def test_trace_appends_the_line_when_the_core_has_no_pixel(traced_appended):
    sel, out, rec = traced_appended
    b, pal = rec["trace"], rec["palette"]
    assert b["appended"] is True and b["line_index"] == len(pal) - 1
    assert (pal[-1]["count"], pal[-1]["share"], pal[-1]["hex"]) == (0, 0.0, b["line_hex"])
    assert len(pal) <= rec["identity"]["settings"]["colors"]
    core = rec["extraction"]["palette"][b["core"]]
    assert (core["fate"], core["final_index"]) == ("final", b["line_index"])
    verify_colors(out, sel)


def test_trace_keeps_the_drop_labels_and_paints_the_line_in_the_preview(traced, tmp_path):
    sel, out, rec = traced
    dropped = run(sel, tmp_path / "drop", width_mm=11.0, flags={"outlines": "drop"})
    assert (np.asarray(Image.open(out / "labels.png"))
            == np.asarray(Image.open(tmp_path / "drop" / "labels.png"))).all()
    assert dropped["schema"] == REMOVE_RECORD_SCHEMA and "trace" not in dropped
    assert "trace" not in dropped["methods"]
    w = rec["input"]["width_px"]
    line = tuple(rec["palette"][rec["trace"]["line_index"]]["rgb"])
    for row in (30, 50, 70):                    # the middle line, columns 59-60
        assert _right_panel_px(out / "regions.png", row, 60, w) == line
        assert _right_panel_px(tmp_path / "drop" / "regions.png", row, 60, w) != line


def test_the_appended_line_is_painted_in_the_preview(traced_appended):
    _sel, out, rec = traced_appended
    w = rec["input"]["width_px"]
    line = tuple(rec["palette"][rec["trace"]["line_index"]]["rgb"])
    for row in (30, 50, 70):
        assert _right_panel_px(out / "regions.png", row, 60, w) == line


def test_the_preview_map_is_traced_fine_of_the_verified_plan(traced, monkeypatch):
    """regions.png and tdmg flat --colors use one function on the same inputs."""
    import tdmg.color_trace as ct
    sel, out, rec = traced
    seen = []
    real = ct.trace_line
    monkeypatch.setattr(ct, "trace_line", lambda *a, **k: seen.append(real(*a, **k)) or seen[-1])
    v = verify_colors(out, sel)
    region, transform = ct.model_region(v.labels != OUTSIDE, v.width_mm, RULES, A1)
    fine = smooth_labels(v.labels, v.sigma_px, v.supersample).fine
    pal = np.array([p["rgb"] for p in v.palette], np.uint8)
    t = ct.traced_fine(fine, v.supersample, rec["trace"], cutout_rgb=v.cutout_rgb,
                       mask=v.labels != OUTSIDE, region_mm=region, transform=transform,
                       palette_rgb=pal)
    assert t.drawn_px > 0 and seen
    assert not v.cutout_rgb.flags.writeable


def test_the_preview_draws_exactly_the_traced_fine_map(traced, tmp_path, monkeypatch):
    """The fine map that make_colors hands to the preview is traced_fine on the verified
    plan's labels, cutout, mask and palette (what tdmg flat --colors passes)."""
    import tdmg.color_trace as ct
    sel, out, rec = traced
    shown = []
    real = tdmg.colors._regions_image
    monkeypatch.setattr(tdmg.colors, "_regions_image",
                        lambda *a, **k: shown.append(a[3]) or real(*a, **k))
    cfg = tmp_path / "c.yaml"
    cfg.write_bytes(TRACE_CONFIG)
    again = run(sel, tmp_path / "again", width_mm=11.0, config_path=cfg)
    assert again["regions_pixels_sha256"] == rec["regions_pixels_sha256"]
    monkeypatch.undo()
    v = verify_colors(out, sel)
    mask = v.labels != OUTSIDE
    region, transform = ct.model_region(mask, v.width_mm, RULES, A1)
    fine = smooth_labels(v.labels, v.sigma_px, v.supersample).fine
    t = ct.traced_fine(fine, v.supersample, v.record["trace"], cutout_rgb=v.cutout_rgb,
                       mask=mask, region_mm=region, transform=transform,
                       palette_rgb=np.array([p["rgb"] for p in v.palette], np.uint8))
    assert len(shown) == 1 and np.array_equal(shown[0], t.fine)
    assert (t.fine != fine).any()


@pytest.mark.parametrize("field, value", [
    ("grow_mm", 0.0), ("line_index", 0), ("appended", True), ("blur_px", 1.0),
    ("traced_width_px", 3.0), ("width_percentile", 50.0), ("width_percentile", 5),
    ("opening_px", 1.0), ("method", "traced-outline/2"), ("edge_width_mm", 0.5),
    ("edge_width_px", 1.0), ("edge_width_mm", 1)])
def test_verify_refuses_a_tampered_trace_block(traced, tmp_path, field, value):
    sel, out, _rec = traced
    bad = tmp_path / "bad"
    shutil.copytree(out, bad)
    r = json.loads((bad / "colors.json").read_bytes())
    r["trace"][field] = value
    (bad / "colors.json").write_bytes(json.dumps(r).encode())
    with pytest.raises(ColorsError, match="trace"):
        verify_colors(bad, sel, check_preview=False)


def test_verify_refuses_a_trace_block_outside_trace_and_none_under_it(traced, cartoon_done,
                                                                      tmp_path):
    sel, out, rec = traced
    bad = tmp_path / "bad"
    shutil.copytree(out, bad)
    r = json.loads((bad / "colors.json").read_bytes())
    del r["trace"]
    (bad / "colors.json").write_bytes(json.dumps(r).encode())
    with pytest.raises(ColorsError, match="trace"):
        verify_colors(bad, sel, check_preview=False)
    _drec, dout, dsel = cartoon_done
    bad2 = tmp_path / "bad2"
    shutil.copytree(dout, bad2)
    r = json.loads((bad2 / "colors.json").read_bytes())
    r["trace"] = rec["trace"]
    (bad2 / "colors.json").write_bytes(json.dumps(r).encode())
    with pytest.raises(ColorsError, match="trace"):
        verify_colors(bad2, dsel, check_preview=False)


def test_verify_refuses_a_trace_record_with_another_schema(traced, tmp_path):
    sel, out, _rec = traced
    bad = tmp_path / "bad"
    shutil.copytree(out, bad)
    r = json.loads((bad / "colors.json").read_bytes())
    r["schema"] = REMOVE_RECORD_SCHEMA
    (bad / "colors.json").write_bytes(json.dumps(r).encode())
    with pytest.raises(ColorsError, match="tdmg.colors/6"):
        verify_colors(bad, sel, check_preview=False)


def test_verify_refuses_a_zero_count_palette_entry_outside_trace(done, sel, tmp_path):
    _rec, out = done
    bad = tmp_path / "bad"
    shutil.copytree(out, bad)
    r = json.loads((bad / "colors.json").read_bytes())
    r["palette"].append({**r["palette"][-1], "index": len(r["palette"]), "count": 0,
                         "share": 0.0, "base": False})
    (bad / "colors.json").write_bytes(json.dumps(r).encode())
    with pytest.raises(ColorsError, match="count 0"):
        verify_colors(bad, sel, check_preview=False)


def test_trace_text_in_the_legend_the_extracted_rows_and_the_cli(traced):
    from tdmg.cli import _colors_lines
    from tdmg.colors import extracted_text
    _sel, _out, rec = traced
    b = rec["trace"]
    row = trace_legend(b, rec["mm_per_px"])
    assert row == (f"traced line {b['line_hex']}: width {b['traced_width_px']:.2f} "
                   f"px ({b['traced_width_mm']:.3f} mm) at percentile 5, thickened "
                   f"{b['grow_mm']:.3f} mm a side "
                   f"to at least {b['width_mm']:g} mm where drawn that wide and "
                   f"{b['edge_width_mm']:g} mm along the model's edge, colors opened "
                   f"at {b['opening_px'] * rec['mm_per_px']:g} mm on the fine map "
                   "(outlines: trace); untested in print")
    assert row in _colors_lines(rec)
    ext = rec["extraction"]["palette"]
    text = extracted_text(ext[b["core"]], rec["outline"], rec["shade_pairs"], ext)
    thin = f"thin {rec['outline']['thinness'][b['core']]:.1%}"
    assert text == f"outline core ({thin}), the traced line, final {b['line_index']}"


def test_trace_with_no_traced_line_pixel_is_refused(tmp_path, monkeypatch):
    import tdmg.colors as colors_module
    monkeypatch.setattr(colors_module, "traced_width_px", lambda *a, **k: None)
    with pytest.raises(ColorsError, match="no fine pixel inside the model takes the line"):
        _traced(tmp_path, soft_cartoon())



def test_verify_recomputes_the_traced_width(traced, tmp_path):
    """A trace block changed consistently (width, its mm, the growth in mm and px) passes
    every form check and is refused only because the rebuild measures the width again."""
    sel, out, rec = traced
    bad = tmp_path / "bad"
    shutil.copytree(out, bad)
    r = json.loads((bad / "colors.json").read_bytes())
    b, m = r["trace"], r["mm_per_px"]
    w = b["traced_width_px"] + 0.5
    b["traced_width_px"], b["traced_width_mm"] = w, w * m
    b["grow_mm"] = max(0.0, (b["width_mm"] - w * m) / 2)
    b["grow_px"] = b["grow_mm"] / m
    assert b["grow_mm"] != rec["trace"]["grow_mm"]
    (bad / "colors.json").write_bytes(json.dumps(r).encode())
    # Refused by the rebuild: the whole-record compare or the exact trace compare.
    with pytest.raises(ColorsError, match=r"rebuilt from its identity at trace\."):
        verify_colors(bad, sel, check_preview=False)


def test_trace_width_is_the_rules_percentile_and_another_is_refused(traced, tmp_path):
    """The block's width is traced_width_px at the rule's percentile; a record made as if
    with another percentile (identity, block rules and width_percentile all 50, colors_id
    recomputed, so every form check passes) is refused, because the identity's rule
    values must equal the registry's."""
    from tdmg.color_trace import model_region, trace_maps, traced_width_px
    sel, out, rec = traced
    v = verify_colors(out, sel)
    mask = v.labels != OUTSIDE
    pal = np.array([p["rgb"] for p in v.palette], np.uint8)
    region, transform = model_region(mask, v.width_mm, RULES, A1)
    maps = trace_maps(v.cutout_rgb, mask, v.supersample, pal, 0.8, region, transform)
    b = rec["trace"]
    w = {p: traced_width_px(v.cutout_rgb, mask, v.supersample, pal, b["line_index"], 0.8,
                            maps.inside, percentile=p, classified=maps.classified)
         for p in (5.0, 50.0)}
    assert b["traced_width_px"] == w[5.0] < w[50.0]      # the fringe makes the median wider
    bad = tmp_path / "bad"
    shutil.copytree(out, bad)

    def as_median(r):
        r["identity"]["rules"][WIDTH_PERCENTILE_RULE] = 50.0
        t, m = r["trace"], r["mm_per_px"]
        t["rules"][WIDTH_PERCENTILE_RULE] = t["width_percentile"] = 50.0
        t["traced_width_px"], t["traced_width_mm"] = w[50.0], w[50.0] * m
        t["grow_mm"] = max(0.0, (t["width_mm"] - w[50.0] * m) / 2)
        t["grow_px"] = t["grow_mm"] / m
        r["colors_id"] = colors_id(r["identity"])
    _edit_record(bad, as_median)
    with pytest.raises(ColorsError, match="other rule values than the registry"):
        verify_colors(bad, sel, check_preview=False)


@pytest.mark.parametrize("rule_id, update, message", [
    (WIDTH_PERCENTILE_RULE, {"unit": "fraction"}, "must be in 'percentile', got 'fraction'"),
    (BLUR_RULE, {"unit": "mm"}, "must be in 'px', got 'mm'"),
    (WIDTH_PERCENTILE_RULE, {"default": 100.5}, "must be at most 100"),
    (WIDTH_PERCENTILE_RULE, {"default": -1}, "finite and at least 0"),
    (BLUR_RULE, {"default": math.nan}, "finite and at least 0"),
])
def test_a_trace_rule_in_another_unit_or_out_of_range_is_refused(rule_id, update, message):
    from tdmg.colors import _trace_rule
    rules = {**RULES, rule_id: RULES[rule_id].model_copy(update=update)}
    with pytest.raises(ColorsError, match=re.escape(message)):
        _trace_rule(rules, rule_id)
    assert _trace_rule(RULES, rule_id) == float(RULES[rule_id].default)
    with pytest.raises(ColorsError, match="not in the rules registry"):
        _trace_rule({k: v for k, v in RULES.items() if k != rule_id}, rule_id)


def test_a_bad_percentile_rule_refuses_the_trace_plan(tmp_path):
    """The registry make_colors is given: a percentile above 100 is refused."""
    bad = {**RULES, WIDTH_PERCENTILE_RULE: RULES[WIDTH_PERCENTILE_RULE].model_copy(
        update={"default": 101})}
    sel = write_sel(tmp_path / "sel", soft_cartoon(), SelectionSpec(keep_at=((30, 70),)))
    cfg = tmp_path / "c.yaml"
    cfg.write_bytes(TRACE_CONFIG)
    with pytest.raises(ColorsError, match="must be at most 100"):
        run(sel, tmp_path / "out", width_mm=11.0, config_path=cfg, rules=bad)


def test_a_base_on_the_appended_line_is_refused(traced_appended, tmp_path):
    li = traced_appended[2]["trace"]["line_index"]
    with pytest.raises(ColorsError, match=f"base {li} is the traced line's color"):
        _traced(tmp_path, soft_cartoon(pupil=False),
                text=b"outlines: trace\nbase: " + str(li).encode() + b"\n")


@pytest.mark.parametrize("mode, key, value", [("widen", "line_width_mm", 0.41),
                                              ("gap", "gap_width_mm", 0.41)])
def test_verify_refuses_trace_with_widen_or_gap(traced, tmp_path, mode, key, value):
    sel, out, _rec = traced
    bad = tmp_path / "bad"
    shutil.copytree(out, bad)
    r = json.loads((bad / "colors.json").read_bytes())
    for block in (r["identity"]["settings"], r["settings"]["settings"]):
        block.update({"thin_lines": mode, key: value})
    r["settings"]["sources"].update({"thin_lines": "config", key: "config"})
    r["colors_id"] = colors_id(r["identity"])
    (bad / "colors.json").write_bytes(json.dumps(r).encode())
    with pytest.raises(ColorsError, match=f"outlines trace cannot be combined with "
                                          f"thin_lines {mode}"):
        verify_colors(bad, sel, check_preview=False)
