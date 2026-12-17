# Third-party software, data and services

PokeJev's own code is licensed MIT (see `LICENSE`). The data PokeJev produces (`results/`, `runs/sample/` and the season release assets) is licensed CC BY 4.0 (see `LICENSE-DATA`).
This file lists the third-party components PokeJev contains, downloads or depends on, with their licences and how PokeJev uses them.
None of these projects or companies endorses PokeJev.

## Included in this repository

| Component | Licence | How PokeJev uses it |
|---|---|---|
| `third_party/foulplay-bridge/` | GPL-3.0-only (see its `LICENSE`) | A separate program that runs Foul Play's battle loop on one player's Showdown protocol stream (stdin/stdout, JSON lines). Its `make_find_best_move()` is adapted from `find_best_move()` in Foul Play's `fp/search/main.py` (Copyright (C) pmariglia and Foul Play contributors). PokeJev's harness starts it as a subprocess and never imports it. |
| Replay file layout in `pokejev/game.py` (`replay_html`) and in each `replay.html` | MIT | The HTML scaffold follows the "Download replay" file written by `BattleLog.createReplayFile` in the Pokémon Showdown client (`play.pokemonshowdown.com/src/battle-log.ts`, smogon/pokemon-showdown-client). Copyright (c) Guangcong Luo and contributors. That file is MIT; the client repository as a whole is AGPL-3.0. |
| `docs/assets/banner.png`, `docs/assets/banner-dark.png` | The type: OFL-1.1 | The README's banner: PokeJev's own pixel-art octopus, and the name and subtitle set in Geist (SIL Open Font License 1.1, Vercel), drawn into the image. No font file is included. |
| `docs/assets/sample.gif` | Not covered by PokeJev's licences | The README's clip: a screen recording of turns 19 to 21 of one Season 1 game (GPT-6 Luna Decisions against Mammoth 1) on the PokeJev website. The battle scene is drawn by the Pokémon Showdown client's battle engine (MIT; its move animations are CC0-1.0). The Pokémon sprites, team icons and effect images in it, among them Showdown's Poké Ball effect for a fraction of a second, come from play.pokemonshowdown.com and depict the Pokémon games, whose rights belong to Nintendo, Creatures Inc. and GAME FREAK inc. The interface text is set in Geist and Geist Mono (OFL-1.1). Its icons are Lucide (ISC), except the chevrons, which Lucide took from Feather (MIT). |

## Downloaded at setup time (not included)

| Component | Version | Licence | How PokeJev uses it |
|---|---|---|---|
| [Pokémon Showdown](https://github.com/smogon/pokemon-showdown) | commit `24c80eefdadc02bbcac1d3a3e69c9f89dad244f7` | MIT, Copyright (c) 2011-2026 Guangcong Luo and other contributors | `scripts/setup_sim.sh` clones and builds it into `vendor/pokemon-showdown/` (git-ignored). `sim/runner.mjs` runs every battle with its `BattleStream` API, and the exporter replays input logs on it. OurBot reads `data/random-battles/gen9/sets.json` at run time. `npm install` also fetches Showdown's own dependencies (MIT, ISC, Apache-2.0, BSD, BlueOak-1.0.0, Python-2.0). |
| [Foul Play](https://github.com/pmariglia/foul-play) | commit `8f541f80f91f960603673796559f796b10ccf0fb` | GPL-3.0 | Optional search-bot anchor. `scripts/setup_foulplay.sh` clones it into `vendor/foul-play/` (git-ignored) with its own virtual environment. It is used only through `third_party/foulplay-bridge/`. Its pinned dependencies: requests 2.33.0 (Apache-2.0), websockets 14.1 (BSD-3-Clause), python-dateutil 2.8.0 (Apache-2.0 AND BSD-3-Clause), plus certifi (MPL-2.0), charset-normalizer (MIT), idna (BSD-3-Clause), urllib3 (MIT) and six (MIT). |
| [poke-engine](https://github.com/pmariglia/poke-engine) | 0.0.48 | MIT, Copyright (c) 2024 pmariglia | Foul Play's search engine. It is built from source for Foul Play with the `terastallization` feature and needs Rust. Its Rust dependencies are MIT and/or Apache-2.0 licensed. |
| [pkmn/randbats](https://github.com/pkmn/randbats) data | fetched when Foul Play runs | MIT | Foul Play downloads Gen 9 Random Battle set statistics from `pkmn.github.io/randbats` to infer opponents' sets. |

## Python dependencies (installed by uv from `uv.lock`, not included)

Exact versions are pinned in `uv.lock`.

| Package | Licence | Used for |
|---|---|---|
| [poke-env](https://github.com/hsahovic/poke-env) | MIT, Copyright (c) 2019 Haris Sahovic | Battle-state tracking from the protocol stream; move, type and Pokédex data; the `SimpleHeuristicsPlayer` and `RandomPlayer` baselines, subclassed in `pokejev/agents.py`. |
| httpx | BSD-3-Clause | Calls to the OpenRouter API. |
| python-dotenv | BSD-3-Clause | Reads the API key from a local `.env`. |
| numpy | BSD-3-Clause (wheels also bundle OpenBLAS, BSD-3-Clause, and libgfortran, GPL-3.0-or-later WITH GCC-exception-3.1) | Bradley-Terry fit and bootstrap. |
| matplotlib | Matplotlib License (PSF-based) | The leaderboard chart. Its text is drawn in DejaVu Sans, which matplotlib bundles; DejaVu is under the Bitstream Vera and Arev font licences, with DejaVu's changes in the public domain. |
| jsonschema | MIT | Validates every exported file against `results/season-1/schema/`. |
| zstandard | BSD-3-Clause | Writes and reads the zstd-compressed release assets. |
| pytest (dev only) | MIT | Tests. |

Transitive dependencies:

- **MIT:** anyio, attrs, charset-normalizer, exceptiongroup, farama-notifications, fonttools, gymnasium, h11, iniconfig, jsonschema-specifications, pettingzoo, pluggy, pyparsing, referencing, rpds-py, six, tabulate, tomli, urllib3
- **BSD-3-Clause:** cloudpickle, colorama, contourpy, cycler, httpcore, idna, kiwisolver, websockets
- **BSD-2-Clause:** pygments
- **Apache-2.0:** requests, tzdata
- **Apache-2.0 OR BSD-2-Clause:** packaging
- **BSD-3-Clause; Apache-2.0 AND BSD-3-Clause on Python 3.10:** python-dateutil
- **MIT-CMU:** pillow
- **PSF-2.0:** typing-extensions
- **MPL-2.0:** certifi
- **MPL-2.0 AND (Apache-2.0 OR MIT):** orjson

<!-- node-packages -->

## Tools (not included)

| Tool | Licence | Used for |
|---|---|---|
| Node.js (≥ 22.18; `.nvmrc` pins 24) | MIT | Runs the Showdown simulator. |
| uv | Apache-2.0 OR MIT | Python environments. |
| hatchling | MIT | Build backend declared in `pyproject.toml`. |
| Python | PSF-2.0 | Harness runtime. |
| Rust toolchain | Apache-2.0 OR MIT | Builds poke-engine for the optional Foul Play anchor. |

## Services and resources used at run or view time

- **OpenRouter** (<https://openrouter.ai>)
  - **What it provides.** Language-model and decision-model APIs, used under OpenRouter's Terms of Service (<https://openrouter.ai/terms>) and each model provider's terms.
  - **Season 1 models.** Ten decision models called through OpenRouter's Decisions API. The table below lists each model's slug, the build that answered (recorded in every decision as `model_build`) and the provider's terms. The decision logs do not record which host served a call; if OpenRouter routed a model through another host, that host's terms apply too.
  - **Late entries.** Gemini Decision 2, released after the season, played 280 games against the Season 1 players through the same Decisions API (`results/season-1/late-entries/gemini-decision-2/`). It is the last row of the table.
  - **Exhibition models.** Four chat models (Claude Opus 5.5, Kimi K3.1 Pro, GPT-6.3 Astra and Grok 4.7) played 20 unrated exhibition games through OpenRouter's chat completions API.
  - **What the data keeps.** The published decision logs contain these models' answers: the chosen option, per-option probabilities and confidence, and for the exhibition games the chat reply. **The answers are AI-generated.**

| Model slug | Build recorded in the logs | Provider terms |
|---|---|---|
| `liquid/d1.3-ultra` | `liquid/d1.3-ultra-20261130` | <https://www.liquid.ai/terms-conditions> |
| `liquid/d1-ultra` | `liquid/d1-ultra-20261015` | <https://www.liquid.ai/terms-conditions> |
| `baseten/mammoth-1` | `baseten/mammoth-1-20261021` | <https://www.baseten.co/terms-and-conditions> |
| `cloudflare/clef` | `cloudflare/clef` | <https://www.cloudflare.com/service-specific-terms-developer-platform/#developer-platform-terms> |
| `cloudflare/clef-2` | `cloudflare/clef-2-20261211` | <https://www.cloudflare.com/service-specific-terms-developer-platform/#developer-platform-terms> |
| `typesafe/jev-1.14` | `typesafe/jev-1.14-20261014` | <https://typesafe.ai/legal/terms> |
| `perplexity/pplx-decider-v1.3:free` | `perplexity/pplx-decider-v1.3-20261112` | <https://www.perplexity.ai/hub/legal/perplexity-api-terms-of-service> |
| `openai/gpt-6-luna-decisions` | `openai/gpt-6-luna-decisions-20261006` | <https://openai.com/policies/row-terms-of-use/> |
| `microsoft/microsoft-decision-1.1` | `microsoft/microsoft-decision-1.1-20261117` | <https://learn.microsoft.com/en-us/legal/ai-code-of-conduct> |
| `google/gemini-decision-1` | `google/gemini-decision-1-20261111` | <https://cloud.google.com/terms/service-terms> |
| `google/gemini-decision-2` (late entry) | `google/gemini-decision-2-20261215` | <https://cloud.google.com/terms/service-terms> |

- **Pokémon Showdown replay viewer**
  - **How it loads.** Every `replay.html` loads `https://play.pokemonshowdown.com/js/replay-embed.js` when opened. That script then loads Showdown's viewer code (MIT), styles, data, sprites and sounds from play.pokemonshowdown.com, which therefore sees the viewer's IP address.
  - **What PokeJev hosts.** None of these files.
  - **Sprites and sounds.** They come from or depict the Pokémon games, whose rights belong to Nintendo, Creatures Inc. and GAME FREAK inc.; some sprites are fan-made. PokeJev's licences do not cover them.

## Data provenance

- **Battle logs.** `spectator.log`, `inputlog.txt` and the logs embedded in `replay.html` and in the replay files were produced by Pokémon Showdown (MIT) at the commit above. They contain Pokémon, move, ability and item names, plus a few rule and hint messages written by Showdown's authors.
- **Prompts and legal-action menus.** These are generated by PokeJev from the simulator's requests and poke-env's battle state.
- **Raw asset.** `pokejev-season-1-raw.tar.zst` holds the harness's run folders as written, including the models' raw API answers; each late entry's raw asset (`pokejev-season-1-<entry>-raw.tar.zst`) does the same for its games. Those answers are published for verification only: no licence is granted for them beyond the rights the author holds, and each provider's terms apply.

## Trademarks

Pokémon and Pokémon character names are trademarks of Nintendo, Creatures Inc. and GAME FREAK inc. PokeJev is an independent project. It is not affiliated with or endorsed by Nintendo, The Pokémon Company, Creatures, GAME FREAK, Smogon or Pokémon Showdown, OpenRouter, TypeSafe AI, or any model provider. Names are used only to identify the game data and the systems evaluated. The MIT and CC BY 4.0 licences grant no trademark rights.
