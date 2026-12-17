"""Deterministic release assets: tar archives and JSON Lines compressed with zstd, plus checksums.

Archives list files in sorted order with fixed metadata (mtime, owner 0/0, no user or group names, mode
0644 for files and 0755 for directories), and zstd runs single-threaded at level 19, so the same inputs
always give byte-identical assets."""
from __future__ import annotations

import hashlib
import io
import json
import tarfile
from pathlib import Path
from typing import Iterable

import zstandard

MTIME = 1797033600  # 2026-12-12T00:00:00Z, the day Season 1 was played
LEVEL = 19


def dumps(obj, indent: int | None = None) -> str:
    """The one JSON serialisation used for every exported file: UTF-8, keys in builder order, repr floats."""
    if indent is None:
        return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    return json.dumps(obj, ensure_ascii=False, indent=indent)


def write_json(path: Path, obj, indent: int | None = 2) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dumps(obj, indent) + "\n", encoding="utf-8")


def write_jsonl(path: Path, rows: Iterable[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(dumps(row) + "\n")


def _compressor() -> zstandard.ZstdCompressor:
    return zstandard.ZstdCompressor(level=LEVEL, threads=0, write_checksum=True)


def _info(name: str, size: int | None = None) -> tarfile.TarInfo:
    ti = tarfile.TarInfo(name)
    ti.mtime, ti.uid, ti.gid, ti.uname, ti.gname = MTIME, 0, 0, "", ""
    if size is None:
        ti.type, ti.mode = tarfile.DIRTYPE, 0o755
    else:
        ti.size, ti.mode = size, 0o644
    return ti


class TarZstWriter:
    """Streams a deterministic tar.zst. Files must be added in strictly increasing name order; each parent
    directory gets its own entry the first time it is needed."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._raw = path.open("wb")
        self._zw = _compressor().stream_writer(self._raw, closefd=False)
        self._tar = tarfile.open(fileobj=self._zw, mode="w|", format=tarfile.GNU_FORMAT)
        self._dirs: set[str] = set()
        self._last = ""

    def add(self, name: str, data: bytes) -> None:
        if name <= self._last:
            raise ValueError(f"tar entries out of order: {name!r} after {self._last!r}")
        self._last = name
        parents = list(Path(name).parents)[:-1]
        for d in reversed(parents):
            if str(d) not in self._dirs:
                self._dirs.add(str(d))
                self._tar.addfile(_info(str(d)))
        self._tar.addfile(_info(name, len(data)), io.BytesIO(data))

    def close(self) -> None:
        self._tar.close()
        self._zw.close()
        self._raw.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def write_tar_zst(path: Path, files: Iterable[tuple[str, bytes]]) -> None:
    """files: (archive name, bytes), in any order."""
    with TarZstWriter(path) as tw:
        for name, data in sorted(files):
            tw.add(name, data)


def write_jsonl_zst(path: Path, rows: Iterable[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as raw, _compressor().stream_writer(raw, closefd=False) as zw:
        for row in rows:
            zw.write((dumps(row) + "\n").encode("utf-8"))


def read_tar_zst(path: Path) -> dict[str, bytes]:
    out = {}
    with path.open("rb") as raw, zstandard.ZstdDecompressor().stream_reader(raw) as zr:
        with tarfile.open(fileobj=zr, mode="r|") as tar:
            for member in tar:
                if member.isfile():
                    out[member.name] = tar.extractfile(member).read()
    return out


def iter_tar_zst(path: Path):
    """Yield (name, bytes) for each file, streaming."""
    with path.open("rb") as raw, zstandard.ZstdDecompressor().stream_reader(raw) as zr:
        with tarfile.open(fileobj=zr, mode="r|") as tar:
            for member in tar:
                if member.isfile():
                    yield member.name, tar.extractfile(member).read()


def iter_jsonl_zst(path: Path):
    with path.open("rb") as raw, zstandard.ZstdDecompressor().stream_reader(raw) as zr:
        for line in io.TextIOWrapper(zr, encoding="utf-8"):
            yield json.loads(line)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_sha256sums(directory: Path, names: list[str]) -> Path:
    lines = [f"{sha256_file(directory / n)}  {n}\n" for n in sorted(names)]
    out = directory / "SHA256SUMS"
    out.write_text("".join(lines), encoding="utf-8")
    return out
