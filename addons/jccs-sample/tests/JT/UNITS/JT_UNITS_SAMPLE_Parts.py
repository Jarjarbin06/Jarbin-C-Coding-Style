from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api import ExitCode, ref
from jccs_api.testing import SelfTestCase
from jccs_sample.addon import ADDON
from jccs_sample.constants import DEFAULT_MAX_STATEMENTS
from jccs_sample.errors import SampleSettingsError
from jccs_sample.primitives import PRIMITIVES, statement_limit
from jccs_sample.fixers import FIXERS
from jccs_sample.selftest import cases
from jccs_sample.settings import validate_settings

from ..helpers import suite_exit_code


def JT_manifest_fields() -> None:
    """
        The manifest declares the language `sample` for `*.smp`, its data folders and its config key.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq((ADDON.name, ADDON.api), ("sample", 1), "name and api")
    Assertion.eq([(language.name, dict(language.kinds)) for language in ADDON.languages], [("sample", {"source": ("*.smp",)})], "languages")
    Assertion.eq((ADDON.rulesets, ADDON.presets), ("rulesets", "presets"), "data folders")
    Assertion.eq([(key.name, key.default, key.minimum) for key in ADDON.config], [("max_statements", DEFAULT_MAX_STATEMENTS, 1)], "config")


def JT_primitives_and_fixers() -> None:
    """
        Two primitives and one fixer, with bare kinds.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq([primitive.kind for primitive in PRIMITIVES], ["keyword_case", "statement_count"], "primitives")
    Assertion.eq([fixer.kind for fixer in FIXERS], ["lowercase_keyword"], "fixers")


def JT_statement_limit() -> None:
    """
        `statement_limit` reads `max_statements` and defaults to 20.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq((statement_limit({}), statement_limit({"max_statements": 7})), (DEFAULT_MAX_STATEMENTS, 7), "values")


def JT_validate_settings() -> None:
    """
        The manifest names `validate_settings`, which accepts the defaults and a whole number of 1 or more, and refuses
        anything else with `sample:E0001` on the key `max_statements`.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(ADDON.validate_settings, ref("jccs_sample.settings:validate_settings"), "manifest reference")
    validate_settings({})
    validate_settings({"max_statements": 1})
    for value in (0, -3, "5", True):
        try:
            validate_settings({"max_statements": value})
        except SampleSettingsError as error:
            Assertion.eq((error.code, error.exit_code, error.key), ("sample:E0001", ExitCode.CONFIG, "max_statements"), f"error of {value!r}")
        else:
            Assertion(False, f"{value!r} accepted")


def JT_selftest_cases() -> None:
    """
        The two self-test cases of the manifest exist and pass.

        Returns
        ----------
        None
            Nothing.
    """
    found: tuple[SelfTestCase, ...] = cases()
    Assertion.eq([case.id for case in found], ["tokens-lossless", "settings-error"], "ids")
    for case in found:
        case.run()


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of the manifest, primitives, fixers, error and self-test cases of the sample addon.
JTT_SAMPLE_UNITS_Parts: JarTest = JarTest()
JTT_SAMPLE_UNITS_Parts.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_SAMPLE_UNITS_Parts.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_SAMPLE_UNITS_Parts))
