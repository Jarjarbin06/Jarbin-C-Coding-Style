import sys

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.addons.addon_set import AddonSet
from sources.addons.discovery import AddonCandidate
from sources.addons.install import install_command
from sources.addons.loader import AddonStatus, addon_statuses, import_candidate, load_addons, parse_requirements, run_disabled
from sources.addons.versions import parse_requirement
from sources.constants import DISABLE_ADDONS_VARIABLE
from sources.enums import AddonSource, AddonState, ExitCode
from sources.errors.addons import AddonApiError, AddonLoadError, AddonMissingError
from sources.errors.base import error_message
from tests.JT.ADDONS.sandbox import addon_sandbox
from tests.JT.helpers import expect_error, suite_exit_code


def _requirements(*texts: str) -> tuple:
    """
        Requirements of `[addons] enable`.

        Parameters
        ----------
        *texts : str
            The entries.

        Returns
        ----------
        tuple[Requirement, ...]
            The requirements.
    """
    return parse_requirements(texts)


def _states(statuses: tuple[AddonStatus, ...]) -> dict[str, AddonState]:
    """
        State of each addon of a listing.

        Parameters
        ----------
        statuses : tuple[AddonStatus, ...]
            The listing.

        Returns
        ----------
        dict[str, AddonState]
            Name -> state.
    """
    return {status.name: status.state for status in statuses}


def JT_loader_parse_requirements() -> None:
    """
        `[addons] enable` entries are parsed in order, blank ones skipped; a reserved name or an addon listed twice
        is refused.

        Returns
        ----------
        None
            Nothing.
    """
    found = parse_requirements(["python>=1.0", "", "cpp"])
    Assertion.eq([str(item) for item in found], ["python>=1.0", "cpp"], "requirements")
    Assertion.eq(parse_requirements([]), (), "no requirement")
    reserved = expect_error(AddonLoadError, parse_requirements, ["make"], message="reserved name accepted")
    Assertion(reserved is not None and "built into JCCS" in error_message(reserved), "reserved message")
    twice = expect_error(AddonLoadError, parse_requirements, ["python", "python>=2"], message="addon listed twice accepted")
    Assertion(twice is not None and "listed twice" in error_message(twice), "twice message")


def JT_loader_enable() -> None:
    """
        An enabled addon is loaded with state enabled, its manifest validated; installed addons that are not enabled
        are never imported; no requirement gives an empty set.

        Returns
        ----------
        None
            Nothing.
    """
    with addon_sandbox() as sandbox:
        candidates: tuple[AddonCandidate, ...] = sandbox.candidates(sandbox.minimal("alpha", "1.2.0"), sandbox.minimal("beta"))
        addons: AddonSet = load_addons(_requirements("alpha>=1.0"), candidates)
        Assertion.eq(addons.names, ("alpha",), "loaded names")
        loaded = addons.get("alpha")
        Assertion(loaded is not None and loaded.state is AddonState.ENABLED and loaded.manifest.name == "alpha", "alpha not enabled")
        Assertion.eq(dict(addons.versions), {"alpha": "1.2.0"}, "versions")
        Assertion.eq((addons.disabled, addons.skipped), (False, ()), "not disabled")
        beta_module: str = candidates[1].module
        Assertion(beta_module not in sys.modules, "an addon that is not enabled was imported")
        Assertion.eq(len(load_addons((), candidates)), 0, "no requirement loads something")


def JT_loader_version_mismatch() -> None:
    """
        An installed addon outside the version range of the project stops the run (exit 4) with the install hint;
        an addon that is not installed lists the installed ones.

        Returns
        ----------
        None
            Nothing.
    """
    with addon_sandbox() as sandbox:
        candidates: tuple[AddonCandidate, ...] = sandbox.candidates(sandbox.minimal("alpha", "1.2.0"))
        error = expect_error(AddonMissingError, load_addons, _requirements("alpha>=2"), candidates, message="version mismatch accepted")
        if error is not None:
            Assertion.eq(error.exit_code, ExitCode.ENVIRONMENT, "exit code")
            Assertion("'alpha' 1.2.0 is installed, but 'alpha>=2' is enabled in [addons] enable" in error_message(error), error_message(error))
            Assertion(error.hint is not None and install_command("alpha") in error.hint, f"hint: {error.hint}")
        missing = expect_error(AddonMissingError, load_addons, _requirements("gamma"), candidates, message="missing addon accepted")
        if missing is not None:
            Assertion("'gamma' (enabled in [addons] enable) is not installed (installed addons: alpha)" in error_message(missing), error_message(missing))
            Assertion(missing.hint == f"Install it with: {install_command('gamma')}", f"hint: {missing.hint}")
        none = expect_error(AddonMissingError, load_addons, _requirements("gamma"), (), message="missing addon accepted without candidates")
        Assertion(none is not None and "installed addons: none" in error_message(none), "no installed addon")


def JT_loader_requires() -> None:
    """
        `requires` loads the required addon first, with state required and the requiring addon in `required_by`;
        an addon both enabled and required keeps the state enabled.

        Returns
        ----------
        None
            Nothing.
    """
    with addon_sandbox() as sandbox:
        candidates: tuple[AddonCandidate, ...] = sandbox.candidates(
            sandbox.minimal("alpha", requires=("beta>=1.0",)), sandbox.minimal("beta", "1.5.0"), sandbox.minimal("gamma", requires=("beta",)),
        )
        addons: AddonSet = load_addons(_requirements("alpha"), candidates)
        Assertion.eq(addons.names, ("beta", "alpha"), "required addon not loaded first")
        beta = addons.get("beta")
        Assertion(beta is not None and beta.state is AddonState.REQUIRED and beta.required_by == ("alpha",), f"beta: {beta}")
        both: AddonSet = load_addons(_requirements("gamma", "alpha", "beta"), candidates)
        Assertion.eq(both.names, ("beta", "gamma", "alpha"), "order of a shared requirement")
        shared = both.get("beta")
        Assertion(shared is not None and shared.state is AddonState.ENABLED and shared.required_by == ("gamma", "alpha"), f"shared: {shared}")


def JT_loader_requires_refusals() -> None:
    """
        A cycle of `requires`, a required addon that is not installed or out of range are refused, naming the
        requiring addon.

        Returns
        ----------
        None
            Nothing.
    """
    with addon_sandbox() as sandbox:
        cycle: tuple[AddonCandidate, ...] = sandbox.candidates(sandbox.minimal("alpha", requires=("beta",)), sandbox.minimal("beta", requires=("alpha",)))
        error = expect_error(AddonLoadError, load_addons, _requirements("alpha"), cycle, message="cycle accepted")
        Assertion(error is not None and "require each other: alpha -> beta -> alpha" in error_message(error), "cycle message")
        lonely: tuple[AddonCandidate, ...] = sandbox.candidates(sandbox.minimal("delta", requires=("omega",)))
        missing = expect_error(AddonMissingError, load_addons, _requirements("delta"), lonely, message="missing requirement accepted")
        Assertion(missing is not None and "'omega' (required by the addon delta) is not installed" in error_message(missing), "missing message")
        old: tuple[AddonCandidate, ...] = sandbox.candidates(sandbox.minimal("eta", requires=("theta>=2",)), sandbox.minimal("theta", "1.0.0"))
        range_error = expect_error(AddonMissingError, load_addons, _requirements("eta"), old, message="out of range requirement accepted")
        Assertion(range_error is not None and "required by the addon eta" in error_message(range_error), "range message")


def JT_loader_api_mismatch() -> None:
    """
        A manifest written for another `jccs_api` major version, or a newer revision, is refused with AddonApiError
        (exit 3) naming the distribution.

        Returns
        ----------
        None
            Nothing.
    """
    with addon_sandbox() as sandbox:
        future: tuple[AddonCandidate, ...] = sandbox.candidates(sandbox.minimal("alpha", "0.1.0", api="2"))
        error = expect_error(AddonApiError, load_addons, _requirements("alpha"), future, message="API 2 accepted")
        if error is not None:
            Assertion.eq(error.exit_code, ExitCode.CONFIG, "exit code")
            Assertion("jccs-alpha 0.1.0 targets API 2; this JCCS provides API 1." in error_message(error), error_message(error))
            Assertion.eq(error.hint, "Update JCCS.", "hint of a newer API")
        revision: tuple[AddonCandidate, ...] = sandbox.candidates(sandbox.minimal("beta", api="(1, 99)"))
        newer = expect_error(AddonApiError, import_candidate, revision[0], message="newer revision accepted")
        Assertion(newer is not None and "revision 99" in error_message(newer), "revision message")
        older = expect_error(AddonApiError, import_candidate, future[0], (3, 0), message="older major accepted")
        Assertion(older is not None and older.hint == "Update jccs-alpha.", f"hint of an older API: {older.hint if older else None}")


def JT_loader_invalid_manifests() -> None:
    """
        A refused candidate, an entry point that does not name an Addon, a manifest whose name differs from the
        entry point and an import failure are AddonLoadError naming the distribution.

        Returns
        ----------
        None
            Nothing.
    """
    with addon_sandbox() as sandbox:
        directory = sandbox.minimal("alpha")
        refused = AddonCandidate("alpha", "jccs-other", "1.0", "x:y", AddonSource.INSTALLED, None, "the entry point 'alpha' of jccs-other must belong to the distribution jccs-alpha")
        error = expect_error(AddonLoadError, import_candidate, refused, message="refused candidate imported")
        Assertion(error is not None and error_message(error).startswith("jccs-other 1.0: the entry point"), "refused message")
        package: str = sandbox.candidates(directory)[0].module.split(".")[0]
        not_addon = AddonCandidate("alpha", "jccs-alpha", "1.0", f"{package}.addon:Addon", AddonSource.PATH, directory)
        error = expect_error(AddonLoadError, import_candidate, not_addon, message="non-Addon accepted")
        Assertion(error is not None and "not a jccs_api.Addon" in error_message(error), "non-Addon message")
        renamed = AddonCandidate("beta", "jccs-beta", "1.0", f"{package}.addon:ADDON", AddonSource.PATH, directory)
        error = expect_error(AddonLoadError, import_candidate, renamed, message="name mismatch accepted")
        Assertion(error is not None and "named 'alpha' but its entry point is 'beta'" in error_message(error), "name message")
        absent = AddonCandidate("alpha", "jccs-alpha", "1.0", "jt_addons_absent.addon:ADDON", AddonSource.PATH, directory)
        error = expect_error(AddonLoadError, import_candidate, absent, message="missing module accepted")
        Assertion(error is not None and "cannot import the manifest" in error_message(error) and "ModuleNotFoundError" in error_message(error), "import message")


def JT_loader_disabled() -> None:
    """
        `--no-addons` / JCCS_DISABLE_ADDONS load nothing and keep the enabled names as skipped; the global
        `[addons] disable` skips one addon (even a required one) and loads the others.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion(run_disabled({}, True), "--no-addons ignored")
    Assertion(run_disabled({DISABLE_ADDONS_VARIABLE: "1"}, False), "JCCS_DISABLE_ADDONS ignored")
    Assertion(not run_disabled({DISABLE_ADDONS_VARIABLE: "0"}, False), "JCCS_DISABLE_ADDONS=0 disables")
    with addon_sandbox() as sandbox:
        candidates: tuple[AddonCandidate, ...] = sandbox.candidates(sandbox.minimal("alpha", requires=("beta",)), sandbox.minimal("beta"), sandbox.minimal("gamma"))
        off: AddonSet = load_addons(_requirements("alpha", "gamma"), candidates, disabled=True)
        Assertion.eq((len(off), off.disabled, off.skipped), (0, True, ("alpha", "gamma")), "disabled run")
        machine: AddonSet = load_addons(_requirements("alpha", "gamma"), candidates, machine_disabled=("beta", "gamma"))
        Assertion.eq((machine.names, machine.skipped, machine.disabled), (("alpha",), ("beta", "gamma"), False), "machine disabled")


def JT_loader_statuses() -> None:
    """
        `addon_statuses` lists every installed or enabled addon sorted by name, with its state (enabled, required,
        available, missing, invalid, disabled), the project constraint, `required_by` and the problem; it never
        raises for a broken addon.

        Returns
        ----------
        None
            Nothing.
    """
    with addon_sandbox() as sandbox:
        candidates: tuple[AddonCandidate, ...] = sandbox.candidates(
            sandbox.minimal("alpha", "1.0.0", requires=("beta",)), sandbox.minimal("beta"), sandbox.minimal("broken", api="2"),
            sandbox.minimal("old", "0.5.0"), sandbox.minimal("spare"),
        )
        statuses: tuple[AddonStatus, ...] = addon_statuses(_requirements("alpha>=1.0", "old>=1", "ghost"), candidates)
        Assertion.eq([status.name for status in statuses], ["alpha", "beta", "broken", "ghost", "old", "spare"], "sorted names")
        Assertion.eq(_states(statuses), {
            "alpha": AddonState.ENABLED, "beta": AddonState.REQUIRED, "broken": AddonState.INVALID, "ghost": AddonState.MISSING,
            "old": AddonState.MISSING, "spare": AddonState.AVAILABLE,
        }, "states")
        by_name: dict[str, AddonStatus] = {status.name: status for status in statuses}
        Assertion.eq((by_name["alpha"].constraint, by_name["beta"].required_by), (">=1.0", ("alpha",)), "constraint and required_by")
        Assertion(by_name["alpha"].manifest is not None and by_name["spare"].manifest is not None, "manifests not imported")
        Assertion(by_name["broken"].manifest is None and "targets API 2" in (by_name["broken"].problem or ""), f"invalid: {by_name['broken'].problem}")
        Assertion(by_name["ghost"].candidate is None and install_command("ghost") in (by_name["ghost"].problem or ""), f"missing: {by_name['ghost'].problem}")
        Assertion.eq(by_name["old"].problem, "0.5.0 is installed, the project needs old>=1", "out of range")
        disabled = addon_statuses(_requirements("alpha"), candidates, disabled=True)
        Assertion(all(status.state is AddonState.DISABLED and status.manifest is None for status in disabled), "disabled run")
        machine = _states(addon_statuses(_requirements("alpha"), candidates, machine_disabled=("beta", "spare")))
        Assertion.eq((machine["alpha"], machine["beta"], machine["spare"]), (AddonState.ENABLED, AddonState.DISABLED, AddonState.DISABLED), "machine disabled")
        Assertion.eq(addon_statuses((), ()), (), "nothing installed nor enabled")
        Assertion.eq(str(parse_requirement("alpha>=1.0")), "alpha>=1.0", "requirement text")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/addons/loader.py and manifest.py: enabling, requires, API checks, disabling, statuses.
JTT_JCCS_ADDONS_Loader: JarTest = JarTest()
JTT_JCCS_ADDONS_Loader.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_ADDONS_Loader.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_ADDONS_Loader))
