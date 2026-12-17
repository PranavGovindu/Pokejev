"""Bradley-Terry ratings, head-to-head matrix and per-player stats for a tournament directory."""
from __future__ import annotations

import html
import json
import shutil
import statistics
from collections import defaultdict
from pathlib import Path

import numpy as np

ELO = 400 / np.log(10)
ANCHOR_KINDS = ("bot", "search")


def load_games(root: Path) -> list[dict]:
    """One record per finished game: who won, the matchup and seed (the pair key), turns, run dir."""
    games = []
    for f in sorted(root.glob("games/*/*/summary.json")):
        s = json.loads(f.read_text())
        p1, p2 = s["p1"]["agent"], s["p2"]["agent"]
        games.append({
            "p1": p1, "p2": p2, "winner": s["winner"], "turns": s["turns"], "seed": s["pair_seed"],
            "swapped": s["swapped"], "pair": (f.parent.parent.name, s["pair_seed"]), "dir": f.parent,
            "cost": {p1: s["p1"]["cost_usd"], p2: s["p2"]["cost_usd"]},
            "invalid": {p1: s["p1"]["invalid_outputs"], p2: s["p2"]["invalid_outputs"]},
        })
    return games


def fit_bt(players: list[str], games: list[dict], anchor: str | None, anchor_rating: float = 1000.0,
           prior_sd: float = 1000.0, iters: int = 50) -> dict[str, float]:
    """MAP Bradley-Terry by Newton's method. A weak Gaussian prior (sd in Elo) keeps ratings finite
    for a player that never wins or never loses. Ties count half to each side. Elo scale, anchored."""
    idx = {p: i for i, p in enumerate(players)}
    n = len(players)
    rows = []
    for g in games:
        i, j = idx[g["p1"]], idx[g["p2"]]
        if g["winner"] not in (g["p1"], g["p2"], None):
            raise ValueError(f"winner {g['winner']!r} is neither player in {g}")
        y = 1.0 if g["winner"] == g["p1"] else 0.0 if g["winner"] == g["p2"] else 0.5
        rows.append((i, j, y))
    if not rows:
        return {p: anchor_rating for p in players}
    I = np.array([r[0] for r in rows])
    J = np.array([r[1] for r in rows])
    Y = np.array([r[2] for r in rows])
    lam = (ELO / prior_sd) ** 2
    r = np.zeros(n)
    for _ in range(iters):
        p = 1 / (1 + np.exp(-(r[I] - r[J])))
        w = p * (1 - p)
        grad = -lam * r
        np.add.at(grad, I, Y - p)
        np.add.at(grad, J, p - Y)
        H = -lam * np.eye(n)
        np.add.at(H, (I, I), -w)
        np.add.at(H, (J, J), -w)
        np.add.at(H, (I, J), w)
        np.add.at(H, (J, I), w)
        step = np.linalg.solve(H, grad)
        r = r - step
        if np.max(np.abs(step)) < 1e-9:
            break
    elo = r * ELO
    shift = anchor_rating - (elo[idx[anchor]] if anchor in idx else elo.mean())
    return {p: float(elo[idx[p]] + shift) for p in players}


def bootstrap(players: list[str], games: list[dict], anchor: str | None, reps: int = 1000, seed: int = 0) -> dict:
    """Resample whole seeds with replacement. Every matchup shares the seed set, so games on one seed
    are correlated across matchups (same 2 teams, mostly deterministic models); the seed is the
    independent unit. Returns rating samples per player (reps x players)."""
    rng = np.random.default_rng(seed)
    by_seed: dict[int, list[dict]] = defaultdict(list)
    for g in games:
        by_seed[g["seed"]].append(g)
    seeds = sorted(by_seed)
    samples = np.zeros((reps, len(players)))
    for r in range(reps):
        sample = [g for k in rng.choice(seeds, len(seeds)) for g in by_seed[k]]
        fit = fit_bt(players, sample, anchor)
        samples[r] = [fit[p] for p in players]
    return {"players": players, "samples": samples, "seeds": len(seeds)}


def summarize_bootstrap(boot: dict, ratings: dict[str, float]) -> dict:
    """Anchored 95% CIs, field-relative CIs, P(rank 1), and pairwise gap CIs against the leader."""
    players, S = boot["players"], boot["samples"]
    field = S - S.mean(axis=1, keepdims=True)
    ci = {p: (float(np.percentile(S[:, i], 2.5)), float(np.percentile(S[:, i], 97.5))) for i, p in enumerate(players)}
    ci_field = {p: (float(np.percentile(field[:, i], 2.5)), float(np.percentile(field[:, i], 97.5)))
                for i, p in enumerate(players)}
    top = np.argmax(S, axis=1)
    p_first = {p: float(np.mean(top == i)) for i, p in enumerate(players)}
    order = sorted(players, key=lambda p: -ratings[p])

    def gaps(ref: str) -> dict:
        ri = players.index(ref)
        out = {}
        for i, p in enumerate(players):
            if p != ref and ratings[p] <= ratings[ref]:
                d = S[:, ri] - S[:, i]
                out[p] = (float(np.percentile(d, 2.5)), float(np.percentile(d, 97.5)))
        return out

    leader = order[0]
    gap = gaps(leader)
    tied = [p for p in order[1:] if gap[p][0] <= 0]
    runner_up = order[1] if len(order) > 1 else None
    tied_runner_up = []
    if runner_up and not tied:
        g2 = gaps(runner_up)
        tied_runner_up = [p for p in order[2:] if g2[p][0] <= 0]
    return {"ci": ci, "ci_field": ci_field, "p_first": p_first, "leader": leader, "gap_to_leader": gap,
            "tied_with_leader": tied, "runner_up": runner_up, "tied_with_runner_up": tied_runner_up,
            "seeds": boot["seeds"]}


def player_stats(games: list[dict]) -> dict[str, dict]:
    stats = defaultdict(lambda: {"games": 0, "wins": 0, "cost": 0.0, "lat": [], "decisions": 0, "invalid": 0,
                                 "fallbacks": 0, "free_choices": 0, "switches": 0, "kind": None})
    for g in games:
        for side in ("p1", "p2"):
            name = g[side]
            st = stats[name]
            st["games"] += 1
            st["wins"] += int(g["winner"] == name)
            st["cost"] += g["cost"][name]
            st["invalid"] += g.get("invalid", {}).get(name, 0)
        for line in (g["dir"] / "decisions.jsonl").open():
            d = json.loads(line)
            st = stats[d["player"]]
            st["kind"] = d["agent_kind"]
            st["decisions"] += 1
            st["fallbacks"] += int(d["fallback"])
            if d.get("forced"):
                continue
            if d["agent_kind"] != "bot":
                st["lat"].append(d["latency_s"])
            if not d["force_switch"] and any(a["choice"].startswith("switch") for a in d["actions"]):
                st["free_choices"] += 1
                st["switches"] += int(d["chosen"]["choice"].startswith("switch"))
    out = {}
    for name, st in stats.items():
        out[name] = {
            "kind": st["kind"], "games": st["games"], "wins": st["wins"],
            "win_rate": st["wins"] / st["games"] if st["games"] else 0.0,
            "cost_per_game": st["cost"] / st["games"] if st["games"] else 0.0,
            "median_latency_s": statistics.median(st["lat"]) if st["lat"] else 0.0,
            "decisions": st["decisions"],
            "invalid_rate": st["invalid"] / st["decisions"] if st["decisions"] else 0.0,
            "fallbacks": st["fallbacks"],
            "switch_rate": st["switches"] / st["free_choices"] if st["free_choices"] else 0.0,
        }
    return out


def matrix(players: list[str], games: list[dict]) -> dict[str, dict[str, list[int]]]:
    """m[a][b] = [wins of a over b, games between a and b]."""
    m = {a: {b: [0, 0] for b in players if b != a} for a in players}
    for g in games:
        a, b = g["p1"], g["p2"]
        m[a][b][1] += 1
        m[b][a][1] += 1
        if g["winner"] in (a, b):
            loser = b if g["winner"] == a else a
            m[g["winner"]][loser][0] += 1
    return m


def highlights(games: list[dict], ratings: dict[str, float], order: list[str]) -> dict[str, dict]:
    won = [g for g in games if g["winner"] in (g["p1"], g["p2"])]
    if not won:
        return {}

    def loser(g):
        return g["p2"] if g["winner"] == g["p1"] else g["p1"]

    upset = max(won, key=lambda g: (ratings[loser(g)] - ratings[g["winner"]], g["turns"]))
    longest = max(games, key=lambda g: g["turns"])
    top = [g for g in won if {g["p1"], g["p2"]} == set(order[:2])]
    out = {
        "biggest_upset": {"game": upset, "note": f"{upset['winner']} beat {loser(upset)}, rated "
                          f"{ratings[loser(upset)] - ratings[upset['winner']]:.0f} points higher"},
        "longest_game": {"game": longest, "note": f"{longest['turns']} turns"},
    }
    if top:
        g = max(top, key=lambda g: g["turns"])
        out["top_matchup"] = {"game": g, "note": f"{order[0]} vs {order[1]}, the top two; {g['winner']} won"}
    return out


def compute(root: Path, anchor_spec_name: str | None = "Random", reps: int = 1000) -> dict:
    games = load_games(root)
    manifest = json.loads((root / "manifest.json").read_text())
    players = [manifest["names"][p] for p in manifest["players"]]
    anchor = anchor_spec_name if anchor_spec_name in players else None
    ratings = fit_bt(players, games, anchor)
    unc = summarize_bootstrap(bootstrap(players, games, anchor, reps=reps), ratings)
    ci = unc["ci"]
    order = sorted(players, key=lambda p: -ratings[p])
    return {"players": players, "order": order, "anchor": anchor, "games": games, "ratings": ratings, "ci": ci,
            "unc": unc,
            "stats": player_stats(games), "matrix": matrix(players, games),
            "highlights": highlights(games, ratings, order), "manifest": manifest, "reps": reps}


def table(res: dict) -> str:
    lines = [f"{'#':>2} {'player':28} {'rating':>7} {'95% CI':>15} {'W-L':>9} {'$/game':>8} {'med lat':>8} "
             f"{'invalid':>8} {'switch':>7}"]
    for i, p in enumerate(res["order"], 1):
        st = res["stats"].get(p, {})
        lo, hi = res["ci"][p]
        lines.append(f"{i:>2} {p:28} {res['ratings'][p]:>7.0f} {f'{lo:.0f}-{hi:.0f}':>15} "
                     f"{st.get('wins', 0):>4}-{st.get('games', 0) - st.get('wins', 0):<4} "
                     f"{st.get('cost_per_game', 0):>8.4f} {st.get('median_latency_s', 0):>7.2f}s "
                     f"{st.get('invalid_rate', 0):>8.1%} {st.get('switch_rate', 0):>7.1%}")
    return "\n".join(lines)


def to_json(res: dict) -> dict:
    hl = {k: {"note": v["note"], "game": str(v["game"]["dir"])} for k, v in res["highlights"].items()}
    return {"anchor": res["anchor"], "games": len(res["games"]), "order": res["order"],
            "ratings": {p: round(res["ratings"][p], 1) for p in res["order"]},
            "ci95": {p: [round(x, 1) for x in res["ci"][p]] for p in res["order"]},
            "ci95_vs_field_mean": {p: [round(x, 1) for x in res["unc"]["ci_field"][p]] for p in res["order"]},
            "p_first": {p: round(res["unc"]["p_first"][p], 3) for p in res["order"]},
            "gap_to_leader_ci95": {p: [round(x, 1) for x in v] for p, v in res["unc"]["gap_to_leader"].items()},
            "tied_with_leader": res["unc"]["tied_with_leader"],
            "runner_up": res["unc"]["runner_up"], "tied_with_runner_up": res["unc"]["tied_with_runner_up"],
            "bootstrap": {"unit": "seed", "seeds": res["unc"]["seeds"], "reps": res["reps"]},
            "stats": res["stats"], "matrix": res["matrix"], "highlights": hl}


def chart(res: dict, path: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    order = res["order"][::-1]
    r = [res["ratings"][p] for p in order]
    lo = [res["ratings"][p] - res["ci"][p][0] for p in order]
    hi = [res["ci"][p][1] - res["ratings"][p] for p in order]
    colors = ["#9aa4b2" if res["stats"].get(p, {}).get("kind") in ANCHOR_KINDS else "#3b6fd8" for p in order]
    fig, ax = plt.subplots(figsize=(9, 0.5 * len(order) + 1.6), dpi=150)
    ax.barh(order, r, xerr=[lo, hi], color=colors, error_kw={"ecolor": "#333", "capsize": 3, "lw": 1})
    for y, v in enumerate(r):
        ax.text(v + hi[y] + 15, y, f"{v:.0f}", va="center", fontsize=9)
    ax.set_xlim(min(res["ci"][p][0] for p in order) - 100, max(res["ci"][p][1] for p in order) + 150)
    ax.axvline(1000, color="#999", lw=0.8, ls="--")
    n = len(res["games"])
    ax.set_title(f"PokeJev gen9randombattle round robin: Bradley-Terry ratings ({n} games)\n"
                 "95% bootstrap CI resampling whole seeds; RandomPlayer = 1000; grey = anchor bots",
                 fontsize=10)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def page(res: dict, out: Path, chart_png: Path | None) -> Path:
    """Self-contained leaderboard HTML; highlight replays are copied next to it under replays/."""
    import base64

    rep_dir = out / "replays"
    shutil.rmtree(rep_dir, ignore_errors=True)
    rep_dir.mkdir(parents=True)
    order, st, m = res["order"], res["stats"], res["matrix"]
    e = html.escape
    rows = []
    for i, p in enumerate(order, 1):
        s = st.get(p, {})
        lo, hi = res["ci"][p]
        rows.append(
            f"<tr><td>{i}</td><td>{e(p)}{' <span class=muted>(anchor)</span>' if s.get('kind') in ANCHOR_KINDS else ''}</td>"
            f"<td class=num><strong>{res['ratings'][p]:.0f}</strong></td><td class=num>{lo:.0f} to {hi:.0f}</td>"
            f"<td class=num>{res['unc']['ci_field'][p][0]:+.0f} to {res['unc']['ci_field'][p][1]:+.0f}</td>"
            f"<td class=num>{res['unc']['p_first'][p]:.0%}</td>"
            f"<td class=num>{s.get('wins', 0)}-{s.get('games', 0) - s.get('wins', 0)}</td>"
            f"<td class=num>{s.get('win_rate', 0):.0%}</td>"
            f"<td class=num>${s.get('cost_per_game', 0):.4f}</td>"
            f"<td class=num>{s.get('median_latency_s', 0):.2f} s</td>"
            f"<td class=num>{s.get('invalid_rate', 0):.1%}</td><td class=num>{s.get('switch_rate', 0):.0%}</td></tr>")
    head = "".join(f"<th title='{e(b)}'>{i}</th>" for i, b in enumerate(order, 1))
    mrows = []
    for i, a in enumerate(order, 1):
        cells = []
        for b in order:
            if a == b:
                cells.append("<td class=self></td>")
                continue
            w, n = m[a][b]
            frac = w / n if n else 0.5
            hue = 140 if frac > 0.5 else 0 if frac < 0.5 else 45
            alpha = abs(frac - 0.5) * 1.6
            cells.append(f"<td class=num style='background:hsla({hue},55%,50%,{alpha:.2f})' "
                         f"title='{e(a)} vs {e(b)}'>{w}/{n}</td>")
        mrows.append(f"<tr><th class=rowh>{i}. {e(a)}</th>{''.join(cells)}</tr>")
    hl_items = []
    for key, label in (("biggest_upset", "Biggest upset"), ("longest_game", "Longest game"), ("top_matchup", "Top matchup")):
        h = res["highlights"].get(key)
        if not h:
            continue
        g = h["game"]
        name = f"{key}_{g['dir'].parent.name}_{g['dir'].name}.html"
        shutil.copy(g["dir"] / "replay.html", rep_dir / name)
        hl_items.append(f"<li><strong>{label}:</strong> {e(h['note'])}. "
                        f"<a href='replays/{e(name)}' target='_blank' rel='noopener'>"
                        f"{e(g['p1'])} vs {e(g['p2'])}, seed {g['seed']}{'b' if g['swapped'] else 'a'}</a></li>")
    img = ""
    if chart_png and chart_png.exists():
        img = ("<img alt='Leaderboard chart' src='data:image/png;base64,"
               + base64.b64encode(chart_png.read_bytes()).decode() + "'>")
    man = res["manifest"]
    top = order[0]
    unc = res["unc"]
    tied = unc["tied_with_leader"]
    n_seeds = len(man["seeds"])
    scope = (f"{len(res['games'])} Gen 9 Random Battles between {len(order)} players. Every matchup was played as "
             f"{n_seeds} seed-swapped pairs on the same {n_seeds} seeds, so the whole tournament uses "
             f"{2 * n_seeds} teams.")
    if tied:
        names = ", ".join(e(p) for p in tied[:-1]) + (" and " if len(tied) > 1 else "") + e(tied[-1])
        headline = f"Decision models play Pokémon: {top} leads a statistical tie at the top"
        lede = (f"{scope} <strong>{e(top)}</strong> has the highest rating, <strong>{res['ratings'][top]:.0f}</strong> "
                f"(RandomPlayer = 1000), but it is <strong>statistically tied with {names}</strong>: the 95% interval of "
                f"each rating gap includes zero when whole seeds are resampled. It ranks first in "
                f"{unc['p_first'][top]:.0%} of resamples.")
    else:
        headline = f"Decision models play Pokémon: {top} tops the round robin"
        lede = (f"{scope} <strong>{e(top)}</strong> rates <strong>{res['ratings'][top]:.0f}</strong> (RandomPlayer = 1000) "
                f"and its lead over every other player holds when whole seeds are resampled.")
        second, tied2 = unc["runner_up"], unc["tied_with_runner_up"]
        if second and tied2:
            group = [second] + tied2
            names2 = ", ".join(e(p) for p in group[:-1]) + " and " + e(group[-1])
            lede += (f" Behind it, <strong>{names2} are statistically tied</strong> for second: the 95% interval of "
                     f"each rating gap to {e(second)} includes zero.")
            headline = f"Decision models play Pokémon: {top} first, a statistical tie for second"
    doc = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>PokeJev decision-model round robin</title>
<style>
:root {{ color-scheme: light dark; --fg: light-dark(#1d2330,#e6e8ec); --muted: light-dark(#667085,#98a2b3);
  --line: light-dark(#e4e7ec,#344054); --bg: light-dark(#fff,#111418); }}
body {{ margin:0; background:var(--bg); color:var(--fg); font:15px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif; }}
main {{ max-width:1100px; margin:0 auto; padding:40px 20px 60px; }}
h1 {{ font-size:28px; line-height:1.25; margin:0 0 8px; }} h2 {{ font-size:19px; margin:36px 0 8px; }}
.lede {{ font-size:17px; margin:0 0 20px; }} .muted {{ color:var(--muted); }}
.scroll {{ overflow-x:auto; }} table {{ border-collapse:collapse; width:100%; font-size:14px; }}
th, td {{ border-bottom:1px solid var(--line); padding:6px 8px; text-align:left; white-space:nowrap; }}
th {{ font-weight:600; color:var(--muted); }} td.num {{ text-align:right; font-variant-numeric:tabular-nums; }}
.matrix td, .matrix th {{ text-align:center; padding:5px 6px; }} .matrix th.rowh {{ text-align:left; color:var(--fg); }}
td.self {{ background:light-dark(#f2f4f7,#1d2330); }} img {{ max-width:100%; height:auto; display:block; margin:12px 0; }}
a {{ color:light-dark(#2554c7,#8fb0ff); }} footer {{ margin-top:40px; border-top:1px solid var(--line); padding-top:12px; font-size:13px; }}
</style></head><body><main>
<header><h1>{e(headline)}</h1>
<p class="lede">{lede}</p></header>
<section id="chart"><h2>Leaderboard</h2>{img}
<div class="scroll"><table><thead><tr><th>#</th><th>Player</th><th>Rating</th><th>95% CI</th><th>vs field (95%)</th><th>P(#1)</th><th>W-L</th><th>Win %</th>
<th>Cost / game</th><th>Median latency</th><th>Invalid</th><th>Switch rate</th></tr></thead><tbody>
{''.join(rows)}</tbody></table></div>
<p class="muted">Bradley-Terry fit with a weak prior (sd 1000), Elo scale, RandomPlayer pinned at 1000. Intervals come
from {res['reps']} bootstrap fits that resample whole seeds ({n_seeds} seeds, {2 * n_seeds} teams), because every matchup
shares the seeds and games on one seed are correlated. The anchored interval includes Random's own noise (it wins few
games); "vs field" is the rating minus the field mean, which shows how well-separated players are from each other.
P(#1) is the share of resamples in which the player rates highest. Switch rate is the share of turns with a voluntary
switch on offer where the player switched. Latency is per decision (one API call for a model); the anchor bots cost nothing.</p></section>
<section id="matrix"><h2>Head-to-head wins</h2><p class="muted">Each cell is row player's wins over the column player, out of games played.</p>
<div class="scroll"><table class="matrix"><thead><tr><th></th>{head}</tr></thead><tbody>{''.join(mrows)}</tbody></table></div></section>
<section id="replays"><h2>Highlight replays</h2><ul>{''.join(hl_items)}</ul>
<p class="muted">Replays load the Showdown viewer from play.pokemonshowdown.com, so they need a connection.</p></section>
<footer class="muted">PokeJev · format gen9randombattle · seeds {', '.join(map(str, man['seeds']))} ·
Showdown pinned at 24c80eef · open-book state (type-effectiveness hints) · decision models via OpenRouter's Decisions API.</footer>
</main></body></html>"""
    path = out / "leaderboard.html"
    path.write_text(doc)
    return path


def write_report(root: Path, out: Path | None = None, reps: int = 1000, allow_fallbacks: bool = False) -> dict:
    out = out or root / "report"
    out.mkdir(parents=True, exist_ok=True)
    res = compute(root, reps=reps)
    fallbacks = {p: s["fallbacks"] for p, s in res["stats"].items() if s["fallbacks"]}
    if fallbacks and not allow_fallbacks:
        raise SystemExit(f"random fallbacks decided moves in these games: {fallbacks}; "
                         "replay them or pass --allow-fallbacks")
    (out / "ratings.json").write_text(json.dumps(to_json(res), indent=2))
    chart(res, out / "leaderboard.png")
    page(res, out, out / "leaderboard.png")
    return res
