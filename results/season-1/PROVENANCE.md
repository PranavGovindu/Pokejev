# How Season 1 was produced

Season 1 was played on one day with the PokeJev harness, then named pokebench, on Pokémon Showdown at
`24c80eefdadc02bbcac1d3a3e69c9f89dad244f7`. The tournament grew in phases: each phase resumed the same run folder with
more players, and a game already played was kept unless a fix required replaying it. This file is written by
`pokejev export` from `provenance.json`, which holds the same facts per game.

## Phases

| Phase | Games played | Net change | Games in the season | Harness | Commit recorded | Prompt version |
|---|---:|---:|---:|---|---|---|
| Round robin of the first 11 players | 1,100 | +1,100 | 886 | `e70a928..89704f5` | no | s1.0 |
| Gemini Decision 1 added | 220 | +220 | 200 | `7ef91b5..d7a0428` | no | s1.0 |
| Foul Play added | 240 | +240 | 219 | `4f81b6d..8ecee19` | no | s1.0 |
| Replays after the independent review | 255 | 0 | 255 | `9385630` | yes | s1.1 |
| OurBot added | 260 | +260 | 260 | `04b4ef2` | yes | s1.1 |
| Exhibition: OurBot against four chat LLMs | 20 | 0 | 20 | `04b4ef2..cc5a13d` | yes | s1.1 |

- **Round robin of the first 11 players.** The 2 games that aborted on the Revival Blessing menu were replayed after 3b7a6c8.
- **Replays after the independent review.** All 240 SimpleHeuristics games (Tera fix), the remaining Revival Blessing games and the one game decided by a random fallback were replayed; each replaced its earlier copy.
- **Exhibition: OurBot against four chat LLMs.** Unrated and outside the 1,820 season games; published under exhibitions/ourbot-vs-llms/. Twelve summaries record 04b4ef2-dirty (see provenance.json).

## Harness commits

515 summaries record the harness commit (260 at `04b4ef2`, 255 at `9385630`). Recording began at `9385630`, so the
1,305 summaries written earlier carry none. For each of them `provenance.json` gives the phase, the commit
range it ran on, and the evidence: the phase follows from who played whom, because each phase added players.
Commit timestamps were batched, so time alone does not order the phases.

## Prompt versions

The prompt renderer changed once during the season, at `c90e86d`, which fixed how levels print. Games from the
first three phases used the old renderer (`s1.0`), the later ones the new one (`s1.1`). The prompt text agrees
wherever it can tell: 528 of the `s1.0` games include a Pokémon whose name starts with L
and all of them print it twice instead of its level, while all 200 such `s1.1` games
print the level. No game disagrees.

## The exhibition

20 unrated games of OurBot against four chat LLMs, published under `exhibitions/ourbot-vs-llms/`, were
played in three sessions: 4 at `04b4ef2`, 12 at `04b4ef2..cc5a13d`, 4 at `cc5a13d`. `provenance.json`
explains the summaries that record `04b4ef2-dirty`.

## Raw logs

The raw asset holds the run folders as the harness wrote them, with one change: home-directory paths in the
Python tracebacks of `errors.jsonl` are replaced by `~`. `errors.jsonl` lists the aborted attempts of games that
were replayed on resume; aborted attempts are not in the season and their API cost is not in its total.

## Development history

The commit ids above refer to the development history that preceded this repository, which starts from a single
squashed commit. Its 39 commits are listed here, oldest first.

| Commit | Full id | Committed (UTC) | Subject |
|---|---|---|---|
| `bd79e5e` | `bd79e5e08ed42596045d9f977c1af64e63a82856` | 2026-12-11T08:40:21Z | Add project scaffolding and pinned simulator setup script |
| `d1bf78d` | `d1bf78db8bf20becb8f3e8d3d61543d499f237a7` | 2026-12-11T08:40:21Z | Add Node runner that drives the Showdown BattleStream over JSON lines |
| `d4899be` | `d4899bec5e1abcd81ff4141308ccef4a316e925c` | 2026-12-11T08:40:21Z | Render per-player battle state and enumerate legal actions |
| `5c39751` | `5c397513d83a20e983955bc6be66ddc2f9e3a601` | 2026-12-11T08:40:21Z | Add agents: OpenRouter chat LLMs, Decisions API models, poke-env bots |
| `38ebd8e` | `38ebd8eafbdc63990c1a72f5347c13e71c4dc3ab` | 2026-12-11T08:40:21Z | Add seeded game loop with decision logs, replays and a CLI |
| `6732591` | `673259172b9607285561e5923b2a915ac492067a` | 2026-12-11T08:40:21Z | Add tests for legal actions, output parsing and seeds |
| `997a3ff` | `997a3ffedf79f04bfdf5d3c3a41f220b6c24badf` | 2026-12-11T08:42:01Z | Add summarize command for per-agent totals across runs |
| `ebc6046` | `ebc60461f853676ef7bc011f6a07c0c55e694e9f` | 2026-12-11T08:42:01Z | Add README with setup, run commands and output layout |
| `072bb91` | `072bb914c95be029d1f40088fdc1ac9b22ba2ea8` | 2026-12-11T09:01:03Z | Skip the model when only one action is legal |
| `7500df0` | `7500df041952648b7c30c95e1e59b303db0d1c54` | 2026-12-11T09:01:31Z | Add sample run: d1.3-ultra vs SimpleHeuristics, seed 101 |
| `928ffb7` | `928ffb7cff626c0486293520c2c618a454a66e6c` | 2026-12-11T09:01:36Z | Exclude the committed sample from summarize totals |
| `b8c077b` | `b8c077b998641faa7d3e20535b459919328f1ade` | 2026-12-11T09:02:34Z | Find a Node >= 22 from nvm when the PATH node is too old |
| `bd32dad` | `bd32dadc791c809c8280d2bb829da38291748acd` | 2026-12-11T09:13:28Z | Back off on OpenRouter 429s, honoring Retry-After |
| `44afaf3` | `44afaf315e059b4f942a7b77e44735b71dfbe55f` | 2026-12-11T09:14:28Z | Add batch command that plays seed-swapped pairs in parallel |
| `38626b4` | `38626b484b2a57bb8b3eddbe5ba27aaf1c14f05c` | 2026-12-11T09:14:33Z | Fix stray backslashes in the README batch section |
| `f751307` | `f75130760ee76687238554f8523ed398534e9bad` | 2026-12-12T07:43:45Z | Abort a game when every API call for a decision fails |
| `e70a928` | `e70a9280ea6140f086a4ff48ed981e1e147fc9f6` | 2026-12-12T07:43:45Z | Add resumable round-robin tournament and Bradley-Terry ratings |
| `35d8f04` | `35d8f0420566bf6b217071cb0a0b8650e625704f` | 2026-12-12T07:44:58Z | Document the tournament and ratings commands |
| `89704f5` | `89704f58df8f6977bbd6e938f427ea68b6823732` | 2026-12-12T07:44:58Z | Flush tournament progress lines so redirected logs stay current |
| `3b7a6c8` | `3b7a6c84a3073a2eb0f7a8179b7c4666b339f2e9` | 2026-12-12T08:03:56Z | Offer fainted Pokemon as targets after Revival Blessing |
| `4af0a54` | `4af0a54943bdbafbcf224010289896fd98a50d4d` | 2026-12-12T08:03:56Z | Log the failing decision when a game is aborted |
| `5004cbe` | `5004cbee4c6819d7c1c5ff55e53fcf3b52b29100` | 2026-12-12T08:05:03Z | Count sim-rejected choices in the ratings invalid-output rate |
| `7ef91b5` | `7ef91b565e1782d24a8e6da1bc8614a110f4f511` | 2026-12-12T08:16:14Z | Let a tournament grow by appended players and stop on repeated failures |
| `d7a0428` | `d7a042875f505ca21777c6ba7bcee6663a5f2472` | 2026-12-12T08:21:08Z | Clear stale highlight replays when the report is rebuilt |
| `4e593d0` | `4e593d0551bb6bd8c2a1ba79363c627ebdd13d91` | 2026-12-12T08:45:22Z | Ignore choices and end requests after the battle stream closes |
| `984c112` | `984c1129bc834ac492d089e716ffd4e9a64b13a7` | 2026-12-12T08:45:22Z | Add Foul Play setup script and GPL-3.0 stdin/stdout bridge |
| `4f81b6d` | `4f81b6d044037ebcef1c2df4b8311ff12e45f717` | 2026-12-12T08:45:22Z | Add foulplay agent that drives the bridge as a subprocess |
| `8ecee19` | `8ecee19d809d7f6bb12e83973d3492ac6bd935d1` | 2026-12-12T08:45:22Z | Document the Foul Play anchor |
| `c90e86d` | `c90e86df8dc33003bd8f19b0c6cadaa7d7a85862` | 2026-12-12T08:54:32Z | Read the level from the details field, not a species starting with L |
| `2755dbd` | `2755dbd55cbac2928f05dbe833d14ee2a870acde` | 2026-12-12T08:54:32Z | Let SimpleHeuristics Terastallize; bots revive deterministically |
| `37494a3` | `37494a39f588adf6a937ac7c5ef47aabbaf38835` | 2026-12-12T08:54:32Z | Abort a game when the sim rejects a choice; write summaries atomically |
| `d1e1784` | `d1e1784a6049245290c09654f7d5caab1dbeba1a` | 2026-12-12T08:54:32Z | Bootstrap ratings by whole seed and report ties with the leader |
| `9385630` | `9385630f15936cde436de3986d042635a5f3afb1` | 2026-12-12T08:54:33Z | Update README for seed bootstrap, Tera-capable heuristic bot |
| `8067b60` | `8067b603b526f2109cc4ca8c8c1d10da71491680` | 2026-12-12T09:01:59Z | Name the statistical tie for second when the leader is clear |
| `a96f7c4` | `a96f7c4cc50627e978b8e70f7c2b74e3586d0f78` | 2026-12-12T09:10:32Z | Per-game watchdog, kill sim on fatal errors; anchor styling covers search bots; field CI column uses field-relative interval |
| `7559f76` | `7559f766a0744796b79d1a02f687602a7fa951a5` | 2026-12-12T09:13:37Z | Leaderboard wording covers the search anchor |
| `6a669b3` | `6a669b34bb8aa609fcfcc39e974667253e215fdd` | 2026-12-12T10:42:25Z | OurBot: scripted damage-estimate player (WIP) |
| `04b4ef2` | `04b4ef20eb7e2e0fa69c20c2ffcc3dbed6525b0b` | 2026-12-12T11:24:47Z | OurBot: v1 rules plus attacker ability modifiers; damage-estimate test |
| `cc5a13d` | `cc5a13d4b38e00958e7d228eb8d03ed101c1a592` | 2026-12-12T11:36:46Z | Tournament runs can be extended with more pairs; README documents ourbot |
