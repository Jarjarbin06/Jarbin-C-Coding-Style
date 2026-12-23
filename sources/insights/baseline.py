import json
from collections import Counter
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sources.constants import BASELINE_MAX_BYTES, BASELINE_SCHEMA_VERSION, INTERNAL_CODE_PREFIX, PROGRAM_VERSION
from sources.diagnostics.model import Diagnostic
from sources.engine.api import BaselineSummary, CheckReport
from sources.engine.outcome import describe_outcome
from sources.enums import ExitCode, SeverityLevel
from sources.errors.config import ConfigError
from sources.errors.environment import ProjectEnvironmentError
from sources.outputs.report import write_atomically


# Keys of one entry of a baseline file, in the order they are written.
ENTRY_KEYS: tuple[str, ...] = ("fingerprint", "rule", "path")

# Outcomes whose exit code a baseline recomputes: a crash or a time budget cut keeps its own exit code.
RECOMPUTED_EXITS: frozenset[ExitCode] = frozenset({ExitCode.OK, ExitCode.FINDINGS})


def hideable(report: CheckReport, item: Diagnostic) -> bool:
    """
        Whether a baseline may hold and hide a finding: never a review item, an internal `jccs/*` diagnostic, a fatal
        finding or a finding of a rule that cannot be suppressed (plan 32, TEAM-01).

        Parameters
        ----------
        report : CheckReport
            The report of the run.
        item : Diagnostic
            The finding.

        Returns
        ----------
        bool
            True when the baseline may hide it.
    """
    if item.review or not item.fingerprint or item.rule_id.startswith(INTERNAL_CODE_PREFIX) or item.severity is SeverityLevel.FATAL:
        return False
    rule: Any = report.catalog.rules.get(item.rule_id)
    return rule is None or bool(getattr(rule, "suppressible", True))


def baseline_document(report: CheckReport) -> dict[str, Any]:
    """
        Content of the baseline file of a run: every finding a baseline may hide, sorted by path then rule.

        Parameters
        ----------
        report : CheckReport
            The report of the run (after `--fix` when fixing).

        Returns
        ----------
        dict[str, Any]
            `{schema_version, jccs_version, created, findings}`.
    """
    entries: list[dict[str, str]] = sorted(
        ({"fingerprint": item.fingerprint, "rule": item.rule_id, "path": item.location.path} for item in report.result.diagnostics if hideable(report, item)),
        key=lambda entry: (entry["path"], entry["rule"], entry["fingerprint"]),
    )
    return {"schema_version": BASELINE_SCHEMA_VERSION, "jccs_version": PROGRAM_VERSION, "created": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "findings": entries}


def render_baseline(document: dict[str, Any]) -> str:
    """
        Text of a baseline file: one finding per line, so that a diff of the file is readable.

        Parameters
        ----------
        document : dict[str, Any]
            The content (`baseline_document`).

        Returns
        ----------
        str
            The JSON text, ending with a newline.
    """
    head: str = ",\n".join(f"  {json.dumps(key)}: {json.dumps(document[key])}" for key in ("schema_version", "jccs_version", "created"))
    rows: list[str] = [f"    {json.dumps(entry, ensure_ascii=False)}" for entry in document["findings"]]
    findings: str = "[\n" + ",\n".join(rows) + "\n  ]" if rows else "[]"
    return "{\n" + head + f',\n  "findings": {findings}\n' + "}\n"


def write_baseline(path: Path, report: CheckReport) -> int:
    """
        `check --baseline-write <path>`: write the baseline file of a run.

        Parameters
        ----------
        path : Path
            The file to write (its parent folders are created).
        report : CheckReport
            The report of the run.

        Returns
        ----------
        int
            Number of findings written.

        Raises
        ----------
        ProjectEnvironmentError
            The file cannot be written.
    """
    document: dict[str, Any] = baseline_document(report)
    try:
        write_atomically(path, render_baseline(document))
    except OSError as error:
        raise ProjectEnvironmentError(f"Cannot write the baseline file '{path}': {error.strerror or error}.") from error
    return len(document["findings"])


def read_baseline(path: Path, shown: str) -> tuple[tuple[str, str, str], ...]:
    """
        Read a baseline file: the fingerprint, the rule and the path of each entry.

        Parameters
        ----------
        path : Path
            The file.
        shown : str
            The path as the messages name it.

        Returns
        ----------
        tuple[tuple[str, str, str], ...]
            `(fingerprint, rule, path)` of each entry, in file order.

        Raises
        ----------
        ConfigError
            The file is missing, unreadable, larger than `BASELINE_MAX_BYTES` (plan 37, HARDEN-47), or not a baseline
            file of a known schema (exit code 3).
    """
    hint: str = "Write it with: jccs check --baseline-write <path>"
    try:
        with open(path, "rb") as handle:
            raw: bytes = handle.read(BASELINE_MAX_BYTES + 1)
        if len(raw) > BASELINE_MAX_BYTES:
            raise ConfigError(f"baseline file '{shown}' is larger than {BASELINE_MAX_BYTES} bytes.", hint)
        document: Any = json.loads(raw.decode("utf-8"))
    except FileNotFoundError as error:
        raise ConfigError(f"baseline file '{shown}' does not exist.", hint) from error
    except (OSError, UnicodeDecodeError) as error:
        raise ConfigError(f"cannot read the baseline file '{shown}': {error}.", hint) from error
    except json.JSONDecodeError as error:
        raise ConfigError(f"baseline file '{shown}' is not valid JSON: {error.msg} (line {error.lineno}).", hint) from error
    if not isinstance(document, dict) or not isinstance(document.get("findings"), list):
        raise ConfigError(f"baseline file '{shown}' has no findings list.", hint)
    version: Any = document.get("schema_version")
    if not isinstance(version, int) or isinstance(version, bool) or not 1 <= version <= BASELINE_SCHEMA_VERSION:
        readable: str = "1" if BASELINE_SCHEMA_VERSION == 1 else f"1 to {BASELINE_SCHEMA_VERSION}"
        raise ConfigError(f"baseline file '{shown}' has schema_version {version!r}; this JCCS reads {readable}.", "Update JCCS, or write the file again.")
    entries: list[tuple[str, str, str]] = []
    for index, entry in enumerate(document["findings"], start=1):
        if not isinstance(entry, dict) or not all(isinstance(entry.get(key), str) and entry.get(key) for key in ENTRY_KEYS):
            raise ConfigError(f"baseline file '{shown}': finding {index} needs the strings {', '.join(ENTRY_KEYS)}.", hint)
        entries.append((entry["fingerprint"], entry["rule"], entry["path"]))
    return tuple(entries)


def apply_baseline(report: CheckReport, entries: tuple[tuple[str, str, str], ...], path: str, partial: bool = False) -> CheckReport:
    """
        Hide the known findings of a run (plan 32, TEAM-01): each entry of the baseline hides one finding with its
        fingerprint; the exit code and the outcome are computed again on the other findings (a crash or a time budget
        cut keeps its exit code).

        Parameters
        ----------
        report : CheckReport
            The report of the run (after `--fix` when fixing).
        entries : tuple[tuple[str, str, str], ...]
            `(fingerprint, rule, path)` of each entry (`read_baseline`).
        path : str
            The baseline file, as the summary names it.
        partial : bool
            Whether the run analysed part of the project (paths, `--changed-only`, `--only`): only the entries of an
            analysed file and of a rule that ran can count as fixed.

        Returns
        ----------
        CheckReport
            The report without the known findings, with `baseline` set.
    """
    left: Counter[str] = Counter(fingerprint for fingerprint, _, _ in entries)
    kept: list[Diagnostic] = []
    hidden: list[Diagnostic] = []
    for item in report.result.diagnostics:
        if left[item.fingerprint] > 0 and hideable(report, item):
            left[item.fingerprint] -= 1
            hidden.append(item)
        else:
            kept.append(item)
    analysed: set[str] = set(report.result.files_analyzed)
    ran: set[str] = {bound.rule.id for bound in report.plan.rules}
    fixed: int = 0
    for fingerprint, rule_id, entry_path in entries:
        if left[fingerprint] > 0 and (not partial or (entry_path in analysed and rule_id in ran)):
            left[fingerprint] -= 1
            fixed += 1
    outcome: Any = report.outcome
    if hidden and outcome.exit_code in RECOMPUTED_EXITS:
        outcome = describe_outcome(kept, fail_on=report.fail_on, max_errors=report.max_errors, strict_heuristics=report.strict_heuristics,
                                   limits=report.config.limits)
    return replace(report, result=replace(report.result, diagnostics=tuple(kept)), outcome=outcome, baseline=BaselineSummary(path, tuple(hidden), fixed))
