"""
    Manifest of the Python addon (plan 23, section 2.3): what the entry point `jccs.addons` named `python` loads. It
    must stay cheap to import (ADD-07): the frontend, primitives, fixers, errors and self-test are lazy references,
    imported only when a command needs them.
"""
from jccs_api import Addon, ConfigKey, Language, ref
from jccs_python.constants import (ADDON_NAME, DEFAULT_TARGET_VERSION, DEFAULT_TEST_FILES, FIRST_PARTY_KEY, LANGUAGE, PYPROJECT_FILE,
                                   TARGET_VERSION_KEY, TEST_FILES_KEY, THIRD_PARTY_KEY)


# The manifest.
ADDON: Addon = Addon(
    name=ADDON_NAME,
    api=1,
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
