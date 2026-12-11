from pathlib import Path
from types import SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.addons.addon_set import EMPTY_ADDONS, AddonSet, LoadedAddon, resolve_reference
from sources.addons.discovery import AddonCandidate
from sources.addons.loader import load_addons, parse_requirements
from sources.constants import ADDON_ORIGIN_PREFIX
from sources.enums import AddonSource
from sources.errors.addons import AddonConflictError, AddonLoadError
from sources.errors.base import error_message
from sources.rules.primitives.registry import PRIMITIVE_REGISTRY
from tests.JT.ADDONS.sandbox import AddonSandbox, addon_sandbox
from tests.JT.helpers import expect_error, suite_exit_code


def _load(sandbox: AddonSandbox, *directories: Path) -> AddonSet:
    """
        Enable and load every addon of some source directories.

        Parameters
        ----------
        sandbox : AddonSandbox
            The sandbox.
        *directories : Path
            Addon source directories.

        Returns
        ----------
        AddonSet
            The loaded addons.
    """
    candidates: tuple[AddonCandidate, ...] = sandbox.candidates(*directories)
    return load_addons(parse_requirements(candidate.name for candidate in candidates), candidates)


def _stub(name: str, *languages: str) -> LoadedAddon:
    """
        A loaded addon whose manifest only declares language names (kinds are refused before their specs are read).

        Parameters
        ----------
        name : str
            Addon name.
        *languages : str
            Language names.

        Returns
        ----------
        LoadedAddon
            The addon.
    """
    candidate: AddonCandidate = AddonCandidate(name, f"jccs-{name}", "1.0", "x:y", AddonSource.INSTALLED)
    manifest: Any = SimpleNamespace(languages=tuple(SimpleNamespace(name=language, kind_specs=lambda package: ()) for language in languages))
    return LoadedAddon(candidate, manifest)


def JT_set_empty() -> None:
    """
        EMPTY_ADDONS has no addon, the vanilla package only, and the vanilla registries.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq((len(EMPTY_ADDONS), EMPTY_ADDONS.names, EMPTY_ADDONS.packages), (0, (), ("jccs",)), "empty set")
    Assertion.eq(EMPTY_ADDONS.addon_languages, (), "no addon language")
    Assertion(EMPTY_ADDONS.primitives is PRIMITIVE_REGISTRY, "vanilla primitives not reused")
    Assertion.eq(dict(EMPTY_ADDONS.fixers), {}, "no addon fixer")
    Assertion.eq(EMPTY_ADDONS.languages.languages, ("c", "make"), "vanilla languages")
    Assertion.eq((EMPTY_ADDONS.ruleset_folders(), EMPTY_ADDONS.preset_directories(), EMPTY_ADDONS.config_keys("fake")), ((), (), ()), "no data")


def JT_set_fake_addon() -> None:
    """
        The fake addon: its language and kinds join the vanilla ones, its frontend is resolved with the addon that
        provides it (name and version), its origin is `addon:<name>`, its ruleset folder and config keys are found.

        Returns
        ----------
        None
            Nothing.
    """
    with addon_sandbox() as sandbox:
        addons: AddonSet = _load(sandbox, sandbox.fake("alpha"))
        Assertion.eq((addons.names, addons.packages, addons.addon_languages), (("alpha",), ("jccs", "alpha"), ("alpha",)), "names")
        Assertion.eq((addons.language_owner("alpha"), addons.language_owner("c"), addons.language_owner("nope")), ("alpha", None, None), "owners")
        addon: LoadedAddon | None = addons.get("alpha")
        Assertion(addon is not None and addon.origin == ADDON_ORIGIN_PREFIX + "alpha" and "alpha" in addons, "origin")
        kinds: Any = addons.kinds
        Assertion.eq(kinds.languages, ("c", "make", "alpha"), "kind languages")
        Assertion.eq(kinds.of_language("alpha"), frozenset({"alpha:source", "alpha:build"}), "kinds")
        Assertion(kinds.resolve("alpha") is not None and kinds.resolve("alpha:source") is not None, "addon kinds not resolved")
        languages: Any = addons.languages
        Assertion.eq(languages.languages, ("c", "make", "alpha"), "frontend languages")
        frontend: Any = languages.frontend("alpha")
        Assertion(frontend is not None and type(frontend).__name__ == "FakeFrontend" and frontend.name == "alpha", f"frontend: {frontend}")
        origin: Any = languages.origin("alpha")
        Assertion.eq((origin.addon, origin.version), ("alpha", "1.2.0"), "language origin")
        Assertion.eq((languages.origin("c"), languages.origin("make")), (None, None), "vanilla origins")
        folders = addons.ruleset_folders()
        Assertion.eq([(item.name, folder.name) for item, folder in folders], [("alpha", "alphaset")], "ruleset folders")
        Assertion.eq([spec.name for spec in addons.config_keys("alpha")], ["width"], "config keys")
        Assertion.eq(addons.preset_directories(), (), "no preset directory")


def JT_set_qualified_registries() -> None:
    """
        Addon primitives and fixers are registered under their package (`alpha:alpha_lines`, `alpha:alpha_fix`) next
        to the vanilla ones, with the addon origin.

        Returns
        ----------
        None
            Nothing.
    """
    with addon_sandbox() as sandbox:
        addons: AddonSet = _load(sandbox, sandbox.fake("alpha"))
        primitives: Any = addons.primitives
        Assertion("alpha:alpha_lines" in primitives, "addon primitive missing")
        Assertion.eq(primitives.entry("alpha:alpha_lines").origin, "addon:alpha", "primitive origin")
        Assertion(all(entry.qualified in primitives for entry in PRIMITIVE_REGISTRY.items()), "vanilla primitives lost")
        Assertion.eq(list(addons.fixers), ["alpha:alpha_fix"], "fixers")
        names: Any = addons.fixer_names
        Assertion("alpha:alpha_fix" in names, "addon fixer name missing")
        Assertion.eq((addons.fixer_languages["alpha:alpha_fix"], addons.fixer_languages["fix_spacing"]), (("alpha",), ("c",)), "fixer languages")


def JT_set_kind_conflicts() -> None:
    """
        Two addons claiming the same file pattern with the same strength, two addons providing the same language,
        and an addon providing a vanilla language are AddonConflictError (exit 3).

        Returns
        ----------
        None
            Nothing.
    """
    with addon_sandbox() as sandbox:
        claim: AddonSet = _load(sandbox, sandbox.fake("alpha"), sandbox.fake("beta", replace={"*.beta": "*.alpha"}))
        error = expect_error(AddonConflictError, lambda: claim.kinds, message="pattern claimed twice accepted")
        if error is not None:
            Assertion("'*.alpha' is claimed by two addons: alpha and beta" in error_message(error), error_message(error))
            Assertion(error.hint is not None and "[files]" in error.hint, f"hint: {error.hint}")
        both: AddonSet = _load(sandbox, sandbox.fake("gamma"), sandbox.fake("delta"))
        Assertion.eq(both.kinds.languages[-2:], ("delta", "gamma"), "two addons with distinct patterns")
    same = AddonSet((_stub("one", "shared"), _stub("two", "shared")))
    error = expect_error(AddonConflictError, lambda: same.kinds, message="language provided twice accepted")
    Assertion(error is not None and "provided by two addons: one and two" in error_message(error), "same language message")
    vanilla = AddonSet((_stub("one", "make"),))
    error = expect_error(AddonConflictError, lambda: vanilla.kinds, message="vanilla language accepted")
    Assertion(error is not None and "provides the language 'make', which is built into JCCS" in error_message(error), "vanilla message")


def JT_set_broken_references() -> None:
    """
        A broken reference is an AddonLoadError naming the addon and the field, raised when the registry is first
        used: a missing attribute, a frontend that is not a LanguageFrontend, a primitives value that is not a
        sequence of primitives.

        Returns
        ----------
        None
            Nothing.
    """
    with addon_sandbox() as sandbox:
        missing: AddonSet = _load(sandbox, sandbox.fake("alpha", replace={"primitives:PRIMITIVES": "primitives:NOTHING"}))
        Assertion(len(missing) == 1, "a broken reference fails at load time")
        error = expect_error(AddonLoadError, lambda: missing.primitives, message="missing attribute accepted")
        Assertion(error is not None and error_message(error).startswith("jccs-alpha 1.2.0: primitives:") and "NOTHING" in error_message(error), "missing message")
        frontend: AddonSet = _load(sandbox, sandbox.fake("beta", replace={"frontend:FakeFrontend": "primitives:PRIMITIVES"}))
        error = expect_error(AddonLoadError, lambda: frontend.languages, message="non-frontend accepted")
        Assertion(error is not None and "languages.beta.frontend names a tuple, not a LanguageFrontend" in error_message(error), "frontend message")
        not_sequence: AddonSet = _load(sandbox, sandbox.fake("gamma", replace={"fixers:FIXERS": "fixers:FakeFix"}))
        error = expect_error(AddonLoadError, lambda: not_sequence.fixers, message="fixer class accepted")
        Assertion(error is not None and "fixers must name a sequence of instances" in error_message(error), "sequence message")
        wrong_items: AddonSet = _load(sandbox, sandbox.fake("delta", replace={"primitives:PRIMITIVES": "fixers:FIXERS"}))
        error = expect_error(AddonLoadError, lambda: wrong_items.primitives, message="fixer accepted as primitive")
        Assertion(error is not None and "not a Primitive instance" in error_message(error), "item message")


def JT_set_resolve_reference() -> None:
    """
        `resolve_reference` returns a plain object unchanged and wraps an import failure in an AddonLoadError naming
        the addon.

        Returns
        ----------
        None
            Nothing.
    """
    from jccs_api import ref

    addon: LoadedAddon = _stub("one")
    Assertion.eq(resolve_reference(addon, "errors", 42), 42, "plain object changed")
    error = expect_error(AddonLoadError, resolve_reference, addon, "errors", ref("jt_addons_nowhere.errors"), message="missing module accepted")
    Assertion(error is not None and error_message(error).startswith("jccs-one 1.0: errors:"), "message")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/addons/addon_set.py: kinds, languages, primitives and fixers of the loaded addons.
JTT_JCCS_ADDONS_AddonSet: JarTest = JarTest()
JTT_JCCS_ADDONS_AddonSet.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_ADDONS_AddonSet.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_ADDONS_AddonSet))
