"""Per-turn decision records and the prompts file for one game (results/season-1/schema/decision.schema.json and
prompts.schema.json)."""
from __future__ import annotations

import hashlib
import json
import re

from ..agents import DECISION_INSTRUCTIONS, SYSTEM_PROMPT
from .ids import player_id
from .raw import RawGame

MOVE_LABEL = re.compile(r"^(?:Use |Terastallize into \S+ type, then use )(.+?)(?: \(|$)")
SWITCH_LABEL = re.compile(r"^Switch to (.+?) \(")
REVIVE_LABEL = re.compile(r"^Revive (.+?) with Revival Blessing")
CHOICE_LINE = re.compile(r"^>(p[12]) ", re.M)


def to_id(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def option(action: dict) -> dict:
    label, choice = action["label"], action["choice"]
    move = species = None
    if m := REVIVE_LABEL.match(label):
        kind, species = "revive", to_id(m.group(1))
    elif choice.startswith("switch"):
        kind = "switch"
        if m := SWITCH_LABEL.match(label):
            species = to_id(m.group(1))
    else:
        kind = "tera" if choice.endswith("terastallize") else "move"
        if m := MOVE_LABEL.match(label):
            move = to_id(m.group(1))
    return {"id": action["id"], "choice": choice, "label": label, "kind": kind, "move": move, "species": species}


def choice_lines(inputlog: str) -> dict[str, int]:
    counts = {"p1": 0, "p2": 0}
    for side in CHOICE_LINE.findall(inputlog):
        counts[side] += 1
    return counts


def _llm(d: dict) -> dict | None:
    if d.get("agent_kind") != "llm":
        return None
    last = (d.get("attempts") or [{}])[-1]
    try:
        reason = json.loads(last.get("raw") or "").get("reason")
    except (json.JSONDecodeError, AttributeError):
        reason = None
    return {"reason": reason, "reasoning_tokens": d.get("reasoning_tokens") or 0, "finish_reason": last.get("finish_reason")}


def build(raw: RawGame, log_index: dict[tuple[str, int], int] | None = None) -> tuple[list[dict], list[dict]]:
    """Decision rows in log order (side, seq) with empty flags, and the matching prompt entries.

    seq numbers each side's choice lines in the input log; Season 1 has exactly one decision record per
    choice line on every side, and this raises if a game breaks that."""
    seqs = {"p1": 0, "p2": 0}
    rows, prompts = [], []
    gid = raw.id
    for d in raw.decisions:
        if "error" in d or "chosen" not in d:
            raise ValueError(f"{raw.key}: decision record without a choice: {d.get('error')!r}")
        side = d["side"]
        seq = seqs[side]
        seqs[side] += 1
        options = [option(a) for a in d["actions"]]
        ids = [o["id"] for o in options]
        probs = d.get("probabilities")
        if probs is not None:
            if sorted(map(int, probs)) != sorted(ids):
                raise ValueError(f"{raw.key} {side}/{seq}: probabilities do not cover the options")
            probs = [float(probs[str(i)]) for i in ids]
        top = max(probs) if probs else None
        attempts = d.get("attempts") or []
        builds = [a.get("model_build") for a in attempts if a.get("model_build")]
        if options[0]["kind"] == "revive":
            request = "revive"
        else:
            request = "switch" if d.get("force_switch") else "move"
        rows.append({
            "game": gid, "player": player_id(d["player"]), "side": side, "seq": seq, "turn": d["turn"],
            "request": request, "forced": bool(d.get("forced", False)), "options": options,
            "chosen": d["chosen"]["id"], "probabilities": probs,
            "tied_top": (sum(1 for p in probs if p == top) > 1) if probs else None,
            "confidence": d.get("confidence"), "score": d.get("value"),
            "search": {"iterations": d["iterations"], "samples": d["samples"]} if "iterations" in d else None,
            "llm": _llm(d), "model_build": builds[-1] if builds else None,
            "attempts": len(attempts), "invalid": d["invalid"], "fallback": d["fallback"],
            "latency_ms": round(d["latency_s"] * 1000), "cost_usd": d["cost_usd"],
            "tokens_in": d["input_tokens"], "tokens_out": d["output_tokens"],
            "log_index": (log_index or {}).get((side, seq), 0), "flags": [], "prompt_sha256": sha256(d["prompt"]),
        })
        prompts.append({"side": side, "seq": seq, "text": d["prompt"], "sha256": rows[-1]["prompt_sha256"]})
    lines = choice_lines(raw.inputlog)
    if lines != seqs:
        raise ValueError(f"{raw.key}: {seqs} decision records but {lines} choice lines in the input log")
    return rows, prompts


def question(raw: RawGame) -> dict | None:
    kinds = {raw.summary[s]["kind"] for s in ("p1", "p2")}
    if "decision" in kinds:
        return {"type": "choice", "instructions": DECISION_INSTRUCTIONS}
    if "llm" in kinds:
        return {"type": "chat", "instructions": SYSTEM_PROMPT}
    return None
