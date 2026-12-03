"""The rules registry must load, and every citation must point at text that really exists."""

import pytest

from tdmg.paths import REPO_ROOT
from tdmg.rules import load_rules, locator_found

RULES = load_rules()


def test_registry_loads_and_is_not_empty():
    assert len(RULES) >= 15


@pytest.mark.parametrize("rule_id", sorted(RULES))
def test_every_evidence_locator_exists_in_its_file(rule_id):
    for ev in RULES[rule_id].evidence:
        assert (REPO_ROOT / ev.ref).is_file(), f"{rule_id}: missing file {ev.ref}"
        assert locator_found(ev), f"{rule_id}: locator not found in {ev.ref}: {ev.locator!r}"


@pytest.mark.parametrize("rule_id", sorted(RULES))
def test_hypotheses_are_not_presented_as_validated(rule_id):
    r = RULES[rule_id]
    if r.kind == "hypothesis":
        assert all(e.validation == "untested" for e in r.evidence), rule_id


def test_selection_rules_exist_with_their_units_and_defaults():
    # Defaults pinned so a silent change is caught; the evidence README backs these values.
    alpha = RULES["perception.alpha.min_opaque"]
    tol = RULES["perception.flood.color_tolerance"]
    assert (alpha.unit, alpha.default, alpha.range) == ("alpha8", 128, (1, 255))
    assert (tol.unit, tol.default, tol.range) == ("rgb8_distance", 30, (0, 441.7))


def test_clearance_rules_never_scale_with_the_model():
    for r in RULES.values():
        if ".clearance" in r.id or r.id.startswith("joint."):
            assert r.scales_with_model is False, r.id


def test_smoothing_rule_exists_with_its_unit_and_default():
    rule = RULES["flat.smooth.sigma_px"]
    assert (rule.unit, rule.default, rule.kind) == ("px", 2.5, "hypothesis")


def test_slicer_timeout_rule_exists_with_its_unit_and_default():
    rule = RULES["slicer.orca.timeout_s"]
    assert (rule.unit, rule.default, rule.kind) == ("s", 300, "hypothesis")
    assert rule.best_validation == "untested"


def test_prusaslicer_timeout_rule_exists_with_its_unit_and_default():
    rule = RULES["slicer.prusa.timeout_s"]
    assert (rule.unit, rule.default, rule.kind) == ("s", 300, "hypothesis")
    assert rule.best_validation == "untested"
    assert [e.ref for e in rule.evidence] == [
        "research/verification/2026-11-11-prusaslicer-windows/README.md"]


def test_furry_edge_rule_exists_with_its_unit_and_default():
    rule = RULES["color.edges.furry_sigma_px"]
    assert (rule.unit, rule.default, rule.kind) == ("px", 1.0, "hypothesis")
    assert rule.best_validation == "untested"
    assert rule.best_provenance == "unverified"


# The extraction, outline and shade rules (color-palette plan Task 7b), from the Task 7a
# measurements on two owner images: each a hypothesis, untested.
@pytest.mark.parametrize("rule_id, unit, default, provenance", [
    ("color.extract.default_count", "count", 6, "primary"),
    ("color.outline.thin_share", "fraction", 0.38, "primary"),
    ("color.shade.max_hue_diff_deg", "deg", 5.5, "primary"),
    ("color.shade.min_chroma", "cielab_chroma", 8.5, "primary"),
    ("color.outline.keep_width", "mm", 0.5, "primary"),
    ("color.outline.keep_area_width_ratio", "ratio", 2.0, "primary"),
])
def test_extraction_outline_and_shade_rules(rule_id, unit, default, provenance):
    rule = RULES[rule_id]
    assert (rule.unit, rule.default, rule.kind) == (unit, default, "hypothesis")
    assert rule.best_validation == "untested"
    assert rule.best_provenance == provenance
    assert all(e.ref.startswith(("research/verification/2026-11-11-color-palette/",
                                 "docs/plans/2026-11-11-color-palette.md"))
               for e in rule.evidence)


def test_extract_default_is_an_integer_count():
    assert type(RULES["color.extract.default_count"].default) is int


def test_kept_outline_is_wider_than_the_cleanup_opening():
    # Cleanup removes strips at or below the opening width (plan Task 4), so a kept outline
    # band at or below it would be removed again.
    keep, opening = RULES["color.outline.keep_width"], RULES["flat.sliver.opening_width"]
    assert keep.unit == opening.unit == "mm"
    assert keep.default > opening.default
    assert keep.scales_with_model is False


def test_drawn_line_width_is_wider_than_the_cleanup_opening():
    # tdmg.color_config refuses a line_width_mm at or below the opening width
    # (docs/plans/2026-11-19-widen-lines.md, Task 2), so the rule default must be wider.
    width, opening = RULES["color.lines.width"], RULES["flat.sliver.opening_width"]
    assert width.unit == opening.unit == "mm"
    assert width.default > opening.default
    assert width.scales_with_model is False


def test_gap_width_rule_is_the_printed_width_calibrated_by_one_print():
    # docs/plans/2026-11-23-gap-lines.md, Task 1: the groove width under thin_lines gap,
    # 0.41 mm, the width of the roadie-thanksgiving print (one print on our A1, face up).
    rule = RULES["color.lines.gap_width"]
    assert (rule.unit, rule.default, rule.kind) == ("mm", 0.41, "empirical")
    assert rule.scales_with_model is False
    assert rule.applies_to == {"color": ["C2"]}
    assert rule.best_validation == "calibrated" and rule.best_provenance == "primary"
    assert rule.calibration is not None
    calibrated = [e for e in rule.evidence if e.validation == "calibrated"]
    assert [e.ref for e in calibrated] == [
        "research/verification/2026-11-22-thin-line-print/README.md"]
    assert all(e.provenance == "primary" for e in calibrated)
    # The owner's choice of the default is a preference, not a print result.
    assert [(e.ref, e.provenance, e.validation) for e in rule.evidence
            if e not in calibrated] == [
        ("docs/plans/2026-11-22-gap-lines-design.md", "unverified", "untested")]


def test_trace_blur_rule_is_a_one_image_hypothesis_in_source_pixels():
    # docs/plans/2026-12-01-traced-outline-and-hole.md, Task 1
    rule = RULES["color.outline.trace_blur_px"]
    assert (rule.unit, rule.default, rule.kind) == ("px", 0.8, "hypothesis")
    assert rule.best_validation == "untested"
    assert rule.applies_to == {"color": ["C2"]}
    assert {e.ref for e in rule.evidence} == {
        "research/verification/2026-12-01-traced-outline/README.md"}


def test_trace_width_percentile_rule_is_a_one_image_hypothesis():
    # docs/plans/2026-12-01-traced-outline-design.md, item 3, "Changed again (2026-12-02)":
    # fitted on one image to the owner-approved look. Its README numbers are software
    # measurements, but a hypothesis carries only untested evidence (above).
    rule = RULES["color.outline.trace_width_percentile"]
    assert (rule.unit, rule.default, rule.kind, rule.range) == (
        "percentile", 5, "hypothesis", (0.0, 100.0))
    assert rule.best_validation == "untested"
    assert rule.applies_to == {"color": ["C2"]}
    assert {e.ref for e in rule.evidence} == {
        "research/verification/2026-12-01-traced-outline/README.md"}
    assert "one image" in rule.notes and "untested" in rule.notes


def test_trace_edge_width_rule_is_a_one_image_software_measurement():
    # docs/plans/2026-12-01-traced-outline-design.md, "Addendum 2026-12-02: the outline
    # along the model's outer edge": 0.55 mm from the measurement, face up only, unprinted.
    # A tool limit (OrcaSlicer 2.5.0 with the pinned profile, measured in software), not a
    # physical printing rule (docs/PLAN.md section 7; review of the edge and rim fix).
    rule = RULES["color.outline.trace_edge_width"]
    assert (rule.unit, rule.default, rule.kind) == ("mm", 0.55, "tool_limit")
    assert rule.calibration is None
    assert "OrcaSlicer 2.5.0" in rule.notes and "re-measured" in rule.notes
    assert any("0 of 44,807" in e.locator for e in rule.evidence)
    assert rule.scales_with_model is False
    assert rule.applies_to == {"color": ["C2"]}
    assert rule.best_validation == "measured" and rule.best_provenance == "primary"
    assert {e.ref for e in rule.evidence} == {
        "research/verification/2026-12-01-traced-outline/README.md"}
    # Software measurements and the owner's choice; nothing printed.
    assert {e.validation for e in rule.evidence} == {"measured", "untested"}
    assert rule.default > RULES["flat.sliver.opening_width"].default
    assert "one image" in rule.notes and "untested" in rule.notes
    assert "0.70" in rule.notes
