"""Every figure in the Season 1 highlight captions (season1.HIGHLIGHTS), checked against the raw logs and the
exported results. Skips when the raw runs or results/season-1 are absent."""
from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from pathlib import Path

import pytest

from pokejev.export import decisions, protocol
from pokejev.export.ids import player_id
from pokejev.export.logindex import protocol_lines
from pokejev.export.raw import iter_games
from pokejev.export.season1 import EXHIBITION, EXHIBITION_DIR_NAME, HIGHLIGHTS, PLAYERS, RAW_DIR_NAME

ROOT = Path(__file__).resolve().parents[1]
RUNS = Path(os.environ.get("POKEJEV_RUNS") or ROOT / "runs")
RESULTS = ROOT / "results" / "season-1"
needs_data = pytest.mark.skipif(not (RUNS / RAW_DIR_NAME / "manifest.json").exists()
                                or not (RESULTS / "games.jsonl").exists(),
                                reason="Season 1 raw runs or results/season-1 not found")
BY_RANK = {h["rank"]: h for h in HIGHLIGHTS}


@lru_cache(maxsize=1)
def _games() -> dict:
    games = {g.id: g for g in iter_games(RUNS / RAW_DIR_NAME)}
    for d in sorted((RUNS / EXHIBITION_DIR_NAME).iterdir()):
        games.update({g.id: g for g in iter_games(d, "exhibition", f"{EXHIBITION_DIR_NAME}/{d.name}")})
    return games


def _rows(path: Path) -> dict:
    return {r["id"]: r for r in map(json.loads, path.read_text(encoding="utf-8").splitlines())}


@lru_cache(maxsize=1)
def _results() -> tuple[dict, dict, dict]:
    ratings = {p["id"]: p["rating"] for p in json.loads((RESULTS / "ratings.json").read_text())["players"]}
    return _rows(RESULTS / "games.jsonl"), _rows(RESULTS / "exhibitions" / EXHIBITION / "games.jsonl"), ratings


def _game(rank: int):
    raw = _games()[BY_RANK[rank]["game"]]
    lines = protocol_lines(raw.spectator)
    return raw, lines, protocol.parse(lines), decisions.build(raw)[0]


def _at_turn(lines: list[str], pattern: str) -> list[int]:
    turn, out = 0, []
    for line in lines:
        if line.startswith("|turn|"):
            turn = int(line.split("|")[2])
        elif re.match(pattern, line):
            out.append(turn)
    return out


def _row_at(facts: dict, turn: int) -> list:
    return next(r for r in facts["timeline"] if r[0] == turn)


def _kos(facts: dict, side: str) -> list[tuple[int, str, str | None]]:
    return [(k["turn"], k["by"].get("pokemon"), k["by"].get("move")) for k in facts["kos"] if k["side"] == side]


def _models(ratings: dict) -> dict:
    return {player_id(k): ratings[player_id(k)] for k, v in PLAYERS.items() if v[2] == "decision-model"}


def test_highlights_shape():
    assert [h["rank"] for h in HIGHLIGHTS] == list(range(1, 11))
    for h in HIGHLIGHTS:
        assert h["focus_turns"] == sorted(set(h["focus_turns"])) and h["title"] and h["why"].endswith(".")


@needs_data
def test_every_highlight_game_and_focus_turn_exists():
    tour, exh, _ = _results()
    for h in HIGHLIGHTS:
        row = tour.get(h["game"]) or exh[h["game"]]
        assert 1 <= h["focus_turns"][0] and h["focus_turns"][-1] <= row["turns"]
        assert h["why"].startswith("Exhibition game.") == (h["game"] in exh)


@needs_data
def test_clip1_clef_beats_foul_play():
    tour, _, ratings = _results()
    raw, lines, facts, rows = _game(1)
    gap = tour[raw.id]["upset_rating_gap"]
    assert round(gap) == 676 and gap == max(r["upset_rating_gap"] or 0 for r in tour.values())
    models = _models(ratings)
    assert min(models, key=models.get) == "clef"
    fp = [r for r in tour.values() if "foul-play" in (r["p1"]["player"], r["p2"]["player"])]
    assert (sum(r["winner_player"] == "foul-play" for r in fp), sum(r["winner_player"] != "foul-play" for r in fp)) == (249, 11)
    switches = [r["turn"] for r in rows if r["player"] == "foul-play" and r["request"] == "move" and 24 <= r["turn"] <= 39
                and next(o for o in r["options"] if o["id"] == r["chosen"])["kind"] == "switch"]
    assert len(switches) == 14
    truant = _at_turn(lines, r"\|cant\|p1a: Slaking\|ability: Truant")
    assert truant == list(range(truant[0], truant[-1] + 1, 2)) and truant[0] <= 24 and truant[-1] >= 39
    hypno = next(r for r in rows if r["player"] == "clef" and r["turn"] == 42)
    assert "Focus Blast" in (label := next(o for o in hypno["options"] if o["id"] == hypno["chosen"])["label"])
    assert "acc 70%" in label
    assert _kos(facts, "p2")[-1] == (42, "Hypno", "Focus Blast") and facts["winner"] == "p1"


@needs_data
def test_clip2_astra_explains_every_move():
    raw, lines, facts, rows = _game(2)
    astra = [r for r in rows if r["player"] == "gpt-6-3-astra-medium"]
    assert facts["turns"] == 18 and raw.players[facts["winner"]] == "gpt-6-3-astra-medium"
    loser = "p2" if astra[0]["side"] == "p1" else "p1"
    assert facts["final"]["winner_pokemon_left"] == 6 and len(_kos(facts, loser)) == 6
    assert len(astra) == 18 and all(r["llm"]["reason"].strip() for r in astra)
    t8 = next(r for r in astra if r["turn"] == 8)
    assert "is immune to the locked Outrage" in t8["llm"]["reason"]
    assert next(o for o in t8["options"] if o["id"] == t8["chosen"])["label"].startswith("Switch to Grimmsnarl")


@needs_data
def test_clip3_calm_mind_loop():
    raw, lines, facts, rows = _game(3)
    run = facts["sides"]["p1"]["setup_runs"][0]
    assert run["moves"] == ["Calm Mind"] and run["turns"] == [18, 49] and run["length"] == 32
    assert sum(w["move"] == "Calm Mind" for w in facts["sides"]["p1"]["wasted_boosts"]) == 26
    menu = {r["turn"]: [o["label"] for o in r["options"] if "Calm Mind" in o["label"]] for r in rows
            if r["player"] == "d1-ultra" and r["turn"] in (49, 50)}
    assert "PP 1/32" in menu[49][0] and menu[50] == []
    used = _at_turn(lines, r"\|move\|p2a: Vespiquen\|Toxic Spikes")
    failed = _at_turn(lines, r"\|-fail\|p2a: Vespiquen")
    assert len(used) == 12 and failed == used[-10:]
    assert raw.players[facts["winner"]] == "ourbot" and facts["turns"] == 62


@needs_data
def test_clip4_alcremie_comeback():
    tour, _, ratings = _results()
    raw, lines, facts, rows = _game(4)
    cb = tour[raw.id]["comeback"]
    assert round(cb["max_team_hp_deficit"]) == 62 and cb["at_turn"] == 27
    assert max(r["comeback"]["max_team_hp_deficit"] for r in tour.values() if r["comeback"]) == cb["max_team_hp_deficit"]
    assert _row_at(facts, 27)[3:] == [2, 6]
    assert _kos(facts, "p2") == [(t, "Alcremie-Rainbow-Swirl", "Alluring Voice") for t in (27, 42, 43, 44, 45, 46)]
    assert _at_turn(lines, r"\|move\|p1a: Alcremie\|Calm Mind")[0] < 27
    models = _models(ratings)
    assert min(models, key=models.get) == "clef" and max(models, key=models.get) == "gemini-decision-1"


@needs_data
def test_clip5_random_iron_bundle():
    raw, lines, facts, rows = _game(5)
    assert raw.players[facts["winner"]] == "random" and _row_at(facts, 14)[3:] == [6, 2]
    assert [(t, by) for t, by, _ in _kos(facts, "p1")] == [(t, "Iron Bundle") for t in (19, 20, 22, 24, 25, 26)]
    assert facts["final"]["winner_last_active"] == "Iron Bundle" and facts["final"]["winner_last_active_hp"] == 1
    assert facts["final"]["winner_pokemon_left"] == 1


@needs_data
def test_clip6_life_orb_photo_finish():
    tour, _, _ = _results()
    raw, lines, facts, rows = _game(6)
    assert raw.players[facts["winner"]] == "gpt-6-luna-decisions" and facts["final"]["winner_pokemon_left"] == 0
    assert _kos(facts, "p2")[-1] == (25, "Deoxys-Speed", "Dark Pulse")
    last = [k for k in facts["kos"] if k["side"] == "p1"][-1]
    assert last["turn"] == 25 and last["pokemon"].startswith("Deoxys") and "Life Orb" in json.dumps(last["by"])
    assert sum(r["final"]["winner_pokemon_left"] == 0 for r in tour.values()) == 5


@needs_data
def test_clip7_opus_survives_on_1():
    _, exh, _ = _results()
    raw, lines, facts, rows = _game(7)
    assert facts["lead_changes"] == 8 and raw.players[facts["winner"]] == "claude-opus-5-5-medium"
    assert _at_turn(lines, r"\|-miss\|p1a: Entei\|") == [19]
    assert _kos(facts, "p2")[-2:] == [(20, "Regirock", "Body Press"), (21, "Regirock", "Body Press")]
    assert _at_turn(lines, r"\|-damage\|p1a: Regirock\|1/100$") == [21]
    uturn = max(i for i, line in enumerate(lines) if line.startswith("|move|p2a: Lokix|U-turn|p1a: Regirock"))
    assert "|-damage|p1a: Regirock|1/100" in lines[uturn + 1:uturn + 3]
    winner_hp = {gid: r["final"]["winner_team_hp"] for gid, r in exh.items()}
    assert len(winner_hp) == 20 and min(winner_hp, key=winner_hp.get) == raw.id
    assert sorted(winner_hp.values())[0] < sorted(winner_hp.values())[1]


@needs_data
def test_clip8_morpeko():
    raw, lines, facts, rows = _game(8)
    assert _row_at(facts, 15)[3:] == [1, 5] and raw.players[facts["winner"]] == "mammoth-1"
    assert _at_turn(lines, r"\|-boost\|p1a: Morpeko\|spe\|1") == [15, 16, 17, 18, 19, 20]
    assert _kos(facts, "p2")[-5:] == [(t, "Morpeko", "Aura Wheel") for t in (15, 18, 19, 20, 21)]


@needs_data
def test_clip9_most_confident_no_effect_move():
    raw, lines, facts, rows = _game(9)
    t20 = next(r for r in rows if r["player"] == "gpt-6-luna-decisions" and r["turn"] == 20)
    assert next(o for o in t20["options"] if o["id"] == t20["chosen"])["move"] == "moongeistbeam"
    p = t20["probabilities"][str(t20["chosen"])] if isinstance(t20["probabilities"], dict) else \
        t20["probabilities"][[o["id"] for o in t20["options"]].index(t20["chosen"])]
    assert p == 0.91
    best = 0.0
    for g in _games().values():
        if g.set != "tournament":
            continue
        for d in g.decisions:
            if not d.get("probabilities"):
                continue
            m = re.match(r"(?:Terastallize into \w+(?: type)?, then use|Use) (.+?)(?: \(|$)", d["chosen"]["label"])
            act = re.search(r"- \[ACTIVE\][^\n]*\n(?:    [^\n]*\n)*?    moves: ([^\n]*)", d["prompt"])
            if m and act and re.search(re.escape(m.group(1)) + r" \([^)]*\) x0 vs ", act.group(1)):
                best = max(best, d["probabilities"][str(d["chosen"]["id"])])
    assert best == p


@needs_data
def test_clip10_ourbot_answers_opus():
    raw, lines, facts, rows = _game(10)
    assert {"side": "p2", "turn": 1, "mon": "Gouging Fire", "type": "Fairy"} in facts["tera"]
    assert _at_turn(lines, r"\|-immune\|p2a: Gouging Fire") == [1]
    t1 = next(r for r in rows if r["player"] == "claude-opus-5-5-medium" and r["turn"] == 1)
    assert "Tera Fairy makes us immune" in t1["llm"]["reason"]
    assert _kos(facts, "p1") == [(2, "Gouging Fire", "Outrage")]
    assert _at_turn(lines, r"\|move\|p1a: Alcremie\|Calm Mind") == [12, 13]
    alcremie = "Alcremie-Rainbow-Swirl"
    assert [k for k in _kos(facts, "p2") if k[1] == alcremie] == [(t, alcremie, "Alluring Voice") for t in (15, 17, 18, 19)]
    assert raw.players[facts["winner"]] == "ourbot" and facts["final"]["winner_pokemon_left"] == 5
