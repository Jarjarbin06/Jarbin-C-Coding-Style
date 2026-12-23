import gc
import os
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from types import MappingProxyType, SimpleNamespace
from typing import Any

from jarbin_toolkit_jartest import Assertion, Benchmark, JarTest

from jccs_api.analysis import SourceFile, build_source_file
from jccs_api.fixers import FixContext
from jccs_api.testing import run_check, run_fix
from jccs_typescript.addon import ADDON
from jccs_typescript.fixers.proofs import apply_edits
from jccs_typescript.frontend import TypeScriptFrontend
from jccs_typescript.lexer import TsToken
from jccs_typescript.nodes import TsNode
from jccs_typescript.unit import TypeScriptUnit, kind_of


# Exit code when every test passed (same value as JarTest.run).
EXIT_SUCCESS: int = 0

# Exit code when at least one assertion failed (same value as JarTest.run).
EXIT_FAILURE: int = 1

# Exit code when at least one test raised an unexpected error (same value as JarTest.run).
EXIT_CRITICAL: int = 84


def suite_exit_code(jartest: JarTest) -> int:
    """
        Exit code of a test group and of all its sub-groups (JarTest.run only looks at the tests of the group it is
        called on, so failures inside fetched sub-groups would otherwise exit with 0).

        Parameters
        ----------
        jartest : JarTest
            Test group, already run.

        Returns
        ----------
        int
            EXIT_CRITICAL if a test raised, else EXIT_FAILURE if an assertion failed, else EXIT_SUCCESS.
    """
    worst: int = EXIT_SUCCESS
    benchmark: Benchmark
    for benchmark in jartest.get_tests().values():
        if benchmark.skipped:
            continue
        if benchmark.error is not None:
            return EXIT_CRITICAL
        if any(not result.passed for result in benchmark.assertion or []):
            worst = EXIT_FAILURE
    for child in jartest.jartests.values():
        code: int = suite_exit_code(child)
        if code == EXIT_CRITICAL:
            return EXIT_CRITICAL
        worst = max(worst, code)
    return worst


# Folder of the committed corpus of valid TypeScript files (plan 27, section 13.2).
VALID_CORPUS: Path = Path(__file__).resolve().parent / "CORPUS" / "valid"

# Qualified kind of a file, by the end of its name (the most specific first).
KINDS_BY_SUFFIX: tuple[tuple[str, str], ...] = (
    (".d.ts", "typescript:declaration"), (".d.mts", "typescript:declaration"), (".d.cts", "typescript:declaration"),
    (".tsx", "typescript:tsx"), (".ts", "typescript:source"), (".mts", "typescript:source"), (".cts", "typescript:source"),
)


def source(text: str | bytes, path: str = "sample.ts") -> SourceFile:
    """
        Source file of a text, with the kind the TypeScript addon gives its name.

        Parameters
        ----------
        text : str | bytes
            Content.
        path : str
            Relative path (`*.d.ts` is `typescript:declaration`, `*.tsx` is `typescript:tsx`, others
            `typescript:source`).

        Returns
        ----------
        SourceFile
            The file.
    """
    raw: bytes = text.encode("utf-8") if isinstance(text, str) else text
    kind: str = next((qualified for suffix, qualified in KINDS_BY_SUFFIX if path.endswith(suffix)), "typescript:source")
    return build_source_file(path, raw, kind=kind, language="typescript")


def analyse(text: str | bytes, path: str = "sample.ts") -> TypeScriptUnit:
    """
        Analyse one text with the frontend.

        Parameters
        ----------
        text : str | bytes
            Content.
        path : str
            Relative path (its name gives the kind).

        Returns
        ----------
        TypeScriptUnit
            The unit.
    """
    file: SourceFile = source(text, path)
    frontend: TypeScriptFrontend = TypeScriptFrontend()
    return frontend.analyse(file, frontend.hints((file,), {}))


def corpus() -> dict[str, bytes]:
    """
        The committed corpus of valid TypeScript files.

        Returns
        ----------
        dict[str, bytes]
            Content by file name.
    """
    return {path.name: path.read_bytes() for path in sorted(VALID_CORPUS.iterdir()) if path.is_file()}


def kinds(unit: TypeScriptUnit, *wanted: str) -> list[TsNode]:
    """
        Nodes of some kinds of a unit, in source order.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        *wanted : str
            Kinds kept.

        Returns
        ----------
        list[TsNode]
            The nodes.
    """
    return [node for node in unit.tree.walk() if node.kind in wanted]


def statements(text: str, path: str = "sample.ts") -> list[TsNode]:
    """
        Top-level nodes of a text that are not comments, asserting that it parses without error node.

        Parameters
        ----------
        text : str
            The text.
        path : str
            Relative path.

        Returns
        ----------
        list[TsNode]
            The nodes.
    """
    unit: TypeScriptUnit = analyse(text, path)
    Assertion.eq([node.fields.get("reason") for node in unit.errors], [], f"{text!r}: no error node")
    return [node for node in unit.tree.children if node.kind not in ("comment", "jsdoc", "directive", "triple_slash_directive")]


def only(text: str, kind: str, path: str = "sample.ts") -> TsNode:
    """
        The single node of a kind in a text that parses without error node.

        Parameters
        ----------
        text : str
            The text.
        kind : str
            The node kind.
        path : str
            Relative path.

        Returns
        ----------
        TsNode
            The node.
    """
    unit: TypeScriptUnit = analyse(text, path)
    Assertion.eq([node.fields.get("reason") for node in unit.errors], [], f"{text!r}: no error node")
    found: list[TsNode] = kinds(unit, kind)
    Assertion.eq(len(found), 1, f"{text!r}: one {kind}")
    return found[0]


def significant(text: str, path: str = "sample.ts") -> list[tuple[str, str]]:
    """
        (kind, text) of the significant tokens of the parse of a text.

        Parameters
        ----------
        text : str
            The text.
        path : str
            Relative path.

        Returns
        ----------
        list[tuple[str, str]]
            The pairs.
    """
    return [(token.kind, token.text) for token in analyse(text, path).tokens if token.is_significant]


def assert_lossless(unit: TypeScriptUnit, label: str) -> None:
    """
        Assert the token contract on a unit: the tokens give the text back, indexes and positions are exact.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        label : str
            Prefix of the messages.

        Returns
        ----------
        None
            Nothing.
    """
    tokens: tuple[TsToken, ...] = unit.tokens
    Assertion.eq("".join(token.text for token in tokens), unit.source.text, f"{label}: lossless")
    wrong: list[int] = [position for position, token in enumerate(tokens)
                        if token.index != position or unit.source.position(token.offset) != (token.line, token.column)]
    Assertion.eq(wrong[:3], [], f"{label}: indexes and positions")


def kind_label(path: str) -> str:
    """
        Kind the frontend gives a file of a path (`source`, `declaration`, `tsx`).

        Parameters
        ----------
        path : str
            Relative path.

        Returns
        ----------
        str
            The kind.
    """
    return kind_of(source("", path))


# Lines of code of the typical project of plan 27 section 13.3 (about 50 files, about 10k LOC, cold).
TYPICAL_LINES: int = 10000

# Runs of a timed test at most: a run over its budget is measured again, so that one slow run of a loaded machine
# does not fail it while a real slowdown, slow on every run, still does.
TIMED_RUNS: int = 3


def best_time(call: Callable[[], Any], budget: float, runs: int = TIMED_RUNS) -> tuple[float, Any]:
    """
        Shortest wall time of a call over up to `runs` runs, stopping at the first run under the budget.

        Parameters
        ----------
        call : Callable[[], Any]
            The work to time (each run must start cold: build every object inside the call).
        budget : float
            Budget in seconds.
        runs : int
            Runs at most.

        Returns
        ----------
        tuple[float, Any]
            The shortest time, in seconds, and the result of the last run.
    """
    best: float = float("inf")
    result: Any = None
    for _ in range(runs):
        gc.collect()
        start: float = time.perf_counter()
        result = call()
        best = min(best, time.perf_counter() - start)
        if best < budget:
            break
    return best, result


# Folder of the presets of the addon.
PRESETS: Path = Path(__file__).resolve().parents[2] / "jccs_typescript" / "presets"

# Budget of a whole cold `jccs check` of the typical project with a preset, rules included, in seconds (plan 27,
# section 13.3).
TYPICAL_RUN_BUDGET: float = 3.0

# Files of the typical project of plan 27 section 13.3 (about 50 files for about 10k LOC).
TYPICAL_FILES: int = 50


def preset_config(name: str) -> str:
    """
        Configuration sections of a preset of the addon (every section but `[preset]`), as `jccs.ini` text.

        Parameters
        ----------
        name : str
            Preset name without the addon (`google`, `core`).

        Returns
        ----------
        str
            The configuration.
    """
    text: str = (PRESETS / f"{name}.ini").read_text(encoding="utf-8")
    return text[text.index("\n[", text.index("[preset]") + 1) + 1:]


def rename_public(config: str) -> str:
    """
        A configuration with `rename_public = true` in its `[jccs]` section (added when it has none): the unsafe renames
        may change exported names (plan 37, HARDEN-02).

        Parameters
        ----------
        config : str
            The configuration (a preset's, as `preset_config` gives it).

        Returns
        ----------
        str
            The configuration with the key.
    """
    if "[jccs]\n" in config:
        return config.replace("[jccs]\n", "[jccs]\nrename_public = true\n", 1)
    return config + "\n[jccs]\nrename_public = true\n"


def findings(result: Any) -> list[tuple[str, int, str]]:
    """
        Findings of a run that come from rules (not from JCCS itself), sorted.

        Parameters
        ----------
        result : CheckResult | FixResult
            The run.

        Returns
        ----------
        list[tuple[str, int, str]]
            Path, line and code of each finding.
    """
    return sorted((diagnostic.location.path, diagnostic.location.line, diagnostic.code) for diagnostic in result.diagnostics
                  if diagnostic.code and not diagnostic.rule_id.startswith("jccs/"))


# Rule ids of the error diagnostics of JCCS itself: a frontend that raised, an unparsed region, a check that crashed.
INTERNAL_ERROR_RULES: frozenset[str] = frozenset({"jccs/analysis-error", "jccs/syntax-error", "jccs/internal-error"})


def internal_errors(result: Any) -> list[str]:
    """
        Error diagnostics of JCCS itself in a run: a frontend that raised (`jccs/analysis-error`), unparsed regions
        (`jccs/syntax-error`) and checks that crashed (`jccs/internal-error`).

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


def typical_project(lines: int = TYPICAL_LINES, count: int = TYPICAL_FILES) -> dict[str, bytes]:
    """
        Generated project of plan 27 section 13.3: `count` modules of about `lines` lines in all, in folders of ten
        files. Each module joins corpus files of one kind in turn (sources, declarations, `.tsx`, `.mts`, `.cts`), a
        shebang kept only at the top of a module; the line target of each module is what is left divided by the modules
        left, so that the project stays close to `lines`.

        Parameters
        ----------
        lines : int
            Lines wanted in all.
        count : int
            Files wanted.

        Returns
        ----------
        dict[str, bytes]
            Content by relative path.
    """
    contents: list[tuple[str, bytes]] = sorted(corpus().items())
    by_suffix: dict[str, list[bytes]] = {}
    for name, content in contents:
        by_suffix.setdefault(name[name.index("."):], []).append(content)
    files: dict[str, bytes] = {}
    total: int = 0
    for number in range(count):
        name: str = contents[number % len(contents)][0]
        suffix: str = name[name.index("."):]
        pool: list[bytes] = by_suffix[suffix]
        target: int = max(1, (lines - total) // (count - number))
        parts: list[bytes] = []
        size: int = 0
        while size < target:
            part: bytes = pool[(number + len(parts)) % len(pool)]
            if parts and part.startswith(b"#!"):
                part = part.split(b"\n", 1)[1]
            parts.append(part)
            size += part.count(b"\n")
        files[f"src/part{number // 10}/module_{number}{suffix}"] = b"\n".join(parts)
        total += size
    return files


def assert_safe_fix_run(files: dict[str, str], config: str, label: str) -> dict[str, str]:
    """
        Run `jccs check --fix` on a project and assert the safe-fix contract of plan 27 section 5.9: the run converges,
        every changed file is the same program for the verifier, and a second run applies nothing (idempotence).

        Parameters
        ----------
        files : dict[str, str]
            Content by relative path.
        config : str
            Content of `.JCCS/jccs.ini`.
        label : str
            Prefix of the assertion messages.

        Returns
        ----------
        dict[str, str]
            The fixed files.
    """
    from jccs_api.testing import run_fix
    from jccs_typescript.addon import ADDON
    from jccs_typescript.verifier import TypeScriptVerifier
    first: Any = run_fix(files, config, addons=(ADDON,))
    fixed: dict[str, str] = dict(first.files)
    Assertion(first.converged, f"{label}: converged")
    Assertion(len(first.applied) > 0, f"{label}: fixes applied")
    for path, before in files.items():
        if fixed[path] != before:
            reason: str | None = TypeScriptVerifier().same_program(analyse(before, path), analyse(fixed[path], path))
            Assertion.eq(reason, None, f"{label}: {path} is the same program")
    second: Any = run_fix(fixed, config, addons=(ADDON,))
    Assertion.eq((len(second.applied), dict(second.files)), (0, fixed), f"{label}: a second run changes nothing")
    return fixed


# Root of the addon (its folder holds the package `jccs_typescript`): JCCS_ADDON_PATH of the `bin/jccs` runs.
ADDON_ROOT: Path = Path(__file__).resolve().parents[2]

# Launcher of the JCCS source checkout the addon lives in (`addons/jccs-typescript/` of the repository); absent when
# the addon is installed alone, and the tests that run it are skipped.
JCCS_LAUNCHER: Path = ADDON_ROOT.parents[1] / "bin" / "jccs"

# Time limit of one `bin/jccs` run of a test, in seconds.
COMMAND_TIMEOUT: float = 300.0


def write_project(root: Path, files: dict[str, str | bytes]) -> None:
    """
        Write the files of a scratch project.

        Parameters
        ----------
        root : Path
            Project folder (created).
        files : dict[str, str | bytes]
            Content by relative POSIX path.

        Returns
        ----------
        None
            Nothing.
    """
    for path, content in files.items():
        target: Path = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)


def jccs_command(root: Path, global_dir: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    """
        Run `bin/jccs` of the JCCS checkout in a scratch project, with this addon on JCCS_ADDON_PATH and a private global
        directory (the user configuration is never read nor written).

        Parameters
        ----------
        root : Path
            Project folder (the working directory of the run).
        global_dir : Path
            JCCS_GLOBAL_DIR of the run.
        *arguments : str
            Arguments of `jccs` (`check`, flags).

        Returns
        ----------
        subprocess.CompletedProcess[str]
            Exit code, standard output and standard error.
    """
    environment: dict[str, str] = {**os.environ, "JCCS_ADDON_PATH": str(ADDON_ROOT), "JCCS_GLOBAL_DIR": str(global_dir), "NO_COLOR": "1"}
    return subprocess.run([str(JCCS_LAUNCHER), *arguments], cwd=root, env=environment, capture_output=True, text=True,
                          timeout=COMMAND_TIMEOUT, check=False)


# Detection of the rules whose diagnostics are review items asked on every target.
MANUAL: str = "manual"


def rule_findings(result: Any) -> list[tuple[str, int, str]]:
    """
        Findings of a run that come from automatic and heuristic rules, sorted: the review items of manual rules are
        excluded (they are asked on every target of their rule).

        Parameters
        ----------
        result : CheckResult | FixResult
            The run.

        Returns
        ----------
        list[tuple[str, int, str]]
            Path, line and code of each finding.
    """
    return sorted((diagnostic.location.path, diagnostic.location.line, diagnostic.code) for diagnostic in result.diagnostics
                  if diagnostic.code and diagnostic.detection != MANUAL and not diagnostic.rule_id.startswith("jccs/"))


def fix_text(fixer: Any, text: str, line: int, column: int, path: str = "sample.ts", parameters: dict[str, Any] | None = None) -> str:
    """
        Text after the edits a fixer proposes for a diagnostic at a position, with the unsafe fallback when the fixer
        proposes none and has one whose proof holds (unchanged when it proposes nothing).

        Parameters
        ----------
        fixer : Any
            The fixer.
        text : str
            The file content.
        line : int
            1-based line of the diagnostic.
        column : int
            1-based column of the diagnostic.
        path : str
            Relative path (its name gives the kind).
        parameters : dict[str, Any] | None
            Parameters of the check that reported it.

        Returns
        ----------
        str
            The fixed text.
    """
    diagnostic: Any = SimpleNamespace(location=SimpleNamespace(line=line, column=column), data=MappingProxyType({}))
    context: FixContext = FixContext(source(text, path), None, diagnostic, MappingProxyType(dict(parameters or {})))
    edits: Any = fixer.propose(context)
    if not edits:
        edits = fixer.fallback(context)
        if edits and not fixer.fallback_proof(context, apply_edits(text, edits)):
            edits = ()
    return apply_edits(text, edits)


def preset_codes(text: str, preset: str = "google", path: str = "src/sample.ts") -> dict[str, int]:
    """
        Codes of the automatic and heuristic findings of a preset of the addon on one file.

        Parameters
        ----------
        text : str
            The file.
        preset : str
            `google` or `core`.
        path : str
            Relative path of the file.

        Returns
        ----------
        dict[str, int]
            Count by code.
    """
    result: Any = run_check({path: text}, preset_config(preset), addons=(ADDON,))
    counts: dict[str, int] = {}
    for _, _, code in rule_findings(result):
        counts[code] = counts.get(code, 0) + 1
    return counts


def assert_fixed(before: str, after: str, fixed: str, preset: str = "google", path: str = "src/sample.ts") -> None:
    """
        Assert the contract of a fix of plan 28 (section 3): the text changed, the fixed rule has fewer findings, and no
        rule of the preset has more findings than before.

        Parameters
        ----------
        before : str
            Text before.
        after : str
            Text after.
        fixed : str
            Code of the fixed rule.
        preset : str
            Preset whose rules are run.
        path : str
            Relative path of the file (its name gives the kind).

        Returns
        ----------
        None
            Nothing.
    """
    Assertion(after != before, f"{fixed}: changed")
    old: dict[str, int] = preset_codes(before, preset, path)
    new: dict[str, int] = preset_codes(after, preset, path)
    Assertion(new.get(fixed, 0) < old.get(fixed, 0), f"{fixed}: fewer findings ({old.get(fixed, 0)} -> {new.get(fixed, 0)})")
    Assertion.eq({code: count for code, count in new.items() if count > old.get(code, 0)}, {}, f"{fixed}: no new finding")


def unsafe_fix_run(text: str, preset: str = "google", path: str = "src/sample.ts") -> tuple[str, list[str], dict[str, int]]:
    """
        `jccs check --fix --unsafe-fixes` of a preset of the addon on one file held in memory (every pass, with the
        ruleset-wide regression check of JCCS).

        Parameters
        ----------
        text : str
            The file.
        preset : str
            `google` or `core`.
        path : str
            Relative path of the file.

        Returns
        ----------
        tuple[str, list[str], dict[str, int]]
            The fixed text, the kinds of the applied fixes in order, and the codes of the findings left (count by code).
    """
    result: Any = run_fix({path: text}, preset_config(preset), addons=(ADDON,), unsafe=True)
    left: dict[str, int] = {}
    for _, _, code in rule_findings(result):
        left[code] = left.get(code, 0) + 1
    return result.files[path], [fix.kind for fix in result.applied], left
