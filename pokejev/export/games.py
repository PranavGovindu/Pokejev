"""games.jsonl rows (results/season-1/schema/game.schema.json): one row per game, assembled from the raw summary, the
decision rows, the per-side and per-game statistics, provenance and the release-asset references."""
from __future__ import annotations

import math
import statistics
from datetime import datetime, timezone

from .raw import RawGame
from .season1 import SEASON, SIMULATOR

REPLAYS_ASSET = "pokejev-season-1-replays.tar.zst"
PROMPTS_ASSET = "pokejev-season-1-prompts.tar.zst"
DECISIONS_ASSET = "pokejev-season-1-decisions.jsonl.zst"
RAW_ASSET = "pokejev-season-1-raw.tar.zst"
GOLDENS_ASSET = "pokejev-season-1-goldens.tar.zst"


def money(values) -> float:
    """A sum of dollar amounts, exact (math.fsum) and rounded to 1e-6."""
    return round(math.fsum(values), 6)


def utc(ts: int | float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def started_at(spectator: str) -> str:
    """The battle's first |t:| timestamp, as ISO 8601 UTC."""
    for line in spectator.splitlines():
        if line.startswith("|t:|"):
            return utc(int(line[4:]))
    raise ValueError("spectator log has no |t:| line")


def side_row(raw: RawGame, side: str, rows: list[dict], stats: dict) -> dict:
    """One side of a game row. rows are that side's decision rows; stats are its protocol and flag statistics."""
    mine = [r for r in rows if r["side"] == side]
    consulted = [r for r in mine if not r["forced"]]
    species = raw.team(side)
    if len(species) != 6:
        raise ValueError(f"{raw.key} {side}: expected 6 species in the first prompt, found {species}")
    return {
        "player": raw.players[side], "team": raw.summary["team_label"][side], "species": species,
        "decisions": len(mine), "free_decisions": stats["free_decisions"], "model_calls": stats["model_calls"],
        "cost_usd": money(r["cost_usd"] for r in mine),
        "latency_ms_mean": round(statistics.fmean(r["latency_ms"] for r in consulted), 1) if consulted else None,
        "tokens_in": sum(r["tokens_in"] for r in mine), "tokens_out": sum(r["tokens_out"] for r in mine),
        "kos": stats["kos"], "switches": stats["switches"], "mean_p_chosen": stats["mean_p_chosen"],
        "immunity_hits": stats["immunity_hits"], "avoidable_immunity_hits": stats["avoidable_immunity_hits"],
        "boosts_wasted_at_plus6": stats["boosts_wasted_at_plus6"], "crits": stats["crits"], "misses": stats["misses"],
        "invalid_outputs": sum(r["invalid"] for r in mine), "fallbacks": sum(1 for r in mine if r["fallback"]),
        "tera": stats["tera"],
    }


ASSETS = {"replays": REPLAYS_ASSET, "prompts": PROMPTS_ASSET, "raw": RAW_ASSET}


def build(raw: RawGame, rows: list[dict], side_stats: dict[str, dict], game_stats: dict, provenance: dict,
          upset_rating_gap: float | None, replay_sha256: str, prompts_sha256: str, assets: dict[str, str] = ASSETS) -> dict:
    """game_stats: final, comeback, lead_changes and tags. provenance: this game's provenance.json row. assets names
    the release assets that hold the game's replay, prompts and raw folder (a late entry has its own)."""
    s = raw.summary
    if s["winner_side"] not in ("p1", "p2"):
        raise ValueError(f"{raw.key}: no winner")
    if s["team_label"] != {"p1": "A", "p2": "B"}:
        raise ValueError(f"{raw.key}: p1 must hold team A")
    sides = {side: side_row(raw, side, rows, side_stats[side]) for side in ("p1", "p2")}
    for side, row in sides.items():
        logged = s[side]
        if (row["decisions"], row["tokens_in"], row["tokens_out"], row["invalid_outputs"], row["fallbacks"]) != (
                logged["decisions"], logged["tokens_in"], logged["tokens_out"], logged["invalid_outputs"], logged["fallbacks"]):
            raise ValueError(f"{raw.key} {side}: decision records disagree with summary.json")
        if abs(row["cost_usd"] - logged["cost_usd"]) > 1.5e-6:
            raise ValueError(f"{raw.key} {side}: cost {row['cost_usd']} vs summary.json {logged['cost_usd']}")
    return {
        "schema": "pokejev.game/1", "id": raw.id, "season": SEASON, "set": raw.set,
        "matchup": raw.matchup, "pair_seed": s["pair_seed"], "half": raw.half, "swapped": s["swapped"],
        "seeds": {"battle": s["seeds"]["battle"], "team_a": s["seeds"]["p1_team"], "team_b": s["seeds"]["p2_team"]},
        "p1": sides["p1"], "p2": sides["p2"],
        "winner": s["winner_side"], "winner_player": raw.players[s["winner_side"]], "turns": s["turns"],
        "final": game_stats["final"], "comeback": game_stats["comeback"], "lead_changes": game_stats["lead_changes"],
        "upset_rating_gap": upset_rating_gap, "tags": game_stats["tags"],
        "harness": {"commit": provenance["harness"]["commit"], "inferred_ref": provenance["harness"]["inferred_ref"],
                    "phase": provenance["phase"], "prompt_version": provenance["prompt_version"]},
        "sim_commit": SIMULATOR["commit"], "started_at": started_at(raw.spectator), "wall_s": s["wall_s"],
        "replay": {"asset": assets["replays"], "path": f"replays/{raw.id}.json", "sha256": replay_sha256},
        "prompts": {"asset": assets["prompts"], "path": f"prompts/{raw.id}.json", "sha256": prompts_sha256},
        "raw": {"asset": assets["raw"], "path": raw.raw_path},
    }


def upset_gaps(games: list[RawGame], ratings: dict[str, float]) -> dict[str, float | None]:
    """Loser's published rating minus the winner's when the lower-rated player won, else None. ratings maps
    public ids to the rounded ratings in ratings.json; exhibition games get None."""
    out = {}
    for g in games:
        if g.set != "tournament":
            out[g.id] = None
            continue
        w = g.summary["winner_side"]
        winner, loser = g.players[w], g.players["p2" if w == "p1" else "p1"]
        gap = round(ratings[loser] - ratings[winner], 1)
        out[g.id] = gap if gap > 0 else None
    return out
