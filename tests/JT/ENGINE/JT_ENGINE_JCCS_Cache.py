import os
import sqlite3
import stat
import tempfile
from dataclasses import replace
from pathlib import Path
from types import MappingProxyType

from jarbin_toolkit_jartest import JarTest, Assertion

import sources.cache.fingerprint as fingerprint_module
import sources.cache.store as store_module
from sources.addons.addon_set import AddonSet, LoadedAddon
from sources.addons.discovery import AddonCandidate
from sources.cache.codec import decode_diagnostic, encode_diagnostic
from sources.cache.fingerprint import engine_fingerprint, run_fingerprint
from sources.cache.store import CacheStore
from sources.configs.project import ProjectConfig
from sources.constants import CACHE_FILE_NAME, CACHE_SCHEMA_VERSION
from sources.diagnostics.model import Diagnostic, Location
from sources.engine.api import analysis_settings, check_project
from sources.enums import Detection, FixApplicability, SeverityLevel
from sources.errors.internal import CacheCodecError
from tests.JT.ADDONS.sandbox import addon_sandbox
from tests.JT.helpers import expect_error, suite_exit_code


# Engine fingerprint used by the store tests (any string works).
ENGINE: str = "engine-a"

# Sample project with findings of many rules (long line, goto, trailing spaces, naming, magic number, size_t...).
SAMPLE_PROJECT: dict[str, str] = {
    "src/main.c": (
        "#include \"lib.h\"\n\nint BadName(int count)\n{\n    int x = 42;   \n    goto end;\nend:\n"
        "    return helper(count) + x + 1234567;\n}\n\n"
        "int main(void)\n{\n    unsigned int len = sizeof(int);\n\n\n    return BadName((int)len) + 0 + "
        + "1 + " * 30 + "0;\n}\n"
    ),
    "src/lib.c": "int helper(int value)\n{\n\treturn value;\n}\n",
    "src/lib.h": "int helper(int value);\n",
    "Makefile": "all:\n\tcc src/*.c\n",
}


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
# Store
# ---------------------------------------------------------------------------

def JT_store_round_trip() -> None:
    """
        Entries put in one run are found after reopening; statistics count hits and misses; a file entry of
        another key is a miss and the newest entry of a path wins.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        cache: Path = Path(directory) / "deep" / "cache"
        store: CacheStore | None
        problem: str | None
        store, problem = CacheStore.open_with_reason(cache, ENGINE)
        Assertion(store is not None and problem is None and store.problem is None, "fresh cache not opened")
        assert store is not None
        Assertion((cache / CACHE_FILE_NAME).is_file(), "database not created")
        Assertion(store.get_facts("lex:a") is None, "unexpected facts")
        store.put_facts("lex:a", {"names": ["t_list"], "n": 1})
        Assertion.eq(store.get_facts("lex:a"), {"names": ["t_list"], "n": 1}, "pending facts not readable")
        store.put_file("src/a.c", "k1", [{"x": 1}])
        store.put_file("src/b.c", "k1", [])
        store.put_facts("bad", {"value": {1, 2}})
        Assertion.eq(store.dropped, 1, "non-JSON facts not dropped")
        store.close()
        store.close()
        Assertion.eq((store.fact_hits, store.fact_misses), (1, 1), "invalid facts statistics")
        reopened: CacheStore | None = CacheStore.open(cache, ENGINE)
        assert reopened is not None
        Assertion.eq(reopened.get_facts("lex:a"), {"names": ["t_list"], "n": 1}, "facts lost")
        Assertion.eq(reopened.get_file("src/a.c", "k1"), [{"x": 1}], "file entry lost")
        Assertion.eq(reopened.get_file("src/b.c", "k1"), [], "empty file entry lost")
        Assertion(reopened.get_file("src/a.c", "k2") is None, "entry of another key used")
        Assertion(reopened.get_file("src/c.c", "k1") is None, "unknown path found")
        Assertion(reopened.get_facts("bad") is None, "dropped facts stored")
        reopened.put_file("src/a.c", "k2", [{"x": 2}])
        reopened.close()
        Assertion.eq((reopened.fact_hits, reopened.fact_misses, reopened.file_hits, reopened.file_misses), (1, 1, 2, 2), "invalid statistics")
        with CacheStore.open(cache, ENGINE) as last:
            Assertion(last.get_file("src/a.c", "k1") is None, "older entry of a path kept")
            Assertion.eq(last.get_file("src/a.c", "k2"), [{"x": 2}], "newest entry of a path lost")


def JT_store_mismatch_wipes() -> None:
    """
        Another engine fingerprint or another schema version drops every entry.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        cache: Path = Path(directory)
        with CacheStore.open(cache, ENGINE) as store:
            store.put_facts("k", {"a": 1})
            store.put_file("a.c", "k", [])
        with CacheStore.open(cache, "engine-b") as other:
            Assertion(other.get_facts("k") is None and other.get_file("a.c", "k") is None, "engine change kept entries")
            other.put_facts("k", {"b": 2})
        connection: sqlite3.Connection = sqlite3.connect(cache / CACHE_FILE_NAME)
        connection.execute("UPDATE meta SET value = ? WHERE name = 'schema'", (str(CACHE_SCHEMA_VERSION + 1),))
        connection.commit()
        connection.close()
        with CacheStore.open(cache, "engine-b") as wiped:
            Assertion(wiped.get_facts("k") is None, "schema change kept entries")
            wiped.put_facts("k", {"c": 3})
        with CacheStore.open(cache, "engine-b") as kept:
            Assertion.eq(kept.get_facts("k"), {"c": 3}, "recreated cache unusable")


def JT_store_corrupted_file() -> None:
    """
        A corrupted database file is replaced by an empty cache, without raising; a damaged entry is a miss.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        cache: Path = Path(directory)
        (cache / CACHE_FILE_NAME).write_bytes(b"this is not a database" * 100)
        store: CacheStore | None
        problem: str | None
        store, problem = CacheStore.open_with_reason(cache, ENGINE)
        Assertion(store is not None and problem is not None and "corrupted" in problem, "corrupted cache not recreated")
        assert store is not None
        Assertion(store.get_facts("k") is None, "corrupted cache not empty")
        store.put_facts("k", {"a": 1})
        store.put_file("a.c", "k", [{"x": 1}])
        store.close()
        connection: sqlite3.Connection = sqlite3.connect(cache / CACHE_FILE_NAME)
        connection.execute("UPDATE facts SET data = '{broken'")
        connection.execute("UPDATE files SET data = '[1, 2]'")
        connection.commit()
        connection.close()
        with CacheStore.open(cache, ENGINE) as damaged:
            Assertion(damaged.get_facts("k") is None and damaged.get_file("a.c", "k") is None, "damaged entries used")


def JT_store_unwritable() -> None:
    """
        A read-only directory never raises: no store without a cache, a read-only store over a valid cache, whose
        `close()` writes nothing. An uncreatable directory gives no store.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        base: Path = Path(directory)
        empty: Path = base / "empty"
        filled: Path = base / "filled"
        empty.mkdir()
        with CacheStore.open(filled, ENGINE) as store:
            store.put_facts("k", {"a": 1})
        blocker: Path = base / "blocker"
        blocker.write_text("a file", encoding="utf-8")
        missing: CacheStore | None
        reason: str | None
        missing, reason = CacheStore.open_with_reason(blocker / "cache", ENGINE)
        Assertion(missing is None and reason is not None, "cache under a file opened")
        try:
            empty.chmod(stat.S_IRUSR | stat.S_IXUSR)
            filled.chmod(stat.S_IRUSR | stat.S_IXUSR)
            nothing: CacheStore | None
            nothing, reason = CacheStore.open_with_reason(empty, ENGINE)
            if not _is_root():
                Assertion(nothing is None and reason is not None, "cache created in a read-only directory")
            elif nothing is not None:
                nothing.close()
            read_only: CacheStore | None = CacheStore.open(filled, ENGINE)
            Assertion(read_only is not None, "valid read-only cache not opened")
            assert read_only is not None
            if not _is_root():
                Assertion(read_only.read_only and read_only.problem is not None, "store not read-only")
            Assertion.eq(read_only.get_facts("k"), {"a": 1}, "read-only cache not read")
            read_only.put_facts("new", {"b": 2})
            read_only.close()
            stale: CacheStore | None = CacheStore.open(filled, "engine-b")
            if not _is_root():
                Assertion(stale is None, "stale read-only cache used")
            elif stale is not None:
                stale.close()
        finally:
            empty.chmod(stat.S_IRWXU)
            filled.chmod(stat.S_IRWXU)
        with CacheStore.open(filled, ENGINE) as after:
            Assertion(after.get_facts("new") is None or _is_root(), "read-only store wrote")


def JT_store_locked() -> None:
    """
        A database locked by another process gives no store at open time and loses the new entries at close
        time, without raising.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        cache: Path = Path(directory)
        store: CacheStore | None = CacheStore.open(cache, ENGINE)
        assert store is not None
        store.put_facts("k", {"a": 1})
        locker: sqlite3.Connection = sqlite3.connect(cache / CACHE_FILE_NAME, isolation_level=None)
        locker.execute("BEGIN EXCLUSIVE")
        try:
            store.close()
            Assertion(store.problem is not None and "locked" in store.problem, "lost write not recorded")
            blocked: CacheStore | None
            reason: str | None
            blocked, reason = CacheStore.open_with_reason(cache, ENGINE)
            Assertion(blocked is None and reason is not None and "locked" in reason, "locked cache opened")
        finally:
            locker.execute("ROLLBACK")
            locker.close()
        with CacheStore.open(cache, ENGINE) as after:
            Assertion(after.get_facts("k") is None, "write under lock kept")


def JT_store_pruning() -> None:
    """
        `close()` keeps the most recently used entries within the entry and byte limits.

        Returns
        ----------
        None
            Nothing.
    """
    saved: tuple[tuple[str, str, int, int], ...] = store_module.CACHE_ROW_SIZES
    try:
        store_module.CACHE_ROW_SIZES = (
            (saved[0][0], saved[0][1], 3, 10_000),
            (saved[1][0], saved[1][1], 100, 60),
        )
        with tempfile.TemporaryDirectory() as directory:
            cache: Path = Path(directory)
            for index in range(5):
                if index == 3:
                    with CacheStore.open(cache, ENGINE) as store:
                        Assertion(store.get_facts("k0") is not None, "entry pruned below the limit")
                with CacheStore.open(cache, ENGINE) as store:
                    store.put_facts(f"k{index}", {"i": index})
                    store.put_file(f"f{index}.c", "key", [{"i": index}])
            with CacheStore.open(cache, ENGINE) as pruned:
                kept: list[str] = [f"k{index}" for index in range(5) if pruned.get_facts(f"k{index}") is not None]
                Assertion.eq(kept, ["k0", "k3", "k4"], "most recently used entries not kept")
                files: list[str] = [f"f{index}.c" for index in range(5) if pruned.get_file(f"f{index}.c", "key") is not None]
                Assertion.eq(files, ["f2.c", "f3.c", "f4.c"], "byte limit not applied")
    finally:
        store_module.CACHE_ROW_SIZES = saved


# ---------------------------------------------------------------------------
# Fingerprint
# ---------------------------------------------------------------------------

def JT_store_pruning_keeps_the_run() -> None:
    """
        `close()` never prunes an entry the store read or wrote: a run whose results exceed the limits keeps them all,
        and the next run prunes only the entries it did not use (plan 36, POLISH-01).

        Returns
        ----------
        None
            Nothing.
    """
    saved: tuple[tuple[str, str, int, int], ...] = store_module.CACHE_ROW_SIZES
    try:
        store_module.CACHE_ROW_SIZES = ((saved[0][0], saved[0][1], 2, 10_000), (saved[1][0], saved[1][1], 2, 10_000))
        with tempfile.TemporaryDirectory() as directory:
            cache: Path = Path(directory)
            with CacheStore.open(cache, ENGINE) as store:
                for index in range(4):
                    store.put_file(f"f{index}.c", "key", [{"i": index}])
            Assertion.eq(store.pruned, 0, "entries of the run pruned")
            with CacheStore.open(cache, ENGINE) as store:
                Assertion.eq([store.get_file(f"f{index}.c", "key") is not None for index in range(4)], [True] * 4, "entries of the last run lost")
            with CacheStore.open(cache, ENGINE) as store:
                Assertion(store.get_file("f1.c", "key") is not None, "f1.c missing")
                store.put_file("g.c", "key", [])
            Assertion.eq(store.pruned, 3, "unused entries beyond the limit kept")
            with CacheStore.open(cache, ENGINE) as store:
                kept: list[str] = [name for name in ("f0.c", "f1.c", "f2.c", "f3.c", "g.c") if store.get_file(name, "key") is not None]
                Assertion.eq(store.stored_key("g.c"), "key", "stored key of an entry")
                Assertion.eq(store.stored_key("f0.c"), None, "stored key of a pruned entry")
            Assertion.eq(kept, ["f1.c", "g.c"], "the entries used by the run were not the ones kept")
    finally:
        store_module.CACHE_ROW_SIZES = saved


def JT_fingerprint() -> None:
    """
        The engine fingerprint is stable, ignores byte code and changes with any file of the package.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(len(engine_fingerprint()), 64, "not a sha256")
    with tempfile.TemporaryDirectory() as directory:
        root: Path = Path(directory)
        _write(root, {"a.py": "x = 1\n", "rules/c/r.ini": "[rule]\n"})
        first: str = engine_fingerprint(root)
        Assertion.eq(first, engine_fingerprint(root), "fingerprint not stable")
        _write(root, {"__pycache__/a.cpython-312.pyc": "junk", "b.pyc": "junk"})
        Assertion.eq(engine_fingerprint(root), first, "byte code changed the fingerprint")
        _write(root, {"rules/c/r.ini": "[rule]\nid = x\n"})
        changed: str = engine_fingerprint(root)
        Assertion(changed != first, "data change ignored")
        (root / "rules/c/r.ini").rename(root / "rules/c/s.ini")
        Assertion(engine_fingerprint(root) != changed, "rename ignored")
        Assertion(engine_fingerprint(root) != engine_fingerprint(), "fake package equals the installed one")


def JT_fingerprint_addons() -> None:
    """
        The fingerprint of a run is the engine fingerprint without addons (vanilla caches stay valid) and changes
        with the addon set, an addon version and the files of an addon (ADD-11).

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq((run_fingerprint(), run_fingerprint(AddonSet())), (engine_fingerprint(), engine_fingerprint()), "vanilla fingerprint changed")
    with addon_sandbox() as sandbox:
        first: LoadedAddon = _loaded(sandbox.candidates(sandbox.fake("fake", "1.2.0"))[0])
        base: str = run_fingerprint(AddonSet([first]))
        Assertion.eq(len(base), 64, "not a sha256")
        Assertion(base != engine_fingerprint(), "the addon does not change the fingerprint")
        bumped: LoadedAddon = replace(first, candidate=replace(first.candidate, version="1.3.0"))
        Assertion(run_fingerprint(AddonSet([bumped])) != base, "the version does not change the fingerprint")
        location: Path | None = first.candidate.location
        assert location is not None
        manifest: Path = next(location.rglob("addon.py"))
        saved: dict[Path, str] = dict(fingerprint_module._DIRECTORY_HASHES)
        try:
            fingerprint_module._DIRECTORY_HASHES.clear()
            Assertion.eq(run_fingerprint(AddonSet([first])), base, "addon fingerprint not stable")
            manifest.write_text(manifest.read_text(encoding="utf-8").replace("Test addon", "Other addon"), encoding="utf-8")
            fingerprint_module._DIRECTORY_HASHES.clear()
            Assertion(run_fingerprint(AddonSet([first])) != base, "the files do not change the fingerprint")
        finally:
            fingerprint_module._DIRECTORY_HASHES.clear()
            fingerprint_module._DIRECTORY_HASHES.update(saved)


def _loaded(candidate: AddonCandidate) -> LoadedAddon:
    """
        A loaded addon of a candidate (manifest imported, not validated).

        Parameters
        ----------
        candidate : AddonCandidate
            The candidate.

        Returns
        ----------
        LoadedAddon
            The addon.
    """
    return LoadedAddon(candidate, candidate.import_manifest())


def JT_analysis_settings_languages() -> None:
    """
        The analysis settings (cache keys, plan digest) stay the 2.x text for a vanilla run and gain the checked
        languages, the `[files]` entries and the `[addon:<name>]` values only when they are set (CFG-24).

        Returns
        ----------
        None
            Nothing.
    """
    config: ProjectConfig = ProjectConfig()
    vanilla: str = f"max_file_size={config.max_file_size}"
    Assertion.eq((analysis_settings(config), analysis_settings(config, ("c", "make"))), (vanilla, vanilla), "vanilla settings")
    Assertion.eq(analysis_settings(config, ("c", "fake")), f"{vanilla}\nlanguages=c,fake", "languages")
    full: ProjectConfig = replace(config, files=(("tools/Run", "fake"),), addon_settings=MappingProxyType({"fake": MappingProxyType({"width": 99})}))
    Assertion.eq(analysis_settings(full), f"{vanilla}\nfiles=tools/Run=fake\naddon:fake=width=99", "files and addon settings")
    Assertion(analysis_settings(replace(full, addon_settings=MappingProxyType({"fake": MappingProxyType({"width": 80})}))) != analysis_settings(full), "addon value ignored")


# ---------------------------------------------------------------------------
# Codec
# ---------------------------------------------------------------------------

def JT_codec_real_diagnostics() -> None:
    """
        Diagnostics produced by `check_project` survive an encode / JSON / decode round trip unchanged (types of
        `data` values included), the fingerprint excepted.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root: Path = Path(directory)
        _write(root, SAMPLE_PROJECT)
        (root / ".git").mkdir()
        diagnostics: tuple[Diagnostic, ...] = tuple(check_project(root).result.diagnostics)
        Assertion(len(diagnostics) >= 10, "sample project too clean")
        Assertion(any(item.data for item in diagnostics), "no diagnostic carries data")
        with CacheStore.open(root / "cache", ENGINE) as store:
            store.put_file("all", "k", [encode_diagnostic(item) for item in diagnostics])
        with CacheStore.open(root / "cache", ENGINE) as store:
            items = store.get_file("all", "k")
        assert items is not None
        decoded: tuple[Diagnostic, ...] = tuple(decode_diagnostic(item) for item in items)
        Assertion.eq(decoded, diagnostics, "round trip changed diagnostics")
        for before, after in zip(diagnostics, decoded):
            Assertion.eq({key: type(value) for key, value in after.data.items()}, {key: type(value) for key, value in before.data.items()}, f"data types changed for {before.display_code}")
            Assertion(type(after.data) is type(before.data), "data mapping type changed")
            Assertion.eq(after.fingerprint, "", "fingerprint cached")


def JT_codec_values() -> None:
    """
        Nested containers keep their exact types; unsupported values and damaged entries raise CacheCodecError.

        Returns
        ----------
        None
            Nothing.
    """
    data: MappingProxyType = MappingProxyType({
        "tuple": ("a", 1, (2.5, None)), "list": [True, {"k": [1]}], "proxy": MappingProxyType({"x": -1}), "float": 0.1,
    })
    diagnostic: Diagnostic = Diagnostic(
        "c/r", "chk", "C-R1", SeverityLevel.MAJOR, "message", Location("a.c", 1, 2, 3, 4), Detection.HEURISTIC, True,
        data, FixApplicability.UNSAFE, "replace", ("tag",), fingerprint="f",
    )
    decoded: Diagnostic = decode_diagnostic(encode_diagnostic(diagnostic))
    Assertion.eq(decoded, diagnostic, "round trip changed the diagnostic")
    Assertion(type(decoded.data["tuple"][2]) is tuple and type(decoded.data["list"][1]) is dict, "container types lost")
    Assertion(type(decoded.data["proxy"]) is MappingProxyType, "proxy type lost")
    for value in ({1}, SeverityLevel.INFO, float("nan"), {1: "a"}, Path("a")):
        expect_error(CacheCodecError, encode_diagnostic, Diagnostic("c/r", None, "C", SeverityLevel.INFO, "m", Location("a.c", 1, 1), data={"v": value}), message=f"{value!r} accepted")
    encoded = encode_diagnostic(diagnostic)
    for broken in ({**encoded, "severity": "huge"}, {**encoded, "location": [1]}, {**encoded, "data": {"z": 1}}, {"rule_id": "x"}):
        expect_error(CacheCodecError, decode_diagnostic, broken, message=f"{broken!r} decoded")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/cache/.
JTT_JCCS_ENGINE_Cache: JarTest = JarTest()
JTT_JCCS_ENGINE_Cache.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_ENGINE_Cache.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_ENGINE_Cache))
