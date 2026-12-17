import json
from pathlib import Path

import pytest

from pokejev.cli import ROOT, main, pair_jobs

pytestmark = pytest.mark.skipif(not (ROOT / "vendor/pokemon-showdown/dist/sim").exists(),
                                reason="simulator not built (run scripts/setup_sim.sh)")


def test_pair_jobs_swap_sides_per_seed():
    jobs = pair_jobs("x", "y", [5, 6], Path("/tmp"), "t", {})
    assert [(j.p1, j.p2, j.seed, j.swapped) for j in jobs] == [
        ("x", "y", 5, False), ("y", "x", 5, True), ("x", "y", 6, False), ("y", "x", 6, True)]


def _games(root: Path) -> dict:
    out = {}
    for f in root.rglob("summary.json"):
        s = json.loads(f.read_text())
        out[s["game"]] = (s["winner_side"], s["turns"], (f.parent / "inputlog.txt").read_text(),
                          [json.loads(line)["chosen"]["choice"] for line in (f.parent / "decisions.jsonl").open()])
    return out


def test_parallel_batch_matches_serial_runs(tmp_path):
    main(["batch", "--a", "heuristic", "--b", "random", "--seeds", "11", "12", "--jobs", "4", "--out", str(tmp_path / "par")])
    for seed in ("11", "12"):
        main(["pair", "--a", "heuristic", "--b", "random", "--seed", seed, "--out", str(tmp_path / "ser")])
    par, ser = _games(tmp_path / "par"), _games(tmp_path / "ser")
    assert sorted(par) == ["s11a", "s11b", "s12a", "s12b"]
    assert par == ser
    batch = json.loads(next((tmp_path / "par").rglob("batch.json")).read_text())
    assert batch["games"] == 4 and batch["jobs"] == 4
    for d in (tmp_path / "par").glob("*_batch/*/"):
        assert {p.name for p in d.iterdir()} >= {"decisions.jsonl", "replay.html", "summary.json", "inputlog.txt"}
