import ast
import json
import os
import subprocess
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.testing import CheckResult, FixResult, run_check, run_fix
from jccs_python.addon import ADDON
from jccs_python.fixers.proofs import code_dump

from ..helpers import suite_exit_code
from ..projects import GOOGLE_BAD, PEP8_BAD, PEP257_BAD, SET_CONFIGS


# Faulty project of each ruleset.
BAD_PROJECTS: dict[str, dict[str, str]] = {"pep8": PEP8_BAD, "google": GOOGLE_BAD, "pep257": PEP257_BAD}

# Rule ids of the error diagnostics of JCCS itself: a frontend that raised, an unparsed region, a check that crashed.
INTERNAL_ERROR_RULES: frozenset[str] = frozenset({"jccs/analysis-error", "jccs/syntax-error", "jccs/internal-error"})

# Codes of `pep8` on PEP8_BAD that only unsafe fixers or no fixer address: they stay after `--fix`.
PEP8_LEFT: set[str] = {"PYPEP8-E401", "PYPEP8-E501", "PYPEP8-E711", "PYPEP8-E741", "PYPEP8-N801", "PYPEP8-N802"}

# Codes of `pep8` on PEP8_BAD that the safe fixers remove.
PEP8_FIXED: set[str] = {"PYPEP8-E201", "PYPEP8-E202", "PYPEP8-E225", "PYPEP8-E251", "PYPEP8-E302", "PYPEP8-E701", "PYPEP8-P306"}


# Root of the JCCS repository holding this addon (its `bin/jccs` runs the unsafe fixes end to end).
REPOSITORY: Path = Path(__file__).resolve().parents[5]

# Source directory of the addon, given to JCCS_ADDON_PATH by the end-to-end runs.
ADDON_DIRECTORY: Path = Path(__file__).resolve().parents[3]

# Codes of the rules whose missing docstrings or sections the template fixes, by preset.
TEMPLATE_CODES: dict[str, frozenset[str]] = {
    "pep257": frozenset({"PYPEP257-D100", "PYPEP257-D101", "PYPEP257-D102", "PYPEP257-D103", "PYPEP257-D104", "PYPEP257-D107"}),
    "pep8": frozenset({"PYPEP8-P801"}),
    "google": frozenset({"PYGOOGLE-D4", "PYGOOGLE-D6", "PYGOOGLE-D7", "PYGOOGLE-D8", "PYGOOGLE-D9", "PYGOOGLE-D10", "PYGOOGLE-D13",
                         "PYGOOGLE-D14"}),
}

# Project without docstrings, or with incomplete Google sections: decorators, async, generators, properties,
# overloads, static methods, nested classes and functions, a package, a file of descriptive summaries.
UNDOCUMENTED: dict[str, str] = {
    "pkg/__init__.py": "from pkg.shapes import Circle\n",
    "pkg/shapes.py": (
        "#!/usr/bin/env python3\n# License of the project.\n\nimport functools\nfrom typing import Iterator, overload\n\n\n"
        'def area(radius: float, scale=1, *factors, unit: str = "cm", **options) -> float:\n    if radius < 0:\n'
        '        raise ValueError("negative radius")\n    return 3.14 * radius ** 2 * scale\n\n\n'
        "async def fetch_all(session):\n\n    return await session.get()\n\n\n"
        "def walk(tree) -> Iterator[int]:\n    for node in tree:\n        yield node\n\n\n"
        "@functools.lru_cache(maxsize=None)\ndef cached(key):  # Cached lookup.\n    return key\n\n\n"
        "class Circle:\n    radius = 1\n\n    def __init__(self, radius):\n        self.radius = radius\n\n    @property\n"
        "    def diameter(self):\n        return self.radius * 2\n\n    @staticmethod\n    def unit(name):\n        return name\n\n"
        "    @overload\n    def grow(self, by: int) -> int: ...\n\n    @overload\n    def grow(self, by: str) -> str: ...\n\n"
        "    def grow(self, by):\n        return by\n\n    class Style:\n        def render(self):\n            def inner():\n"
        "                return 1\n\n            return inner()\n\n\nclass Empty:\n    pass\n"
    ),
    "pkg/rows.py": (
        '"""Tools to fetch rows."""\n\n\ndef fetch_rows(table, keys):\n    """Fetches rows from a table.\n\n'
        '    The rows are read in one request.\n    """\n    if not keys:\n        raise KeyError("keys")\n    return table.rows\n\n\n'
        'def fetch_cols(table, keys, limit):\n    """Fetches columns.\n\n    Args:\n        keys: The keys.\n\n    Returns:\n'
        '        The columns.\n    """\n    return table.cols[:limit]\n\n\ndef stream(table):\n    """Streams rows.\n\n'
        '    Reads lazily.\n    """\n    yield from table\n'
    ),
}


def _jccs(directory: Path, *arguments: str) -> str:
    """
        Output of `bin/jccs` run in a scratch project with the addon of this source tree.

        Parameters
        ----------
        directory : Path
            The project.
        *arguments : str
            The arguments.

        Returns
        ----------
        str
            Standard output (and error).
    """
    environment: dict[str, str] = {**os.environ, "JCCS_ADDON_PATH": str(ADDON_DIRECTORY), "NO_COLOR": "1"}
    completed: subprocess.CompletedProcess[str] = subprocess.run([str(REPOSITORY / "bin" / "jccs"), *arguments], cwd=directory, env=environment,
                                                                 capture_output=True, text=True, check=False)
    return completed.stdout + completed.stderr


def _codes(directory: Path) -> Counter[str]:
    """
        Codes of the findings of `jccs check` in a project (manual review items left out).

        Parameters
        ----------
        directory : Path
            The project.

        Returns
        ----------
        Counter[str]
            Count of each code.
    """
    output: str = _jccs(directory, "check", "--format", "json")
    report: Any = json.JSONDecoder().raw_decode(output[output.index("{"):])[0]
    return Counter(item["code"] for item in report["diagnostics"] if item.get("detection") != "manual")


def _code_without_all(text: str) -> str | None:
    """
        `code_dump` of a text without its module-level `__all__` assignment, which `insert_dunder_all` (plan 28, P-38)
        adds in the same unsafe run as the docstring templates.

        Parameters
        ----------
        text : str
            Python text.

        Returns
        ----------
        str | None
            The dump, or None when the text does not parse.
    """
    try:
        tree: ast.Module = ast.parse(text)
    except SyntaxError:
        return None
    tree.body = [statement for statement in tree.body
                 if not (isinstance(statement, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "__all__" for target in statement.targets))]
    return code_dump(ast.unparse(tree))


def _texts(directory: Path) -> dict[str, str]:
    """
        Python files of a project.

        Parameters
        ----------
        directory : Path
            The project.

        Returns
        ----------
        dict[str, str]
            Text by relative path.
    """
    return {path: (directory / path).read_text(encoding="utf-8") for path in UNDOCUMENTED}


def _same_program(before: str, after: str) -> bool:
    """
        Whether two texts are the same Python program (same tree without positions).

        Parameters
        ----------
        before : str
            Text before fixing.
        after : str
            Text after fixing.

        Returns
        ----------
        bool
            True when the trees are equal.
    """
    return ast.dump(ast.parse(before)) == ast.dump(ast.parse(after))


def _internal_errors(result: CheckResult | FixResult) -> list[str]:
    """
        Diagnostics of JCCS itself in a run (a check that crashed, a frontend that raised, an unparsed region): a check
        that crashes reports nothing, so its findings would look fixed.

        Parameters
        ----------
        result : CheckResult | FixResult
            The run.

        Returns
        ----------
        list[str]
            Rule id and path of each one.
    """
    return [f"{diagnostic.rule_id} {diagnostic.location.path}" for diagnostic in result.diagnostics if diagnostic.rule_id in INTERNAL_ERROR_RULES]


def JT_fix_runs_per_set() -> None:
    """
        `--fix` with each ruleset converges, keeps every program and is idempotent: a second run applies nothing.

        Returns
        ----------
        None
            Nothing.
    """
    for set_name, files in BAD_PROJECTS.items():
        first: FixResult = run_fix(files, SET_CONFIGS[set_name], addons=(ADDON,), languages=("python",))
        Assertion(first.converged, f"{set_name}: converged")
        Assertion.eq(_internal_errors(first), [], f"{set_name}: no check crashed")
        Assertion(all(_same_program(files[path], first.files[path]) for path in files), f"{set_name}: same programs")
        second: FixResult = run_fix(dict(first.files), SET_CONFIGS[set_name], addons=(ADDON,), languages=("python",))
        Assertion.eq((len(second.applied), dict(second.files)), (0, dict(first.files)), f"{set_name}: idempotent")


def JT_fix_safe_only() -> None:
    """
        `--fix` with `pep8` applies the safe layout fixers and leaves the findings of unsafe fixers and of rules
        without a fixer; every finding is reported before the fix and no check crashes, so a finding that is gone
        after the fix was fixed.

        Returns
        ----------
        None
            Nothing.
    """
    before: CheckResult = run_check(PEP8_BAD, addons=(ADDON,), languages=("python",))
    found: set[str] = {diagnostic.code for diagnostic in before.diagnostics if not diagnostic.is_manual}
    Assertion(PEP8_LEFT | PEP8_FIXED <= found, f"findings before the fix: {sorted((PEP8_LEFT | PEP8_FIXED) - found)} missing")
    result: FixResult = run_fix(PEP8_BAD, addons=(ADDON,), languages=("python",))
    Assertion.eq(_internal_errors(result), [], "no check crashed")
    Assertion(len(result.applied) > 0 and all(fix.applicability.value == "safe" for fix in result.applied), "safe fixes applied")
    left: set[str] = {diagnostic.code for diagnostic in result.diagnostics if not diagnostic.is_manual}
    Assertion(PEP8_LEFT <= left, f"unsafe and manual findings left: {sorted(PEP8_LEFT - left)}")
    Assertion.eq(left & PEP8_FIXED, set(), "safe findings fixed")
    Assertion("import os, sys\n" in result.files["inventory/stock.py"], "unsafe import split not applied")


def JT_fix_safe_plan28() -> None:
    """
        `--fix` applies the safe fixes of plan 28 milestone M1 end to end, proven by the verifier: a compound statement
        is split (PYPEP8-E701, P401; PYGOOGLE-L12, L13), redundant parentheses are removed (PYGOOGLE-L4), a trailing
        comma is added (PYPEP8-P502, PYGOOGLE-L8), and quotes are made consistent or unescaped (PYPEP8-P601, P602;
        PYGOOGLE-Q3); a second run changes nothing.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {"run.py": (
        '"""Run."""\n\nitems = [\n    \'a\',\n    \'b\'\n]\nif items: items.pop()\nelse: items = []\n'
        "for (first, second) in [(1, 2)]:\n    pass\nlabel = 'x'\nother = \"y\"\nmessage = 'it\\'s'\n"
    )}
    expected: dict[str, str] = {
        "pep8": ('"""Run."""\n\nitems = [\n    \'a\',\n    \'b\',\n]\nif items:\n    items.pop()\nelse:\n    items = []\n'
                 "for (first, second) in [(1, 2)]:\n    pass\nlabel = 'x'\nother = 'y'\nmessage = \"it's\"\n"),
        "google": ('"""Run."""\n\nitems = [\n    \'a\',\n    \'b\',\n]\nif items:\n    items.pop()\nelse:\n    items = []\n'
                   "for first, second in [(1, 2)]:\n    pass\nlabel = 'x'\nother = 'y'\nmessage = 'it\\'s'\n"),
    }
    codes: dict[str, tuple[str, ...]] = {
        "pep8": ("PYPEP8-E701", "PYPEP8-P401", "PYPEP8-P502", "PYPEP8-P601", "PYPEP8-P602"),
        "google": ("PYGOOGLE-L12", "PYGOOGLE-L13", "PYGOOGLE-L4", "PYGOOGLE-L8", "PYGOOGLE-Q3"),
    }
    for set_name, only in codes.items():
        first: FixResult = run_fix(files, SET_CONFIGS[set_name], addons=(ADDON,), languages=("python",), only=only)
        Assertion.eq(_internal_errors(first), [], f"{set_name}: no check crashed")
        Assertion.eq(first.files["run.py"], expected[set_name], f"{set_name}: fixed")
        Assertion(bool(first.applied) and all(fix.applicability.value == "safe" for fix in first.applied), f"{set_name}: safe fixes")
        Assertion.eq([diagnostic.code for diagnostic in first.diagnostics], [], f"{set_name}: nothing left")
        second: FixResult = run_fix(dict(first.files), SET_CONFIGS[set_name], addons=(ADDON,), languages=("python",), only=only)
        Assertion.eq(second.files["run.py"], first.files["run.py"], f"{set_name}: idempotent")


def JT_fix_safe_semicolons() -> None:
    """
        `--fix` removes the semicolons of `PYPEP8-E702` and `PYGOOGLE-L3` as a safe fix proven by the verifier, and
        leaves a compound statement on one line alone.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, str] = {"run.py": '"""Run."""\n\nfirst = 1; second = 2\nif first: first = 3; second = 4\n'}
    for set_name, code in (("pep8", "PYPEP8-E702"), ("google", "PYGOOGLE-L3")):
        result: FixResult = run_fix(files, SET_CONFIGS[set_name], addons=(ADDON,), languages=("python",), only=(code,))
        Assertion.eq(_internal_errors(result), [], f"{set_name}: no check crashed")
        Assertion.eq(result.files["run.py"], '"""Run."""\n\nfirst = 1\nsecond = 2\nif first: first = 3; second = 4\n', f"{set_name}: split")
        Assertion(bool(result.applied) and all(fix.applicability.value == "safe" for fix in result.applied), f"{set_name}: safe fixes")
        Assertion.eq([(diagnostic.code, diagnostic.location.line) for diagnostic in result.diagnostics], [(code, 5)], f"{set_name}: compound left")


def JT_fix_unsafe_docstring_templates() -> None:
    """
        `jccs check --fix --unsafe-fixes` with each preset inserts the docstring templates: the findings of the fixed
        rules are gone, no other finding appears, the code (the syntax tree without docstrings, and without the
        `__all__` that `insert_dunder_all` adds in the same run) is unchanged, and a second run changes nothing.

        Returns
        ----------
        None
            Nothing.
    """
    if not (REPOSITORY / "bin" / "jccs").is_file():
        return
    for preset, codes in TEMPLATE_CODES.items():
        with tempfile.TemporaryDirectory(prefix="jccs-python-docfix-") as name:
            directory: Path = Path(name)
            for path, text in UNDOCUMENTED.items():
                (directory / path).parent.mkdir(parents=True, exist_ok=True)
                (directory / path).write_text(text, encoding="utf-8")
            _jccs(directory, "init", "--preset", f"python:{preset}", "--yes")
            before: Counter[str] = _codes(directory)
            Assertion(sum(before[code] for code in codes) > 0, f"{preset}: template findings before")
            output: str = _jccs(directory, "check", "--fix", "--unsafe-fixes")
            Assertion("unsafe" in output, f"{preset}: unsafe fixes applied")
            fixed: dict[str, str] = _texts(directory)
            after: Counter[str] = _codes(directory)
            Assertion.eq({code: after[code] for code in codes if after[code]}, {}, f"{preset}: no finding of the fixed rules")
            Assertion.eq({code: (before[code], after[code]) for code in after if after[code] > before[code]}, {}, f"{preset}: no new finding")
            Assertion.eq({path: _code_without_all(text) for path, text in fixed.items()}, {path: _code_without_all(text) for path, text in UNDOCUMENTED.items()},
                         f"{preset}: same code")
            _jccs(directory, "check", "--fix", "--unsafe-fixes")
            Assertion.eq(_texts(directory), fixed, f"{preset}: idempotent")


def _module_lines(output: str) -> list[str]:
    """
        `PYGOOGLE-I1` lines of a `jccs check` output, sorted.

        Parameters
        ----------
        output : str
            The output.

        Returns
        ----------
        list[str]
            The lines.
    """
    return sorted(line.strip() for line in output.splitlines() if "PYGOOGLE-I1" in line)


def JT_fix_modules_only_project_scope() -> None:
    """
        `PYGOOGLE-I1` reads the module index of the project (a check of project scope, `Layer.PROJECT`): the result
        cache sees a module added to the package, `--parallel` gives the serial findings, and
        `jccs check --fix --unsafe-fixes` imports the module of a first-party function (`import_module`, plan 28 P-42),
        whose finding exists only with the other files of the project.

        Returns
        ----------
        None
            Nothing.
    """
    if not (REPOSITORY / "bin" / "jccs").is_file():
        return
    with tempfile.TemporaryDirectory(prefix="jccs-python-scope-") as name:
        directory: Path = Path(name)
        (directory / "app").mkdir()
        (directory / "app" / "__init__.py").write_text('"""App."""\n', encoding="utf-8")
        (directory / "app" / "util.py").write_text('"""Util."""\n\n\ndef helper():\n    """Help."""\n    return 1\n', encoding="utf-8")
        main: str = '"""Main."""\n\nfrom app import tools\nfrom app.util import helper\n\nX = (tools, helper)\n'
        (directory / "main.py").write_text(main, encoding="utf-8")
        _jccs(directory, "init", "--preset", "python:google", "--yes")
        first: list[str] = _module_lines(_jccs(directory, "check", "--only", "PYGOOGLE-I1"))
        Assertion.eq(len(first), 2, "tools and helper reported")
        Assertion.eq(_module_lines(_jccs(directory, "check", "--only", "PYGOOGLE-I1", "--no-cache", "--parallel", "2")), first, "parallel: same findings")
        (directory / "app" / "tools.py").write_text('"""Tools."""\n', encoding="utf-8")
        cached: list[str] = _module_lines(_jccs(directory, "check", "--only", "PYGOOGLE-I1"))
        Assertion.eq(cached, _module_lines(_jccs(directory, "check", "--only", "PYGOOGLE-I1", "--no-cache")), "cache: same as a fresh run")
        Assertion.eq(len(cached), 1, "cache: the new module is no longer reported")
        _jccs(directory, "check", "--only", "PYGOOGLE-I1", "--fix", "--unsafe-fixes")
        Assertion.eq((directory / "main.py").read_text(encoding="utf-8"), main.replace("from app.util import helper", "from app import util").replace(
            "helper)", "util.helper)"), "first-party function: module imported")
        Assertion.eq(_module_lines(_jccs(directory, "check", "--only", "PYGOOGLE-I1")), [], "fixed: nothing left")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# In-memory `jccs check --fix` runs with the safe fixers of the addon, and `bin/jccs` runs with its unsafe fixers.
JTT_PYTHON_RUNS_Fix: JarTest = JarTest()
JTT_PYTHON_RUNS_Fix.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_PYTHON_RUNS_Fix.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_PYTHON_RUNS_Fix))
