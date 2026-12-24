import json
import random
import re
from collections import Counter
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any

from sources.analysis.project import ProjectContext, build_project_context
from sources.configs.project import ProjectConfig
from sources.engine.plan import ActivePlan, build_plan
from sources.engine.runner import run_plan
from sources.enums import ExampleKind, FixApplicability
from sources.fixers.engine import FixOptions, FixOutcome, _same_program, fix_project
from sources.fixers.layout_set import layout_fixer_names, layout_plan
from sources.subcommands.format.handler import FORMAT_MAX_PASSES
from sources.rules.catalog import RuleCatalog
from sources.rules.definition import RuleDefinition


# Folder of the saved failing variants (plan 31, FIXQ-02): one folder per case, its files under `files/` and `case.json`.
CASES_DIRECTORY: Path = Path(__file__).resolve().parent / "fuzz_cases"

# Mutations of a variant, in the order they are drawn from.
MUTATIONS: tuple[str, ...] = ("trailing", "blank", "indent", "comment", "brace", "spaces")

# Comment inserted by the "comment" mutation, by language.
COMMENTS: Mapping[str, str] = MappingProxyType({"c": "/* fuzz */", "cpp": "// fuzz", "typescript": "// fuzz", "python": "# fuzz"})

# Mode of `jccs format` (plan 34, EDIT-04): the safe layout fixes only, until none applies.
FORMAT_MODE: str = "format"

# Fix modes of a variant: the applicability levels of each.
MODES: Mapping[str, frozenset[FixApplicability]] = MappingProxyType({
    "safe": frozenset({FixApplicability.SAFE}),
    "unsafe": frozenset({FixApplicability.SAFE, FixApplicability.UNSAFE}),
})


@dataclass(frozen=True, slots=True)
class FuzzTarget:
    """
        A rule whose bad examples are fuzzed, with how its files are analysed.
        (dataclass)

        Attributes
        ----------
        rule : RuleDefinition
            The rule.
        catalog : RuleCatalog
            The catalog of its package (its plan, and the default plan of the language).
        addon : str
            Addon of the rule ("" for a built-in rule).
        analysis : Mapping[str, Any] | None
            Keyword arguments of `build_project_context` and `fix_project(analysis=)` (None: vanilla).
    """

    rule: RuleDefinition
    catalog: RuleCatalog
    addon: str
    analysis: Mapping[str, Any] | None


def builtin_targets() -> list[FuzzTarget]:
    """
        The built-in rules with a fix.

        Returns
        ----------
        list[FuzzTarget]
            The targets, by rule ID.
    """
    catalog: RuleCatalog = RuleCatalog.load()
    return [FuzzTarget(rule, catalog, "", None) for rule in sorted(catalog.rules.values(), key=lambda item: item.id) if _fixable(rule)]


def addon_targets(name: str) -> list[FuzzTarget]:
    """
        The rules of an official addon with a fix (`addons/jccs-<name>`), read as `jccs addons --test` reads them.

        Parameters
        ----------
        name : str
            Addon name.

        Returns
        ----------
        list[FuzzTarget]
            The targets, by rule ID.
    """
    from jccs_api._rulesets import package_catalog
    from sources.addons.testing import fixture_addon_set

    addons: Any = fixture_addon_set(name)
    addon: Any = next(item for item in addons if item.name == name)
    catalog: RuleCatalog = package_catalog(addon.manifest, addons)
    settings: Mapping[str, Mapping[str, Any]] = MappingProxyType({
        item.name: MappingProxyType({key.name: key.default for key in item.manifest.config}) for item in addons
    })
    analysis: Mapping[str, Any] = MappingProxyType({"languages": addons.languages, "addon_settings": settings})
    return [FuzzTarget(rule, catalog, name, analysis) for rule in sorted(catalog.rules.values(), key=lambda item: item.id) if _fixable(rule)]


def _fixable(rule: RuleDefinition) -> bool:
    """
        Whether a rule has a check with a fix and a bad example.

        Parameters
        ----------
        rule : RuleDefinition
            The rule.

        Returns
        ----------
        bool
            True when it can be fuzzed.
    """
    return any(check.fix_kind for check in rule.checks) and any(example.kind is ExampleKind.BAD for example in rule.examples)


def plan_of(target: FuzzTarget, scope: str) -> ActivePlan:
    """
        The plan of a variant: the rule alone ("rule"), or every rule of its ruleset and language ("all"), so that a
        fix that creates a finding of another rule of the set is seen.

        Parameters
        ----------
        target : FuzzTarget
            The target.
        scope : str
            "rule" or "all".

        Returns
        ----------
        ActivePlan
            The plan.
    """
    if scope == "rule":
        return build_plan(target.catalog, ProjectConfig(), only=(target.rule.id,))
    rule: RuleDefinition = target.rule
    siblings: tuple[str, ...] = tuple(sorted(item.id for item in target.catalog.rules.values() if item.ruleset == rule.ruleset and item.language == rule.language))
    return build_plan(target.catalog, ProjectConfig(), only=siblings or (rule.id,))


def examples(target: FuzzTarget) -> Iterator[dict[str, bytes]]:
    """
        Files of each bad example of a target.

        Parameters
        ----------
        target : FuzzTarget
            The target.

        Returns
        ----------
        Iterator[dict[str, bytes]]
            Contents by path, one mapping per bad example.
    """
    for example in target.rule.examples:
        if example.kind is ExampleKind.BAD:
            yield {file.path: file.content for file in example.files}


def mutate(contents: Mapping[str, bytes], language: str, seed: int) -> dict[str, bytes]:
    """
        A variant of some files: one to three seeded layout mutations per file (trailing spaces, blank lines, indentation,
        comment lines, brace placement for the C family, doubled spaces). Tokens may change where a mutation lands in a
        string: the checks compare the variant with its own fixed contents, never with the example.

        Parameters
        ----------
        contents : Mapping[str, bytes]
            The files.
        language : str
            Language of the rule ("c", "cpp", "python", "typescript").
        seed : int
            Seed of the mutations.

        Returns
        ----------
        dict[str, bytes]
            The mutated files.
    """
    chance: random.Random = random.Random(seed)
    mutated: dict[str, bytes] = {}
    for path in sorted(contents):
        try:
            text: str = contents[path].decode("utf-8")
        except UnicodeDecodeError:
            mutated[path] = contents[path]
            continue
        lines: list[str] = text.split("\n")
        for _ in range(chance.randint(1, 3)):
            if not lines:
                break
            kind: str = chance.choice(MUTATIONS)
            index: int = chance.randrange(len(lines))
            line: str = lines[index]
            if kind == "trailing":
                lines[index] = line + chance.choice((" ", "  ", "\t", " \t"))
            elif kind == "blank":
                lines.insert(index, "")
            elif kind == "indent" and line.strip():
                stripped: str = line.lstrip(" \t")
                lines[index] = chance.choice(("\t", "  ", "    ", "")) + line[:len(line) - len(stripped)] + stripped
            elif kind == "comment":
                marker: str = COMMENTS.get(language, "# fuzz")
                lines.insert(index, line[:len(line) - len(line.lstrip(" \t"))] + marker)
            elif kind == "brace" and language in ("c", "cpp", "typescript"):
                if line.rstrip().endswith("{") and line.strip() != "{":
                    indent: str = line[:len(line) - len(line.lstrip(" \t"))]
                    lines[index] = line.rstrip()[:-1].rstrip()
                    lines.insert(index + 1, indent + "{")
                elif line.strip() == "{" and index > 0:
                    lines[index - 1] = lines[index - 1].rstrip() + " {"
                    del lines[index]
            elif kind == "spaces":
                positions: list[int] = [match.start() for match in re.finditer(r"(?<=\S) (?=\S)", line)]
                if positions:
                    at: int = chance.choice(positions)
                    lines[index] = line[:at] + "  " + line[at:]
        mutated[path] = "\n".join(lines).encode("utf-8")
    return mutated


def _findings(plan: ActivePlan, contents: Mapping[str, bytes], analysis: Mapping[str, Any] | None) -> Counter[str]:
    """
        Findings (not review items) of each rule on some files.

        Parameters
        ----------
        plan : ActivePlan
            The plan.
        contents : Mapping[str, bytes]
            The files.
        analysis : Mapping[str, Any] | None
            How the files are analysed.

        Returns
        ----------
        Counter[str]
            Count by rule ID.
    """
    project: ProjectContext = build_project_context(dict(contents), **(analysis or {}))
    return Counter(item.rule_id for item in run_plan(plan, project).diagnostics if not item.review)


def check_variant(plan: ActivePlan, contents: Mapping[str, bytes], analysis: Mapping[str, Any] | None, mode: str) -> list[str]:
    """
        The five checks of plan 31 (FIXQ-02) on one variant: no crash, a fixpoint, idempotence, the same program with
        safe fixes only, and no rule with more findings after the fix than before.

        Parameters
        ----------
        plan : ActivePlan
            The plan.
        contents : Mapping[str, bytes]
            The variant.
        analysis : Mapping[str, Any] | None
            How the files are analysed.
        mode : str
            "safe" or "unsafe" (MODES).

        Returns
        ----------
        list[str]
            Problems found (empty when the variant passes).
    """
    if mode == FORMAT_MODE:
        return check_format_variant(plan, contents, analysis)
    options: FixOptions = FixOptions(applicability=MODES[mode])
    try:
        outcome: FixOutcome = fix_project(plan, dict(contents), options=options, analysis=analysis)
        problems: list[str] = []
        if not outcome.converged:
            problems.append(f"no fixpoint after {outcome.passes} passes")
        fixed: dict[str, bytes] = dict(outcome.contents)
        again: FixOutcome = fix_project(plan, fixed, options=options, analysis=analysis)
        problems.extend(f"not idempotent: fixing {file.path} again changes it" for file in again.files if file.changed)
        if mode == "safe":
            problems.extend(_program_problems(outcome, contents, analysis))
        before: Counter[str] = _findings(plan, contents, analysis)
        after: Counter[str] = _findings(plan, fixed, analysis)
        problems.extend(f"rule {rule} has {after[rule]} finding(s) after the fix, {before[rule]} before" for rule in sorted(after) if after[rule] > before[rule])
        return problems
    except Exception as error:  # noqa: BLE001 - a crash of the engine or of a fixer is the finding
        return [f"crash: {type(error).__name__}: {error}"]


def check_format_variant(plan: ActivePlan, contents: Mapping[str, bytes], analysis: Mapping[str, Any] | None) -> list[str]:
    """
        The checks of `jccs format` on one variant (plan 34, EDIT-04): the safe layout fixes of the plan reach a
        fixpoint, a second format changes nothing (idempotence, so no fixable layout finding is left), and the language
        verifier accepts the change with the proofs of the layout fixes only.

        Parameters
        ----------
        plan : ActivePlan
            The plan (reduced to its layout checks here).
        contents : Mapping[str, bytes]
            The variant.
        analysis : Mapping[str, Any] | None
            How the files are analysed.

        Returns
        ----------
        list[str]
            Problems found (empty when the variant passes, or when the plan has no layout check).
    """
    layout: ActivePlan = layout_plan(plan, layout_fixer_names(plan.fixers))
    if not layout.rules and not layout.dormant:
        return []
    options: FixOptions = FixOptions(max_passes=FORMAT_MAX_PASSES)
    try:
        outcome: FixOutcome = fix_project(layout, dict(contents), options=options, analysis=analysis)
        problems: list[str] = []
        if not outcome.converged:
            problems.append(f"format: no fixpoint after {outcome.passes} passes")
        again: FixOutcome = fix_project(layout, dict(outcome.contents), options=options, analysis=analysis)
        problems.extend(f"format: not idempotent: formatting {file.path} again changes it" for file in again.files if file.changed)
        problems.extend(f"format: {problem}" for problem in _program_problems(outcome, contents, analysis))
        return problems
    except Exception as error:  # noqa: BLE001 - a crash of the engine or of a fixer is the finding
        return [f"format: crash: {type(error).__name__}: {error}"]


def _program_problems(outcome: FixOutcome, contents: Mapping[str, bytes], analysis: Mapping[str, Any] | None) -> list[str]:
    """
        `Verifier.same_program` (with the named proofs of the applied fixes) between each file of a variant and its
        fixed content, for a run of safe fixes.

        Parameters
        ----------
        outcome : FixOutcome
            The fix run.
        contents : Mapping[str, bytes]
            The variant.
        analysis : Mapping[str, Any] | None
            How the files are analysed.

        Returns
        ----------
        list[str]
            Problems found.
    """
    changed: list[Any] = [file for file in outcome.files if file.changed]
    if not changed:
        return []
    before: ProjectContext = build_project_context(dict(contents), **(analysis or {}))
    after: ProjectContext = build_project_context(dict(outcome.contents), **(analysis or {}))
    problems: list[str] = []
    for file in changed:
        source: Any = before.files.get(file.path)
        frontend: Any = before.frontend(source.language) if source is not None else None
        verifier: Any = frontend.verifier() if frontend is not None else None
        old: Any = before.language_unit(file.path)
        new: Any = after.language_unit(file.path)
        if verifier is None or old is None or new is None:
            continue
        proofs: frozenset[str] = frozenset(name for fix in file.applied for name in fix.proofs)
        reason: str | None = _same_program(verifier, old, new, proofs)
        if reason is not None:
            problems.append(f"safe fixes changed the program of {file.path}: {reason}")
    return problems


def save_case(target: FuzzTarget, scope: str, mode: str, seed: int, contents: Mapping[str, bytes], problems: list[str],
              directory: Path = CASES_DIRECTORY) -> Path:
    """
        Save a failing variant as a case replayed by `JT_FIXERS_JCCS_Fuzz`.

        Parameters
        ----------
        target : FuzzTarget
            The target.
        scope : str
            "rule" or "all".
        mode : str
            "safe" or "unsafe".
        seed : int
            The seed of the variant.
        contents : Mapping[str, bytes]
            The variant.
        problems : list[str]
            What failed.
        directory : Path
            Folder of the cases.

        Returns
        ----------
        Path
            The case folder.
    """
    name: str = re.sub(r"[^A-Za-z0-9_.-]+", "_", f"{target.rule.id}-{scope}-{mode}-{seed}")
    folder: Path = directory / name
    for path, content in contents.items():
        (folder / "files" / path).parent.mkdir(parents=True, exist_ok=True)
        (folder / "files" / path).write_bytes(content)
    case: dict[str, Any] = {"rule": target.rule.id, "addon": target.addon, "scope": scope, "mode": mode, "seed": seed, "problems": problems}
    (folder / "case.json").write_text(json.dumps(case, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return folder


def load_case(folder: Path) -> tuple[dict[str, Any], dict[str, bytes]]:
    """
        Read a saved case.

        Parameters
        ----------
        folder : Path
            The case folder.

        Returns
        ----------
        tuple[dict[str, Any], dict[str, bytes]]
            Its `case.json` and its files.
    """
    case: dict[str, Any] = json.loads((folder / "case.json").read_text(encoding="utf-8"))
    files: dict[str, bytes] = {path.relative_to(folder / "files").as_posix(): path.read_bytes() for path in sorted((folder / "files").rglob("*")) if path.is_file()}
    return case, files


def target_of(case: Mapping[str, Any]) -> FuzzTarget:
    """
        The target of a saved case.

        Parameters
        ----------
        case : Mapping[str, Any]
            Its `case.json`.

        Returns
        ----------
        FuzzTarget
            The target.

        Raises
        ----------
        LookupError
            The rule no longer exists or no longer has a fix.
    """
    targets: list[FuzzTarget] = addon_targets(case["addon"]) if case["addon"] else builtin_targets()
    for target in targets:
        if target.rule.id == case["rule"]:
            return target
    raise LookupError(f"rule {case['rule']} has no fix any more")
