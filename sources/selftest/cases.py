import functools
import json
import tempfile
import xml.etree.ElementTree as ElementTree
from collections.abc import Callable
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from sources.services import Services


# Header every sample C file starts with (C-G1).
SAMPLE_HEADER: str = "/*\n** EPITECH PROJECT, 2026\n** selftest\n** File description:\n** Sample file.\n*/\n\n"

# Sample project of the golden run: one clean file, one file with known findings.
SAMPLE_PROJECT: dict[str, str] = {
    "src/clean.c": SAMPLE_HEADER + "int add(int a, int b)\n{\n    return a + b;\n}\n",
    "src/dirty.c": SAMPLE_HEADER + "int main(void)\n{\n    int a = 1+2;\n\n    goto end;\nend:\n    return a; \n}\n",
}

# Findings the sample project must produce ("path:line:code"), non-review only.
SAMPLE_EXPECTED: frozenset[str] = frozenset({
    "src/dirty.c:10:C-L3",
    "src/dirty.c:12:C-C3",
    "src/dirty.c:14:C-G7",
})

# Text the lexer must reproduce byte for byte (comments, strings, directives, splices, CRLF).
LEXER_SAMPLE: str = (
    "#include <stdio.h>\r\n#define TWICE(x) ((x) * 2) \\\n    /* body */\n"
    "/* block\n comment */ static const char *s = \"a\\\"b\"; // line\n"
    "int f(char c) { return c == '\\'' ? 1 : TWICE(3); }\n"
)


def _sample_root(directory: str) -> Path:
    """
        Write the sample project in a directory (with a git root marker).

        Parameters
        ----------
        directory : str
            Empty directory.

        Returns
        ----------
        Path
            The project root.
    """
    root: Path = Path(directory).resolve()
    (root / ".git").mkdir()
    for path, content in SAMPLE_PROJECT.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(content, encoding="utf-8")
    return root


@functools.cache
def _environment(cwd: str, path_variable: str) -> tuple[Any, ...]:
    """
        Environment checks of `info --check-env`, computed once.

        Parameters
        ----------
        cwd : str
            Working directory.
        path_variable : str
            PATH used to find git.

        Returns
        ----------
        tuple[Any, ...]
            The checks.
    """
    import io

    from sources.subcommands.info.handler import environment_checks

    services: Services = Services(io.StringIO(), io.StringIO(), io.StringIO(), {"PATH": path_variable}, Path(cwd))
    return tuple(environment_checks(services))


def _environment_case(services: Services, name: str) -> Callable[[], None]:
    """
        Self-test of one environment check (warnings pass).

        Parameters
        ----------
        services : Services
            Process seams.
        name : str
            Check name.

        Returns
        ----------
        Callable[[], None]
            The test.
    """
    def test() -> None:
        for check in _environment(str(services.cwd), services.env.get("PATH", "")):
            if check.name == name:
                assert check.status != "fail", check.detail
                return
        raise AssertionError(f"no environment check named {name}")

    return test


def _example_case(rule_id: str, example_id: str) -> Callable[[], None]:
    """
        Self-test of one rule example (findings and fixes, plan 03 section 5.5).

        Parameters
        ----------
        rule_id : str
            Rule ID.
        example_id : str
            Example ID.

        Returns
        ----------
        Callable[[], None]
            The test.
    """
    def test() -> None:
        from sources.engine.examples import run_example
        from sources.rules.catalog import RuleCatalog

        rule = RuleCatalog.load().rules[rule_id]
        example = next(item for item in rule.examples if item.id == example_id)
        result = run_example(rule, example)
        assert result.passed, "; ".join(result.problems)

    return test


def lexer_lossless() -> None:
    """
        The lexer reproduces a file byte for byte and the parser does not crash on it.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.analysis.source import build_source_file
    from sources.analysis.unit import build_unit, lex_unit

    source = build_source_file("sample.c", LEXER_SAMPLE.encode("utf-8"))
    assert "".join(token.text for token in lex_unit(source)) == source.text, "tokens do not rebuild the text"
    unit = build_unit(source)
    assert [function.name for function in unit.functions] == ["f"], f"functions: {[function.name for function in unit.functions]}"


def config_template() -> None:
    """
        The `jccs.ini` template written for new projects is a valid configuration.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.configs.project import CONFIG_FILE_NAME, load_project_config_file, render_config_template
    from sources.rules.catalog import RuleCatalog

    with tempfile.TemporaryDirectory() as directory:
        path: Path = Path(directory) / CONFIG_FILE_NAME
        path.write_text(render_config_template(RuleCatalog.load().rules.values()), encoding="utf-8")
        load_project_config_file(path)


def _sample_report() -> Any:
    """
        Analyse the sample project from disk (full pipeline, nothing written into it).

        Returns
        ----------
        Any
            The CheckReport.
    """
    from sources.engine.api import CheckOptions, check_project

    with tempfile.TemporaryDirectory() as directory:
        return check_project(_sample_root(directory), CheckOptions(create_project_directory=False))


def project_run() -> None:
    """
        The sample project gives exactly the expected findings and exit code.

        Returns
        ----------
        None
            Nothing.
    """
    report = _sample_report()
    found: set[str] = {f"{item.location.path}:{item.location.line}:{item.code}" for item in report.result.diagnostics if not item.review}
    assert found == SAMPLE_EXPECTED, f"missing {sorted(SAMPLE_EXPECTED - found)}, unexpected {sorted(found - SAMPLE_EXPECTED)}"
    assert int(report.exit_code) == 84, f"exit code {int(report.exit_code)}"


def report_formats() -> None:
    """
        Every report format renders the sample project: JSON valid against the shipped schema, JUnit and SARIF
        parseable, HTML well formed, every JSON Lines line an object, the Markdown report titled.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.enums import ReportFormat
    from sources.outputs.registry import RenderOptions, render_report
    from sources.outputs.report import ReportView
    from sources.subcommands.info.handler import REPORT_SCHEMA_FILE
    from sources.utils.schema import schema_errors

    view = ReportView.build(_sample_report())
    options = RenderOptions(include_timing=False, summary_only=False)
    schema: Any = json.loads(REPORT_SCHEMA_FILE.read_text(encoding="utf-8"))
    errors: list[str] = schema_errors(schema, json.loads(render_report(view, ReportFormat.JSON, options)))
    assert not errors, f"JSON report: {errors[:3]}"
    ElementTree.fromstring(render_report(view, ReportFormat.JUNIT, options).split("\n", 1)[1])
    assert json.loads(render_report(view, ReportFormat.SARIF, options))["version"] == "2.1.0", "SARIF version"
    HTMLParser().feed(render_report(view, ReportFormat.HTML, options))
    assert render_report(view, ReportFormat.GITHUB, options).startswith("::"), "no GitHub annotation"
    kinds: list[str] = [json.loads(line)["kind"] for line in render_report(view, ReportFormat.JSONL, options).splitlines()]
    assert kinds[0] == "run" and kinds[-1] == "summary" and "diagnostic" in kinds, f"JSON Lines kinds: {kinds}"
    assert render_report(view, ReportFormat.MARKDOWN, options).startswith("## JCCS report\n"), "no Markdown title"


def fix_roundtrip() -> None:
    """
        Fixing the sample project reaches a fixpoint without rejected fixes, and fixing again changes nothing.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.configs.project import ProjectConfig
    from sources.engine.plan import build_plan
    from sources.fixers.engine import fix_project
    from sources.rules.catalog import RuleCatalog

    plan = build_plan(RuleCatalog.load(), ProjectConfig())
    contents: dict[str, bytes] = {path: text.encode("utf-8") for path, text in SAMPLE_PROJECT.items()}
    first = fix_project(plan, contents)
    assert first.converged and any(file.changed for file in first.files), "nothing fixed"
    assert not [item.reason for file in first.files for item in file.rejected], "a fix was rejected"
    second = fix_project(plan, dict(first.contents))
    assert not any(file.changed for file in second.files), "fixing twice changed a file"


# Golden self-tests, by name.
GOLDEN_CASES: dict[str, Callable[[], None]] = {
    "lexer_lossless": lexer_lossless,
    "config_template": config_template,
    "project_run": project_run,
    "report_formats": report_formats,
    "fix_roundtrip": fix_roundtrip,
}


def selftest_cases(services: Services) -> list[tuple[str, Callable[[], None]]]:
    """
        Tests of the self-test shipped with the program (plan 11, section 8): environment checks, every rule
        example, and golden runs. IDs are relative to the `selftest/` suite.

        Parameters
        ----------
        services : Services
            Process seams.

        Returns
        ----------
        list[tuple[str, Callable[[], None]]]
            (id, test) pairs, in a fixed order.
    """
    from sources.constants import RUNTIME_DEPENDENCIES
    from sources.rules.catalog import RuleCatalog

    cases: list[tuple[str, Callable[[], None]]] = []
    names: list[str] = ["python", *RUNTIME_DEPENDENCIES, "builtin_rules"]
    cases.extend((f"environment/{name}", _environment_case(services, name)) for name in names)
    try:
        rules = sorted(RuleCatalog.load().rules.values(), key=lambda rule: rule.id)
    except Exception:  # noqa: BLE001 - the environment/builtin_rules test reports the problem
        rules = []
    for rule in rules:
        cases.extend((f"rules/{rule.id}/{example.id}", _example_case(rule.id, example.id)) for example in rule.examples)
    cases.extend((f"golden/{name}", test) for name, test in GOLDEN_CASES.items())
    return cases
