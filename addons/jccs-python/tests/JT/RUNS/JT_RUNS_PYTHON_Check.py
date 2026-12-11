import sys
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api import ExitCode
from jccs_api.testing import CheckResult, run_check
from jccs_python.addon import ADDON
from jccs_python.errors import ModuleNameError, TargetVersionError
from jccs_python.settings import validate_settings

from ..helpers import suite_exit_code


# Configuration that turns off every rule of the addon: the tests of file kinds, units and settings select no Python
# rule, so that only the vanilla rules run (they report the files that no language claims).
NO_PYTHON_RULES: str = "[rules]\ndisable = python:*\n"

# Invalid `[addon:python]` values and the error each one raises.
INVALID_SETTINGS: tuple[tuple[str, type], ...] = (
    ("[addon:python]\ntarget_version = 2.7\n", TargetVersionError),
    ("[addon:python]\nknown_first_party = 1bad\n", ModuleNameError),
)

# A small project: sources, a stub, a Windows script, scripts claimed or not by their shebang, and a text file.
PROJECT: dict[str, str] = {
    "app/__init__.py": "",
    "app/core.py": "def run() -> int:\n    return 1\n",
    "app/core.pyi": "def run() -> int: ...\n",
    "gui.pyw": "print('window')\n",
    "scripts/run": "#!/usr/bin/env python3\nprint('run')\n",
    "scripts/old": "#!/usr/bin/env python3.12\nprint('old')\n",
    "notes.txt": "not python\n",
}


def _project(config: str = "") -> Any:
    """
        Project context of an in-memory run of the project with the addon, every rule of the addon turned off: the
        vanilla rules only report the files that no language claims.

        Parameters
        ----------
        config : str
            Content of `.JCCS/.jccs.ini`, after the `[rules]` section that turns the rules of the addon off.

        Returns
        ----------
        Any
            The project context of the report.
    """
    result: CheckResult = run_check(PROJECT, NO_PYTHON_RULES + config, addons=(ADDON,))
    Assertion.eq(sorted({code.split(":")[0] for code in result.codes}), ["notes.txt", "scripts/old"], "findings only on the files no language claims")
    Assertion.eq(result.outcome.exit_code, ExitCode.OK, "exit code")
    return result.report.project


def JT_check_file_kinds() -> None:
    """
        The language claims `*.py`, `*.pyw`, `*.pyi` and the `python3` shebang; a versioned shebang is not claimed.

        Returns
        ----------
        None
            Nothing.
    """
    project: Any = _project()
    kinds: dict[str, str] = {path: project.files[path].kind for path in PROJECT}
    Assertion.eq(kinds["app/core.py"], "python:source", "module")
    Assertion.eq(kinds["app/core.pyi"], "python:stub", "stub")
    Assertion.eq(kinds["gui.pyw"], "python:source", "Windows script")
    Assertion.eq(kinds["scripts/run"], "python:source", "python3 shebang")
    Assertion(not kinds["scripts/old"].startswith("python:"), "python3.12 shebang not claimed")
    Assertion(not kinds["notes.txt"].startswith("python:"), "text file")


def JT_check_units_through_jccs() -> None:
    """
        JCCS analyses the files with the frontend of the addon, configured with the `[addon:python]` settings.

        Returns
        ----------
        None
            Nothing.
    """
    unit: Any = _project().language_unit("app/core.py")
    Assertion.eq((unit.tree.children[0].fields["name"], unit.target, unit.errors), ("run", (sys.version_info.major, sys.version_info.minor), ()), "default")
    configured: Any = _project("[addon:python]\ntarget_version = 3.9\n").language_unit("app/core.py")
    Assertion.eq(configured.target, (3, 9), "target_version of the project")


def _project_with(files: dict[str, str], config: str = "") -> Any:
    """
        Project context of an in-memory run of the project plus some files, every rule of the addon turned off.

        Parameters
        ----------
        files : dict[str, str]
            Files added to the project (`pyproject.toml`).
        config : str
            Content of `.JCCS/.jccs.ini`, after the `[rules]` section.

        Returns
        ----------
        Any
            The project context of the report.
    """
    return run_check({**PROJECT, **files}, NO_PYTHON_RULES + config, addons=(ADDON,)).report.project


def JT_check_target_from_pyproject() -> None:
    """
        `target_version = auto` takes the lower bound of `requires-python` of the project file `pyproject.toml`; an
        explicit `target_version` wins over it.

        Returns
        ----------
        None
            Nothing.
    """
    pyproject: dict[str, str] = {"pyproject.toml": '[project]\nname = "app"\nrequires-python = ">=3.9,<4"\n'}
    Assertion.eq(_project_with(pyproject).language_unit("app/core.py").target, (3, 9), "requires-python")
    Assertion.eq(_project_with(pyproject, "[addon:python]\ntarget_version = 3.11\n").language_unit("app/core.py").target, (3, 11), "target_version wins")
    Assertion.eq(_project_with({"pyproject.toml": '[project]\nname = "app"\n'}).language_unit("app/core.py").target,
                 (sys.version_info.major, sys.version_info.minor), "no requires-python")


def JT_check_invalid_pyproject() -> None:
    """
        A `pyproject.toml` that cannot give the target version stops the run with `python:E0001`, located at its path
        and line, exit code 3.

        Returns
        ----------
        None
            Nothing.
    """
    cases: tuple[tuple[str, int], ...] = (
        ('[project]\nname = "app"\nrequires-python = ">=2.7"\n', 3),
        ('[project]\nrequires-python = "bad"\n', 2),
        ('[project]\nname = "app\n', 2),
    )
    for text, line in cases:
        raised: BaseException | None = None
        try:
            run_check({**PROJECT, "pyproject.toml": text}, addons=(ADDON,), only=("PYPEP8-E401",))
        except Exception as error:  # noqa: BLE001 - the class of the error is the assertion
            raised = error
        Assertion(isinstance(raised, TargetVersionError), f"{text!r}: {raised!r}")
        Assertion.eq((getattr(raised, "path", None), getattr(raised, "line", None), getattr(raised, "exit_code", None)),
                     ("pyproject.toml", line, ExitCode.CONFIG), f"{text!r}: location and exit code")


def JT_check_validate_settings() -> None:
    """
        The settings validator of the manifest accepts the defaults and refuses invalid values with the addon code and
        the key at fault.

        Returns
        ----------
        None
            Nothing.
    """
    validate_settings({key.name: key.default for key in ADDON.config})
    validate_settings({"target_version": "3.10", "known_first_party": ("pkg.sub",)})
    for values, expected, key in (({"target_version": "2.7"}, TargetVersionError, "target_version"), ({"target_version": "three"}, TargetVersionError, "target_version"),
                                  ({"known_third_party": ("1bad",)}, ModuleNameError, "known_third_party")):
        raised: BaseException | None = None
        try:
            validate_settings(values)
        except Exception as error:  # noqa: BLE001 - the class of the error is the assertion
            raised = error
        Assertion(isinstance(raised, expected), f"{values}: {raised!r}")
        Assertion.eq(getattr(raised, "key", None), key, f"{values}: key")


def JT_check_invalid_settings() -> None:
    """
        An invalid `[addon:python]` value stops `jccs check` when the configuration loads, before any file is analysed:
        `python:E0001` or `python:E0002`, exit code 3, located at the line of the key in `.JCCS/.jccs.ini`.

        Returns
        ----------
        None
            Nothing.
    """
    for config, expected in INVALID_SETTINGS:
        raised: BaseException | None = None
        try:
            run_check(PROJECT, config, addons=(ADDON,), only=("PYPEP8-E401",))
        except Exception as error:  # noqa: BLE001 - the class of the error is the assertion
            raised = error
        label: str = config.splitlines()[1]
        Assertion(isinstance(raised, expected), f"{label}: {raised!r}")
        Assertion.eq((getattr(raised, "code", None), getattr(raised, "exit_code", None)), (expected.code, ExitCode.CONFIG), f"{label}: code and exit code")
        Assertion.eq((str(getattr(raised, "path", "")).endswith(".jccs.ini"), getattr(raised, "line", None)), (True, 2), f"{label}: location")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# In-memory `jccs check` runs with the addon (jccs_api.testing.run_check): file kinds, units, settings.
JTT_PYTHON_RUNS_Check: JarTest = JarTest()
JTT_PYTHON_RUNS_Check.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_PYTHON_RUNS_Check.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_PYTHON_RUNS_Check))
