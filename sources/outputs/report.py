import os
import stat
import tempfile
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any

from sources.constants import (
    ADDON_ORIGIN_PREFIX,
    IGNORED_SUPPRESSION_CODE,
    INVALID_SUPPRESSION_CODE,
    NEW_FILE_MODE,
    OTHER_KIND,
    PACKAGE_SEPARATOR,
    PROJECT_PACKAGE,
    SEVERITY_ORDER,
    UNUSED_SUPPRESSION_CODE,
)
from sources.diagnostics.model import Diagnostic
from sources.engine.api import CheckReport
from sources.engine.outcome import counts_toward_failure
from sources.enums import SeverityLevel
from sources.errors.environment import ProjectEnvironmentError
from sources.explain.model import ShortExplanation
from sources.rules.definition import RuleDefinition


def multi_check_rules(rules: Iterable[RuleDefinition]) -> frozenset[str]:
    """
        Rules whose display code includes the check ID: those whose code names several checks, counting the checks of
        every rule that shares the code (`C-G1` of C files and of Makefiles has `c_header` and `makefile_header`, so
        both show `C-G1:<check>`, as in 2.2.0 when they were one rule).

        Parameters
        ----------
        rules : Iterable[RuleDefinition]
            Every rule of the catalog.

        Returns
        ----------
        frozenset[str]
            Their IDs.
    """
    listed: tuple[RuleDefinition, ...] = tuple(rules)
    checks: dict[str, set[str]] = {}
    for rule in listed:
        checks.setdefault(rule.code, set()).update(check.id for check in rule.checks)
    return frozenset(rule.id for rule in listed if len(checks[rule.code]) > 1)


@dataclass(frozen=True, slots=True)
class AddonEntry:
    """
        An addon of a run as the reports name it (plan 18, section 10.6).
        (dataclass)

        Attributes
        ----------
        name : str
            Addon name.
        version : str
            Distribution version.
        api : str
            API version the addon targets, `<major>.<revision>`.
        homepage : str | None
            Homepage of the addon, or None.
    """

    name: str
    version: str
    api: str
    homepage: str | None = None


# Titles of the internal codes in the rule totals (a rule of the catalog shows its own title).
INTERNAL_TITLES: dict[str, str] = {
    INVALID_SUPPRESSION_CODE: "Invalid suppression directive",
    UNUSED_SUPPRESSION_CODE: "Unused suppression directive",
    IGNORED_SUPPRESSION_CODE: "Suppression directive not honoured",
}

# Hygiene counts of the suppression summary (plan 25, section 8), by summary key.
SUPPRESSION_COUNT_CODES: dict[str, str] = {"unused": UNUSED_SUPPRESSION_CODE, "invalid": INVALID_SUPPRESSION_CODE, "ignored": IGNORED_SUPPRESSION_CODE}


@dataclass(frozen=True, slots=True)
class ReportView:
    """
        Read-only view of a check report shared by every renderer: findings split from review items, display
        codes and totals.
        (dataclass)

        Attributes
        ----------
        report : CheckReport
            The report.
        findings : tuple[Diagnostic, ...]
            Diagnostics that are not review items, sorted.
        review_items : tuple[Diagnostic, ...]
            Heuristic findings and manual review items, sorted.
        multi_check_rules : frozenset[str]
            Rules whose code names several checks (their display code includes the check ID).
        explanations : Mapping[str, ShortExplanation]
            What `--explain` prints under the diagnostics, by rule ID (empty without `--explain`, plan 15, 9.1).
        show_suppressed : bool
            `--show-suppressed`: the renderers list the suppressed diagnostics too (plan 25, section 8).
        history : tuple[Any, ...]
            Recorded full runs of the project, oldest first (`StoredRun`), for the History section of the HTML report
            (plan 36, POLISH-07); empty when the history is off or not asked.
    """

    report: CheckReport
    findings: tuple[Diagnostic, ...]
    review_items: tuple[Diagnostic, ...]
    multi_check_rules: frozenset[str]
    explanations: Mapping[str, ShortExplanation] = field(default_factory=lambda: MappingProxyType({}))
    show_suppressed: bool = False
    history: tuple[Any, ...] = ()

    @classmethod
    def build(cls, report: CheckReport, explanations: Mapping[str, ShortExplanation] | None = None, show_suppressed: bool = False) -> "ReportView":
        """
            Build the view of a report.

            Parameters
            ----------
            report : CheckReport
                The report.
            explanations : Mapping[str, ShortExplanation] | None
                Short explanations by rule ID (`--explain`), or None.
            show_suppressed : bool
                Whether the renderers list the suppressed diagnostics (`--show-suppressed`).

            Returns
            ----------
            ReportView
                The view.
        """
        diagnostics: tuple[Diagnostic, ...] = report.result.diagnostics
        return cls(
            report=report,
            findings=tuple(item for item in diagnostics if not item.review),
            review_items=tuple(item for item in diagnostics if item.review),
            multi_check_rules=multi_check_rules(report.catalog.rules.values()),
            explanations=MappingProxyType(dict(explanations or {})),
            show_suppressed=show_suppressed,
        )

    @property
    def suppressed(self) -> tuple[Diagnostic, ...]:
        """
            Diagnostics an inline directive suppresses (plan 25), sorted; never counted.

            Returns
            ----------
            tuple[Diagnostic, ...]
                The diagnostics.
        """
        return tuple(getattr(self.report.result, "suppressed", ()))

    def suppression_counts(self) -> dict[str, Any]:
        """
            Suppression totals of the run (plan 25, section 8): `total`, `by_form`, and the hygiene counts `unused`,
            `invalid`, `ignored` (internal diagnostics are never hidden by `--min-severity`).

            Returns
            ----------
            dict[str, Any]
                The counts.
        """
        by_form: dict[str, int] = {}
        for item in self.suppressed:
            if item.suppressed is not None:
                by_form[item.suppressed.form] = by_form.get(item.suppressed.form, 0) + 1
        hygiene: dict[str, int] = {name: sum(1 for item in self.report.result.diagnostics if item.rule_id == code) for name, code in SUPPRESSION_COUNT_CODES.items()}
        return {"total": len(self.suppressed), "by_form": dict(sorted(by_form.items())), **hygiene}

    def suppression_run(self) -> dict[str, Any]:
        """
            Suppression settings of the run (plan 25, section 8): `policy`, `native` (tool names, or `all`) and
            `honoured` (false under `--no-suppressions`).

            Returns
            ----------
            dict[str, Any]
                The settings.
        """
        context: Any = getattr(self.report.plan, "suppressions", None)
        if context is None:
            return {"policy": "allow", "native": "all", "honoured": False}
        return {"policy": context.policy.value, "native": sorted(context.native) if context.native is not None else "all", "honoured": context.honoured}

    def code(self, diagnostic: Diagnostic) -> str:
        """
            Code shown for a diagnostic: the rule code, plus the check ID when the rule has several checks
            (plan 03, section 3.1).

            Parameters
            ----------
            diagnostic : Diagnostic
                The diagnostic.

            Returns
            ----------
            str
                e.g. "C-F4" or "C-L1:assignment_in_condition".
        """
        if diagnostic.rule_id in self.multi_check_rules and diagnostic.check_id:
            return f"{diagnostic.code}:{diagnostic.check_id}"
        return diagnostic.code

    @staticmethod
    def message(diagnostic: Diagnostic) -> str:
        """
            Message of a diagnostic without the leading "<code>: " most rule templates start with.

            Parameters
            ----------
            diagnostic : Diagnostic
                The diagnostic.

            Returns
            ----------
            str
                The message.
        """
        prefix: str = f"{diagnostic.code}: "
        return diagnostic.message[len(prefix):] if diagnostic.message.startswith(prefix) else diagnostic.message

    def counted(self, diagnostic: Diagnostic) -> bool:
        """
            Whether a diagnostic counts toward failure with the thresholds of this run.

            Parameters
            ----------
            diagnostic : Diagnostic
                The diagnostic.

            Returns
            ----------
            bool
                True when it counts.
        """
        return counts_toward_failure(diagnostic, self.report.fail_on, self.report.strict_heuristics)

    def line_text(self, path: str, number: int) -> str | None:
        """
            Text of a source line, for excerpts.

            Parameters
            ----------
            path : str
                File, relative POSIX path.
            number : int
                1-based line number.

            Returns
            ----------
            str | None
                The line, or None when the file or the line is not loaded.
        """
        source = self.report.project.files.get(path)
        if source is None or source.skipped is not None or not 1 <= number <= len(source.lines):
            return None
        return source.line(number).text

    def fixed_line(self) -> str | None:
        """
            Summary of the fixes of a `--fix` run.

            Returns
            ----------
            str | None
                e.g. "Fixed: 12 fix(es) in 3 file(s)" ("Fixed: 12 fix(es) in 3 file(s), 2 unsafe" with --unsafe-fixes),
                or None when the run did not fix. The files are every file a fix changed, the other files of a
                multi-file fix included.
        """
        if not self.report.fixing:
            return None
        files: int = len({path for record in self.report.fixes for path in record.files})
        unsafe: int = sum(1 for record in self.report.fixes if record.applicability == "unsafe")
        return f"Fixed: {len(self.report.fixes)} fix(es) in {files} file(s)" + (f", {unsafe} unsafe" if unsafe else "")

    def severity_totals(self, diagnostics: tuple[Diagnostic, ...]) -> dict[str, int]:
        """
            Number of diagnostics per severity, most severe first.

            Parameters
            ----------
            diagnostics : tuple[Diagnostic, ...]
                The diagnostics.

            Returns
            ----------
            dict[str, int]
                Counts by severity name.
        """
        counts: Counter[SeverityLevel] = Counter(item.severity for item in diagnostics)
        return {level.value: counts.get(level, 0) for level in SEVERITY_ORDER}

    def rulesets(self) -> dict[str, str]:
        """
            Qualified set of each checked language of the run (plan 22, section 7.1): a language left out of
            `[jccs] languages`, or skipped because addons are disabled, is not listed.

            Returns
            ----------
            dict[str, str]
                `{language: qualified set}`, sorted by language (empty for a plan built by hand).
        """
        selection = self.report.plan.rulesets
        if selection is None:
            return {}
        languages = self.report.languages
        return {language: qualified for language, qualified in sorted(selection.sets.items()) if languages is None or language in languages.checked}

    def rulesets_header(self) -> str | None:
        """
            Header line of the text report when a language uses a set that is not its default (plan 22, section 7.1).

            Returns
            ----------
            str | None
                e.g. "Rulesets: c=linux", or None when every language uses its default set.
        """
        selection = self.report.plan.rulesets
        if selection is None or not selection.non_default:
            return None
        return "Rulesets: " + ", ".join(
            f"{language}={qualified.partition(PACKAGE_SEPARATOR)[2]}" for language, qualified in sorted(selection.non_default.items())
        )

    @property
    def has_addons(self) -> bool:
        """
            Whether at least one addon is enabled for the run: the reports name the addons and the language of each
            finding only then, so that a vanilla report stays byte-identical (plan 18, section 10.6; ADD-13).

            Returns
            ----------
            bool
                True when an addon is loaded.
        """
        return len(self.report.addons) > 0

    def addon_entries(self) -> tuple[AddonEntry, ...]:
        """
            The addons of the run, in load order (required addons first).

            Returns
            ----------
            tuple[AddonEntry, ...]
                Name, version, API and homepage of every loaded addon (empty without addons).
        """
        entries: list[AddonEntry] = []
        for addon in self.report.addons:
            major, revision = addon.manifest.api_version
            entries.append(AddonEntry(addon.name, addon.version, f"{major}.{revision}", addon.manifest.homepage))
        return tuple(entries)

    @property
    def addons_disabled(self) -> bool:
        """
            Whether the project enables addons that this run does not load because addons are disabled
            (`--no-addons`, JCCS_DISABLE_ADDONS; plan 18, section 6.1).

            Returns
            ----------
            bool
                True when the reports record `addons: disabled`.
        """
        return bool(self.report.addons.disabled and self.report.addons.skipped)

    def addons_header(self) -> str | None:
        """
            Header line of the text report that names the enabled addons, or says that they are disabled (plan 18,
            sections 6.1 and 10.6).

            Returns
            ----------
            str | None
                e.g. "Addons: python 1.0.0, cpp 1.2.0" or "Addons: disabled (--no-addons)", or None without addons.
        """
        if self.addons_disabled:
            reason: str = self.report.languages.reason if self.report.languages is not None else ""
            return "Addons: disabled" + (f" ({reason})" if reason else "")
        entries: tuple[AddonEntry, ...] = self.addon_entries()
        if not entries:
            return None
        return "Addons: " + ", ".join(f"{entry.name} {entry.version}" for entry in entries)

    def skipped_header(self) -> str | None:
        """
            Header line of the text report that names the languages a run with disabled addons does not check.

            Returns
            ----------
            str | None
                e.g. "Not checked: python (addons are disabled: --no-addons)", or None when every language is checked.
        """
        languages = self.report.languages
        if languages is None or not languages.skipped:
            return None
        because: str = f" (addons are disabled: {languages.reason})" if languages.reason else ""
        return f"Not checked: {', '.join(languages.skipped)}{because}"

    def languages_shown(self) -> bool:
        """
            Whether the machine-readable reports carry the languages of the run (`run.languages`,
            `diagnostics[].language`): with an addon, when the addons of the project are disabled, or when a
            language is skipped.

            Returns
            ----------
            bool
                True when they do.
        """
        languages = self.report.languages
        return self.has_addons or self.addons_disabled or (languages is not None and bool(languages.skipped))

    def languages_payload(self) -> dict[str, Any]:
        """
            Checked and skipped languages of the run, for `run.languages` of the JSON report.

            Returns
            ----------
            dict[str, Any]
                `{"checked": [...], "skipped": [...], "reason": str | None}`.
        """
        languages = self.report.languages
        if languages is None:
            return {"checked": [], "skipped": [], "reason": None}
        return {"checked": list(languages.checked), "skipped": list(languages.skipped), "reason": languages.reason or None}

    def language_of(self, diagnostic: Diagnostic) -> str:
        """
            Language a diagnostic belongs to: the language of its rule, else the language of its file (internal codes);
            "" for a file that no checked language claims (`.md`, `.png`, `[files] x = none`; plan 37, HARDEN-20).

            Parameters
            ----------
            diagnostic : Diagnostic
                The diagnostic.

            Returns
            ----------
            str
                e.g. "c", "make", "python"; "" when neither is known.
        """
        source = self.report.project.files.get(diagnostic.location.path)
        if source is not None and source.kind == OTHER_KIND:
            return ""
        rule = self.report.catalog.rules.get(diagnostic.rule_id)
        if rule is not None:
            return rule.language
        return source.language if source is not None else ""

    def addon_of(self, rule: RuleDefinition) -> str | None:
        """
            Addon a rule comes from (its origin `addon:<name>`).

            Parameters
            ----------
            rule : RuleDefinition
                The rule.

            Returns
            ----------
            str | None
                The addon name, or None for a built-in or custom rule.
        """
        return rule.origin[len(ADDON_ORIGIN_PREFIX):] if rule.origin.startswith(ADDON_ORIGIN_PREFIX) else None

    def ruleset_of(self, diagnostic: Diagnostic) -> str:
        """
            Set a diagnostic comes from: the qualified set of its rule, `project` for a custom rule.

            Parameters
            ----------
            diagnostic : Diagnostic
                The diagnostic.

            Returns
            ----------
            str
                e.g. "jccs:linux" or "project"; "" for an internal code.
        """
        rule = self.report.catalog.rules.get(diagnostic.rule_id)
        if rule is None:
            return ""
        return rule.qualified_set or PROJECT_PACKAGE

    def rule_totals(self) -> list[tuple[str, str, SeverityLevel, int]]:
        """
            Number of findings per rule code and title, rules with the most findings first. The rules of two languages
            that share a code and a title (`C-G1` of C files and of Makefiles) make one row.

            Returns
            ----------
            list[tuple[str, str, SeverityLevel, int]]
                (code, title, highest severity, count) for every rule with at least one finding.
        """
        groups: dict[tuple[str, str], list[Diagnostic]] = {}
        for item in self.findings:
            rule = self.report.catalog.rules.get(item.rule_id)
            groups.setdefault((item.code, rule.title if rule is not None else INTERNAL_TITLES.get(item.rule_id, item.rule_id)), []).append(item)
        rows: list[tuple[str, str, SeverityLevel, int]] = []
        order: dict[SeverityLevel, int] = {level: rank for rank, level in enumerate(SEVERITY_ORDER)}
        for (code, title), items in groups.items():
            worst: SeverityLevel = min((item.severity for item in items), key=lambda level: order[level])
            rows.append((code, title, worst, len(items)))
        rows.sort(key=lambda row: (-row[3], row[0]))
        return rows


def new_file_mode() -> int:
    """
        Mode of a normal new file: `0666 & ~umask` (plan 37, HARDEN-30). The umask is read from `/proc/self/status`
        (Linux), else set and restored.

        Returns
        ----------
        int
            The mode bits.
    """
    try:
        for line in Path("/proc/self/status").read_text(encoding="ascii").splitlines():
            if line.startswith("Umask:"):
                return NEW_FILE_MODE & ~int(line.split()[1], 8)
    except (OSError, ValueError, IndexError):
        pass
    mask: int = os.umask(0)
    os.umask(mask)
    return NEW_FILE_MODE & ~mask


def write_atomically(path: Path, content: str) -> None:
    """
        Write a text file atomically (`write_atomically_stream` with one piece).

        Parameters
        ----------
        path : Path
            Destination.
        content : str
            Text to write.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        ProjectEnvironmentError
            The file cannot be written.
    """
    write_atomically_stream(path, lambda write: write(content))


def write_atomically_stream(path: Path, writer: Callable[[Callable[[str], None]], None]) -> None:
    """
        Write a text file atomically (temporary file in the same directory, then replace), creating the parent
        directories (plan 08, section 9), with its text given piece by piece (plan 38, MEM-04: a streamed report). The
        file keeps the mode of the file it replaces, or gets the mode of a normal new file (plan 37, HARDEN-30). A
        destination that is not a regular file (`/dev/stdout`, `/dev/full`, a FIFO) is written in place, so that its
        own error is reported (plan 37, HARDEN-34).

        Parameters
        ----------
        path : Path
            Destination.
        writer : Callable[[Callable[[str], None]], None]
            Called with the function that writes each piece.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        ProjectEnvironmentError
            The file cannot be written.
    """
    try:
        if path.exists() and not path.is_file():
            with path.open("w", encoding="utf-8") as stream:
                writer(stream.write)
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        mode: int = stat.S_IMODE(path.stat().st_mode) if path.is_file() else new_file_mode()
        descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                writer(stream.write)
            os.chmod(temporary, mode)
            os.replace(temporary, path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise
    except OSError as error:
        raise ProjectEnvironmentError(f"Cannot write '{path}': {error.strerror or error}.") from None
