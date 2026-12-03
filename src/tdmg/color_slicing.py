"""tdmg slice for a tdmg flat --colors folder (docs/plans/2026-11-13-color-slicing.md,
Decisions 2 to 7 as amended, and Task 6).

make_color_slice slices the AMS version face up and face down by default ("auto": face
down is preferred when it is PRINTABLE, choose_face), or one face, or both without a
choice, with the
pinned OrcaSlicer, each color on its own filament, slices each glue plate as an R1 part,
runs F6.portability
on the portable model.3mf with the pinned PrusaSlicer, and writes slice.json (schema
tdmg.colorslice/1) last. It prints nothing.

1. Refused, with nothing written (SlicerError, as tdmg.slicing refuses): colored.json
   missing or unreadable, not schema tdmg.colorflat/1, not algorithm colorflat-3, its
   colorflat_id not the hash of its identity, its required_checks not the set
   tdmg.colored_flat.colored_required_checks gives for its glue section and hanging hole
   (the hole block), a hole block without identity.params.hole or the reverse, a hole
   block that contradicts its identity, its transform, its own placement or the hole
   checks' thresholds (_check_hole; Codex review 2026-12-01,
   research/reviews/2026-12-01-traced-outline-and-hole/, finding 1), a body row or a check that is
   not valid;
   any output it lists missing (FileNotFoundError: "missing"), or with a SHA-256 that is not
   the record's (the STLs, model.3mf, palette.json, top.png and parts.png); a palette.json
   that does not describe the record's AMS shells; a lines block (thin_lines widen) made
   before F3.line_coverage or malformed (centre_lines_of); a gap block (thin_lines gap,
   mode "gap") without this version's centre lines or malformed (grooves_of); grooves
   that disagree with the bodies: bodies that leave the top skin open with no groove
   recorded, or grooves recorded on bodies that leave none open (check_grooves_recorded,
   open_skin_area; Codex review of gap lines, finding 1); shells
   rebuilt from the AMS STLs
   that do not PASS export_3mf_check against model.3mf; and everything tdmg.slicing refuses
   (output folder, slicers, profiles, timeout).
2. The colored record's own checks are not a refusal: as tdmg.slicing.make_slice does
   with flat.json's checks, they are carried into each verdict (minus the F6.slicer
   placeholder; F3.thin_regions stays as information) and a FAIL among the required ones
   quarantines the G-code. Each face carries the AMS route's checks (every AMS body's and
   the AMS assembly's); each glue plate carries its own body's and the glue assembly's.
3. The shells: each AMS STL parsed back and merged exactly (tdmg.checks.merge_exact), as
   tdmg.colored_flat's gate reads it, in the record's model_3mf.shells order (the base
   first, then the inlays by palette index). Face down is tdmg.orca_input.turn_over.
4. Per face: orca-input.3mf (tdmg.orca_input.write_orca_input; a slicer input, not a
   deliverable) gated by F2.orca_input_matches_bodies; the filament profiles, each the
   pinned filament.json with only filament_colour set to its color (plan Decision 2,
   amended after Task 2), in filament_map order; the pinned OrcaSlicer with the measured
   argument form of tdmg.slicer.slicer_args, the filaments joined by ";" as Task 2 ran it
   (without its --debug 3, as R1); R1's F6 checks (F6.slicer_exit, F6.gcode_present,
   F6.layer_count with the layer count from the bodies' z extent as stored, and
   F6.single_object), with F6.layer_count cross-checked against the G-code's own layers;
   and tdmg.color_gcode.color_slice_checks.
5. Each glue-*.stl: tdmg.slicing.slice_stl, R1's run and checks, with R1's required set
   minus F2.target_width (controller decision, 2026-11-13: a plate of pieces has no
   target width; the record says so under not_applicable). F4.body_count is computed here
   (glue_body_count_check): the STL's bodies must equal the plate's pieces in the glue
   report (1 for the glue base); a report whose per-color counts and piece list disagree
   is refused.
6. F6.portability (Decision 6): PrusaSlicer --info on model.3mf must read one manifold
   object, unrepaired, with the AMS bodies' parts (connected pieces) and triangles, and
   their overall size within R1's size tolerance; --export-gcode must slice it (one
   extruder) to the allowed layers, as R1 judges its G-code. The volume is information
   (VOLUME_NOTE; controller decision, 2026-11-13): PrusaSlicer's volume, the palette sum
   and the difference are recorded in measured, and do not decide the status.
7. Verdicts: per face, PRINTABLE only if every required check passes: the inherited ones
   (the record's required_checks minus the glue-only ones, F6.slicer and
   F3.thin_regions; with a hanging hole, F2.hole_diameter and F3.hole_wall among them),
   F2.orca_input_matches_bodies, color_gcode.required_check_ids (with
   F3.line_coverage when colored.json records drawn lines: centre_lines_of, turned for
   face down by turned_lines; and F3.gap_open when it records grooves: grooves_of, turned
   by turned_grooves, whose lines F3.line_coverage never measures), R1's four slicer F6
   checks and F6.portability. Per glue
   plate, GLUE_REQUIRED_CHECKS and the record's required glue-only checks (F4.glue_fit,
   F4.glue_partition). The glue route
   is printable only when every glue plate is PRINTABLE (glue_route). A FAIL
   quarantines that face's or plate's G-code (.failed); PrusaSlicer's G-code is quarantined when
   F6.portability or an inherited AMS check FAILs.

colorslice_id is the SHA-256 of the canonical JSON of: the algorithm (COLORSLICE_ALGORITHM);
the colorflat_id (lineage) and the colored.json hash (which pins the inherited checks and,
through its output hashes, every STL, model.3mf and palette.json); each face's
orca-input.3mf hash; the pinned slicer and profiles as tdmg.slicing names them; the
derived filament profiles' hashes; the command template; the F3 inputs (tolerance rule
value, elefant_foot_compensation); the face option and the faces; PrusaSlicer's identity,
settings and command
templates (None without it); and each glue plate's slice_id. The timeouts, the environment
and the platform are recorded beside it, not in it.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import platform
import tempfile
from dataclasses import replace
from pathlib import Path

import numpy as np
import shapely
import trimesh

from tdmg import __version__
from tdmg import slicing as _slicing  # its slicer_command and prusa_command, by module
from tdmg.checks import CheckResult, merge_exact
from tdmg.color_checks import (
    ColorCheckError,
    export_3mf_check,
    mesh_section,
    orca_input_check,
)
from tdmg.color_gcode import (
    COLOR_CHANGES,
    COLOR_TIME,
    COLOR_WASTE,
    CentreLine,
    GrooveLine,
    Grooves,
    color_slice_checks,
    f3_warning_ids,
    per_tool_id,
    required_check_ids,
)
from tdmg.color_geometry import snap_move_mm, vertex_dist
from tdmg.color_trace import EDGE_SLACK
from tdmg.colored_flat import (
    ALGORITHM as COLORFLAT_ALGORITHM,
)
from tdmg.colored_flat import (
    CENTRE_LINES_METHOD,
    GLUE_ONLY_CHECKS,
    HOLE_DEPTH_KEYS,
    HOLE_DIAMETER_CHECK,
    HOLE_NOT_IN_MODEL,
    HOLE_WALL_CHECK,
    MODEL_3MF,
    PALETTE_NAME,
    colored_required_checks,
    colorflat_id,
    hole_check_status,
)
from tdmg.colored_flat import RECORD_NAME as COLORED_RECORD
from tdmg.colored_flat import RECORD_SCHEMA as COLORFLAT_SCHEMA
from tdmg.flat import QUAD_SEGS, STL_COORD_RTOL
from tdmg.flat import _body_count as body_count
from tdmg.hanging_hole import HOLE_METHOD, HOLE_RULE
from tdmg.hanging_hole import WALL_RULE as HOLE_WALL_RULE
from tdmg.hole_rim import RIM_METHOD
from tdmg.orca_input import ENCODING as ORCA_ENCODING
from tdmg.orca_input import ORCA_INPUT_NAME, filament_map, turn_over, write_orca_input
from tdmg.portability import (
    PRUSA_FAILED_GCODE_NAME,
    PRUSA_GCODE_NAME,
    PRUSA_GCODE_NOTE,
    Expected,
    command_templates,
    not_configured_check,
    portability_check,
    prusa_gcode_hashes,
    run_portability,
    size_tolerance_mm,
)
from tdmg.printed import CONNECTIVITY, COVERAGE
from tdmg.records import (
    RecordError,
    canonical_json,
    check_output_dir,
    environment,
)
from tdmg.rules import load_rules
from tdmg.slicer import (
    GCODE_NAME,
    STATS_NAME,
    SlicerError,
    SlicerRun,
    expected_layer_counts,
    f6_checks,
    gcode_hashes,
    output_tail,
    run_process,
)
from tdmg.slicing import (
    COMMAND_TEMPLATE,
    FAILED_GCODE_NAME,
    LOG_NAME,
    SLICE_ALGORITHM_VERSION,
    SLICE_REQUIRED_CHECKS,
    STATUSES,
    THIN_REGIONS,
    Context,
    _cross_check_layers,
    _exit_code,
    _is_hex64,
    _thin_regions_note,
    _timeout,
    certification,
    prepare,
    slice_stl,
    store,
)
from tdmg.threemf import Shell

COLOR_RECORD_SCHEMA = "tdmg.colorslice/1"
# The version of what colorslice_id names, bumped whenever the verdict for the same request
# can change. colorslice-1 (2026-11-13): plan docs/plans/2026-11-13-color-slicing.md, Task 6.
# colorslice-2 (2026-11-16): F3.edge_coverage of the silhouette and of each tool settles a
# layer left within its sampling bound by refining the edge samples (slice-6;
# docs/plans/2026-11-16-face-down-default.md, Decision 2); and, under the same unpushed
# label, the default is "auto" (Decision 1a, amending Decision 1's face down): both faces
# sliced, face down preferred when PRINTABLE, the record's preferred_face and its reason,
# and under auto a FAIL on the face not chosen no longer sets exit 1. The identity adds
# the face option ("face"), so auto and both, which slice the same faces, differ. Also
# (Codex review 2026-11-16, research/reviews/2026-11-16-face-down, finding 3): the record
# keeps the print instructions ("print", the CLI's own text), and its review and
# model_3mf note say to turn model.3mf over for face down.
# Not bumped for F3.line_coverage (widen lines, Task 5b): a plan without drawn lines gets
# the same checks and the same record bytes (tdmg library verify roadie-drop: identical),
# and a plan with them is told apart by its colored.json, whose hash is in the identity.
# Nor for F3.gap_open (gap lines, Task 4), for the same reasons: a plan without grooves
# gets the same checks and bytes, and a gap plan's colored.json (its lines block with
# mode "gap") is in the identity. Nor for reading OrcaSlicer's "Bridge" feature
# (tdmg.printed.MODEL_FEATURES, 2026-11-30): a G-code with it was refused (UNKNOWN)
# before, so no G-code measured before reads differently now.
COLORSLICE_ALGORITHM = "colorslice-2"
FACES = ("up", "down")
FACE_FOLDER = {"up": "face-up", "down": "face-down"}
FILAMENT_FOLDER = "filaments"
FILAMENT_KEY = "filament_colour"
ORCA_CHECK = "F2.orca_input_matches_bodies"
SLICER_F6_IDS = frozenset({"F6.slicer_exit", "F6.gcode_present", "F6.layer_count",
                           "F6.single_object"})
# The inherited checks a face requires: the colored record's required ones, without the
# glue-only ones (a face is the AMS route), the F6.slicer placeholder (this run slices)
# and F3.thin_regions (information, as in R1).
INHERITED_DROPPED = frozenset({"F6.slicer", THIN_REGIONS})
# Plan Decision 6 asks of model.3mf only that --info reads one manifold object and that it
# slices; the volume is information (controller decision, 2026-11-13, Task 6).
VOLUME_NOTE = (
    "The volume is information, not a condition: PrusaSlicer's --info volume, the palette "
    "sum (the AMS bodies' volumes in colored.json) and their difference are in measured. No "
    "derivation of how PrusaSlicer 2.9.7 computes a 3MF's volume exists: R1's "
    "volume_tolerance_mm3 is derived for admesh's get_volume on an STL, and float32 "
    "emulations of that computation and of an its_volume-like one on model.3mf's triangles "
    "(in file order, centred or not) did not reproduce PrusaSlicer's printed 3MF volumes "
    "(Task 6, 2026-11-13; step 3 Task 5 measured differences of -1.23 to +0.25 mm3, cause "
    "not investigated).")
COLOR_PORTABILITY_MEANING = (
    "a second slicer (PrusaSlicer 2.9.7) reads model.3mf as one manifold object, unrepaired, "
    "with the AMS bodies' parts (connected pieces), triangles and size, and slices it on one "
    "extruder to its full height, with extrusion on every layer at its height (its other "
    "settings are PrusaSlicer's defaults)")
TARGET_WIDTH = "F2.target_width"
BODY_COUNT = "F4.body_count"
TARGET_WIDTH_NA = ("not applicable to a glue plate: a plate of pieces has no target width; "
                   "the colored record's width belongs to the whole model (controller "
                   "decision, 2026-11-13, Task 6)")
GLUE_REQUIRED_CHECKS = SLICE_REQUIRED_CHECKS - {TARGET_WIDTH}
SIZE_NOTE = ("the size tolerance is R1's size_tolerance_mm, derived for PrusaSlicer's STL "
             "import; for model.3mf its --info sizes matched the bodies' extents to all 6 "
             "decimals on the four owner plans (step 3, Task 5)")
ORCA_INPUT_NOTE = ("orca-input.3mf is the OrcaSlicer-only slicing input (encoding B_msc), "
                   "built from the same gated AMS meshes as model.3mf: not a deliverable; "
                   "print from model.3mf")
FILAMENT_NOTE = ("Each filament profile is the pinned filament.json with only "
                 "filament_colour set to its color (OrcaSlicer computes the flush volumes "
                 "and the tool order from it; the 3MF does not carry it). Not pinned "
                 "profiles: their hashes are recorded, and the parsed JSON of each differs "
                 "from the pinned one in exactly that key.")
COLOR_PRINTABLE_MEANING = (
    "PRINTABLE means every required gate check passed for this face with the pinned "
    "slicers (OrcaSlicer 2.5.0 on orca-input.3mf and, for portability, PrusaSlicer 2.9.7 on "
    "model.3mf) and the A1 profile. It is not a guarantee: the acceptance tolerance "
    "(acceptance.dimension.tolerance) is still a hypothesis, no calibration print has been "
    "measured, no tdmg G-code has been printed, and strength is not judged.")
PRINT_TAIL = (
    "give each color the filament listed; each face's plate_1.gcode is for checking only "
    "(tdmg's G-code is not yet printed or compared with Bambu Studio's own slice); "
    f"{PRUSA_GCODE_NAME} is not for printing")
# The owner's default: "auto", both faces sliced and face down preferred when it is
# PRINTABLE (2026-11-16, "Slice both, prefer down (Recommended)";
# docs/plans/2026-11-16-face-down-default.md, Decision 1a). Face down because the first
# AMS print of Roadie face up came out smeared and the same model.3mf turned over in
# Bambu Studio printed well (research/verification/2026-11-15-first-ams-print/README.md;
# Decision 1, "Face down, settle check (Recommended)"); both, because re-slicing then
# showed the two outline-kept plans FAIL F3.edge_coverage face down but PASS face up (the
# same record, last section). It was face up before (plan Task 7, 2026-11-13: "Face up
# (Recommended)"). model.3mf stays face up.
DEFAULT_FACE = "auto"
FACE_CHOICES = {"auto": ("up", "down"), "up": ("up",), "down": ("down",),
                "both": ("up", "down")}
PREFERRED_FACES = ("down", "up")          # auto's order of preference (Decision 1a)
# How to turn model.3mf (face up) over in Bambu Studio. A half turn about X puts the same
# face on the bed as turn_over's half turn about y; the two differ by a half turn in the
# plate's plane, so the plate layout is turned 180 degrees. Both are rigid turns, not
# mirrors, so the face reads as designed when the print is picked up and turned back.
TURN_IN_STUDIO = ("select the model, Rotate (R), 180 degrees about X: a rigid half turn, "
                  "not a mirror; the same face is on the bed as in face-down/ (tdmg turns "
                  "it about y, so the plate layout is turned 180 degrees)")
PRINT_FACE = {
    ("up",): "to print face up: open model.3mf in Bambu Studio (it is face up) and "
             + PRINT_TAIL,
    ("down",): "to print face down: open model.3mf in Bambu Studio, which is face up, and "
               f"turn it over: {TURN_IN_STUDIO}. The inlays go on the bed. Then "
               + PRINT_TAIL,
    ("up", "down"): "both faces are PRINTABLE; the owner prefers face down, the owner's "
                    "decision of 2026-11-16: open model.3mf in Bambu Studio, which "
                    f"is face up; for face down, turn it over: {TURN_IN_STUDIO}. Then "
                    + PRINT_TAIL}


def _face_state(face: str, record: dict) -> str:
    """'face down is PRINTABLE', or 'face down is NOT CERTIFIED (<its reasons>)'."""
    cert = record["certification"]
    if record["verdict"] == "PRINTABLE":
        return f"face {face} is PRINTABLE"
    return f"face {face} is NOT CERTIFIED ({cert.removeprefix('NOT CERTIFIED: ')})"


def choose_face(faces: dict) -> tuple[str | None, str]:
    """auto's choice (Decision 1a) from the two face records: (the face to print, why).
    Face down if it is PRINTABLE, else face up if it is, else none."""
    first, second = PREFERRED_FACES
    if faces[first]["verdict"] == "PRINTABLE":
        return first, f"{_face_state(first, faces[first])} (the owner's preference)"
    if faces[second]["verdict"] == "PRINTABLE":
        return second, (f"{_face_state(first, faces[first])}; "
                        f"{_face_state(second, faces[second])}")
    return None, ("no face is PRINTABLE: " + "; ".join(
        _face_state(f, faces[f]) for f in PREFERRED_FACES))


def face_warnings(checks: list[CheckResult], fmap: list[dict]) -> list[dict]:
    """The face's warning checks (tdmg.color_gcode.f3_warning_ids) that do not PASS, for
    the record and the CLI: one per tool whose F3.edge_coverage does not pass, with its
    largest gap, and one for all the connectivity checks together (not per layer)."""
    by = {c.id: c for c in checks}
    warn = set(f3_warning_ids(len(fmap)))
    out = []
    for t, f in enumerate(fmap):
        c = by.get(per_tool_id(COVERAGE, t))
        if c is None or c.id not in warn or c.status == "PASS":
            continue
        gap = (c.measured or {}).get("max_gap_mm") if isinstance(c.measured, dict) else None
        who = _who(f)
        text = (f"{who}: edge coverage {c.status}, edges up to {gap:.2f} mm from its "
                "printed lines (for example thin areas the slicer skips, or a part left "
                "unprinted)" if gap is not None else
                f"{who}: edge coverage {c.status} ({c.note.split(';')[0]})")
        out.append({"ids": [c.id], "status": c.status, "filament": f["filament"],
                    "index": f["index"], "hex": f["hex"], "max_gap_mm": gap,
                    "text": text})
    conn = [i for i in (CONNECTIVITY, *(per_tool_id(CONNECTIVITY, t)
                                         for t in range(len(fmap))))
            if i in by and i in warn and by[i].status != "PASS"]
    if conn:
        def where(ids):
            return ", ".join("the whole model" if i == CONNECTIVITY else
                             _who(fmap[int(i.rsplit(".T", 1)[1])]) for i in ids)
        failed = [i for i in conn if by[i].status == "FAIL"]
        unknown = [i for i in conn if by[i].status == "UNKNOWN"]
        parts = []
        if failed:
            each = "; ".join(f"{where([i])} {_mismatch(by[i].measured)}" for i in failed)
            parts.append(f"connectivity check FAIL: {each}; on the owner's plans a "
                         "connectivity FAIL is where two colors' lines meet edge to edge, "
                         "see research/verification/2026-11-13-color-slicing/"
                         "owner-review.txt")
        if unknown:
            reason = by[unknown[0]].note.split(";")[0]
            parts.append(f"connectivity check UNKNOWN for {where(unknown)}: {reason}")
        out.append({"ids": conn, "status": sorted({by[i].status for i in conn}),
                    "filament": None, "index": None, "hex": None, "max_gap_mm": None,
                    "text": "; ".join(parts)})
    return out


def _count(n, what: str) -> str:
    return f"{n} {what}" + ("" if n == 1 else "s")


def _mismatch(m) -> str:
    """What a FAILed connectivity check measured (tdmg.printed's record: the first
    mismatched layer's parts and holes, printed and in the model, and every mismatched z),
    e.g. "printed 7 parts against 1 in the model (3 of 15 layers differ, z 2.6 to 3)"."""
    if not isinstance(m, dict) or m.get("parts_printed") is None:
        return "(its measurements are not recorded)"
    said = []
    if m["parts_printed"] != m["parts_model"]:
        said.append(f"{_count(m['parts_printed'], 'part')} against {m['parts_model']}")
    if m["holes_printed"] != m["holes_model"]:
        said.append(f"{_count(m['holes_printed'], 'hole')} against {m['holes_model']}")
    head = ("printed " + " and ".join(said) + " in the model" if said else
            "printed parts and holes that do not match the model's one to one")
    zs = m.get("mismatched_z") or [m.get("first_z")]
    span = f"z {zs[0]:g}" if len(zs) == 1 else f"z {zs[0]:g} to {zs[-1]:g}"
    return (f"{head} ({m.get('layers_mismatched', len(zs))} of {m.get('layers')} layers "
            f"differ, {span})")


def _who(f: dict) -> str:
    """"base #rrggbb (filament n)" or "color i #rrggbb (filament n)"."""
    return (("base" if f["role"] == "base" else f"color {f['index']}")
            + f" {f['hex']} (filament {f['filament']})")


def print_message(printable_faces) -> str | None:
    """What to print, for the PRINTABLE faces ("up", "down"); None when there are none.
    model.3mf is the file to print from, and it is face up."""
    faces = tuple(f for f in FACES if f in printable_faces)
    return PRINT_FACE.get(faces)


NO_FACE_PRINTABLE = ("no face is PRINTABLE: do not print yet; model.3mf is the file to print "
                     "from once a face is, with the filaments above")


def print_instructions(face: str, preferred: str | None, face_records: dict) -> str:
    """What to print, as the record keeps it ("print") and the CLI prints it: under auto
    the chosen face's instructions (preferred); with an explicit face, those of every
    PRINTABLE face sliced; NO_FACE_PRINTABLE when there are none
    (Codex review 2026-11-16, research/reviews/2026-11-16-face-down, finding 3: face
    down needs the turn in Bambu Studio)."""
    if face == "auto":
        printable = [] if preferred is None else [preferred]
    else:
        printable = [f for f in FACES
                     if f in face_records and face_records[f]["verdict"] == "PRINTABLE"]
    return print_message(printable) or NO_FACE_PRINTABLE


def glue_route(plates: dict) -> dict:
    """The glue route as one print: printable only when every glue plate is PRINTABLE.
    blocking: the plates that are not, in plate order."""
    blocking = [name for name, p in plates.items() if p["verdict"] != "PRINTABLE"]
    return {"printable": bool(plates) and not blocking, "blocking": blocking}
COLOR_DO_NOT_PRINT = (f"a check FAILed: the G-code of that face or plate is kept as "
                      f"{FAILED_GCODE_NAME}; do not print it")


def do_not_print(chosen: str | None, failed_plates: list[str]) -> str:
    """The last line when a colored slice exits 1. With a chosen face (auto; it is always
    PRINTABLE) only glue plates can have FAILed: name them, so the line does not read as
    if the chosen face had. Otherwise COLOR_DO_NOT_PRINT."""
    if chosen is None or not failed_plates:
        return COLOR_DO_NOT_PRINT
    return (f"a check FAILed on {', '.join(failed_plates)}: its G-code is kept as "
            f"{FAILED_GCODE_NAME}; do not print it (face {chosen}, the face chosen, is "
            "PRINTABLE)")


def not_chosen_line(face: str, record: dict) -> str:
    """Under auto with a chosen face: the line for the other face when it is not
    PRINTABLE."""
    line = f"{FACE_FOLDER[face]} is not chosen ({record['verdict']})"
    gcode = record.get("gcode")                 # None when no G-code was written
    if gcode is not None and gcode["quarantined"]:
        line += f"; its G-code is kept as {FAILED_GCODE_NAME} (a required check FAILed)"
    return line
COLOR_REVIEW = (
    "Each face sliced (by default both, face down preferred when it is PRINTABLE: "
    "preferred_face; face-up/, face-down/) is sliced from "
    "orca-input.3mf, each color on its own filament (filament_map). Open its plate_1.gcode "
    "in a G-code preview to check the "
    "colors, the layers and the prime tower; it is for checking only, not for printing. To "
    "print, follow \"print\" in this record: open model.3mf in Bambu Studio, turn it over "
    "there when the face to print is down (model.3mf is face up), and assign the filaments "
    "as listed. Changes, "
    "flush, prime tower and time are information (F6.color_waste, F6.color_time), from the "
    "G-code; time is the slicer's estimate. F3 is gated outer edge only (the owner's "
    "decision, Task 7): the silhouette's edge coverage and overprint and each tool's "
    "overprint are required; each tool's coverage and all connectivity are warnings "
    "(the face's warnings). Glue plates are sliced as R1 parts. "
    "F6.portability runs PrusaSlicer 2.9.7 on model.3mf when --prusaslicer-dir or "
    "TDMG_PRUSASLICER_DIR is given; its volume is information, not a condition. "
    "When any required check FAILs, that G-code is kept as plate_1.gcode.failed; do not "
    "print it.")


def is_colored_folder(folder) -> bool:
    """A tdmg flat --colors folder: colored.json and no flat.json."""
    folder = Path(folder)
    return (folder / COLORED_RECORD).exists() and not (folder / "flat.json").exists()


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _checks(raw, where: str) -> list[CheckResult]:
    """CheckResults from a record's check dicts, each validated. SlicerError if not."""
    if not isinstance(raw, list):
        raise SlicerError(f"{COLORED_RECORD}: {where} has no list of checks")
    out = []
    for c in raw:
        if not isinstance(c, dict) or not isinstance(c.get("id"), str):
            raise SlicerError(f"{COLORED_RECORD}: a check of {where} is not valid: {c!r}")
        if c.get("status") not in STATUSES:
            raise SlicerError(f"{COLORED_RECORD}: check {c['id']} of {where} has status "
                              f"{c.get('status')!r}, not one of {STATUSES}")
        try:
            check = CheckResult(**c)
        except TypeError as err:
            raise SlicerError(f"{COLORED_RECORD}: check {c['id']} of {where} is not valid: "
                              f"{err}") from None
        if check.id == THIN_REGIONS:
            check = replace(check, note=_thin_regions_note(check.note))
        out.append(check)
    return out


def _real(v) -> bool:
    """A finite real number, bool refused."""
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _point(v) -> bool:
    return isinstance(v, list) and len(v) == 2 and all(_real(c) for c in v)


def _pixel_count(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


# The rules whose larger value is the rim's opening (identity.params.hole.rim_opening_mm).
RIM_OPENING_RULES = ("flat.sliver.opening_width", "color.outline.trace_edge_width")

# The hole block's rim (tdmg.colored_flat.rim_record): each key and what it must be.
RIM_BLOCK = {
    "method": lambda v: v == RIM_METHOD,
    "opening_mm": lambda v: _real(v) and v > 0,
    "opening_px": lambda v: _real(v) and v > 0,
    "halo_opening_px": lambda v: _real(v) and v > 0,
    "edge_width_px": lambda v: v is None or (_real(v) and v > 0),
    "reach_px": lambda v: _real(v) and v > 0,
    "halo_px": lambda v: _real(v) and v > 0,
    "widened_px": _pixel_count,
    "cleaned_px": _pixel_count,
    "halo_cleaned_px": _pixel_count,
    "checked": lambda v: v is True,
}
# identity.params.hole.rim's keys (tdmg.colored_flat): the method, the plan's scale and
# supersample that bind the rim's pixel widths, and the two openings with their rules.
RIM_IDENTITY_KEYS = ("method", "mm_per_px", "supersample", "opening_mm", "halo_opening_mm")


def _rim(v) -> bool:
    return (isinstance(v, dict) and set(v) == set(RIM_BLOCK)
            and all(ok(v[k]) for k, ok in RIM_BLOCK.items()))


# colored.json's hole block (tdmg.colored_flat.hole_record): each key and what it must be.
HOLE_BLOCK = {
    "method": lambda v: v == HOLE_METHOD,
    "diameter_mm": lambda v: _real(v) and v > 0,
    "segments": lambda v: isinstance(v, int) and not isinstance(v, bool) and v >= 3,
    "apothem_mm": lambda v: _real(v) and v > 0,
    "circumradius_mm": lambda v: _real(v) and v > 0,
    "centre_mm": _point, "centre_px": _point,
    "balance_point_mm": _point, "balance_point_px": _point,
    "needed_mm": lambda v: _real(v) and v > 0,
    "clearance_mm": lambda v: _real(v) and v >= 0,
    "rules": lambda v: (isinstance(v, dict) and set(v) == {HOLE_WALL_RULE, HOLE_RULE}
                        and all(_real(x) for x in v.values())),
    "rim": _rim,
    "line": lambda v: isinstance(v, str),
    "notes": lambda v: isinstance(v, list) and all(isinstance(x, str) for x in v),
}


# Relative and absolute tolerance for comparing the hole block's recorded floats with the
# same floats recomputed from its other values: numerical, not a threshold. It covers the
# float64 rounding of the recomputation (about 1e-15 mm at model sizes) and vertex_dist,
# which the record does not hold (4 eps x the largest |coordinate|: under 1e-12 mm for any
# model under 1 m).
HOLE_FLOAT_TOL = 1e-9


def _close(a: float, b: float) -> bool:
    return math.isclose(a, b, rel_tol=HOLE_FLOAT_TOL, abs_tol=HOLE_FLOAT_TOL)


def _identity_rule(entry, rule: str, extra: frozenset = frozenset()):
    """identity.params.hole's {"value": v, "rule": rule} entry's v (with exactly the keys
    extra besides), or None."""
    if (isinstance(entry, dict) and set(entry) == {"value", "rule"} | extra
            and entry["rule"] == rule and _real(entry["value"])):
        return entry["value"]
    return None


def _check_hole(record: dict, identity_hole, path: Path) -> None:
    """colored.json's hole block: exactly HOLE_BLOCK's keys, each valid, and consistent
    with the rest of the record. SlicerError otherwise, so a malformed or contradictory
    block is refused before anything is read from it (tdmg.job_runner and tdmg.library
    read only blocks this has accepted).

    Consistent (Codex review 2026-12-01, research/reviews/2026-12-01-traced-outline-and-hole/,
    finding 1), each as tdmg.hanging_hole.place_hole and tdmg.colored_flat.hole_record
    make it:
    - diameter_mm and segments are identity.params.hole's (hashed into colorflat_id), and
      the block's rules are identity.params.hole's wall_mm and min_diameter_mm values;
    - the centre is on the vertical through the balance point (the same x, exactly) and
      above it;
    - apothem_mm is at least diameter_mm / 2 and is d/2 + snap + vd; circumradius_mm is
      apothem_mm / cos(pi / segments); needed_mm is circumradius_mm + wall + 2 snap + vd
      (snap = snap_move_mm(identity.params.grid_mm); vd is not recorded and lies within
      HOLE_FLOAT_TOL);
    - clearance_mm is at least wall + 2 snap (place_hole's guarantee) and at most
      needed_mm - apothem_mm: the centre is at exactly needed from the nearest edge (it is
      the end of a forbidden interval, tdmg.hanging_hole._top), and the hole polygon holds
      the circle of radius apothem_mm;
    - centre_px and balance_point_px are the mm points through the record's transform
      (x_px = x / s + x0_px, y_px = y1_px - y / s);
    - assembly.ams holds F2.hole_diameter and F3.hole_wall once each, with the block's
      rules as their rule ids and thresholds; each one's measured is a finite number, or
      null with the note HOLE_NOT_IN_MODEL (then for both); and its status is the one
      tdmg.colored_flat.hole_check_status gives for its measured, its threshold and
      identity.params.thickness_mm under the depth conditions recorded in
      identity.params.hole.min_diameter_mm (Codex review 2026-12-01, round 2, finding 1;
      recorded, not today's rule: round 3, finding 1). Whether today's rules still give
      those values is not judged here: tdmg job run makes a stage stale when the rules
      change, and tdmg library verify rebuilds under today's rules.
    - rim (tdmg.colored_flat.rim_record, RIM_BLOCK; _check_rim): against
      identity.params.hole.rim (RIM_IDENTITY_KEYS): the same method; its supersample is
      identity.params.supersample; its opening_mm is {value, rules} with the two
      RIM_OPENING_RULES and value their larger; its halo_opening_mm and the opening rule's
      value are identity.params.opening_mm's; rim opening_mm is the opening's value;
      opening_px and halo_opening_px are their mm values / its mm_per_px (the plan's
      scale; Codex's review of the edge and rim fix, Medium 2); edge_width_px is set
      exactly when the record has a trace block, whose edge_width_mm must be the identity's
      color.outline.trace_edge_width and edge_width_px that / mm_per_px; widened_px is 0
      without it; reach_px is max(opening_px, edge_width_px) x the supersample +
      tdmg.color_trace.EDGE_SLACK and halo_px is reach_px + halo_opening_px x the
      supersample + EDGE_SLACK (floats within HOLE_FLOAT_TOL). The counts are the build's
      own and are not recomputed here.
    The block is not compared with the meshes: colored.json does not record the gridded
    silhouette, and the hole checks' measurements are the record's own."""
    block = record.get("hole")
    if not isinstance(block, dict) or set(block) != set(HOLE_BLOCK):
        keys = sorted(block) if isinstance(block, dict) else block
        raise SlicerError(f"{path}: the hole block does not have the keys "
                          f"{sorted(HOLE_BLOCK)} (it has {keys!r})")
    bad = [k for k, ok in HOLE_BLOCK.items() if not ok(block[k])]
    if bad:
        raise SlicerError(f"{path}: the hole block has invalid: {', '.join(bad)}")
    if not isinstance(identity_hole, dict) or any(
            block[k] != identity_hole.get(k) for k in ("diameter_mm", "segments")):
        raise SlicerError(f"{path} is inconsistent: the hole block's diameter_mm and "
                          "segments are not identity.params.hole's")
    wall = _identity_rule(identity_hole.get("wall_mm"), HOLE_WALL_RULE)
    least_entry = identity_hole.get("min_diameter_mm")
    least = _identity_rule(least_entry, HOLE_RULE, frozenset({"conditions"}))
    if (wall is None or least is None or block["rules"][HOLE_WALL_RULE] != wall
            or block["rules"][HOLE_RULE] != least):
        raise SlicerError(f"{path} is inconsistent: the hole block's rules are not "
                          "identity.params.hole's wall_mm and min_diameter_mm")
    conditions = least_entry["conditions"]
    if not (isinstance(conditions, dict) and set(conditions) == set(HOLE_DEPTH_KEYS)
            and all(_real(conditions[k]) for k in HOLE_DEPTH_KEYS)
            and conditions[HOLE_DEPTH_KEYS[0]] <= conditions[HOLE_DEPTH_KEYS[1]]):
        raise SlicerError(f"{path} is inconsistent: identity.params.hole.min_diameter_mm's "
                          f"conditions are not {list(HOLE_DEPTH_KEYS)} as numbers, the "
                          "first at most the second")
    grid = record["identity"]["params"].get("grid_mm")
    if not (_real(grid) and grid > 0):
        raise SlicerError(f"{path} is inconsistent: identity.params.grid_mm is not a number "
                          "above 0, so the hole block cannot be checked")
    snap = snap_move_mm(grid)
    d, n = block["diameter_mm"], block["segments"]
    apothem, r = block["apothem_mm"], block["circumradius_mm"]
    (cx, cy), (bx, by) = block["centre_mm"], block["balance_point_mm"]

    def refuse(what: str):
        raise SlicerError(f"{path} is inconsistent: the hole block's {what}")
    if cx != bx:
        refuse(f"centre_mm x {cx!r} is not on the vertical through the balance point "
               f"(x = {bx!r})")
    if not cy > by:
        refuse(f"centre_mm y {cy!r} is not above the balance point (y = {by!r})")
    if not apothem >= d / 2:
        refuse(f"apothem_mm {apothem!r} is below diameter_mm / 2 ({d / 2!r})")
    if not _close(apothem, d / 2 + snap):
        refuse(f"apothem_mm {apothem!r} is not diameter_mm / 2 + snap ({d / 2 + snap!r})")
    if not _close(r, apothem / math.cos(math.pi / n)):
        refuse(f"circumradius_mm {r!r} is not apothem_mm / cos(pi / segments)")
    if not _close(block["needed_mm"], r + wall + 2 * snap):
        refuse(f"needed_mm {block['needed_mm']!r} is not circumradius_mm + wall + 2 snap "
               f"({r + wall + 2 * snap!r})")
    if not block["clearance_mm"] >= wall + 2 * snap:
        refuse(f"clearance_mm {block['clearance_mm']!r} is below wall + 2 snap "
               f"({wall + 2 * snap!r}), which the placement guarantees")
    if not block["clearance_mm"] <= block["needed_mm"] - apothem + HOLE_FLOAT_TOL:
        refuse(f"clearance_mm {block['clearance_mm']!r} is above needed_mm - apothem_mm "
               f"({block['needed_mm'] - apothem!r}), the most a placed hole can have")
    transform = record.get("transform")
    keys = ("scale_mm_per_px", "x0_px", "y1_px")
    if not (isinstance(transform, dict) and all(_real(transform.get(k)) for k in keys)
            and transform["scale_mm_per_px"] > 0):
        refuse("pixel points cannot be checked: the record has no valid transform")
    s, x0, y1 = (transform[k] for k in keys)
    for mm, px in (("centre_mm", "centre_px"), ("balance_point_mm", "balance_point_px")):
        x, y = block[mm]
        if not (_close(block[px][0], x / s + x0) and _close(block[px][1], y1 - y / s)):
            refuse(f"{px} is not {mm} through the record's transform")
    assembly = record.get("assembly")
    ams = assembly.get("ams") if isinstance(assembly, dict) else None
    ams = ams if isinstance(ams, list) else []
    thickness = record["identity"]["params"].get("thickness_mm")
    if not (_real(thickness) and thickness > 0):
        raise SlicerError(f"{path} is inconsistent: identity.params.thickness_mm is not a "
                          "number above 0, so the hole checks cannot be checked")
    missing = []
    for cid, rule in ((HOLE_DIAMETER_CHECK, HOLE_RULE), (HOLE_WALL_CHECK, HOLE_WALL_RULE)):
        found = [c for c in ams if isinstance(c, dict) and c.get("id") == cid]
        if (len(found) != 1 or found[0].get("rule") != rule
                or found[0].get("threshold") != block["rules"][rule]):
            refuse(f"rule {rule} is not the rule and threshold of the one {cid} in "
                   "assembly.ams")
        check = found[0]
        measured, status = check.get("measured"), check.get("status")
        where = f"{path} is inconsistent: assembly.ams {cid}"
        if measured is not None and not _real(measured):
            raise SlicerError(f"{where}'s measured {measured!r} is not a finite number "
                              "or null")
        expected = hole_check_status(cid, measured, block["rules"][rule], thickness,
                                     conditions)
        if status != expected:
            raise SlicerError(f"{where} has status {status!r}, but its measured "
                              f"{measured!r}, threshold {block['rules'][rule]!r} and the "
                              f"thickness {thickness!r} mm give {expected!r}")
        if (measured is None) != (check.get("note") == HOLE_NOT_IN_MODEL):
            raise SlicerError(f"{where}'s note is {HOLE_NOT_IN_MODEL!r} exactly when it "
                              "measured nothing, and here it is not")
        missing.append(measured is None)
    if missing[0] != missing[1]:
        raise SlicerError(f"{path} is inconsistent: one hole check finds the hole and the "
                          "other does not")
    _check_rim(record, block["rim"], identity_hole.get("rim"), refuse)


def _check_rim(record: dict, rim: dict, bound, refuse) -> None:
    """The hole block's rim against identity.params.hole.rim (bound) and the record
    (_check_hole's docstring). refuse raises SlicerError."""
    params = record["identity"]["params"]
    if not (isinstance(bound, dict) and set(bound) == set(RIM_IDENTITY_KEYS)):
        refuse(f"rim cannot be checked: identity.params.hole.rim is not a dict with "
               f"{list(RIM_IDENTITY_KEYS)}")
    if bound["method"] != rim["method"]:
        refuse("rim method is not identity.params.hole.rim's")
    mm_per_px, s = bound["mm_per_px"], bound["supersample"]
    if not (_real(mm_per_px) and mm_per_px > 0):
        refuse("rim cannot be checked: identity.params.hole.rim's mm_per_px is not a number "
               "above 0")
    if not (isinstance(s, int) and not isinstance(s, bool) and s >= 1
            and s == params.get("supersample")):
        refuse("identity.params.hole.rim's supersample is not identity.params.supersample")
    opening, halo = bound["opening_mm"], bound["halo_opening_mm"]
    rules = opening.get("rules") if isinstance(opening, dict) else None
    if not (isinstance(opening, dict) and set(opening) == {"value", "rules"}
            and isinstance(rules, dict) and set(rules) == set(RIM_OPENING_RULES)
            and all(_real(v) and v > 0 for v in rules.values())
            and isinstance(halo, dict) and set(halo) == {"value", "rule"}
            and halo["rule"] == RIM_OPENING_RULES[0] and _real(halo["value"])):
        refuse(f"identity.params.hole.rim's opening_mm is not {{value, rules}} with the rules "
               f"{list(RIM_OPENING_RULES)} above 0, or its halo_opening_mm not "
               f"{{value, rule}} of {RIM_OPENING_RULES[0]}")
    if opening["value"] != max(rules.values()):
        refuse("identity.params.hole.rim.opening_mm's value is not the larger of its rules")
    entry = params.get("opening_mm")
    sliver = entry.get("value") if isinstance(entry, dict) else None
    if rules[RIM_OPENING_RULES[0]] != sliver or halo["value"] != sliver:
        refuse(f"identity.params.hole.rim's {RIM_OPENING_RULES[0]} is not "
               "identity.params.opening_mm's value")
    if rim["opening_mm"] != opening["value"]:
        refuse("rim opening_mm is not identity.params.hole.rim.opening_mm's value")
    # The pixel widths, bound to the plan's scale (Codex's review of the edge and rim fix,
    # Medium 2): each is its mm value / mm_per_px, as tdmg.colored_flat computes it.
    for key, mm in (("opening_px", opening["value"]), ("halo_opening_px", halo["value"])):
        if not _close(rim[key], mm / mm_per_px):
            refuse(f"rim {key} {rim[key]!r} is not {key.replace('_px', '_mm')} / mm_per_px "
                   f"({mm / mm_per_px!r})")
    trace = record.get("trace")
    if (rim["edge_width_px"] is None) == (trace is not None):
        refuse("rim edge_width_px is set exactly when the record has a trace block (a "
               "traced line to widen at the rim)")
    if trace is None:
        if rim["widened_px"] != 0:
            refuse("rim widened_px must be 0 without a line to widen")
    else:
        edge_mm = trace.get("edge_width_mm") if isinstance(trace, dict) else None
        if edge_mm != rules[RIM_OPENING_RULES[1]]:
            refuse(f"the trace block's edge_width_mm is not identity.params.hole.rim's "
                   f"{RIM_OPENING_RULES[1]}")
        if not _close(rim["edge_width_px"], edge_mm / mm_per_px):
            refuse(f"rim edge_width_px {rim['edge_width_px']!r} is not the trace block's "
                   f"edge_width_mm / mm_per_px ({edge_mm / mm_per_px!r})")
    reach = max(rim["opening_px"], rim["edge_width_px"] or 0.0) * s + EDGE_SLACK
    if not _close(rim["reach_px"], reach):
        refuse(f"rim reach_px {rim['reach_px']!r} is not max(opening_px, edge_width_px) x "
               f"the supersample + EDGE_SLACK ({reach!r})")
    halo_px = rim["reach_px"] + rim["halo_opening_px"] * s + EDGE_SLACK
    if not _close(rim["halo_px"], halo_px):
        refuse(f"rim halo_px {rim['halo_px']!r} is not reach_px + halo_opening_px x the "
               f"supersample + EDGE_SLACK ({halo_px!r})")


def _row_facts(row: dict, path: Path) -> None:
    """A body row's mesh facts and checks, as the colored path reads them (the AMS rows'
    parts and volume for F6.portability, the glue rows' facts for PrusaSlicer and their
    checks for the verdict). SlicerError naming colored.json if any is not valid."""
    def count(v):
        return isinstance(v, int) and not isinstance(v, bool) and v >= 1

    def number(v):
        return (isinstance(v, (int, float)) and not isinstance(v, bool)
                and math.isfinite(v))
    extents = row.get("extents_mm")
    ok = {"bodies": count(row.get("bodies")), "triangles": count(row.get("triangles")),
          "extents_mm": (isinstance(extents, list) and len(extents) == 3
                         and all(number(v) for v in extents)),
          "volume_mm3": number(row.get("volume_mm3"))}
    bad = [name for name, good in ok.items() if not good]
    if bad:
        raise SlicerError(f"{path}: body row {row['file']} is missing or has invalid: "
                          f"{', '.join(bad)}")
    _checks(row.get("checks"), f"body row {row['file']} (checks)")


def read_colored(colored_dir: Path) -> tuple[dict, bytes, dict[str, bytes]]:
    """colored.json's record and bytes, and every output it lists (name -> bytes), each
    checked against its hash. SlicerError for anything refused (module docstring, 1)."""
    path = colored_dir / COLORED_RECORD
    try:
        raw = path.read_bytes()
        record = json.loads(raw)
    except FileNotFoundError:
        raise SlicerError(f"{path} is missing; slice a tdmg flat --colors output folder") \
            from None
    except (OSError, ValueError) as err:
        raise SlicerError(f"cannot read {path}: {err}") from None
    if not isinstance(record, dict) or record.get("schema") != COLORFLAT_SCHEMA:
        found = record.get("schema") if isinstance(record, dict) else None
        raise SlicerError(f"{path}: schema is {found!r}, not {COLORFLAT_SCHEMA!r}")
    if record.get("algorithm") != COLORFLAT_ALGORITHM:
        raise SlicerError(f"{path}: algorithm is {record.get('algorithm')!r}, not "
                          f"{COLORFLAT_ALGORITHM!r}; run tdmg flat --colors again")
    identity = record.get("identity")
    if not isinstance(identity, dict) or identity.get("algorithm") != COLORFLAT_ALGORITHM:
        raise SlicerError(f"{path} is inconsistent: its identity is not a "
                          f"{COLORFLAT_ALGORITHM} identity")
    try:
        recomputed = colorflat_id(identity)
    except ValueError as err:
        raise SlicerError(f"{path} is inconsistent: its identity cannot be hashed ({err})") \
            from None
    if recomputed != record.get("colorflat_id"):
        raise SlicerError(f"{path} is inconsistent: colorflat_id does not match its identity")
    outputs = record.get("outputs")
    if not isinstance(outputs, dict) or not all(_is_hex64(v) for v in outputs.values()):
        raise SlicerError(f"{path} has no valid outputs (name -> SHA-256)")
    glue = record.get("glue")
    if not isinstance(glue, dict) or not isinstance(glue.get("built"), bool):
        raise SlicerError(f"{path} has no valid glue section")
    # The hanging hole (docs/plans/2026-12-01-traced-outline-and-hole.md, Task 11): its
    # checks are required exactly when the record has a hole block, and the block is there
    # exactly when the identity (hashed into colorflat_id) has params.hole.
    hole = "hole" in record
    required = colored_required_checks(glue["built"], hole)
    if record.get("required_checks") != sorted(required):
        raise SlicerError(f"{path} is inconsistent: required_checks is not the set tdmg flat "
                          "--colors gives for its glue section and hanging hole")
    params = identity.get("params")
    if hole != (isinstance(params, dict) and "hole" in params):
        raise SlicerError(f"{path} is inconsistent: its hole block and identity.params.hole "
                          "disagree")
    if hole:
        _check_hole(record, params["hole"], path)
    bodies = record.get("bodies")
    if not isinstance(bodies, list) or not bodies:
        raise SlicerError(f"{path} has no body rows")
    for b in bodies:
        if not (isinstance(b, dict) and isinstance(b.get("file"), str)
                and b["file"] in outputs and b.get("route") in ("ams", "glue")
                and isinstance(b.get("name"), str) and isinstance(b.get("hex"), str)
                and isinstance(b.get("index"), int) and b.get("role") in
                ("base", "inlay", "pieces")):
            raise SlicerError(f"{path}: a body row is not valid or its file is not among "
                              f"the outputs: {b.get('file') if isinstance(b, dict) else b!r}")
        _row_facts(b, path)
    for route, roles in (("ams", ("base", "inlay")), ("glue", ("base", "pieces"))):
        rows = [b for b in bodies if b["route"] == route]
        if rows and (any(b["role"] not in roles for b in rows)
                     or sum(b["role"] == "base" for b in rows) != 1):
            raise SlicerError(f"{path}: the {route} rows need one base and roles {roles}")
    if any(b["route"] == "glue" for b in bodies) != glue["built"]:
        raise SlicerError(f"{path} is inconsistent: glue rows and the glue section disagree")
    m3 = record.get("model_3mf")
    if (not isinstance(m3, dict) or m3.get("file") != MODEL_3MF
            or m3.get("palette") != PALETTE_NAME or MODEL_3MF not in outputs
            or PALETTE_NAME not in outputs or not isinstance(m3.get("shells"), list)):
        raise SlicerError(f"{path} has no valid model_3mf section")
    files = {}
    for name, expected in outputs.items():
        if Path(name).name != name or name == COLORED_RECORD:
            raise SlicerError(f"{path}: output name {name!r} is not a plain file name")
        try:
            data = (colored_dir / name).read_bytes()
        except FileNotFoundError:
            raise SlicerError(f"{colored_dir / name} is missing ({COLORED_RECORD} lists it); "
                              "run tdmg flat --colors again") from None
        except OSError as err:
            raise SlicerError(f"cannot read {colored_dir / name}: {err}") from None
        actual = _sha(data)
        if actual != expected:
            raise SlicerError(f"{colored_dir / name} has sha256 {actual}, which does not "
                              f"match {COLORED_RECORD} ({expected}): it changed after tdmg "
                              "flat --colors; run it again")
        files[name] = data
    return record, raw, files


def ams_shells(record: dict, files: dict[str, bytes]) -> list[Shell]:
    """The AMS shells as the gate reads them: each AMS STL parsed back and merged exactly,
    in model_3mf.shells order. palette.json must describe exactly these shells."""
    rows = {b["name"]: b for b in record["bodies"] if b["route"] == "ams"}
    names = record["model_3mf"]["shells"]
    if sorted(names) != sorted(rows) or len(set(names)) != len(names):
        raise SlicerError(f"{COLORED_RECORD} is inconsistent: model_3mf.shells {names} are "
                          f"not its AMS bodies {sorted(rows)}")
    shells = []
    for name in names:
        row = rows[name]
        try:
            mesh = merge_exact(trimesh.load(io.BytesIO(files[row["file"]]), file_type="stl",
                                            process=False))
        except (ValueError, TypeError, IndexError, AttributeError) as err:
            raise SlicerError(f"{row['file']} cannot be read as an STL: {err}") from None
        shells.append(Shell(name, row["role"], row["index"], row["hex"],
                            np.asarray(mesh.vertices, dtype=np.float32),
                            np.asarray(mesh.faces, dtype=np.int64)))
    try:
        palette = json.loads(files[PALETTE_NAME])
        listed = [(s["shell"], s["body"], s["role"], s["index"], s["hex"])
                  for s in palette["shells"]]
        ok = (palette["model_3mf_sha256"] == _sha(files[MODEL_3MF])
              and palette["colorflat_id"] == record["colorflat_id"])
    except (ValueError, KeyError, TypeError) as err:
        raise SlicerError(f"{PALETTE_NAME} cannot be read: {err}") from None
    want = [(i, s.name, s.role, s.index, s.hex) for i, s in enumerate(shells)]
    if listed != want or not ok:
        raise SlicerError(f"{PALETTE_NAME} does not describe the AMS shells of "
                          f"{COLORED_RECORD} and model.3mf")
    return shells


def _number_pair(v) -> bool:
    return (isinstance(v, list) and len(v) == 2
            and all(isinstance(x, (int, float)) and not isinstance(x, bool)
                    and math.isfinite(x) for x in v))


def centre_lines_of(record: dict, shells: list[Shell]) -> list[CentreLine]:
    """The drawn lines' centre lines of colored.json (lines.centre_lines; widen lines,
    Task 5b), face up, for F3.line_coverage: [] when the record has no lines block (a
    thin_lines remove plan, whose faces get no line check) and when its block is a gap
    block (mode "gap": grooves hold no plastic to cover; grooves_of reads them for
    F3.gap_open). SlicerError when the block
    is not this version's (no centre_method CENTRE_LINES_METHOD or no centre_lines: made
    before Task 5b) or is malformed: lines.drawn must be the number of rows; each row an
    item index (int, distinct), the palette index of an AMS body, its hex, points_mm a
    non-empty list of finite [x, y], and edges a list of index pairs into it; host the
    palette index (int) of the color it is drawn inside, not its own. A changed
    but well-formed row is not caught here; the rebuild compares the record (tdmg
    library verify, tdmg finish)."""
    block = record.get("lines")
    if block is None or (isinstance(block, dict) and block.get("mode") == "gap"):
        return []           # grooves hold no plastic: grooves_of, F3.gap_open
    where = f"{COLORED_RECORD} lines"
    if (not isinstance(block, dict) or block.get("centre_method") != CENTRE_LINES_METHOD
            or "centre_lines" not in block):
        raise SlicerError(f"{where}: made before F3.line_coverage (no centre lines of "
                          f"method {CENTRE_LINES_METHOD}); run tdmg flat --colors again")
    rows = block["centre_lines"]
    if not isinstance(rows, list) or block.get("drawn") != len(rows):
        raise SlicerError(f"{where}.drawn must be the number of centre_lines")
    hexes = {s.index: s.hex for s in shells}
    out, items = [], set()
    for k, row in enumerate(rows):
        at = f"{where}.centre_lines[{k}]"
        if not isinstance(row, dict) or sorted(row) != ["edges", "hex", "host", "index",
                                                        "item", "points_mm"]:
            raise SlicerError(f"{at} must hold exactly edges, hex, host, index, item, "
                              "points_mm")
        item = row["item"]
        if isinstance(item, bool) or not isinstance(item, int) or item < 0 or item in items:
            raise SlicerError(f"{at}.item must be a distinct item index")
        items.add(item)
        index = row["index"]
        if (isinstance(index, bool) or not isinstance(index, int) or index not in hexes
                or row["hex"] != hexes[index]):
            raise SlicerError(f"{at}: index and hex name no AMS body")
        host = row["host"]
        if isinstance(host, bool) or not isinstance(host, int) or host < 0 or host == index:
            raise SlicerError(f"{at}.host must be a palette index other than index")
        points = row["points_mm"]
        if not (isinstance(points, list) and points and all(map(_number_pair, points))):
            raise SlicerError(f"{at}.points_mm must be a non-empty list of finite [x, y]")
        edges = row["edges"]
        if not (isinstance(edges, list) and all(
                isinstance(e, list) and len(e) == 2
                and all(isinstance(i, int) and not isinstance(i, bool)
                        and 0 <= i < len(points) for i in e) for e in edges)):
            raise SlicerError(f"{at}.edges must be pairs of indices into points_mm")
        out.append(CentreLine(item, index, host, np.asarray(points, dtype=np.float64),
                              np.asarray(edges, dtype=np.int64).reshape(-1, 2)))
    return out


def grooves_of(record: dict, shells: list[Shell]) -> Grooves | None:
    """The grooves of colored.json (lines.centre_lines under mode "gap"; thin_lines gap,
    docs/plans/2026-11-23-gap-lines.md, Task 4), face up, for F3.gap_open: None when the
    record has no gap block (and so no F3.gap_open). width_mm is the block's; skin_z is
    (T - d, T) from the identity's thickness_mm and skin_mm, the grooves' depth face up.
    SlicerError when the block is not this version's (no centre_method
    CENTRE_LINES_METHOD) or is malformed: lines.cut must be the number of rows; width_mm
    a finite number above 0; each row exactly edges, host, item and points_mm, with item
    a distinct int, host a palette index of an AMS body, points_mm a non-empty list of
    finite [x, y] and edges index pairs into it. The identity's skin_mm must be a finite number
    above 0 and below its thickness_mm. A changed but well-formed row is not
    caught here; the rebuild compares the record."""
    block = record.get("lines")
    if not isinstance(block, dict) or block.get("mode") != "gap":
        return None
    where = f"{COLORED_RECORD} lines"
    if block.get("centre_method") != CENTRE_LINES_METHOD or "centre_lines" not in block:
        raise SlicerError(f"{where}: made before F3.line_coverage (no centre lines of "
                          f"method {CENTRE_LINES_METHOD}); run tdmg flat --colors again")
    rows = block["centre_lines"]
    if not isinstance(rows, list) or block.get("cut") != len(rows):
        raise SlicerError(f"{where}.cut must be the number of centre_lines")
    width = block.get("width_mm")
    if (isinstance(width, bool) or not isinstance(width, (int, float))
            or not math.isfinite(width) or width <= 0):
        raise SlicerError(f"{where}.width_mm must be a finite number above 0")
    indices = {s.index for s in shells}
    out, items = [], set()
    for k, row in enumerate(rows):
        at = f"{where}.centre_lines[{k}]"
        if not isinstance(row, dict) or sorted(row) != ["edges", "host", "item",
                                                        "points_mm"]:
            raise SlicerError(f"{at} must hold exactly edges, host, item, points_mm")
        item = row["item"]
        if isinstance(item, bool) or not isinstance(item, int) or item < 0 or item in items:
            raise SlicerError(f"{at}.item must be a distinct item index")
        items.add(item)
        host = row["host"]
        if isinstance(host, bool) or not isinstance(host, int) or host not in indices:
            raise SlicerError(f"{at}.host must be the palette index of an AMS body")
        points = row["points_mm"]
        if not (isinstance(points, list) and points and all(map(_number_pair, points))):
            raise SlicerError(f"{at}.points_mm must be a non-empty list of finite [x, y]")
        edges = row["edges"]
        if not (isinstance(edges, list) and all(
                isinstance(e, list) and len(e) == 2
                and all(isinstance(i, int) and not isinstance(i, bool)
                        and 0 <= i < len(points) for i in e) for e in edges)):
            raise SlicerError(f"{at}.edges must be pairs of indices into points_mm")
        out.append(GrooveLine(item, host, np.asarray(points, dtype=np.float64),
                              np.asarray(edges, dtype=np.int64).reshape(-1, 2)))
    t, d = _skin(record)
    return Grooves(float(width), (t - d, t), tuple(out))


def _skin(record: dict) -> tuple[float, float]:
    """(T, d): the identity's thickness_mm and skin_mm (bound by colorflat_id), d being
    the grooves' depth. SlicerError unless both are finite numbers with 0 < d < T."""
    identity = record.get("identity")
    params = identity.get("params") if isinstance(identity, dict) else None
    params = params if isinstance(params, dict) else {}
    t = params.get("thickness_mm")
    skin = params.get("skin_mm")
    d = skin.get("value") if isinstance(skin, dict) else None
    if not (_finite_number(t) and _finite_number(d) and 0 < d < t):
        raise SlicerError(f"{COLORED_RECORD} identity.params: skin_mm (the grooves' "
                          f"depth) must be a finite number above 0 and below thickness_mm "
                          f"(got skin_mm {d!r}, thickness_mm {t!r})")
    return float(t), float(d)


def _open_skin(record: dict, shells: list[Shell]):
    """(open, full, skin): the top skin no body fills (open_skin_area) as a geometry, with
    the model's outline and the skin's union of sections it is the difference of. The
    sections are tdmg.color_checks.mesh_section's (open_skin_area says why); its
    ColorCheckError is a SlicerError here."""
    t, d = _skin(record)
    meshes = [_shell_mesh(s) for s in shells]
    try:
        full = mesh_section(meshes[0], (t - d) / 2)
        skin = shapely.union_all([mesh_section(m, t - d / 2) for m in meshes])
    except ColorCheckError as e:
        raise SlicerError(f"{COLORED_RECORD}: the bodies' top skin cannot be measured: "
                          f"{e}") from e
    return shapely.difference(full, skin), full, skin


def open_skin_area(record: dict, shells: list[Shell]) -> tuple[float, float]:
    """The area of the top skin that no body fills, from the face-up bodies themselves
    (Codex review of gap lines, finding 1), and its rounding bound: (area, bound).

    The model's outline is the base body's section at (T - d) / 2, below the skin, where
    the base is the whole outline; the skin's is the union of every body's section at
    T - d / 2. Their difference is the grooves (thin_lines gap); for any other plan the
    bodies fill the skin, and it is zero up to float64 overlay rounding: bound = the two
    outlines' perimeters x tdmg.color_geometry.vertex_dist (ULPS x eps x the largest
    coordinate), the derived tolerance F4.color_partition uses.

    The sections are exact (tdmg.color_checks.mesh_section, as F2.export_matches_geometry
    reads them): each crossing point is computed once per edge, so bodies that share a
    vertex get the same point bit for bit, and nothing is merged. trimesh's Mesh.section
    (tdmg.printed.model_section) is not used: it merges segment ends that round to the same
    5 decimals (trimesh 5.2.0, tol_path.merge 1e-5 mm), coarser than the storage grid
    (2^-18 mm on a 60 mm model), so two cell vertices one grid step apart became one point,
    kept differently in each body's section, and opened slivers no body leaves open
    (roadie-holiday-ornament, 2026-12-02: 6.87e-08 mm^2 against a bound of 4.1e-11;
    tests/test_open_skin_section.py). mesh_section refuses a triangle that crosses the
    plane on one edge only; at these mid-slab heights no vertex lies on the plane. The
    bodies are bound by
    their STL hashes and F2.export_3mf_matches_bodies, and T and d by colorflat_id, so
    a colored.json whose lines block was removed or emptied cannot hide its grooves."""
    open_, full, skin = _open_skin(record, shells)
    return float(open_.area), (full.length + skin.length) * vertex_dist([full, skin])


def _shell_mesh(shell: Shell) -> trimesh.Trimesh:
    """A shell's mesh as the G-code checks read it (float32 vertices, float64 math)."""
    v = np.asarray(shell.vertices, dtype=np.float32).astype(np.float64)
    return trimesh.Trimesh(v, np.asarray(shell.faces, dtype=np.int64), process=False)


def check_grooves_recorded(record: dict, shells: list[Shell],
                           grooves: Grooves | None) -> None:
    """Refuse (SlicerError) a colored.json whose grooves disagree with its bodies
    (open_skin_area): bodies that leave the skin open with no groove recorded (a lines
    block removed, emptied or not a gap block: F3.gap_open would not run), grooves
    recorded on bodies that leave none open, or (Codex review of gap lines, round 2) a
    part of the open skin that no recorded groove reaches: a groove left out of the
    record, which F3.gap_open would not check.

    Every connected part of the open skin (face up, colored.json's frame, as the centre
    lines) must lie within reach of the recorded centre lines, up to the rounding bound
    of the part (its perimeter x vertex_dist, as for the whole). The reach is the cut's
    own: tdmg.color_lines.cut_lines cuts the fine pixels whose centres are within half the
    groove's width of the centre line, so a cut pixel lies within width_mm / 2 plus half a
    fine pixel's diagonal (sqrt 2 / 2 x scale_mm_per_px / supersample) of it, and the
    storage grid moves the cells by at most snap_move_mm(grid_mm). So a part of a
    recorded groove is accounted for, a sliver at the outline included, and a groove
    whose centre line is not recorded is not. The numbers are the record's: width_mm (the
    lines block), scale_mm_per_px (its transform) and the identity's supersample and
    grid_mm. The reach is buffered so that its polygon contains the round reach."""
    area, bound = open_skin_area(record, shells)
    recorded = grooves is not None and bool(grooves.lines)
    if area > bound and not recorded:
        raise SlicerError(
            f"{COLORED_RECORD}: the bodies leave {area:.6g} mm^2 of the top skin open "
            f"(grooves, thin_lines gap; rounding bound {bound:.3g} mm^2), but "
            "colored.json records none (no lines block with mode gap and centre lines), "
            "so F3.gap_open could not check them; run tdmg flat --colors again")
    if recorded and area <= bound:
        raise SlicerError(
            f"{COLORED_RECORD}: lines records grooves, but the bodies leave no skin open "
            f"({area:.3g} mm^2, within the rounding bound {bound:.3g} mm^2); run tdmg flat "
            "--colors again")
    if not recorded:
        return
    open_, full, skin = _open_skin(record, shells)
    dist = vertex_dist([full, skin])
    params = record["identity"]["params"]
    s = params.get("supersample")
    grid = params.get("grid_mm")
    scale = (record.get("transform") or {}).get("scale_mm_per_px")
    if not (isinstance(s, int) and not isinstance(s, bool) and s >= 1
            and _finite_number(grid) and grid > 0 and _finite_number(scale) and scale > 0):
        raise SlicerError(f"{COLORED_RECORD}: the identity's supersample and grid_mm and "
                          "the transform's scale_mm_per_px must be numbers above 0 to "
                          "check the grooves")
    reach_mm = (grooves.width_mm / 2 + math.sqrt(2) / 2 * scale / s
                + snap_move_mm(grid))
    # A buffer is a polygon inscribed in the true round reach (QUAD_SEGS segments per
    # quarter circle); buffering by reach_mm / cos(pi / (4 QUAD_SEGS)) makes it contain
    # the round reach exactly, so the polygonisation cannot leave a recorded groove out.
    covering = reach_mm / math.cos(math.pi / (4 * QUAD_SEGS))
    reach = shapely.union_all([shapely.buffer(_line_geometry(g), covering,
                                              quad_segs=QUAD_SEGS)
                               for g in grooves.lines])
    for part in shapely.get_parts(open_):
        tol = part.length * dist
        if part.area <= tol:
            continue
        left = float(shapely.difference(part, reach).area)
        if left > tol:
            p = part.representative_point()
            raise SlicerError(
                f"{COLORED_RECORD}: the bodies leave a groove of {part.area:.6g} mm^2 "
                f"open near ({p.x:.2f}, {p.y:.2f}) mm that no recorded groove's centre "
                f"line reaches ({left:.6g} mm^2 beyond {reach_mm:.4g} mm of them); "
                "F3.gap_open could not check it; run tdmg flat --colors again")


def _line_geometry(g: GrooveLine):
    """A groove's centre line (points and edges) as one shapely geometry."""
    pts = np.asarray(g.points_mm, dtype=np.float64).reshape(-1, 2)
    e = np.asarray(g.edges, dtype=np.int64).reshape(-1, 2)
    parts = [shapely.multipoints(pts)]
    if len(e):
        parts.append(shapely.multilinestrings(
            shapely.linestrings(np.stack([pts[e[:, 0]], pts[e[:, 1]]], axis=1))))
    return shapely.union_all(parts)


def _finite_number(v) -> bool:
    return (not isinstance(v, bool) and isinstance(v, (int, float))
            and math.isfinite(v))


def turned_grooves(grooves: Grooves, shells: list[Shell]) -> Grooves:
    """The grooves face down: their centre lines turned as turned_lines turns a drawn
    line's (mirror_x = x0 + x1), and the skin at the bed: (0, d)."""
    mirror = mirror_x(shells)
    lo, hi = grooves.skin_z
    return Grooves(grooves.width_mm, (0.0, hi - lo), tuple(
        GrooveLine(g.item, g.host,
                   np.column_stack([mirror - g.points_mm[:, 0], g.points_mm[:, 1]]),
                   g.edges, mirror) for g in grooves.lines))


def mirror_x(shells: list[Shell]) -> float:
    """x0 + x1 of the face-up shells' x bounds: tdmg.orca_input.turn_over moves x to
    mirror_x - x (y unchanged), so turned_lines and turned_grooves turn the same way."""
    x = np.concatenate([np.asarray(s.vertices)[:, 0] for s in shells])
    return float(np.float64(x.min())) + float(np.float64(x.max()))


def turned_lines(lines: list[CentreLine], shells: list[Shell]) -> list[CentreLine]:
    """The centre lines face down: turned as tdmg.orca_input.turn_over turns the face-up
    shells (x -> x0 + x1 - x, x0 and x1 the shells' x bounds; y unchanged), with mirror_x
    = x0 + x1 so that F3.line_coverage can also name a place in colored.json's frame."""
    mirror = mirror_x(shells)
    return [CentreLine(ln.item, ln.index, ln.host,
                       np.column_stack([mirror - ln.points_mm[:, 0], ln.points_mm[:, 1]]),
                       ln.edges, mirror) for ln in lines]


def filament_profiles(pinned: bytes, fmap: list[dict]) -> list[dict]:
    """The derived filament profiles, in filament_map order: {"filament", "file", "bytes",
    "sha256", "filament_colour", "differs_from_pinned_in"}. Each is the pinned profile's
    JSON with only filament_colour set to [the color's hex in upper case], written as Task
    2 wrote it (json.dumps, indent 1). SlicerError if the parsed result differs from the
    pinned profile in any other key."""
    base = json.loads(pinned)
    out = []
    for f in fmap:
        colour = [f["hex"].upper()]
        data = json.dumps({**base, FILAMENT_KEY: colour}, indent=1).encode("utf-8")
        back = json.loads(data)
        differs = sorted(k for k in set(base) | set(back) if base.get(k, ...) != back.get(k, ...))
        if any(k != FILAMENT_KEY for k in differs) or back[FILAMENT_KEY] != colour:
            raise SlicerError(f"the derived filament profile {f['filament']} differs from the "
                              f"pinned one in {differs}, not only {FILAMENT_KEY}")
        out.append({"filament": f["filament"],
                    "file": f"{FILAMENT_FOLDER}/filament-{f['filament']}.json", "bytes": data,
                    "sha256": _sha(data), FILAMENT_KEY: colour,
                    "differs_from_pinned_in": differs})
    return out


def color_slicer_args(model: str, machine: str, process: str, filaments: list[str],
                      out_dir: str, log: str) -> list[str]:
    """tdmg.slicer.slicer_args' measured form, with the filaments joined by ";" (Task 2)."""
    return [model, "--load-settings", f"{machine};{process}", "--load-filaments",
            ";".join(filaments), "--slice", "0", "--outputdir", out_dir,
            "--export-statistics", "--logfile", log]


def command_template(n: int) -> list[str]:
    """The OrcaSlicer command as recorded: placeholders, so the record holds no path."""
    return ["<orca-slicer.exe>", *color_slicer_args(
        f"<{ORCA_INPUT_NAME}>", "<machine.json>", "<process.json>",
        [f"<filament-{i + 1}.json>" for i in range(n)], "<outdir>", f"<{LOG_NAME}>")]


def z_extent(shells: list[Shell]) -> tuple[float, float]:
    z = np.concatenate([np.asarray(s.vertices, np.float32)[:, 2] for s in shells])
    return float(z.astype(np.float64).min()), float(z.astype(np.float64).max())


def allowed_counts(shells: list[Shell], process: dict) -> set[int]:
    """tdmg.slicing.allowed_layer_counts' rule on the bodies' z extent as stored."""
    z_min, z_max = z_extent(shells)
    zabs = max(abs(z_min), abs(z_max))
    return expected_layer_counts(z_max - z_min, process,
                                 storage_error_mm=2 * STL_COORD_RTOL * zabs)


def _portability(ctx: Context, model_3mf: bytes, shells: list[Shell], rows: list[dict],
                 allowed) -> tuple[CheckResult, dict, bytes | None, dict | None]:
    """F6.portability on model.3mf: the check, its record section, PrusaSlicer's G-code and
    the identity section."""
    prusa = ctx.prusa
    if prusa is None:
        check = not_configured_check()
        return check, {"configured": False, "reason": check.note, "note": PRUSA_GCODE_NOTE,
                       "model": MODEL_3MF, "slicer": None, "settings": None,
                       "commands": None, "expected": None, "tolerances": None, "info": None,
                       "gcode": None}, None, None
    settings = ctx.settings()
    verts = np.concatenate([np.asarray(s.vertices, np.float32) for s in shells]
                           ).astype(np.float64)
    expected = Expected(
        parts=sum(int(r["bodies"]) for r in rows), facets=sum(len(s.faces) for s in shells),
        size_mm=[float(v) for v in verts.max(axis=0) - verts.min(axis=0)],
        volume_mm3=float(sum(float(r["volume_mm3"]) for r in rows)),
        layer_counts=sorted(allowed),
        first_layer_mm=float(ctx.process["initial_layer_print_height"]),
        layer_mm=float(ctx.process["layer_height"]),
        size_tol_mm=size_tolerance_mm(float(np.abs(verts).max())), volume_tol_mm3=None)
    with tempfile.TemporaryDirectory(prefix="tdmg-colorslice-prusa-") as tmp:
        base = Path(tmp)
        model = base / MODEL_3MF
        model.write_bytes(model_3mf)        # the bytes whose hash was checked
        (base / "prusa").mkdir()
        info_run, gcode_run, gcode = run_portability(
            _slicing.prusa_command(prusa), model, settings, base / "prusa",
            ctx.prusa_timeout["value"], prusa, placeholder=f"<{MODEL_3MF}>")
    check, measurements = portability_check(
        info_run, gcode_run, gcode, expected, ctx.prusa_timeout["rule"], model=MODEL_3MF,
        source="the AMS bodies of colored.json", meaning=COLOR_PORTABILITY_MEANING,
        volume_note=VOLUME_NOTE)
    commands = command_templates(settings, f"<{MODEL_3MF}>")
    section = {"configured": True, "reason": None, "note": PRUSA_GCODE_NOTE,
               "model": MODEL_3MF,
               "slicer": {"name": prusa.pin.name, "pin": prusa.pin.id, **prusa.identity()},
               "settings": settings, "commands": commands,
               "expected": {**expected.as_dict(), "volume_judged": False,
                            "volume_note": VOLUME_NOTE, "size_note": SIZE_NOTE},
               "tolerances": measurements["tolerances"], "info": measurements["info"],
               "gcode": measurements["gcode"]}
    identity = {"slicer": prusa.identity(),
                "settings": {k: v["value"] for k, v in settings.items()},
                "commands": commands, "volume_judged": False}
    return check, section, gcode, identity


def _face_summary(checks: list[CheckResult]) -> dict:
    by = {c.id: c for c in checks}

    def get(cid, key):
        m = by[cid].measured if cid in by else None
        return m.get(key) if isinstance(m, dict) else None
    return {"changes": get(COLOR_CHANGES, "changes"),
            "flush_mm3": get(COLOR_WASTE, "flush_mm3"),
            "prime_tower_mm3": get(COLOR_WASTE, "prime_tower_mm3"),
            "time_s": get(COLOR_TIME, "total_estimated_time_s")}


def slice_face(ctx: Context, face: str, shells: list[Shell], filaments: list[dict],
               inherited: list[CheckResult], inherited_required: frozenset[str],
               portability: CheckResult, allowed, *,
               portability_required: bool = True,
               lines: list[CentreLine] = (), grooves: Grooves | None = None) -> dict:
    """One face: orca-input.3mf, its gate check, the OrcaSlicer run and the checks.
    Returns {"record", "files" (by path in the output folder), "identity"}.
    lines: the model's drawn lines in this face's frame (centre_lines_of, turned_lines
    face down); with any, F3.line_coverage is among the checks and required. grooves:
    the model's grooves in this face's frame (grooves_of, turned_grooves face down), or
    None; with any, F3.gap_open is among the checks and required.
    portability_required False leaves F6.portability out of the required set (it stays
    in the checks): tdmg.calibration_strip's strips, whose plan does not require it."""
    folder = FACE_FOLDER[face]
    has_grooves = grooves is not None and bool(grooves.lines)
    orca = write_orca_input(shells)
    f2 = orca_input_check(orca, shells)
    fmap = filament_map(shells)
    setup = ctx.setup(allowed)
    with tempfile.TemporaryDirectory(prefix="tdmg-colorslice-") as tmp:
        base = Path(tmp)
        (base / "work").mkdir()
        (base / "profiles").mkdir()
        model = base / ORCA_INPUT_NAME
        model.write_bytes(orca)
        paths = {}
        for kind in ("machine", "process"):
            paths[kind] = base / "profiles" / ctx.slicer.profiles[kind].name
            paths[kind].write_bytes(ctx.profile_data[kind])
        fils = []
        for f in filaments:
            p = base / "profiles" / Path(f["file"]).name
            p.write_bytes(f["bytes"])
            fils.append(str(p.resolve()))
        work = (base / "work").resolve()
        out_dir, log = work / "out", work / LOG_NAME
        out_dir.mkdir()
        if any(";" in p for p in (*fils, str(paths["machine"].resolve()),
                                   str(paths["process"].resolve()))):
            raise SlicerError(f"a profile path in {base} contains ';', which "
                              "--load-settings and --load-filaments cannot take")
        args = [*_slicing.slicer_command(ctx.slicer), *color_slicer_args(
            str(model.resolve()), str(paths["machine"].resolve()),
            str(paths["process"].resolve()), fils, str(out_dir), str(log))]
        returncode, timed_out, out, err = run_process(args, work, ctx.timeout["value"])
        run = SlicerRun(args, returncode, timed_out, ctx.timeout["value"], output_tail(out),
                        output_tail(err), out_dir, log)
        f6, stats = f6_checks(run, allowed, ctx.pin, timeout_rule=ctx.timeout["rule"])
        gcode = ((out_dir / GCODE_NAME).read_bytes()
                 if (out_dir / GCODE_NAME).is_file() else None)
        raw_stats = None
        if stats is not None:              # f6_checks read it; read it again as raw JSON
            raw_stats = json.loads((out_dir / STATS_NAME).read_bytes())
        exited = next(c for c in f6 if c.id == "F6.slicer_exit").status == "PASS"
        color, color_record = color_slice_checks(
            gcode, shells, setup, raw_stats,
            None if exited else "the slicer failed (F6.slicer_exit)",
            # lines only when there are any: a plan without lines makes the same call as
            # before Task 5b, which the tests' stand-ins for color_slice_checks (tests/
            # test_color_slice.py _all_pass, tests/test_calibration_strip.py) accept.
            **({"lines": lines} if lines else {}),
            **({"grooves": grooves} if has_grooves else {}))
        counted = len(color_record["layers"]) if color_record["measured"] else None
        f6 = _cross_check_layers(f6, stats, {"layer_count": counted})
        stats_bytes = ((out_dir / STATS_NAME).read_bytes()
                       if (out_dir / STATS_NAME).is_file() else None)
        log_bytes = log.read_bytes() if log.is_file() else None
    checks = [*inherited, f2, *color, *f6, portability]
    required = (inherited_required | {ORCA_CHECK}
                | required_check_ids(len(shells), bool(lines), has_grooves)
                | SLICER_F6_IDS | ({"F6.portability"} if portability_required else set()))
    quarantined = any(c.status == "FAIL" for c in checks if c.id in required)
    files = {f"{folder}/{ORCA_INPUT_NAME}": orca}
    gcode_name = None
    if gcode is not None:
        gcode_name = FAILED_GCODE_NAME if quarantined else GCODE_NAME
        files[f"{folder}/{gcode_name}"] = gcode
    if stats_bytes is not None:
        files[f"{folder}/{STATS_NAME}"] = stats_bytes
    if log_bytes is not None:
        files[f"{folder}/{LOG_NAME}"] = log_bytes
    cert = certification(checks, required, ctx.trees_verified())
    z_min, z_max = z_extent(shells)
    record = {
        "face": face, "folder": folder,
        "orca_input": {"file": f"{folder}/{ORCA_INPUT_NAME}", "sha256": _sha(orca),
                       "encoding": ORCA_ENCODING, "note": ORCA_INPUT_NOTE},
        "filament_map": fmap,
        "verdict": "PRINTABLE" if cert == "PRINTABLE" else "NOT CERTIFIED",
        "certification": cert,
        "certification_note": COLOR_PRINTABLE_MEANING if cert == "PRINTABLE" else None,
        "required_checks": sorted(required),
        "summary": _face_summary(color),
        "warnings": face_warnings(color, fmap),
        "params": {"z_mm": {"min": z_min, "max": z_max, "extent": z_max - z_min},
                   "expected_layer_counts": sorted(allowed)},
        "exit": {**_exit_code(run, ctx.pin), "timed_out": run.timed_out},
        "stats": stats,
        "checks": [c.as_dict() for c in checks],
        "color": color_record,
        "gcode": (None if gcode_name is None else
                  {"file": f"{folder}/{gcode_name}", "quarantined": quarantined,
                   **gcode_hashes(gcode)}),
        "stderr_tail": run.stderr, "log_written": log_bytes is not None}
    return {"record": record, "files": files, "quarantined": quarantined,
            "identity": {"orca_input_sha256": _sha(orca)}}


def glue_piece_counts(record: dict) -> dict[str, int]:
    """The number of bodies each glue plate must have, by STL name: 1 for the glue base;
    for a color's plate, its pieces in the glue report. SlicerError unless the report's
    per-color counts ("colors": pieces) and its piece list ("pieces": index) agree, and
    every glue plate has its count."""
    report = record["glue"].get("report")
    try:
        per_color = {int(c["index"]): int(c["pieces"]) for c in report["colors"]}
        listed: dict[int, int] = {}
        for piece in report["pieces"]:
            listed[int(piece["index"])] = listed.get(int(piece["index"]), 0) + 1
        dup = len(per_color) != len(report["colors"])
    except (KeyError, TypeError, ValueError) as err:
        raise SlicerError(f"{COLORED_RECORD}: the glue report gives no piece count per "
                          f"color ({err})") from None
    if dup or {k: v for k, v in per_color.items() if v} != listed:
        raise SlicerError(f"{COLORED_RECORD}: the glue report's pieces per color "
                          f"{per_color} disagree with its piece list {listed}")
    plates = {row["index"] for row in record["bodies"]
              if row["route"] == "glue" and row["role"] == "pieces"}
    reported = {k for k, v in per_color.items() if v}
    rows = [row["index"] for row in record["bodies"]
            if row["route"] == "glue" and row["role"] == "pieces"]
    twice = sorted({i for i in rows if rows.count(i) > 1})
    if twice:
        raise SlicerError(f"{COLORED_RECORD}: two glue plate rows for color(s) {twice}")
    if reported - plates:
        raise SlicerError(f"{COLORED_RECORD}: the glue report has pieces for colors "
                          f"{sorted(reported - plates)} with no glue plate row (a glue "
                          "print needs every plate)")
    out = {}
    for row in record["bodies"]:
        if row["route"] != "glue":
            continue
        if row["role"] == "base":
            out[row["file"]] = 1
        elif per_color.get(row["index"], 0) >= 1:
            out[row["file"]] = per_color[row["index"]]
        else:
            raise SlicerError(f"{COLORED_RECORD}: the glue report has no pieces for "
                              f"{row['file']}")
    return out


def glue_body_count_check(stl: bytes, expected: int, how: str | None = None) -> CheckResult:
    """F4.body_count for a glue plate: the bodies of its STL, read as the gate reads it
    (parsed back and merged exactly; tdmg.flat's count of connected bodies), must be the
    plate's pieces in the glue report (1 for the base). how: the note's text saying where
    expected comes from (default: colored.json's glue report)."""
    mesh = merge_exact(trimesh.load(io.BytesIO(stl), file_type="stl", process=False))
    n = body_count(mesh)
    if how is None:
        how = ("bodies in the plate's STL against its pieces in colored.json's glue report "
               "(1 for the glue base)")
    return CheckResult(BODY_COUNT, "PASS" if n == expected else "FAIL", n, expected, None,
                       how if n == expected else f"{how}: {n} bodies, not {expected}")


def slice_glue_plate(ctx: Context, record: dict, colored_sha: str, row: dict, stl: bytes,
                     assembly: list[CheckResult], pieces: int,
                     required: frozenset[str] = GLUE_REQUIRED_CHECKS) -> dict:
    """One glue plate as an R1 part (tdmg.slicing.slice_stl), with R1's checks and
    required set except F2.target_width (not applicable), and F4.body_count against the
    plate's pieces. Its files go in a folder named after the STL."""
    folder = row["file"].removesuffix(".stl")
    previous = (_checks(row.get("checks"), row["file"]) + assembly
                + [glue_body_count_check(stl, pieces)])
    mesh = {k: row.get(k) for k in ("bodies", "triangles", "extents_mm", "volume_mm3")}
    part = slice_stl(ctx, stl, previous, mesh, required=required,
                     model_name=row["file"], source="colored.json")
    z_min, z_max = part["z"]
    identity = {"algorithm": SLICE_ALGORITHM_VERSION, "colorflat_id": record["colorflat_id"],
                "colored_record_sha256": colored_sha, "plate": row["file"],
                "model_stl_sha256": _sha(stl), "slicer": ctx.slicer_identity(),
                "profiles": ctx.profile_hashes(), "command": COMMAND_TEMPLATE,
                "f3": ctx.f3_identity(), "required": sorted(required),
                "expected_bodies": pieces, **part["identity"]}
    files = {f"{folder}/{name}": data for name, data in part["files"].items()}
    rec = part["record"]
    if rec["gcode"] is not None:
        rec["gcode"] = {**rec["gcode"], "file": f"{folder}/{rec['gcode']['file']}"}
    if rec["portability"]["gcode"] is not None and rec["portability"]["gcode"]["file"]:
        rec["portability"]["gcode"]["file"] = f"{folder}/{rec['portability']['gcode']['file']}"
    plate = {
        "plate": row["file"], "folder": folder, "algorithm": SLICE_ALGORITHM_VERSION,
        "slice_id": _sha(canonical_json(identity)),
        "links": {"colorflat_id": record["colorflat_id"],
                  "colored_record_sha256": colored_sha, "model_stl_sha256": _sha(stl)},
        "role": row["role"], "index": row["index"], "hex": row["hex"],
        "params": {"thickness_mm": None,
                   "thickness_note": "a glue plate has no requested thickness of its own; "
                                     "its layer counts come from its STL's z extent",
                   "stl_z_mm": {"min": z_min, "max": z_max, "extent": z_max - z_min},
                   "expected_layer_counts": sorted(part["allowed"])},
        "required_checks": sorted(required),
        "not_applicable": {TARGET_WIDTH: TARGET_WIDTH_NA},
        "inherited_note": ("R1's checks (plan Decision 5). The inherited checks are this "
                           "plate's body checks and the glue assembly's from colored.json, "
                           "plus F4.body_count against the plate's pieces in the glue "
                           "report; F2.target_width is not applicable."),
        "command": COMMAND_TEMPLATE, **rec}
    return {"record": plate, "files": files, "slice_id": plate["slice_id"]}


def make_color_slice(colored_dir, out_dir, slicer_dir=None, timeout_s=None,
                     check_tree: bool = True, prusaslicer_dir=None,
                     face: str = DEFAULT_FACE) -> dict:
    """Slice a tdmg flat --colors folder (module docstring) and write, in out_dir:
    face-up/ and face-down/ (orca-input.3mf, plate_1.gcode or plate_1.gcode.failed, the
    statistics, the log when written), filaments/ (the derived filament profiles), one
    folder per glue plate (R1's files), PrusaSlicer's G-code from model.3mf, and slice.json
    last. Returns the record. SlicerError for a refused input, with nothing written.
    face: "auto" (the default, the owner's decision of 2026-11-16; DEFAULT_FACE), "up",
    "down" or "both". auto and both slice both faces; only the faces sliced are in the
    record and in colorslice_id ("faces", with the option itself as "face"). Under auto
    the record's preferred_face is the face to print (choose_face: down if PRINTABLE, else
    up if PRINTABLE, else None) and preferred_face_reason says why; with an explicit face
    no face is chosen (None)."""
    colored_dir = Path(colored_dir)
    _timeout(timeout_s, load_rules())                  # refused before anything else
    if face not in FACE_CHOICES:
        raise SlicerError(f"face must be one of {sorted(FACE_CHOICES)}, not {face!r}")
    sliced = FACE_CHOICES[face]
    record_in, raw, files_in = read_colored(colored_dir)
    shells = ams_shells(record_in, files_in)
    lines_up = centre_lines_of(record_in, shells)
    grooves_up = grooves_of(record_in, shells)
    check_grooves_recorded(record_in, shells, grooves_up)
    model_3mf = files_in[MODEL_3MF]
    model_check = export_3mf_check(model_3mf, shells)
    if model_check.status != "PASS":
        raise SlicerError(f"the AMS STLs rebuilt as the gate reads them do not match "
                          f"model.3mf ({model_check.id} {model_check.status}: "
                          f"{model_check.note})")
    ams_rows = {b["name"]: b for b in record_in["bodies"] if b["route"] == "ams"}
    rows = [ams_rows[s.name] for s in shells]
    assembly = record_in.get("assembly") if isinstance(record_in.get("assembly"), dict) \
        else {}
    inherited = [c for r in rows for c in _checks(r.get("checks"), r["file"])]
    inherited += [c for c in _checks(assembly.get("ams"), "assembly.ams")
                  if c.id != "F6.slicer"]
    inherited_required = frozenset(record_in["required_checks"]) - GLUE_ONLY_CHECKS \
        - INHERITED_DROPPED
    glue_assembly = [c for c in _checks(assembly.get("glue", []), "assembly.glue")
                     if c.id != "F6.slicer"]
    pieces = glue_piece_counts(record_in) if record_in["glue"]["built"] else {}
    # A glue plate requires R1's set (less F2.target_width) and the record's required
    # glue-only checks (the glue assembly's F4.glue_fit and F4.glue_partition), as a face
    # requires the record's AMS checks.
    glue_required = GLUE_REQUIRED_CHECKS | (frozenset(record_in["required_checks"])
                                            & GLUE_ONLY_CHECKS)
    try:
        create_folder = check_output_dir(out_dir)
    except RecordError as err:
        raise SlicerError(str(err)) from None
    ctx = prepare(slicer_dir, timeout_s, check_tree, prusaslicer_dir)
    fmap = filament_map(shells)
    filaments = filament_profiles(ctx.profile_data["filament"], fmap)
    colored_sha = _sha(raw)
    faces = {"up": shells, "down": turn_over(shells) if "down" in sliced else None}
    face_lines = {"up": lines_up, "down": turned_lines(lines_up, shells)}
    face_grooves = {"up": grooves_up, "down": (None if grooves_up is None
                                               else turned_grooves(grooves_up, shells))}
    allowed = allowed_counts(shells, ctx.process)
    if "down" in sliced and allowed_counts(faces["down"], ctx.process) != allowed:
        raise SlicerError("the turned bodies allow other layer counts than face up")

    portability, port_section, prusa_gcode, port_identity = _portability(
        ctx, model_3mf, shells, rows, allowed)
    files: dict[str, bytes] = {f["file"]: f["bytes"] for f in filaments}
    prusa_quarantined = any(c.status == "FAIL" for c in [*inherited, portability]
                            if c.id in inherited_required | {"F6.portability"})
    if prusa_gcode is not None:
        name = PRUSA_FAILED_GCODE_NAME if prusa_quarantined else PRUSA_GCODE_NAME
        files[name] = prusa_gcode
        port_section["gcode"] = {**port_section["gcode"], "file": name,
                                 "quarantined": prusa_quarantined,
                                 **prusa_gcode_hashes(prusa_gcode)}
    elif port_section["gcode"] is not None:
        port_section["gcode"] = {**port_section["gcode"], "file": None, "quarantined": None,
                                 "sha256": None, "normalised_sha256": None,
                                 "normalised_lines": None}
    port_section["check"] = portability.as_dict()

    face_records, face_ids = {}, {}
    for side in sliced:
        done = slice_face(ctx, side, faces[side], filaments, inherited, inherited_required,
                          portability, allowed, lines=face_lines[side],
                          grooves=face_grooves[side])
        face_records[side] = done["record"]
        face_ids[side] = done["identity"]
        files.update(done["files"])

    plates = {}
    glue = record_in["glue"]
    for row in record_in["bodies"]:
        if row["route"] != "glue":
            continue
        done = slice_glue_plate(ctx, record_in, colored_sha, row, files_in[row["file"]],
                                glue_assembly, pieces[row["file"]], glue_required)
        plates[done["record"]["folder"]] = done["record"]
        files.update(done["files"])

    template = command_template(len(shells))
    identity = {"algorithm": COLORSLICE_ALGORITHM, "colorflat_id": record_in["colorflat_id"],
                "colored_record_sha256": colored_sha, "face": face,
                "faces": {f: face_ids[f] for f in sliced},
                "slicer": ctx.slicer_identity(), "profiles": ctx.profile_hashes(),
                "filaments": [f["sha256"] for f in filaments], "command": template,
                "f3": ctx.f3_identity(), "portability": port_identity,
                "glue_plates": {name: p["slice_id"] for name, p in plates.items()}}
    pinned = ctx.profile_data["filament"]
    z_min, z_max = z_extent(shells)
    preferred, preferred_reason = (choose_face(face_records) if face == "auto" else
                                   (None, f"--face {face}: no face is chosen"))
    record = {
        "schema": COLOR_RECORD_SCHEMA, "tdmg_version": __version__,
        "algorithm": COLORSLICE_ALGORITHM,
        "colorslice_id": _sha(canonical_json(identity)),
        "links": {"colorflat_id": record_in["colorflat_id"],
                  "colored_record_sha256": colored_sha,
                  "model_3mf_sha256": _sha(model_3mf),
                  "palette_sha256": _sha(files_in[PALETTE_NAME]),
                  "colors_id": record_in["identity"].get("colors_id"),
                  "selection_id": record_in["identity"].get("selection_id")},
        "params": {"face": face, "timeout_s": ctx.timeout,
                   "prusaslicer_timeout_s": ctx.prusa_timeout,
                   "thickness_mm": (record_in["identity"].get("params") or {}).get(
                       "thickness_mm"),
                   "z_mm": {"min": z_min, "max": z_max, "extent": z_max - z_min},
                   "expected_layer_counts": sorted(allowed)},
        "slicer": ctx.slicer_record(),
        "command": template,
        "filament_map": fmap,
        "filaments": {"note": FILAMENT_NOTE, "pinned_sha256": _sha(pinned),
                      "profiles": [{k: v for k, v in f.items() if k != "bytes"}
                                   for f in filaments]},
        "model_3mf": {"file": MODEL_3MF, "sha256": _sha(model_3mf),
                      "check": model_check.as_dict(),
                      "note": "the file to print from, face up: open it in Bambu Studio, "
                              "turn it over there when the face to print is down, and give "
                              "each color the filament in filament_map; \"print\" gives "
                              "the full instructions"},
        "inherited": {"required": sorted(inherited_required),
                      "note": "every AMS body's checks and the AMS assembly's from "
                              "colored.json, minus F6.slicer; F3.thin_regions is "
                              "information only"},
        "portability": port_section,
        "faces": face_records,
        "glue": {"built": glue["built"], "reason": glue.get("reason"), "plates": plates,
                 "route": glue_route(plates) if glue["built"] else None},
        "verdicts": {**{FACE_FOLDER[f]: face_records[f]["verdict"] for f in sliced},
                     **{name: p["verdict"] for name, p in plates.items()}},
        "preferred_face": preferred, "preferred_face_reason": preferred_reason,
        "print": print_instructions(face, preferred, face_records),
        "outputs": {name: _sha(data) for name, data in files.items()},
        "environment": {**environment(), "platform": platform.platform()},
        "review": COLOR_REVIEW,
    }
    store(record, out_dir, files, create_folder, subfolders=True)
    return record

