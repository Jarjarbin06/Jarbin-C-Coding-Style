"""
    Manifest of the Python addon (plan 23, section 2.3): what the entry point `jccs.addons` named `python` loads. It
    must stay cheap to import (ADD-07): the frontend, primitives, fixers, errors and self-test are lazy references,
    imported only when a command needs them.
"""
from jccs_api import Addon, ConfigKey, Language, ref


# Default of `target_version`: the lower bound of `requires-python`, else the running interpreter (plan 23, 8.3).
DEFAULT_TARGET_VERSION: str = "auto"

# Default of `test_files`: the test modules of Google 3.8.2.1 (globs on project paths).
DEFAULT_TEST_FILES: tuple[str, ...] = ("test_*.py", "*_test.py", "tests/**")

# Project file read by the frontend: `requires-python` gives `target_version = auto` (plan 23, section 8.3).
PYPROJECT_FILE: str = "pyproject.toml"

# The manifest.
ADDON: Addon = Addon(
    name="python",
    api=1,
    title="Python",
    summary="PEP 8, Google and PEP 257 style checks for Python sources.",
    homepage="https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/tree/main/addons/jccs-python",
    issues="https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/issues",
    docs_url="https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/blob/main/addons/jccs-python/docs/rules/{set}/README.md#{code}",
    languages=(
        Language(
            name="python",
            kinds={"source": ("*.py", "*.pyw"), "stub": ("*.pyi",)},
            shebangs=("python", "python3"),
            frontend=ref("jccs_python.frontend:PythonFrontend"),
            comment_syntax=("#",),
            project_files=(PYPROJECT_FILE,),
        ),
    ),
    primitives=ref("jccs_python.primitives:PRIMITIVES"),
    fixers=ref("jccs_python.fixers:FIXERS"),
    rulesets="rulesets",
    presets="presets",
    config=(
        ConfigKey("target_version", "str", default=DEFAULT_TARGET_VERSION, description="Oldest Python version the code supports."),
        ConfigKey("known_first_party", "list", default=(), description="Top-level modules of the project."),
        ConfigKey("known_third_party", "list", default=(), description="Top-level modules installed from outside."),
        ConfigKey("test_files", "list", default=DEFAULT_TEST_FILES, description="Test modules."),
    ),
    errors=ref("jccs_python.errors"),
    selftest=ref("jccs_python.selftest:cases"),
    validate_settings=ref("jccs_python.settings:validate_settings"),
)
