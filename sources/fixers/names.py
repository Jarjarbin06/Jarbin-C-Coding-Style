from sources.constants import BUILTIN_PACKAGE
from sources.registries.registry import Registry


# Names of the vanilla fixers, as a check names them in `fix.kind` (plan 07, section 10; plan 21, REG-05). Kept free
# of imports so the rule loader validates `fix.kind` without loading the fixers; JT_FIXERS_JCCS_Fixers checks that it
# equals `sources/fixers/registry.py:FIXERS`.
VANILLA_FIXER_NAMES: tuple[str, ...] = (
    # jccs/unused-suppression: remove an inline suppression directive that suppresses nothing (plan 25, section 9.4).
    "remove_unused_suppression",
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
    # CGNU-F3: missing function comment (unsafe: inserts a template).
    "insert_function_comment",
    # CGNU-G6: missing comment before a static or global variable (unsafe: inserts a template).
    "insert_variable_comment",
    # CGNU-G3: missing file header comment (unsafe: inserts a template).
    "insert_file_header",
    # CGNU-G7: #else or #endif without the comment stating its condition (unsafe).
    "comment_conditional",
    # CLINUX-F6: exported function without a kernel-doc comment (unsafe: inserts a template).
    "insert_kernel_doc",
    # C-G1 and the Makefile header of the `make` set: missing or invalid Epitech header (unsafe: inserts a template).
    "insert_epitech_header",
    # C-L1, CLINUX-L2: several statements, or a condition and its statement, on one line.
    "split_statements",
    # C-L2, CGNU-L2, CLINUX-L1 `level`: indentation of a line that is not its expected level (review item fix).
    "reindent_line",
    # CLINUX-L1 `spaces`: spaces used for indentation.
    "indent_with_tabs",
    # CLINUX-L4: whitespace inside parentheses and around member operators.
    "close_token_gap",
    # CGNU-F2, CGNU-V2, CGNU-L1: tokens that must start (or must not start) in column one.
    "column_one",
    # C-F6: empty parameter list (unsafe: writes void).
    "void_parameter_list",
    # C-L5, CGNU-L7, CLINUX-L5: several variables in one declaration (unsafe).
    "split_declaration",
    # CLINUX-C2, CGNU-C1: braces added to or removed from a control statement body (unsafe).
    "fix_braces",
    # CLINUX-F5 `extern`, `parameter_names`: extern in a function prototype, unnamed parameter (unsafe).
    "prototype_form",
    # CLINUX-A1 `cast`, `structure_name`, `array`: cast of the pointer returned by an allocator, size by a structure
    # name, array size by a multiplication (unsafe, review item fixes).
    "kernel_alloc",
    # CLINUX-H1 `constant_parentheses`, `parameter_parentheses`, `multiple_statements`: macro body or parameters not
    # wrapped in parentheses, statements not in a do-while block (unsafe).
    "macro_body",
    # CGNU-G5: second space after a sentence end, capital letter of a sentence (unsafe, review item fix).
    "comment_sentences",
    # C-H2, `language_extensions` `pragma_once`: header without an include guard (unsafe).
    "insert_include_guard",
    # C-F2, C-V1, CGNU-V8, CLINUX-V2: name in the wrong case, renamed in its file (unsafe).
    "rename_identifier",
    # CGNU-L5: expression broken after an operator instead of before it.
    "break_before_operator",
    # CGNU-C1 `else_if`: `else` and `if` on two lines.
    "join_else_if",
    # C-G6 `backslash_end`, C-H3 `single_line`: line continued with a backslash (safe with the proof `splice_only`).
    "join_continued_lines",
    # CLINUX-F6 `multi_line`: block comment not in the preferred multi-line layout (unsafe).
    "reflow_block_comment",
    # CLINUX-G4: editor modeline (unsafe: deletes it).
    "remove_modeline",
    # CGNU-G3 `file_name`: header comment that does not name the file (unsafe).
    "header_file_name",
    # `language_extensions` `escape_e`: \e written \x1B (safe with the same_literal_values proof).
    "replace_escape_e",
    # CLINUX-V5 `integer_value`, `double_negation`: 0 and 1 given to a bool written false and true, !! removed (unsafe).
    "bool_literals",
    # CLINUX-L2 `comma_statements`: comma operators of a statement turned into statements (unsafe).
    "split_comma_statement",
    # CLINUX-A2 `array_size`: sizeof(a) / sizeof(a[0]) written ARRAY_SIZE(a) (unsafe, review item fix).
    "kernel_macros",
    # C-A4 `should_be_static`: static added to a symbol no other file uses (unsafe, review item fix).
    "add_static",
    # C-A1 `const_candidate`: const added to a pointer parameter whose data is only read (unsafe, review item fix).
    "add_const",
    # CLINUX-G3 `export`: export macro moved under its function (unsafe).
    "move_export",
    # C-L1 `assignment_in_condition`, CGNU-C2 `assignment`: assignment moved out of an if condition (unsafe).
    "hoist_condition_assignment",
    # C-L5 `beginning_of_function`: declaration moved to the beginning of the function (unsafe).
    "hoist_declaration",
    # CGNU-G2: form feed not alone on its line, or inside a function.
    "place_form_feed",
    # C-C2 `unused_value`: ternary used as a statement written as an if (unsafe).
    "ternary_to_if",
    # C-L1 `logic_statement`: logical operator used as a statement written as an if (unsafe).
    "logic_to_if",
    # C-L1, CLINUX-L2 `several_assignments`: chain of assignments written one per line (unsafe).
    "split_assignments",
    # CGNU-G8 `after_definition`, CGNU-L6 `extern`, `prototype`: declaration moved before the first function definition
    # (unsafe).
    "move_declaration_up",
    # CGNU-V6 `combined`: structure tag declared apart from its variables or typedef (unsafe).
    "split_record_declaration",
    # C-F8 `comment_in_body`: comment moved from a function body above the function (unsafe).
    "move_body_comment",
    # `language_extensions` `keyword`: GNU spelling of a standard keyword (unsafe).
    "standard_keyword",
    # CGNU-H1 `define`: integer constant macro written as an enum constant (unsafe, review item fix).
    "define_to_enum",
    # CGNU-V3 `implicit_int`: omitted int written (unsafe).
    "explicit_int",
    # CGNU-A10 `final_period`, CGNU-A16 `grave_accent`: final period or grave accent of a message (unsafe, review item
    # fixes).
    "gnu_message_text",
    # CGNU-A14 `own_declaration`: own declaration of a system function replaced by its header (unsafe).
    "include_instead_of_declaration",
    # CLINUX-A3 `warn_on_once`: WARN_ON and WARN written WARN_ON_ONCE and WARN_ONCE (unsafe, review item fix).
    "warn_once",
    # CLINUX-F1 `split_string`: string broken across lines joined (unsafe, review item fix).
    "join_string",
    # CLINUX-G5 `one_instruction_per_string`: inline assembly template written one instruction per string (unsafe).
    "split_asm_template",
)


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
        registry.register(BUILTIN_PACKAGE, name, name, origin="builtin")
    return registry


# The vanilla fixer names, frozen.
FIXER_NAME_REGISTRY: Registry[str] = vanilla_fixer_names().freeze()
