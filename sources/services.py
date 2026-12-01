import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import TextIO


@dataclass(frozen=True, slots=True)
class Services:
    """
        Injected seams of the process (plan 01, P9): standard streams, environment and working directory.
        Commands never touch `sys` or `os.environ` directly, so tests can run them with fakes.
        (dataclass)

        Attributes
        ----------
        stdin : TextIO
            Input stream.
        stdout : TextIO
            Primary payload stream (reports, values, scripts).
        stderr : TextIO
            Console chatter (errors, warnings, progress, verbose output).
        env : Mapping[str, str]
            Environment variables.
        cwd : Path
            Working directory.
    """

    stdin: TextIO
    stdout: TextIO
    stderr: TextIO
    env: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    cwd: Path = field(default_factory=Path.cwd)

    @classmethod
    def from_process(cls) -> "Services":
        """
            Services backed by the real process.

            Returns
            ----------
            Services
                The services.
        """
        return cls(sys.stdin, sys.stdout, sys.stderr, MappingProxyType(dict(os.environ)), Path.cwd())

    def is_tty(self, stream: TextIO) -> bool:
        """
            Whether a stream is an interactive terminal.

            Parameters
            ----------
            stream : TextIO
                The stream.

            Returns
            ----------
            bool
                True for a terminal.
        """
        isatty = getattr(stream, "isatty", None)
        try:
            return bool(isatty()) if callable(isatty) else False
        except (OSError, ValueError):
            return False

    def color_enabled(self, stream: TextIO, *, disabled: bool = False) -> bool:
        """
            Whether ANSI colours may be written to a stream (plan 08, OUT-04): off when disabled by a flag or
            `NO_COLOR` / `JCCS_NO_COLOR`, forced on by `FORCE_COLOR`, else on for terminals only.

            Parameters
            ----------
            stream : TextIO
                The stream.
            disabled : bool
                Whether a flag (`--no-color`, `--ci`) turned colours off.

            Returns
            ----------
            bool
                True when colours are allowed.
        """
        if disabled or "NO_COLOR" in self.env or "JCCS_NO_COLOR" in self.env:
            return False
        if self.env.get("FORCE_COLOR"):
            return True
        return self.is_tty(stream) and self.env.get("TERM") != "dumb"
