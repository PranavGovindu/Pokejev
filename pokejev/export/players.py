"""players.json (results/season-1/schema/players.schema.json): who each player is (identity, model builds and price, or
bot source and budget) and its trainer-card statistics. Ratings live in ratings.json only."""
from __future__ import annotations

from collections import Counter
from pathlib import Path

from .ids import player_id
from .season1 import BOTS, ORGS, PLAYERS, SEASON

REPO_ROOT = Path(__file__).resolve().parents[2]


def harness_specs(manifest: dict) -> dict[str, str]:
    """Legacy player name -> the agent spec the harness was given, from a run's manifest.json."""
    return {name: spec for spec, name in manifest["names"].items()}


def provider_slug(spec: str) -> str | None:
    """'decision:google/gemini-decision-1' -> 'google/gemini-decision-1'; 'llm:x-ai/grok-4.7@medium' -> 'x-ai/grok-4.7'."""
    kind, _, rest = spec.partition(":")
    if kind not in ("decision", "llm"):
        return None
    return rest.split("@", 1)[0]


def model_block(spec: str, kind: str, rows: list[dict]) -> dict | None:
    """Builds seen (decisions answered by each build) and, for decision models, the input price per million
    tokens implied by the logged cost: the most common cost/tokens_in ratio over the player's model calls."""
    slug = provider_slug(spec)
    if slug is None:
        return None
    builds = Counter(r["model_build"] for r in rows if r["model_build"])
    price = None
    if kind == "decision-model":
        ratios = Counter(round(r["cost_usd"] / r["tokens_in"] * 1e6, 6) for r in rows if not r["forced"] and r["tokens_in"])
        if ratios:
            price = min(ratios.items(), key=lambda kv: (-kv[1], -kv[0]))[0]
    return {"provider_slug": slug, "builds": [{"id": b, "calls": n} for b, n in sorted(builds.items())],
            "price_input_per_mtok_usd": price}


def bot_block(legacy: str, root: Path = REPO_ROOT) -> dict | None:
    bot = BOTS.get(legacy)
    if bot is None:
        return None
    lines = None
    if bot["lines_of"]:
        lines = len((root / bot["lines_of"]).read_text(encoding="utf-8").splitlines())
    return {"source_path": bot["source_path"], "source_url": bot["source_url"], "lines": lines, "license": bot["license"],
            "budget": bot["budget"], "tuning_note": bot["tuning_note"]}


def org(legacy: str, spec: str) -> str:
    if legacy in BOTS:
        return BOTS[legacy]["org"]
    return ORGS[provider_slug(spec).split("/", 1)[0]]


def identity(legacy: str, spec: str, rows: list[dict], meta: tuple[str, str, str] | None = None) -> dict:
    """Every players.json field except stats. rows are all of the player's decision rows. meta is (display name,
    role, kind) for a player the season does not list (a late entry)."""
    name, role, kind = meta or PLAYERS[legacy]
    return {"id": player_id(legacy), "name": name, "org": org(legacy, spec), "role": role, "kind": kind,
            "harness_spec": spec, "legacy_name": legacy, "model": model_block(spec, kind, rows), "bot": bot_block(legacy)}


def build(identities: list[dict], stats: dict[str, dict]) -> dict:
    """identities in output order; stats keyed by player id."""
    return {"schema": "pokejev.players/1", "season": SEASON,
            "players": [{**ident, "stats": stats[ident["id"]]} for ident in identities]}
