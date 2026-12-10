import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.addons.addon_set import EMPTY_ADDONS, AddonSet
from sources.addons.loader import load_addons, parse_requirements
from sources.configs.project import GlobalConfig, ProjectConfig, load_global_config, load_project_config
from sources.constants import CONFIG_FILE_NAME
from sources.errors.base import error_message
from sources.errors.config import ConfigError, ProjectConfigError
from tests.JT.ADDONS.sandbox import addon_sandbox
from tests.JT.helpers import expect_error, suite_exit_code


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
    _refused(HEADER + "\n[addons]\nunknown = 1\n", None, "unknown", None)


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
        _refused(HEADER + "\n[addons]\nenable = alpha\n\n[addon:alpha]\nheight = 3\n", addons, "height", None)
        _refused(HEADER + "\n[addons]\nenable = alpha\n\n[addon:alpha]\nwidth = 0\n", addons, "width", None)
        _refused(HEADER + "\n[addons]\nenable = alpha\n\n[addon:alpha]\nwidth = wide\n", addons, "width", None)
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
    Assertion(first is not None, "addon language refused before binding")
    _refused(text, EMPTY_ADDONS, "Unknown language 'python' in [rulesets].", 6)
    Assertion(_load(HEADER + "\n[rulesets]\nc = epitech\n", EMPTY_ADDONS) is not None, "vanilla language refused")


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


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the schema 3 configuration of addons (sources/configs/project.py): languages, [addons], [addon:<name>],
# [rulesets] and [files] before and after binding, and the global [addons] disable.
JTT_JCCS_ADDONS_Config: JarTest = JarTest()
JTT_JCCS_ADDONS_Config.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_ADDONS_Config.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_ADDONS_Config))
