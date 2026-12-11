"""
    Manifest of the C++ addon (plan 24, section 3.3): what the entry point `jccs.addons` named `cpp` loads. It stays
    cheap to import: the frontend, primitives, fixers, errors, self-test and settings validator are lazy references, imported only when a command needs them.
"""
from jccs_api import Addon, ConfigKey, Language, ref


# C++ standards accepted by `[addon:cpp] standard` (two-digit years).
STANDARD_CHOICES: tuple[str, ...] = ("11", "14", "17", "20", "23")

# Default of `[addon:cpp] standard` (plan 24, CPP-19).
DEFAULT_STANDARD: str = "20"

# Globs of the C++ source files (claim strength 2; the first kind is the one `[files] <glob> = cpp` gives).
SOURCE_GLOBS: tuple[str, ...] = ("*.cpp", "*.cc", "*.cxx", "*.c++")

# Globs of the C++ header files; `*.h` is also claimed by vanilla C, which wins the equal claim (plan 24, CPP-04).
HEADER_GLOBS: tuple[str, ...] = ("*.hpp", "*.hh", "*.hxx", "*.h++", "*.ipp", "*.tpp", "*.h")

# The manifest.
ADDON: Addon = Addon(
    name="cpp",
    api=1,
    title="C++",
    summary="C++ Core Guidelines and Google C++ Style Guide checks for C++ sources.",
    homepage="https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/tree/main/addons/jccs-cpp",
    issues="https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/issues",
    docs_url="https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/blob/main/addons/jccs-cpp/docs/rules/{set}/README.md#{code}",
    languages=(
        Language(
            name="cpp",
            kinds={"source": SOURCE_GLOBS, "header": HEADER_GLOBS},
            frontend=ref("jccs_cpp.frontend:CppFrontend"),
            comment_syntax=("//",),
        ),
    ),
    primitives=ref("jccs_cpp.primitives:PRIMITIVES"),
    fixers=ref("jccs_cpp.fixers:FIXERS"),
    rulesets="rulesets",
    presets="presets",
    config=(
        ConfigKey("standard", "enum", default=DEFAULT_STANDARD, choices=STANDARD_CHOICES, description="C++ standard the project targets."),
        ConfigKey("project_name", "str", default="", description="Project name for guard and macro prefixes (empty: the project directory name)."),
    ),
    errors=ref("jccs_cpp.errors"),
    selftest=ref("jccs_cpp.selftest:cases"),
    validate_settings=ref("jccs_cpp.settings:validate_settings"),
)
