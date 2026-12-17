"""The committed results/season-1 pass pokejev verify's schema and invariant checks (no release assets needed)."""
from pathlib import Path

import pytest

from pokejev.export import docs
from pokejev.export.verify import verify

RESULTS = Path(__file__).resolve().parents[1] / "results" / "season-1"
README = RESULTS.parents[1] / "README.md"


@pytest.mark.skipif(not (RESULTS / "season.json").exists(), reason="results/season-1 has not been exported")
def test_committed_results_pass_verify():
    rep = verify(RESULTS, log=lambda line: None)
    assert rep.problems == [] and rep.checks > 9000


@pytest.mark.skipif(not (RESULTS / "season.json").exists(), reason="results/season-1 has not been exported")
def test_readme_leaderboard_is_the_exported_one():
    """The README's leaderboard block is the one pokejev export and export-late write from results/season-1."""
    text = README.read_text(encoding="utf-8")
    assert docs.replace_block(text, docs.readme_block(RESULTS)) == text
