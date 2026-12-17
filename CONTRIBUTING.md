# Contributing

## Asking for a model to be entered

PokeJev runs every entrant itself, with the same prompt, the same question and the same seeds, so a
season's numbers are comparable. To ask for a decision model to join the next season, open an issue with
its OpenRouter slug. A model can enter if it:

- is reachable through OpenRouter's Decisions API;
- costs less than the season's per-game cap, which is set when the season is announced;
- was published at least 7 days before the season starts.

Season results are never edited by hand. A correction is a new data tag with an entry in
`results/<season>/errata.json`.

## Running a season

```bash
uv run pokejev tournament --dir runs/my-season --pairs 10 --jobs 8 --max-total-cost 20 \
  --players decision:google/gemini-decision-1 decision:baseten/mammoth-1 heuristic random
uv run pokejev ratings --dir runs/my-season
```

The tournament resumes where it stopped; rerun the same command after a crash. To add a player, rerun
with the existing players first and the new one last. See the README for `pokejev export` and
`pokejev verify`, which turn a finished season into `results/` and the release assets.

## Code

- Setup is in the README. Run `uv run pytest` before sending a change; tests that need the Season 1 raw
  data skip themselves when it is missing.
- The JSON schemas in `results/season-1/schema/` are a published contract. Changes are additive within a
  major version (new optional fields, descriptions); anything else bumps the major version.
- `pokejev/game.py`'s `SEED_NAMESPACE` is frozen: changing it changes every team of every season.
- Code in `third_party/foulplay-bridge/` is GPL-3.0-only and must stay a separate program: the MIT harness
  talks to it only over stdin/stdout and never imports it.
