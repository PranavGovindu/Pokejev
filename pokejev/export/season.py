"""season.json and errata.json (results/season-1/schema/season.schema.json and errata.schema.json): the season manifest,
with every total computed from the exported rows, the release assets pinned by sha256, and the limitations
stated with their size."""
from __future__ import annotations

from ..agents import DECISION_INSTRUCTIONS
from ..game import SEED_NAMESPACE
from .games import money
from .season1 import FOUL_PLAY, FORMAT, NAME, PHASES, REPO_URL, SEASON, SEED_DERIVATION, SIMULATOR

LICENSES = {
    "code": "MIT",
    "data": "CC-BY-4.0",
    "raw": ("CC-BY-4.0 for what PokeJev wrote (summaries, prompts, menus, logs of the harness). The models' answers "
            "inside are published for verification only: no licence is granted beyond the rights the author holds, and "
            "each provider's terms apply."),
    "third_party": [
        {"component": "Pokemon Showdown (smogon/pokemon-showdown)", "license": "MIT",
         "use": "The simulator that played every battle; the battle logs in the replays and raw assets are its output."},
        {"component": "Foul Play (pmariglia/foul-play)", "license": "GPL-3.0",
         "use": "The search anchor, run as a separate process through third_party/foulplay-bridge (GPL-3.0-only)."},
        {"component": "poke-engine (pmariglia/poke-engine)", "license": "MIT", "use": "Foul Play's search engine."},
        {"component": "pkmn/randbats", "license": "MIT", "use": "Random Battle set statistics that Foul Play downloads."},
        {"component": "poke-env (hsahovic/poke-env)", "license": "MIT",
         "use": "Battle-state tracking, and the SimpleHeuristics and Random reference players."},
        {"component": "OpenRouter and the Season 1 model providers", "license": "Provider terms",
         "use": "The decision models' answers: chosen options, probabilities and confidences."},
    ],
}
CITATION = "Cite with CITATION.cff in the repository root: " + REPO_URL


def totals(rows: list[dict], decisions: list[dict], kinds: dict[str, str]) -> dict:
    """rows: the tournament's games.jsonl rows; decisions: their decision rows (player, forced, probabilities and
    cost_usd are read); kinds: player id -> kind."""
    models = [d for d in decisions if kinds[d["player"]] == "decision-model"]
    calls = sum(1 for d in models if not d["forced"])
    if calls != sum(1 for d in decisions if d["probabilities"] is not None):
        raise ValueError("model calls and decisions with probabilities disagree")
    return {"games": len(rows), "decisions": len(decisions), "model_calls": calls,
            "forced_model_requests": sum(1 for d in models if d["forced"]),
            "api_cost_usd": money(d["cost_usd"] for d in decisions),
            "sim_wall_hours": round(sum(r["wall_s"] for r in rows) / 3600, 2)}


def build(rows: list[dict], decisions: list[dict], ratings: dict, players: dict[str, dict], open_book: bool,
          assets: list[dict], limitations: list[dict]) -> dict:
    """players: player id -> its players.json identity (role and kind are read)."""
    starts = sorted(r["started_at"] for r in rows)
    for lim in limitations:
        if not lim.get("magnitude"):
            raise ValueError(f"limitation {lim.get('id')!r} has no magnitude")
    return {
        "schema": "pokejev.season/1", "id": SEASON, "name": NAME, "status": "final", "format": FORMAT,
        "played": {"first_game_utc": starts[0], "last_game_utc": starts[-1]},
        "field": [{"id": p["id"], "role": players[p["id"]]["role"]} for p in ratings["players"]],
        "seeds": {"pairs": sorted({r["pair_seed"] for r in rows}), "derivation": SEED_DERIVATION,
                  "namespace": SEED_NAMESPACE},
        "simulator": dict(SIMULATOR),
        "harness": {"repo": REPO_URL, "phases": PHASES,
                    "prompt_versions": sorted({r["harness"]["prompt_version"] for r in rows}), "open_book": open_book,
                    "decision_question": {"type": "choice", "instructions": DECISION_INSTRUCTIONS}},
        "foul_play": dict(FOUL_PLAY),
        "totals": totals(rows, decisions, {pid: p["kind"] for pid, p in players.items()}),
        "assets": assets,
        "licenses": LICENSES,
        "citation": CITATION,
        "limitations": limitations,
    }


def errata() -> dict:
    """Dated corrections to published data, each naming the data tag that fixed it. None yet."""
    return {"schema": "pokejev.errata/1", "season": SEASON, "entries": []}
