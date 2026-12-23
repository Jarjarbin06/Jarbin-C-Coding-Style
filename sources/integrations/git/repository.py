import re
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from sources.constants import GIT_TIMEOUT, STAGED_REF
from sources.errors.environment import ProjectEnvironmentError
from sources.utils.git import git_run


# Changes kept: added, copied, modified, renamed (reported under the new path); deletions are not files to check.
DIFF_FILTER: str = "--diff-filter=ACMR"

# Hunk header of a unified diff: the start line and the line count of the new side (`+c,d`; `d` absent means 1).
HUNK_HEADER: re.Pattern[str] = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")

def run_git(directory: Path, *arguments: str, environment: Mapping[str, str] | None = None, timeout: float = GIT_TIMEOUT) -> bytes:
    """
        Run git with an argument list (never through a shell), a timeout and a sanitised environment.

        Parameters
        ----------
        directory : Path
            Directory git runs in.
        *arguments : str
            git arguments.
        environment : Mapping[str, str] | None
            Process environment (default: os.environ).
        timeout : float
            Seconds before git is stopped (default GIT_TIMEOUT).

        Returns
        ----------
        bytes
            Standard output.

        Raises
        ----------
        ProjectEnvironmentError
            git is missing, timed out or failed.
    """
    try:
        completed: subprocess.CompletedProcess[bytes] = git_run(directory, *arguments, environment=environment, timeout=timeout)
    except FileNotFoundError:
        raise ProjectEnvironmentError("git is not installed.", "--changed-only needs the git executable.") from None
    except subprocess.TimeoutExpired:
        raise ProjectEnvironmentError(f"git {arguments[0]} timed out after {timeout:g} s.") from None
    except OSError as error:
        raise ProjectEnvironmentError(f"Cannot run git: {error.strerror}.") from None
    if completed.returncode != 0:
        lines: list[str] = [line.strip() for line in completed.stderr.decode("utf-8", "replace").splitlines() if line.strip()]
        primary: list[str] = [line for line in lines if line.startswith(("fatal:", "error:"))]
        message: str = (primary or lines or [f"exit {completed.returncode}"])[0]
        raise ProjectEnvironmentError(f"git {arguments[0]} failed: {message}")
    return completed.stdout


def _paths(output: bytes) -> list[str]:
    """
        Paths of a NUL-separated git output.

        Parameters
        ----------
        output : bytes
            git output (`-z`).

        Returns
        ----------
        list[str]
            The paths.
    """
    return [item for item in output.decode("utf-8", "surrogateescape").split("\0") if item]


def repository_root(directory: Path, environment: Mapping[str, str] | None = None) -> Path:
    """
        Top-level directory of the git work tree containing a directory.

        Parameters
        ----------
        directory : Path
            A directory.
        environment : Mapping[str, str] | None
            Process environment.

        Returns
        ----------
        Path
            The work tree root.

        Raises
        ----------
        ProjectEnvironmentError
            git is missing, or the directory is not in a work tree.
    """
    try:
        output: bytes = run_git(directory, "rev-parse", "--show-toplevel", environment=environment)
    except ProjectEnvironmentError as error:
        raise ProjectEnvironmentError(f"'{directory}' is not inside a git work tree ({error.args[0]})", "--changed-only and --changed-lines only work in a git repository.") from None
    return Path(output.decode("utf-8", "surrogateescape").strip())


def verify_ref(root: Path, ref: str, environment: Mapping[str, str] | None = None) -> str:
    """
        Commit a ref names, checked without letting a ref that starts with `-` act as an option.

        Parameters
        ----------
        root : Path
            Work tree root.
        ref : str
            A branch, tag, SHA or expression.
        environment : Mapping[str, str] | None
            Process environment.

        Returns
        ----------
        str
            The commit SHA.

        Raises
        ----------
        ProjectEnvironmentError
            Unknown ref (with the shallow-clone remediation when relevant).
    """
    try:
        return run_git(root, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{ref}^{{commit}}", environment=environment).decode().strip()
    except ProjectEnvironmentError:
        pass
    shallow: bool = False
    try:
        shallow = run_git(root, "rev-parse", "--is-shallow-repository", environment=environment).decode().strip() == "true"
    except ProjectEnvironmentError:
        pass
    hint: str = f"Fetch it first: git fetch origin {ref}"
    if shallow:
        hint = f"This is a shallow clone: fetch the history (actions/checkout with fetch-depth: 0) or run git fetch origin {ref}."
    raise ProjectEnvironmentError(f"Unknown git ref '{ref}'.", hint)


def changed_files(directory: Path, ref: str, environment: Mapping[str, str] | None = None) -> list[Path]:
    """
        Files changed for `--changed-only` (plan 10, section 3), as absolute paths:
        - `:staged`: files staged in the index;
        - a ref: files changed between the merge base of the ref and HEAD, plus staged and unstaged changes and
          untracked files (not ignored).
        Deleted files are left out, renamed files appear under their new path, submodules are ignored.

        Parameters
        ----------
        directory : Path
            A directory inside the work tree.
        ref : str
            `:staged` or a git ref.
        environment : Mapping[str, str] | None
            Process environment.

        Returns
        ----------
        list[Path]
            The files, sorted.

        Raises
        ----------
        ProjectEnvironmentError
            No git, not a work tree, or unknown ref.
    """
    root: Path = repository_root(directory, environment)
    names: set[str] = set()
    if ref == STAGED_REF:
        names.update(_paths(run_git(root, "diff", "--cached", "--name-only", "-z", DIFF_FILTER, "--ignore-submodules", environment=environment)))
    else:
        commit: str = verify_ref(root, ref, environment)
        names.update(_paths(run_git(root, "diff", "--name-only", "-z", DIFF_FILTER, "--ignore-submodules", f"{commit}...HEAD", "--", environment=environment)))
        names.update(_paths(run_git(root, "diff", "--name-only", "-z", DIFF_FILTER, "--ignore-submodules", "HEAD", "--", environment=environment)))
        names.update(_paths(run_git(root, "ls-files", "-z", "--others", "--exclude-standard", environment=environment)))
    return sorted(root / name for name in names)


@dataclass(frozen=True, slots=True)
class ChangedLines:
    """
        Lines added or changed since a ref, for `check --changed-lines` (plan 32, TEAM-02).
        (dataclass)

        Attributes
        ----------
        root : Path
            Work tree root the paths are relative to.
        lines : Mapping[str, frozenset[int]]
            1-based lines added or changed in each file (new path of a renamed file).
        new_files : frozenset[str]
            Files added since the ref (every line counts), untracked files included.
    """

    root: Path
    lines: Mapping[str, frozenset[int]]
    new_files: frozenset[str]


def _unquote(text: str) -> str:
    """
        Path of a `+++`/`---` diff header line: without its `a/` or `b/` prefix, and decoded when git quoted it.

        Parameters
        ----------
        text : str
            The header text after `+++ ` or `--- `.

        Returns
        ----------
        str
            The path, or "" for `/dev/null`.
    """
    text = text.rstrip("\t")
    if text.startswith('"') and text.endswith('"'):
        text = text[1:-1].encode("latin-1", "backslashreplace").decode("unicode_escape").encode("latin-1", "surrogateescape").decode("utf-8", "surrogateescape")
    if text == "/dev/null":
        return ""
    return text[2:] if text[:2] in ("a/", "b/") else text


def parse_unified_zero(output: str) -> tuple[dict[str, set[int]], set[str]]:
    """
        Added and changed lines of a `git diff -U0` output: the `+c,d` range of each hunk in the new file, and the
        files whose old side is `/dev/null`.

        Parameters
        ----------
        output : str
            The diff.

        Returns
        ----------
        tuple[dict[str, set[int]], set[str]]
            Lines by path, and the new files.
    """
    lines: dict[str, set[int]] = {}
    new_files: set[str] = set()
    old: str = ""
    current: str = ""
    for row in output.splitlines():
        if row.startswith("--- "):
            old = _unquote(row[4:])
        elif row.startswith("+++ "):
            current = _unquote(row[4:])
            if current and not old:
                new_files.add(current)
        elif row.startswith("@@ ") and current:
            match: re.Match[str] | None = HUNK_HEADER.match(row)
            if match is None:
                continue
            start: int = int(match.group(1))
            count: int = int(match.group(2)) if match.group(2) is not None else 1
            lines.setdefault(current, set()).update(range(start, start + count))
    return lines, new_files


def staged_contents(directory: Path, environment: Mapping[str, str] | None = None) -> dict[Path, bytes]:
    """
        Index version of every staged file that is added, copied, modified or renamed (`git show :<path>`), so that
        `:staged` checks what the commit will hold, not the work tree (plan 37, HARDEN-11).

        Parameters
        ----------
        directory : Path
            A directory inside the work tree.
        environment : Mapping[str, str] | None
            Process environment.

        Returns
        ----------
        dict[Path, bytes]
            Content by absolute path.

        Raises
        ----------
        ProjectEnvironmentError
            No git, or not a work tree.
    """
    root: Path = repository_root(directory, environment)
    names: list[str] = _paths(run_git(root, "diff", "--cached", "--name-only", "-z", "--diff-filter=ACMR", "--ignore-submodules", environment=environment))
    return {root / name: run_git(root, "show", f":{name}", environment=environment) for name in names}


def changed_lines(directory: Path, ref: str, environment: Mapping[str, str] | None = None) -> ChangedLines:
    """
        Lines changed for `--changed-lines` (plan 32, TEAM-02), with renames followed (`-M`):
        - `:staged`: the index against HEAD;
        - a ref: the work tree against the merge base of the ref and HEAD (committed, staged and unstaged changes),
          plus the untracked files (not ignored), which are new.

        Parameters
        ----------
        directory : Path
            A directory inside the work tree.
        ref : str
            `:staged` or a git ref.
        environment : Mapping[str, str] | None
            Process environment.

        Returns
        ----------
        ChangedLines
            The lines.

        Raises
        ----------
        ProjectEnvironmentError
            No git, not a work tree, or unknown ref.
    """
    root: Path = repository_root(directory, environment)
    options: tuple[str, ...] = ("-c", "core.quotePath=false", "diff", "-U0", "-M", "--no-color", "--no-ext-diff", "--src-prefix=a/", "--dst-prefix=b/",
                                DIFF_FILTER, "--ignore-submodules")
    if ref == STAGED_REF:
        output: bytes = run_git(root, *options, "--cached", environment=environment)
        untracked: list[str] = []
    else:
        commit: str = verify_ref(root, ref, environment)
        base: str = run_git(root, "merge-base", commit, "HEAD", environment=environment).decode().strip()
        output = run_git(root, *options, base, "--", environment=environment)
        untracked = _paths(run_git(root, "ls-files", "-z", "--others", "--exclude-standard", environment=environment))
    lines, new_files = parse_unified_zero(output.decode("utf-8", "surrogateescape"))
    new_files.update(untracked)
    return ChangedLines(root, MappingProxyType({path: frozenset(numbers) for path, numbers in lines.items()}), frozenset(new_files))
