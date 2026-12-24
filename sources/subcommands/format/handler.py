import dataclasses
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sources.cli.context import CommandArguments, ParsedArguments
from sources.configs.project import require_root_directory
from sources.constants import PROJECT_DIRECTORY_NAME, STDIN_MAX_BYTES
from sources.diagnostics.model import Diagnostic
from sources.engine.api import CheckOptions, CheckReport, check_project
from sources.engine.runner import RunResult
from sources.enums import ExitCode
from sources.errors.base import error_message
from sources.errors.config import BareRuleIdError
from sources.errors.usage import UsageError
from sources.fixers.diff import project_diff
from sources.engine.plan import ActivePlan
from sources.fixers.engine import FileFixResult, FixOptions, FixOutcome, analysis_of, collect_fixes, fix_project
from sources.fixers.journal import JournalFile, create_journal
from sources.fixers.layout_set import layout_diagnostics, layout_fixer_names, layout_plan, layout_rule_ids
from sources.fixers.writer import inside, replace_file
from sources.services import Services
from sources.utils.stdin import read_stdin_bytes


# Most passes of `jccs format` before it gives up on reaching the fixpoint (plan 34, section 2.1): a run that still
# changes a file after them meets an oscillation between two fixers, a bug of JCCS.
FORMAT_MAX_PASSES: int = 10

# Hint of the summary line when layout findings are left that no safe fix removes.
LEFT_HINT: str = "run jccs check"


@dataclass(frozen=True, slots=True)
class FormatRun:
    """
        What the layout fixes of `jccs format` did in memory (nothing written yet).
        (dataclass)

        Attributes
        ----------
        report : CheckReport
            Report of the check of the whole plan.
        outcome : FixOutcome
            Result of the fix engine on the layout plan.
        changed : tuple[FileFixResult, ...]
            Files whose content changed.
        plan : ActivePlan
            The plan reduced to its layout checks.
        analysed : int
            Files checked (the files read for their facts only are not counted, as in the summary of `check`).
        left : int
            Layout findings left in the analysed files (no safe fix removes them).
    """

    report: CheckReport
    outcome: FixOutcome
    changed: tuple[FileFixResult, ...]
    plan: ActivePlan
    analysed: int
    left: int


def read_options(arguments: ParsedArguments, services: Services) -> CheckOptions:
    """
        Check options of the run of `format`: the flags it shares with `check`, `--select` as `--only`, and the
        buffer of `--stdin`, which always runs in one process.

        Parameters
        ----------
        arguments : ParsedArguments
            Parsed command line.
        services : Services
            Process seams (working directory, standard input).

        Returns
        ----------
        CheckOptions
            The options.

        Raises
        ----------
        UsageError
            `--stdin` with paths, or standard input closed or too large.
    """
    flags: CommandArguments = arguments.command
    buffer: tuple[Path, bytes] | None = None
    if flags["stdin"].is_called:
        if arguments.operands:
            raise UsageError("--stdin formats one buffer; it cannot be combined with paths.", "Name the buffer with --stdin-filename only.")
        buffer = (services.cwd / Path(flags["stdin_filename"].value), read_stdin_bytes(services, STDIN_MAX_BYTES, "--stdin"))
    use_cache: bool | None = None
    cache_directory: Path | None = None
    if flags["no_cache"].is_called:
        use_cache = False
    elif flags["cache"].is_called:
        use_cache = True
        cache_directory = services.cwd / Path(flags["cache"].value)
    config: Any = flags["config"].value
    return CheckOptions(
        targets=tuple(services.cwd / Path(operand) for operand in arguments.operands),
        buffer=buffer,
        only=tuple(flags["select"].value),
        config_file=services.cwd / Path(config) if config is not None else None,
        include=tuple(str(pattern) for pattern in flags["include"].value),
        exclude=tuple(Path(pattern).as_posix() for pattern in flags["exclude"].value),
        use_cache=use_cache,
        cache_directory=cache_directory,
        rulesets=tuple(flags["ruleset"].value),
        no_addons=bool(arguments.value("no_addons")),
        parallel=1 if buffer is not None else flags["parallel"].value,
        services=services,
        max_memory=str(flags["max_memory"].value) if flags["max_memory"].is_called else None,
    )


def _ignored(report: CheckReport, selectors: tuple[str, ...]) -> list[tuple[str, str | None]]:
    """
        Rules and checks of `--ignore`.

        Parameters
        ----------
        report : CheckReport
            Report of the check (its catalog and rulesets).
        selectors : tuple[str, ...]
            The selectors.

        Returns
        ----------
        list[tuple[str, str | None]]
            Rule IDs with a check ID, or None for the whole rule.

        Raises
        ----------
        UsageError
            A selector is a 2.x rule ID.
        UnknownSelectorError
            A selector matches nothing.
    """
    ignored: list[tuple[str, str | None]] = []
    for selector in selectors:
        try:
            ignored.extend((selected.rule_id, selected.check_id) for selected in report.catalog.resolve(selector, selection=report.plan.rulesets))
        except BareRuleIdError as error:
            raise UsageError(f"--ignore: {error_message(error)}", error.hint) from None
    return ignored


def format_report(report: CheckReport, selected: bool, ignore: tuple[str, ...] = ()) -> FormatRun:
    """
        Apply the safe layout fixes of a checked project until none applies (plan 34, section 2.1): the plan of the run
        is reduced to its layout checks (`layout_set.layout_plan`), the findings of the check to theirs, and the fix
        engine repeats its passes up to FORMAT_MAX_PASSES. The check reused the result cache of `check`: a project
        without a fixable layout finding costs that check only.

        Parameters
        ----------
        report : CheckReport
            Report of the check of the whole plan.
        selected : bool
            Whether `--select` chose the rules: a selected rule without a layout check is then refused.
        ignore : tuple[str, ...]
            Selectors of `--ignore`.

        Returns
        ----------
        FormatRun
            What the fixes did, in memory.

        Raises
        ----------
        UsageError
            `--select` names a rule without a layout fix, or `--ignore` a 2.x rule ID.
    """
    plan: ActivePlan = layout_plan(report.plan, layout_fixer_names(report.plan.fixers), _ignored(report, ignore))
    if selected:
        refused: list[str] = sorted({rule.rule.code for rule in (*report.plan.rules, *report.plan.dormant) if rule.rule.id not in layout_rule_ids(plan)})
        if refused:
            raise UsageError(f"--select: {', '.join(refused)} has no layout fix.", "Select layout rules only (jccs format applies no other fix); run jccs check --fix for the others.")
    result: RunResult = dataclasses.replace(report.result, diagnostics=layout_diagnostics(plan, report.result.diagnostics))
    files = report.project.files
    contents: dict[str, bytes] = {path: source.raw for path, source in files.items() if source.skipped is None}
    skipped: dict[str, str] = {path: source.skipped for path, source in files.items() if source.skipped is not None}
    options: FixOptions = FixOptions(parallel=report.parallel, max_passes=FORMAT_MAX_PASSES)
    outcome: FixOutcome = fix_project(plan, contents, targets=report.result.files_analyzed, skipped=skipped, root=report.project.root, options=options,
                                      analysis=analysis_of(report), start=(report.project, result))
    analysed: frozenset[str] = frozenset(report.result.files_analyzed)
    left: tuple[Diagnostic, ...] = tuple(item for item in outcome.result.diagnostics if item.location.path in analysed)
    return FormatRun(report, outcome, tuple(file for file in outcome.files if file.changed), plan, len(analysed) - report.other_files_analysed, len(left))


def _plural(count: int, word: str) -> str:
    """
        A count and its noun, plural when the count is not 1.

        Parameters
        ----------
        count : int
            The count.
        word : str
            The noun.

        Returns
        ----------
        str
            `1 file`, `3 files`.
    """
    return f"{count} {word}{'' if count == 1 else 's'}"


def _summary(run: FormatRun, verb: str) -> str:
    """
        Summary line of a run, on stderr.

        Parameters
        ----------
        run : FormatRun
            The run.
        verb : str
            `formatted`, or `would be formatted` without writing.

        Returns
        ----------
        str
            The line, with its newline.
    """
    text: str = f"jccs: format: {_plural(len(run.changed), 'file')} {verb}, {run.analysed - len(run.changed)} unchanged"
    if run.left:
        text += f", {_plural(run.left, 'layout finding')} left ({LEFT_HINT})"
    return text + "\n"


def _unsettled(run: FormatRun, services: Services) -> ExitCode:
    """
        Report a run that did not reach the fixpoint (an oscillation between fixers, a bug of JCCS).

        Parameters
        ----------
        run : FormatRun
            The run.
        services : Services
            Process seams.

        Returns
        ----------
        ExitCode
            INTERNAL.
    """
    still: list[str] = sorted({path for fix in collect_fixes(run.plan, run.outcome.project, run.outcome.result.diagnostics) for path in fix.paths})
    still = still or sorted(file.path for file in run.changed)
    services.stderr.write(f"jccs: error: format did not settle after {FORMAT_MAX_PASSES} passes; these files still change: {', '.join(still) or '(none)'}\n")
    services.stderr.write("hint: this is a bug of JCCS: report it with the files at https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/issues\n")
    return ExitCode.INTERNAL


def _write_stdin(run: FormatRun, buffer: Path, check_only: bool, services: Services) -> ExitCode:
    """
        `--stdin`: print the formatted buffer on stdout, or nothing with `--check` (exit 84 when it would change).

        Parameters
        ----------
        run : FormatRun
            The run.
        buffer : Path
            Path of the buffer (`--stdin-filename`), absolute.
        check_only : bool
            `--check`.
        services : Services
            Process seams.

        Returns
        ----------
        ExitCode
            OK, or FINDINGS for `--check` when the buffer would change.
    """
    root: Path = run.report.root
    try:
        relative: str = buffer.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        relative = buffer.name
    changed: bool = any(file.path == relative for file in run.changed)
    if check_only:
        return ExitCode.FINDINGS if changed else ExitCode.OK
    content: bytes = run.outcome.contents.get(relative, run.report.project.files[relative].raw if relative in run.report.project.files else b"")
    stream: Any = getattr(services.stdout, "buffer", None)
    if stream is not None:
        services.stdout.flush()
        stream.write(content)
        stream.flush()
    else:
        services.stdout.write(content.decode("utf-8", "surrogateescape"))
    return ExitCode.OK


def write_format(run: FormatRun) -> tuple[str | None, tuple[str, ...], tuple[tuple[str, str], ...]]:
    """
        Save a journal of the changed files, then rewrite them atomically (`jccs check --rollback` undoes it); a file
        that cannot be written, or that changed since it was read, does not stop the others.

        Parameters
        ----------
        run : FormatRun
            The run.

        Returns
        ----------
        tuple[str | None, tuple[str, ...], tuple[tuple[str, str], ...]]
            The journal (None when nothing changed), the files rewritten, and the files not written with the reason.

        Raises
        ----------
        ProjectEnvironmentError
            The journal cannot be written (then nothing is rewritten).
    """
    root: Path = run.report.root
    if not run.changed:
        return None, (), ()
    rules: dict[str, list[str]] = {}
    for file in run.outcome.files:
        for fix in file.applied:
            for path in fix.paths:
                rules.setdefault(path, []).append(fix.rule_id)
    journal_id: str = create_journal(root / PROJECT_DIRECTORY_NAME, [JournalFile(file.path, file.original, file.fixed, tuple(rules.get(file.path, ()))) for file in run.changed])
    written: list[str] = []
    failed: list[tuple[str, str]] = []
    for file in run.changed:
        target: Path = root / file.path
        problem: str | None = "outside the project root" if not inside(root, target) else replace_file(target, file.fixed, expected=file.original)
        if problem is None:
            written.append(file.path)
        else:
            failed.append((file.path, problem))
    return journal_id, tuple(written), tuple(failed)


def _write_files(run: FormatRun, quiet: bool, services: Services) -> ExitCode:
    """
        Rewrite the changed files (`write_format`), one line per file on stdout, then the summary on stderr.

        Parameters
        ----------
        run : FormatRun
            The run.
        quiet : bool
            `--quiet`.
        services : Services
            Process seams.

        Returns
        ----------
        ExitCode
            OK, or ENVIRONMENT when a file could not be written.

        Raises
        ----------
        ProjectEnvironmentError
            The journal cannot be written (then nothing is rewritten).
    """
    journal_id, written, failed = write_format(run)
    for path, problem in failed:
        services.stderr.write(f"jccs: error: cannot rewrite {path}: {problem}\n")
    if not quiet:
        for path in written:
            services.stdout.write(f"formatted {path}\n")
        services.stderr.write(_summary(run, "formatted"))
        if journal_id is not None:
            services.stderr.write(f"jccs: format: undo with jccs check --rollback {journal_id}\n")
    return ExitCode.ENVIRONMENT if failed else ExitCode.OK


def run_format(arguments: ParsedArguments, services: Services) -> ExitCode:
    """
        `jccs format`: check the project, then apply the safe layout fixes of the active rules until none applies, and
        write the changed files with a journal, or list them (`--check`), print their diff (`--diff`) or print the
        formatted buffer (`--stdin`) (plan 34, section 2).

        Parameters
        ----------
        arguments : ParsedArguments
            Parsed command line.
        services : Services
            Process seams.

        Returns
        ----------
        ExitCode
            OK; FINDINGS when `--check` or `--diff` finds a file to change; INTERNAL when the fixpoint is not reached;
            ENVIRONMENT when a file cannot be written.

        Raises
        ----------
        JccsError
            The check cannot run (usage, configuration, environment), or `--select` names a rule without a layout fix.
    """
    flags: CommandArguments = arguments.command
    start: Path = services.cwd / Path(flags["root"].value)
    require_root_directory(start)
    options: CheckOptions = read_options(arguments, services)
    report: CheckReport = check_project(start, options)
    run: FormatRun = format_report(report, bool(flags["select"].value), tuple(flags["ignore"].value))
    quiet: bool = flags["quiet"].is_called
    check_only: bool = flags["check"].is_called
    if options.buffer is not None:
        code: ExitCode = _write_stdin(run, options.buffer[0], check_only, services)
        return _unsettled(run, services) if not run.outcome.converged else code
    if flags["diff"].is_called or check_only:
        if flags["diff"].is_called:
            services.stdout.write(project_diff((file.path, file.original, file.fixed) for file in run.changed))
        elif not quiet:
            for file in run.changed:
                services.stdout.write(f"would format {file.path}\n")
        if not quiet:
            services.stderr.write(_summary(run, "would be formatted"))
        if not run.outcome.converged:
            return _unsettled(run, services)
        return ExitCode.FINDINGS if run.changed else ExitCode.OK
    code = _write_files(run, quiet, services)
    if not run.outcome.converged:
        return _unsettled(run, services)
    return code

