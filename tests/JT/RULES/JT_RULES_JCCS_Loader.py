import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.enums import Detection, FileKind, ReportMode, RuleStatus, SeverityLevel
from sources.errors.config import RuleDefinitionError
from sources.rules.definition import RuleDefinition
from sources.rules.loader import load_rule_file, load_rule_text
from tests.JT.helpers import expect_error, suite_exit_code


# Header of a valid rule; tests append checks and examples.
RULE_HEADER: str = "[rule]\nschema = 2\nid = demo/sample\nseverity = minor\n"

# A valid check used when the test is about something else.
SIMPLE_CHECK: str = "[check:trailing]\nkind = text_regex\npattern = [ \\t]+$\n"


def _load(text: str) -> RuleDefinition:
    """
        Load a rule text as demo/sample.

        Parameters
        ----------
        text : str
            Rule file content.

        Returns
        ----------
        RuleDefinition
            The rule.
    """
    return load_rule_text(text, "demo", "sample")


def _error(text: str, needle: str) -> None:
    """
        Assert that a rule text is rejected with a message containing a word.

        Parameters
        ----------
        text : str
            Rule file content.
        needle : str
            Text expected in the error message.

        Returns
        ----------
        None
            Nothing.
    """
    error = expect_error(RuleDefinitionError, _load, text, message=f"rule accepted, expected error about '{needle}'")
    if error is not None:
        Assertion(needle in error.message, f"'{needle}' not in '{error.message}'")


# ---------------------------------------------------------------------------
# Valid rules
# ---------------------------------------------------------------------------

def JT_loader_defaults() -> None:
    """
        Unset fields get their documented defaults.

        Returns
        ----------
        None
            Nothing.
    """
    rule = _load(RULE_HEADER + SIMPLE_CHECK)
    Assertion.eq((rule.id, rule.category, rule.name), ("project:demo/sample", "demo", "sample"), "invalid identity")
    Assertion.eq((rule.package, rule.ruleset, rule.local_id, rule.custom), ("project", None, "demo/sample", True), "invalid custom rule identity")
    Assertion.eq(rule.code, "project:demo/sample", "invalid default code")
    Assertion.eq(rule.applies_to, frozenset({FileKind.C, FileKind.H}), "invalid default applies_to")
    Assertion.eq((rule.detection, rule.status, rule.suppressible), (Detection.AUTOMATIC, RuleStatus.PREVIEW, True), "invalid defaults")
    check = rule.checks[0]
    Assertion.eq((check.id, check.kind, check.report), ("trailing", "text_regex", ReportMode.EACH), "invalid check")
    Assertion.eq(check.parameters["pattern"].value.pattern, "[ \\t]+$", "invalid literal parameter")


def JT_loader_full_rule() -> None:
    """
        A rule with Epitech data, arguments, references, overrides and examples loads completely.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = (
        "[rule]\nschema = 2\nid = demo/sample\nseverity = fatal\nstatus = stable\napplies_to = any\naliases = DEMO1\n"
        "[epitech]\nref = C-X1\nversion = 8\nbanana = partial\n"
        "[argument:max_lines]\ntype = int\ndefault = 20\nmin = 1\n"
        "[check:body]\nkind = node_metric\ntarget = function_definition\nmeasure = body_lines\nmax = @max_lines\nseverity = info\nreport = once_per_node\nmessage = {code}: {value} > {limit} ({max_lines})\n"
        "[example:good_1]\nkind = good\n[example:good_1:file:a.c]\ncode =\n    |int f(void)\n    |{\n    |}\n"
        "[example:bad_1]\nkind = bad\nexpect = 1:1:body\n[example:bad_1:file:b.c]\nfinal_newline = false\ncode =\n    |x\n"
    )
    rule = _load(text)
    Assertion.eq(rule.code, "C-X1", "Epitech ref not used as code")
    Assertion.eq(rule.selectors, ("project:demo/sample", "C-X1", "DEMO1"), "invalid selectors")
    Assertion(rule.suppressible is False, "fatal rule suppressible")
    Assertion.eq(rule.applies_to, frozenset(FileKind), "'any' not expanded")
    Assertion.eq(rule.arguments["max_lines"].default, 20, "invalid argument default")
    Assertion.eq(rule.checks[0].parameters["max"].reference, "max_lines", "reference not kept")
    Assertion(rule.checks[0].severity is SeverityLevel.INFO, "check severity override lost")
    Assertion.eq(rule.examples[1].expect[0].path, "b.c", "single-file expect path not filled")
    Assertion.eq(rule.examples[1].files[0].content, b"x", "final_newline = false ignored")
    Assertion.eq(rule.examples[0].files[0].content, b"int f(void)\n{\n}\n", "invalid example content")


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

def JT_loader_rule_section_errors() -> None:
    """
        Schema, id, severity and unknown keys/sections are validated.

        Returns
        ----------
        None
            Nothing.
    """
    _error("[rule]\nschema = 1\nid = demo/sample\nseverity = minor\n" + SIMPLE_CHECK, "schema")
    _error("[rule]\nschema = 2\nid = demo/other\nseverity = minor\n" + SIMPLE_CHECK, "location")
    _error("[rule]\nschema = 2\nid = demo/sample\n" + SIMPLE_CHECK, "severity")
    _error(RULE_HEADER + "titel = x\n" + SIMPLE_CHECK, "titel")
    _error(RULE_HEADER + SIMPLE_CHECK + "[misc]\n", "Unknown section")
    _error(RULE_HEADER, "at least one")
    _error(RULE_HEADER.replace("minor", "huge") + SIMPLE_CHECK, "severity")


def JT_loader_unknown_key_hint() -> None:
    """
        Unknown keys get a "did you mean" hint.

        Returns
        ----------
        None
            Nothing.
    """
    error = expect_error(RuleDefinitionError, _load, RULE_HEADER + "sumary = x\n" + SIMPLE_CHECK)
    if error is not None:
        Assertion.eq(error.hint, "Did you mean 'summary'?", "invalid hint")
        Assertion.eq(error.line, 5, "invalid error line")


def JT_loader_check_errors() -> None:
    """
        Check kinds, parameters, references, targets, where keys and messages are validated.

        Returns
        ----------
        None
            Nothing.
    """
    _error(RULE_HEADER + "[check:x]\nkind = magic\n", "Unknown primitive")
    _error(RULE_HEADER + "[check:x]\nkind = python\nentry = a:B\n", "not supported")
    _error(RULE_HEADER + "[check:x]\nkind = text_regex\n", "requires 'pattern'")
    _error(RULE_HEADER + "[check:x]\nkind = text_regex\npattern = (\n", "invalid regular expression")
    _error(RULE_HEADER + "[check:x]\nkind = text_regex\npattern = a\npatern = b\n", "patern")
    _error(RULE_HEADER + "[check:x]\nkind = line_metric\nmax = @nothing\n", "unknown argument")
    _error(RULE_HEADER + "[argument:n]\ntype = str\ndefault = a\n[check:x]\nkind = line_metric\nmax = @n\n", "cannot feed")
    _error(RULE_HEADER + "[check:x]\nkind = node_metric\ntarget = line\nmeasure = body_lines\nmax = 1\n", "Invalid target")
    _error(RULE_HEADER + "[check:x]\nkind = text_regex\npattern = a\nwhere.node = if_statement\n", "not supported")
    _error(RULE_HEADER + "[check:x]\nkind = text_regex\npattern = a\nmessage = {code} {nope}\n", "nope")
    _error(RULE_HEADER + "[check:x]\nkind = blank_lines\nregion = file_start\n", "needs at least one")
    _error(RULE_HEADER + "[check:x]\nkind = node_metric\nmeasure = count:nonsense\nmax = 1\n", "unknown node kind")
    _error(RULE_HEADER + "[check:x]\nkind = text_regex\npattern = a\ndetection = manual\n", "manual")
    _error(RULE_HEADER + "[check:x]\nkind = text_regex\npattern = a\nfix = safe\n", "fix.kind")


def JT_loader_argument_errors() -> None:
    """
        Arguments need a type, a valid default and choices for enums.

        Returns
        ----------
        None
            Nothing.
    """
    _error(RULE_HEADER + "[argument:n]\ndefault = 1\n" + SIMPLE_CHECK, "no type")
    _error(RULE_HEADER + "[argument:n]\ntype = int\n" + SIMPLE_CHECK, "no default")
    _error(RULE_HEADER + "[argument:n]\ntype = int\ndefault = 0\nmin = 1\n" + SIMPLE_CHECK, "must be >=")
    _error(RULE_HEADER + "[argument:n]\ntype = enum\ndefault = a\n" + SIMPLE_CHECK, "no choices")
    _error(RULE_HEADER + "[argument:Bad]\ntype = int\ndefault = 1\n" + SIMPLE_CHECK, "Invalid argument name")


def JT_loader_example_errors() -> None:
    """
        Examples need a kind, files, valid expect entries; stable rules need good and bad examples.

        Returns
        ----------
        None
            Nothing.
    """
    _error(RULE_HEADER.replace("minor", "minor\nstatus = stable") + SIMPLE_CHECK, "stable rule")
    _error(RULE_HEADER + SIMPLE_CHECK + "[example:a]\nkind = bad\nexpect = 1:1:trailing\n", "has no [example:a:file")
    _error(RULE_HEADER + SIMPLE_CHECK + "[example:a]\nkind = bad\nexpect = 1:1:nope\n[example:a:file:x.c]\ncode =\n    |x\n", "unknown check")
    _error(RULE_HEADER + SIMPLE_CHECK + "[example:a]\nkind = bad\nexpect = one\n[example:a:file:x.c]\ncode =\n    |x\n", "Invalid expect")
    _error(RULE_HEADER + SIMPLE_CHECK + "[example:a]\nkind = bad\n[example:a:file:x.c]\ncode =\n    |x\n", "expects no finding")
    _error(RULE_HEADER + SIMPLE_CHECK + "[example:a]\nkind = good\n[example:a:file:../x.c]\ncode =\n    |x\n", "relative")
    _error(RULE_HEADER + SIMPLE_CHECK + "[example:a]\nkind = good\n[example:a:file:x.c]\ncode = x\n", "start with '|'")


def JT_loader_file_location() -> None:
    """
        Rule files must live at <category>/<name>.ini; fixtures are read next to the file.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "demo").mkdir()
        misplaced = root / "sample.ini"
        misplaced.write_text(RULE_HEADER + SIMPLE_CHECK, encoding="utf-8")
        expect_error(RuleDefinitionError, load_rule_file, misplaced, root, builtin=False)
        (root / "demo" / "raw.bin").write_bytes(b"int x;")
        rule_file = root / "demo" / "sample.ini"
        rule_file.write_text(RULE_HEADER + SIMPLE_CHECK + "[example:a]\nkind = good\n[example:a:file:x.c]\nfixture = raw.bin\n", encoding="utf-8")
        rule = load_rule_file(rule_file, root, builtin=False)
        Assertion.eq(rule.examples[0].files[0].content, b"int x;", "fixture not read byte for byte")


def JT_loader_rule_schemas() -> None:
    """
        Schemas 2 to 6 load; schema 3 adds `[rule] advice`, schema 4 adds `[rule] rulesets` and `[standard]`, schema 5
        adds `where.field.<name>` and `where.min_lines`, each refused in an older file (schema 6, the editorconfig keys:
        `JT_RULES_JCCS_Editorconfig`); another schema is refused.

        Returns
        ----------
        None
            Nothing.
    """
    header3: str = RULE_HEADER.replace("schema = 2", "schema = 3")
    rule: RuleDefinition = _load(header3 + "rationale =\n    First line.\n    Second line.\nadvice = Do it by hand.\n" + SIMPLE_CHECK)
    Assertion.eq(rule.rationale, "First line.\nSecond line.", "rationale continuation lines")
    Assertion.eq(rule.advice, "Do it by hand.", "advice of a schema 3 rule")
    Assertion.eq(_load(RULE_HEADER + SIMPLE_CHECK).advice, "", "no advice in schema 2")
    _error(RULE_HEADER + "advice = Do it by hand.\n" + SIMPLE_CHECK, "needs schema 3")
    header4: str = RULE_HEADER.replace("schema = 2", "schema = 4")
    rule = _load(header4 + "rulesets = linux, gnu\n" + SIMPLE_CHECK + "[standard]\nname = Guide\nversion = 1\nref = 2.1\n")
    Assertion.eq(rule.rulesets, ("linux", "gnu"), "rulesets of a schema 4 rule")
    Assertion.eq((rule.standard.name, rule.standard.version, rule.standard.ref), ("Guide", "1", "2.1"), "[standard] of a schema 4 rule")
    _error(header3 + "rulesets = linux\n" + SIMPLE_CHECK, "needs schema 4")
    _error(header3 + SIMPLE_CHECK + "[standard]\nname = Guide\n", "needs schema 4")
    _error(header4 + SIMPLE_CHECK + "[standard]\nbanana = 1\n", "Unknown key 'banana' in [standard]")
    review: str = "[check:review]\nkind = manual_review\ntarget = function_definition\n"
    Assertion.eq(_load(header4 + review).checks[0].selection.fields, (), "schema 4 without the new where keys")
    _error(header4 + review + "where.field.return_type = int\n", "The key 'where.field.return_type' needs schema 5")
    _error(header4 + review + "where.min_lines = 2\n", "The key 'where.min_lines' needs schema 5")
    header5: str = RULE_HEADER.replace("schema = 2", "schema = 5")
    rule = _load(header5 + "rulesets = linux\n" + review + "where.field.return_type = int\nwhere.min_lines = 2\n")
    Assertion.eq((rule.checks[0].selection.fields, rule.checks[0].selection.min_lines), ((("return_type", frozenset({"int"})),), 2), "where keys of a schema 5 rule")
    Assertion.eq(_load(RULE_HEADER.replace("schema = 2", "schema = 6") + SIMPLE_CHECK).id, "project:demo/sample", "schema 6 loads")
    _error(RULE_HEADER.replace("schema = 2", "schema = 7") + SIMPLE_CHECK, "Unsupported schema")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/rules/loader.py.
JTT_JCCS_RULES_Loader: JarTest = JarTest()
JTT_JCCS_RULES_Loader.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_RULES_Loader.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_RULES_Loader))
