import dataclasses
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api import ref
from jccs_api._rulesets import addon_set
from sources.addons.addon_set import EMPTY_ADDONS, AddonSet
from sources.addons.loader import load_addons, parse_requirements
from sources.configs.project import GlobalConfig, ProjectConfig, load_global_config, load_project_config
from sources.constants import CONFIG_FILE_NAME
from sources.errors.addons import AddonLoadError
from sources.errors.base import error_message
from sources.errors.config import ConfigError, ProjectConfigError
from sources.errors.internal import InternalError
from tests.JT.ADDONS.sandbox import addon_sandbox
from tests.JT.helpers import expect_error, suite_exit_code
from tests.JT.LANG.demo_addon.addon import ADDON as DEMO
from tests.JT.LANG.demo_addon.settings import DemoKeywordError


# First line of every project configuration of this group.
HEADER: str = "[jccs]\nversion = 3\n"


def _with_config(text: str, test: Callable[[Path], None]) -> None:
    """
        Write a `.JCCS/.jccs.ini` in a temporary project and run a test on its `.JCCS` directory.

        Parameters
        ----------
        text : str
            Content of the file.
        test : Callable[[Path], None]
            The test, given the `.JCCS` directory.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory(prefix="jt-addons-config-") as directory:
        jccs: Path = Path(directory) / ".JCCS"
        jccs.mkdir()
        (jccs / CONFIG_FILE_NAME).write_text(text, encoding="utf-8")
        test(jccs)


def _load(text: str, addons: Any = None) -> ProjectConfig:
    """
        Load a configuration text (first phase without addons).

        Parameters
        ----------
        text : str
            Content of `.jccs.ini`.
        addons : Any
            `AddonSet` to bind to, or None.

        Returns
        ----------
        ProjectConfig
            The configuration.
    """
    found: list[ProjectConfig] = []
    _with_config(text, lambda directory: found.append(load_project_config(directory, addons)))
    return found[0]


def _refused(text: str, addons: Any, needle: str, line: int | None) -> None:
    """
        Assert that a configuration is refused with a message and, when given, a line number.

        Parameters
        ----------
        text : str
            Content of `.jccs.ini`.
        addons : Any
            `AddonSet` to bind to, or None.
        needle : str
            Part of the expected message.
        line : int | None
            Expected line, or None to skip the check.

        Returns
        ----------
        None
            Nothing.
    """
    def test(directory: Path) -> None:
        error = expect_error(ProjectConfigError, load_project_config, directory, addons, message=f"accepted: {needle}")
        if error is None:
            return
        Assertion(needle in error_message(error), f"message: {error_message(error)}")
        if line is not None:
            Assertion.eq(error.line, line, f"line of: {needle}")

    _with_config(text, test)


def JT_config_defaults() -> None:
    """
        Without file, or with a schema 3 file without the new sections: no language list, no addon, no settings, no
        `[files]`; `addons_bound` says whether the configuration was validated against the addons.

        Returns
        ----------
        None
            Nothing.
    """
    first: ProjectConfig = load_project_config(None)
    Assertion.eq((first.languages, first.addons, dict(first.addon_settings), first.files, first.addons_bound), ((), (), {}, (), False), "defaults")
    Assertion(load_project_config(None, EMPTY_ADDONS).addons_bound, "bound flag")
    config: ProjectConfig = _load(HEADER)
    Assertion.eq((config.languages, config.addons, config.files, config.addons_bound), ((), (), (), False), "empty schema 3 file")


def JT_config_languages() -> None:
    """
        `[jccs] languages` keeps vanilla languages without duplicates, accepts an addon language before binding and
        refuses it with its line once bound to a set without it; a malformed name is always refused.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_load(HEADER + "languages = c, make, c\n").languages, ("c", "make"), "vanilla languages")
    lenient: ProjectConfig = _load(HEADER + "languages =\n    c\n    python\n")
    Assertion.eq(lenient.languages, ("c", "python"), "addon language refused before binding")
    _refused(HEADER + "languages =\n    c\n    python\n", EMPTY_ADDONS, "Unknown language 'python' in [jccs] languages.", 3)
    _refused(HEADER + "languages = mak\n", EMPTY_ADDONS, "Unknown language 'mak'", 3)
    _refused(HEADER + "languages = Not-A-Language\n", None, "Unknown language 'Not-A-Language'", 3)


def JT_config_addons_enable() -> None:
    """
        `[addons] enable` is normalised (spaces, one entry per line or comma), and refuses malformed entries,
        reserved names and an addon listed twice with the line of the key.

        Returns
        ----------
        None
            Nothing.
    """
    config: ProjectConfig = _load(HEADER + "\n[addons]\nenable =\n    python >= 1.0\n    cpp\n")
    Assertion.eq(config.addons, ("python>=1.0", "cpp"), "normalised requirements")
    _refused(HEADER + "\n[addons]\nenable =\n    python\n    python>=2\n", None, "the addon 'python' is listed twice", 5)
    _refused(HEADER + "\n[addons]\nenable = make\n", None, "'make' is built into JCCS, not an addon", 5)
    _refused(HEADER + "\n[addons]\nenable = Python\n", None, "'Python' is not an addon requirement", 5)
    _refused(HEADER + "\n[addons]\nenable = python>=1.*\n", None, "uses '.*' with >=", 5)
    _refused(HEADER + "\n[addons]\nunknown = 1\n", None, "Unknown key 'unknown' in [addons].", 5)


def JT_config_addon_section() -> None:
    """
        `[addon:<name>]` is kept raw before binding, typed with the manifest keys and defaults once bound, and refused
        when the addon is not enabled, for an unknown key, or for an invalid value.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = HEADER + "\n[addons]\nenable = alpha\n\n[addon:alpha]\nwidth = 120\n"
    raw: ProjectConfig = _load(text)
    Assertion.eq(dict(raw.addon_settings), {"alpha": {"width": "120"}}, "raw settings before binding")
    with addon_sandbox() as sandbox:
        candidates = sandbox.candidates(sandbox.fake("alpha"))
        addons: AddonSet = load_addons(parse_requirements(["alpha"]), candidates)
        bound: ProjectConfig = _load(text, addons)
        Assertion.eq(dict(bound.addon_settings["alpha"]), {"width": 120}, "typed settings")
        Assertion(bound.addons_bound, "not bound")
        default: ProjectConfig = _load(HEADER + "\n[addons]\nenable = alpha\n\n[addon:alpha]\n", addons)
        Assertion.eq(dict(default.addon_settings["alpha"]), {"width": 80}, "manifest default")
        _refused(HEADER + "\n[addons]\nenable = alpha\n\n[addon:alpha]\nheight = 3\n", addons, "Unknown key 'height' in [addon:alpha].", 8)
        _refused(HEADER + "\n[addons]\nenable = alpha\n\n[addon:alpha]\nwidth = 0\n", addons, "Invalid value '0' for 'width' in [addon:alpha]: must be >= 1.", 8)
        _refused(HEADER + "\n[addons]\nenable = alpha\n\n[addon:alpha]\nwidth = wide\n", addons, "Invalid value 'wide' for 'width' in [addon:alpha]: must be an integer.", 8)
    _refused(HEADER + "\n[addon:beta]\nwidth = 1\n", None, "Unknown section [addon:beta]: the addon 'beta' is not enabled.", None)


def JT_config_rulesets() -> None:
    """
        A `[rulesets]` key naming an addon language is accepted before binding and refused, with its line, once
        bound to a set that does not provide it; vanilla languages are always accepted.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = HEADER + "\n[rulesets]\nc = epitech\npython = pep8\n"
    first: ProjectConfig = _load(text)
    Assertion.eq(dict(first.rulesets), {"c": "epitech", "python": "pep8"}, "addon language refused before binding")
    _refused(text, EMPTY_ADDONS, "Unknown language 'python' in [rulesets].", 6)
    Assertion.eq(dict(_load(HEADER + "\n[rulesets]\nc = epitech\n", EMPTY_ADDONS).rulesets), {"c": "epitech"}, "vanilla language refused")


def JT_config_files() -> None:
    """
        `[files]` keeps its globs with their case and order, accepts none, a language or `<language>:<kind>`, keeps
        an addon language before binding, and refuses unknown or malformed values with their line.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = HEADER + "\n[files]\n*.H = c\nScripts/Run = make\nbuild/gen/*.c = none\ninclude/*.inc = c:header\n"
    config: ProjectConfig = _load(text, EMPTY_ADDONS)
    Assertion.eq(config.files, (("*.H", "c"), ("Scripts/Run", "make"), ("build/gen/*.c", "none"), ("include/*.inc", "c:header")), "entries")
    Assertion.eq(_load(HEADER + "\n[files]\n*.py = python\n").files, (("*.py", "python"),), "addon language before binding")
    _refused(HEADER + "\n[files]\n*.py = python\n", EMPTY_ADDONS, "Unknown language or file kind 'python' for '*.py' in [files].", 5)
    _refused(HEADER + "\n[files]\n*.x = c:nothing\n", EMPTY_ADDONS, "Unknown language or file kind 'c:nothing'", 5)
    _refused(HEADER + "\n[files]\n*.x = C++\n", None, "Invalid value 'C++' for '*.x' in [files].", 5)


def JT_config_global_disable() -> None:
    """
        The global `[addons] disable` lists addons never loaded on this machine; an unknown key is refused.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(load_global_config(None).disabled_addons, (), "default")
    with tempfile.TemporaryDirectory(prefix="jt-addons-global-") as directory:
        path: Path = Path(directory) / "config.ini"
        path.write_text("[addons]\ndisable =\n    python\n    cpp\n", encoding="utf-8")
        config: GlobalConfig = load_global_config(path)
        Assertion.eq(config.disabled_addons, ("python", "cpp"), "disabled addons")
        path.write_text("[addons]\nenable = python\n", encoding="utf-8")
        expect_error(ConfigError, load_global_config, path, message="[addons] enable accepted in the global config")


def _demo(validator: str | None = "validate_settings") -> AddonSet:
    """
        The `AddonSet` of the test-only demo addon, with another settings validator of its settings module.

        Parameters
        ----------
        validator : str | None
            Attribute of `tests.JT.LANG.demo_addon.settings` (None: no validator).

        Returns
        ----------
        AddonSet
            The set.
    """
    reference: Any = ref(f"tests.JT.LANG.demo_addon.settings:{validator}") if validator is not None else None
    return addon_set((dataclasses.replace(DEMO, validate_settings=reference),))


def JT_config_addon_validation() -> None:
    """
        `Addon.validate_settings` runs when the configuration binds the addons (plan 18, section 7.3): a value it
        refuses is the addon's own `ConfigError` (exit 3, its code) located at the key it names, else at the section;
        without section it validates the defaults; a validator bug is an internal error naming the addon (exit 1); a
        broken reference is an `AddonLoadError`; an addon without validator accepts every typed value.

        Returns
        ----------
        None
            Nothing.
    """
    enable: str = HEADER + "\n[addons]\nenable = demo\n"
    good: ProjectConfig = _load(enable + "\n[addon:demo]\nkeyword = def\n", _demo())
    Assertion.eq(dict(good.addon_settings["demo"]), {"keyword": "def"}, "valid value")
    Assertion(_load(enable, _demo()).addons_bound, "defaults refused")

    def refused(directory: Path) -> None:
        error: DemoKeywordError | None = expect_error(DemoKeywordError, load_project_config, directory, _demo(), message="bad keyword accepted")
        if error is None:
            return
        Assertion.eq((error.code, int(error.exit_code), error.key, error.line), ("demo:E0001", 3, "keyword", 9), "located error")
        Assertion.eq(error_message(error), f"{directory / CONFIG_FILE_NAME}:9: Invalid function keyword 'while' in [addon:demo].", "message")
        Assertion.eq(error.hint, DemoKeywordError.advice, "hint")

    def located(expected: int | None) -> Callable[[Path], None]:
        def test(directory: Path) -> None:
            error: DemoKeywordError | None = expect_error(DemoKeywordError, load_project_config, directory, _demo("refuse_settings"), message="value accepted")
            if error is not None:
                Assertion.eq((error.path, error.line), (str(directory / CONFIG_FILE_NAME), expected), "location without key")
                Assertion("The demo settings {'keyword': 'fn'} are refused." in error_message(error), f"message: {error_message(error)}")
        return test

    _with_config(enable + "\n[addon:demo]\n# comment\nKeyword = while\n", refused)
    _with_config(enable + "\n[addon:demo]\nkeyword = fn\n", located(7))
    _with_config(enable, located(None))
    Assertion.eq(dict(_load(enable + "\n[addon:demo]\nkeyword = while\n", _demo(None)).addon_settings["demo"]), {"keyword": "while"}, "no validator")

    def crashed(directory: Path) -> None:
        error: InternalError | None = expect_error(InternalError, load_project_config, directory, _demo(), message="validator bug hidden")
        if error is None:
            return
        Assertion.eq((int(error.exit_code), error_message(error)), (1, "internal error in addon jccs-demo 0: validate_settings raised RuntimeError: demo validator bug"),
                     "internal error")
        Assertion.eq(error.hint, "Report it at https://example.org/demo/issues.", "issues hint")

    _with_config(enable + "\n[addon:demo]\nkeyword = CRASHVALIDATOR\n", crashed)
    for target, needle in (("missing", "names a missing attribute 'missing'"), ("PROJECT_FILE", "validate_settings names a str, not a function")):
        _with_config(enable, lambda directory, target=target, needle=needle: Assertion(
            needle in error_message(expect_error(AddonLoadError, load_project_config, directory, _demo(target), message=f"{target} accepted") or AddonLoadError("")),
            f"broken reference {target}"))


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the schema 3 configuration of addons (sources/configs/project.py): languages, [addons], [addon:<name>]
# and its validator, [rulesets] and [files] before and after binding, and the global [addons] disable.
JTT_JCCS_ADDONS_Config: JarTest = JarTest()
JTT_JCCS_ADDONS_Config.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_ADDONS_Config.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_ADDONS_Config))
