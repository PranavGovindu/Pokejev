"""OurBot: a scripted Gen 9 Random Battle player built on damage estimates.

Plain heuristics over the player's own view (a poke-env Battle): a deterministic damage estimate,
speed and priority comparison, and Showdown's public gen9 random-battle set data
(data/random-battles/gen9/sets.json) to guess the opponent's unrevealed moves and abilities.
No search, rollouts, ML or model calls. Type chart, move and Pokedex data come from poke-env
(Haris Sahovic, MIT); the to-do list was poke-env SimpleHeuristicsPlayer's blind spots: priority,
KO ranges, recovery, status, Tera defence and the opponent's likely coverage."""
from __future__ import annotations

import json
import time
from functools import lru_cache
from pathlib import Path

from poke_env.battle import Move, MoveCategory, PokemonType, SideCondition, Status, Target, Weather
from poke_env.battle.field import Field
from poke_env.data import GenData

from .agents import Agent, Decision, to_id

SETS_PATH = Path(__file__).resolve().parent.parent / "vendor" / "pokemon-showdown" / "data" / "random-battles" / "gen9" / "sets.json"
SETS = json.loads(SETS_PATH.read_text()) if SETS_PATH.exists() else {}
CHART = GenData.from_gen(9).type_chart
IMMUNE = {"levitate": "GROUND", "eartheater": "GROUND", "flashfire": "FIRE", "wellbakedbody": "FIRE",
          "waterabsorb": "WATER", "stormdrain": "WATER", "dryskin": "WATER", "voltabsorb": "ELECTRIC",
          "lightningrod": "ELECTRIC", "motordrive": "ELECTRIC", "sapsipper": "GRASS"}
ATTACK_UP = {"hugepower": 2.0, "purepower": 2.0}
SETUP_STATS = ("atk", "spa", "spe")
ROLL = 0.925


def ability_mod(ability: str, mv: Move) -> float:
    if ability == "technician" and mv.base_power <= 60:
        return 1.5
    if ability == "toughclaws" and "contact" in mv.flags:
        return 1.3
    if ability == "ironfist" and "punch" in mv.flags:
        return 1.2
    if ability == "strongjaw" and "bite" in mv.flags:
        return 1.5
    if ability == "sharpness" and "slicing" in mv.flags:
        return 1.5
    if ability == "sheerforce" and mv.secondary:
        return 1.3
    if ability == "megalauncher" and "pulse" in mv.flags:
        return 1.5
    if ability == "punkrock" and "sound" in mv.flags:
        return 1.3
    return 1.0


def likely_ability(mon, own: bool) -> str:
    if mon.ability or own:
        return mon.ability or ""
    abilities = {to_id(a) for s in opp_sets(mon) for a in s.get("abilities", [])}
    return abilities.pop() if len(abilities) == 1 else ""


@lru_cache(maxsize=None)
def move(mid: str) -> Move:
    return Move(mid, gen=9)


def boost(n: int) -> float:
    return (2 + n) / 2 if n >= 0 else 2 / (2 - n)


def stat(mon, key: str, own: bool) -> float:
    if own and mon.stats and mon.stats.get(key):
        return mon.stats[key]
    b, lvl = mon.base_stats[key], mon.level or 80
    if key == "hp":
        return (2 * b + 52) * lvl // 100 + lvl + 10
    return (2 * b + 52) * lvl // 100 + 5


def max_hp(mon, own: bool) -> float:
    return mon.max_hp if own and mon.max_hp else stat(mon, "hp", False)


def speed(mon, own: bool) -> float:
    s = stat(mon, "spe", own) * boost(mon.boosts.get("spe", 0))
    if mon.status == Status.PAR:
        s *= 0.5
    if mon.item == "choicescarf":
        s *= 1.5
    return s


def eff(mtype: PokemonType, types) -> float:
    types = [t for t in types if t is not None]
    return mtype.damage_multiplier(types[0], types[1] if len(types) > 1 else None, type_chart=CHART)


def opp_sets(mon) -> list[dict]:
    entry = SETS.get(to_id(mon.species)) or SETS.get(to_id(mon.base_species)) or {}
    sets = entry.get("sets", [])
    known = set(mon.moves)
    fit = [s for s in sets if known <= {to_id(m) for m in s["movepool"]}]
    return fit or sets


def opp_moves(mon) -> list[Move]:
    ids = set(mon.moves)
    for s in opp_sets(mon):
        ids |= {to_id(m) for m in s["movepool"]}
    out = []
    for mid in ids:
        try:
            out.append(move(mid))
        except Exception:
            pass
    return out


def immune_by_ability(mon, mtype: PokemonType, own: bool) -> bool:
    if mon.ability:
        return IMMUNE.get(mon.ability) == mtype.name
    if own:
        return False
    abilities = {to_id(a) for s in opp_sets(mon) for a in s.get("abilities", [])} or set(mon.possible_abilities or [])
    return bool(abilities) and all(IMMUNE.get(a) == mtype.name for a in abilities)


def damage(att, dfn, mv: Move, att_own: bool, battle, att_tera: PokemonType | None = None, def_types=None) -> float:
    """Expected damage as a fraction of the defender's max HP (average roll, no crits)."""
    if mv.category == MoveCategory.STATUS:
        return 0.0
    dfn_own = not att_own
    if mv.damage == "level":
        return (att.level or 80) / max_hp(dfn, dfn_own) * (0 if eff(mv.type, def_types or dfn.types) == 0 else 1)
    bp = mv.base_power
    if not bp:
        return 0.0
    mtype = att_tera if (att_tera and mv.id == "terablast") else mv.type
    phys = mv.category == MoveCategory.PHYSICAL
    a_key = "def" if mv.id == "bodypress" else ("atk" if phys else "spa")
    d_key = "def" if (phys or mv.id in ("psyshock", "psystrike", "secretsword")) else "spd"
    ab = likely_ability(att, att_own)
    a = stat(att, a_key, att_own) * boost(att.boosts.get(a_key, 0)) * ATTACK_UP.get(ab, 1.0)
    d = stat(dfn, d_key, dfn_own) * boost(dfn.boosts.get(d_key, 0))
    base = ((2 * (att.level or 80) / 5 + 2) * bp * a / d) / 50 + 2
    orig = [t for t in (att.base_types if hasattr(att, "base_types") else att.types) if t is not None]
    stab = 1.5 if mtype in orig or (att.is_terastallized and mtype in att.types) else 1.0
    if att_tera and mtype == att_tera:
        stab = 2.0 if att_tera in orig else 1.5
    e = eff(mtype, def_types or dfn.types)
    if e == 0 or immune_by_ability(dfn, mtype, dfn_own):
        return 0.0
    if ab == "adaptability" and stab > 1:
        stab += 0.5
    mods = stab * e * ROLL * mv.expected_hits * ability_mod(ab, mv)
    if phys and att.status == Status.BRN and att.ability != "guts":
        mods *= 0.5
    mods *= {"choiceband": 1.5 if phys else 1, "choicespecs": 1 if phys else 1.5, "lifeorb": 1.3}.get(att.item or "", 1)
    w = battle.weather
    if Weather.SUNNYDAY in w or Weather.DESOLATELAND in w:
        mods *= {"FIRE": 1.5, "WATER": 0.5}.get(mtype.name, 1)
    if Weather.RAINDANCE in w or Weather.PRIMORDIALSEA in w:
        mods *= {"WATER": 1.5, "FIRE": 0.5}.get(mtype.name, 1)
    return base * mods / max_hp(dfn, dfn_own)


def tera_type(battle, mon) -> PokemonType | None:
    for p in (battle.last_request or {}).get("side", {}).get("pokemon", []):
        if p.get("active") and p.get("teraType"):
            return PokemonType.from_name(p["teraType"])
    return None


def hazard_cost(battle, mon) -> float:
    sc = battle.side_conditions
    cost = 0.0
    if SideCondition.STEALTH_ROCK in sc:
        cost += eff(PokemonType.ROCK, mon.types) / 8
    grounded = PokemonType.FLYING not in mon.types and mon.ability != "levitate"
    if SideCondition.SPIKES in sc and grounded:
        cost += {1: 1 / 8, 2: 1 / 6, 3: 1 / 4}.get(sc[SideCondition.SPIKES], 1 / 4)
    return 0.0 if mon.item == "heavydutyboots" else cost


class OurBot(Agent):
    kind = "script"

    def __init__(self):
        self.name = "OurBot"
        self.last_switch_turn = -5

    def threat(self, battle, opp, mon, types=None) -> float:
        """Opponent's best expected damage to `mon`, as a fraction of mon's max HP."""
        return max((damage(opp, mon, m, False, battle, def_types=types) * m.accuracy for m in opp_moves(opp)), default=0.0)

    def offense(self, battle, mon, opp) -> float:
        return max((damage(mon, opp, move(m), True, battle) * move(m).accuracy for m in mon.moves), default=0.0)

    def first(self, battle, me, opp, mv: Move) -> bool:
        opp_prio = max((m.priority for m in (move(x) for x in opp.moves) if m.base_power), default=0)
        if mv.priority != opp_prio:
            return mv.priority > opp_prio
        faster = speed(me, True) > speed(opp, False)
        return faster != (Field.TRICK_ROOM in battle.fields)

    def matchup(self, battle, mon, opp, entering: bool) -> float:
        hp = mon.current_hp_fraction - (hazard_cost(battle, mon) if entering else 0)
        if hp <= 0:
            return -2.0
        out = min(self.offense(battle, mon, opp) / max(opp.current_hp_fraction, 0.01), 1.0)
        taken = min(self.threat(battle, opp, mon) / hp, 1.0)
        faster = speed(mon, True) > speed(opp, False)
        return out * (1.3 if faster else 1.0) - taken * (1.0 if faster else 1.3) + 0.2 * hp

    def move_value(self, battle, me, opp, mv: Move, tera: PokemonType | None, threat: float) -> float:
        my_hp, opp_hp = me.current_hp_fraction, max(opp.current_hp_fraction, 0.01)
        first = self.first(battle, me, opp, mv)
        dies_first = threat >= my_hp and not first
        acc = mv.accuracy if mv.accuracy is not True else 1.0
        if mv.category != MoveCategory.STATUS:
            dmg = damage(me, opp, mv, True, battle, att_tera=tera)
            if dmg == 0:
                return -1.0
            if dies_first:
                return 0.05 * acc
            v = min(dmg / opp_hp, 1.0) * acc
            if dmg * 0.85 / ROLL >= opp_hp:
                v += (1.5 if first else 1.0) * acc
            if mv.id == "fakeout":
                v = v + 0.6 if me.first_turn and PokemonType.GHOST not in opp.types else -1.0
            if mv.self_switch and threat > 0.4:
                v += 0.3
            if mv.self_destruct:
                v -= 0.0 if my_hp < 0.3 else 0.8
            if "recharge" in mv.flags and dmg < opp_hp:
                v *= 0.5
            v += min(dmg, opp_hp) * mv.drain * (1 - my_hp) - dmg * mv.recoil * 0.3
            if mv.id in ("rapidspin", "mortalspin", "tidyup") and self.own_hazards(battle):
                v += 0.6
            return v
        if dies_first:
            return -0.5
        safe = threat * 2 < my_hp
        boosts = mv.boosts if mv.target == Target.SELF else None
        if boosts and any(boosts.get(s, 0) > 0 for s in SETUP_STATS):
            if safe and my_hp > 0.55 and all(me.boosts.get(s, 0) < 2 for s, n in boosts.items() if n > 0):
                return 1.1
            return -0.5
        if mv.heal or mv.id in ("strengthsap", "rest", "wish"):
            heal = 1.0 if mv.id == "rest" else (mv.heal or 0.5)
            if my_hp < 0.55 and threat < heal * 0.9:
                return 1.6 * min(heal, 1 - my_hp) - (0.4 if mv.id == "rest" else 0)
            return -0.3
        if mv.status and opp.status is None and "substitute" not in str(opp.effects).lower():
            return self.status_value(battle, opp, mv) * acc
        if mv.side_condition in (SideCondition.STEALTH_ROCK, SideCondition.SPIKES, SideCondition.STICKY_WEB):
            sc = battle.opponent_side_conditions
            left = 6 - sum(1 for m in battle.opponent_team.values() if m.fainted)
            if mv.side_condition in sc and (mv.side_condition != SideCondition.SPIKES or sc[mv.side_condition] >= 3):
                return -0.5
            return {SideCondition.STEALTH_ROCK: 0.9, SideCondition.SPIKES: 0.55, SideCondition.STICKY_WEB: 0.6}[mv.side_condition] * (left >= 3)
        if mv.id == "defog" and self.own_hazards(battle):
            return 0.7
        return 0.0

    def own_hazards(self, battle) -> bool:
        bench = sum(1 for m in battle.team.values() if not m.fainted and not m.active)
        sc = battle.side_conditions
        return bench >= 2 and (SideCondition.STEALTH_ROCK in sc or SideCondition.SPIKES in sc or SideCondition.STICKY_WEB in sc)

    def status_value(self, battle, opp, mv: Move) -> float:
        types = opp.types
        if mv.status == Status.SLP:
            asleep = any(m.status == Status.SLP for m in battle.opponent_team.values())
            powder_immune = "powder" in mv.flags and PokemonType.GRASS in types
            return 0.0 if asleep or powder_immune else 1.3
        if mv.status == Status.PAR:
            if PokemonType.ELECTRIC in types or (mv.id == "thunderwave" and PokemonType.GROUND in types):
                return 0.0
            return 0.8 if speed(opp, False) > speed(battle.active_pokemon, True) else 0.4
        if mv.status == Status.BRN:
            if PokemonType.FIRE in types:
                return 0.0
            return 0.9 if opp.base_stats["atk"] > opp.base_stats["spa"] else 0.3
        if mv.status in (Status.TOX, Status.PSN):
            return 0.0 if PokemonType.POISON in types or PokemonType.STEEL in types else 0.6
        return 0.0

    def decide(self, state, actions, battle, rng):
        t0 = time.perf_counter()
        action, extra = self.choose(battle, actions)
        return Decision(action=action, latency_s=time.perf_counter() - t0, extra=extra)

    def choose(self, battle, actions):
        if all(a.kind == "revive" for a in actions):
            return actions[0], {"note": "revive"}
        me, opp = battle.active_pokemon, battle.opponent_active_pokemon
        scored = []
        switch_mons = {to_id(m.species): m for m in battle.team.values()}
        moves_on = any(a.kind in ("move", "tera") for a in actions)
        threat = self.threat(battle, opp, me) if (me and opp and moves_on) else 0.0
        stay = self.matchup(battle, me, opp, False) if (me and opp and moves_on) else -2.0
        tt = tera_type(battle, me) if me else None
        for a in actions:
            if a.kind in ("move", "tera"):
                tera = tt if a.kind == "tera" else None
                t = self.threat(battle, opp, me, types=[tera]) if tera else threat
                v = self.move_value(battle, me, opp, move(a.target), tera, t)
                if tera:
                    v += (0.8 if threat >= me.current_hp_fraction > t else 0.0) - 0.45
                scored.append((v, a))
            elif a.kind == "switch":
                mon = switch_mons.get(to_id(a.target))
                if mon is None or opp is None:
                    scored.append((0.0, a))
                    continue
                m = self.matchup(battle, mon, opp, True)
                if moves_on:
                    entry = min(threat_to := self.threat(battle, opp, mon), 1.0) * 0.5
                    v = (m - stay) * 0.7 - entry - 0.25 - (0.4 if battle.turn - self.last_switch_turn <= 1 else 0)
                    if threat_to >= mon.current_hp_fraction:
                        v -= 1.0
                else:
                    v = m
                scored.append((v, a))
        best_v, best = max(scored, key=lambda x: x[0])
        if best.kind == "switch" and moves_on:
            self.last_switch_turn = battle.turn
        return best, {"value": round(best_v, 3)}
