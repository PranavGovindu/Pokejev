"""log_index (results/season-1/schema/decision.schema.json): where in a replay's protocol each decision's request was
issued.

sim/replay_index.mjs replays a game's input log on the pinned simulator and counts, for every request that
needed a choice, the protocol lines emitted before the request reached the side. The decision belongs
between protocol[log_index - 1], the last line the player had seen, and protocol[log_index], the "|" that
opens the battle's answer: after |turn|N for a move, after the end of the turn for a forced switch, and right
after the move that interrupted the turn for a U-turn style switch or a Revival Blessing target.

Every game must replay exactly: the replayed protocol and input log equal the raw files, each side gets one
request per decision record, and each request's turn and kind (move, switch, revive) match the record's.
Anything else raises ParityError.
"""
from __future__ import annotations

from collections import deque
from collections.abc import Iterable, Iterator
from dataclasses import replace

from . import decisions
from .nodejs import SIM, jsonl_map
from .raw import RawGame

SCRIPT = SIM / "replay_index.mjs"


def protocol_lines(spectator: str) -> list[str]:
    """A spectator log as a replay's protocol array: one entry per line, with the |t:| timestamp lines
    dropped and every other line, including the bare "|" separators, kept exactly."""
    lines = spectator.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return [line for line in lines if not line.startswith("|t:|")]


class ParityError(ValueError):
    """The replayed battle does not reproduce the logged one."""


def _first_difference(a: list[str], b: list[str]) -> str:
    i = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    return f"line {i}: {a[i] if i < len(a) else '<end>'!r} vs {b[i] if i < len(b) else '<end>'!r}"


def check(raw: RawGame, reply: dict) -> dict[tuple[str, int], int]:
    """Verify one replay against the raw game and map each decision (side, seq) to its log_index."""
    if "error" in reply:
        raise ParityError(f"{raw.key}: replay failed: {reply['error']}")
    protocol = protocol_lines(raw.spectator)
    replayed = protocol_lines(reply["spectator"])
    if replayed != protocol:
        raise ParityError(f"{raw.key}: replayed protocol differs from spectator.log at "
                          f"{_first_difference(replayed, protocol)}")
    if reply["inputlog"] != raw.inputlog:
        raise ParityError(f"{raw.key}: replayed input log differs from inputlog.txt at "
                          f"{_first_difference(reply['inputlog'].split(chr(10)), raw.inputlog.split(chr(10)))}")
    rows, _ = decisions.build(raw)
    index = {}
    for side in ("p1", "p2"):
        requests = [r for r in reply["requests"] if r[0] == side]
        records = sorted((r for r in rows if r["side"] == side), key=lambda r: r["seq"])
        if len(requests) != len(records):
            raise ParityError(f"{raw.key}: {side} got {len(requests)} choice requests but has {len(records)} decisions")
        last = 0
        for (_, at, turn, kind), row in zip(requests, records):
            where = f"{raw.key} {side}/{row['seq']}"
            if (turn, kind) != (row["turn"], row["request"]):
                raise ParityError(f"{where}: request is turn {turn} {kind}, decision is turn {row['turn']} {row['request']}")
            if not last < at < len(protocol) or protocol[at] != "|":
                raise ParityError(f"{where}: log_index {at} is not at a choice point")
            index[(side, row["seq"])] = last = at
    return index


def iter_indices(games: Iterable[RawGame], workers: int = 2) -> Iterator[tuple[str, dict[tuple[str, int], int]]]:
    """(game id, {(side, seq): log_index}) for each game, in input order. Each game is read through a private
    copy, so the caller's RawGame objects do not keep the decision records cached."""
    pending: deque[RawGame] = deque()

    def messages():
        for g in games:
            g = replace(g)
            pending.append(g)
            yield {"id": g.id, "inputlog": g.inputlog}

    for reply in jsonl_map(SCRIPT, messages(), workers):
        g = pending.popleft()
        if reply.get("id") != g.id:
            raise ParityError(f"{g.key}: reply for {reply.get('id')!r} out of order")
        yield g.id, check(g, reply)


def compute_all(games: Iterable[RawGame], workers: int = 2) -> dict[str, dict[tuple[str, int], int]]:
    """{game_id: {(side, seq): log_index}} for every game, after the parity checks above."""
    return dict(iter_indices(games, workers))
