import json
import re
import secrets
import shutil
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from sources.constants import (
    JOURNAL_DIRECTORY,
    JOURNAL_MANIFEST_NAME,
    JOURNAL_ORIGINALS_DIRECTORY,
    JOURNAL_RETENTION,
    LATEST_JOURNAL,
    PROGRAM_NAME,
    PROGRAM_VERSION,
)
from sources.errors.environment import ProjectEnvironmentError
from sources.fixers.writer import inside, replace_file, sha256_hex


# Name of a journal directory: UTC timestamp and a short random suffix.
JOURNAL_ID_PATTERN: re.Pattern[str] = re.compile(r"^\d{8}T\d{6}Z-[0-9a-f]{6}$")

# Version of the manifest format (2: `groups`, the files of one multi-file fix, restored all or none).
MANIFEST_VERSION: int = 2

# Reason given for a file kept because another file of the same multi-file fix cannot be restored.
GROUP_KEPT_REASON: str = "kept with {path}, edited by the same fix"


@dataclass(frozen=True, slots=True)
class JournalFile:
    """
        One file saved in a journal.
        (dataclass)

        Attributes
        ----------
        path : str
            File, relative POSIX path from the project root.
        original : bytes
            Content before fixing.
        fixed : bytes
            Content after fixing.
        rules : tuple[str, ...]
            Rules whose fixes changed the file.
    """

    path: str
    original: bytes
    fixed: bytes
    rules: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RollbackResult:
    """
        What a rollback did.
        (dataclass)

        Attributes
        ----------
        journal_id : str
            Journal used.
        restored : tuple[str, ...]
            Files put back to their original content.
        unchanged : tuple[str, ...]
            Files that already had their original content.
        skipped : tuple[tuple[str, str], ...]
            Files left alone, with the reason (edited since the fix, missing...).
    """

    journal_id: str
    restored: tuple[str, ...]
    unchanged: tuple[str, ...]
    skipped: tuple[tuple[str, str], ...]


def journals_directory(project_directory: Path) -> Path:
    """
        Directory of the fix journals.

        Parameters
        ----------
        project_directory : Path
            The .JCCS directory of the project.

        Returns
        ----------
        Path
            The journals directory.
    """
    return project_directory / JOURNAL_DIRECTORY


def list_journals(project_directory: Path) -> list[str]:
    """
        Journal IDs, oldest first.

        Parameters
        ----------
        project_directory : Path
            The .JCCS directory of the project.

        Returns
        ----------
        list[str]
            The IDs.
    """
    directory: Path = journals_directory(project_directory)
    if not directory.is_dir():
        return []
    return sorted(entry.name for entry in directory.iterdir() if entry.is_dir() and not entry.is_symlink() and JOURNAL_ID_PATTERN.match(entry.name))


def prune_journals(project_directory: Path, keep: int) -> list[str]:
    """
        Delete the oldest journals so that at most `keep` remain (only directories named like journals).

        Parameters
        ----------
        project_directory : Path
            The .JCCS directory of the project.
        keep : int
            Number of journals kept.

        Returns
        ----------
        list[str]
            Deleted IDs.
    """
    journals: list[str] = list_journals(project_directory)
    removed: list[str] = journals[:max(len(journals) - keep, 0)]
    for journal_id in removed:
        shutil.rmtree(journals_directory(project_directory) / journal_id, ignore_errors=True)
    return removed


def merge_groups(groups: Iterable[Iterable[str]], paths: Iterable[str]) -> list[list[str]]:
    """
        Groups of files that are restored together (plan 28, C6): the files of each multi-file fix, groups that share a
        file merged (a file edited by two multi-file fixes links them), restricted to the journalled paths; a group of
        one file is dropped.

        Parameters
        ----------
        groups : Iterable[Iterable[str]]
            Paths of each multi-file fix.
        paths : Iterable[str]
            Journalled paths.

        Returns
        ----------
        list[list[str]]
            The groups, each sorted, sorted by first path.
    """
    known: frozenset[str] = frozenset(paths)
    parent: dict[str, str] = {}

    def find(path: str) -> str:
        """
            Representative of the group of a path.

            Parameters
            ----------
            path : str
                The path.

            Returns
            ----------
            str
                Its representative.
        """
        while parent.setdefault(path, path) != path:
            parent[path] = parent[parent[path]]
            path = parent[path]
        return path

    for group in groups:
        members: list[str] = [path for path in group if path in known]
        for path in members[1:]:
            parent[find(path)] = find(members[0])
        if members:
            find(members[0])
    merged: dict[str, list[str]] = {}
    for path in parent:
        merged.setdefault(find(path), []).append(path)
    return sorted((sorted(members) for members in merged.values() if len(members) > 1), key=lambda members: members[0])


def create_journal(project_directory: Path, files: list[JournalFile], *, groups: Iterable[Iterable[str]] = (), now: datetime | None = None,
                   retention: int = JOURNAL_RETENTION) -> str:
    """
        Save the original files before a fixing run writes anything (plan 07, section 9): a copy of each file
        and a manifest with the SHA-256 before and after, and the groups of files that multi-file fixes edited
        together (plan 28, C6), which a rollback restores all or none. Older journals beyond the retention are deleted
        first.

        Parameters
        ----------
        project_directory : Path
            The .JCCS directory of the project.
        files : list[JournalFile]
            Files about to be rewritten.
        groups : Iterable[Iterable[str]]
            Paths of each multi-file fix (`merge_groups` joins and filters them).
        now : datetime | None
            Creation time (default: the current UTC time).
        retention : int
            Number of journals kept, this one included.

        Returns
        ----------
        str
            The journal ID.

        Raises
        ----------
        ProjectEnvironmentError
            The journal cannot be written (nothing has been rewritten yet).
    """
    prune_journals(project_directory, max(retention - 1, 0))
    moment: datetime = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    journal_id: str = f"{moment:%Y%m%dT%H%M%SZ}-{secrets.token_hex(3)}"
    directory: Path = journals_directory(project_directory) / journal_id
    manifest: dict[str, Any] = {
        "schema_version": MANIFEST_VERSION,
        "generated_by": f"{PROGRAM_NAME} {PROGRAM_VERSION}",
        "created": moment.isoformat().replace("+00:00", "Z"),
        "files": [],
        "groups": merge_groups(groups, (item.path for item in files)),
    }
    try:
        for item in sorted(files, key=lambda entry: entry.path):
            copy: Path = directory / JOURNAL_ORIGINALS_DIRECTORY / item.path
            copy.parent.mkdir(parents=True, exist_ok=True)
            copy.write_bytes(item.original)
            manifest["files"].append({
                "path": item.path,
                "sha256_before": sha256_hex(item.original),
                "sha256_after": sha256_hex(item.fixed),
                "rules": sorted(set(item.rules)),
            })
        temporary: Path = directory / f".{JOURNAL_MANIFEST_NAME}.tmp"
        temporary.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        temporary.replace(directory / JOURNAL_MANIFEST_NAME)
    except OSError as error:
        shutil.rmtree(directory, ignore_errors=True)
        raise ProjectEnvironmentError(f"Cannot write the fix journal '{directory}': {error.strerror}.", "Nothing was fixed. Use --no-backup to fix without a journal.") from None
    return journal_id


def _resolve(project_directory: Path, journal_id: str) -> str:
    """
        Journal ID of a `--rollback` value.

        Parameters
        ----------
        project_directory : Path
            The .JCCS directory of the project.
        journal_id : str
            An ID or "latest".

        Returns
        ----------
        str
            The ID.

        Raises
        ----------
        ProjectEnvironmentError
            No such journal.
    """
    journals: list[str] = list_journals(project_directory)
    if not journals:
        raise ProjectEnvironmentError(f"No fix journal in '{journals_directory(project_directory)}'.", "Journals are written by check --fix (unless --no-backup).")
    if journal_id == LATEST_JOURNAL:
        return journals[-1]
    if journal_id not in journals:
        raise ProjectEnvironmentError(f"No fix journal '{journal_id}'.", "Available journals: " + ", ".join(reversed(journals)) + f" (or '{LATEST_JOURNAL}').")
    return journal_id


def _groups_of(manifest: Any, paths: Iterable[str]) -> list[list[str]]:
    """
        Groups of files restored together, read from a manifest: `groups` of version 2 (plan 28, C6); a manifest of
        version 1, or a damaged `groups`, has none (each file is restored alone).

        Parameters
        ----------
        manifest : Any
            The parsed manifest.
        paths : Iterable[str]
            Paths of its entries.

        Returns
        ----------
        list[list[str]]
            The groups.
    """
    raw: Any = manifest.get("groups") if isinstance(manifest, dict) else None
    if not isinstance(raw, list):
        return []
    groups: list[list[str]] = [[str(path) for path in group] for group in raw if isinstance(group, list)]
    return merge_groups(groups, paths)


def rollback(project_root: Path, project_directory: Path, journal_id: str) -> RollbackResult:
    """
        Restore the original files of a journal (plan 07, section 9). A file is restored only when its current
        content is exactly what the fix wrote; a file edited since is reported, never overwritten. The files of one
        multi-file fix (`groups` of the manifest, plan 28 C6) are restored all or none: when one of them is kept, the
        others are kept too, and a failed write puts back the files of its group already restored.

        Parameters
        ----------
        project_root : Path
            The project root.
        project_directory : Path
            The .JCCS directory of the project.
        journal_id : str
            An ID or "latest".

        Returns
        ----------
        RollbackResult
            What was restored or skipped.

        Raises
        ----------
        ProjectEnvironmentError
            No such journal, or an unreadable manifest.
    """
    resolved: str = _resolve(project_directory, journal_id)
    directory: Path = journals_directory(project_directory) / resolved
    try:
        manifest: Any = json.loads((directory / JOURNAL_MANIFEST_NAME).read_text(encoding="utf-8"))
        entries: list[dict[str, Any]] = list(manifest["files"])
    except (OSError, ValueError, KeyError, TypeError):
        raise ProjectEnvironmentError(f"The manifest of fix journal '{resolved}' is missing or damaged.") from None
    unchanged: list[str] = []
    skipped: dict[str, str] = {}
    pending: dict[str, tuple[Path, bytes, bytes]] = {}
    order: list[str] = []
    for entry in entries:
        path: str = str(entry.get("path", ""))
        order.append(path)
        relative: PurePosixPath = PurePosixPath(path)
        target: Path = project_root / path
        if not path or relative.is_absolute() or ".." in relative.parts or not inside(project_root, target):
            skipped[path] = "path outside the project"
            continue
        try:
            original: bytes = (directory / JOURNAL_ORIGINALS_DIRECTORY / path).read_bytes()
            current: bytes = target.read_bytes()
        except OSError as error:
            skipped[path] = error.strerror or "unreadable"
            continue
        digest: str = sha256_hex(current)
        if digest == entry.get("sha256_before") or current == original:
            unchanged.append(path)
        elif digest != entry.get("sha256_after"):
            skipped[path] = "modified since the fix"
        else:
            pending[path] = (target, original, current)
    groups: list[list[str]] = _groups_of(manifest, order)
    grouped: set[str] = {path for group in groups for path in group}
    for group in groups:
        blocking: str | None = next((path for path in group if path in skipped), None)
        if blocking is not None:
            for path in group:
                if path in pending:
                    del pending[path]
                    skipped[path] = GROUP_KEPT_REASON.format(path=blocking)
    restored: list[str] = []
    for members in [*groups, *([path] for path in order if path not in grouped)]:
        done: list[str] = []
        for path in members:
            if path not in pending:
                continue
            target, original, current = pending[path]
            problem: str | None = replace_file(target, original, expected=current)
            if problem is not None:
                skipped[path] = problem
                kept: list[str] = [back for back in done if replace_file(pending[back][0], pending[back][2]) is not None]
                for rest in members:
                    if rest in pending and rest != path and rest not in kept:
                        skipped[rest] = GROUP_KEPT_REASON.format(path=path)
                done = kept
                break
            done.append(path)
        restored.extend(done)
    restored_set: frozenset[str] = frozenset(restored)
    return RollbackResult(resolved, tuple(path for path in order if path in restored_set), tuple(unchanged),
                          tuple((path, skipped[path]) for path in order if path in skipped))
