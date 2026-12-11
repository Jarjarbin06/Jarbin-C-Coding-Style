from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.constants import PROGRAM_VERSION
from sources.errors.config import RuleDefinitionError
from sources.registries.registry import Registry
from sources.rules.definition import RuleDefinition
from sources.rules.loader import RuleFileReader, load_rule_text
from sources.rules.primitives.base import Primitive
from sources.rules.primitives.registry import PRIMITIVES, vanilla_primitive_registry
from tests.JT.helpers import expect_error, suite_exit_code


# Header of a schema 4 custom rule; `{extra}` adds `[rule]` keys.
RULE_HEADER: str = "[rule]\nschema = 4\nid = demo/sample\nseverity = minor\n{extra}"

# A check finding TODO; `{kind}` is the primitive as written.
TODO_CHECK: str = "[check:todo]\nkind = {kind}\npattern = TODO\n"


def _rule(extra: str = "", check: str = TODO_CHECK.format(kind="text_regex")) -> str:
    """
        Text of a schema 4 custom rule.

        Parameters
        ----------
        extra : str
            Lines added to `[rule]`.
        check : str
            Check sections.

        Returns
        ----------
        str
            The rule file content.
    """
    return RULE_HEADER.format(extra=extra) + check


def _load(text: str, **kwargs: object) -> RuleDefinition:
    """
        Load a rule text as `demo/sample`.

        Parameters
        ----------
        text : str
            Rule file content.
        **kwargs : object
            Options of load_rule_text (package, ruleset, language).

        Returns
        ----------
        RuleDefinition
            The rule.
    """
    return load_rule_text(text, "demo", "sample", **kwargs)  # type: ignore[arg-type]


def _error(text: str, needle: str, **kwargs: object) -> None:
    """
        Assert that a rule text is refused with a message containing a text.

        Parameters
        ----------
        text : str
            Rule file content.
        needle : str
            Text expected in the message.
        **kwargs : object
            Options of load_rule_text.

        Returns
        ----------
        None
            Nothing.
    """
    error: RuleDefinitionError | None = expect_error(RuleDefinitionError, _load, text, message=f"rule accepted, expected '{needle}'", **kwargs)
    if error is not None:
        Assertion(needle in error.message, f"'{needle}' not in '{error.message}'")


def _addon_registry() -> Registry[Primitive]:
    """
        Primitives of a run with an addon `demo` that registers `text_regex` under its own name.

        Returns
        ----------
        Registry[Primitive]
            The registry (vanilla, then `demo:text_regex`).
    """
    registry: Registry[Primitive] = vanilla_primitive_registry()
    registry.register("demo", "text_regex", PRIMITIVES["text_regex"], origin="addon:demo")
    return registry.freeze()


def _read(text: str, package: str, ruleset: str | None, packages: dict[str, str] | None = None) -> RuleDefinition:
    """
        Read a rule text with the primitives of `_addon_registry` and some loaded packages.

        Parameters
        ----------
        text : str
            Rule file content.
        package : str
            Package of the rule (`demo` for an addon rule, `project` for a custom one).
        ruleset : str | None
            Set of the rule.
        packages : dict[str, str] | None
            Loaded packages and versions (None: jccs and demo 1.2.0).

        Returns
        ----------
        RuleDefinition
            The rule.
    """
    loaded: dict[str, str] = packages if packages is not None else {"jccs": PROGRAM_VERSION, "demo": "1.2.0"}
    reader: RuleFileReader = RuleFileReader(Path("demo/sample.ini"), text, "demo/sample.ini", primitives=_addon_registry(), packages=loaded)
    return reader.read("demo", "sample", package != "project", package, ruleset, "c")


def JT_schema4_language() -> None:
    """
        `[rule] language` sets the language of a custom rule and its default file kinds; an unknown language, a
        language other than the set's for a set rule, and the key in schema 3 are refused.

        Returns
        ----------
        None
            Nothing.
    """
    make: RuleDefinition = _load(_rule("language = make\n"))
    Assertion.eq((make.language, make.applies_to, make.origin), ("make", frozenset({"make"}), "custom"), "invalid make rule")
    c_rule: RuleDefinition = _load(_rule("language = c\n"))
    Assertion.eq((c_rule.language, c_rule.applies_to), ("c", frozenset({"c", "h"})), "invalid c rule")
    _error(_rule("language = python\n"), "Unknown language 'python'")
    _error(_rule("language = make\n"), "but its ruleset checks c", package="jccs", ruleset="epitech", language="c")
    Assertion.eq(_load(_rule("language = make\n"), package="jccs", ruleset="make", language="make").language, "make", "set rule of its own language refused")
    _error(_rule("language = make\napplies_to = c\n"), "belongs to language c, not make")
    _error(_rule("language = c\n").replace("schema = 4", "schema = 3"), "The key 'language' needs schema 4")


def JT_schema4_requires() -> None:
    """
        `[rule] requires` lists loaded packages with an optional version constraint: a missing package, a malformed
        requirement and an unmet constraint are refused; `jccs>=2.0` is met.

        Returns
        ----------
        None
            Nothing.
    """
    rule: RuleDefinition = _load(_rule("requires = jccs>=2.0\n"))
    Assertion.eq(rule.requires, ("jccs>=2.0",), "met constraint refused")
    Assertion.eq(_load(_rule("requires = jccs\n")).requires, ("jccs",), "package without constraint refused")
    Assertion.eq(_load(_rule()).requires, (), "invalid default requires")
    _error(_rule("requires = python>=1.2\n"), "requires the package 'python', which is not loaded")
    _error(_rule("requires = jccs>=two\n"), "Invalid requirement 'jccs>=two'")
    _error(_rule("requires = Jccs\n"), "Invalid requirement")
    _error(_rule("requires = jccs>=99.0\n"), f"requires jccs>=99.0, but jccs {PROGRAM_VERSION} is loaded")
    _error(_rule("requires = jccs\n").replace("schema = 4", "schema = 3"), "The key 'requires' needs schema 4")
    addon: RuleDefinition = _read(_rule("requires =\n    demo>=1.2\n    jccs\n"), "project", None)
    Assertion.eq(addon.requires, ("demo>=1.2", "jccs"), "requirement of a loaded addon refused")
    error: RuleDefinitionError | None = expect_error(RuleDefinitionError, _read, _rule("requires = demo<1.0\n"), "project", None, message="unmet addon version accepted")
    Assertion(error is not None and "but demo 1.2.0 is loaded" in error.message, "invalid unmet addon message")


def JT_schema4_standard() -> None:
    """
        The `[standard]` section (schema 4) is read; an unknown key is refused; schema 3 refuses the section.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = _rule() + "[standard]\nname = Team guide\nref = T-1\nversion = 2\nurl = https://example.org/guide\n"
    rule: RuleDefinition = _load(text)
    Assertion.eq((rule.standard.name, rule.standard.ref, rule.standard.version, rule.standard.url), ("Team guide", "T-1", "2", "https://example.org/guide"), "invalid [standard]")
    _error(_rule() + "[standard]\nbanana = full\n", "Unknown key 'banana' in [standard]")
    _error((_rule() + "[standard]\nref = T-1\n").replace("schema = 4", "schema = 3"), "The section [standard] needs schema 4")


def JT_schema4_qualified_kinds() -> None:
    """
        `kind` and `fix.kind` accept qualified names: a vanilla name is stored bare, an addon name qualified. A bare
        name resolves in vanilla for a custom rule and in the addon first for an addon rule (REG-03).

        Returns
        ----------
        None
            Nothing.
    """
    vanilla: RuleDefinition = _load(_rule(check=TODO_CHECK.format(kind="jccs:text_regex")))
    Assertion.eq(vanilla.checks[0].kind, "text_regex", "qualified vanilla kind not stored bare")
    fixed: RuleDefinition = _load(_rule(check="[check:trailing]\nkind = text_regex\npattern = [ \\t]+$\nfix = safe\nfix.kind = jccs:strip_trailing_whitespace\n"))
    Assertion.eq(fixed.checks[0].fix_kind, "strip_trailing_whitespace", "qualified vanilla fix.kind not stored bare")
    _error(_rule(check=TODO_CHECK.format(kind="jccs:text_regx")), "Unknown primitive 'jccs:text_regx'")
    _error(_rule(check=TODO_CHECK.format(kind="python:docstring")), "Unknown primitive 'python:docstring'")
    _error(_rule(check="[check:trailing]\nkind = text_regex\npattern = x\nfix = unsafe\nfix.kind = jccs:strip_trailing\n"), "unknown fix.kind 'jccs:strip_trailing'")
    custom: RuleDefinition = _read(_rule(check=TODO_CHECK.format(kind="text_regex")), "project", None)
    Assertion.eq(custom.checks[0].kind, "text_regex", "bare kind of a custom rule resolved in the addon")
    qualified: RuleDefinition = _read(_rule(check=TODO_CHECK.format(kind="demo:text_regex")), "project", None)
    Assertion.eq(qualified.checks[0].kind, "demo:text_regex", "addon kind not stored qualified")
    addon: RuleDefinition = _read(_rule(check=TODO_CHECK.format(kind="text_regex")), "demo", "sample_set")
    Assertion.eq((addon.checks[0].kind, addon.origin, addon.from_addon, addon.builtin), ("demo:text_regex", "addon:demo", True, False), "bare kind of an addon rule not resolved in the addon")
    vanilla_in_addon: RuleDefinition = _read(_rule(check="[check:width]\nkind = line_metric\nmax = 80\n"), "demo", "sample_set")
    Assertion.eq(vanilla_in_addon.checks[0].kind, "line_metric", "bare kind of an addon rule not resolved in vanilla after the addon")


def JT_schema4_older_schemas() -> None:
    """
        Rules of schemas 2 and 3 load as before: C rules of the project, `c, h` files, no requirement.

        Returns
        ----------
        None
            Nothing.
    """
    for schema in ("2", "3"):
        rule: RuleDefinition = _load(_rule().replace("schema = 4", f"schema = {schema}"))
        Assertion.eq(
            (rule.language, rule.applies_to, rule.origin, rule.custom, rule.builtin, rule.from_addon, rule.requires, rule.checks[0].kind),
            ("c", frozenset({"c", "h"}), "custom", True, False, False, (), "text_regex"), f"schema {schema} changed",
        )
    make: RuleDefinition = _load(_rule("applies_to = make\n").replace("schema = 4", "schema = 3"))
    Assertion.eq((make.language, make.applies_to), ("make", frozenset({"make"})), "2.x Makefile custom rule is not a Make rule")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of rule schema 4 (plan 21, section 5.2): language, requires, [standard], qualified kinds.
JTT_JCCS_RULES_Schema4: JarTest = JarTest()
JTT_JCCS_RULES_Schema4.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_RULES_Schema4.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_RULES_Schema4))
