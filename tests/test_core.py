from pokejev.agents import parse_action
from pokejev.game import seeds_for
from pokejev.render import legal_actions


def _request(**active):
    return {
        "active": [{"moves": [
            {"move": "Thunderbolt", "id": "thunderbolt", "pp": 24, "maxpp": 24, "disabled": False},
            {"move": "Volt Switch", "id": "voltswitch", "pp": 32, "maxpp": 32, "disabled": True},
        ], **active}],
        "side": {"pokemon": [
            {"ident": "p1: Raichu", "details": "Raichu, L88", "condition": "250/250", "active": True},
            {"ident": "p1: Gyarados", "details": "Gyarados, L80, M", "condition": "100/300 par", "active": False},
            {"ident": "p1: Mew", "details": "Mew, L80", "condition": "0 fnt", "active": False},
        ]},
        "rqid": 3,
    }


def test_legal_actions_moves_tera_and_switches():
    acts = legal_actions(_request(canTerastallize="Electric"))
    assert [a.choice for a in acts] == ["move 1", "move 1 terastallize", "switch 2"]
    assert [a.id for a in acts] == [1, 2, 3]
    assert "paralyzed" in acts[2].label


def test_trapped_and_force_switch():
    assert [a.choice for a in legal_actions(_request(trapped=True))] == ["move 1"]
    req = _request()
    req["forceSwitch"] = [True]
    assert [a.choice for a in legal_actions(req)] == ["switch 2"]


def test_parse_action():
    acts = legal_actions(_request())
    assert parse_action('{"action": 2, "reason": "x"}', acts)[0].choice == "switch 2"
    assert parse_action('```json\n{"action": "1"}\n```', acts)[0].choice == "move 1"
    assert parse_action('{"action": 9}', acts)[0] is None
    assert parse_action("I pick 1", acts)[0] is None


def test_seeds_are_deterministic_and_distinct():
    a, b = seeds_for(7), seeds_for(7)
    assert a == b and len({a["battle"], a["team_a"], a["team_b"]}) == 3
    assert seeds_for(8) != a


def test_revival_blessing_offers_fainted_pokemon():
    req = _request()
    req["forceSwitch"] = [True]
    req["side"]["pokemon"][0]["reviving"] = True
    acts = legal_actions(req)
    assert [a.choice for a in acts] == ["switch 3"]
    assert "Revive Mew" in acts[0].label


def test_foulplay_choice_mapping():
    from pokejev.foulplay import to_choice_action

    acts = legal_actions(_request(canTerastallize="Electric"))
    assert to_choice_action("move thunderbolt", acts).choice == "move 1"
    assert to_choice_action("move thunderbolt terastallize", acts).choice == "move 1 terastallize"
    assert to_choice_action("switch 2", acts).choice == "switch 2"
    assert to_choice_action("move voltswitch", acts) is None
    assert to_choice_action("switch 3", acts) is None


def test_own_team_level_for_species_starting_with_l():
    from types import SimpleNamespace

    from pokejev.render import _own_team

    req = {"side": {"pokemon": [{"ident": "p1: Lokix", "details": "Lokix, L88, F", "condition": "200/200",
                                 "active": False, "stats": {}, "moves": []}]}}
    line = _own_team(req, SimpleNamespace(opponent_active_pokemon=None, active_pokemon=None), False)[0]
    assert "Lokix L88" in line


def test_stalled_sim_times_out_and_is_killed(tmp_path):
    import pytest
    from pokejev.agents import make_agent
    from pokejev.game import GameTimeout, play_game
    fake_node = tmp_path / "node"
    fake_node.write_text("#!/bin/sh\nexec sleep 60\n")
    fake_node.chmod(0o755)
    with pytest.raises(GameTimeout):
        play_game(make_agent("random"), make_agent("random"), 1001, False, tmp_path / "g",
                  node=str(fake_node), timeout_s=1)


def test_ourbot_damage_estimate_respects_types_and_abilities():
    from poke_env.battle import Move, Pokemon
    from pokejev.ourbot import damage

    class Field:
        weather = {}

    mons = {s: Pokemon(gen=9, species=s) for s in ("garchomp", "heatran", "corviknight", "rotom")}
    for m in mons.values():
        m._level = 80
    eq = Move("earthquake", 9)
    assert damage(mons["garchomp"], mons["heatran"], eq, False, Field()) > 1.0
    assert damage(mons["garchomp"], mons["corviknight"], eq, False, Field()) == 0.0
    mons["rotom"].ability = "levitate"
    assert damage(mons["garchomp"], mons["rotom"], eq, False, Field()) == 0.0
    assert damage(mons["garchomp"], mons["rotom"], Move("dragonclaw", 9), False, Field()) > 0.0
