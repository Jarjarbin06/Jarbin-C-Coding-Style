from pathlib import Path

from sources.addons.addon_set import AddonSet
from sources.addons.discovery import AddonCandidate, path_candidates
from sources.addons.loader import load_addons
from sources.addons.versions import parse_requirement
from sources.constants import DISTRIBUTION_PREFIX, INSTALL_ROOT


# Directory of the official addons maintained with JCCS (plan 18, section 3.4; ADD-20), in a development checkout.
OFFICIAL_ADDONS_DIRECTORY: Path = INSTALL_ROOT / "addons"


def official_addon_names(directory: Path = OFFICIAL_ADDONS_DIRECTORY) -> tuple[str, ...]:
    """
        Names of the official addons of the repository: the `jccs-<name>` folders of `addons/` with a
        `pyproject.toml`.

        Parameters
        ----------
        directory : Path
            The `addons/` folder.

        Returns
        ----------
        tuple[str, ...]
            The names, sorted (none outside a development checkout).
    """
    if not directory.is_dir():
        return ()
    return tuple(sorted(path.name.removeprefix(DISTRIBUTION_PREFIX) for path in directory.iterdir()
                        if path.name.startswith(DISTRIBUTION_PREFIX) and (path / "pyproject.toml").is_file()))


def fixture_addons(*names: str, directory: Path = OFFICIAL_ADDONS_DIRECTORY) -> tuple[AddonCandidate, ...]:
    """
        Candidates of official addons of the repository, read from their sources like `JCCS_ADDON_PATH` does
        (plan 18, section 12.1; ADD-15). JCCS tests inject them through `Services(addon_candidates=...)` and never read
        the entry points of the environment.

        Parameters
        ----------
        *names : str
            Addon names (`sample`); none: every official addon.
        directory : Path
            The `addons/` folder.

        Returns
        ----------
        tuple[AddonCandidate, ...]
            The candidates, sorted by name.

        Raises
        ----------
        ValueError
            A named addon is not an official addon of the repository.
    """
    known: tuple[str, ...] = official_addon_names(directory)
    unknown: list[str] = [name for name in names if name not in known]
    if unknown:
        raise ValueError(f"Not an official addon of {directory}: {', '.join(unknown)} (official addons: {', '.join(known) or 'none'}).")
    chosen: tuple[str, ...] = names or known
    found: list[AddonCandidate] = path_candidates(":".join(str(directory / f"{DISTRIBUTION_PREFIX}{name}") for name in chosen), directory)
    return tuple(sorted(found, key=lambda candidate: candidate.name))


def fixture_addon_set(*names: str, directory: Path = OFFICIAL_ADDONS_DIRECTORY) -> AddonSet:
    """
        The `AddonSet` of some official addons, loaded as a project enabling them would load it (manifests validated,
        `requires` resolved among the official addons).

        Parameters
        ----------
        *names : str
            Addon names; none: every official addon.
        directory : Path
            The `addons/` folder.

        Returns
        ----------
        AddonSet
            The loaded addons.

        Raises
        ----------
        ValueError
            A named addon is not an official addon.
        AddonLoadError
            A manifest is invalid.
    """
    candidates: tuple[AddonCandidate, ...] = fixture_addons(directory=directory)
    chosen: tuple[str, ...] = names or tuple(candidate.name for candidate in candidates)
    fixture_addons(*chosen, directory=directory)
    return load_addons(tuple(parse_requirement(name) for name in chosen), candidates)
