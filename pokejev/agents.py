"""Players: OpenRouter chat LLMs, OpenRouter decision models, and poke-env baselines."""
from __future__ import annotations

import json
import os
import random
import re
import time
from dataclasses import dataclass, field

import httpx
from poke_env.player import RandomPlayer, SimpleHeuristicsPlayer
from poke_env.player.battle_order import BattleOrder
from poke_env.battle import Move, Pokemon, PokemonType

from .render import Action

OPENROUTER = "https://openrouter.ai"

SYSTEM_PROMPT = """You are playing a Pokemon Showdown battle, format Gen 9 Random Battle (singles, 6v6, Terastallization allowed).
Each turn you see your full team, what the opponent has revealed, the field, recent turns, and a numbered list of legal actions.
Pick the single best action to win the battle.
Reply with a JSON object only, no other text: {"action": <number of a legal action>, "reason": "<one short sentence>"}"""

REPAIR_PROMPT = """Your previous reply was not valid: {problem}
Reply again with a JSON object only, exactly like {{"action": 3, "reason": "..."}}, where action is one of: {ids}."""

DECISION_INSTRUCTIONS = (
    "You are the player whose team is listed under 'Your team' in a Pokemon Showdown Gen 9 Random Battle. "
    "Which legal action gives you the best chance of winning the battle?"
)


@dataclass
class Decision:
    action: Action
    attempts: list[dict] = field(default_factory=list)
    invalid: int = 0
    fallback: bool = False
    latency_s: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0
    cost: float = 0.0
    extra: dict = field(default_factory=dict)


class AgentUnavailable(RuntimeError):
    """Every attempt failed at the API level (HTTP or network), so the model never answered.
    The game is aborted instead of being decided by random fallbacks."""


def _all_api_errors(attempts: list[dict]) -> bool:
    return bool(attempts) and all(a.get("error") for a in attempts)


def to_id(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


class Agent:
    name: str
    kind: str

    def decide(self, state: str, actions: list[Action], battle, rng: random.Random) -> Decision:
        raise NotImplementedError


class PokeEnvAgent(Agent):
    """Wraps a poke-env Player's choose_move without connecting to any server."""

    kind = "bot"

    def __init__(self, name: str, player_cls):
        self.name = name
        self.player = player_cls(start_listening=False, battle_format="gen9randombattle")

    def _match(self, order: BattleOrder, actions: list[Action]) -> Action | None:
        o = order.order
        if isinstance(o, Move):
            kind = "tera" if order.terastallize else "move"
            return next((a for a in actions if a.kind == kind and a.target == o.id), None)
        if isinstance(o, Pokemon):
            return next((a for a in actions if a.kind == "switch" and to_id(a.target) == to_id(o.species)), None)
        return None

    def decide(self, state, actions, battle, rng):
        if actions and all(a.kind == "revive" for a in actions):
            # poke-env bots have no notion of Revival Blessing; revive the first fainted Pokemon.
            return Decision(action=actions[0], extra={"revive_default": True})
        t0 = time.perf_counter()
        order = self.player.choose_move(battle)
        latency = time.perf_counter() - t0
        action = self._match(order, actions)
        d = Decision(action=action or rng.choice(actions), latency_s=latency)
        d.attempts.append({"raw": order.message})
        if action is None:
            d.invalid, d.fallback = 1, True
        return d


class TeraHeuristicsPlayer(SimpleHeuristicsPlayer):
    """SimpleHeuristicsPlayer that can Terastallize in random battles.

    poke-env 0.17 learns a Pokemon's Tera type only from a Tera event or a team file, never from the
    request's teraType field, so the stock bot's Tera check always fails. Fill it in before choosing."""

    def choose_move(self, battle):
        side = (battle.last_request or {}).get("side", {}).get("pokemon", [])
        tera_by_ident = {m["ident"]: m.get("teraType") for m in side}
        for ident, mon in battle.team.items():
            tera = tera_by_ident.get(ident)
            if mon.tera_type is None and tera:
                mon._terastallized_type = PokemonType.from_name(tera)
        return super().choose_move(battle)


_RETRY_RNG = random.Random()


def _retry_delay(attempt: int, retry_after: str | None) -> float:
    """Honor Retry-After when the server sends one, else exponential backoff with jitter (cap 60 s)."""
    if retry_after:
        try:
            return min(float(retry_after), 120.0)
        except ValueError:
            pass
    return min(60.0, 2.0 * 2 ** attempt) * _RETRY_RNG.uniform(0.75, 1.25)


def _post(path: str, payload: dict, timeout: float = 180.0, tries: int = 6) -> dict:
    """POST to OpenRouter, retrying 429s, 5xx and network errors; other 4xx fail at once."""
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        raise RuntimeError("OPENROUTER_API_KEY is not set (see README: .env or --env-file)")
    headers = {"Authorization": f"Bearer {key}", "X-Title": "PokeJev"}
    last = None
    for attempt in range(tries):
        retry_after = None
        try:
            r = httpx.post(OPENROUTER + path, json=payload, headers=headers, timeout=timeout)
            if r.status_code == 200:
                return r.json()
            last = f"HTTP {r.status_code}: {r.text[:300]}"
            if r.status_code < 500 and r.status_code != 429:
                break
            retry_after = r.headers.get("retry-after")
        except httpx.HTTPError as e:
            last = f"{type(e).__name__}: {e}"
        if attempt < tries - 1:
            time.sleep(_retry_delay(attempt, retry_after))
    raise RuntimeError(last)


def parse_action(text: str, actions: list[Action]) -> tuple[Action | None, str]:
    ids = {a.id: a for a in actions}
    if not text or not text.strip():
        return None, "empty response"
    cleaned = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    obj = None
    try:
        obj = json.loads(cleaned)
    except json.JSONDecodeError:
        m = re.search(r"\{[^{}]*\"action\"[^{}]*\}", cleaned, flags=re.S)
        if m:
            try:
                obj = json.loads(m.group(0))
            except json.JSONDecodeError:
                pass
    if not isinstance(obj, dict) or "action" not in obj:
        return None, "no JSON object with an 'action' field"
    try:
        n = int(obj["action"])
    except (TypeError, ValueError):
        return None, f"action {obj['action']!r} is not a number"
    if n not in ids:
        return None, f"action {n} is not one of the legal actions"
    return ids[n], ""


class ChatAgent(Agent):
    """General LLM over OpenRouter chat completions: JSON reply, one repair retry, then random."""

    kind = "llm"

    def __init__(self, model: str, reasoning_effort: str | None = None, max_tokens: int = 8000):
        self.model = model
        self.name = model.split("/")[-1] + (f"@{reasoning_effort}" if reasoning_effort else "")
        self.reasoning_effort = reasoning_effort
        self.max_tokens = max_tokens

    def decide(self, state, actions, battle, rng):
        messages = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": state}]
        d = Decision(action=None)
        for attempt in range(2):
            payload = {"model": self.model, "messages": messages, "max_tokens": self.max_tokens,
                       "response_format": {"type": "json_object"}, "usage": {"include": True}}
            if self.reasoning_effort:
                payload["reasoning"] = {"effort": self.reasoning_effort}
            t0 = time.perf_counter()
            try:
                resp = _post("/api/v1/chat/completions", payload)
                err = None
            except RuntimeError as e:
                resp, err = {}, str(e)
            dt = time.perf_counter() - t0
            d.latency_s += dt
            usage = resp.get("usage") or {}
            d.input_tokens += usage.get("prompt_tokens") or 0
            d.output_tokens += usage.get("completion_tokens") or 0
            d.reasoning_tokens += (usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0
            d.cost += usage.get("cost") or 0.0
            msg = ((resp.get("choices") or [{}])[0]).get("message") or {}
            text = msg.get("content") or ""
            action, problem = parse_action(text, actions) if not err else (None, err)
            d.attempts.append({"raw": text, "reasoning": msg.get("reasoning"), "latency_s": round(dt, 3),
                               "finish_reason": ((resp.get("choices") or [{}])[0]).get("finish_reason"),
                               "provider": resp.get("provider"), "error": err, "problem": problem or None})
            if action:
                d.action = action
                return d
            d.invalid += 1
            messages = messages + [{"role": "assistant", "content": text or "(empty)"},
                                   {"role": "user", "content": REPAIR_PROMPT.format(problem=problem, ids=", ".join(str(a.id) for a in actions))}]
        if _all_api_errors(d.attempts):
            raise AgentUnavailable(f"{self.model}: {d.attempts[-1]['error']}")
        d.action, d.fallback = rng.choice(actions), True
        return d


class DecisionAgent(Agent):
    """System One decision model via OpenRouter's Decisions API: one typed 'choice' question
    whose options are the legal actions. Returns calibrated probabilities instead of text."""

    kind = "decision"

    def __init__(self, model: str):
        self.model = model
        self.name = model.split("/")[-1]

    def decide(self, state, actions, battle, rng):
        d = Decision(action=None)
        payload = {
            "model": self.model,
            "state": state,
            "questions": {"action": {"type": "choice", "instructions": DECISION_INSTRUCTIONS,
                                     "criteria": {str(a.id): a.label for a in actions}}},
        }
        for attempt in range(2):
            t0 = time.perf_counter()
            try:
                resp, err = _post("/api/alpha/decisions", payload), None
            except RuntimeError as e:
                resp, err = {}, str(e)
            dt = time.perf_counter() - t0
            d.latency_s += dt
            usage = resp.get("usage") or {}
            d.input_tokens += usage.get("input_tokens") or 0
            d.output_tokens += usage.get("output_tokens") or 0
            d.cost += usage.get("cost") or 0.0
            ans = (resp.get("answers") or {}).get("action") or {}
            d.attempts.append({"raw": json.dumps(ans), "model_build": resp.get("model"), "latency_s": round(dt, 3), "error": err})
            choice = ans.get("choice")
            match = next((a for a in actions if str(a.id) == str(choice)), None)
            if match:
                d.action = match
                d.extra = {"probabilities": ans.get("probabilities"), "confidence": ans.get("confidence")}
                return d
            d.invalid += 1
        if _all_api_errors(d.attempts):
            raise AgentUnavailable(f"{self.model}: {d.attempts[-1]['error']}")
        d.action, d.fallback = rng.choice(actions), True
        return d


def make_agent(spec: str) -> Agent:
    """heuristic | random | ourbot | foulplay[@iterations] | llm:<openrouter model>[@effort] | decision:<model>"""
    if spec == "heuristic":
        return PokeEnvAgent("SimpleHeuristics", TeraHeuristicsPlayer)
    if spec == "random":
        return PokeEnvAgent("Random", RandomPlayer)
    if spec == "ourbot":
        from .ourbot import OurBot
        return OurBot()
    kind, _, rest = spec.partition(":")
    if kind == "llm":
        model, _, effort = rest.partition("@")
        return ChatAgent(model, effort or None)
    if kind == "decision":
        return DecisionAgent(rest)
    if spec == "foulplay" or spec.startswith("foulplay@"):
        from .foulplay import DEFAULT_ITERATIONS, FoulPlayAgent
        _, _, n = spec.partition("@")
        return FoulPlayAgent(int(n) if n else DEFAULT_ITERATIONS)
    raise ValueError(f"unknown agent spec {spec!r}")
