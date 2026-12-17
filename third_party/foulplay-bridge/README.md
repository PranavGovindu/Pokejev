# foulplay-bridge (GPL-3.0-only)

A small program that runs [Foul Play](https://github.com/pmariglia/foul-play)'s own battle loop on one
player's Showdown protocol stream, read from stdin, and writes its choices to stdout. It imports Foul Play
from `vendor/foul-play` (fetched by `scripts/setup_foulplay.sh`, never committed), and its
`make_find_best_move()` is adapted from `find_best_move()` in Foul Play's `fp/search/main.py`
(Copyright (C) pmariglia and Foul Play contributors), so this directory is licensed GPL-3.0-only (see
`LICENSE`). The rest of PokeJev is not linked against it: `pokejev/foulplay.py` only starts this program as
a subprocess and exchanges JSON lines with it.

What it changes in Foul Play's behaviour:
- **Search budget.** Each sampled opponent state gets a fixed number of MCTS iterations
  (`--iterations`, default 50,000) instead of a wall-clock slice, and runs single-threaded in-process,
  so strength does not depend on CPU load from parallel games.
- **Transport.** A pipe stands in for the websocket client. The simulator omits the `rqid` the server adds
  to requests, so the bridge numbers them, and it splits `|player|` lines into their own messages as the
  server does.

Everything else, including set inference from Foul Play's random-battle data and move selection, is
Foul Play's own code at the pinned commit.
