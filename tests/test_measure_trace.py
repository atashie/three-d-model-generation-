"""research/verification/2026-12-01-traced-outline/measure_trace.py's output guard (Codex
review 2026-12-01, research/reviews/2026-12-01-traced-outline-and-hole/, finding 3): its
internal "_flat" command, which the script runs in a child process, refuses a destination
inside the repository, as OUT_DIR is refused.

make_colored_flat is replaced by a stub, so nothing is built and nothing is written."""
import importlib.util
from pathlib import Path

import pytest

import tdmg.colored_flat

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "research" / "verification" / "2026-12-01-traced-outline" / "measure_trace.py"


@pytest.fixture
def script(monkeypatch):
    spec = importlib.util.spec_from_file_location("measure_trace", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    calls = []

    def stub(selection, colors, out, **kw):
        calls.append(out)
        return {"verdict": "stub"}
    monkeypatch.setattr(tdmg.colored_flat, "make_colored_flat", stub)
    return module, calls


def test_the_flat_child_refuses_a_destination_inside_the_repository(script, tmp_path):
    module, calls = script
    inside = REPO / "jobs" / "roadie-holiday-ornament" / "review-output"
    with pytest.raises(SystemExit, match="must be outside the repository"):
        module.main(["_flat", str(tmp_path / "select"), str(tmp_path / "colors"),
                     str(inside)])
    assert calls == []
    with pytest.raises(SystemExit, match="must be outside the repository"):
        module.flat_child(str(tmp_path / "select"), str(tmp_path / "colors"), str(inside))
    assert calls == []


def test_the_flat_child_builds_outside_the_repository(script, tmp_path):
    module, calls = script
    out = tmp_path / "flat"
    module.main(["_flat", str(tmp_path / "select"), str(tmp_path / "colors"), str(out)])
    assert calls == [out.resolve()]
    assert not out.exists()
