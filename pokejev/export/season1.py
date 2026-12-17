"""Season 1 metadata that the logs do not carry: who each player is, how the season was run, and the
phases of the harness. Every number published about the season is computed from the logs by the
exporter; this module holds names, roles, sources and the documented run order only."""
from __future__ import annotations

SEASON = "season-1"
NAME = "Season 1"
FORMAT = "gen9randombattle"
RAW_DIR_NAME = "tournament-ourbot"
EXHIBITION_DIR_NAME = "ourbot-llm"
EXHIBITION = "ourbot-vs-llms"

SIMULATOR = {"repo": "smogon/pokemon-showdown", "commit": "24c80eefdadc02bbcac1d3a3e69c9f89dad244f7", "node": ">=22.18"}
FOUL_PLAY = {"repo": "pmariglia/foul-play", "commit": "8f541f80f91f960603673796559f796b10ccf0fb",
             "poke_engine": "0.0.48", "iterations_per_state": 50000, "threads": 1}
SEED_DERIVATION = 'sodium,{sha256("pokebench-{battle|team-a|team-b}-{pair}")[:32]}'
REPO = "PranavGovindu/Pokejev"
REPO_URL = "https://github.com/PranavGovindu/Pokejev"

ORGS = {"google": "Google", "baseten": "Baseten", "openai": "OpenAI", "liquid": "Liquid AI",
        "microsoft": "Microsoft", "typesafe": "TypeSafe AI", "perplexity": "Perplexity", "cloudflare": "Cloudflare",
        "anthropic": "Anthropic", "moonshotai": "Moonshot AI", "x-ai": "xAI"}

# legacy harness name -> (display name, role, kind)
PLAYERS = {
    "FoulPlay": ("Foul Play", "reference", "search"),
    "OurBot": ("OurBot", "house", "script"),
    "SimpleHeuristics": ("SimpleHeuristics", "reference", "script"),
    "Random": ("Random", "reference", "random"),
    "gemini-decision-1": ("Gemini Decision 1", "entrant", "decision-model"),
    "mammoth-1": ("Mammoth 1", "entrant", "decision-model"),
    "gpt-6-luna-decisions": ("GPT-6 Luna Decisions", "entrant", "decision-model"),
    "d1-ultra": ("d1-ultra", "entrant", "decision-model"),
    "microsoft-decision-1.1": ("Microsoft Decision 1.1", "entrant", "decision-model"),
    "jev-1.14": ("Jev 1.14", "entrant", "decision-model"),
    "pplx-decider-v1.3:free": ("Perplexity Decider v1.3", "entrant", "decision-model"),
    "d1.3-ultra": ("d1.3-ultra", "entrant", "decision-model"),
    "clef-2": ("Clef 2", "entrant", "decision-model"),
    "clef": ("Clef", "entrant", "decision-model"),
    "claude-opus-5.5@medium": ("Claude Opus 5.5 (medium effort)", "exhibition", "llm"),
    "kimi-k3.1-pro@medium": ("Kimi K3.1 Pro (medium effort)", "exhibition", "llm"),
    "gpt-6.3-astra@medium": ("GPT-6.3 Astra (medium effort)", "exhibition", "llm"),
    "grok-4.7@medium": ("Grok 4.7 (medium effort)", "exhibition", "llm"),
}

BOTS = {
    "FoulPlay": {"org": "Foul Play (pmariglia)", "source_path": "third_party/foulplay-bridge/bridge.py",
                 "source_url": "https://github.com/pmariglia/foul-play/tree/8f541f80f91f960603673796559f796b10ccf0fb",
                 "license": "GPL-3.0", "lines_of": None,
                 "budget": "50,000 MCTS iterations per sampled opponent state, single-threaded (poke-engine 0.0.48)",
                 "tuning_note": "Stock Foul Play at the pinned commit; the bridge fixes its search budget in iterations, not wall-clock time."},
    "OurBot": {"org": "PokeJev", "source_path": "pokejev/ourbot.py", "source_url": None, "license": "MIT",
               "lines_of": "pokejev/ourbot.py", "budget": "No search: one deterministic damage estimate per legal action",
               "tuning_note": "Developed only on dev seeds 5001-5300 against SimpleHeuristics, Random, Foul Play and frozen copies of itself; no tournament seed was used."},
    "SimpleHeuristics": {"org": "poke-env", "source_path": "pokejev/agents.py", "source_url": "https://github.com/hsahovic/poke-env",
                         "license": "MIT", "lines_of": None, "budget": "No search",
                         "tuning_note": "poke-env 0.17's SimpleHeuristicsPlayer, subclassed only so it can read its Tera type from the request."},
    "Random": {"org": "poke-env", "source_path": "pokejev/agents.py", "source_url": "https://github.com/hsahovic/poke-env",
               "license": "MIT", "lines_of": None, "budget": "No search", "tuning_note": "poke-env 0.17's RandomPlayer."},
}

# Harness phases, from the documented run order and the summaries that record a commit.
# Commit ids refer to the development history that preceded the public repository (see PROVENANCE.md).
PHASES = [
    {"id": "round-robin", "name": "Round robin of the first 11 players", "games_played": 1100, "net_games": 1100,
     "harness": "e70a928..89704f5", "recorded": False, "prompt_version": "s1.0",
     "notes": "The 2 games that aborted on the Revival Blessing menu were replayed after 3b7a6c8."},
    {"id": "gemini-added", "name": "Gemini Decision 1 added", "games_played": 220, "net_games": 220,
     "harness": "7ef91b5..d7a0428", "recorded": False, "prompt_version": "s1.0", "notes": None},
    {"id": "foul-play-added", "name": "Foul Play added", "games_played": 240, "net_games": 240,
     "harness": "4f81b6d..8ecee19", "recorded": False, "prompt_version": "s1.0", "notes": None},
    {"id": "review-replays", "name": "Replays after the independent review", "games_played": 255, "net_games": 0,
     "harness": "9385630", "recorded": True, "prompt_version": "s1.1",
     "notes": "All 240 SimpleHeuristics games (Tera fix), the remaining Revival Blessing games and the one game "
              "decided by a random fallback were replayed; each replaced its earlier copy."},
    {"id": "ourbot-added", "name": "OurBot added", "games_played": 260, "net_games": 260,
     "harness": "04b4ef2", "recorded": True, "prompt_version": "s1.1", "notes": None},
    {"id": "exhibition", "name": "Exhibition: OurBot against four chat LLMs", "games_played": 20, "net_games": 0,
     "harness": "04b4ef2..cc5a13d", "recorded": True, "prompt_version": "s1.1",
     "notes": "Unrated and outside the 1,820 season games; published under exhibitions/ourbot-vs-llms/. Twelve "
              "summaries record 04b4ef2-dirty (see provenance.json)."},
]
PHASE_BY_COMMIT = {"9385630": "review-replays", "04b4ef2": "ourbot-added"}
EXHIBITION_COMMITS = {"04b4ef2", "cc5a13d"}
DIRTY = {"04b4ef2-dirty": ("04b4ef2..cc5a13d",
                           "summary.json records 04b4ef2-dirty: the harness ran from 04b4ef2 with uncommitted changes. "
                           "The next commit, cc5a13d, made one minute after these games began, changes only README.md, "
                           "the tournament scheduler (pokebench/tournament.py) and a test.")}

# The development history that preceded the public repository (git log of the private repo, oldest first):
# full commit id, commit time (UTC) and subject. PROVENANCE.md lists it so the commit ids in the data resolve.
DEV_HISTORY = [
    ("bd79e5e08ed42596045d9f977c1af64e63a82856", "2026-12-11T08:40:21Z", "Add project scaffolding and pinned simulator setup script"),
    ("d1bf78db8bf20becb8f3e8d3d61543d499f237a7", "2026-12-11T08:40:21Z", "Add Node runner that drives the Showdown BattleStream over JSON lines"),
    ("d4899bec5e1abcd81ff4141308ccef4a316e925c", "2026-12-11T08:40:21Z", "Render per-player battle state and enumerate legal actions"),
    ("5c397513d83a20e983955bc6be66ddc2f9e3a601", "2026-12-11T08:40:21Z", "Add agents: OpenRouter chat LLMs, Decisions API models, poke-env bots"),
    ("38ebd8eafbdc63990c1a72f5347c13e71c4dc3ab", "2026-12-11T08:40:21Z", "Add seeded game loop with decision logs, replays and a CLI"),
    ("673259172b9607285561e5923b2a915ac492067a", "2026-12-11T08:40:21Z", "Add tests for legal actions, output parsing and seeds"),
    ("997a3ffedf79f04bfdf5d3c3a41f220b6c24badf", "2026-12-11T08:42:01Z", "Add summarize command for per-agent totals across runs"),
    ("ebc60461f853676ef7bc011f6a07c0c55e694e9f", "2026-12-11T08:42:01Z", "Add README with setup, run commands and output layout"),
    ("072bb914c95be029d1f40088fdc1ac9b22ba2ea8", "2026-12-11T09:01:03Z", "Skip the model when only one action is legal"),
    ("7500df041952648b7c30c95e1e59b303db0d1c54", "2026-12-11T09:01:31Z", "Add sample run: d1.3-ultra vs SimpleHeuristics, seed 101"),
    ("928ffb7cff626c0486293520c2c618a454a66e6c", "2026-12-11T09:01:36Z", "Exclude the committed sample from summarize totals"),
    ("b8c077b998641faa7d3e20535b459919328f1ade", "2026-12-11T09:02:34Z", "Find a Node >= 22 from nvm when the PATH node is too old"),
    ("bd32dadc791c809c8280d2bb829da38291748acd", "2026-12-11T09:13:28Z", "Back off on OpenRouter 429s, honoring Retry-After"),
    ("44afaf315e059b4f942a7b77e44735b71dfbe55f", "2026-12-11T09:14:28Z", "Add batch command that plays seed-swapped pairs in parallel"),
    ("38626b484b2a57bb8b3eddbe5ba27aaf1c14f05c", "2026-12-11T09:14:33Z", "Fix stray backslashes in the README batch section"),
    ("f75130760ee76687238554f8523ed398534e9bad", "2026-12-12T07:43:45Z", "Abort a game when every API call for a decision fails"),
    ("e70a9280ea6140f086a4ff48ed981e1e147fc9f6", "2026-12-12T07:43:45Z", "Add resumable round-robin tournament and Bradley-Terry ratings"),
    ("35d8f0420566bf6b217071cb0a0b8650e625704f", "2026-12-12T07:44:58Z", "Document the tournament and ratings commands"),
    ("89704f58df8f6977bbd6e938f427ea68b6823732", "2026-12-12T07:44:58Z", "Flush tournament progress lines so redirected logs stay current"),
    ("3b7a6c84a3073a2eb0f7a8179b7c4666b339f2e9", "2026-12-12T08:03:56Z", "Offer fainted Pokemon as targets after Revival Blessing"),
    ("4af0a54943bdbafbcf224010289896fd98a50d4d", "2026-12-12T08:03:56Z", "Log the failing decision when a game is aborted"),
    ("5004cbee4c6819d7c1c5ff55e53fcf3b52b29100", "2026-12-12T08:05:03Z", "Count sim-rejected choices in the ratings invalid-output rate"),
    ("7ef91b565e1782d24a8e6da1bc8614a110f4f511", "2026-12-12T08:16:14Z", "Let a tournament grow by appended players and stop on repeated failures"),
    ("d7a042875f505ca21777c6ba7bcee6663a5f2472", "2026-12-12T08:21:08Z", "Clear stale highlight replays when the report is rebuilt"),
    ("4e593d0551bb6bd8c2a1ba79363c627ebdd13d91", "2026-12-12T08:45:22Z", "Ignore choices and end requests after the battle stream closes"),
    ("984c1129bc834ac492d089e716ffd4e9a64b13a7", "2026-12-12T08:45:22Z", "Add Foul Play setup script and GPL-3.0 stdin/stdout bridge"),
    ("4f81b6d044037ebcef1c2df4b8311ff12e45f717", "2026-12-12T08:45:22Z", "Add foulplay agent that drives the bridge as a subprocess"),
    ("8ecee19d809d7f6bb12e83973d3492ac6bd935d1", "2026-12-12T08:45:22Z", "Document the Foul Play anchor"),
    ("c90e86df8dc33003bd8f19b0c6cadaa7d7a85862", "2026-12-12T08:54:32Z", "Read the level from the details field, not a species starting with L"),
    ("2755dbd55cbac2928f05dbe833d14ee2a870acde", "2026-12-12T08:54:32Z", "Let SimpleHeuristics Terastallize; bots revive deterministically"),
    ("37494a39f588adf6a937ac7c5ef47aabbaf38835", "2026-12-12T08:54:32Z", "Abort a game when the sim rejects a choice; write summaries atomically"),
    ("d1e1784a6049245290c09654f7d5caab1dbeba1a", "2026-12-12T08:54:32Z", "Bootstrap ratings by whole seed and report ties with the leader"),
    ("9385630f15936cde436de3986d042635a5f3afb1", "2026-12-12T08:54:33Z", "Update README for seed bootstrap, Tera-capable heuristic bot"),
    ("8067b603b526f2109cc4ca8c8c1d10da71491680", "2026-12-12T09:01:59Z", "Name the statistical tie for second when the leader is clear"),
    ("a96f7c4cc50627e978b8e70f7c2b74e3586d0f78", "2026-12-12T09:10:32Z", "Per-game watchdog, kill sim on fatal errors; anchor styling covers search bots; field CI column uses field-relative interval"),
    ("7559f766a0744796b79d1a02f687602a7fa951a5", "2026-12-12T09:13:37Z", "Leaderboard wording covers the search anchor"),
    ("6a669b34bb8aa609fcfcc39e974667253e215fdd", "2026-12-12T10:42:25Z", "OurBot: scripted damage-estimate player (WIP)"),
    ("04b4ef20eb7e2e0fa69c20c2ffcc3dbed6525b0b", "2026-12-12T11:24:47Z", "OurBot: v1 rules plus attacker ability modifiers; damage-estimate test"),
    ("cc5a13d4b38e00958e7d228eb8d03ed101c1a592", "2026-12-12T11:36:46Z", "Tournament runs can be extended with more pairs; README documents ourbot"),
]

# The season's ranked highlights (awards.json "highlights"): the ten replay moments picked by the first Season 1
# analysis, with the captions rewritten as plain statements. tests/test_export_highlights.py checks every figure
# in them against the logs.
HIGHLIGHTS = [
    {"rank": 1, "title": "Clef beats Foul Play: the Truant dance and a 70% Focus Blast",
     "game": "clef-vs-foul-play-1010a", "focus_turns": [22, 34, 41, 42],
     "why": "The season's biggest upset, 676 rating points: Clef, the lowest-rated decision model, beats Foul Play, "
            "which went 249-11. From T24 to T39 Foul Play makes 14 voluntary switches around Clef's Slaking, which "
            "can only attack every other turn, and on T42 Hypno's 70%-accurate Focus Blast KOs Passimian to win."},
    {"rank": 2, "title": "GPT-6.3 Astra 6-0s OurBot, explaining every move",
     "game": "gpt-6-3-astra-medium-vs-ourbot-1002b", "focus_turns": [4, 8, 12, 18],
     "why": "Exhibition game. GPT-6.3 Astra beats OurBot 6-0 in 18 turns and gives a one-line reason with each of "
            "its 18 choices; on T8 it brings in Grimmsnarl because it \"is immune to the locked Outrage\"."},
    {"rank": 3, "title": "Calm Mind x32 vs Toxic Spikes x12",
     "game": "d1-ultra-vs-ourbot-1003a", "focus_turns": [18, 24, 42, 49, 50],
     "why": "d1-ultra's Alcremie uses Calm Mind on 32 straight turns, T18 to T49, 26 of them already at +6, until "
            "it runs out of PP. OurBot's Vespiquen uses Toxic Spikes 12 times and the last 10 fail. OurBot wins on "
            "T62."},
    {"rank": 4, "title": "Alcremie, 2 Pokémon to 6, sweeps Gemini",
     "game": "clef-vs-gemini-decision-1-1003a", "focus_turns": [27, 42, 43, 44, 45, 46],
     "why": "The season's biggest comeback by team HP: at the start of T27 Clef trails by 62 points and 2 Pokémon "
            "to 6. Its Alcremie, boosted by Calm Mind, KOs all six of Gemini Decision 1's Pokémon: Calyrex on T27, "
            "then five in a row from T42 to T46. Clef has the lowest rating of the ten decision models and Gemini "
            "Decision 1 the highest."},
    {"rank": 5, "title": "Random's Iron Bundle wins on 1% HP",
     "game": "clef-vs-random-1004a", "focus_turns": [14, 19, 24, 26],
     "why": "Random picks uniformly among its legal options. At the start of T14 it trails Clef 2 Pokémon to 6; "
            "then its Iron Bundle KOs all six of Clef's Pokémon from T19 to T26 and wins on 1% HP."},
    {"rank": 6, "title": "Both teams wiped: the Life Orb photo finish",
     "game": "gpt-6-luna-decisions-vs-ourbot-1007a", "focus_turns": [24, 25],
     "why": "On T25 GPT-6 Luna Decisions' Deoxys KOs OurBot's last Pokémon with Dark Pulse, then faints to its own "
            "Life Orb recoil. The winner ends with no Pokémon standing, as in 4 other games this season."},
    {"rank": 7, "title": "Opus survives on 1%",
     "game": "claude-opus-5-5-medium-vs-ourbot-1001b", "focus_turns": [19, 20, 21],
     "why": "Exhibition game. The team-HP lead changes hands 8 times. Entei's Stone Edge misses on T19; then "
            "Regirock's Body Press KOs Kyogre on T20 and, after Lokix's U-turn leaves it on 1%, KOs Lokix on T21. "
            "Claude Opus 5.5 wins with less HP left than any other winner of the 20 exhibition games."},
    {"rank": 8, "title": "Morpeko, 1 vs 5",
     "game": "mammoth-1-vs-jev-1-14-1002a", "focus_turns": [15, 18, 19, 20, 21],
     "why": "Mammoth 1 is down to Morpeko against five Pokémon. Aura Wheel raises Morpeko's Speed six turns "
            "running, and it KOs all five from T15 to T21."},
    {"rank": 9, "title": "91% sure, 0% effective",
     "game": "mammoth-1-vs-gpt-6-luna-decisions-1008a", "focus_turns": [20],
     "why": "On T20 GPT-6 Luna Decisions plays Moongeist Beam into Regigigas at p = 0.91, although its prompt "
            "listed the move as x0 against it. No move the prompt showed as x0 was chosen with a higher "
            "probability all season."},
    {"rank": 10, "title": "OurBot's Alcremie answers Opus's turn-1 read",
     "game": "ourbot-vs-claude-opus-5-5-medium-1003a", "focus_turns": [1, 12, 15, 17, 18, 19],
     "why": "Exhibition game. Claude Opus 5.5 wins turn 1: its Gouging Fire terastallizes to Fairy (\"Tera Fairy "
            "makes us immune\"), Dragapult's Dragon Darts do nothing, and Outrage KOs Dragapult on T2. OurBot wins "
            "the game: Alcremie uses Calm Mind on T12 and T13, then KOs four Pokémon from T15 to T19, and OurBot "
            "finishes with five left."},
]
