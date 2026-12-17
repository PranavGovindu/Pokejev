# SPDX-License-Identifier: GPL-3.0-only
# foulplay-bridge: runs Foul Play's battle loop on one player's Showdown protocol stream.
# Copyright (C) 2026 Pranav Govindu
#
# make_find_best_move() is adapted from find_best_move() in fp/search/main.py of Foul Play
# (https://github.com/pmariglia/foul-play, commit 8f541f80f91f960603673796559f796b10ccf0fb),
# Copyright (C) pmariglia and Foul Play contributors, licensed under GPL-3.0.
# Modified by Pranav Govindu on 2026-12-12: each sampled state gets a fixed number of MCTS
# iterations, run in-process on one thread, instead of a wall-clock budget in a process pool;
# iteration and sample counts are reported; logging removed.
#
# This program is free software: you can redistribute it and/or modify it under the terms of
# version 3 of the GNU General Public License as published by the Free Software Foundation.
# This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
# without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
# See the GNU General Public License for more details. You should have received a copy of the
# GNU General Public License along with this program (LICENSE in this directory); if not, see
# <https://www.gnu.org/licenses/>.
# PokeJev's harness talks to this program only over stdin/stdout.
"""Drive Foul Play's own battle loop from one player's Showdown protocol stream.

stdin  (JSON lines): {"type": "chunk", "data": "<protocol chunk for this player>"}
stdout (JSON lines): {"type": "ready"} once, then one
                     {"type": "choice", "choice": "move 1", "ms": .., "iterations": .., "samples": ..}
                     per actionable request.

Foul Play sees exactly what a websocket client would: this player's stream, nothing else. The only
change to its behaviour is the search budget: each sampled state gets a fixed number of MCTS
iterations instead of a wall-clock slice, so its strength does not depend on CPU load.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import random
import sys
import time

FP_DIR = os.environ.get("FOULPLAY_DIR") or os.path.join(os.path.dirname(__file__), "..", "..", "vendor", "foul-play")
sys.path.insert(0, os.path.abspath(FP_DIR))

from copy import deepcopy  # noqa: E402

from poke_engine import State as PokeEngineState, monte_carlo_tree_search  # noqa: E402

import fp.modes.base as fp_base  # noqa: E402
from fp.config import FoulPlayConfig, SaveReplay  # noqa: E402
from fp.data.mods.apply_mods import apply_mods  # noqa: E402
from fp.run_battle import pokemon_battle  # noqa: E402
from fp.search.main import select_move_from_mcts_results  # noqa: E402
from fp.search.poke_engine_helpers import battle_to_poke_engine_state  # noqa: E402

OUT = sys.stdout
sys.stdout = sys.stderr  # anything Foul Play prints must not corrupt the protocol
STATS = {"iterations": 0, "samples": 0}


def emit(obj):
    OUT.write(json.dumps(obj) + "\n")
    OUT.flush()


def make_find_best_move(iterations: int):
    def find_best_move(battle):
        """Foul Play's find_best_move, run in-process with a fixed iteration budget per sampled state."""
        battle = deepcopy(battle)
        if battle.team_preview:
            battle.user.active = battle.user.reserve.pop(0)
            battle.opponent.active = battle.opponent.reserve.pop(0)
        num_battles, _ = battle.mode.search_params(battle)
        battles = battle.mode.prepare_battles(battle, num_battles)
        results = []
        for index, (b, chance) in enumerate(battles):
            state = PokeEngineState.from_string(battle_to_poke_engine_state(b).to_string())
            res = monte_carlo_tree_search(state, iterations=iterations, threads=1)
            STATS["iterations"] += res.total_visits
            STATS["samples"] += 1
            results.append((res, chance, index))
        return select_move_from_mcts_results(results)

    return find_best_move


class PipeClient:
    """Stands in for PSWebsocketClient: messages come from stdin, choices go to stdout."""

    def __init__(self, tag: str, username: str, opponent: str, p1: str, p2: str):
        self.tag = tag
        self.queue = [f">{tag}\n|init|battle\n|title|{p1} vs. {p2}\n"]
        self.username = username
        self.t0 = None
        self.rqid = 0

    async def receive_message(self):
        if self.queue:
            return self.queue.pop(0)
        line = await asyncio.get_event_loop().run_in_executor(None, sys.stdin.readline)
        if not line:
            raise SystemExit(0)
        data = json.loads(line)["data"]
        if "|request|" in data:
            self.t0 = time.perf_counter()
            STATS["iterations"] = STATS["samples"] = 0
        # The server sends each |player| line as its own message, which Foul Play relies on.
        lines = [self._with_rqid(ln) for ln in data.split("\n") if not ln.startswith("|t:|")]
        players = [ln for ln in lines if ln.startswith("|player|")]
        rest = [ln for ln in lines if not ln.startswith("|player|")]
        self.queue.extend(f">{self.tag}\n{ln}" for ln in players[1:])
        if players:
            self.queue.append(f">{self.tag}\n" + "\n".join(rest))
            return f">{self.tag}\n{players[0]}"
        return f">{self.tag}\n" + "\n".join(rest)

    def _with_rqid(self, line: str) -> str:
        """The bare simulator omits the rqid that the server adds to each request; add one."""
        if not line.startswith("|request|") or not line[len("|request|"):].strip():
            return line
        req = json.loads(line[len("|request|"):])
        if "rqid" not in req:
            self.rqid += 1
            req["rqid"] = self.rqid
        return "|request|" + json.dumps(req)

    async def send_message(self, room, message_list):
        cmd = message_list[0]
        if cmd.startswith("/choose "):
            choice = cmd[len("/choose "):]
        elif cmd.startswith("/switch ") or cmd.startswith("/team "):
            choice = cmd[1:]
        else:
            return
        ms = (time.perf_counter() - self.t0) * 1000 if self.t0 else 0.0
        emit({"type": "choice", "choice": choice, "ms": round(ms, 1), **STATS})

    async def leave_battle(self, battle_tag):
        pass

    async def save_replay(self, battle_tag):
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--username", required=True)
    ap.add_argument("--opponent", required=True)
    ap.add_argument("--side", choices=["p1", "p2"], required=True)
    ap.add_argument("--iterations", type=int, default=50000, help="MCTS iterations per sampled state")
    ap.add_argument("--seed", default=None, help="seed for Foul Play's Python-side sampling")
    args = ap.parse_args()

    logging.basicConfig(level=logging.WARNING, stream=sys.stderr)
    if args.seed is not None:
        random.seed(args.seed)
    FoulPlayConfig.username = args.username
    FoulPlayConfig.pokemon_format = "gen9randombattle"
    FoulPlayConfig.smogon_stats = None
    FoulPlayConfig.parallelism = 1
    FoulPlayConfig.search_threads = 1
    FoulPlayConfig.search_time_ms = 100
    FoulPlayConfig.save_replay = SaveReplay.never
    FoulPlayConfig.log_to_file = False
    apply_mods(FoulPlayConfig.format_spec)
    fp_base.find_best_move = make_find_best_move(args.iterations)

    p1, p2 = (args.username, args.opponent) if args.side == "p1" else (args.opponent, args.username)
    client = PipeClient("battle-gen9randombattle-1", args.username, args.opponent, p1, p2)
    emit({"type": "ready"})
    asyncio.run(pokemon_battle(client, "gen9randombattle", None))


if __name__ == "__main__":
    main()
