"""
    Manifest of the Python addon (plan 23, section 2.3): what the entry point `jccs.addons` named `python` loads. It
    must stay cheap to import (ADD-07): the frontend, primitives, fixers, errors and self-test are lazy references,
    imported only when a command needs them.
"""
import jccs_api

# Native suppression forms need `jccs_api` 1.2 (JCCS 3.5.0): refuse an older JCCS before importing them (plan 23, 4.7).
jccs_api.require(2)

from jccs_api import Addon, ConfigKey, Language, NativeExample, NativePosition, NativeScope, NativeSuppression, NextLine, ref  # noqa: E402
from jccs_python.constants import (ADDON_NAME, DEFAULT_TARGET_VERSION, DEFAULT_TEST_FILES, FIRST_PARTY_KEY, FLAKE8_FILE_PATTERN, LANGUAGE,  # noqa: E402
                                   NOQA_LINE_PATTERN, NOQA_MARKER, NOQA_SEPARATOR, NOQA_TOOL, PYLINT_BLANKET_PATTERN, PYLINT_DISABLE_PATTERN, PYLINT_MARKER,
                                   PYLINT_NAMES, PYLINT_NEXT_PATTERN, PYLINT_TOOL, PYPROJECT_FILE, RUFF_FILE_PATTERN, TARGET_VERSION_KEY,
                                   TEST_FILES_KEY, THIRD_PARTY_KEY)


# Suppression comments of flake8, ruff and pylint honoured in Python files (plan 25, section 6.3), tried in this order:
# the first form that matches a comment wins. Bare forms (empty `names`) are reported, never honoured (section 6.4).
NATIVE_SUPPRESSIONS: tuple[NativeSuppression, ...] = (
    NativeSuppression(NOQA_TOOL, NOQA_MARKER, NOQA_LINE_PATTERN, separator=NOQA_SEPARATOR,
                      examples=(NativeExample("# noqa: E501", ("PYPEP8-E501",)), NativeExample("# noqa: E501 W291", ("PYPEP8-E501", "PYPEP8-W291")),
                                NativeExample("# noqa"))),
    NativeSuppression(NOQA_TOOL, NOQA_MARKER, RUFF_FILE_PATTERN, scope=NativeScope.FILE, separator=NOQA_SEPARATOR, position=NativePosition.HEADER,
                      examples=(NativeExample("# ruff: noqa: E501, W291", ("PYPEP8-E501", "PYPEP8-W291")),)),
    NativeSuppression(NOQA_TOOL, NOQA_MARKER, FLAKE8_FILE_PATTERN, scope=NativeScope.FILE, examples=(NativeExample("# flake8: noqa"),)),
    NativeSuppression(PYLINT_TOOL, PYLINT_MARKER, PYLINT_BLANKET_PATTERN, names=PYLINT_NAMES,
                      examples=(NativeExample("# pylint: disable=all"), NativeExample("# pylint: skip-file"))),
    NativeSuppression(PYLINT_TOOL, PYLINT_MARKER, PYLINT_NEXT_PATTERN, scope=NativeScope.NEXT_LINE, next_line=NextLine.PHYSICAL, names=PYLINT_NAMES,
                      examples=(NativeExample("# pylint: disable-next=line-too-long", ("PYPEP8-E501", "PYGOOGLE-L1")),)),
    NativeSuppression(PYLINT_TOOL, PYLINT_MARKER, PYLINT_DISABLE_PATTERN, names=PYLINT_NAMES, position=NativePosition.TRAILING,
                      examples=(NativeExample("# pylint: disable=C0301,trailing-whitespace", ("PYPEP8-E501", "PYGOOGLE-L1", "PYPEP8-W291", "PYGOOGLE-W8")),)),
    NativeSuppression(PYLINT_TOOL, PYLINT_MARKER, PYLINT_DISABLE_PATTERN, scope=NativeScope.FILE, names=PYLINT_NAMES, position=NativePosition.HEADER,
                      examples=(NativeExample("# pylint: disable=line-too-long", ("PYPEP8-E501", "PYGOOGLE-L1")),)),
)


# The manifest.
ADDON: Addon = Addon(
    name=ADDON_NAME,
    api=(1, 3),
    title="Python",
    summary="PEP 8, Google and PEP 257 style checks for Python sources.",
    homepage="https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/tree/main/addons/jccs-python",
    issues="https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/issues",
    docs_url="https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/blob/main/addons/jccs-python/docs/rules/{set}/README.md#{code}",
    languages=(
        Language(
            name=LANGUAGE,
            kinds={"source": ("*.py", "*.pyw"), "stub": ("*.pyi",)},
            shebangs=("python", "python3"),
            frontend=ref("jccs_python.frontend:PythonFrontend"),
            comment_syntax=("#",),
            project_files=(PYPROJECT_FILE,),
            native_suppressions=NATIVE_SUPPRESSIONS,
        ),
    ),
    primitives=ref("jccs_python.primitives:PRIMITIVES"),
    fixers=ref("jccs_python.fixers:FIXERS"),
    rulesets="rulesets",
    presets="presets",
    config=(
        ConfigKey(TARGET_VERSION_KEY, "str", default=DEFAULT_TARGET_VERSION, description="Oldest Python version the code supports."),
        ConfigKey(FIRST_PARTY_KEY, "list", default=(), description="Top-level modules of the project."),
        ConfigKey(THIRD_PARTY_KEY, "list", default=(), description="Top-level modules installed from outside."),
        ConfigKey(TEST_FILES_KEY, "list", default=DEFAULT_TEST_FILES, description="Test modules."),
    ),
    errors=ref("jccs_python.errors"),
    selftest=ref("jccs_python.selftest:cases"),
    validate_settings=ref("jccs_python.settings:validate_settings"),
)
