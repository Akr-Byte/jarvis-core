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


__all__ = ["SSEFrame", "iter_sse_frames"]
