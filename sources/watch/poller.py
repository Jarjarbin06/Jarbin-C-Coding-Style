import os
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sources.analysis.source import detect_file_kind
from sources.constants import SHEBANG_STRENGTH
from sources.enums import FileKind
from sources.languages.kinds import OTHER_KIND, assign_kind
from sources.utils.globs import match_any_glob


# Stat of one polled file: modification time in nanoseconds and size in bytes.
Stamp = tuple[int, int]

# Snapshot of a poll: stamp of each polled path (absolute, as text).
Snapshot = Mapping[str, Stamp]


# Bytes read at the start of a file without extension to find its shebang (`Poller._source`).
SHEBANG_HEAD_BYTES: int = 256


def _has_shebang_claims(kinds: Any) -> bool:
    """
        Whether a kind registry has a kind that claims files by their shebang.

        Parameters
        ----------
        kinds : KindRegistry
            The registry.

        Returns
        ----------
        bool
            True when one of its kinds has a shebang claim.
    """
    return any(claim.strength == SHEBANG_STRENGTH for spec in kinds.kinds.values() for claim in spec.claims)


@dataclass(frozen=True, slots=True)
class Poller:
    """
        What `jccs watch` polls (plan 14, section 2.2): the source files of the project (or of the given paths), and the
        config inputs. Hidden directories (`.git`, `.JCCS`) are never walked, so writes of watch itself never trigger a
        run; symlinks are not followed.
        (dataclass)

        Attributes
        ----------
        root : Path
            Project root.
        targets : tuple[Path, ...]
            Positional paths (files are stat-ed, directories walked); empty: the root.
        exclude : tuple[str, ...]
            `-e/--exclude` globs, relative to the root; matching directories are pruned before descending.
        inputs : tuple[Path, ...]
            Config inputs stat-ed on every poll (absent ones too: their creation is a change).
        input_directories : tuple[Path, ...]
            Directories whose `*.ini` files are config inputs (custom rules).
        kinds : Any
            File kinds of the languages of the project (`KindRegistry` with the kinds of its addons), or None for the
            vanilla kinds: a file of an addon language is polled too.
        file_kinds : tuple[tuple[str, str], ...]
            `[files]` entries of the configuration, as (glob, value).
    """

    root: Path
    targets: tuple[Path, ...] = ()
    exclude: tuple[str, ...] = ()
    inputs: tuple[Path, ...] = ()
    input_directories: tuple[Path, ...] = field(default_factory=tuple)
    kinds: Any = None
    file_kinds: tuple[tuple[str, str], ...] = ()

    def _excluded(self, path: Path) -> bool:
        """
            Whether a path matches an `--exclude` glob.

            Parameters
            ----------
            path : Path
                Absolute path.

            Returns
            ----------
            bool
                True when excluded.
        """
        if not self.exclude:
            return False
        try:
            relative: str = path.relative_to(self.root).as_posix()
        except ValueError:
            return False
        return match_any_glob(relative, self.exclude) or any(relative.startswith(pattern.rstrip("/") + "/") for pattern in self.exclude)

    def _source(self, path: Path) -> bool:
        """
            Whether a file is a source of the project: a vanilla kind, or with `kinds`, a kind of one of its languages
            (`assign_kind` on the name and the `[files]` entries). A file without extension is read for its first
            line when a language claims a shebang (plan 36, POLISH-05: a `bin/tool` Python script is polled too).

            Parameters
            ----------
            path : Path
                Absolute path.

            Returns
            ----------
            bool
                True when the file is polled.
        """
        if self.kinds is None:
            return detect_file_kind(path.name) != FileKind.OTHER
        try:
            relative: str = path.relative_to(self.root).as_posix()
        except ValueError:
            relative = path.name
        if assign_kind(relative, registry=self.kinds, files=self.file_kinds) != OTHER_KIND:
            return True
        if "." in path.name or not _has_shebang_claims(self.kinds):
            return False
        try:
            with path.open("rb") as handle:
                head: bytes = handle.read(SHEBANG_HEAD_BYTES)
        except OSError:
            return False
        return assign_kind(relative, head, registry=self.kinds, files=self.file_kinds) != OTHER_KIND

    def _walk(self, directory: Path, stamps: dict[str, Stamp]) -> None:
        """
            Stat every source file under a directory.

            Parameters
            ----------
            directory : Path
                The directory.
            stamps : dict[str, Stamp]
                Snapshot being filled.

            Returns
            ----------
            None
                Nothing.
        """
        pending: list[Path] = [directory]
        while pending:
            current: Path = pending.pop()
            try:
                entries = list(os.scandir(current))
            except OSError:
                continue
            for entry in entries:
                if entry.name.startswith("."):
                    continue
                path: Path = Path(entry.path)
                try:
                    if entry.is_dir(follow_symlinks=False):
                        if not self._excluded(path):
                            pending.append(path)
                        continue
                    if not entry.is_file(follow_symlinks=False) or not self._source(path) or self._excluded(path):
                        continue
                    info: os.stat_result = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                stamps[entry.path] = (info.st_mtime_ns, info.st_size)

    @staticmethod
    def _stat(path: Path, stamps: dict[str, Stamp]) -> None:
        """
            Stat one file; an absent file is recorded as absent (`(-1, -1)`).

            Parameters
            ----------
            path : Path
                The file.
            stamps : dict[str, Stamp]
                Snapshot being filled.

            Returns
            ----------
            None
                Nothing.
        """
        try:
            info: os.stat_result = path.stat()
        except OSError:
            stamps[str(path)] = (-1, -1)
            return
        stamps[str(path)] = (info.st_mtime_ns, info.st_size)

    def snapshot(self) -> dict[str, Stamp]:
        """
            Poll once: stamp of every polled path.

            Returns
            ----------
            dict[str, Stamp]
                The snapshot.
        """
        stamps: dict[str, Stamp] = {}
        for target in self.targets or (self.root,):
            if target.is_dir():
                self._walk(target, stamps)
            else:
                self._stat(target, stamps)
        for path in self.inputs:
            self._stat(path, stamps)
        for directory in self.input_directories:
            if directory.is_dir():
                for path in sorted(directory.rglob("*.ini")):
                    self._stat(path, stamps)
        return stamps


def changed_paths(before: Snapshot, after: Snapshot, root: Path) -> list[str]:
    """
        Paths added, removed or modified between two snapshots, relative to the root when inside it, sorted.

        Parameters
        ----------
        before : Snapshot
            Previous snapshot.
        after : Snapshot
            New snapshot.
        root : Path
            Project root.

        Returns
        ----------
        list[str]
            The changed paths.
    """
    keys: set[str] = set(before) | set(after)
    changed: Iterable[str] = (key for key in keys if before.get(key) != after.get(key))
    shown: list[str] = []
    for key in changed:
        try:
            shown.append(Path(key).relative_to(root).as_posix())
        except ValueError:
            shown.append(key)
    return sorted(shown)
