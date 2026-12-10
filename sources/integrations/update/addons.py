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
