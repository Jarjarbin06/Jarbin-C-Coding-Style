import subprocess
from collections.abc import Mapping
from pathlib import Path

from sources.constants import GIT_TIMEOUT
from sources.errors.environment import ProjectEnvironmentError
from sources.utils.git import git_run


# `--changed-only` value selecting the files staged in the index (git hooks).
STAGED_REF: str = ":staged"

# Changes kept: added, copied, modified, renamed (reported under the new path); deletions are not files to check.
DIFF_FILTER: str = "--diff-filter=ACMR"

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
        raise ProjectEnvironmentError(f"'{directory}' is not inside a git work tree ({error.args[0]})", "--changed-only only works in a git repository.") from None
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
