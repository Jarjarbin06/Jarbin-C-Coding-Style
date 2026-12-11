from collections.abc import Mapping
from types import MappingProxyType

from sources.registries.registry import VANILLA_PACKAGE, Registry


# Names of the vanilla fixers, as a check names them in `fix.kind` (plan 07, section 10; plan 21, REG-05). Kept free
# of imports so the rule loader validates `fix.kind` without loading the fixers; JT_FIXERS_JCCS_Fixers checks that it
# equals `sources/fixers/registry.py:FIXERS`.
VANILLA_FIXER_NAMES: tuple[str, ...] = (
    # C-G7: trailing spaces and tabs.
    "strip_trailing_whitespace",
    # C-G8: empty lines at the start of a file.
    "remove_leading_blank_lines",
    # C-G8: empty lines at the end of a file beyond the tolerated number.
    "trim_trailing_blank_lines",
    # C-A3: missing line break at the end of a file.
    "ensure_final_newline",
    # C-G6: carriage returns in line endings.
    "normalize_line_endings",
    # C-L2: tabulations in the indentation.
    "indent_with_spaces",
    # C-L2: indentation that is not a whole number of levels.
    "round_indentation",
    # C-G3: indentation of preprocessor directives.
    "indent_directive",
    # C-L3 / C-V3: spaces around tokens.
    "fix_spacing",
    # C-L4: position of curly brackets.
    "place_braces",
    # C-G2: exactly one empty line between function implementations.
    "separate_functions",
    # C-L6: exactly one blank line after the variable declarations.
    "blank_after_declarations",
    # C-L6: blank line inside a function.
    "remove_blank_line",
)


# Languages of each vanilla fixer (plan 21, REG-11), kept here free of imports like the names: the text fixers work on
# the lines of any file, the layout fixers read the C syntax tree. JT_FIXERS_JCCS_Registry checks that it equals the
# `languages` of `sources/fixers/registry.py:FIXERS`.
VANILLA_FIXER_LANGUAGES: Mapping[str, tuple[str, ...]] = MappingProxyType({
    "strip_trailing_whitespace": ("*",),
    "remove_leading_blank_lines": ("*",),
    "trim_trailing_blank_lines": ("*",),
    "ensure_final_newline": ("*",),
    "normalize_line_endings": ("*",),
    "indent_with_spaces": ("*",),
    "round_indentation": ("*",),
    "indent_directive": ("c",),
    "fix_spacing": ("c",),
    "place_braces": ("c",),
    "separate_functions": ("c",),
    "blank_after_declarations": ("c",),
    "remove_blank_line": ("*",),
})


def vanilla_fixer_names() -> Registry[str]:
    """
        Registry of the vanilla fixer names under the package `jccs`; addons add theirs to a copy built per run.

        Returns
        ----------
        Registry[str]
            A new, open registry (item: the bare name).
    """
    registry: Registry[str] = Registry("fixer")
    for name in VANILLA_FIXER_NAMES:
        registry.register(VANILLA_PACKAGE, name, name, origin="builtin")
    return registry


# The vanilla fixer names, frozen.
FIXER_NAME_REGISTRY: Registry[str] = vanilla_fixer_names().freeze()
