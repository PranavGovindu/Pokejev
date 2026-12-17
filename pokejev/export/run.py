"""pokejev export: a season's run folders -> results/<season>/ and the release assets (see
results/season-1/README.md).

Season 1 reads runs/tournament-ourbot/ (the 1,820 rated games, manifest.json, errors.jsonl and report/) and
runs/ourbot-llm/<model>/ (the 20 exhibition games). Every published number is computed here from those
folders; season1.py only names the players and documents the run order. The output is byte-identical from
run to run: fixed key order, sorted rows and deterministic archives.

Steps: provenance and ratings from the summaries; one pass per game set that replays every input log on the
pinned simulator (log_index), narrates it, parses the protocol, flags the decisions and writes each game's
replay, prompts and decision rows to a staging folder while the per-player statistics accumulate; then the
release assets are packed in parallel and season.json pins them by sha256."""
from __future__ import annotations

import json
import shutil
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Callable, Iterable, Iterator

from .. import ratings as bt
from . import assets as A
from . import awards, decisions, docs, flags, goldens, limitations, matrix, protocol, provenance, rawasset, ratingsdoc, replay
from . import games as G
from . import players as P
from . import season as S
from . import stats
from .ids import player_id
from .logindex import iter_indices, protocol_lines
from .narration import narrate_games
from .raw import RawGame, iter_games
from .schema import write as write_schemas
from .season1 import EXHIBITION, EXHIBITION_DIR_NAME, HIGHLIGHTS, PLAYERS, RAW_DIR_NAME
from .verify import validators

SIDES = ("p1", "p2")
NODE_WORKERS = 2


def load(runs: Path) -> tuple[list[RawGame], list[RawGame], dict[str, str]]:
    """Tournament games, exhibition games (each sorted by id) and every player's harness spec."""
    tdir = runs / RAW_DIR_NAME
    tour = sorted(iter_games(tdir), key=lambda g: g.id)
    specs = P.harness_specs(json.loads((tdir / "manifest.json").read_text(encoding="utf-8")))
    exh = []
    for d in sorted((runs / EXHIBITION_DIR_NAME).iterdir()) if (runs / EXHIBITION_DIR_NAME).exists() else []:
        if (d / "manifest.json").exists():
            exh += iter_games(d, "exhibition", f"{EXHIBITION_DIR_NAME}/{d.name}")
            specs.update(P.harness_specs(json.loads((d / "manifest.json").read_text(encoding="utf-8"))))
    return tour, sorted(exh, key=lambda g: g.id), specs


def _schema_check(v, doc, where: str) -> None:
    """Raise on the first schema error, so an export never writes a document its schema rejects."""
    if err := min(v.iter_errors(doc), key=lambda e: list(map(str, e.absolute_path)), default=None):
        raise ValueError(f"{where} fails its schema: {err.message[:200]} at /{'/'.join(map(str, err.absolute_path))}")


def _pass(games: list[RawGame], prov: dict[str, dict], gaps: dict[str, float | None], stage: Path,
          rows_out: list[dict], log: Callable[[str], None], workers: int, V: dict,
          asset_names: dict[str, str] = G.ASSETS, display: dict[str, str] | None = None) -> Iterator[dict]:
    """Export each game to the staging folder and yield the input stats.player_stats reads. The first game's
    replay, prompts and decision rows are checked against their schemas before anything is written (verify
    checks every file). asset_names names the assets the games rows point to; display names players the season
    does not list (harness name -> display name) for the narration."""
    for n, (raw, (gid, index), (nid, narration)) in enumerate(
            zip(games, iter_indices(games, workers), narrate_games(games, workers, display)), 1):
        raw = replace(raw)
        if not gid == nid == raw.id:
            raise RuntimeError(f"{raw.key}: replay index and narration out of step ({gid}, {nid})")
        rows, prompts = decisions.build(raw, index)
        facts = protocol.parse(protocol_lines(raw.spectator))
        flags.annotate(rows, prompts, facts)
        p = prov[raw.id]
        replay_doc = replay.build_replay(raw, rows, facts, narration, p["prompt_version"])
        prompts_doc = replay.build_prompts(raw, prompts)
        if n == 1:
            _schema_check(V["replay"], replay_doc, f"replays/{raw.id}.json")
            _schema_check(V["prompts"], prompts_doc, f"prompts/{raw.id}.json")
            for r in rows:
                _schema_check(V["decision"], r, f"decision {r['game']}/{r['side']}/{r['seq']}")
        replay_bytes, prompts_bytes = replay.dumps(replay_doc), replay.dumps(prompts_doc)
        (stage / "replays" / f"{raw.id}.json").write_bytes(replay_bytes)
        (stage / "prompts" / f"{raw.id}.json").write_bytes(prompts_bytes)
        with (stage / "decisions" / f"{raw.id}.jsonl").open("wb") as fh:
            for r in sorted(rows, key=lambda r: (r["side"], r["seq"])):
                fh.write(replay.dumps(r))
        side_stats = {s: stats.side_stats([r for r in rows if r["side"] == s], facts, s) for s in SIDES}
        gap = gaps[raw.id]
        row = G.build(raw, rows, side_stats, stats.game_stats(facts, gap), p, gap,
                      A.sha256_bytes(replay_bytes), A.sha256_bytes(prompts_bytes), asset_names)
        rows_out.append(row)
        if n % 200 == 0:
            log(f"[pokejev] export: {n}/{len(games)} {raw.set} games")
        yield {"id": raw.id, "players": raw.players, "winner": raw.summary["winner_side"],
               "turns": raw.summary["turns"], "started_at": row["started_at"], "decisions": rows,
               "prompts": prompts, "facts": facts}


def iter_decision_rows(stage: Path, ids: Iterable[str]) -> Iterator[dict]:
    for gid in ids:
        for line in (stage / "decisions" / f"{gid}.jsonl").read_text(encoding="utf-8").splitlines():
            yield json.loads(line)


def _pack_folder(folder: str, stage: str, dest: str) -> None:
    src = Path(stage) / folder
    with A.TarZstWriter(Path(dest)) as tw:
        for f in sorted(src.iterdir()):
            tw.add(f"{folder}/{f.name}", f.read_bytes())


def _pack_decisions(stage: str, ids: list[str], dest: str) -> None:
    with Path(dest).open("wb") as raw, A._compressor().stream_writer(raw, closefd=False) as zw:
        for gid in ids:
            zw.write((Path(stage) / "decisions" / f"{gid}.jsonl").read_bytes())


def _raw_asset(runs: str, dest: str) -> dict:
    return rawasset.write(Path(dest), Path(runs), [RAW_DIR_NAME, EXHIBITION_DIR_NAME])


def _goldens(games: list[RawGame], stage: Path, dest: Path, jobs: int, V: dict) -> dict:
    report = goldens.build_all(games, stage / "goldens", jobs=jobs)
    first = stage / "goldens" / f"{games[0].id}.json"
    _schema_check(V["golden"], json.loads(first.read_text(encoding="utf-8")), f"goldens/{first.name}")
    goldens.pack(stage / "goldens", dest)
    return report


def export(runs: Path, out: Path, assets: Path, jobs: int = 4, log: Callable[[str], None] = print,
           readme: Path | None = None) -> dict:
    """Write results/<season>/ to ``out`` and the release assets to ``assets``; ``readme``, when given, gets its
    Season 1 block rewritten from the export."""
    tour, exh, specs = load(runs)
    every = sorted(tour + exh, key=lambda g: g.id)
    tdir = runs / RAW_DIR_NAME

    prov_doc = provenance.build(every, tdir / "errors.jsonl")
    prov = {r["game"]: r for r in prov_doc["games"]}
    manifest = json.loads((tdir / "manifest.json").read_text(encoding="utf-8"))
    legacy = [manifest["names"][p] for p in manifest["players"]]
    entrants = [p for p in legacy if PLAYERS[p][2] == "decision-model"]
    schedule = [player_id(p) for p in legacy]
    ratings = ratingsdoc.compute(bt.load_games(tdir), legacy, entrants)
    published = {p["id"]: p["rating"] for p in ratings["players"]}
    gaps = G.upset_gaps(every, published)
    log(f"[pokejev] export: {len(tour)} tournament and {len(exh)} exhibition games; ratings fitted")

    if assets.exists():
        shutil.rmtree(assets)
    stage = assets / ".stage"
    for d in ("replays", "prompts", "decisions"):
        (stage / d).mkdir(parents=True)
    names = {"replays": G.REPLAYS_ASSET, "prompts": G.PROMPTS_ASSET, "decisions": G.DECISIONS_ASSET,
             "raw": G.RAW_ASSET, "goldens": G.GOLDENS_ASSET}
    with ProcessPoolExecutor(max_workers=max(1, jobs)) as pool:
        raw_job = pool.submit(_raw_asset, str(runs), str(assets / G.RAW_ASSET))
        rows_t: list[dict] = []
        rows_e: list[dict] = []
        node = max(1, min(NODE_WORKERS, jobs))
        V = validators()
        stats_t = stats.player_stats(_pass(tour, prov, gaps, stage, rows_t, log, node, V), published, schedule)
        stats_e = stats.player_stats(_pass(exh, prov, gaps, stage, rows_e, log, node, V), published) if exh else {}
        ids = [g.id for g in every]
        pack_jobs = [pool.submit(_pack_folder, "replays", str(stage), str(assets / G.REPLAYS_ASSET)),
                     pool.submit(_pack_folder, "prompts", str(stage), str(assets / G.PROMPTS_ASSET)),
                     pool.submit(_pack_decisions, str(stage), ids, str(assets / G.DECISIONS_ASSET))]
        golden_report = _goldens(tour, stage, assets / G.GOLDENS_ASSET, jobs, V)
        raw_report = raw_job.result()
        for j in pack_jobs:
            j.result()
    log("[pokejev] export: assets packed")

    kinds = {}
    compact = defaultdict(list)
    for d in iter_decision_rows(stage, ids):
        compact[d["player"]].append({k: d[k] for k in ("model_build", "forced", "cost_usd", "tokens_in")})
    tour_ids = [g.id for g in tour]
    identities = {}
    for name in {n for g in every for n in g.legacy.values()}:
        ident = P.identity(name, specs[name], compact[P.player_id(name)])
        identities[ident["id"]] = ident
        kinds[ident["id"]] = ident["kind"]
    order = [p["id"] for p in ratings["players"]]
    players_doc = P.build([identities[i] for i in order], stats_t)
    llms = sorted(pid for pid, i in identities.items() if i["role"] == "exhibition")
    exh_players_doc = P.build([identities[i] for i in llms], stats_e)
    matrix_doc = matrix.build(order, rows_t)
    awards_doc = awards.build(ratings, stats_t, rows_t + rows_e, HIGHLIGHTS)

    counts = {"tournament": len(rows_t), "exhibition": len(rows_e),
              "decisions": sum(1 for _ in iter_decision_rows(stage, ids)),
              "raw_files": raw_report["files"], "home_paths_replaced": raw_report["home_paths_replaced"],
              "goldens": golden_report["games"]}
    asset_rows = [{"name": names[k], "bytes": (assets / names[k]).stat().st_size,
                   "sha256": A.sha256_file(assets / names[k]), "contents": docs.asset_contents(k, counts)}
                  for k in ("replays", "prompts", "decisions", "goldens", "raw")]
    A.write_sha256sums(assets, [a["name"] for a in asset_rows])
    extra = {"aborted_attempts": sum(1 for line in (tdir / "errors.jsonl").read_text(encoding="utf-8").splitlines()
                                     if line.strip()),
             "unavailable_choice_games": sum(1 for g in tour if any("[Unavailable choice]" in e for s in SIDES
                                                                    for e in g.summary[s]["sim_errors"])),
             "simpleheuristics_setup": limitations.setup_usage(iter_decision_rows(stage, tour_ids),
                                                               player_id("SimpleHeuristics"))}
    lims = limitations.build(rows_t, players_doc, ratings, prov_doc, extra)
    totals_rows = [{k: d[k] for k in ("player", "forced", "probabilities", "cost_usd")}
                   for d in iter_decision_rows(stage, tour_ids)]
    season_doc = S.build(rows_t, totals_rows, ratings,
                         {pid: identities[pid] for pid in order}, all(g.summary["open_book"] for g in tour),
                         asset_rows, lims)
    shutil.rmtree(stage)
    errata_doc = S.errata()
    for name, doc, where in (("season", season_doc, "season.json"), ("players", players_doc, "players.json"),
                             ("ratings", ratings, "ratings.json"), ("matrix", matrix_doc, "matrix.json"),
                             ("awards", awards_doc, "awards.json"), ("provenance", prov_doc, "provenance.json"),
                             ("errata", errata_doc, "errata.json"),
                             ("players", exh_players_doc, f"exhibitions/{EXHIBITION}/players.json")):
        _schema_check(V[name], doc, where)
    for row in rows_t + rows_e:
        _schema_check(V["game"], row, f"games row {row['id']}")

    if out.exists():
        for f in out.iterdir():
            if f.name not in docs.KEEP:
                shutil.rmtree(f) if f.is_dir() else f.unlink()
    out.mkdir(parents=True, exist_ok=True)
    A.write_json(out / "season.json", season_doc)
    A.write_json(out / "players.json", players_doc)
    A.write_json(out / "ratings.json", ratings)
    A.write_json(out / "matrix.json", matrix_doc)
    A.write_json(out / "awards.json", awards_doc)
    A.write_json(out / "provenance.json", prov_doc)
    A.write_json(out / "errata.json", errata_doc)
    A.write_jsonl(out / "games.jsonl", rows_t)
    ex = out / "exhibitions" / EXHIBITION
    A.write_jsonl(ex / "games.jsonl", rows_e)
    A.write_json(ex / "players.json", exh_players_doc)
    write_schemas(out / "schema")
    docs.write(out, season_doc, ratings, players_doc, prov_doc)
    if readme is not None and readme.exists():
        text = readme.read_text(encoding="utf-8")
        if docs.BLOCK[0] in text:
            readme.write_text(docs.replace_block(text, docs.readme_block(out)), encoding="utf-8")
    log(f"[pokejev] export: wrote {out}")
    return {"games": len(rows_t) + len(rows_e), "assets": asset_rows, "goldens": golden_report}
