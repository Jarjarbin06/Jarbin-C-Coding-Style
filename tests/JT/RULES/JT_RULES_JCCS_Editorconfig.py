import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.configs.editorconfig import EditorconfigReader, glob_pattern, parse_editorconfig
from sources.errors.config import RuleDefinitionError
from sources.rules.definition import EditorconfigBinding, RuleDefinition
from sources.rules.loader import load_rule_text
from tests.JT.helpers import expect_error, suite_exit_code


# A schema `{schema}` rule with an int argument; `{keys}` adds keys to its `[argument:width]` section.
RULE_TEXT: str = (
    "[rule]\nschema = {schema}\nid = demo/sample\nseverity = minor\n\n"
    "[argument:width]\ntype = int\ndefault = 80\nmin = 1\nmax = 200\n{keys}\n"
    "[argument:strict]\ntype = bool\ndefault = false\n\n"
    "[check:todo]\nkind = text_regex\npattern = TODO\n"
)


def _rule(keys: str, schema: int = 6) -> str:
    """
        Text of a custom rule whose `width` argument gets some keys.

        Parameters
        ----------
        keys : str
            Lines added to `[argument:width]`.
        schema : int
            Schema of the file.

        Returns
        ----------
        str
            The rule file content.
    """
    return RULE_TEXT.format(schema=schema, keys=keys)


def _error(text: str, needle: str) -> None:
    """
        Assert that a rule text is refused with a message containing a text.

        Parameters
        ----------
        text : str
            Rule file content.
        needle : str
            Text expected in the message.

        Returns
        ----------
        None
            Nothing.
    """
    error: RuleDefinitionError | None = expect_error(RuleDefinitionError, load_rule_text, text, "demo", "sample", message=f"rule accepted, expected '{needle}'")
    if error is not None:
        Assertion(needle in error.message, f"'{needle}' not in '{error.message}'")


def JT_editorconfig_globs() -> None:
    """
        Editorconfig globs: `*` stops at `/`, `**` does not, `?`, character classes, alternatives and integer ranges;
        a glob without `/` matches a name at any depth, a glob with `/` is relative to its file.

        Returns
        ----------
        None
            Nothing.
    """
    cases: tuple[tuple[str, str, bool], ...] = (
        ("*", "a.c", True), ("*", "src/deep/a.c", True), ("*.c", "src/a.h", False),
        ("*.{c,h}", "src/a.h", True), ("*.{c,h}", "src/a.py", False),
        ("src/*.c", "src/a.c", True), ("src/*.c", "src/x/a.c", False), ("/src/*.c", "src/a.c", True),
        ("src/**.c", "src/x/y/a.c", True), ("a?.c", "ab.c", True), ("a?.c", "a/.c", False),
        ("[ab].c", "b.c", True), ("[!ab].c", "b.c", False), ("file{1..3}.c", "file2.c", True), ("file{1..3}.c", "file4.c", False),
        ("Makefile", "sub/Makefile", True), ("{lib,src}/*.py", "lib/m.py", True),
    )
    for glob, path, expected in cases:
        Assertion.eq(glob_pattern(glob).fullmatch(path) is not None, expected, f"{glob} against {path}")


def JT_editorconfig_reader() -> None:
    """
        The properties of a file come from the `.editorconfig` files of its folder up to the project root; nearer
        files and later sections win; `root = true` stops the search; names and values are read in lower case;
        comments and junk lines are ignored.

        Returns
        ----------
        None
            Nothing.
    """
    parsed = parse_editorconfig("# comment\nroot = TRUE\n; other\n[*]\nIndent_Size = 4\njunk line\n[*.c]\nmax_line_length = 100\n")
    Assertion.eq((parsed.root, [section.glob for section in parsed.sections]), (True, ["*", "*.c"]), "parsed file")
    Assertion.eq(parsed.sections[0].properties, {"indent_size": "4"}, "lower-case names")
    with tempfile.TemporaryDirectory() as directory:
        root: Path = Path(directory)
        (root / "src" / "lib").mkdir(parents=True)
        (root / ".editorconfig").write_text("root = true\n[*.c]\nmax_line_length = 90\nindent_style = Space\n[src/*.c]\nmax_line_length = 95\n")
        (root / "src" / "lib" / ".editorconfig").write_text("[*.c]\nmax_line_length = 100\n")
        reader: EditorconfigReader = EditorconfigReader(root)
        Assertion.eq(reader.properties("main.c"), {"max_line_length": "90", "indent_style": "space"}, "root file")
        Assertion.eq(reader.properties("src/a.c")["max_line_length"], "95", "later section of the same file")
        Assertion.eq(reader.properties("src/lib/b.c")["max_line_length"], "100", "nearer file")
        Assertion.eq(reader.properties("notes.txt"), {}, "no matching section")
        (root / "src" / "lib" / ".editorconfig").write_text("root = true\n[*.h]\nindent_size = 2\n")
        Assertion.eq(EditorconfigReader(root).properties("src/lib/b.c"), {}, "root = true in a sub-folder stops the search")
        Assertion(reader.found, "root .editorconfig not found")


def JT_editorconfig_rule_keys() -> None:
    """
        `[argument:<name>] editorconfig` (schema 6) binds an argument to a property, with optional int bounds inside
        the bounds of the argument; refused: an older schema, an unknown property, a property of another type,
        bounds on a non-int argument or without `editorconfig`, bounds outside the argument or reversed.

        Returns
        ----------
        None
            Nothing.
    """
    rule: RuleDefinition = load_rule_text(_rule("editorconfig = MAX_LINE_LENGTH\neditorconfig.min = 79\neditorconfig.max = 99\n"), "demo", "sample")
    Assertion.eq(dict(rule.editorconfig), {"width": EditorconfigBinding("max_line_length", 79.0, 99.0)}, "binding")
    Assertion.eq(dict(load_rule_text(_rule(""), "demo", "sample").editorconfig), {}, "no binding")
    _error(_rule("editorconfig = max_line_length\n", schema=5), "needs schema 6")
    _error(_rule("editorconfig = line_width\n"), "Unknown .editorconfig property 'line_width'")
    _error(_rule("editorconfig = insert_final_newline\n"), "needs an argument of type bool")
    _error(_rule("editorconfig.max = 99\n"), "bounds without 'editorconfig'")
    _error(_rule("editorconfig = max_line_length\neditorconfig.max = 500\n"), "outside its own bounds")
    _error(_rule("editorconfig = max_line_length\neditorconfig.min = 99\neditorconfig.max = 79\n"), "outside its own bounds")
    _error(_rule("editorconfig = max_line_length\neditorconfig.min = many\n"), "Invalid editorconfig.min")
    bool_rule: str = RULE_TEXT.format(schema=6, keys="").replace("[argument:strict]\ntype = bool\ndefault = false\n",
                                                                     "[argument:strict]\ntype = bool\ndefault = false\neditorconfig = insert_final_newline\neditorconfig.max = 1\n")
    _error(bool_rule, "applies to an int argument only")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of `.editorconfig` reading and the schema 6 keys of rule files (plan 36, POLISH-04).
JTT_JCCS_RULES_Editorconfig: JarTest = JarTest()
JTT_JCCS_RULES_Editorconfig.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_RULES_Editorconfig.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_RULES_Editorconfig))
