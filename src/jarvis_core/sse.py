"""Transport-neutral Server-Sent Events frame parsing.

Consumers feed decoded text lines (from any HTTP transport) and receive
complete frames. Field semantics follow the SSE wire format: ``data:`` lines
accumulate (joined with newlines), ``id:``/``event:`` set frame metadata,
``:`` comment lines (heartbeats) are attached to the next frame as ``comment``
or dropped when empty, and a blank line dispatches the frame. A trailing
frame without a blank line is flushed at end of input.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field


@dataclass
class SSEFrame:
    data: str = ""
    event: str | None = None
    id: str | None = None
    comment: str | None = None
    _data_lines: list[str] = field(default_factory=list, repr=False)

    def _append_data(self, value: str) -> None:
        self._data_lines.append(value)

    def _finalize(self) -> "SSEFrame":
        self.data = "\n".join(self._data_lines)
        self._data_lines = []
        return self


def iter_sse_frames(lines: Iterable[str | bytes]) -> Iterator[SSEFrame]:
    """Yield complete SSE frames parsed from decoded text ``lines``.

    ``bytes`` lines (as produced by HTTP response iteration) are decoded as
    UTF-8 with replacement, per the SSE specification.
    """
    frame = SSEFrame()
    pending = False
    for raw_line in lines:
        if isinstance(raw_line, bytes):
            raw_line = raw_line.decode("utf-8", errors="replace")
        line = raw_line.rstrip("\r\n")
        if not line:
            if pending:
                yield frame._finalize()
                frame = SSEFrame()
                pending = False
            continue
        pending = True
        if line.startswith(":"):
            frame.comment = line[1:].lstrip()
            continue
        field_name, separator, value = line.partition(":")
        if separator and value.startswith(" "):
            value = value[1:]
        if field_name == "data":
            frame._append_data(value)
        elif field_name == "event":
            frame.event = value
        elif field_name == "id":
            if "\x00" not in value:
                frame.id = value
        # Unknown fields are ignored per the SSE specification.
    if pending:
        yield frame._finalize()


def format_sse_comment(comment: str) -> str:
    """Format a one-line SSE comment frame (also used as a heartbeat)."""
    cleaned = comment.replace("\r", " ").replace("\n", " ")
    return f": {cleaned}\n\n"


def format_sse_frame(
    data: str,
    *,
    event: str | None = None,
    frame_id: str | int | None = None,
) -> str:
    """Format one SSE frame: optional ``id:``/``event:`` lines, then data.

    Multi-line ``data`` is emitted as one ``data:`` line per input line
    (with a single leading space, per the wire format), followed by the
    blank dispatch line. ``event`` and ``frame_id`` must not contain CR/LF
    (ids also reject NUL); violating values raise ``ValueError``.
    """
    if event is not None and ("\r" in event or "\n" in event):
        raise ValueError("SSE event name must not contain CR/LF")
    lines: list[str] = []
    if frame_id is not None:
        frame_id_text = str(frame_id)
        if "\r" in frame_id_text or "\n" in frame_id_text or "\x00" in frame_id_text:
            raise ValueError("SSE frame id must not contain CR/LF/NUL")
        lines.append(f"id: {frame_id_text}")
    if event is not None:
        lines.append(f"event: {event}")
    for data_line in str(data).replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        lines.append(f"data: {data_line}")
    return "\n".join(lines) + "\n\n"


__all__ = ["SSEFrame", "format_sse_comment", "format_sse_frame", "iter_sse_frames"]
