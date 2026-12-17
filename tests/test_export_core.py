"""Exporter building blocks: ids, deterministic assets, the raw-asset scrub, provenance, matrix, players,
games and the frozen schemas. The tests at the bottom read the Season 1 raw data and skip without it."""
import json
import os
from pathlib import Path

import pytest

from pokejev.export import assets, games, matrix, players, provenance, rawasset
from pokejev.export.ids import decision_id, game_id, matchup_id, player_id
from pokejev.export.schema import documents
from pokejev.game import seeds_for

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "runs"
SEASON1 = Path(os.environ.get("POKEJEV_RUNS") or RUNS)
season1_data = pytest.mark.skipif(not (SEASON1 / "tournament-ourbot").exists(), reason="Season 1 raw data not present")


def test_seed_namespace_pins_season_1_teams():
    assert seeds_for(1001) == {"battle": "sodium,b57c633d3e0ff2ab30fec0b93f681230",
                               "team_a": "sodium,5a962c8d164ba5379b49cf8ec26ce01b",
                               "team_b": "sodium,25a5b53c19e57df1603ff43a6afae1aa"}


def test_ids():
    assert [player_id(n) for n in ("FoulPlay", "pplx-decider-v1.3:free", "jev-1.14", "gemini-decision-1",
                                   "claude-opus-5.5@medium")] == [
        "foul-play", "pplx-decider-v1-3", "jev-1-14", "gemini-decision-1", "claude-opus-5-5-medium"]
    assert game_id("clef", "foul-play", 1010, False) == "clef-vs-foul-play-1010a"
    assert game_id("foul-play", "clef", 1010, True) == "foul-play-vs-clef-1010b"
    assert matchup_id("foul-play", "clef") == matchup_id("clef", "foul-play") == "clef--foul-play"
    assert decision_id("clef-vs-foul-play-1010a", "p2", 7) == "clef-vs-foul-play-1010a/p2/7"
    with pytest.raises(ValueError):
        player_id("...")


def test_schema_files_are_frozen():
    for name, doc in documents().items():
        committed = ROOT / "results" / "season-1" / "schema" / f"{name}.schema.json"
        assert json.loads(committed.read_text(encoding="utf-8")) == doc, name


def test_tar_zst_is_deterministic_and_ordered(tmp_path):
    files = [("x/b.json", b"{}\n"), ("x/a.json", b"[]\n"), ("top.txt", b"hi\n")]
    assets.write_tar_zst(tmp_path / "1.tar.zst", files)
    assets.write_tar_zst(tmp_path / "2.tar.zst", list(reversed(files)))
    assert (tmp_path / "1.tar.zst").read_bytes() == (tmp_path / "2.tar.zst").read_bytes()
    assert assets.read_tar_zst(tmp_path / "1.tar.zst") == dict(files)
    with pytest.raises(ValueError):
        with assets.TarZstWriter(tmp_path / "3.tar.zst") as tw:
            tw.add("b", b"")
            tw.add("a", b"")


def test_jsonl_zst_round_trip_and_sums(tmp_path):
    rows = [{"a": 0.1, "b": "é"}, {"a": 1e-07}]
    assets.write_jsonl_zst(tmp_path / "r.jsonl.zst", rows)
    assert list(assets.iter_jsonl_zst(tmp_path / "r.jsonl.zst")) == rows
    sums = assets.write_sha256sums(tmp_path, ["r.jsonl.zst"]).read_text()
    assert sums == f"{assets.sha256_file(tmp_path / 'r.jsonl.zst')}  r.jsonl.zst\n"


def test_raw_scrub_replaces_home_paths_only_in_errors_jsonl():
    line = b'{"trace": ["  File \\"/home/someone/.local/lib/python3.14/x.py\\", line 1"]}\n'
    out, n = rawasset.scrub("tournament/errors.jsonl", line)
    assert n == 1 and b"/home/" not in out and json.loads(out)["trace"][0].startswith('  File "~/.local')
    with pytest.raises(ValueError):
        rawasset.scrub("tournament/games/a__b/s1a/summary.json", line)
    assert rawasset.scrub("x/summary.json", b"{}") == (b"{}", 0)


def test_matrix_cells_follow_rank_order():
    def g(p1, p2, seed, half, winner):
        return {"id": game_id(p1, p2, seed, half == "b"), "matchup": matchup_id(p1, p2), "pair_seed": seed,
                "half": half, "winner_player": winner}
    rows = [g("b", "a", 1, "a", "a"), g("a", "b", 1, "b", "a"), g("b", "a", 2, "a", "b"), g("a", "b", 2, "b", "a")]
    doc = matrix.build(["a", "b"], rows)
    (cell,) = doc["cells"]
    assert (cell["a"], cell["b"], cell["a_wins"], cell["b_wins"], cell["games"]) == ("a", "b", 3, 1, 4)
    assert cell["pairs"] == {"a_sweeps": 1, "b_sweeps": 0, "splits": 1}
    assert cell["game_ids"] == ["b-vs-a-1a", "a-vs-b-1b", "b-vs-a-2a", "a-vs-b-2b"]


def test_money_is_exact_and_rounded():
    assert games.money([0.1] * 10) == 1.0
    assert games.money([0.0000004, 0.0000004]) == 0.000001


def test_started_at_reads_the_first_timestamp():
    assert games.started_at("|t:|1797061433\n|gametype|singles\n|t:|1797061500\n") == "2026-12-12T07:43:53Z"


def test_model_block_uses_the_most_common_price():
    rows = [{"model_build": "x/m-1", "forced": False, "cost_usd": c, "tokens_in": 1000} for c in (0.00024, 0.00024, 0.000192)]
    rows.append({"model_build": None, "forced": True, "cost_usd": 0.0, "tokens_in": 0})
    block = players.model_block("decision:x/m", "decision-model", rows)
    assert block == {"provider_slug": "x/m", "builds": [{"id": "x/m-1", "calls": 3}], "price_input_per_mtok_usd": 0.24}
    assert players.model_block("llm:x/m@medium", "llm", rows)["price_input_per_mtok_usd"] is None
    assert players.model_block("heuristic", "script", rows) is None


def test_level_bug_signal():
    class G:
        key = "x"
        def __init__(self, team):
            self.decisions = [{"prompt": f"## Your team\n{team}\n\n## Opponent"}]
    assert provenance.level_bug_signal(G("- [ACTIVE] Lokix Lokix | 100/100")) == "bug"
    assert provenance.level_bug_signal(G("- [ACTIVE] Lokix L82 | 100/100")) == "fixed"
    assert provenance.level_bug_signal(G("- [ACTIVE] Pikachu L92 | 100/100")) == "not-applicable"


@season1_data
def test_season_1_provenance_matches_the_run_order():
    from pokejev.export.raw import iter_games
    tour = iter_games(SEASON1 / "tournament-ourbot")
    doc = provenance.build(tour, SEASON1 / "tournament-ourbot" / "errors.jsonl")
    rows = doc["games"]
    assert len(rows) == 1820 and sum(1 for r in rows if r["harness"]["commit"] is None) == 1305
    signal = {(r["prompt_version"], r["level_bug_signal"]) for r in rows}
    assert ("s1.0", "fixed") not in signal and ("s1.1", "bug") not in signal
    assert sum(1 for r in rows if r["level_bug_signal"] == "bug") == 528
    assert sum(1 for r in rows if r["level_bug_signal"] == "fixed") == 200


@season1_data
def test_season_1_ratings_equal_the_harness_report():
    from pokejev import ratings as bt
    from pokejev.export import ratingsdoc
    from pokejev.export.season1 import PLAYERS
    root = SEASON1 / "tournament-ourbot"
    manifest = json.loads((root / "manifest.json").read_text())
    legacy = [manifest["names"][p] for p in manifest["players"]]
    doc = ratingsdoc.compute(bt.load_games(root), legacy, [p for p in legacy if PLAYERS[p][2] == "decision-model"])
    report = json.loads((root / "report" / "ratings.json").read_text())
    by_id = {r["id"]: r for r in doc["players"]}
    for legacy_name, rating in report["ratings"].items():
        assert by_id[player_id(legacy_name)]["rating"] == round(rating, 1)
    assert doc["leader"] == "foul-play" and doc["runner_up"] == "ourbot"
    assert doc["pairwise"]["gemini-decision-1"]["mammoth-1"]["fits_above"] == 667
    assert doc["jackknife"]["house_margin_over_best_entrant"] == {"house": "ourbot", "min": 169.2, "max": 209.1}
