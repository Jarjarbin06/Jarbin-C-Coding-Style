from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api import ExitCode
from jccs_api.testing import check_manifest
from jccs_cpp.addon import ADDON, HEADER_GLOBS, SOURCE_GLOBS
from jccs_cpp.errors import CppArgumentError, CppSettingsError
from jccs_cpp.frontend import CppFrontend
from jccs_cpp.selftest import cases
from jccs_cpp.settings import project_identifier, standard_of, validate_settings

from ..helpers import suite_exit_code


def JT_manifest() -> None:
    """
        The manifest declares the language `cpp` with its two kinds (`*.h` included), the `[addon:cpp]` keys with
        their defaults, and passes `check_manifest` (no `sources` import).

        Returns
        ----------
        None
            Nothing.
    """
    language = ADDON.languages[0]
    Assertion.eq((language.name, dict(language.kinds)), ("cpp", {"source": SOURCE_GLOBS, "header": HEADER_GLOBS}), "language")
    Assertion("*.h" in HEADER_GLOBS and "*.inl" not in HEADER_GLOBS + SOURCE_GLOBS and "*.cppm" not in SOURCE_GLOBS, "claimed globs")
    Assertion.eq([(key.name, key.default) for key in ADDON.config], [("standard", "20"), ("project_name", "")], "config keys")
    Assertion.eq(ADDON.config[0].choices, ("11", "14", "17", "20", "23"), "standards")
    Assertion.eq(check_manifest(ADDON), (), "check_manifest")
    Assertion.eq((ADDON.presets, ADDON.validate_settings.target), ("presets", "jccs_cpp.settings:validate_settings"), "presets and validator")


def JT_settings() -> None:
    """
        `standard_of` reads the standard (default 20, unknown values give the default); `project_identifier`
        normalises `project_name`, falls back to the root name, and refuses an empty identifier with `cpp:E0001`;
        the frontend reads the standard from its settings.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq([standard_of(value) for value in ({}, {"standard": "11"}, {"standard": "23"}, {"standard": "98"}, {"standard": None})],
                 [20, 11, 23, 20, 20], "standard")
    Assertion.eq(project_identifier({"project_name": " my lib-2 "}, "x"), "MY_LIB_2", "project name")
    Assertion.eq(project_identifier({}, "jccs-cpp"), "JCCS_CPP", "root name")
    try:
        project_identifier({"project_name": "+++"}, "x")
        Assertion(False, "an empty identifier is accepted")
    except CppSettingsError as error:
        Assertion.eq(error.code, "cpp:E0001", "code")
    Assertion.eq((CppFrontend().standard, CppFrontend().with_settings({"standard": "17"}).standard), (20, 17), "frontend standard")


def JT_validate_settings() -> None:
    """
        `validate_settings` accepts the defaults and every standard, and refuses an unknown standard and a
        `project_name` without a letter or digit with `cpp:E0001`, naming the key so that JCCS reports its line.

        Returns
        ----------
        None
            Nothing.
    """
    for standard in ("11", "14", "17", "20", "23"):
        validate_settings({"standard": standard, "project_name": ""})
    validate_settings({"standard": "20", "project_name": "my lib"})
    for values, key in (({"standard": "98", "project_name": ""}, "standard"), ({"standard": "20", "project_name": "--"}, "project_name")):
        try:
            validate_settings(values)
            Assertion(False, f"{values} is accepted")
        except CppSettingsError as error:
            Assertion.eq((error.code, error.key, bool(error.hint)), ("cpp:E0001", key, True), key)


def JT_errors() -> None:
    """
        The addon errors carry their codes and advice and never use the exit code of an outcome.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq((CppSettingsError.code, CppArgumentError.code), ("cpp:E0001", "cpp:E0002"), "codes")
    Assertion(all(error.advice for error in (CppSettingsError, CppArgumentError)), "advice")
    outcomes: set[int] = {int(ExitCode.OK), int(ExitCode.FINDINGS)}
    Assertion(int(CppSettingsError("x").exit_code) not in outcomes, "exit code")


def JT_selftest() -> None:
    """
        The self-test cases of plan 24 section 12.2 exist and pass.

        Returns
        ----------
        None
            Nothing.
    """
    found = cases()
    Assertion.eq([case.id for case in found], ["tokens-lossless", "parser-recovery", "template-closing", "verifier-refuses", "settings-error"], "ids")
    for case in found:
        case.run()


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of the manifest, settings, errors and self-test cases.
JTT_CPP_UNITS_Parts: JarTest = JarTest()
JTT_CPP_UNITS_Parts.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_CPP_UNITS_Parts.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_CPP_UNITS_Parts))
