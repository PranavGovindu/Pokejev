"""Goldens: PokeJev's own reference output at every request of a season, used as parity fixtures by ports of
the engine, such as the site's TypeScript engine (the goldens asset in results/season-1/README.md).

Each game's input log is replayed on the pinned simulator by sim/golden_capture.mjs, which records every chunk
the two player streams emit, in arrival order, as sim/runner.mjs hands them to the harness. The chunks then go
through the code that played the season, fed the way pokejev/game.py feeds it: one poke-env Battle and one
TurnLog per side, render.legal_actions and render.render_state at prompt version s1.1, and the scripted bots
(OurBot, SimpleHeuristics, Random) asked at every request of their own seat. The bots are teacher-forced: the
stream always follows the recorded game, whatever they choose. Python's global random is seeded as game.py
seeds it, and only the poke-env bots draw from it, in the order the harness handled their requests, so even
Random's choices are reproduced.

One document per game, goldens/<game-id>.json in the goldens asset, valid against golden.schema.json next to
this module. Keys appear in this order:

- schema, game, season: "pokejev.golden/1", the game id (as in games.jsonl) and the season id.
- prompt_version: "s1.1", the renderer that produced every menu and prompt below (see
  results/season-1/PROVENANCE.md).
- simulator: the Showdown commit that produced the streams.
- open_book: the render_state flag the game was played with.
- battle_tag: the poke-env battle tag the harness used.
- players: {p1, p2}, each {id, username, bot}. username is the battle name in the input log, which a poke-env
  Battle needs to recognise its own side. bot is the player id when a scripted bot plays the seat, else null.
- rng: {global, fallback}: the strings game.py seeds Python's global random with (drawn by the poke-env bots)
  and the per-game random.Random with (drawn only by random fallbacks).
- inputlog: the input log, one line per item.
- stream: [[side, chunk], ...]: every chunk the p1 and p2 streams emitted, in arrival order, with the wall-clock
  |t:| lines removed (the harness ignores them).
- decisions: one entry per request that asked a player to choose, in the order the harness handled them:
  - side, seq: seq counts that side's choice requests from 0, as in decision ids.
  - turn: the poke-env battle turn when the request arrived.
  - chunk: index in stream of the chunk that carried the request.
  - forced: the menu has one action and the seat's agent is not consulted on every request (only Foul Play
    is), so no agent was asked.
  - request: the request JSON.
  - menu: [{id, choice, label}], from legal_actions(request).
  - prompt: render_state's text, which decision models received as their state.
  - bot: null unless a scripted bot plays this side, else {id, choice, scores, order, fallback}: the menu item
    the bot chose (the only one when forced). scores holds OurBot's value for every menu item in menu order;
    it is null for the other bots, for forced requests and for Revival Blessing menus, which OurBot answers
    without scoring. order is the BattleOrder message of a poke-env bot (null for OurBot and when the bot was
    not asked). fallback is true when the bot's order matched no menu item and a random one was played.
"""
from __future__ import annotations

import atexit
import builtins
import gzip
import json
import logging
import multiprocessing as mp
import random
import re
import statistics
import subprocess
import time
from collections import Counter
from collections.abc import Iterable
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from poke_env.battle import Battle

from .. import ourbot
from ..agents import ChatAgent, Decision, DecisionAgent, make_agent
from ..foulplay import FoulPlayAgent
from ..game import FORMAT, IGNORE, ROOT
from ..render import legal_actions, render_state
from ..turnlog import TurnLog
from . import schema as S
from .assets import TarZstWriter, iter_tar_zst
from .raw import RawGame
from .season1 import RAW_DIR_NAME, REPO_URL, SEASON, SIMULATOR

SCHEMA = "pokejev.golden/1"
PROMPT_VERSION = "s1.1"
CAPTURE = ROOT / "sim" / "golden_capture.mjs"
SCHEMA_PATH = Path(__file__).with_name("golden.schema.json")
ASSET = "pokejev-season-1-goldens.tar.zst"
SCRIPTED = {"OurBot": "ourbot", "SimpleHeuristics": "heuristic", "Random": "random"}
REPLAYED = {"decision": DecisionAgent, "llm": ChatAgent, "search": FoulPlayAgent}
OWN_TEAM_L = re.compile(r"^(- \[(?:ACTIVE|bench)\] )(L[^|\n]*?) L\d+ \|", re.M)


def strip_t(text: str) -> str:
    """Drop the |t:| lines, the only part of a replayed stream that depends on the wall clock."""
    return "\n".join(line for line in text.split("\n") if not line.startswith("|t:|"))


def level_bug(prompt: str) -> str:
    """The same prompt as the s1.0 renderer printed it: an own-team species whose name starts with L in place of
    its level ("Lokix Lokix" for "Lokix L88"), the one change at c90e86d (results/season-1/PROVENANCE.md)."""
    head, sep, rest = prompt.partition("## Your team\n")
    team, sep2, tail = rest.partition("\n\n")
    return head + sep + OWN_TEAM_L.sub(r"\1\2 \2 |", team) + sep2 + tail


def usernames(inputlog: str) -> dict[str, str]:
    """The battle name of each side, from the input log's >player lines."""
    names = {}
    for line in inputlog.split("\n"):
        if line.startswith(">player "):
            side, _, opts = line[len(">player "):].partition(" ")
            names[side] = json.loads(opts)["name"]
    return names


class Capture:
    """A sim/golden_capture.mjs process that replays one input log per call."""

    def __init__(self, node: str | None = None):
        if node is None:
            from ..cli import _node
            node = _node()
        self.proc = subprocess.Popen([node, str(CAPTURE)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     text=True, encoding="utf-8", bufsize=1, cwd=ROOT)

    def __call__(self, inputlog: str) -> dict:
        self.proc.stdin.write(json.dumps({"id": 0, "inputlog": inputlog}) + "\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        if not line:
            raise RuntimeError(f"golden_capture.mjs exited (code {self.proc.poll()})")
        out = json.loads(line)
        if "error" in out:
            raise RuntimeError(f"golden_capture.mjs: {out['error']}")
        return out

    def close(self) -> None:
        if self.proc.poll() is None:
            self.proc.stdin.close()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class _ScoreTap:
    """Stands in for max() inside pokejev.ourbot and keeps the (value, action) list OurBot.choose ranks, the
    module's only max() over a list with a key, so every menu item's score is recorded, not just the winner's."""

    def __init__(self):
        self.scored = None

    def __call__(self, *args, **kwargs):
        if len(args) == 1 and "key" in kwargs and isinstance(args[0], list):
            self.scored = list(args[0])
        return builtins.max(*args, **kwargs)


@contextmanager
def _harness_globals():
    """Install the score tap and save Python's global random state; both are restored afterwards."""
    state = random.getstate()
    tap = _ScoreTap()
    ourbot.max = tap
    try:
        yield tap
    finally:
        del ourbot.max
        random.setstate(state)


@dataclass
class _Seat:
    side: str
    battle: Battle
    log: TurnLog
    agent: object | None
    every_request: bool
    records: list[dict]
    seq: int = 0
    bot: str | None = None


def _feed(seat: _Seat, chunk: str) -> dict | None:
    """game.py's handle_chunk for one seat: update its Battle and TurnLog, and return the chunk's request."""
    request = None
    for line in chunk.split("\n"):
        if not line.startswith("|"):
            continue
        parts = line.split("|")
        if len(parts) < 2 or parts[1] == "":
            continue
        kind = parts[1]
        if kind == "request":
            if len(parts) > 2 and parts[2]:
                request = json.loads("|".join(parts[2:]))
            continue
        if kind == "error":
            raise ValueError(f"{seat.side}: the simulator rejected a replayed choice: {line}")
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
    return request


def _bot(seat: _Seat, prompt: str, actions: list, forced: bool, rng: random.Random, tap: _ScoreTap) -> dict:
    tap.scored = None
    if forced:
        d = Decision(action=actions[0], extra={"forced": True})
    else:
        d = seat.agent.decide(prompt, actions, seat.battle, rng)
    scores = None
    if tap.scored is not None:
        if len(tap.scored) != len(actions) or any(a is not b for (_, a), b in zip(tap.scored, actions)):
            raise ValueError(f"{seat.side}/{seat.seq}: OurBot scored a different list than the menu")
        scores = [v for v, _ in tap.scored]
    order = d.attempts[0].get("raw") if d.attempts else None
    return {"id": d.action.id, "choice": d.action.choice, "scores": scores, "order": order, "fallback": d.fallback}


def golden(raw: RawGame, capture: dict) -> dict:
    """The golden document for one game, from golden_capture.mjs's replay of its input log.

    A seat no scripted bot plays is replayed from the log; where its logged decision fell back to a random action,
    it draws from the per-game random.Random as its agent did, so later fallbacks stay in step. Raises if the
    replay is not the recorded game: the battle's input log must equal inputlog.txt and its spectator log must
    equal spectator.log, |t:| lines aside."""
    if capture["inputlog"] != raw.inputlog:
        raise ValueError(f"{raw.key}: the replayed input log differs from inputlog.txt")
    if strip_t(capture["spectator"]) != strip_t(raw.spectator):
        raise ValueError(f"{raw.key}: the replayed spectator log differs from spectator.log")
    s = raw.summary
    pair_seed, swapped, open_book = s["pair_seed"], s["swapped"], s.get("open_book", True)
    names = usernames(raw.inputlog)
    records = {side: [d for d in raw.decisions if d["side"] == side] for side in ("p1", "p2")}
    agents = {side: make_agent(SCRIPTED[name]) if name in SCRIPTED else None for side, name in raw.legacy.items()}
    seeds = {"global": f"poke-env-{pair_seed}-{swapped}", "fallback": f"{pair_seed}-{swapped}"}
    tag = f"battle-{FORMAT}-{s['game']}"
    stream = [[side, strip_t(chunk)] for side, chunk in capture["chunks"]]
    decisions = []
    with _harness_globals() as tap:
        rng = random.Random(seeds["fallback"])
        random.seed(seeds["global"])
        quiet = logging.getLogger("pokejev.battle")
        quiet.setLevel(logging.ERROR)
        seats = {}
        for side in ("p1", "p2"):
            agent = agents[side]
            every = getattr(agent if agent is not None else REPLAYED[s[side]["kind"]], "every_request", False)
            seats[side] = _Seat(side, Battle(tag, names[side], quiet, gen=9), TurnLog(side), agent, every,
                                records[side], bot=raw.players[side] if agent is not None else None)
        for i, (side, chunk) in enumerate(stream):
            seat = seats[side]
            request = _feed(seat, chunk)
            if request is None:
                continue
            seat.battle.parse_request(request)
            if request.get("wait") or request.get("teamPreview"):
                continue
            actions = legal_actions(request)
            prompt = render_state(seat.battle, request, seat.log.render(), actions, open_book)
            forced = len(actions) == 1 and not seat.every_request
            bot = None
            if seat.agent is not None:
                bot = _bot(seat, prompt, actions, forced, rng, tap)
            elif not forced and seat.seq < len(seat.records) and seat.records[seat.seq].get("fallback"):
                rng.choice(actions)
            decisions.append({
                "side": side, "seq": seat.seq, "turn": seat.battle.turn, "chunk": i, "forced": forced,
                "request": request, "menu": [{"id": a.id, "choice": a.choice, "label": a.label} for a in actions],
                "prompt": prompt, "bot": bot,
            })
            seat.seq += 1
    for side, seat in seats.items():
        if seat.seq != len(seat.records):
            raise ValueError(f"{raw.key}: {seat.seq} {side} requests in the replay, {len(seat.records)} logged")
    players = {side: {"id": raw.players[side], "username": names[side], "bot": seat.bot} for side, seat in seats.items()}
    return {
        "schema": SCHEMA, "game": raw.id, "season": SEASON, "prompt_version": PROMPT_VERSION,
        "simulator": SIMULATOR["commit"], "open_book": open_book, "battle_tag": tag, "players": players,
        "rng": seeds, "inputlog": raw.inputlog.split("\n"), "stream": stream, "decisions": decisions,
    }


def dumps(doc: dict) -> str:
    """UTF-8 JSON with keys in builder order, repr floats, no spaces and a trailing newline."""
    return json.dumps(doc, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n"


def _bot_counts() -> Counter:
    return Counter(dict.fromkeys(("decisions", "forced", "free", "free_equal", "forced_equal", "scores_checked",
                                  "scores_equal", "orders_checked", "orders_equal"), 0))


def played_version(raw: RawGame) -> str:
    """The prompt version a game was played with. Season 1's tournament games whose summary records no harness
    commit come from the first three phases, before c90e86d, so s1.0; every other game is s1.1
    (results/season-1/PROVENANCE.md)."""
    early = raw.set == "tournament" and raw.root.name == RAW_DIR_NAME and not raw.summary.get("harness_commit")
    return "s1.0" if early else PROMPT_VERSION


def check(raw: RawGame, doc: dict) -> dict:
    """Compare a golden document with what the harness logged when the game was played: menus; prompts, both as
    rendered (equal, different only by the s1.0 level bug, or other) and at the version the game was played with
    (the golden prompt with the level bug put back for s1.0 games); forced flags; turns; and every scripted-bot
    choice, with OurBot's logged value for the chosen action and the poke-env bots' logged orders."""
    logged = {side: [d for d in raw.decisions if d["side"] == side] for side in ("p1", "p2")}
    version = played_version(raw)
    c = Counter(dict.fromkeys(("decisions", "menus_equal", "prompts_equal", "prompts_level_only", "prompts_other",
                               "prompts_played_version_equal", "forced_equal", "turns_equal"), 0))
    bots: dict[str, Counter] = {}
    level_sides, mismatches = set(), []

    def miss(d, what, expected, got):
        if len(mismatches) < 5:
            mismatches.append({"side": d["side"], "seq": d["seq"], "what": what, "logged": expected, "golden": got})

    for d in doc["decisions"]:
        rec = logged[d["side"]][d["seq"]]
        c["decisions"] += 1
        c["menus_equal"] += d["menu"] == rec["actions"]
        if d["menu"] != rec["actions"]:
            miss(d, "menu", rec["actions"], d["menu"])
        played = d["prompt"] if version == PROMPT_VERSION else level_bug(d["prompt"])
        if d["prompt"] == rec["prompt"]:
            c["prompts_equal"] += 1
        elif level_bug(d["prompt"]) == rec["prompt"]:
            c["prompts_level_only"] += 1
            level_sides.add(d["side"])
        else:
            c["prompts_other"] += 1
        if played == rec["prompt"]:
            c["prompts_played_version_equal"] += 1
        else:
            lines = list(zip(rec["prompt"].split("\n"), played.split("\n")))
            first = next(((x, y) for x, y in lines if x != y), (rec["prompt"], played))
            miss(d, f"prompt at {version}", *first)
        if d["forced"] != bool(rec.get("forced", False)):
            miss(d, "forced", bool(rec.get("forced", False)), d["forced"])
        else:
            c["forced_equal"] += 1
        if d["turn"] != rec["turn"]:
            miss(d, "turn", rec["turn"], d["turn"])
        else:
            c["turns_equal"] += 1
        bot = d["bot"]
        if bot is None:
            continue
        b = bots.setdefault(raw.legacy[d["side"]], _bot_counts())
        free = not d["forced"] and len(d["menu"]) > 1
        equal = bot["choice"] == rec["chosen"]["choice"] and bot["fallback"] == rec["fallback"]
        b["decisions"] += 1
        b["free" if free else "forced"] += 1
        b["free_equal" if free else "forced_equal"] += equal
        if not equal:
            miss(d, "bot", rec["chosen"]["choice"], bot["choice"])
        if bot["scores"] is not None or "value" in rec:
            value = round(bot["scores"][bot["id"] - 1], 3) if bot["scores"] is not None else None
            b["scores_checked"] += 1
            if value == rec.get("value"):
                b["scores_equal"] += 1
            else:
                miss(d, "score", rec.get("value"), value)
        if bot["order"] is not None or rec.get("attempts"):
            order = (rec.get("attempts") or [{}])[0].get("raw")
            b["orders_checked"] += 1
            if bot["order"] == order:
                b["orders_equal"] += 1
            else:
                miss(d, "order", order, bot["order"])
    return {"game": doc["game"], "key": raw.key, "set": raw.set, "harness_commit": raw.summary.get("harness_commit"),
            "played_version": version, **c, "level_bug_sides": sorted(level_sides),
            "bots": {k: dict(v) for k, v in sorted(bots.items())}, "mismatches": mismatches}


def sim_commit() -> str | None:
    """HEAD of the vendor/pokemon-showdown checkout the capture runs on."""
    try:
        out = subprocess.run(["git", "-C", str(ROOT / "vendor" / "pokemon-showdown"), "rev-parse", "HEAD"],
                             capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None


_worker: dict = {}


def _start(node: str) -> None:
    """Pool initializer: one capture process per worker, closed when the worker exits."""
    _worker["capture"] = Capture(node)
    atexit.register(_worker["capture"].close)


def _build(task: tuple[str, str, str, str], replay: Capture | None = None) -> dict:
    set_, root, game_dir, out = task
    summary = json.loads((Path(game_dir) / "summary.json").read_text(encoding="utf-8"))
    raw = RawGame(set_, Path(root), Path(game_dir), summary)
    t0 = time.perf_counter()
    capture = (replay or _worker["capture"])(raw.inputlog)
    t1 = time.perf_counter()
    doc = golden(raw, capture)
    t2 = time.perf_counter()
    data = dumps(doc).encode("utf-8")
    (Path(out) / f"{doc['game']}.json").write_bytes(data)
    return {**check(raw, doc), "bytes": len(data), "gzip_bytes": len(gzip.compress(data, 9, mtime=0)),
            "capture_s": round(t1 - t0, 4), "golden_s": round(t2 - t1, 4)}


def build_all(games: list[RawGame], out_dir: Path, jobs: int = 4, node: str | None = None) -> dict:
    """Write out_dir/<game-id>.json for every game, on up to `jobs` processes, each streaming one game at a time
    through its own capture process, and return the report: the totals of every game's check against its logs
    (see summarize). Raises if the simulator checkout is not the pinned commit or a replay is not its game."""
    if (commit := sim_commit()) != SIMULATOR["commit"]:
        raise RuntimeError(f"vendor/pokemon-showdown is at {commit}, not the pinned {SIMULATOR['commit']}")
    if node is None:
        from ..cli import _node
        node = _node()
    out_dir.mkdir(parents=True, exist_ok=True)
    tasks = [(g.set, str(g.root), str(g.dir), str(out_dir)) for g in games]
    t0 = time.perf_counter()
    if jobs <= 1:
        with Capture(node) as replay:
            results = [_build(t, replay) for t in tasks]
    else:
        with ProcessPoolExecutor(max_workers=jobs, mp_context=mp.get_context("spawn"), initializer=_start,
                                 initargs=(node,)) as pool:
            results = list(pool.map(_build, tasks))
    return summarize(results, wall_s=time.perf_counter() - t0, jobs=jobs)


def summarize(results: list[dict], wall_s: float | None = None, jobs: int | None = None) -> dict:
    """Totals over per-game checks: all games, by the version each game was played with, by recorded harness
    commit, and per scripted bot, plus the games whose prompts differ from the log only by the level bug, sizes
    and timings."""
    keys = ("decisions", "menus_equal", "prompts_equal", "prompts_level_only", "prompts_other",
            "prompts_played_version_equal", "forced_equal", "turns_equal")
    totals, by_version, by_commit, bots = Counter(), {}, {}, {}
    for r in results:
        groups = (by_version.setdefault(r["played_version"], Counter()),
                  by_commit.setdefault(r["harness_commit"] or "none", Counter()))
        for g in groups:
            g["games"] += 1
        for k in keys:
            totals[k] += r[k]
            for g in groups:
                g[k] += r[k]
        for name, counts in r["bots"].items():
            bots.setdefault(name, _bot_counts()).update(counts)
    sizes = sorted(r["gzip_bytes"] for r in results)
    level_games = sorted(r["game"] for r in results if r["prompts_level_only"])
    return {
        "games": len(results), **{k: totals[k] for k in keys},
        "by_played_version": {k: dict(v) for k, v in sorted(by_version.items())},
        "by_harness_commit": {k: dict(v) for k, v in sorted(by_commit.items())},
        "bots": {k: dict(v) for k, v in sorted(bots.items())},
        "level_bug_games": len(level_games),
        "level_bug_games_with_recorded_commit": sum(bool(r["prompts_level_only"] and r["harness_commit"]) for r in results),
        "level_bug_sides": sum(len(r["level_bug_sides"]) for r in results),
        "mismatched_games": [{"game": r["game"], "mismatches": r["mismatches"]} for r in results if r["mismatches"]],
        "bytes": sum(r["bytes"] for r in results),
        "gzip_bytes": {"total": sum(sizes), "median": statistics.median(sizes) if sizes else 0,
                       "mean": round(statistics.fmean(sizes), 1) if sizes else 0, "max": sizes[-1] if sizes else 0},
        "seconds": {"wall": round(wall_s, 1) if wall_s is not None else None, "jobs": jobs,
                    "capture": round(sum(r["capture_s"] for r in results), 1),
                    "golden": round(sum(r["golden_s"] for r in results), 1)},
        "level_bug_game_ids": level_games,
    }


def pack(src: Path, dest: Path, games: Iterable[str] | None = None) -> Path:
    """Pack src/<game-id>.json (every *.json in src, or just the given game ids) as goldens/<game-id>.json into a
    deterministic tar.zst (assets.TarZstWriter), reading one file at a time so memory stays flat."""
    names = sorted(f"{g}.json" for g in games) if games is not None else sorted(p.name for p in src.glob("*.json"))
    with TarZstWriter(dest) as tw:
        for name in names:
            tw.add(f"goldens/{name}", (src / name).read_bytes())
    return dest


def iter_asset(path: Path):
    """Yield (game id, document) for every golden in a packed asset, streaming."""
    for name, data in iter_tar_zst(path):
        yield Path(name).stem, json.loads(data)


MENU_ITEM = S.obj({"id": {"type": "integer", "minimum": 1}, "choice": S.STR, "label": S.STR})
BOT = S.obj({
    "id": S.described({"type": "integer", "minimum": 1}, "Menu id of the action the bot chose."),
    "choice": S.described(S.STR, "The chosen action's Showdown choice string."),
    "scores": S.described(S.null(S.arr(S.NUM, minItems=1)),
                          "OurBot's value for every menu item, in menu order (exact floats). Null for the other bots, "
                          "forced requests and Revival Blessing menus."),
    "order": S.described(S.null(S.STR), "A poke-env bot's BattleOrder message, e.g. \"/choose move earthquake\". "
                                       "Null for OurBot and when the bot was not asked."),
    "fallback": S.described(S.BOOL, "The bot's order matched no menu item, so a random item was played."),
})
GOLDEN_DECISION = S.obj({
    "side": S.SIDE,
    "seq": S.described(S.INT, "Index of this request among the side's choice requests, as in decision ids."),
    "turn": S.described(S.INT, "The poke-env battle turn when the request arrived."),
    "chunk": S.described(S.INT, "Index in stream of the chunk that carried the request."),
    "forced": S.described(S.BOOL, "One legal action and an agent that is not consulted on every request (only Foul "
                                  "Play is), so no agent was asked."),
    "request": S.described({"type": "object"}, "The request JSON."),
    "menu": S.described(S.arr(MENU_ITEM, minItems=1), "legal_actions(request): the numbered legal actions."),
    "prompt": S.described(S.STR, "render_state's text at prompt version s1.1."),
    "bot": S.described(S.null(BOT), "The scripted bot's decision; null on seats no scripted bot plays."),
})
GOLDEN = S.obj({
    "schema": {"const": SCHEMA}, "game": S.GAME_ID, "season": S.SEASON,
    "prompt_version": S.described({"const": PROMPT_VERSION}, "The renderer behind every menu and prompt."),
    "simulator": S.described(S.COMMIT, "The Showdown commit that produced the streams."),
    "open_book": S.described(S.BOOL, "The open_book flag passed to render_state."),
    "battle_tag": S.described(S.STR, "The poke-env battle tag the harness used."),
    "players": S.obj({side: S.obj({
        "id": S.ID,
        "username": S.described(S.STR, "The battle name from the input log; a poke-env Battle needs it to tell "
                                       "its own side."),
        "bot": S.described(S.null(S.ID), "The player id when a scripted bot plays this seat, else null."),
    }) for side in ("p1", "p2")}),
    "rng": S.described(S.obj({"global": S.STR, "fallback": S.STR}),
                       "Seed strings: random.seed(global) for Python's global random, which the poke-env bots draw "
                       "from, and random.Random(fallback), drawn only by random fallbacks."),
    "inputlog": S.described(S.arr(S.STR), "The input log, one line per item."),
    "stream": S.described(S.arr({"type": "array", "prefixItems": [S.SIDE, S.STR], "items": False, "minItems": 2}),
                          "Every chunk the p1 and p2 player streams emitted, in arrival order, as [side, chunk], "
                          "with |t:| lines removed."),
    "decisions": S.described(S.arr(GOLDEN_DECISION), "One entry per request that asked a player to choose, in the "
                                                     "order the harness handled them."),
})


def schema_document() -> dict:
    return {"$schema": S.DIALECT, "$id": f"{REPO_URL}/blob/main/pokejev/export/golden.schema.json",
            "title": "PokeJev golden: reference menus, prompts and scripted-bot choices for one game", **GOLDEN}


def main(argv: list[str] | None = None) -> int:
    import argparse
    import hashlib

    from .raw import iter_games

    ap = argparse.ArgumentParser(prog="python -m pokejev.export.goldens", description=__doc__.split("\n\n")[0])
    ap.add_argument("--runs", type=Path, default=ROOT / "runs" / RAW_DIR_NAME, help="the season's raw run folder")
    ap.add_argument("--exhibition", type=Path, nargs="*", default=[], help="exhibition run folders to include")
    ap.add_argument("--out", type=Path, required=True, help="folder for <game-id>.json")
    ap.add_argument("--asset", type=Path, help=f"also pack the goldens into this .tar.zst (release name: {ASSET})")
    ap.add_argument("--report", type=Path, help="write the check report here as JSON")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--games", nargs="*", help="only these games, by id or folder (e.g. FoulPlay__OurBot/s1001a)")
    args = ap.parse_args(argv)
    games = iter_games(args.runs) + [g for root in args.exhibition for g in iter_games(root, "exhibition")]
    if args.games:
        games = [g for g in games if g.key in args.games or g.id in args.games]
    if len({g.id for g in games}) != len(games):
        raise SystemExit("two games share an id")
    report = build_all(games, args.out, args.jobs)
    if args.asset:
        t0 = time.perf_counter()
        pack(args.out, args.asset, [g.id for g in games])
        data = args.asset.read_bytes()
        report["asset"] = {"name": args.asset.name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                           "pack_s": round(time.perf_counter() - t0, 1)}
    if args.report:
        args.report.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    short = {k: v for k, v in report.items() if k not in ("level_bug_game_ids", "mismatched_games")}
    print(json.dumps({**short, "mismatched_games": len(report["mismatched_games"])}, indent=1, ensure_ascii=False))
    return 0 if not report["mismatched_games"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
