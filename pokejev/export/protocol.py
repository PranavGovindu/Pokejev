"""Battle facts read from one game's public protocol (the first Season 1 analysis's spectator-log mining, ported).

The input is the replay file's ``protocol`` array: the spectator log split into lines with every ``|t:|``
line removed. ``|t:|`` lines are skipped if present, so no fact depends on wall-clock time. The spectator
view shows HP as a percentage ("37/100"); a Pokemon not yet revealed counts as full HP.
"""
from __future__ import annotations

import re
from collections import Counter

from poke_env.data import GenData

SIDES = ("p1", "p2")
HP = re.compile(r"(\d+)/(\d+)")
MOVES = GenData.from_gen(9).moves


def to_id(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def category(move: str) -> str | None:
    """Showdown's category (Physical, Special or Status) for a move name or id, from the gen 9 data."""
    entry = MOVES.get(to_id(move))
    return entry["category"] if entry else None


def other(side: str) -> str:
    return "p2" if side == "p1" else "p1"


def _hp(cond: str) -> float | None:
    cond = cond.strip()
    if cond == "0" or cond.startswith("0 "):
        return 0.0
    m = HP.match(cond)
    return 100.0 * int(m.group(1)) / int(m.group(2)) if m else None


def _ko_cause(dmg: tuple | None, turn: int, side: str, last_move: tuple | None) -> dict:
    """The first analysis's attribution: the fainted Pokemon's last damage line that turn names the opposing move that
    dealt it or its [from] cause. A faint with no damage line that turn falls back to the last move."""
    if dmg and dmg[1] == turn:
        src, lm = dmg[4], dmg[5]
        if src:
            return {"cause": src.replace("[from] ", "")}
        if lm and lm[0] != side:
            return {"pokemon": lm[1], "move": lm[2]}
        if lm:
            return {"cause": "self: " + lm[2]}
    if last_move and last_move[0] == side:
        return {"cause": "self: " + last_move[2]}
    if last_move:
        return {"pokemon": last_move[1], "move": last_move[2]}
    return {"cause": "unknown"}


def parse(protocol: list[str]) -> dict:
    """Facts about one battle, for the replay file, games.jsonl, decision flags and trainer cards.

    Returns a dict:
    - ``turns``: the last ``|turn|`` number; ``winner``: "p1", "p2" or None for a tie.
    - ``teamsize``: {side: n}, from ``|teamsize|``.
    - ``timeline``: rows [turn, p1_team_hp, p2_team_hp, p1_alive, p2_alive] at each ``|turn|`` plus a final
      row at ``|win|``. Team HP is the sum of the team's HP percentages over 100 x teamsize (0-1, 4 dp).
    - ``kos``: [{turn, side, pokemon, by}], ``by`` being {pokemon, move} for a KO by the opposing side's move
      or {cause} for the [from] source of the fatal damage ("item: Life Orb", "Stealth Rock", "psn", ...).
    - ``tera``: [{side, turn, mon, type}].
    - ``sides``: {side: {...}} with ``kos`` (opposing Pokemon that fainted), ``fainted``, ``switches``
      (voluntary: a ``|switch|`` before the turn's first ``|move|``, ``|cant|``, ``|faint|`` or ``|upkeep|``), ``crits`` and ``misses`` (credited to
      the side whose move preceded the line), ``moves`` ({move: uses}, ``|move|`` lines without [from]),
      ``turns_on_field`` ({species: turns active at a turn start}), ``immune_hits`` ([{turn, pokemon, move,
      target, via}]: its moves absorbed by ``|-immune|``, via "type" or the [from] ability),
      ``wasted_boosts`` ([{turn, pokemon, move, stats}]: a Status move whose own ``|-boost|`` lines all
      read 0), ``setup_runs`` (runs of 3+ consecutive self-boosting Status moves by one Pokemon in one stint:
      [{pokemon, moves, turns: [first, last], length, steps: [[turn, move], ...]}]) and
      ``switch_in_turns`` (sorted turns with a ``|switch|`` line for the side, leads and replacements
      included).
    - ``final``: {winner_pokemon_left, winner_team_hp, winner_last_active, winner_last_active_hp}.
    - ``comeback``: the eventual winner's largest deficit at a turn start: {max_team_hp_deficit (team-HP
      percentage points, 0-100, 2 dp), at_turn, max_pokemon_deficit, pokemon_deficit_turn}; turns are
      None when the winner was never behind. ``final`` and ``comeback`` are None without a winner.
    - ``lead_changes``: how often the side ahead on team HP changed across the turn-start rows.
    """
    names: dict[str, str] = {}
    teamsize = {"p1": 6, "p2": 6}
    mons: dict[str, dict[str, dict]] = {"p1": {}, "p2": {}}
    switches = {"p1": 0, "p2": 0}
    events: list[tuple] = []
    snaps: list[tuple] = []
    turn, winner, last_move, choosing = 0, None, None, False

    def mon(ident: str) -> tuple[str, str, dict | None]:
        side, nick = ident[:2], ident.split(": ", 1)[1]
        return side, nick, mons[side].get(nick)

    def species(ident: str) -> str:
        _, nick, m = mon(ident)
        return m["species"] if m else nick

    def snapshot(final: bool) -> None:
        hp, alive, active = {}, {}, {}
        for s in SIDES:
            seen = mons[s].values()
            unseen = max(0, teamsize[s] - len(mons[s]))
            hp[s] = sum(m["hp"] for m in seen) + 100.0 * unseen
            alive[s] = sum(1 for m in seen if m["hp"] > 0) + unseen
            active[s] = next(((m["species"], m["hp"]) for m in seen if m["active"]), (None, None))
        snaps.append((turn, hp, alive, active, final))

    for line in protocol:
        if not line.startswith("|"):
            continue
        parts = line.split("|")
        tag = parts[1] if len(parts) > 1 else ""
        if tag == "t:":
            continue
        if tag == "player" and len(parts) > 3 and parts[3]:
            names[parts[3]] = parts[2]
        elif tag == "teamsize":
            teamsize[parts[2]] = int(parts[3])
        elif tag in ("switch", "drag", "replace"):
            side, nick, m = mon(parts[2])
            for other_mon in mons[side].values():
                other_mon["active"] = False
            m = mons[side].setdefault(nick, {"species": None, "hp": 100.0})
            m["active"], m["species"] = True, parts[3].split(",")[0]
            if (hp := _hp(parts[4])) is not None:
                m["hp"] = hp
            if tag == "switch" and choosing:
                switches[side] += 1
            events.append(("switch", turn, side, m["species"], tag))
        elif tag == "detailschange":
            _, _, m = mon(parts[2])
            if m:
                m["species"] = parts[3].split(",")[0]
        elif tag in ("-damage", "-heal", "-sethp"):
            side, _, m = mon(parts[2])
            hp = _hp(parts[3])
            if m and hp is not None:
                m["hp"] = hp
                if tag == "-damage":
                    src = parts[4] if len(parts) > 4 and parts[4].startswith("[from]") else None
                    events.append(("damage", turn, side, m["species"], src, None if src else last_move))
        elif tag == "faint":
            choosing = False
            side, _, m = mon(parts[2])
            if m:
                m["hp"] = 0.0
                events.append(("faint", turn, side, m["species"], last_move))
        elif tag == "move":
            side = parts[2][:2]
            sp = species(parts[2])
            from_ = any(p.startswith("[from]") for p in parts[5:])
            last_move = (side, sp, parts[3])
            choosing = False
            events.append(("move", turn, side, sp, parts[3], from_))
        elif tag in ("cant", "upkeep"):
            choosing = False
        elif tag == "-immune":
            side = parts[2][:2]
            via = parts[3] if len(parts) > 3 and parts[3] else ""
            events.append(("immune", turn, side, species(parts[2]), via, last_move))
        elif tag == "-boost":
            side = parts[2][:2]
            amount = int(parts[4]) if len(parts) > 4 and parts[4].lstrip("-").isdigit() else None
            events.append(("boost", turn, side, species(parts[2]), parts[3], amount))
        elif tag == "-terastallize":
            side = parts[2][:2]
            events.append(("tera", turn, side, species(parts[2]), parts[3]))
        elif tag in ("-crit", "-miss"):
            events.append((tag[1:], turn, last_move))
        elif tag == "turn":
            turn, last_move, choosing = int(parts[2]), None, True
            snapshot(False)
        elif tag in ("win", "tie"):
            winner = names.get(parts[2]) if tag == "win" and len(parts) > 2 else None
            snapshot(True)

    sides = {s: {"kos": 0, "fainted": 0, "switches": switches[s], "crits": 0, "misses": 0, "moves": Counter(),
                 "turns_on_field": Counter(), "immune_hits": [], "wasted_boosts": [], "setup_runs": [],
                 "switch_in_turns": set()} for s in SIDES}
    for t, hp, alive, active, final in snaps:
        if not final:
            for s in SIDES:
                if active[s][0]:
                    sides[s]["turns_on_field"][active[s][0]] += 1
    runs: dict[str, list] = {"p1": [], "p2": []}

    def close(s: str) -> None:
        if len(runs[s]) >= 3:
            steps = runs[s]
            sides[s]["setup_runs"].append({
                "pokemon": steps[0][1], "moves": sorted({x[2] for x in steps}),
                "turns": [steps[0][0], steps[-1][0]], "length": len(steps),
                "steps": [[x[0], x[2]] for x in steps]})
        runs[s] = []

    kos, tera, last_dmg = [], [], {}
    for i, e in enumerate(events):
        kind, t = e[0], e[1]
        if kind == "move":
            _, _, s, sp, mv, from_ = e
            if from_:
                continue
            sides[s]["moves"][mv] += 1
            boosts = []
            for f in events[i + 1:]:
                if f[0] == "move" or f[1] != t:
                    break
                if f[0] == "boost" and f[2] == s and f[3] == sp:
                    boosts.append((f[4], f[5]))
            if boosts and category(mv) == "Status":
                runs[s].append((t, sp, mv))
                if all(b == 0 for _, b in boosts):
                    sides[s]["wasted_boosts"].append({"turn": t, "pokemon": sp, "move": mv,
                                                      "stats": [k for k, _ in boosts]})
            else:
                close(s)
        elif kind == "switch":
            close(e[2])
            if e[4] == "switch":
                sides[e[2]]["switch_in_turns"].add(t)
        elif kind == "damage":
            last_dmg[(e[2], e[3])] = e
        elif kind == "faint":
            s, sp = e[2], e[3]
            sides[other(s)]["kos"] += 1
            sides[s]["fainted"] += 1
            close(s)
            kos.append({"turn": t, "side": s, "pokemon": sp, "by": _ko_cause(last_dmg.get((s, sp)), t, s, e[4])})
        elif kind == "immune":
            lm = e[5]
            if lm and lm[0] != e[2]:
                sides[lm[0]]["immune_hits"].append({"turn": t, "pokemon": lm[1], "move": lm[2], "target": e[3],
                                                    "via": e[4] or "type"})
        elif kind == "tera":
            tera.append({"side": e[2], "turn": t, "mon": e[3], "type": e[4]})
        elif kind in ("crit", "miss") and e[2]:
            sides[e[2][0]][{"crit": "crits", "miss": "misses"}[kind]] += 1
    for s in SIDES:
        close(s)
        sides[s]["moves"] = dict(sides[s]["moves"])
        sides[s]["turns_on_field"] = dict(sides[s]["turns_on_field"])
        sides[s]["switch_in_turns"] = sorted(sides[s]["switch_in_turns"])

    timeline = [[t, round(hp["p1"] / (100 * teamsize["p1"]), 4), round(hp["p2"] / (100 * teamsize["p2"]), 4),
                 alive["p1"], alive["p2"]] for t, hp, alive, _, _ in snaps]
    lead_changes, prev = 0, 0
    for t, hp, _, _, final in snaps:
        if final:
            continue
        a, b = hp["p1"] / teamsize["p1"], hp["p2"] / teamsize["p2"]
        sign = (a > b) - (a < b)
        if sign and prev and sign != prev:
            lead_changes += 1
        prev = sign or prev
    final = comeback = None
    if winner and snaps:
        w, lo = winner, other(winner)
        deficit, at, pdeficit, pat = 0.0, None, 0, None
        for t, hp, alive, _, is_final in snaps:
            if is_final:
                continue
            d = hp[lo] / teamsize[lo] - hp[w] / teamsize[w]
            if d > deficit:
                deficit, at = d, t
            if alive[lo] - alive[w] > pdeficit:
                pdeficit, pat = alive[lo] - alive[w], t
        _, hp, alive, active, _ = snaps[-1]
        final = {"winner_pokemon_left": alive[w], "winner_team_hp": round(hp[w] / (100 * teamsize[w]), 4),
                 "winner_last_active": active[w][0],
                 "winner_last_active_hp": None if active[w][1] is None else int(round(active[w][1]))}
        comeback = {"max_team_hp_deficit": round(deficit, 2), "at_turn": at, "max_pokemon_deficit": pdeficit,
                    "pokemon_deficit_turn": pat}
    return {"turns": turn, "winner": winner, "teamsize": teamsize, "timeline": timeline, "kos": kos, "tera": tera,
            "sides": sides, "final": final, "comeback": comeback, "lead_changes": lead_changes}
