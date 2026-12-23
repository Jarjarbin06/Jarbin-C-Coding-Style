import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.constants import BUILTIN_RULESETS_DIRECTORY, RULESET_FILE_NAME
from sources.errors.base import JccsError, error_message
from sources.errors.config import RuleDefinitionError
from sources.rules.catalog import RuleCatalog
from sources.rules.definition import RuleDefinition
from sources.rules.loader import load_rule_file
from sources.rules.rulesets import Ruleset, RulesetRegistry, StandardInfo, load_ruleset, parse_ruleset_values
from tests.JT.helpers import expect_error, suite_exit_code


# Built-in catalog shared by the tests (loading is deterministic and read-only).
BUILTIN: RuleCatalog = RuleCatalog.load()

# A valid `ruleset.ini` of a set named `demo`.
DEMO_RULESET: str = (
    "[ruleset]\nname = demo\nlanguage = c\ntitle = Demo style\nsummary = A demo.\ncode_prefix = DEMO-\ndefault = false\n"
    "silent = header_files, advanced\n\n[standard]\nname = Demo guide\nversion = 1\nurl = https://example.org/demo\n"
)

# A rule file (schema 4) of a set, with a `{code}` placeholder.
SET_RULE: str = "[rule]\nschema = 4\nid = demo/sample\ncode = {code}\nseverity = minor\n[check:x]\nkind = text_regex\npattern = TODO\n"


def _ruleset(name: str, language: str, prefix: str, default: bool = False, package: str = "jccs") -> Ruleset:
    """
        A ruleset built in memory (no file).

        Parameters
        ----------
        name : str
            Set name.
        language : str
            Its language.
        prefix : str
            Its code prefix.
        default : bool
            Whether it is the default set of its language.
        package : str
            Package providing it.

        Returns
        ----------
        Ruleset
            The set.
    """
    return Ruleset(package, name, language, name.title(), "", StandardInfo(), prefix, default, (), Path(name))


def _set_rule(root: Path, ruleset: str, code: str, language: str = "c") -> RuleDefinition:
    """
        Write a rule file in a set folder and load it as a rule of that set.

        Parameters
        ----------
        root : Path
            Folder of the sets.
        ruleset : str
            Set name.
        code : str
            Code of the rule.
        language : str
            Language of the rule.

        Returns
        ----------
        RuleDefinition
            The rule, `jccs:<ruleset>/demo/sample`.
    """
    folder: Path = root / ruleset / "demo"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "sample.ini").write_text(SET_RULE.format(code=code), encoding="utf-8")
    return load_rule_file(folder / "sample.ini", root / ruleset, builtin=True, package="jccs", ruleset=ruleset, language=language)


def _refusal(directory: Path, text: str | None) -> str:
    """
        Message of the error `load_ruleset` raises on a ruleset folder.

        Parameters
        ----------
        directory : Path
            The ruleset folder (created).
        text : str | None
            Content of its `ruleset.ini` (None: no file).

        Returns
        ----------
        str
            The message, or "" when the file loads.
    """
    directory.mkdir(parents=True, exist_ok=True)
    if text is not None:
        (directory / RULESET_FILE_NAME).write_text(text, encoding="utf-8")
    try:
        load_ruleset(directory, "jccs")
    except JccsError as error:
        return error_message(error)
    return ""


def JT_builtin_set_files() -> None:
    """
        The built-in sets are `epitech`, `gnu` and `linux` for C (plan 22, SET-02) and `make` for Makefiles (plan 20,
        LANG-13), each a folder of `sources/rules/sets/` with a `ruleset.ini` giving its language, title, prefix and
        guide.

        Returns
        ----------
        None
            Nothing.
    """
    registry: RulesetRegistry = BUILTIN.rulesets
    Assertion.eq(list(registry.rulesets), ["jccs:epitech", "jccs:gnu", "jccs:linux", "jccs:make"], "built-in sets")
    Assertion.eq({ruleset.name: ruleset.code_prefix for ruleset in registry.rulesets.values()}, {"epitech": "C-", "gnu": "CGNU-", "linux": "CLINUX-", "make": "C-"}, "prefixes")
    Assertion.eq(registry.languages, ("c", "make"), "languages")
    languages: dict[str, str] = {"epitech": "c", "gnu": "c", "linux": "c", "make": "make"}
    for ruleset in registry.rulesets.values():
        Assertion.eq(ruleset.directory, BUILTIN_RULESETS_DIRECTORY / ruleset.name, f"{ruleset.name} folder")
        Assertion((ruleset.directory / RULESET_FILE_NAME).is_file(), f"{ruleset.name} has no {RULESET_FILE_NAME}")
        Assertion(ruleset.title and ruleset.summary and ruleset.standard.name, f"{ruleset.name} title, summary or guide missing")
        Assertion.eq((ruleset.package, ruleset.language, ruleset.qualified), ("jccs", languages[ruleset.name], f"jccs:{ruleset.name}"), f"{ruleset.name} identity")
    Assertion.eq({ruleset.name: ruleset.follows for ruleset in registry.rulesets.values()}, {"epitech": None, "gnu": None, "linux": None, "make": ("c", "epitech")}, "follows")
    for rule in BUILTIN.rules.values():
        Assertion(rule.id == f"jccs:{rule.ruleset}/{rule.category}/{rule.name}" and rule.local_id == f"{rule.category}/{rule.name}", f"{rule.id}: identity")
        Assertion.eq(rule.qualified_set, f"jccs:{rule.ruleset}", f"{rule.id}: set")
    with tempfile.TemporaryDirectory() as directory:
        demo: Path = Path(directory) / "demo"
        Assertion.eq(_refusal(demo, DEMO_RULESET), "", "valid ruleset.ini refused")
        ruleset: Ruleset = load_ruleset(demo, "team")
        Assertion.eq((ruleset.qualified, ruleset.title, ruleset.silent, ruleset.default), ("team:demo", "Demo style", ("header_files", "advanced"), False), "loaded fields")
        Assertion.eq((ruleset.standard.name, ruleset.standard.version, ruleset.standard.url), ("Demo guide", "1", "https://example.org/demo"), "guide")


def JT_prefixes_enforced() -> None:
    """
        Every code of a set starts with the prefix of the set (SET-07): the built-in rules do, and a catalog with a
        rule of `linux` coded `C-X1` is refused; two sets of a language cannot share a prefix.

        Returns
        ----------
        None
            Nothing.
    """
    for rule in BUILTIN.rules.values():
        prefix: str = BUILTIN.rulesets.rulesets[rule.qualified_set or ""].code_prefix
        Assertion(rule.code == rule.id or rule.code.startswith(prefix), f"{rule.id}: code {rule.code} without {prefix}")
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        Assertion("project:demo/sample" not in RuleCatalog([_set_rule(root, "linux", "CLINUX-X1")]).rules, "rule of a set loaded as a custom rule")
        error = expect_error(RuleDefinitionError, RuleCatalog, [_set_rule(root, "linux", "C-X1")])
        if error is not None:
            Assertion("does not start with 'CLINUX-', the prefix of 'jccs:linux'" in error_message(error), f"prefix message: {error_message(error)!r}")
    error = expect_error(RuleDefinitionError, RulesetRegistry, [_ruleset("one", "c", "X-"), _ruleset("two", "c", "X-")])
    if error is not None:
        Assertion("share the code prefix 'X-'" in error_message(error), f"shared prefix: {error_message(error)!r}")
    Assertion.eq(len(RulesetRegistry([_ruleset("one", "c", "X-"), _ruleset("two", "python", "X-")]).rulesets), 2, "same prefix in two languages")


def JT_codes_unique_per_language() -> None:
    """
        Codes are unique per language, across every set and the custom rules (plan 22, section 4.2).

        Returns
        ----------
        None
            Nothing.
    """
    codes: list[tuple[str, str]] = [(rule.language, rule.code) for rule in BUILTIN.rules.values() if rule.code != rule.id]
    Assertion.eq(len(codes), len(set(codes)), "duplicated built-in code")
    registry: RulesetRegistry = RulesetRegistry([_ruleset("one", "c", "X-"), _ruleset("two", "c", "Y-")])
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        first: RuleDefinition = _set_rule(root, "one", "X-1")
        (root / "custom" / "team").mkdir(parents=True)
        (root / "custom" / "team" / "copy.ini").write_text(SET_RULE.format(code="X-1").replace("demo/sample", "team/copy"), encoding="utf-8")
        custom: RuleDefinition = load_rule_file(root / "custom" / "team" / "copy.ini", root / "custom", builtin=False)
        error = expect_error(RuleDefinitionError, RuleCatalog, [first, custom], registry, custom_prefix="")
        if error is not None:
            Assertion("Code 'X-1'" in error_message(error) and "is already used by" in error_message(error), f"duplicated code: {error_message(error)!r}")
        nested: RulesetRegistry = RulesetRegistry([_ruleset("one", "c", "X-"), _ruleset("two", "c", "X-A")])
        shared: RuleDefinition = _set_rule(root, "one", "X-A1")
        second: RuleDefinition = _set_rule(root, "two", "X-A1")
        Assertion(shared.code == second.code == "X-A1" and shared.id != second.id, "fixture")
        error = expect_error(RuleDefinitionError, RuleCatalog, [shared, second], nested, custom_prefix="", message="code shared by two sets accepted")
        if error is not None:
            Assertion("Code 'X-A1'" in error_message(error) and "is already used by 'jccs:one/demo/sample'" in error_message(error), f"code of two sets: {error_message(error)!r}")


def JT_default_set() -> None:
    """
        `epitech` is the default set of C (SET-02) and `make` of Make, which follows `c=epitech`; a language has at
        most one default; a language with one set defaults to it; a language with several sets and no default has
        none.

        Returns
        ----------
        None
            Nothing.
    """
    default: Ruleset | None = BUILTIN.rulesets.default("c")
    Assertion(default is not None and default.qualified == "jccs:epitech", f"default of c: {default}")
    make: Ruleset | None = BUILTIN.rulesets.default("make")
    Assertion(make is not None and make.qualified == "jccs:make", f"default of make: {make}")
    Assertion.eq([ruleset.name for ruleset in BUILTIN.rulesets.rulesets.values() if ruleset.default], ["epitech", "make"], "one default per language")
    Assertion.eq(dict(BUILTIN.selection().sets), {"c": "jccs:epitech", "make": "jccs:make"}, "default selection")
    Assertion.eq(dict(BUILTIN.selection().non_default), {}, "default selection is not reported")
    Assertion.eq({rule.ruleset for rule in BUILTIN.in_scope()}, {"epitech", "make"}, "default scope")
    error = expect_error(RuleDefinitionError, RulesetRegistry, [_ruleset("one", "c", "X-", True), _ruleset("two", "c", "Y-", True)])
    if error is not None:
        Assertion("has two default rulesets" in error_message(error), f"two defaults: {error_message(error)!r}")
    single: RulesetRegistry = RulesetRegistry([_ruleset("only", "python", "P-")])
    Assertion(single.default("python") is not None and single.default("python").name == "only", "single set is the default")  # type: ignore[union-attr]
    Assertion(RulesetRegistry([_ruleset("one", "c", "X-"), _ruleset("two", "c", "Y-")]).default("c") is None, "no default among several sets")
    Assertion(BUILTIN.rulesets.default("perl") is None, "language without sets")


def JT_one_set_per_language() -> None:
    """
        A selection holds exactly one set per language (SET-03): a later value for a language replaces the earlier
        one, a non-default set is reported, and the text form is `c=linux`.

        Returns
        ----------
        None
            Nothing.
    """
    chosen, problems = parse_ruleset_values(BUILTIN.rulesets, ["linux", "c=gnu"])
    Assertion.eq((chosen, problems), ({"c": "jccs:gnu"}, []), "last value wins")
    for value in ("linux", "c=linux", "c=jccs:linux", "jccs:linux", " c = linux "):
        Assertion.eq(parse_ruleset_values(BUILTIN.rulesets, [value]), ({"c": "jccs:linux"}, []), f"form {value!r}")
    selection = BUILTIN.selection({"c": "jccs:linux"})
    Assertion.eq((dict(selection.sets), dict(selection.non_default), selection.text()), ({"c": "jccs:linux"}, {"c": "jccs:linux"}, "c=linux"), "selection")
    Assertion.eq((selection.qualified, selection.names()), (frozenset({"jccs:linux"}), frozenset({"linux"})), "selection names")
    Assertion.eq({rule.ruleset for rule in BUILTIN.in_scope(selection)}, {"linux"}, "linux scope (make follows c=epitech)")
    chosen, problems = parse_ruleset_values(BUILTIN.rulesets, ["linux", "make=make"])
    Assertion.eq((chosen, problems), ({"c": "jccs:linux", "make": "jccs:make"}, []), "one set per language, two languages")
    both = BUILTIN.selection(chosen)
    Assertion.eq((dict(both.sets), dict(both.non_default)), ({"c": "jccs:linux", "make": "jccs:make"}, {"c": "jccs:linux"}), "chosen make set kept")
    Assertion.eq({rule.ruleset for rule in BUILTIN.in_scope(both)}, {"linux", "make"}, "linux and make scope")
    two: RulesetRegistry = RulesetRegistry([_ruleset("std", "c", "X-", True), _ruleset("std2", "c", "Y-")])
    Assertion.eq(dict(two.selection({"c": "jccs:std2"}).sets), {"c": "jccs:std2"}, "one entry per language")


def JT_ruleset_values_errors() -> None:
    """
        `--ruleset` and `[rulesets]` values that name nothing are reported with the known sets: an unknown set, an
        unknown language, a set of another language, and a bare name several languages have.

        Returns
        ----------
        None
            Nothing.
    """
    cases: list[tuple[str, tuple[str, str]]] = [
        ("nope", ("Unknown ruleset 'nope'.", "Known rulesets: epitech, gnu, linux, make.")),
        ("c=nope", ("Unknown ruleset 'c=nope'.", "Known rulesets of c: epitech, gnu, linux.")),
        ("perl=linux", ("Unknown language 'perl' in ruleset 'perl=linux'.", "Expected one of: c, make. An addon language needs its addon in [addons] enable.")),
        ("other:linux", ("Unknown ruleset 'other:linux'.", "Known rulesets: epitech, gnu, linux, make.")),
        ("make=epitech", ("Unknown ruleset 'make=epitech'.", "Known rulesets of make: make.")),
        ("c=make", ("Unknown ruleset 'c=make'.", "Known rulesets of c: epitech, gnu, linux.")),
    ]
    for value, expected in cases:
        Assertion.eq(parse_ruleset_values(BUILTIN.rulesets, [value]), ({}, [expected]), f"value {value!r}")
    shared: RulesetRegistry = RulesetRegistry([_ruleset("std", "c", "X-"), _ruleset("std", "python", "Y-", package="python")])
    Assertion.eq(parse_ruleset_values(shared, ["std"])[1], [("Ruleset 'std': which language? c (jccs:std), python (python:std).", "Write <language>=std.")], "ambiguous bare name")


def JT_ruleset_file_errors() -> None:
    """
        A broken `ruleset.ini` is refused with its file: missing file, unknown section, no `[ruleset]`, unknown key,
        name and folder that differ, unknown language, no prefix, invalid `default`, invalid `follows` (no
        `<language>=<set>`, unknown language), unknown `[standard]` key; two sets with one qualified name are refused.

        Returns
        ----------
        None
            Nothing.
    """
    cases: dict[str, tuple[str | None, str]] = {
        "missing": (None, "Cannot read the ruleset file"),
        "section": ("[ruleset]\nname = section\n[colors]\nx = 1\n", "Unknown section [colors]."),
        "nometa": ("[standard]\nname = x\n", "Missing [ruleset] section."),
        "key": (DEMO_RULESET.replace("name = demo", "name = key").replace("summary", "author = me\nsummary"), "Unknown key 'author' in [ruleset]."),
        "renamed": (DEMO_RULESET, "Ruleset name 'demo' does not match its folder 'renamed'."),
        "language": (DEMO_RULESET.replace("name = demo", "name = language").replace("language = c", "language = perl"), "Unknown language 'perl'."),
        "prefix": (DEMO_RULESET.replace("name = demo", "name = prefix").replace("code_prefix = DEMO-", "code_prefix ="), "The ruleset has no code_prefix."),
        "flag": (DEMO_RULESET.replace("name = demo", "name = flag").replace("default = false", "default = maybe"), "Invalid default 'maybe'."),
        "follows": (DEMO_RULESET.replace("name = demo", "name = follows").replace("silent", "follows = epitech\nsilent"), "Invalid follows 'epitech'."),
        "followed": (DEMO_RULESET.replace("name = demo", "name = followed").replace("silent", "follows = perl=x\nsilent"), "Invalid follows 'perl=x'."),
        "guide": (DEMO_RULESET.replace("name = demo", "name = guide").replace("version = 1", "edition = 1"), "Unknown key 'edition' in [standard]."),
    }
    with tempfile.TemporaryDirectory() as directory:
        for name, (text, expected) in cases.items():
            message: str = _refusal(Path(directory) / name, text)
            Assertion(expected in message and str(Path(directory) / name / RULESET_FILE_NAME) in message, f"{name}: {message!r}")
    error = expect_error(RuleDefinitionError, RulesetRegistry, [_ruleset("one", "c", "X-"), _ruleset("one", "c", "Y-")])
    if error is not None:
        Assertion("Ruleset 'jccs:one' is defined twice." in error_message(error), f"twice: {error_message(error)!r}")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/rules/rulesets.py and of the built-in ruleset files (plan 22).
JTT_JCCS_RULES_Rulesets: JarTest = JarTest()
JTT_JCCS_RULES_Rulesets.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_RULES_Rulesets.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_RULES_Rulesets))
