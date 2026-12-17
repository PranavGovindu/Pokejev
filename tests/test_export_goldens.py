"""Goldens (pokejev/export/goldens.py): unit tests on small synthetic inputs, an end-to-end check on games the
scripted bots play here, and full-data checks that skip when the Season 1 runs are missing."""
import io
import json
import os
import random
import tarfile
from pathlib import Path
from types import SimpleNamespace

import pytest
import zstandard
from jsonschema import Draft202012Validator

from pokejev.export.assets import MTIME
from pokejev.export import goldens as G
from pokejev.export import schema as S
from pokejev.export.raw import iter_games
from pokejev.game import ROOT

SEASON1 = Path(os.environ.get("POKEJEV_RUNS") or ROOT / "runs") / "tournament-ourbot"
VALIDATOR = Draft202012Validator(G.schema_document())


def _node():
    from pokejev.cli import _node
    try:
        return _node()
    except SystemExit:
        return None


needs_sim = pytest.mark.skipif(not (ROOT / "vendor/pokemon-showdown/dist/sim").exists() or _node() is None,
                               reason="simulator not built or no Node >= 22 (run scripts/setup_sim.sh)")
needs_season1 = pytest.mark.skipif(not SEASON1.exists(), reason=f"Season 1 runs not found at {SEASON1}")


def _mon(ident, details, condition, active, moves, tera):
    return {"ident": ident, "details": details, "condition": condition, "active": active,
            "stats": {"atk": 150, "def": 120, "spa": 140, "spd": 130, "spe": 200}, "moves": moves,
            "baseAbility": "static", "item": "lightball", "pokeball": "pokeball", "ability": "static",
            "commanding": False, "reviving": False, "teraType": tera, "terastallized": ""}


def _move(name, move_id, pp):
    return {"move": name, "id": move_id, "pp": pp, "maxpp": pp, "target": "normal", "disabled": False}


HEAD = ("|\n|t:|1797000000\n|gametype|singles\n|player|p1|p1 Random||\n|player|p2|p2 tester||\n|teamsize|p1|2\n"
        "|teamsize|p2|1\n|gen|9\n|tier|[Gen 9] Random Battle\n|\n|start\n")
P1_REQUEST = {"active": [{"moves": [_move("Thunderbolt", "thunderbolt", 24), _move("Volt Switch", "voltswitch", 32)],
                          "canTerastallize": "Electric"}],
              "side": {"name": "p1 Random", "id": "p1", "pokemon": [
                  _mon("p1: Pikachu", "Pikachu, L92, M", "250/250", True, ["thunderbolt", "voltswitch"], "Electric"),
                  _mon("p1: Lokix", "Lokix, L88, F", "260/260", False, ["firstimpression", "suckerpunch"], "Bug")]},
              "rqid": 1}
P2_REQUEST = {"active": [{"moves": [_move("Tackle", "tackle", 56)]}],
              "side": {"name": "p2 tester", "id": "p2", "pokemon": [
                  _mon("p2: Eevee", "Eevee, L95, F", "280/280", True, ["tackle"], "Normal")]}, "rqid": 1}
CHUNKS = [
    ["p1", HEAD + "|switch|p1a: Pikachu|Pikachu, L92, M|250/250\n|switch|p2a: Eevee|Eevee, L95, F|100/100\n|turn|1"],
    ["p2", HEAD + "|switch|p1a: Pikachu|Pikachu, L92, M|100/100\n|switch|p2a: Eevee|Eevee, L95, F|280/280\n|turn|1"],
    ["p1", "|request|" + json.dumps(P1_REQUEST, separators=(",", ":"))],
    ["p2", "|request|" + json.dumps(P2_REQUEST, separators=(",", ":"))],
]
INPUTLOG = ('>start {"formatid":"gen9randombattle","seed":"sodium,0"}\n>player p1 {"name":"p1 Random","seed":"sodium,1"}\n'
            '>player p2 {"name":"p2 tester","seed":"sodium,2"}\n>p1 move 1\n>p2 move 1')


@pytest.fixture
def synthetic(tmp_path):
    """A one-turn game between Random (p1) and a replayed decision model (p2), with its capture."""
    root = tmp_path / "tournament-ourbot"
    d = root / "games" / "Random__tester" / "s7a"
    d.mkdir(parents=True)
    summary = {"game": "s7a", "pair_seed": 7, "swapped": False, "open_book": True, "harness_commit": None,
               "p1": {"agent": "Random", "kind": "bot"}, "p2": {"agent": "tester", "kind": "decision"}}
    (d / "summary.json").write_text(json.dumps(summary))
    (d / "inputlog.txt").write_text(INPUTLOG)
    (d / "spectator.log").write_text("|t:|1797000009\n|start\n")
    (d / "decisions.jsonl").write_text("".join(json.dumps({"side": s, "fallback": False}) + "\n" for s in ("p1", "p2")))
    capture = {"chunks": CHUNKS, "inputlog": INPUTLOG, "spectator": "|t:|1797000005\n|start\n"}
    return iter_games(root)[0], capture


def test_strip_t_drops_only_timestamp_lines():
    assert G.strip_t("|\n|t:|1797253816\n|move|p1a: Entei|Sacred Fire|p2a: Oricorio\n|turn|2") == \
        "|\n|move|p1a: Entei|Sacred Fire|p2a: Oricorio\n|turn|2"
    assert G.strip_t("|t:|1\n|gametype|singles") == "|gametype|singles"
    assert G.strip_t('|request|{"t:":1}') == '|request|{"t:":1}'


def test_level_bug_puts_the_name_in_place_of_the_level_on_own_team_lines_only():
    prompt = ("## Field\nTurn 3.\n\n## Your team\n"
              "- [ACTIVE] Lokix L88 | 250/250 HP (100%) | item lifeorb | ability tintedlens | Tera Bug\n"
              "    stats atk 250 def 180 spa 120 spd 130 spe 200\n"
              "- [bench] Garchomp L77 | fainted | item none | ability roughskin | Tera Steel\n"
              "- [bench] Lycanroc-Dusk L85 | 100/250 HP (40%) | paralyzed | item none | ability toughclaws | Tera Rock\n"
              "\n## Opponent (revealed information only)\n- [ACTIVE] lokix L88 (Bug/Dark) | 100% HP\n\n## Recent turns\nTurn 3:")
    bugged = G.level_bug(prompt)
    assert "- [ACTIVE] Lokix Lokix | 250/250 HP (100%)" in bugged
    assert "- [bench] Lycanroc-Dusk Lycanroc-Dusk | 100/250 HP (40%) | paralyzed" in bugged
    assert "- [bench] Garchomp L77 | fainted" in bugged
    assert "- [ACTIVE] lokix L88 (Bug/Dark) | 100% HP" in bugged
    assert [a == b for a, b in zip(prompt.split("\n"), bugged.split("\n"))].count(False) == 2
    assert G.level_bug("no team section") == "no team section"


def test_usernames_come_from_the_player_lines():
    assert G.usernames(INPUTLOG) == {"p1": "p1 Random", "p2": "p2 tester"}


def test_score_tap_keeps_only_the_ranked_list():
    tap = G._ScoreTap()
    assert tap(3, 5) == 5 and tap((x for x in (1, 2)), default=0) == 2 and tap.scored is None
    pairs = [(0.5, "a"), (0.9, "b"), (0.9, "c")]
    assert tap(pairs, key=lambda x: x[0]) == (0.9, "b") and tap.scored == pairs


def test_golden_on_a_synthetic_game(synthetic):
    raw, capture = synthetic
    state = random.getstate()
    doc = G.golden(raw, capture)
    assert random.getstate() == state
    assert not list(VALIDATOR.iter_errors(doc))
    assert doc["game"] == "random-vs-tester-7a" and doc["rng"] == {"global": "poke-env-7-False", "fallback": "7-False"}
    assert doc["players"] == {"p1": {"id": "random", "username": "p1 Random", "bot": "random"},
                              "p2": {"id": "tester", "username": "p2 tester", "bot": None}}
    assert all("|t:|" not in chunk for _, chunk in doc["stream"]) and len(doc["stream"]) == 4
    p1, p2 = doc["decisions"]
    assert (p1["side"], p1["seq"], p1["turn"], p1["chunk"], p1["forced"]) == ("p1", 0, 1, 2, False)
    assert p1["request"] == P1_REQUEST
    assert [m["choice"] for m in p1["menu"]] == ["move 1", "move 2", "move 1 terastallize", "move 2 terastallize", "switch 2"]
    assert "- [bench] Lokix L88 | 260/260 HP (100%)" in p1["prompt"]
    assert p1["prompt"].endswith("5. " + p1["menu"][4]["label"])
    orders = ["switch 2", "move 1", "move 2", "move 1 terastallize", "move 2 terastallize"]  # poke-env's valid_orders
    expected = orders[int(random.Random("poke-env-7-False").random() * len(orders))]
    assert p1["bot"] == {"id": next(m["id"] for m in p1["menu"] if m["choice"] == expected), "choice": expected,
                         "scores": None, "order": "/choose move thunderbolt terastallize", "fallback": False}
    assert (p2["forced"], p2["bot"], [m["choice"] for m in p2["menu"]]) == (True, None, ["move 1"])
    assert G.dumps(G.golden(raw, capture)) == G.dumps(doc)


def test_golden_refuses_a_replay_that_is_not_the_recorded_game(synthetic):
    raw, capture = synthetic
    with pytest.raises(ValueError, match="input log"):
        G.golden(raw, {**capture, "inputlog": INPUTLOG + "\n>p1 move 2"})
    with pytest.raises(ValueError, match="spectator"):
        G.golden(raw, {**capture, "spectator": "|start\n|turn|1\n"})
    with pytest.raises(ValueError, match="requests in the replay"):
        G.golden(raw, {**capture, "chunks": CHUNKS[:3]})


def test_check_counts_agreement_and_names_each_difference(synthetic):
    raw, capture = synthetic
    doc = G.golden(raw, capture)
    p1, p2 = doc["decisions"]
    records = [
        {"side": "p1", "turn": 1, "actions": p1["menu"], "prompt": G.level_bug(p1["prompt"]), "fallback": False,
         "chosen": {"choice": p1["bot"]["choice"]}, "attempts": [{"raw": p1["bot"]["order"]}]},
        {"side": "p2", "turn": 1, "actions": p2["menu"], "prompt": p2["prompt"], "fallback": False, "forced": True,
         "chosen": {"choice": "move 1"}, "attempts": []},
    ]
    fake = SimpleNamespace(decisions=records, legacy=raw.legacy, key=raw.key, set=raw.set, root=raw.root,
                           summary=raw.summary)
    r = G.check(fake, doc)
    assert [r[k] for k in ("decisions", "menus_equal", "prompts_equal", "prompts_level_only", "prompts_other")] == [2, 2, 1, 1, 0]
    assert r["played_version"] == "s1.0"
    assert r["prompts_played_version_equal"] == r["forced_equal"] == r["turns_equal"] == 2
    assert r["level_bug_sides"] == ["p1"] and r["mismatches"] == []
    assert r["bots"] == {"Random": {"decisions": 1, "forced": 0, "free": 1, "free_equal": 1, "forced_equal": 0,
                                    "scores_checked": 0, "scores_equal": 0, "orders_checked": 1, "orders_equal": 1}}
    records[0] = {**records[0], "actions": [{**p1["menu"][0], "label": "Use Thunderbolt"}] + p1["menu"][1:],
                  "chosen": {"choice": "switch 2"}}
    fake.summary = {**raw.summary, "harness_commit": "04b4ef2"}
    r = G.check(fake, doc)
    assert r["menus_equal"] == 1 and r["prompts_played_version_equal"] == 1 and r["bots"]["Random"]["free_equal"] == 0
    assert [m["what"] for m in r["mismatches"]] == ["menu", "prompt at s1.1", "bot"]


def test_pack_is_deterministic_and_round_trips(tmp_path):
    src = tmp_path / "out"
    src.mkdir()
    docs = {"b-vs-a-1001b": {"n": 2}, "a-vs-b-1001a": {"n": 1, "s": "Flabébé"}}
    for gid, doc in docs.items():
        (src / f"{gid}.json").write_text(G.dumps(doc), encoding="utf-8")
    one, two = G.pack(src, tmp_path / "1.tar.zst"), G.pack(src, tmp_path / "2.tar.zst", list(docs))
    assert one.read_bytes() == two.read_bytes()
    raw = zstandard.ZstdDecompressor().decompressobj().decompress(one.read_bytes())
    with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
        members = tar.getmembers()
    assert [m.name for m in members] == ["goldens", "goldens/a-vs-b-1001a.json", "goldens/b-vs-a-1001b.json"]
    assert {(m.mtime, m.uid, m.gid, m.uname, m.gname) for m in members} == {(MTIME, 0, 0, "", "")}
    assert [m.mode for m in members] == [0o755, 0o644, 0o644]
    assert dict(G.iter_asset(one)) == docs


def test_verify_checks_every_golden_against_its_schema(synthetic, tmp_path):
    from pokejev.export import verify as Vf
    raw, capture = synthetic
    doc = G.golden(raw, capture)
    src = tmp_path / "goldens"
    src.mkdir()
    for name, d in (("random-vs-tester-7a", doc), ("random-vs-tester-8a", {**doc, "game": "random-vs-tester-8a",
                                                                           "stream": [["p3", "|"]]}),
                    ("random-vs-tester-9a", doc)):
        (src / f"{name}.json").write_text(G.dumps(d), encoding="utf-8")
    ok = G.pack(src, tmp_path / "ok.tar.zst", ["random-vs-tester-7a"])
    rep = Vf.Report(log=lambda line: None)
    Vf._check_goldens(rep, ok, {"random-vs-tester-7a"}, Vf.validators())
    assert rep.problems == [] and rep.checks == 3
    bad = G.pack(src, tmp_path / "bad.tar.zst")
    rep = Vf.Report(log=lambda line: None)
    Vf._check_goldens(rep, bad, {f"random-vs-tester-{n}a" for n in (7, 8, 9, 10)}, Vf.validators())
    assert len(rep.problems) == 3
    assert "bad.tar.zst:goldens/random-vs-tester-8a.json: 1 schema errors" in rep.problems[0]
    assert rep.problems[1] == "bad.tar.zst: goldens/random-vs-tester-9a.json holds game 'random-vs-tester-7a' of 'season-1'"
    assert rep.problems[2] == "bad.tar.zst: 3 goldens for 4 tournament games"


def test_dumps_is_compact_utf8_with_a_trailing_newline():
    assert G.dumps({"b": 1.5, "a": "Flabébé", "c": [0.1, -1.0]}) == '{"b":1.5,"a":"Flabébé","c":[0.1,-1.0]}\n'
    with pytest.raises(ValueError):
        G.dumps({"x": float("nan")})


def test_schema_file_is_generated_from_the_module():
    Draft202012Validator.check_schema(G.schema_document())
    assert G.SCHEMA_PATH.read_text(encoding="utf-8") == S.dumps(G.schema_document())


@needs_sim
def test_capture_reports_a_bad_input_log():
    with G.Capture(_node()) as capture, pytest.raises(RuntimeError, match="does not start with >start"):
        capture(">p1 move 1")


@needs_sim
def test_goldens_reproduce_games_played_here(tmp_path):
    """Play scripted-bot games with game.py, then rebuild every menu, prompt and bot choice from the input logs."""
    from pokejev.agents import make_agent
    from pokejev.game import play_game

    node, runs = _node(), tmp_path / "games"
    play_game(make_agent("ourbot"), make_agent("random"), 31, False, runs / "OurBot__Random" / "s31a", node=node)
    play_game(make_agent("random"), make_agent("heuristic"), 32, True, runs / "SimpleHeuristics__Random" / "s32b", node=node)
    games = iter_games(tmp_path)
    report = G.build_all(games, tmp_path / "out", jobs=1, node=node)
    n = report["decisions"]
    assert n > 20 and report["mismatched_games"] == []
    assert report["menus_equal"] == report["prompts_equal"] == report["prompts_played_version_equal"] == n
    assert report["forced_equal"] == report["turns_equal"] == n
    for name, b in report["bots"].items():
        assert b["free_equal"] == b["free"] > 0 and b["forced_equal"] == b["forced"], name
    assert report["bots"]["OurBot"]["scores_equal"] == report["bots"]["OurBot"]["free"]
    first = {p.name: p.read_bytes() for p in (tmp_path / "out").iterdir()}
    for data in first.values():
        assert not list(VALIDATOR.iter_errors(json.loads(data)))
    G.build_all(games, tmp_path / "again", jobs=1, node=node)
    assert {p.name: p.read_bytes() for p in (tmp_path / "again").iterdir()} == first


SAMPLE = {
    "simple-heuristics-vs-random-1001a": "s1.1",
    "ourbot-vs-random-1002b": "s1.1",
    "clef-2-vs-foul-play-1007a": "s1.0",
    "clef-2-vs-random-1001a": "s1.0",
}


@needs_sim
@needs_season1
def test_season1_sample_matches_the_logs(tmp_path):
    """Two poke-env bots sharing Python's random, a Revival Blessing menu answered by Random, OurBot, Foul Play's
    one-option requests, and two s1.0 games whose prompts carry the level bug."""
    games = [g for g in iter_games(SEASON1) if g.id in SAMPLE]
    assert {g.id: G.played_version(g) for g in games} == SAMPLE
    report = G.build_all(games, tmp_path / "out", jobs=2, node=_node())
    assert report["mismatched_games"] == []
    n = report["decisions"]
    assert report["menus_equal"] == report["prompts_played_version_equal"] == report["forced_equal"] == n
    assert report["prompts_other"] == 0
    assert report["level_bug_game_ids"] == ["clef-2-vs-foul-play-1007a", "clef-2-vs-random-1001a"]
    assert {v: c["games"] for v, c in report["by_played_version"].items()} == {"s1.0": 2, "s1.1": 2}
    for name, b in report["bots"].items():
        assert b["free_equal"] == b["free"] and b["forced_equal"] == b["forced"], name
    docs = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in (tmp_path / "out").iterdir()}
    revive = [d for d in docs["ourbot-vs-random-1002b"]["decisions"] if d["menu"][0]["label"].startswith("Revive ")]
    assert len(revive) == 1 and revive[0]["bot"]["order"] is None and len(revive[0]["menu"]) == 2
    assert sum(1 for d in docs["clef-2-vs-foul-play-1007a"]["decisions"] if len(d["menu"]) == 1 and not d["forced"]) == 3
    for doc in docs.values():
        assert not list(VALIDATOR.iter_errors(doc))


@needs_sim
@needs_season1
@pytest.mark.skipif(not os.environ.get("POKEJEV_GOLDENS_FULL"), reason="set POKEJEV_GOLDENS_FULL=1 for the whole season")
def test_season1_goldens_whole_corpus(tmp_path):
    report = G.build_all(iter_games(SEASON1), tmp_path / "out", jobs=4, node=_node())
    assert report["games"] == 1820 and report["mismatched_games"] == []
    assert report["decisions"] == report["menus_equal"] == report["prompts_played_version_equal"] == 96435
    assert (report["prompts_equal"], report["prompts_level_only"], report["prompts_other"]) == (81058, 15377, 0)
    assert report["level_bug_games"] == 528 and report["level_bug_games_with_recorded_commit"] == 0
    bots = {name: (b["free"], b["free_equal"], b["forced"], b["forced_equal"]) for name, b in report["bots"].items()}
    assert bots == {"OurBot": (6198, 6198, 179, 179), "SimpleHeuristics": (6202, 6202, 292, 292),
                    "Random": (7316, 7316, 402, 402)}
