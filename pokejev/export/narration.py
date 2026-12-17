"""Narration for replay files (results/season-1/schema/replay.schema.json): @pkmn/view's LogFormatter over each game's
protocol.

sim/narrate.mjs returns one entry per protocol line, the plain text a spectator reads for it or None, with
the players under their display names (season1.PLAYERS, or a late entry's own name) rather than the truncated harness names in the
|player| lines. Its header describes the perspective and how the formatter's markup becomes plain text.
"""
from __future__ import annotations

from collections import deque
from collections.abc import Iterable, Iterator
from dataclasses import replace

from .logindex import protocol_lines
from .nodejs import SIM, jsonl_map
from .raw import RawGame
from .season1 import PLAYERS

SCRIPT = SIM / "narrate.mjs"


class NarrationError(RuntimeError):
    """sim/narrate.mjs could not narrate a game."""


def display_names(raw: RawGame, extra: dict[str, str] | None = None) -> dict[str, str]:
    """The players' display names by side, e.g. {"p1": "Foul Play", "p2": "OurBot"}. extra (harness name -> display
    name) names players the season does not list, such as a late entry."""
    extra = extra or {}
    return {side: extra[name] if name in extra else PLAYERS[name][0] for side, name in raw.legacy.items()}


def narrate(items: Iterable[tuple[str, list[str], dict[str, str]]],
            workers: int = 2) -> Iterator[tuple[str, list[str | None]]]:
    """(key, narration) for each (key, protocol, display names by side), in input order."""
    pending: deque[tuple[str, int]] = deque()

    def messages():
        for key, protocol, names in items:
            pending.append((key, len(protocol)))
            yield {"id": key, "protocol": protocol, "names": names}

    for reply in jsonl_map(SCRIPT, messages(), workers):
        key, lines = pending.popleft()
        if "error" in reply:
            raise NarrationError(f"{key}: {reply['error']}")
        if reply.get("id") != key or len(reply["narration"]) != lines:
            raise NarrationError(f"{key}: reply does not match the protocol it was sent")
        yield key, reply["narration"]


def narrate_games(games: Iterable[RawGame], workers: int = 2,
                  extra: dict[str, str] | None = None) -> Iterator[tuple[str, list[str | None]]]:
    """(game id, narration) for each game, in input order, read through private copies of the games. extra is
    passed to display_names."""
    def items():
        for g in games:
            g = replace(g)
            yield g.id, protocol_lines(g.spectator), display_names(g, extra)
    return narrate(items(), workers)


def narrate_all(games: Iterable[RawGame], workers: int = 2) -> dict[str, list[str | None]]:
    """{game_id: narration} for every game."""
    return dict(narrate_games(games, workers))
