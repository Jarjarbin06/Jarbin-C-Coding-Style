from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api import ExitCode
from jccs_api.analysis import SourceFile
from jccs_api.frontend import LanguageFrontend, TextUnit
from jccs_api.testing import (
    CheckResult, FixResult, SelfTestCase, addon_contract_suite, check_fixers, check_frontend, check_manifest, check_primitives, check_rules,
    run_check, run_fix,
)
from sources.addons.loader import import_candidate
from sources.addons.testing import OFFICIAL_ADDONS_DIRECTORY, fixture_addons
from sources.errors.addons import AddonMissingError
from sources.languages.c.frontend import CFrontend
from tests.JT.API.fake_addon import FAKE_FILES, addon_package, environment, restored_imports
from tests.JT.helpers import expect_error, suite_exit_code


# C samples of the frontend contract: a function, a header with a guard and a typedef, and broken code.
C_SAMPLES: Mapping[str, str | bytes] = {
    "src/main.c": "#include \"tools.h\"\n\nstatic int add(my_t a, my_t b)\n{\n    return (a + b);\n}\n\nint main(void)\n{\n    return add(1, 2);\n}\n",
    "include/tools.h": "#ifndef TOOLS_H_\n#define TOOLS_H_\n\ntypedef int my_t;\n\n#endif /* TOOLS_H_ */\n",
    "src/broken.c": b"int f( {\n\xff\"unterminated\n",
}

# Rule of the sample addon used by the in-memory runs: lower-case keywords, with a safe fix.
SAMPLE_CASE: str = "sample:sample/style/keyword_case"

# Makefile samples of the frontend contract.
MAKE_SAMPLES: Mapping[str, str] = {"Makefile": "NAME = program\n\nall: $(NAME)\n\t$(CC) -o $(NAME) main.c\n", "rules.mk": "clean:\n\trm -f *.o\n"}

# The rule used by the in-memory runs: trailing spaces, with a safe fix.
TRAILING: str = "jccs:epitech/global_scope/trailing_spaces"

# A C file without trailing spaces, and the same with some.
CLEAN_C: str = "int main(void)\n{\n    return 0;\n}\n"
DIRTY_C: str = "int main(void)\n{\n    return 0;   \n}\n"


def _sample() -> Any:
    """
        Manifest of the official sample addon (`addons/jccs-sample`), imported from its sources.

        Returns
        ----------
        Any
            The `Addon`.
    """
    return import_candidate(fixture_addons("sample")[0])


@dataclass(frozen=True, slots=True)
class _Token:
    """
        Token of the frontends written for these tests.
        (dataclass)

        Attributes
        ----------
        kind : str
            Kind.
        text : str
            Text.
        index : int
            Position in the stream.
        offset : int
            Character offset.
        line : int
            1-based line.
        column : int
            1-based column.
        end_line : int
            1-based line of the end.
        end_column : int
            Column after the end.
    """

    kind: str
    text: str
    index: int
    offset: int
    line: int
    column: int
    end_line: int
    end_column: int


@dataclass(frozen=True, slots=True)
class _TokenUnit:
    """
        Unit holding tokens and no tree.
        (dataclass)

        Attributes
        ----------
        source : SourceFile
            The file.
        tokens : Sequence[Any]
            The tokens.
        tree : Any
            Always None.
    """

    source: SourceFile
    tokens: Sequence[Any]
    tree: Any = None


class RaisingFrontend(LanguageFrontend):
    """
        Frontend that raises on an empty file (the contract says `analyse` never raises).
        (LanguageFrontend)
    """

    name = "raising"

    def analyse(self, source: SourceFile, hints: Mapping[str, Any]) -> Any:
        """
            Raise on empty files.

            Parameters
            ----------
            source : SourceFile
                The file.
            hints : Mapping[str, Any]
                Unused.

            Returns
            ----------
            Any
                A text unit.
        """
        if not source.text:
            raise ValueError("empty file")
        return TextUnit(source)


class LossyFrontend(LanguageFrontend):
    """
        Frontend whose single token drops the last character and has a wrong column.
        (LanguageFrontend)
    """

    name = "lossy"

    def analyse(self, source: SourceFile, hints: Mapping[str, Any]) -> Any:
        """
            One token for the whole text but its last character.

            Parameters
            ----------
            source : SourceFile
                The file.
            hints : Mapping[str, Any]
                Unused.

            Returns
            ----------
            Any
                The unit.
        """
        text: str = source.text[:-1]
        return _TokenUnit(source, (_Token("word", text, 0, 0, 1, 2, 1, len(text) + 1),) if text else ())


class BadDeclarations(LanguageFrontend):
    """
        Frontend with an invalid name, an empty version and no TEXT layer.
        (LanguageFrontend)
    """

    name = "Bad Name"
    version = ""
    layers = frozenset()

    def analyse(self, source: SourceFile, hints: Mapping[str, Any]) -> Any:
        """
            A text unit.

            Parameters
            ----------
            source : SourceFile
                The file.
            hints : Mapping[str, Any]
                Unused.

            Returns
            ----------
            Any
                The unit.
        """
        return TextUnit(source)


# ---------------------------------------------------------------------------
# Vanilla JCCS
# ---------------------------------------------------------------------------

def JT_kit_vanilla_rules() -> None:
    """
        Every rule of every built-in ruleset loads and every example passes through `check_rules`; a pattern restricts
        the rules run.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(check_rules(), (), "vanilla rules")
    Assertion.eq(check_rules(rules=("jccs:make/*", "C-F4")), (), "selected rules")


def JT_kit_vanilla_primitives_and_fixers() -> None:
    """
        The vanilla primitives and fixers keep their contracts: types, bare unique kinds, determinism, every fixer used
        by a rule and idempotent on the examples.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(check_primitives(), (), "vanilla primitives")
    Assertion.eq(check_fixers(), (), "vanilla fixers")


def JT_kit_vanilla_frontends() -> None:
    """
        The C and Make frontends pass `check_frontend` by language name, frontend object or frontend class; an unknown
        name and missing samples are reported.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(check_frontend("c", C_SAMPLES), (), "C frontend")
    Assertion.eq(check_frontend("make", MAKE_SAMPLES), (), "Make frontend")
    Assertion.eq(check_frontend(CFrontend(), C_SAMPLES), (), "C frontend object")
    Assertion.eq(check_frontend(CFrontend, {"a.c": "int x;\n"}), (), "C frontend class")
    Assertion.eq(check_frontend("python", {"a.py": "x = 1\n"}), ("'python' is not a vanilla language; pass its Language or frontend",), "unknown language")
    Assertion.eq(check_frontend("c", {}), ("no sample file given",), "no sample")
    Assertion.eq(check_frontend(3, {"a.c": ""}), ("expected a LanguageFrontend, got int",), "not a frontend")  # type: ignore[arg-type]


def JT_kit_broken_frontends() -> None:
    """
        `check_frontend` reports a frontend that raises on broken input, tokens that are not lossless or misplaced, and
        invalid declarations.

        Returns
        ----------
        None
            Nothing.
    """
    raising: tuple[str, ...] = check_frontend(RaisingFrontend, {"a.raising": "text\n"})
    Assertion(any("broken input" in problem and "analyse raised ValueError: empty file" in problem for problem in raising), f"raising: {raising}")
    lossy: tuple[str, ...] = check_frontend(LossyFrontend, {"a.lossy": "text\n"})
    Assertion(any("tokens are not lossless" in problem for problem in lossy), f"lossy: {lossy}")
    misplaced: tuple[str, ...] = check_frontend(LossyFrontend, {"a.lossy": "text"})
    Assertion(any("is at (1, 1), not (1, 2)" in problem for problem in misplaced), f"misplaced: {misplaced}")
    declarations: tuple[str, ...] = check_frontend(BadDeclarations, {"a.bad": "x\n"})
    for expected in ("frontend name 'Bad Name'", "frontend version must be", "frontend layers must"):
        Assertion(any(problem.startswith(expected) for problem in declarations), f"{expected!r} not in {declarations}")


# ---------------------------------------------------------------------------
# In-memory runs
# ---------------------------------------------------------------------------

def JT_kit_run_check() -> None:
    """
        `run_check` checks files held in memory: a clean file passes with exit 0, trailing spaces give a finding and
        exit 84, a configuration is honoured, and nothing is left behind.

        Returns
        ----------
        None
            Nothing.
    """
    clean: CheckResult = run_check({"main.c": CLEAN_C}, only=(TRAILING,))
    Assertion.eq((clean.diagnostics, clean.outcome.exit_code), ((), ExitCode.OK), "clean file")
    dirty: CheckResult = run_check({"src/main.c": DIRTY_C.encode("utf-8")}, only=(TRAILING,))
    Assertion.eq(dirty.codes, (f"src/main.c:3:{TRAILING}",), "finding")
    Assertion.eq(dirty.outcome.exit_code, ExitCode.FINDINGS, "exit code")
    Assertion(not dirty.report.root.exists(), "temporary project left behind")
    tolerant: CheckResult = run_check({"main.c": DIRTY_C}, "[jccs]\nfail_on = fatal\n", only=(TRAILING,))
    Assertion.eq((len(tolerant.diagnostics), tolerant.outcome.exit_code), (1, ExitCode.OK), "fail_on from the configuration")


def JT_kit_run_check_refusals() -> None:
    """
        `run_check` refuses paths outside the project, an addon given twice, a language name that is not one, and an
        argument that repeats a key of the configuration.

        Returns
        ----------
        None
            Nothing.
    """
    with restored_imports():
        sample: Any = _sample()
        refusals: tuple[tuple[str, Any, tuple[Any, ...], dict[str, Any]], ...] = (
            ("must be relative to the project", run_check, ({"../escape.c": CLEAN_C},), {}),
            ("must be relative to the project", run_check, ({"/abs.c": CLEAN_C},), {}),
            ("must name one language or more", run_check, ({"main.c": CLEAN_C},), {"languages": ()}),
            ("must name one language or more", run_check, ({"main.c": CLEAN_C},), {"languages": ("C++",)}),
            ("[jccs] languages is set by the configuration and by an argument", run_check, ({"main.c": CLEAN_C}, "[jccs]\nlanguages = c\n"),
             {"languages": ("c",)}),
            ("[addons] enable is set by the configuration and by an argument", run_check, ({"a.smp": "let x = 1\n"}, "[addons]\nenable = sample\n"),
             {"addons": (sample,)}),
            ("are given twice", run_check, ({"a.smp": "let x = 1\n"},), {"addons": (sample, sample)}),
            ("must be relative to the project", run_fix, ({"../escape.c": CLEAN_C},), {"addons": (sample,)}),
        )
        for needle, function, arguments, options in refusals:
            error: ValueError | None = expect_error(ValueError, function, *arguments, message=f"accepted: {needle}", **options)
            Assertion(error is not None and needle in str(error), f"{needle!r} not in {error}")


def JT_kit_run_check_addons() -> None:
    """
        `run_check` loads the given addons (the sample addon): its rules check its files, `languages` restricts the
        checked languages, a configuration and the `[addon:*]` settings are honoured; an addon the configuration
        enables without being given is missing (exit 4), never read from the environment.

        Returns
        ----------
        None
            Nothing.
    """
    with restored_imports():
        sample: Any = _sample()
        files: dict[str, str] = {"hello.smp": "LET x = 1\nprint x\n", "main.c": DIRTY_C}
        both: CheckResult = run_check(files, addons=(sample,), only=(SAMPLE_CASE, TRAILING))
        Assertion.eq(both.codes, (f"hello.smp:1:{SAMPLE_CASE}", f"main.c:3:{TRAILING}"), "both languages")
        only_sample: CheckResult = run_check(files, addons=(sample,), languages=("sample",))
        Assertion.eq(only_sample.codes, ("hello.smp:1:sample:sample/naming/file_names", f"hello.smp:1:{SAMPLE_CASE}"), "languages=('sample',)")
        Assertion.eq(only_sample.report.addons.names, ("sample",), "addons of the report")
        only_c: CheckResult = run_check(files, addons=(sample,), languages="c", only=(TRAILING,))
        Assertion.eq(only_c.codes, (f"main.c:3:{TRAILING}",), "languages='c'")
        text: str = "".join(f"print {index}\n" for index in range(4))
        limited: CheckResult = run_check({"a.smp": text}, "[jccs]\nfail_on = fatal\n\n[rulesets]\nsample = strict\n\n[addon:sample]\nmax_statements = 2\n", addons=(sample,))
        Assertion.eq((limited.codes, limited.outcome.exit_code), (("a.smp:3:sample:strict/layout/statement_count",), ExitCode.OK), "setting and fail_on")
        with environment(JCCS_ADDON_PATH=str(OFFICIAL_ADDONS_DIRECTORY / "jccs-sample")):
            expect_error(AddonMissingError, run_check, {"a.smp": "x\n"}, "[jccs]\nversion = 3\n\n[addons]\nenable = sample\n", message="enabled addon read from the environment")


def JT_kit_run_fix() -> None:
    """
        `run_fix` applies the safe fixes in memory and returns the fixed texts, the applied fixes and what is left.

        Returns
        ----------
        None
            Nothing.
    """
    result: FixResult = run_fix({"main.c": DIRTY_C, "other.c": CLEAN_C}, only=(TRAILING,))
    Assertion.eq(dict(result.files), {"main.c": CLEAN_C, "other.c": CLEAN_C}, "fixed texts")
    Assertion.eq([(fix.path, fix.kind) for fix in result.applied], [("main.c", "strip_trailing_whitespace")], "applied fixes")
    Assertion(result.converged and not result.diagnostics, "fixpoint")


def JT_kit_run_fix_unsafe() -> None:
    """
        `run_fix(unsafe=True)` applies the unsafe fixes too (API revision 1); without it they are left out.

        Returns
        ----------
        None
            Nothing.
    """
    source: str = "/* a.c -- x.  */\n\n#include <stdio.h>\n\nint counter;\n"
    rule: tuple[str, ...] = ("jccs:gnu/global_scope/variable_comments",)
    Assertion.eq(run_fix({"a.c": source}, only=rule).files["a.c"], source, "unsafe fix applied by default")
    result: FixResult = run_fix({"a.c": source}, only=rule, unsafe=True)
    Assertion.eq(result.files["a.c"], source.replace("int counter;", "/* Describe what counter holds.  */\nint counter;"), "unsafe fix not applied")
    Assertion.eq([fix.applicability.value for fix in result.applied], ["unsafe"], "applicability")


def JT_kit_run_fix_addons() -> None:
    """
        `run_fix` applies the safe fixes of an addon (the sample keyword fixer) to the files of its language, verified
        by its frontend.

        Returns
        ----------
        None
            Nothing.
    """
    with restored_imports():
        result: FixResult = run_fix({"hello.smp": "LET x = 1\nPrint x\n", "main.c": DIRTY_C}, addons=(_sample(),), only=(SAMPLE_CASE, TRAILING))
    Assertion.eq(dict(result.files), {"hello.smp": "let x = 1\nprint x\n", "main.c": CLEAN_C}, "fixed texts")
    Assertion.eq(sorted((fix.path, fix.kind) for fix in result.applied),
                 [("hello.smp", "lowercase_keyword"), ("hello.smp", "lowercase_keyword"), ("main.c", "strip_trailing_whitespace")], "applied")
    Assertion(result.converged and not result.diagnostics, "fixpoint")


# ---------------------------------------------------------------------------
# Addons
# ---------------------------------------------------------------------------

def JT_kit_sample_addon() -> None:
    """
        The official sample addon passes the whole kit: manifest, rules of its own language and their examples,
        primitives, fixers (used by a rule and idempotent) and frontend.

        Returns
        ----------
        None
            Nothing.
    """
    with restored_imports():
        sample: Any = _sample()
        Assertion.eq(check_manifest(sample), (), "manifest")
        Assertion.eq(check_rules(sample), (), "rules")
        Assertion.eq(check_primitives(sample), (), "primitives")
        Assertion.eq(check_fixers(sample), (), "fixers")
        Assertion.eq(check_frontend(sample.languages[0], {"a.smp": "LET x = 1\n# c\nprint \"s\"\n", "b.smp": b"\"open\n\xff"}), (), "frontend")


def JT_kit_fake_addon() -> None:
    """
        The kit runs on an Addon object: its rules and examples, primitives, fixers (the unused fixer is reported) and
        frontend through its manifest Language.

        Returns
        ----------
        None
            Nothing.
    """
    with addon_package() as module:
        addon: Any = module.ADDON
        Assertion.eq(check_rules(addon), (), "rules")
        Assertion.eq(check_primitives(addon), (), "primitives")
        Assertion.eq(check_fixers(addon), ("fixer 'fake_fix' is used by no rule of the package",), "fixers")
        Assertion.eq(check_frontend(addon.languages[0], {"a.fake": "hello\n", "Fakefile": "x", "tool": "#!/usr/bin/env fake\n"}), (), "frontend")


def JT_kit_addon_refusals() -> None:
    """
        The kit reports broken primitives and fixers of an addon, failing examples, and rule files that do not load.

        Returns
        ----------
        None
            Nothing.
    """
    primitives: str = (
        "from jccs_api.primitives import ArgumentSpec, ArgumentType, Primitive\n\n"
        "class Bad(Primitive):\n    kind = \"fake:bad\"\n    layer = 3\n    languages = (\"cobol\",)\n"
        "    parameters = (ArgumentSpec(\"x\", ArgumentType.INT), ArgumentSpec(\"x\", ArgumentType.INT))\n"
        "    default_message = \"\"\n\n    def run(self, run):\n        return iter(())\n\n"
        "class Twin(Primitive):\n    kind = \"twin\"\n    layer = 1\n\n    def run(self, run):\n        return iter(())\n\n"
        "PRIMITIVES = (Bad(), Twin(), Twin(), object())\n"
    )
    fixers: str = (
        "from jccs_api.fixers import Fixer\n\n"
        "class Quiet(Fixer):\n    kind = \"quiet\"\n\n    def propose(self, context):\n        return ()\n\n"
        "FIXERS = (Quiet(), Quiet())\n"
    )
    rule: str = FAKE_FILES["jt_api_fake/rulesets/fakeset/lines/long_lines.ini"]
    with addon_package(overrides={"jt_api_fake/primitives.py": primitives, "jt_api_fake/fixers.py": fixers}) as module:
        found: tuple[str, ...] = check_primitives(module.ADDON)
        for expected in ("primitive 'fake:bad': kind must be a bare snake_case name", "primitive 'fake:bad': layer must be a Layer",
                         "primitive 'fake:bad': unknown language 'cobol'", "primitive 'fake:bad': parameter 'x' is declared twice",
                         "primitive 'fake:bad': default_message must be", "primitive 'twin' is declared twice", "object is not a Primitive instance"):
            Assertion(any(problem.startswith(expected) for problem in found), f"{expected!r} not in {found}")
        unloadable: tuple[str, ...] = check_fixers(module.ADDON)
        Assertion(any(problem.startswith("rules cannot be loaded:") and "primitives holds Bad" in problem for problem in unloadable),
                  f"rules read with broken primitives: {unloadable}")
        Assertion("fixer 'quiet' is declared twice" in unloadable, f"duplicate fixer: {unloadable}")
    with addon_package(overrides={"jt_api_fake/fixers.py": fixers.replace("(Quiet(), Quiet())", "(Quiet(),)")}) as module:
        broken: tuple[str, ...] = check_fixers(module.ADDON)
        for expected in ("fixer 'quiet': description must be a non-empty string", "fixer 'quiet' is used by no rule"):
            Assertion(any(problem.startswith(expected) for problem in broken), f"{expected!r} not in {broken}")
    with addon_package(overrides={"jt_api_fake/rulesets/fakeset/lines/long_lines.ini": rule.replace("Makefile:2:18:width", "Makefile:2:19:width")}) as module:
        failing: tuple[str, ...] = check_rules(module.ADDON)
        Assertion(any("missing Makefile:2:19:width" in problem for problem in failing) and any("unexpected Makefile:2:18:width" in problem for problem in failing),
                  f"failing example: {failing}")
    with addon_package(overrides={"jt_api_fake/rulesets/fakeset/lines/long_lines.ini": rule.replace("code = FK-L1", "code = XX-L1")}) as module:
        prefix: tuple[str, ...] = check_rules(module.ADDON)
        Assertion(len(prefix) == 1 and prefix[0].startswith("rules cannot be loaded:") and "FK-" in prefix[0], f"prefix: {prefix}")


def JT_kit_selftest_cases() -> None:
    """
        `SelfTestCase` needs an id without spaces or `/`, a one-line description and a callable.

        Returns
        ----------
        None
            Nothing.
    """
    case: SelfTestCase = SelfTestCase("parse-ok.1", "The parser accepts a valid file.", lambda: None)
    Assertion.eq((case.id, case.run()), ("parse-ok.1", None), "valid case")
    for arguments in (("has space", "x", lambda: None), ("a/b", "x", lambda: None), ("", "x", lambda: None), ("id", "", lambda: None),
                      ("id", "two\nlines", lambda: None), ("id", "x", None)):
        expect_error(ValueError, SelfTestCase, *arguments, message=f"accepted {arguments[:2]}")


def JT_kit_contract_suite() -> None:
    """
        `addon_contract_suite` builds a JarTest group with one test per check: manifest (addons only), rules,
        primitives, fixers and one frontend test per language with samples.

        Returns
        ----------
        None
            Nothing.
    """
    vanilla: JarTest = addon_contract_suite(None, {"c": C_SAMPLES, "make": MAKE_SAMPLES})
    Assertion(isinstance(vanilla, JarTest), "not a JarTest")
    Assertion.eq(sorted(vanilla.get_tests()), ["JT_fixers", "JT_frontend_c", "JT_frontend_make", "JT_primitives", "JT_rules"], "vanilla tests")
    with addon_package() as module:
        suite: JarTest = addon_contract_suite(module.ADDON, {"fake": {"a.fake": "x\n"}})
        Assertion.eq(sorted(suite.get_tests()), ["JT_fixers", "JT_frontend_fake", "JT_manifest", "JT_primitives", "JT_rules"], "addon tests")


def JT_kit_suppressed() -> None:
    """
        `CheckResult.suppressed` and `suppressed_codes` give the diagnostics an inline directive suppresses, apart
        from `diagnostics` (plan 25, API revision 2).

        Returns
        ----------
        None
            Nothing.
    """
    from jccs_api.testing import run_check
    header: str = "/*\n** EPITECH PROJECT, 2026\n** demo\n** File description:\n** demo\n*/\n\n"
    result = run_check({"a.c": header + "// jccs: ignore-next[C-F2] -- spec\nstatic int lookupValue(int i)\n{\n    return i;\n}\n"})
    Assertion.eq(set(result.suppressed_codes), {"a.c:9:jccs:epitech/functions/naming_functions@jccs"}, "suppressed codes")
    Assertion("C-F2" not in [item.code for item in result.diagnostics], "a suppressed diagnostic is in diagnostics")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of jccs_api.testing (plan 19, section 8) on vanilla C and Make and on a fake addon.
JTT_JCCS_API_Testing: JarTest = JarTest()
JTT_JCCS_API_Testing.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_API_Testing.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_API_Testing))
