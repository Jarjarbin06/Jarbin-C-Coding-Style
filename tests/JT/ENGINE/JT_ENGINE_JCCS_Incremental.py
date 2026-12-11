import dataclasses
import os
import stat
import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.cache.codec import encode_diagnostic
from sources.constants import CACHE_FILE_NAME, CONFIG_FILE_NAME, PROJECT_DIRECTORY_NAME
from sources.diagnostics.model import Diagnostic, Location
from sources.engine.api import CheckOptions, CheckReport, analysis_settings, check_project
from sources.analysis.project import build_project_context
from sources.engine.incremental import CacheStatistics, CachedProject, PlanSigner, _decode, _stable, facts_key, hints_hash, spans_files
from sources.enums import SeverityLevel
from tests.JT.helpers import suite_exit_code
from tests.JT.LANG.demo_addon.addon import ADDON as DEMO


# Header every sample C file starts with (C-G1).
HEADER: str = "/*\n** EPITECH PROJECT, 2026\n** demo\n** File description:\n** demo\n*/\n\n"

# Multi-file project: a typedef in a header, a function only used in its own file (static candidate, C-A4), a
# pointer parameter that could be const (C-A3), directories that break snake_case (spanning check).
PROJECT: dict[str, str] = {
    "include/shapes.h": HEADER + (
        "#ifndef SHAPES_H_\n    #define SHAPES_H_\n\ntypedef struct point_s {\n    int x;\n    int y;\n} point_t;\n\n"
        "int point_sum(point_t *point);\nint point_twice(int value);\n\n#endif\n"
    ),
    "src/point.c": HEADER + (
        "#include \"shapes.h\"\n\nint point_sum(point_t *point)\n{\n    return point->x + point->y;\n}\n\n"
        "int point_twice(int value)\n{\n    return value * 2;\n}\n"
    ),
    "src/main.c": HEADER + "#include \"shapes.h\"\n\nint main(void)\n{\n    point_t point = {1, 2};\n\n    return point_sum(&point);\n}\n",
    "Lib_Dir/first.c": HEADER + "int first_value(void)\n{\n    return 1;\n}\n",
    "Lib_Dir/second.c": HEADER + "int second_value(void)\n{\n    return 2;\n}\n",
    "Makefile": "all:\n\tcc src/*.c\n",
}

# Custom rule forbidding TODO comments (a preview rule, enabled by the config), with the severity as a placeholder.
CUSTOM_RULE: str = "[rule]\nschema = 2\nid = team/no_todo\nseverity = {severity}\napplies_to = c\n[check:todo]\nkind = text_regex\npattern = TODO\n"


def _write(root: Path, files: dict[str, str]) -> None:
    """
        Create files under a directory.

        Parameters
        ----------
        root : Path
            Base directory.
        files : dict[str, str]
            Content by relative path.

        Returns
        ----------
        None
            Nothing.
    """
    for path, content in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(content, encoding="utf-8")


def _project(directory: str) -> Path:
    """
        Create the sample project (git root marker plus files).

        Parameters
        ----------
        directory : str
            Temporary directory.

        Returns
        ----------
        Path
            The project root.
    """
    root: Path = Path(directory).resolve()
    (root / ".git").mkdir()
    _write(root, PROJECT)
    return root


def _check(root: Path, **options: object) -> CheckReport:
    """
        Check the project with every severity shown.

        Parameters
        ----------
        root : Path
            Project root.
        **options : object
            CheckOptions fields.

        Returns
        ----------
        CheckReport
            The report.
    """
    return check_project(root, CheckOptions(**options))  # type: ignore[arg-type]


def _same(cached: CheckReport, fresh: CheckReport, label: str) -> None:
    """
        Assert that a run with the cache gives exactly the result of a run without it.

        Parameters
        ----------
        cached : CheckReport
            Run with the cache.
        fresh : CheckReport
            Run with `use_cache=False`.
        label : str
            Scenario, for the messages.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(cached.result.diagnostics, fresh.result.diagnostics, f"{label}: diagnostics differ from an uncached run")
    Assertion.eq([item.fingerprint for item in cached.result.diagnostics], [item.fingerprint for item in fresh.result.diagnostics], f"{label}: fingerprints differ")
    Assertion.eq(cached.result, fresh.result, f"{label}: run result differs from an uncached run")
    Assertion.eq(cached.outcome, fresh.outcome, f"{label}: outcome differs")


def _codes(report: CheckReport, rule_id: str) -> list[tuple[str, int, SeverityLevel]]:
    """
        Location and severity of the diagnostics of one rule.

        Parameters
        ----------
        report : CheckReport
            The report.
        rule_id : str
            Rule ID.

        Returns
        ----------
        list[tuple[str, int, SeverityLevel]]
            (path, line, severity) of each diagnostic.
    """
    return [(item.location.path, item.location.line, item.severity) for item in report.result.diagnostics if item.rule_id == rule_id]


def _snake_case(report: CheckReport) -> list[str]:
    """
        Files that carry a snake_case finding about a file or directory name (C-O4).

        Parameters
        ----------
        report : CheckReport
            The report.

        Returns
        ----------
        list[str]
            The paths.
    """
    return [item.location.path for item in report.result.diagnostics if item.check_id == "snake_case"]


def _append_config(root: Path, text: str) -> None:
    """
        Append text to the project config.

        Parameters
        ----------
        root : Path
            Project root.
        text : str
            INI text.

        Returns
        ----------
        None
            Nothing.
    """
    path: Path = root / PROJECT_DIRECTORY_NAME / CONFIG_FILE_NAME
    path.write_text(path.read_text(encoding="utf-8") + "\n" + text, encoding="utf-8")


def _is_root() -> bool:
    """
        Whether the tests run as root (permission bits are then ignored).

        Returns
        ----------
        bool
            True for root.
    """
    return hasattr(os, "geteuid") and os.geteuid() == 0


# ---------------------------------------------------------------------------
# Same results with and without the cache
# ---------------------------------------------------------------------------

def JT_incremental_differential() -> None:
    """
        A cold run, a warm run and a run without cache give the same result; the warm run serves every file
        from the cache, the cold one none; the statistics describe the cache.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory)
        cold: CheckReport = _check(root)
        warm: CheckReport = _check(root)
        fresh: CheckReport = _check(root, use_cache=False)
        total: int = len(fresh.result.files_analyzed)
        Assertion(total == len(PROJECT) and _codes(fresh, "jccs:epitech/advanced/static") and _codes(fresh, "jccs:epitech/advanced/constant_pointers"), "sample project lost its findings")
        _same(cold, fresh, "cold")
        _same(warm, fresh, "warm")
        Assertion.eq((cold.cache.hits, cold.cache.analysed), (0, total), "cold run served files from the cache")
        Assertion.eq((warm.cache.hits, warm.cache.analysed), (total, 0), "warm run analysed files")
        Assertion(warm.cache.enabled and warm.cache.writable and warm.cache.problem is None, f"invalid statistics {warm.cache}")
        Assertion.eq(warm.cache.directory, root / ".JCCS/cache", "invalid cache directory")
        Assertion((root / ".JCCS/cache" / CACHE_FILE_NAME).is_file(), "cache file not written")
        Assertion.eq(fresh.cache, CacheStatistics(analysed=total), "uncached run has cache statistics")
        Assertion(not warm.project.units.built, "warm run parsed files")


def JT_incremental_content_change() -> None:
    """
        A changed file is analysed again; the others are served from the cache.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory)
        _check(root)
        (root / "src/main.c").write_text(PROJECT["src/main.c"].replace("{1, 2}", "{3, 4}") + "  \n", encoding="utf-8")
        warm: CheckReport = _check(root)
        _same(warm, _check(root, use_cache=False), "content change")
        Assertion(warm.cache.analysed >= 1 and warm.cache.hits >= len(PROJECT) - 2, f"invalid statistics {warm.cache}")
        Assertion("src/main.c" in warm.project.units.built and "Lib_Dir/first.c" not in warm.project.units.built, "unchanged file parsed")


def JT_incremental_typedef_added() -> None:
    """
        A typedef added in a header changes how every file is parsed: they are analysed again.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory)
        _check(root)
        (root / "include/shapes.h").write_text(PROJECT["include/shapes.h"].replace("int point_sum", "typedef int number_t;\n\nint point_sum"), encoding="utf-8")
        (root / "src/point.c").write_text(PROJECT["src/point.c"].replace("int value)\n{", "number_t value)\n{"), encoding="utf-8")
        warm: CheckReport = _check(root)
        _same(warm, _check(root, use_cache=False), "typedef added")
        Assertion("src/main.c" in warm.project.units.built and "src/point.c" in warm.project.units.built, "dependent files not analysed")


def JT_incremental_new_caller() -> None:
    """
        Another file starts calling a function: the static candidate finding of its file disappears on the warm
        run (dependency digest), although the file itself did not change.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory)
        before: CheckReport = _check(root)
        Assertion(any(path == "src/point.c" for path, _, _ in _codes(before, "jccs:epitech/advanced/static")), "no static candidate in src/point.c")
        (root / "src/main.c").write_text(PROJECT["src/main.c"].replace("point_sum(&point)", "point_sum(&point) + point_twice(1)"), encoding="utf-8")
        after: CheckReport = _check(root)
        _same(after, _check(root, use_cache=False), "new caller")
        Assertion(not any(path == "src/point.c" for path, _, _ in _codes(after, "jccs:epitech/advanced/static")), "stale static candidate served from the cache")


def JT_incremental_settings_change() -> None:
    """
        --override, a config change and a custom rule change invalidate the files they apply to.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory)
        _check(root)
        overrides: dict[str, dict[str, str]] = {"jccs:epitech/advanced/static": {"exempt_names": "main, point_twice"}}
        overridden: CheckReport = _check(root, argument_overrides=overrides)
        _same(overridden, _check(root, use_cache=False, argument_overrides=overrides), "--override")
        Assertion(not any(path == "src/point.c" for path, _, _ in _codes(overridden, "jccs:epitech/advanced/static")), "--override ignored by the cache")
        _append_config(root, "[rule:jccs:epitech/advanced/static]\nseverity = major\n")
        configured: CheckReport = _check(root)
        _same(configured, _check(root, use_cache=False), "config change")
        Assertion(_codes(configured, "jccs:epitech/advanced/static") and all(level is SeverityLevel.MAJOR for _, _, level in _codes(configured, "jccs:epitech/advanced/static")), "config change ignored by the cache")
        _write(root, {".JCCS/rules/team/no_todo.ini": CUSTOM_RULE.format(severity="major"), "src/todo.c": HEADER + "/* TODO */\n"})
        _append_config(root, "[rule:project:team/no_todo]\nenabled = true\n")
        major: CheckReport = _check(root)
        _same(major, _check(root, use_cache=False), "custom rule")
        Assertion.eq([level for _, _, level in _codes(major, "project:team/no_todo")], [SeverityLevel.MAJOR], "custom rule not run")
        _write(root, {".JCCS/rules/team/no_todo.ini": CUSTOM_RULE.format(severity="minor")})
        minor: CheckReport = _check(root)
        _same(minor, _check(root, use_cache=False), "custom rule change")
        Assertion.eq([level for _, _, level in _codes(minor, "project:team/no_todo")], [SeverityLevel.MINOR], "custom rule change ignored by the cache")


def JT_incremental_rename() -> None:
    """
        A renamed file is reported under its new path only.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory)
        _check(root)
        (root / "src/point.c").rename(root / "src/points.c")
        renamed: CheckReport = _check(root)
        _same(renamed, _check(root, use_cache=False), "rename")
        Assertion(not any(item.location.path == "src/point.c" for item in renamed.result.diagnostics), "stale path reported")


def JT_incremental_spanning_check() -> None:
    """
        A check whose findings depend on the other analysed files (directory names, reported once on the first
        file of the directory) gives the uncached result for a single target after a full warm run.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory)
        full: CheckReport = _check(root)
        Assertion.eq(_snake_case(full), ["Lib_Dir/first.c"], "directory not reported once")
        single: CheckReport = _check(root, targets=(root / "Lib_Dir/second.c",))
        _same(single, _check(root, use_cache=False, targets=(root / "Lib_Dir/second.c",)), "single target")
        Assertion(single.cache.hits == 1, f"target not served from the cache: {single.cache}")
        Assertion.eq(_snake_case(single), ["Lib_Dir/second.c"], "directory finding not reported on the single target")
        _same(_check(root), full, "full run after a single target")
        signer: PlanSigner = PlanSigner(full.plan, "")
        spanning: list[str] = [bound.check.id for _, bound, _ in signer.entries if spans_files(bound)]
        Assertion.eq(sorted(spanning), ["snake_case", "vague_name"], "invalid spanning checks")
        Assertion(all(signer.is_fresh(bound) for _, bound, _ in signer.entries if spans_files(bound)), "spanning check cached")


# ---------------------------------------------------------------------------
# Unusable caches and runs that must not write
# ---------------------------------------------------------------------------

def JT_incremental_stdin_writes_nothing() -> None:
    """
        A `--stdin` buffer reads the cache but never writes it.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory)
        _check(root)
        database: Path = root / ".JCCS/cache" / CACHE_FILE_NAME
        before: bytes = database.read_bytes()
        content: bytes = (PROJECT["src/main.c"] + "/* new */\n").encode("utf-8")
        report: CheckReport = _check(root, buffer=(root / "src/main.c", content))
        Assertion(report.cache.enabled and not report.cache.writable, f"buffer run writes the cache: {report.cache}")
        Assertion.eq(database.read_bytes(), before, "buffer run wrote the cache")
        fresh: CheckReport = _check(root, use_cache=False, buffer=(root / "src/main.c", content))
        _same(report, fresh, "buffer")


def JT_incremental_corrupted_cache() -> None:
    """
        A corrupted cache file gives the uncached result (the cache is recreated).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory)
        _check(root)
        (root / ".JCCS/cache" / CACHE_FILE_NAME).write_bytes(b"not a database" * 100)
        broken: CheckReport = _check(root)
        _same(broken, _check(root, use_cache=False), "corrupted cache")
        _same(_check(root), broken, "recreated cache")
        Assertion(_decode("a.c", [{"rule_id": "x"}]) is None, "invalid entry decoded")
        internal: Diagnostic = Diagnostic("jccs/internal-error", None, "jccs/internal-error", SeverityLevel.FATAL, "m", Location("a.c", 1, 1))
        Assertion(_decode("a.c", [encode_diagnostic(internal)]) is None, "cached crash accepted")
        analysis: Diagnostic = Diagnostic("jccs/analysis-error", None, "jccs/analysis-error", SeverityLevel.FATAL, "m", Location("a.c", 1, 1))
        Assertion(_decode("a.c", [encode_diagnostic(analysis)]) is None, "cached analysis error accepted")
        Assertion(_decode("b.c", [encode_diagnostic(Diagnostic("c/r", None, "C", SeverityLevel.INFO, "m", Location("a.c", 1, 1)))]) is None, "entry of another path accepted")


def _hints(contents: dict[str, bytes], settings: dict[str, dict[str, object]] | None = None, files: dict[str, str] | None = None) -> dict[str, str | None]:
    """
        Hints hash of C, Make, demo and `other` files for some project contents.

        Parameters
        ----------
        contents : dict[str, bytes]
            Content by path.
        settings : dict[str, dict[str, object]] | None
            Typed `[addon:<name>]` values.
        files : dict[str, str] | None
            Text of the declared project files.

        Returns
        ----------
        dict[str, str | None]
            Hash by language ("" for `other`).
    """
    from jccs_api._rulesets import addon_set

    project = build_project_context(contents, languages=addon_set((DEMO,)).languages, addon_settings=settings, project_files=files)
    loaded: CachedProject = CachedProject(project, {}, "types")
    return {language: hints_hash(loaded, language) for language in ("c", "make", "demo", "")}


def JT_incremental_hints_hash() -> None:
    """
        The hints hash of plan 20 section 7 is the type hash for C, "" for `other` files, and for another language the
        hash of its frontend version, its `[addon:<name>]` values, the text of its declared project files and its
        `hints` result: another demo file defining a function, another setting or another `demo.toml` changes the hash
        of the demo files only (an undeclared project file changes nothing); a `hints` pre-pass that raises gives None
        (never cached). The facts key keeps its 3.0.0 form.

        Returns
        ----------
        None
            Nothing.
    """
    base: dict[str, bytes] = {"a.c": b"typedef int my_t;\n", "Makefile": b"all:\n", "a.demo": b"fn f()\nend\n", "README": b"x\n"}
    first: dict[str, str | None] = _hints(base)
    Assertion.eq((first["c"], first[""]), ("types", ""), "C and other")
    Assertion(isinstance(first["demo"], str) and len(first["demo"]) == 64 and first["demo"] != first["make"], "demo hash")
    Assertion.eq(_hints(base), first, "hash not stable")
    added: dict[str, str | None] = _hints({**base, "b.demo": b"fn g()\nend\n"})
    Assertion(added["demo"] != first["demo"] and added["make"] == first["make"], "new function did not change the demo hash only")
    Assertion.eq(_hints({**base, "b.demo": b"print x\n"})["demo"], first["demo"], "a file without function changed the hints")
    configured: dict[str, str | None] = _hints(base, {"demo": {"keyword": "def"}})
    Assertion(configured["demo"] != first["demo"] and configured["make"] == first["make"], "settings did not change the demo hash only")
    with_file: dict[str, str | None] = _hints(base, files={"demo.toml": "# no keyword\n"})
    Assertion(with_file["demo"] != first["demo"] and with_file["make"] == first["make"], "project file did not change the demo hash only")
    Assertion(_hints(base, files={"demo.toml": "# other\n"})["demo"] != with_file["demo"], "project file text not hashed")
    Assertion.eq(_hints(base, files={"other.toml": "x\n"}), first, "undeclared project file hashed")
    Assertion.eq(_hints({**base, "b.demo": b"HINTSBUG\n"})["demo"], None, "failed hints hashed")
    Assertion.eq(_hints({**base, "b.c": b"typedef long other_t;\n"})["make"], first["make"], "typedef changed the Make hash")
    Assertion.eq(facts_key("c", "1", "abc", "types"), "facts:c:1:abc:types", "facts key")


def JT_incremental_read_only_cache() -> None:
    """
        A read-only cache directory gives the uncached result and is not written.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory)
        _check(root)
        cache: Path = root / ".JCCS/cache"
        (root / "src/main.c").write_text(PROJECT["src/main.c"] + "\n", encoding="utf-8")
        before: bytes = (cache / CACHE_FILE_NAME).read_bytes()
        try:
            cache.chmod(stat.S_IRUSR | stat.S_IXUSR)
            report: CheckReport = _check(root)
            if not _is_root():
                Assertion(report.cache.enabled and not report.cache.writable and report.cache.problem is not None, f"invalid statistics {report.cache}")
                Assertion.eq((cache / CACHE_FILE_NAME).read_bytes(), before, "read-only cache written")
        finally:
            cache.chmod(stat.S_IRWXU)
        _same(report, _check(root, use_cache=False), "read-only cache")
        blocker: Path = root / "blocker"
        blocker.write_text("a file", encoding="utf-8")
        unusable: CheckReport = _check(root, use_cache=True, cache_directory=blocker / "cache")
        Assertion(not unusable.cache.enabled and unusable.cache.problem is not None, f"unusable cache reported as usable: {unusable.cache}")
        _same(unusable, _check(root, use_cache=False), "unusable cache")


def JT_incremental_qualified_rule_ids() -> None:
    """
        The file signature of the cache depends on the qualified rule IDs (plan 22, section 4.1): the same plan with
        the bare 2.x IDs gives other signatures, so an entry written by JCCS 2.x is never served; a selected set changes
        them too.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory)
        report: CheckReport = _check(root)
        settings: str = analysis_settings(report.config)
        signer: PlanSigner = PlanSigner(report.plan, settings)
        bare_rules = tuple(dataclasses.replace(bound, rule=dataclasses.replace(bound.rule, id=bound.rule.local_id)) for bound in report.plan.rules)
        bare: PlanSigner = PlanSigner(dataclasses.replace(report.plan, rules=bare_rules), settings)
        every: tuple[int, ...] = tuple(index for index in range(len(signer.entries)) if index not in signer.fresh)
        Assertion(every and signer.signature(every) != bare.signature(every), "bare 2.x rule IDs give the same file signature")
        Assertion(signer.plan_digest() != bare.plan_digest(), "bare 2.x rule IDs give the same plan digest")
        linux: CheckReport = _check(root, rulesets=("linux",))
        Assertion(PlanSigner(linux.plan, analysis_settings(linux.config)).plan_digest() != signer.plan_digest(), "the set does not change the digest")


def JT_incremental_stable_settings() -> None:
    """
        Setting texts of the plan signature do not depend on set order or object addresses.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(_stable(frozenset({"b", "a"})), _stable(frozenset({"a", "b"})), "set order leaks into the signature")
    Assertion.eq(_stable({"b": 1, "a": (2, None)}), _stable({"a": (2, None), "b": 1}), "mapping order leaks into the signature")
    Assertion(_stable(1) != _stable("1") and _stable(True) != _stable(1), "types not part of the signature")
    try:
        _stable(object())
        Assertion(False, "object address accepted in a signature")
    except Exception as error:  # noqa: BLE001 - the private exception class is the expected result
        Assertion.eq(type(error).__name__, "UnstableValueError", "invalid error")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/engine/incremental.py (result cache integration).
JTT_JCCS_ENGINE_Incremental: JarTest = JarTest()
JTT_JCCS_ENGINE_Incremental.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_ENGINE_Incremental.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_ENGINE_Incremental))
