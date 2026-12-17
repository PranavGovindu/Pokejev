"""JSON Schemas (draft 2020-12) for the files the exporter writes. Major version 1.

The schemas are generated from this module so shared definitions stay identical across files;
pokejev export writes them to results/<season>/schema/. Every exported file names its schema in
a top-level "schema" field, e.g. "pokejev.ratings/1". A breaking change bumps the major version.
"""
from __future__ import annotations

import json
from pathlib import Path

DIALECT = "https://json-schema.org/draft/2020-12/schema"
BASE = "https://github.com/PranavGovindu/Pokejev/blob/main/results/season-1/schema/"

SLUG = r"[a-z0-9]+(?:-[a-z0-9]+)*"
ID = {"type": "string", "pattern": f"^{SLUG}$"}
GAME_ID = {"type": "string", "pattern": f"^{SLUG}-vs-{SLUG}-[0-9]+[ab]$"}
MATCHUP_ID = {"type": "string", "pattern": f"^{SLUG}--{SLUG}$"}
DECISION_ID = {"type": "string", "pattern": f"^{SLUG}-vs-{SLUG}-[0-9]+[ab]/p[12]/[0-9]+$"}
SEASON = {"type": "string", "pattern": "^season-[0-9]+$"}
SHA256 = {"type": "string", "pattern": "^[0-9a-f]{64}$"}
COMMIT = {"type": "string", "pattern": "^[0-9a-f]{7,40}$"}
SEED = {"type": "string", "pattern": "^sodium,[0-9a-f]{32}$"}
UTC = {"type": "string", "format": "date-time", "pattern": "Z$"}
SIDE = {"enum": ["p1", "p2"]}
TEAM = {"enum": ["A", "B"]}
HALF = {"enum": ["a", "b"]}
SET = {"enum": ["tournament", "exhibition"]}
ROLE = {"enum": ["entrant", "house", "reference", "exhibition"]}
KIND = {"enum": ["decision-model", "search", "script", "random", "llm"]}
PROMPT_VERSION = {"enum": ["s1.0", "s1.1"]}
FLAG = {"enum": ["avoidable_immunity:type_x0", "avoidable_immunity:type_rule", "avoidable_immunity:prankster_dark",
                 "avoidable_immunity:ability_only", "boost_at_plus6", "setup_loop"]}
TAG = {"enum": ["upset", "comeback", "photo-finish", "both-teams-wiped", "marathon", "flawless"]}
INT = {"type": "integer", "minimum": 0}
NUM = {"type": "number"}
NONNEG = {"type": "number", "minimum": 0}
PROB = {"type": "number", "minimum": 0, "maximum": 1}
STR = {"type": "string"}
BOOL = {"type": "boolean"}
INTERVAL = {"type": "array", "items": NUM, "minItems": 2, "maxItems": 2}
INT_RANGE = {"type": "array", "items": INT, "minItems": 2, "maxItems": 2}


def described(s: dict, text: str) -> dict:
    return {**s, "description": text}


def null(s: dict) -> dict:
    return {"anyOf": [s, {"type": "null"}]}


def obj(props: dict, required: list[str] | None = None, extra: bool = False) -> dict:
    return {"type": "object", "properties": props,
            "required": list(props) if required is None else required, "additionalProperties": extra}


def arr(items: dict, **kw) -> dict:
    return {"type": "array", "items": items, **kw}


def const_schema(name: str) -> dict:
    return {"const": f"pokejev.{name}/1"}


def doc(name: str, title: str, body: dict, base: str = BASE) -> dict:
    return {"$schema": DIALECT, "$id": base + f"{name}.schema.json", "title": title, **body}


ASSET_REF = obj({"asset": STR, "path": STR, "sha256": SHA256})
RAW_REF = obj({"asset": STR, "path": STR})

SIDE_ROW = obj({
    "player": ID, "team": TEAM, "species": arr(STR, minItems=6, maxItems=6),
    "decisions": INT, "free_decisions": INT, "model_calls": INT, "cost_usd": NONNEG,
    "latency_ms_mean": null(NONNEG), "tokens_in": INT, "tokens_out": INT, "kos": INT, "switches": INT,
    "mean_p_chosen": null(PROB), "immunity_hits": INT, "avoidable_immunity_hits": INT,
    "boosts_wasted_at_plus6": INT, "crits": INT, "misses": INT, "invalid_outputs": INT, "fallbacks": INT,
    "tera": null(obj({"turn": INT, "species": STR, "type": STR})),
})

GAME = obj({
    "schema": const_schema("game"), "id": GAME_ID, "season": SEASON, "set": SET,
    "matchup": MATCHUP_ID, "pair_seed": INT, "half": HALF, "swapped": BOOL,
    "seeds": obj({"battle": SEED, "team_a": SEED, "team_b": SEED}),
    "p1": SIDE_ROW, "p2": SIDE_ROW,
    "winner": SIDE, "winner_player": ID, "turns": INT,
    "final": obj({"winner_pokemon_left": INT,
                  "winner_team_hp": described(PROB, "Sum of the winner's six HP percentages divided by 600."),
                  "winner_last_active": STR,
                  "winner_last_active_hp": described({"type": "integer", "minimum": 0, "maximum": 100},
                                                     "HP percent of the winner's last active Pokemon.")}),
    "comeback": described(obj({"max_team_hp_deficit": NONNEG, "at_turn": null(INT), "max_pokemon_deficit": INT,
                               "pokemon_deficit_turn": null(INT)}),
                          "Largest deficit the eventual winner faced at the start of any turn: team HP in "
                          "percentage points of the 0-1 team-HP scale times 100, and Pokemon still standing."),
    "lead_changes": described(INT, "How often the team-HP lead changed sides across the timeline."),
    "upset_rating_gap": described(null(NONNEG), "Loser's rating minus winner's rating when the lower-rated "
                                                "player won, else null. Tournament games only."),
    "tags": arr(TAG, uniqueItems=True),
    "harness": obj({"commit": null(COMMIT), "inferred_ref": null(STR), "phase": ID, "prompt_version": PROMPT_VERSION}),
    "sim_commit": COMMIT, "started_at": UTC, "wall_s": NONNEG,
    "replay": ASSET_REF, "prompts": ASSET_REF, "raw": RAW_REF,
})

OPTION = obj({"id": {"type": "integer", "minimum": 1}, "choice": STR, "label": STR,
              "kind": {"enum": ["move", "tera", "switch", "revive"]}, "move": null(STR), "species": null(STR)})


def decision_props(with_identity: bool) -> dict:
    props = {}
    if with_identity:
        props.update({"game": GAME_ID, "player": ID})
    props.update({
        "side": SIDE, "seq": INT, "turn": INT, "request": {"enum": ["move", "switch", "revive"]},
        "forced": BOOL, "options": arr(OPTION, minItems=1), "chosen": {"type": "integer", "minimum": 1},
        "probabilities": null(arr(PROB, minItems=1)), "tied_top": null(BOOL), "confidence": null(NUM),
        "score": null(NUM), "search": null(obj({"iterations": INT, "samples": INT})),
        "llm": null(obj({"reason": null(STR), "reasoning_tokens": INT, "finish_reason": null(STR)})),
        "model_build": null(STR), "attempts": INT, "invalid": INT, "fallback": BOOL,
        "latency_ms": INT, "cost_usd": NONNEG, "tokens_in": INT, "tokens_out": INT,
        "log_index": INT, "flags": arr(FLAG, uniqueItems=True), "prompt_sha256": SHA256,
    })
    return props


DECISION = obj(decision_props(True))
REPLAY_DECISION = obj(decision_props(False))

KO = obj({"turn": INT, "side": SIDE, "pokemon": STR,
          "by": {"oneOf": [obj({"pokemon": STR, "move": STR}), obj({"cause": STR})]}})

REPLAY = obj({
    "schema": const_schema("replay"), "id": GAME_ID, "season": SEASON, "format": {"const": "gen9randombattle"},
    "players": obj({"p1": obj({"id": ID, "team": TEAM}), "p2": obj({"id": ID, "team": TEAM})}),
    "seed": obj({"pair": INT, "half": HALF, "battle": SEED, "team_a": SEED, "team_b": SEED}),
    "winner": SIDE, "turns": INT,
    "protocol": arr(STR), "inputlog": arr(STR), "decisions": arr(REPLAY_DECISION),
    "timeline": described(obj({"cols": {"const": ["turn", "p1_team_hp", "p2_team_hp", "p1_alive", "p2_alive"]},
                               "rows": arr(arr(NUM, minItems=5, maxItems=5))}),
                          "One row at the start of each turn plus a final row. Team HP is the sum of the six "
                          "HP percentages divided by 600 (0-1); alive counts Pokemon not fainted."),
    "kos": arr(KO), "tera": arr(obj({"side": SIDE, "turn": INT, "mon": STR, "type": STR})),
    "narration": arr(null(STR)), "prompt_version": PROMPT_VERSION,
})

PROMPTS = obj({
    "schema": const_schema("prompts"), "season": SEASON, "game": GAME_ID,
    "question": null(obj({"type": {"enum": ["choice", "chat"]}, "instructions": STR})),
    "prompts": arr(obj({"side": SIDE, "seq": INT, "text": STR, "sha256": SHA256})),
})

RATING_ROW = obj({"id": ID, "rank": {"type": "integer", "minimum": 1}, "rating": NUM, "ci95": INTERVAL,
                  "ci95_vs_field": INTERVAL, "rank_range95": INT_RANGE, "fits_first": INT, "games": INT, "wins": INT})
PAIR = obj({"gap": NUM, "ci95": INTERVAL, "fits_above": INT})

RATINGS = obj({
    "schema": const_schema("ratings"), "season": SEASON, "games": INT,
    "method": obj({"model": {"const": "bradley-terry"}, "fit": STR, "scale": {"const": "elo"},
                   "anchor": obj({"player": ID, "rating": NUM}),
                   "bootstrap": obj({"unit": {"const": "seed"}, "seeds": INT, "reps": INT, "rng": STR}),
                   "ci": NUM, "tie_rule": STR, "rank_range_rule": STR}),
    "leader": ID, "runner_up": ID, "tied_with_leader": arr(ID), "tied_with_runner_up": arr(ID),
    "players": arr(RATING_ROW),
    "pairwise": {"type": "object", "propertyNames": ID,
                 "additionalProperties": {"type": "object", "propertyNames": ID, "additionalProperties": PAIR}},
    "jackknife": obj({
        "unit": {"const": "seed"},
        "refits": arr(obj({"left_out_seed": INT, "games": INT, "leader": ID, "runner_up": ID,
                           "ratings": {"type": "object", "propertyNames": ID, "additionalProperties": NUM}})),
        "rating_range": {"type": "object", "propertyNames": ID, "additionalProperties": INTERVAL},
        "house_margin_over_best_entrant": obj({"house": ID, "min": NUM, "max": NUM}),
    }),
})

CELL = obj({"matchup": MATCHUP_ID, "a": ID, "b": ID, "a_wins": INT, "b_wins": INT, "games": INT,
            "pairs": obj({"a_sweeps": INT, "b_sweeps": INT, "splits": INT}), "game_ids": arr(GAME_ID)})
MATRIX = obj({"schema": const_schema("matrix"), "season": SEASON, "order": arr(ID), "cells": arr(CELL)})

AWARDS = obj({
    "schema": const_schema("awards"), "season": SEASON,
    "awards": arr(obj({"id": ID, "title": STR, "rule": STR, "winner": ID, "tied_with": arr(ID),
                       "value": null(NUM), "basis": STR, "game": null(GAME_ID)})),
    "highlights": arr(obj({"rank": {"type": "integer", "minimum": 1}, "title": STR, "game": GAME_ID,
                           "focus_turns": arr(INT), "why": STR})),
})

GAME_REF_TURNS = obj({"game": GAME_ID, "side": SIDE, "turns": INT_RANGE})
STATS = obj({
    "record": obj({"games": INT, "wins": INT, "losses": INT, "win_rate": PROB,
                   "by_team": obj({"A": obj({"games": INT, "wins": INT}), "B": obj({"games": INT, "wins": INT})})}),
    "economics": obj({"cost_usd_total": NONNEG, "cost_per_game_usd": NONNEG, "cost_per_win_usd": null(NONNEG),
                      "latency_ms": null(obj({"median": NONNEG, "p90": NONNEG})),
                      "tokens_in_per_call_median": null(NONNEG), "model_calls": INT, "invalid_outputs": INT,
                      "fallbacks": INT}),
    "decisions": obj({"decisions": INT, "free_decisions": INT, "forced_decisions": INT}),
    "conviction": null(obj({"mean_p_chosen": PROB, "mean_p_in_won_games": null(PROB),
                            "mean_p_in_lost_games": null(PROB), "share_top_ge_0_9": PROB})),
    "spread_median": null(PROB),
    "tie_at_top_rate": null(PROB),
    "self_reported_confidence": null(obj({"mean": null(NUM), "equals_p_chosen_share": null(PROB)})),
    "repeat_consistency": null(obj({"repeated_prompts": INT, "same_choice_share": null(PROB),
                                    "identical_probabilities_share": null(PROB)})),
    "switching": obj({"switch_rate": PROB, "menu_switch_share": PROB, "voluntary_switches": INT,
                      "free_decisions_with_switch": INT}),
    "tera": obj({"games_with_tera": INT, "rate": PROB, "median_turn": null(NONNEG),
                 "most_terastallized": arr(obj({"species": STR, "count": INT}))}),
    "moves": obj({"total": INT, "most_used": arr(obj({"move": STR, "uses": INT, "share": PROB})),
                  "signature": null(obj({"move": STR, "uses": INT, "share": PROB, "rest_of_field_uses": INT,
                                         "rest_of_field_share": PROB, "lift": NONNEG})),
                  "signature_runners_up": arr(obj({"move": STR, "uses": INT, "lift": NONNEG}))}),
    "pokemon": obj({"turns_on_field": INT,
                    "most_used": arr(obj({"species": STR, "turns_on_field": INT, "share": PROB,
                                          "rest_of_field_share": PROB}))}),
    "immunities": obj({"absorbed": INT, "absorbed_per_game": NONNEG, "avoidable": INT,
                       "avoidable_per_100_free": NONNEG,
                       "by_reason": obj({"type_x0": INT, "type_rule": INT, "prankster_dark": INT, "ability_only": INT}),
                       "ability_only_prompt_caveat": INT}),
    "setup": obj({"loops_3plus": INT, "games_with_loop": INT, "boosts_wasted_at_plus6": INT,
                  "games_with_wasted_boost": INT,
                  "longest_loop": null(obj({"length": INT, "pokemon": STR, "moves": arr(STR), "game": GAME_ID,
                                            "side": SIDE, "turns": INT_RANGE}))}),
    "blunders": obj({"clearly_wrong": INT, "mean_p_when_clearly_wrong": null(PROB),
                     "worst": null(obj({"decision": DECISION_ID, "game": GAME_ID, "side": SIDE, "seq": INT,
                                        "turn": INT, "label": STR, "p": null(PROB), "kind": FLAG,
                                        "why_visible": STR, "result": STR}))}),
    "results": obj({"kos": INT, "kos_per_game": NONNEG, "fainted_per_game": NONNEG, "flawless_wins": INT,
                    "comebacks": INT,
                    "longest_win_streak": obj({"length": INT, "first_game": null(GAME_ID), "last_game": null(GAME_ID),
                                               "ended_by": null(GAME_ID), "order": STR}),
                    "fastest_win": null(obj({"turns": INT, "games": arr(GAME_ID)})),
                    "avg_turns": NONNEG, "crits": INT, "misses": INT}),
    "quality": obj({"model_calls": INT, "calls_with_level_bug": INT, "calls_with_side_condition_bug": INT}),
    "matchups": obj({"best": null(obj({"opponent": ID, "wins": INT, "games": INT})),
                     "worst": null(obj({"opponent": ID, "wins": INT, "games": INT}))}),
})

PLAYER = obj({
    "id": ID, "name": STR, "org": STR, "role": ROLE, "kind": KIND, "harness_spec": STR, "legacy_name": STR,
    "model": null(obj({"provider_slug": STR, "builds": arr(obj({"id": STR, "calls": INT})),
                       "price_input_per_mtok_usd": null(NONNEG)})),
    "bot": null(obj({"source_path": null(STR), "source_url": null(STR), "lines": null(INT), "license": STR,
                     "budget": null(STR), "tuning_note": null(STR)})),
    "stats": STATS,
})
PLAYERS = obj({"schema": const_schema("players"), "season": SEASON, "players": arr(PLAYER)})

PHASE = obj({"id": ID, "name": STR, "games_played": INT, "net_games": INT, "harness": STR,
             "recorded": BOOL, "prompt_version": PROMPT_VERSION, "notes": null(STR)})
PROVENANCE = obj({
    "schema": const_schema("provenance"), "season": SEASON, "history_note": STR, "phases": arr(PHASE),
    "games": arr(obj({"game": GAME_ID, "phase": ID,
                      "harness": obj({"commit": null(COMMIT), "inferred_ref": null(STR), "evidence": STR}),
                      "prompt_version": PROMPT_VERSION,
                      "level_bug_signal": {"enum": ["bug", "fixed", "not-applicable"]}})),
})

ERRATA = obj({"schema": const_schema("errata"), "season": SEASON,
              "entries": arr(obj({"id": ID, "date": {"type": "string", "format": "date"}, "summary": STR,
                                  "affected": arr(STR), "fixed_in": STR}))})

ASSET = obj({"name": STR, "bytes": INT, "sha256": SHA256, "contents": STR})
SEASON_DOC = obj({
    "schema": const_schema("season"), "id": SEASON, "name": STR, "status": {"enum": ["final", "provisional"]},
    "format": {"const": "gen9randombattle"},
    "played": obj({"first_game_utc": UTC, "last_game_utc": UTC}),
    "field": arr(obj({"id": ID, "role": ROLE})),
    "seeds": obj({"pairs": arr(INT), "derivation": STR, "namespace": STR}),
    "simulator": obj({"repo": STR, "commit": COMMIT, "node": STR}),
    "harness": obj({"repo": STR, "phases": arr(PHASE), "prompt_versions": arr(PROMPT_VERSION), "open_book": BOOL,
                    "decision_question": obj({"type": {"const": "choice"}, "instructions": STR})}),
    "foul_play": obj({"repo": STR, "commit": COMMIT, "poke_engine": STR, "iterations_per_state": INT,
                      "threads": INT}),
    "totals": obj({"games": INT, "decisions": INT, "model_calls": INT, "forced_model_requests": INT,
                   "api_cost_usd": NONNEG, "sim_wall_hours": NONNEG}),
    "assets": arr(ASSET),
    "licenses": obj({"code": STR, "data": STR, "raw": STR,
                     "third_party": arr(obj({"component": STR, "license": STR, "use": STR}))}),
    "citation": STR,
    "limitations": arr(obj({"id": ID, "text": STR, "magnitude": STR})),
})

SCHEMAS = {
    "season": ("PokeJev season manifest", SEASON_DOC),
    "players": ("PokeJev players and trainer-card statistics", PLAYERS),
    "ratings": ("PokeJev Bradley-Terry ratings", RATINGS),
    "matrix": ("PokeJev head-to-head matrix", MATRIX),
    "awards": ("PokeJev awards and highlights", AWARDS),
    "game": ("One row of games.jsonl", GAME),
    "decision": ("One per-turn decision (decisions asset row)", DECISION),
    "replay": ("One replay file (replays asset)", REPLAY),
    "prompts": ("One prompts file (prompts asset)", PROMPTS),
    "provenance": ("Per-game provenance", PROVENANCE),
    "errata": ("Dated corrections", ERRATA),
}


def documents() -> dict[str, dict]:
    return {name: doc(name, title, body) for name, (title, body) in SCHEMAS.items()}


# Late entries (results/<season>/late-entries/<id>/) reuse the season's schemas for games.jsonl, players.json,
# ratings.json, refit.json, matrix.json, provenance.json and the asset files. Only their manifest is new; its schema
# lives next to them, so the season's own schema/ folder stays as published.
LATE_BASE = BASE.replace("/schema/", "/late-entries/schema/")
SEASON_PROPS = SEASON_DOC["properties"]
BUILD_COUNT = obj({"id": STR, "calls": INT})
LATE_ENTRY = obj({
    "schema": const_schema("late-entry"), "season": SEASON, "id": ID, "name": STR,
    "status": {"enum": ["final", "provisional"]}, "format": {"const": "gen9randombattle"},
    "rated_against": described(
        obj({"ratings": STR, "sha256": SHA256, "field": arr(ID), "games": INT}),
        "The season's ratings.json (path in the repository and sha256 of the published file), whose ratings the "
        "entry is fitted against and which this entry leaves unchanged."),
    "played": SEASON_PROPS["played"], "seeds": SEASON_PROPS["seeds"], "simulator": SEASON_PROPS["simulator"],
    "harness": SEASON_PROPS["harness"], "foul_play": SEASON_PROPS["foul_play"],
    "totals": obj({"games": INT, "decisions": INT, "model_calls": INT, "forced_model_requests": INT,
                   "api_cost_usd": NONNEG, "entry_api_cost_usd": NONNEG, "sim_wall_hours": NONNEG}),
    "field_builds": described(
        arr(obj({"player": ID, "season": arr(BUILD_COUNT), "entry_games": arr(BUILD_COUNT)})),
        "For each decision-model opponent, the model builds that answered its calls in the season and in the "
        "entry's games."),
    "assets": SEASON_PROPS["assets"], "licenses": SEASON_PROPS["licenses"], "citation": STR,
    "limitations": SEASON_PROPS["limitations"],
})
LATE_SCHEMAS = {"late-entry": ("PokeJev late entry manifest", LATE_ENTRY)}


def late_documents() -> dict[str, dict]:
    return {name: doc(name, title, body, LATE_BASE) for name, (title, body) in LATE_SCHEMAS.items()}


def dumps(obj_: dict) -> str:
    return json.dumps(obj_, indent=2, ensure_ascii=False) + "\n"


def write(out: Path, docs: dict[str, dict] | None = None) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, d in (documents() if docs is None else docs).items():
        p = out / f"{name}.schema.json"
        p.write_text(dumps(d), encoding="utf-8")
        paths.append(p)
    return paths


if __name__ == "__main__":
    import sys
    for p in write(Path(sys.argv[1])):
        print(p)
