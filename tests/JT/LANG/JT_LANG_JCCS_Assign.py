from jarbin_toolkit_jartest import JarTest, Assertion

from sources.analysis.project import ProjectContext, build_project_context
from sources.analysis.source import build_source_file, detect_file_kind
from sources.constants import GLOB_STRENGTH, NAME_STRENGTH, SHEBANG_STRENGTH
from sources.languages.kinds import (
    VANILLA_KINDS,
    Claim,
    KindRegistry,
    KindSpec,
    assign_kind,
)
from tests.JT.helpers import suite_exit_code


# Kind of a test-only addon that claims `*.h` like vanilla C (same strength: vanilla must win the tie).
ADDON_HEADER: KindSpec = KindSpec("cpp:header", "cpp", "header", (Claim("*.h", GLOB_STRENGTH), Claim("*.hpp", GLOB_STRENGTH)), package="other")

# Kind of a test-only addon that claims Python files by extension and by shebang.
ADDON_PYTHON: KindSpec = KindSpec("py:source", "py", "source", (Claim("*.py", GLOB_STRENGTH), Claim("python3", SHEBANG_STRENGTH)), package="other")


# ---------------------------------------------------------------------------
# Claims and strengths
# ---------------------------------------------------------------------------

def JT_vanilla_claims() -> None:
    """
        Vanilla claims give the 2.2.0 kinds: `*.c` and `*.h` (any case), `Makefile`, `makefile`, `GNUmakefile` and
        `*.mk` (any case, in any folder); everything else is `other`. `detect_file_kind` gives the same answers.

        Returns
        ----------
        None
            Nothing.
    """
    cases: dict[str, str] = {
        "main.c": "c",
        "src/main.C": "c",
        "include/my.h": "h",
        "include/MY.H": "h",
        "Makefile": "make",
        "makefile": "make",
        "GNUmakefile": "make",
        "lib/sub/Makefile": "make",
        "rules.mk": "make",
        "build/RULES.MK": "make",
        "Makefile.am": "other",
        "MAKEFILE": "other",
        "main.cpp": "other",
        "README.md": "other",
        "c": "other",
    }
    for path, kind in cases.items():
        Assertion.eq(assign_kind(path), kind, f"kind of {path}")
        Assertion.eq(detect_file_kind(path), kind, f"detect_file_kind of {path}")


def JT_claim_strengths() -> None:
    """
        A claim on an exact file name (3) wins over a glob (2), which wins over a shebang (1); a shebang counts only
        for a file without an extension; a glob with a folder matches the path.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq((NAME_STRENGTH, GLOB_STRENGTH, SHEBANG_STRENGTH), (3, 2, 1), "strengths")
    special: KindSpec = KindSpec("gen:special", "gen", "special", (Claim("special.c", NAME_STRENGTH),), package="other")
    registry: KindRegistry = KindRegistry((special, *VANILLA_KINDS, ADDON_PYTHON))
    Assertion.eq(assign_kind("src/special.c", registry=registry), "gen:special", "name over glob")
    Assertion.eq(assign_kind("src/main.c", registry=registry), "c", "glob of another language")
    head: bytes = b"#!/usr/bin/env python3\nprint(1)\n"
    Assertion.eq(assign_kind("tools/run", head, registry=registry), "py:source", "shebang of a file without extension")
    Assertion.eq(assign_kind("tools/run.sh", head, registry=registry), "other", "shebang ignored with an extension")
    Assertion.eq(assign_kind("tools/run", b"#!/bin/sh\n", registry=registry), "other", "other shebang")
    Assertion.eq(assign_kind("tools/run.py", registry=registry), "py:source", "glob of the addon")
    folder: KindSpec = KindSpec("gen:inl", "gen", "inl", (Claim("src/**/*.inl", GLOB_STRENGTH),), package="other")
    nested: KindRegistry = KindRegistry((*VANILLA_KINDS, folder))
    Assertion.eq((assign_kind("src/a/b.inl", registry=nested), assign_kind("b.inl", registry=nested)), ("gen:inl", "other"), "glob with a folder")
    Assertion(Claim("Makefile", NAME_STRENGTH).matches("a/Makefile") and not Claim("Makefile", NAME_STRENGTH).matches("a/Makefile.in"), "name claim")


def JT_vanilla_wins_tie() -> None:
    """
        Equal strongest claims of a vanilla language and of an addon: the vanilla kind wins, whatever the order of
        registration (plan 20, LANG-05); a claim only the addon has goes to the addon.

        Returns
        ----------
        None
            Nothing.
    """
    for registry in (KindRegistry((*VANILLA_KINDS, ADDON_HEADER)), KindRegistry((ADDON_HEADER, *VANILLA_KINDS))):
        Assertion.eq(assign_kind("include/my.h", registry=registry), "h", f"vanilla loses the tie with {list(registry.kinds)}")
        Assertion.eq(assign_kind("include/my.hpp", registry=registry), "cpp:header", "claim of the addon alone")
    Assertion.eq(assign_kind("include/my.h", registry=KindRegistry((*VANILLA_KINDS, ADDON_HEADER)), languages=("cpp",)), "cpp:header", "addon alone when C is not checked")


def JT_multi_dot_claims() -> None:
    """
        A glob claim with a multi-dot extension (`*.d.ts`) matches by the end of the file name, in any case and in any
        folder, and never a file whose whole name is the extension; a single-dot claim keeps matching by the last
        suffix only (plan 27, section 6).

        Returns
        ----------
        None
            Nothing.
    """
    claim: Claim = Claim("*.d.ts", GLOB_STRENGTH)
    for path in ("types.d.ts", "src/lib/index.d.ts", "API.D.TS", "a.b.d.ts"):
        Assertion(claim.matches(path), f"{path} matches *.d.ts")
    for path in ("types.ts", "d.ts", ".d.ts", "src/types.d.ts.bak", "typesd.ts", "src/x.d.tsx"):
        Assertion(not claim.matches(path), f"{path} does not match *.d.ts")
    single: Claim = Claim("*.ts", GLOB_STRENGTH)
    Assertion(single.matches("types.d.ts") and single.matches("src/A.TS") and not single.matches(".ts") and not single.matches("a.tsx"), "single-dot claim")
    Assertion.eq((claim.specificity, single.specificity, Claim("src/**/*.inl", GLOB_STRENGTH).specificity, Claim("*.[ch]", GLOB_STRENGTH).specificity),
                 (5, 3, 9, 3), "specificity counts the literal characters")


def JT_specific_claim_wins() -> None:
    """
        Between equal-strength claims of the kinds of one language, the most specific pattern wins whatever the order
        of the kinds, and `[files] <glob> = <language>` still gives the first kind; between two languages the rules of
        plan 20 are unchanged (vanilla wins a tie; between two addons, the first registered).

        Returns
        ----------
        None
            Nothing.
    """
    source: KindSpec = KindSpec("ts:source", "ts", "source", (Claim("*.ts", GLOB_STRENGTH), Claim("*.mts", GLOB_STRENGTH)), package="other")
    declaration: KindSpec = KindSpec("ts:declaration", "ts", "declaration", (Claim("*.d.ts", GLOB_STRENGTH), Claim("*.d.mts", GLOB_STRENGTH)),
                                     package="other")
    for registry in (KindRegistry((*VANILLA_KINDS, source, declaration)), KindRegistry((*VANILLA_KINDS, declaration, source))):
        order: list[str] = list(registry.kinds)
        Assertion.eq(assign_kind("src/types.d.ts", registry=registry), "ts:declaration", f"declaration file with {order}")
        Assertion.eq(assign_kind("src/types.d.mts", registry=registry), "ts:declaration", f"module declaration file with {order}")
        Assertion.eq(assign_kind("src/main.ts", registry=registry), "ts:source", f"source file with {order}")
        Assertion.eq(assign_kind("src/main.mts", registry=registry), "ts:source", f"module source file with {order}")
    ordered: KindRegistry = KindRegistry((*VANILLA_KINDS, source, declaration))
    Assertion.eq(assign_kind("gen/x.d.ts", registry=ordered, files=(("gen/*", "ts"),)), "ts:source", "[files] language gives the first kind")
    Assertion.eq(assign_kind("gen/x.ts", registry=ordered, files=(("gen/*", "ts:declaration"),)), "ts:declaration", "[files] qualified kind")
    Assertion.eq(assign_kind("src/types.d.ts", registry=ordered, languages=("c",)), "other", "language not checked")
    other_addon: KindSpec = KindSpec("dts:file", "dts", "file", (Claim("*.d.ts", GLOB_STRENGTH),), package="another")
    plain: KindSpec = KindSpec("ts:source", "ts", "source", (Claim("*.ts", GLOB_STRENGTH),), package="other")
    Assertion.eq(assign_kind("x.d.ts", registry=KindRegistry((*VANILLA_KINDS, plain, other_addon))), "ts:source", "two addon languages: first registered")
    vanilla_like: KindSpec = KindSpec("cx:header", "cx", "header", (Claim("*.x.h", GLOB_STRENGTH),), package="other")
    Assertion.eq(assign_kind("a.x.h", registry=KindRegistry((*VANILLA_KINDS, vanilla_like))), "h", "vanilla still wins a tie against a more specific addon claim")


# ---------------------------------------------------------------------------
# [files] and checked languages
# ---------------------------------------------------------------------------

def JT_files_entries() -> None:
    """
        `[files]` entries are applied before the claims, first matching glob first: `<language>` gives the first kind
        of the language, `<language>:<kind>` that kind, an alias that kind, and `none` makes the file `other`; an
        unknown value falls back to the claims.

        Returns
        ----------
        None
            Nothing.
    """
    cases: list[tuple[str, tuple[tuple[str, str], ...], str]] = [
        ("src/a.inl", (("*.inl", "c:header"),), "h"),
        ("src/a.inl", (("*.inl", "c"),), "c"),
        ("build/rules.inc", (("*.inc", "make"),), "make"),
        ("build/rules.inc", (("*.inc", "make:makefile"),), "make"),
        ("gen/a.c", (("gen/*", "none"),), "other"),
        ("gen/sub/Makefile", (("gen/**", "none"),), "other"),
        ("src/a.c", (("*.c", "h"), ("*.c", "make")), "h"),
        ("src/a.c", (("*.h", "make"),), "c"),
        ("src/a.inl", (("*.inl", "nope"),), "other"),
        ("src/a.c", (("*.c", "nope"),), "c"),
    ]
    for path, files, kind in cases:
        Assertion.eq(assign_kind(path, files=files), kind, f"{path} with {files}")
    addon: KindRegistry = KindRegistry((*VANILLA_KINDS, ADDON_PYTHON))
    Assertion.eq(assign_kind("tools/build", registry=addon, files=(("tools/*", "py"),)), "py:source", "language of an addon")


def JT_unchecked_languages() -> None:
    """
        Only the checked languages take part: the files of the others are `other`, even through `[files]`.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq((assign_kind("Makefile", languages=("c",)), assign_kind("a.c", languages=("c",))), ("other", "c"), "make not checked")
    Assertion.eq((assign_kind("a.c", languages=("make",)), assign_kind("a.mk", languages=("make",))), ("other", "make"), "c not checked")
    Assertion.eq(assign_kind("a.inl", languages=("c",), files=(("*.inl", "make"),)), "other", "[files] naming an unchecked language")
    Assertion.eq(assign_kind("a.c", languages=()), "other", "no language checked")


def JT_project_assignment() -> None:
    """
        `build_project_context` assigns every file one kind and one language (plan 20, section 12): through the
        claims, `[files]` (`file_kinds`) and the checked languages (`checked`); `build_source_file` without a kind
        detects a vanilla one.

        Returns
        ----------
        None
            Nothing.
    """
    contents: dict[str, bytes] = {"src/a.c": b"int x;\n", "inc/a.h": b"", "Makefile": b"all:\n", "lib.mk": b"", "gen/b.inl": b"int y;\n", "README": b"hi\n"}
    project: ProjectContext = build_project_context(contents)
    Assertion.eq({path: (source.kind, source.language) for path, source in project.files.items()}, {
        "src/a.c": ("c", "c"), "inc/a.h": ("h", "c"), "Makefile": ("make", "make"), "lib.mk": ("make", "make"),
        "gen/b.inl": ("other", ""), "README": ("other", ""),
    }, "default assignment")
    mapped: ProjectContext = build_project_context(contents, file_kinds=(("*.inl", "c:header"), ("*.mk", "none")))
    Assertion.eq((mapped.files["gen/b.inl"].kind, mapped.files["gen/b.inl"].language, mapped.files["lib.mk"].kind), ("h", "c", "other"), "[files] entries")
    Assertion("gen/b.inl" in mapped.units and "lib.mk" in mapped.files, "[files] file not analysed as C, or none file dropped")
    c_only: ProjectContext = build_project_context(contents, checked=("c",))
    Assertion.eq((c_only.files["Makefile"].kind, c_only.files["Makefile"].language, c_only.files["src/a.c"].kind), ("other", "", "c"), "unchecked make")
    skipped: ProjectContext = build_project_context({"src/a.c": b"int x;\n"}, skipped={"big.c": "too large"})
    Assertion.eq((skipped.files["big.c"].kind, skipped.files["big.c"].language), ("c", "c"), "skipped file keeps its kind")
    Assertion.eq((build_source_file("Makefile", b"").kind, build_source_file("Makefile", b"").language), ("make", "make"), "build_source_file default")
    Assertion.eq(build_source_file("x.inl", b"", kind="h", language="c").language, "c", "build_source_file with a kind")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/languages/kinds.py:assign_kind and of the assignment by build_project_context (plan 20, 3.3).
JTT_JCCS_LANG_Assign: JarTest = JarTest()
JTT_JCCS_LANG_Assign.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_LANG_Assign.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_LANG_Assign))
