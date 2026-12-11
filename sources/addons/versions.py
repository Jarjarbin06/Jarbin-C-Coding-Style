import re
from dataclasses import dataclass

from sources.errors.addons import AddonLoadError


# Version numbers JCCS compares: a PEP 440 release with optional pre, post and dev parts (`1.2`, `1.0rc1`,
# `2.0.post1`, `1.1.dev3`); local versions (`+abc`) are ignored when comparing.
VERSION_PATTERN: re.Pattern[str] = re.compile(
    r"v?(?P<release>[0-9]+(\.[0-9]+)*)"
    r"(?:[-_.]?(?P<pre>a|alpha|b|beta|rc|c|pre|preview)[-_.]?(?P<pre_number>[0-9]*))?"
    r"(?:[-_.]?(?:post|rev|r)[-_.]?(?P<post>[0-9]*))?"
    r"(?:[-_.]?dev[-_.]?(?P<dev>[0-9]*))?"
    r"(?:\+[a-z0-9]+([-_.][a-z0-9]+)*)?",
    re.IGNORECASE,
)

# Order of the pre-release labels, normalised.
PRE_LABELS: dict[str, int] = {"a": 0, "alpha": 0, "b": 1, "beta": 1, "rc": 2, "c": 2, "pre": 2, "preview": 2}

# One specifier of a requirement: an operator and a version (with `.*` for `==` and `!=`).
SPECIFIER_PATTERN: re.Pattern[str] = re.compile(r"\s*(?P<operator>==|!=|<=|>=|<|>|~=)\s*(?P<version>[0-9A-Za-z.*+!_-]+)\s*")

# One requirement: an addon name and an optional list of specifiers (`python`, `cpp>=1.0,<2`).
REQUIREMENT_PATTERN: re.Pattern[str] = re.compile(r"\s*(?P<name>[a-z][a-z0-9]*(-[a-z0-9]+)*)\s*(?P<specifiers>[<>=!~].*)?")


@dataclass(frozen=True, slots=True, order=True)
class Version:
    """
        A comparable version number (PEP 440 subset).
        (dataclass)

        Attributes
        ----------
        key : tuple
            Sort key: release (trailing zeros dropped), pre-release, post-release, development release.
        text : str
            The version as written.
    """

    key: tuple
    text: str

    @property
    def release(self) -> tuple[int, ...]:
        """
            Release numbers, trailing zeros dropped.

            Returns
            ----------
            tuple[int, ...]
                The numbers.
        """
        return self.key[0]

    def __str__(self) -> str:
        """
            The version as written.

            Returns
            ----------
            str
                The text.
        """
        return self.text


def parse_version(text: str) -> Version | None:
    """
        Parse a version number.

        Parameters
        ----------
        text : str
            The version (`1.2.0`, `1.0rc1`).

        Returns
        ----------
        Version | None
            The version, or None when it is not a PEP 440 version.
    """
    match: re.Match[str] | None = VERSION_PATTERN.fullmatch(text.strip())
    if match is None:
        return None
    release: list[int] = [int(part) for part in match.group("release").split(".")]
    while len(release) > 1 and release[-1] == 0:
        release.pop()
    pre_label: str | None = match.group("pre")
    dev: str | None = match.group("dev")
    post: str | None = match.group("post")
    pre: tuple[int, int]
    if pre_label is not None:
        pre = (PRE_LABELS[pre_label.lower()], int(match.group("pre_number") or 0))
    elif dev is not None and post is None:
        pre = (-1, 0)
    else:
        pre = (3, 0)
    post_key: int = -1 if post is None else int(post or 0)
    dev_key: float = float("inf") if dev is None else int(dev or 0)
    return Version((tuple(release), pre, post_key, dev_key), text.strip())


@dataclass(frozen=True, slots=True)
class Specifier:
    """
        One version constraint (`>=1.0`, `==1.*`, `~=1.4`).
        (dataclass)

        Attributes
        ----------
        operator : str
            The operator.
        version : str
            The version as written (may end with `.*` for `==` and `!=`).
    """

    operator: str
    version: str

    def __str__(self) -> str:
        """
            The constraint as written, normalised.

            Returns
            ----------
            str
                `<operator><version>`.
        """
        return f"{self.operator}{self.version}"

    def contains(self, version: Version) -> bool:
        """
            Whether a version satisfies the constraint.

            Parameters
            ----------
            version : Version
                The version.

            Returns
            ----------
            bool
                True when it does.
        """
        if self.version.endswith(".*"):
            prefix: tuple[int, ...] = tuple(int(part) for part in self.version[:-2].split("."))
            padded: tuple[int, ...] = version.release + (0,) * max(0, len(prefix) - len(version.release))
            same: bool = padded[:len(prefix)] == prefix
            return same if self.operator == "==" else not same
        bound: Version | None = parse_version(self.version)
        if bound is None:
            return False
        if self.operator == "==":
            return version.key == bound.key
        if self.operator == "!=":
            return version.key != bound.key
        if self.operator == ">=":
            return version.key >= bound.key
        if self.operator == "<=":
            return version.key <= bound.key
        if self.operator == ">":
            return version.key > bound.key
        if self.operator == "<":
            return version.key < bound.key
        upper: tuple[int, ...] = bound.release[:-1] if len(bound.release) > 1 else bound.release
        ceiling: tuple[int, ...] = upper[:-1] + (upper[-1] + 1,)
        return version.key >= bound.key and version.release < ceiling


@dataclass(frozen=True, slots=True)
class Requirement:
    """
        An addon name with its version constraints, as written in `[addons] enable` or a manifest `requires`.
        (dataclass)

        Attributes
        ----------
        name : str
            Addon name.
        specifiers : tuple[Specifier, ...]
            Constraints (none: any version).
    """

    name: str
    specifiers: tuple[Specifier, ...] = ()

    def __str__(self) -> str:
        """
            The requirement, normalised (`cpp>=1.0,<2`).

            Returns
            ----------
            str
                The text.
        """
        return self.name + ",".join(str(specifier) for specifier in self.specifiers)

    @property
    def constraint(self) -> str:
        """
            The constraints alone (`>=1.0,<2`), or "" for any version.

            Returns
            ----------
            str
                The text.
        """
        return ",".join(str(specifier) for specifier in self.specifiers)

    def accepts(self, version: str) -> bool:
        """
            Whether a version satisfies every constraint.

            Parameters
            ----------
            version : str
                The installed version.

            Returns
            ----------
            bool
                True when it does (always for a requirement without constraint).
        """
        if not self.specifiers:
            return True
        parsed: Version | None = parse_version(version)
        return parsed is not None and all(specifier.contains(parsed) for specifier in self.specifiers)


def parse_requirement(text: str, *, owner: str = "requirement") -> Requirement:
    """
        Parse `<addon>` or `<addon><specifiers>`.

        Parameters
        ----------
        text : str
            The requirement.
        owner : str
            Where it was written, for the message.

        Returns
        ----------
        Requirement
            The requirement.

        Raises
        ----------
        AddonLoadError
            The text is not a requirement.
    """
    match: re.Match[str] | None = REQUIREMENT_PATTERN.fullmatch(text)
    hint: str = "Write an addon name, optionally with PEP 440 constraints: python, cpp>=1.0,<2."
    if match is None:
        raise AddonLoadError(f"{owner}: '{text.strip()}' is not an addon requirement.", hint)
    specifiers: list[Specifier] = []
    for part in (match.group("specifiers") or "").split(",") if match.group("specifiers") else []:
        found: re.Match[str] | None = SPECIFIER_PATTERN.fullmatch(part)
        if found is None:
            raise AddonLoadError(f"{owner}: '{part.strip()}' is not a version constraint.", hint)
        version: str = found.group("version")
        operator: str = found.group("operator")
        wildcard: bool = version.endswith(".*")
        if wildcard and operator not in ("==", "!="):
            raise AddonLoadError(f"{owner}: '{part.strip()}' uses '.*' with {operator}.", "Only == and != accept a '.*' version.")
        valid: bool = re.fullmatch(r"[0-9]+(\.[0-9]+)*", version[:-2]) is not None if wildcard else parse_version(version) is not None
        if not valid or (operator == "~=" and "." not in version):
            raise AddonLoadError(f"{owner}: '{part.strip()}' is not a version constraint.", hint)
        specifiers.append(Specifier(operator, version))
    return Requirement(match.group("name"), tuple(specifiers))
