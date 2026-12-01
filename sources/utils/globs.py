import re
from collections.abc import Iterable
from functools import lru_cache


@lru_cache(maxsize=512)
def compile_glob(pattern: str) -> re.Pattern[str]:
    """
        Compile a path glob into a regular expression. `**` matches any number of directories, `*` and `?`
        never cross a `/`. A pattern without `/` matches the file name or any directory name of the path
        (like `.gitignore`); a pattern ending with `/` or `/**` matches everything below that directory.

        Parameters
        ----------
        pattern : str
            The glob, with POSIX separators.

        Returns
        ----------
        re.Pattern[str]
            The compiled pattern, to be matched against the whole relative POSIX path.
    """
    anchored: bool = "/" in pattern.rstrip("/")
    body: str = pattern.strip("/")
    if pattern.endswith("/"):
        body += "/**"
    parts: list[str] = []
    index: int = 0
    while index < len(body):
        char: str = body[index]
        if body.startswith("**/", index):
            parts.append("(?:.*/)?")
            index += 3
        elif body.startswith("**", index):
            parts.append(".*")
            index += 2
        elif char == "*":
            parts.append("[^/]*")
            index += 1
        elif char == "?":
            parts.append("[^/]")
            index += 1
        elif char == "[":
            end: int = body.find("]", index + 1)
            if end == -1:
                parts.append(re.escape(char))
                index += 1
            else:
                content: str = body[index + 1:end].replace("\\", "\\\\")
                if content.startswith("!"):
                    content = "^" + content[1:]
                parts.append(f"[{content}]")
                index = end + 1
        else:
            parts.append(re.escape(char))
            index += 1
    regex: str = "".join(parts)
    if anchored:
        return re.compile(f"{regex}(?:/.*)?")
    return re.compile(f"(?:.*/)?{regex}(?:/.*)?")


def match_glob(path: str, pattern: str) -> bool:
    """
        Whether a relative POSIX path matches a glob (see compile_glob).

        Parameters
        ----------
        path : str
            Relative POSIX path.
        pattern : str
            The glob.

        Returns
        ----------
        bool
            True on a match.
    """
    return compile_glob(pattern).fullmatch(path) is not None


def match_any_glob(path: str, patterns: Iterable[str]) -> bool:
    """
        Whether a relative POSIX path matches at least one glob.

        Parameters
        ----------
        path : str
            Relative POSIX path.
        patterns : Iterable[str]
            The globs.

        Returns
        ----------
        bool
            True when one glob matches.
    """
    return any(match_glob(path, pattern) for pattern in patterns)
