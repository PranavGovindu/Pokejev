"""Protocol facts, decision flags, trainer-card stats and awards (pokejev.export.protocol/flags/stats/awards).

The synthetic tests pin each definition on a small hand-written battle. The Season 1 tests rerun the
mining over the raw logs and check the numbers the site publishes; they skip when the logs are absent.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from pokejev.export import awards as AW
from pokejev.export import flags as F
from pokejev.export import protocol as P
from pokejev.export import schema as SC
from pokejev.export import stats as S

ROOT = Path(__file__).resolve().parents[1]


def _season1_runs() -> Path | None:
    """The raw Season 1 runs: $POKEJEV_RUNS, else runs/ in this checkout (the raw release asset extracts there)."""
    for d in (os.environ.get("POKEJEV_RUNS"), ROOT / "runs"):
        if d and (Path(d) / "tournament-ourbot" / "manifest.json").exists():
            return Path(d)
    return None


RUNS = _season1_runs()
needs_season1 = pytest.mark.skipif(RUNS is None, reason="Season 1 raw runs not found")

BATTLE = """|t:|1797065190
|player|p1|Alice|
|player|p2|Bob|
|teamsize|p1|2
|teamsize|p2|2
|start
|switch|p1a: Gengar|Gengar, L80|100/100
|switch|p2a: Snorlax|Snorlax, L80|100/100
|turn|1
|
|t:|1797065195
|switch|p2a: Rattata|Rattata, L90|100/100
|move|p1a: Gengar|Shadow Ball|p2a: Rattata
|-immune|p2a: Rattata
|upkeep
|turn|2
|move|p1a: Gengar|Nasty Plot|p1a: Gengar
|-boost|p1a: Gengar|spa|2
|move|p2a: Rattata|Tackle|p1a: Gengar
|-immune|p1a: Gengar
|turn|3
|-terastallize|p1a: Gengar|Fighting
|move|p1a: Gengar|Nasty Plot|p1a: Gengar
|-boost|p1a: Gengar|spa|2
|move|p2a: Rattata|Tackle|p1a: Gengar
|-crit|p1a: Gengar
|-damage|p1a: Gengar|50/100
|turn|4
|move|p1a: Gengar|Nasty Plot|p1a: Gengar
|-boost|p1a: Gengar|spa|2
|move|p2a: Rattata|Tackle|p1a: Gengar
|-miss|p2a: Rattata|p1a: Gengar
|turn|5
|move|p1a: Gengar|Nasty Plot|p1a: Gengar
|-boost|p1a: Gengar|spa|0
|move|p2a: Rattata|Tackle|p1a: Gengar
|-damage|p1a: Gengar|40/100
|turn|6
|move|p1a: Gengar|Focus Blast|p2a: Rattata
|-damage|p2a: Rattata|0 fnt
|faint|p2a: Rattata
|switch|p2a: Snorlax|Snorlax, L80|100/100
|turn|7
|move|p2a: Snorlax|Body Slam|p1a: Gengar
|-damage|p1a: Gengar|0 fnt
|faint|p1a: Gengar
|switch|p1a: Pikachu|Pikachu, L90|100/100
|turn|8
|move|p1a: Pikachu|Thunderbolt|p2a: Snorlax
|-damage|p2a: Snorlax|0 fnt
|faint|p2a: Snorlax
|win|Alice
"""
GAME = "alpha-vs-beta-1001a"


def _protocol(spectator: str) -> list[str]:
    """A spectator log as the replay's protocol array (logindex.protocol_lines): |t:| lines dropped."""
    lines = spectator.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return [line for line in lines if not line.startswith("|t:|")]


def _opt(i: int, label: str) -> dict:
    """An option shaped like decisions.option's, read from its label."""
    if label.startswith("Switch to "):
        kind, move, species = "switch", None, P.to_id(label[10:].split(" (")[0])
    else:
        kind = "tera" if label.startswith("Terastallize") else "move"
        move, species = P.to_id(label.split("then use ")[-1].removeprefix("Use ").split(" (")[0]), None
    return {"id": i, "choice": "", "label": label, "kind": kind, "move": move, "species": species}


def _row(side: str, seq: int, turn: int, labels: list[str], chosen: int, probs: list[float] | None,
         request: str = "move", forced: bool = False) -> dict:
    return {"game": GAME, "side": side, "seq": seq, "turn": turn, "request": request, "forced": forced,
            "options": [_opt(i + 1, x) for i, x in enumerate(labels)], "chosen": chosen, "probabilities": probs,
            "tied_top": probs.count(max(probs)) > 1 if probs else None,
            "confidence": probs[chosen - 1] if probs else None, "llm": None, "invalid": 0, "fallback": False,
            "latency_ms": 200 + seq, "cost_usd": 0.0 if forced else 0.001, "tokens_in": 0 if forced else 1000 + seq,
            "prompt_sha256": f"{side}-{seq}", "flags": []}


def _prompt(active: str, types: str, moves: str, opponent: str, boosts: str = "", ability: str = "cursedbody",
            tera: str = "") -> str:
    return (f"## Field\nTurn 1. Weather: none. Field: none.\nYour side: none. Opponent side: none.\n\n"
            f"## Your team\n- [ACTIVE] {active} | 100/100 HP (100%) | ability {ability}{' | ' + tera if tera else ''}\n"
            f"    stats atk 100 def 100 spa 100 spd 100 spe 100\n"
            f"    types {types}{' | boosts ' + boosts if boosts else ''}\n    moves: {moves}\n\n"
            f"## Opponent (revealed information only)\n{opponent}\n\n## Recent turns\n\n## Legal actions\n")


GENGAR_MOVES = ("Shadow Ball (Ghost, Special, BP 80, acc 100%) x0 vs {opp}; Nasty Plot (Dark, Status, BP -, acc 100%); "
                "Focus Blast (Fighting, Special, BP 120, acc 70%) x1 vs {opp}")
P1_MENU = ["Use Shadow Ball (Ghost, Special, BP 80, acc 100%, PP 24/24)",
           "Use Nasty Plot (Dark, Status, BP -, acc 100%, PP 32/32)",
           "Use Focus Blast (Fighting, Special, BP 120, acc 70%, PP 8/8)", "Switch to Pikachu (100/100 HP (100%))"]
P1_TERA = P1_MENU[:3] + ["Terastallize into Fighting type, then use Shadow Ball",
                         "Terastallize into Fighting type, then use Nasty Plot",
                         "Terastallize into Fighting type, then use Focus Blast"] + P1_MENU[3:]
P2_MENU = ["Use Tackle (Normal, Physical, BP 40, acc 100%, PP 56/56)",
           "Use Quick Attack (Normal, Physical, BP 40, acc 100%, PP 48/48)", "Switch to Snorlax (100/100 HP (100%))"]
SLAM_MENU = ["Use Body Slam (Normal, Physical, BP 85, acc 100%, PP 24/24)", "Use Rest (Psychic, Status, BP -, acc 100%, PP 8/8)"]
SNORLAX = "- [ACTIVE] snorlax L80 (Normal) | 100% HP"
RATTATA = "- [ACTIVE] rattata L90 (Normal) | 100% HP"
GENGAR = "- [ACTIVE] gengar L80 (Ghost/Poison) | 100% HP"


def _decisions() -> tuple[list[dict], list[dict]]:
    """The battle's decisions, both sides with probabilities. p2 switches out on turn 1, so p1's Shadow Ball
    into the immune Rattata is not avoidable; p2's Tackle into Gengar on turn 2 is (the prompt showed x0)."""
    rows = [
        _row("p1", 0, 1, P1_TERA, 1, [0.6, 0.1, 0.1, 0.05, 0.05, 0.05, 0.05]),
        _row("p1", 1, 2, P1_TERA, 2, [0.2, 0.5, 0.1, 0.05, 0.05, 0.05, 0.05]),
        _row("p1", 2, 3, P1_TERA, 5, [0.1, 0.2, 0.1, 0.1, 0.4, 0.05, 0.05]),
        _row("p1", 3, 4, P1_MENU, 2, [0.2, 0.5, 0.2, 0.1]),
        _row("p1", 4, 5, P1_MENU, 2, [0.1, 0.7, 0.1, 0.1]),
        _row("p1", 5, 6, P1_MENU, 3, [0.1, 0.05, 0.8, 0.05]),
        _row("p1", 6, 7, P1_MENU[3:], 1, None, request="switch", forced=True),
        _row("p1", 7, 8, ["Use Thunderbolt (Electric, Special, BP 90, acc 100%, PP 24/24)",
                          "Use Volt Switch (Electric, Special, BP 70, acc 100%, PP 32/32)"], 1, [0.9, 0.1]),
        _row("p2", 0, 1, SLAM_MENU[:1] + ["Switch to Rattata (100/100 HP (100%))"], 2, [0.3, 0.7]),
        _row("p2", 1, 2, P2_MENU, 1, [0.8, 0.1, 0.1]),
        _row("p2", 2, 3, P2_MENU, 1, [0.6, 0.2, 0.2]),
        _row("p2", 3, 4, P2_MENU, 1, [0.5, 0.25, 0.25]),
        _row("p2", 4, 5, P2_MENU, 1, [0.5, 0.25, 0.25]),
        _row("p2", 5, 6, P2_MENU[2:], 1, None, request="switch", forced=True),
        _row("p2", 6, 7, SLAM_MENU, 1, [0.9, 0.1]),
        _row("p2", 7, 8, SLAM_MENU, 1, [0.5, 0.5]),
    ]
    text = {}
    for r in rows:
        if r["side"] == "p1":
            opp = SNORLAX if r["turn"] == 1 else RATTATA
            boosts = {3: "spa +2", 4: "spa +4", 5: "spa +6"}.get(r["turn"], "")
            text[r["seq"], "p1"] = _prompt("Gengar L80", "Ghost/Poison", GENGAR_MOVES.format(opp=opp.split()[2]), opp, boosts)
        else:
            text[r["seq"], "p2"] = _prompt("Rattata L90", "Normal", "Tackle (Normal, Physical, BP 40, acc 100%) x0 vs gengar; "
                                           "Quick Attack (Normal, Physical, BP 40, acc 100%) x0 vs gengar", GENGAR, ability="guts")
    prompts = [{"side": s, "seq": q, "text": t, "sha256": f"{s}-{q}"} for (q, s), t in text.items()]
    return rows, prompts


def _synthetic_game() -> dict:
    facts = P.parse(_protocol(BATTLE))
    rows, prompts = _decisions()
    F.annotate(rows, prompts, facts)
    return {"id": GAME, "players": {"p1": "alpha", "p2": "beta"}, "winner": facts["winner"], "turns": facts["turns"],
            "started_at": "2026-12-12T10:00:00Z", "decisions": rows, "prompts": prompts, "facts": facts}


def _errors(schema: dict, instance) -> list[str]:
    return [f"{'/'.join(map(str, e.absolute_path))}: {e.message}" for e in Draft202012Validator(schema).iter_errors(instance)]


def test_protocol_facts_on_a_hand_written_battle():
    f = P.parse(_protocol(BATTLE))
    assert P.parse(BATTLE.splitlines()) == f
    assert (f["turns"], f["winner"], f["teamsize"]) == (8, "p1", {"p1": 2, "p2": 2})
    assert f["timeline"] == [[1, 1.0, 1.0, 2, 2], [2, 1.0, 1.0, 2, 2], [3, 1.0, 1.0, 2, 2], [4, 0.75, 1.0, 2, 2],
                             [5, 0.75, 1.0, 2, 2], [6, 0.7, 1.0, 2, 2], [7, 0.7, 0.5, 2, 1], [8, 0.5, 0.5, 1, 1],
                             [8, 0.5, 0.0, 1, 0]]
    assert f["kos"] == [
        {"turn": 6, "side": "p2", "pokemon": "Rattata", "by": {"pokemon": "Gengar", "move": "Focus Blast"}},
        {"turn": 7, "side": "p1", "pokemon": "Gengar", "by": {"pokemon": "Snorlax", "move": "Body Slam"}},
        {"turn": 8, "side": "p2", "pokemon": "Snorlax", "by": {"pokemon": "Pikachu", "move": "Thunderbolt"}}]
    assert f["tera"] == [{"side": "p1", "turn": 3, "mon": "Gengar", "type": "Fighting"}]
    p1, p2 = f["sides"]["p1"], f["sides"]["p2"]
    assert (p1["kos"], p1["fainted"], p2["kos"], p2["fainted"]) == (2, 1, 1, 2)
    assert (p1["switches"], p2["switches"]) == (0, 1)
    assert (p1["crits"], p1["misses"], p2["crits"], p2["misses"]) == (0, 0, 1, 1)
    assert p1["moves"] == {"Shadow Ball": 1, "Nasty Plot": 4, "Focus Blast": 1, "Thunderbolt": 1}
    assert (p1["turns_on_field"], p2["turns_on_field"]) == ({"Gengar": 7, "Pikachu": 1}, {"Snorlax": 3, "Rattata": 5})
    assert p1["immune_hits"] == [{"turn": 1, "pokemon": "Gengar", "move": "Shadow Ball", "target": "Rattata", "via": "type"}]
    assert p2["immune_hits"] == [{"turn": 2, "pokemon": "Rattata", "move": "Tackle", "target": "Gengar", "via": "type"}]
    assert p1["wasted_boosts"] == [{"turn": 5, "pokemon": "Gengar", "move": "Nasty Plot", "stats": ["spa"]}]
    assert p1["setup_runs"] == [{"pokemon": "Gengar", "moves": ["Nasty Plot"], "turns": [2, 5], "length": 4,
                                 "steps": [[2, "Nasty Plot"], [3, "Nasty Plot"], [4, "Nasty Plot"], [5, "Nasty Plot"]]}]
    assert (p1["switch_in_turns"], p2["switch_in_turns"]) == ([0, 7], [0, 1, 6])
    assert f["final"] == {"winner_pokemon_left": 1, "winner_team_hp": 0.5, "winner_last_active": "Pikachu",
                          "winner_last_active_hp": 100}
    assert f["comeback"] == {"max_team_hp_deficit": 30.0, "at_turn": 6, "max_pokemon_deficit": 0, "pokemon_deficit_turn": None}
    assert f["lead_changes"] == 1


def test_flags_follow_the_prompt_and_the_protocol():
    flags = {(r["side"], r["seq"]): r["flags"] for r in _synthetic_game()["decisions"]}
    assert flags["p1", 0] == []
    assert [flags["p1", s] for s in (1, 2, 3)] == [["setup_loop"]] * 3
    assert flags["p1", 4] == ["boost_at_plus6", "setup_loop"]
    assert flags["p2", 1] == ["avoidable_immunity:type_x0"]
    assert sum(map(bool, flags.values())) == 5


def _flag_one(label: str, move: str, opponent: str, moves: str, ability: str = "pressure",
              opponent_switched: bool = False, tera: str = "") -> list[str]:
    """Flags on a single turn-1 decision whose move the protocol shows absorbed by an immunity."""
    row = _row("p1", 0, 1, [label, "Switch to Pikachu (100/100 HP (100%))"], 1, [0.9, 0.1])
    prompts = [{"side": "p1", "seq": 0, "text": _prompt("Sableye L80", "Dark/Ghost", moves, opponent, ability=ability,
                                                         tera=tera)}]
    mine = {"immune_hits": [{"turn": 1, "pokemon": "Sableye", "move": move, "target": "X", "via": "type"}],
            "wasted_boosts": [], "setup_runs": [], "switch_in_turns": [0]}
    theirs = {"immune_hits": [], "wasted_boosts": [], "setup_runs": [], "switch_in_turns": [0, 1] if opponent_switched else [0]}
    F.annotate([row], prompts, {"sides": {"p1": mine, "p2": theirs}})
    return row["flags"]


def test_immunity_reasons_and_tera_choices():
    blast = "Tera Blast (Normal, Special, BP 80, acc 100%) x0 vs gengar; Shadow Ball (Ghost, Special, BP 80, acc 100%) x2 vs gengar"
    use_blast = "Use Tera Blast (Normal, Special, BP 80, acc 100%, PP 16/16)"
    assert _flag_one(use_blast, "Tera Blast", GENGAR, blast) == ["avoidable_immunity:type_x0"]
    assert _flag_one(use_blast, "Tera Blast", GENGAR, blast, opponent_switched=True) == []
    assert _flag_one("Terastallize into Normal type, then use Tera Blast", "Tera Blast", GENGAR, blast) == [
        "avoidable_immunity:type_rule"]
    assert _flag_one("Terastallize into Fire type, then use Tera Blast", "Tera Blast", GENGAR, blast) == []
    assert _flag_one("Terastallize into Stellar type, then use Tera Blast", "Tera Blast", GENGAR, blast) == []
    corviknight = "- [ACTIVE] corviknight L80 (Flying/Steel) | 90% HP | ability pressure"
    blast_cor = "Tera Blast (Normal, Special, BP 80, acc 100%) x0.5 vs corviknight"
    assert _flag_one("Terastallize into Ground type, then use Tera Blast", "Tera Blast", corviknight, blast_cor) == [
        "avoidable_immunity:type_rule"]
    bronzong = "- [ACTIVE] bronzong L84 (Steel/Psychic) | 70% HP | ability levitate"
    assert _flag_one("Terastallize into Ground type, then use Tera Blast", "Tera Blast", bronzong,
                     "Tera Blast (Normal, Special, BP 80, acc 100%) x0.5 vs bronzong") == ["avoidable_immunity:ability_only"]
    assert _flag_one(use_blast, "Tera Blast", GENGAR, blast, tera="Tera Fighting (terastallized)") == [
        "avoidable_immunity:type_rule"]
    assert _flag_one(use_blast, "Tera Blast", GENGAR, blast, tera="Tera Fire (terastallized)") == []
    assert _flag_one(use_blast, "Tera Blast", GENGAR, blast, tera="Tera Fire") == ["avoidable_immunity:type_x0"]
    dance = "Revelation Dance (Normal, Special, BP 90, acc 100%) x0 vs gengar"
    assert _flag_one("Use Revelation Dance (Normal, Special, BP 90, acc 100%, PP 24/24)", "Revelation Dance", GENGAR,
                     dance, tera="Tera Psychic (terastallized)") == []
    assert _flag_one("Terastallize into Fairy type, then use Shadow Ball", "Shadow Ball", SNORLAX,
                     "Shadow Ball (Ghost, Special, BP 80, acc 100%) x0 vs snorlax") == ["avoidable_immunity:type_x0"]
    rotom = "- [ACTIVE] rotomfan L86 (Steel) | 63% HP | ability levitate | TERASTALLIZED (Steel)"
    assert _flag_one("Terastallize into Ground type, then use Earth Power", "Earth Power", rotom,
                     "Earth Power (Ground, Special, BP 90, acc 100%) x2 vs rotomfan") == ["avoidable_immunity:ability_only"]
    assert _flag_one("Use Thunder Wave (Electric, Status, BP -, acc 90%, PP 32/32)", "Thunder Wave",
                     "- [ACTIVE] garchomp L74 (Dragon/Ground) | 82% HP | ability roughskin",
                     "Thunder Wave (Electric, Status, BP -, acc 90%)") == ["avoidable_immunity:type_rule"]
    tyranitar, encore = "- [ACTIVE] tyranitar L78 (Rock/Dark) | 55% HP", "Encore (Normal, Status, BP -, acc 100%)"
    assert _flag_one("Terastallize into Water type, then use Encore", "Encore", tyranitar, encore,
                     ability="prankster") == ["avoidable_immunity:prankster_dark"]
    assert _flag_one("Use Encore (Normal, Status, BP -, acc 100%, PP 8/8)", "Encore", tyranitar, encore) == []
    assert "avoidable_immunity:ability_only" not in F.CLEARLY_WRONG and "setup_loop" not in F.CLEARLY_WRONG
    assert F.why_visible("avoidable_immunity:type_x0", "terablast", _prompt("Sableye L80", "Dark/Ghost", blast, GENGAR)) == (
        "Tera Blast (Normal, Special, BP 80, acc 100%) x0 vs gengar")


def test_prompt_bugs_and_small_helpers():
    assert S.level_bug("- [ACTIVE] Gengar L80 | 1/1 HP\n- [bench] Lokix Lokix | 250/250 HP (100%)")
    assert not S.level_bug("- [bench] Lokix L84 | 250/250 HP (100%)")
    assert S.side_condition_bug("Your side: stealth_rockx3, spikesx2. Opponent side: none.")
    assert not S.side_condition_bug("Your side: spikesx3, toxic_spikesx2. Opponent side: none.")
    assert not S.side_condition_bug("Your side: none. Opponent side: none.")
    row = _row("p1", 0, 1, P2_MENU, 2, [2.0, 1.0, 1.0])
    assert S.p_chosen(row) == 0.25 and S.is_call(row)
    assert S.p_chosen(_row("p1", 0, 1, P2_MENU, 2, None)) is None
    assert S.upset_rating_gap({"a": 1500.0, "b": 1800.04}, "a", "b") == 300.0
    assert S.upset_rating_gap({"a": 1500.0, "b": 1800.0}, "b", "a") is None
    rank = {"a": 0, "b": 1, "c": 2}
    assert S.schedule_key("c-vs-a-1003b", rank) == (1003, 0, 2, "b")
    assert S.schedule_key("c-vs-z-1003b", rank) == ()


def test_tags_use_idea22_thresholds():
    def facts(deficit=0.0, pokemon=0, hp=0.5, left=3, turns=30):
        return {"winner": "p1", "turns": turns, "teamsize": {"p1": 6, "p2": 6},
                "final": {"winner_pokemon_left": left, "winner_team_hp": hp},
                "comeback": {"max_team_hp_deficit": deficit, "max_pokemon_deficit": pokemon}}
    assert S.tags(facts(), None) == []
    assert S.tags(facts(), 300.0) == ["upset"] and S.tags(facts(), 299.9) == []
    assert S.tags(facts(deficit=35.0), None) == ["comeback"] and S.tags(facts(deficit=34.99), None) == []
    assert S.tags(facts(pokemon=3), None) == ["comeback"]
    assert S.tags(facts(hp=0.02), None) == ["photo-finish"]
    assert S.tags(facts(hp=0.0, left=0), None) == ["photo-finish", "both-teams-wiped"]
    assert S.tags(facts(turns=50, left=6, hp=1.0), None) == ["marathon", "flawless"]


def test_streak_follows_start_time_then_schedule():
    order = [("2026-12-12T10:00:05Z", (1001, 0, 1, "a"), "g1", True),
             ("2026-12-12T10:00:00Z", (1001, 0, 2, "a"), "g3", True),
             ("2026-12-12T10:00:00Z", (1001, 0, 1, "b"), "g2", False),
             ("2026-12-12T10:00:09Z", (1002, 0, 1, "a"), "g4", True),
             ("2026-12-12T10:00:09Z", (1001, 3, 4, "a"), "g5", False)]
    assert S._streak(order, "x") == {"length": 2, "first_game": "g3", "last_game": "g1", "ended_by": "g5", "order": "x"}
    assert S._streak([("t", (), "g1", False)], "x")["length"] == 0


def test_player_stats_on_the_synthetic_battle():
    g = _synthetic_game()
    cards = S.player_stats([g], ratings={"alpha": 1500.0, "beta": 1400.0}, schedule=["alpha", "beta"])
    assert list(cards) == ["alpha", "beta"]
    for card in cards.values():
        assert _errors(SC.STATS, card) == []
    a, b = cards["alpha"], cards["beta"]
    assert a["record"] == {"games": 1, "wins": 1, "losses": 0, "win_rate": 1.0,
                           "by_team": {"A": {"games": 1, "wins": 1}, "B": {"games": 0, "wins": 0}}}
    assert a["decisions"] == {"decisions": 8, "free_decisions": 7, "forced_decisions": 1}
    assert a["economics"]["model_calls"] == 7 and a["economics"]["cost_usd_total"] == 0.007
    assert a["conviction"]["mean_p_chosen"] == round(4.4 / 7, 4)
    assert a["self_reported_confidence"] == {"mean": round(4.4 / 7, 4), "equals_p_chosen_share": 1.0}
    assert (a["tie_at_top_rate"], b["tie_at_top_rate"]) == (0.0, round(1 / 7, 4))
    assert a["switching"] == {"switch_rate": 0.0, "menu_switch_share": round((3 / 7 + 3 / 4) / 6, 4),
                              "voluntary_switches": 0, "free_decisions_with_switch": 6}
    assert b["switching"] == {"switch_rate": 0.2, "menu_switch_share": round((1 / 2 + 4 / 3) / 5, 4),
                              "voluntary_switches": 1, "free_decisions_with_switch": 5}
    assert a["tera"] == {"games_with_tera": 1, "rate": 1.0, "median_turn": 3, "most_terastallized": [{"species": "Gengar", "count": 1}]}
    assert a["moves"]["total"] == 7 and a["moves"]["most_used"][0] == {"move": "Nasty Plot", "uses": 4, "share": round(4 / 7, 4)}
    assert a["moves"]["signature"] is None
    assert a["pokemon"]["most_used"][0] == {"species": "Gengar", "turns_on_field": 7, "share": 0.875, "rest_of_field_share": 0.0}
    assert (a["immunities"]["absorbed"], a["immunities"]["avoidable"], b["immunities"]["avoidable"]) == (1, 0, 1)
    assert b["immunities"]["by_reason"] == {"type_x0": 1, "type_rule": 0, "prankster_dark": 0, "ability_only": 0}
    assert b["immunities"]["avoidable_per_100_free"] == round(100 / 7, 4)
    assert a["setup"] == {"loops_3plus": 1, "games_with_loop": 1, "boosts_wasted_at_plus6": 1, "games_with_wasted_boost": 1,
                          "longest_loop": {"length": 4, "pokemon": "Gengar", "moves": ["Nasty Plot"], "game": GAME,
                                           "side": "p1", "turns": [2, 5]}}
    assert a["blunders"]["worst"] == {"decision": f"{GAME}/p1/4", "game": GAME, "side": "p1", "seq": 4, "turn": 5,
                                      "label": P1_MENU[1], "p": 0.7, "kind": "boost_at_plus6",
                                      "why_visible": "boosts spa +6", "result": "won"}
    assert b["blunders"]["worst"]["why_visible"] == "Tackle (Normal, Physical, BP 40, acc 100%) x0 vs gengar"
    assert (b["blunders"]["clearly_wrong"], b["blunders"]["worst"]["p"], b["blunders"]["worst"]["result"]) == (1, 0.8, "lost")
    assert a["results"]["longest_win_streak"]["length"] == 1 and b["results"]["longest_win_streak"]["first_game"] is None
    assert a["results"]["fastest_win"] == {"turns": 8, "games": [GAME]} and b["results"]["fastest_win"] is None
    assert (a["results"]["kos"], a["results"]["fainted_per_game"], a["results"]["flawless_wins"]) == (2, 1.0, 0)
    assert a["matchups"] == {"best": {"opponent": "beta", "wins": 1, "games": 1}, "worst": {"opponent": "beta", "wins": 1, "games": 1}}
    side = {s: S.side_stats([r for r in g["decisions"] if r["side"] == s], g["facts"], s) for s in P.SIDES}
    assert side["p1"] == {"free_decisions": 7, "model_calls": 7, "kos": 2, "switches": 0, "mean_p_chosen": round(4.4 / 7, 4),
                          "immunity_hits": 1, "avoidable_immunity_hits": 0, "boosts_wasted_at_plus6": 1, "crits": 0,
                          "misses": 0, "tera": {"turn": 3, "species": "Gengar", "type": "Fighting"}}
    assert side["p2"] == {"free_decisions": 7, "model_calls": 7, "kos": 1, "switches": 1, "mean_p_chosen": round(4.5 / 7, 4),
                          "immunity_hits": 1, "avoidable_immunity_hits": 1, "boosts_wasted_at_plus6": 0, "crits": 1,
                          "misses": 1, "tera": None}
    assert S.game_stats(g["facts"], None)["tags"] == []


KINDS = {"foul-play": "search", "ourbot": "script", "random": "random", "gem": "decision-model",
         "mam": "decision-model", "luna": "decision-model"}
NAMES = {"foul-play": "Foul Play", "ourbot": "OurBot", "random": "Random", "gem": "Gem", "mam": "Mam", "luna": "Luna"}


def _ratings(champion_fits: int) -> dict:
    order = ["foul-play", "ourbot", "gem", "mam", "luna", "random"]
    rating = {"foul-play": 2100.0, "ourbot": 1800.0, "gem": 1600.0, "mam": 1590.0, "luna": 1500.0, "random": 1000.0}
    first = {p: 0 for p in order}
    first["foul-play"], first["ourbot"] = champion_fits, 1000 - champion_fits
    above = {("gem", "mam"): 974, ("gem", "luna"): 975}
    pairwise = {a: {b: {"gap": round(rating[a] - rating[b], 1), "ci95": [0.0, 0.0],
                        "fits_above": above.get((a, b), 1000 if order.index(a) < order.index(b) else 0)}
                    for b in order if b != a} for a in order}
    return {"method": {"bootstrap": {"reps": 1000}}, "pairwise": pairwise,
            "players": [{"id": p, "rank": i + 1, "rating": rating[p], "ci95": [rating[p] - 100, rating[p] + 100],
                         "fits_first": first[p]} for i, p in enumerate(order)]}


def _game_row(p1: str, p2: str, seed: int, winner: str, turns: int, gap: float | None, set_: str = "tournament") -> dict:
    return {"id": f"{p1}-vs-{p2}-{seed}a", "set": set_, "pair_seed": seed, "half": "a", "winner": winner,
            "winner_player": p1 if winner == "p1" else p2, "turns": turns, "upset_rating_gap": gap,
            "p1": {"player": p1}, "p2": {"player": p2}}


def test_awards_follow_their_rules():
    rows = [_game_row("luna", "foul-play", 1001, "p1", 40, 600.0), _game_row("gem", "ourbot", 1001, "p1", 70, 200.0),
            _game_row("ourbot", "mam", 1002, "p1", 70, None), _game_row("gem", "random", 1003, "p1", 20, None),
            _game_row("claude", "ourbot", 1001, "p2", 99, None, "exhibition")]
    stats = {p: {"immunities": {"avoidable": n, "avoidable_per_100_free": round(100 * n / 500, 4)},
                 "decisions": {"free_decisions": 500}} for p, n in (("gem", 3), ("mam", 1), ("luna", 9))}
    highlights = [{"rank": 2, "title": "Exhibition", "game": "claude-vs-ourbot-1001a", "focus_turns": (3,), "why": "w2"},
                  {"rank": 1, "title": "Upset", "game": "luna-vs-foul-play-1001a", "focus_turns": [1, 40], "why": "w1"}]
    doc = AW.build(_ratings(960), stats, rows, highlights, kinds=KINDS, names=NAMES)
    assert _errors(SC.AWARDS, doc) == [] and list(doc)[:2] == ["schema", "season"]
    by = {a["id"]: a for a in doc["awards"]}
    assert list(by) == ["champion", "best-decision-model", "best-script", "upset-of-the-season",
                        "cleanest-decision-model", "longest-game"]
    assert (by["champion"]["winner"], by["champion"]["value"]) == ("foul-play", 960)
    assert by["champion"]["rule"].startswith("Rank 1, if it is first in at least 950 of the 1,000 bootstrap fits.")
    assert (by["best-decision-model"]["winner"], by["best-decision-model"]["tied_with"]) == ("gem", ["mam"])
    assert by["best-decision-model"]["rule"].endswith("A player is tied with the winner when the winner finished "
                                                      "above it in fewer than 975 of the 1,000 bootstrap fits.")
    assert "above Mam in 974 of 1,000 fits" in by["best-decision-model"]["basis"]
    assert "nearest Luna (975 of 1,000)" in by["best-decision-model"]["basis"]
    assert (by["best-script"]["winner"], by["best-script"]["tied_with"]) == ("ourbot", [])
    assert (by["upset-of-the-season"]["winner"], by["upset-of-the-season"]["game"]) == ("luna", "luna-vs-foul-play-1001a")
    assert (by["cleanest-decision-model"]["winner"], by["cleanest-decision-model"]["value"]) == ("mam", 0.2)
    assert by["longest-game"]["game"] == "gem-vs-ourbot-1001a"
    assert "1 other game also lasted 70 turns" in by["longest-game"]["basis"]
    assert doc["highlights"] == [{"rank": 1, "title": "Upset", "game": "luna-vs-foul-play-1001a", "focus_turns": [1, 40], "why": "w1"},
                                 {"rank": 2, "title": "Exhibition", "game": "claude-vs-ourbot-1001a", "focus_turns": [3], "why": "w2"}]
    assert "champion" not in {a["id"] for a in AW.build(_ratings(949), stats, rows, [], kinds=KINDS, names=NAMES)["awards"]}
    with pytest.raises(ValueError):
        AW.build(_ratings(960), stats, rows[:1], highlights, kinds=KINDS, names=NAMES)


def _game(raw) -> dict:
    """The per-game input of stats.player_stats, built from a raw game folder."""
    from pokejev.export import decisions as D
    rows, prompts = D.build(raw)
    facts = P.parse(_protocol(raw.spectator))
    F.annotate(rows, prompts, facts)
    start = next(int(line[4:]) for line in raw.spectator.split("\n") if line.startswith("|t:|"))
    for k in ("decisions", "spectator", "inputlog"):
        raw.__dict__.pop(k, None)
    return {"id": raw.id, "players": raw.players, "winner": facts["winner"], "turns": facts["turns"],
            "started_at": datetime.fromtimestamp(start, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "decisions": rows, "prompts": prompts, "facts": facts, "pair_seed": raw.summary["pair_seed"], "half": raw.half}


def _game_row_from(g: dict, ratings: dict | None) -> dict:
    """The games.jsonl fields this package computes for one game."""
    w = g["winner"]
    gap = S.upset_rating_gap(ratings, g["players"][w], g["players"][P.other(w)]) if ratings else None
    row = {"id": g["id"], "set": "tournament", "pair_seed": g["pair_seed"], "half": g["half"], "winner": w,
           "winner_player": g["players"][w], "turns": g["turns"], "upset_rating_gap": gap}
    for s in P.SIDES:
        row[s] = {"player": g["players"][s], **S.side_stats([r for r in g["decisions"] if r["side"] == s], g["facts"], s)}
    return {**row, **S.game_stats(g["facts"], gap)}


def _export(root: Path, limit: int) -> str:
    """Cards and games.jsonl fields for the first ``limit`` tournament games, as JSON text."""
    from pokejev.export.raw import iter_games
    rows = []

    def games():
        for raw in iter_games(root)[:limit]:
            g = _game(raw)
            rows.append(_game_row_from(g, None))
            yield g
    cards = S.player_stats(games())
    return json.dumps({"cards": cards, "rows": rows}, indent=1)


@needs_season1
def test_export_is_byte_identical_across_processes():
    code = ("import sys; sys.path.insert(0, 'tests'); import test_export_stats as t; from pathlib import Path; "
            "sys.stdout.write(t._export(Path(sys.argv[1]), 60))")
    out = [subprocess.run([sys.executable, "-c", code, str(RUNS / "tournament-ourbot")], cwd=ROOT, check=True,
                          capture_output=True, text=True, env={**os.environ, "PYTHONHASHSEED": seed}).stdout
           for seed in ("1", "2")]
    assert out[0] == out[1] and len(json.loads(out[0])["rows"]) == 60


@pytest.fixture(scope="module")
def season1() -> dict:
    """One pass over the 1,820 tournament games: cards, games.jsonl fields, dev ratings (pokejev.ratings,
    1,000 seed-bootstrap fits, rng seed 0), awards, and the avoidable hits the first analysis's parser could see."""
    import numpy as np

    from pokejev import ratings as R
    from pokejev.export.ids import player_id
    from pokejev.export.raw import iter_games
    root = RUNS / "tournament-ourbot"
    man = json.loads((root / "manifest.json").read_text())
    legacy = [man["names"][p] for p in man["players"]]
    ids = [player_id(x) for x in legacy]
    played = R.load_games(root)
    fit = R.fit_bt(legacy, played, "Random")
    samples = R.bootstrap(legacy, played, "Random", reps=1000, seed=0)["samples"]
    top = np.argmax(samples, axis=1)
    order = sorted(range(len(ids)), key=lambda i: -fit[legacy[i]])
    doc = {"method": {"bootstrap": {"reps": 1000}},
           "players": [{"id": ids[i], "rank": r + 1, "rating": round(fit[legacy[i]], 1),
                        "ci95": [round(float(np.percentile(samples[:, i], q)), 1) for q in (2.5, 97.5)],
                        "fits_first": int((top == i).sum())} for r, i in enumerate(order)],
           "pairwise": {ids[i]: {ids[j]: {"fits_above": int((samples[:, i] > samples[:, j]).sum())}
                                 for j in order if j != i} for i in order}}
    ratings = {p["id"]: p["rating"] for p in doc["players"]}
    rows, visible = [], Counter()

    def games():
        for raw in iter_games(root):
            g = _game(raw)
            rows.append(_game_row_from(g, ratings))
            for r in g["decisions"]:
                kind = next(o["kind"] for o in r["options"] if o["id"] == r["chosen"])
                reason = next((f for f in r["flags"] if f in F.AVOIDABLE), None)
                if F.is_free(r) and reason and kind != "tera":
                    pid = g["players"][r["side"]]
                    visible[pid] += 1
                    visible[pid, "caveat"] += (reason.endswith("ability_only")
                                               and F.prompt_multiplier_ignored_ability(F.chosen_move(r)))
            yield g
    cards = S.player_stats(games(), ratings, ids)
    upset = [{"rank": 1, "title": "Upset", "game": "clef-vs-foul-play-1010a", "focus_turns": [42], "why": "w"}]
    return {"cards": cards, "rows": rows, "ratings": doc, "visible": visible, "awards": AW.build(doc, cards, rows, upset)}


MODELS = ("gemini-decision-1", "mammoth-1", "gpt-6-luna-decisions", "d1-ultra", "microsoft-decision-1-1", "jev-1-14",
          "pplx-decider-v1-3", "d1-3-ultra", "clef-2", "clef")


@needs_season1
def test_season1_schemas_records_and_team_draw(season1):
    cards, rows = season1["cards"], season1["rows"]
    assert len(cards) == 14 and len(rows) == 1820
    for card in cards.values():
        assert _errors(SC.STATS, card) == []
    keys = list(rows[0]["p1"])
    side_schema = {**SC.SIDE_ROW, "properties": {k: SC.SIDE_ROW["properties"][k] for k in keys}, "required": keys}
    game_schema = {"type": "object", "properties": {k: SC.GAME["properties"][k] for k in
                                                    ("final", "comeback", "lead_changes", "tags", "upset_rating_gap")}}
    for r in rows:
        assert _errors(side_schema, r["p1"]) + _errors(side_schema, r["p2"]) + _errors(game_schema, r) == []
    g = cards["gemini-decision-1"]["record"]
    assert (g["wins"], g["losses"], g["by_team"]) == (149, 111, {"A": {"games": 130, "wins": 70}, "B": {"games": 130, "wins": 79}})
    assert sum(r["winner"] == "p2" for r in rows) == 971
    better_with_b = [p for p, c in cards.items() if c["record"]["by_team"]["B"]["wins"] > c["record"]["by_team"]["A"]["wins"]]
    assert len(better_with_b) == 13
    assert cards["foul-play"]["record"]["by_team"] == {"A": {"games": 130, "wins": 125}, "B": {"games": 130, "wins": 124}}
    assert Counter(t for r in rows for t in r["tags"]) == {"flawless": 136, "comeback": 78, "photo-finish": 44,
                                                           "upset": 26, "marathon": 14, "both-teams-wiped": 5}


@needs_season1
def test_season1_how_models_play(season1):
    """Spread is the median over free decisions (players.json spread_median): 0.953 for d1.3-ultra. The second
    analysis's 0.955 is the median over all 7,532 of its calls, forced-switch requests included."""
    c = season1["cards"]
    assert round(c["clef-2"]["economics"]["cost_per_game_usd"], 4) == 0.0127
    assert [round(c[p]["conviction"]["mean_p_chosen"], 2)
            for p in ("gpt-6-luna-decisions", "gemini-decision-1", "d1-3-ultra")] == [0.56, 0.48, 0.26]
    assert c["d1-3-ultra"]["spread_median"] == 0.9532
    assert round(c["d1-ultra"]["tie_at_top_rate"], 3) == 0.034
    assert round(c["d1-ultra"]["tie_at_top_rate"] * c["d1-ultra"]["economics"]["model_calls"]) == 224
    assert round(c["jev-1-14"]["tie_at_top_rate"] * c["jev-1-14"]["economics"]["model_calls"]) == 185
    assert c["gemini-decision-1"]["self_reported_confidence"]["equals_p_chosen_share"] == 1.0
    assert c["gemini-decision-1"]["economics"]["model_calls"] == 6659
    assert all(c[p]["self_reported_confidence"]["equals_p_chosen_share"] < 0.1 for p in MODELS[1:])
    same = {p: c[p]["repeat_consistency"]["same_choice_share"] for p in MODELS}
    assert sum(v == 1.0 for v in same.values()) == 8 and (same["clef"], same["jev-1-14"]) == (0.9266, 0.85)
    assert c["jev-1-14"]["repeat_consistency"]["repeated_prompts"] == 200
    assert c["jev-1-14"]["repeat_consistency"]["identical_probabilities_share"] == 0.0
    assert (c["d1-3-ultra"]["switching"]["switch_rate"], c["d1-3-ultra"]["switching"]["menu_switch_share"]) == (0.2132, 0.3763)
    assert (c["random"]["switching"]["switch_rate"], c["random"]["switching"]["menu_switch_share"]) == (0.3928, 0.4142)
    assert (round(c["gpt-6-luna-decisions"]["tera"]["rate"], 2), c["gpt-6-luna-decisions"]["tera"]["median_turn"]) == (0.19, 12)
    assert (round(c["ourbot"]["tera"]["rate"], 2), c["ourbot"]["tera"]["median_turn"]) == (0.89, 5)
    sig = c["mammoth-1"]["moves"]["signature"]
    assert (sig["move"], sig["uses"], round(sig["lift"], 1)) == ("Beat Up", 27, 23.2)
    sig = c["d1-ultra"]["moves"]["signature"]
    assert (sig["move"], round(sig["lift"], 1)) == ("Soft-Boiled", 8.1)
    top = c["jev-1-14"]["pokemon"]["most_used"][0]
    assert (top["species"], round(top["share"], 3), round(top["rest_of_field_share"], 3)) == ("Iron Jugulis", 0.039, 0.021)
    assert c["gemini-decision-1"]["decisions"]["free_decisions"] == 5719


@needs_season1
def test_season1_immunities_with_and_without_tera_choices(season1):
    """Tera choices are flagged like plain moves, and a Tera Blast thrown while Terastallizing has the Tera type:
    five Ground Tera Blasts into Flying types (two by d1-ultra, three by Random) are flagged that the move's
    own Normal type would not. The first analysis's parser saw no Tera choice; without them its figures
    (1.42, 1.31 and 0.16 per 100 free decisions; 59 of 399) come back exactly."""
    c, visible = season1["cards"], season1["visible"]
    who = ("d1-ultra", "random", "gemini-decision-1")
    assert [c[p]["immunities"]["avoidable"] for p in who] == [88, 93, 11]
    assert [c[p]["immunities"]["by_reason"]["type_rule"] for p in who] == [22, 40, 2]
    assert [round(100 * visible[p] / c[p]["decisions"]["free_decisions"], 2) for p in who] == [1.42, 1.31, 0.16]
    assert sum(visible[p] for p in MODELS) == 399 and sum(visible[p, "caveat"] for p in MODELS) == 59
    assert sum(c[p]["immunities"]["avoidable"] for p in MODELS) == 437
    assert sum(c[p]["immunities"]["ability_only_prompt_caveat"] for p in MODELS) == 69
    rate = {p: c[p]["immunities"]["avoidable_per_100_free"] for p in MODELS}
    assert min(rate, key=rate.get) == "gemini-decision-1"
    assert rate["d1-ultra"] > c["random"]["immunities"]["avoidable_per_100_free"]


@needs_season1
def test_season1_setup_blunders_results_quality(season1):
    c = season1["cards"]
    wasted = {p: c[p]["setup"]["boosts_wasted_at_plus6"] for p in c}
    assert wasted["clef-2"] == 64 and 2 * max(v for p, v in wasted.items() if p != "clef-2") < 64
    loop = c["d1-ultra"]["setup"]["longest_loop"]
    assert (loop["length"], loop["pokemon"], loop["moves"], loop["game"]) == (
        32, "Alcremie-Rainbow-Swirl", ["Calm Mind"], "d1-ultra-vs-ourbot-1003a")
    worst = c["gpt-6-luna-decisions"]["blunders"]["worst"]
    assert (worst["label"].split(" (")[0], worst["p"], worst["turn"], worst["kind"]) == (
        "Use Moongeist Beam", 0.91, 20, "avoidable_immunity:type_x0")
    assert worst["why_visible"].endswith("x0 vs regigigas")
    fp = c["foul-play"]["results"]
    assert fp["flawless_wins"] == 40
    assert (fp["longest_win_streak"]["length"], fp["longest_win_streak"]["ended_by"]) == (114, "foul-play-vs-mammoth-1-1008b")
    assert c["clef"]["quality"] == {"model_calls": 6904, "calls_with_level_bug": 1304, "calls_with_side_condition_bug": 1871}
    for i, lo, hi in ((0, ("mammoth-1", 0.173), ("clef-2", 0.197)), (1, ("jev-1-14", 0.118), ("clef", 0.271))):
        share = {p: (c[p]["quality"]["calls_with_level_bug"], c[p]["quality"]["calls_with_side_condition_bug"])[i]
                 / c[p]["quality"]["model_calls"] for p in MODELS}
        assert [(p, round(share[p], 3)) for p in (min(share, key=share.get), max(share, key=share.get))] == [lo, hi]
    assert c["ourbot"]["matchups"]["worst"] == {"opponent": "foul-play", "wins": 3, "games": 20}


@needs_season1
def test_season1_awards(season1):
    doc, pairwise = season1["awards"], season1["ratings"]["pairwise"]
    assert _errors(SC.AWARDS, doc) == []
    by = {a["id"]: a for a in doc["awards"]}
    assert (by["champion"]["winner"], by["champion"]["value"]) == ("foul-play", 1000)
    assert (by["best-decision-model"]["winner"], by["best-decision-model"]["tied_with"]) == (
        "gemini-decision-1", ["mammoth-1", "gpt-6-luna-decisions", "d1-ultra"])
    assert [pairwise["gemini-decision-1"][p]["fits_above"]
            for p in ("mammoth-1", "gpt-6-luna-decisions", "d1-ultra", "microsoft-decision-1-1")] == [667, 971, 946, 995]
    assert by["best-script"]["winner"] == "ourbot"
    upset = by["upset-of-the-season"]
    assert (upset["winner"], upset["game"], round(upset["value"])) == ("clef", "clef-vs-foul-play-1010a", 676)
    assert by["cleanest-decision-model"]["winner"] == "gemini-decision-1"
    assert (by["longest-game"]["game"], by["longest-game"]["value"]) == ("d1-ultra-vs-d1-3-ultra-1008b", 67)
    assert doc["highlights"][0]["game"] == "clef-vs-foul-play-1010a"
