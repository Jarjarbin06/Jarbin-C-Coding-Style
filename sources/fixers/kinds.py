# Fix primitives a rule check may name in `fix.kind` (plan 07, section 10). Kept free of imports so the rule
# loader can validate `fix.kind` without loading the fixers; tests check it matches the fixer registry.
FIX_KINDS: frozenset[str] = frozenset({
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
})
