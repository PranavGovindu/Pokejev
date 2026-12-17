"""Decision flags (``flags`` in results/season-1/schema/decision.schema.json), computed by the rules of the
first Season 1 analysis from each decision's prompt and the game's facts.

A flag marks a decision whose move the protocol shows was played that turn (same side, turn and move):
- ``avoidable_immunity:<reason>``: a free decision (a move request with 2+ legal options) whose move was
  absorbed by ``|-immune|`` while the opponent stayed in (no ``|switch|`` by it that turn), and the prompt
  made the immunity visible. Reasons, checked in this order: ``type_x0`` (a damaging move the prompt marked
  x0), ``ability_only`` (a revealed immunity ability on the opposing active: Levitate and the like,
  Soundproof, Bulletproof, Purifying Salt), ``type_rule`` (a status move into a type shown in the prompt
  that is immune to it: powder into Grass, Toxic into Poison/Steel, Thunder Wave into Electric/Ground,
  Will-O-Wisp into Fire, Leech Seed into Grass) and ``prankster_dark`` (a Prankster status move into a
  Dark type).
- ``boost_at_plus6``: a free decision whose Status move raised nothing because every stat it boosts was
  already at +6, as the prompt's own boosts line showed.
- ``setup_loop``: the move was one step of a run of 3+ consecutive self-boosting Status moves by one
  Pokemon (protocol ``setup_runs``).

"Clearly wrong" means the prompt stated the cause outright: ``CLEARLY_WRONG``. Ability-only
cases are not, because the prompt's own "xN vs" multiplier is type-only and can contradict the ability.

A "Terastallize, then use X" choice is judged like "Use X": Terastallizing changes the user's types, not
the move's, and the prompt describes X the same way. The exception is ``TERA_TYPED`` (Tera Blast, Tera
Starstorm, Revelation Dance) used while Terastallizing or Terastallized: the move takes the user's Tera type,
so the prompt's own type and multiplier no longer describe it. Its immunity is then judged by the Gen 9 type
chart, the Tera type against the opposing types the prompt showed (``type_rule``), or by a revealed ability
(``ability_only``); a Stellar Tera type meets no immunity. (The first analysis flagged no Tera choice: its label pattern
expected "(" after the move name, and Tera labels have none.)
"""
from __future__ import annotations

import re
from functools import lru_cache

from .protocol import MOVES, to_id

FLAGS = ("avoidable_immunity:type_x0", "avoidable_immunity:type_rule", "avoidable_immunity:prankster_dark",
         "avoidable_immunity:ability_only", "boost_at_plus6", "setup_loop")
AVOIDABLE = FLAGS[:4]
CLEARLY_WRONG = frozenset(FLAGS[:3] + ("boost_at_plus6",))
TERA_TYPED = frozenset({"terablast", "terastarstorm", "revelationdance"})

MOVE_DESC = re.compile(r"\s*(.+?) \(([A-Za-z?]+), (Physical|Special|Status), BP ([^,]+), acc ([^)]+)\)"
                       r"(?: x([\d.]+) vs (\S+))?\s*$")
OPP_ACTIVE = re.compile(r"^- \[ACTIVE\] (\S+) L\d+ \(([^)]*)\)(.*)$", re.M)
ABILITY = re.compile(r"\| ability (\S+)")
OWN_TERA = re.compile(r"\| Tera (\w+)( \(terastallized\))?")
LABEL_TERA = re.compile(r"^Terastallize into (\w+) type")
BOOSTS = re.compile(r"boosts ([^|]+)")
BOOST_ITEM = re.compile(r"([a-z]+) ([+-]\d+)")

ABILITY_TYPE = {"levitate": "Ground", "eartheater": "Ground", "flashfire": "Fire", "wellbakedbody": "Fire",
                "voltabsorb": "Electric", "lightningrod": "Electric", "motordrive": "Electric",
                "waterabsorb": "Water", "stormdrain": "Water", "dryskin": "Water", "sapsipper": "Grass"}
FOE_STATUS = {to_id(m) for m in (
    "Thunder Wave", "Encore", "Taunt", "Toxic", "Will-O-Wisp", "Spore", "Sleep Powder", "Stun Spore", "Yawn",
    "Leech Seed", "Confuse Ray", "Torment", "Disable", "Glare", "Hypnosis", "Sing", "Poison Powder", "Roar",
    "Whirlwind", "Parting Shot", "Memento", "Trick", "Switcheroo", "Nuzzle", "Lovely Kiss", "Dark Void", "Spite")}


@lru_cache(maxsize=1)
def type_chart() -> dict[str, dict[str, float]]:
    """Gen 9 type effectiveness, ``chart[DEFENDER][ATTACKER]``, from poke-env's data."""
    from poke_env.data import GenData
    return GenData.from_gen(9).type_chart


def _flag(move: str, name: str) -> bool:
    return bool(MOVES.get(move, {}).get("flags", {}).get(name))


def _section(text: str, start: str, end: str) -> str:
    return text.split(start, 1)[1].split(end, 1)[0] if start in text else ""


def read_prompt(text: str) -> dict:
    """What a prompt showed about the two active Pokemon. ``own``: ability, boosts ({stat: n}),
    ``boosts_text`` ("boosts spa +6, spd +6") and moves ({move id: (type, category, multiplier or None,
    text)}); ``opponent``: species id, types, ability and the exact ``line``, or None."""
    own = {"ability": None, "tera": None, "terastallized": False, "boosts": {}, "boosts_text": None, "moves": {}}
    lines = _section(text, "## Your team", "## Opponent").split("\n")
    for i, line in enumerate(lines):
        if not line.startswith("- [ACTIVE]"):
            continue
        if m := ABILITY.search(line):
            own["ability"] = m.group(1)
        if m := OWN_TERA.search(line):
            own["tera"], own["terastallized"] = m.group(1), bool(m.group(2))
        block = [line]
        for nxt in lines[i + 1:i + 5]:
            if nxt.startswith("- ["):
                break
            block.append(nxt.strip())
        if m := BOOSTS.search(" | ".join(block)):
            own["boosts"] = {k: int(v) for k, v in BOOST_ITEM.findall(m.group(1))}
            own["boosts_text"] = m.group(0).strip()
        for nxt in block[1:]:
            if nxt.startswith("moves:"):
                for part in nxt[len("moves:"):].split(";"):
                    if m := MOVE_DESC.match(part):
                        own["moves"][to_id(m.group(1))] = (m.group(2), m.group(3),
                                                           float(m.group(6)) if m.group(6) else None, part.strip())
                break
        break
    opp = None
    if m := OPP_ACTIVE.search(_section(text, "## Opponent", "## Recent")):
        ab = ABILITY.search(m.group(3))
        opp = {"species": m.group(1), "types": m.group(2).split("/"), "ability": ab.group(1) if ab else None,
               "line": m.group(0)}
    return {"own": own, "opponent": opp}


def why_visible(flag: str, move: str, prompt: str) -> str:
    """The exact prompt text behind a flag: the move's "x0 vs" description, the "boosts ... +6" text, or
    the opposing active's line (its types or revealed ability)."""
    seen = read_prompt(prompt)
    if flag == "avoidable_immunity:type_x0":
        return seen["own"]["moves"][move][3]
    if flag == "boost_at_plus6":
        return seen["own"]["boosts_text"]
    return seen["opponent"]["line"]


def immunity_reason(move: str, seen: dict) -> str | None:
    """Which flag, if any, says the prompt made this move's immunity visible (the first analysis's rule)."""
    opp, own = seen["opponent"], seen["own"]
    if not opp:
        return None
    entry = MOVES.get(move, {})
    mtype, cat, mult, _ = seen["own"]["moves"].get(move) or (entry.get("type"), entry.get("category"), None, None)
    types, ab = set(opp["types"]), opp["ability"]
    if cat in ("Physical", "Special"):
        if mult == 0.0:
            return "avoidable_immunity:type_x0"
        if (ABILITY_TYPE.get(ab) == mtype or (ab == "soundproof" and _flag(move, "sound"))
                or (ab == "bulletproof" and _flag(move, "bullet"))):
            return "avoidable_immunity:ability_only"
        return None
    if cat != "Status":
        return None
    if ((_flag(move, "powder") and "Grass" in types) or (move == "toxic" and types & {"Poison", "Steel"})
            or (move == "poisonpowder" and types & {"Poison", "Steel"})
            or (move == "thunderwave" and types & {"Electric", "Ground"})
            or (move == "willowisp" and "Fire" in types) or (move == "leechseed" and "Grass" in types)):
        return "avoidable_immunity:type_rule"
    if own["ability"] == "prankster" and "Dark" in types and move in FOE_STATUS:
        return "avoidable_immunity:prankster_dark"
    if (ab == "purifyingsalt" and move in FOE_STATUS) or (ab == "soundproof" and _flag(move, "sound")):
        return "avoidable_immunity:ability_only"
    return None


def tera_typed_reason(tera_type: str | None, seen: dict) -> str | None:
    """Which flag, if any, makes a Tera-typed move's immunity visible once the move has the user's Tera type:
    the type chart against the opposing types the prompt showed, else a revealed immunity ability."""
    opp = seen["opponent"]
    if not opp or not tera_type or tera_type == "Stellar":
        return None
    chart = type_chart()
    if any(chart.get(t.upper(), {}).get(tera_type.upper()) == 0 for t in opp["types"]):
        return "avoidable_immunity:type_rule"
    if ABILITY_TYPE.get(opp["ability"]) == tera_type:
        return "avoidable_immunity:ability_only"
    return None


def prompt_multiplier_ignored_ability(move: str) -> bool:
    """An ability-only case where the prompt printed a type-only "xN vs" multiplier for the move, i.e. a
    damaging move (the first analysis's avoidable_where_prompt_multiplier_ignored_ability)."""
    return MOVES.get(move, {}).get("category") in ("Physical", "Special")


def is_free(row: dict) -> bool:
    """A free decision, as the first analysis defined it: a move request (not a forced switch or revive) with 2+
    legal options."""
    return row["request"] == "move" and len(row["options"]) >= 2


def chosen_move(row: dict) -> str | None:
    opt = next(o for o in row["options"] if o["id"] == row["chosen"])
    return opt["move"] if opt["kind"] in ("move", "tera") else None


def annotate(rows: list[dict], prompts: list[dict], facts: dict) -> None:
    """Set each decision row's ``flags`` in place, in FLAGS order. ``prompts`` are the game's prompt entries
    (matched to rows by side and seq) and ``facts`` its ``protocol.parse`` result."""
    text = {(p["side"], p["seq"]): p["text"] for p in prompts}
    sides = facts["sides"]
    immune = {s: {(h["turn"], to_id(h["move"])) for h in sides[s]["immune_hits"]} for s in sides}
    wasted = {s: {(w["turn"], to_id(w["move"])): w["stats"] for w in sides[s]["wasted_boosts"]} for s in sides}
    loops = {s: {(t, to_id(mv)) for run in sides[s]["setup_runs"] for t, mv in run["steps"]} for s in sides}
    switched = {s: set(sides[s]["switch_in_turns"]) for s in sides}
    for row in rows:
        side, move = row["side"], chosen_move(row)
        flags = set()
        if move:
            key = (row["turn"], move)
            free = is_free(row)
            seen = read_prompt(text[(side, row["seq"])]) if free and (key in immune[side] or key in wasted[side]) else None
            opponent = "p2" if side == "p1" else "p1"
            if seen and key in immune[side] and row["turn"] not in switched[opponent]:
                opt = next(o for o in row["options"] if o["id"] == row["chosen"])
                tera = LABEL_TERA.match(opt["label"]) if opt["kind"] == "tera" else None
                if move in TERA_TYPED and (tera or seen["own"]["terastallized"]):
                    reason = tera_typed_reason(tera.group(1) if tera else seen["own"]["tera"], seen)
                else:
                    reason = immunity_reason(move, seen)
                if reason:
                    flags.add(reason)
            if seen and key in wasted[side] and all(seen["own"]["boosts"].get(s) == 6 for s in wasted[side][key]):
                flags.add("boost_at_plus6")
            if key in loops[side]:
                flags.add("setup_loop")
        row["flags"] = [f for f in FLAGS if f in flags]
