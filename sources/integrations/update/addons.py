import importlib.metadata
import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from sources.constants import DISTRIBUTION_NAME


# Entry point group of the addon manifests (plan 18, section 3.1); a distribution is an addon when it registers one.
ADDON_ENTRY_POINT_GROUP: str = "jccs.addons"

# Characters of a distribution name that PEP 503 normalises to `-`.
NAME_SEPARATORS: re.Pattern[str] = re.compile(r"[-_.]+")

# Start of the version specifiers in a `Requires-Dist` value (after the name and its extras).
SPECIFIER_START: re.Pattern[str] = re.compile(r"[<>=!~]")

# Line of the release notes (the CHANGELOG.md section of the release) that states the addon API it provides
# (`Addon API: 1.2`, or `jccs_api 1.2`; plan 18 section 8). Optional: without it, the major follows the JCCS major.
API_NOTES_LINE: re.Pattern[str] = re.compile(r"^\s*(?:[-*]\s*)?(?:addon api|jccs_api)\s*[:=]?\s*v?(\d+)(?:\.(\d+))?\s*\.?\s*$", re.IGNORECASE | re.MULTILINE)

# JCCS major version that provides addon API 1; each later JCCS major provides the next API major (ADD-08).
FIRST_API_JCCS_MAJOR: int = 3

# Where the API of the target release was read: its release notes, or its version number (offline fallback).
API_SOURCE_NOTES: str = "release notes"
API_SOURCE_VERSION: str = "version"


@dataclass(frozen=True, slots=True)
class AddonDistribution:
    """
        An addon distribution installed next to JCCS, read from its metadata only: its code is never imported
        (plan 18, sections 8 and 11.8).
        (dataclass)

        Attributes
        ----------
        name : str
            Addon name (entry point name).
        distribution : str
            Distribution name (`jccs-<name>`).
        version : str
            Installed version.
        constraint : str
            Its `Requires-Dist` constraint on JCCS (`>=3.0,<4`), "" when it sets none.
    """

    name: str
    distribution: str
    version: str
    constraint: str = ""

    @property
    def pinned(self) -> str:
        """
            Requirement of the installed version (`jccs-python==1.0.0`).

            Returns
            ----------
            str
                The requirement.
        """
        return f"{self.distribution}=={self.version}"

    def accepts(self, version: str) -> bool:
        """
            Whether this addon accepts a JCCS version (its `Requires-Dist` constraint).

            Parameters
            ----------
            version : str
                JCCS version.

            Returns
            ----------
            bool
                True when it does, or when the constraint cannot be read (JCCS never guesses a conflict).
        """
        if not self.constraint:
            return True
        from sources.addons.versions import parse_requirement
        from sources.errors.base import JccsError

        try:
            return parse_requirement(f"jccs{self.constraint}").accepts(version)
        except JccsError:
            return True


def normalised(name: str) -> str:
    """
        PEP 503 form of a distribution name.

        Parameters
        ----------
        name : str
            The name.

        Returns
        ----------
        str
            Lower case, runs of `-`, `_`, `.` written `-`.
    """
    return NAME_SEPARATORS.sub("-", name).lower()


def jccs_constraint(requires: Iterable[str]) -> str:
    """
        Constraint of `Requires-Dist` entries on JCCS: version specifiers of the `jarbin-c-coding-style` entry that
        is not an optional extra (environment marker `extra == ...`).

        Parameters
        ----------
        requires : Iterable[str]
            `Requires-Dist` values (`jarbin-c-coding-style>=3.0,<4`, `jarbin-c-coding-style (>=3.0)`).

        Returns
        ----------
        str
            The specifiers without spaces (`>=3.0,<4`), or "".
    """
    for entry in requires:
        requirement, _, marker = entry.partition(";")
        if "extra" in marker:
            continue
        requirement = requirement.strip()
        name: str = re.split(r"[\s\[(<>=!~]", requirement, maxsplit=1)[0]
        if normalised(name) != DISTRIBUTION_NAME:
            continue
        found: re.Match[str] | None = SPECIFIER_START.search(requirement)
        return re.sub(r"[\s()]", "", requirement[found.start():]) if found is not None else ""
    return ""


def installed_addons(distributions: Iterable[Any] | None = None) -> tuple[AddonDistribution, ...]:
    """
        Addon distributions of the environment of the running JCCS (pipx venv, uv tool, virtual environment):
        every distribution with a `jccs.addons` entry point, from its metadata only (plan 18, section 11.8).

        Parameters
        ----------
        distributions : Iterable[Any] | None
            Distributions to read (tests); None reads the running environment.

        Returns
        ----------
        tuple[AddonDistribution, ...]
            The addons, sorted by name.
    """
    found: dict[str, AddonDistribution] = {}
    for dist in importlib.metadata.distributions() if distributions is None else distributions:
        points: list[Any] = [point for point in getattr(dist, "entry_points", ()) if getattr(point, "group", "") == ADDON_ENTRY_POINT_GROUP]
        if not points:
            continue
        distribution: str = normalised(str(dist.metadata["Name"] or ""))
        for point in points:
            found.setdefault(point.name, AddonDistribution(point.name, distribution, str(dist.version), jccs_constraint(dist.requires or ())))
    return tuple(found[name] for name in sorted(found))


def incompatible(addons: Iterable[AddonDistribution], version: str) -> tuple[AddonDistribution, ...]:
    """
        Addons whose `Requires-Dist` refuses a JCCS version: they would become invalid after the update (plan 18,
        section 8).

        Parameters
        ----------
        addons : Iterable[AddonDistribution]
            Installed addons.
        version : str
            Target JCCS version.

        Returns
        ----------
        tuple[AddonDistribution, ...]
            The addons that refuse it.
    """
    return tuple(addon for addon in addons if not addon.accepts(version))


def conflict_warning(addon: AddonDistribution, version: str) -> str:
    """
        Warning for an addon that refuses the target JCCS version.

        Parameters
        ----------
        addon : AddonDistribution
            The addon.
        version : str
            Target JCCS version.

        Returns
        ----------
        str
            The message, without the `jccs: warning:` prefix.
    """
    return (f"the addon {addon.distribution} {addon.version} requires {DISTRIBUTION_NAME}{addon.constraint}; "
            f"JCCS {version} does not satisfy it, the addon will be invalid until a compatible version is installed")


@dataclass(frozen=True, slots=True)
class TargetApi:
    """
        Addon API a JCCS release provides (plan 18, section 8): the `Addon API:` line of its release notes when they
        have one, else the major tied to the JCCS major (ADD-08: API 1 for JCCS 3.x, API 2 for 4.x) with an unknown
        revision.
        (dataclass)

        Attributes
        ----------
        version : str
            JCCS version of the release.
        major : int | None
            API major version, None for a release without addon support (JCCS 2.x).
        revision : int | None
            API revision, None when unknown.
        source : str
            API_SOURCE_NOTES or API_SOURCE_VERSION.
    """

    version: str
    major: int | None
    revision: int | None = None
    source: str = API_SOURCE_VERSION

    @property
    def text(self) -> str:
        """
            The API as messages print it: `1`, `1.2`, or `none`.

            Returns
            ----------
            str
                The text.
        """
        if self.major is None:
            return "none"
        return f"{self.major}.{self.revision}" if self.revision is not None else str(self.major)


def notes_api(notes: str | None) -> tuple[int, int] | None:
    """
        `Addon API: <major>.<revision>` of release notes (plan 18, section 8).

        Parameters
        ----------
        notes : str | None
            The notes (CHANGELOG.md section of the release), or None.

        Returns
        ----------
        tuple[int, int] | None
            (major, revision; 0 when only the major is given), None when the notes state no API.
    """
    found: re.Match[str] | None = API_NOTES_LINE.search(notes or "")
    if found is None:
        return None
    return int(found.group(1)), int(found.group(2) or 0)


def target_api(version: str, notes: str | None = None) -> TargetApi:
    """
        Addon API of a JCCS release: from its notes when they state it, else from its major version (ADD-08: an API
        major is tied to a JCCS major, so the fallback needs no network).

        Parameters
        ----------
        version : str
            JCCS version of the release (`3.1.0`, `v4.0.0b1`).
        notes : str | None
            Its release notes, None when they could not be read.

        Returns
        ----------
        TargetApi
            The API.
    """
    stated: tuple[int, int] | None = notes_api(notes)
    if stated is not None:
        return TargetApi(version, stated[0], stated[1], API_SOURCE_NOTES)
    found: re.Match[str] | None = re.match(r"v?(\d+)", version.strip(), re.IGNORECASE)
    major: int = int(found.group(1)) if found is not None else 0
    return TargetApi(version, major - FIRST_API_JCCS_MAJOR + 1 if major >= FIRST_API_JCCS_MAJOR else None)


def api_problem(target: TargetApi, current: tuple[int, int]) -> str | None:
    """
        Why every installed addon would become invalid on the target release, from the API alone: an installed addon
        targets the API of the running JCCS (plan 18, section 8), and JCCS supports one API major at a time.

        Parameters
        ----------
        target : TargetApi
            API of the target release.
        current : tuple[int, int]
            (major, revision) of the running `jccs_api`.

        Returns
        ----------
        str | None
            The reason, None when the major stays the same.
    """
    if target.major is None:
        return f"JCCS {target.version} has no addon support (addons need JCCS {FIRST_API_JCCS_MAJOR}.0.0 or newer)"
    if target.major != current[0]:
        return f"JCCS {target.version} provides jccs_api {target.text} and this JCCS jccs_api {current[0]}.{current[1]}"
    return None


def revision_warning(target: TargetApi, current: tuple[int, int]) -> str | None:
    """
        Warning for a target release of the same API major but an older revision (`--pin` of an older 3.x): an addon
        that needs a newer revision would be invalid. Without importing addons, JCCS cannot tell which one.

        Parameters
        ----------
        target : TargetApi
            API of the target release.
        current : tuple[int, int]
            (major, revision) of the running `jccs_api`.

        Returns
        ----------
        str | None
            The message (without the `jccs: warning:` prefix), None when the revision is not older or unknown.
    """
    if target.major != current[0] or target.revision is None or target.revision >= current[1]:
        return None
    return (f"JCCS {target.version} provides jccs_api {target.text} (this JCCS: {current[0]}.{current[1]}): an installed addon that needs "
            "a newer revision will be invalid; run jccs addons --check after the update")


def api_warning(addon: AddonDistribution, reason: str, target: TargetApi) -> str:
    """
        Warning for an addon the target API would make invalid.

        Parameters
        ----------
        addon : AddonDistribution
            The addon.
        reason : str
            `api_problem` of the target.
        target : TargetApi
            API of the target release.

        Returns
        ----------
        str
            The message, without the `jccs: warning:` prefix.
    """
    fix: str = "a version for that API is installed" if target.major is not None else "JCCS is updated again"
    return f"the addon {addon.distribution} {addon.version} will be invalid: {reason}; it stays unused until {fix}"


def invalid_addons(addons: Iterable[AddonDistribution], version: str, target: TargetApi, current: tuple[int, int]) -> tuple[tuple[str, str], ...]:
    """
        Addons a target release would make invalid, each with its warning (plan 18, sections 8 and 11.8): its
        `Requires-Dist` refuses the target JCCS version, or the target provides another API major. No addon code is
        imported (`jccs update`, System > Update of `jccs ui`).

        Parameters
        ----------
        addons : Iterable[AddonDistribution]
            Installed addons.
        version : str
            Target JCCS version.
        target : TargetApi
            API of the target release.
        current : tuple[int, int]
            (major, revision) of the running `jccs_api`.

        Returns
        ----------
        tuple[tuple[str, str], ...]
            (addon name, message without the `jccs: warning:` prefix), in the order of `addons`.
    """
    reason: str | None = api_problem(target, current)
    found: list[tuple[str, str]] = []
    for addon in addons:
        if not addon.accepts(version):
            found.append((addon.name, conflict_warning(addon, version)))
        elif reason is not None:
            found.append((addon.name, api_warning(addon, reason, target)))
    return tuple(found)
