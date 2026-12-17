"""Foul Play anchor: a search bot run as a separate process through third_party/foulplay-bridge.

Foul Play is GPL-3.0 and is never imported here. scripts/setup_foulplay.sh fetches it into
vendor/foul-play with its own virtualenv; this agent starts the bridge, streams it this player's
protocol chunks, and reads back one choice per actionable request.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

from .agents import Agent, AgentUnavailable, Decision
from .render import Action

ROOT = Path(__file__).resolve().parent.parent
FP_DIR = Path(os.environ.get("FOULPLAY_DIR", ROOT / "vendor" / "foul-play"))
BRIDGE = ROOT / "third_party" / "foulplay-bridge" / "bridge.py"
DEFAULT_ITERATIONS = 50000


def to_choice_action(choice: str, actions: list[Action]) -> Action | None:
    """Map Foul Play's 'move <id> [terastallize]' or 'switch <n>' onto PokeJev's numbered legal actions."""
    parts = choice.split()
    if parts and parts[0] == "switch":
        return next((a for a in actions if a.choice == choice), None)
    if len(parts) >= 2 and parts[0] == "move":
        kind = "tera" if parts[-1] == "terastallize" else "move"
        move_id = parts[1]
        if move_id.isdigit():
            return next((a for a in actions if a.choice.split()[:2] == ["move", move_id] and a.kind == kind), None)
        return next((a for a in actions if a.kind == kind and a.target == move_id), None)
    return None


class FoulPlayAgent(Agent):
    kind = "search"
    every_request = True

    def __init__(self, iterations: int = DEFAULT_ITERATIONS):
        self.iterations = iterations
        self.name = "FoulPlay" if iterations == DEFAULT_ITERATIONS else f"FoulPlay-{iterations}"
        self.proc: subprocess.Popen | None = None

    def start(self, side: str, my_name: str, opp_name: str, seed: str) -> None:
        python = FP_DIR / ".venv" / "bin" / "python"
        self.stderr = open(os.devnull, "w") if not os.environ.get("FOULPLAY_DEBUG") else None
        if not python.exists():
            raise RuntimeError("Foul Play is not set up; run scripts/setup_foulplay.sh")
        self.proc = subprocess.Popen(
            [str(python), str(BRIDGE), "--username", my_name, "--opponent", opp_name, "--side", side,
             "--iterations", str(self.iterations), "--seed", seed],
            cwd=FP_DIR, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.stderr,
            text=True, bufsize=1, env={**os.environ, "FOULPLAY_DIR": str(FP_DIR), "PYTHONHASHSEED": "0"},
        )
        msg = self._read()
        if msg.get("type") != "ready":
            raise AgentUnavailable(f"Foul Play bridge did not start: {msg}")

    def _read(self) -> dict:
        line = self.proc.stdout.readline()
        if not line:
            raise AgentUnavailable(f"Foul Play bridge exited (code {self.proc.poll()})")
        return json.loads(line)

    def observe(self, chunk: str) -> None:
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.stdin.write(json.dumps({"type": "chunk", "data": chunk}) + "\n")
                self.proc.stdin.flush()
            except BrokenPipeError:
                pass

    def decide(self, state, actions, battle, rng):
        t0 = time.perf_counter()
        msg = self._read()
        latency = time.perf_counter() - t0
        action = to_choice_action(msg.get("choice", ""), actions)
        d = Decision(action=action, latency_s=msg.get("ms", latency * 1000) / 1000,
                     extra={"iterations": msg.get("iterations"), "samples": msg.get("samples")})
        d.attempts.append({"raw": msg.get("choice")})
        if action is None:
            d.invalid, d.fallback, d.action = 1, True, rng.choice(actions)
        return d

    def close(self) -> None:
        if self.proc:
            try:
                self.proc.stdin.close()
            except BrokenPipeError:
                pass
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
