import importlib.util
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.testing import CheckResult, run_check
from jccs_python.addon import ADDON

from ..helpers import corpus, suite_exit_code
from ..projects import PEP8_BAD, PEP257_BAD, RULESETS_DIRECTORY, SET_CONFIGS, rule_values


# Tool of each aliased set: (set, module that must be importable, command prefix, alias pattern).
TOOLS: tuple[tuple[str, str, tuple[str, ...], str], ...] = (
    ("pep8", "pycodestyle", ("-m", "pycodestyle", "--max-line-length=79", "--max-doc-length=72"), r"[EW]\d+"),
    ("pep8", "pep8ext_naming", ("-m", "flake8", "--isolated"), r"N\d+"),
    ("pep257", "pydocstyle", ("-m", "pydocstyle",), r"D\d+"),
)

# Documented differences between a rule and the tool code it aliases, as (file name, line, alias): none.
KNOWN_DIFFERENCES: frozenset[tuple[str, int, str]] = frozenset()

# A reported line of pycodestyle and flake8 (`path:line:column: CODE text`) and of pydocstyle (`path:line ...` then
# `    CODE: text`).
FLAT_LINE: re.Pattern[str] = re.compile(r"^(?P<path>[^:]+):(?P<line>\d+):\d+: (?P<code>[A-Z]+\d+) ")
DOCSTYLE_HEAD: re.Pattern[str] = re.compile(r"^(?P<path>[^:]+):(?P<line>\d+) ")
DOCSTYLE_CODE: re.Pattern[str] = re.compile(r"^\s+(?P<code>D\d+): ")


def _aliases(set_name: str, pattern: str) -> dict[str, str]:
    """
        Rule code of each tool alias of a set that matches a pattern.

        Parameters
        ----------
        set_name : str
            Ruleset.
        pattern : str
            Regular expression of the aliases of one tool.

        Returns
        ----------
        dict[str, str]
            Code by alias.
    """
    found: dict[str, str] = {}
    for path in sorted((RULESETS_DIRECTORY / set_name).glob("*/*.ini")):
        values: dict[str, str] = rule_values(path)
        for alias in (alias.strip() for alias in values["aliases"].split(",")):
            if re.fullmatch(pattern, alias):
                found[alias] = values["code"]
    return found


def _tool_findings(arguments: tuple[str, ...], aliases: dict[str, str], directory: Path, names: list[str]) -> set[tuple[str, int, str]]:
    """
        Lines a tool reports on files, for the given codes only.

        Parameters
        ----------
        arguments : tuple[str, ...]
            Interpreter arguments that run the tool.
        aliases : dict[str, str]
            Tool codes to keep.
        directory : Path
            Folder of the files.
        names : list[str]
            File names.

        Returns
        ----------
        set[tuple[str, int, str]]
            (file name, line, tool code).
    """
    select: str = "--select=" + ",".join(sorted(aliases))
    output: str = subprocess.run([sys.executable, *arguments, select, *names], cwd=directory, capture_output=True, text=True, check=False).stdout
    found: set[tuple[str, int, str]] = set()
    head: tuple[str, int] | None = None
    for line in output.splitlines():
        flat: re.Match[str] | None = FLAT_LINE.match(line)
        if flat and flat["code"] in aliases:
            found.add((Path(flat["path"]).name, int(flat["line"]), flat["code"]))
            continue
        docstyle: re.Match[str] | None = DOCSTYLE_HEAD.match(line)
        if docstyle:
            head = (Path(docstyle["path"]).name, int(docstyle["line"]))
            continue
        code: re.Match[str] | None = DOCSTYLE_CODE.match(line)
        if code and head is not None and code["code"] in aliases:
            found.add((*head, code["code"]))
    return found


def JT_parity_aliased_rules() -> None:
    """
        Every aliased rule reports the lines its tool reports on the corpus and the faulty projects (PYTHON-09), apart
        from the documented differences.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, bytes] = {name: content for name, content in corpus().items() if name.endswith(".py")}
    files.update({path.rsplit("/", 1)[-1]: text.encode() for path, text in {**PEP8_BAD, **PEP257_BAD}.items() if not path.endswith("__init__.py")})
    with tempfile.TemporaryDirectory(prefix="jccs-python-parity-") as scratch:
        directory: Path = Path(scratch)
        for name, content in files.items():
            (directory / name).write_bytes(content)
        for set_name, module, arguments, pattern in TOOLS:
            if importlib.util.find_spec(module) is None or (module == "pep8ext_naming" and importlib.util.find_spec("flake8") is None):
                continue
            aliases: dict[str, str] = _aliases(set_name, pattern)
            expected: set[tuple[str, int, str]] = _tool_findings(arguments, aliases, directory, sorted(files))
            result: CheckResult = run_check(files, SET_CONFIGS[set_name], addons=(ADDON,), languages=("python",), only=tuple(aliases.values()))
            by_code: dict[str, str] = {code: alias for alias, code in aliases.items()}
            ours: set[tuple[str, int, str]] = {(diagnostic.location.path, diagnostic.location.line, by_code[diagnostic.code])
                                               for diagnostic in result.diagnostics if diagnostic.code in by_code}
            Assertion.eq(sorted((ours ^ expected) - KNOWN_DIFFERENCES), [], f"{module}: lines that differ")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Parity of the aliased rules with pycodestyle, pep8-naming and pydocstyle (the `dev` extra of the addon). Skipped
# when none of them is installed.
JTT_PYTHON_RUNS_Parity: JarTest = JarTest()
JTT_PYTHON_RUNS_Parity.fetch()
if not any(importlib.util.find_spec(module) is not None for _set, module, _arguments, _pattern in TOOLS):
    print("Parity skipped: pycodestyle, pep8-naming and pydocstyle are not installed (pip install 'jccs-python[dev]').")
    for _benchmark in JTT_PYTHON_RUNS_Parity.get_tests().values():
        _benchmark.skip()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_PYTHON_RUNS_Parity.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_PYTHON_RUNS_Parity))
