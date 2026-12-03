import json
import re
import secrets
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from sources.constants import PROGRAM_NAME, PROGRAM_VERSION
from sources.errors.exceptions import ProjectEnvironmentError
from sources.fixers.writer import inside, replace_file, sha256_hex


# Directory of the fix journals, inside the project directory (.JCCS).
JOURNAL_DIRECTORY: str = "fix-journal"

# Number of journals kept; older ones are deleted when a new one is created (plan 07, FIX-05).
JOURNAL_RETENTION: int = 5

# `--rollback` value meaning the most recent journal.
LATEST_JOURNAL: str = "latest"

# Name of a journal directory: UTC timestamp and a short random suffix.
JOURNAL_ID_PATTERN: re.Pattern[str] = re.compile(r"^\d{8}T\d{6}Z-[0-9a-f]{6}$")

# Manifest file of a journal.
MANIFEST_NAME: str = "manifest.json"

# Directory holding the original files inside a journal.
ORIGINALS_DIRECTORY: str = "originals"

# Version of the manifest format.
MANIFEST_VERSION: int = 1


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


def create_journal(project_directory: Path, files: list[JournalFile], *, now: datetime | None = None, retention: int = JOURNAL_RETENTION) -> str:
    """
        Save the original files before a fixing run writes anything (plan 07, section 9): a copy of each file
        and a manifest with the SHA-256 before and after. Older journals beyond the retention are deleted first.

        Parameters
        ----------
        project_directory : Path
            The .JCCS directory of the project.
        files : list[JournalFile]
            Files about to be rewritten.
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
    }
    try:
        for item in sorted(files, key=lambda entry: entry.path):
            copy: Path = directory / ORIGINALS_DIRECTORY / item.path
            copy.parent.mkdir(parents=True, exist_ok=True)
            copy.write_bytes(item.original)
            manifest["files"].append({
                "path": item.path,
                "sha256_before": sha256_hex(item.original),
                "sha256_after": sha256_hex(item.fixed),
                "rules": sorted(set(item.rules)),
            })
        temporary: Path = directory / f".{MANIFEST_NAME}.tmp"
        temporary.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        temporary.replace(directory / MANIFEST_NAME)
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


def rollback(project_root: Path, project_directory: Path, journal_id: str) -> RollbackResult:
    """
        Restore the original files of a journal (plan 07, section 9). A file is restored only when its current
        content is exactly what the fix wrote; a file edited since is reported, never overwritten.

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
        manifest: Any = json.loads((directory / MANIFEST_NAME).read_text(encoding="utf-8"))
        entries: list[dict[str, Any]] = list(manifest["files"])
    except (OSError, ValueError, KeyError, TypeError):
        raise ProjectEnvironmentError(f"The manifest of fix journal '{resolved}' is missing or damaged.") from None
    restored: list[str] = []
    unchanged: list[str] = []
    skipped: list[tuple[str, str]] = []
    for entry in entries:
        path: str = str(entry.get("path", ""))
        relative: PurePosixPath = PurePosixPath(path)
        target: Path = project_root / path
        if not path or relative.is_absolute() or ".." in relative.parts or not inside(project_root, target):
            skipped.append((path, "path outside the project"))
            continue
        try:
            original: bytes = (directory / ORIGINALS_DIRECTORY / path).read_bytes()
            current: bytes = target.read_bytes()
        except OSError as error:
            skipped.append((path, error.strerror or "unreadable"))
            continue
        digest: str = sha256_hex(current)
        if digest == entry.get("sha256_before") or current == original:
            unchanged.append(path)
        elif digest != entry.get("sha256_after"):
            skipped.append((path, "modified since the fix"))
        else:
            problem: str | None = replace_file(target, original, expected=current)
            if problem is None:
                restored.append(path)
            else:
                skipped.append((path, problem))
    return RollbackResult(resolved, tuple(restored), tuple(unchanged), tuple(skipped))
