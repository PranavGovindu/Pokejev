"""The two Markdown files the exporter writes next to the data, results/<season>/README.md and PROVENANCE.md,
and the leaderboard the top-level README carries. Every number in them comes from the exported documents."""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime
from pathlib import Path

from .games import RAW_ASSET
from .season1 import DEV_HISTORY, EXHIBITION, EXHIBITION_DIR_NAME, PHASES, RAW_DIR_NAME, REPO_URL

LATE = "late-entries"
KEEP: set[str] = {LATE}
README_NAMES = {"ourbot": "RuleBot"}
KIND = {"decision-model": "Decision model", "search": "Search bot", "script": "Scripted bot", "random": "Random",
        "llm": "Chat LLM"}


def asset_contents(kind: str, n: dict) -> str:
    """The season.json description of each release asset. n holds the counts the exporter measured."""
    total = n["tournament"] + n["exhibition"]
    return {
        "replays": f"replays/<game-id>.json: one replay file per game ({total:,}: {n['tournament']:,} tournament, "
                   f"{n['exhibition']} exhibition), schema/replay.schema.json.",
        "prompts": f"prompts/<game-id>.json: the exact prompt behind every decision of each game ({total:,} files), "
                   "schema/prompts.schema.json.",
        "decisions": f"One JSON line per decision ({n['decisions']:,}), sorted by game, side and seq, without prompt "
                     "text; schema/decision.schema.json.",
        "goldens": f"goldens/<game-id>.json for the {n['goldens']:,} tournament games: both players' streams and "
                   "requests plus PokeJev's own s1.1 menu, prompt and scripted-bot choice at every request; "
                   "parity fixtures for ports of the engine.",
        "raw": f"The harness's run folders as written ({n['raw_files']:,} files): {RAW_DIR_NAME}/ and "
               f"{EXHIBITION_DIR_NAME}/. Extract into runs/. Home-directory paths in errors.jsonl tracebacks "
               "are replaced by ~; nothing else is changed.",
    }[kind]


def _utc(iso: str) -> str:
    dt = datetime.strptime(iso, "%Y-%m-%dT%H:%M:%SZ")
    return f"{dt.day} {dt:%B %Y, %H:%M} UTC"


def _ci(lo: float, hi: float) -> str:
    return f"{lo:.1f} to {hi:.1f}"


def season_table(ratings: dict, players: dict, names: dict[str, str] | None = None, ci: str = " to ") -> str:
    """The final table as Markdown: rank, player, kind, rating, 95% CI, 95% rank range and record. ``names`` maps a
    player id to the name the table shows instead of players.json's; ``ci`` joins the interval's ends."""
    by_id = {p["id"]: p for p in players["players"]}
    names = names or {}
    lines = ["| Rank | Player | Kind | Rating | 95% CI | Rank range | W–L |",
             "|---:|---|---|---:|---|---|---|"]
    for r in ratings["players"]:
        p = by_id[r["id"]]
        lo, hi = r["rank_range95"]
        lines.append(f"| {r['rank']} | {names.get(r['id'], p['name'])} | {KIND[p['kind']]} | {r['rating']:.1f} | "
                     f"{r['ci95'][0]:.1f}{ci}{r['ci95'][1]:.1f} | "
                     f"{lo}–{hi} | {r['wins']}–{r['games'] - r['wins']} |")
    return "\n".join(lines)


def _leader_sentence(ratings: dict, players: dict) -> str:
    names = {p["id"]: p["name"] for p in players["players"]}
    rows = {r["id"]: r for r in ratings["players"]}
    reps = ratings["method"]["bootstrap"]["reps"]
    lead, second = ratings["leader"], ratings["runner_up"]
    text = f"{names[lead]} is first in {rows[lead]['fits_first']:,} of the {reps:,} bootstrap fits."
    if ratings["tied_with_leader"]:
        text += " Statistically tied with it: " + ", ".join(names[i] for i in ratings["tied_with_leader"]) + "."
    else:
        text += f" {names[second]} is a clear second"
        text += (", tied with " + ", ".join(names[i] for i in ratings["tied_with_runner_up"]) + "."
                 if ratings["tied_with_runner_up"] else ".")
    return text


BLOCK = ("<!-- season-1:begin (written by pokejev export and export-late from results/season-1; do not edit) -->",
         "<!-- season-1:end -->")


def _listed(season: dict) -> list[dict]:
    """The limitations the season's README lists: all of season.json's except the API-cost note, which stays in the
    data."""
    return [lim for lim in season["limitations"] if lim["id"] != "cost-floor"]


def _doc(folder: Path, name: str) -> dict:
    return json.loads((folder / f"{name}.json").read_text(encoding="utf-8"))


def readme_block(root: Path) -> str:
    """The leaderboard of the top-level README, from results/<season>/ (``root``) and its late entries: who played,
    one table of every rated player in rating order and, with a late entry, one line saying it joined later. A late
    entry's ratings.json is the season's table with the entry inserted, so the table's ranks and rank ranges are its;
    the season's rows keep their ratings, intervals and records."""
    season, ratings, players = (_doc(root, name) for name in ("season", "ratings", "players"))
    late = [d for d in sorted((root / LATE).iterdir()) if (d / "entry.json").exists()] if (root / LATE).is_dir() else []
    if len(late) > 1:
        raise ValueError("the README's leaderboard places one late entry by its own ratings.json; more need a table "
                         "that merges theirs")
    field = {p["id"]: p for p in players["players"]}
    table, note = ratings, ""
    for d in late:
        entry, table = _doc(d, "entry"), _doc(d, "ratings")
        field.update({p["id"]: p for p in _doc(d, "players")["players"]})
        note = (f"\n\n{entry['name']} was added after {season['name']} and rated against its frozen field; "
                f"{season['name']} ratings are unchanged.")
    refs = [field[f["id"]]["name"] for f in season["field"] if f["role"] == "reference"]
    house = next(f["id"] for f in season["field"] if f["role"] == "house")
    shown = README_NAMES.get(house, field[house]["name"])
    models = sum(field[r["id"]]["kind"] == "decision-model" for r in table["players"])
    return f"""{BLOCK[0]}
{len(table['players'])} players and {table['games']:,} rated games on {len(season['seeds']['pairs'])} seed pairs.
{models} decision models play through OpenRouter's Decisions API; {', '.join(refs[:-1])} and {refs[-1]} are
reference players, and {shown} (`{house}` in the code and data) is PokeJev's own scripted bot.

{season_table(table, {"players": list(field.values())}, README_NAMES, "–")}{note}
{BLOCK[1]}"""


def replace_block(text: str, block: str) -> str:
    start, end = text.index(BLOCK[0]), text.index(BLOCK[1]) + len(BLOCK[1])
    return text[:start] + block + text[end:]


def readme(season: dict, ratings: dict, players: dict) -> str:
    t = season["totals"]
    roles = Counter(f["role"] for f in season["field"])
    by_id = {p["id"]: p for p in players["players"]}
    refs = [by_id[f["id"]]["name"] for f in season["field"] if f["role"] == "reference"]
    house = [by_id[f["id"]]["name"] for f in season["field"] if f["role"] == "house"]
    pairs = season["seeds"]["pairs"]
    assets = "\n".join(f"| `{a['name']}` | {a['bytes']:,} | `{a['sha256'][:16]}…` | {a['contents']} |"
                       for a in season["assets"])
    lims = "\n".join(f"- **{lim['id']}.** {lim['text']} Size: {lim['magnitude']}." for lim in _listed(season))
    return f"""# PokeJev {season['name']}

{season['name']} is a round robin of {len(season['field'])} players in {season['format']}, played from
{_utc(season['played']['first_game_utc'])} to {_utc(season['played']['last_game_utc'])} (game start times):
{roles['entrant']} decision models called through OpenRouter's Decisions API, the house bot {', '.join(house)},
and {len(refs)} reference players ({', '.join(refs)}). Every pair of players met on the same {len(pairs)} seed
pairs ({pairs[0]}–{pairs[-1]}), once with each team: {t['games']:,} games, {t['decisions']:,} decisions and
{t['model_calls']:,} model calls, in {t['sim_wall_hours']} hours of game time.

This folder is written by `pokejev export` and checked by `pokejev verify`. Nothing in it is edited by hand.

## Final table

{season_table(ratings, players)}

Ratings are Bradley–Terry on the Elo scale, with {by_id[ratings['method']['anchor']['player']]['name']} fixed at
{ratings['method']['anchor']['rating']:.0f}. The 95% intervals and rank ranges come from
{ratings['method']['bootstrap']['reps']:,} bootstrap fits that resample whole seeds, because every matchup shares
the seeds. {_leader_sentence(ratings, players)} `ratings.json` holds every pairwise gap, the tie rule and the
leave-one-seed-out refits.

## Files

| File | What it holds |
|---|---|
| `season.json` | The season manifest: field, seeds, simulator and harness commits, totals, limitations, and the release assets pinned by sha256 |
| `players.json` | Who each player is (model builds, or bot source and budget) and every per-player statistic |
| `ratings.json` | Bradley–Terry ratings, 95% intervals, rank ranges, pairwise gaps, ties and the leave-one-seed-out refits |
| `matrix.json` | Head-to-head results for each of the {len(season['field']) * (len(season['field']) - 1) // 2} matchups |
| `awards.json` | Awards computed by rule, and the ranked highlight games |
| `games.jsonl` | One row per tournament game ({t['games']:,} rows, sorted by id) |
| `provenance.json` | For every game: the harness phase, the commit (recorded, or inferred with its evidence) and the prompt version |
| `errata.json` | Dated corrections, each naming the data tag that fixed it |
| `exhibitions/{EXHIBITION}/` | The unrated exhibition: OurBot against four chat LLMs (`games.jsonl` and `players.json`) |
| `schema/` | JSON Schema (2020-12) for every file above and for the files in the release assets |
| `PROVENANCE.md` | How the games were produced, phase by phase |

## Release assets

Published with the data tag, not in git. `SHA256SUMS` lists the same checksums.

| Asset | Bytes | sha256 | Contents |
|---|---:|---|---|
{assets}

## Reproduce

Rebuild every file here, and every asset, from the raw asset. The exporter replays each game's input log on the
pinned simulator, so run the setup in the repository README first (`./scripts/setup_sim.sh` and `uv sync`):

```bash
mkdir -p runs && zstd -dc {RAW_ASSET} | tar -xf - -C runs
uv run pokejev export --season {season['id']} --runs runs --out /tmp/{season['id']} --assets /tmp/{season['id']}-assets
diff -r /tmp/{season['id']} results/{season['id']}
```

`uv run pokejev verify --season {season['id']} --rebuild` does the same with the assets in `dist/{season['id']}/`,
and also checks every file against its schema and the invariants the exporter guarantees.

## Cite

Cite the repository through `CITATION.cff`. Attribution for the data: "PokeJev {season['name']} by Pranav Govindu,
CC BY 4.0, {REPO_URL}".

## Licence

This folder and the release assets are licensed CC BY 4.0 (`LICENSE-DATA`), except the model answers inside the
raw asset, which are published for verification only under their providers' terms (`THIRD_PARTY.md`). The models'
decisions are AI-generated. The battle logs are output of Pokémon Showdown (MIT). Pokémon names are trademarks of
Nintendo, Creatures Inc. and GAME FREAK inc.; PokeJev is not affiliated with or endorsed by them, Pokémon
Showdown, OpenRouter, TypeSafe AI or any model provider.

## Limitations

{lims}
"""


def provenance_md(season: dict, provenance: dict) -> str:
    rows = provenance["games"]
    survived = Counter(r["phase"] for r in rows)
    recorded = Counter(r["harness"]["commit"] for r in rows if r["phase"] != "exhibition")
    tournament = [r for r in rows if r["phase"] != "exhibition"]
    none = recorded.pop(None, 0)
    signal = Counter((r["prompt_version"], r["level_bug_signal"]) for r in tournament)
    phases = "\n".join(
        f"| {p['name']} | {p['games_played']:,} | {'+' if p['net_games'] else ''}{p['net_games']:,} | "
        f"{survived[p['id']]:,} | `{p['harness']}` | {'yes' if p['recorded'] else 'no'} | {p['prompt_version']} |"
        for p in PHASES)
    notes = "\n".join(f"- **{p['name']}.** {p['notes']}" for p in PHASES if p["notes"])
    rec = ", ".join(f"{n:,} at `{c}`" for c, n in sorted(recorded.items()))
    exh = [r for r in rows if r["phase"] == "exhibition"]
    exh_refs = Counter(r["harness"]["commit"] or r["harness"]["inferred_ref"] for r in exh)
    history = "\n".join(f"| `{h[:7]}` | `{h}` | {when} | {subject} |" for h, when, subject in DEV_HISTORY)
    return f"""# How {season['name']} was produced

{season['name']} was played on one day with the PokeJev harness, then named pokebench, on Pokémon Showdown at
`{season['simulator']['commit']}`. The tournament grew in phases: each phase resumed the same run folder with
more players, and a game already played was kept unless a fix required replaying it. This file is written by
`pokejev export` from `provenance.json`, which holds the same facts per game.

## Phases

| Phase | Games played | Net change | Games in the season | Harness | Commit recorded | Prompt version |
|---|---:|---:|---:|---|---|---|
{phases}

{notes}

## Harness commits

{sum(recorded.values()):,} summaries record the harness commit ({rec}). Recording began at `9385630`, so the
{none:,} summaries written earlier carry none. For each of them `provenance.json` gives the phase, the commit
range it ran on, and the evidence: the phase follows from who played whom, because each phase added players.
Commit timestamps were batched, so time alone does not order the phases.

## Prompt versions

The prompt renderer changed once during the season, at `c90e86d`, which fixed how levels print. Games from the
first three phases used the old renderer (`s1.0`), the later ones the new one (`s1.1`). The prompt text agrees
wherever it can tell: {signal[('s1.0', 'bug')]:,} of the `s1.0` games include a Pokémon whose name starts with L
and all of them print it twice instead of its level, while all {signal[('s1.1', 'fixed')]:,} such `s1.1` games
print the level. No game disagrees.

## The exhibition

{len(exh)} unrated games of OurBot against four chat LLMs, published under `exhibitions/{EXHIBITION}/`, were
played in three sessions: {', '.join(f'{n} at `{ref}`' for ref, n in sorted(exh_refs.items()))}. `provenance.json`
explains the summaries that record `04b4ef2-dirty`.

## Raw logs

The raw asset holds the run folders as the harness wrote them, with one change: home-directory paths in the
Python tracebacks of `errors.jsonl` are replaced by `~`. `errors.jsonl` lists the aborted attempts of games that
were replayed on resume; aborted attempts are not in the season and their API cost is not in its total.

## Development history

The commit ids above refer to the development history that preceded this repository, which starts from a single
squashed commit. Its {len(DEV_HISTORY)} commits are listed here, oldest first.

| Commit | Full id | Committed (UTC) | Subject |
|---|---|---|---|
{history}
"""


def write(out: Path, season: dict, ratings: dict, players: dict, provenance: dict) -> None:
    (out / "README.md").write_text(readme(season, ratings, players), encoding="utf-8")
    (out / "PROVENANCE.md").write_text(provenance_md(season, provenance), encoding="utf-8")
