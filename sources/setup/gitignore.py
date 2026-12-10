from collections.abc import Callable
from pathlib import PurePosixPath

from sources.constants import LOG_DIRECTORY_NAME, PROJECT_DIRECTORY_NAME, STATUS_FILE_NAME


# Comment written above the lines `jccs init` adds to the root `.gitignore` (plan 16, section 3.9).
ROOT_GITIGNORE_COMMENT: str = "# JCCS local state (jccs init)"


def root_gitignore_lines(cache_dir: str) -> list[str]:
    """
        Lines `jccs init` wants in the root `.gitignore`: the cache, the logs and the status file of `.JCCS`, and the
        cache directory of the configuration when it is elsewhere.

        Parameters
        ----------
        cache_dir : str
            `[jccs] cache_dir` of the configuration, relative to the root.

        Returns
        ----------
        list[str]
            The lines, in order.
    """
    lines: list[str] = [f"{PROJECT_DIRECTORY_NAME}/cache/", f"{PROJECT_DIRECTORY_NAME}/{LOG_DIRECTORY_NAME}/", f"{PROJECT_DIRECTORY_NAME}/{STATUS_FILE_NAME}"]
    cache: str = PurePosixPath(cache_dir).as_posix().removeprefix("./").rstrip("/")
    if cache and not cache.startswith("/") and not cache.startswith(f"{PROJECT_DIRECTORY_NAME}/") and cache != PROJECT_DIRECTORY_NAME:
        lines.append(cache + "/")
    return lines


def missing_lines(current: str, wanted: list[str], ignored: Callable[[str], bool]) -> list[str]:
    """
        Lines of `wanted` that the root `.gitignore` lacks: neither written in it (exact match once stripped) nor
        already ignored by git.

        Parameters
        ----------
        current : str
            Current content of the file ("" when absent).
        wanted : list[str]
            Lines wanted.
        ignored : Callable[[str], bool]
            Whether git already ignores a path.

        Returns
        ----------
        list[str]
            The lines to add.
    """
    present: set[str] = {line.strip() for line in current.splitlines()}
    return [line for line in wanted if line not in present and not ignored(line.rstrip("/") + ("/x" if line.endswith("/") else ""))]


def appended_text(current: str, lines: list[str]) -> str:
    """
        Content of the root `.gitignore` once the lines are added under the JCCS comment.

        Parameters
        ----------
        current : str
            Current content ("" when absent).
        lines : list[str]
            Lines to add.

        Returns
        ----------
        str
            The new content.
    """
    head: str = current if not current or current.endswith("\n") else current + "\n"
    separator: str = "\n" if head.strip() else ""
    comment: list[str] = [] if ROOT_GITIGNORE_COMMENT in current else [ROOT_GITIGNORE_COMMENT]
    return head + separator + "\n".join([*comment, *lines]) + "\n"
