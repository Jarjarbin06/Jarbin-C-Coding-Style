import sys
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api import ExitCode
from jccs_api.errors import ConfigError
from jccs_python.errors import ModuleNameError, TargetVersionError
from jccs_python.frontend import PythonFrontend, module_index
from jccs_python.settings import PythonSettings, module_names, read_settings, requires_python_bound, resolve_target_version, running_version

from ..helpers import source, suite_exit_code


# The interpreter running the tests.
RUNNING: tuple[int, int] = (sys.version_info.major, sys.version_info.minor)


def _error(call: Any) -> Any:
    """
        The error a call raises.

        Parameters
        ----------
        call : Any
            Function without arguments.

        Returns
        ----------
        Any
            The exception, or None when it returned.
    """
    try:
        call()
    except Exception as error:  # noqa: BLE001 - the error is the result
        return error
    return None


def JT_settings_target_version_values() -> None:
    """
        `3.N` resolves to (3, N) from 3.7 to the running interpreter; older, newer and malformed values raise
        `python:E0001`.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(resolve_target_version("3.7"), (3, 7), "oldest")
    Assertion.eq(resolve_target_version(f"{RUNNING[0]}.{RUNNING[1]}"), RUNNING, "running")
    Assertion.eq(resolve_target_version(" 3.10 "), (3, 10), "spaces")
    for value in ("3.6", "2.7", f"3.{RUNNING[1] + 1}", "4.0", "3", "3.x", ""):
        error: Any = _error(lambda value=value: resolve_target_version(value))
        Assertion(isinstance(error, TargetVersionError), f"{value!r} refused")


def JT_settings_requires_python() -> None:
    """
        `auto` reads the lower bound of `requires-python`; without a file, a key or a lower bound it is the running
        interpreter.

        Returns
        ----------
        None
            Nothing.
    """
    for specifier, expected in ((">=3.10", (3, 10)), ("~=3.11.2", (3, 11)), ("==3.12.*", (3, 12)), (">3.9", (3, 9)),
                                (">=3.8, <4", (3, 8)), (">=3.8,>=3.10", (3, 10)), ("!=3.9", None), ("<4", None), ("", None)):
        Assertion.eq(requires_python_bound(specifier), expected, f"bound of {specifier!r}")
    pyproject: str = "[project]\nname = \"demo\"\nrequires-python = \">=3.9\"\n"
    Assertion.eq(resolve_target_version("auto", pyproject, running=(3, 12)), (3, 9), "auto with requires-python")
    Assertion.eq(resolve_target_version("auto", "[project]\nname = \"demo\"\n", running=(3, 12)), (3, 12), "no key")
    Assertion.eq(resolve_target_version("auto", "[project]\nrequires-python = \"<4\"\n", running=(3, 12)), (3, 12), "no lower bound")
    Assertion.eq(resolve_target_version("auto"), running_version(), "no file")
    Assertion.eq(resolve_target_version("3.8", pyproject, running=(3, 12)), (3, 8), "explicit value wins")


def JT_settings_requires_python_errors() -> None:
    """
        An unreadable `pyproject.toml`, an invalid specifier and a bound outside 3.7 to the interpreter raise
        `python:E0001` with the path (and the line of a TOML error).

        Returns
        ----------
        None
            Nothing.
    """
    toml: Any = _error(lambda: resolve_target_version("auto", "[project\nx = 1\n"))
    Assertion(isinstance(toml, TargetVersionError) and toml.path == "pyproject.toml" and toml.line == 1, "invalid TOML")
    for pyproject in ("[project]\nrequires-python = \"at least 3.9\"\n", "[project]\nrequires-python = 3.9\n",
                      "[project]\nrequires-python = \">=2.7\"\n", "[project]\nrequires-python = \">=3.13\"\n"):
        error: Any = _error(lambda pyproject=pyproject: resolve_target_version("auto", pyproject, running=(3, 12)))
        Assertion(isinstance(error, TargetVersionError) and error.path == "pyproject.toml", f"refused: {pyproject!r}")


def JT_settings_module_names() -> None:
    """
        Module lists hold dotted names; anything else raises `python:E0002`.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(module_names(["mypkg", " pkg.sub ", "été"], "known_first_party"), ("mypkg", "pkg.sub", "été"), "valid")
    for name in ("1pkg", "my-pkg", "pkg.", ".pkg", "", "a b"):
        error: Any = _error(lambda name=name: module_names([name], "known_third_party"))
        Assertion(isinstance(error, ModuleNameError) and "known_third_party" in str(error), f"{name!r} refused")


def JT_settings_read_settings() -> None:
    """
        `read_settings` gives the defaults of the manifest for missing keys and validates the module lists.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(read_settings({}), PythonSettings("auto", (), (), ("test_*.py", "*_test.py", "tests/**")), "defaults")
    Assertion.eq(read_settings({"target_version": "3.9", "known_first_party": ("app",), "test_files": ()}),
                 PythonSettings("3.9", ("app",), (), ()), "values")
    Assertion(isinstance(_error(lambda: read_settings({"known_first_party": ("1x",)})), ModuleNameError), "invalid module")


def JT_settings_errors() -> None:
    """
        The errors are configuration errors with the codes and advice of plan 23, section 9.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq((TargetVersionError.code, ModuleNameError.code), ("python:E0001", "python:E0002"), "codes")
    Assertion(issubclass(TargetVersionError, ConfigError) and issubclass(ModuleNameError, ConfigError), "configuration errors")
    Assertion.eq(TargetVersionError.exit_code, ExitCode.CONFIG, "exit code")
    Assertion.eq(TargetVersionError.advice, f"Set target_version to 3.7 to {RUNNING[0]}.{RUNNING[1]}, or fix requires-python.", "advice")
    Assertion.eq(ModuleNameError.advice, "Write top-level module names (mypkg).", "advice")


def JT_settings_hints() -> None:
    """
        The hints of the frontend hold the target version (from the `[addon:python]` settings), the module index and
        the first-party and third-party names; invalid settings raise.

        Returns
        ----------
        None
            Nothing.
    """
    files: list[Any] = [source("", path) for path in ("src/app/__init__.py", "src/app/core.py", "tools/run.py", "stubs/x.pyi", "my-dir/a.py", "setup.py")]
    hints: Any = PythonFrontend().hints(files, {})
    Assertion.eq(hints["target_version"], running_version(), "default target")
    Assertion.eq(hints["modules"], ("app", "app.core", "setup", "src.app", "src.app.core", "stubs.x", "tools.run"), "modules")
    Assertion.eq(hints["first_party"], ("app", "setup", "stubs", "tools"), "first party")
    Assertion.eq(module_index(["a.txt", "__init__.py"]), ((), ()), "no module")
    configured: Any = PythonFrontend().with_settings({"target_version": "3.9", "known_first_party": ("extra",), "known_third_party": ("lib",)})
    hints = configured.hints(files, {})
    Assertion.eq((hints["target_version"], "extra" in hints["first_party"], hints["third_party"]), ((3, 9), True, ("lib",)), "configured")
    unit: Any = configured.analyse(source("match x:\n    case 1:\n        pass\n"), hints)
    Assertion.eq((unit.target, bool(unit.errors)), ((3, 9), True), "target given to the parser")
    error: Any = _error(lambda: PythonFrontend().with_settings({"target_version": "2.7"}).hints(files, {}))
    Assertion(isinstance(error, TargetVersionError), "invalid target in hints")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of jccs_python.settings and jccs_python.errors: target version, requires-python, module lists, hints.
JTT_PYTHON_UNITS_Settings: JarTest = JarTest()
JTT_PYTHON_UNITS_Settings.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_PYTHON_UNITS_Settings.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_PYTHON_UNITS_Settings))
