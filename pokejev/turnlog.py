"""Render recent protocol lines as short English, from one player's perspective."""
from __future__ import annotations


class TurnLog:
    def __init__(self, me: str, keep_turns: int = 3):
        self.me = me
        self.keep_turns = keep_turns
        self.turns: list[list[str]] = [[]]

    def _who(self, ident: str) -> str:
        side, _, name = ident.partition(": ")
        owner = "Your" if side.startswith(self.me) else "Opponent's"
        return f"{owner} {name}"

    def _hp(self, cond: str) -> str:
        hp, _, status = cond.partition(" ")
        if hp.startswith("0"):
            return "0%"
        cur, _, mx = hp.partition("/")
        try:
            pct = f"{round(100 * int(cur) / int(mx))}%"
        except (ValueError, ZeroDivisionError):
            pct = hp
        return pct + (f" ({status})" if status else "")

    def feed(self, parts: list[str]) -> None:
        if len(parts) < 2:
            return
        kind, args = parts[1], parts[2:]
        line = None
        if kind == "turn":
            self.turns.append([f"Turn {args[0]}:"])
            self.turns = self.turns[-self.keep_turns:]
            return
        if kind == "move":
            target = f" on {self._who(args[2])}" if len(args) > 2 and args[2] and args[2] != args[0] else ""
            line = f"{self._who(args[0])} used {args[1]}{target}."
        elif kind in ("switch", "drag"):
            line = f"{self._who(args[0])} switched in ({self._hp(args[2])})." if kind == "switch" else f"{self._who(args[0])} was dragged in."
        elif kind == "-damage":
            src = f" [{args[2][7:].strip()}]" if len(args) > 2 and args[2].startswith("[from]") else ""
            line = f"  {self._who(args[0])} -> {self._hp(args[1])}{src}"
        elif kind == "-heal":
            line = f"  {self._who(args[0])} healed -> {self._hp(args[1])}"
        elif kind == "faint":
            line = f"  {self._who(args[0])} fainted!"
        elif kind == "-supereffective":
            line = "  It's super effective!"
        elif kind == "-resisted":
            line = "  It's not very effective."
        elif kind == "-immune":
            line = f"  {self._who(args[0])} is immune."
        elif kind == "-crit":
            line = "  A critical hit!"
        elif kind == "-miss":
            line = f"  {self._who(args[0])}'s attack missed."
        elif kind == "-fail":
            line = "  But it failed."
        elif kind == "-status":
            line = f"  {self._who(args[0])} is now {args[1]}."
        elif kind in ("-boost", "-unboost"):
            sign = "+" if kind == "-boost" else "-"
            line = f"  {self._who(args[0])} {args[1]} {sign}{args[2]}"
        elif kind == "-terastallize":
            line = f"  {self._who(args[0])} terastallized into {args[1]}!"
        elif kind == "-weather" and args[0] != "none":
            if not (len(args) > 1 and args[1] == "[upkeep]"):
                line = f"  Weather: {args[0]}"
        elif kind == "-sidestart":
            line = f"  {args[1].replace('move: ', '')} set on {'your' if args[0].startswith(self.me) else 'opponent'} side."
        elif kind == "-fieldstart":
            line = f"  {args[0].replace('move: ', '')} started."
        elif kind == "cant":
            line = f"  {self._who(args[0])} couldn't move ({args[1]})."
        elif kind == "-item" or kind == "-enditem":
            verb = "revealed" if kind == "-item" else "lost"
            line = f"  {self._who(args[0])} {verb} {args[1]}."
        elif kind == "-ability":
            line = f"  {self._who(args[0])}'s ability: {args[1]}."
        if line:
            self.turns[-1].append(line)

    def render(self) -> list[str]:
        return [ln for turn in self.turns for ln in turn]
