"""ratings.json (results/season-1/schema/ratings.schema.json): the Bradley-Terry fit, seed-bootstrap intervals, rank
ranges, every pairwise gap and the leave-one-seed-out refits. Uses the harness's own pokejev.ratings, so the
numbers equal the leaderboard report's. A late entry's ratings.json is assembled by the same document() from a fit
that holds the season's field fixed (late.py)."""
from __future__ import annotations

import numpy as np

from .. import ratings as bt
from .ids import player_id
from .season1 import SEASON

REPS = 1000
RNG_SEED = 0
TIE_FITS = 975
ANCHOR = "Random"
FIT = "MAP Newton, Gaussian prior sd 1000 Elo, ties count half"


def _r1(x: float) -> float:
    return round(float(x), 1)


def record(games: list[dict], players: list[str]) -> dict[str, tuple[int, int]]:
    """(games played, games won) of each player."""
    return {p: (sum(1 for g in games if p in (g["p1"], g["p2"])), sum(1 for g in games if g["winner"] == p))
            for p in players}


def compute(games: list[dict], players: list[str], entrants: list[str], house: str | None = "OurBot",
            reps: int = REPS) -> dict:
    """games are pokejev.ratings game dicts (legacy names: p1, p2, winner, seed); entrants are the decision
    models. Returns the ratings.json body with public ids."""
    anchor = ANCHOR if ANCHOR in players else None
    fit = bt.fit_bt(players, games, anchor)
    boot = bt.bootstrap(players, games, anchor, reps=reps, seed=RNG_SEED)
    refits = []
    for seed in sorted({g["seed"] for g in games}):
        sub = [g for g in games if g["seed"] != seed]
        refits.append((seed, len(sub), bt.fit_bt(players, sub, anchor)))
    return document(players, fit, boot["samples"], boot["seeds"], refits, entrants, record(games, players),
                    len(games), house)


def document(players: list[str], fit: dict[str, float], samples: np.ndarray, seeds: int,
             refits: list[tuple[int, int, dict[str, float]]], entrants: list[str],
             records: dict[str, tuple[int, int]], games: int, house: str | None = "OurBot", fit_text: str = FIT) -> dict:
    """The ratings.json body from a fit (legacy name -> Elo), its bootstrap samples (reps x players, in players'
    order, one row per seed resample), the leave-one-seed-out refits (left-out seed, games, fit) and each player's
    record (games, wins)."""
    anchor = ANCHOR if ANCHOR in players else None
    S = samples
    reps = S.shape[0]
    unc = bt.summarize_bootstrap({"players": players, "samples": S, "seeds": seeds}, fit)
    idx = {p: i for i, p in enumerate(players)}
    order = sorted(players, key=lambda p: -fit[p])
    ranks = (-S).argsort(axis=1, kind="stable").argsort(axis=1, kind="stable") + 1
    first = np.argmax(S, axis=1)
    pid = {p: player_id(p) for p in players}

    rows = []
    for rank, p in enumerate(order, 1):
        rr = ranks[:, idx[p]]
        rows.append({
            "id": pid[p], "rank": rank, "rating": _r1(fit[p]), "ci95": [_r1(x) for x in unc["ci"][p]],
            "ci95_vs_field": [_r1(x) for x in unc["ci_field"][p]],
            "rank_range95": [int(np.percentile(rr, 2.5, method="inverted_cdf")),
                             int(np.percentile(rr, 97.5, method="inverted_cdf"))],
            "fits_first": int(np.sum(first == idx[p])), "games": records[p][0], "wins": records[p][1],
        })

    pairwise = {}
    for a in order:
        pairwise[pid[a]] = {}
        for b in order:
            if a != b:
                d = S[:, idx[a]] - S[:, idx[b]]
                pairwise[pid[a]][pid[b]] = {"gap": _r1(fit[a] - fit[b]),
                                            "ci95": [_r1(np.percentile(d, 2.5)), _r1(np.percentile(d, 97.5))],
                                            "fits_above": int(np.sum(d > 0))}

    def tied_with(ref: str, below: list[str]) -> list[str]:
        return [pid[p] for p in below if pairwise[pid[ref]][pid[p]]["fits_above"] < TIE_FITS]

    leader, runner_up = order[0], order[1]
    tied_leader = tied_with(leader, order[1:])
    tied_runner = tied_with(runner_up, order[2:]) if not tied_leader else []

    refit_rows = []
    for seed, n, r in refits:
        o = sorted(players, key=lambda p: -r[p])
        refit_rows.append({"left_out_seed": seed, "games": n, "leader": pid[o[0]], "runner_up": pid[o[1]],
                           "ratings": {pid[p]: _r1(r[p]) for p in order}})
    house = house if house in players else None
    margins = [r[house] - max(r[e] for e in entrants) for _, _, r in refits] if house else [0.0]
    jackknife = {
        "unit": "seed",
        "refits": refit_rows,
        "rating_range": {pid[p]: [_r1(min(r[p] for _, _, r in refits)), _r1(max(r[p] for _, _, r in refits))]
                         for p in order},
        "house_margin_over_best_entrant": {"house": pid[house] if house else "", "min": _r1(min(margins)),
                                           "max": _r1(max(margins))},
    }
    return {
        "schema": "pokejev.ratings/1", "season": SEASON, "games": games,
        "method": {
            "model": "bradley-terry",
            "fit": fit_text,
            "scale": "elo", "anchor": {"player": pid[anchor], "rating": 1000.0},
            "bootstrap": {"unit": "seed", "seeds": seeds, "reps": reps,
                          "rng": f"numpy.random.default_rng({RNG_SEED})"},
            "ci": 0.95,
            "tie_rule": f"tied when A is above B in fewer than {TIE_FITS} of the {reps} bootstrap fits",
            "rank_range_rule": "2.5th and 97.5th percentiles (inverted CDF) of the player's rank over the bootstrap fits",
        },
        "leader": pid[leader], "runner_up": pid[runner_up],
        "tied_with_leader": tied_leader, "tied_with_runner_up": tied_runner,
        "players": rows, "pairwise": pairwise, "jackknife": jackknife,
    }
