import configparser
import importlib.util
from pathlib import Path
from types import ModuleType

from jarbin_toolkit_jartest import JarTest, Assertion


# Folder of the addon.
ADDON_DIRECTORY: Path = Path(__file__).resolve().parents[3]

# Folder of the presets shipped with the package.
PRESETS_DIRECTORY: Path = ADDON_DIRECTORY / "jccs_python" / "presets"

# Ruleset selected by each guide preset.
GUIDE_PRESETS: dict[str, str] = {"pep8": "pep8", "google": "google", "pep257": "pep257"}


def _preset(name: str) -> configparser.ConfigParser:
    """
        Read a preset of the package.

        Parameters
        ----------
        name : str
            Preset name.

        Returns
        ----------
        configparser.ConfigParser
            Its sections.
    """
    parser: configparser.ConfigParser = configparser.ConfigParser(interpolation=None, delimiters=("=",))
    parser.optionxform = str  # type: ignore[assignment, method-assign]
    parser.read(PRESETS_DIRECTORY / f"{name}.ini", encoding="utf-8")
    return parser


def JT_package_presets_select_their_set() -> None:
    """
        Each guide preset (schema 3) selects its own ruleset, checks Python only, fails on minor findings and honours
        the JCCS and native suppression comments.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(sorted(path.stem for path in PRESETS_DIRECTORY.glob("*.ini")), ["google", "pep257", "pep8", "relaxed"], "presets")
    for name, ruleset in GUIDE_PRESETS.items():
        preset: configparser.ConfigParser = _preset(name)
        Assertion.eq(preset["preset"]["name"], name, f"{name}: name")
        Assertion.eq(preset["preset"]["schema"], "3", f"{name}: schema")
        Assertion.eq(dict(preset["rulesets"]), {"python": ruleset}, f"{name}: rulesets")
        Assertion.eq(preset["jccs"]["languages"], "python", f"{name}: languages")
        Assertion.eq(preset["jccs"]["fail_on"], "minor", f"{name}: fail_on")
        Assertion.eq(preset["jccs"]["max_errors"], "0", f"{name}: max_errors")
        Assertion.eq(dict(preset["suppressions"]), {"policy": "allow", "native": "all", "unused": "info"}, f"{name}: suppressions")


def JT_package_relaxed_preset() -> None:
    """
        `python:relaxed` extends `python:pep8`, allows 99-column code lines and fails on major findings only.

        Returns
        ----------
        None
            Nothing.
    """
    preset: configparser.ConfigParser = _preset("relaxed")
    Assertion.eq(preset["preset"]["extends"], "python:pep8", "extends")
    Assertion.eq(preset["rule:PYPEP8-E501"]["max_line_length"], "99", "max_line_length")
    Assertion.eq(preset["jccs"]["fail_on"], "major", "fail_on")
    Assertion("rulesets" not in preset, "relaxed keeps the ruleset of python:pep8")
    Assertion("suppressions" not in preset, "relaxed keeps the suppressions of python:pep8")


def JT_package_rule_pages_up_to_date() -> None:
    """
        The pages of `docs/rules/` equal a fresh run of `scripts/generate_docs.py`.

        Returns
        ----------
        None
            Nothing.
    """
    spec = importlib.util.spec_from_file_location("jccs_python_generate_docs", ADDON_DIRECTORY / "scripts" / "generate_docs.py")
    assert spec is not None and spec.loader is not None
    module: ModuleType = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    stale: list[str] = module.outdated()
    Assertion.eq(stale, [], "pages to regenerate with scripts/generate_docs.py")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of the presets and of the generated rule reference.
JTT_PYTHON_UNITS_Package: JarTest = JarTest()
JTT_PYTHON_UNITS_Package.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_PYTHON_UNITS_Package.run()
    raise SystemExit(JTT_EXIT_CODE)
