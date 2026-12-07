"""Atomic file persistence helpers shared inside jarvis_core.

Writes go to a temporary file in the destination directory followed by
``os.replace``, so a crash mid-write never leaves a truncated store
behind. Internal: not exported at the package top level.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any


def _atomic_write(path: str | os.PathLike[str], data: bytes) -> None:
    target = Path(path)
    parent = target.parent
    if str(parent):
        parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(parent or "."), prefix=f".{target.name}.")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp_name, target)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def atomic_write_json(
    path: str | os.PathLike[str], payload: Any, *, indent: int | None = 2
) -> None:
    """Serialize ``payload`` as JSON and atomically replace ``path``."""
    text = json.dumps(payload, indent=indent, ensure_ascii=False, default=str)
    _atomic_write(path, text.encode("utf-8"))


def atomic_write_text(path: str | os.PathLike[str], text: str) -> None:
    """Atomically replace ``path`` with ``text`` (UTF-8)."""
    _atomic_write(path, text.encode("utf-8"))


def atomic_write_bytes(path: str | os.PathLike[str], data: bytes) -> None:
    """Atomically replace ``path`` with ``data``."""
    _atomic_write(path, data)


def append_jsonl_line(path: str | os.PathLike[str], line: str) -> None:
    """Append one JSONL line, creating parent directories as needed."""
    target = Path(path)
    if str(target.parent):
        target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as handle:
        handle.write(line if line.endswith("\n") else line + "\n")
