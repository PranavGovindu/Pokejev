"""Per-player text state and legal-action enumeration.

The authoritative source for the player's own team and legal actions is the
simulator's |request| JSON. Opponent and field information comes from a poke-env
Battle object fed only with that player's protocol stream.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from poke_env.battle import Battle, Move

STATUS_NAMES = {"brn": "burned", "par": "paralyzed", "slp": "asleep", "frz": "frozen", "psn": "poisoned", "tox": "badly poisoned", "fnt": "fainted"}
BOOST_ORDER = ["atk", "def", "spa", "spd", "spe", "accuracy", "evasion"]


@dataclass
class Action:
    id: int
    choice: str
    label: str
    kind: str
    target: str


def _move_info(move_id: str) -> Move | None:
    try:
        return Move(move_id, gen=9)
    except Exception:
        return None


def _fmt_move(move_id: str, name: str | None = None, pp: str = "") -> str:
    m = _move_info(move_id)
    name = name or (m.entry.get("name") if m is not None else None) or move_id
    if m is None:
        return name + pp
    acc = "-" if m.accuracy is True else f"{int(round(m.accuracy * 100))}%"
    bp = m.base_power or "-"
    return f"{name} ({m.type.name.title()}, {m.category.name.title()}, BP {bp}, acc {acc}{pp})"


def _boosts(boosts: dict) -> str:
    parts = [f"{k} {v:+d}" for k in BOOST_ORDER if (v := boosts.get(k, 0))]
    return ", ".join(parts)


def _condition(cond: str) -> tuple[str, str]:
    hp, _, status = cond.partition(" ")
    if hp == "0" or status == "fnt":
        return "fainted", ""
    cur, _, mx = hp.partition("/")
    pct = f"{cur}/{mx} HP ({round(100 * int(cur) / int(mx))}%)" if mx else hp
    return pct, STATUS_NAMES.get(status, status)


def legal_actions(request: dict) -> list[Action]:
    """Numbered legal actions for a singles request (moves, Tera moves, switches)."""
    side = request["side"]["pokemon"]
    actions: list[Action] = []
    force_switch = any(request.get("forceSwitch") or [])
    active = (request.get("active") or [None])[0]
    if not force_switch and active:
        can_tera = bool(active.get("canTerastallize"))
        tera_type = active.get("canTerastallize")
        moves = active.get("moves", [])
        for i, mv in enumerate(moves, 1):
            if mv.get("disabled"):
                continue
            label = _fmt_move(mv["id"], mv["move"], f", PP {mv['pp']}/{mv['maxpp']}" if "pp" in mv else "")
            actions.append(Action(0, f"move {i}", f"Use {label}", "move", mv["id"]))
        if can_tera:
            for i, mv in enumerate(moves, 1):
                if mv.get("disabled"):
                    continue
                actions.append(Action(0, f"move {i} terastallize", f"Terastallize into {tera_type} type, then use {mv['move']}", "tera", mv["id"]))
    if force_switch and any(mon.get("reviving") for mon in side):
        for i, mon in enumerate(side, 1):
            if mon["condition"].endswith("fnt") or mon["condition"].startswith("0"):
                name = mon["details"].split(",")[0]
                actions.append(Action(0, f"switch {i}", f"Revive {name} with Revival Blessing (back at half HP)", "revive", name))
        for n, a in enumerate(actions, 1):
            a.id = n
        return actions
    trapped = bool(active and active.get("trapped")) and not force_switch
    if not trapped and (force_switch or active):
        for i, mon in enumerate(side, 1):
            if mon.get("active") or mon["condition"].endswith("fnt") or mon["condition"].startswith("0"):
                continue
            hp, status = _condition(mon["condition"])
            name = mon["details"].split(",")[0]
            extra = f", {status}" if status else ""
            actions.append(Action(0, f"switch {i}", f"Switch to {name} ({hp}{extra})", "switch", name))
    for n, a in enumerate(actions, 1):
        a.id = n
    return actions


def _own_team(request: dict, battle: Battle, open_book: bool) -> list[str]:
    lines = []
    opp = battle.opponent_active_pokemon
    for mon in request["side"]["pokemon"]:
        details = mon["details"].split(", ")
        name = details[0]
        level = next((d for d in details[1:] if re.fullmatch(r"L\d+", d)), "L100")
        hp, status = _condition(mon["condition"])
        tag = "ACTIVE" if mon.get("active") else "bench"
        st = mon.get("stats", {})
        tera = mon.get("teraType", "?")
        tera_used = mon.get("terastallized")
        lines.append(
            f"- [{tag}] {name} {level} | {hp}{' | ' + status if status else ''} | "
            f"item {mon.get('item') or 'none'} | ability {mon.get('ability') or mon.get('baseAbility')} | "
            f"Tera {tera}{' (terastallized)' if tera_used else ''}"
        )
        lines.append(f"    stats atk {st.get('atk')} def {st.get('def')} spa {st.get('spa')} spd {st.get('spd')} spe {st.get('spe')}")
        if mon.get("active") and battle.active_pokemon is not None:
            ap = battle.active_pokemon
            types = "/".join(t.name.title() for t in ap.types if t is not None)
            extras = [f"types {types}"]
            if b := _boosts(ap.boosts):
                extras.append(f"boosts {b}")
            if ap.effects:
                extras.append("volatiles " + ", ".join(e.name.lower() for e in ap.effects))
            lines.append("    " + " | ".join(extras))
        moves = []
        for mid in mon.get("moves", []):
            desc = _fmt_move(mid)
            if open_book and opp is not None:
                m = _move_info(mid)
                if m is not None and m.base_power:
                    desc += f" x{opp.damage_multiplier(m):g} vs {opp.species}"
            moves.append(desc)
        lines.append("    moves: " + "; ".join(moves))
    return lines


def _opp_team(battle: Battle, open_book: bool) -> list[str]:
    lines = []
    me = battle.active_pokemon
    for mon in battle.opponent_team.values():
        tag = "ACTIVE" if mon.active else "bench"
        hp = "fainted" if mon.fainted else f"{round(mon.current_hp_fraction * 100)}% HP"
        types = "/".join(t.name.title() for t in mon.types if t is not None)
        parts = [f"- [{tag}] {mon.species} L{mon.level} ({types}) | {hp}"]
        if mon.status and not mon.fainted:
            parts.append(STATUS_NAMES.get(mon.status.name.lower(), mon.status.name.lower()))
        if mon.item and mon.item != "unknown_item":
            parts.append(f"item {mon.item}")
        if mon.ability:
            parts.append(f"ability {mon.ability}")
        if mon.is_terastallized:
            parts.append(f"TERASTALLIZED ({mon.tera_type.name.title() if mon.tera_type else '?'})")
        if mon.active and (b := _boosts(mon.boosts)):
            parts.append(f"boosts {b}")
        if mon.active and mon.effects:
            parts.append("volatiles " + ", ".join(e.name.lower() for e in mon.effects))
        lines.append(" | ".join(parts))
        if mon.moves:
            descs = []
            for mid in mon.moves:
                d = _fmt_move(mid)
                if open_book and me is not None:
                    m = _move_info(mid)
                    if m is not None and m.base_power:
                        d += f" x{me.damage_multiplier(m):g} vs your {me.species}"
                descs.append(d)
            lines.append("    revealed moves: " + "; ".join(descs))
    unseen = 6 - len(battle.opponent_team)
    if unseen > 0:
        lines.append(f"- {unseen} opponent Pokemon not yet seen")
    return lines


def _field(battle: Battle) -> list[str]:
    def conds(d):
        return ", ".join(f"{k.name.lower()}{'x' + str(v) if v > 1 else ''}" for k, v in d.items()) or "none"

    weather = ", ".join(w.name.lower() for w in battle.weather) or "none"
    fields = ", ".join(f.name.lower() for f in battle.fields) or "none"
    tera_note = "you have already used Tera" if battle.used_tera else "your Tera is still available"
    opp_tera = "opponent has used Tera" if battle.opponent_used_tera else "opponent has not used Tera"
    return [
        f"Turn {battle.turn}. Weather: {weather}. Field: {fields}.",
        f"Your side: {conds(battle.side_conditions)}. Opponent side: {conds(battle.opponent_side_conditions)}.",
        f"{tera_note}; {opp_tera}.",
    ]


def render_state(battle: Battle, request: dict, recent_log: list[str], actions: list[Action], open_book: bool = True) -> str:
    sections = ["## Field", *_field(battle)]
    if any(request.get("forceSwitch") or []):
        sections.append("Your active Pokemon fainted or must switch out: choose a replacement.")
    sections += ["", "## Your team", *_own_team(request, battle, open_book)]
    sections += ["", "## Opponent (revealed information only)", *_opp_team(battle, open_book)]
    sections += ["", "## Recent turns", *(recent_log or ["(battle just started)"])]
    sections += ["", "## Legal actions", *(f"{a.id}. {a.label}" for a in actions)]
    return "\n".join(sections)
