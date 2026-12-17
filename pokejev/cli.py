"""PokeJev CLI: games, pairs, parallel batches, round-robin tournaments, their ratings, the season export and its
late entries."""
from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

from .agents import make_agent
from .game import ROOT, play_game
from .ratings import table, write_report
from .tournament import run_tournament


def _node_major(node: str) -> int:
    try:
        out = subprocess.run([node, "-p", "process.versions.node"], capture_output=True, text=True, timeout=10)
        return int(out.stdout.split(".")[0])
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0


def _node() -> str:
    """POKEJEV_NODE (or the older POKEBENCH_NODE), else node on PATH if >= 22, else the newest nvm-installed Node >= 22."""
    if env := os.environ.get("POKEJEV_NODE") or os.environ.get("POKEBENCH_NODE"):
        return env
    node = shutil.which("node")
    if node and _node_major(node) >= 22:
        return node
    nvm = sorted(Path.home().glob(".nvm/versions/node/v*/bin/node"),
                 key=lambda p: [int(x) for x in p.parent.parent.name[1:].split(".")], reverse=True)
    for cand in nvm:
        if _node_major(str(cand)) >= 22:
            return str(cand)
    sys.exit("Node >= 22.18 is required to run the simulator (try `nvm use`, or set POKEJEV_NODE)")


def _slug(s: str) -> str:
    return "".join(c if c.isalnum() or c in ".-" else "-" for c in s)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="pokejev", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--out", type=Path, default=ROOT / "runs", help="output root (default runs/)")
    common.add_argument("--closed-book", action="store_true", help="omit type-effectiveness hints")
    common.add_argument("--max-cost", type=float, default=1.0, help="abort a game past this API spend in USD")
    common.add_argument("--env-file", type=Path, default=ROOT / ".env", help="file holding OPENROUTER_API_KEY")

    g = sub.add_parser("game", parents=[common], help="play one game")
    g.add_argument("--seed", type=int, required=True, help="pair seed; derives battle and team seeds")
    g.add_argument("--p1", required=True)
    g.add_argument("--p2", required=True)
    g.add_argument("--swap", action="store_true", help="play the swapped half of the pair (p1 gets team A)")

    p = sub.add_parser("pair", parents=[common], help="play both halves of a seed-swapped pair")
    p.add_argument("--seed", type=int, required=True, help="pair seed; derives battle and team seeds")
    p.add_argument("--a", required=True, help="agent spec for player X")
    p.add_argument("--b", required=True, help="agent spec for player Y")

    bt = sub.add_parser("batch", parents=[common], help="play seed-swapped pairs for several seeds in parallel")
    bt.add_argument("--seeds", type=int, nargs="+", required=True, help="one pair seed per pair")
    bt.add_argument("--a", required=True, help="agent spec for player X")
    bt.add_argument("--b", required=True, help="agent spec for player Y")
    bt.add_argument("--jobs", type=int, default=6, help="games to run at once (default 6)")

    t = sub.add_parser("tournament", parents=[common], help="resumable round robin of seed-swapped pairs")
    t.add_argument("--dir", type=Path, required=True, help="tournament folder; rerun with the same args to resume")
    t.add_argument("--players", nargs="+", required=True, help="agent specs")
    t.add_argument("--pairs", type=int, default=10, help="seed-swapped pairs per matchup (default 10)")
    t.add_argument("--seed-base", type=int, default=1000, help="pair seeds are seed-base+1 .. seed-base+pairs")
    t.add_argument("--jobs", type=int, default=6, help="games to run at once (default 6)")
    t.add_argument("--max-total-cost", type=float, default=20.0, help="stop scheduling games past this spend")
    t.add_argument("--max-failures", type=int, default=10, help="stop scheduling after this many failed games in a row")

    r = sub.add_parser("ratings", help="Bradley-Terry ratings, matrix, chart and HTML page for a tournament")
    r.add_argument("--dir", type=Path, required=True)
    r.add_argument("--out", type=Path, help="report folder (default <dir>/report)")
    r.add_argument("--reps", type=int, default=1000, help="bootstrap resamples")
    r.add_argument("--allow-fallbacks", action="store_true", help="build the report even if random fallbacks occurred")

    s = sub.add_parser("summarize", help="per-agent table over every summary.json under a runs folder")
    s.add_argument("--runs", type=Path, default=ROOT / "runs")

    ex = sub.add_parser("export", help="write a season's results/ folder and release assets from its run folders")
    ex.add_argument("--season", default="season-1", choices=["season-1"])
    ex.add_argument("--runs", type=Path, default=ROOT / "runs", help="folder holding the season's run folders")
    ex.add_argument("--out", type=Path, help="results folder (default results/<season>)")
    ex.add_argument("--assets", type=Path, help="release-asset folder (default dist/<season>)")
    ex.add_argument("--jobs", type=int, default=4, help="worker processes (default 4)")

    v = sub.add_parser("verify", help="check an export against its schemas, invariants and release assets")
    v.add_argument("--season", default="season-1", choices=["season-1"])
    v.add_argument("--out", type=Path, help="results folder (default results/<season>)")
    v.add_argument("--assets", type=Path, help="release-asset folder (default dist/<season>; skipped if missing)")
    v.add_argument("--rebuild", action="store_true", help="also re-export from the raw asset and compare every byte")
    v.add_argument("--jobs", type=int, default=4, help="worker processes for --rebuild (default 4)")

    el = sub.add_parser("export-late", help="write a late entry's folder and release assets, rated against a "
                                            "season's frozen field")
    el.add_argument("--season", default="season-1", choices=["season-1"])
    el.add_argument("--entry", required=True, help="the entry's harness name, e.g. gemini-decision-2")
    el.add_argument("--runs", type=Path, default=ROOT / "runs", help="folder holding the season's and the entry's "
                                                                    "run folders")
    el.add_argument("--out", type=Path, help="entry folder (default results/<season>/late-entries/<id>)")
    el.add_argument("--assets", type=Path, help="release-asset folder (default dist/<season>-<id>)")
    el.add_argument("--jobs", type=int, default=4, help="worker processes (default 4)")

    vl = sub.add_parser("verify-late", help="check a late entry against its schemas, the season's ratings and its "
                                            "release assets")
    vl.add_argument("--season", default="season-1", choices=["season-1"])
    vl.add_argument("--entry", required=True, help="the entry's harness name, e.g. gemini-decision-2")
    vl.add_argument("--assets", type=Path, help="the entry's asset folder (default dist/<season>-<id>; skipped if "
                                                "missing)")
    vl.add_argument("--season-assets", type=Path, help="the season's asset folder, for --rebuild (default "
                                                       "dist/<season>)")
    vl.add_argument("--rebuild", action="store_true", help="also re-export from the raw assets and compare every byte")
    vl.add_argument("--jobs", type=int, default=4, help="worker processes for --rebuild (default 4)")

    args = ap.parse_args(argv)
    if args.cmd == "summarize":
        return summarize(args.runs)
    if args.cmd in ("export", "verify"):
        return export_or_verify(args)
    if args.cmd in ("export-late", "verify-late"):
        return late(args)
    if args.cmd == "ratings":
        res = write_report(args.dir, args.out, args.reps, args.allow_fallbacks)
        print(table(res))
        print(f"[pokejev] report written to {args.out or args.dir / 'report'}")
        return 0
    if args.env_file.exists():
        load_dotenv(args.env_file, override=False)

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    node = _node()
    opts = {"open_book": not args.closed_book, "max_cost": args.max_cost, "node": node}
    if args.cmd == "tournament":
        seeds = list(range(args.seed_base + 1, args.seed_base + args.pairs + 1))
        res = run_tournament(args.dir, args.players, seeds, args.jobs, args.max_total_cost, opts,
                             max_failures=args.max_failures)
        return 0 if res["done"] == res["games"] else 1
    if args.cmd == "game":
        jobs = [Job(args.p1, args.p2, args.seed, args.swap, args.out, stamp, opts)]
    elif args.cmd == "pair":
        jobs = pair_jobs(args.a, args.b, [args.seed], args.out, stamp, opts)
    else:
        jobs = pair_jobs(args.a, args.b, args.seeds, args.out / f"{stamp}_batch", stamp, opts)
    n_jobs = getattr(args, "jobs", 1)

    t0 = time.time()
    results = run_jobs(jobs, n_jobs)
    wall = time.time() - t0
    if args.cmd == "batch":
        serial = sum(r["wall_s"] for r in results)
        batch = {"a": args.a, "b": args.b, "seeds": args.seeds, "jobs": n_jobs, "games": len(results),
                 "wall_s": round(wall, 1), "sum_game_wall_s": round(serial, 1),
                 "speedup_vs_serial": round(serial / wall, 2) if wall else None,
                 "cost_usd": round(sum(r["p1"]["cost_usd"] + r["p2"]["cost_usd"] for r in results), 6),
                 "results": [{k: r[k] for k in ("game", "winner", "winner_side", "turns", "wall_s")} for r in results]}
        (args.out / f"{stamp}_batch" / "batch.json").write_text(json.dumps(batch, indent=2))
        print(f"[pokejev] batch: {len(results)} games in {wall:.0f}s with {n_jobs} jobs "
              f"(games sum to {serial:.0f}s, speedup {batch['speedup_vs_serial']}x), cost ${batch['cost_usd']:.4f}")
    return 0


@dataclass
class Job:
    p1: str
    p2: str
    seed: int
    swapped: bool
    out: Path
    stamp: str
    opts: dict


def pair_jobs(a: str, b: str, seeds: list[int], out: Path, stamp: str, opts: dict) -> list[Job]:
    """Each seed gives two games: a as p1 with team A, then b as p1 with team A (sides and teams swapped)."""
    return [j for s in seeds for j in (Job(a, b, s, False, out, stamp, opts), Job(b, a, s, True, out, stamp, opts))]


def run_job(job: Job) -> dict:
    p1, p2 = make_agent(job.p1), make_agent(job.p2)
    name = f"{job.stamp}_s{job.seed}{'b' if job.swapped else 'a'}_{_slug(p1.name)}_vs_{_slug(p2.name)}"
    summary = play_game(p1, p2, job.seed, job.swapped, job.out / name, **job.opts)
    summary["run_dir"] = str(job.out / name)
    return summary


def _report(s: dict) -> None:
    print(f"[pokejev] {s['game']} {s['p1']['agent']} vs {s['p2']['agent']}: winner={s['winner']} ({s['winner_side']}) "
          f"turns={s['turns']} cost=${s['p1']['cost_usd'] + s['p2']['cost_usd']:.4f} "
          f"invalid p1={s['p1']['invalid_outputs']} p2={s['p2']['invalid_outputs']} -> {s['run_dir']}", flush=True)


def run_jobs(jobs: list[Job], n_jobs: int = 1) -> list[dict]:
    """Run games one after another, or in a process pool; each game owns its sim process and run dir."""
    if n_jobs <= 1:
        results = []
        for job in jobs:
            results.append(run_job(job))
            _report(results[-1])
        return results
    by_job = {}
    with ProcessPoolExecutor(max_workers=n_jobs, mp_context=mp.get_context("spawn")) as pool:
        futures = {pool.submit(run_job, job): i for i, job in enumerate(jobs)}
        for fut in as_completed(futures):
            by_job[futures[fut]] = fut.result()
            _report(by_job[futures[fut]])
    return [by_job[i] for i in range(len(jobs))]


def export_or_verify(args) -> int:
    from .export.run import export
    from .export.verify import verify

    out = args.out or ROOT / "results" / args.season
    assets = args.assets or ROOT / "dist" / args.season
    if args.cmd == "export":
        res = export(runs=args.runs, out=out, assets=assets, jobs=args.jobs,
                     readme=ROOT / "README.md" if args.out is None else None)
        print(f"[pokejev] exported {res['games']} games to {out} and {len(res['assets'])} assets to {assets}")
        return 0
    rep = verify(out, assets if assets.exists() else None, export if args.rebuild else None, args.jobs)
    for problem in rep.problems[:50]:
        print(f"[pokejev] FAIL {problem}")
    print(f"[pokejev] verify: {rep.checks} checks, {len(rep.problems)} problems"
          + ("" if assets.exists() else f" (no assets at {assets}; asset checks skipped)"))
    return 1 if rep.problems else 0


def late(args) -> int:
    from .export.ids import player_id
    from .export.late import LATE, export_late, verify_late

    season = ROOT / "results" / args.season
    eid = player_id(args.entry)
    assets = args.assets or ROOT / "dist" / f"{args.season}-{eid}"
    if args.cmd == "export-late":
        res = export_late(args.runs, args.entry, season, assets, out=args.out, jobs=args.jobs,
                          readme=ROOT / "README.md" if args.out is None else None)
        print(f"[pokejev] exported {res['games']} games of {eid} to {args.out or season / LATE / eid} and "
              f"{len(res['assets'])} assets to {assets}")
        return 0
    rep = verify_late(season, args.entry, assets if assets.exists() else None,
                      args.season_assets or ROOT / "dist" / args.season, args.rebuild, args.jobs)
    for problem in rep.problems[:50]:
        print(f"[pokejev] FAIL {problem}")
    print(f"[pokejev] verify-late: {rep.checks} checks, {len(rep.problems)} problems"
          + ("" if assets.exists() else f" (no assets at {assets}; asset checks skipped)"))
    return 1 if rep.problems else 0


def summarize(runs: Path) -> int:
    rows: dict[str, dict] = {}
    for f in sorted(runs.rglob("summary.json")):
        if f.relative_to(runs).parts[0] == "sample":
            continue
        g = json.loads(f.read_text())
        for side in ("p1", "p2"):
            s = g[side]
            r = rows.setdefault(s["agent"], {"games": 0, "wins": 0, "decisions": 0, "invalid": 0, "fallbacks": 0,
                                             "cost": 0.0, "latency": 0.0})
            r["games"] += 1
            r["wins"] += int(g["winner_side"] == side)
            r["decisions"] += s["decisions"]
            r["invalid"] += s["invalid_outputs"]
            r["fallbacks"] += s["fallbacks"]
            r["cost"] += s["cost_usd"]
            r["latency"] += s["avg_latency_s"] * s["decisions"]
    print(f"{'agent':32} {'W-L':>6} {'decisions':>9} {'invalid':>8} {'fallback':>8} {'cost $':>9} {'$/game':>8} {'s/decision':>10}")
    for name, r in sorted(rows.items()):
        n = max(r["decisions"], 1)
        print(f"{name:32} {r['wins']:>2}-{r['games'] - r['wins']:<3} {r['decisions']:>9} {r['invalid'] / n:>8.1%} "
              f"{r['fallbacks']:>8} {r['cost']:>9.4f} {r['cost'] / r['games']:>8.4f} {r['latency'] / n:>10.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
