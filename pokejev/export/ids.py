"""Public identifiers: player, game, matchup and decision ids (their patterns are in results/season-1/schema/).

Season 1 logs use the harness's display names ("FoulPlay", "jev-1.14"). Public ids are lowercase slugs
without dots, because static hosts route on file extensions.
"""
from __future__ import annotations

import re

SLUG = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")

LEGACY = {
    "FoulPlay": "foul-play",
    "OurBot": "ourbot",
    "SimpleHeuristics": "simple-heuristics",
    "Random": "random",
    "pplx-decider-v1.3:free": "pplx-decider-v1-3",
    "d1.3-ultra": "d1-3-ultra",
    "microsoft-decision-1.1": "microsoft-decision-1-1",
    "jev-1.14": "jev-1-14",
}


def player_id(legacy_name: str) -> str:
    """Public id for a harness player name; unlisted names are lowercased and non-alphanumerics become '-'."""
    pid = LEGACY.get(legacy_name) or re.sub(r"[^a-z0-9]+", "-", legacy_name.lower()).strip("-")
    if not SLUG.match(pid):
        raise ValueError(f"cannot make a player id from {legacy_name!r}")
    return pid


def game_id(p1: str, p2: str, pair_seed: int, swapped: bool) -> str:
    return f"{p1}-vs-{p2}-{pair_seed}{'b' if swapped else 'a'}"


def matchup_id(a: str, b: str) -> str:
    return "--".join(sorted((a, b)))


def decision_id(game: str, side: str, seq: int) -> str:
    return f"{game}/{side}/{seq}"
