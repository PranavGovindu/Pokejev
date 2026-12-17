"""Resumable round robin of seed-swapped pairs, run on a process pool."""
from __future__ import annotations

import itertools
import json
import multiprocessing as mp
import time
import traceback
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from dataclasses import dataclass
from pathlib import Path

from .agents import make_agent
from .game import play_game


def slug(s: str) -> str:
    return "".join(c if c.isalnum() or c in ".-" else "-" for c in s)


@dataclass(frozen=True)
class Game:
    p1: str
    p2: str
    seed: int
    swapped: bool
    dir: Path


def player_name(spec: str) -> str:
    return make_agent(spec).name


def schedule(players: list[str], seeds: list[int], root: Path) -> list[Game]:
    """Every unordered pair of players plays one seed-swapped pair per seed.
    Games are ordered seed-major so a partial run covers every matchup evenly."""
    names = {p: slug(player_name(p)) for p in players}
    games = []
    for seed in seeds:
        for a, b in itertools.combinations(players, 2):
            match = root / "games" / f"{names[a]}__{names[b]}"
            games.append(Game(a, b, seed, False, match / f"s{seed}a"))
            games.append(Game(b, a, seed, True, match / f"s{seed}b"))
    return games


def is_done(game: Game) -> bool:
    return (game.dir / "summary.json").exists()


def _play(game: Game, opts: dict) -> dict:
    s = play_game(make_agent(game.p1), make_agent(game.p2), game.seed, game.swapped, game.dir, **opts)
    s["run_dir"] = str(game.dir)
    return s


def spent(root: Path) -> float:
    total = 0.0
    for f in root.glob("games/*/*/summary.json"):
        s = json.loads(f.read_text())
        total += s["p1"]["cost_usd"] + s["p2"]["cost_usd"]
    return total


def run_tournament(root: Path, players: list[str], seeds: list[int], jobs: int, max_total_cost: float,
                   opts: dict, log=lambda msg: print(msg, flush=True), max_failures: int = 10) -> dict:
    """Play every unfinished game. Stops scheduling at the spend cap or after max_failures aborted games
    in a row (e.g. a provider starts refusing calls), so failures never pile up silently."""
    root.mkdir(parents=True, exist_ok=True)
    manifest_path = root / "manifest.json"
    manifest = {"players": players, "names": {p: player_name(p) for p in players}, "seeds": seeds}
    if manifest_path.exists():
        old = json.loads(manifest_path.read_text())
        if seeds[:len(old["seeds"])] != old["seeds"] or players[:len(old["players"])] != old["players"]:
            raise SystemExit(f"{manifest_path} was created with different seeds or players; keep the existing seeds "
                             "and players first (more pairs and new players may be appended), or use a new --dir")
        if len(players) > len(old["players"]):
            log(f"[tournament] adding players: {', '.join(players[len(old['players']):])}")
    manifest_path.write_text(json.dumps(manifest, indent=2))

    games = schedule(players, seeds, root)
    todo = [g for g in games if not is_done(g)]
    cost = spent(root)
    log(f"[tournament] {len(games)} games scheduled, {len(games) - len(todo)} already done, "
        f"${cost:.4f} spent, {jobs} jobs")
    errors = root / "errors.jsonl"
    t0 = time.time()
    played = failed = streak = 0
    stopped = None
    pending = {}
    queue = list(todo)
    with ProcessPoolExecutor(max_workers=jobs, mp_context=mp.get_context("spawn")) as pool:
        while queue or pending:
            while queue and len(pending) < jobs and stopped is None:
                if cost >= max_total_cost:
                    stopped = f"spend cap ${max_total_cost} reached"
                    break
                g = queue.pop(0)
                pending[pool.submit(_play, g, opts)] = g
            if not pending:
                break
            done, _ = wait(pending, return_when=FIRST_COMPLETED)
            for fut in done:
                g = pending.pop(fut)
                try:
                    s = fut.result()
                except BaseException as e:
                    failed += 1
                    streak += 1
                    if streak >= max_failures and stopped is None:
                        stopped = f"{streak} games in a row failed; check errors.jsonl"
                    with errors.open("a") as fh:
                        fh.write(json.dumps({"game": str(g.dir), "error": repr(e),
                                             "trace": traceback.format_exception(e)[-3:]}) + "\n")
                    log(f"[tournament] FAILED {g.dir.relative_to(root)}: {e!r}"[:300])
                    continue
                played += 1
                streak = 0
                cost += s["p1"]["cost_usd"] + s["p2"]["cost_usd"]
                if played % 10 == 0:
                    left = sum(1 for x in games if not is_done(x))
                    log(f"[tournament] {played} played, {failed} failed, {left} left, ${cost:.3f} spent, "
                        f"{time.time() - t0:.0f}s")
    left = [g for g in games if not is_done(g)]
    result = {"games": len(games), "done": len(games) - len(left), "played_now": played, "failed_now": failed,
              "spent_usd": round(cost, 4), "wall_s": round(time.time() - t0, 1), "stopped": stopped}
    log(f"[tournament] {result}")
    if left:
        log("[tournament] rerun the same command to resume the remaining games")
    return result
