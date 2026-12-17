"""Per-game provenance (results/season-1/schema/provenance.schema.json; results/season-1/PROVENANCE.md tells the story):
which harness phase played each game, the harness commit (recorded, or inferred from the documented run order),
and the prompt version, cross-checked against the level bug."""
from __future__ import annotations

import json
import re
from pathlib import Path

from .raw import RawGame
from .season1 import DIRTY, EXHIBITION_COMMITS, PHASE_BY_COMMIT, PHASES, SEASON

OWN_L_LINE = re.compile(r"^- \[(?:ACTIVE|bench)\] (L\S*) (L\d+|\1) \| ", re.M)
HISTORY_NOTE = (
    "Harness commit ids (recorded in summary.json, or inferred) refer to the 39-commit development history "
    "that preceded the public repository, which starts from a single squashed commit. PROVENANCE.md lists "
    "every development commit with its date and subject.")
INFERRED = {
    "round-robin": ("e70a928..89704f5", "No harness_commit in summary.json (recording began at 9385630). The game "
                    "is between two of the first 11 players, so it comes from the opening round robin."),
    "gemini-added": ("7ef91b5..d7a0428", "No harness_commit in summary.json. Gemini Decision 1 is the 12th player, "
                     "added with the append-players resume introduced in 7ef91b5."),
    "foul-play-added": ("4f81b6d..8ecee19", "No harness_commit in summary.json. Foul Play is the 13th player; its "
                        "agent arrived in 4f81b6d."),
}
REPLAYED_AFTER_FIX = ("3b7a6c8..5004cbe", "No harness_commit in summary.json. The game aborted on the Revival "
                      "Blessing menu (listed in errors.jsonl) and was replayed on resume after the fix in 3b7a6c8, "
                      "before Gemini Decision 1 was added in 7ef91b5.")


def aborted_keys(errors_jsonl: Path) -> set[str]:
    """Game keys (<matchup dir>/<game dir>) that errors.jsonl lists as aborted at least once."""
    if not errors_jsonl.exists():
        return set()
    keys = set()
    for line in errors_jsonl.read_text(encoding="utf-8").splitlines():
        parts = Path(json.loads(line)["game"]).parts
        keys.add(f"{parts[-2]}/{parts[-1]}")
    return keys


def level_bug_signal(raw: RawGame) -> str:
    """'bug' if any own-team line printed a name starting with L twice instead of the level, 'fixed' if such
    a Pokemon was printed with its level, 'not-applicable' if neither team has a Pokemon starting with L."""
    seen = set()
    for d in raw.decisions:
        team = d["prompt"].split("## Your team\n", 1)[1].split("\n\n", 1)[0]
        for _, level in OWN_L_LINE.findall(team):
            seen.add("fixed" if re.fullmatch(r"L\d+", level) else "bug")
    if seen == {"bug", "fixed"}:
        raise ValueError(f"{raw.key}: prompts show the level bug and the fix in one game")
    return seen.pop() if seen else "not-applicable"


def game_provenance(raw: RawGame, aborted: set[str]) -> dict:
    commit = raw.summary.get("harness_commit")
    if raw.set == "exhibition":
        if commit in DIRTY:
            phase, (ref, evidence), commit = "exhibition", DIRTY[commit], None
        elif commit in EXHIBITION_COMMITS:
            phase, ref, evidence = "exhibition", None, "harness_commit recorded in summary.json"
        else:
            raise ValueError(f"{raw.key}: unexpected exhibition harness_commit {commit!r}")
    elif commit:
        if commit not in PHASE_BY_COMMIT:
            raise ValueError(f"{raw.key}: unexpected harness_commit {commit!r}")
        phase, ref, evidence = PHASE_BY_COMMIT[commit], None, "harness_commit recorded in summary.json"
    else:
        names = set(raw.legacy.values())
        if "OurBot" in names:
            raise ValueError(f"{raw.key}: an OurBot game without a recorded harness_commit")
        phase = "foul-play-added" if "FoulPlay" in names else "gemini-added" if "gemini-decision-1" in names else "round-robin"
        ref, evidence = REPLAYED_AFTER_FIX if (phase == "round-robin" and raw.key in aborted) else INFERRED[phase]
    version = next(p["prompt_version"] for p in PHASES if p["id"] == phase)
    signal = level_bug_signal(raw)
    if (signal == "bug" and version != "s1.0") or (signal == "fixed" and version != "s1.1"):
        raise ValueError(f"{raw.key}: prompt version {version} disagrees with the level-bug signal {signal}")
    return {"game": raw.id, "phase": phase, "harness": {"commit": commit, "inferred_ref": ref, "evidence": evidence},
            "prompt_version": version, "level_bug_signal": signal}


def check_phases(games: list[RawGame], rows: list[dict]) -> None:
    """The documented run order must agree with the data wherever the data can tell: recorded phases hold
    exactly the games they played, and the net changes add up to the tournament."""
    count = {p["id"]: 0 for p in PHASES}
    for r in rows:
        count[r["phase"]] += 1
    present = {g.set for g in games}
    for p in PHASES:
        if ("exhibition" if p["id"] == "exhibition" else "tournament") not in present:
            continue
        if p["recorded"] and count[p["id"]] != p["games_played"]:
            raise ValueError(f"phase {p['id']}: {count[p['id']]} games carry its commit, {p['games_played']} documented")
    tournament = sum(1 for g in games if g.set == "tournament")
    net = sum(p["net_games"] for p in PHASES if p["id"] != "exhibition")
    if net != tournament:
        raise ValueError(f"phases add {net} games but the tournament has {tournament}")


def build(games: list[RawGame], errors_jsonl: Path) -> dict:
    aborted = aborted_keys(errors_jsonl)
    rows = sorted((game_provenance(g, aborted) for g in games), key=lambda r: r["game"])
    check_phases(games, rows)
    return {"schema": "pokejev.provenance/1", "season": SEASON, "history_note": HISTORY_NOTE,
            "phases": PHASES, "games": rows}
