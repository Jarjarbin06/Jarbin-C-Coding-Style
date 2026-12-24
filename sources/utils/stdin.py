"""
    Standard input read as bytes within a size limit (plan 37, HARDEN-47), shared by the commands that read a buffer
    or a file list on stdin (`check`, `format`).
"""
from typing import Any

from sources.constants import STDIN_CHUNK_BYTES
from sources.errors.usage import UsageError
from sources.services import Services


def read_stdin_bytes(services: Services, limit: int, what: str) -> bytes:
    """
        Standard input, as bytes (binary stream when there is one, so encodings are kept), read in chunks and
        refused past a size limit, so that an endless input (`/dev/zero`) never fills the memory (plan 37,
        HARDEN-47).

        Parameters
        ----------
        services : Services
            Process seams.
        limit : int
            Largest number of bytes accepted.
        what : str
            What is read, for the messages (`--stdin`, `--stdin-filelist`).

        Returns
        ----------
        bytes
            The content.

        Raises
        ----------
        UsageError
            Standard input is closed, or holds more than `limit` bytes.
    """
    if services.stdin is None:
        raise UsageError(f"{what} reads standard input, which is closed.", "Give the input on standard input, or leave the flag out.")
    stream: Any = getattr(services.stdin, "buffer", None)
    chunks: list[bytes] = []
    size: int = 0
    while size <= limit:
        chunk: Any = stream.read(STDIN_CHUNK_BYTES) if stream is not None else services.stdin.read(STDIN_CHUNK_BYTES)
        if not chunk:
            break
        data: bytes = chunk if isinstance(chunk, bytes) else chunk.encode("utf-8", "surrogateescape")
        chunks.append(data)
        size += len(data)
    if size > limit:
        raise UsageError(f"{what}: standard input holds more than {limit} bytes.", "Give a smaller input, or check the files by path.")
    return b"".join(chunks)
