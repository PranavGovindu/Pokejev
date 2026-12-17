"""pokejev verify: check an exported season against its schemas, the invariants the exporter guarantees and
its release assets, and optionally rebuild everything from the raw asset and compare byte for byte.

Each check appends a problem string; an empty list means the export verified."""
from __future__ import annotations

import json
import re
import shutil
import tarfile
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Callable

import jsonschema
import zstandard

from . import assets as A
from .docs import KEEP
from .games import DECISIONS_ASSET, GOLDENS_ASSET, PROMPTS_ASSET, RAW_ASSET, REPLAYS_ASSET
from .schema import documents
from .season1 import EXHIBITION, SEASON

RESULT_FILES = {"season.json": "season", "players.json": "players", "ratings.json": "ratings",
                "matrix.json": "matrix", "awards.json": "awards", "provenance.json": "provenance",
                "errata.json": "errata"}
SECRET = re.compile(rb"sk-or-[A-Za-z0-9_-]{8,}|Bearer [A-Za-z0-9._-]{8,}")
CHOICE_LINE = re.compile(r"^>(p[12]) ", re.M)
PROB_SUM_TOL = 1e-3
GOLDEN_SCHEMA = Path(__file__).with_name("golden.schema.json")


class Report:
    def __init__(self, log: Callable[[str], None] = print):
        self.problems: list[str] = []
        self.checks = 0
        self.log = log

    def check(self, ok: bool, problem: str) -> bool:
        self.checks += 1
        if not ok:
            self.problems.append(problem)
        return ok

    def section(self, title: str) -> None:
        self.log(f"[pokejev] verify: {title}")


def validators() -> dict[str, jsonschema.Draft202012Validator]:
    """One validator per frozen schema, plus ``golden`` from golden.schema.json next to this module."""
    schemas = {**documents(), "golden": json.loads(GOLDEN_SCHEMA.read_text(encoding="utf-8"))}
    return {name: jsonschema.Draft202012Validator(doc, format_checker=jsonschema.FormatChecker())
            for name, doc in schemas.items()}


def _validate(rep: Report, v: jsonschema.Draft202012Validator, obj, where: str) -> None:
    errors = sorted(v.iter_errors(obj), key=lambda e: list(e.absolute_path))
    rep.check(not errors, f"{where}: {len(errors)} schema errors, first: {errors[0].message[:200] if errors else ''}"
              f" at {'/'.join(map(str, errors[0].absolute_path)) if errors else ''}")


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def load_results(out: Path) -> dict:
    docs = {name: json.loads((out / f).read_text(encoding="utf-8")) for f, name in RESULT_FILES.items()}
    docs["games"] = read_jsonl(out / "games.jsonl")
    ex = out / "exhibitions" / EXHIBITION
    docs["exhibition_games"] = read_jsonl(ex / "games.jsonl")
    docs["exhibition_players"] = json.loads((ex / "players.json").read_text(encoding="utf-8"))
    return docs


def check_schemas(rep: Report, out: Path, docs: dict, V: dict) -> None:
    rep.section("schemas")
    for name, doc in documents().items():
        path = out / "schema" / f"{name}.schema.json"
        rep.check(path.exists() and json.loads(path.read_text(encoding="utf-8")) == doc,
                  f"{path}: differs from the schema pokejev.export.schema generates")
    for f, name in RESULT_FILES.items():
        _validate(rep, V[name], docs[name], f)
    for i, row in enumerate(docs["games"]):
        _validate(rep, V["game"], row, f"games.jsonl row {i}")
    for i, row in enumerate(docs["exhibition_games"]):
        _validate(rep, V["game"], row, f"exhibitions/{EXHIBITION}/games.jsonl row {i}")
    _validate(rep, V["players"], docs["exhibition_players"], f"exhibitions/{EXHIBITION}/players.json")


def check_invariants(rep: Report, docs: dict) -> None:
    """The invariants the committed files alone can show: game ids, matchups and seed halves, winners and win
    counts, ratings (ranks, order, intervals, anchor, fits), the ids that awards, highlights, matrix and blunders
    name, and provenance."""
    rep.section("invariants")
    games, ratings, players = docs["games"], docs["ratings"], docs["players"]
    ids = [g["id"] for g in games]
    rep.check(ids == sorted(ids) and len(set(ids)) == len(ids), "games.jsonl: ids not unique and sorted")
    rep.check(all(g["set"] == "tournament" for g in games), "games.jsonl: holds a non-tournament row")
    field = [p["id"] for p in docs["season"]["field"]]
    per = Counter(g["matchup"] for g in games)
    n_pairs = len(docs["season"]["seeds"]["pairs"])
    expected = len(field) * (len(field) - 1) // 2
    rep.check(len(per) == expected and set(per.values()) == {2 * n_pairs},
              f"games.jsonl: {len(per)} matchups (expected {expected}), counts {sorted(set(per.values()))}")
    halves = defaultdict(dict)
    for g in games:
        halves[(g["matchup"], g["pair_seed"])][g["half"]] = g
    for (m, seed), h in sorted(halves.items()):
        if not rep.check(set(h) == {"a", "b"}, f"{m} seed {seed}: halves {sorted(h)}"):
            continue
        a, b = h["a"], h["b"]
        rep.check(a["seeds"] == b["seeds"] and a["p1"]["player"] == b["p2"]["player"]
                  and a["p2"]["player"] == b["p1"]["player"] and not a["swapped"] and b["swapped"],
                  f"{m} seed {seed}: halves a and b do not share seeds with the seats swapped")
    wins = Counter(g["winner_player"] for g in games)
    for g in games:
        rep.check(g["winner"] in ("p1", "p2") and g[g["winner"]]["player"] == g["winner_player"],
                  f"{g['id']}: winner and winner_player disagree")
    for p in players["players"]:
        rep.check(p["stats"]["record"]["wins"] == wins[p["id"]],
                  f"players.json {p['id']}: {p['stats']['record']['wins']} wins, games.jsonl {wins[p['id']]}")
    rows = ratings["players"]
    rep.check([r["rank"] for r in rows] == list(range(1, len(rows) + 1)), "ratings.json: ranks are not 1..n")
    rep.check(all(a["rating"] >= b["rating"] for a, b in zip(rows, rows[1:])), "ratings.json: not in rating order")
    rep.check(all(r["ci95"][0] <= r["rating"] <= r["ci95"][1] for r in rows), "ratings.json: a rating outside its CI")
    anchor = ratings["method"]["anchor"]
    rep.check(any(r["id"] == anchor["player"] and r["rating"] == anchor["rating"] == 1000.0 for r in rows),
              "ratings.json: the anchor is not exactly 1000")
    rep.check(sum(r["fits_first"] for r in rows) == ratings["method"]["bootstrap"]["reps"],
              "ratings.json: fits_first does not sum to the bootstrap reps")
    known_players = {p["id"] for p in players["players"]}
    known_games = set(ids) | {g["id"] for g in docs["exhibition_games"]}
    rep.check([r["id"] for r in rows] == [p["id"] for p in players["players"]] == field,
              "ratings.json, players.json and season.json list different players or orders")
    for a in docs["awards"]["awards"]:
        rep.check(a["winner"] in known_players and set(a["tied_with"]) <= known_players,
                  f"awards.json {a['id']}: unknown player")
        rep.check(a["game"] is None or a["game"] in known_games, f"awards.json {a['id']}: unknown game {a['game']}")
    for h in docs["awards"]["highlights"]:
        rep.check(h["game"] in known_games, f"awards.json highlight {h['rank']}: unknown game {h['game']}")
    for c in docs["matrix"]["cells"]:
        rep.check(c["a"] in known_players and c["b"] in known_players and set(c["game_ids"]) <= set(ids),
                  f"matrix.json {c['matchup']}: unknown id")
    for p in players["players"]:
        worst = p["stats"]["blunders"]["worst"]
        if worst:
            rep.check(worst["game"] in known_games, f"players.json {p['id']}: blunder in unknown game {worst['game']}")
    prov = {r["game"]: r for r in docs["provenance"]["games"]}
    every = games + docs["exhibition_games"]
    rep.check(len(prov) == len(docs["provenance"]["games"]) == len(every) and set(prov) == {g["id"] for g in every},
              "provenance.json: does not list every game exactly once")
    for g in every:
        p = prov.get(g["id"])
        if p:
            rep.check(p["phase"] == g["harness"]["phase"] and p["harness"]["commit"] == g["harness"]["commit"]
                      and p["prompt_version"] == g["harness"]["prompt_version"],
                      f"{g['id']}: games row and provenance.json disagree")
            rep.check(not (p["level_bug_signal"] == "bug" and p["prompt_version"] != "s1.0")
                      and not (p["level_bug_signal"] == "fixed" and p["prompt_version"] != "s1.1"),
                      f"{g['id']}: prompt_version disagrees with the level-bug signal")


def check_assets(rep: Report, docs: dict, assets: Path, V: dict) -> None:
    """The release assets: sizes and checksums against season.json and SHA256SUMS, one replay and prompts file
    per game, decision counts and probabilities, no secret pattern, and every file against its schema."""
    rep.section("release assets")
    listed = {a["name"]: a for a in docs["season"]["assets"]}
    sums = {}
    if rep.check((assets / "SHA256SUMS").exists(), f"{assets}/SHA256SUMS is missing"):
        for line in (assets / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
            digest, name = line.split("  ", 1)
            sums[name] = digest
    for name, a in listed.items():
        path = assets / name
        if not rep.check(path.exists(), f"asset {name} is missing"):
            continue
        digest = A.sha256_file(path)
        rep.check(digest == a["sha256"] and path.stat().st_size == a["bytes"],
                  f"asset {name}: sha256 or size differs from season.json")
        rep.check(sums.get(name) == digest, f"asset {name}: SHA256SUMS differs")
    rep.check(set(sums) == set(listed), "SHA256SUMS and season.json list different assets")
    rows = {g["id"]: g for g in docs["games"] + docs["exhibition_games"]}
    _check_documents(rep, assets / REPLAYS_ASSET, "replays", rows, "replay", V)
    _check_documents(rep, assets / PROMPTS_ASSET, "prompts", rows, "prompts", V)
    _check_decisions(rep, assets / DECISIONS_ASSET, assets / REPLAYS_ASSET, rows, V)
    _check_goldens(rep, assets / GOLDENS_ASSET, {g["id"] for g in docs["games"]}, V)
    for name in listed:
        if (assets / name).exists():
            _scan_secrets(rep, assets / name)


def _check_documents(rep: Report, path: Path, folder: str, rows: dict, schema: str, V: dict) -> None:
    if not path.exists():
        return
    seen = set()
    for name, data in A.iter_tar_zst(path):
        gid = name.removeprefix(f"{folder}/").removesuffix(".json")
        seen.add(gid)
        row = rows.get(gid)
        if not rep.check(row is not None, f"{path.name}: {name} has no games row"):
            continue
        rep.check(A.sha256_bytes(data) == row[schema if schema == "prompts" else "replay"]["sha256"],
                  f"{path.name}: {name} sha256 differs from its games row")
        _validate(rep, V[schema], json.loads(data), f"{path.name}:{name}")
    rep.check(seen == set(rows), f"{path.name}: {len(seen)} files for {len(rows)} games rows")


def _check_decisions(rep: Report, path: Path, replays: Path, rows: dict, V: dict) -> None:
    if not path.exists():
        return
    by_game = defaultdict(list)
    last = None
    for d in A.iter_jsonl_zst(path):
        key = (d["game"], d["side"], d["seq"])
        rep.check(last is None or key > last, f"{path.name}: rows out of (game, side, seq) order at {key}")
        last = key
        by_game[d["game"]].append(d)
        _validate(rep, V["decision"], d, f"{path.name} {d['game']}/{d['side']}/{d['seq']}")
        ids = [o["id"] for o in d["options"]]
        rep.check(d["chosen"] in ids, f"{d['game']}/{d['side']}/{d['seq']}: chosen is not an option")
        p = d["probabilities"]
        if p is not None:
            ok = len(p) == len(ids) and min(p) >= 0 and abs(sum(p) - 1) <= PROB_SUM_TOL
            ok = ok and p[ids.index(d["chosen"])] == max(p)
            rep.check(ok, f"{d['game']}/{d['side']}/{d['seq']}: probabilities are not a distribution over the options "
                      "with the chosen option on top")
    if replays.exists():
        for name, data in A.iter_tar_zst(replays):
            doc = json.loads(data)
            counts = Counter(CHOICE_LINE.findall("\n".join(doc["inputlog"])))
            mine = by_game.get(doc["id"], [])
            for side in ("p1", "p2"):
                seqs = [d["seq"] for d in mine if d["side"] == side]
                rep.check(seqs == list(range(counts[side])),
                          f"{doc['id']} {side}: {len(seqs)} decisions for {counts[side]} choice lines")
    rep.check(set(by_game) <= set(rows), f"{path.name}: decisions for unknown games")


def _check_goldens(rep: Report, path: Path, tournament: set[str], V: dict) -> None:
    """One golden per tournament game, each valid against golden.schema.json and naming its own game."""
    if not path.exists():
        return
    seen = set()
    for name, data in A.iter_tar_zst(path):
        gid = name.removeprefix("goldens/").removesuffix(".json")
        seen.add(gid)
        doc = json.loads(data)
        _validate(rep, V["golden"], doc, f"{path.name}:{name}")
        rep.check(doc.get("game") == gid and doc.get("season") == SEASON,
                  f"{path.name}: {name} holds game {doc.get('game')!r} of {doc.get('season')!r}")
    rep.check(seen == tournament, f"{path.name}: {len(seen)} goldens for {len(tournament)} tournament games")


def _scan_secrets(rep: Report, path: Path) -> None:
    """No secret pattern inside any file of an asset."""
    if path.name.endswith(".tar.zst"):
        hits = [name for name, data in A.iter_tar_zst(path) if SECRET.search(data)]
    else:
        with path.open("rb") as raw, zstandard.ZstdDecompressor().stream_reader(raw) as zr:
            hits = [path.name] if SECRET.search(zr.read()) else []
    rep.check(not hits, f"{path.name}: secret pattern in {hits[:5]}")


def compare_trees(rep: Report, a: Path, b: Path, label: str, skip: set[str] = frozenset()) -> None:
    """Every file under a and b, byte for byte; top-level names in skip are left out of both."""
    def files(root: Path) -> list[str]:
        return sorted(rel for p in root.rglob("*") if p.is_file()
                      and (rel := p.relative_to(root).as_posix()).split("/", 1)[0] not in skip)

    fa, fb = files(a), files(b)
    rep.check(fa == fb, f"{label}: file lists differ: {sorted(set(fa) ^ set(fb))[:10]}")
    for rel in sorted(set(fa) & set(fb)):
        rep.check(A.sha256_file(a / rel) == A.sha256_file(b / rel), f"{label}: {rel} differs")


def rebuild(rep: Report, out: Path, assets: Path, export: Callable[..., dict], jobs: int) -> None:
    """Extract the raw asset into a temporary runs/ folder, export again, and compare every file."""
    rep.section("rebuild from the raw asset")
    tmp = Path(tempfile.mkdtemp(prefix="pokejev-verify-"))
    try:
        runs = tmp / "runs"
        runs.mkdir()
        with (assets / RAW_ASSET).open("rb") as fh, zstandard.ZstdDecompressor().stream_reader(fh) as zr:
            with tarfile.open(fileobj=zr, mode="r|") as tar:
                tar.extractall(runs, filter="data")
        export(runs=runs, out=tmp / "results", assets=tmp / "assets", jobs=jobs)
        compare_trees(rep, out, tmp / "results", "results", skip=KEEP)
        for name in [a["name"] for a in json.loads((out / "season.json").read_text())["assets"]] + ["SHA256SUMS"]:
            rep.check(A.sha256_file(assets / name) == A.sha256_file(tmp / "assets" / name), f"asset {name} differs")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def verify(out: Path, assets: Path | None = None, rebuild_with: Callable[..., dict] | None = None, jobs: int = 4,
           log: Callable[[str], None] = print) -> Report:
    rep = Report(log)
    V = validators()
    docs = load_results(out)
    rep.check(docs["season"]["id"] == SEASON, f"season.json: id {docs['season']['id']!r}")
    check_schemas(rep, out, docs, V)
    check_invariants(rep, docs)
    if assets is not None:
        check_assets(rep, docs, assets, V)
        if rebuild_with is not None:
            rebuild(rep, out, assets, rebuild_with, jobs)
    return rep
