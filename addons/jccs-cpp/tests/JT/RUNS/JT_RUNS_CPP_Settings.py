import configparser
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api import ExitCode
from jccs_api.errors import ConfigError
from jccs_api.testing import CheckResult, run_check
from jccs_cpp.addon import ADDON

from ..helpers import suite_exit_code


# Folder of the presets of the addon.
PRESETS: Path = Path(__file__).resolve().parents[3] / "jccs_cpp" / "presets"

# A small C++ project: a header with `#pragma once` and a source with a C-style cast.
FILES: dict[str, str | bytes] = {
    "include/shapes.h": "#pragma once\nclass Circle {\n public:\n  double Area() const;\n};\n",
    "src/shapes.cc": "#include \"shapes.h\"\ndouble Circle::Area() const { return (double)1; }\n",
}


def _refusal(config: str) -> ConfigError:
    """
        The configuration error of a run, which must stop before any file is analysed.

        Parameters
        ----------
        config : str
            Content of `.JCCS/jccs.ini`.

        Returns
        ----------
        ConfigError
            The error the run raised.
    """
    try:
        run_check(FILES, config, addons=(ADDON,))
    except ConfigError as error:
        return error
    raise AssertionError("the configuration is accepted")


def _preset(name: str) -> tuple[configparser.ConfigParser, str]:
    """
        A preset of the addon, parsed, and its configuration sections as `jccs.ini` text.

        Parameters
        ----------
        name : str
            Preset name without the addon (`core`).

        Returns
        ----------
        tuple[configparser.ConfigParser, str]
            The parsed preset and the text of every section but `[preset]`.
    """
    text: str = (PRESETS / f"{name}.ini").read_text(encoding="utf-8")
    parser: configparser.ConfigParser = configparser.ConfigParser(interpolation=None)
    parser.optionxform = str  # type: ignore[assignment, method-assign]
    parser.read_string(text)
    config: str = text[text.index("\n[", text.index("[preset]") + 1) + 1:]
    return parser, config


def JT_project_name_refused() -> None:
    """
        `[addon:cpp] project_name` without a letter or digit stops the run with exit code 3 (`cpp:E0001`), at the line
        of the key.

        Returns
        ----------
        None
            Nothing.
    """
    error: ConfigError = _refusal("[jccs]\nversion = 3\n\n[addon:cpp]\nstandard = 17\nproject_name = --\n")
    Assertion.eq((int(error.exit_code), error.code, error.key, error.line), (int(ExitCode.CONFIG), "cpp:E0001", "project_name", 6), "refusal")
    Assertion("gives an empty identifier" in error.detail, "message")


def JT_standard_refused() -> None:
    """
        An unknown `[addon:cpp] standard` stops the run with exit code 3 at the line of the key (the enum of the key).

        Returns
        ----------
        None
            Nothing.
    """
    error: ConfigError = _refusal("[jccs]\nversion = 3\n\n[addon:cpp]\nstandard = 98\n")
    Assertion.eq((int(error.exit_code), error.line), (int(ExitCode.CONFIG), 5), "refusal")
    Assertion("standard" in error.detail, "message")


def JT_valid_settings() -> None:
    """
        A valid `project_name` and every standard are accepted; the defaults need no `[addon:cpp]` section.

        Returns
        ----------
        None
            Nothing.
    """
    configs: tuple[str, ...] = ("", "[addon:cpp]\nproject_name = my-lib\n", *(f"[addon:cpp]\nstandard = {standard}\n" for standard in ADDON.config[0].choices))
    Assertion.eq(ADDON.config[0].choices, ("11", "14", "17", "20", "23"), "standards")
    for config in configs:
        result: CheckResult = run_check(FILES, config, addons=(ADDON,))
        Assertion.eq(sorted(result.report.project.files), ["include/shapes.h", "src/shapes.cc"], config or "defaults")


def JT_presets_content() -> None:
    """
        Each preset is schema 3, names its ruleset, keeps C out (`languages = cpp`), gives `*.h` to C++, targets C++20
        and honours inline suppression with the NOLINT forms (`[suppressions]`, plan 25 section 10.3); nothing else
        (no rule argument: the conventions stay in the rulesets).

        Returns
        ----------
        None
            Nothing.
    """
    for name, fail_on in (("core", "major"), ("google", "minor")):
        parser, _ = _preset(name)
        Assertion.eq((parser["preset"]["name"], parser["preset"]["schema"]), (name, "3"), f"{name} [preset]")
        Assertion.eq(dict(parser["rulesets"]), {"cpp": name}, f"{name} [rulesets]")
        Assertion.eq(dict(parser["jccs"]), {"languages": "cpp", "fail_on": fail_on}, f"{name} [jccs]")
        Assertion.eq(dict(parser["files"]), {"*.h": "cpp:header"}, f"{name} [files]")
        Assertion.eq(dict(parser["addon:cpp"]), {"standard": "20"}, f"{name} [addon:cpp]")
        Assertion.eq(dict(parser["suppressions"]), {"policy": "allow", "native": "all", "unused": "info"}, f"{name} [suppressions]")
        Assertion.eq(sorted(parser.sections()), ["addon:cpp", "files", "jccs", "preset", "rules", "rulesets", "suppressions"], f"{name} sections")


def JT_presets_run() -> None:
    """
        A run with the configuration of each preset checks `*.h` as a C++ header with the rules of its set only.

        Returns
        ----------
        None
            Nothing.
    """
    for name, prefix in (("core", "CPPCORE-"), ("google", "CPPGOOGLE-")):
        _, config = _preset(name)
        result: CheckResult = run_check(FILES, config, addons=(ADDON,))
        kinds: dict[str, str] = {path: file.kind for path, file in result.report.project.files.items()}
        Assertion.eq(kinds, {"include/shapes.h": "cpp:header", "src/shapes.cc": "cpp:source"}, f"{name} kinds")
        codes: set[str] = {diagnostic.code for diagnostic in result.diagnostics if diagnostic.code and not diagnostic.rule_id.startswith("jccs/")}
        Assertion(codes and all(code.startswith(prefix) for code in codes), f"{name} codes: {sorted(codes)}")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# `[addon:cpp]` validation in a run (exit code 3 at the line of the key) and the presets `cpp:core` and `cpp:google`.
JTT_CPP_RUNS_Settings: JarTest = JarTest()
JTT_CPP_RUNS_Settings.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_CPP_RUNS_Settings.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_CPP_RUNS_Settings))
