import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.constants import CONFIG_FILE_NAME, PROJECT_DIRECTORY_NAME
from sources.engine.api import CheckOptions, CheckReport, check_project
from sources.engine.examples import run_rule_examples
from sources.enums import SeverityLevel
from sources.rules.catalog import RuleCatalog
from sources.rules.definition import RuleDefinition
from sources.rules.rulesets import Ruleset
from tests.JT.helpers import suite_exit_code


# Set tested by this group.
RULESET: str = "gnu"

# Categories every set covers (plan 22, SET-15): the `gnu` set lists none of them as silent.
CATEGORIES: frozenset[str] = frozenset({
    "files_organization", "global_scope", "functions", "layout_inside_a_function_scope", "variables_and_types",
    "control_structures", "header_files", "advanced",
})

# Sample project: a module written in the GNU style (no finding, only review items) and a file that breaks
# several rules.
SAMPLE: dict[str, str] = {
    # Clean header: header comment, enum and struct braces in column one, guard comment with its sense.
    "src/wordcount.h": (
        '/* wordcount.h -- interface of the word counting module.\n'
        '   Copyright (C) 2026 Free Software Foundation, Inc.  */\n'
        '\n'
        '#ifndef WORDCOUNT_H\n'
        '#define WORDCOUNT_H\n'
        '\n'
        '#include <stddef.h>\n'
        '\n'
        '/* Kinds of characters met while counting.  */\n'
        'enum char_kind\n'
        '{\n'
        '  CHAR_SPACE,\n'
        '  CHAR_WORD,\n'
        '  CHAR_NEWLINE\n'
        '};\n'
        '\n'
        '/* Totals of one counted file.  */\n'
        'struct counts\n'
        '{\n'
        '  size_t lines;\n'
        '  size_t words;\n'
        '  size_t bytes;\n'
        '};\n'
        '\n'
        '/* Nonzero means print the number of lines (-l).  */\n'
        'extern int print_lines_flag;\n'
        '\n'
        'void count_buffer (struct counts *totals, char const *buffer, size_t size);\n'
        'char *read_file (char const *file_name, size_t *size);\n'
        '\n'
        '#endif /* not WORDCOUNT_H */\n'
    ),
    # Clean source: GNU definition layout, 2-space indentation, braces on their own lines, checked allocations.
    "src/wordcount.c": (
        '/* wordcount.c -- count the lines, words and bytes of files.\n'
        '   Copyright (C) 2026 Free Software Foundation, Inc.  */\n'
        '\n'
        '#include <ctype.h>\n'
        '#include <errno.h>\n'
        '#include <stdio.h>\n'
        '#include <stdlib.h>\n'
        '#include <string.h>\n'
        '\n'
        '#include "wordcount.h"\n'
        '\n'
        'static enum char_kind classify (int c);\n'
        '\n'
        '/* Nonzero means print the number of lines (-l).  */\n'
        'int print_lines_flag;\n'
        '\n'
        '/* Return the kind of the character C.  */\n'
        'static enum char_kind\n'
        'classify (int c)\n'
        '{\n'
        "  if (c == '\\n')\n"
        '    return CHAR_NEWLINE;\n'
        '  else if (isspace (c))\n'
        '    return CHAR_SPACE;\n'
        '  return CHAR_WORD;\n'
        '}\n'
        '\n'
        '/* Add to TOTALS the lines, words and bytes of the SIZE bytes at\n'
        '   BUFFER.  A word is a run of characters that are not spaces.  */\n'
        'void\n'
        'count_buffer (struct counts *totals, char const *buffer, size_t size)\n'
        '{\n'
        '  int in_word = 0;\n'
        '  size_t i;\n'
        '\n'
        '  for (i = 0; i < size; i++)\n'
        '    {\n'
        '      enum char_kind kind = classify ((unsigned char) buffer[i]);\n'
        '\n'
        '      if (kind == CHAR_NEWLINE)\n'
        '        totals->lines++;\n'
        '      if (kind == CHAR_WORD && !in_word)\n'
        '        {\n'
        '          totals->words++;\n'
        '          in_word = 1;\n'
        '        }\n'
        '      else if (kind != CHAR_WORD)\n'
        '        in_word = 0;\n'
        '    }\n'
        '  totals->bytes += size;\n'
        '}\n'
        '\n'
        '/* Read the whole file named FILE_NAME and store its length in *SIZE.\n'
        '   Return the contents, or NULL after printing a message when the file\n'
        '   cannot be read.  */\n'
        'char *\n'
        'read_file (char const *file_name, size_t *size)\n'
        '{\n'
        '  FILE *stream = fopen (file_name, "r");\n'
        '  char *contents;\n'
        '  size_t allocated = 1024;\n'
        '\n'
        '  if (stream == NULL)\n'
        '    {\n'
        '      fprintf (stderr, "wordcount: %s: %s\\n", file_name, strerror (errno));\n'
        '      return NULL;\n'
        '    }\n'
        '  contents = malloc (allocated);\n'
        '  if (contents == NULL)\n'
        '    abort ();\n'
        '  *size = 0;\n'
        '  do\n'
        '    {\n'
        '      *size += fread (contents + *size, 1, allocated - *size, stream);\n'
        '    }\n'
        '  while (*size == allocated\n'
        '         && (contents = realloc (contents, allocated *= 2)) != NULL);\n'
        '  fclose (stream);\n'
        '  return contents;\n'
        '}\n'
    ),
    # Line 1: no header comment (CGNU-G3), no comment before the variable (CGNU-G6), initialised then written
    # (CGNU-G1); line 2: no function comment (CGNU-F3), name not in column one (CGNU-F2), no space before the
    # parenthesis (CGNU-L4); line 5: if-else nested in an if without braces (CGNU-C1).
    "src/bad.c": (
        'int counter = 0;\n'
        'int main(void)\n'
        '{\n'
        '  if (counter)\n'
        '    if (counter > 1)\n'
        '      counter--;\n'
        '    else\n'
        '      counter++;\n'
        '  return counter;\n'
        '}\n'
    ),
}

# Findings (review items excluded) the sample gives with the `gnu` set: (path, line, code).
EXPECTED: set[tuple[str, int, str]] = {
    ("src/bad.c", 1, "CGNU-G3"),
    ("src/bad.c", 1, "CGNU-G6"),
    ("src/bad.c", 1, "CGNU-G1"),
    ("src/bad.c", 2, "CGNU-F3"),
    ("src/bad.c", 2, "CGNU-F2"),
    ("src/bad.c", 2, "CGNU-L4"),
    ("src/bad.c", 5, "CGNU-C1"),
}


def _rules() -> list[RuleDefinition]:
    """
        Rules of the set.

        Returns
        ----------
        list[RuleDefinition]
            The rules, by ID.
    """
    return [rule for rule in RuleCatalog.load().rules.values() if rule.ruleset == RULESET]


def _run(directory: Path, rulesets: tuple[str, ...]) -> CheckReport:
    """
        Write the sample project and check it.

        Parameters
        ----------
        directory : Path
            Project root (created).
        rulesets : tuple[str, ...]
            `--ruleset` values.

        Returns
        ----------
        CheckReport
            The run.
    """
    for path, text in SAMPLE.items():
        (directory / path).parent.mkdir(parents=True, exist_ok=True)
        (directory / path).write_text(text, encoding="utf-8")
    (directory / PROJECT_DIRECTORY_NAME).mkdir(exist_ok=True)
    (directory / PROJECT_DIRECTORY_NAME / CONFIG_FILE_NAME).write_text("[jccs]\nversion = 3\ncache = false\nhistory = false\n", encoding="utf-8")
    return check_project(directory, CheckOptions(rulesets=rulesets))


def JT_gnu_rules_identity() -> None:
    """
        Every rule of `gnu` has a qualified ID, a `CGNU-` code made of its category letter and a number, a guide
        section (`[standard] ref`), a rationale, and a major or minor severity; codes are numbered from 1 in each
        category without gaps.

        Returns
        ----------
        None
            Nothing.
    """
    rules: list[RuleDefinition] = _rules()
    letters: dict[str, str] = {
        "files_organization": "O", "global_scope": "G", "functions": "F", "layout_inside_a_function_scope": "L",
        "variables_and_types": "V", "control_structures": "C", "header_files": "H", "advanced": "A",
    }
    numbers: dict[str, list[int]] = {}
    for rule in rules:
        Assertion(rule.id.startswith("jccs:gnu/") and rule.code.startswith("CGNU-"), f"{rule.id}: identity {rule.code}")
        Assertion(rule.standard.ref != "" and rule.rationale.strip() != "", f"{rule.id}: guide section or rationale missing")
        Assertion(rule.builtin and not rule.custom and rule.language == "c", f"{rule.id}: flags")
        Assertion(rule.severity in (SeverityLevel.MAJOR, SeverityLevel.MINOR), f"{rule.id}: severity {rule.severity}")
        letter: str = letters[rule.category]
        Assertion(rule.code.startswith(f"CGNU-{letter}") and rule.code[len(letter) + len("CGNU-"):].isdigit(), f"{rule.id}: code {rule.code}")
        numbers.setdefault(letter, []).append(int(rule.code[len(letter) + len("CGNU-"):]))
    for letter, found in numbers.items():
        Assertion.eq(sorted(found), list(range(1, len(found) + 1)), f"CGNU-{letter} numbering")


def JT_gnu_covers_every_category() -> None:
    """
        `gnu` has rules in every Epitech category and lists no silent category (plan 22, SET-15).

        Returns
        ----------
        None
            Nothing.
    """
    ruleset: Ruleset = RuleCatalog.load().rulesets.rulesets[f"jccs:{RULESET}"]
    Assertion.eq(ruleset.silent, (), "silent categories")
    Assertion.eq({rule.category for rule in _rules()}, set(CATEGORIES), "covered categories")


def JT_gnu_rule_examples() -> None:
    """
        Every example of every rule of `gnu` gives exactly the findings it expects.

        Returns
        ----------
        None
            Nothing.
    """
    for rule in _rules():
        results = run_rule_examples(rule)
        Assertion(results, f"{rule.id}: no example")
        for result in results:
            Assertion(result.passed, f"{rule.id}:{result.example_id}: " + "; ".join(result.problems))


def JT_gnu_sample_project() -> None:
    """
        The sample project gives exactly the expected findings with `--ruleset gnu`: none in the files written in
        the GNU style, whose only outputs are review items of heuristic and manual checks; only rules of `gnu` run,
        and the default set gives no `CGNU-` finding.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        report: CheckReport = _run(Path(directory), (RULESET,))
        found: set[tuple[str, int, str]] = {(item.location.path, item.location.line, item.code) for item in report.result.diagnostics if not item.review}
        Assertion.eq(found, EXPECTED, "gnu findings")
        reviewed = [item for item in report.result.diagnostics if item.review]
        Assertion(reviewed and all(item.severity is SeverityLevel.INFO for item in reviewed), "review items")
        Assertion.eq({bound.rule.ruleset for bound in report.plan.rules}, {RULESET}, "only gnu rules run")
        default: CheckReport = _run(Path(directory), ())
        Assertion(not any(item.code.startswith("CGNU-") for item in default.result.diagnostics), "gnu findings with the default set")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the `gnu` ruleset (sources/rules/sets/gnu/, plan 22, section 10).
JTT_JCCS_RULES_Gnu: JarTest = JarTest()
JTT_JCCS_RULES_Gnu.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_RULES_Gnu.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_RULES_Gnu))
