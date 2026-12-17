"""Run the exporter's Node scripts (sim/*.mjs) over many games: one JSON line in, one JSON line out."""
from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
from collections import deque
from collections.abc import Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SIM = ROOT / "sim"


def _major(node: str) -> int:
    try:
        out = subprocess.run([node, "-p", "process.versions.node"], capture_output=True, text=True, timeout=10)
        return int(out.stdout.split(".")[0])
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0


def node() -> str:
    """POKEJEV_NODE, else node on PATH if it is >= 22, else the newest nvm-installed Node >= 22."""
    if env := os.environ.get("POKEJEV_NODE") or os.environ.get("POKEBENCH_NODE"):
        return env
    found = shutil.which("node")
    if found and _major(found) >= 22:
        return found
    for cand in sorted(Path.home().glob(".nvm/versions/node/v*/bin/node"),
                       key=lambda p: [int(x) for x in p.parent.parent.name[1:].split(".")], reverse=True):
        if _major(str(cand)) >= 22:
            return str(cand)
    raise RuntimeError("Node >= 22.18 is required (try `nvm use`, or set POKEJEV_NODE)")


class Worker:
    """One long-lived `node <script>` process answering one JSON line with one JSON line."""

    def __init__(self, script: Path, node_bin: str):
        self.script = script
        self.proc = subprocess.Popen([node_bin, str(script)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     cwd=script.parent)

    def ask(self, message: dict) -> dict:
        self.proc.stdin.write(json.dumps(message, ensure_ascii=False).encode("utf-8") + b"\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        if not line:
            raise RuntimeError(f"{self.script.name} exited with code {self.proc.wait()}")
        return json.loads(line)

    def close(self) -> None:
        if self.proc.stdin and not self.proc.stdin.closed:
            self.proc.stdin.close()
        try:
            self.proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()


def jsonl_map(script: Path, messages: Iterable[dict], workers: int = 1) -> Iterator[dict]:
    """Send each message to `node script` and yield the replies in input order. Up to `workers` processes
    run at once, and at most two messages per process are in flight, so memory stays flat."""
    workers = max(1, workers)
    node_bin = node()
    procs = [Worker(script, node_bin) for _ in range(workers)]
    idle: queue.SimpleQueue[Worker] = queue.SimpleQueue()
    for w in procs:
        idle.put(w)

    def call(message: dict) -> dict:
        w = idle.get()
        try:
            return w.ask(message)
        finally:
            idle.put(w)

    try:
        with ThreadPoolExecutor(workers) as pool:
            pending: deque = deque()
            for message in messages:
                pending.append(pool.submit(call, message))
                if len(pending) >= 2 * workers:
                    yield pending.popleft().result()
            while pending:
                yield pending.popleft().result()
    finally:
        for w in procs:
            w.close()
