import hashlib
import json
import os
from pathlib import Path

import jsonschema
import pytest

from pokejev.export import decisions, logindex, nodejs, protocol, replay
from pokejev.export.logindex import ParityError, check, protocol_lines
from pokejev.export.narration import narrate
from pokejev.export.raw import RawGame, iter_games

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = ROOT / "results/season-1/schema"
SAMPLE = ROOT / "runs/sample/20261211-141025_s101a_d1.3-ultra_vs_SimpleHeuristics"
RUNS = Path(os.environ.get("POKEJEV_RUNS") or ROOT / "runs")
SEASON1 = RUNS / "tournament-ourbot"


def _node_ready() -> bool:
    if not (ROOT / "vendor/pokemon-showdown/dist/sim").exists() or not (ROOT / "sim/node_modules/@pkmn/view").exists():
        return False
    try:
        nodejs.node()
    except RuntimeError:
        return False
    return True


needs_node = pytest.mark.skipif(not _node_ready(), reason="needs Node >= 22, the built simulator and `npm ci` in sim/")
needs_season1 = pytest.mark.skipif(not SEASON1.exists(), reason="Season 1 raw logs not on this machine")


def validator(name: str):
    return jsonschema.Draft202012Validator(json.loads((SCHEMA / f"{name}.schema.json").read_text()))


def season_version(raw: RawGame) -> str:
    return "s1.1" if raw.summary.get("harness_commit") else "s1.0"


# A four-request game: both sides move on turn 1, p2's Oricorio faints and p2 must switch, both move on turn 2.
SPECTATOR = """|t:|1
|gametype|singles
|player|p1|p1 Random||
|player|p2|p2 OurBot||
|gen|9
|
|t:|2
|start
|switch|p1a: Entei|Entei, L78|100/100
|switch|p2a: Oricorio|Oricorio-Pa'u, L87, M|100/100
|turn|1
|
|t:|3
|move|p1a: Entei|Sacred Fire|p2a: Oricorio
|-damage|p2a: Oricorio|0 fnt
|faint|p2a: Oricorio
|
|upkeep
|
|t:|4
|switch|p2a: Meowstic|Meowstic, L89, M|100/100
|turn|2
|
|t:|5
|move|p1a: Entei|Sacred Fire|p2a: Meowstic
|-damage|p2a: Meowstic|0 fnt
|faint|p2a: Meowstic
|
|win|p1 Random
"""
INPUTLOG = "\n".join([
    '>start {"formatid":"gen9randombattle","seed":"sodium,' + "1" * 32 + '"}',
    '>player p1 {"name":"p1 Random","seed":"sodium,' + "2" * 32 + '"}',
    '>player p2 {"name":"p2 OurBot","seed":"sodium,' + "3" * 32 + '"}',
    ">p1 move sacredfire", ">p2 move hurricane", ">p2 switch 2", ">p1 move sacredfire", ">p2 move psychic",
])
# side, turn, force_switch, actions; written to decisions.jsonl in completion order, not input log order
RECORDS = [
    ("p2", 1, False, [("move 1", "Use Hurricane (Flying, Special, BP 110, acc 70%, PP 16/16)"),
                      ("move 1 terastallize", "Terastallize into Fairy type, then use Hurricane (Flying, Special, BP 110, acc 70%, PP 16/16)")]),
    ("p1", 1, False, [("move 1", "Use Sacred Fire (Fire, Physical, BP 100, acc 95%, PP 8/8)")]),
    ("p2", 1, True, [("switch 2", "Switch to Meowstic (HP 100%)"), ("switch 3", "Switch to Lokix (HP 100%)")]),
    ("p2", 2, False, [("move 2", "Use Psychic (Psychic, Special, BP 90, acc 100%, PP 16/16)")]),
    ("p1", 2, False, [("move 1", "Use Sacred Fire (Fire, Physical, BP 100, acc 95%, PP 7/8)")]),
]
INDEX = {("p1", 0): 9, ("p2", 0): 9, ("p2", 1): 15, ("p1", 1): 18, ("p2", 2): 18}


def make_game(tmp_path: Path) -> RawGame:
    d = tmp_path / "games/Random__OurBot/s1001a"
    d.mkdir(parents=True)
    summary = {"game": "s1001a", "format": "gen9randombattle", "pair_seed": 1001, "swapped": False,
               "seeds": {"battle": "sodium," + "1" * 32, "p1_team": "sodium," + "2" * 32, "p2_team": "sodium," + "3" * 32},
               "team_label": {"p1": "A", "p2": "B"}, "winner_side": "p1", "winner": "Random", "turns": 2,
               "p1": {"agent": "Random", "kind": "random"}, "p2": {"agent": "OurBot", "kind": "script"}}
    (d / "summary.json").write_text(json.dumps(summary))
    lines = []
    for n, (side, turn, force, actions) in enumerate(RECORDS):
        acts = [{"id": i + 1, "choice": c, "label": label} for i, (c, label) in enumerate(actions)]
        rec = {"game": "s1001a", "side": side, "player": "Random" if side == "p1" else "OurBot", "turn": turn,
               "force_switch": force, "prompt": f"## Field\nTurn {turn}. Pokémon {n}\n", "actions": acts,
               "attempts": [], "chosen": acts[0], "invalid": 0, "fallback": False, "latency_s": 0.004,
               "input_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0, "cost_usd": 0.0}
        if side == "p2":
            rec["value"] = 0.25
        lines.append(json.dumps(rec))
    (d / "decisions.jsonl").write_text("\n".join(lines) + "\n")
    (d / "inputlog.txt").write_text(INPUTLOG)
    (d / "spectator.log").write_text(SPECTATOR)
    return iter_games(tmp_path)[0]


def reply_for(raw: RawGame, **change) -> dict:
    requests = [["p1", 9, 1, "move"], ["p2", 9, 1, "move"], ["p2", 15, 1, "switch"],
                ["p1", 18, 2, "move"], ["p2", 18, 2, "move"]]
    return {"id": raw.id, "spectator": raw.spectator, "inputlog": raw.inputlog, "requests": requests, **change}


def test_protocol_lines_drop_timestamps_and_keep_separators():
    assert protocol_lines("|t:|1\n|gametype|singles\n|\n|t:|2\n|turn|1\n") == ["|gametype|singles", "|", "|turn|1"]
    assert protocol_lines("") == []
    proto = protocol_lines(SPECTATOR)
    assert proto[9] == "|" and proto[8] == "|turn|1" and proto[-1] == "|win|p1 Random" and len(proto) == 24


def test_choice_order_follows_the_input_log():
    assert replay.choice_order(INPUTLOG) == [("p1", 0), ("p2", 0), ("p2", 1), ("p1", 1), ("p2", 2)]
    assert replay.inputlog_lines("a\nb\n") == ["a", "b"] and replay.inputlog_lines("a\nb") == ["a", "b"]


def test_check_maps_requests_to_decisions(tmp_path):
    raw = make_game(tmp_path)
    assert check(raw, reply_for(raw)) == INDEX


@pytest.mark.parametrize("change, message", [
    ({"spectator": SPECTATOR.replace("|-damage|p2a: Oricorio|0 fnt", "|-damage|p2a: Oricorio|1/100")}, "protocol differs"),
    ({"inputlog": INPUTLOG.replace("switch 2", "switch 3")}, "input log differs"),
    ({"requests": [["p1", 9, 1, "move"], ["p2", 9, 1, "move"], ["p1", 18, 2, "move"], ["p2", 18, 2, "move"]]},
     "2 choice requests but has 3 decisions"),
    ({"requests": [["p1", 9, 1, "move"], ["p2", 9, 1, "move"], ["p2", 15, 1, "revive"],
                   ["p1", 18, 2, "move"], ["p2", 18, 2, "move"]]}, "turn 1 revive"),
    ({"requests": [["p1", 8, 1, "move"], ["p2", 9, 1, "move"], ["p2", 15, 1, "switch"],
                   ["p1", 18, 2, "move"], ["p2", 18, 2, "move"]]}, "not at a choice point"),
    ({"error": "Error: boom"}, "replay failed"),
])
def test_check_raises_on_any_mismatch(tmp_path, change, message):
    raw = make_game(tmp_path)
    with pytest.raises(ParityError, match=message):
        check(raw, reply_for(raw, **change))


def test_build_replay_and_prompts(tmp_path):
    raw = make_game(tmp_path)
    rows, prompts = decisions.build(raw, INDEX)
    rows[0]["probabilities"] = [0.123456789, 0.876543211]
    proto = protocol_lines(raw.spectator)
    narration = [None] * len(proto)
    doc = replay.build_replay(raw, rows, replay.empty_facts(), narration, "s1.1")
    validator("replay").validate(doc)
    assert list(doc) == ["schema", "id", "season", "format", "players", "seed", "winner", "turns", "protocol",
                         "inputlog", "decisions", "timeline", "kos", "tera", "narration", "prompt_version"]
    assert doc["id"] == "random-vs-ourbot-1001a"
    assert doc["players"] == {"p1": {"id": "random", "team": "A"}, "p2": {"id": "ourbot", "team": "B"}}
    assert doc["seed"] == {"pair": 1001, "half": "a", "battle": "sodium," + "1" * 32,
                           "team_a": "sodium," + "2" * 32, "team_b": "sodium," + "3" * 32}
    assert doc["protocol"] == proto and doc["inputlog"] == INPUTLOG.split("\n")
    assert [(d["side"], d["seq"], d["log_index"]) for d in doc["decisions"]] == [
        ("p1", 0, 9), ("p2", 0, 9), ("p2", 1, 15), ("p1", 1, 18), ("p2", 2, 18)]
    assert all("game" not in d and "player" not in d for d in doc["decisions"])
    assert doc["decisions"][1]["probabilities"] == [0.123457, 0.876543]
    assert rows[0]["probabilities"] == [0.123456789, 0.876543211]

    facts = protocol.parse(proto)
    full = replay.build_replay(raw, rows, facts, narration, "s1.1")
    validator("replay").validate(full)
    assert full["timeline"] == {"cols": ["turn", "p1_team_hp", "p2_team_hp", "p1_alive", "p2_alive"],
                                "rows": facts["timeline"]} and facts["timeline"]
    assert (full["kos"], full["tera"]) == (facts["kos"], facts["tera"])

    pdoc = replay.build_prompts(raw, prompts)
    validator("prompts").validate(pdoc)
    assert pdoc["question"] is None and pdoc["game"] == doc["id"]
    assert [(p["side"], p["seq"]) for p in pdoc["prompts"]] == [(d["side"], d["seq"]) for d in doc["decisions"]]
    for p, d in zip(pdoc["prompts"], doc["decisions"]):
        assert p["sha256"] == d["prompt_sha256"] == hashlib.sha256(p["text"].encode("utf-8")).hexdigest()
    assert replay.dumps(pdoc) == replay.dumps(json.loads(replay.dumps(pdoc)))


def test_build_replay_rejects_unset_log_index_and_short_narration(tmp_path):
    raw = make_game(tmp_path)
    rows, _ = decisions.build(raw)
    narration = [None] * len(protocol_lines(raw.spectator))
    with pytest.raises(ValueError, match="not a choice point"):
        replay.build_replay(raw, rows, replay.empty_facts(), narration, "s1.0")
    rows, _ = decisions.build(raw, INDEX)
    with pytest.raises(ValueError, match="narration"):
        replay.build_replay(raw, rows, replay.empty_facts(), narration[:-1], "s1.0")
    with pytest.raises(ValueError, match="entries for 5 choice lines"):
        replay.build_replay(raw, rows[:-1], replay.empty_facts(), narration, "s1.0")


def test_asset_rows_add_log_index_and_sort_seq_numerically():
    rows = [{"game": "b-vs-c-1001a", "side": "p1", "seq": s, "log_index": 0} for s in (10, 2)]
    rows += [{"game": "a-vs-b-1001a", "side": "p2", "seq": 0, "log_index": 0},
             {"game": "a-vs-b-1001a", "side": "p1", "seq": 0, "log_index": 0}]
    index = {"b-vs-c-1001a": {("p1", 2): 30, ("p1", 10): 90}, "a-vs-b-1001a": {("p1", 0): 7, ("p2", 0): 7}}
    out = replay.asset_rows(rows, index)
    assert [(r["game"], r["side"], r["seq"], r["log_index"]) for r in out] == [
        ("a-vs-b-1001a", "p1", 0, 7), ("a-vs-b-1001a", "p2", 0, 7), ("b-vs-c-1001a", "p1", 2, 30),
        ("b-vs-c-1001a", "p1", 10, 90)]
    assert all(r["log_index"] == 0 for r in rows)
    with pytest.raises(KeyError):
        replay.asset_rows(rows, {"a-vs-b-1001a": {}})


def test_dumps_is_compact_utf8_with_trailing_newline():
    assert replay.dumps({"b": [1.0, 0.1], "a": "Pokémon"}) == '{"b":[1.0,0.1],"a":"Pokémon"}\n'.encode("utf-8")
    with pytest.raises(ValueError):
        replay.dumps({"x": float("nan")})


@needs_node
def test_narration_is_plain_text_with_display_names():
    protocol = ["|player|p1|p1 Random||", "|player|p2|p2 OurBot||", "|", "|start",
                "|switch|p1a: Entei|Entei, L78|100/100", "|switch|p2a: Oricorio|Oricorio-Pa'u, L87, M|100/100",
                "|turn|1", "|", "|move|p2a: Oricorio|Hurricane|p1a: Entei", "|-damage|p1a: Entei|50/100",
                "|-weather|RainDance|[upkeep]", "|upkeep", "|win|p1 Random"]
    [(key, text)] = list(narrate([("g", protocol, {"p1": "Random", "p2": "OurBot"})], workers=1))
    assert key == "g"
    assert text == [None, None, None, "Battle started between Random and OurBot!", "Go! Entei!",
                    "OurBot sent out Oricorio (Oricorio-Pa'u)!", "Turn 1", None,
                    "The opposing Oricorio used Hurricane!", "Entei lost 50% of its health!",
                    "Rain continues to fall.", None, "Random won the battle!"]


def raw_prompts(raw: RawGame) -> dict[tuple[str, int], str]:
    """Each decision record's prompt exactly as decisions.jsonl holds it, by (side, seq)."""
    seqs = {"p1": 0, "p2": 0}
    out = {}
    for rec in raw.decisions:
        out[(rec["side"], seqs[rec["side"]])] = rec["prompt"]
        seqs[rec["side"]] += 1
    return out


def _facts(raw: RawGame) -> dict:
    return protocol.parse(protocol_lines(raw.spectator))


def _sample() -> RawGame:
    return RawGame("tournament", SAMPLE.parent, SAMPLE, json.loads((SAMPLE / "summary.json").read_text()))


@needs_node
def test_sample_game_replays_and_exports_deterministically():
    raw = _sample()
    index = logindex.compute_all([raw], workers=1)[raw.id]
    proto = protocol_lines(raw.spectator)
    assert len(index) == len(raw.decisions) and proto[index[("p1", 0)] - 1] == "|turn|1"
    first, second = (list(replay.export_games([raw], season_version, _facts)) for _ in range(2))
    assert [(e.replay, e.prompts) for e in first] == [(e.replay, e.prompts) for e in second]
    doc, pdoc = json.loads(first[0].replay), json.loads(first[0].prompts)
    validator("replay").validate(doc)
    validator("prompts").validate(pdoc)
    assert doc["narration"][proto.index("|start")] == "Battle started between d1.3-ultra and SimpleHeuristics!"
    assert pdoc["question"]["type"] == "choice"
    assert {(p["side"], p["seq"]): p["text"] for p in pdoc["prompts"]} == raw_prompts(raw)


def _season_sample() -> list[RawGame]:
    """Every game where Revival Blessing was used, the first and last ten games, and the exhibition."""
    games = iter_games(SEASON1)
    revival = [g for g in games if "revivalblessing" in g.inputlog]
    exhibition = [g for d in sorted((RUNS / "ourbot-llm").iterdir()) for g in iter_games(d, "exhibition")]
    picked = {g.id: g for g in games[:10] + games[-10:] + revival + exhibition}
    return sorted(picked.values(), key=lambda g: g.id)


def _check_exported(games: list[RawGame], workers: int) -> dict:
    replay_schema, prompts_schema = validator("replay"), validator("prompts")
    by_id = {g.id: g for g in games}
    seen = {"games": 0, "revive_after_move": 0}
    for e in replay.export_games(games, season_version, workers=workers):
        raw = by_id[e.id]
        doc, pdoc = json.loads(e.replay), json.loads(e.prompts)
        replay_schema.validate(doc)
        prompts_schema.validate(pdoc)
        proto = doc["protocol"]
        assert proto == protocol_lines(raw.spectator) and len(doc["narration"]) == len(proto)
        assert doc["inputlog"] == raw.inputlog.split("\n") and doc["prompt_version"] == season_version(raw)
        for d in doc["decisions"]:
            before = proto[d["log_index"] - 1]
            assert proto[d["log_index"]] == "|"
            if d["request"] == "move":
                assert before == f"|turn|{d['turn']}"
            if d["request"] == "revive":
                assert "|Revival Blessing|" in before
                seen["revive_after_move"] += 1
        assert {(p["side"], p["seq"]): p["text"] for p in pdoc["prompts"]} == raw_prompts(raw)
        seen["games"] += 1
        raw.__dict__.pop("decisions", None)
    return seen


@needs_node
@needs_season1
def test_season1_sample_exports():
    games = _season_sample()
    seen = _check_exported(games, workers=2)
    assert seen["games"] == len(games) and seen["revive_after_move"] > 0


@needs_node
@needs_season1
@pytest.mark.skipif(not os.environ.get("POKEJEV_FULL_EXPORT"), reason="set POKEJEV_FULL_EXPORT=1 for all 1,840 games")
def test_every_game_exports():
    games = iter_games(SEASON1) + [g for d in sorted((RUNS / "ourbot-llm").iterdir()) for g in iter_games(d, "exhibition")]
    assert len(games) == 1840
    assert _check_exported(games, workers=2)["games"] == 1840
