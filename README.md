<h1><picture><source media="(prefers-color-scheme: dark)" srcset="docs/assets/banner-dark.png"><img src="docs/assets/banner.png" alt="PokeJev: Decision models playing Pokémon"></picture></h1>

[Website](https://pokejev-bench.pages.dev) · [Methodology](https://pokejev-bench.pages.dev/methodology) · [Results](results/season-1/)

PokeJev is a benchmark for decision models, LLMs and scripted bots on Pokémon Showdown's Gen 9 Random Battles.
Two players at a time play seeded battles on a pinned copy of the Showdown simulator; each sees only its own side,
as text with a numbered menu of legal actions, and answers with one action. Every decision is logged with the
prompt the player saw and its answer (for decision models, a probability for every action), and every game replays
exactly from its input log.

[![Turns 19 to 21 of GPT-6 Luna Decisions against Mammoth 1 on the website: Necrozma's Moongeist Beam does nothing to Regigigas, then Brick Break knocks it out](docs/assets/sample.gif)](https://pokejev-bench.pages.dev/s1/games/mammoth-1-vs-gpt-6-luna-decisions-1008a?t=20&d=p220)

GPT-6 Luna Decisions puts 91% on a move its prompt marked as doing nothing (x0), then knocks Regigigas out with
Brick Break the next turn and goes on to win. [Watch the full replay on the website.](https://pokejev-bench.pages.dev/s1/games/mammoth-1-vs-gpt-6-luna-decisions-1008a?t=20&d=p220)

## Leaderboard

<!-- season-1:begin (written by pokejev export and export-late from results/season-1; do not edit) -->
15 players and 2,100 rated games on 10 seed pairs.
11 decision models play through OpenRouter's Decisions API; Foul Play, SimpleHeuristics and Random are
reference players, and RuleBot (`ourbot` in the code and data) is PokeJev's own scripted bot.

| Rank | Player | Kind | Rating | 95% CI | Rank range | W–L |
|---:|---|---|---:|---|---|---|
| 1 | Foul Play | Search bot | 2100.3 | 1987.9–2280.7 | 1–1 | 249–11 |
| 2 | RuleBot | Scripted bot | 1789.4 | 1679.1–1968.9 | 2–3 | 202–58 |
| 3 | Gemini Decision 2 | Decision model | 1772.4 | 1683.9–1915.4 | 2–3 | 208–72 |
| 4 | SimpleHeuristics | Scripted bot | 1642.9 | 1554.9–1790.9 | 4–6 | 162–98 |
| 5 | Gemini Decision 1 | Decision model | 1601.9 | 1484.7–1771.0 | 4–7 | 149–111 |
| 6 | Mammoth 1 | Decision model | 1586.6 | 1495.3–1739.2 | 5–7 | 144–116 |
| 7 | GPT-6 Luna Decisions | Decision model | 1535.2 | 1434.8–1675.4 | 5–11 | 127–133 |
| 8 | d1-ultra | Decision model | 1532.2 | 1450.4–1668.4 | 6–11 | 126–134 |
| 9 | Microsoft Decision 1.1 | Decision model | 1523.2 | 1422.5–1673.8 | 7–11 | 123–137 |
| 10 | Jev 1.14 | Decision model | 1517.2 | 1415.3–1678.1 | 7–12 | 121–139 |
| 11 | Perplexity Decider v1.3 | Decision model | 1499.1 | 1398.7–1638.4 | 8–12 | 115–145 |
| 12 | d1.3-ultra | Decision model | 1459.1 | 1363.1–1616.7 | 10–14 | 102–158 |
| 13 | Clef 2 | Decision model | 1446.5 | 1339.7–1600.4 | 12–14 | 98–162 |
| 14 | Clef | Decision model | 1424.0 | 1319.4–1577.6 | 11–14 | 91–169 |
| 15 | Random | Random | 1000.0 | 1000.0–1000.0 | 15–15 | 11–249 |

Gemini Decision 2 was added after Season 1 and rated against its frozen field; Season 1 ratings are unchanged.
<!-- season-1:end -->

## Methodology

```mermaid
flowchart LR
  subgraph node[Node 24]
    R[sim/runner.mjs<br/>BattleStream + getPlayerStreams]
  end
  subgraph py[Python harness]
    G[game.py<br/>one poke-env Battle per side]
    S[render.py<br/>text state + legal actions]
    A[agents.py]
  end
  R -- "p1 / p2 protocol (JSON lines)" --> G
  G --> S --> A
  A -- "move 2 / switch 4" --> R
  A -. chat completions .-> OR[(OpenRouter)]
  A -. Decisions API .-> OR
```

- **Simulator.** `scripts/setup_sim.sh` clones `smogon/pokemon-showdown` at a pinned commit into `vendor/` and
  builds it. `sim/runner.mjs` runs the battle in-process and passes each player only its own stream.
- **Seeds and pairing.** A round robin on shared seeds: every pair of players plays two games on each pair seed,
  the same seeds for every matchup (Season 1 used pair seeds 1001–1010: 20 games per matchup). A pair seed derives
  a battle seed and two team seeds, A and B. In the first game of a pair p1 gets team A and p2 gets team B; the
  second game swaps the players, so each player plays both teams from both seats. The seed derivation keeps the
  project's first name, `pokebench`, as a frozen namespace: changing it would change every team.
- **State.** The player's full team (HP, status, stats, item, ability, Tera type, moves with type, power and
  accuracy), its active Pokémon's types, boosts and volatiles, everything the opponent has revealed, weather,
  terrain and hazards, the last three turns in plain English, and the numbered legal actions (moves, moves with
  Tera, switches). By default each move is annotated with its type effectiveness against the opposing active
  Pokémon ("open book"); `--closed-book` removes that.
- **Players** (`--p1/--p2`, `--a/--b`):
  - `decision:<model>`: a decision model through OpenRouter's Decisions API (`POST /api/alpha/decisions`). The
    legal actions become the options of one typed `choice` question, and the model returns a probability for every
    action, all of which are logged. These models generate no text, so there is nothing to repair; an unusable
    answer falls back to a random legal action and is counted.
  - `llm:<model>[@effort]`: a chat model that must answer `{"action": N, "reason": "..."}`. Invalid output gets
    one repair retry, then a random legal action; both are counted.
  - `heuristic`: poke-env's `SimpleHeuristicsPlayer`, the reference bot, subclassed so it can Terastallize (poke-env
    0.17 never reads the request's Tera type). `random`: poke-env's `RandomPlayer`. On a Revival Blessing menu
    both revive the first fainted Pokémon.
  - `foulplay[@iterations]`: [Foul Play](https://github.com/pmariglia/foul-play), an MCTS search bot on poke-engine,
    as a strong anchor. It runs as a separate process and sees only its own player's stream. Its budget is a fixed
    number of MCTS iterations per sampled opponent state (default 50,000), not wall-clock time, so parallel games
    cannot change its strength.
  - `ourbot`: RuleBot, PokeJev's own scripted player (`pokejev/ourbot.py`). It uses only its own player's view: a
    deterministic damage estimate (stats, STAB, types, immunity abilities, attacker abilities, weather, burn, known
    items), speed and priority, and Showdown's public Gen 9 random-battle sets to guess the opponent's unrevealed
    moves and abilities. It scores every legal action (damage, KO bonuses, setup, recovery, status, hazards, Tera,
    switches) and plays the best one. No search, rollouts, learning or model calls. It was tuned only on
    development seeds 5001–5300, never on a tournament seed.
- **Ratings.** Bradley–Terry, fitted by MAP Newton with a weak Gaussian prior, on the Elo scale with Random pinned
  at 1000. The 95% intervals and rank ranges come from 1,000 bootstrap fits that resample whole seeds: the seed (two
  teams) is the independent unit, so the intervals reflect how few seeds were played. Two players are tied when one
  is above the other in fewer than 975 of the 1,000 fits. Leave-one-seed-out refits check that no single seed decides
  the table. A model added after the season plays every Season 1 player on the same pair seeds, once with each
  team, and is fitted against the season's ratings held fixed; each bootstrap fit refits the season and fits the
  entry against that refit, which gives the table its ranks and rank ranges. The season's rows keep their ratings,
  intervals and records.
- **Probabilities.** A decision model's probabilities are a policy over the menu, not calibrated beliefs about
  winning. The provider-reported `confidence` field is logged raw and is not comparable across providers.
- **What counts as a blunder.** Only decisions whose prompt stated the cause outright: a move marked x0, a type
  rule, Prankster into a Dark type, or a boosting move at +6. Immunities that only a revealed ability explains are
  counted separately, because the prompt's own effectiveness hint ignores abilities.

### Limitations

- **Small sample.** Every pair played the same 10 seed pairs (20 random teams), so mid-table ratings overlap and
  their rank ranges are wide.
- **Few models for the findings.** The [findings](https://pokejev-bench.pages.dev/#what-separates) are correlations
  across 10 decision models: suggestive, not proof, and only the Foul Play-based ones clear the bar for the 93
  measures tried.

Run-level notes and errata are in [results/season-1/README.md](results/season-1/README.md).

## Reproduce

Needs Node ≥ 22.18, Python ≥ 3.10 and [uv](https://docs.astral.sh/uv/).

```bash
nvm use                       # .nvmrc pins Node 24 (PokeJev also finds nvm installs >= 22 on its own)
./scripts/setup_sim.sh        # build Pokémon Showdown into vendor/ and the exporter's Node packages (a minute)
uv sync                       # Python dependencies into .venv/
```

**Check the published numbers** (no API key, no spend). Download the raw asset from the Season 1 release, extract
it into `runs/`, and rebuild everything:

```bash
mkdir -p runs && zstd -dc pokejev-season-1-raw.tar.zst | tar -xf - -C runs
uv run pokejev export --season season-1          # writes results/season-1/ and dist/season-1/
uv run pokejev verify --season season-1          # schemas, invariants, asset checksums
git diff --stat results/                         # empty: the export reproduces the committed files
```

`pokejev verify --rebuild` re-exports from the raw asset into a temporary folder and compares every byte.

**Play games.** Model players need an OpenRouter API key in `.env` (git-ignored) or in a file passed with
`--env-file`:

```bash
echo 'OPENROUTER_API_KEY=sk-or-...' > .env
uv run pokejev game --p1 decision:liquid/d1.3-ultra --p2 heuristic --seed 7
```

Bots and the simulator are deterministic for a seed; model answers are not, so replaying Season 1 with live models
gives new games.

## Run games

A free smoke test with no API calls: `uv run pokejev pair --a heuristic --b random --seed 1`.

A seed-swapped pair (two games, same seeds, the players trade sides and teams):

```bash
uv run pokejev pair --a decision:liquid/d1.3-ultra --b llm:deepseek/deepseek-v4.1-flash-1017 --seed 7
```

Several pairs in parallel (one process and one simulator per game, `--jobs` games at a time, default 6). Each game
keeps its own run folder under `runs/<timestamp>_batch/`, and `batch.json` records the wall time, the speedup over
running the games one after another, and the total cost:

```bash
uv run pokejev batch --a decision:liquid/d1.3-ultra --b decision:baseten/mammoth-1 --seeds 404 505 606 --jobs 6
```

OpenRouter 429s and 5xx errors are retried with backoff, honouring `Retry-After`. `--max-cost` (default $1)
aborts a game once its API spend passes the cap.

### Round-robin tournament

Games run on a process pool, and a finished game is never replayed: rerun the same command after a crash or a
rate-limit stall and it picks up where it stopped. A game where a model's API calls all fail, or where the
simulator rejects a choice, is aborted and logged to `errors.jsonl` instead of being decided by random fallbacks,
so the rerun plays it again. `--max-total-cost` stops scheduling new games once the tournament's spend passes the
cap, and `--max-failures` (default 10) stops after that many aborted games in a row. To add a player later, rerun
with the same seeds and the existing players listed first, then the new one: only the new matchups are played.
Raising `--pairs` (same `--seed-base`) likewise plays only the new seeds.

```bash
uv run pokejev tournament --dir runs/my-season --pairs 10 --jobs 16 --max-total-cost 20 \
  --players decision:liquid/d1.3-ultra decision:baseten/mammoth-1 decision:cloudflare/clef-2 heuristic random
uv run pokejev ratings --dir runs/my-season
```

`ratings` prints the leaderboard and writes `<dir>/report/`: `ratings.json`, `leaderboard.png` and a
self-contained `leaderboard.html` with the win matrix and links to highlight replays. It refuses to build if any
move was decided by a random fallback (`--allow-fallbacks` overrides).

### Foul Play anchor (optional)

The harness never imports Foul Play. `scripts/setup_foulplay.sh` clones it at a pinned commit into git-ignored
`vendor/foul-play/` and builds its own virtual environment with poke-engine compiled for Gen 9 (needs Rust).
`third_party/foulplay-bridge/` (GPL-3.0-only) runs Foul Play's battle loop on one player's protocol stream over
stdin/stdout, and contains a small adapted part of Foul Play's search loop; `pokejev/foulplay.py` talks to it as a
subprocess.

```bash
./scripts/setup_foulplay.sh
uv run pokejev game --p1 foulplay --p2 heuristic --seed 7
```

`uv run pokejev summarize` totals every game under `runs/`. Tests: `uv run pytest` (tests that need the Season 1
raw data skip themselves when it is missing). The old command name `pokebench` still works as an alias.

## Outputs

Each game writes `runs/<timestamp>_s<seed><a|b>_<p1>_vs_<p2>/`:

| File | What |
|---|---|
| `replay.html` | Showdown replay; open it in a browser (it loads the viewer from play.pokemonshowdown.com) |
| `decisions.jsonl` | One line per decision: prompt, legal actions, raw responses, chosen action, invalid count, fallback, latency, tokens, cost, and for decision models the per-action probabilities |
| `summary.json` | Seeds, winner, turns, harness commit, and per-side cost, latency and invalid outputs |
| `inputlog.txt` | Showdown input log; replaying it reproduces the battle exactly |
| `spectator.log` | Raw spectator protocol |

`runs/` is git-ignored except `runs/sample/`, which holds the first game played with this harness.

`pokejev export` turns a finished season into `results/<season>/` (in git: manifest, players, ratings, matrix,
awards, one row per game, provenance, errata and JSON schemas) and five release assets in `dist/<season>/`:
replays, prompts, the per-turn decisions table, parity goldens and the raw run folders.

## Layout

```
sim/runner.mjs              Node bridge to the Showdown BattleStream (JSON lines on stdio)
sim/replay_index.mjs        replays input logs on the pinned simulator for the exporter
sim/narrate.mjs             battle narration for replay files (@pkmn/view)
sim/golden_capture.mjs      captures both players' streams for the goldens
pokejev/game.py             game loop, seeds, logging, replay HTML
pokejev/render.py           text state and legal-action enumeration
pokejev/turnlog.py          recent turns in plain English, per player
pokejev/agents.py           OpenRouter chat and Decisions API adapters, poke-env bots
pokejev/ourbot.py           RuleBot, the scripted damage-estimate player
pokejev/foulplay.py         Foul Play agent (subprocess client)
pokejev/tournament.py       resumable round-robin scheduler
pokejev/ratings.py          Bradley–Terry fit, bootstrap, win matrix, chart and HTML page
pokejev/export/             season export, late entries, statistics, schemas and verify
pokejev/cli.py              game / pair / batch / tournament / ratings / summarize / export / verify /
                            export-late / verify-late
scripts/setup_sim.sh        pinned simulator checkout and build
scripts/setup_foulplay.sh   pinned Foul Play checkout and its own venv (optional anchor)
third_party/foulplay-bridge/  GPL-3.0-only bridge that runs Foul Play on a player stream
results/season-1/           Season 1 results and its late entries (CC BY 4.0)
```

## Licence

- **Code:** MIT (`LICENSE`), except `third_party/foulplay-bridge/`, which is GPL-3.0-only because it contains
  adapted Foul Play code. It is a separate program; the MIT harness only talks to it over stdin/stdout.
- **Data:** `results/`, `runs/sample/` and the release assets are CC BY 4.0 (`LICENSE-DATA`). The model answers inside the raw assets are AI-generated and published for verification only,
  under their providers' terms.
- **Third parties:** `THIRD_PARTY.md` lists every component PokeJev contains, downloads or depends on, and the
  terms of each Season 1 model provider.
- **Trademarks:** Pokémon and Pokémon character names are trademarks of Nintendo, Creatures Inc. and GAME FREAK inc.
  PokeJev is an independent project, not affiliated with or endorsed by them, The Pokémon Company, Smogon or
  Pokémon Showdown, OpenRouter, TypeSafe AI, or any model provider.

## Citation

If you found this work useful or refer to it anywhere, please cite it as:

```bibtex
@misc{govindu2026pokejev,
  author = {Pranav Govindu},
  title = {PokeJev: Decision Models Playing Pok\'emon},
  year = {2026},
  howpublished = {\url{https://pokejev-bench.pages.dev}},
  note = {Code and data: https://github.com/PranavGovindu/Pokejev}
}
```

GitHub's "Cite this repository" button (from `CITATION.cff`) gives the same in other formats.
