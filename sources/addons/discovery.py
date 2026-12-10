import importlib
import importlib.metadata
import sys
import tomllib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sources.enums import AddonSource


# Entry point group every addon distribution registers its manifest under (plan 18, section 3.1).
ENTRY_POINT_GROUP: str = "jccs.addons"

# Prefix of the distribution name of an addon: `jccs-<name>` (ADD-02).
DISTRIBUTION_PREFIX: str = "jccs-"

# Environment variable listing addon source directories, `:`-separated (plan 18, section 3.3).
ADDON_PATH_VARIABLE: str = "JCCS_ADDON_PATH"

# Environment variable that disables every addon, like `--no-addons` (plan 18, section 7.4).
DISABLE_ADDONS_VARIABLE: str = "JCCS_DISABLE_ADDONS"

# Values of JCCS_DISABLE_ADDONS that do not disable addons.
FALSE_VALUES: frozenset[str] = frozenset({"", "0", "false", "no", "off"})

# Version of a manifest candidate whose distribution is not installed (an addon tested from its sources).
UNKNOWN_VERSION: str = "0"


@dataclass(frozen=True, slots=True)
class AddonCandidate:
    """
        An installed addon found from metadata only, before its manifest is imported (plan 18, section 5.1).
        (dataclass)

        Attributes
        ----------
        name : str
            Entry point name: the addon name.
        distribution : str
            Distribution name (`jccs-<name>`).
        version : str
            Distribution version.
        value : str
            Entry point value (`module:attribute`).
        source : AddonSource
            `installed` (entry point of an installed distribution) or `path` (JCCS_ADDON_PATH).
        location : Path | None
            Source directory (path addons) or distribution location, when known.
        problem : str | None
            Why the candidate is refused before import (distribution name, entry point value), or None.
    """

    name: str
    distribution: str
    version: str
    value: str
    source: AddonSource = AddonSource.INSTALLED
    location: Path | None = None
    problem: str | None = None

    @property
    def module(self) -> str:
        """
            Module of the manifest.

            Returns
            ----------
            str
                The module name.
        """
        return self.value.partition(":")[0].strip()

    @property
    def attribute(self) -> str:
        """
            Attribute of the module that holds the manifest.

            Returns
            ----------
            str
                The attribute path ("" when the value names a module only).
        """
        return self.value.partition(":")[2].strip()

    @property
    def label(self) -> str:
        """
            Distribution and version, for messages (`jccs-python 1.0.0`).

            Returns
            ----------
            str
                The label.
        """
        return f"{self.distribution} {self.version}"

    def import_manifest(self) -> Any:
        """
            Import the manifest object. Path addons get their source directory (or its `src/`) on the module path.

            Returns
            ----------
            Any
                The object the entry point names.

            Raises
            ----------
            ImportError
                The module cannot be imported.
            AttributeError
                The attribute does not exist.
        """
        if self.source is AddonSource.PATH and self.location is not None:
            root: Path = self.location / "src" if (self.location / "src").is_dir() else self.location
            if str(root) not in sys.path:
                sys.path.insert(0, str(root))
        value: Any = importlib.import_module(self.module)
        for part in self.attribute.split(".") if self.attribute else ():
            value = getattr(value, part)
        return value


@dataclass(frozen=True, slots=True)
class ManifestCandidate(AddonCandidate):
    """
        A candidate built around a manifest object already imported (the addon test kit, `jccs_api.testing`): no entry
        point is read, `import_manifest` returns the object itself.
        (dataclass -> AddonCandidate)

        Attributes
        ----------
        manifest : Any
            The `jccs_api.Addon`.
    """

    manifest: Any = field(default=None, compare=False, repr=False)

    def import_manifest(self) -> Any:
        """
            The manifest object given at creation.

            Returns
            ----------
            Any
                The object.
        """
        return self.manifest


def manifest_candidate(manifest: Any) -> ManifestCandidate:
    """
        Candidate of a manifest object: distribution `jccs-<name>`, its installed version when the distribution is
        installed (else `0`), the module attribute that holds it, and its package directory.

        Parameters
        ----------
        manifest : Any
            The `jccs_api.Addon`.

        Returns
        ----------
        ManifestCandidate
            The candidate.
    """
    distribution: str = DISTRIBUTION_PREFIX + manifest.name
    try:
        version: str = importlib.metadata.version(distribution)
    except importlib.metadata.PackageNotFoundError:
        version = UNKNOWN_VERSION
    module: Any = sys.modules.get(manifest.module)
    attribute: str = next((name for name, value in vars(module).items() if value is manifest), "") if module is not None else ""
    return ManifestCandidate(manifest.name, distribution, version, f"{manifest.module}:{attribute}" if attribute else manifest.module,
                             AddonSource.INSTALLED, manifest.package_directory(), None, manifest)


def addons_disabled(env: Mapping[str, str]) -> bool:
    """
        Whether `JCCS_DISABLE_ADDONS` disables every addon.

        Parameters
        ----------
        env : Mapping[str, str]
            Environment variables.

        Returns
        ----------
        bool
            True when it is set to a true value.
    """
    return env.get(DISABLE_ADDONS_VARIABLE, "").strip().lower() not in FALSE_VALUES


def _check_names(name: str, distribution: str, value: str) -> str | None:
    """
        Why an entry point cannot be an addon: wrong distribution name or malformed value.

        Parameters
        ----------
        name : str
            Entry point name.
        distribution : str
            Distribution name.
        value : str
            Entry point value.

        Returns
        ----------
        str | None
            The problem, or None.
    """
    normalised: str = distribution.lower().replace("_", "-").replace(".", "-")
    if normalised != DISTRIBUTION_PREFIX + name:
        return f"the entry point '{name}' of {distribution} must belong to the distribution {DISTRIBUTION_PREFIX}{name}"
    if not value.partition(":")[0].strip():
        return f"the entry point value '{value}' must be 'module:attribute'"
    return None


def installed_candidates(entry_points: Iterable[Any] | None = None) -> list[AddonCandidate]:
    """
        Addons of the installed distributions (entry point metadata only, no import).

        Parameters
        ----------
        entry_points : Iterable[Any] | None
            Entry points of the group (tests); None reads the environment.

        Returns
        ----------
        list[AddonCandidate]
            The candidates.
    """
    points: Iterable[Any] = importlib.metadata.entry_points(group=ENTRY_POINT_GROUP) if entry_points is None else entry_points
    candidates: list[AddonCandidate] = []
    for point in points:
        dist: Any = getattr(point, "dist", None)
        distribution: str = getattr(dist, "name", None) or getattr(dist, "metadata", {}).get("Name", "") or "?"
        version: str = getattr(dist, "version", None) or "0"
        location: Path | None = None
        locate: Any = getattr(dist, "locate_file", None)
        if callable(locate):
            try:
                location = Path(str(locate("")))
            except (OSError, TypeError, ValueError):
                location = None
        candidates.append(AddonCandidate(point.name, distribution, version, point.value, AddonSource.INSTALLED, location,
                                         _check_names(point.name, distribution, point.value)))
    return candidates


def path_candidates(value: str, cwd: Path) -> list[AddonCandidate]:
    """
        Addons of the source directories of `JCCS_ADDON_PATH`, read from their `pyproject.toml`.

        Parameters
        ----------
        value : str
            The variable, `:`-separated directories (relative ones are taken from `cwd`).
        cwd : Path
            Working directory.

        Returns
        ----------
        list[AddonCandidate]
            The candidates; a directory without a readable `pyproject.toml` or entry point gives a refused candidate.
    """
    candidates: list[AddonCandidate] = []
    for item in value.split(":"):
        if not item.strip():
            continue
        directory: Path = Path(item.strip()).expanduser()
        directory = directory if directory.is_absolute() else cwd / directory
        pyproject: Path = directory / "pyproject.toml"
        label: str = directory.name or str(directory)
        try:
            data: dict[str, Any] = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
            reason: str = "no pyproject.toml" if isinstance(error, FileNotFoundError) else f"unreadable pyproject.toml ({error})"
            candidates.append(AddonCandidate(label, label, "0", "", AddonSource.PATH, directory, f"{ADDON_PATH_VARIABLE} entry {directory}: {reason}"))
            continue
        project: Any = data.get("project", {})
        distribution: str = str(project.get("name", label)) if isinstance(project, dict) else label
        version: str = str(project.get("version", "0")) if isinstance(project, dict) else "0"
        points: Any = project.get("entry-points", {}).get(ENTRY_POINT_GROUP, {}) if isinstance(project, dict) else {}
        if not isinstance(points, dict) or not points:
            candidates.append(AddonCandidate(label, distribution, version, "", AddonSource.PATH, directory,
                                             f"{ADDON_PATH_VARIABLE} entry {directory}: no [project.entry-points.\"{ENTRY_POINT_GROUP}\"] in pyproject.toml"))
            continue
        for name, target in points.items():
            candidates.append(AddonCandidate(str(name), distribution, version, str(target), AddonSource.PATH, directory,
                                             _check_names(str(name), distribution, str(target))))
    return candidates


def find_candidates(env: Mapping[str, str], cwd: Path, *, entry_points: Iterable[Any] | None = None) -> tuple[AddonCandidate, ...]:
    """
        Every addon JCCS can see: `JCCS_ADDON_PATH` directories first (they shadow an installed addon of the same
        name), then the installed distributions.

        Parameters
        ----------
        env : Mapping[str, str]
            Environment variables.
        cwd : Path
            Working directory (relative `JCCS_ADDON_PATH` entries).
        entry_points : Iterable[Any] | None
            Entry points of the group (tests); None reads the environment.

        Returns
        ----------
        tuple[AddonCandidate, ...]
            The candidates, sorted by name; the first of two with the same name wins.
    """
    found: dict[str, AddonCandidate] = {}
    for candidate in path_candidates(env.get(ADDON_PATH_VARIABLE, ""), cwd) + installed_candidates(entry_points):
        found.setdefault(candidate.name, candidate)
    return tuple(sorted(found.values(), key=lambda candidate: candidate.name))
