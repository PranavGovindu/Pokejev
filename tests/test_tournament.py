import json
import random

import pytest

from pokejev import agents
from pokejev.cli import ROOT, main
from pokejev.ratings import bootstrap, fit_bt, matrix, summarize_bootstrap
from pokejev.render import Action
from pokejev.tournament import schedule

needs_sim = pytest.mark.skipif(not (ROOT / "vendor/pokemon-showdown/dist/sim").exists(),
                               reason="simulator not built (run scripts/setup_sim.sh)")


def _games(results):
    return [{"p1": a, "p2": b, "winner": w, "pair": (f"{a}-{b}", k // 2), "seed": k % 5}
            for k, (a, b, w) in enumerate(results)]


def test_bt_orders_players_and_anchors():
    rng = random.Random(0)
    strength = {"A": 2.0, "B": 1.0, "C": 0.0}
    results = []
    for _ in range(300):
        a, b = rng.sample(list(strength), 2)
        p = 1 / (1 + pow(2.718281828, strength[b] - strength[a]))
        results.append((a, b, a if rng.random() < p else b))
    r = fit_bt(["A", "B", "C"], _games(results), anchor="C")
    assert r["C"] == pytest.approx(1000)
    assert r["A"] > r["B"] > r["C"]
    assert r["A"] - r["C"] == pytest.approx(2 * 400 / 2.302585, rel=0.35)


def test_bt_stays_finite_for_winless_player_and_ci_covers_estimate():
    games = _games([("A", "B", "A")] * 10 + [("A", "B", "B")] * 4 + [("A", "C", "A")] * 6 + [("B", "C", "B")] * 6)
    r = fit_bt(["A", "B", "C"], games, anchor="C")
    assert all(abs(v) < 5000 for v in r.values()) and r["A"] > r["B"] > 1000
    unc = summarize_bootstrap(bootstrap(["A", "B", "C"], games, anchor="C", reps=200), r)
    assert unc["ci"]["A"][0] <= r["A"] <= unc["ci"]["A"][1]
    assert unc["leader"] == "A" and abs(sum(unc["p_first"].values()) - 1) < 1e-9


def test_seed_bootstrap_resamples_whole_seeds():
    # B beats A on every game of seed 0 and loses every other game: resampling by seed must
    # sometimes drop seed 0 entirely (B never wins) and sometimes stack it.
    games = [{"p1": "A", "p2": "B", "winner": "B" if s == 0 else "A", "seed": s, "pair": ("A-B", s)}
             for s in range(5) for _ in range(4)]
    boot = bootstrap(["A", "B"], games, anchor="A", reps=300)
    b = boot["samples"][:, 1]
    assert boot["seeds"] == 5 and b.min() < b.max()


def test_unknown_winner_raises():
    with pytest.raises(ValueError):
        fit_bt(["A", "B"], [{"p1": "A", "p2": "B", "winner": "C", "seed": 0}], anchor="A")


def test_matrix_counts():
    m = matrix(["A", "B"], _games([("A", "B", "A"), ("B", "A", "A"), ("A", "B", None)]))
    assert m["A"]["B"] == [2, 3] and m["B"]["A"] == [0, 3]


def test_schedule_is_seed_major_and_swapped(tmp_path):
    g = schedule(["heuristic", "random", "llm:x/y"], [1, 2], tmp_path)
    assert len(g) == 3 * 2 * 2
    assert [x.seed for x in g[:6]] == [1] * 6
    assert (g[0].p1, g[0].p2, g[0].swapped) == (g[1].p2, g[1].p1, not g[1].swapped)


def test_api_failure_aborts_instead_of_random_fallback(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("HTTP 429: rate limited")
    monkeypatch.setattr(agents, "_post", boom)
    acts = [Action(1, "move 1", "x", "move", "a"), Action(2, "move 2", "y", "move", "b")]
    with pytest.raises(agents.AgentUnavailable):
        agents.DecisionAgent("a/b").decide("state", acts, None, random.Random(0))
    with pytest.raises(agents.AgentUnavailable):
        agents.ChatAgent("a/b").decide("state", acts, None, random.Random(0))


@needs_sim
def test_tournament_resumes_and_rates(tmp_path):
    args = ["tournament", "--dir", str(tmp_path), "--players", "heuristic", "random", "--pairs", "2", "--jobs", "2"]
    assert main(args) == 0
    done = sorted(tmp_path.glob("games/*/*/summary.json"))
    assert len(done) == 4
    first = {p: p.read_text() for p in done}
    done[0].unlink()
    assert main(args) == 0
    assert sorted(tmp_path.glob("games/*/*/summary.json")) == done
    assert json.loads(done[0].read_text())["winner"] == json.loads(first[done[0]])["winner"]
    assert done[1].read_text() == first[done[1]]
    assert main(["ratings", "--dir", str(tmp_path), "--reps", "50"]) == 0
    rep = json.loads((tmp_path / "report/ratings.json").read_text())
    assert rep["ratings"]["Random"] == 1000 and rep["games"] == 4
    assert (tmp_path / "report/leaderboard.png").stat().st_size > 1000
    assert "Head-to-head" in (tmp_path / "report/leaderboard.html").read_text()


@needs_sim
def test_appended_player_reuses_games_and_failures_stop_the_run(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    base = ["tournament", "--dir", str(tmp_path), "--pairs", "2", "--jobs", "1", "--env-file", str(tmp_path / "none")]
    assert main(base + ["--players", "heuristic", "random"]) == 0
    before = {p: p.stat().st_mtime_ns for p in tmp_path.glob("games/*/*/summary.json")}
    with pytest.raises(SystemExit):
        main(base + ["--players", "random", "heuristic"])
    rc = main(base + ["--players", "heuristic", "random", "decision:nobody/missing", "--max-failures", "2"])
    assert rc == 1
    assert {p: p.stat().st_mtime_ns for p in tmp_path.glob("games/*/*/summary.json")} == before
    errors = (tmp_path / "errors.jsonl").read_text().splitlines()
    assert len(errors) == 2 and all("AgentUnavailable" in e for e in errors)


@needs_sim
@pytest.mark.skipif(not (ROOT / "vendor/foul-play/.venv/bin/python").exists(),
                    reason="Foul Play not set up (run scripts/setup_foulplay.sh)")
def test_foulplay_plays_a_full_game(tmp_path):
    assert main(["game", "--p1", "foulplay@2000", "--p2", "random", "--seed", "3", "--out", str(tmp_path)]) == 0
    s = json.loads(next(tmp_path.rglob("summary.json")).read_text())
    assert s["winner"] in ("FoulPlay-2000", "Random") and s["turns"] > 0
    assert s["p1"]["invalid_outputs"] == 0 and s["p1"]["fallbacks"] == 0
    rows = [json.loads(x) for x in next(tmp_path.rglob("decisions.jsonl")).open()]
    fp = [r for r in rows if r["player"] == "FoulPlay-2000"]
    assert fp and all(r["iterations"] >= 2000 for r in fp if not r.get("forced"))


@needs_sim
def test_heuristic_bot_terastallizes(tmp_path):
    for seed in ("21", "22", "23"):
        main(["pair", "--a", "heuristic", "--b", "random", "--seed", seed, "--out", str(tmp_path)])
    choices = [json.loads(x)["chosen"]["choice"] for f in tmp_path.rglob("decisions.jsonl") for x in f.open()
               if json.loads(x)["player"] == "SimpleHeuristics"]
    assert any("terastallize" in c for c in choices)


@needs_sim
def test_more_pairs_extend_a_run_but_changed_seeds_are_refused(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    base = ["tournament", "--dir", str(tmp_path), "--jobs", "1", "--env-file", str(tmp_path / "none"),
            "--players", "heuristic", "random"]
    assert main(base + ["--pairs", "1"]) == 0
    first = {p: p.stat().st_mtime_ns for p in tmp_path.glob("games/*/*/summary.json")}
    assert main(base + ["--pairs", "2"]) == 0
    games = list(tmp_path.glob("games/*/*/summary.json"))
    assert len(games) == 4 and all(p.stat().st_mtime_ns == t for p, t in first.items())
    with pytest.raises(SystemExit):
        main(base + ["--pairs", "2", "--seed-base", "2000"])
