"""Replay and prompts files and the decisions asset rows (results/season-1/schema/replay.schema.json,
prompts.schema.json and decision.schema.json).

A replay file holds everything the replay theater needs to show one game without a simulator: the protocol
(the spectator log without its |t:| lines), the input log, every decision with the log_index of its request,
the timeline, KOs and Tera from the protocol facts, and one narration entry per protocol line.

Decisions in a replay file, like the entries of a prompts file, follow the input log's choice lines. That is
the order in which the battle took the choices, and also the order of their requests (by log_index, then
side), so decisions[i] and prompts[i] both belong to the i-th choice line of the input log.
"""
from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, replace

from . import decisions
from .decisions import CHOICE_LINE
from .logindex import iter_indices, protocol_lines
from .narration import narrate_games
from .raw import RawGame
from .season1 import SEASON

TIMELINE_COLS = ["turn", "p1_team_hp", "p2_team_hp", "p1_alive", "p2_alive"]
PROBABILITY_DP = 6


def inputlog_lines(inputlog: str) -> list[str]:
    lines = inputlog.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def choice_order(inputlog: str) -> list[tuple[str, int]]:
    """(side, seq) of every choice line, in input log order."""
    seqs = {"p1": 0, "p2": 0}
    order = []
    for line in inputlog_lines(inputlog):
        if m := CHOICE_LINE.match(line):
            side = m.group(1)
            order.append((side, seqs[side]))
            seqs[side] += 1
    return order


def in_log_order(raw: RawGame, entries: Iterable[dict]) -> list[dict]:
    """Decision rows or prompt entries in input log order. They must cover every choice line exactly once."""
    entries = list(entries)
    by_key = {(e["side"], e["seq"]): e for e in entries}
    order = choice_order(raw.inputlog)
    if len(entries) != len(order) or set(by_key) != set(order):
        raise ValueError(f"{raw.key}: {len(entries)} entries for {len(order)} choice lines in the input log")
    return [by_key[k] for k in order]


def empty_facts() -> dict:
    """Protocol facts with no timeline rows, KOs or Tera (protocol.parse supplies the real ones)."""
    return {"timeline": [], "kos": [], "tera": []}


def _fact(facts, name: str):
    return facts[name] if isinstance(facts, Mapping) else getattr(facts, name)


def replay_decision(row: dict) -> dict:
    """A decision row as a replay file stores it: without game and player, probabilities at 6 decimals."""
    d = {k: v for k, v in row.items() if k not in ("game", "player")}
    if d["probabilities"] is not None:
        d["probabilities"] = [round(p, PROBABILITY_DP) for p in d["probabilities"]]
    return d


def build_replay(raw: RawGame, rows: Iterable[dict], facts, narration: list[str | None], prompt_version: str,
                 season: str = SEASON) -> dict:
    """One replay file (replay.schema.json).

    rows are the game's decision rows with log_index set (decisions.build(raw, index) or asset_rows); facts
    holds timeline (protocol.parse rows), kos and tera, as a mapping or as attributes; narration has one entry
    per protocol line."""
    protocol = protocol_lines(raw.spectator)
    if len(narration) != len(protocol):
        raise ValueError(f"{raw.key}: {len(narration)} narration entries for {len(protocol)} protocol lines")
    rows = in_log_order(raw, rows)
    last = 1
    for r in rows:
        at = r["log_index"]
        if not last <= at < len(protocol) or protocol[at] != "|":
            raise ValueError(f"{raw.key} {r['side']}/{r['seq']}: log_index {at} is not a choice point (unset?)")
        last = at
    s = raw.summary
    teams = s["team_label"]
    team_seed = {teams[side]: s["seeds"][f"{side}_team"] for side in ("p1", "p2")}
    return {
        "schema": "pokejev.replay/1", "id": raw.id, "season": season, "format": s["format"],
        "players": {side: {"id": raw.players[side], "team": teams[side]} for side in ("p1", "p2")},
        "seed": {"pair": s["pair_seed"], "half": raw.half, "battle": s["seeds"]["battle"],
                 "team_a": team_seed["A"], "team_b": team_seed["B"]},
        "winner": s["winner_side"], "turns": s["turns"],
        "protocol": protocol, "inputlog": inputlog_lines(raw.inputlog),
        "decisions": [replay_decision(r) for r in rows],
        "timeline": {"cols": list(TIMELINE_COLS), "rows": _fact(facts, "timeline")},
        "kos": _fact(facts, "kos"), "tera": _fact(facts, "tera"),
        "narration": list(narration), "prompt_version": prompt_version,
    }


def build_prompts(raw: RawGame, prompt_entries: Iterable[dict], season: str = SEASON) -> dict:
    """One prompts file (prompts.schema.json): the exact prompt of every decision, in input log order."""
    return {
        "schema": "pokejev.prompts/1", "season": season, "game": raw.id, "question": decisions.question(raw),
        "prompts": [{"side": p["side"], "seq": p["seq"], "text": p["text"], "sha256": p["sha256"]}
                    for p in in_log_order(raw, prompt_entries)],
    }


def asset_rows(rows: Iterable[dict], log_index: Mapping[str, Mapping[tuple[str, int], int]]) -> list[dict]:
    """Decisions asset rows: each row with its log_index (logindex.compute_all) and full-precision
    probabilities, ordered by (game id, side, seq) with seq compared as a number."""
    out = [{**r, "log_index": log_index[r["game"]][(r["side"], r["seq"])]} for r in rows]
    out.sort(key=lambda r: (r["game"], r["side"], r["seq"]))
    return out


def dumps(doc: dict) -> bytes:
    """A file or JSONL row as written: compact UTF-8 JSON in the key order built here, shortest round-trip
    floats, and a trailing newline."""
    return (json.dumps(doc, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")


@dataclass
class Exported:
    """One game's replay and prompts files, and its decision rows with log_index (full precision)."""

    id: str
    replay: bytes
    prompts: bytes
    rows: list[dict]


def export_games(games: Iterable[RawGame], prompt_version: Callable[[RawGame], str],
                 facts: Callable[[RawGame], object] = lambda raw: empty_facts(),
                 workers: int = 1) -> Iterator[Exported]:
    """Export each game, streamed in input order. The simulator replay (log_index and its parity checks) and
    the narration each run in `workers` Node processes alongside this one."""
    games = list(games)
    for raw, (gid, index), (nid, narration) in zip(games, iter_indices(games, workers),
                                                   narrate_games(games, workers)):
        raw = replace(raw)
        if not gid == nid == raw.id:
            raise RuntimeError(f"{raw.key}: replay index and narration out of step ({gid}, {nid})")
        rows, prompts = decisions.build(raw, index)
        yield Exported(raw.id, dumps(build_replay(raw, rows, facts(raw), narration, prompt_version(raw))),
                       dumps(build_prompts(raw, prompts)), rows)
