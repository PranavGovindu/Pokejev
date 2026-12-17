"""The raw asset (pokejev-season-1-raw.tar.zst): the harness's run folders as it wrote them.

Paths inside the asset are relative to runs/, so extracting it into runs/ restores the harness's layout
(runs/tournament-ourbot/..., runs/ourbot-llm/<model>/...). One change is made: home-directory paths in the
Python tracebacks of errors.jsonl become "~". Any other file holding a home-directory path stops the export."""
from __future__ import annotations

import re
from pathlib import Path

from .assets import TarZstWriter

HOME = re.compile(rb"/(?:home|Users)/[^/\s\"'\\]+")
SCRUBBED = "errors.jsonl"


def scrub(name: str, data: bytes) -> tuple[bytes, int]:
    """(bytes to publish, number of replacements)."""
    if Path(name).name == SCRUBBED:
        return HOME.subn(b"~", data)
    if HOME.search(data):
        raise ValueError(f"{name}: holds a home-directory path")
    return data, 0


def entries(runs: Path, folders: list[str]) -> list[tuple[str, Path]]:
    """(name inside the asset, file on disk) for every file under runs/<folder>, sorted by name."""
    out = []
    for folder in folders:
        for f in (runs / folder).rglob("*"):
            if f.is_file():
                out.append((f.relative_to(runs).as_posix(), f))
    return sorted(out)


def write(path: Path, runs: Path, folders: list[str]) -> dict:
    files = scrubbed = 0
    with TarZstWriter(path) as tw:
        for name, f in entries(runs, folders):
            data, n = scrub(name, f.read_bytes())
            tw.add(name, data)
            files += 1
            scrubbed += n
    return {"files": files, "home_paths_replaced": scrubbed}
