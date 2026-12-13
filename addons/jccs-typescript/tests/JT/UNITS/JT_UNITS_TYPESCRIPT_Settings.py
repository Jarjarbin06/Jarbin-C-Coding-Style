from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_typescript.addon import ADDON
from jccs_typescript.errors import TsconfigError, TypeScriptArgumentError, TypeScriptSettingsError, validate_settings
from jccs_typescript.selftest import cases
from jccs_typescript.settings import entry_points_of, glob_problem, test_files_of, tsconfig_of, tsconfig_problem

from ..helpers import kind_label, suite_exit_code


def _refusal(values: dict) -> TypeScriptSettingsError | None:
    """
        The error `validate_settings` raises for some values.

        Parameters
        ----------
        values : dict
            `[addon:typescript]` values.

        Returns
        ----------
        TypeScriptSettingsError | None
            The error, or None when the values are accepted.
    """
    try:
        validate_settings(values)
    except TypeScriptSettingsError as error:
        return error
    return None


def JT_readers_and_defaults() -> None:
    """
        The readers of `[addon:typescript]` give the defaults of plan 27 section 11.2 and the configured values.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq((tsconfig_of({}), entry_points_of({}), test_files_of({})),
                 ("tsconfig.json", (), ("*.test.ts", "*.spec.ts", "*_test.ts", "**/__tests__/**")), "defaults")
    Assertion.eq((tsconfig_of({"tsconfig": " config\\tsconfig.app.json "}), entry_points_of({"entry_points": ("src/index.ts", " ")})),
                 ("config/tsconfig.app.json", ("src/index.ts",)), "configured values")
    Assertion.eq({spec.name: spec.default for spec in (key.spec() for key in ADDON.config)},
                 {"tsconfig": "tsconfig.json", "entry_points": (), "test_files": ("*.test.ts", "*.spec.ts", "*_test.ts", "**/__tests__/**")}, "manifest keys")


def JT_validate_settings() -> None:
    """
        `validate_settings` accepts the defaults and paths inside the project, and refuses with `typescript:E0001`
        and the key a tsconfig path that is absolute or leaves the project and an invalid glob.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_refusal({}), None, "defaults accepted")
    Assertion.eq(_refusal({"tsconfig": "./packages/app/../app/tsconfig.json", "entry_points": ("src/**/*.ts",)}), None, "inside the project")
    for values, key in (({"tsconfig": "../tsconfig.json"}, "tsconfig"), ({"tsconfig": "/etc/tsconfig.json"}, "tsconfig"),
                        ({"tsconfig": "C:/tsconfig.json"}, "tsconfig"), ({"tsconfig": "a/.."}, "tsconfig"),
                        ({"entry_points": ("src/[ab.ts",)}, "entry_points"), ({"test_files": ("../tests/*.ts",)}, "test_files")):
        error: TypeScriptSettingsError | None = _refusal(values)
        Assertion(error is not None, f"{values} refused")
        if error is not None:
            Assertion.eq((error.code, error.key), ("typescript:E0001", key), f"{values}: code and key")
    Assertion.eq((tsconfig_problem("tsconfig.json"), glob_problem("**/__tests__/**"), glob_problem("[a]b.ts")), (None, None, None), "valid values")


def JT_error_classes() -> None:
    """
        The error classes of plan 27 section 12.1 carry their codes and advice.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq([cls.code for cls in (TypeScriptSettingsError, TypeScriptArgumentError, TsconfigError)],
                 ["typescript:E0001", "typescript:E0002", "typescript:E0003"], "codes")
    Assertion(all(cls.advice for cls in (TypeScriptSettingsError, TypeScriptArgumentError, TsconfigError)), "advice")


def JT_file_kinds() -> None:
    """
        The kind of a file without the qualified kind of JCCS follows its name: declaration files win over `*.ts`.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq([kind_label(path) for path in ("a.ts", "a.mts", "a.cts", "a.d.ts", "a.d.mts", "a.d.cts", "a.tsx")],
                 ["source", "source", "source", "declaration", "declaration", "declaration", "tsx"], "kinds")
    Assertion.eq({name: globs for name, globs in ADDON.languages[0].kinds.items()},
                 {"source": ("*.ts", "*.mts", "*.cts"), "declaration": ("*.d.ts", "*.d.mts", "*.d.cts"), "tsx": ("*.tsx",)}, "manifest kinds, source first")


def JT_selftest_cases() -> None:
    """
        The self-test cases of `jccs addons --test typescript` (plan 27, section 12.2) all pass, with unique ids.

        Returns
        ----------
        None
            Nothing.
    """
    ids: list[str] = [case.id for case in cases()]
    Assertion.eq(ids, ["tokens-lossless", "regex-or-division", "asi", "parser-recovery", "type-arguments", "verifier-refuses", "settings-error"], "case ids")
    for case in cases():
        try:
            case.run()
        except AssertionError as error:
            Assertion(False, f"{case.id}: {error}")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_typescript.settings and jccs_typescript.errors (plan 27, sections 11.2 and 12.1), and of the file kinds.
JTT_TYPESCRIPT_UNITS_Settings: JarTest = JarTest()
JTT_TYPESCRIPT_UNITS_Settings.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_TYPESCRIPT_UNITS_Settings.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_TYPESCRIPT_UNITS_Settings))
