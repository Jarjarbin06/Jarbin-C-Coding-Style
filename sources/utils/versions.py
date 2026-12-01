import re


# Version constraint: optional comparison operator followed by a dotted version, e.g. ">=2.1".
CONSTRAINT_PATTERN: re.Pattern[str] = re.compile(r"(>=|<=|==|!=|>|<)?\s*(\d+(?:\.\d+)*)")


def parse_version(text: str) -> tuple[int, ...]:
    """
        Parse a dotted version ("2.0.1") into a comparable tuple.

        Parameters
        ----------
        text : str
            The version.

        Returns
        ----------
        tuple[int, ...]
            The version numbers.

        Raises
        ----------
        ValueError
            The text is not a dotted version.
    """
    if not re.fullmatch(r"\d+(?:\.\d+)*", text.strip()):
        raise ValueError(f"'{text}' is not a version (expected digits separated by dots)")
    return tuple(int(part) for part in text.strip().split("."))


def _pad(version: tuple[int, ...], length: int) -> tuple[int, ...]:
    """
        Pad a version with zeros so that "2.1" equals "2.1.0".

        Parameters
        ----------
        version : tuple[int, ...]
            The version.
        length : int
            Target length.

        Returns
        ----------
        tuple[int, ...]
            The padded version.
    """
    return version + (0,) * (length - len(version))


def check_constraint(constraint: str, version: str) -> bool:
    """
        Whether a version satisfies a comma-separated list of constraints (">=2.1, <3").

        Parameters
        ----------
        constraint : str
            The constraints; a bare version means ">=".
        version : str
            The version to test.

        Returns
        ----------
        bool
            True when every constraint is satisfied.

        Raises
        ----------
        ValueError
            A constraint is malformed.
    """
    current: tuple[int, ...] = parse_version(version)
    for part in (item.strip() for item in constraint.split(",") if item.strip()):
        match: re.Match[str] | None = CONSTRAINT_PATTERN.fullmatch(part)
        if match is None:
            raise ValueError(f"'{part}' is not a version constraint (e.g. '>=2.1')")
        operator: str = match.group(1) or ">="
        wanted: tuple[int, ...] = parse_version(match.group(2))
        length: int = max(len(current), len(wanted))
        left, right = _pad(current, length), _pad(wanted, length)
        results: dict[str, bool] = {
            ">=": left >= right, "<=": left <= right, "==": left == right,
            "!=": left != right, ">": left > right, "<": left < right,
        }
        if not results[operator]:
            return False
    return True
