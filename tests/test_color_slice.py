"""tdmg slice on a tdmg flat --colors folder: tdmg.color_slicing.make_color_slice
(docs/plans/2026-11-13-color-slicing.md, Decisions 5 to 7 and Task 6).

The fake OrcaSlicer and PrusaSlicer are tests/test_slice.py's (fixtures fake and prusa):
the fake OrcaSlicer's default G-code has no layers, so the color checks are UNKNOWN and
these tests cover the wiring, the record, the refusals and the CLI. The real slicers run in
the tests marked slicer.
"""

import copy
import hashlib
import inspect
import json
import os
import re
import shutil
from pathlib import Path

import pytest
import test_slice
from selection_fixtures import LINE_COLS, LINE_ROWS, lined_disc
from test_colored_flat import LINED_WIDTH_MM, _config_plan, write_plan, write_sel
from typer.testing import CliRunner

import tdmg.color_slicing as cs
from tdmg.checks import CheckResult
from tdmg.cli import app
from tdmg.color_gcode import GAP_OPEN, LINE_COVERAGE, required_check_ids
from tdmg.colored_flat import make_colored_flat
from tdmg.orca_input import turn_over
from tdmg.records import canonical_json
from tdmg.slicer import SlicerError
from tdmg.slicing import SLICE_REQUIRED_CHECKS, make_slice

# tests/test_slice.py's fixtures: the fake OrcaSlicer and the fake PrusaSlicer.
fake = test_slice.fake
prusa = test_slice.prusa
runner = CliRunner(env={"NO_COLOR": "1", "FORCE_COLOR": None, "COLUMNS": "200"})
ANSI = re.compile(r"\x1b\[[0-9;]*m")


def _plain(text: str) -> str:
    text = ANSI.sub("", text)
    text = "".join(" " if 0x2500 <= ord(c) <= 0x257F else c for c in text)
    return " ".join(text.split())


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.fixture(scope="module")
def colored(tmp_path_factory):
    """A tdmg flat --colors folder with a glue version (the roadie-like test plan)."""
    root = tmp_path_factory.mktemp("colored")
    sel = write_sel(root / "sel")
    assert write_plan(sel, root / "colors")["ready"] is True
    rec = make_colored_flat(sel, root / "colors", root / "out", thickness_mm=3.0)
    assert rec["glue"]["built"] is True
    return root / "out"


@pytest.fixture
def folder(colored, tmp_path):
    """A copy of the colored folder that a test may change."""
    out = tmp_path / "colored"
    shutil.copytree(colored, out)
    return out


@pytest.fixture
def orca(fake):
    """The fake OrcaSlicer, reporting each model's own layer count (the glue pieces are
    thinner than the base)."""
    return lambda **kw: fake(layers="auto", **kw)


def _run(colored_dir, out, root, **kw):
    """make_color_slice; both faces unless the test says otherwise."""
    kw.setdefault("face", "both")
    return cs.make_color_slice(colored_dir, out, root, **kw)


def _record(colored_dir):
    return json.loads((Path(colored_dir) / "colored.json").read_bytes())


# --- The record ------------------------------------------------------------------------

def test_record_and_files_with_the_fake(colored, orca, tmp_path):
    args = tmp_path / "args.json"
    root = orca(args_file=str(args))
    out = tmp_path / "slice"
    rec = _run(colored, out, root)
    src = _record(colored)
    assert (rec["schema"], rec["algorithm"]) == ("tdmg.colorslice/1", "colorslice-2")
    assert re.fullmatch(r"[0-9a-f]{64}", rec["colorslice_id"])
    assert rec["links"]["colorflat_id"] == src["colorflat_id"]
    assert rec["links"]["colored_record_sha256"] == _sha((colored / "colored.json").read_bytes())
    assert rec["links"]["model_3mf_sha256"] == src["outputs"]["model.3mf"]
    ams = [b for b in src["bodies"] if b["route"] == "ams"]
    n = len(ams)
    # The filament map: the shells in model_3mf order, filament = position + 1.
    assert [(f["filament"], f["body"], f["index"], f["hex"]) for f in rec["filament_map"]] == [
        (i + 1, name, next(b["index"] for b in ams if b["name"] == name),
         next(b["hex"] for b in ams if b["name"] == name))
        for i, name in enumerate(src["model_3mf"]["shells"])]
    # Derived filament profiles: the pinned one with only filament_colour set.
    pinned = json.loads((root / "profiles-flat" / "filament.json").read_bytes())
    for f, row in zip(rec["filaments"]["profiles"], rec["filament_map"], strict=True):
        data = (out / f["file"]).read_bytes()
        assert _sha(data) == f["sha256"] == rec["outputs"][f["file"]]
        parsed = json.loads(data)
        assert parsed == {**pinned, "filament_colour": [row["hex"].upper()]}
        assert f["differs_from_pinned_in"] == ["filament_colour"]
    # The command: the 3MF input and one filament per color, joined by ";".
    runs = [json.loads(line) for line in args.read_text().splitlines()]
    colour_runs = [r for r in runs if Path(r["argv"][0]).name == "orca-input.3mf"]
    assert len(colour_runs) == 2 and len(runs) == 2 + len(rec["glue"]["plates"])
    seen = colour_runs[1]                     # face down
    assert Path(seen["argv"][0]).name == "orca-input.3mf"
    assert seen["argv"][3] == "--load-filaments"
    assert [Path(p).name for p in seen["argv"][4].split(";")] == [
        f"filament-{i + 1}.json" for i in range(n)]
    assert [json.loads(t)["filament_colour"] for t in seen["filaments"]] == [
        [f["hex"].upper()] for f in rec["filament_map"]]
    assert rec["command"][:2] == ["<orca-slicer.exe>", "<orca-input.3mf>"]
    assert rec["command"][5] == ";".join(f"<filament-{i + 1}.json>" for i in range(n))
    # Both faces, each with its input, G-code, statistics and checks.
    for face, folder in (("up", "face-up"), ("down", "face-down")):
        f = rec["faces"][face]
        assert f["folder"] == folder
        orca = (out / folder / "orca-input.3mf").read_bytes()
        assert _sha(orca) == f["orca_input"]["sha256"]
        assert (out / folder / "plate_1.gcode").is_file()     # nothing FAILed
        assert (out / folder / "plate_1.statistics.json").is_file()
        ids = [c["id"] for c in f["checks"]]
        assert "F2.orca_input_matches_bodies" in ids and "F6.slicer" not in ids
        by = {c["id"]: c["status"] for c in f["checks"]}
        assert by["F2.orca_input_matches_bodies"] == "PASS"
        assert by["F6.slicer_exit"] == by["F6.gcode_present"] == "PASS"
        assert by["F6.color_changes"] == "UNKNOWN"      # the fake G-code has no layers
        assert set(f["required_checks"]) >= required_check_ids(n) | {
            "F2.orca_input_matches_bodies", "F6.slicer_exit", "F6.gcode_present",
            "F6.layer_count", "F6.single_object", "F6.portability",
            "F2.export_3mf_matches_bodies", "F4.color_partition"}
        assert not set(f["required_checks"]) & {"F6.slicer", "F3.thin_regions",
                                                "F4.glue_fit", "F4.glue_partition"}
        assert f["verdict"] == "NOT CERTIFIED"
        assert f["certification"].startswith("NOT CERTIFIED: F6.color_changes UNKNOWN")
        assert f["filament_map"] == rec["filament_map"]
    up, down = (out / "face-up/orca-input.3mf").read_bytes(), \
        (out / "face-down/orca-input.3mf").read_bytes()
    assert up != down
    # Glue plates: R1 records, with R1's required set; the two flat-only checks missing.
    glue = [b for b in src["bodies"] if b["route"] == "glue"]
    assert sorted(rec["glue"]["plates"]) == sorted(b["file"][:-4] for b in glue)
    report = src["glue"]["report"]
    for name, plate in rec["glue"]["plates"].items():
        row = next(b for b in glue if b["file"] == f"{name}.stl")
        assert plate["algorithm"] == "slice-6"
        assert plate["required_checks"] == sorted(
            SLICE_REQUIRED_CHECKS - {"F2.target_width"} | {"F4.glue_fit", "F4.glue_partition"})
        assert "F2.target_width" in plate["not_applicable"]
        assert "missing" not in plate["certification"]
        body = next(c for c in plate["checks"] if c["id"] == "F4.body_count")
        want = 1 if row["role"] == "base" else next(
            c["pieces"] for c in report["colors"] if c["index"] == row["index"])
        assert (body["status"], body["measured"], body["threshold"]) == ("PASS", want, want)
        assert (out / name / "plate_1.gcode").is_file()
        assert plate["gcode"]["file"] == f"{name}/plate_1.gcode"
    assert any(c["pieces"] > 1 for c in report["colors"])      # the test covers several
    assert rec["portability"]["configured"] is False
    assert rec["portability"]["check"]["status"] == "UNKNOWN"
    assert rec["model_3mf"]["check"]["status"] == "PASS"
    names = {str(p.relative_to(out)).replace("\\", "/") for p in out.rglob("*")
             if p.is_file()}
    assert names == {*rec["outputs"], "slice.json"}
    assert json.loads((out / "slice.json").read_bytes()) == rec


def _comparable(rec):
    """The record without what differs between two runs: the environment and the fake's
    timestamped G-code bytes (the normalised hash stays)."""
    rec = copy.deepcopy(rec)
    del rec["environment"]
    rec["outputs"] = {k: v for k, v in rec["outputs"].items() if "plate_1.gcode" not in k}
    for section in [*rec["faces"].values(), *rec["glue"]["plates"].values()]:
        if section["gcode"]:
            del section["gcode"]["sha256"]
        section["outputs"] = None
    return rec


def test_repeat_runs_give_the_same_record(colored, orca, tmp_path):
    root = orca()
    a = _run(colored, tmp_path / "a", root)
    b = _run(colored, tmp_path / "b", root)
    assert a["colorslice_id"] == b["colorslice_id"]
    assert _comparable(a) == _comparable(b)
    for face in ("face-up", "face-down"):
        assert ((tmp_path / "a" / face / "orca-input.3mf").read_bytes()
                == (tmp_path / "b" / face / "orca-input.3mf").read_bytes())


def test_the_id_is_the_hash_of_its_inputs(colored, orca, tmp_path):
    root = orca()
    rec = _run(colored, tmp_path / "a", root)
    identity = {
        "algorithm": "colorslice-2", "colorflat_id": rec["links"]["colorflat_id"],
        "colored_record_sha256": rec["links"]["colored_record_sha256"],
        "face": "both",                  # the option: auto and both slice the same faces
        "faces": {f: {"orca_input_sha256": rec["faces"][f]["orca_input"]["sha256"]}
                  for f in ("up", "down")},
        "slicer": {"version": rec["slicer"]["version"],
                   "exe_sha256": rec["slicer"]["exe_sha256"],
                   "libraries": rec["slicer"]["libraries"],
                   "app_tree_sha256": rec["slicer"]["app_tree_sha256"],
                   "app_tree_verified": True},
        "profiles": {k: v["sha256"] for k, v in rec["slicer"]["profiles"].items()},
        "filaments": [f["sha256"] for f in rec["filaments"]["profiles"]],
        "command": rec["command"],
        "f3": {"tolerance": {"rule": "acceptance.dimension.tolerance", "value_mm": 0.2},
               "elefant_foot_compensation_mm": 0.075},
        "portability": None,
        "glue_plates": {k: p["slice_id"] for k, p in rec["glue"]["plates"].items()}}
    assert rec["colorslice_id"] == _sha(canonical_json(identity))
    # Skipping the tree check changes the id, as in R1.
    skipped = _run(colored, tmp_path / "b", root, check_tree=False)
    assert skipped["colorslice_id"] != rec["colorslice_id"]
    assert skipped["faces"]["up"]["certification"].startswith(
        "NOT CERTIFIED: app tree not verified (--skip-tree-check)")


def test_the_face_down_input_is_the_turned_bodies(colored, orca, tmp_path):
    _run(colored, tmp_path / "a", orca())
    src = _record(colored)
    shells = cs.ams_shells(src, {n: (colored / n).read_bytes() for n in src["outputs"]})
    from tdmg.orca_input import write_orca_input
    assert (tmp_path / "a/face-up/orca-input.3mf").read_bytes() == write_orca_input(shells)
    assert ((tmp_path / "a/face-down/orca-input.3mf").read_bytes()
            == write_orca_input(turn_over(shells)))


# --- Refusals: nothing written ------------------------------------------------------------

def _refused(folder, tmp_path, root, message):
    out = tmp_path / "out"
    with pytest.raises(SlicerError, match=message):
        _run(folder, out, root)
    assert not out.exists()


def test_a_folder_without_colored_json_is_refused(tmp_path, orca):
    (tmp_path / "empty").mkdir()
    _refused(tmp_path / "empty", tmp_path, orca(), "colored.json is missing")


def _edit(folder, change):
    rec = _record(folder)
    change(rec)
    (folder / "colored.json").write_text(json.dumps(rec), encoding="utf-8")


@pytest.mark.parametrize(("change", "message"), [
    (lambda r: r.update(schema="tdmg.flat/1"), "schema is 'tdmg.flat/1'"),
    (lambda r: r.update(algorithm="colorflat-2"), "algorithm is 'colorflat-2'"),
    (lambda r: r["identity"]["params"].update(thickness_mm=4.0),
     "colorflat_id does not match its identity"),
    (lambda r: r.update(required_checks=r["required_checks"][1:]), "required_checks"),
    (lambda r: r["outputs"].update({"model.3mf": "0" * 64}), "model.3mf has sha256"),
    (lambda r: r["bodies"][0].update(file="nothing.stl"), "a body row is not valid"),
    (lambda r: r["model_3mf"].update(shells=r["model_3mf"]["shells"][::-1]),
     "palette.json does not describe"),
    (lambda r: r["bodies"][0]["checks"][0].update(status="MAYBE"), "has status 'MAYBE'"),
])
def test_a_tampered_record_is_refused(folder, tmp_path, orca, change, message):
    _edit(folder, change)
    _refused(folder, tmp_path, orca(), message)


def test_a_changed_stl_is_refused(folder, tmp_path, orca):
    stl = folder / "ams-base.stl"
    stl.write_bytes(stl.read_bytes()[:-1] + b"\x01")
    _refused(folder, tmp_path, orca(), "ams-base.stl has sha256 .* does not match")


@pytest.mark.parametrize("name", ["ams-base.stl", "glue-base.stl", "palette.json"])
def test_a_missing_output_is_refused(folder, tmp_path, orca, name):
    (folder / name).unlink()
    _refused(folder, tmp_path, orca(), f"{name} is missing")


def test_a_non_empty_output_folder_is_refused(colored, tmp_path, orca):
    out = tmp_path / "out"
    out.mkdir()
    (out / "x").write_text("x")
    with pytest.raises(SlicerError, match="not empty"):
        _run(colored, out, orca())


def test_make_slice_still_refuses_a_colored_folder(colored, tmp_path, orca):
    with pytest.raises(SlicerError, match="make_color_slice"):
        make_slice(colored, tmp_path / "out", orca())
    assert not (tmp_path / "out").exists()


# --- The colored record's own checks: carried, as R1 carries flat.json's ------------------

def test_a_failed_inherited_check_is_carried_and_quarantines(folder, tmp_path,
                                                             orca):
    def fail(r):
        r["assembly"]["ams"][0]["status"] = "FAIL"          # F4.color_partition
    _edit(folder, fail)
    out = tmp_path / "out"
    rec = _run(folder, out, orca())
    for face in ("up", "down"):
        f = rec["faces"][face]
        assert "F4.color_partition FAIL" in f["certification"]
        assert f["gcode"]["quarantined"] is True
        assert f["gcode"]["file"] == f"{f['folder']}/plate_1.gcode.failed"
        assert (out / f["folder"] / "plate_1.gcode.failed").is_file()
        assert not (out / f["folder"] / "plate_1.gcode").exists()
    # The glue plates carry their own checks, not the AMS assembly's.
    assert all("F4.color_partition" not in p["certification"]
               for p in rec["glue"]["plates"].values())


# --- Verdicts ------------------------------------------------------------------------------

def _all_pass(monkeypatch, faces=("up", "down"), fail=()):
    """Make the color checks (on these faces; the faces are sliced up, then down) and
    F6.portability PASS (the fakes cannot produce them); on the faces in fail, the
    required color checks FAIL instead."""
    real = cs.color_slice_checks
    calls = []

    def passing(gcode, shells, setup, statistics=None, not_measured=None):
        checks, record = real(gcode, shells, setup, statistics, not_measured)
        calls.append(None)
        face = ("up", "down")[len(calls) - 1]
        if face not in faces and face not in fail:
            return checks, record
        status = "FAIL" if face in fail else "PASS"
        req = required_check_ids(len(list(shells)))
        return [CheckResult(c.id, status, c.measured, c.threshold, c.rule, c.note)
                if c.id in req else c for c in checks], record
    monkeypatch.setattr(cs, "color_slice_checks", passing)
    monkeypatch.setattr(cs, "_portability", lambda *a, **kw: (
        CheckResult("F6.portability", "PASS", None, None, None, "test"),
        {"configured": False, "reason": "test", "gcode": None}, None, None))


def test_printable_when_every_required_check_passes(colored, orca, tmp_path,
                                                    monkeypatch):
    _all_pass(monkeypatch)
    rec = _run(colored, tmp_path / "a", orca())
    for face in ("up", "down"):
        f = rec["faces"][face]
        assert f["certification"] == "PRINTABLE", f["certification"]
        assert f["certification_note"] == cs.COLOR_PRINTABLE_MEANING
        assert f["gcode"]["quarantined"] is False
    assert rec["verdicts"]["face-up"] == "PRINTABLE"


def test_the_print_message_names_the_printable_faces():
    assert cs.print_message([]) is None
    up, down, both = (cs.print_message(f) for f in (["up"], ["down"], ["up", "down"]))
    for m in (up, down, both):
        assert "open model.3mf in Bambu Studio" in m
        assert "give each color the filament listed" in m
        assert "each face's plate_1.gcode is for checking only" in m
        assert "prusaslicer.portability-only.gcode.txt is not for printing" in m
    assert up.startswith("to print face up: ") and "it is face up" in up
    assert "turn" not in up.split(";")[0]
    assert down.startswith("to print face down: ")
    assert "turn it over" in down and "model.3mf in Bambu Studio, which is face up" in down
    # How to turn it in Bambu Studio: a rigid half turn about X, not a mirror; the same
    # face on the bed as tdmg.orca_input.turn_over's half turn about y, the plate layout
    # turned 180 degrees (not the same layout).
    assert "select the model, Rotate (R), 180 degrees about X" in down
    assert "a rigid half turn, not a mirror" in down
    assert "the same face is on the bed as in face-down/" in down
    assert "the plate layout is turned 180 degrees" in down
    assert both.startswith("both faces are PRINTABLE; the owner prefers face down")
    assert "not set" not in both and "for face down, turn it over" in both
    assert "Rotate (R), 180 degrees about X" in both
    for m in (down, both):            # no brackets inside brackets
        depth = 0
        for ch in m:
            depth += {"(": 1, ")": -1}.get(ch, 0)
            assert depth <= 1, m


@pytest.mark.parametrize("faces", [("up",), ("down",), ("up", "down")])
def test_cli_printable_names_the_printable_faces(colored, orca, tmp_path, monkeypatch,
                                                 faces):
    _all_pass(monkeypatch, faces)
    r = runner.invoke(app, ["slice", str(colored), "--out", str(tmp_path / "s"),
                            "--slicer-dir", str(orca()), "--face", "both"])
    assert r.exit_code == 0, r.output
    lines = r.stdout.splitlines()
    for face in ("up", "down"):
        assert (f"face-{face}: PRINTABLE" in lines) == (face in faces)
    assert cs.print_message(list(faces)) in lines
    assert not any(line.startswith("no face is PRINTABLE") for line in lines)
    assert not any(line.startswith("print ") for line in lines)


# --- The CLI ------------------------------------------------------------------------------

def test_cli_output_for_a_colored_folder(colored, orca, tmp_path):
    out = tmp_path / "s"
    r = runner.invoke(app, ["slice", str(colored), "--out", str(out), "--slicer-dir",
                            str(orca()), "--face", "both"])
    assert r.exit_code == 0, r.output            # no check FAILed (UNKNOWN ones only)
    rec = json.loads((out / "slice.json").read_bytes())
    lines = r.stdout.splitlines()
    assert lines[0] == f"face-up: {rec['faces']['up']['certification']}"
    assert lines[1] == ("  ? color changes, flush ?, prime tower ?, time ? (slicer "
                        "estimates)")
    assert f"face-down: {rec['faces']['down']['certification']}" in lines
    for face in ("up", "down"):           # the warnings: each per-tool coverage not PASS
        for w in rec["faces"][face]["warnings"]:
            assert f"  warning: {w['text']}" in lines
    filament = ", ".join(
        f"filament {f['filament']}: "
        + ("base" if f["role"] == "base" else f"color {f['index']}") + f" {f['hex']}"
        for f in rec["filament_map"])
    assert filament in lines and filament.startswith("filament 1: base #")
    for name, plate in rec["glue"]["plates"].items():
        assert f"{name} (glue plate, sliced as an R1 part): {plate['certification']}" in lines
    assert any(line.startswith("portability: UNKNOWN - PrusaSlicer is not configured")
               for line in lines)
    assert ("no face is PRINTABLE: do not print yet; model.3mf is the file to print from "
            "once a face is, with the filaments above") in lines
    assert not any(line.startswith(("to print face", "both faces")) for line in lines)
    # The glue route: not printable, naming the plates that block it; no plate is offered.
    blocking = [n for n, p in rec["glue"]["plates"].items() if p["verdict"] != "PRINTABLE"]
    assert rec["glue"]["route"] == {"printable": False, "blocking": blocking}
    assert (f"glue route: not printable: {', '.join(blocking)} not PRINTABLE (a glue print "
            "needs every plate)") in lines
    assert not any("in Bambu Studio to print" in line for line in lines)
    assert f"colorslice_id {rec['colorslice_id']}" in lines
    assert f"wrote {out / 'slice.json'}" in lines
    assert f"wrote {out / 'face-up' / 'plate_1.gcode'}" in lines


def test_cli_exit_1_and_refusal_exit_2(folder, orca, tmp_path):
    def fail(r):
        r["assembly"]["ams"][0]["status"] = "FAIL"
    _edit(folder, fail)
    r = runner.invoke(app, ["slice", str(folder), "--out", str(tmp_path / "a"),
                            "--slicer-dir", str(orca()), "--face", "both"])
    assert r.exit_code == 1, r.output
    assert cs.COLOR_DO_NOT_PRINT in r.stdout.splitlines()
    (folder / "ams-base.stl").unlink()
    r = runner.invoke(app, ["slice", str(folder), "--out", str(tmp_path / "b"),
                            "--slicer-dir", str(orca()), "--face", "both"])
    assert r.exit_code == 2
    assert "ams-base.stl is missing" in _plain(r.stderr)
    assert not (tmp_path / "b").exists()


# --- PrusaSlicer on model.3mf (fake) ---------------------------------------------------------

def _expected_parts(colored):
    return sum(b["bodies"] for b in _record(colored)["bodies"] if b["route"] == "ams")


def test_portability_reads_model_3mf_and_records_the_volume_as_information(
        colored, orca, prusa, tmp_path):
    out = tmp_path / "a"
    volume = 1234.5
    rec = _run(colored, out, orca(), prusaslicer_dir=prusa(
        info={"number_of_parts": _expected_parts(colored), "volume": f"{volume:.6f}"}))
    port = rec["portability"]
    check = port["check"]
    assert check["status"] == "PASS", check          # a volume far off does not FAIL it
    assert "information" in check["note"] and "No derivation" in check["note"]
    assert "model.3mf" in check["note"]
    palette = sum(b["volume_mm3"] for b in _record(colored)["bodies"] if b["route"] == "ams")
    assert check["measured"]["volume_mm3"] == volume
    assert check["measured"]["palette_volume_mm3"] == pytest.approx(palette)
    assert check["measured"]["volume_difference_mm3"] == pytest.approx(volume - palette)
    assert check["threshold"]["volume_tol_mm3"] is None
    assert port["commands"]["info"] == ["<prusa-slicer-console.exe>", "--info", "<model.3mf>"]
    assert port["expected"]["volume_judged"] is False
    assert port["gcode"]["file"] == "prusaslicer.portability-only.gcode.txt"
    assert (out / "prusaslicer.portability-only.gcode.txt").is_file()
    for face in ("up", "down"):
        assert "F6.portability" not in rec["faces"][face]["certification"]


def test_portability_fails_on_the_wrong_part_count(colored, orca, prusa,
                                                   tmp_path):
    out = tmp_path / "a"
    rec = _run(colored, out, orca(), prusaslicer_dir=prusa())     # the fake says 1 part
    check = rec["portability"]["check"]
    assert check["status"] == "FAIL"
    assert "number_of_parts 1, not the" in check["note"]
    assert "of the AMS bodies of colored.json" in check["note"]
    assert (out / "prusaslicer.portability-only.gcode.txt.failed").is_file()
    for face in ("up", "down"):
        assert rec["faces"][face]["gcode"]["quarantined"] is True


# --- The real slicers ------------------------------------------------------------------------

@pytest.mark.slicer
@pytest.mark.skipif(not (os.environ.get("TDMG_ORCASLICER_DIR")
                         and os.environ.get("TDMG_PRUSASLICER_DIR")),
                    reason="TDMG_ORCASLICER_DIR and TDMG_PRUSASLICER_DIR are not both set "
                           "to verified installs")
def test_the_test_plan_slices_with_the_real_slicers(colored, tmp_path):
    rec = cs.make_color_slice(colored, tmp_path / "s", face="both")
    # Under "Outer edge only" (owner, 2026-11-13) both faces of the test plan are
    # PRINTABLE (measured 2026-11-13); the connectivity warning remains.
    for face in ("up", "down"):
        assert rec["faces"][face]["certification"] == "PRINTABLE", face
        assert any("edge to edge" in w["text"] for w in rec["faces"][face]["warnings"])
    n = len(rec["filament_map"])
    for face in ("up", "down"):
        by = {c["id"]: c["status"] for c in rec["faces"][face]["checks"]}
        for cid in ("F2.orca_input_matches_bodies", "F6.slicer_exit", "F6.gcode_present",
                    "F6.layer_count", "F6.single_object", "F6.color_changes",
                    "F6.tool_placement", "F6.filaments_used"):
            assert by[cid] == "PASS", (face, cid, rec["faces"][face]["certification"])
        assert rec["faces"][face]["summary"]["changes"] is not None
        assert len([c for c in by if c.startswith("F3.") and ".T" in c]) == 3 * n
    port = rec["portability"]["check"]
    assert port["status"] == "PASS", port
    assert "volume_difference_mm3" in port["measured"]
    for plate in rec["glue"]["plates"].values():
        by = {c["id"]: c["status"] for c in plate["checks"]}
        assert by["F6.slicer_exit"] == "PASS" and by["F6.layer_count"] == "PASS"
        assert by["F4.body_count"] == "PASS"


def test_a_glue_plate_with_the_wrong_body_count_fails_it(folder, tmp_path, orca):
    def more(r):
        r["glue"]["report"]["colors"][0]["pieces"] += 1
    _edit(folder, more)
    with pytest.raises(SlicerError, match="glue report"):
        _run(folder, tmp_path / "a", orca())       # colors and pieces disagree: refused
    assert not (tmp_path / "a").exists()


def test_the_body_count_check_compares_the_stl_with_the_report():
    import trimesh
    two = trimesh.util.concatenate([trimesh.creation.box((1, 1, 1)),
                                    trimesh.creation.box((1, 1, 1)).apply_translation(
                                        (3, 0, 0))])
    data = two.export(file_type="stl")
    assert cs.glue_body_count_check(data, 2).status == "PASS"
    bad = cs.glue_body_count_check(data, 3)
    assert (bad.status, bad.measured, bad.threshold) == ("FAIL", 2, 3)


# --- A PRINTABLE glue plate -----------------------------------------------------------------

def _f3_pass(monkeypatch):
    """R1's F3 checks PASS (the fake G-code cannot be measured)."""
    import tdmg.slicing
    from tdmg.printed import F3_SLICE_CHECK_IDS

    def passing(gcode, stl, setup, not_measured=None):
        return ([CheckResult(cid, "PASS", None, None, None, "test") for cid in F3_SLICE_CHECK_IDS],
                {"measured": False, "layer_count": None})
    monkeypatch.setattr(tdmg.slicing, "f3_checks", passing)


def test_a_printable_glue_plate_names_its_own_stl(colored, orca, prusa, tmp_path,
                                                  monkeypatch):
    from tdmg.portability import portability_meaning
    from tdmg.slicing import PRINTABLE_MEANING, printable_meaning
    _f3_pass(monkeypatch)
    out = tmp_path / "s"
    r = runner.invoke(app, ["slice", str(colored), "--out", str(out), "--slicer-dir",
                            str(orca()), "--prusaslicer-dir", str(prusa())])
    rec = json.loads((out / "slice.json").read_bytes())
    base = rec["glue"]["plates"]["glue-base"]     # one body, so the fake's 1 part is right
    assert base["certification"] == "PRINTABLE", base["certification"]
    assert base["certification_note"] == printable_meaning("glue-base.stl")
    assert "glue-base.stl" in base["certification_note"]
    assert "model.stl" not in base["certification_note"]
    port = next(c for c in base["checks"] if c["id"] == "F6.portability")
    assert portability_meaning("glue-base.stl") in port["note"]
    assert "model.stl" not in port["note"]
    # R1's texts are unchanged.
    assert printable_meaning() == PRINTABLE_MEANING and "model.stl" in PRINTABLE_MEANING
    lines = r.stdout.splitlines()
    assert rec["glue"]["route"]["printable"] is False       # the multi-piece plates FAIL
    assert "glue-base" not in rec["glue"]["route"]["blocking"]
    assert not any("in Bambu Studio to print" in line for line in lines)


def test_a_printable_glue_route_offers_every_plate(colored, orca, prusa, tmp_path,
                                                  monkeypatch):
    import tdmg.slicing
    _f3_pass(monkeypatch)
    monkeypatch.setattr(tdmg.slicing, "portability_check", lambda *a, **kw: (
        CheckResult("F6.portability", "PASS", None, None, None, "test"),
        {"tolerances": None, "info": None, "gcode": {}}))

    def run_portability(*a, **kw):
        from tdmg.portability import PrusaRun
        done = PrusaRun(0, False, 1.0, "", "")
        return done, done, None
    monkeypatch.setattr(tdmg.slicing, "run_portability", run_portability)
    out = tmp_path / "s"
    r = runner.invoke(app, ["slice", str(colored), "--out", str(out), "--slicer-dir",
                            str(orca()), "--prusaslicer-dir",
                            str(prusa(info={"number_of_parts": _expected_parts(colored)}))])
    assert r.exit_code == 0, r.output
    rec = json.loads((out / "slice.json").read_bytes())
    plates = rec["glue"]["plates"]
    assert all(p["verdict"] == "PRINTABLE" for p in plates.values()), \
        {n: p["certification"] for n, p in plates.items()}
    assert rec["glue"]["route"] == {"printable": True, "blocking": []}
    lines = r.stdout.splitlines()
    assert ("glue route: printable: every glue plate is PRINTABLE; a glue print needs all "
            "of them") in lines
    for name in plates:
        assert (f"{name}: slice {name}.stl in Bambu Studio to print; its plate_1.gcode is "
                "for checking only") in lines


# --- Glue plates: the glue-only checks and the body count ----------------------------------

def test_a_failed_glue_fit_blocks_every_glue_plate(folder, tmp_path, orca):
    def fail(r):
        next(c for c in r["assembly"]["glue"] if c["id"] == "F4.glue_fit")["status"] = "FAIL"
    _edit(folder, fail)
    out = tmp_path / "out"
    r = runner.invoke(app, ["slice", str(folder), "--out", str(out), "--slicer-dir",
                            str(orca()), "--face", "both"])
    assert r.exit_code == 1, r.output
    rec = json.loads((out / "slice.json").read_bytes())
    for name, plate in rec["glue"]["plates"].items():
        assert "F4.glue_fit" in plate["required_checks"]
        assert "F4.glue_partition" in plate["required_checks"]
        assert "F4.glue_fit FAIL" in plate["certification"]
        assert plate["gcode"]["quarantined"] is True
        assert (out / name / "plate_1.gcode.failed").is_file()
        assert not (out / name / "plate_1.gcode").exists()
    lines = r.stdout.splitlines()
    assert cs.COLOR_DO_NOT_PRINT in lines
    assert not any("in Bambu Studio to print" in line for line in lines)
    # The faces do not carry the glue assembly.
    assert all("F4.glue_fit" not in rec["faces"][f]["certification"] for f in ("up", "down"))


def test_a_glue_plate_body_count_fail_quarantines_it(folder, tmp_path, orca):
    def extra_piece(r):
        report = r["glue"]["report"]
        color = report["colors"][0]
        color["pieces"] += 1
        report["pieces"].append({**next(p for p in report["pieces"]
                                        if p["index"] == color["index"]), "number": 999})
    _edit(folder, extra_piece)
    rec = _run(folder, tmp_path / "out", orca())
    index = _record(folder)["glue"]["report"]["colors"][0]["index"]
    name = next(n for n, p in rec["glue"]["plates"].items() if p["index"] == index
                and p["role"] == "pieces")
    plate = rec["glue"]["plates"][name]
    body = next(c for c in plate["checks"] if c["id"] == "F4.body_count")
    assert body["status"] == "FAIL" and body["threshold"] == body["measured"] + 1
    assert "F4.body_count FAIL" in plate["certification"]
    assert plate["gcode"]["quarantined"] is True
    assert (tmp_path / "out" / name / "plate_1.gcode.failed").is_file()


# --- A color check FAILs through the real reader ---------------------------------------------

def test_a_color_check_fail_from_the_gcode_quarantines_the_face(colored, orca, tmp_path):
    """A fake G-code the real reader reads (tests/test_color_gcode.py's two-layer print):
    its layers print colors the bodies do not have there, so F6.color_changes FAILs."""
    from test_color_gcode import GOOD, text_of
    out = tmp_path / "out"
    rec = _run(colored, out, orca(gcode_text=text_of(**GOOD, head="")))
    for face in ("up", "down"):
        f = rec["faces"][face]
        by = {c["id"]: c for c in f["checks"]}
        assert f["color"]["measured"] is True, f["color"]["reason"]
        assert by["F6.color_changes"]["status"] == "FAIL", by["F6.color_changes"]
        assert "F6.color_changes FAIL" in f["certification"]
        assert f["gcode"]["quarantined"] is True
        assert (out / f["folder"] / "plate_1.gcode.failed").is_file()


# --- More refusals: the fields the colored path reads -----------------------------------------

@pytest.mark.parametrize(("route", "field", "value", "message"), [
    ("ams", "bodies", None, "bodies"),
    ("ams", "volume_mm3", "big", "volume_mm3"),
    ("ams", "triangles", 0, "triangles"),
    ("ams", "extents_mm", [1, 2], "extents_mm"),
    ("glue", "bodies", None, "bodies"),
    ("glue", "volume_mm3", float("inf"), "volume_mm3"),
    ("glue", "checks", "x", "checks"),
])
def test_a_body_row_field_is_validated_before_slicing(folder, tmp_path, orca, route, field,
                                                      value, message):
    def change(r):
        for b in r["bodies"]:
            if b["route"] == route:
                if value is None:
                    b.pop(field)
                else:
                    b[field] = value
    rec = _record(folder)
    change(rec)
    (folder / "colored.json").write_text(json.dumps(rec, allow_nan=True), encoding="utf-8")
    out = tmp_path / "out"
    with pytest.raises(SlicerError, match=message) as err:
        _run(folder, out, orca())
    assert "colored.json" in str(err.value) and "flat.json" not in str(err.value)
    assert not out.exists()


# --- The owner's Task 7 decisions: default face and F3 warnings ------------------------------

def test_auto_is_the_default(colored, orca, tmp_path):
    # The owner's decision of 2026-11-16 ("Slice both, prefer down (Recommended)"; plan
    # docs/plans/2026-11-16-face-down-default.md, Decision 1a): both faces are sliced and
    # face down is preferred when it is PRINTABLE.
    assert cs.DEFAULT_FACE == "auto"
    assert inspect.signature(cs.make_color_slice).parameters["face"].default == "auto"
    out = tmp_path / "s"
    r = runner.invoke(app, ["slice", str(colored), "--out", str(out), "--slicer-dir",
                            str(orca())])
    assert r.exit_code == 0, r.output
    rec = json.loads((out / "slice.json").read_bytes())
    assert set(rec["faces"]) == {"up", "down"} and rec["params"]["face"] == "auto"
    assert (out / "face-up").is_dir() and (out / "face-down").is_dir()
    # With the fakes neither face is PRINTABLE (UNKNOWN checks): none is chosen.
    assert rec["preferred_face"] is None
    assert rec["preferred_face_reason"].startswith("no face is PRINTABLE: face down is NOT "
                                                   "CERTIFIED (")
    rec = cs.make_color_slice(colored, tmp_path / "f", orca())
    assert list(rec["faces"]) == ["up", "down"] and rec["params"]["face"] == "auto"


def test_the_help_names_the_default():
    text = " ".join(_plain(runner.invoke(app, ["slice", "--help"]).output).split())
    assert ("up, down, both or auto; default auto: both faces sliced, face down chosen when "
            "it is PRINTABLE, else face up (both: reports the two, chooses none)") in text


def _face(verdict, certification=None):
    return {"verdict": verdict, "certification": certification or verdict}


@pytest.mark.parametrize(("down", "up", "chosen", "reason"), [
    (_face("PRINTABLE"), _face("PRINTABLE"), "down",
     "face down is PRINTABLE (the owner's preference)"),
    (_face("PRINTABLE"), _face("NOT CERTIFIED", "NOT CERTIFIED: F6.color_changes FAIL"),
     "down", "face down is PRINTABLE (the owner's preference)"),
    (_face("NOT CERTIFIED", "NOT CERTIFIED: F3.edge_coverage FAIL"), _face("PRINTABLE"),
     "up", "face down is NOT CERTIFIED (F3.edge_coverage FAIL); face up is PRINTABLE"),
    (_face("NOT CERTIFIED", "NOT CERTIFIED: F3.edge_coverage FAIL"),
     _face("NOT CERTIFIED", "NOT CERTIFIED: F3.edge_coverage UNKNOWN"), None,
     ("no face is PRINTABLE: face down is NOT CERTIFIED (F3.edge_coverage FAIL); face up "
      "is NOT CERTIFIED (F3.edge_coverage UNKNOWN)")),
])
def test_the_preferred_face(down, up, chosen, reason):
    assert cs.choose_face({"up": up, "down": down}) == (chosen, reason)


def _auto(colored, orca, out, *extra):
    r = runner.invoke(app, ["slice", str(colored), "--out", str(out), "--slicer-dir",
                            str(orca()), *extra])
    return r, r.stdout.splitlines(), json.loads((out / "slice.json").read_bytes())


def test_auto_prints_face_down_when_it_is_printable(colored, orca, tmp_path, monkeypatch):
    _all_pass(monkeypatch)
    r, lines, rec = _auto(colored, orca, tmp_path / "s")
    assert r.exit_code == 0, r.output
    assert rec["preferred_face"] == "down"
    reason = "face down is PRINTABLE (the owner's preference)"
    assert rec["preferred_face_reason"] == reason
    assert "face-up: PRINTABLE" in lines and "face-down: PRINTABLE" in lines
    assert f"chosen: face down: {reason}" in lines
    assert cs.print_message(["down"]) in lines
    assert cs.print_message(["up"]) not in lines and cs.print_message(["up", "down"]) \
        not in lines
    assert not any("is not chosen" in line for line in lines)    # face up is PRINTABLE


def test_the_record_keeps_the_print_instructions(colored, orca, tmp_path, monkeypatch):
    # Codex review 2026-11-16 (research/reviews/2026-11-16-face-down), finding 3: the
    # record said only "open model.3mf ... and assign the filaments", which leaves the
    # model face up when face down is chosen. The record now keeps the CLI's own
    # instructions, and its notes point to them.
    _all_pass(monkeypatch)
    _, lines, rec = _auto(colored, orca, tmp_path / "s")
    assert rec["print"] == cs.print_message(["down"]) and rec["print"] in lines
    assert "Rotate (R), 180 degrees about X" in rec["print"]
    for text in (rec["review"], rec["model_3mf"]["note"]):
        assert "\"print\"" in text and "turn" in text


def test_the_record_says_when_there_is_nothing_to_print(colored, orca, tmp_path):
    _, lines, rec = _auto(colored, orca, tmp_path / "s")
    assert rec["print"] == cs.NO_FACE_PRINTABLE and cs.NO_FACE_PRINTABLE in lines
    _, lines, rec = _auto(colored, orca, tmp_path / "b", "--face", "both")
    assert rec["print"] == cs.NO_FACE_PRINTABLE


def test_auto_prints_face_up_when_face_down_fails(colored, orca, tmp_path, monkeypatch):
    # The outline-kept plans' case (plan amendment): face down FAILs F3, face up passes.
    # The FAIL on the face not chosen does not set exit 1.
    _all_pass(monkeypatch, faces=("up",), fail=("down",))
    r, lines, rec = _auto(colored, orca, tmp_path / "s")
    assert r.exit_code == 0, r.output
    assert rec["preferred_face"] == "up"
    reason = rec["preferred_face_reason"]
    assert reason.startswith("face down is NOT CERTIFIED (") and "FAIL" in reason
    assert reason.endswith("; face up is PRINTABLE")
    assert f"chosen: face up: {reason}" in lines
    assert any(line.startswith("face-down: NOT CERTIFIED") for line in lines)
    assert rec["faces"]["down"]["gcode"]["quarantined"] is True
    assert ("face-down is not chosen (NOT CERTIFIED); its G-code is kept as "
            "plate_1.gcode.failed (a required check FAILed)") in lines
    assert cs.print_message(["up"]) in lines
    assert cs.COLOR_DO_NOT_PRINT not in lines


def test_auto_with_no_printable_face_exits_as_before(colored, orca, tmp_path, monkeypatch):
    _all_pass(monkeypatch, faces=(), fail=("down",))
    r, lines, rec = _auto(colored, orca, tmp_path / "s")
    assert r.exit_code == 1, r.output                       # a required check FAILed
    assert rec["preferred_face"] is None
    assert f"chosen: none: {rec['preferred_face_reason']}" in lines
    assert any(line.startswith("no face is PRINTABLE") for line in lines)
    assert cs.COLOR_DO_NOT_PRINT in lines


@pytest.mark.parametrize("face", ["both", "up", "down"])
def test_an_explicit_face_makes_no_choice(colored, orca, tmp_path, monkeypatch, face):
    # --face both reports both faces and chooses none: face down's FAIL sets exit 1, as
    # before the amendment.
    if face == "both":
        _all_pass(monkeypatch, faces=("up",), fail=("down",))
    r, lines, rec = _auto(colored, orca, tmp_path / "s", "--face", face)
    assert rec["preferred_face"] is None
    assert rec["preferred_face_reason"] == f"--face {face}: no face is chosen"
    assert not any(line.startswith("chosen:") for line in lines)
    if face == "both":
        assert r.exit_code == 1, r.output
        assert cs.print_message(["up"]) in lines and cs.COLOR_DO_NOT_PRINT in lines


def _exit_record(face, preferred, down, up, glue="PASS", portability="PASS"):
    """A record with what _color_failed reads; down or up None: that face not sliced."""
    def part(status):
        return {"required_checks": ["X"], "checks": [{"id": "X", "status": status}]}
    faces = {f: part(s) for f, s in (("up", up), ("down", down)) if s is not None}
    return {"params": {"face": face}, "preferred_face": preferred, "faces": faces,
            "glue": {"plates": {"glue-base": part(glue)}},
            "portability": {"check": {"status": portability}}}


@pytest.mark.parametrize(("rec", "fails"), [
    (_exit_record("auto", "up", "FAIL", "PASS"), False),      # the face not chosen FAILs
    (_exit_record("auto", "up", "FAIL", "PASS", glue="FAIL"), True),   # glue as before
    (_exit_record("auto", None, "FAIL", "UNKNOWN"), True),    # no choice: as before
    (_exit_record("auto", None, "UNKNOWN", "UNKNOWN"), False),
    (_exit_record("auto", None, "UNKNOWN", "UNKNOWN", portability="FAIL"), True),
    (_exit_record("both", None, "FAIL", "PASS"), True),       # explicit: as before
    (_exit_record("up", None, None, "FAIL"), True),
    (_exit_record("up", None, None, "PASS"), False),
    (_exit_record("down", None, "FAIL", None), True),
    (_exit_record("down", None, "PASS", None, portability="FAIL"), True),
])
def test_the_exit_code_rule(rec, fails):
    from tdmg.cli import _color_failed
    assert _color_failed(rec) is fails


def test_the_last_line_names_the_glue_plates_that_fail_when_a_face_is_chosen():
    # Not "a check FAILed: ... that face or plate", which would read as if the chosen
    # face had failed.
    line = cs.do_not_print("up", ["glue-base", "glue-color-2"])
    assert line.startswith("a check FAILed on glue-base, glue-color-2: ")
    assert "plate_1.gcode.failed" in line and "do not print" in line
    assert "face up, the face chosen, is PRINTABLE" in line
    assert cs.do_not_print(None, ["glue-base"]) == cs.COLOR_DO_NOT_PRINT
    assert cs.do_not_print("up", []) == cs.COLOR_DO_NOT_PRINT


@pytest.mark.parametrize("face", ["up", "down", "both"])
def test_the_face_option(colored, orca, tmp_path, face):
    rec = _run(colored, tmp_path / face, orca(), face=face)
    assert list(rec["faces"]) == {"up": ["up"], "down": ["down"], "both": ["up", "down"]}[face]
    assert rec["params"]["face"] == face
    for single in ("up", "down"):
        if single == face:
            continue
        other = _run(colored, tmp_path / single, orca(), face=single)
        assert other["colorslice_id"] != rec["colorslice_id"]     # the faces are in the id
        if face == "both":                    # each face is sliced as it is alone
            assert (rec["faces"][single]["orca_input"]["sha256"]
                    == other["faces"][single]["orca_input"]["sha256"])


def test_a_bad_face_is_refused(colored, orca, tmp_path):
    with pytest.raises(SlicerError, match="face must be one of"):
        _run(colored, tmp_path / "a", orca(), face="side")
    assert not (tmp_path / "a").exists()
    r = runner.invoke(app, ["slice", str(colored), "--out", str(tmp_path / "b"),
                            "--slicer-dir", str(orca()), "--face", "side"])
    assert r.exit_code == 2 and "face must be one of" in _plain(r.stderr)


@pytest.mark.parametrize("face", ["up", "down", "both"])
def test_the_face_option_is_refused_for_a_single_color_folder(orca, tmp_path, face):
    # Any --face given, the default (down) included: a single-color part has no face.
    flat = tmp_path / "flat"
    flat.mkdir()
    (flat / "flat.json").write_text("{}")
    r = runner.invoke(app, ["slice", str(flat), "--out", str(tmp_path / "b"),
                            "--slicer-dir", str(orca()), "--face", face])
    assert r.exit_code == 2 and "--face applies to a tdmg flat --colors folder only" \
        in _plain(r.stderr)
    assert not (tmp_path / "b").exists()


def _conn(printed, model, holes_printed, holes_model, zs):
    """A connectivity check's measured fields (tdmg.printed._connectivity): the first
    mismatched layer's counts and every mismatched z."""
    return {"layers": 15, "layers_mismatched": len(zs), "mismatched_z": zs,
            "first_z": zs[0], "parts_printed": printed, "parts_model": model,
            "holes_printed": holes_printed, "holes_model": holes_model}


def test_face_warnings_are_recorded_and_named():
    fmap = [{"filament": 1, "role": "base", "index": 0, "hex": "#f60606"},
            {"filament": 2, "role": "inlay", "index": 1, "hex": "#451812"}]
    checks = [CheckResult("F3.edge_coverage.T1", "FAIL", {"max_gap_mm": 4.994}, None, None,
                          "x"),
              CheckResult("F3.edge_coverage.T0", "PASS", {"max_gap_mm": 0.1}, None, None, ""),
              CheckResult("F3.edge_coverage", "FAIL", {"max_gap_mm": 9.0}, None, None, ""),
              CheckResult("F3.printed_connectivity", "FAIL", _conn(7, 1, 0, 0, [2.6, 2.8, 3.0]),
                          None, None, ""),
              CheckResult("F3.printed_connectivity.T0", "FAIL", _conn(1, 1, 2, 3, [0.4]),
                          None, None, ""),
              CheckResult("F3.printed_connectivity.T1", "PASS", None, None, None, "")]
    warnings = cs.face_warnings(checks, fmap)
    assert [w["text"] for w in warnings] == [
        ("color 1 #451812 (filament 2): edge coverage FAIL, edges up to 4.99 mm from its "
         "printed lines (for example thin areas the slicer skips, or a part left "
         "unprinted)"),
        ("connectivity check FAIL: the whole model printed 7 parts against 1 in the model "
         "(3 of 15 layers differ, z 2.6 to 3); base #f60606 (filament 1) printed 2 holes "
         "against 3 in the model (1 of 15 layers differ, z 0.4); "
         "on the owner's plans a connectivity FAIL is where two colors' lines meet edge to "
         "edge, see research/verification/2026-11-13-color-slicing/owner-review.txt")]
    assert warnings[1]["ids"] == ["F3.printed_connectivity", "F3.printed_connectivity.T0"]
    # The silhouette's coverage is required, not a warning: it is not listed.
    assert all("F3.edge_coverage" not in w["ids"] for w in warnings)


def test_warnings_do_not_block_printable(colored, orca, tmp_path, monkeypatch):
    """Only the required checks are made PASS; the per-tool coverage and connectivity
    warnings stay as measured (UNKNOWN on the fake), and the face is PRINTABLE."""
    _all_pass(monkeypatch, ("up",))
    rec = _run(colored, tmp_path / "a", orca(), face="up")
    f = rec["faces"]["up"]
    assert f["verdict"] == "PRINTABLE", f["certification"]
    assert f["warnings"] and all(w["status"] != "PASS" for w in f["warnings"])


@pytest.mark.slicer
@pytest.mark.skipif(not (os.environ.get("TDMG_ORCASLICER_DIR")
                         and os.environ.get("TDMG_PRUSASLICER_DIR")),
                    reason="needs both slicers (TDMG_ORCASLICER_DIR, TDMG_PRUSASLICER_DIR)")
def test_the_roadie_drop_plan_is_printable_face_up(owner_colored_plan, tmp_path):
    # The printed Roadie drop plan, rebuilt from the owner selection (conftest
    # owner_colored_plan; it skips when the git-ignored owner images are absent).
    rec = cs.make_color_slice(owner_colored_plan("roadie-drop"), tmp_path / "s", face="up")
    assert list(rec["faces"]) == ["up"]
    up = rec["faces"]["up"]
    assert up["certification"] == "PRINTABLE", up["certification"]
    assert up["summary"]["changes"] == 9
    texts = [w["text"] for w in up["warnings"]]
    assert any(t.startswith("connectivity check FAIL: the whole model") for t in texts)
    assert any(t.startswith("base #f60606 (filament 1): edge coverage ")
               and "edges up to 0.28 mm" in t for t in texts)


def test_a_failed_warning_neither_blocks_nor_sets_exit_1(colored, orca, tmp_path,
                                                         monkeypatch):
    """A warning check that FAILs (here the silhouette's connectivity) is printed, but a
    PRINTABLE face is not followed by "do not print" and the exit code stays 0."""
    _all_pass(monkeypatch, ("up",))
    passing = cs.color_slice_checks

    def connectivity_fails(*a, **kw):
        checks, record = passing(*a, **kw)
        return [CheckResult(c.id, "FAIL", c.measured, c.threshold, c.rule, c.note)
                if c.id == "F3.printed_connectivity" else c for c in checks], record
    monkeypatch.setattr(cs, "color_slice_checks", connectivity_fails)
    out = tmp_path / "s"
    r = runner.invoke(app, ["slice", str(colored), "--out", str(out), "--slicer-dir",
                            str(orca()), "--face", "up"])
    assert r.exit_code == 0, r.output
    lines = r.stdout.splitlines()
    assert "face-up: PRINTABLE" in lines
    assert cs.COLOR_DO_NOT_PRINT not in lines
    assert any(line.startswith("  warning: connectivity check FAIL: the whole model")
               for line in lines)
    rec = json.loads((out / "slice.json").read_bytes())
    assert rec["faces"]["up"]["gcode"]["quarantined"] is False


def test_the_warning_texts_do_not_name_an_unmeasured_cause():
    fmap = [{"filament": 1, "role": "base", "index": 0, "hex": "#f60606"},
            {"filament": 2, "role": "inlay", "index": 1, "hex": "#451812"}]
    checks = [CheckResult("F3.edge_coverage.T1", "FAIL", {"max_gap_mm": 4.994}, None, None,
                          ""),
              CheckResult("F3.printed_connectivity", "FAIL", _conn(1, 2, 0, 0, [0.2, 0.4]),
                          None, None, ""),
              CheckResult("F3.printed_connectivity.T1", "FAIL", _conn(3, 3, 1, 1, [0.4]),
                          None, None, "")]
    texts = [w["text"] for w in cs.face_warnings(checks, fmap)]
    assert texts == [
        ("color 1 #451812 (filament 2): edge coverage FAIL, edges up to 4.99 mm from its "
         "printed lines (for example thin areas the slicer skips, or a part left "
         "unprinted)"),
        ("connectivity check FAIL: the whole model printed 1 part against 2 in the model "
         "(2 of 15 layers differ, z 0.2 to 0.4); color 1 #451812 (filament 2) printed parts "
         "and holes that do not match the model's one to one (1 of 15 layers differ, z "
         "0.4); "
         "on the owner's plans a connectivity FAIL is where two colors' lines meet edge to "
         "edge, see research/verification/2026-11-13-color-slicing/owner-review.txt")]


# --- Codex review 5 (research/reviews/2026-11-13-color-slicing), findings 3 and 4 ----------------

def test_a_glue_record_missing_its_piece_plates_is_refused(folder, tmp_path, orca):
    """Codex finding 3: both glue-piece rows deleted, the report intact."""
    def drop_pieces(r):
        r["bodies"] = [b for b in r["bodies"]
                       if not (b["route"] == "glue" and b["role"] == "pieces")]
    _edit(folder, drop_pieces)
    _refused(folder, tmp_path, orca(), "glue report has pieces for colors .* with no glue "
                                       "plate")


def test_a_glue_plate_for_a_color_without_pieces_is_refused(folder, tmp_path, orca):
    def no_pieces(r):
        report = r["glue"]["report"]
        index = next(b["index"] for b in r["bodies"]
                     if b["route"] == "glue" and b["role"] == "pieces")
        report["colors"] = [c for c in report["colors"] if c["index"] != index]
        report["pieces"] = [p for p in report["pieces"] if p["index"] != index]
    _edit(folder, no_pieces)
    _refused(folder, tmp_path, orca(), "glue report has no pieces for")


def _three_tool_warnings(text):
    from test_color_gcode import bodies, run

    from tdmg.orca_input import filament_map
    checks, _ = run(text)
    shells = bodies()
    return cs.face_warnings(list(checks.values()), filament_map(shells)), shells


def test_a_failed_connectivity_warning_keeps_its_status_and_names_no_cause():
    """Codex finding 4: the 'dot inlay' case, a mostly missing inlay."""
    import shapely
    from test_color_gcode import RING, SQUARE, B, text_of
    warnings, _ = _three_tool_warnings(
        text_of([SQUARE], [RING, 1, shapely.box(4, 9, 5, 10), 2, B]))
    conn = [w for w in warnings if w["ids"][0].startswith("F3.printed_connectivity")]
    assert len(conn) == 1
    text = conn[0]["text"]
    assert text.startswith("connectivity check FAIL: the whole model")
    assert "printed" in text and "against" in text and "in the model" in text
    assert "edge to edge" in text and "on the owner's plans" in text
    assert not text.startswith("printed colors meet edge to edge")
    assert conn[0]["status"] == ["FAIL"]
    cov = [w for w in warnings if w["ids"][0].startswith("F3.edge_coverage")]
    assert cov and cov[0]["text"].startswith("color 1 ") and "edge coverage FAIL" in \
        cov[0]["text"]


def test_an_unknown_connectivity_warning_gives_the_reason():
    """Codex finding 4: an unsupported G4 X1 leaves the checks UNKNOWN."""
    from test_color_gcode import GOOD, text_of
    text = text_of(**GOOD).replace("; CHANGE_LAYER", "G4 X1\n; CHANGE_LAYER", 1)
    warnings, _ = _three_tool_warnings(text)
    conn = [w for w in warnings if w["ids"][0].startswith("F3.printed_connectivity")]
    assert len(conn) == 1 and conn[0]["status"] == ["UNKNOWN"]
    assert conn[0]["text"].startswith("connectivity check UNKNOWN for the whole model")
    assert "not measured" in conn[0]["text"]
    assert "edge to edge" not in conn[0]["text"]


def test_two_glue_plates_for_one_color_are_refused(folder, tmp_path, orca):
    def duplicate(r):
        row = next(b for b in r["bodies"] if b["route"] == "glue" and b["role"] == "pieces")
        r["bodies"].append({**row, "name": row["name"] + "-again"})
    _edit(folder, duplicate)
    _refused(folder, tmp_path, orca(), "two glue plate rows for color")


# --- widen lines, Task 5b: F3.line_coverage on each face ----------------------------------


@pytest.fixture(scope="module")
def lined_colored(tmp_path_factory):
    """A tdmg flat --colors folder of a thin_lines widen plan with one drawn line."""
    root = tmp_path_factory.mktemp("lined")
    sel = write_sel(root / "sel", lined_disc())
    _config_plan(sel, root / "colors", b"thin_lines: widen\n", width_mm=LINED_WIDTH_MM)
    rec = make_colored_flat(sel, root / "colors", root / "out", thickness_mm=3.0)
    assert rec["lines"]["drawn"] == 1
    return root / "out"


@pytest.fixture
def lined_folder(lined_colored, tmp_path):
    out = tmp_path / "lined"
    shutil.copytree(lined_colored, out)
    return out


def test_a_lined_model_requires_line_coverage_on_each_face(lined_colored, orca, tmp_path):
    rec = _run(lined_colored, tmp_path / "s", orca())
    n = len(rec["filament_map"])
    for face in ("up", "down"):
        f = rec["faces"][face]
        ids = [c["id"] for c in f["checks"]]
        assert ids.count(LINE_COVERAGE) == 1
        assert LINE_COVERAGE in f["required_checks"]
        assert set(required_check_ids(n, lines=True)) <= set(f["required_checks"])
        # The fake's G-code has no layers: not measured, so not PRINTABLE.
        (c,) = [c for c in f["checks"] if c["id"] == LINE_COVERAGE]
        assert c["status"] == "UNKNOWN" and f["verdict"] == "NOT CERTIFIED"


def test_a_model_without_lines_has_no_line_coverage(colored, orca, tmp_path):
    rec = _run(colored, tmp_path / "s", orca())
    assert "lines" not in _record(colored)
    for f in rec["faces"].values():
        assert LINE_COVERAGE not in [c["id"] for c in f["checks"]]
        assert LINE_COVERAGE not in f["required_checks"]


def test_the_centre_lines_are_read_and_turned_for_face_down(lined_colored):
    record, _, files = cs.read_colored(lined_colored)
    shells = cs.ams_shells(record, files)
    (up,) = cs.centre_lines_of(record, shells)
    (row,) = record["lines"]["centre_lines"]
    assert (up.item, up.index, up.host, up.mirror_x) == (row["item"], row["index"],
                                                         row["host"], None)
    assert up.points_mm.tolist() == row["points_mm"] and up.edges.tolist() == row["edges"]
    (down,) = cs.turned_lines([up], shells)
    x = [float(v) for s in shells for v in s.vertices[:, 0]]
    mirror = min(x) + max(x)
    assert down.mirror_x == mirror
    assert down.points_mm[:, 0].tolist() == (mirror - up.points_mm[:, 0]).tolist()
    assert down.points_mm[:, 1].tolist() == up.points_mm[:, 1].tolist()
    # The same turn as the bodies': each turned point is where turn_over moves it.
    turned = turn_over(shells)
    tx = [float(v) for s in turned for v in s.vertices[:, 0]]
    assert (min(tx), max(tx)) == (mirror - max(x), mirror - min(x))


def _lines_edit(change):
    def edit(r):
        change(r["lines"])
    return edit


@pytest.mark.parametrize(("change", "message"), [
    (lambda b: b.pop("centre_method"), "made before F3.line_coverage"),
    (lambda b: b.update(centre_method="smoothed-ridge-graph/0"),
     "made before F3.line_coverage"),
    (lambda b: b.pop("centre_lines"), "made before F3.line_coverage"),
    (lambda b: b.update(drawn=2), "lines.drawn"),
    (lambda b: b["centre_lines"][0].update(index=99), "no AMS body"),
    (lambda b: b["centre_lines"][0].update(index=float(b["centre_lines"][0]["index"])),
     "no AMS body"),
    (lambda b: b["centre_lines"][0].update(index=b["centre_lines"][0]["index"] == 0),
     "no AMS body"),
    (lambda b: b["centre_lines"][0].update(points_mm=[]), "points_mm"),
    (lambda b: b["centre_lines"][0].update(points_mm=[[1.0, "x"]]), "points_mm"),
    (lambda b: b["centre_lines"][0].update(edges=[[0, 10 ** 6]]), "edges"),
    (lambda b: b["centre_lines"][0].update(item=True), "item"),
    (lambda b: b["centre_lines"][0].update(host=b["centre_lines"][0]["index"]), "host"),
    (lambda b: b["centre_lines"][0].pop("host"), "must hold exactly"),
    (lambda b: b["centre_lines"].append(dict(b["centre_lines"][0])), "lines.drawn"),
    (lambda b: (b["centre_lines"].append(dict(b["centre_lines"][0])), b.update(drawn=2)),
     "distinct item"),
])
def test_a_malformed_lines_block_is_refused(lined_folder, tmp_path, orca, change, message):
    _edit(lined_folder, _lines_edit(change))
    _refused(lined_folder, tmp_path, orca(), message)


def test_a_changed_centre_line_is_a_rebuild_difference(lined_colored):
    """A well-formed but changed centre line cannot be told from colored.json alone; the
    rebuild (tdmg library verify, tdmg finish) compares the whole record."""
    from tdmg.library import compare_file
    raw = (lined_colored / "colored.json").read_bytes()
    rec = json.loads(raw)
    rec["lines"]["centre_lines"][0]["points_mm"][0][0] += 0.5
    why = compare_file("colored_flat", "colored.json", raw, json.dumps(rec).encode())
    assert why is not None and "lines.centre_lines" in why, why


# --- gap lines, Task 4: F3.gap_open on each face, and no F3.line_coverage -----------------


@pytest.fixture(scope="module")
def grooved_colored(tmp_path_factory):
    """A tdmg flat --colors folder of a thin_lines gap plan with one groove in the model."""
    root = tmp_path_factory.mktemp("grooved")
    sel = write_sel(root / "sel", lined_disc())
    _config_plan(sel, root / "colors", b"thin_lines: gap\n", width_mm=LINED_WIDTH_MM)
    rec = make_colored_flat(sel, root / "colors", root / "out", thickness_mm=3.0)
    assert rec["lines"]["mode"] == "gap" and rec["lines"]["cut"] == 1
    return root / "out"


@pytest.fixture
def grooved_folder(grooved_colored, tmp_path):
    out = tmp_path / "grooved"
    shutil.copytree(grooved_colored, out)
    return out


def test_a_grooved_model_requires_gap_open_and_not_line_coverage(grooved_colored, orca,
                                                                  tmp_path):
    rec = _run(grooved_colored, tmp_path / "s", orca())
    n = len(rec["filament_map"])
    for face in ("up", "down"):
        f = rec["faces"][face]
        ids = [c["id"] for c in f["checks"]]
        assert ids.count(GAP_OPEN) == 1 and LINE_COVERAGE not in ids
        assert GAP_OPEN in f["required_checks"]
        assert LINE_COVERAGE not in f["required_checks"]
        assert set(required_check_ids(n, gaps=True)) <= set(f["required_checks"])
        (c,) = [c for c in f["checks"] if c["id"] == GAP_OPEN]
        assert c["status"] == "UNKNOWN" and f["verdict"] == "NOT CERTIFIED"


def test_the_grooves_are_read_and_turned_for_face_down(grooved_colored):
    record, _, files = cs.read_colored(grooved_colored)
    shells = cs.ams_shells(record, files)
    assert cs.centre_lines_of(record, shells) == []        # no plastic to cover
    up = cs.grooves_of(record, shells)
    (row,) = record["lines"]["centre_lines"]
    (g,) = up.lines
    assert (g.item, g.host, g.mirror_x) == (row["item"], row["host"], None)
    assert g.points_mm.tolist() == row["points_mm"] and g.edges.tolist() == row["edges"]
    assert up.width_mm == record["lines"]["width_mm"] == 0.41
    params = record["identity"]["params"]
    t, d = params["thickness_mm"], params["skin_mm"]["value"]
    assert up.skin_z == (t - d, t)
    down = cs.turned_grooves(up, shells)
    x = [float(v) for s in shells for v in s.vertices[:, 0]]
    mirror = min(x) + max(x)
    (dg,) = down.lines
    assert dg.mirror_x == mirror
    assert dg.points_mm[:, 0].tolist() == (mirror - g.points_mm[:, 0]).tolist()
    assert down.skin_z == pytest.approx((0.0, d)) and down.width_mm == up.width_mm
    # Without a gap block there are no grooves.
    assert cs.grooves_of({"lines": None} | {k: v for k, v in record.items()
                                            if k != "lines"}, shells) is None


@pytest.mark.parametrize(("change", "message"), [
    (lambda b: b.update(cut=2), "lines.cut"),
    (lambda b: b["centre_lines"][0].update(index=0), "must hold exactly"),
    (lambda b: b["centre_lines"][0].update(points_mm=[]), "points_mm"),
    (lambda b: b["centre_lines"][0].update(edges=[[0, 10 ** 6]]), "edges"),
    (lambda b: b["centre_lines"][0].update(host=-1), "host"),
    (lambda b: b.update(width_mm=0), "width_mm"),
    (lambda b: b.pop("centre_method"), "made before F3.line_coverage"),
])
def test_a_malformed_gap_block_is_refused(grooved_folder, tmp_path, orca, change, message):
    _edit(grooved_folder, _lines_edit(change))
    _refused(grooved_folder, tmp_path, orca(), message)


@pytest.mark.parametrize("skin", [None, 0.0, -0.6, 2.5, 3.0, float("nan"), "0.6", True])
def test_grooves_need_a_skin_depth_inside_the_thickness(grooved_colored, skin):
    # Quality review of gap Tasks 3-4, finding 4: a SlicerError, never a KeyError.
    record, _, files = cs.read_colored(grooved_colored)
    shells = cs.ams_shells(record, files)
    record = json.loads(json.dumps(record))
    params = record["identity"]["params"]
    if skin is None:
        del params["skin_mm"]
    else:
        params["skin_mm"]["value"] = skin
    params["thickness_mm"] = 2.5 if skin == 2.5 else params["thickness_mm"]
    with pytest.raises(SlicerError, match="skin_mm"):
        cs.grooves_of(record, shells)


@pytest.mark.slicer
@pytest.mark.skipif(not (os.environ.get("TDMG_ORCASLICER_DIR")
                         and os.environ.get("TDMG_PRUSASLICER_DIR")),
                    reason="needs both slicers (TDMG_ORCASLICER_DIR, TDMG_PRUSASLICER_DIR)")
def test_a_grooved_model_keeps_its_groove_open_with_the_real_slicer(grooved_colored,
                                                                    tmp_path):
    # Quality review of gap Tasks 3-4, finding 10: lined_disc's 0.41 mm groove, sliced by
    # the pinned OrcaSlicer on both faces (face down it is bridged over: "Bridge").
    rec = cs.make_color_slice(grooved_colored, tmp_path / "s", face="both")
    for face in ("up", "down"):
        f = rec["faces"][face]
        (c,) = [c for c in f["checks"] if c["id"] == GAP_OPEN]
        assert c["status"] == "PASS", (face, c["note"])
        assert c["measured"]["grooves"][0]["samples_measured"] > 0
        assert GAP_OPEN in f["required_checks"]


@pytest.mark.parametrize("drop", ["params", "identity"])
def test_grooves_without_the_identitys_params_are_refused(grooved_colored, drop):
    record, _, files = cs.read_colored(grooved_colored)
    shells = cs.ams_shells(record, files)
    record = json.loads(json.dumps(record))
    if drop == "params":
        del record["identity"]["params"]
    else:
        del record["identity"]
    with pytest.raises(SlicerError, match="skin_mm"):
        cs.grooves_of(record, shells)


# --- Codex review of gap lines, finding 1: grooves the record does not name -------------

def _no_lines(r):
    r.pop("lines")


def _no_grooves(r):
    r["lines"].update(cut=0, centre_lines=[])


@pytest.mark.parametrize(("change", "message"), [
    (_no_lines, "colored.json records none"),
    (_no_grooves, "colored.json records none"),
], ids=["lines removed", "grooves emptied"])
def test_grooves_in_the_bodies_need_their_record(grooved_folder, tmp_path, orca, change,
                                                 message):
    # The bodies (bound by their hashes) have grooves; a colored.json whose lines block
    # was removed or emptied would switch F3.gap_open off. Refused, nothing written.
    _edit(grooved_folder, change)
    _refused(grooved_folder, tmp_path, orca(), message)


def test_the_skin_left_open_is_measured_from_the_bodies(grooved_colored, lined_colored,
                                                        colored):
    for folder, grooved in ((grooved_colored, True), (lined_colored, False),
                            (colored, False)):
        record, _, files = cs.read_colored(folder)
        shells = cs.ams_shells(record, files)
        area, bound = cs.open_skin_area(record, shells)
        assert (area > bound) is grooved, (folder, area, bound)
    record, _, files = cs.read_colored(grooved_colored)
    area, _ = cs.open_skin_area(record, cs.ams_shells(record, files))
    assert area == pytest.approx(record["regions"]["gap"]["area_mm2"], rel=0.02)


def test_grooves_recorded_without_open_skin_are_refused(lined_folder, tmp_path, orca):
    # The reverse: a record that names grooves the bodies do not have.
    def as_gap(r):
        r["lines"]["mode"] = "gap"
        r["lines"]["cut"] = r["lines"].pop("drawn")
        for row in r["lines"]["centre_lines"]:
            row.pop("index")
            row.pop("hex")
    _edit(lined_folder, as_gap)
    _refused(lined_folder, tmp_path, orca(), "the bodies leave no skin open")


# --- Codex review of gap lines, round 2: every groove in the bodies must be recorded ----

def _two_line_disc():
    """lined_disc with a second 3 px red line (image rows 160 to 162, columns 50 to 149),
    inside the brown, apart from the first and from the garnish."""
    img = lined_disc()
    img[160:163, 50:150] = img[LINE_ROWS[0], LINE_COLS[0]]
    return img


@pytest.fixture(scope="module")
def two_grooves(tmp_path_factory):
    root = tmp_path_factory.mktemp("two-grooves")
    sel = write_sel(root / "sel", _two_line_disc())
    # outline_color none: with two lines, red is thin enough to be the outline family.
    _config_plan(sel, root / "colors", b"thin_lines: gap\noutline_color: none\n",
                 width_mm=LINED_WIDTH_MM)
    rec = make_colored_flat(sel, root / "colors", root / "out", thickness_mm=3.0)
    assert rec["lines"]["cut"] == 2
    return root / "out"


def test_a_groove_left_out_of_the_record_is_refused(two_grooves, tmp_path, orca):
    # Codex round 2: one centre_lines entry deleted and cut set to match. The bodies still
    # have both grooves; the one no recorded centre line reaches is refused.
    folder = tmp_path / "f"
    shutil.copytree(two_grooves, folder)

    def drop_one(r):
        r["lines"]["centre_lines"].pop(1)
        r["lines"]["cut"] = 1
    _edit(folder, drop_one)
    _refused(folder, tmp_path, orca(), "no recorded groove's centre line reaches")


def test_both_grooves_recorded_are_accepted(two_grooves):
    record, _, files = cs.read_colored(two_grooves)
    shells = cs.ams_shells(record, files)
    cs.check_grooves_recorded(record, shells, cs.grooves_of(record, shells))


def test_a_groove_clipped_at_the_outline_is_accepted(tmp_path):
    # A groove that runs past the mask's edge (clipped to S) is accounted for by its own
    # centre line's reach, so a correct build is not refused.
    from test_colored_flat import _edge_line_disc
    sel = write_sel(tmp_path / "sel", _edge_line_disc())
    _config_plan(sel, tmp_path / "colors", b"thin_lines: gap\n", width_mm=LINED_WIDTH_MM)
    make_colored_flat(sel, tmp_path / "colors", tmp_path / "out", thickness_mm=3.0)
    record, _, files = cs.read_colored(tmp_path / "out")
    shells = cs.ams_shells(record, files)
    cs.check_grooves_recorded(record, shells, cs.grooves_of(record, shells))


# --- hanging hole (docs/plans/2026-12-01-traced-outline-and-hole.md, Task 11) ---------------

HOLE_CHECKS = {"F2.hole_diameter", "F3.hole_wall"}


@pytest.fixture(scope="module")
def holed_colored(tmp_path_factory):
    """A tdmg flat --colors folder of the roadie-like test plan with a 5 mm hanging hole."""
    root = tmp_path_factory.mktemp("holed")
    sel = write_sel(root / "sel")
    assert write_plan(sel, root / "colors")["ready"] is True
    rec = make_colored_flat(sel, root / "colors", root / "out", thickness_mm=3.0,
                            hole_mm=5.0)
    assert "hole" in rec and HOLE_CHECKS <= set(rec["required_checks"])
    return root / "out"


@pytest.fixture
def holed_folder(holed_colored, tmp_path):
    out = tmp_path / "holed"
    shutil.copytree(holed_colored, out)
    return out


def test_a_holed_record_is_sliced_and_each_face_requires_the_hole_checks(holed_colored,
                                                                        orca, tmp_path):
    rec = _run(holed_colored, tmp_path / "s", orca())
    for face in ("up", "down"):
        f = rec["faces"][face]
        assert HOLE_CHECKS <= set(f["required_checks"])
        by = {c["id"]: c["status"] for c in f["checks"]}
        assert by["F2.hole_diameter"] == by["F3.hole_wall"] == "PASS"


def test_a_record_without_a_hole_requires_no_hole_check(colored, orca, tmp_path):
    rec = _run(colored, tmp_path / "s", orca(), face="up")
    assert not HOLE_CHECKS & set(rec["faces"]["up"]["required_checks"])


def test_a_hole_block_deleted_with_the_hole_checks_still_required_is_refused(
        holed_folder, tmp_path, orca):
    _edit(holed_folder, lambda r: r.pop("hole"))
    _refused(holed_folder, tmp_path, orca(), "required_checks")


def test_a_hole_block_added_without_the_hole_checks_required_is_refused(
        folder, holed_colored, tmp_path, orca):
    hole = _record(holed_colored)["hole"]
    _edit(folder, lambda r: r.update(hole=hole))
    _refused(folder, tmp_path, orca(), "required_checks")


@pytest.mark.parametrize(("change", "message"), [
    (lambda h: h.update(diameter_mm=6.0), "not identity.params.hole's"),
    (lambda h: h.update(segments=16), "not identity.params.hole's"),
    (lambda h: h.pop("clearance_mm"), "does not have the keys"),
    (lambda h: h.update(extra=1), "does not have the keys"),
    (lambda h: h.update(centre_mm="top"), "has invalid: centre_mm"),
    (lambda h: h.update(diameter_mm=True), "has invalid: diameter_mm"),
    (lambda h: h.update(clearance_mm=None), "has invalid: clearance_mm"),
    (lambda h: h.update(method="other/1"), "has invalid: method"),
    (lambda h: h["rules"].pop("fdm.wall.min_thickness"), "has invalid: rules"),
])
def test_a_malformed_hole_block_is_refused(holed_folder, tmp_path, orca, change, message):
    _edit(holed_folder, lambda r: change(r["hole"]))
    _refused(holed_folder, tmp_path, orca(), message)


def _ams_check(r, cid):
    return next(c for c in r["assembly"]["ams"] if c["id"] == cid)


def _shift(key, i, by):
    def change(r):
        r["hole"][key][i] += by
    return change


# Codex review 2026-12-01, research/reviews/2026-12-01-traced-outline-and-hole/, finding 1: a hole
# block that contradicts its identity, its transform, its own placement or the hole checks
# is refused (tdmg.color_slicing._check_hole).
# Each change breaks the invariant its message names (and may break later ones too).
@pytest.mark.parametrize(("change", "message"), [
    (lambda r: r["hole"]["rules"].update({"fdm.wall.min_thickness": 10.0}),
     "rules are not identity.params.hole's"),
    (lambda r: r["hole"]["rules"].update({"fdm.hole.min_diameter": 3.0}),
     "rules are not identity.params.hole's"),
    (_shift("centre_mm", 0, 1e-6), "not on the vertical through the balance point"),
    (lambda r: r["hole"].update(centre_mm=[r["hole"]["balance_point_mm"][0],
                                           r["hole"]["balance_point_mm"][1]]),
     "not above the balance point"),
    (lambda r: r["hole"].update(apothem_mm=0.01), "below diameter_mm / 2"),
    (lambda r: r["hole"].update(apothem_mm=r["hole"]["apothem_mm"] + 1e-6),
     r"apothem_mm .* is not diameter_mm / 2 \+ snap"),
    (lambda r: r["hole"].update(circumradius_mm=r["hole"]["circumradius_mm"] + 1e-6),
     r"circumradius_mm .* is not apothem_mm / cos"),
    (lambda r: r["hole"].update(needed_mm=r["hole"]["needed_mm"] + 1e-6),
     r"needed_mm .* is not circumradius_mm \+ wall \+ 2 snap"),
    (lambda r: r["hole"].update(clearance_mm=0.9), "below wall \\+ 2 snap"),
    (lambda r: r["hole"].update(clearance_mm=100.0), "above needed_mm - apothem_mm"),
    (_shift("centre_px", 1, 1e-3), "centre_px is not centre_mm through the record's"),
    (_shift("centre_px", 0, 1e-3), "centre_px is not centre_mm through the record's"),
    (_shift("balance_point_px", 0, 1e-3), "balance_point_px is not balance_point_mm"),
    (lambda r: r["transform"].update(y1_px=r["transform"]["y1_px"] + 1),
     "centre_px is not centre_mm through the record's"),
    (lambda r: r.pop("transform"), "no valid transform"),
    (lambda r: _ams_check(r, "F2.hole_diameter").update(threshold=1.0),
     "rule fdm.hole.min_diameter is not the rule and threshold of the one F2.hole_diameter"),
    (lambda r: _ams_check(r, "F3.hole_wall").update(threshold=0.5),
     "rule fdm.wall.min_thickness is not the rule and threshold of the one F3.hole_wall"),
    (lambda r: _ams_check(r, "F3.hole_wall").update(rule="fdm.hole.min_diameter"),
     "the one F3.hole_wall"),
    (lambda r: r["assembly"]["ams"].remove(_ams_check(r, "F2.hole_diameter")),
     "the one F2.hole_diameter"),
    (lambda r: r["assembly"]["ams"].append(_ams_check(r, "F3.hole_wall")),
     "the one F3.hole_wall"),
])
def test_a_contradictory_hole_block_is_refused(holed_folder, tmp_path, orca, change,
                                               message):
    _edit(holed_folder, change)
    _refused(holed_folder, tmp_path, orca(), message)


def test_codex_s_hole_edits_together_are_refused(holed_folder):
    # The review's reproduction: wall 10.0 against the identity's 0.9, the centre off the
    # vertical, apothem 0.01, clearance 100.0, all in one block.
    def change(r):
        r["hole"]["rules"]["fdm.wall.min_thickness"] = 10.0
        r["hole"].update(centre_mm=[999, -100], apothem_mm=0.01, clearance_mm=100.0)
    _edit(holed_folder, change)
    with pytest.raises(SlicerError, match="is inconsistent: the hole block"):
        cs.read_colored(holed_folder)


def test_identity_hole_rules_that_are_not_the_rule_ids_are_refused(holed_folder):
    # identity.params.hole's wall_mm names another rule; colorflat_id is recomputed so
    # only the hole check can refuse it.
    from tdmg.colored_flat import colorflat_id

    def change(r):
        r["identity"]["params"]["hole"]["wall_mm"]["rule"] = "fdm.hole.min_diameter"
        r["colorflat_id"] = colorflat_id(r["identity"])
    _edit(holed_folder, change)
    with pytest.raises(SlicerError, match="rules are not identity.params.hole's"):
        cs.read_colored(holed_folder)


def test_the_built_hole_block_is_accepted(holed_colored):
    record, _, _ = cs.read_colored(holed_colored)
    assert "hole" in record


def _with_id(r, change):
    """change the identity and recompute colorflat_id, so only the hole check can refuse."""
    from tdmg.colored_flat import colorflat_id
    change(r["identity"])
    r["colorflat_id"] = colorflat_id(r["identity"])


# The rim (tdmg.hole_rim; docs/plans/2026-12-01-hanging-hole-design.md, "Addendum
# 2026-12-02: the colors at the hole's edge"): its form and its agreement with the record.
def _rim_id(change):
    return lambda r: _with_id(r, lambda i: change(i["params"]["hole"]["rim"]))


def _rim_px(key, factor):
    """Scale one of the rim's pixel widths and recompute reach_px and halo_px from it, so
    only the binding to the plan's scale can refuse it (Codex's review, Medium 2)."""
    from tdmg.color_trace import EDGE_SLACK

    def change(r):
        rim, s = r["hole"]["rim"], r["identity"]["params"]["hole"]["rim"]["supersample"]
        rim[key] *= factor
        rim["reach_px"] = max(rim["opening_px"], rim["edge_width_px"] or 0.0) * s + EDGE_SLACK
        rim["halo_px"] = rim["reach_px"] + rim["halo_opening_px"] * s + EDGE_SLACK
    return change


@pytest.mark.parametrize(("change", "message"), [
    (lambda r: r["hole"].pop("rim"), "does not have the keys"),
    (lambda r: r["hole"]["rim"].update(method="hole-rim/0"), "has invalid: rim"),
    (lambda r: r["hole"]["rim"].pop("cleaned_px"), "has invalid: rim"),
    (lambda r: r["hole"]["rim"].update(cleaned_px=-1), "has invalid: rim"),
    (lambda r: r["hole"]["rim"].update(halo_cleaned_px=1.5), "has invalid: rim"),
    (lambda r: r["hole"]["rim"].update(checked=False), "has invalid: rim"),
    (lambda r: r["hole"]["rim"].pop("checked"), "has invalid: rim"),
    (lambda r: r["hole"]["rim"].update(widened_px=True), "has invalid: rim"),
    (lambda r: r["hole"]["rim"].update(opening_px=0.0), "has invalid: rim"),
    (lambda r: r["hole"]["rim"].update(reach_px=float("nan")), "has invalid: rim"),
    (lambda r: r["hole"]["rim"].update(opening_mm="wide"), "has invalid: rim"),
    (lambda r: r["hole"]["rim"].update(edge_width_px=3.0),
     "edge_width_px is set exactly when the record has a trace block"),
    (lambda r: r["hole"]["rim"].update(widened_px=5),
     "widened_px must be 0 without a line to widen"),
    (lambda r: r["hole"]["rim"].update(reach_px=r["hole"]["rim"]["reach_px"] + 1e-3),
     "rim reach_px [0-9.]+ is not"),
    (lambda r: r["hole"]["rim"].update(halo_px=r["hole"]["rim"]["halo_px"] + 1e-3),
     "rim halo_px [0-9.]+ is not"),
    (lambda r: r["hole"]["rim"].update(opening_mm=0.4),
     "rim opening_mm is not identity.params.hole.rim.opening_mm"),
    # Codex Medium 2, first reproduction: opening_px doubled, reach_px recomputed.
    (_rim_px("opening_px", 2.0), "rim opening_px .* is not opening_mm / mm_per_px"),
    (_rim_px("halo_opening_px", 2.0),
     "rim halo_opening_px .* is not halo_opening_mm / mm_per_px"),
    (_rim_id(lambda i: i.update(method="hole-rim/0")),
     "rim method is not identity.params.hole.rim's"),
    (_rim_id(lambda i: i.update(mm_per_px=i["mm_per_px"] * 2)),
     "rim opening_px .* is not opening_mm / mm_per_px"),
    (_rim_id(lambda i: i.update(supersample=8)),
     "identity.params.hole.rim's supersample is not identity.params.supersample"),
    (_rim_id(lambda i: i["opening_mm"].update(value=0.4)),
     "rim.opening_mm's value is not the larger of its rules"),
    (_rim_id(lambda i: i["opening_mm"]["rules"].update({"flat.sliver.opening_width": 0.3})),
     "flat.sliver.opening_width is not identity.params.opening_mm's value"),
    (_rim_id(lambda i: i["halo_opening_mm"].update(value=0.3)),
     "flat.sliver.opening_width is not identity.params.opening_mm's value"),
    (_rim_id(lambda i: i.pop("halo_opening_mm")), "identity.params.hole.rim is not"),
    (lambda r: _with_id(r, lambda i: i["params"]["hole"].update(rim="hole-rim/1")),
     "identity.params.hole.rim is not"),
])
def test_a_bad_rim_is_refused(holed_folder, change, message):
    _edit(holed_folder, change)
    with pytest.raises(SlicerError, match=message):
        cs.read_colored(holed_folder)


def test_the_built_rim_is_recorded(holed_colored):
    from tdmg.color_trace import EDGE_SLACK
    record, _, _ = cs.read_colored(holed_colored)
    rim = record["hole"]["rim"]
    params = record["identity"]["params"]
    bound = params["hole"]["rim"]
    assert rim["method"] == bound["method"] == "hole-rim/1"
    assert bound["supersample"] == params["supersample"]
    assert rim["edge_width_px"] is None and rim["widened_px"] == 0   # no traced line
    assert rim["opening_px"] == rim["opening_mm"] / bound["mm_per_px"]
    assert rim["reach_px"] == rim["opening_px"] * params["supersample"] + EDGE_SLACK
    assert rim["opening_mm"] == bound["opening_mm"]["value"] == 0.55
    assert type(rim["cleaned_px"]) is int and rim["cleaned_px"] >= 0


@pytest.fixture(scope="module")
def traced_holed(tmp_path_factory):
    """A trace plan (tests/test_colors.py's soft cartoon) built with a 2 mm hole."""
    from test_colored_flat import A1, NO_FLAGS, RULES
    from test_colors import TRACE_CONFIG, soft_cartoon

    from tdmg.colors import make_colors
    from tdmg.selection import SelectionSpec
    root = tmp_path_factory.mktemp("traced-holed")
    sel = write_sel(root / "sel", soft_cartoon(pupil=False),
                    SelectionSpec(keep_at=((30, 70),)))
    cfg = root / "c.yaml"
    cfg.write_bytes(TRACE_CONFIG)
    make_colors(sel, root / "colors", width_mm=11.0, flags=dict(NO_FLAGS),
                config_path=cfg, rules=RULES, printer=A1)
    rec = make_colored_flat(sel, root / "colors", root / "out", thickness_mm=3.0,
                            hole_mm=2.0)
    assert rec["hole"]["rim"]["edge_width_px"] is not None
    return root / "out"


def test_a_traced_rim_is_accepted(traced_holed):
    record, _, _ = cs.read_colored(traced_holed)
    bound = record["identity"]["params"]["hole"]["rim"]
    assert record["hole"]["rim"]["edge_width_px"] == (record["trace"]["edge_width_mm"]
                                                      / bound["mm_per_px"])


@pytest.mark.parametrize(("change", "message"), [
    # Codex Medium 2, second reproduction: edge_width_px 0.001, reach recomputed.
    (_rim_px("edge_width_px", 0.001 / 14.0),
     "rim edge_width_px .* is not the trace block's edge_width_mm / mm_per_px"),
    (lambda r: r["trace"].update(edge_width_mm=0.5),
     "the trace block's edge_width_mm is not identity.params.hole.rim's"),
])
def test_a_traced_rim_that_contradicts_its_trace_is_refused(traced_holed, tmp_path, change,
                                                            message):
    folder = tmp_path / "f"
    shutil.copytree(traced_holed, folder)
    _edit(folder, change)
    with pytest.raises(SlicerError, match=message):
        cs.read_colored(folder)



# Codex review 2026-12-01 (round 2), research/reviews/2026-12-01-traced-outline-and-hole/,
# finding 1: each hole check's status must be the one its measurement, threshold and the
# identity's thickness give (tdmg.colored_flat.hole_check_status).
NOT_IN_MODEL = "the hole is not in the model"


@pytest.fixture(scope="module")
def holed_thin(tmp_path_factory):
    """The holed test plan at 1.5 mm, below fdm.hole.min_diameter's 2 mm depth: its
    F2.hole_diameter is UNKNOWN."""
    root = tmp_path_factory.mktemp("holed-thin")
    sel = write_sel(root / "sel")
    assert write_plan(sel, root / "colors")["ready"] is True
    rec = make_colored_flat(sel, root / "colors", root / "out", thickness_mm=1.5,
                            hole_mm=5.0)
    assert _ams_check(rec, "F2.hole_diameter")["status"] == "UNKNOWN"
    return root / "out"


def _set(cid, **values):
    def change(r):
        _ams_check(r, cid).update(values)
    return change


def _both_missing(status="FAIL", note=NOT_IN_MODEL):
    def change(r):
        for cid in ("F2.hole_diameter", "F3.hole_wall"):
            _ams_check(r, cid).update(measured=None, status=status, note=note)
    return change


def test_a_thin_holed_build_is_accepted(holed_thin):
    record, _, _ = cs.read_colored(holed_thin)
    assert _ams_check(record, "F2.hole_diameter")["status"] == "UNKNOWN"


@pytest.mark.parametrize("status", ["PASS", "FAIL"])
def test_an_unknown_hole_diameter_made_known_is_refused(holed_thin, tmp_path, status):
    folder = tmp_path / "thin"
    shutil.copytree(holed_thin, folder)
    _edit(folder, _set("F2.hole_diameter", status=status))
    with pytest.raises(SlicerError, match="F2.hole_diameter has status"):
        cs.read_colored(folder)


@pytest.mark.parametrize(("change", "message"), [
    (_set("F3.hole_wall", measured=0.1), "F3.hole_wall has status 'PASS'"),
    (_set("F3.hole_wall", status="FAIL"), "F3.hole_wall has status 'FAIL'"),
    (_set("F3.hole_wall", status="UNKNOWN"), "F3.hole_wall has status 'UNKNOWN'"),
    (_set("F2.hole_diameter", status="UNKNOWN"), "F2.hole_diameter has status 'UNKNOWN'"),
    (_set("F2.hole_diameter", status="FAIL"), "F2.hole_diameter has status 'FAIL'"),
    (_set("F2.hole_diameter", measured=1.0), "F2.hole_diameter has status 'PASS'"),
    (_set("F2.hole_diameter", measured="5"), "F2.hole_diameter's measured"),
    (_set("F2.hole_diameter", measured=True), "F2.hole_diameter's measured"),
    (_set("F3.hole_wall", measured=float("inf")), "F3.hole_wall's measured"),
    (_set("F3.hole_wall", measured=None), "F3.hole_wall has status 'PASS'"),
    (_set("F3.hole_wall", measured=None, status="FAIL"), "F3.hole_wall's note"),
    (_set("F3.hole_wall", measured=None, status="FAIL", note=NOT_IN_MODEL),
     "one hole check finds the hole and the other does not"),
    (_both_missing(status="PASS"), "has status 'PASS'"),
    (_both_missing(note="gone"), "note"),
    (_set("F2.hole_diameter", note=NOT_IN_MODEL), "F2.hole_diameter's note"),
])
def test_a_hole_check_status_that_contradicts_its_evidence_is_refused(
        holed_folder, change, message):
    _edit(holed_folder, change)
    with pytest.raises(SlicerError, match=message):
        cs.read_colored(holed_folder)


# Codex review 2026-12-01, round 3, research/reviews/2026-12-01-traced-outline-and-hole/,
# finding 1: a record's hole check statuses are judged by the depth conditions recorded in
# identity.params.hole.min_diameter_mm, not by today's rule.


@pytest.fixture(scope="module")
def holed_2mm(tmp_path_factory):
    root = tmp_path_factory.mktemp("holed-2mm")
    sel = write_sel(root / "sel")
    assert write_plan(sel, root / "colors")["ready"] is True
    rec = make_colored_flat(sel, root / "colors", root / "out", thickness_mm=2.0,
                            hole_mm=5.0)
    assert _ams_check(rec, "F2.hole_diameter")["status"] == "PASS"
    return root / "out"


def test_an_old_record_is_judged_by_its_recorded_depths(holed_2mm, monkeypatch):
    # Codex's reproduction: the loaded rule's minimum depth changed to 3 mm in memory; the
    # untouched 2 mm record (PASS under its recorded 2-6 mm) is still accepted.
    from tdmg.rules import load_rules
    real = load_rules()
    rule = real["fdm.hole.min_diameter"]
    changed = {**real, rule.id: rule.model_copy(update={"conditions": {
        **rule.conditions, "hole_depth_min_mm": 3}})}
    monkeypatch.setattr(cs, "load_rules", lambda *a, **k: changed)
    import tdmg.colored_flat
    monkeypatch.setattr(tdmg.colored_flat, "load_rules", lambda *a, **k: changed,
                        raising=False)
    record, _, _ = cs.read_colored(holed_2mm)
    assert _ams_check(record, "F2.hole_diameter")["status"] == "PASS"


def _conditions(**values):
    from tdmg.colored_flat import colorflat_id

    def change(r):
        entry = r["identity"]["params"]["hole"]["min_diameter_mm"]
        if values.get("drop"):
            entry.pop("conditions")
        else:
            entry["conditions"].update(values)
        r["colorflat_id"] = colorflat_id(r["identity"])
    return change


@pytest.mark.parametrize(("change", "message"), [
    # The recorded bounds now exclude 3 mm, so the recorded PASS contradicts them.
    (_conditions(hole_depth_min_mm=4.0), "F2.hole_diameter has status 'PASS'"),
    (_conditions(hole_depth_max_mm=2.5), "F2.hole_diameter has status 'PASS'"),
    (_conditions(hole_depth_min_mm=7.0), "min_diameter_mm"),       # min above max
    (_conditions(hole_depth_min_mm="2"), "min_diameter_mm"),
    (_conditions(hole_depth_min_mm=True), "min_diameter_mm"),
    (_conditions(extra=1.0), "min_diameter_mm"),
    (_conditions(drop=True), "min_diameter_mm"),
])
def test_tampered_recorded_depths_are_refused(holed_folder, change, message):
    _edit(holed_folder, change)
    with pytest.raises(SlicerError, match=message):
        cs.read_colored(holed_folder)


def test_both_hole_checks_failed_as_not_in_the_model_are_accepted(holed_folder):
    # Consistent with themselves (the verdict then is not PRINTABLE).
    _edit(holed_folder, _both_missing())
    cs.read_colored(holed_folder)


def test_a_hole_block_that_is_not_a_dict_is_refused(holed_folder, tmp_path, orca):
    _edit(holed_folder, lambda r: r.update(hole="5 mm"))
    _refused(holed_folder, tmp_path, orca(), "does not have the keys")


def test_a_hole_block_and_its_checks_deleted_from_a_holed_record_is_refused(
        holed_folder, tmp_path, orca):
    # The identity (hashed into colorflat_id) still has params.hole.
    def change(r):
        r.pop("hole")
        r["required_checks"] = sorted(set(r["required_checks"]) - HOLE_CHECKS)
    _edit(holed_folder, change)
    _refused(holed_folder, tmp_path, orca(), "identity.params.hole")


@pytest.mark.slicer
@pytest.mark.skipif(not (os.environ.get("TDMG_ORCASLICER_DIR")
                         and os.environ.get("TDMG_PRUSASLICER_DIR")),
                    reason="needs both slicers (TDMG_ORCASLICER_DIR, TDMG_PRUSASLICER_DIR)")
def test_a_holed_model_slices_face_up_with_the_real_slicer(holed_colored, tmp_path):
    rec = cs.make_color_slice(holed_colored, tmp_path / "s", face="up")
    f = rec["faces"]["up"]
    by = {c["id"]: c for c in f["checks"]}
    assert by["F2.hole_diameter"]["status"] == by["F3.hole_wall"]["status"] == "PASS"
    assert HOLE_CHECKS <= set(f["required_checks"])
    # The plan (Task 11) asked for the silhouette's F3.printed_connectivity to PASS. On a
    # multicolor plan it is a warning that can FAIL where neighbouring bodies' beads meet
    # edge to edge (tdmg.color_gcode; test_the_test_plan_slices_with_the_real_slicers
    # expects that warning on this plan without a hole). So this test judges the hole as
    # follows, and allows the silhouette to differ only on the colored skin's layers:
    # - each tool's F3.printed_connectivity PASSes: each body's printed footprint matches
    #   its own sections' parts and holes, the hole included, on every layer;
    # - on every silhouette layer below the skin floor, where only the base prints, parts
    #   and holes match one to one and the hole is among them.
    tools = [c for c in by if c.startswith("F3.printed_connectivity.T")]
    assert len(tools) == len(rec["filament_map"])
    for cid in tools:
        assert by[cid]["status"] == "PASS", (cid, by[cid]["note"])
    record = json.loads((holed_colored / "colored.json").read_bytes())
    params = record["identity"]["params"]
    floor = params["thickness_mm"] - params["skin_mm"]["value"]
    below = [m for m in f["color"]["silhouette"]["layers"] if m["z"] <= floor + 1e-9]
    assert below
    for m in below:
        assert m["unmatched"] == 0 and m["parts"][0] == m["parts"][1], m
        assert m["holes"][0] == m["holes"][1] >= 1, m
    conn = by["F3.printed_connectivity"]
    if conn["status"] != "PASS":
        assert min(conn["measured"]["mismatched_z"]) > floor, conn["note"]
