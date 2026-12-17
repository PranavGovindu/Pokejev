# Season 1 late entry: Gemini Decision 2

Gemini Decision 2 (`google/gemini-decision-2`, build `google/gemini-decision-2-20261215`) was released after Season 1 was played. It joins as a
late entry: it played each of the season's 14 players on the season's 10 seed pairs
(1001–1010), once with each team, and is rated against the season's frozen field. The season's own
files are unchanged, and its table, ranks and findings stand as published.

The 280 games were played from 17 December 2026, 09:45 UTC to
17 December 2026, 10:15 UTC (game start times) at the harness commit of the season's final phase
(`04b4ef2`), with prompt version s1.1, the season's simulator commit and the same
Decisions API question: Gemini Decision 2 was appended to a copy of the season's run folder, so the harness scheduled exactly
its games. They made 12,131 model calls over 14,546 decisions.

This folder is written by `pokejev export-late` and checked by `pokejev verify-late`. Nothing in it is edited by
hand.

## Rating

Gemini Decision 2 is rated **1772.4** (95% CI 1683.9 to 1915.4). Among the season's players it would rank
3 of 15 (95% rank range 2–3); among the 11 decision models it would
rank 1.

| Rank | Player | Kind | Rating | 95% CI | Rank range | W–L | Full refit | Change |
|---:|---|---|---:|---|---|---|---:|---:|
| 1 | Foul Play | Search bot | 2100.3 | 1987.9 to 2280.7 | 1–1 | 249–11 | 2109.7 | +9.4 |
| 2 | OurBot | Scripted bot | 1789.4 | 1679.1 to 1968.9 | 2–3 | 202–58 | 1778.4 | -11.0 |
| 3 | **Gemini Decision 2** (late entry) | Decision model | 1772.4 | 1683.9 to 1915.4 | 2–3 | 208–72 | 1774.7 | +2.3 |
| 4 | SimpleHeuristics | Scripted bot | 1642.9 | 1554.9 to 1790.9 | 4–6 | 162–98 | 1641.3 | -1.6 |
| 5 | Gemini Decision 1 | Decision model | 1601.9 | 1484.7 to 1771.0 | 4–7 | 149–111 | 1606.3 | +4.4 |
| 6 | Mammoth 1 | Decision model | 1586.6 | 1495.3 to 1739.2 | 5–7 | 144–116 | 1592.0 | +5.4 |
| 7 | GPT-6 Luna Decisions | Decision model | 1535.2 | 1434.8 to 1675.4 | 5–11 | 127–133 | 1543.8 | +8.6 |
| 8 | d1-ultra | Decision model | 1532.2 | 1450.4 to 1668.4 | 6–11 | 126–134 | 1532.4 | +0.2 |
| 9 | Microsoft Decision 1.1 | Decision model | 1523.2 | 1422.5 to 1673.8 | 7–11 | 123–137 | 1526.7 | +3.5 |
| 10 | Jev 1.14 | Decision model | 1517.2 | 1415.3 to 1678.1 | 7–12 | 121–139 | 1518.2 | +1.0 |
| 11 | Perplexity Decider v1.3 | Decision model | 1499.1 | 1398.7 to 1638.4 | 8–12 | 115–145 | 1506.7 | +7.6 |
| 12 | d1.3-ultra | Decision model | 1459.1 | 1363.1 to 1616.7 | 10–14 | 102–158 | 1462.9 | +3.8 |
| 13 | Clef 2 | Decision model | 1446.5 | 1339.7 to 1600.4 | 12–14 | 98–162 | 1453.8 | +7.3 |
| 14 | Clef | Decision model | 1424.0 | 1319.4 to 1577.6 | 11–14 | 91–169 | 1426.2 | +2.2 |
| 15 | Random | Random | 1000.0 | 1000.0 to 1000.0 | 15–15 | 11–249 | 1000.0 | +0.0 |

Every season rating is held at its value in `results/season-1/ratings.json` (sha256
`fbcccbbbf5668cba…`), on the same Elo scale with Random at
1000. Gemini Decision 2's rating is the Bradley–Terry fit of its own games against those ratings, with the
season's weak prior. Its interval repeats the season's 1,000 seed-bootstrap draws: each draw refits the season
exactly as it was published and fits Gemini Decision 2 against that refit on its games from the same seeds, so the interval
carries the field's uncertainty as well as its own. `ratings.json` is the season's table with Gemini Decision 2 inserted: the
field's ratings, intervals, records and pairwise gaps are the season's, while ranks, rank ranges, field-relative
intervals and first-place counts are recounted over 15 players.

The last two columns are the transparency check, `refit.json`: one fit of all 2,100 games with every
rating free. It would put Gemini Decision 2 at 1774.7 and move no field rating by more than 11.0 points
(OurBot). It is not the rating of record.

## Files

| File | What it holds |
|---|---|
| `entry.json` | The entry's manifest: what it was rated against, seeds, simulator and harness, totals, the builds each opponent answered with, limitations, and the release assets pinned by sha256 (schema: `../schema/late-entry.schema.json`) |
| `players.json` | Who Gemini Decision 2 is (model, builds) and its per-player statistics; signature moves and Pokémon shares compare it with every player in the season and in these games |
| `ratings.json` | The season's ratings with Gemini Decision 2 inserted and the field held fixed: intervals, rank ranges, pairwise gaps, ties and the leave-one-seed-out refits |
| `refit.json` | The transparency check: a full Bradley–Terry refit of all 2,100 games |
| `matrix.json` | Head-to-head results of Gemini Decision 2 against each of the 14 season players |
| `games.jsonl` | One row per game (280 rows, sorted by id) |
| `provenance.json` | For every game: the harness phase, its recorded commit and the prompt version |

Every file except `entry.json` uses the season's schemas in `results/season-1/schema/`.

## Release assets

Published with the data tag, not in git. `SHA256SUMS` lists the same checksums.

| Asset | Bytes | sha256 | Contents |
|---|---:|---|---|
| `pokejev-season-1-gemini-decision-2-replays.tar.zst` | 1,543,745 | `b1b9f85d96a65c52…` | replays/<game-id>.json: one replay file per game (280), results/season-1/schema/replay.schema.json. |
| `pokejev-season-1-gemini-decision-2-prompts.tar.zst` | 1,337,433 | `a28bee1e80fe83f0…` | prompts/<game-id>.json: the exact prompt behind every decision of each game (280 files), results/season-1/schema/prompts.schema.json. |
| `pokejev-season-1-gemini-decision-2-decisions.jsonl.zst` | 1,684,067 | `314c57f642212184…` | One JSON line per decision (14,546), sorted by game, side and seq, without prompt text; results/season-1/schema/decision.schema.json. |
| `pokejev-season-1-gemini-decision-2-goldens.tar.zst` | 1,939,588 | `0829b7b23d90df07…` | goldens/<game-id>.json for the 280 games: both players' streams and requests plus PokeJev's own s1.1 menu, prompt and scripted-bot choice at every request; parity fixtures for ports of the engine. |
| `pokejev-season-1-gemini-decision-2-raw.tar.zst` | 2,793,439 | `a5d70d67fdd45417…` | The entry's run folder as the harness wrote it (1,401 files): late-gemini-decision-2/, with the manifest it rewrote and the entry's games. Extract into runs/ next to the season's raw asset. |

## Reproduce

Rebuild every file here, and every asset, from the season's raw asset and this entry's. Run the setup in the
repository README first (`./scripts/setup_sim.sh` and `uv sync`):

```bash
mkdir -p runs
zstd -dc pokejev-season-1-raw.tar.zst | tar -xf - -C runs
zstd -dc pokejev-season-1-gemini-decision-2-raw.tar.zst | tar -xf - -C runs
uv run pokejev export-late --entry gemini-decision-2 --runs runs --out /tmp/gemini-decision-2 --assets /tmp/gemini-decision-2-assets
diff -r /tmp/gemini-decision-2 results/season-1/late-entries/gemini-decision-2
```

`uv run pokejev verify-late --entry gemini-decision-2 --rebuild` does the same with the assets in `dist/season-1/` and
`dist/season-1-gemini-decision-2/`, and also checks every file against its schema, the field against the season's ratings.json,
and the invariants the exporter guarantees.

## Licence

As for the season: this folder and the release assets are licensed CC BY 4.0 (`LICENSE-DATA`), except the model
answers inside the raw asset, which are published for verification only under their providers' terms
(`THIRD_PARTY.md`). The models' decisions are AI-generated. PokeJev is independent and is not affiliated with or
endorsed by Google, OpenRouter or any other model provider.

## Limitations

The season's limitations apply here too (`results/season-1/season.json`). Specific to this entry:

- **frozen-field.** The field's ratings stay at their Season 1 values, so the 280 new games inform only Gemini Decision 2's rating, including the games its opponents won or lost against it. refit.json refits every game with every rating free. Size: largest move of a field rating in the full refit: 11.0 points (OurBot).
- **opponent-builds.** The opponents were called again 5 days after the season. Where a provider served a different build behind the same model id, that opponent is not exactly the player the season rated. Size: 0 of 10 decision-model opponents answered with a build the season did not see.
- **ten-seeds.** As in the season, only 10 seed pairs, so the entry's interval and rank range are wide. Size: 95% CI 1683.9 to 1915.4 (231.5 points wide); rank range among the 15 players 2–3.
