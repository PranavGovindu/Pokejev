"""awards.json (results/season-1/schema/awards.schema.json): rule-based awards and the season's ranked highlights.

Every winner follows from ``ratings.json``, ``players.json`` stats and ``games.jsonl``; nothing is picked
by hand. Two players are tied when the higher-rated one finished above the other in fewer than 975 of
1,000 bootstrap fits (scaled to the number of fits), i.e. the 95% interval of their rating gap includes 0.
"""
from __future__ import annotations

from typing import Mapping

from .ids import player_id
from .season1 import PLAYERS, SEASON

KINDS = {player_id(k): v[2] for k, v in PLAYERS.items()}
NAMES = {player_id(k): v[0] for k, v in PLAYERS.items()}
CHAMPION_PER_1000 = 950
TIE_PER_1000 = 975
HIGHLIGHT = ("rank", "title", "game", "focus_turns", "why")


def _n(x: int) -> str:
    return f"{x:,}"


def _at_least(per_1000: int, reps: int) -> int:
    return -(-per_1000 * reps // 1000)


def _ties(pid: str, others: list[str], pairwise: dict, tie: int) -> tuple[list[str], list[str]]:
    """Split ``others`` into the players tied with ``pid`` and those it is separated from."""
    tied = [o for o in others if pairwise[pid][o]["fits_above"] < tie]
    return tied, [o for o in others if o not in tied]


def _and(parts: list[str]) -> str:
    return ", ".join(parts[:-1]) + (" and " if len(parts) > 1 else "") + parts[-1]


def _fits(pid: str, others: list[str], pairwise: dict, names: Mapping[str, str]) -> str:
    return _and([f"{names[o]} in {_n(pairwise[pid][o]['fits_above'])}" for o in others])


def _rated_award(aid: str, title: str, rule: str, pool: list[str], ratings: dict, pairwise: dict, reps: int,
                 tie: int, names: Mapping[str, str]) -> dict | None:
    """The top-rated player of ``pool`` (in rating order), listed with the pool members tied with it."""
    if not pool:
        return None
    top, rest = pool[0], pool[1:]
    tied, apart = _ties(top, rest, pairwise, tie)
    lo, hi = ratings[top]["ci95"]
    basis = f"{names[top]} rated {ratings[top]['rating']:.1f} (95% CI {lo:.1f} to {hi:.1f})"
    if tied:
        basis += f"; tied with {_and([names[t] for t in tied])}: above {_fits(top, tied, pairwise, names)} of {_n(reps)} fits"
    if apart:
        nearest = min(apart, key=lambda o: (pairwise[top][o]["fits_above"], o))
        basis += (f"; {'separated from the rest' if tied else 'separated from every other'}, nearest "
                  f"{names[nearest]} ({_n(pairwise[top][nearest]['fits_above'])} of {_n(reps)})")
    return {"id": aid, "title": title, "rule": rule, "winner": top, "tied_with": tied,
            "value": ratings[top]["rating"], "basis": basis, "game": None}


def build(ratings_doc: dict, players_stats: Mapping[str, dict], games_rows: list[dict], highlights: list[dict],
          kinds: Mapping[str, str] | None = None, names: Mapping[str, str] | None = None) -> dict:
    """The awards.json document: {"schema", "season", "awards": [...], "highlights": [...]}.

    ``ratings_doc`` has the ratings.schema.json shape (``players`` and ``pairwise``; ``method.bootstrap.reps``
    is the number of fits, else the sum of ``fits_first``). ``players_stats`` is ``stats.player_stats`` for
    the tournament. ``games_rows`` are games.jsonl rows: only ``set == "tournament"`` rows compete, and every
    row's id can be a highlight's game. ``highlights`` are the ranked records {rank, title, game, focus_turns,
    why}; they come out in rank order, and a game missing from ``games_rows`` raises ValueError. ``kinds``
    and ``names`` default to the Season 1 registry. Awards whose rule finds no winner are left out."""
    kinds = kinds or KINDS
    names = names or NAMES
    ratings = {p["id"]: p for p in ratings_doc["players"]}
    order = [p["id"] for p in sorted(ratings_doc["players"], key=lambda p: p["rank"])]
    pairwise = ratings_doc["pairwise"]
    reps = (ratings_doc.get("method") or {}).get("bootstrap", {}).get("reps") or sum(p["fits_first"] for p in ratings.values())
    first, tie = _at_least(CHAMPION_PER_1000, reps), _at_least(TIE_PER_1000, reps)
    tie_rule = (f"A player is tied with the winner when the winner finished above it in fewer than {_n(tie)} of "
                f"the {_n(reps)} bootstrap fits.")
    games = sorted((g for g in games_rows if g["set"] == "tournament"), key=lambda g: g["id"])
    awards = []

    leader = order[0]
    if ratings[leader]["fits_first"] >= first:
        tied, _ = _ties(leader, order[1:], pairwise, tie)
        basis = f"{names[leader]} first in {_n(ratings[leader]['fits_first'])} of {_n(reps)} fits"
        if tied:
            basis += f"; tied with {_and([names[t] for t in tied])}"
        awards.append({"id": "champion", "title": "Champion",
                       "rule": f"Rank 1, if it is first in at least {_n(first)} of the {_n(reps)} bootstrap fits. {tie_rule}",
                       "winner": leader, "tied_with": tied, "value": ratings[leader]["fits_first"],
                       "basis": basis, "game": None})

    for aid, title, rule, pool in (
            ("best-decision-model", "Best decision model",
             f"The top-rated decision model, listed with every decision model tied with it. {tie_rule}",
             [p for p in order if kinds.get(p) == "decision-model"]),
            ("best-script", "Best script",
             f"The top-rated bot without search, listed with every such bot tied with it. {tie_rule}",
             [p for p in order if kinds.get(p) in ("script", "random")])):
        if award := _rated_award(aid, title, rule, pool, ratings, pairwise, reps, tie, names):
            awards.append(award)

    upsets = [g for g in games if g.get("upset_rating_gap")]
    if upsets:
        g = min(upsets, key=lambda g: (-g["upset_rating_gap"], g["id"]))
        loser = g["p2"]["player"] if g["winner"] == "p1" else g["p1"]["player"]
        winner = g["winner_player"]
        awards.append({"id": "upset-of-the-season", "title": "Upset of the season",
                       "rule": "The win with the largest rating gap: the loser's rating minus the winner's.",
                       "winner": winner, "tied_with": [], "value": g["upset_rating_gap"],
                       "basis": (f"{names[winner]} ({ratings[winner]['rating']:.1f}) beat {names[loser]} "
                                 f"({ratings[loser]['rating']:.1f}), {g['upset_rating_gap']:.1f} points higher, in "
                                 f"{g['turns']} turns, seed {g['pair_seed']}{g['half']}"),
                       "game": g["id"]})

    models = [p for p in order if kinds.get(p) == "decision-model" and p in players_stats]
    if models:
        rate = {p: players_stats[p]["immunities"]["avoidable_per_100_free"] for p in models}
        best = min(models, key=lambda p: (rate[p], p))
        imm, dec = players_stats[best]["immunities"], players_stats[best]["decisions"]
        nxt = min((p for p in models if rate[p] > rate[best]), key=lambda p: (rate[p], p), default=None)
        basis = (f"{names[best]}: {imm['avoidable']} avoidable immunity hits in {_n(dec['free_decisions'])} free "
                 f"decisions, {rate[best]:.2f} per 100")
        if nxt:
            basis += f"; next {names[nxt]} at {rate[nxt]:.2f}"
        awards.append({"id": "cleanest-decision-model", "title": "Cleanest decision model",
                       "rule": "The decision model with the fewest avoidable immunity hits per 100 free decisions.",
                       "winner": best, "tied_with": [p for p in models if p != best and rate[p] == rate[best]],
                       "value": rate[best], "basis": basis, "game": None})

    if games:
        g = min(games, key=lambda g: (-g["turns"], g["id"]))
        others = sum(1 for x in games if x["turns"] == g["turns"]) - 1
        basis = (f"{names[g['p1']['player']]} vs {names[g['p2']['player']]}, seed {g['pair_seed']}{g['half']}: "
                 f"{g['turns']} turns, won by {names[g['winner_player']]}")
        if others:
            basis += f"; {others} other game{'s' if others > 1 else ''} also lasted {g['turns']} turns"
        awards.append({"id": "longest-game", "title": "Longest game",
                       "rule": "The game with the most turns; a tie goes to the first game by id.",
                       "winner": g["winner_player"], "tied_with": [], "value": g["turns"], "basis": basis,
                       "game": g["id"]})

    known = {g["id"] for g in games_rows}
    for h in highlights:
        if h["game"] not in known:
            raise ValueError(f"highlight {h['rank']} refers to {h['game']}, which is not among the game rows")
    return {"schema": "pokejev.awards/1", "season": SEASON, "awards": awards,
            "highlights": [{k: list(h[k]) if k == "focus_turns" else h[k] for k in HIGHLIGHT}
                           for h in sorted(highlights, key=lambda h: h["rank"])]}
