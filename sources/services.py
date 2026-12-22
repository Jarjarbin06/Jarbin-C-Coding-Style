import io
import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any, TextIO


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
        addon_candidates : tuple[Any, ...] | None
            Addons JCCS can see (`AddonCandidate`); None discovers them from the environment (entry points and
            JCCS_ADDON_PATH). Tests inject their own, never touching the real environment (plan 18, ADD-15).
        user_session : bool
            Whether the services are those of the real process of a user (`from_process`): only then do commands start
            the background update check, ask the update notice question and print the notice line (plan 35).
        update_starter : Any
            Starts the background update check (`notice.Starter`); None starts a detached process. Tests inject a
            recorder.
    """

    stdin: TextIO
    stdout: TextIO
    stderr: TextIO
    env: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    cwd: Path = field(default_factory=Path.cwd)
    addon_candidates: tuple[Any, ...] | None = None
    user_session: bool = False
    update_starter: Any = None

    def candidates(self) -> tuple[Any, ...]:
        """
            Addons JCCS can see: the injected ones, else the entry points and JCCS_ADDON_PATH of the environment.

            Returns
            ----------
            tuple[AddonCandidate, ...]
                The candidates.
        """
        if self.addon_candidates is not None:
            return self.addon_candidates
        from sources.addons.discovery import find_candidates

        return find_candidates(self.env, self.cwd)

    @classmethod
    def from_process(cls) -> "Services":
        """
            Services backed by the real process. The standard output and error write a character they cannot encode
            as an escape instead of failing (a file name that is not UTF-8).

            Returns
            ----------
            Services
                The services.
        """
        for stream in (sys.stdout, sys.stderr):
            if isinstance(stream, io.TextIOWrapper) and stream.errors == "strict":
                stream.reconfigure(errors="backslashreplace")
        return cls(sys.stdin, sys.stdout, sys.stderr, MappingProxyType(dict(os.environ)), Path.cwd(), user_session=True)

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
