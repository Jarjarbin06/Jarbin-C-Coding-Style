import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.constants import CONFIG_FILE_NAME, PROJECT_DIRECTORY_NAME
from sources.engine.api import CheckOptions, CheckReport, check_project
from sources.engine.examples import run_rule_examples
from sources.rules.catalog import RuleCatalog
from sources.rules.definition import RuleDefinition
from tests.JT.helpers import suite_exit_code


# Set tested by this group.
RULESET: str = "linux"

# Header of the clean sample project.
HEADER: str = (
    "/* SPDX-License-Identifier: GPL-2.0 */\n"
    "#ifndef _LINUX_DEMO_H\n"
    "#define _LINUX_DEMO_H\n"
    "\n"
    "#include <linux/types.h>\n"
    "\n"
    "#define DEMO_MAX_USERS\t16\n"
    "\n"
    "enum demo_state {\n"
    "\tDEMO_IDLE,\n"
    "\tDEMO_RUNNING,\n"
    "};\n"
    "\n"
    "struct demo_device {\n"
    "\tstruct kref ref;\n"
    "\tenum demo_state state;\n"
    "\tunsigned int users;\n"
    "};\n"
    "\n"
    "#ifdef CONFIG_DEMO_DEBUG\n"
    "void demo_dump(struct demo_device *dev);\n"
    "#else\n"
    "static inline void demo_dump(struct demo_device *dev)\n"
    "{\n"
    "}\n"
    "#endif\n"
    "\n"
    "int demo_add_user(struct demo_device *dev);\n"
    "bool demo_is_idle(const struct demo_device *dev);\n"
    "\n"
    "#endif /* _LINUX_DEMO_H */\n"
)

# Source file of the clean sample project.
SOURCE: str = (
    "// SPDX-License-Identifier: GPL-2.0\n"
    "/*\n"
    " * Demo driver: counts the users of a device.\n"
    " *\n"
    " * The device is shared, so it carries a reference count.\n"
    " */\n"
    "#include <linux/demo.h>\n"
    "#include <linux/slab.h>\n"
    "\n"
    "static unsigned int demo_limit = DEMO_MAX_USERS;\n"
    "\n"
    "static int demo_check(const struct demo_device *dev, unsigned int extra)\n"
    "{\n"
    "\tswitch (dev->state) {\n"
    "\tcase DEMO_IDLE:\n"
    "\tcase DEMO_RUNNING:\n"
    "\t\tbreak;\n"
    "\tdefault:\n"
    "\t\treturn -EINVAL;\n"
    "\t}\n"
    "\tif (dev->users + extra > demo_limit)\n"
    "\t\treturn -EBUSY;\n"
    "\treturn 0;\n"
    "}\n"
    "\n"
    "/**\n"
    " * demo_add_user() - Register one more user of a device.\n"
    " * @dev: the device.\n"
    " *\n"
    " * Return: 0 on success, or a negative error code.\n"
    " */\n"
    "int demo_add_user(struct demo_device *dev)\n"
    "{\n"
    "\tint ret;\n"
    "\n"
    "\tret = demo_check(dev, 1);\n"
    "\tif (ret)\n"
    "\t\treturn ret;\n"
    "\tdev->users++;\n"
    "\tdev->state = DEMO_RUNNING;\n"
    "\treturn 0;\n"
    "}\n"
    "EXPORT_SYMBOL(demo_add_user);\n"
    "\n"
    "/**\n"
    " * demo_is_idle() - Tell whether a device has no user.\n"
    " * @dev: the device.\n"
    " *\n"
    " * Return: true when no user is registered.\n"
    " */\n"
    "bool demo_is_idle(const struct demo_device *dev)\n"
    "{\n"
    "\tbool idle = false;\n"
    "\n"
    "\tif (!dev->users)\n"
    "\t\tidle = true;\n"
    "\treturn idle;\n"
    "}\n"
    "EXPORT_SYMBOL_GPL(demo_is_idle);\n"
    "\n"
    "struct demo_device *demo_create(void)\n"
    "{\n"
    "\tstruct demo_device *dev;\n"
    "\tunsigned int i;\n"
    "\n"
    "\tdev = kzalloc_obj(*dev, GFP_KERNEL);\n"
    "\tif (!dev)\n"
    "\t\treturn NULL;\n"
    "\tfor (i = 0; i < demo_limit; i++) {\n"
    "\t\tif (demo_check(dev, i) < 0)\n"
    "\t\t\tbreak;\n"
    "\t}\n"
    "\tkref_init(&dev->ref);\n"
    "\treturn dev;\n"
    "}\n"
)

# Sample project written in the kernel style (tabs of 8, K&R braces, kernel-doc, reference counts): no finding.
CLEAN: dict[str, str] = {
    "include/linux/demo.h": HEADER,
    "drivers/demo/demo.c": SOURCE,
}

# One file that breaks a known set of automatic rules.
BROKEN: dict[str, str] = {
    "drivers/demo/broken.c": (
        "/* -*- mode: c -*- */\n"
        "typedef struct demo_device *demo_t;\n"
        "\n"
        "int demo_broken(int CountOf) {\n"
        "        int a, b;\n"
        "\n"
        "\tif(CountOf)\n"
        "\t\tb = 1; a = 2;\n"
        "\tBUG_ON(!a);\n"
        "\treturn a+b;  \t\n"
        "}\n"
    ),
}

# Findings (not review items) of the broken file with the `linux` set: (path, line, code).
EXPECTED: set[tuple[str, int, str]] = {
    ("drivers/demo/broken.c", 1, "CLINUX-G4"),
    ("drivers/demo/broken.c", 2, "CLINUX-V3"),
    ("drivers/demo/broken.c", 4, "CLINUX-V2"),
    ("drivers/demo/broken.c", 4, "CLINUX-L3"),
    ("drivers/demo/broken.c", 5, "CLINUX-L1"),
    ("drivers/demo/broken.c", 5, "CLINUX-L5"),
    ("drivers/demo/broken.c", 7, "CLINUX-L4"),
    ("drivers/demo/broken.c", 8, "CLINUX-L2"),
    ("drivers/demo/broken.c", 9, "CLINUX-A3"),
    ("drivers/demo/broken.c", 10, "CLINUX-L4"),
    ("drivers/demo/broken.c", 10, "CLINUX-G1"),
}

# Every category of the Epitech style, each covered by at least one rule of `linux` (plan 22, SET-15).
CATEGORIES: frozenset[str] = frozenset({
    "files_organization", "global_scope", "functions", "layout_inside_a_function_scope", "variables_and_types",
    "control_structures", "header_files", "advanced",
})


def _rules() -> list[RuleDefinition]:
    """
        Rules of the set.

        Returns
        ----------
        list[RuleDefinition]
            The rules, by ID.
    """
    return [rule for rule in RuleCatalog.load().rules.values() if rule.ruleset == RULESET]


def _run(directory: Path, files: dict[str, str], rulesets: tuple[str, ...]) -> CheckReport:
    """
        Write a sample project and check it.

        Parameters
        ----------
        directory : Path
            Project root (created).
        files : dict[str, str]
            Files of the project, by path.
        rulesets : tuple[str, ...]
            `--ruleset` values.

        Returns
        ----------
        CheckReport
            The run.
    """
    for path, text in files.items():
        (directory / path).parent.mkdir(parents=True, exist_ok=True)
        (directory / path).write_text(text, encoding="utf-8")
    (directory / PROJECT_DIRECTORY_NAME).mkdir(exist_ok=True)
    (directory / PROJECT_DIRECTORY_NAME / CONFIG_FILE_NAME).write_text("[jccs]\nversion = 3\ncache = false\nhistory = false\n", encoding="utf-8")
    return check_project(directory, CheckOptions(rulesets=rulesets))


def _findings(report: CheckReport) -> set[tuple[str, int, str]]:
    """
        Findings of a run, review items left out.

        Parameters
        ----------
        report : CheckReport
            The run.

        Returns
        ----------
        set[tuple[str, int, str]]
            (path, line, code) of each finding.
    """
    return {(item.location.path, item.location.line, item.code) for item in report.result.diagnostics if not item.review}


def JT_linux_rules_identity() -> None:
    """
        Every rule of `linux` has a qualified ID, a `CLINUX-` code made of its category letter and a number, a guide section
        (`[standard] ref`) and a rationale; codes are numbered from 1 without gap in each category.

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
        category: str = rule.id.split("/")[1]
        Assertion(rule.id.startswith("jccs:linux/") and rule.code.startswith(f"CLINUX-{letters[category]}"), f"{rule.id}: identity {rule.code}")
        Assertion(rule.standard.ref != "" and rule.rationale.strip() != "", f"{rule.id}: guide section or rationale missing")
        Assertion(rule.builtin and not rule.custom and rule.language == "c", f"{rule.id}: flags")
        numbers.setdefault(category, []).append(int(rule.code[len("CLINUX-") + 1:]))
    Assertion.eq(set(numbers), set(CATEGORIES), "categories covered")
    for category, found in numbers.items():
        Assertion.eq(sorted(found), list(range(1, len(found) + 1)), f"{category}: numbering")
    Assertion.eq(len(rules), 32, "number of linux rules")


def JT_linux_rule_examples() -> None:
    """
        Every example of every rule of `linux` gives exactly the findings it expects.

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


def JT_linux_clean_project() -> None:
    """
        A project written in the kernel style gives no finding with `--ruleset linux`, only manual review items, and
        only rules of `linux` run.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        report: CheckReport = _run(Path(directory), CLEAN, (RULESET,))
        Assertion.eq(_findings(report), set(), "findings in the clean project")
        reviews: set[str] = {item.code.split(":")[0] for item in report.result.diagnostics if item.review}
        Assertion.eq(reviews, {"CLINUX-F2", "CLINUX-F5", "CLINUX-F6", "CLINUX-F8", "CLINUX-H1", "CLINUX-L2", "CLINUX-V2", "CLINUX-V4"}, "review items")
        Assertion.eq({bound.rule.ruleset for bound in report.plan.rules}, {RULESET}, "only linux rules run")


def JT_linux_sample_project() -> None:
    """
        A file that breaks the kernel style gives exactly the expected findings with `--ruleset linux`, and none with
        the default set.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        report: CheckReport = _run(Path(directory), CLEAN | BROKEN, (RULESET,))
        Assertion.eq(_findings(report), EXPECTED, "linux findings")
        default: CheckReport = _run(Path(directory), CLEAN | BROKEN, ())
        Assertion(not any(item.code.startswith("CLINUX-") for item in default.result.diagnostics), "linux findings with the default set")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the `linux` ruleset (sources/rules/sets/linux/, plan 22, section 10).
JTT_JCCS_RULES_Linux: JarTest = JarTest()
JTT_JCCS_RULES_Linux.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_RULES_Linux.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_RULES_Linux))
