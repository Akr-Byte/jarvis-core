"""Bounded text chunking shared by Jarvis services.

Two modes, matching the two shapes services already use:

- ``overlap=0`` (default): boundary-aware splitting for message delivery
  (e.g. Telegram's 4096-char limit) - prefer paragraph breaks, then line
  breaks, then spaces, then a hard split. Content is never truncated.
- ``overlap>0``: fixed sliding windows for retrieval/embedding ingestion,
  advancing by ``limit - overlap`` characters per chunk.

With ``max_chunks`` set, producing more chunks than the bound raises
``ValueError`` instead of silently truncating (ingestion callers surface
this as a failed/400 job rather than incomplete content).
"""

from __future__ import annotations


def chunk_text(
    text: str,
    limit: int,
    *,
    overlap: int = 0,
    max_chunks: int | None = None,
) -> list[str]:
    """Split ``text`` into chunks of at most ``limit`` characters.

    Empty text yields ``[]``. Raises ``ValueError`` for invalid bounds or
    when the result would exceed ``max_chunks``.
    """
    if limit < 1:
        raise ValueError("limit must be positive")
    if overlap < 0 or overlap >= limit:
        raise ValueError("overlap must be >= 0 and < limit")
    if max_chunks is not None and max_chunks < 1:
        raise ValueError("max_chunks must be positive when set")
    if not text:
        return []
    if overlap:
        chunks = _chunk_overlapping(text, limit, overlap)
    else:
        chunks = _chunk_boundaries(text, limit)
    if max_chunks is not None and len(chunks) > max_chunks:
        raise ValueError(
            f"content too long: would produce {len(chunks)} chunks "
            f"(max {max_chunks}); content would otherwise be silently truncated"
        )
    return chunks


def _chunk_overlapping(text: str, limit: int, overlap: int) -> list[str]:
    chunks: list[str] = []
    step = max(1, limit - overlap)
    index = 0
    while index < len(text):
        chunks.append(text[index : index + limit])
        index += step
    return chunks


def _chunk_boundaries(text: str, limit: int) -> list[str]:
    chunks: list[str] = []
    remaining = text
    while len(remaining) > limit:
        window = remaining[:limit]
        cut = window.rfind("\n\n")
        if cut < limit // 3:
            cut = window.rfind("\n")
        if cut < limit // 3:
            cut = window.rfind(" ")
        if cut < limit // 3:
            cut = limit
        if cut < 1:  # guarantee progress even for tiny limits
            cut = limit
        piece = remaining[:cut].rstrip()
        chunks.append(piece if piece else remaining[:limit])
        remaining = remaining[cut:].lstrip("\n")
        remaining = remaining.removeprefix("\n")
    if remaining:
        chunks.append(remaining)
    return chunks or [text[:limit]]


__all__ = ["chunk_text"]
