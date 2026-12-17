"""matrix.json (results/season-1/schema/matrix.schema.json): one cell per matchup, the higher-ranked player first."""
from __future__ import annotations

from collections import defaultdict

from .ids import matchup_id
from .season1 import SEASON


def build(order: list[str], games: list[dict], only: str | None = None) -> dict:
    """order: player ids by rank. games: games.jsonl rows (tournament set). only: keep just this player's
    matchups (a late entry's games)."""
    rank = {p: i for i, p in enumerate(order)}
    by_matchup = defaultdict(list)
    for g in games:
        by_matchup[g["matchup"]].append(g)
    cells = []
    for i, a in enumerate(order):
        for b in order[i + 1:]:
            if only is not None and only not in (a, b):
                continue
            gs = sorted(by_matchup[matchup_id(a, b)], key=lambda g: (g["pair_seed"], g["half"]))
            a_wins = sum(1 for g in gs if g["winner_player"] == a)
            pairs = defaultdict(list)
            for g in gs:
                pairs[g["pair_seed"]].append(g["winner_player"])
            sweeps = {p: sum(1 for w in pairs.values() if len(w) == 2 and set(w) == {p}) for p in (a, b)}
            cells.append({"matchup": matchup_id(a, b), "a": a, "b": b, "a_wins": a_wins, "b_wins": len(gs) - a_wins,
                          "games": len(gs), "pairs": {"a_sweeps": sweeps[a], "b_sweeps": sweeps[b],
                                                      "splits": sum(1 for w in pairs.values() if len(set(w)) == 2)},
                          "game_ids": [g["id"] for g in gs]})
    assert all(rank[c["a"]] < rank[c["b"]] for c in cells)
    return {"schema": "pokejev.matrix/1", "season": SEASON, "order": order, "cells": cells}
