"""Read-once input access that binds SHA256 verification to parsing.

Verifying a file and then reopening it for parsing leaves a window in which the
two reads can see different bytes (TOCTOU). Inside a :func:`pinned_reads` scope
each input file is read from disk exactly once; every later hash, size check and
parse in that scope uses those same bytes. Outside a scope the helpers behave
like ordinary file reads.

The pin lives only for the duration of one operation and is private to the
current thread/context. It is not a cache across operations: the next operation
reads the files again.
"""

from __future__ import annotations

import contextlib
import contextvars
import functools
import hashlib
import io
from pathlib import Path
from typing import Any, BinaryIO, Callable, Iterator, TextIO, TypeVar

_PINNED: contextvars.ContextVar[dict[Path, bytes] | None] = contextvars.ContextVar(
    "tunnelome_pinned_reads", default=None
)
_Function = TypeVar("_Function", bound=Callable[..., Any])


@contextlib.contextmanager
def pinned_reads() -> Iterator[None]:
    """Pin file bytes for one operation; nested scopes share the outer pin."""
    if _PINNED.get() is not None:
        yield
        return
    token = _PINNED.set({})
    try:
        yield
    finally:
        _PINNED.reset(token)


def pins_reads(function: _Function) -> _Function:
    """Run ``function`` inside a :func:`pinned_reads` scope."""

    @functools.wraps(function)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        with pinned_reads():
            return function(*args, **kwargs)

    return wrapper  # type: ignore[return-value]


def read_bytes(path: str | Path) -> bytes:
    pinned = _PINNED.get()
    if pinned is None:
        return Path(path).read_bytes()
    key = Path(path).resolve()
    payload = pinned.get(key)
    if payload is None:
        payload = pinned[key] = key.read_bytes()
    return payload


def open_binary(path: str | Path) -> BinaryIO:
    if _PINNED.get() is None:
        return open(path, "rb")
    return io.BytesIO(read_bytes(path))


def open_text(
    path: str | Path,
    encoding: str = "utf-8",
    errors: str | None = None,
    newline: str | None = None,
) -> TextIO:
    if _PINNED.get() is None:
        return open(path, "r", encoding=encoding, errors=errors, newline=newline)
    return io.TextIOWrapper(
        io.BytesIO(read_bytes(path)), encoding=encoding, errors=errors, newline=newline
    )


def read_text(path: str | Path, encoding: str = "utf-8", errors: str | None = None) -> str:
    with open_text(path, encoding, errors) as handle:
        return handle.read()


def file_size(path: str | Path) -> int:
    if _PINNED.get() is None:
        return Path(path).stat().st_size
    return len(read_bytes(path))


def sha256_path(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open_binary(path) as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()
