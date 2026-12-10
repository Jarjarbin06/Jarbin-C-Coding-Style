from jarbin_toolkit_jartest import JarTest, Assertion

from sources.analysis.project import build_project_context
from sources.configs.project import ProjectConfig
from sources.diagnostics.model import Diagnostic
from sources.engine.plan import build_plan
from sources.engine.runner import run_plan
from sources.rules.catalog import RuleCatalog
from sources.rules.loader import load_rule_text
from tests.JT.helpers import suite_exit_code


def _run(checks: str, files: dict[str, bytes], applies_to: str = "c, h", arguments: str = "") -> list[Diagnostic]:
    """
        Run a one-rule catalog made of the given checks on an in-memory project.

        Parameters
        ----------
        checks : str
            `[check:*]` sections.
        files : dict[str, bytes]
            Project files.
        applies_to : str
            File kinds of the rule.
        arguments : str
            `[argument:*]` sections.

        Returns
        ----------
        list[Diagnostic]
            Diagnostics of the rule.
    """
    text: str = f"[rule]\nschema = 2\nid = demo/sample\nseverity = minor\napplies_to = {applies_to}\n{arguments}{checks}"
    rule = load_rule_text(text, "demo", "sample")
    plan = build_plan(RuleCatalog([rule]), ProjectConfig(), only=("project:demo/sample",))
    result = run_plan(plan, build_project_context(files))
    return [diagnostic for diagnostic in result.diagnostics if diagnostic.rule_id == "project:demo/sample"]


def _keys(diagnostics: list[Diagnostic]) -> list[str]:
    """
        "path:line:column:check" of diagnostics.

        Parameters
        ----------
        diagnostics : list[Diagnostic]
            The diagnostics.

        Returns
        ----------
        list[str]
            The keys, in report order.
    """
    return [f"{item.location.path}:{item.location.line}:{item.location.column}:{item.check_id}" for item in diagnostics]


# ---------------------------------------------------------------------------
# Text primitives
# ---------------------------------------------------------------------------

def JT_text_regex_targets() -> None:
    """
        text_regex works on lines, decoded text and raw bytes.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, bytes] = {"a.c": b"int x;\r\nint  y;\n"}
    Assertion.eq(_keys(_run("[check:x]\nkind = text_regex\npattern = \\s{2}\n", files)), ["a.c:2:4:x"], "line mode")
    Assertion.eq(_keys(_run("[check:x]\nkind = text_regex\non = bytes\npattern = \\r\n", files)), ["a.c:1:7:x"], "bytes mode")
    Assertion.eq(_keys(_run("[check:x]\nkind = text_regex\non = text\npattern = ;\\r?\\nint\n", files)), ["a.c:1:6:x"], "text mode across lines")


def JT_text_regex_require() -> None:
    """
        A required pattern is reported where the anchor says when it is missing; empty files are skipped.

        Returns
        ----------
        None
            Nothing.
    """
    check: str = "[check:x]\nkind = text_regex\non = bytes\npattern = ^/\\*\nmode = require\nanchor = file_start\n"
    Assertion.eq(_keys(_run(check, {"a.c": b"int x;\n", "b.c": b"/* ok */\n", "e.c": b""})), ["a.c:1:1:x"], "invalid require result")


def JT_line_metric_measures() -> None:
    """
        line_metric counts visual columns (tabs expanded) or characters.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, bytes] = {"a.c": b"\tab\nabcde\n"}
    visual = _run("[check:x]\nkind = line_metric\ntab_width = 4\nmax = 5\n", files)
    Assertion.eq(_keys(visual), ["a.c:1:3:x"], "tab not expanded")
    Assertion.eq((visual[0].data["value"], visual[0].data["limit"]), (6, 5), "invalid value and limit")
    Assertion.eq(_keys(_run("[check:x]\nkind = line_metric\nmeasure = characters\nmax = 4\n", files)), ["a.c:2:5:x"], "character measure")


def JT_blank_lines_regions() -> None:
    """
        blank_lines counts leading, trailing and between-function blank lines; comments do not count.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, bytes] = {"a.c": b"\n\nint a(void)\n{\n}\n/* doc */\nint b(void)\n{\n}\n\n\n"}
    Assertion.eq(_keys(_run("[check:x]\nkind = blank_lines\nregion = file_start\nmax = 0\n", files)), ["a.c:1:1:x"], "leading")
    Assertion.eq(_keys(_run("[check:x]\nkind = blank_lines\nregion = file_end\nmax = 1\n", files)), ["a.c:11:1:x"], "trailing")
    between = _run("[check:x]\nkind = blank_lines\nregion = between:function_definition\nexact = 1\n", files)
    Assertion.eq(_keys(between), ["a.c:7:1:x"], "between functions")
    Assertion.eq(between[0].data["value"], 0, "comment counted as blank")


# ---------------------------------------------------------------------------
# Token and syntax primitives
# ---------------------------------------------------------------------------

def JT_token_forbid_contexts() -> None:
    """
        token_forbid skips strings and comments by default, and honours where.context.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, bytes] = {"a.c": b"/* goto */\nint f(void)\n{\n    char *s = \"goto\";\n    goto end; // goto\nend:\n    return 0;\n}\n"}
    Assertion.eq(_keys(_run("[check:x]\nkind = token_forbid\nvalues = goto\n", files)), ["a.c:5:5:x"], "goto outside code reported")
    comments = _run("[check:x]\nkind = token_forbid\nkinds = comment\nwhere.context = function_body\n", files)
    Assertion.eq(_keys(comments), ["a.c:5:15:x"], "comment context")
    by_name = _run("[check:x]\nkind = token_forbid\nkinds = identifier\nwhere.name = ^en\n", files)
    Assertion.eq(_keys(by_name), ["a.c:5:10:x", "a.c:6:1:x"], "name filter")


def JT_node_metric_targets() -> None:
    """
        node_metric measures declarators (prototypes included), structs and files (with storage filters).

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, bytes] = {
        "a.c": b"struct s { int a, b; char c; };\nint p(int a, int b, int c);\nstatic int f(void)\n{\n    return 0;\n}\nint g(void)\n{\n    return 1;\n}\n",
    }
    Assertion.eq(_keys(_run("[check:x]\nkind = node_metric\ntarget = function_declarator\nmeasure = named_parameters\nmax = 2\n", files)), ["a.c:2:5:x"], "declarators")
    Assertion.eq(_keys(_run("[check:x]\nkind = node_metric\ntarget = struct_definition\nmeasure = fields\nmax = 2\n", files)), ["a.c:1:1:x"], "fields")
    exported = _run("[check:x]\nkind = node_metric\ntarget = file\nmeasure = count:function_definition\nwhere.storage = not static\nmax = 0\n", files)
    Assertion.eq((_keys(exported), exported[0].data["value"]), (["a.c:1:1:x"], 1), "storage filter on counted nodes")


def JT_report_modes() -> None:
    """
        `report` keeps one finding per line or per file.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, bytes] = {"a.c": b"int a; int b;\nint c;\n"}
    check: str = "[check:x]\nkind = token_forbid\nvalues = int\n"
    Assertion.eq(len(_run(check, files)), 3, "each")
    Assertion.eq(len(_run(check + "report = once_per_line\n", files)), 2, "once_per_line")
    Assertion.eq(len(_run(check + "report = once_per_file\n", files)), 1, "once_per_file")


def JT_message_rendering() -> None:
    """
        Messages use the standard placeholders, finding data and rule arguments.

        Returns
        ----------
        None
            Nothing.
    """
    arguments: str = "[argument:limit_name]\ntype = str\ndefault = width\n"
    check: str = "[check:x]\nkind = line_metric\nmax = 3\nmessage = {code}/{check} {path}:{line} {value}>{limit} {limit_name}\n"
    diagnostics = _run(check, {"a.c": b"abcd\n"}, arguments=arguments)
    Assertion.eq(diagnostics[0].message, "project:demo/sample/x a.c:1 4>3 width", "invalid message")


# ---------------------------------------------------------------------------
# Review and project primitives
# ---------------------------------------------------------------------------

def JT_manual_review_items() -> None:
    """
        manual_review emits review items carrying the question.

        Returns
        ----------
        None
            Nothing.
    """
    check: str = "[check:x]\nkind = manual_review\ntarget = function_definition\ndetection = manual\nquestion = Is '{name}' fine?\n"
    items = _run(check, {"a.c": b"int f(void)\n{\n    return 0;\n}\n"})
    Assertion.eq(_keys(items), ["a.c:1:1:x"], "invalid review items")
    Assertion(items[0].review and items[0].is_manual, "review item not flagged")
    Assertion.eq(items[0].message, "project:demo/sample: Is 'f' fine?", "invalid question")


def JT_symbol_linkage_project_context() -> None:
    """
        symbol_linkage uses the project context: symbols used by another file are fine, exempt names too.

        Returns
        ----------
        None
            Nothing.
    """
    files: dict[str, bytes] = {
        "lib.c": b"int shared = 0;\nint local_only = 0;\nint used(void)\n{\n    return local_only;\n}\nint lonely(void)\n{\n    return 0;\n}\n",
        "main.c": b"int main(void)\n{\n    return used() + shared;\n}\n",
        "lib.h": b"int lonely(void);\n",
    }
    check: str = "[check:x]\nkind = symbol_linkage\nexempt = main\n"
    Assertion.eq(_keys(_run(check, files)), ["lib.c:2:5:x", "lib.c:7:5:x"], "invalid unused symbols")
    only_functions = _run("[check:x]\nkind = symbol_linkage\nsymbol_kinds = function\nexempt = main\n", files)
    Assertion.eq(_keys(only_functions), ["lib.c:7:5:x"], "symbol_kinds ignored")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/rules/primitives/.
JTT_JCCS_RULES_Primitives: JarTest = JarTest()
JTT_JCCS_RULES_Primitives.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_RULES_Primitives.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_RULES_Primitives))
