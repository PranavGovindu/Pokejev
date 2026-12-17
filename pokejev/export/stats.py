"""Per-game (games.jsonl) and per-player (players.json ``stats``) statistics; results/season-1/schema/ describes both.

Everything is computed from three per-game inputs: the decision rows with their flags
(``flags.annotate``), the prompt entries and the protocol facts (``protocol.parse``). Definitions
are the first Season 1 analysis's mining, plus a second analysis's additions (spread, ties, menu baseline, repeat
consistency, self-reported confidence share, prompt-bug exposure). Terms used below:

- a *free* decision is a move request (not a forced switch or a revive) with 2+ legal options;
- a *call* is a decision where a model was consulted: not ``forced``, by a decision model (it has
  ``probabilities``) or an LLM (it has ``llm``);
- *p* is the probability on the option played, normalised over the menu.

Rates, shares and means are rounded to 4 decimal places and money to 1e-6 USD.
"""
from __future__ import annotations

import math
import re
import statistics
from collections import Counter, defaultdict
from typing import Iterable, Mapping

from . import flags as F
from .ids import decision_id
from .protocol import SIDES, other

R = 4
TEAM = {"p1": "A", "p2": "B"}
TAGS = ("upset", "comeback", "photo-finish", "both-teams-wiped", "marathon", "flawless")
LEVEL_BUG = re.compile(r"^- \[(?:ACTIVE|bench)\] (L[^|\n]*?) \1 \|", re.M)
SIDE_LINE = re.compile(r"^Your side: (.*?)\. Opponent side: (.*?)\.$", re.M)
SIDE_COUNT = re.compile(r"([a-z_]+)x(\d+)")
LAYERED = {"spikes", "toxic_spikes"}
GAME_TAIL = re.compile(r"-([0-9]+)([ab])$")


def _mean(xs: list[float]) -> float | None:
    return round(statistics.mean(xs), R) if xs else None


def _share(n: int, d: int) -> float | None:
    return round(n / d, R) if d else None


def p_chosen(row: dict) -> float | None:
    """Probability on the option played, normalised over the menu; None for bots and LLMs."""
    probs = row["probabilities"]
    if probs is None:
        return None
    i = next(i for i, o in enumerate(row["options"]) if o["id"] == row["chosen"])
    return probs[i] / math.fsum(probs)


def is_call(row: dict) -> bool:
    return not row["forced"] and (row["probabilities"] is not None or row["llm"] is not None)


def level_bug(prompt: str) -> bool:
    """The s1.0 renderer printed a name starting with L twice instead of its level ("Lokix Lokix")."""
    return bool(LEVEL_BUG.search(prompt))


def side_condition_bug(prompt: str) -> bool:
    """A non-layered side condition printed with its start turn as if it were a count ("stealth_rockx3")."""
    m = SIDE_LINE.search(prompt)
    return bool(m) and any((c := SIDE_COUNT.fullmatch(item)) and c.group(1) not in LAYERED
                           for part in m.groups() for item in part.split(", "))


def _avoidable(row: dict) -> str | None:
    return next((f for f in row["flags"] if f in F.AVOIDABLE), None)


def side_stats(rows: list[dict], facts: dict, side: str) -> dict:
    """The games.jsonl per-side fields this module owns, for one side's rows (flags set).

    ``switches`` counts free decisions that chose a switch; ``immunity_hits`` the side's moves absorbed by
    ``|-immune|`` for any reason; ``avoidable_immunity_hits`` and ``boosts_wasted_at_plus6`` the decisions
    flagged so; ``tera`` the side's Terastallization or None."""
    fs = facts["sides"][side]
    free = [r for r in rows if F.is_free(r)]
    ps = [p for r in free if (p := p_chosen(r)) is not None]
    tera = next(({"turn": t["turn"], "species": t["mon"], "type": t["type"]}
                 for t in facts["tera"] if t["side"] == side), None)
    return {
        "free_decisions": len(free), "model_calls": sum(map(is_call, rows)), "kos": fs["kos"],
        "switches": sum(1 for r in free if _chosen(r)["kind"] == "switch"), "mean_p_chosen": _mean(ps),
        "immunity_hits": len(fs["immune_hits"]), "avoidable_immunity_hits": sum(1 for r in free if _avoidable(r)),
        "boosts_wasted_at_plus6": sum(1 for r in rows if "boost_at_plus6" in r["flags"]),
        "crits": fs["crits"], "misses": fs["misses"], "tera": tera,
    }


def _chosen(row: dict) -> dict:
    return next(o for o in row["options"] if o["id"] == row["chosen"])


def upset_rating_gap(ratings: Mapping[str, float], winner: str, loser: str) -> float | None:
    """Loser's rating minus winner's (0.1 Elo) when the lower-rated player won, else None."""
    gap = round(ratings[loser] - ratings[winner], 1)
    return gap if gap > 0 else None


def tags(facts: dict, upset_rating_gap: float | None) -> list[str]:
    """The first analysis's game tags: upset (gap >= 300), comeback (winner was >= 35 team-HP points or >= 3 Pokemon
    behind at a turn start), photo-finish (winner ends on <= 2% team HP), both-teams-wiped (winner ends with
    no Pokemon standing), marathon (>= 50 turns), flawless (winner keeps its whole team)."""
    fin, cb = facts["final"], facts["comeback"]
    on = {"upset": upset_rating_gap is not None and upset_rating_gap >= 300,
          "comeback": cb["max_team_hp_deficit"] >= 35 or cb["max_pokemon_deficit"] >= 3,
          "photo-finish": fin["winner_team_hp"] <= 0.02, "both-teams-wiped": fin["winner_pokemon_left"] == 0,
          "marathon": facts["turns"] >= 50,
          "flawless": fin["winner_pokemon_left"] == facts["teamsize"][facts["winner"]]}
    return [t for t in TAGS if on[t]]


def game_stats(facts: dict, upset_rating_gap: float | None) -> dict:
    """games.jsonl ``final``, ``comeback``, ``lead_changes`` and ``tags`` for one game."""
    if facts["winner"] is None:
        raise ValueError("game_stats needs a game with a winner")
    return {"final": dict(facts["final"]), "comeback": dict(facts["comeback"]),
            "lead_changes": facts["lead_changes"], "tags": tags(facts, upset_rating_gap)}


def _new() -> dict:
    return {"games": 0, "wins": 0, "team": {"A": [0, 0], "B": [0, 0]}, "cost": [], "latency": [], "tokens": [],
            "calls": 0, "invalid": 0, "fallbacks": 0, "decisions": 0, "free": 0, "forced": 0, "probs": False,
            "p": [], "p_won": [], "p_lost": [], "top90": 0, "spread": [], "prob_calls": 0, "ties": 0,
            "conf": [], "conf_eq": 0, "repeat": defaultdict(list), "sw_free": 0, "sw": 0, "sw_menu": [],
            "tera": [], "moves": Counter(), "mons": Counter(), "absorbed": 0, "avoidable": Counter(),
            "caveat": 0, "runs": [], "wasted": 0, "wasted_games": 0, "wrong_p": [], "wrong": 0, "worst": None,
            "kos": 0, "fainted": 0, "flawless": 0, "comebacks": 0, "crits": 0, "misses": 0, "turns": [],
            "order": [], "won_turns": [], "level_bug": 0, "side_bug": 0, "vs": defaultdict(lambda: [0, 0])}


def _add(a: dict, g: dict, side: str, rows: list[dict], text: dict, game_tags: list[str], order: tuple) -> None:
    facts, gid = g["facts"], g["id"]
    fs, won, opp = facts["sides"][side], g["winner"] == side, g["players"][other(side)]
    a["games"] += 1
    a["wins"] += won
    a["team"][TEAM[side]][0] += 1
    a["team"][TEAM[side]][1] += won
    a["vs"][opp][0] += won
    a["vs"][opp][1] += 1
    a["order"].append((g["started_at"], order, gid, won))
    a["turns"].append(g["turns"])
    if won:
        a["won_turns"].append((g["turns"], gid))
    a["flawless"] += won and "flawless" in game_tags
    a["comebacks"] += won and "comeback" in game_tags
    for k in ("kos", "fainted", "crits", "misses"):
        a[k] += fs[k]
    a["absorbed"] += len(fs["immune_hits"])
    a["moves"].update(fs["moves"])
    a["mons"].update(fs["turns_on_field"])
    a["runs"] += [(run, gid, side) for run in fs["setup_runs"]]
    if tera := next((t for t in facts["tera"] if t["side"] == side), None):
        a["tera"].append((tera["turn"], tera["mon"]))
    wasted = 0
    for r in rows:
        a["decisions"] += 1
        a["forced"] += r["forced"]
        a["cost"].append(r["cost_usd"])
        a["invalid"] += r["invalid"]
        a["fallbacks"] += r["fallback"]
        if not r["forced"]:
            a["latency"].append(r["latency_ms"])
        probs, p = r["probabilities"], p_chosen(r)
        if is_call(r):
            a["calls"] += 1
            a["tokens"].append(r["tokens_in"])
            prompt = text[(side, r["seq"])]
            a["level_bug"] += level_bug(prompt)
            a["side_bug"] += side_condition_bug(prompt)
            a["repeat"][r["prompt_sha256"]].append((r["chosen"], tuple(probs) if probs else None))
            if probs is not None:
                a["probs"] = True
                a["prob_calls"] += 1
                a["ties"] += bool(r["tied_top"])
                if r["confidence"] is not None:
                    a["conf"].append(r["confidence"])
                    a["conf_eq"] += abs(r["confidence"] - p) <= 1e-9
        wasted += "boost_at_plus6" in r["flags"]
        if not F.is_free(r):
            continue
        a["free"] += 1
        kinds = [o["kind"] for o in r["options"]]
        if "switch" in kinds:
            a["sw_free"] += 1
            a["sw"] += _chosen(r)["kind"] == "switch"
            a["sw_menu"].append(kinds.count("switch") / len(kinds))
        if p is not None:
            total = math.fsum(probs)
            v = [max(x, 0.0) / total for x in probs]
            a["p"].append(p)
            (a["p_won"] if won else a["p_lost"]).append(p)
            a["top90"] += max(v) >= 0.9
            a["spread"].append(-math.fsum(x * math.log(x) for x in v if x > 0) / math.log(len(v)))
        if reason := _avoidable(r):
            a["avoidable"][reason] += 1
            a["caveat"] += (reason == "avoidable_immunity:ability_only"
                            and F.prompt_multiplier_ignored_ability(F.chosen_move(r)))
        wrong = next((f for f in r["flags"] if f in F.CLEARLY_WRONG), None)
        if wrong:
            a["wrong"] += 1
            if p is not None:
                a["wrong_p"].append(p)
                key = (-p, gid, side, r["seq"])
                if a["worst"] is None or key < a["worst"][0]:
                    a["worst"] = (key, {
                        "decision": decision_id(gid, side, r["seq"]), "game": gid, "side": side, "seq": r["seq"],
                        "turn": r["turn"], "label": _chosen(r)["label"], "p": round(p, R), "kind": wrong,
                        "why_visible": F.why_visible(wrong, F.chosen_move(r), text[(side, r["seq"])]),
                        "result": "won" if won else "lost"})
    a["wasted"] += wasted
    a["wasted_games"] += wasted > 0


def _streak(order: list[tuple], how: str) -> dict:
    order = sorted(order)
    best = cur = 0
    first = last = start = None
    end = -1
    for i, (_, _, gid, won) in enumerate(order):
        if not won:
            cur = 0
            continue
        cur += 1
        start = gid if cur == 1 else start
        if cur > best:
            best, first, last, end = cur, start, gid, i
    ended_by = order[end + 1][2] if best and end + 1 < len(order) else None
    return {"length": best, "first_game": first, "last_game": last, "ended_by": ended_by, "order": how}


def _fastest(won_turns: list[tuple]) -> dict | None:
    if not won_turns:
        return None
    turns = min(t for t, _ in won_turns)
    return {"turns": turns, "games": sorted(gid for t, gid in won_turns if t == turns)}


def _top(counter: Counter, n: int) -> list[tuple]:
    return sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))[:n]


def _moves(a: dict, field: Counter) -> dict:
    mc, tot, ftot = a["moves"], sum(a["moves"].values()), sum(field.values())
    floor = 20 if a["games"] > 50 else 4
    lifts = []
    for mv, n in mc.items():
        rest = field[mv] - n
        if n >= floor and rest > 0:
            lifts.append(((n / tot) / (rest / (ftot - tot)), mv, n, rest))
    lifts.sort(key=lambda x: (-x[0], x[1]))
    sig = None
    if lifts:
        lift, mv, n, rest = lifts[0]
        sig = {"move": mv, "uses": n, "share": round(n / tot, R), "rest_of_field_uses": rest,
               "rest_of_field_share": round(rest / (ftot - tot), R), "lift": round(lift, R)}
    return {"total": tot, "most_used": [{"move": m, "uses": n, "share": round(n / tot, R)} for m, n in _top(mc, 3)],
            "signature": sig,
            "signature_runners_up": [{"move": m, "uses": n, "lift": round(x, R)} for x, m, n, _ in lifts[1:4]]}


def _pokemon(a: dict, field: Counter) -> dict:
    tot, ftot = sum(a["mons"].values()), sum(field.values())
    return {"turns_on_field": tot, "most_used": [
        {"species": sp, "turns_on_field": n, "share": round(n / tot, R),
         "rest_of_field_share": round((field[sp] - n) / (ftot - tot), R) if ftot > tot else 0.0}
        for sp, n in _top(a["mons"], 3)]}


def _matchup(a: dict, ratings: Mapping[str, float] | None, best: bool) -> dict | None:
    if not a["vs"]:
        return None
    rating = (lambda o: ratings.get(o, 0.0)) if ratings else (lambda o: 0.0)
    sign = -1 if best else 1
    opp, (wins, games) = min(a["vs"].items(),
                             key=lambda kv: (sign * kv[1][0] / kv[1][1], sign * rating(kv[0]), kv[0]))
    return {"opponent": opp, "wins": wins, "games": games}


def _card(a: dict, field_moves: Counter, field_mons: Counter, ratings: Mapping[str, float] | None,
          how: str) -> dict:
    games, wins, probs = a["games"], a["wins"], a["probs"]
    cost = round(math.fsum(a["cost"]), 6)
    lat = sorted(a["latency"])
    groups = [v for v in a["repeat"].values() if len(v) > 1]
    longest = min(a["runs"], key=lambda x: (-x[0]["length"], x[0]["turns"][0], x[1]), default=None)
    teras = [t for t, _ in a["tera"]]
    return {
        "record": {"games": games, "wins": wins, "losses": games - wins, "win_rate": round(wins / games, R),
                   "by_team": {t: {"games": n, "wins": w} for t, (n, w) in a["team"].items()}},
        "economics": {"cost_usd_total": cost, "cost_per_game_usd": round(cost / games, 6),
                      "cost_per_win_usd": round(cost / wins, 6) if wins else None,
                      "latency_ms": {"median": statistics.median(lat), "p90": lat[math.ceil(0.9 * len(lat)) - 1]}
                      if lat else None,
                      "tokens_in_per_call_median": statistics.median(a["tokens"]) if a["tokens"] else None,
                      "model_calls": a["calls"], "invalid_outputs": a["invalid"], "fallbacks": a["fallbacks"]},
        "decisions": {"decisions": a["decisions"], "free_decisions": a["free"], "forced_decisions": a["forced"]},
        "conviction": {"mean_p_chosen": _mean(a["p"]), "mean_p_in_won_games": _mean(a["p_won"]),
                       "mean_p_in_lost_games": _mean(a["p_lost"]), "share_top_ge_0_9": _share(a["top90"], len(a["p"]))}
        if a["p"] else None,
        "spread_median": round(statistics.median(a["spread"]), R) if a["spread"] else None,
        "tie_at_top_rate": _share(a["ties"], a["prob_calls"]) if probs else None,
        "self_reported_confidence": {"mean": _mean(a["conf"]), "equals_p_chosen_share": _share(a["conf_eq"], len(a["conf"]))}
        if a["conf"] else None,
        "repeat_consistency": {
            "repeated_prompts": len(groups),
            "same_choice_share": _share(sum(len({c for c, _ in v}) == 1 for v in groups), len(groups)),
            "identical_probabilities_share": _share(sum(len({q for _, q in v}) == 1 for v in groups), len(groups))
            if probs else None} if a["calls"] else None,
        "switching": {"switch_rate": _share(a["sw"], a["sw_free"]) or 0.0,
                      "menu_switch_share": _mean(a["sw_menu"]) or 0.0,
                      "voluntary_switches": a["sw"], "free_decisions_with_switch": a["sw_free"]},
        "tera": {"games_with_tera": len(teras), "rate": round(len(teras) / games, R),
                 "median_turn": statistics.median(teras) if teras else None,
                 "most_terastallized": [{"species": sp, "count": n}
                                        for sp, n in _top(Counter(sp for _, sp in a["tera"]), 3)]},
        "moves": _moves(a, field_moves),
        "pokemon": _pokemon(a, field_mons),
        "immunities": {"absorbed": a["absorbed"], "absorbed_per_game": round(a["absorbed"] / games, R),
                       "avoidable": sum(a["avoidable"].values()),
                       "avoidable_per_100_free": round(100 * sum(a["avoidable"].values()) / a["free"], R) if a["free"] else 0.0,
                       "by_reason": {f.split(":")[1]: a["avoidable"][f] for f in F.AVOIDABLE},
                       "ability_only_prompt_caveat": a["caveat"]},
        "setup": {"loops_3plus": len(a["runs"]), "games_with_loop": len({gid for _, gid, _ in a["runs"]}),
                  "boosts_wasted_at_plus6": a["wasted"], "games_with_wasted_boost": a["wasted_games"],
                  "longest_loop": {"length": longest[0]["length"], "pokemon": longest[0]["pokemon"],
                                   "moves": longest[0]["moves"], "game": longest[1], "side": longest[2],
                                   "turns": longest[0]["turns"]} if longest else None},
        "blunders": {"clearly_wrong": a["wrong"], "mean_p_when_clearly_wrong": _mean(a["wrong_p"]),
                     "worst": a["worst"][1] if a["worst"] else None},
        "results": {"kos": a["kos"], "kos_per_game": round(a["kos"] / games, R),
                    "fainted_per_game": round(a["fainted"] / games, R), "flawless_wins": a["flawless"],
                    "comebacks": a["comebacks"], "longest_win_streak": _streak(a["order"], how),
                    "fastest_win": _fastest(a["won_turns"]),
                    "avg_turns": round(statistics.fmean(a["turns"]), R), "crits": a["crits"], "misses": a["misses"]},
        "quality": {"model_calls": a["calls"], "calls_with_level_bug": a["level_bug"],
                    "calls_with_side_condition_bug": a["side_bug"]},
        "matchups": {"best": _matchup(a, ratings, True), "worst": _matchup(a, ratings, False)},
    }


def schedule_key(game_id: str, schedule: Mapping[str, int]) -> tuple:
    """A game's place in the harness schedule: seed-major, then each pair in the order of the run
    manifest's player list, then half a before b (pokejev.tournament.schedule). Games that start in the
    same second ran in this order; () when a player is not in ``schedule``."""
    m = GAME_TAIL.search(game_id)
    p1, p2 = game_id[:m.start()].split("-vs-")
    if p1 not in schedule or p2 not in schedule:
        return ()
    i, j = sorted((schedule[p1], schedule[p2]))
    return int(m.group(1)), i, j, m.group(2)


def player_stats(games: Iterable[dict], ratings: Mapping[str, float] | None = None,
                 schedule: list[str] | None = None, field_facts: Iterable[dict] = ()) -> dict[str, dict]:
    """The players.json ``stats`` object for every player in ``games``, keyed by player id in id order.

    ``games`` is any iterable (a generator keeps memory to one game) of dicts with ``id``, ``players``
    ({"p1": id, "p2": id}), ``winner`` ("p1"/"p2"), ``turns``, ``started_at`` (ISO UTC), ``decisions``
    (the game's decision rows, flags set), ``prompts`` (its prompt entries) and ``facts`` (``protocol.parse``).
    Other keys are ignored. The field that signature moves and Pokemon shares compare against is every
    player in ``games``, so pass the tournament and the exhibition separately. ``ratings`` ({id: Elo})
    breaks matchup ties: the higher-rated opponent for best, the lower-rated one for worst, then id.
    ``schedule`` is the run manifest's player order (as ids): streaks follow ``started_at`` and, for
    games that started in the same second, the harness schedule (``schedule_key``), else the game id.

    Definitions beyond the module docstring: Team A is seat p1. Latency is over non-forced decisions
    (p90 by nearest rank); tokens over calls. Conviction and spread (median normalised entropy
    H(p)/ln(options)) are over free decisions with probabilities; ties, self-reported confidence (equal
    to p within 1e-9) and prompt-bug exposure are over calls. Repeat consistency groups a player's calls
    by byte-identical prompt (sha256) and reports groups of 2+ where every call chose the same option,
    and where every probability vector is identical. Switching is over free decisions with a switch on
    the menu; ``menu_switch_share`` is the mean share of switch options on those menus, i.e. what
    uniform play would give. Tera counts the games with a Terastallization and its turn. A signature
    move has the highest usage lift over the rest of the field among moves used at least 20 times (4
    when the player has 50 games or fewer) that some other player also used. Immunities, setup loops
    and blunders come from the decision flags and the protocol; a blunder is a free decision with a
    clearly-wrong flag, the worst being the highest p (then game id, side and seq); players without
    probabilities have none. Longest-loop ties go to the earlier start turn, then game id. Top-N lists
    (3 entries) order ties by name. Flawless wins and comebacks are wins with those game tags.

    ``field_facts`` (``protocol.parse`` results of other games) widen the field for signature moves and Pokemon
    shares without making cards for those games' players: a late entry is compared with the whole season."""
    rank = {p: i for i, p in enumerate(schedule or [])}
    how = ("game start time (started_at), then the harness schedule for games that started in the same second"
           if schedule else "game start time (started_at), then game id")
    acc: dict[str, dict] = {}
    for g in games:
        text = {(p["side"], p["seq"]): p["text"] for p in g["prompts"]}
        game_tags = tags(g["facts"], None)
        order = schedule_key(g["id"], rank)
        for side in SIDES:
            a = acc.setdefault(g["players"][side], _new())
            _add(a, g, side, [r for r in g["decisions"] if r["side"] == side], text, game_tags, order)
    field_moves, field_mons = Counter(), Counter()
    for a in acc.values():
        field_moves.update(a["moves"])
        field_mons.update(a["mons"])
    for facts in field_facts:
        for side in SIDES:
            field_moves.update(facts["sides"][side]["moves"])
            field_mons.update(facts["sides"][side]["turns_on_field"])
    return {pid: _card(acc[pid], field_moves, field_mons, ratings, how) for pid in sorted(acc)}
