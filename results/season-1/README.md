# PokeJev Season 1

Season 1 is a round robin of 14 players in gen9randombattle, played from
12 December 2026, 07:43 UTC to 12 December 2026, 11:30 UTC (game start times):
10 decision models called through OpenRouter's Decisions API, the house bot OurBot,
and 3 reference players (Foul Play, SimpleHeuristics, Random). Every pair of players met on the same 10 seed
pairs (1001–1010), once with each team: 1,820 games, 96,435 decisions and
67,423 model calls, in 9.15 hours of game time.

This folder is written by `pokejev export` and checked by `pokejev verify`. Nothing in it is edited by hand.

## Final table

| Rank | Player | Kind | Rating | 95% CI | Rank range | W–L |
|---:|---|---|---:|---|---|---|
| 1 | Foul Play | Search bot | 2100.3 | 1987.9 to 2280.7 | 1–1 | 249–11 |
| 2 | OurBot | Scripted bot | 1789.4 | 1679.1 to 1968.9 | 2–2 | 202–58 |
| 3 | SimpleHeuristics | Scripted bot | 1642.9 | 1554.9 to 1790.9 | 3–5 | 162–98 |
| 4 | Gemini Decision 1 | Decision model | 1601.9 | 1484.7 to 1771.0 | 3–6 | 149–111 |
| 5 | Mammoth 1 | Decision model | 1586.6 | 1495.3 to 1739.2 | 4–6 | 144–116 |
| 6 | GPT-6 Luna Decisions | Decision model | 1535.2 | 1434.8 to 1675.4 | 4–10 | 127–133 |
| 7 | d1-ultra | Decision model | 1532.2 | 1450.4 to 1668.4 | 5–10 | 126–134 |
| 8 | Microsoft Decision 1.1 | Decision model | 1523.2 | 1422.5 to 1673.8 | 6–10 | 123–137 |
| 9 | Jev 1.14 | Decision model | 1517.2 | 1415.3 to 1678.1 | 6–11 | 121–139 |
| 10 | Perplexity Decider v1.3 | Decision model | 1499.1 | 1398.7 to 1638.4 | 7–11 | 115–145 |
| 11 | d1.3-ultra | Decision model | 1459.1 | 1363.1 to 1616.7 | 9–13 | 102–158 |
| 12 | Clef 2 | Decision model | 1446.5 | 1339.7 to 1600.4 | 11–13 | 98–162 |
| 13 | Clef | Decision model | 1424.0 | 1319.4 to 1577.6 | 10–13 | 91–169 |
| 14 | Random | Random | 1000.0 | 1000.0 to 1000.0 | 14–14 | 11–249 |

Ratings are Bradley–Terry on the Elo scale, with Random fixed at
1000. The 95% intervals and rank ranges come from
1,000 bootstrap fits that resample whole seeds, because every matchup shares
the seeds. Foul Play is first in 1,000 of the 1,000 bootstrap fits. OurBot is a clear second. `ratings.json` holds every pairwise gap, the tie rule and the
leave-one-seed-out refits.

## Files

| File | What it holds |
|---|---|
| `season.json` | The season manifest: field, seeds, simulator and harness commits, totals, limitations, and the release assets pinned by sha256 |
| `players.json` | Who each player is (model builds, or bot source and budget) and every per-player statistic |
| `ratings.json` | Bradley–Terry ratings, 95% intervals, rank ranges, pairwise gaps, ties and the leave-one-seed-out refits |
| `matrix.json` | Head-to-head results for each of the 91 matchups |
| `awards.json` | Awards computed by rule, and the ranked highlight games |
| `games.jsonl` | One row per tournament game (1,820 rows, sorted by id) |
| `provenance.json` | For every game: the harness phase, the commit (recorded, or inferred with its evidence) and the prompt version |
| `errata.json` | Dated corrections, each naming the data tag that fixed it |
| `exhibitions/ourbot-vs-llms/` | The unrated exhibition: OurBot against four chat LLMs (`games.jsonl` and `players.json`) |
| `schema/` | JSON Schema (2020-12) for every file above and for the files in the release assets |
| `PROVENANCE.md` | How the games were produced, phase by phase |

## Release assets

Published with the data tag, not in git. `SHA256SUMS` lists the same checksums.

| Asset | Bytes | sha256 | Contents |
|---|---:|---|---|
| `pokejev-season-1-replays.tar.zst` | 9,208,620 | `0f93039448f94088…` | replays/<game-id>.json: one replay file per game (1,840: 1,820 tournament, 20 exhibition), schema/replay.schema.json. |
| `pokejev-season-1-prompts.tar.zst` | 8,719,204 | `44ee10a52549cee2…` | prompts/<game-id>.json: the exact prompt behind every decision of each game (1,840 files), schema/prompts.schema.json. |
| `pokejev-season-1-decisions.jsonl.zst` | 9,023,105 | `0aee599a1f684f31…` | One JSON line per decision (97,494), sorted by game, side and seq, without prompt text; schema/decision.schema.json. |
| `pokejev-season-1-goldens.tar.zst` | 12,696,990 | `612fe4d30a940120…` | goldens/<game-id>.json for the 1,820 tournament games: both players' streams and requests plus PokeJev's own s1.1 menu, prompt and scripted-bot choice at every request; parity fixtures for ports of the engine. |
| `pokejev-season-1-raw.tar.zst` | 15,917,959 | `486735e282b667e7…` | The harness's run folders as written (9,212 files): tournament-ourbot/ and ourbot-llm/. Extract into runs/. Home-directory paths in errors.jsonl tracebacks are replaced by ~; nothing else is changed. |

## Reproduce

Rebuild every file here, and every asset, from the raw asset. The exporter replays each game's input log on the
pinned simulator, so run the setup in the repository README first (`./scripts/setup_sim.sh` and `uv sync`):

```bash
mkdir -p runs && zstd -dc pokejev-season-1-raw.tar.zst | tar -xf - -C runs
uv run pokejev export --season season-1 --runs runs --out /tmp/season-1 --assets /tmp/season-1-assets
diff -r /tmp/season-1 results/season-1
```

`uv run pokejev verify --season season-1 --rebuild` does the same with the assets in `dist/season-1/`,
and also checks every file against its schema and the invariants the exporter guarantees.

## Cite

Cite the repository through `CITATION.cff`. Attribution for the data: "PokeJev Season 1 by Pranav Govindu,
CC BY 4.0, https://github.com/PranavGovindu/Pokejev".

## Licence

This folder and the release assets are licensed CC BY 4.0 (`LICENSE-DATA`), except the model answers inside the
raw asset, which are published for verification only under their providers' terms (`THIRD_PARTY.md`). The models'
decisions are AI-generated. The battle logs are output of Pokémon Showdown (MIT). Pokémon names are trademarks of
Nintendo, Creatures Inc. and GAME FREAK inc.; PokeJev is not affiliated with or endorsed by them, Pokémon
Showdown, OpenRouter, TypeSafe AI or any model provider.

## Limitations

- **ten-seeds.** Only 10 seed pairs, so the season rests on 20 random teams. Ratings in the middle of the table overlap, and their 95% rank ranges are wide. Size: 10 seed pairs; widest 95% rank range: GPT-6 Luna Decisions, 4–10.
- **unrecorded-harness-commit.** Summaries written before the harness recorded its commit carry none. provenance.json infers each one from the documented run order and states its evidence. Size: 1,305 of 1,820 games.
- **mid-season-fixes.** Two harness fixes landed mid-season: the Revival Blessing target menu and SimpleHeuristics' Terastallization. Every affected game, and the one game a random fallback had decided, was replayed with the fixed harness and replaced its earlier copy. Size: 255 games replayed.
- **type-only-effectiveness-hint.** The prompt's "xN vs target" hint is type-only and ignores abilities: it printed "Earthquake x2 vs bronzong" next to "ability levitate". Such hits are counted separately and never named as blunders. Size: 69 of the 437 avoidable immunity hits by decision models.
- **side-condition-turn.** Side conditions other than Spikes and Toxic Spikes printed the turn they were set as if it were a count: "stealth_rockx3" meant "set on turn 3", not three layers. Size: 13,372 of 67,423 model calls (19.8%) saw at least one such line.
- **level-bug.** Before commit c90e86d, the prompt printed a Pokémon whose name starts with L twice instead of with its level ("Lokix Lokix" for "Lokix L82"). The games played before the fix were not replayed. Size: 12,612 of 67,423 model calls (18.7%); 528 of the 1,305 games played before the fix show it.
- **simpleheuristics-no-setup.** SimpleHeuristics never uses setup moves: in poke-env 0.17 that branch compares an Enum with a string. It is kept as shipped, so the reference bot is the one everyone else runs. Size: 0 setup moves chosen in 1,727 free decisions with one on the menu.
- **provider-sampling.** Jev 1.14 and Clef are not deterministic under their providers' default sampling: shown a byte-identical prompt again, they sometimes chose differently. Every other decision model repeated its choice every time. Size: Jev 1.14 repeated its choice for 85.0% of 200 repeated prompts; Clef repeated its choice for 92.7% of 259 repeated prompts.
- **untested-states.** No Ditto, Zorua or Zoroark appeared on any team, and the simulator never refused a choice because a trap was revealed, so the harness's handling of those states is untested. Size: 0 of 1,820 games.
