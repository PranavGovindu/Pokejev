"""Late entries: a model released after a season closed, added to it without changing it.

A late entry plays every season player on the season's seed pairs, once with each team, with the season's harness,
prompts and Decisions API question: the new player is appended to a copy of the season's run folder, so the harness
schedules exactly its games. The season's files are never rewritten. The entry gets its own folder,
results/<season>/late-entries/<id>/, and its own release assets, and every document in it uses the season's schemas
except entry.json, whose schema sits in late-entries/schema/.

Its rating holds the field fixed: every season rating stays at its published value and the entry is fitted against
them on its own games. The interval repeats the season's seed bootstrap draw for draw, fitting the entry against each
draw's refit of the season, so it carries the field's uncertainty too. refit.json is a full refit of every game, a
transparency check of how far the field would move; it is not the rating of record."""
from __future__ import annotations

import json
import shutil
import tarfile
import tempfile
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Callable

import jsonschema
import numpy as np
import zstandard

from .. import ratings as bt
from ..agents import DECISION_INSTRUCTIONS
from ..game import SEED_NAMESPACE
from . import assets as A
from . import goldens, matrix, protocol, provenance, rawasset, ratingsdoc
from . import games as G
from . import players as P
from . import season as S
from . import stats
from . import docs
from .docs import KIND, _ci, _utc
from .ids import player_id
from .logindex import protocol_lines
from .raw import RawGame, iter_games
from .run import _pack_decisions, _pack_folder, _pass, _schema_check, iter_decision_rows, load
from .schema import late_documents
from .schema import write as write_schemas
from .season1 import FOUL_PLAY, FORMAT, NAME, PLAYERS, RAW_DIR_NAME, REPO_URL, SEASON, SEED_DERIVATION, SIMULATOR
from .verify import (Report, _check_decisions, _check_documents, _check_goldens, _scan_secrets, _validate,
                     compare_trees, read_jsonl, validators)

LATE = "late-entries"
ANCHOR = ratingsdoc.ANCHOR
HOUSE = "OurBot"
PRIOR_SD = 1000.0
NODE_WORKERS = 2
DOCS = ("entry", "players", "ratings", "refit", "matrix", "provenance")

# legacy harness name -> who the entry is, its run folder and the harness phase that played its games
ENTRIES = {
    "gemini-decision-2": {
        "name": "Gemini Decision 2", "role": "entrant", "kind": "decision-model",
        "run_dir": "late-gemini-decision-2",
        "phase": {"id": "late-gemini-decision-2", "name": "Late entry: Gemini Decision 2 added",
                  "harness": "04b4ef2", "prompt_version": "s1.1",
                  "notes": "Gemini Decision 2 appended to a copy of the season's run folder, at the harness commit of "
                           "the season's final phase; the harness played only its games."},
    },
}


def asset_names(eid: str) -> dict[str, str]:
    stem = f"pokejev-{SEASON}-{eid}"
    return {"replays": f"{stem}-replays.tar.zst", "prompts": f"{stem}-prompts.tar.zst",
            "decisions": f"{stem}-decisions.jsonl.zst", "goldens": f"{stem}-goldens.tar.zst", "raw": f"{stem}-raw.tar.zst"}


def asset_contents(kind: str, n: dict, run_dir: str) -> str:
    schema = f"results/{SEASON}/schema"
    return {
        "replays": f"replays/<game-id>.json: one replay file per game ({n['games']:,}), {schema}/replay.schema.json.",
        "prompts": f"prompts/<game-id>.json: the exact prompt behind every decision of each game ({n['games']:,} "
                   f"files), {schema}/prompts.schema.json.",
        "decisions": f"One JSON line per decision ({n['decisions']:,}), sorted by game, side and seq, without prompt "
                     f"text; {schema}/decision.schema.json.",
        "goldens": f"goldens/<game-id>.json for the {n['goldens']:,} games: both players' streams and requests plus "
                   "PokeJev's own s1.1 menu, prompt and scripted-bot choice at every request; parity fixtures for "
                   "ports of the engine.",
        "raw": f"The entry's run folder as the harness wrote it ({n['raw_files']:,} files): {run_dir}/, with the "
               "manifest it rewrote and the entry's games. Extract into runs/ next to the season's raw asset.",
    }[kind]


def fit_entry(entry: str, games: list[dict], field: dict[str, float], prior_sd: float = PRIOR_SD,
              iters: int = 50) -> float:
    """The entry's Elo rating from its games against players whose ratings are held at ``field`` (legacy name ->
    anchored Elo): Bradley-Terry by Newton's method with the season fit's prior, a Gaussian with sd ``prior_sd`` Elo
    centred on the field's mean (where the season's MAP fit centres it). Ties count half."""
    opp, won = [], []
    for g in games:
        if entry not in (g["p1"], g["p2"]):
            continue
        o = g["p2"] if g["p1"] == entry else g["p1"]
        if g["winner"] not in (entry, o, None):
            raise ValueError(f"winner {g['winner']!r} is neither player in {g}")
        opp.append(field[o])
        won.append(1.0 if g["winner"] == entry else 0.0 if g["winner"] == o else 0.5)
    if not opp:
        raise ValueError(f"no games for {entry}")
    R, Y = np.array(opp), np.array(won)
    centre = float(np.mean(list(field.values())))
    lam = 1.0 / prior_sd ** 2
    x = centre
    for _ in range(iters):
        p = 1 / (1 + np.exp(-(x - R) / bt.ELO))
        grad = float(np.sum(Y - p)) / bt.ELO - lam * (x - centre)
        hess = -float(np.sum(p * (1 - p))) / bt.ELO ** 2 - lam
        step = grad / hess
        x -= step
        if abs(step) < 1e-9:
            break
    return float(x)


def fixed_field(players: list[str], entrants: list[str], season_games: list[dict], entry: str,
                entry_games: list[dict], published: dict, reps: int = ratingsdoc.REPS) -> dict:
    """ratings.json for the season's field plus the entry, with the field held at its published ratings."""
    pid = {p: player_id(p) for p in players}
    season_rows = {r["id"]: r for r in published["players"]}
    pub = {p: season_rows[pid[p]]["rating"] for p in players}
    anchor = ANCHOR if ANCHOR in players else None
    by_seed, entry_by_seed = defaultdict(list), defaultdict(list)
    for g in season_games:
        by_seed[g["seed"]].append(g)
    for g in entry_games:
        entry_by_seed[g["seed"]].append(g)
    seeds = sorted(by_seed)
    if sorted(entry_by_seed) != seeds:
        raise ValueError(f"the entry played seeds {sorted(entry_by_seed)}, the season {seeds}")
    rng = np.random.default_rng(ratingsdoc.RNG_SEED)
    samples = np.zeros((reps, len(players) + 1))
    for r in range(reps):
        draw = rng.choice(seeds, len(seeds))
        fit = bt.fit_bt(players, [g for k in draw for g in by_seed[k]], anchor)
        samples[r, :-1] = [fit[p] for p in players]
        samples[r, -1] = fit_entry(entry, [g for k in draw for g in entry_by_seed[k]], fit)
    season_samples = bt.bootstrap(players, season_games, anchor, reps=reps, seed=ratingsdoc.RNG_SEED)["samples"]
    if not np.array_equal(season_samples, samples[:, :-1]):
        raise RuntimeError("the season's bootstrap fits were not reproduced draw for draw")
    refits = []
    for seed in seeds:
        sub = [g for g in season_games if g["seed"] != seed]
        entry_sub = [g for g in entry_games if g["seed"] != seed]
        fit = bt.fit_bt(players, sub, anchor)
        refits.append((seed, len(sub) + len(entry_sub), {**fit, entry: fit_entry(entry, entry_sub, fit)}))
    records = {**ratingsdoc.record(season_games, players), **ratingsdoc.record(entry_games, [entry])}
    text = (f"{NAME}'s {len(players)} ratings held at their published values (its ratings.json, fitted on "
            f"{len(season_games):,} games); {ENTRIES[entry]['name']} fitted on its {len(entry_games)} games against "
            f"them by MAP Newton, Gaussian prior sd {PRIOR_SD:.0f} Elo centred on the field's mean, ties count half. "
            "Each bootstrap draw refits the season on the resampled seeds and fits the entry against that refit on "
            "its games from the same seeds.")
    doc = ratingsdoc.document(players + [entry], {**pub, entry: fit_entry(entry, entry_games, pub)}, samples,
                              len(seeds), refits, entrants + [entry], records, len(season_games) + len(entry_games),
                              HOUSE, text)
    for a, row in published["pairwise"].items():
        for b, cell in row.items():
            mine = doc["pairwise"][a][b]
            if (mine["ci95"], mine["fits_above"]) != (cell["ci95"], cell["fits_above"]):
                raise RuntimeError(f"pairwise {a} over {b} differs from the season's")
            doc["pairwise"][a][b] = cell
    for r in doc["players"]:
        if r["id"] in season_rows and (r["rating"], r["ci95"], r["games"], r["wins"]) != tuple(
                season_rows[r["id"]][k] for k in ("rating", "ci95", "games", "wins")):
            raise RuntimeError(f"{r['id']}: the field's row differs from the season's ratings.json")
    return doc


def check_run(late: list[RawGame], manifest: dict, season_manifest: dict, entry: str, phase: dict) -> list[str]:
    """The entry's run folder holds exactly its games, one per season player, seed pair and half, all at the phase's
    harness commit, and its manifest lists the season's players with the entry appended. Returns the field."""
    old = season_manifest["players"]
    if manifest["seeds"] != season_manifest["seeds"]:
        raise ValueError(f"the entry's run used seeds {manifest['seeds']}, the season {season_manifest['seeds']}")
    if manifest["players"][:len(old)] != old or len(manifest["players"]) != len(old) + 1:
        raise ValueError("the entry's manifest does not list the season's players followed by the entry")
    if manifest["names"][manifest["players"][-1]] != entry:
        raise ValueError(f"the entry's manifest appends {manifest['names'][manifest['players'][-1]]!r}, not {entry!r}")
    field = [season_manifest["names"][p] for p in old]
    seen = Counter()
    for g in late:
        names = set(g.legacy.values())
        if entry not in names or len(names) != 2 or not names - {entry} <= set(field):
            raise ValueError(f"{g.key}: {sorted(names)} is not the entry against a season player")
        if g.summary.get("harness_commit") != phase["harness"]:
            raise ValueError(f"{g.key}: harness_commit {g.summary.get('harness_commit')!r}, not {phase['harness']}")
        seen[(min(names - {entry}), g.summary["pair_seed"], g.half)] += 1
    want = {(p, s, h) for p in field for s in manifest["seeds"] for h in "ab"}
    if set(seen) != want or set(seen.values()) != {1}:
        raise ValueError(f"the entry's run holds {len(late)} games, expected one each of {len(want)}")
    return field


def game_provenance(raw: RawGame, phase: dict) -> dict:
    signal = provenance.level_bug_signal(raw)
    if signal == "bug" and phase["prompt_version"] != "s1.0":
        raise ValueError(f"{raw.key}: prompts show the level bug, which {phase['prompt_version']} fixed")
    return {"game": raw.id, "phase": phase["id"],
            "harness": {"commit": raw.summary["harness_commit"], "inferred_ref": None,
                        "evidence": "harness_commit recorded in summary.json"},
            "prompt_version": phase["prompt_version"], "level_bug_signal": signal}


def builds(rows: list[dict], player: str) -> list[dict]:
    seen = Counter(r["model_build"] for r in rows if r["player"] == player and r["model_build"])
    return [{"id": b, "calls": n} for b, n in sorted(seen.items())]


def _day(iso: str) -> datetime:
    return datetime.strptime(iso[:10], "%Y-%m-%d")


def limitations(entry_name: str, fixed: dict, refit: dict, names: dict[str, str], field_builds: list[dict],
                played: dict, season_played: dict, eid: str) -> list[dict]:
    frozen = {r["id"]: r["rating"] for r in fixed["players"] if r["id"] != eid}
    moved = {r["id"]: r["rating"] - frozen[r["id"]] for r in refit["players"] if r["id"] != eid}
    far = max(moved, key=lambda p: (abs(moved[p]), p))
    changed = [b["player"] for b in field_builds
               if {x["id"] for x in b["entry_games"]} - {x["id"] for x in b["season"]}]
    days = (_day(played["first_game_utc"]) - _day(season_played["last_game_utc"])).days
    row = next(r for r in fixed["players"] if r["id"] == eid)
    lo, hi = row["ci95"]
    return [
        {"id": "frozen-field",
         "text": f"The field's ratings stay at their {NAME} values, so the {row['games']} new games inform only "
                 f"{entry_name}'s rating, including the games its opponents won or lost against it. refit.json "
                 "refits every game with every rating free.",
         "magnitude": f"largest move of a field rating in the full refit: {abs(moved[far]):.1f} points ({names[far]})"},
        {"id": "opponent-builds",
         "text": f"The opponents were called again {days} days after the season. Where a provider served a different "
                 "build behind the same model id, that opponent is not exactly the player the season rated.",
         "magnitude": f"{len(changed)} of {len(field_builds)} decision-model opponents answered with a build the "
                      "season did not see" + (f" ({', '.join(names[p] for p in changed)})" if changed else "")},
        {"id": "ten-seeds",
         "text": f"As in the season, only {fixed['method']['bootstrap']['seeds']} seed pairs, so the entry's interval "
                 "and rank range are wide.",
         "magnitude": f"95% CI {lo:.1f} to {hi:.1f} ({hi - lo:.1f} points wide); rank range among the "
                      f"{len(fixed['players'])} players {row['rank_range95'][0]}–{row['rank_range95'][1]}"},
    ]


def export_late(runs: Path, entry: str, season: Path, assets: Path, out: Path | None = None, jobs: int = 4,
                log: Callable[[str], None] = print, readme: Path | None = None) -> dict:
    """Write results/<season>/late-entries/<id>/ (``out``), the late-entry schema next to it, and the entry's
    release assets (``assets``). ``runs`` holds the season's run folder and the entry's; ``season`` is the published
    results/<season>/ folder, which is read and never written. ``readme``, when given, gets its leaderboard block
    rewritten with the entry in it."""
    spec = ENTRIES[entry]
    eid = player_id(entry)
    out = out or season / LATE / eid
    tour, _, specs = load(runs)
    late_dir = runs / spec["run_dir"]
    late = sorted(iter_games(late_dir), key=lambda g: g.id)
    manifest = json.loads((late_dir / "manifest.json").read_text(encoding="utf-8"))
    season_manifest = json.loads((runs / RAW_DIR_NAME / "manifest.json").read_text(encoding="utf-8"))
    field = check_run(late, manifest, season_manifest, entry, spec["phase"])
    specs.update(P.harness_specs(manifest))
    ratings_path = season / "ratings.json"
    published = json.loads(ratings_path.read_text(encoding="utf-8"))
    season_players = json.loads((season / "players.json").read_text(encoding="utf-8"))
    entrants = [p for p in field if PLAYERS[p][2] == "decision-model"]
    season_games, entry_games = bt.load_games(runs / RAW_DIR_NAME), bt.load_games(late_dir)
    fixed = fixed_field(field, entrants, season_games, entry, entry_games, published)
    refit = ratingsdoc.compute(season_games + entry_games, field + [entry], entrants + [entry], HOUSE)
    rating = {r["id"]: r["rating"] for r in fixed["players"]}
    log(f"[pokejev] export-late: {len(late)} games of {eid}; rated {rating[eid]:.1f} against the frozen field")

    meta = spec["phase"]
    phase = {"id": meta["id"], "name": meta["name"], "games_played": len(late), "net_games": len(late),
             "harness": meta["harness"], "recorded": True, "prompt_version": meta["prompt_version"],
             "notes": meta["notes"]}
    prov_rows = sorted((game_provenance(g, phase) for g in late), key=lambda r: r["game"])
    prov = {r["game"]: r for r in prov_rows}
    gaps = G.upset_gaps(late, rating)
    names = asset_names(eid)
    if assets.exists():
        shutil.rmtree(assets)
    stage = assets / ".stage"
    for d in ("replays", "prompts", "decisions"):
        (stage / d).mkdir(parents=True)
    V = validators()
    rows: list[dict] = []
    ids = [g.id for g in late]
    schedule = [player_id(manifest["names"][p]) for p in manifest["players"]]
    field_facts = (protocol.parse(protocol_lines(g.spectator)) for g in tour)
    with ProcessPoolExecutor(max_workers=max(1, jobs)) as pool:
        raw_job = pool.submit(rawasset.write, assets / names["raw"], runs, [spec["run_dir"]])
        cards = stats.player_stats(_pass(late, prov, gaps, stage, rows, log, max(1, min(NODE_WORKERS, jobs)), V,
                                         asset_names=names, display={entry: spec["name"]}),
                                   rating, schedule, field_facts)
        packs = [pool.submit(_pack_folder, "replays", str(stage), str(assets / names["replays"])),
                 pool.submit(_pack_folder, "prompts", str(stage), str(assets / names["prompts"])),
                 pool.submit(_pack_decisions, str(stage), ids, str(assets / names["decisions"]))]
        golden_report = goldens.build_all(late, stage / "goldens", jobs=jobs)
        first = stage / "goldens" / f"{late[0].id}.json"
        _schema_check(V["golden"], json.loads(first.read_text(encoding="utf-8")), f"goldens/{first.name}")
        goldens.pack(stage / "goldens", assets / names["goldens"])
        raw_report = raw_job.result()
        for j in packs:
            j.result()
    log("[pokejev] export-late: assets packed")

    decisions = list(iter_decision_rows(stage, ids))
    kinds = {player_id(p): PLAYERS[p][2] for p in field} | {eid: spec["kind"]}
    ident = P.identity(entry, specs[entry], [d for d in decisions if d["player"] == eid],
                       (spec["name"], spec["role"], spec["kind"]))
    players_doc = P.build([ident], {eid: cards[eid]})
    matrix_doc = matrix.build([r["id"] for r in fixed["players"]], rows, only=eid)
    prov_doc = {"schema": "pokejev.provenance/1", "season": SEASON, "history_note": provenance.HISTORY_NOTE,
                "phases": [phase], "games": prov_rows}
    season_builds = {p["id"]: (p["model"] or {}).get("builds", []) for p in season_players["players"]}
    field_builds = [{"player": player_id(p), "season": season_builds[player_id(p)],
                     "entry_games": builds(decisions, player_id(p))} for p in entrants]
    counts = {"games": len(rows), "decisions": len(decisions), "goldens": golden_report["games"],
              "raw_files": raw_report["files"]}
    asset_rows = [{"name": names[k], "bytes": (assets / names[k]).stat().st_size,
                   "sha256": A.sha256_file(assets / names[k]), "contents": asset_contents(k, counts, spec["run_dir"])}
                  for k in ("replays", "prompts", "decisions", "goldens", "raw")]
    A.write_sha256sums(assets, [a["name"] for a in asset_rows])
    shutil.rmtree(stage)
    t = S.totals(rows, decisions, kinds)
    totals = {**{k: v for k, v in t.items() if k != "sim_wall_hours"},
              "entry_api_cost_usd": G.money(d["cost_usd"] for d in decisions if d["player"] == eid),
              "sim_wall_hours": t["sim_wall_hours"]}
    starts = sorted(r["started_at"] for r in rows)
    played = {"first_game_utc": starts[0], "last_game_utc": starts[-1]}
    season_doc = json.loads((season / "season.json").read_text(encoding="utf-8"))
    display = {p["id"]: p["name"] for p in season_players["players"]} | {eid: spec["name"]}
    entry_doc = {
        "schema": "pokejev.late-entry/1", "season": SEASON, "id": eid, "name": spec["name"], "status": "final",
        "format": FORMAT,
        "rated_against": {"ratings": f"results/{SEASON}/ratings.json", "sha256": A.sha256_file(ratings_path),
                          "field": [r["id"] for r in published["players"]], "games": published["games"]},
        "played": played,
        "seeds": {"pairs": sorted({r["pair_seed"] for r in rows}), "derivation": SEED_DERIVATION,
                  "namespace": SEED_NAMESPACE},
        "simulator": dict(SIMULATOR),
        "harness": {"repo": REPO_URL, "phases": [phase], "prompt_versions": [phase["prompt_version"]],
                    "open_book": all(g.summary["open_book"] for g in late),
                    "decision_question": {"type": "choice", "instructions": DECISION_INSTRUCTIONS}},
        "foul_play": dict(FOUL_PLAY),
        "totals": totals,
        "field_builds": field_builds,
        "assets": asset_rows,
        "licenses": S.LICENSES,
        "citation": S.CITATION,
        "limitations": limitations(spec["name"], fixed, refit, display, field_builds, played, season_doc["played"],
                                   eid),
    }
    _schema_check(late_validators()["late-entry"], entry_doc, "entry.json")
    for name, doc in (("players", players_doc), ("ratings", fixed), ("ratings", refit), ("matrix", matrix_doc),
                      ("provenance", prov_doc)):
        _schema_check(V[name], doc, f"{eid} {name}")
    for row in rows:
        _schema_check(V["game"], row, f"games row {row['id']}")

    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    for name, doc in (("entry", entry_doc), ("players", players_doc), ("ratings", fixed), ("refit", refit),
                      ("matrix", matrix_doc), ("provenance", prov_doc)):
        A.write_json(out / f"{name}.json", doc)
    A.write_jsonl(out / "games.jsonl", rows)
    write_schemas(out.parent / "schema", late_documents())
    (out / "README.md").write_text(entry_readme(entry_doc, fixed, refit, players_doc, display), encoding="utf-8")
    if readme is not None and readme.exists():
        text = readme.read_text(encoding="utf-8")
        if docs.BLOCK[0] in text:
            readme.write_text(docs.replace_block(text, docs.readme_block(season)), encoding="utf-8")
    log(f"[pokejev] export-late: wrote {out}")
    return {"games": len(rows), "assets": asset_rows, "goldens": golden_report, "rating": rating[eid]}


def late_validators() -> dict[str, jsonschema.Draft202012Validator]:
    return {name: jsonschema.Draft202012Validator(doc, format_checker=jsonschema.FormatChecker())
            for name, doc in late_documents().items()}


def _kinds(eid: str, kind: str) -> dict[str, str]:
    return {player_id(p): k for p, (_, _, k) in PLAYERS.items()} | {eid: kind}


def _table(fixed: dict, refit: dict, display: dict[str, str], kinds: dict[str, str], eid: str) -> str:
    new = {r["id"]: r for r in refit["players"]}
    lines = ["| Rank | Player | Kind | Rating | 95% CI | Rank range | W–L | Full refit | Change |",
             "|---:|---|---|---:|---|---|---|---:|---:|"]
    for r in fixed["players"]:
        lo, hi = r["rank_range95"]
        name = f"**{display[r['id']]}** (late entry)" if r["id"] == eid else display[r["id"]]
        change = new[r["id"]]["rating"] - r["rating"]
        lines.append(f"| {r['rank']} | {name} | {KIND[kinds[r['id']]]} | {r['rating']:.1f} | {_ci(*r['ci95'])} | "
                     f"{lo}–{hi} | {r['wins']}–{r['games'] - r['wins']} | {new[r['id']]['rating']:.1f} | "
                     f"{change:+.1f} |")
    return "\n".join(lines)


def entry_readme(entry: dict, fixed: dict, refit: dict, players: dict, display: dict[str, str]) -> str:
    eid, name = entry["id"], entry["name"]
    me = players["players"][0]
    kinds = _kinds(eid, me["kind"])
    row = next(r for r in fixed["players"] if r["id"] == eid)
    models = [r for r in fixed["players"] if kinds[r["id"]] == "decision-model"]
    model_rank = next(i for i, r in enumerate(models, 1) if r["id"] == eid)
    t, phase = entry["totals"], entry["harness"]["phases"][0]
    pairs = entry["seeds"]["pairs"]
    build_ids = ", ".join(f"`{b['id']}`" for b in me["model"]["builds"])
    lo, hi = row["ci95"]
    rlo, rhi = row["rank_range95"]
    new = {r["id"]: r["rating"] for r in refit["players"]}
    moved = {r["id"]: abs(new[r["id"]] - r["rating"]) for r in fixed["players"] if r["id"] != eid}
    far = max(moved, key=lambda p: (moved[p], p))
    assets = "\n".join(f"| `{a['name']}` | {a['bytes']:,} | `{a['sha256'][:16]}…` | {a['contents']} |"
                       for a in entry["assets"])
    lims = "\n".join(f"- **{lim['id']}.** {lim['text']} Size: {lim['magnitude']}." for lim in entry["limitations"])
    reps = fixed["method"]["bootstrap"]["reps"]
    n_field = len(entry["rated_against"]["field"])
    anchor = fixed["method"]["anchor"]
    return f"""# {NAME} late entry: {name}

{name} (`{me['model']['provider_slug']}`, build {build_ids}) was released after {NAME} was played. It joins as a
late entry: it played each of the season's {n_field} players on the season's {len(pairs)} seed pairs
({pairs[0]}–{pairs[-1]}), once with each team, and is rated against the season's frozen field. The season's own
files are unchanged, and its table, ranks and findings stand as published.

The {t['games']} games were played from {_utc(entry['played']['first_game_utc'])} to
{_utc(entry['played']['last_game_utc'])} (game start times) at the harness commit of the season's final phase
(`{phase['harness']}`), with prompt version {phase['prompt_version']}, the season's simulator commit and the same
Decisions API question: {name} was appended to a copy of the season's run folder, so the harness scheduled exactly
its games. They made {t['model_calls']:,} model calls over {t['decisions']:,} decisions.

This folder is written by `pokejev export-late` and checked by `pokejev verify-late`. Nothing in it is edited by
hand.

## Rating

{name} is rated **{row['rating']:.1f}** (95% CI {_ci(lo, hi)}). Among the season's players it would rank
{row['rank']} of {len(fixed['players'])} (95% rank range {rlo}–{rhi}); among the {len(models)} decision models it would
rank {model_rank}.

{_table(fixed, refit, display, kinds, eid)}

Every season rating is held at its value in `results/{SEASON}/ratings.json` (sha256
`{entry['rated_against']['sha256'][:16]}…`), on the same Elo scale with {display[anchor['player']]} at
{anchor['rating']:.0f}. {name}'s rating is the Bradley–Terry fit of its own games against those ratings, with the
season's weak prior. Its interval repeats the season's {reps:,} seed-bootstrap draws: each draw refits the season
exactly as it was published and fits {name} against that refit on its games from the same seeds, so the interval
carries the field's uncertainty as well as its own. `ratings.json` is the season's table with {name} inserted: the
field's ratings, intervals, records and pairwise gaps are the season's, while ranks, rank ranges, field-relative
intervals and first-place counts are recounted over {len(fixed['players'])} players.

The last two columns are the transparency check, `refit.json`: one fit of all {refit['games']:,} games with every
rating free. It would put {name} at {new[eid]:.1f} and move no field rating by more than {moved[far]:.1f} points
({display[far]}). It is not the rating of record.

## Files

| File | What it holds |
|---|---|
| `entry.json` | The entry's manifest: what it was rated against, seeds, simulator and harness, totals, the builds each opponent answered with, limitations, and the release assets pinned by sha256 (schema: `../schema/late-entry.schema.json`) |
| `players.json` | Who {name} is (model, builds) and its per-player statistics; signature moves and Pokémon shares compare it with every player in the season and in these games |
| `ratings.json` | The season's ratings with {name} inserted and the field held fixed: intervals, rank ranges, pairwise gaps, ties and the leave-one-seed-out refits |
| `refit.json` | The transparency check: a full Bradley–Terry refit of all {refit['games']:,} games |
| `matrix.json` | Head-to-head results of {name} against each of the {n_field} season players |
| `games.jsonl` | One row per game ({t['games']} rows, sorted by id) |
| `provenance.json` | For every game: the harness phase, its recorded commit and the prompt version |

Every file except `entry.json` uses the season's schemas in `results/{SEASON}/schema/`.

## Release assets

Published with the data tag, not in git. `SHA256SUMS` lists the same checksums.

| Asset | Bytes | sha256 | Contents |
|---|---:|---|---|
{assets}

## Reproduce

Rebuild every file here, and every asset, from the season's raw asset and this entry's. Run the setup in the
repository README first (`./scripts/setup_sim.sh` and `uv sync`):

```bash
mkdir -p runs
zstd -dc {G.RAW_ASSET} | tar -xf - -C runs
zstd -dc {asset_names(eid)['raw']} | tar -xf - -C runs
uv run pokejev export-late --entry {eid} --runs runs --out /tmp/{eid} --assets /tmp/{eid}-assets
diff -r /tmp/{eid} results/{SEASON}/{LATE}/{eid}
```

`uv run pokejev verify-late --entry {eid} --rebuild` does the same with the assets in `dist/{SEASON}/` and
`dist/{SEASON}-{eid}/`, and also checks every file against its schema, the field against the season's ratings.json,
and the invariants the exporter guarantees.

## Licence

As for the season: this folder and the release assets are licensed CC BY 4.0 (`LICENSE-DATA`), except the model
answers inside the raw asset, which are published for verification only under their providers' terms
(`THIRD_PARTY.md`). The models' decisions are AI-generated. PokeJev is independent and is not affiliated with or
endorsed by Google, OpenRouter or any other model provider.

## Limitations

The season's limitations apply here too (`results/{SEASON}/season.json`). Specific to this entry:

{lims}
"""


def load_late(out: Path) -> dict:
    docs = {name: json.loads((out / f"{name}.json").read_text(encoding="utf-8")) for name in DOCS}
    docs["games"] = read_jsonl(out / "games.jsonl")
    return docs


def check_late(rep: Report, season: Path, out: Path, docs: dict, V: dict) -> None:
    """Schemas, and the invariants the committed files show: the games are the entry against every season player on
    every seed pair and half; the field's rows and pairwise gaps equal the season's ratings.json, whose sha256
    entry.json pins; ranks, anchor and fits; matrix, players, provenance and totals agree with the games."""
    rep.section("late entry: schemas")
    for name, doc in late_documents().items():
        path = out.parent / "schema" / f"{name}.schema.json"
        rep.check(path.exists() and json.loads(path.read_text(encoding="utf-8")) == doc,
                  f"{path}: differs from the schema pokejev.export.schema generates")
    _validate(rep, late_validators()["late-entry"], docs["entry"], "entry.json")
    for name in ("players", "ratings", "matrix", "provenance"):
        _validate(rep, V[name], docs[name], f"{name}.json")
    _validate(rep, V["ratings"], docs["refit"], "refit.json")
    for i, row in enumerate(docs["games"]):
        _validate(rep, V["game"], row, f"games.jsonl row {i}")

    rep.section("late entry: invariants")
    entry, games, fixed, refit = docs["entry"], docs["games"], docs["ratings"], docs["refit"]
    eid = entry["id"]
    published_path = season / "ratings.json"
    published = json.loads(published_path.read_text(encoding="utf-8"))
    rep.check(A.sha256_file(published_path) == entry["rated_against"]["sha256"],
              "entry.json: rated_against.sha256 is not the season's ratings.json")
    field = [r["id"] for r in published["players"]]
    rep.check(entry["rated_against"]["field"] == field and entry["rated_against"]["games"] == published["games"],
              "entry.json: rated_against does not list the season's field and games")
    ids = [g["id"] for g in games]
    rep.check(ids == sorted(ids) and len(set(ids)) == len(ids), "games.jsonl: ids not unique and sorted")
    pairs = entry["seeds"]["pairs"]
    seen = Counter()
    for g in games:
        sides = {g["p1"]["player"], g["p2"]["player"]}
        if rep.check(g["set"] == "tournament" and eid in sides and len(sides) == 2 and sides - {eid} <= set(field),
                     f"{g['id']}: not the entry against a season player"):
            seen[(min(sides - {eid}), g["pair_seed"], g["half"])] += 1
        rep.check(g["winner"] in ("p1", "p2") and g[g["winner"]]["player"] == g["winner_player"],
                  f"{g['id']}: winner and winner_player disagree")
    rep.check(set(seen) == {(p, s, h) for p in field for s in pairs for h in "ab"} and set(seen.values()) == {1},
              f"games.jsonl: {len(games)} games, expected one per season player, seed pair and half")
    halves = defaultdict(dict)
    for g in games:
        halves[(g["matchup"], g["pair_seed"])][g["half"]] = g
    for (m, seed), h in sorted(halves.items()):
        if rep.check(set(h) == {"a", "b"}, f"{m} seed {seed}: halves {sorted(h)}"):
            a, b = h["a"], h["b"]
            rep.check(a["seeds"] == b["seeds"] and a["p1"]["player"] == b["p2"]["player"]
                      and a["p2"]["player"] == b["p1"]["player"] and not a["swapped"] and b["swapped"],
                      f"{m} seed {seed}: halves a and b do not share seeds with the seats swapped")
    wins = Counter(g["winner_player"] for g in games)
    me = docs["players"]["players"]
    if rep.check(len(me) == 1 and me[0]["id"] == eid, "players.json: must hold the entry alone"):
        rep.check(me[0]["stats"]["record"]["wins"] == wins[eid] and me[0]["stats"]["record"]["games"] == len(games),
                  f"players.json: record differs from games.jsonl ({wins[eid]} wins in {len(games)} games)")
    rows = fixed["players"]
    season_rows = {r["id"]: r for r in published["players"]}
    rep.check(sorted(r["id"] for r in rows) == sorted(field + [eid]), "ratings.json: not the field plus the entry")
    rep.check([r["rank"] for r in rows] == list(range(1, len(rows) + 1)), "ratings.json: ranks are not 1..n")
    rep.check(all(a["rating"] >= b["rating"] for a, b in zip(rows, rows[1:])), "ratings.json: not in rating order")
    rep.check(all(r["ci95"][0] <= r["rating"] <= r["ci95"][1] for r in rows), "ratings.json: a rating outside its CI")
    rep.check(sum(r["fits_first"] for r in rows) == fixed["method"]["bootstrap"]["reps"],
              "ratings.json: fits_first does not sum to the bootstrap reps")
    rep.check(fixed["method"]["anchor"] == published["method"]["anchor"]
              and fixed["method"]["bootstrap"] == published["method"]["bootstrap"],
              "ratings.json: anchor or bootstrap differs from the season's")
    for r in rows:
        if r["id"] in season_rows:
            s = season_rows[r["id"]]
            rep.check((r["rating"], r["ci95"], r["games"], r["wins"]) == (s["rating"], s["ci95"], s["games"], s["wins"]),
                      f"ratings.json {r['id']}: the field's rating, interval or record differs from the season's")
        else:
            rep.check(r["games"] == len(games) and r["wins"] == wins[eid], "ratings.json: the entry's record")
    for a, row in published["pairwise"].items():
        for b, cell in row.items():
            rep.check(fixed["pairwise"].get(a, {}).get(b) == cell, f"ratings.json: pairwise {a} over {b} differs")
    rep.check(sorted(r["id"] for r in refit["players"]) == sorted(field + [eid])
              and refit["games"] == published["games"] + len(games), "refit.json: not every game and player")
    cells = docs["matrix"]["cells"]
    rep.check(len(cells) == len(field) and all(eid in (c["a"], c["b"]) and c["games"] == 2 * len(pairs)
                                               and set(c["game_ids"]) <= set(ids) for c in cells),
              "matrix.json: not one full cell per season player")
    prov = {r["game"]: r for r in docs["provenance"]["games"]}
    rep.check(len(prov) == len(docs["provenance"]["games"]) == len(games) and set(prov) == set(ids),
              "provenance.json: does not list every game exactly once")
    phases = {p["id"]: p for p in docs["provenance"]["phases"]}
    rep.check(entry["harness"]["phases"] == docs["provenance"]["phases"], "entry.json and provenance.json phases differ")
    for g in games:
        p = prov.get(g["id"])
        if p:
            rep.check(p["phase"] == g["harness"]["phase"]
                      and p["harness"]["commit"] == g["harness"]["commit"] == phases.get(p["phase"], {}).get("harness")
                      and p["prompt_version"] == g["harness"]["prompt_version"]
                      and not (p["level_bug_signal"] == "bug" and p["prompt_version"] != "s1.0"),
                      f"{g['id']}: games row and provenance.json disagree")
    t = entry["totals"]
    sides_cost = G.money(g[s]["cost_usd"] for g in games for s in ("p1", "p2"))
    rep.check(t["games"] == len(games) and abs(t["api_cost_usd"] - sides_cost) <= 1e-6 * 2 * len(games),
              "entry.json: totals differ from games.jsonl")


def check_late_assets(rep: Report, docs: dict, assets: Path, V: dict) -> None:
    rep.section("late entry: release assets")
    eid = docs["entry"]["id"]
    names = asset_names(eid)
    listed = {a["name"]: a for a in docs["entry"]["assets"]}
    rep.check(set(listed) == set(names.values()), "entry.json: does not list the entry's five assets")
    sums = {}
    if rep.check((assets / "SHA256SUMS").exists(), f"{assets}/SHA256SUMS is missing"):
        for line in (assets / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
            digest, name = line.split("  ", 1)
            sums[name] = digest
    for name, a in listed.items():
        path = assets / name
        if rep.check(path.exists(), f"asset {name} is missing"):
            digest = A.sha256_file(path)
            rep.check(digest == a["sha256"] and path.stat().st_size == a["bytes"],
                      f"asset {name}: sha256 or size differs from entry.json")
            rep.check(sums.get(name) == digest, f"asset {name}: SHA256SUMS differs")
    rep.check(set(sums) == set(listed), "SHA256SUMS and entry.json list different assets")
    rows = {g["id"]: g for g in docs["games"]}
    rep.check(all(g["replay"]["asset"] == names["replays"] and g["prompts"]["asset"] == names["prompts"]
                  and g["raw"]["asset"] == names["raw"] for g in docs["games"]), "games.jsonl: rows name other assets")
    _check_documents(rep, assets / names["replays"], "replays", rows, "replay", V)
    _check_documents(rep, assets / names["prompts"], "prompts", rows, "prompts", V)
    _check_decisions(rep, assets / names["decisions"], assets / names["replays"], rows, V)
    _check_goldens(rep, assets / names["goldens"], set(rows), V)
    for name in listed:
        if (assets / name).exists():
            _scan_secrets(rep, assets / name)


def _extract(asset: Path, runs: Path) -> None:
    with asset.open("rb") as fh, zstandard.ZstdDecompressor().stream_reader(fh) as zr:
        with tarfile.open(fileobj=zr, mode="r|") as tar:
            tar.extractall(runs, filter="data")


def rebuild_late(rep: Report, season: Path, entry: str, out: Path, assets: Path, season_assets: Path,
                 jobs: int) -> None:
    """Extract the season's raw asset and the entry's into a temporary runs/ folder, export the entry again and
    compare every file and asset byte for byte."""
    rep.section("late entry: rebuild from the raw assets")
    eid = player_id(entry)
    tmp = Path(tempfile.mkdtemp(prefix="pokejev-verify-late-"))
    try:
        runs = tmp / "runs"
        runs.mkdir()
        _extract(season_assets / G.RAW_ASSET, runs)
        _extract(assets / asset_names(eid)["raw"], runs)
        export_late(runs, entry, season, tmp / "assets", out=tmp / LATE / eid, jobs=jobs, log=lambda line: None)
        compare_trees(rep, out, tmp / LATE / eid, "late entry")
        compare_trees(rep, out.parent / "schema", tmp / LATE / "schema", "late-entry schema")
        for name in list(asset_names(eid).values()) + ["SHA256SUMS"]:
            rep.check(A.sha256_file(assets / name) == A.sha256_file(tmp / "assets" / name), f"asset {name} differs")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def verify_late(season: Path, entry: str, assets: Path | None = None, season_assets: Path | None = None,
                rebuild: bool = False, jobs: int = 4, log: Callable[[str], None] = print) -> Report:
    """Check a late entry's folder (and, given its assets, the assets; with rebuild, a re-export from the season's
    raw asset and the entry's). An empty problem list means it verified."""
    rep = Report(log)
    V = validators()
    out = season / LATE / player_id(entry)
    docs = load_late(out)
    rep.check(docs["entry"]["id"] == player_id(entry) and docs["entry"]["season"] == SEASON,
              f"entry.json: id {docs['entry']['id']!r} of {docs['entry']['season']!r}")
    check_late(rep, season, out, docs, V)
    if assets is not None:
        check_late_assets(rep, docs, assets, V)
        if rebuild and season_assets is not None:
            rebuild_late(rep, season, entry, out, assets, season_assets, jobs)
    return rep
