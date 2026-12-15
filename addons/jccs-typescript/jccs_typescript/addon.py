"""
    Manifest of the TypeScript addon (plan 27, section 3.3): what the entry point `jccs.addons` named `typescript` loads.
    It stays cheap to import: the frontend, primitives, fixers, errors, self-test and settings validator are lazy
    references, imported only when a command needs them.
"""
from jccs_api import Addon, ConfigKey, Language, ref
from jccs_typescript.constants import (
    ADDON_NAME, DECLARATION_GLOBS, DECLARATION_KIND, DEFAULT_ENTRY_POINTS, DEFAULT_TEST_FILES, DEFAULT_TSCONFIG, ENTRY_POINTS_KEY, LANGUAGE,
    NATIVE_SUPPRESSIONS, PROJECT_FILES, SOURCE_GLOBS, SOURCE_KIND, TEST_FILES_KEY, TSCONFIG_KEY, TSX_GLOBS, TSX_KIND,
)


# The manifest.
ADDON: Addon = Addon(
    name=ADDON_NAME,
    # jccs_api 1.2 (JCCS 3.5.0): native inline suppression forms (plan 25, section 6).
    api=(1, 2),
    title="TypeScript",
    summary="Google TypeScript Style Guide and TypeScript team guidance checks for TypeScript sources.",
    homepage="https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/tree/main/addons/jccs-typescript",
    issues="https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/issues",
    docs_url="https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/blob/main/addons/jccs-typescript/docs/rules/{set}/README.md#{code}",
    languages=(
        Language(
            name=LANGUAGE,
            kinds={SOURCE_KIND: SOURCE_GLOBS, DECLARATION_KIND: DECLARATION_GLOBS, TSX_KIND: TSX_GLOBS},
            frontend=ref("jccs_typescript.frontend:TypeScriptFrontend"),
            comment_syntax=("//",),
            project_files=PROJECT_FILES,
            native_suppressions=NATIVE_SUPPRESSIONS,
        ),
    ),
    primitives=ref("jccs_typescript.primitives:PRIMITIVES"),
    fixers=ref("jccs_typescript.fixers:FIXERS"),
    rulesets="rulesets",
    presets="presets",
    config=(
        ConfigKey(TSCONFIG_KEY, "str", default=DEFAULT_TSCONFIG, description="Path of the tsconfig file read for path aliases."),
        ConfigKey(ENTRY_POINTS_KEY, "list", default=DEFAULT_ENTRY_POINTS, description="Modules whose exports are the public API."),
        ConfigKey(TEST_FILES_KEY, "list", default=DEFAULT_TEST_FILES, description="Test files."),
    ),
    errors=ref("jccs_typescript.errors"),
    selftest=ref("jccs_typescript.selftest:cases"),
    validate_settings=ref("jccs_typescript.errors:validate_settings"),
)
