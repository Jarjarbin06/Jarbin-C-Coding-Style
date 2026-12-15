from dataclasses import replace

from sources.constants import SEVERITY_RANK
from sources.engine.api import CheckReport, SinceLast
from sources.insights.snapshot import Snapshot


def compare_since_last(shown: CheckReport, analysed: CheckReport, reference: Snapshot | None, partial: bool, selection: str) -> CheckReport:
    """
        `check --since-last` (plan 13, section 5.3): keep the shown diagnostics whose fingerprint is not in the reference
        run, and count the reference diagnostics (at or above the shown severity) that no longer appear among the
        analysed files. Only unsuppressed findings are compared: a reference finding that an inline directive now
        suppresses counts in `suppressed`, never in `fixed`, and a finding whose directive was removed is new (plan 25,
        section 7.6). The exit code is not changed. When the reference run had other addons or addon versions,
        the reference summary gets `addons_changed: true` (plan 18, section 10.5; absent otherwise, so vanilla
        reports do not change).

        Parameters
        ----------
        shown : CheckReport
            Report after --min-severity.
        analysed : CheckReport
            Report before the display filters (every diagnostic).
        reference : Snapshot | None
            Snapshot of the last recorded full run, or None.
        partial : bool
            Whether the current run is partial (paths, --changed-only...): only analysed paths count as fixed.
        selection : str
            Selection signature of the current run (a different one is reported in the reference).

        Returns
        ----------
        CheckReport
            The shown report holding only the new diagnostics, with `since_last` set.
    """
    if reference is None:
        return replace(shown, since_last=SinceLast(None, len(shown.result.diagnostics), 0))
    known: set[str] = {item.fingerprint for item in reference.diagnostics if item.fingerprint and not item.suppressed}
    now: set[str] = {item.fingerprint for item in analysed.result.diagnostics}
    hidden_now: set[str] = {item.fingerprint for item in analysed.result.suppressed}
    analysed_paths: set[str] = set(analysed.result.files_analyzed)
    new = tuple(item for item in shown.result.diagnostics if item.fingerprint not in known)
    minimum: int = SEVERITY_RANK[shown.min_severity]
    gone: list[str] = [
        item.fingerprint for item in reference.diagnostics
        if item.fingerprint and not item.suppressed and SEVERITY_RANK[item.severity] >= minimum and item.fingerprint not in now
        and (not partial or item.path in analysed_paths)
    ]
    suppressed: int = sum(1 for fingerprint in gone if fingerprint in hidden_now)
    fixed: int = len(gone) - suppressed
    run = reference.run
    summary: dict[str, object] = {
        "id": run.get("id"), "started_at": run.get("started_at"), "version": run.get("version"),
        "selection_changed": run.get("selection") != selection,
    }
    if dict(run.get("addons") or {}) != dict(analysed.addons.versions):
        summary["addons_changed"] = True
    return replace(shown, result=replace(shown.result, diagnostics=new), since_last=SinceLast(summary, len(new), fixed, suppressed))
