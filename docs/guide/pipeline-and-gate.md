# Pipeline and gate

The full design is in [the plan, section 4](../PLAN.md#4-pipeline-stages-and-the-gate-contract). This page is the short version.

## Stages

| Stage | What happens |
|---|---|
| S0 Intake | Load and hash the image; read the job: print type, target size in mm, printer, filaments, optional plain-language interpretation |
| S1 Perception | Resolve subject/exclusions, show an editable cutout preview, save the mask and report unresolved instructions; optionally estimate depth. Machine learning, fenced and cached |
| S2 Base geometry | Build the shape: extrude a flat outline, build a height grid, or generate 3D |
| S3 Normalize | One explicit image-to-model transform (origin, scale, Y flip), units, target size, orientation, triangle budget |
| S4 Entry gate and repair | Make the geometry valid before any boolean operation; repair from least to most destructive |
| S5 Features | Add bases, loops, text, joints, connectors, cuts. After scaling, so clearances stay absolute |
| S6 Color | Assign colors in the way the print type needs |
| S7 Package | Write a portable 3MF (standard format, colors not slots), plus STL on request, with stable IDs |
| S8 Final gate | Read the written file back and run every required check |
| S9 Slicer check | Slice headless with a pinned slicer and profile; check the result |
| S10 Manifest | Record verdicts, evidence, assumptions and file hashes |

## What "printable" means

The [input interpretation](input-interpretation.md) step (`tdmg select`) records which
subject the user wants and shows it for review. Geometry checks do not determine that: a
valid solid can still include an unwanted background.

## What exists today

- **`tdmg select`** covers S0 and S1, with explicit controls and no language
  interpretation.
- **`tdmg flat`** covers S2–S4 and S8 for flat (G1) shapes. It:
  - outlines the mask, smoothed by default (`--smooth-px 0` gives the exact pixel
    outline), and transforms it to millimetres;
  - removes slivers and specks by the cleaning rules (`flat.sliver.opening_width`,
    `flat.island.min_square_side`, both untested hypotheses);
  - extrudes the shape and writes `model.stl`, `outline.png` and the record `DIR/flat.json` (`--out DIR`);
  - gates the bytes it writes, with F1, F2, `F3.thin_regions` (measured; always
    UNKNOWN), F4, F5 and the placeholder `F6.slicer` (always UNKNOWN).

  Its verdict is therefore always NOT CERTIFIED. Exit code 0 means only that no check
  failed; 1 means a check failed (files written); 2 means an input or I/O error.
- **`tdmg slice`** covers S9 (see below). It judges thin features from the G-code and
  replaces the placeholder F6 check with measured ones. It also slices a
  `tdmg flat --colors` folder, each color on its own filament (see "Slicing a colored
  folder").
- **`tdmg colors`** is the first half of S6 for flat multicolor (R2; see below). It
  writes a color plan for review.
- **`tdmg flat --colors`** builds the plan's colored bodies as STL files, for an AMS
  print and for a glued print, and writes the AMS bodies as one multicolor `model.3mf`
  (see below). `tdmg slice` slices them (see "Slicing a colored folder").
- **`tdmg strip`** builds, gates and slices two calibration test strips, for the glue
  clearance and the skin depth, and writes a form for the owner to fill in after printing
  (the last section).

**Jobs (2026-11-16, restructure Task 6).** `tdmg job new NAME --class C --image PATH`
starts a job: it makes `jobs/NAME/` (git-ignored), copies the image (and an
owner-corrected `--mask`) to `jobs/NAME/source/`, and writes `job.yaml`. The file names
the output class and the recipe it resolves to (`--colors` for the multicolor one), the
source image's SHA-256 and origin (`--origin photo|drawing|generated|unknown`; for a
generated image, what the owner knows of its prompt, generator and so on, else
`unknown`), and every stage's parameters. A parameter left at null takes the stage
command's own default; `--width-mm` and `--thickness-mm` have no default and may be left
unset for now. A class with no usable recipe, an existing job, and an image that
`tdmg select` cannot read are refused. Outside a source checkout, give `--jobs-dir`. A
`--jobs-dir` inside a git work tree must be one git ignores: `job new` (and `job set
select.mask=PATH`) asks `git check-ignore` about each source file it would write, and
refuses with nothing written when one is not ignored (or is tracked).

**Running a job (restructure Task 7).** `tdmg job set NAME STAGE.KEY=VALUE ...` changes
parameters (for example `flat.width_mm=60`, `"select.keep_at=[[470, 470]]"`,
`"colors.merge=[[1, 2]]"`, `null` to go back to the default); values are read by the same
strict YAML rules as `job.yaml`. `--text STAGE.KEY WORDS` stores WORDS as text exactly as
given, with no YAML reading, so backslashes, quotes, colons and line breaks stay as they
are: use it for the owner's words (`--text select.instructions 'THEIR WORDS'`). A
parameter that does not take text refuses it. `select.mask=PATH` copies a corrected mask into
`source/` (`select.mask=none` removes it). `tdmg job run NAME --slicer-dir DIR
[--prusaslicer-dir DIR]` runs each stage into `jobs/NAME/<stage>/`, calling the same
functions with the same arguments as the stage commands above, so the files are the same
as a run by hand (except the time of slicing in the G-code and its hashes). A stage runs
again only when its folder has no record or its input key changed: the SHA-256 of its
parameters, of the upstream records it reads, its algorithm id, the code fingerprint, the
rule values and the profiles it uses (and, for `select`, the image and mask hashes), kept
in `jobs/NAME/state.json`. The code fingerprint is the SHA-256 of every `.py` file of the
`tdmg` package and of the checkout's `uv.lock` (key schema `tdmg.jobkey/3`), so any change
to tdmg's code or locked dependencies, even one that keeps the algorithm id, makes every
stage stale and the next `job run` runs it again; a rerun that writes the same bytes keeps
the confirmations current, since they are bound to file hashes. A dependency installed
outside `uv.lock` is not seen. A changed parameter reruns that stage, and each later stage
whose input record changed. A stage whose record names another algorithm, or whose links
do not match the upstream records, is stale too; `--rerun STAGE` runs a stage again
anyway. While `job run` or `job set` works on a job it holds `jobs/NAME/.lock`.
`state.json` also holds the SHA-256 of each stage record as `job run` wrote it, so a
hand-edited record (a `slice.json` changed to say PRINTABLE, for example) makes its stage
stale. `state.json` is the same for the same job except that hash for `slice.json`, which
holds the G-code hashes. A stage is done only while every file its record's `outputs`
lists is there with that SHA-256: a deleted or hand-edited output (`flat/model.stl`, a
G-code file) makes the stage stale, and `job run` makes it again. `job status` also checks
the source image and mask against `job.yaml`: a changed or missing source makes `select`
stale, saying why, and `job run` refuses until it is put back. These checks guard
against accidental edits and edits by an agent or tool, not against an adversary:
`state.json` and `job.yaml` are plain files. A rerun goes into `<stage>.new/`
and replaces the old folder only once its
record is written, so a failed rerun keeps the old results. The run stops at a required
parameter not set, at a stage that fails, and after a color plan that is not ready; it
then prints one line per stage (done, stale or not run, with the verdict) and what waits
for the owner (parameters to set, `preview.png` and `regions.png` to check). `tdmg job
status NAME` prints the same without running. For the colors stage, the five keys `tdmg
colors` takes as flags are passed as flags, and the six it takes only from its config
file (`outline_color`, `merge`, `outline_width_mm`, `thin_lines`, `line_width_mm` and
`gap_width_mm`) through a config file holding only the ones set, so `colors.json` records
them with source `config` (details in `src/tdmg/job_runner.py`). A width key set for a
`thin_lines` mode that does not use it gets a `note:` line from `job run` (see "Color
plans").

**Confirmations (restructure Task 8).** `tdmg job confirm NAME --subject
selection|colors|print --owner-said TEXT` records the owner's own words, verbatim, in
`job.yaml` (schema `tdmg.job/2`; `tdmg.job/1` files are still read and become `/2` at
their next change). Only words the owner gave are passed; empty words are refused. Each
entry holds the subject, the words, the date (`--date YYYY-MM-DD`, the owner's local
date; default today), the job revision and the SHA-256 of each covered file, hashed from
disk: `select/selection.json` and `select/preview.png`; `colors/colors.json` and
`colors/regions.png`; for `print`, the printable files of the route (`--route`: `single`
for R1, `flat/model.stl`; `ams` for R2, the default, `colored_flat/model.3mf` and
`palette.json`, with the `--face up|down` the owner printed, which is required; `glue`,
every glue plate). A print entry also holds the slice record's identity (`slice_id` or
`colorslice_id`, not `slice.json`'s bytes, which change with the G-code timestamps) and
the verdict of each printed file. `confirm` refuses: a stage not done (`print` needs
every stage), a color plan that is not ready, a file that differs from the one its
records name (the stage record that made it, and for a printable file the slice record's
links), a face that was not sliced, and a verdict that is not PRINTABLE unless
`--accept-not-certified` is given, which is then recorded. `--date` is checked against
this machine's date. A print confirmation is not permission to purge the job: `tdmg
finish` asks the owner for that separately. Entries are only ever added by tdmg's own
writes (`job set` and `confirm` cannot change or remove one); a hand edit of `job.yaml`
can still remove or reword entries, and `jobs/` is not in git, so `tdmg finish` copies
the confirming entry verbatim into the library. Words recorded wrongly are corrected with
`tdmg job confirm ... --corrects N`: the new entry records `corrects: N`, entry N is kept
as it was and reads "STALE (corrected by confirmation M)", so `finish` neither chooses it
nor copies it as the owner's words (it stays in the library's `job.yaml`, with the
correction). An entry is corrected once; correct the correction instead. `job status` and `job run` hash
the covered files again each time and show each confirmation as current or stale (a
covered file changed, went missing or cannot be read, or the slice identity or a verdict
changed); a rerun that writes the same bytes leaves it current. A current confirmation
whose stages are stale reads "current (stages stale: a rerun decides)", and a print on
another face than tdmg chose reads "printed face X; tdmg chose Y".

**Finishing a print (restructure Task 9).** `tdmg finish NAME --public yes|no
--purge-owner-said TEXT [--confirmation N] [--dry-run] --slicer-dir DIR
[--prusaslicer-dir DIR]` moves a confirmed print into the library, `prints/NAME/`, and
then deletes `jobs/NAME/` (code: `src/tdmg/library.py`). The steps: (1) the name is a job
name, no folder on the way is a symlink or junction, the job and `prints/` do not
overlap, and `prints/NAME` does not exist yet; the job's lock is held throughout. (2)
Every stage is done and current; the print confirmation is current (the only one, the
latest of several with the same route and face, or `--confirmation N` when they differ);
the git tree is clean outside `jobs/` and `prints/`, since the commit pins the code; and
when `prints/` is inside a git work tree, git ignores every path the source files and
(with `--public no`) the private printable files would be written to, in the staging
folder and in the entry (`git check-ignore`; a tracked path is not ignored). The
checkout's own `prints/` is ignored there by `.gitignore`; another `--prints-dir` inside
the checkout is refused before anything is copied. A leftover `prints/.staging-NAME/` from
an interrupted run is removed only after these checks pass, and only when it holds
nothing but what `finish` writes there; otherwise `finish` names what else is there and
deletes nothing. (3)
`prints/.staging-NAME/` gets `job.yaml`, `source/` (the image and its mask), the
confirmed route's printable files only, `provenance.json` (commit, `uv.lock` hash, code fingerprint, Python,
platform and library versions, the rules the records name with their kind and
validation, profile and slicer pin hashes, algorithm ids, every check result and verdict,
and every current print confirmation verbatim) and `card.md` (what to print and how,
filaments, size, layers, the historical verdict and its warnings, what was not checked,
the owner's words and the public answer). (4) The job is rebuilt in a scratch folder from
`job.yaml` and `source/` only, and every file of every stage folder is compared with the
job's: only the slicers' timestamp line of each G-code and `slice.json`'s hashes of those
G-code files may differ, the fields measured in
`research/verification/2026-11-16-repeatability/README.md`; the rebuilt slice identity and
verdicts must equal the confirmed ones, so a hand-edited verdict is caught. A difference
stops `finish` (exit 1) with nothing published or deleted. (5) The printable files go to
`files/` (tracked) or, with `--public no`, `private/` (git-ignored, like `source/`). (6)
`STAGED` (the SHA-256 of every staged file) is written and the staging folder renamed to
`prints/NAME`; `purge.json` (the owner's words, the date and every file of the job with
its SHA-256) is written, then `COMPLETE` (the SHA-256 of every other file) last. (7)
Before anything is deleted, also when resuming, the entry must pass `tdmg library check`'s
own validator (below) with its `source/` and `private/` present, and so be this job's
(checked against `purge.json`: provenance, printable files, stage-record hashes,
`job.yaml` and source). Then `jobs/NAME/` is renamed to `jobs/.purging-NAME/` (on Windows
this fails at once if a program holds a file in it open), checked to hold exactly what
`purge.json` lists (a file added since: renamed back and refused), and deleted without
following links. A folder finish cannot read stops it before anything is deleted. Files
the library does not keep that are not stage outputs, `job.yaml`, `state.json` or
`source/` (notes, say) are named first; `--dry-run` names them too. `--dry-run` does steps
1 to 4 and says what 5 to 7 would do, changing nothing; given `--purge-owner-said`, it
checks the words and prints them back ASCII-escaped, as `purge.json` would hold them, so
they can be checked first. The real run prints them again before it writes `purge.json`. After an interruption, run the
same command again: it continues where it stopped, never publishes twice, and deletes
nothing unless `prints/NAME/COMPLETE` verifies and the entry is this job's. A resumed
run before `COMPLETE` is written (the publish happened, `COMPLETE` did not) writes
`purge.json` again with its own `--purge-owner-said` words. Once `COMPLETE` is written it
covers `purge.json`, whose words are the ones the deletion is recorded with: a resumed run
given other words refuses, deleting nothing. `tdmg job new`
refuses a name whose tombstone exists, and a name already in the library (`--prints-dir`,
default the checkout's `prints/`, even with `--jobs-dir`; outside a checkout it says the
library was not checked). A known limit: a file written into `jobs/.purging-NAME/` after
the final check and before the deletion is deleted without being listed; nothing else
knows that path while it exists, and `job new` refuses the name.

The first real run, with the pinned slicers, was Roadie (outline dropped) on 2026-11-17:
the rebuild matched, `prints/roadie-drop/` was published (public) and the job purged;
`library check` was ok and `library verify` identical
(`research/verification/2026-11-17-first-finish/`). Library entries are stored without
line-ending conversion (`.gitattributes`: `prints/** -text`): with Git for Windows'
default `core.autocrlf=true`, a text checkout changed the entry's text files and `check`
called a fresh clone's entry damaged.

**Checking the library (restructure Task 10).** `tdmg library check [NAME]` checks every
entry of `prints/` (or one): `COMPLETE` is present and in form, every file is the one it
lists (SHA-256), no listed file is missing and no unlisted file or folder is there;
`STAGED`, `purge.json`, `provenance.json` and `job.yaml` agree with `COMPLETE` and with
each other: the confirmation `provenance.json` names is the entry of `job.yaml` with that
number (words, files, verdicts), not corrected by a later one, and so is every print
confirmation it lists, each current when the print was finished; the covered files are
not empty, and the printable files are exactly the covered ones, in `files/` when it says
public and `private/` when not; `purge.json`'s words are not blank. `source/`
and `private/` are git-ignored, so a fresh clone has neither: one of them missing entirely
is a note ("source unavailable", "private files unavailable"), not damage, and the exit
code stays 0, since that is the normal state of a clone. Give `--require-private` after
copying `prints/` to another machine, where they should have come along: then a missing
one is exit 1. A file in them that is missing or different is damage. An entry without
`COMPLETE`, a leftover `prints/.staging-NAME/`, or an entry whose job (or its tombstone)
is still in `jobs/` is incomplete: an interrupted `finish`; run `tdmg finish NAME` again.
A file the operating system adds when a folder is opened or copied (`.DS_Store` from the
macOS Finder, `._*` AppleDouble files on FAT, exFAT or network drives, `Thumbs.db` and
`desktop.ini` from Windows Explorer) also makes the entry damaged, since it is not the
entry's; the message names it and says that deleting it is safe. Check catches damage
and accidental edits, not deliberate ones: an edit with `STAGED` and `COMPLETE` both
written again to agree passes, and only git history (or `verify`) shows it.
Exit 1 on damage or an incomplete entry; 2 when it cannot check. `tdmg library verify NAME
--slicer-dir DIR [--prusaslicer-dir DIR]` runs the entry's `job.yaml` and `source/` again
under the current code and rules, in a scratch folder, and compares it with
`provenance.json`: every stage done, each stage record's SHA-256 (for `slice.json`, with
its G-code hash fields masked, and each G-code file without its timestamp line: the
rebuild's allowance, which `finish` records; an entry without those hashes cannot be
compared in full and is a difference, exit 1, "the comparison is incomplete"; a G-code
line that only looks like the marker standing for a timestamp does not match one), each
stage's algorithm, verdicts and
checks (status, rule, threshold), the slice identity, and the confirmed printable files
(by SHA-256, so byte for byte) and their verdicts. The stages' other files and the
checks' measured values cannot be compared (the library does not keep them), and it says
so. A stage that fails is a difference (exit 1): "refused by the current code", or
"failed (possibly the environment)" for an I/O or slicer error; a pinned slicer that cannot
be used on this machine, or a temporary folder inside `prints/` or `jobs/`, is exit 2. It also lists what changed since the historical run: code commit, versions,
the code fingerprint (when the entry records it), libraries, rules (with each changed
value), algorithm ids and profiles, and whether
PrusaSlicer was configured then (the slice results depend on it). It writes nothing into
`prints/` and never rewrites the historical verdict. Exit 0 when identical, 1 when it
differs (information, not an error), 2 when it cannot run (the entry does not check, the
source is not on this machine, or a stage cannot run).

There are no loops or bases yet. The only 3MF output is the multicolor `model.3mf`.

Every check returns **PASS**, **FAIL**, or **UNKNOWN**, with the measured value, the threshold, and the rule it came from. A check that cannot be measured is UNKNOWN; it never passes silently. Each recipe declares the checks it requires. The verdict is **PRINTABLE** only if all of them pass. Otherwise it is **NOT CERTIFIED**, with the reasons.

| Family | What it checks |
|---|---|
| F1 Format and topology | Closed, manifold, consistently oriented, no pinched vertices, positive volume (`format.3mf.edge_manifold`, `format.3mf.consistent_orientation`, `gate.topology.vertex_manifold`); self-intersection is a warning (`format.3mf.self_intersection_is_warning`) |
| F2 Scale and fit | Units, target size, fits the A1's 256 mm build volume, numbers in a safe range |
| F3 Printability geometry | Thin walls, small features, overhangs, trapped supports, stability |
| F4 Structure-specific | Joint clearances, body count, connector fit, color regions |
| F5 Resources | Triangle count (`slicer.orca.max_triangles_per_plate`), file size |
| F6 Sliced output | Two slicers, OrcaSlicer and PrusaSlicer, accept the file and produce the expected objects; for 3MF their readers must differ |

If no slicer is installed, F6 is UNKNOWN, so nothing can be PRINTABLE. Without
PrusaSlicer (`--prusaslicer-dir` or `TDMG_PRUSASLICER_DIR`), `F6.portability` is UNKNOWN,
so the verdict is NOT CERTIFIED.

**`tdmg slice` (S9, 2026-11-10)** slices a `tdmg flat` output with a pinned,
hash-verified OrcaSlicer 2.5.0 and the Bambu A1 profiles. It replaces the placeholder
with measured F6 checks:

- **F6.slicer_exit:** the decoded exit code.
- **F6.gcode_present:** the slicer wrote G-code.
- **F6.layer_count:** the layer count matches the expected count. This catches a
  truncated print; an open mesh slices with exit 0 to a fraction of its layers.
- **F6.single_object:** one object in the slicer's statistics.
- **F6.portability (2026-11-11):** a second pinned, hash-verified slicer, PrusaSlicer
  2.9.7, must read `model.stl` as modelled and slice its full height. `--info` must report
  a manifold mesh with no open edges, the record's part and facet counts, its sizes and
  its volume within derived float bounds. `--export-gcode`, with the bed, nozzle, layer
  and filament settings taken from the pinned A1 profile (every other setting is
  PrusaSlicer's default, so this is not the A1 print process), must write a complete
  G-code with the expected layer count and Z heights, and with extrusion on every layer
  at that layer's height. That shows plastic is laid on every layer to the top, not that
  each layer is fully printed. Its exit code 0 alone is not trusted: an
  outside-bed part exits 0 with no G-code, and an open mesh exits 0 with a truncated one.
  Both slicers read STL with the same library (admesh), so for STL this shows that a
  second slicer accepts the file; it does not show that an independent reader agrees.
  PrusaSlicer's output is kept as `prusaslicer.portability-only.gcode.txt`. It is
  generic G-code, not for the A1: **never print it.** Each PrusaSlicer run is limited by
  `slicer.prusa.timeout_s`. `--skip-tree-check` skips the full install check for both
  slicers and caps the verdict at NOT CERTIFIED.

It also measures F3 from the G-code (the thin-wall policy the owner approved,
`docs/plans/2026-11-10-thin-wall-policy.md`). Each extruding move is modelled as a
"bead", a line of its stated width with round ends, and the printed footprint of every
layer is compared with the model's section at that height:

- **F3.printed_connectivity:** on every layer, the printed parts and holes match the
  model's one to one. A narrow connection the slicer drops FAILs it.
- **F3.edge_coverage:** every model-edge sample is within `acceptance.dimension.tolerance`
  (0.2 mm) of printed plastic; on the first layer the allowance adds the profile's
  elephant-foot compensation (0.075 mm, so 0.275 mm).
  - **Sampling:** the edge is sampled every 0.05 mm. The distance to plastic changes by
    at most the distance moved, so between samples the true gap is at most 0.025 mm more
    than the largest sample.
  - **Near-passes are settled** (`slice-6`, 2026-11-16, the owner's decision; plan
    `docs/plans/2026-11-16-face-down-default.md`). A layer whose samples are all within
    the allowance, but the largest within 0.025 mm of it, was UNKNOWN ("within sampling
    uncertainty"). Now its samples are refined:
    - two neighbouring samples on one straight piece of edge, gaps d_a and d_b, s apart,
      leave at most (d_a + d_b + s) / 2 between them;
    - each pair whose bound is over the allowance is split at its midpoint, which is
      sampled, again and again, down to 0.001 mm. This floor is a stopping choice: a
      pair still open there leaves the layer UNKNOWN, so it cannot give a wrong verdict.
      It matches the G-code's 0.001 mm coordinate step (3 decimals), but a finer floor
      could settle some cases it leaves UNKNOWN;
    - a new sample over the allowance FAILs the layer; every pair's bound within it
      PASSes it; a pair still open at 0.001 mm leaves it UNKNOWN.

    The record lists `refined_layers` and the largest pair bound, and the note says what
    refinement settled. Other layers are judged as before. `F3.edge_overprint` is not
    refined: its samples cover an area, which needs another method.
- **F3.edge_overprint:** the reverse. No printed plastic lies farther than the same
  allowance outside the model.

**The placement:** the model is measured where OrcaSlicer puts it, centred on the plate.
R1 does not know the quarter turn, so every turn is scored and the best is used. Turns
whose scores are too close to tell apart (within the scores' sampling bound) are all
possible placements, and each check is resolved on its own: a check on which they all
agree keeps that status; a check on which they differ is UNKNOWN ("placement
ambiguous"). Before 2026-11-16 one disagreeing check made all three UNKNOWN; the Codex
review of that day (finding 1) showed this could erase a connectivity FAIL that held on
every turn.

G-code the analysis does not understand gives UNKNOWN, never PASS. These checks hold
only for the pinned OrcaSlicer 2.5.0 A1 profile, do not judge strength, and keep sharp
corners strict (a corner sharper than about 62° can fail coverage). `F3.thin_regions`
from the flat record is carried along as information only.

The slice verdict requires every check of the flat record except `F6.slicer` and
`F3.thin_regions`, plus the F3 and F6 checks above. With both slicers, the owner's
Roadie and Oddie (60 × 3 mm, smoothed) are **PRINTABLE** (2026-11-11, and again after
the float64 blur of flat-3; `research/verification/2026-11-11-prusaslicer-windows/`).
They are PRINTABLE again with the fixed A1 profile (`slice-5`, 2026-11-13, next section).

### The A1 profile and the G-code reader (`slice-5`, 2026-11-13)

- **What was wrong:** the A1 machine preset has an `include` key. It names five template
  presets: the start, end, time-lapse, filament-change and layer-change G-code. The
  flattener followed only `inherits`, so the flat `machine.json` held the generic G-code
  of the parent presets. Its start G-code had 577 characters and did not load the AMS.
- **The fix:** `scripts/setup_orcaslicer.py` now resolves `include` as OrcaSlicer 2.5.0
  does, read from its source at tag v2.5.0. A preset is its parent's resolved settings,
  then each included template in the order listed, then the preset's own keys. Every
  template file is pinned by hash, and a template that does not match the pin is
  refused. The start G-code is now the A1's own: 12,310 characters, with the AMS load
  (`M620`). `--profiles-only DIR` flattens the profiles again for a verified install.
- **The label:** the slice algorithm is now `slice-5`, so a `slice_id` made with the
  old profile differs from a new one.
- **The firmware G-command rule:** the A1 G-code holds Bambu firmware commands that are
  not moves, such as G392 and G39.3. `tdmg.printed` accepts only the ones the pinned A1
  template writes: G392, G380, G39, G39.3, G39.4, G29.2, G29.4 and G2814
  (`FIRMWARE_G_COMMANDS`). It accepts them in two places only:
  - in FEATURE "Custom" (the start and end code);
  - in the time-lapse code that runs at each layer change, between the template's
    `; SKIPPABLE_START` and `; SKIPPABLE_END` lines. Such a block may not extrude.

  After a firmware command, the head position is unknown until the next absolute X, Y
  and Z. Any other G-command outside the reader's list is refused everywhere, so the F3
  checks are UNKNOWN, never PASS.
- **The R1 re-runs:** Roadie and Oddie are PRINTABLE, with the same F3 numbers as on
  2026-11-11. The slicer's time estimate is longer with the fixed profile (Roadie
  471.9 → 866.7 s, Oddie 484.2 → 876.1 s), and its weight estimate is 0.025 g lower.
  Record: `research/verification/2026-11-13-a1-profile-include/`.
- **The print message:** when the verdict is PRINTABLE, `tdmg slice` says: "slice
  model.stl in Bambu Studio to print; plate_1.gcode is for checking only (tdmg's G-code
  is not yet printed or compared with Bambu Studio's own slice); …".

### What PRINTABLE means for you

PRINTABLE means: every check this project requires passed, for this exact file, with
these exact slicer versions and the A1 profile. To print, open `model.stl` in Bambu Studio
and slice it there; `tdmg slice` says so. `plate_1.gcode` is for checking only: no G-code
from `tdmg` has been printed or compared with Bambu Studio's own slice, and until
2026-11-13 the pinned A1 profile lacked the A1's own start, end and filament-change G-code
(`research/verification/2026-11-13-a1-profile-include/`). PRINTABLE is a strong "nothing
we know how to measure is wrong", not a promise:

- **Size accuracy is not proven.** The 0.2 mm tolerance in `acceptance.dimension.tolerance`
  is a hypothesis until a print is measured with calipers.
- **Strength is not judged.** A thin part can print and still snap.
- **Other settings are not covered.** A different printer, nozzle, material profile or
  slicer version is outside what was checked.

The slicer does not validate meshes, so F1 still guards topology. When any required
check FAILs, the G-code is written as `plate_1.gcode.failed` instead of `plate_1.gcode`;
do not print it. The record is `DIR/slice.json`; it links back to the flat record
by hash. Exit codes are as for `tdmg flat`, with a missing or unverified slicer
counted as exit 2.

Setup is explicit and Windows x64 only: `uv run python scripts/setup_orcaslicer.py
--dest artifacts/tools/orcaslicer-2.5.0` downloads and hash-checks the pinned release
and flattens the A1 profiles, resolving each preset's `inherits` and `include` as
OrcaSlicer 2.5.0 does (`--verify-only DIR` rechecks an install; `--profiles-only DIR`
flattens the profiles again for a verified install). Then pass
`--slicer-dir DIR` or set `TDMG_ORCASLICER_DIR`. Every run re-hashes the whole app
folder unless `--skip-tree-check` is given, which is recorded. `--timeout-s` overrides
`slicer.orca.timeout_s`.

## Color plans (`tdmg colors`, 2026-11-11)

`tdmg colors SELECTION_DIR --width-mm W --out DIR` reads a verified `tdmg select` folder
and suggests a palette for a multicolor print (attribute page:
[C2 one body per filament](../print-types/attributes/color-multi.md)). Review its preview
before any geometry is built.

**What it does, in order:**
1. It extracts `extract` colors (default 6, `color.extract.default_count`) inside the
   mask, with k-means in CIELAB. The same input always gives the same palette.
2. It finds the cartoon outline color (`color.outline.thin_share`). By default
   (`outlines: drop`) the outline pixels go to the nearest other color; wide dark areas
   such as a pupil stay (`color.outline.keep_area_width_ratio`). With `outlines: keep`
   the lines are redrawn as one even band, `outline_width_mm` wide (default
   `color.outline.keep_width`, 0.5 mm), along the drawing's lines and the outer edge.
   With `outlines: trace` the outline pixels go as under `drop`, and the line is traced
   later, on the fine map (step 7).
3. It applies the merges you chose (`merge`). It flags likely shade pairs
   (`color.shade.max_hue_diff_deg`, `color.shade.min_chroma`) but never merges them
   itself.
4. It removes regions too thin or too small to print, with R1's
   `flat.sliver.opening_width` and `flat.island.min_square_side`.
5. It smooths all region borders together (`edges`: `smooth`, the default, `furry` or
   `exact`).
6. Thin drawn lines (`thin_lines`; see "Thin drawn lines" below): under `remove`, the
   default, nothing more happens, and cleanup (step 4) has already removed them. Under
   `widen` or `gap`, the lines were found on the extracted colors (before steps 2 to 4),
   and they are now drawn (`widen`) or cut as grooves (`gap`) on the smoothed fine map,
   after cleanup and smoothing, so cleanup's `flat.sliver.opening_width` does not erase
   them.
7. Under `outlines: trace` only (see "Traced outline" below): the drawn line is traced
   from the image on the smoothed fine map, thickened evenly, and cleaned up there.

**Settings:** command-line flags override a YAML file given with `--config`, and the file
overrides the rules and the printer profile. Unknown keys and values are refused. The
keys are `colors` (the most colors in the final palette; default 4, the AMS lite's
slots), `extract`, `edges`, `base` (`auto` is the largest color), `outlines` (`drop`,
`keep` or `trace`), `outline_color` (`auto`, `none`, or a list of extraction indices such as `[3]`), `merge` (a list of
`[from, into]` extraction indices), `outline_width_mm`, `thin_lines` (`remove`, `widen`
or `gap`), `line_width_mm` and `gap_width_mm`. The last six are config-file keys only;
there is no flag for them. For example:

```yaml
colors: 4
outlines: keep
merge: [[4, 1]]   # fold extracted color 4 into color 1
```

**Thin drawn lines** (`thin_lines`; designs `docs/plans/2026-11-19-widen-lines-design.md`
and `docs/plans/2026-11-22-gap-lines-design.md`). A thin line drawn inside one other
color, such as the red lines on `roadie-thanksgiving`'s brown turkey, is narrower than
cleanup's floor, so by default it is lost. The three modes:
- **`remove`** (the default): cleanup removes the line; its pixels go to the color around
  it. The record is the one from before the setting existed.
- **`widen`:** each line is drawn in its own color at `line_width_mm` (default the rule
  `color.lines.width`, 0.41 mm), inside the color around it (its host). The width must
  be above `flat.sliver.opening_width` (0.4 mm). **Do not expect a colored line this
  thin to print.** The owner's print of `roadie-thanksgiving` at 0.41 mm, face up, left
  an open, dark groove where each red line should have been, not a red line
  (`research/verification/2026-11-22-thin-line-print/README.md`). The required check
  `F3.line_coverage` FAILs such lines (see "Slicing a colored folder").
- **`gap`:** each line is cut out of the colored skin as an empty groove,
  `gap_width_mm` wide (default the rule `color.lines.gap_width`, 0.41 mm) and as deep
  as the skin (`color.skin.depth_mm`), with the base body below it. No plastic is
  printed in the groove, so the groove itself is the border line. This is the way to get
  a border line: it is what the owner's print showed, and the owner liked it as a border.
  The width only needs to be above 0: a groove holds no plastic, so cleanup's floor does
  not apply to it. One print at 0.41 mm, face up, is the only evidence for this width;
  how deep the printed groove came out was not seen.

Both `widen` and `gap` find the lines the same way: a thin, elongated piece of one
extracted color that lies inside one other color, by the six rules `color.lines.*`
(`host_share`, `min_elongation`, `loop_path_factor`, `run_tolerance`, `close_reach`,
`ridge_smooth`). The search runs at the mode's width (`line_width_mm` or
`gap_width_mm`), so the width also sets which lines are found: a width far from the
drawn lines' width finds none, and a gap plan then says so in a `warning:` line. A line
found is recorded but not drawn or cut, with the reason, when its host ends in no final
color, when it would change no pixel, or (under `widen` only) when its own color ends in
no final color or in the same final color as its host after a merge.
Under `gap`, a color used only by the lines leaves the palette, because the lines went to
their host in cleanup. Each mode records only its own width key. A width key set for the
other mode (or under `remove`) is accepted, left out of the record, and named in a
notice: `note: KEY is set but unused: it applies only under thin_lines MODE, ...`
(from `tdmg colors --config` and from `tdmg job run`). In a job:

```bash
tdmg job set NAME colors.thin_lines=gap colors.gap_width_mm=0.41
```

**Traced outline** (`outlines: trace`; design
`docs/plans/2026-12-01-traced-outline-design.md`, built 2026-12-02). This is for a
drawing with a dark line along every color border, in a JPEG or a generated image. There,
`keep` misplaces the line: the soft edges of the JPEG give blend tones of their own, so
the band has gaps or bleeds. Under `trace`:
- The colors stage runs as under `drop`, so `labels.png` holds no line.
- `outline_color` picks the line as under `keep` (`auto` or a list). The line color is
  the core's: the darkest member of the outline family.
- On the fine map, after smoothing, the cutout is blurred (`color.outline.trace_blur_px`,
  0.8 source px, against JPEG noise) and upsampled bicubically. Each fine pixel inside the
  model's outline S takes the nearest of the final colors and the line color, in CIELAB.
  The pixels that take the line color are the drawn line.
- The line is grown on each side by e = max(0, (W − w × mm_per_px) / 2). W is
  `outline_width_mm` (default `color.outline.keep_width`, 0.5 mm). w is the traced line's
  own width at the percentile `color.outline.trace_width_percentile` (5), so w comes from
  the thinnest parts of the line. Every line grows by the same amount, so joins and ends
  stay smooth.
- Only the line is painted over the fine map. The other borders stay as smoothing made
  them.
- The growth stops at the model's outline S, so where the line runs along the model's
  outer edge it can only grow inward and ends narrower than W (0.40 to 0.45 mm at W =
  0.5 mm on `roadie-holiday-ornament`, where OrcaSlicer printed no bead there). So,
  wherever the line touches S's edge, it is widened inward to at least
  `color.outline.trace_edge_width` (0.55 mm), measured from the edge: every fine pixel
  inside S whose nearest outside pixel is one the line touches, within that width (plus
  3√2/2 fine px, so every pixel square within the width is covered), takes the line
  color. It does not spread along the edge into a neighbouring color, and lines inside
  the model keep the approved look. 0.55 mm comes from a software measurement on one
  image (`research/verification/2026-12-01-traced-outline/README.md`, addendum "The
  outer edge"); it is for face up: the face-down first layer needed about 0.70 mm there.
- Then every color is opened at `flat.sliver.opening_width` on the fine map. Pixels the
  opening removes take the color of the nearest kept pixel. A color strip narrower than
  the opening between two lines (a pointed feather tip) becomes line.
- All widths use the plan's scale (`mm_per_px`), so the preview and the model trace the
  same line. The widening at the edge comes before the opening, so `regions.png` shows
  it.

The line color is a palette color and counts toward `colors`. If a final color already
has the core's color (for example a pupil that the drop kept), the line uses that entry.
Otherwise the line is added as the last palette entry, with count 0, because it has no
pixel in `labels.png`.

Refused: `trace` with `thin_lines: widen` or `gap`; an empty outline family
(`outline_color: none`, or `auto` that finds none); a family with no thin pixel; a plan
in which no fine pixel inside the model takes the line color; and `base` set to an added
line entry (it has no area). `outline_width_mm` must be above the 0.4 mm opening, as
in every mode.

Lines drawn thinner than w still grow by too little, and the opening can still remove
them. On `roadie-holiday-ornament` (60 mm, `extract: 4`): w is 10.0 px (0.393 mm) and e
is 1.367 px (0.054 mm), the approved prototype's growth, and no drawn-line point is
missing (`research/verification/2026-12-01-traced-outline/README.md`, addendum). The
colors stage takes about 2 minutes there. With `extract: 6`, a brown fringe color stays
as a 5th color and the plan is not ready; that plan with the brown merged into red was
refused at 3 mm for pinch points (a known issue, not pursued).

**Outputs:** `labels.png` (the region map), `regions.png` (the preview) and the record
`colors.json`, whose `colors_id` hashes every input and setting. The preview shows the
image, the extracted colors with their indices and flags, and the final regions.
- Under `widen`, the preview draws the lines in their color, with a legend row
  (`lines: N drawn at W mm after cleanup (thin_lines: widen); untested in print`).
- Under `gap`, the preview shows the grooves in magenta, a display color only (no
  filament), with a legend row (`gap (no plastic), N lines, W mm (thin_lines: gap)`).
- In both, `labels.png` stays the cleaned map without the lines; `tdmg flat --colors`
  draws or cuts them from the record. The command prints the same legend row.
- Under `trace`, the preview shows the traced fine map, the same map that `tdmg flat
  --colors` builds. The line's palette row says `traced line`, or `traced line (not in
  labels.png)` for an added entry. A legend row gives the line's color, w (in px and mm)
  and its percentile, e, W, the edge width and the opening (`traced line #RRGGBB: width
  ... and 0.55 mm along the model's edge, ... (outlines: trace); untested in print`), and
  the command prints it too. `labels.png` is the drop
  plan's map, without the line.

**The record under `widen` or `gap`:** the schema is `tdmg.colors/5` (a `remove` plan
keeps `tdmg.colors/4`, byte for byte as before). `methods.lines` names the line method
(`inside-one-color-lines/2` under `widen`, `inside-one-color-gaps/1` under `gap`), and
the six line rules are in the identity. The `lines` block holds `width_mm` (the mode's
width setting), `width_px`, the rules' values, notes and `items`, one per line found: its
color and host (extraction indices, hex and final indices), its area, width and length
in pixels, its ridge (the centre line, in half pixels), and whether it is drawn
(`drawn`, under `widen`) or cut (`cut`, under `gap`), with the `reason` when not. A gap
block also has `mode: "gap"` (absent means widen) and `cut_after` in place of
`drawn_after`. `verify_colors` checks the block and rebuilds it with the rest of the
plan, so a gap record never passes as a widen one, or the reverse.

**The record under `trace`:** the schema is `tdmg.colors/6`, and `methods.trace` is
`traced-outline/3` (`/2` had no edge widening; such a plan is refused and must be made
again). The identity adds four rules: `color.outline.trace_blur_px`,
`color.outline.trace_width_percentile`, `flat.smooth.sigma_px` (which sets the outline S
that the line is clipped to) and `color.outline.trace_edge_width`. The `trace` block
holds the values the trace runs with: `line_index`, `line_hex`, `core` (its extraction
index), `appended`, `traced_width_px` (w), `width_percentile`, `traced_width_mm`,
`width_mm` (W), `grow_mm` and `grow_px` (e), `blur_px`, `opening_px`, `edge_width_mm`
and `edge_width_px` (the edge width in mm and in source px), the four rules' values, and
notes.
`verify_colors` rebuilds the block and computes w again; it must be the same exactly.

**Exit codes:** 0 means the plan is ready. 1 means the files are written but more colors
remain than `colors` allows; choose merges from the preview and run again. A plan that is
not ready cannot be built. 2 means an input, config or I/O error.

**Checking a plan:** `tdmg.colors_verify.verify_colors` reads a plan back with its
selection folder (about 1.4 s for the owner's Oddie on the PC). It checks the record's
own consistency, the printer's color cap and that the recorded rule values are today's.
Then it runs the plan again from the selection and the recorded settings. The labels must
come out the same, and so must every record field that can be rebuilt (floats to 1e-9,
everything else exactly). So hand edits to the labels or to those fields are refused,
even with the hashes updated. Not rebuilt: the preview image (only hashed), and these,
which are checked in form only: the software versions, where each setting came from, the
config file's hash, and which colors vanished in smoothing. A plan made on a machine whose
results differ is refused too; the owner-image results are measured on the Windows PC only.

**Not proven:** the plan's color rules are untested hypotheses set from two images (the
line rules from one), except `color.lines.gap_width`. That one rests on a single print:
`roadie-thanksgiving` with `thin_lines: widen` at 0.41 mm, face up, whose lines came out
as grooves. No plan with `thin_lines: gap` has been printed. The two trace rules were
set on one image (`roadie-holiday-ornament`), and no traced line has been printed: how a
0.5 mm black line between colors prints on the A1 is untested.
`color.outline.trace_edge_width` is a software measurement on the same image with the
pinned OrcaSlicer profile, not a print. The prints from color
plans are listed on the [C2 attribute page](../print-types/attributes/color-multi.md).

## Colored bodies (`tdmg flat --colors`, 2026-11-12)

`tdmg flat SELECTION_DIR --colors COLORS_DIR --thickness-mm T --out DIR [--hole-mm D]`
turns a ready color plan into solid bodies (attribute page:
[C2 one body per filament](../print-types/attributes/color-multi.md)).

**What it reads and refuses:** the selection folder and a `tdmg colors` folder made from
it. It checks the plan with `verify_colors` first. It refuses, and writes nothing:
- a plan that `verify_colors` refuses: changed, inconsistent, not ready, made from another
  selection, or with rule values that differ from today's;
- a `--width-mm` or `--printer` other than the plan's (both default to the plan's,
  because the plan's cleanup used that width and that printer's nozzle);
- any `--smooth-px`: the preview you approved drew the outline with
  `flat.smooth.sigma_px`, so the model uses it too;
- a `--thickness-mm` that is not above `color.skin.depth_mm` (0.6 mm), so that there is
  base material under every inlay;
- a `--hole-mm` that is not a finite number of at least `fdm.hole.min_diameter`
  (2.0 mm), and a hanging hole that cannot be placed (see "The hanging hole" below);
  `--hole-mm` without `--colors` is a usage error (exit 2);
- an `--out` folder that is not new or empty.

**What it builds:**
- **AMS version:** a base body over the whole silhouette, and one inlay body per other
  color in the top 0.6 mm. The top is exactly the approved preview; nothing more is
  cleaned.
- **Glue version:** a base with 0.6 mm pockets, and per color the pieces, each 0.6 mm
  thick and `color.glue.clearance_mm` (0.2 mm) smaller than its pocket on every side,
  placed where it sits in the model. A region whose pieces would all be smaller than
  `color.glue.min_piece_side_mm` squared (4 mm²) is folded into a neighbour; smaller
  pieces in other regions are dropped, and the pocket area around them becomes base
  color.
- A plan made with `outlines: keep` and an outline color gets **no glue version**: a
  drawn outline is not realistic to glue on, and the plan does not record which pixels
  are the band. For a glue print, make the plan with `outlines: drop`.
- **Thin drawn lines** (`thin_lines: widen` or `gap`): the plan's lines are drawn or cut
  on the model's own fine map, right after smoothing, at the plan's width on the model's
  scale (which can differ slightly from the plan's preview scale).
  - Under `widen`, each drawn line becomes part of its color's body.
  - Under `gap`, each groove gets the base body up to T − 0.6 mm and nothing above it,
    so the groove is open to the top; `F4.color_partition` takes the grooves' volume out
    of the sum.
  - A model with at least one drawn line or groove gets **no glue version**; for a glue
    print, make the plan with `thin_lines: remove`. A line the plan records as drawn or
    cut that does not reach the model (after smoothing and the clipping to the outline)
    is named in a warning.
  - `colored.json` gets a `lines` block: `drawn` (the number of lines in the model) or,
    under `gap`, `mode: "gap"` and `cut` (the number of grooves), then `width_mm`,
    `width_px` (on the model's scale), `method`, `centre_method` and `centre_lines`: each
    line's centre line in model mm (points and edges, its plan item and host; under
    `widen` also its color). `tdmg slice` measures these (next section). `top.png` shows
    grooves in the preview's magenta.
- **A traced outline** (`outlines: trace`): the line is traced on the model's own fine
  map, right after smoothing, by the same call the preview made, on the same inputs
  (verify_colors' rebuild hands over the full-size maps it made). So the model has the
  line that `regions.png` shows. The line is an inlay in its palette color, like any
  other color. A trace plan gets **no glue version**: a traced outline is unrealistic to
  glue on, as a kept one is. `colored.json` gets a `trace` block: `method`,
  `line_index`, `line_hex`, `traced_width_mm`, `grow_mm` and `edge_width_mm` (the
  plan's), and the trace's counts in fine pixels (`drawn_px`, `grown_px`, `edge_px`
  (made line by the widening at the outer edge) and `cleaned_px`).

**The hanging hole** (`--hole-mm D`; in a job, `colored_flat.hole_mm`; design
`docs/plans/2026-12-01-hanging-hole-design.md`, built 2026-12-02). A round hole through
the whole model, to hang it from a string or a ribbon. There is no default diameter: the
owner gives the number. Without it there is no hole, and every record and file is as
before.
- **Where:** on the vertical line (image up) through the balance point, as high as the
  hole fits. The balance point is the area centroid of the model's outline S. This
  assumes the same thickness and plastic everywhere; the colored skin is only 0.6 mm
  deep. The balance point may lie outside the model (between the legs, say); the line
  only has to cross the model.
- **How high:** the centre is the highest point on that line whose distance to every
  edge of S is at least needed = R + wall + 2 × snap + vd. R is the hole polygon's outer
  radius, wall is `fdm.wall.min_thickness` (0.9 mm), snap is how far the storage grid
  can move an edge, and vd covers float rounding. This is computed exactly: for each
  edge segment, the part of the line within `needed` of it is one interval, in closed
  form. The hole is a regular 32-sided polygon whose inscribed circle, after the grid,
  still holds a circle of diameter D.
- **Refused, with nothing written:** when the line does not cross the model; when the
  hole fits nowhere on it ("... the largest that fits there is X mm", with X rounded
  down to 2 decimals, or "no hole of at least 2 mm (fdm.hole.min_diameter) fits there");
  and when it fits only below the balance point, where the model would hang upside down.
  The hole is never moved off the line.
- **Cut:** the hole is cut from S after the colors are placed and before the bodies are
  built. So every body of both routes (the base and each inlay, and the glue pieces) has
  it, and no outline ring is drawn around it ("Plain hole", the owner's choice).
- **The rim** (`tdmg.hole_rim`, `hole-rim/1`; design addendum 2026-12-02, "the colors at
  the hole's edge"). Cut after the colors, the hole can leave a strip of a color too thin
  to print between its edge and the next color (on `roadie-holiday-ornament`, a thin red
  crescent between the hole and the traced black line). So the fine map is cleaned again
  around the hole, with the hole counted as outside the model, in four steps:
  1. **Widening** (under `outlines: trace` only): a traced line that meets the hole's
     edge is widened to the plan's edge width, as at the outer edge, but only where the
     widening stays joined to the line (never past a groove).
  2. **The rim pass:** every color is opened at the larger of `flat.sliver.opening_width`
     and `color.outline.trace_edge_width` (0.55 mm, the width measured to print at an
     edge; the controller's decision of 2026-12-02, after a 0.48 mm red piece at the rim
     went unprinted). Within the rim's reach, the parts that the opening removes are
     removed only from pieces that touch the hole. A thin piece that does not touch the
     hole is not cut, so a 0.5 mm line or band beside the hole keeps its width (the
     reviews found a 0.20 mm neck and a 0.30 mm band when it was cut).
  3. **The fill:** each removed pixel takes the color of its nearest candidate: a pixel
     of another color that stays, or a pixel of its own color that the opening keeps
     (the lowest color on a tie). This is the nearest on the whole map, whatever window
     the code works in.
  4. **The halo pass:** the same removal and fill run once at `flat.sliver.opening_width`
     on the ring beyond the rim, on the pieces there that touch a changed pixel. It never
     writes the rim. Repeating it until nothing changed did not settle: the passes crept
     along the hole or flipped pixels back and forth.

  The rim's reach is max(opening, edge width) plus 3√2/2 fine px, which holds every pixel
  the hole can change. The halo's reach is the rim's plus the 0.4 mm opening plus 3√2/2
  fine px, and no pixel beyond it changes. Grooves (`thin_lines: gap`) are never changed.
  A plan without trace gets every step but the widening: a thin strip of any color at the
  rim does not print either.

  **The postcondition** (`tdmg.hole_rim.check_thin`). The fill can still make a neck or
  an island on some maps; Codex built two: a 0.5 mm stripe through the hole, and stripes
  of three colors. So, after the passes, the pieces near the hole (within the halo's
  reach plus the opening's) are compared, before and after, color by color, under an
  opening at `flat.sliver.opening_width`. The build stops, with nothing written, if the
  output has either of these, unless the input already had it:
  - a piece that the opening removes whole;
  - a piece that the opening splits into more parts than its input pieces had.

  The message is "the cleanup around the hanging hole would leave a color piece too thin
  to print, at (x, y) mm; try another hole diameter". It is not a promise that nothing
  thinner than 0.4 mm is left. A piece that was already too thin and is only reshaped
  passes, and so do the corners that any opening rounds. `hole.rim.checked` records that
  the check ran.
- **Record:** `colored.json` gets a `hole` block (only with a hole): `method`
  (`balance-vertical/1`), `diameter_mm`, `segments`, `apothem_mm`, `circumradius_mm`,
  `centre_mm` and `centre_px`, `balance_point_mm` and `balance_point_px`, `needed_mm`
  (the centre's distance to the edge that was required), `clearance_mm` (measured: the
  plastic between the hole's edge and the model's edge), the two rules' values, `line`
  and `notes`, and `rim`: its `method`, `opening_mm`, `opening_px`, `halo_opening_px`
  and `edge_width_px` (source px at the plan's scale; `edge_width_px` null without a
  traced line), `reach_px` and `halo_px` (fine px), the counts `widened_px`,
  `cleaned_px` and `halo_cleaned_px`, and `checked` (true: the postcondition passed). `identity.params.hole` holds the diameter, the
  segments, `rim` (its method, the plan's `mm_per_px` and `supersample`, which bind the
  pixel widths, and the two openings with their rules' values) and the two rule values,
  with `fdm.hole.min_diameter`'s depth conditions (`hole_depth_min_mm`,
  `hole_depth_max_mm`) beside its value, so the hole is part of `colorflat_id` and the
  record is judged by the bounds it was built with.
- **Preview and status:** `top.png` shows the hole as background (the grey checker) and
  adds a legend row: "hanging hole: D mm through, centre (x, y) mm, C mm of plastic to
  the edge (fdm.wall.min_thickness 0.9 mm)". `regions.png` shows no hole: the hole is cut
  after the colors, so `top.png` is the first image with it, and it equals `regions.png`
  except at the hole and its rim. `tdmg job status` adds to
  the print line: "The model has a D mm hanging hole (C mm of plastic to the edge)."
  The library card's Size section adds "A hanging hole, D mm (colored.json)."
- **On `roadie-holiday-ornament`** (60 mm, traced, `extract: 4`, 3 mm thick, 5 mm hole):
  the centre is in the hat, at source px (1107.1, 427.2), with 0.910 mm of plastic to
  the edge (the centre is 3.41 mm from the edge); the largest hole that fits there is
  8.40 mm. Both hole checks PASS. `make_colored_flat` took about 4.5 minutes, with a peak
  of about 3 GB. With the edge widening and the rim (2026-12-02, a scratch copy): the
  rim widened 1,118 and cleaned 14,427 fine pixels and its halo 191, in 4.6 s; sliced,
  face up is PRINTABLE (`F3.edge_coverage` worst gap 0.172 mm) and face down NOT
  CERTIFIED on its first layer (1.396 mm, 37.4%). With the rim opened at 0.4 mm instead, face up had failed on
  21 edge samples on red pieces about 0.48 mm wide at the rim.
  The owner then found 5 mm "too big by far" (2026-12-03); with 2 mm (the rule's
  smallest) the centre is 2.86 mm higher, at y = 52.22 mm, with 0.904 mm of plastic to the
  edge; the rim cleaned 2,891 fine pixels; face up is still PRINTABLE.

**Outputs:** `ams-base.stl` and `ams-color-<i>-<rrggbb>.stl` (one per inlay color),
`model.3mf` (the same AMS bodies as one multicolor 3MF: one object with one closed shell
per color, each triangle colored; written from exactly the gated meshes), `palette.json`
(what each shell of `model.3mf` is: body, palette index, color, triangle range, area and
volume, and the 3MF's SHA-256), `glue-base.stl` and `glue-color-<i>-<rrggbb>.stl` (one per
color with pieces), `top.png`, `parts.png` and the record `colored.json`, with
`colorflat_id`. The names give the palette index and color, never AMS slots. Without a
glue version there are no `glue-*.stl` and no `parts.png`.

**Checks:** every body gets F1 and `F2.export_matches_geometry` on its written bytes. The
AMS bodies also get `F4.color_partition`, `F4.filaments`, `F2.fits_build_volume` and
`F5.triangles` (as one plate), and `F2.export_3mf_matches_bodies`. That check requires:
- the zip holds only the writer's three parts, and the content-types and relationships
  parts are the writer's bytes;
- the model part is exactly the bytes the writer makes for the gated bodies (since
  2026-11-13). lib3mf reads data it does not compare, such as slicer paint data, without
  a warning, and a slicer can act on it, so the bytes are compared too;
- lib3mf reads `model.3mf` back as one object in millimetres with no build transform,
  each shell exactly its body's gated mesh, closed and oriented, in its color.

The glue version gets `F4.glue_partition`,
`F4.glue_fit`, and `F2.fits_build_volume` and `F5.triangles` per plate. `F3.thin_regions`
is information only (UNKNOWN) and `F6.slicer` is UNKNOWN, so the verdict is always NOT
CERTIFIED.

With a hanging hole, the AMS version gets two more checks. Both are measured on the
built model's outline, after the storage grid, and both are required only when there is
a hole:
- **`F2.hole_diameter`:** twice the distance from the hole's centre to its edge (the
  largest circle about the centre that the built hole holds), against
  `fdm.hole.min_diameter` (2.0 mm). That rule holds only for a hole 2 to 6 mm deep. The
  hole goes through the model, so its depth is the thickness: a model thinner than 2 mm
  or thicker than 6 mm makes this check UNKNOWN, with the value still recorded. Then no
  face can be PRINTABLE; the owner may still choose to print.
- **`F3.hole_wall`:** the thinnest plastic between the hole and any other edge of the
  model, against `fdm.wall.min_thickness` (0.9 mm).
- Both FAIL if the hole is not in the built model.

The glue plates are not checked for the hole: a glue piece's hole edge is not measured
(an open gap).

**Exit codes:** as for `tdmg flat`, with `DIR/colored.json` for `DIR/flat.json`. 0 means
the files are written and no check FAILed; 1 means they are written and a check FAILed;
2 means an input or I/O error. An I/O failure while writing can leave a folder without
`colored.json`; do not use such a folder.

**What to open:** `top.png`, and compare it with the plan's `regions.png`: the colors
should match. A hanging hole shows in `top.png` only. Then open `model.3mf` in your slicer (Bambu Studio was checked) and give
each color a filament; `palette.json` lists which part is which color. The OrcaSlicer
CLI does not assign them from the file. For the glue version, open `parts.png`: each glue piece has a number, and
the legend lists the pieces per color, the folds and the leftovers. Check that the pieces
are a size you can handle.

**Slicing:** `tdmg slice DIR --out OUT` slices this folder (next section). Nothing has
been printed, and the three new rules are untested hypotheses. The runs on the owner's four plans are recorded
in `research/verification/2026-11-12-color-geometry/colored-runs.txt` (Windows PC only):
no check FAILed on any of them.

## Slicing a colored folder (`tdmg slice`, R2 step 4, 2026-11-13)

```
tdmg slice DIR --out OUT [--slicer-dir ...] [--prusaslicer-dir ...] [--face up|down|both|auto]
```

`DIR` is a `tdmg flat --colors` folder (plan `docs/plans/2026-11-13-color-slicing.md`).
The command slices the AMS version with the pinned OrcaSlicer, each color on its own
filament, and checks the G-code against the gated bodies. It also slices each glue plate
as an R1 part. It prints nothing.

**Terms:**
- **Face up:** the model as built, with the colors in the top 0.6 mm. `model.3mf` is face
  up.
- **Face down:** the model turned 180° about the y axis, so the colors are in the first
  three layers, on the bed. It is a rotation, not a mirror: turned back over, the face
  reads the right way round.
- **Color change (tool change):** the printer unloads one filament and loads another
  during the print.
- **Flush:** plastic pushed out at a change to clear the old color from the nozzle.
- **Prime tower:** a small tower beside the model, printed at the changes, so that the new
  color flows evenly before it reaches the model.

**Refused, with nothing written:**
- no `colored.json`, another schema or algorithm, or an identity that does not match
  `colorflat_id`;
- a `required_checks` that is not the set `tdmg flat --colors` gives for the record's
  glue section and hanging hole; a `hole` block without `identity.params.hole`, or the
  reverse; a `hole` block with a missing, extra or invalid key, or whose diameter and
  segments are not the identity's; a `hole` block that contradicts the identity's rule
  values, the record's transform or its own placement (centre on the balance vertical
  and above it, apothem, circumradius, `needed_mm` and `clearance_mm` by their
  formulas); hole checks whose rule, threshold or status do not follow from their
  measurement, the thickness and the recorded depth conditions; a `rim` that is missing
  or malformed, whose method is not `identity.params.hole.rim`'s, whose `opening_mm` is
  not that rim's opening (itself the larger of its two rules, the opening rule's being
  `identity.params.opening_mm`'s), whose `opening_px`, `halo_opening_px` or
  `edge_width_px` is not its mm value over the plan's `mm_per_px` (the edge width's mm
  value is the `trace` block's, which must be the identity's rule value), whose
  `halo_px` is not `reach_px` plus `halo_opening_px` × the supersample + 3√2/2, with `edge_width_px` set
  without a `trace` block (or null with one), `widened_px` above 0 without a line, or a
  `reach_px` that is not max(`opening_px`, `edge_width_px`) × the supersample + 3√2/2;
- any listed file (STL, `model.3mf`, `palette.json`, PNG) missing or changed since
  `tdmg flat --colors`;
- AMS STLs that, read back as the gate reads them, do not match `model.3mf`;
- `--face` on a single-color folder (any value, `--face down` included);
- everything R1 refuses (output folder, slicers, profiles, timeout).

The colored record's own checks are not a refusal: as with `DIR/flat.json`, they are
carried into each verdict, and a FAIL quarantines the G-code. As in R1, a file changed
together with its hash in `colored.json` is not detected; `colorslice_id` records the
lineage (the hash of `colored.json`).

**Faces:** by default both faces are sliced, and face down is preferred when it is
PRINTABLE (the owner's decision of 2026-11-16, "Slice both, prefer down (Recommended)";
plan `docs/plans/2026-11-16-face-down-default.md`, Decision 1a).
- **Why face down:** the first AMS print of Roadie face up came out smeared; the same
  `model.3mf` turned over in Bambu Studio printed well
  (`research/verification/2026-11-15-first-ams-print/README.md`).
- **Why both:** re-slicing then showed the two outline-kept plans FAIL
  `F3.edge_coverage` face down (on the first layer, part of the outer edge is
  unprinted: Roadie 1.18 mm, Oddie 0.64 mm against 0.275 mm) but pass face up (the
  same record, last section).
- **The choice** (no `--face`, or `--face auto`): face down if it is PRINTABLE, else
  face up if it is, else none. The record has `preferred_face` ("down", "up" or null)
  and `preferred_face_reason`, for example "face down is NOT CERTIFIED
  (F3.edge_coverage FAIL); face up is PRINTABLE". Without PrusaSlicer configured,
  `F6.portability` is UNKNOWN on both faces, so neither is PRINTABLE and no face is
  chosen.
- **Explicit faces:** `--face up` or `--face down` slices one face; `--face both`
  slices both and chooses none.

Only the faces sliced are in the record. Face up was the default from 2026-11-13 (plan
Task 7: "Face up (Recommended)") to 2026-11-16. `model.3mf` stays face up.

**Outputs, in `OUT`:**
- `face-up/` and `face-down/` (one of them with `--face up` or `--face down`):
  - `orca-input.3mf`: the OrcaSlicer-only input. It holds the same gated meshes as
    `model.3mf`, one part per body, and a settings file that puts each part on its
    filament. The OrcaSlicer CLI prints `model.3mf` on one filament, so it needs this
    file. It is **not a deliverable**: print from `model.3mf`.
  - `plate_1.gcode` (or `plate_1.gcode.failed`) and `plate_1.statistics.json`.
- `filaments/filament-<n>.json`: the pinned filament profile with only `filament_colour`
  set to the color. OrcaSlicer computes the flush and the tool order from that color.
  These are not pinned profiles; their hashes are recorded.
- one folder per glue plate (`glue-base/`, `glue-color-<i>-<rrggbb>/`), with R1's files;
- `prusaslicer.portability-only.gcode.txt`, sliced from `model.3mf` (never print it);
- `slice.json`, schema `tdmg.colorslice/1`, with `colorslice_id`, written last.

**Filaments:** the base is always filament 1. The inlays follow by palette index
(filament 2, 3, …), whatever the base's palette index. `filament_map` in the record, and
the message, give the filament for each color.

**Checks per face.** Every expected value comes from the gated bodies, not from the
slicer's own report.
- **`F2.orca_input_matches_bodies`:** `model.3mf`'s check, adapted to parts. The zip
  parts, the model part and the settings file must be exactly the writer's bytes.
  lib3mf reads each part back: its vertices and triangles must be its body's exactly,
  closed and oriented, on its own filament.
- **`F6.color_changes`:**
  - each layer's set of tools in the G-code equals the set of bodies on that layer;
  - on each layer, each tool prints in one run;
  - the number of changes equals the sum over layers of (colors on the layer − 1), plus
    one for each layer whose first tool differs from the previous layer's last;
  - each change lies inside the A1's change code (`M620 S<n>A` … `M621 S<n>A`, in a
    `; CP TOOLCHANGE` block);
  - the start code loads exactly one filament, and it is the first tool on layer 1.

  The true minimum number of changes is recorded as information. OrcaSlicer orders each
  layer without looking ahead, so face down it can use one change more than the minimum
  (Roadie drop: 10 against 9).
- **`F6.tool_placement`:** each tool prints only on its body's layers and inside its
  body's outline, within the F3 allowance (0.2 mm; 0.275 mm on layer 1). Every body is
  printed by its own tool. The prime tower does not reach into the model. The model is
  judged where OrcaSlicer places it (centred, not turned), so a print with two colors
  swapped, or turned by 90°, 180° or 270°, FAILs. (R1 still accepts any quarter turn.)
- **`F6.filaments_used`:** exactly the plan's filaments are loaded and used, one per
  body, in the plan's colors.
- **R1's slicer checks:** `F6.slicer_exit`, `F6.gcode_present`, `F6.layer_count` and
  `F6.single_object`.
- **F3, gated "outer edge only"** (the owner's decision, plan Task 7). The F3 checks run on
  the whole model (all tools together) and on each tool against its own body.
  - **Required:** the whole model's `F3.edge_coverage` and `F3.edge_overprint`, and each
    tool's `F3.edge_overprint`.
  - **Warnings** (recorded in the face's `warnings`, never blocking): each tool's
    `F3.edge_coverage`, and every `F3.printed_connectivity`. Each warning keeps its
    status (FAIL or UNKNOWN). On the owner's plans, connectivity FAILs where two colors'
    lines meet edge to edge: in the bead model their beads leave a hairline gap (up to
    about 0.03 mm). It also FAILs when a color is left mostly unprinted, so the warning
    states the measured mismatch, not a cause. A thin line the slicer skips, such as a
    kept outline line, shows as a coverage warning.
  - **The trade-off:** a color left partly unprinted inside the model (half an inlay)
    only warns. Half of the base's first layer is still caught. The owner accepted this.
- **`F3.line_coverage`** (only when the model has drawn lines, `thin_lines: widen`;
  widen-lines plan, Task 5b): **required**. `colored.json` records each drawn line's
  centre line in model mm (`lines.centre_lines`: the points the line was drawn around, the
  edges that join them, its color and the color it is drawn inside, its host). The edges
  are sampled every 0.05 mm, as model edges are for `F3.edge_coverage`. On each layer
  where the host's body is, every sample inside the section of the line color's body must
  lie within the F3 allowance (0.2 mm; 0.275 mm on layer 1) of that color's printed
  plastic. Only the host's layers count: a line in the base's color lies in the base body
  on every layer, and below the inlays the base's sparse infill is not the line. It FAILs
  naming the worst sample (its distance, the line's plan item, the layer and z, and its
  position in model mm and in `colored.json`'s face-up frame). It is UNKNOWN within the
  sampling bound (0.025 mm) of the allowance, or when a line has no sample in its body on
  any such layer. A sample within the sampling bound stays UNKNOWN: there is no
  refinement, unlike `F3.edge_coverage`. Before this check, unprinted lines showed only as the line color's
  `F3.edge_coverage` warning (the owner's `roadie-thanksgiving` print: the 0.41 mm red
  lines did not print). A plan without drawn lines gets no such check, and a widen
  `colored.json` made before the check is refused by `tdmg slice`.
- **`F3.gap_open`** (only when the model has grooves, `thin_lines: gap`; gap-lines plan,
  Task 4): **required**. `colored.json` records each groove's centre line in model mm
  (`lines.centre_lines` under `mode: gap`: the points, the edges and the host; no color,
  since a groove holds no plastic). On every skin layer, the centre line is clipped to that
  layer's grooves (the model's whole outline less every body's section) and sampled every
  0.05 mm. Each sample must be at least need = max(half the groove width less the F3
  allowance, 0) from every color's plastic, and never covered. It FAILs naming the worst
  sample (its distance and need, the plan item, the tool, the layer and z, and its
  position in model mm and in `colored.json`'s frame), and it is UNKNOWN within the
  sampling bound (0.025 mm) of the need or when a groove has no sample in a groove. Why a
  check of its own: the whole model's `F3.edge_overprint` sees plastic in a groove as
  plastic outside the model, but at most half the groove's width of it, so it FAILs a
  filled groove only from 0.4 mm wide; at 0.3 mm it is only UNKNOWN, and at 0.2 mm the
  filled groove PASSes (`tests/test_color_gcode.py`, `test_edge_overprint_on_plastic_across_a_groove`).
  `F3.line_coverage` is not applied to grooves. Whether a model has grooves is read from
  its bodies too: `tdmg slice` refuses a `colored.json` whose bodies leave the top skin
  open while it records no groove (a lines block removed or emptied would switch
  `F3.gap_open` off), or that records grooves the bodies do not have, or that leaves out
  one of the grooves: every part of the open skin must lie within the cut's reach of a
  recorded centre line (half the groove width, plus half a fine pixel's diagonal and the
  storage grid's snap).
- **`F6.portability`:** PrusaSlicer reads and slices `model.3mf`. Its volume is recorded
  but is not a condition: no derivation of PrusaSlicer's 3MF volume exists.
- **Information only (UNKNOWN):** `F6.color_waste` (flush and prime tower, in mm³),
  `F6.color_time` (the slicer's time estimate) and `F6.color_filament` (the filament
  per tool, read from the G-code). The statistics' values are recorded beside them.

**The G-code reader:** the multicolor G-code is read by R1's strict reader, with three
additions for the prime tower: its extrusion is kept apart from the model; the
`; CP TOOLCHANGE` blocks must pair, and inside them the firmware G-commands are read as
in Custom; and the dwell `G4` is accepted in the prime tower. A second pass reads the
change structure: the `T<n>` commands, the `M620`/`M621` pairs and the flush blocks.
G-code that either pass cannot read gives UNKNOWN, never PASS.

**Glue plates:** each `glue-*.stl` is sliced as an R1 part into its own folder, with R1's
checks and required set, except `F2.target_width`, which does not apply to a plate of
pieces. `F4.body_count` requires the plate's bodies to be its pieces in the glue report
(1 for the base), and the glue assembly's `F4.glue_fit` and `F4.glue_partition` are
required too. A glue print needs every plate, so the glue route is printable only when
every glue plate is PRINTABLE; the message names the plates that block it.

**Verdicts:** one per face and one per glue plate. A face is PRINTABLE only if every
required check passes: the colored record's AMS checks, the checks above and
`F6.portability`. With a hanging hole, the AMS checks a face inherits include
`F2.hole_diameter` and `F3.hole_wall` (previous section). The glue plates' verdicts do
not require them. A required check that FAILs quarantines that G-code
(`plate_1.gcode.failed`). An UNKNOWN does not quarantine it, but the verdict is NOT
CERTIFIED.

**Message:** per face, the verdict, the changes, flush, prime tower and time, and each
warning that does not pass. For example: "warning: color 1 #451812 (filament 2): edge
coverage FAIL, edges up to 4.99 mm from its printed lines (for example thin areas the
slicer skips, or a part left unprinted)", and one connectivity line per face: "warning:
connectivity check FAIL: the whole model printed 7 parts against 1 in the model (3 of 15
layers differ, z 2.6 to 3); …", built from what each check measured (parts and holes,
printed against the model), or "connectivity check UNKNOWN for …: <the check's reason>".
Then the
filament for each color, and what to print. Every face sliced still has its verdict
line. By default (no `--face`), one line gives the choice and why, for example "chosen:
face up: face down is NOT CERTIFIED (F3.edge_coverage FAIL); face up is PRINTABLE", and
the print instructions are for the chosen face only:
- face up: "to print face up: open model.3mf in Bambu Studio (it is face up) and give
  each color the filament listed; …";
- face down: the message says to turn `model.3mf` over in Bambu Studio: "select the
  model, Rotate (R), 180 degrees about X: a rigid half turn, not a mirror; the same
  face is on the bed as in face-down/ (tdmg turns it about y, so the plate layout is
  turned 180 degrees)";
- none: "no face is PRINTABLE: do not print yet; …".

When a face is chosen and the other is not PRINTABLE, one more line says so, for example
"face-down is not chosen (NOT CERTIFIED); its G-code is kept as plate_1.gcode.failed (a
required check FAILed)".

With `--face both` there is no choice line, and the instructions cover every PRINTABLE
face; when both are, the message says the owner prefers face down, and how to turn it.

`tdmg`'s G-code is for checking only: it is not yet printed or compared with Bambu
Studio's own slice.

**Exit codes:** 0 means the files are written and no required check FAILed (UNKNOWN
checks and warnings are allowed). 1 means a required check FAILed (files written). 2
means an input or setup error, with nothing written. A warning never sets exit code 1.
By default (no `--face`), when a face is chosen, only that face's checks count: a FAIL
on the other face does not set exit 1 (its G-code is still quarantined). With no face
chosen, or with an explicit `--face`, every face counts. Glue plates always count: when
a face is chosen and a glue plate FAILs, the last line names the plates, for example "a
check FAILed on glue-base: its G-code is kept as plate_1.gcode.failed; do not print it
(face up, the face chosen, is PRINTABLE)".

**The owner's four plans** (60 × 3 mm, 4 colors each, face up, 2026-11-13, Windows PC):
all four are **PRINTABLE**, with warnings. The numbers are the slicer's.

| Plan | Changes | Flush mm³ | Prime tower mm³ | Time s | Coverage warnings (largest gap) |
|---|---|---|---|---|---|
| Roadie drop | 9 | 951.3 | 1054.7 | 1873 | base 0.28 mm |
| Roadie keep | 9 | 951.3 | 1054.7 | 2002 | base 1.59 mm; color 1 (the outline color) 4.99 mm; color 2 0.23 mm |
| Oddie merge blues | 9 | 900.0 | 1054.7 | 1910 | base 0.20 mm |
| Oddie keep | 9 | 600.0 | 1054.7 | 2124 | base 0.23 mm; color 2 (the outline color) 4.72 mm |

- **Connectivity:** every plan also has the connectivity warning.
- **The keep plans:** the thin outline lines inside the picture are not printed. The
  outer outline band is.
- **Face down** (measured in Tasks 2 and 6): the prime tower is about half (548–592 mm³),
  because it stops after the last change. The time is within 2 minutes of face up.
  Roadie drop face down was NOT CERTIFIED then (the whole model's edge coverage UNKNOWN:
  0.251 mm against 0.275 mm). On the keep plans, face down layer 1 skips most of the
  outline color, and the whole model's edge coverage FAILs (1.179 and 0.637 mm).
- **Re-run with refinement** (2026-11-16, `slice-6`/`colorslice-2`, both slicers;
  `research/verification/2026-11-15-first-ams-print/README.md`, last two sections):
  Roadie drop face down is **PRINTABLE**: its z 0.2 layer was refined (sampled largest
  0.2506 mm, largest pair bound 0.257 mm against 0.275 mm). Oddie merge blues face down
  is PRINTABLE too. The two keep plans still FAIL face down (no layer was refined: the
  0.05 mm samples found the gaps) and are PRINTABLE face up, so the default chooses
  face down for the drop plans and face up for the keep plans.
- **The glue route** on the two drop plans is not printable: `glue-base` FAILs
  `F3.edge_coverage`, and one or two small color plates FAIL F3.

Records: `research/verification/2026-11-13-color-slicing/` (`README.md`,
`owner-slices-task7.txt`, `owner-review.txt`).

**A holed model, sliced** (the slicer test `tests/test_color_slice.py`,
`test_a_holed_model_slices_face_up_with_the_real_slicer`, on the test plan with a hole):
both hole checks PASS face up. The whole model's `F3.printed_connectivity` FAILs on the
test plan's colored-skin layers with or without a hole: it is the known edge-to-edge
warning. So the test judges the hole by each tool's `F3.printed_connectivity`, which
must PASS, and by the layers below the skin, where only the base prints: there the
printed parts and holes must match the model's one for one, the hole among them.

**Not proven:** one multicolor plan has been printed, Roadie with the outline dropped,
from Bambu Studio's own slice of `model.3mf`: smeared face up, good face down by the
owner's eye, nothing measured (`research/verification/2026-11-15-first-ams-print/README.md`).
Oddie has not been printed. `tdmg`'s G-code has not been printed or compared with Bambu
Studio's slice. The flush amounts are OrcaSlicer's, measured and not
tuned.

## Test strips (`tdmg strip`, R2 step 5 part 1, 2026-11-14)

```
tdmg strip OUT [--slicer-dir ...] [--timeout-s ...]
```

Two small calibration prints, so that the owner can set two rules from a real print on
the A1 (plan `docs/plans/2026-11-14-test-strip.md`). Both rules are untested hypotheses
until then.
- **Clearance strip,** for `color.glue.clearance_mm` (0.2 mm now): a base with six square
  pockets, and six glue pieces with gaps of 0.10 to 0.35 mm per side, made by the same
  glue code as `tdmg flat --colors`.
- **Skin strip,** for `color.skin.depth_mm` (0.6 mm now): a black base with white patches
  0.2 to 1.0 mm deep, a black-only patch and a full-white patch.

The gaps and depths are the owner's choices. The layout numbers (square sizes, spacing,
3 mm thickness, label holes) are the test object's size, not rules. Each layout is
checked against `fdm.wall.min_thickness` and `fdm.hole.min_diameter` when it is built.

**Slicer:** `--slicer-dir`, else `$TDMG_ORCASLICER_DIR`, as for `tdmg slice`. The app
tree is always checked. PrusaSlicer is not run, so `F6.portability` is UNKNOWN and not
required: the strips are printed once, from Bambu Studio, to set two rules.

**Outputs, in `OUT`:**
- `clearance/base.stl` and `clearance/pieces.stl`, each sliced as an R1 part in
  `clearance/slice/base/` and `clearance/slice/pieces/`. They are two plates: each piece
  lies where its pocket is, so the pieces cannot share a plate with the base.
- `skin/model.3mf` (one shell per color) and `palette.json`, sliced face up in
  `skin/slice/` as a colored folder's face is.
- `results-template.md`: the owner's form, made from the strip's own gaps and depths.
- `strip.json`, schema `tdmg.strip/1`, with `strip_id`, written last.

**Checks:**
- **Each clearance plate:** R1's required set less `F2.target_width` (the size is set by
  the layout) and `F6.portability`, with `F4.body_count` (1 for the base, 6 for the
  pieces) and the `F4.glue_fit` and `F4.glue_partition` checks of all six glue calls.
- **The skin face:** the AMS checks, `F2.orca_input_matches_bodies` and the step 4 color
  checks, gated "outer edge only", as for an owner plan's face, plus the white tool's
  `F3.edge_coverage.T1` and `F3.printed_connectivity.T1` (the owner's decision of
  2026-11-14, for the strip only), so a white patch left unprinted blocks.

**The owner-accepted failure:** the clearance base plate FAILs `F3.printed_connectivity`
with the pinned slicer: on 2 of its 15 layers a piece of infill inside the part does not
touch the other beads in the bead model. The owner decided on 2026-11-14 to keep the FAIL
and print it anyway. The verdict stays NOT CERTIFIED and the G-code stays quarantined.
`strip.json` gives the strip a `known_failures` note only when that check is the strip's
only failing required check, it fails on the base plate only (not on the pieces plate or
the skin face), the part's printed layers show the same holes as the model and only extra
printed parts, and the check's measured values name the layers. The note keeps the dated
cause and gives this run's own layers (`this_run`). **Limit** (`limit` in the note): it
counts parts and does not size them, so a plate split in two would get the note too.

**Message:** each strip's verdict; per plate its layers, time and filament; two plain
lines for the accepted failure (this run's extra parts, layers and z values, then the
2026-11-14 cause as that day's; the full texts stay in `strip.json`); the skin face's
color changes, time and filament, and its warnings, if any (the black tool's coverage and
the connectivity checks other than the white tool's); then OUT once, and what
to open in Bambu Studio by names relative to it (the two clearance plates in the same
filament; `skin/model.3mf` on the AMS with filament 1 black for the base and filament 2
white for the patches); and where the form is.

**Exit codes:** 0 means the files are written and no required check FAILed, except the
one the `known_failures` note covers. 1 means another required check FAILed (files
written). 2 means an input or setup error (a bad option, an OUT that is a file or a
non-empty folder, a missing or unverified slicer, or a strip that cannot be built), with
nothing written; or an I/O failure while writing, which can leave a folder without
`strip.json`: such a folder is incomplete and must not be used. As for `tdmg slice`,
exit 0 does not mean a strip is certified.

**On this PC** (2026-11-14, pinned OrcaSlicer 2.5.0, app tree checked): the skin strip is
PRINTABLE (15 layers, 15 color changes, 2727 s, 10.29 g). The clearance strip is NOT
CERTIFIED by the accepted failure alone (base plate: z 1.6 and 2.0 mm, 2 printed parts for
the model's 1, 21 holes for 21; 1372 s, 6.12 g; pieces plate PRINTABLE, 490 s, 0.47 g).
Exit 0. The times and weights are the slicer's estimates. Record:
`research/verification/2026-11-14-test-strips/`.

**After printing:** the owner fills in `results-template.md` (the print settings used;
each piece in three steps: goes in, sits flat on the pocket floor, side-to-side play; the
look of each patch; photos). With the owner's choice, the two rules then move to
`validation: calibrated` (plan Decision 5).
