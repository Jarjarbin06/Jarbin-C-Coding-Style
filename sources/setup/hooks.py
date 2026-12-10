import re
from collections.abc import Mapping
from pathlib import Path

from sources.constants import HOOK_MARKER, PROGRAM_VERSION
from sources.errors.environment import ProjectEnvironmentError


# Version of the git hook script; written after HOOK_MARKER (`# jccs-hook: 1`).
HOOK_VERSION: int = 1

# Seconds before a git call of `jccs init` is stopped.
GIT_SETUP_TIMEOUT: float = 5.0

# A word the shell reads as is, without quotes.
PLAIN_WORD: re.Pattern[str] = re.compile(r"[A-Za-z0-9_./-]+")

# State of an existing hook file, compared with the script `init` would write (plan 16, section 3.5).
HOOK_ABSENT: str = "absent"
HOOK_SAME: str = "same"
HOOK_OWNED: str = "owned"
HOOK_FOREIGN: str = "foreign"


def shell_quote(text: str) -> str:
    """
        Quote a text for POSIX shells (single quotes).

        Parameters
        ----------
        text : str
            The text.

        Returns
        ----------
        str
            The quoted text.
    """
    return "'" + text.replace("'", "'\\''") + "'"


def shell_word(text: str) -> str:
    """
        A text as one shell word: as is when it holds only plain characters, else single-quoted.

        Parameters
        ----------
        text : str
            The text.

        Returns
        ----------
        str
            The word.
    """
    return text if PLAIN_WORD.fullmatch(text) else shell_quote(text)


def render_git_hook(subdirectory: str | None, cache_dir: str) -> str:
    """
        Script of the `pre-commit` git hook (plan 16, section 3.5): fails closed when `jccs` is missing, changes to
        the JCCS root when it is a subdirectory of the work tree, and checks the staged files with the cache on.

        Parameters
        ----------
        subdirectory : str | None
            JCCS root relative to the top of the work tree, or None when it is the top.
        cache_dir : str
            Result cache directory of the project, relative to its root.

        Returns
        ----------
        str
            The script.
    """
    lines: list[str] = [
        "#!/bin/sh",
        f"{HOOK_MARKER} {HOOK_VERSION} (installed by jccs init {PROGRAM_VERSION}; checked by jccs doctor)",
        "# Checks the staged C files with JCCS. Skip it once with: git commit --no-verify",
        "if ! command -v jccs >/dev/null 2>&1; then",
        "    echo \"jccs pre-commit hook: jccs is not on PATH; install it or commit with --no-verify\" >&2",
        "    exit 1",
        "fi",
    ]
    if subdirectory:
        lines.append(f"cd -- {shell_quote(subdirectory)} || exit 1")
    lines.append(f"exec jccs check --changed-only :staged --ci --cache {shell_word(cache_dir)}")
    return "\n".join(lines) + "\n"


def hook_state(path: Path, wanted: str) -> str:
    """
        State of an existing hook file.

        Parameters
        ----------
        path : Path
            The hook file.
        wanted : str
            Script `init` would write.

        Returns
        ----------
        str
            HOOK_ABSENT, HOOK_SAME, HOOK_OWNED (a JCCS hook of another content) or HOOK_FOREIGN.
    """
    if not path.exists():
        return HOOK_ABSENT
    try:
        text: str = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return HOOK_FOREIGN
    if text == wanted:
        return HOOK_SAME
    return HOOK_OWNED if HOOK_MARKER in text else HOOK_FOREIGN


def git_top_level(root: Path, env: Mapping[str, str]) -> Path | None:
    """
        Top of the git work tree holding a directory.

        Parameters
        ----------
        root : Path
            The directory.
        env : Mapping[str, str]
            Environment of git.

        Returns
        ----------
        Path | None
            The top directory (resolved), or None outside a work tree or without git.
    """
    from sources.utils.git import git_run

    try:
        completed = git_run(root, "rev-parse", "--show-toplevel", environment=env, timeout=GIT_SETUP_TIMEOUT)
    except Exception:  # noqa: BLE001 - git missing or stuck: no work tree can be found
        return None
    if completed.returncode != 0:
        return None
    text: str = completed.stdout.decode("utf-8", "replace").strip()
    return Path(text).resolve() if text else None


def git_hook_path(root: Path, env: Mapping[str, str]) -> Path:
    """
        File of the `pre-commit` git hook, as git resolves it (linked worktrees, `core.hooksPath`; SETUP-21).

        Parameters
        ----------
        root : Path
            JCCS root, inside a work tree.
        env : Mapping[str, str]
            Environment of git.

        Returns
        ----------
        Path
            The hook file (absolute).

        Raises
        ----------
        ProjectEnvironmentError
            git cannot tell.
    """
    from sources.utils.git import git_run

    try:
        completed = git_run(root, "rev-parse", "--git-path", "hooks/pre-commit", environment=env, timeout=GIT_SETUP_TIMEOUT)
    except Exception as error:  # noqa: BLE001 - reported as an environment error
        raise ProjectEnvironmentError(f"Cannot run git to find the hooks directory: {error}.") from None
    text: str = completed.stdout.decode("utf-8", "replace").strip()
    if completed.returncode != 0 or not text:
        raise ProjectEnvironmentError("git cannot tell where the pre-commit hook goes.", completed.stderr.decode("utf-8", "replace").strip() or None)
    return (root / text).resolve()


def git_ignores(root: Path, relative: str, env: Mapping[str, str], skipped_source: str | None = None) -> bool:
    """
        Whether git ignores a path (`git check-ignore -v`), optionally not counting the rules of one ignore file.

        Parameters
        ----------
        root : Path
            Directory inside the work tree.
        relative : str
            Path relative to it.
        env : Mapping[str, str]
            Environment of git.
        skipped_source : str | None
            Ignore file whose rules do not count (`.JCCS/.gitignore`), as a path suffix; None counts every rule.

        Returns
        ----------
        bool
            True when ignored by a counted rule; False when not, or when git cannot tell.
    """
    from sources.utils.git import git_run

    try:
        completed = git_run(root, "check-ignore", "-v", "--", relative, environment=env, timeout=GIT_SETUP_TIMEOUT)
    except Exception:  # noqa: BLE001 - git cannot tell: the line is added
        return False
    if completed.returncode != 0:
        return False
    source: str = completed.stdout.decode("utf-8", "replace").split("\t", 1)[0].rsplit(":", 2)[0]
    return skipped_source is None or not source.endswith(skipped_source)
