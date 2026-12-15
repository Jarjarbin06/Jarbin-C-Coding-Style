"""
    Manifest of the C++ addon (plan 24, section 3.3): what the entry point `jccs.addons` named `cpp` loads. It stays
    cheap to import: the frontend, primitives, fixers, errors, self-test and settings validator are lazy references, imported only when a command needs them.
"""
from jccs_api import Addon, ConfigKey, Language, NativeExample, NativeScope, NativeSuppression, NextLine, ref
from jccs_cpp.constants import (ADDON_NAME, CLANG_TIDY_NAMES, CLANG_TIDY_TOOL, DEFAULT_STANDARD, LANGUAGE, NOLINT_PATTERN, NOLINTBEGIN_PATTERN,
                                NOLINTEND_PATTERN, NOLINTNEXTLINE_PATTERN, PROJECT_NAME_KEY, STANDARD_KEY, STANDARDS)


# C++ standards accepted by `[addon:cpp] standard` (two-digit years).
STANDARD_CHOICES: tuple[str, ...] = tuple(str(standard) for standard in STANDARDS)

# Globs of the C++ source files (claim strength 2; the first kind is the one `[files] <glob> = cpp` gives).
SOURCE_GLOBS: tuple[str, ...] = ("*.cpp", "*.cc", "*.cxx", "*.c++")

# Globs of the C++ header files; `*.h` is also claimed by vanilla C, which wins the equal claim (plan 24, CPP-04).
HEADER_GLOBS: tuple[str, ...] = ("*.hpp", "*.hh", "*.hxx", "*.h++", "*.ipp", "*.tpp", "*.h")

# clang-tidy suppression comments JCCS honours in C++ files (plan 25, section 6.3; plan 24, section 11.3), case
# sensitive like clang-tidy. The longer words come first and every pattern ends its word, so `NOLINT` never reads
# `NOLINTNEXTLINE`, `NOLINTBEGIN` or `NOLINTEND`. Bare forms (no check list) are recognised and never honoured.
NATIVE_SUPPRESSIONS: tuple[NativeSuppression, ...] = (
    NativeSuppression(CLANG_TIDY_TOOL, "NOLINTNEXTLINE", NOLINTNEXTLINE_PATTERN, scope=NativeScope.NEXT_LINE, next_line=NextLine.PHYSICAL,
                      names=CLANG_TIDY_NAMES, case_sensitive=True,
                      examples=(NativeExample("// NOLINTNEXTLINE(cppcoreguidelines-avoid-goto)", ("CPPCORE-ES76",)), NativeExample("// NOLINTNEXTLINE"))),
    NativeSuppression(CLANG_TIDY_TOOL, "NOLINTBEGIN", NOLINTBEGIN_PATTERN, scope=NativeScope.BEGIN, names=CLANG_TIDY_NAMES, case_sensitive=True,
                      examples=(NativeExample("/* NOLINTBEGIN(cppcoreguidelines-avoid-goto,\n               google-build-using-namespace) */",
                                              ("CPPCORE-ES76", "CPPGOOGLE-S1")),)),
    NativeSuppression(CLANG_TIDY_TOOL, "NOLINTEND", NOLINTEND_PATTERN, scope=NativeScope.END, names=CLANG_TIDY_NAMES, case_sensitive=True,
                      examples=(NativeExample("// NOLINTEND(cppcoreguidelines-avoid-goto)", ("CPPCORE-ES76",)),)),
    NativeSuppression(CLANG_TIDY_TOOL, "NOLINT", NOLINT_PATTERN, scope=NativeScope.LINE, names=CLANG_TIDY_NAMES, case_sensitive=True,
                      examples=(NativeExample("// NOLINT(google-build-using-namespace, bugprone-unknown-check)", ("CPPGOOGLE-S1",)), NativeExample("// NOLINT"))),
)

# The manifest (API 1.2: native suppression forms, JCCS 3.5.0).
ADDON: Addon = Addon(
    name=ADDON_NAME,
    api=(1, 2),
    title="C++",
    summary="C++ Core Guidelines and Google C++ Style Guide checks for C++ sources.",
    homepage="https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/tree/main/addons/jccs-cpp",
    issues="https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/issues",
    docs_url="https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/blob/main/addons/jccs-cpp/docs/rules/{set}/README.md#{code}",
    languages=(
        Language(
            name=LANGUAGE,
            kinds={"source": SOURCE_GLOBS, "header": HEADER_GLOBS},
            frontend=ref("jccs_cpp.frontend:CppFrontend"),
            comment_syntax=("//",),
            native_suppressions=NATIVE_SUPPRESSIONS,
        ),
    ),
    primitives=ref("jccs_cpp.primitives:PRIMITIVES"),
    fixers=ref("jccs_cpp.fixers:FIXERS"),
    rulesets="rulesets",
    presets="presets",
    config=(
        ConfigKey(STANDARD_KEY, "enum", default=str(DEFAULT_STANDARD), choices=STANDARD_CHOICES, description="C++ standard the project targets."),
        ConfigKey(PROJECT_NAME_KEY, "str", default="", description="Project name for guard and macro prefixes (empty: the project directory name)."),
    ),
    errors=ref("jccs_cpp.errors"),
    selftest=ref("jccs_cpp.selftest:cases"),
    validate_settings=ref("jccs_cpp.settings:validate_settings"),
)
