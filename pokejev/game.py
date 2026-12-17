"""Play one seeded game between two agents on a local Showdown simulator process."""
from __future__ import annotations

import hashlib
import html
import json
import logging
import random
import re
import subprocess
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from poke_env.battle import Battle

from .agents import Agent, Decision
from .render import legal_actions, render_state
from .turnlog import TurnLog

ROOT = Path(__file__).resolve().parent.parent
RUNNER = ROOT / "sim" / "runner.mjs"
FORMAT = "gen9randombattle"
SEED_NAMESPACE = "pokebench"
IGNORE = {"expire", "uhtmlchange", "tempnotify", "tempnotifyoff", "t:", "request", "error", "bigerror", "win", "tie"}


def seeds_for(pair_seed: int) -> dict:
    """Battle seed plus two team seeds, derived deterministically from one integer.

    SEED_NAMESPACE keeps the project's original name on purpose: it is part of every seed, so changing it
    would change every team, including all of Season 1's."""
    def h(tag):
        return "sodium," + hashlib.sha256(f"{SEED_NAMESPACE}-{tag}-{pair_seed}".encode()).hexdigest()[:32]
    return {"battle": h("battle"), "team_a": h("team-a"), "team_b": h("team-b")}


@dataclass
class Seat:
    side: str
    agent: Agent
    battle: Battle
    log: TurnLog
    request: dict | None = None
    invalid: int = 0
    fallbacks: int = 0
    decisions: int = 0
    cost: float = 0.0
    latency: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0
    sim_errors: list = None

    def __post_init__(self):
        self.sim_errors = []


class CostCapExceeded(RuntimeError):
    pass


class GameTimeout(RuntimeError):
    pass


class SimRejectedChoice(RuntimeError):
    pass


def _harness_commit() -> str | None:
    try:
        out = subprocess.run(["git", "-C", str(ROOT), "describe", "--always", "--dirty"],
                             capture_output=True, text=True, timeout=10)
        return out.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


HARNESS_COMMIT = _harness_commit()


def replay_html(log: str, p1: str, p2: str, title: str) -> str:
    """Same layout as the Showdown client's 'Download replay' file."""
    body = log.replace("/", "\\/")
    return (
        "<!DOCTYPE html>\n<meta charset=\"utf-8\" />\n<!-- version 1 -->\n"
        f"<title>{html.escape(title)}</title>\n"
        "<style>html,body {font-family:Verdana, sans-serif;font-size:10pt;margin:0;padding:0;}body{padding:12px 0;}</style>\n"
        "<div class=\"wrapper replay-wrapper\" style=\"max-width:1180px;margin:0 auto\">\n"
        "<input type=\"hidden\" name=\"replayid\" value=\"pokejev\" />\n"
        "<div class=\"battle\"></div><div class=\"battle-log\"></div><div class=\"replay-controls\"></div><div class=\"replay-controls-2\"></div>\n"
        f"<h1 style=\"font-weight:normal;text-align:center\"><strong>[Gen 9] Random Battle</strong><br />{html.escape(p1)} vs. {html.escape(p2)}</h1>\n"
        f"<script type=\"text/plain\" class=\"battle-log-data\">{body}</script>\n"
        "</div>\n<script>\n"
        "let daily = Math.floor(Date.now()/1000/60/60/24);document.write('<script src=\"https://play.pokemonshowdown.com/js/replay-embed.js?version'+daily+'\"></'+'script>');\n"
        "</script>\n"
    )


def play_game(p1: Agent, p2: Agent, pair_seed: int, swapped: bool, out_dir: Path,
              open_book: bool = True, max_cost: float = 1.0, node: str = "node",
              timeout_s: float = 1800.0) -> dict:
    """Unswapped game: p1 gets team A, p2 gets team B. Swapped game: callers pass the two
    agents in the opposite seats, so each agent plays the other team from the other side."""
    seeds = seeds_for(pair_seed)
    game_id = f"s{pair_seed}{'b' if swapped else 'a'}"
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(f"{pair_seed}-{swapped}")
    random.seed(f"poke-env-{pair_seed}-{swapped}")
    quiet = logging.getLogger("pokejev.battle")
    quiet.setLevel(logging.ERROR)
    names = {side: f"{side} {re.sub(r'[^A-Za-z0-9 .-]', '', a.name)}"[:18] for side, a in (("p1", p1), ("p2", p2))}
    seats = {}
    for side, agent in (("p1", p1), ("p2", p2)):
        b = Battle(f"battle-{FORMAT}-{game_id}", names[side], quiet, gen=9)
        seats[side] = Seat(side, agent, b, TurnLog(side))
    for side, other in (("p1", "p2"), ("p2", "p1")):
        if hasattr(seats[side].agent, "start"):
            seats[side].agent.start(side, names[side], names[other], f"{pair_seed}-{swapped}-{side}")

    proc = subprocess.Popen([node, str(RUNNER)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            text=True, bufsize=1, cwd=ROOT)
    write_lock = threading.Lock()

    def send(obj):
        with write_lock:
            proc.stdin.write(json.dumps(obj) + "\n")
            proc.stdin.flush()

    decisions_path = out_dir / "decisions.jsonl"
    dec_file = decisions_path.open("w")
    pool = ThreadPoolExecutor(max_workers=2)
    total_cost = [0.0]
    error: list[BaseException] = []

    def finish(seat: Seat, state: str, actions, request, fut: Future):
        try:
            record(seat, state, actions, request, fut)
        except BaseException as e:
            error.append(e)
            proc.kill()

    def record(seat: Seat, state: str, actions, request, fut: Future):
        try:
            d = fut.result()
        except BaseException as e:
            with write_lock:
                dec_file.write(json.dumps({
                    "game": game_id, "side": seat.side, "player": seat.agent.name, "turn": seat.battle.turn,
                    "prompt": state, "actions": [{"id": a.id, "choice": a.choice, "label": a.label} for a in actions],
                    "error": repr(e)}) + "\n")
                dec_file.flush()
            error.append(e)
            send({"cmd": "quit"})
            return
        seat.decisions += 1
        seat.invalid += d.invalid
        seat.fallbacks += int(d.fallback)
        seat.cost += d.cost
        seat.latency += d.latency_s
        seat.tokens_in += d.input_tokens
        seat.tokens_out += d.output_tokens
        rec = {
            "game": game_id, "side": seat.side, "player": seat.agent.name, "agent_kind": seat.agent.kind,
            "turn": seat.battle.turn, "rqid": request.get("rqid"),
            "force_switch": any(request.get("forceSwitch") or []),
            "prompt": state, "actions": [{"id": a.id, "choice": a.choice, "label": a.label} for a in actions],
            "attempts": d.attempts, "chosen": {"id": d.action.id, "choice": d.action.choice, "label": d.action.label},
            "invalid": d.invalid, "fallback": d.fallback, "latency_s": round(d.latency_s, 3),
            "input_tokens": d.input_tokens, "output_tokens": d.output_tokens, "reasoning_tokens": d.reasoning_tokens,
            "cost_usd": d.cost, **d.extra,
        }
        with write_lock:
            dec_file.write(json.dumps(rec) + "\n")
            dec_file.flush()
            total_cost[0] += d.cost
        if total_cost[0] > max_cost:
            error.append(CostCapExceeded(f"game cost {total_cost[0]:.4f} exceeded cap {max_cost}"))
            send({"cmd": "quit"})
            return
        send({"cmd": "choose", "side": seat.side, "choice": d.action.choice})

    def handle_chunk(seat: Seat, chunk: str):
        if hasattr(seat.agent, "observe"):
            seat.agent.observe(chunk)
        new_request = None
        for line in chunk.split("\n"):
            if not line.startswith("|"):
                continue
            parts = line.split("|")
            if len(parts) < 2 or parts[1] == "":
                continue
            kind = parts[1]
            if kind == "request":
                if len(parts) > 2 and parts[2]:
                    new_request = json.loads("|".join(parts[2:]))
                continue
            if kind == "error":
                seat.sim_errors.append(line)
                if "[Invalid choice]" in line:
                    # The menu should equal the sim's legal set; a rejected choice is a harness bug.
                    # Abort rather than let the sim's default decide the turn. ("[Unavailable choice]"
                    # is legitimate, e.g. a trap revealed on switching, and comes with a new request.)
                    error.append(SimRejectedChoice(f"{seat.side} ({seat.agent.name}): {line}"))
                    send({"cmd": "quit"})
                continue
            if kind == "win":
                seat.battle.won_by(parts[2])
                continue
            if kind == "tie":
                seat.battle.tied()
                continue
            if kind in IGNORE:
                continue
            seat.battle.parse_message(parts)
            seat.log.feed(parts)
        if new_request is not None:
            seat.request = new_request
            seat.battle.parse_request(new_request)
            if not new_request.get("wait") and not new_request.get("teamPreview"):
                actions = legal_actions(new_request)
                state = render_state(seat.battle, new_request, seat.log.render(), actions, open_book)
                forced = len(actions) == 1 and not getattr(seat.agent, "every_request", False)
                if forced:
                    fut = Future()
                    fut.set_result(Decision(action=actions[0], extra={"forced": True}))
                else:
                    fut = pool.submit(seat.agent.decide, state, actions, seat.battle, rng)
                if seat.agent.kind == "bot" or forced:
                    fut.result()
                fut.add_done_callback(lambda f, s=seat, st=state, ac=actions, rq=new_request: finish(s, st, ac, rq, f))

    team_seed = {"p1": seeds["team_a"], "p2": seeds["team_b"]}
    t_start = time.time()
    send({"cmd": "start", "format": FORMAT, "seed": seeds["battle"],
          "p1": {"name": names["p1"], "seed": team_seed["p1"]},
          "p2": {"name": names["p2"], "seed": team_seed["p2"]}})
    end_msg = None

    def expire():
        error.append(GameTimeout(f"game exceeded {timeout_s:.0f}s"))
        proc.kill()

    watchdog = threading.Timer(timeout_s, expire)
    watchdog.daemon = True
    watchdog.start()
    try:
        for line in proc.stdout:
            msg = json.loads(line)
            if msg["type"] == "side":
                handle_chunk(seats[msg["side"]], msg["data"])
            elif msg["type"] == "end":
                end_msg = msg
                break
            elif msg["type"] == "fatal":
                raise RuntimeError(msg["error"])
    except BaseException:
        proc.kill()
        raise
    finally:
        watchdog.cancel()
        for seat in seats.values():
            if hasattr(seat.agent, "close"):
                seat.agent.close()
        pool.shutdown(wait=True)
        dec_file.close()
        try:
            proc.stdin.close()
        except BrokenPipeError:
            pass
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
    if error:
        raise error[0]
    if end_msg is None:
        raise RuntimeError("sim exited without ending the battle")

    log = end_msg["log"] if end_msg else ""
    winner_line = next((l for l in log.splitlines() if l.startswith("|win|")), None)
    winner_name = winner_line.split("|")[2] if winner_line else None
    winner_side = next((s for s, n in names.items() if n == winner_name), None)
    turns = max((int(l.split("|")[2]) for l in log.splitlines() if l.startswith("|turn|")), default=0)
    title = f"PokeJev {game_id}: {names['p1']} vs. {names['p2']}"
    (out_dir / "replay.html").write_text(replay_html(log, names["p1"], names["p2"], title))
    (out_dir / "inputlog.txt").write_text(end_msg["inputlog"] if end_msg else "")
    (out_dir / "spectator.log").write_text(log)

    def seat_summary(s: Seat):
        n = max(s.decisions, 1)
        return {"agent": s.agent.name, "kind": s.agent.kind, "decisions": s.decisions, "invalid_outputs": s.invalid,
                "fallbacks": s.fallbacks, "cost_usd": round(s.cost, 6), "avg_latency_s": round(s.latency / n, 3),
                "tokens_in": s.tokens_in, "tokens_out": s.tokens_out, "sim_errors": s.sim_errors}

    summary = {
        "game": game_id, "format": FORMAT, "pair_seed": pair_seed, "swapped": swapped,
        "seeds": {"battle": seeds["battle"], "p1_team": team_seed["p1"], "p2_team": team_seed["p2"]},
        "team_label": {"p1": "A", "p2": "B"},
        "harness_commit": HARNESS_COMMIT, "open_book": open_book, "winner_side": winner_side, "winner": seats[winner_side].agent.name if winner_side else None,
        "turns": turns, "wall_s": round(time.time() - t_start, 1),
        "p1": seat_summary(seats["p1"]), "p2": seat_summary(seats["p2"]),
    }
    tmp = out_dir / "summary.json.tmp"
    tmp.write_text(json.dumps(summary, indent=2))
    tmp.replace(out_dir / "summary.json")
    return summary
