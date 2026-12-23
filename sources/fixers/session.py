import difflib
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from sources.analysis.source import SourceFile
from sources.constants import ANSWER_NO, ANSWER_YES, FIX_CONTEXT_LINES, TAB_MARK
from sources.engine.api import CheckReport
from sources.engine.plan import ActivePlan
from sources.enums import FixApplicability, FixDecision, FixItemState
from sources.fixers.conflicts import apply_edits
from sources.fixers.diff import file_lines, project_diff
from sources.fixers.engine import FileFixResult, FixOptions, analysis_of
from sources.fixers.interactive import FixKey, InteractiveOutcome, fix_key, fix_project_interactive
from sources.fixers.model import Fix


# Reason given to an accepted fix that a fix of higher priority overlaps (plan 07 section 5, ui/10 E59).
LEFT_OUT_REASON: str = "left out: it overlaps a fix of higher priority; fix again after this run to apply it"

# Prefix of the last key field of a fix the verification refused alone (it is never asked, so it has no line text).
REJECTED_KEY_PREFIX: str = "\0rejected:"


@dataclass(frozen=True, slots=True)
class FixItem:
    """
        One fix of a fix session, with its state (ui/04 section 7.1).
        (dataclass)

        Attributes
        ----------
        key : FixKey
            Identity of the fix across passes and rebuilds (`fix_key`).
        path : str
            File of the fix.
        fix : Fix
            The fix.
        state : FixItemState
            pending, accepted, skipped or rejected.
        pass_number : int
            Pass that found it (1 for the analysed text; later passes follow accepted fixes).
        line : int
            Line of its diagnostic.
        column : int
            Column of its diagnostic.
        code : str
            Display code of its diagnostic (`C-L3`).
        message : str
            Message of its diagnostic.
        hunk : tuple[str, ...]
            Unified diff lines of the fix alone against the text before it (empty when unknown).
        reason : str | None
            Why it was rejected.
    """

    key: FixKey
    path: str
    fix: Fix
    state: FixItemState
    pass_number: int
    line: int
    column: int
    code: str
    message: str
    hunk: tuple[str, ...] = ()
    reason: str | None = None

    @property
    def offset(self) -> int:
        """
            Offset of the first edit of the fix, in the text of its pass.

            Returns
            ----------
            int
                The offset.
        """
        return self.fix.start

    @property
    def unsafe(self) -> bool:
        """
            Whether the fix is unsafe (`--unsafe-fixes`: it may change tokens; plan 31, FIXQ-03).

            Returns
            ----------
            bool
                True for an unsafe fix.
        """
        return self.fix.applicability is FixApplicability.UNSAFE


@dataclass(frozen=True, slots=True)
class FileFixes:
    """
        Items of one file of a fix session, and its content once the accepted fixes are applied.
        (dataclass)

        Attributes
        ----------
        path : str
            The file.
        original : bytes
            Content the session read.
        fixed : bytes
            Content with the accepted fixes applied and verified.
        items : tuple[FixItem, ...]
            Items, pass by pass, in offset order.
    """

    path: str
    original: bytes
    fixed: bytes
    items: tuple[FixItem, ...]

    @property
    def changed(self) -> bool:
        """
            Whether applying the session rewrites the file.

            Returns
            ----------
            bool
                True when the accepted fixes change the content.
        """
        return self.original != self.fixed


@dataclass(frozen=True, slots=True)
class FixDecisions:
    """
        Decisions of a fix session, frozen so that a worker computes with a stable copy: explicit decisions by key,
        then a decision per file (`a`, `z`: later passes included), then one for every file (`A`, `Z`). An unsafe fix
        is accepted by an explicit decision only (`decision_for`; plan 31, FIXQ-03).
        (dataclass)

        Attributes
        ----------
        explicit : Mapping[FixKey, FixDecision]
            Decisions taken on one item.
        files : Mapping[str, FixDecision]
            Decision for the undecided items of a file.
        default : FixDecision | None
            Decision for the undecided items of every file.
        unsafe : bool
            Whether the session lists the unsafe fixes too (`--unsafe-fixes`).
    """

    explicit: Mapping[FixKey, FixDecision] = field(default_factory=lambda: MappingProxyType({}))
    files: Mapping[str, FixDecision] = field(default_factory=lambda: MappingProxyType({}))
    default: FixDecision | None = None
    unsafe: bool = False

    def decision(self, key: FixKey) -> FixDecision:
        """
            Decision of one fix.

            Parameters
            ----------
            key : FixKey
                The fix.

            Returns
            ----------
            FixDecision
                Its decision (pending when nothing applies).
        """
        if key in self.explicit:
            return self.explicit[key]
        if key[0] in self.files:
            return self.files[key[0]]
        return self.default or FixDecision.PENDING

    def decision_for(self, fix: Fix, key: FixKey) -> FixDecision:
        """
            Decision of one fix, knowing the fix: an unsafe fix without an explicit decision is skipped, so `a` and `A`
            never accept it (plan 31, FIXQ-03).

            Parameters
            ----------
            fix : Fix
                The fix.
            key : FixKey
                Its key (`fix_key`).

            Returns
            ----------
            FixDecision
                Its decision.
        """
        if key not in self.explicit and fix.applicability is FixApplicability.UNSAFE:
            return FixDecision.SKIPPED
        return self.decision(key)

    def answer(self, fix: Fix, source: SourceFile, others: Mapping[str, SourceFile] | None = None) -> str:
        """
            The selection entry point of `check --interactive` (plan 17 UI-09): the answer of the accepted set to the
            question about one fix (`y` when accepted; `n` otherwise, so a pending fix is not written).

            Parameters
            ----------
            fix : Fix
                The fix.
            source : SourceFile
                Its file, as the fix was proposed for it.
            others : Mapping[str, SourceFile] | None
                The other files of a multi-file fix (unused: the key names the fix).

            Returns
            ----------
            str
                ANSWER_YES or ANSWER_NO.
        """
        return ANSWER_YES if self.decision_for(fix, fix_key(fix, source)) is FixDecision.ACCEPTED else ANSWER_NO

    @property
    def accept_everything(self) -> bool:
        """
            Whether every fix is accepted (then the session writes what `check --fix` writes). Never with the unsafe
            fixes: each one is accepted on its own, so the session asks for every fix when it writes.

            Returns
            ----------
            bool
                True for `A` without any other decision.
        """
        return (not self.unsafe and self.default is FixDecision.ACCEPTED and all(value is FixDecision.ACCEPTED for value in self.explicit.values())
                and all(value is FixDecision.ACCEPTED for value in self.files.values()))


def accept_all() -> FixDecisions:
    """
        Decisions that accept every fix (Fix all safe, `check --fix`).

        Returns
        ----------
        FixDecisions
            The decisions.
    """
    return FixDecisions(default=FixDecision.ACCEPTED)


def _hunk(before: str, after: str) -> list[str]:
    """
        Unified diff lines of a text change, without the file header lines; tabs are shown with TAB_MARK.

        Parameters
        ----------
        before : str
            Text before.
        after : str
            Text after.

        Returns
        ----------
        list[str]
            The hunk lines.
    """
    lines: list[str] = []
    for line in difflib.unified_diff(file_lines(before), file_lines(after), n=FIX_CONTEXT_LINES):
        if line.startswith(("---", "+++")):
            continue
        lines.append(line.rstrip("\r\n").replace("\t", TAB_MARK))
    return lines


def fix_lines(fix: Fix, source: SourceFile, others: Mapping[str, SourceFile] | None = None) -> tuple[str, ...]:
    """
        Unified diff lines of one fix alone against a text (plan 07 section 12.2), without the file header lines;
        tabs are shown with TAB_MARK. A multi-file fix (plan 28, C6) shows every file it edits, each after its
        `--- a/<path>` and `+++ b/<path>` lines, the file of the diagnostic first.

        Parameters
        ----------
        fix : Fix
            The fix.
        source : SourceFile
            Its file, as the fix was proposed for it.
        others : Mapping[str, SourceFile] | None
            The other files of a multi-file fix, as the fix was proposed for them.

        Returns
        ----------
        tuple[str, ...]
            The hunk lines.
    """
    if not fix.multi_file:
        return tuple(_hunk(source.text, apply_edits(source.text, fix.edits)))
    lines: list[str] = []
    files: dict[str, SourceFile] = {fix.path: source, **dict(others or {})}
    for path in fix.paths:
        if path not in files:
            continue
        lines.extend((f"--- a/{path}", f"+++ b/{path}"))
        lines.extend(_hunk(files[path].text, apply_edits(files[path].text, fix.edits_for(path))))
    return tuple(lines)


def _rejected_key(fix: Fix) -> FixKey:
    """
        Key of a fix the verification refused alone (never asked, so its line text is unknown).

        Parameters
        ----------
        fix : Fix
            The fix.

        Returns
        ----------
        FixKey
            The key.
    """
    location = fix.diagnostic.location
    return fix.path, fix.rule_id, fix.check_id or "", fix.diagnostic.message, f"{REJECTED_KEY_PREFIX}{location.line}:{location.column}"


def compute_fixes(plan: ActivePlan, contents: Mapping[str, bytes], decisions: FixDecisions, *,
                  targets: Iterable[str] | None = None, skipped: Mapping[str, str] | None = None, root: str = ".",
                  progress: Callable[[str], None] | None = None, analysis: Mapping[str, Any] | None = None,
                  unsafe: bool = False, changed_lines: Mapping[str, frozenset[int] | None] | None = None) -> dict[str, FileFixes]:
    """
        Items of a fix session under some decisions: the interactive session of `check -i`
        (`fix_project_interactive`) answered by the decisions instead of the terminal, recording every question.
        Pass-1 candidates are the safe fixes (and the unsafe ones with `unsafe`) that pass the verification alone;
        accepted fixes are applied together with verification, and the fixes that the new text enables (later passes)
        are added. Nothing is written.

        Parameters
        ----------
        plan : ActivePlan
            Active rules.
        contents : Mapping[str, bytes]
            Content of every file of the project.
        decisions : FixDecisions
            Decisions to answer with.
        targets : Iterable[str] | None
            Files to fix (None: every file).
        skipped : Mapping[str, str] | None
            Files listed without content.
        root : str
            Display name of the project root.
        progress : Callable[[str], None] | None
            Called with the path of each file when its first question comes.
        analysis : Mapping[str, Any] | None
            How the files are analysed (`sources.fixers.engine.analysis_of` of the check run); None: vanilla.
        unsafe : bool
            Whether the unsafe fixes are candidates too (each one skipped until it is accepted on its own,
            `FixDecisions.decision_for`; plan 31, FIXQ-03).
        changed_lines : Mapping[str, frozenset[int] | None] | None
            Only the fixes inside these lines are candidates, in one pass (`FixOptions.changed_lines`; plan 37,
            HARDEN-41), or None for every line.

        Returns
        ----------
        dict[str, FileFixes]
            Items by file (files with at least one item), in path order.
    """
    asked: dict[str, list[tuple[Fix, FixKey, int, tuple[str, ...]]]] = {}
    texts: dict[str, bytes] = {}
    passes: dict[str, int] = {}

    def ask(fix: Fix, source: SourceFile, others: Mapping[str, SourceFile] | None = None) -> str:
        """
            Record one question and answer it from the decisions.

            Parameters
            ----------
            fix : Fix
                The fix.
            source : SourceFile
                Its file, as it is in this pass.
            others : Mapping[str, SourceFile] | None
                The other files of a multi-file fix.

            Returns
            ----------
            str
                The answer.
        """
        if fix.path not in passes and progress is not None:
            progress(fix.path)
        if texts.get(fix.path) != source.raw:
            texts[fix.path] = source.raw
            passes[fix.path] = passes.get(fix.path, 0) + 1
        key: FixKey = fix_key(fix, source)
        asked.setdefault(fix.path, []).append((fix, key, passes[fix.path], fix_lines(fix, source, others)))
        return ANSWER_YES if decisions.decision_for(fix, key) is FixDecision.ACCEPTED else ANSWER_NO

    levels: frozenset[FixApplicability] = frozenset({FixApplicability.SAFE, FixApplicability.UNSAFE}) if unsafe else frozenset({FixApplicability.SAFE})
    options: FixOptions = FixOptions(applicability=levels)
    if changed_lines is not None:
        options = FixOptions(applicability=levels, max_passes=1, max_multi_file_passes=1, changed_lines=changed_lines)
    session: InteractiveOutcome = fix_project_interactive(plan, contents, ask, targets=targets, skipped=skipped, root=root, analysis=analysis,
                                                           options=options)
    results: dict[str, FileFixResult] = {file.path: file for file in session.outcome.files}
    files: dict[str, FileFixes] = {}
    for path in sorted(set(asked) | set(results)):
        result: FileFixResult | None = results.get(path)
        applied: set[Fix] = set(result.applied) if result is not None else set()
        refused: dict[Fix, str] = {item.fix: item.reason for item in result.rejected} if result is not None else {}
        items: list[FixItem] = []
        seen: set[FixKey] = set()
        for fix, key, number, hunk in asked.get(path, []):
            decision: FixDecision = decisions.decision_for(fix, key)
            state: FixItemState = FixItemState.PENDING
            reason: str | None = None
            if decision is FixDecision.ACCEPTED:
                state = FixItemState.ACCEPTED if fix in applied else FixItemState.REJECTED
                reason = None if fix in applied else refused.get(fix, LEFT_OUT_REASON)
            elif decision is FixDecision.SKIPPED:
                state = FixItemState.SKIPPED
            location = fix.diagnostic.location
            seen.add(key)
            items.append(FixItem(key, path, fix, state, number, location.line, location.column, fix.diagnostic.code,
                                 fix.diagnostic.message, hunk, reason))
        asked_fixes: set[Fix] = {fix for fix, _, _, _ in asked.get(path, [])}
        for fix, reason in refused.items():
            key = _rejected_key(fix)
            if fix in asked_fixes or key in seen:
                continue
            seen.add(key)
            location = fix.diagnostic.location
            items.append(FixItem(key, path, fix, FixItemState.REJECTED, 1, location.line, location.column,
                                 fix.diagnostic.code, fix.diagnostic.message, (), reason))
        items.sort(key=lambda item: (item.pass_number, item.line, item.column))
        original: bytes = contents.get(path, b"")
        files[path] = FileFixes(path, original, session.outcome.contents.get(path, original), tuple(items))
    return files


class FixSession:
    """
        The fix session shared by `check -i` and `jccs ui` (plan 07 section 12.6, FIX-11; ui/04 section 7.1): the safe
        fixes of the analysed files (and the unsafe ones with `unsafe`, plan 31), a decision per fix that can be changed
        at any time, and the content each file gets with the accepted fixes. Building and recomputing run the pipeline (call them in a worker); deciding
        only records the decision, then `compute` gives the new items of the files to recompute. Writing goes
        through `run_fixes(..., ask=decisions().answer)`, the selection entry point of `check --interactive`.

        Attributes
        ----------
        plan : ActivePlan
            Active rules of the report.
        contents : Mapping[str, bytes]
            Content of every file of the report.
        skipped : Mapping[str, str]
            Files listed without content.
        root : str
            Display name of the project root.
        analysis : Mapping[str, Any] | None
            How the files are analysed (languages and settings of the addons of the check run).
        targets : tuple[str, ...]
            Analysed files (the run scope).
        files : dict[str, FileFixes]
            Items by file, in path order.
        explicit : dict[FixKey, FixDecision]
            Decisions taken on one item.
        file_defaults : dict[str, FixDecision]
            Decisions of `a` and `z` (later passes included).
        default : FixDecision | None
            Decision of `A` and `Z`.
        unsafe : bool
            Whether the unsafe fixes are listed too (each one skipped until accepted on its own; plan 31, FIXQ-03).
    """

    def __init__(self, plan: ActivePlan, contents: Mapping[str, bytes], *, targets: Iterable[str],
                 skipped: Mapping[str, str] | None = None, root: str = ".", analysis: Mapping[str, Any] | None = None,
                 unsafe: bool = False) -> None:
        """
            Create an empty session (see `build`).

            Parameters
            ----------
            plan : ActivePlan
                Active rules.
            contents : Mapping[str, bytes]
                Content of every file.
            targets : Iterable[str]
                Analysed files.
            skipped : Mapping[str, str] | None
                Files listed without content.
            root : str
                Display name of the project root.
            analysis : Mapping[str, Any] | None
                How the files are analysed (`analysis_of` of the check run); None: vanilla.
            unsafe : bool
                Whether the unsafe fixes are listed too.

            Returns
            ----------
            None
                Nothing.
        """
        self.unsafe: bool = unsafe
        self.plan: ActivePlan = plan
        self.contents: Mapping[str, bytes] = MappingProxyType(dict(contents))
        self.skipped: Mapping[str, str] = MappingProxyType(dict(skipped or {}))
        self.root: str = root
        self.analysis: Mapping[str, Any] | None = analysis
        self.targets: tuple[str, ...] = tuple(sorted(set(targets)))
        self.files: dict[str, FileFixes] = {}
        self.explicit: dict[FixKey, FixDecision] = {}
        self.file_defaults: dict[str, FixDecision] = {}
        self.default: FixDecision | None = None

    @classmethod
    def from_report(cls, report: CheckReport, targets: Iterable[str] | None = None, unsafe: bool = False) -> "FixSession":
        """
            Empty session over the analysed files of a report (the run scope, plan 07 section 11).

            Parameters
            ----------
            report : CheckReport
                Report as analysed (every severity).
            targets : Iterable[str] | None
                Files to restrict the session to (default: every analysed file).
            unsafe : bool
                Whether the unsafe fixes are listed too.

            Returns
            ----------
            FixSession
                The session, without items.
        """
        files = report.project.files
        contents: dict[str, bytes] = {path: source.raw for path, source in files.items() if source.skipped is None}
        skipped: dict[str, str] = {path: source.skipped for path, source in files.items() if source.skipped is not None}
        analysed: list[str] = list(report.result.files_analyzed)
        if targets is not None:
            wanted: set[str] = set(targets)
            analysed = [path for path in analysed if path in wanted]
        return cls(report.plan, contents, targets=analysed, skipped=skipped, root=report.project.root, analysis=analysis_of(report), unsafe=unsafe)

    @classmethod
    def build(cls, report: CheckReport, *, targets: Iterable[str] | None = None, decisions: FixDecisions | None = None,
              progress: Callable[[str], None] | None = None, unsafe: bool = False) -> "FixSession":
        """
            Build a session from a report: pass-1 candidates of every analysed file, and the later passes that the
            given decisions enable (a rebuild keeps the decisions by FixKey, ui/04 UIK-23).

            Parameters
            ----------
            report : CheckReport
                Report as analysed.
            targets : Iterable[str] | None
                Files to restrict the session to.
            decisions : FixDecisions | None
                Decisions to keep.
            progress : Callable[[str], None] | None
                Called with the path of each file with fixes.
            unsafe : bool
                Whether the unsafe fixes are listed too.

            Returns
            ----------
            FixSession
                The session.
        """
        session: FixSession = cls.from_report(report, targets, unsafe)
        if decisions is not None:
            session.restore(decisions)
        session.files = session.compute(None, session.decisions(), progress=progress)
        return session

    def restore(self, decisions: FixDecisions) -> None:
        """
            Take the decisions of another session.

            Parameters
            ----------
            decisions : FixDecisions
                The decisions.

            Returns
            ----------
            None
                Nothing.
        """
        self.explicit = dict(decisions.explicit)
        self.file_defaults = dict(decisions.files)
        self.default = decisions.default

    def decisions(self) -> FixDecisions:
        """
            Frozen copy of the decisions (for a worker, and for `run_fixes(..., ask=)`).

            Returns
            ----------
            FixDecisions
                The decisions.
        """
        return FixDecisions(MappingProxyType(dict(self.explicit)), MappingProxyType(dict(self.file_defaults)), self.default, self.unsafe)

    def compute(self, paths: Iterable[str] | None, decisions: FixDecisions,
                progress: Callable[[str], None] | None = None, changed_lines: Mapping[str, frozenset[int] | None] | None = None) -> dict[str, FileFixes]:
        """
            Items of some files under some decisions, from the original contents (a decision change recomputes its
            file from the start, ui/04 section 7.1), with the files multi-file fixes link to them (`linked`). Pure: the
            session is not changed; `update` stores the result.

            Parameters
            ----------
            paths : Iterable[str] | None
                Files to compute (None: every analysed file).
            decisions : FixDecisions
                The decisions.
            progress : Callable[[str], None] | None
                Called with the path of each file with fixes.
            changed_lines : Mapping[str, frozenset[int] | None] | None
                Lines the candidate fixes stay in (`compute_fixes`), or None.

            Returns
            ----------
            dict[str, FileFixes]
                Items by file.
        """
        wanted: set[str] | None = None if paths is None else self.linked(paths)
        targets: list[str] = list(self.targets) if wanted is None else [path for path in self.targets if path in wanted]
        if not targets:
            return {}
        return compute_fixes(self.plan, self.contents, decisions, targets=targets, skipped=self.skipped, root=self.root, progress=progress, analysis=self.analysis,
                             unsafe=self.unsafe, changed_lines=changed_lines)

    def linked(self, paths: Iterable[str]) -> set[str]:
        """
            Files to recompute with some files (plan 28, C6): the files themselves and, transitively, every file that
            a multi-file fix of the session edits together with one of them (a decision on such a fix changes all
            its files; a file it edits starts from the content the fix gives).

            Parameters
            ----------
            paths : Iterable[str]
                The files.

            Returns
            ----------
            set[str]
                The files and their linked files.
        """
        groups: list[set[str]] = [set(item.fix.paths) for item in self.items() if item.fix.multi_file]
        found: set[str] = set(paths)
        grown: bool = True
        while grown:
            grown = False
            for group in groups:
                if group & found and not group <= found:
                    found |= group
                    grown = True
        return found

    def update(self, files: Mapping[str, FileFixes], paths: Iterable[str] | None = None) -> None:
        """
            Store computed items; files of `paths` without items are removed.

            Parameters
            ----------
            files : Mapping[str, FileFixes]
                Items by file.
            paths : Iterable[str] | None
                Files that were computed (None: every file).

            Returns
            ----------
            None
                Nothing.
        """
        computed: set[str] = set(self.files) | set(files) if paths is None else set(paths)
        for path in computed:
            self.files.pop(path, None)
        self.files.update(files)
        self.files = dict(sorted(self.files.items()))

    def paths(self) -> list[str]:
        """
            Files with items, in path order.

            Returns
            ----------
            list[str]
                The files.
        """
        return sorted(self.files)

    def items(self, path: str | None = None) -> list[FixItem]:
        """
            Items of a file, or of every file.

            Parameters
            ----------
            path : str | None
                The file (None: every file).

            Returns
            ----------
            list[FixItem]
                Items in file, pass and offset order.
        """
        if path is not None:
            return list(self.files[path].items) if path in self.files else []
        return [item for name in self.paths() for item in self.files[name].items]

    def item(self, key: FixKey) -> FixItem | None:
        """
            One item by key.

            Parameters
            ----------
            key : FixKey
                The key.

            Returns
            ----------
            FixItem | None
                The item.
        """
        return next((item for item in self.items(key[0]) if item.key == key), None)

    def decide(self, key: FixKey, decision: FixDecision) -> str:
        """
            Decide one item (`y`, `n`, `u`); a rejected item keeps its decision, the next compute shows the result.

            Parameters
            ----------
            key : FixKey
                The item.
            decision : FixDecision
                The decision.

            Returns
            ----------
            str
                The file to recompute.
        """
        self.explicit[key] = decision
        return key[0]

    def decide_file(self, path: str, decision: FixDecision) -> str:
        """
            `a`, `z`: decide every pending item of a file, and the items later passes add to it.

            Parameters
            ----------
            path : str
                The file.
            decision : FixDecision
                ACCEPTED or SKIPPED.

            Returns
            ----------
            str
                The file to recompute.
        """
        for item in self.items(path):
            if item.state is FixItemState.PENDING:
                self.explicit[item.key] = decision
        self.file_defaults[path] = decision
        return path

    def decide_all(self, decision: FixDecision) -> list[str]:
        """
            `A`, `Z`: decide every pending item of every file, and the items later passes add.

            Parameters
            ----------
            decision : FixDecision
                ACCEPTED or SKIPPED.

            Returns
            ----------
            list[str]
                The files to recompute.
        """
        for item in self.items():
            if item.state is FixItemState.PENDING:
                self.explicit[item.key] = decision
        for path in list(self.file_defaults):
            if self.file_defaults[path] is FixDecision.PENDING:
                del self.file_defaults[path]
        self.default = decision
        return self.paths()

    def keep_skipped(self) -> None:
        """
            After a write: forget every decision but the skipped ones (ui/04 section 7.4: the remaining fixes are
            pending, skipped keys stay skipped).

            Returns
            ----------
            None
                Nothing.
        """
        self.explicit = {key: value for key, value in self.explicit.items() if value is FixDecision.SKIPPED}
        self.file_defaults = {path: value for path, value in self.file_defaults.items() if value is FixDecision.SKIPPED}
        self.default = self.default if self.default is FixDecision.SKIPPED else None

    @property
    def has_decisions(self) -> bool:
        """
            Whether the user decided anything.

            Returns
            ----------
            bool
                True with at least one decision.
        """
        return bool(self.explicit or self.file_defaults or self.default is not None)

    def counts(self) -> Counter[FixItemState]:
        """
            Items by state.

            Returns
            ----------
            Counter[FixItemState]
                The counts.
        """
        return Counter(item.state for item in self.items())

    def accepted_files(self) -> list[str]:
        """
            Files the accepted fixes change.

            Returns
            ----------
            list[str]
                The files, in path order.
        """
        return [path for path in self.paths() if self.files[path].changed]

    def diff(self) -> str:
        """
            Unified diff of the accepted fixes (`d`), what applying writes. The diff of every safe fix is the output
            of `check --fix --diff` (`D`).

            Returns
            ----------
            str
                The diff, files in path order.
        """
        return project_diff((path, self.files[path].original, self.files[path].fixed) for path in self.accepted_files())
