"""season.json limitations (results/season-1/schema/season.schema.json): each caveat with its size, computed from the
export."""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Iterable

from .flags import is_free

ILLUSION_OR_TRANSFORM = re.compile(r"^(Ditto|Zorua|Zoroark)(-|$)")


@lru_cache(maxsize=1)
def setup_moves() -> frozenset[str]:
    """Status moves that target the user and raise at least one of its stats (Swords Dance, Calm Mind...),
    from poke-env's Gen 9 move data, plus Belly Drum and Tidy Up, whose boosts the data leaves to code."""
    from poke_env.data import GenData
    return frozenset({m for m, d in GenData.from_gen(9).moves.items()
                      if d.get("category") == "Status" and d.get("target") == "self"
                      and any(v > 0 for v in (d.get("boosts") or {}).values())} | {"bellydrum", "tidyup"})


def setup_usage(rows: Iterable[dict], player: str) -> dict:
    """For one player's decision rows: free decisions with a setup move on the menu, and how many chose one."""
    setup = setup_moves()
    offered = chosen = 0
    for r in rows:
        if r["player"] != player or not is_free(r):
            continue
        moves = {o["id"]: o["move"] for o in r["options"] if o["kind"] in ("move", "tera")}
        if any(m in setup for m in moves.values()):
            offered += 1
            chosen += moves.get(r["chosen"]) in setup
    return {"offered": offered, "chosen": chosen}


def _pct(n: int, d: int) -> str:
    return f"{100 * n / d:.1f}%"


def _names(players: dict[str, dict], ids: list[str]) -> str:
    names = [players[i]["name"] for i in ids]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def build(rows: list[dict], players_doc: dict, ratings: dict, provenance: dict, extra: dict) -> list[dict]:
    """rows: the tournament's games.jsonl rows. extra: counts the results files do not hold:
    aborted_attempts (lines of errors.jsonl), unavailable_choice_games (games where the simulator refused a
    choice as unavailable) and simpleheuristics_setup (setup_usage for SimpleHeuristics)."""
    players = {p["id"]: p for p in players_doc["players"]}
    models = [p for p in players_doc["players"] if p["kind"] == "decision-model"]
    calls = sum(p["stats"]["quality"]["model_calls"] for p in models)
    n_games = len(rows)
    pairs = sorted({r["pair_seed"] for r in rows})
    widest = max(ratings["players"], key=lambda r: (r["rank_range95"][1] - r["rank_range95"][0], -r["rank"]))
    unrecorded = sum(1 for r in rows if r["harness"]["commit"] is None)
    replayed = sum(1 for r in rows if r["harness"]["phase"] == "review-replays")
    avoidable = sum(p["stats"]["immunities"]["avoidable"] for p in models)
    caveat = sum(p["stats"]["immunities"]["ability_only_prompt_caveat"] for p in models)
    side_bug = sum(p["stats"]["quality"]["calls_with_side_condition_bug"] for p in models)
    level_bug = sum(p["stats"]["quality"]["calls_with_level_bug"] for p in models)
    s10 = [g for g in provenance["games"] if g["prompt_version"] == "s1.0" and g["phase"] != "exhibition"]
    bug_games = sum(1 for g in s10 if g["level_bug_signal"] == "bug")
    unsteady = [p["id"] for p in models if (rc := p["stats"]["repeat_consistency"])
                and rc["same_choice_share"] is not None and rc["same_choice_share"] < 1]
    repeat = "; ".join(f"{players[i]['name']} repeated its choice for "
                       f"{100 * players[i]['stats']['repeat_consistency']['same_choice_share']:.1f}% of "
                       f"{players[i]['stats']['repeat_consistency']['repeated_prompts']:,} repeated prompts"
                       for i in unsteady)
    odd = sum(1 for r in rows
              if any(ILLUSION_OR_TRANSFORM.match(s) for side in ("p1", "p2") for s in r[side]["species"]))
    untested = odd + extra["unavailable_choice_games"]
    if untested:
        raise ValueError(f"{untested} games reach states the untested-states text says never occurred")
    sh = extra["simpleheuristics_setup"]
    cost = sum(r["p1"]["cost_usd"] + r["p2"]["cost_usd"] for r in rows)
    return [
        {"id": "ten-seeds",
         "text": f"Only {len(pairs)} seed pairs, so the season rests on {2 * len(pairs)} random teams. Ratings in "
                 "the middle of the table overlap, and their 95% rank ranges are wide.",
         "magnitude": f"{len(pairs)} seed pairs; widest 95% rank range: {players[widest['id']]['name']}, "
                      f"{widest['rank_range95'][0]}–{widest['rank_range95'][1]}"},
        {"id": "unrecorded-harness-commit",
         "text": "Summaries written before the harness recorded its commit carry none. provenance.json infers each "
                 "one from the documented run order and states its evidence.",
         "magnitude": f"{unrecorded:,} of {n_games:,} games"},
        {"id": "mid-season-fixes",
         "text": "Two harness fixes landed mid-season: the Revival Blessing target menu and SimpleHeuristics' "
                 "Terastallization. Every affected game, and the one game a random fallback had decided, was "
                 "replayed with the fixed harness and replaced its earlier copy.",
         "magnitude": f"{replayed} games replayed"},
        {"id": "type-only-effectiveness-hint",
         "text": 'The prompt\'s "xN vs target" hint is type-only and ignores abilities: it printed "Earthquake x2 '
                 'vs bronzong" next to "ability levitate". Such hits are counted separately and never named as '
                 "blunders.",
         "magnitude": f"{caveat} of the {avoidable} avoidable immunity hits by decision models"},
        {"id": "side-condition-turn",
         "text": "Side conditions other than Spikes and Toxic Spikes printed the turn they were set as if it were "
                 'a count: "stealth_rockx3" meant "set on turn 3", not three layers.',
         "magnitude": f"{side_bug:,} of {calls:,} model calls ({_pct(side_bug, calls)}) saw at least one such line"},
        {"id": "level-bug",
         "text": "Before commit c90e86d, the prompt printed a Pokémon whose name starts with L twice instead of "
                 'with its level ("Lokix Lokix" for "Lokix L82"). The games played before the fix were not replayed.',
         "magnitude": f"{level_bug:,} of {calls:,} model calls ({_pct(level_bug, calls)}); {bug_games} of the "
                      f"{len(s10):,} games played before the fix show it"},
        {"id": "simpleheuristics-no-setup",
         "text": "SimpleHeuristics never uses setup moves: in poke-env 0.17 that branch compares an Enum with a "
                 "string. It is kept as shipped, so the reference bot is the one everyone else runs.",
         "magnitude": f"{sh['chosen']} setup moves chosen in {sh['offered']:,} free decisions with one on the menu"},
        {"id": "provider-sampling",
         "text": (f"{_names(players, unsteady)} are not deterministic under their providers' default sampling: "
                  "shown a byte-identical prompt again, they sometimes chose differently. Every other decision "
                  "model repeated its choice every time.") if unsteady else
                 "Every decision model repeated its choice when shown a byte-identical prompt again.",
         "magnitude": repeat or "0 decision models"},
        {"id": "untested-states",
         "text": "No Ditto, Zorua or Zoroark appeared on any team, and the simulator never refused a choice "
                 "because a trap was revealed, so the harness's handling of those states is untested.",
         "magnitude": f"{untested} of {n_games:,} games"},
        {"id": "cost-floor",
         "text": "The API cost total is a floor: it counts the answers the harness used, not aborted game "
                 "attempts or HTTP retries inside the client.",
         "magnitude": f"{extra['aborted_attempts']} aborted game attempts (errors.jsonl) are not in the "
                      f"${cost:.2f} total"},
    ]
