from pathlib import Path
from types import SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.addons.discovery import (
    AddonCandidate,
    addons_disabled,
    find_candidates,
    installed_candidates,
    path_candidates,
)
from sources.constants import ADDON_ENTRY_POINT_GROUP, ADDON_PATH_VARIABLE, DISABLE_ADDONS_VARIABLE
from sources.enums import AddonSource
from tests.JT.ADDONS.sandbox import addon_sandbox
from tests.JT.helpers import suite_exit_code


def _point(name: str, value: str, distribution: str | None, version: str | None = "1.0.0") -> Any:
    """
        A fake entry point of the `jccs.addons` group, with the attributes discovery reads.

        Parameters
        ----------
        name : str
            Entry point name.
        value : str
            Entry point value.
        distribution : str | None
            Distribution name (None: an entry point without distribution).
        version : str | None
            Distribution version.

        Returns
        ----------
        Any
            The entry point.
    """
    dist: Any = SimpleNamespace(name=distribution, version=version) if distribution is not None else None
    return SimpleNamespace(name=name, value=value, dist=dist)


def JT_discovery_constants() -> None:
    """
        The entry point group and the environment variables are the ones of plan 18.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq((ADDON_ENTRY_POINT_GROUP, ADDON_PATH_VARIABLE, DISABLE_ADDONS_VARIABLE), ("jccs.addons", "JCCS_ADDON_PATH", "JCCS_DISABLE_ADDONS"), "names")


def JT_discovery_entry_points() -> None:
    """
        Installed entry points become candidates from metadata only (nothing imported): name, distribution,
        version, value, source `installed`, no location without `locate_file`, no problem.

        Returns
        ----------
        None
            Nothing.
    """
    found: list[AddonCandidate] = installed_candidates([_point("python", "jccs_python.addon:ADDON", "jccs-python", "1.4.0")])
    Assertion.eq(len(found), 1, "one candidate")
    candidate: AddonCandidate = found[0]
    Assertion.eq((candidate.name, candidate.distribution, candidate.version, candidate.value), ("python", "jccs-python", "1.4.0", "jccs_python.addon:ADDON"), "fields")
    Assertion.eq((candidate.source, candidate.location, candidate.problem), (AddonSource.INSTALLED, None, None), "source, location, problem")
    Assertion.eq((candidate.module, candidate.attribute, candidate.label), ("jccs_python.addon", "ADDON", "jccs-python 1.4.0"), "derived fields")
    Assertion.eq(installed_candidates([]), [], "no entry point")


def JT_discovery_distribution_names() -> None:
    """
        The distribution must be `jccs-<entry point name>` (case, `_` and `.` normalised); any other name, a missing
        distribution or a value without module gives a refused candidate that says why.

        Returns
        ----------
        None
            Nothing.
    """
    accepted: list[AddonCandidate] = installed_candidates([_point("cpp", "a:B", "JCCS_cpp"), _point("my-lang", "a:B", "jccs.my-lang")])
    Assertion(all(candidate.problem is None for candidate in accepted), f"normalised names refused: {[c.problem for c in accepted]}")
    mismatch: AddonCandidate = installed_candidates([_point("python", "a:B", "jccs-other")])[0]
    Assertion(mismatch.problem is not None and "must belong to the distribution jccs-python" in mismatch.problem, f"mismatch: {mismatch.problem}")
    orphan: AddonCandidate = installed_candidates([_point("python", "a:B", None, None)])[0]
    Assertion.eq((orphan.distribution, orphan.version), ("?", "0"), "distribution unknown")
    Assertion(orphan.problem is not None, "orphan entry point accepted")
    no_module: AddonCandidate = installed_candidates([_point("python", ":ADDON", "jccs-python")])[0]
    Assertion(no_module.problem is not None and "must be 'module:attribute'" in no_module.problem, f"value: {no_module.problem}")


def JT_discovery_disable_variable() -> None:
    """
        JCCS_DISABLE_ADDONS disables addons for any value but the false ones (empty, 0, false, no, off).

        Returns
        ----------
        None
            Nothing.
    """
    Assertion(not addons_disabled({}), "unset disables")
    for value in ("", "0", "false", "No", " OFF "):
        Assertion(not addons_disabled({DISABLE_ADDONS_VARIABLE: value}), f"'{value}' disables")
    for value in ("1", "yes", "true", "anything"):
        Assertion(addons_disabled({DISABLE_ADDONS_VARIABLE: value}), f"'{value}' does not disable")


def JT_discovery_path_addon() -> None:
    """
        A JCCS_ADDON_PATH directory gives one candidate per entry point of its `pyproject.toml`, with source `path`,
        its directory as location, and imports from that directory.

        Returns
        ----------
        None
            Nothing.
    """
    with addon_sandbox() as sandbox:
        directory: Path = sandbox.minimal("alpha", "2.1.0")
        found: list[AddonCandidate] = path_candidates(str(directory), sandbox.root)
        Assertion.eq(len(found), 1, "one candidate")
        candidate: AddonCandidate = found[0]
        Assertion.eq((candidate.name, candidate.distribution, candidate.version, candidate.source), ("alpha", "jccs-alpha", "2.1.0", AddonSource.PATH), "fields")
        Assertion.eq((candidate.location, candidate.problem), (directory, None), "location and problem")
        Assertion.eq(candidate.import_manifest().name, "alpha", "manifest not imported from the directory")
        relative: list[AddonCandidate] = path_candidates(f" :{directory.name}: ", sandbox.root)
        Assertion.eq([item.location for item in relative], [directory], "relative entry not taken from cwd, or empty entries kept")
        Assertion.eq(path_candidates("", sandbox.root), [], "empty variable")


def JT_discovery_path_refusals() -> None:
    """
        A JCCS_ADDON_PATH directory without `pyproject.toml`, with an unreadable one, or without a `jccs.addons`
        entry point gives a refused candidate naming the directory.

        Returns
        ----------
        None
            Nothing.
    """
    with addon_sandbox() as sandbox:
        empty: Path = sandbox.root / "empty"
        empty.mkdir()
        candidate: AddonCandidate = path_candidates(str(empty), sandbox.root)[0]
        Assertion.eq((candidate.name, candidate.source), ("empty", AddonSource.PATH), "label of a refused directory")
        Assertion(candidate.problem is not None and "no pyproject.toml" in candidate.problem and str(empty) in candidate.problem, f"missing: {candidate.problem}")
        broken: Path = sandbox.root / "broken"
        broken.mkdir()
        (broken / "pyproject.toml").write_text("[project\nname =", encoding="utf-8")
        candidate = path_candidates(str(broken), sandbox.root)[0]
        Assertion(candidate.problem is not None and "unreadable pyproject.toml" in candidate.problem, f"unreadable: {candidate.problem}")
        plain: Path = sandbox.root / "plain"
        plain.mkdir()
        (plain / "pyproject.toml").write_text("[project]\nname = \"jccs-plain\"\nversion = \"3.0\"\n", encoding="utf-8")
        candidate = path_candidates(str(plain), sandbox.root)[0]
        Assertion.eq((candidate.distribution, candidate.version), ("jccs-plain", "3.0"), "metadata of a directory without entry point")
        Assertion(candidate.problem is not None and ADDON_ENTRY_POINT_GROUP in candidate.problem, f"no entry point: {candidate.problem}")


def JT_discovery_path_shadows_installed() -> None:
    """
        `find_candidates` reads JCCS_ADDON_PATH first: a path addon shadows the installed addon of the same name;
        the others are kept, sorted by name.

        Returns
        ----------
        None
            Nothing.
    """
    with addon_sandbox() as sandbox:
        directory: Path = sandbox.minimal("alpha", "9.0.0")
        points: list[Any] = [_point("alpha", "jccs_alpha.addon:ADDON", "jccs-alpha", "1.0.0"), _point("beta", "jccs_beta.addon:ADDON", "jccs-beta")]
        found: tuple[AddonCandidate, ...] = find_candidates({ADDON_PATH_VARIABLE: str(directory)}, sandbox.root, entry_points=points)
        Assertion.eq([candidate.name for candidate in found], ["alpha", "beta"], "names")
        Assertion.eq((found[0].source, found[0].version), (AddonSource.PATH, "9.0.0"), "installed addon not shadowed")
        Assertion.eq(found[1].source, AddonSource.INSTALLED, "installed addon lost")
        only: tuple[AddonCandidate, ...] = find_candidates({}, sandbox.root, entry_points=points)
        Assertion.eq([(candidate.name, candidate.version) for candidate in only], [("alpha", "1.0.0"), ("beta", "1.0.0")], "without the variable")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/addons/discovery.py: entry points, JCCS_ADDON_PATH and JCCS_DISABLE_ADDONS.
JTT_JCCS_ADDONS_Discovery: JarTest = JarTest()
JTT_JCCS_ADDONS_Discovery.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_ADDONS_Discovery.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_ADDONS_Discovery))
