import os
import tempfile
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType

from sources.constants import PROJECT_PACKAGE, SEVERITY_ORDER
from sources.diagnostics.model import Diagnostic
from sources.engine.api import CheckReport
from sources.engine.outcome import counts_toward_failure
from sources.enums import SeverityLevel
from sources.errors.environment import ProjectEnvironmentError
from sources.explain.model import ShortExplanation
from sources.rules.rulesets import PACKAGE_SEPARATOR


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
            Rules that have several checks (their display code includes the check ID).
        explanations : Mapping[str, ShortExplanation]
            What `--explain` prints under the diagnostics, by rule ID (empty without `--explain`, plan 15, 9.1).
    """

    report: CheckReport
    findings: tuple[Diagnostic, ...]
    review_items: tuple[Diagnostic, ...]
    multi_check_rules: frozenset[str]
    explanations: Mapping[str, ShortExplanation] = field(default_factory=lambda: MappingProxyType({}))

    @classmethod
    def build(cls, report: CheckReport, explanations: Mapping[str, ShortExplanation] | None = None) -> "ReportView":
        """
            Build the view of a report.

            Parameters
            ----------
            report : CheckReport
                The report.
            explanations : Mapping[str, ShortExplanation] | None
                Short explanations by rule ID (`--explain`), or None.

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
            multi_check_rules=frozenset(rule.id for rule in report.catalog.rules.values() if len(rule.checks) > 1),
            explanations=MappingProxyType(dict(explanations or {})),
        )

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
                e.g. "Fixed: 12 fix(es) in 3 file(s)", or None when the run did not fix.
        """
        if not self.report.fixing:
            return None
        files: int = len({record.path for record in self.report.fixes})
        return f"Fixed: {len(self.report.fixes)} fix(es) in {files} file(s)"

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
            Qualified set of each language of the run (plan 22, section 7.1).

            Returns
            ----------
            dict[str, str]
                `{language: qualified set}`, sorted by language (empty for a plan built by hand).
        """
        selection = self.report.plan.rulesets
        return dict(sorted(selection.sets.items())) if selection is not None else {}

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
            Number of findings per rule, rules with the most findings first.

            Returns
            ----------
            list[tuple[str, str, SeverityLevel, int]]
                (code, title, highest severity, count) for every rule with at least one finding.
        """
        counts: Counter[str] = Counter(item.rule_id for item in self.findings)
        rows: list[tuple[str, str, SeverityLevel, int]] = []
        order: dict[SeverityLevel, int] = {level: rank for rank, level in enumerate(SEVERITY_ORDER)}
        for rule_id, count in counts.items():
            items: list[Diagnostic] = [item for item in self.findings if item.rule_id == rule_id]
            worst: SeverityLevel = min((item.severity for item in items), key=lambda level: order[level])
            rule = self.report.catalog.rules.get(rule_id)
            rows.append((items[0].code, rule.title if rule is not None else rule_id, worst, count))
        rows.sort(key=lambda row: (-row[3], row[0]))
        return rows


def write_atomically(path: Path, content: str) -> None:
    """
        Write a text file atomically (temporary file in the same directory, then replace), creating the parent
        directories (plan 08, section 9).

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
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                stream.write(content)
            os.replace(temporary, path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise
    except OSError as error:
        raise ProjectEnvironmentError(f"Cannot write '{path}': {error.strerror}.") from None
