import subprocess
import sys
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.primitives import Layer
from jccs_python.addon import ADDON
from jccs_python.frontend import PythonFrontend
from jccs_python.selftest import cases

from ..helpers import suite_exit_code


# Bound of the manifest import (ADD-07, plan 23 section 10.4), in seconds.
MANIFEST_BOUND: float = 0.050

# Folder of the addon (the module path of the import probe).
ADDON_DIRECTORY: Path = Path(__file__).resolve().parents[3]

# Code run in a fresh interpreter: jccs_api is imported first, then the manifest is timed.
MANIFEST_PROBE: str = "import time, jccs_api; start = time.perf_counter(); import jccs_python.addon; print(time.perf_counter() - start)"


def JT_manifest_language() -> None:
    """
        The manifest declares the language `python`, its kinds, shebangs, comment syntax and `[addon:python]` keys.

        Returns
        ----------
        None
            Nothing.
    """
    language: Any = ADDON.languages[0]
    Assertion.eq((ADDON.name, language.name, dict(language.kinds)), ("python", "python", {"source": ("*.py", "*.pyw"), "stub": ("*.pyi",)}), "kinds")
    Assertion.eq((language.shebangs, language.comment_syntax), (("python", "python3"), ("#",)), "shebangs and comments")
    Assertion.eq([(key.name, key.default) for key in ADDON.config],
                 [("target_version", "auto"), ("known_first_party", ()), ("known_third_party", ()), ("test_files", ("test_*.py", "*_test.py", "tests/**"))],
                 "config keys")


def JT_manifest_import_bound() -> None:
    """
        Importing the manifest stays under 50 ms (best of three fresh interpreters).

        Returns
        ----------
        None
            Nothing.
    """
    times: list[float] = []
    for _ in range(3):
        output: str = subprocess.run([sys.executable, "-c", MANIFEST_PROBE], capture_output=True, text=True, check=True, cwd=ADDON_DIRECTORY).stdout
        times.append(float(output.strip()))
    Assertion(min(times) < MANIFEST_BOUND, f"manifest import {min(times) * 1000:.1f} ms")


def JT_manifest_frontend_identity() -> None:
    """
        The frontend is named `python`, its version carries the interpreter minor, it produces tokens and trees.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(PythonFrontend.name, "python", "name")
    Assertion.eq(PythonFrontend.version, f"1+py{sys.version_info.major}.{sys.version_info.minor}", "version")
    Assertion.eq(PythonFrontend.layers, frozenset({Layer.REPOSITORY, Layer.TEXT, Layer.TOKENS, Layer.SYNTAX, Layer.PROJECT}), "layers")


def JT_manifest_selftest_cases() -> None:
    """
        Every self-test case passes on the running interpreter.

        Returns
        ----------
        None
            Nothing.
    """
    found: list[str] = []
    for case in cases():
        found.append(case.id)
        try:
            case.run()
        except AssertionError as error:
            Assertion(False, f"self-test {case.id}: {error}")
    Assertion.eq(found, ["tokens-lossless", "positions-utf8", "broken-file", "verifier", "target-version", "stdlib-names"], "cases")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Tests of the manifest, the frontend identity and the self-test cases.
JTT_PYTHON_UNITS_Manifest: JarTest = JarTest()
JTT_PYTHON_UNITS_Manifest.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_PYTHON_UNITS_Manifest.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_PYTHON_UNITS_Manifest))
