"""Read a tournament's raw run folder exactly as the harness wrote it."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

from .ids import game_id, matchup_id, player_id

TEAM_LINE = re.compile(r"^- \[(?:ACTIVE|bench)\] (.+?) (?:L\d+|\1) \| ", re.M)


@dataclass
class RawGame:
    """One game folder: games/<p1>__<p2>/s<seed><a|b>/ with summary.json, decisions.jsonl, inputlog.txt,
    spectator.log and replay.html. set is "tournament" or "exhibition"."""

    set: str
    root: Path
    dir: Path
    summary: dict = field(repr=False)
    prefix: str = ""

    @property
    def key(self) -> str:
        return f"{self.dir.parent.name}/{self.dir.name}"

    @property
    def raw_path(self) -> str:
        """Path of this game's folder inside the raw asset, whose paths are relative to runs/."""
        return f"{self.prefix or self.root.name}/games/{self.key}"

    @property
    def legacy(self) -> dict[str, str]:
        return {side: self.summary[side]["agent"] for side in ("p1", "p2")}

    @property
    def players(self) -> dict[str, str]:
        return {side: player_id(name) for side, name in self.legacy.items()}

    @property
    def id(self) -> str:
        return game_id(self.players["p1"], self.players["p2"], self.summary["pair_seed"], self.summary["swapped"])

    @property
    def matchup(self) -> str:
        return matchup_id(self.players["p1"], self.players["p2"])

    @property
    def half(self) -> str:
        return "b" if self.summary["swapped"] else "a"

    @cached_property
    def decisions(self) -> list[dict]:
        return [json.loads(line) for line in (self.dir / "decisions.jsonl").read_text(encoding="utf-8").splitlines()]

    @cached_property
    def inputlog(self) -> str:
        return (self.dir / "inputlog.txt").read_text(encoding="utf-8")

    @cached_property
    def spectator(self) -> str:
        return (self.dir / "spectator.log").read_text(encoding="utf-8")

    def team(self, side: str) -> list[str]:
        """The side's six species in team order, read from its first prompt (the request lists the full team).
        Season 1's early prompts printed a name starting with L twice instead of the level; both forms parse."""
        first = next(d for d in self.decisions if d["side"] == side)
        section = first["prompt"].split("## Your team\n", 1)[1].split("\n\n", 1)[0]
        return TEAM_LINE.findall(section)


def iter_games(root: Path, set_: str = "tournament", prefix: str = "") -> list[RawGame]:
    """Every finished game under root/games, in sorted folder order. prefix is the run folder's path inside
    the raw asset (default: its name)."""
    return [RawGame(set_, root, f.parent, json.loads(f.read_text(encoding="utf-8")), prefix)
            for f in sorted(root.glob("games/*/*/summary.json"))]
