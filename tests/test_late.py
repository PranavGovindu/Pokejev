"""Late entries: the fixed-field fit, and the committed late-entry folders against pokejev verify-late (schemas,
the season's frozen ratings and the invariants; no release assets needed)."""
import json
import math
from pathlib import Path
from types import SimpleNamespace

import pytest

from pokejev.export.late import ENTRIES, LATE, fit_entry, late_documents, verify_late
from pokejev.export.narration import display_names
from pokejev.ratings import ELO

RESULTS = Path(__file__).resolve().parents[1] / "results" / "season-1"


def games(entry: str, opponent: str, wins: int, losses: int) -> list[dict]:
    return ([{"p1": entry, "p2": opponent, "winner": entry, "seed": 1}] * wins
            + [{"p1": opponent, "p2": entry, "winner": opponent, "seed": 1}] * losses)


def test_fit_entry_is_the_bradley_terry_fit_against_fixed_ratings():
    assert fit_entry("x", games("x", "a", 5, 5), {"a": 1000.0}) == pytest.approx(1000.0, abs=1e-6)
    flat = fit_entry("x", games("x", "a", 3, 1), {"a": 1000.0}, prior_sd=1e12)
    assert flat == pytest.approx(1000.0 + ELO * math.log(3), abs=1e-6)
    shrunk = fit_entry("x", games("x", "a", 3, 1), {"a": 1000.0})
    assert 1000.0 < shrunk < flat
    two = fit_entry("x", games("x", "a", 2, 2) + games("x", "b", 2, 2), {"a": 900.0, "b": 1100.0})
    assert two == pytest.approx(1000.0, abs=1e-6)


def test_fit_entry_ignores_other_games_and_needs_its_own():
    other = [{"p1": "a", "p2": "b", "winner": "a", "seed": 1}]
    assert fit_entry("x", games("x", "a", 1, 1) + other, {"a": 1000.0, "b": 1000.0}) == pytest.approx(1000.0)
    with pytest.raises(ValueError):
        fit_entry("x", other, {"a": 1000.0, "b": 1000.0})


def test_narration_names_a_late_entry_only_when_told():
    raw = SimpleNamespace(legacy={"p1": "gemini-decision-2", "p2": "pplx-decider-v1.3:free"})
    assert display_names(raw, {"gemini-decision-2": "Gemini Decision 2"}) == {
        "p1": "Gemini Decision 2", "p2": "Perplexity Decider v1.3"}
    with pytest.raises(KeyError):
        display_names(raw)


@pytest.mark.skipif(not (RESULTS / LATE / "schema").exists(), reason="no late entries exported")
def test_late_entry_schema_is_frozen():
    for name, doc in late_documents().items():
        committed = RESULTS / LATE / "schema" / f"{name}.schema.json"
        assert json.loads(committed.read_text(encoding="utf-8")) == doc, name


@pytest.mark.parametrize("entry", sorted(ENTRIES))
def test_committed_late_entries_pass_verify(entry):
    if not (RESULTS / LATE / entry / "entry.json").exists():
        pytest.skip(f"{entry} has not been exported")
    rep = verify_late(RESULTS, entry, log=lambda line: None)
    assert rep.problems == [] and rep.checks > 500
