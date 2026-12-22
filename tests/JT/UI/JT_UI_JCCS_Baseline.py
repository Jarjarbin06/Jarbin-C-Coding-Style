import json
import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import Assertion, JarTest

from sources.engine.api import CheckOptions, CheckReport, check_project
from sources.insights.baseline import apply_baseline, read_baseline, write_baseline
from sources.ui.backend.check import CheckBackend, CheckRun, ReportModel
from sources.ui.backend.core import CoreBackend
from sources.ui.backend.project import ProjectBackend
from sources.ui.run_settings import SCOPE_CHANGED, RunSettings, summary
from sources.ui.tabs.findings.model import ViewFilters, candidate_rows
from tests.JT.UI.helpers import HEADER, make_project, make_services, temporary_global
from tests.JT.helpers import suite_exit_code


# Sample with a few minor findings (C-L3 spacing).
DIRTY: str = HEADER + "int main(void)\n{\n    int value = 1+2;\n    return value*3;\n}\n"


def JT_baseline_run_settings() -> None:
    """
        The Run panel fields of plan 36 (POLISH-03): `--baseline <file>`, `--no-baseline` (which wins over a file),
        `--changed-lines <ref>`; analysis fields of the Advanced section, in its summary; refusals of the conflicting
        and empty values.

        Returns
        ----------
        None
            Nothing.
    """
    argv: tuple[str, ...] = RunSettings(baseline="base.json", changed_lines=":staged").to_argv(None)
    Assertion(argv[argv.index("--baseline"):argv.index("--baseline") + 2] == ("--baseline", "base.json"), f"baseline argv: {argv}")
    Assertion(argv[argv.index("--changed-lines"):argv.index("--changed-lines") + 2] == ("--changed-lines", ":staged"), f"changed lines argv: {argv}")
    none: tuple[str, ...] = RunSettings(baseline="base.json", no_baseline=True).to_argv(None)
    Assertion("--no-baseline" in none and "--baseline" not in none, f"no baseline argv: {none}")
    Assertion(not {"--baseline", "--no-baseline", "--changed-lines"} & set(RunSettings().to_argv(None)), "default argv")
    Assertion.eq(RunSettings(baseline="b.json", changed_lines="HEAD").differing(), ["baseline", "changed_lines"], "differing fields")
    Assertion(RunSettings(baseline="b.json").analysis_key() != RunSettings().analysis_key(), "baseline is an analysis field")
    text: str = summary(RunSettings(no_baseline=True, changed_lines="HEAD"), "advanced")
    Assertion("no baseline" in text and "lines changed since HEAD" in text, f"summary: {text}")
    Assertion("changed_lines" in RunSettings(scope=SCOPE_CHANGED, changed_ref="HEAD", changed_lines="HEAD").errors(), "changed lines with Changed since")
    Assertion("changed_lines" in RunSettings(changed_lines="  ").errors(), "empty ref accepted")
    Assertion("baseline" in RunSettings(baseline="b.json", since_last=True).errors(), "baseline with since last")
    Assertion("baseline" not in RunSettings(baseline="b.json", no_baseline=True, since_last=True).errors(), "no baseline still refuses")
    restored: RunSettings = RunSettings.from_dict(RunSettings(baseline="b.json", no_baseline=True, changed_lines="HEAD").to_dict())
    Assertion.eq((restored.baseline, restored.no_baseline, restored.changed_lines), ("b.json", True, "HEAD"), "saved and restored")


def JT_baseline_known_rows() -> None:
    """
        The report model lists the findings a baseline hid in `known`, after the suppressed rows, never counted, and
        names the baseline; the Known toggle adds them to the candidate rows.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": DIRTY})
        report: CheckReport = check_project(root, CheckOptions())
        total: int = len(report.result.diagnostics)
        written: int = write_baseline(root / "base.json", report)
        hidden: CheckReport = apply_baseline(report, read_baseline(root / "base.json", "base.json"), "base.json")
        model: ReportModel | None = CheckBackend(make_services(env, root)).model(CheckRun(hidden, hidden), "info")
        assert model is not None
        Assertion(written > 0 and len(model.known) == written, f"known rows: {len(model.known)} of {written}")
        Assertion(all(row.known and not row.counted and row.index >= len(model.rows) + len(model.suppressed) for row in model.known), "known row fields")
        Assertion(not any(row.known for row in model.rows), "known row among the rows")
        Assertion.eq(len(model.rows) + len(model.known), total, "every finding once")
        Assertion.eq(model.baseline, "base.json", "baseline of the model")
        Assertion.eq(candidate_rows(model, ViewFilters()), model.shown, "toggle off")
        Assertion.eq(candidate_rows(model, ViewFilters(known=True)), model.shown + model.known, "toggle on")


def JT_baseline_maintenance_write() -> None:
    """
        `ProjectBackend.write_baseline` checks the whole project without baseline and writes every finding to the file
        it names, with the message of the command.

        Returns
        ----------
        None
            Nothing.
    """
    with temporary_global() as env, tempfile.TemporaryDirectory() as directory:
        root: Path = make_project(Path(directory) / "demo", {"src/main.c": DIRTY})
        services = make_services(env, root)
        message: str = ProjectBackend(services, CoreBackend(services)).write_baseline(root, ".JCCS/baseline.json")
        document = json.loads((root / ".JCCS" / "baseline.json").read_text(encoding="utf-8"))
        count: int = len(document["findings"]) if isinstance(document, dict) and "findings" in document else -1
        Assertion(message.startswith("baseline written to .JCCS/baseline.json: ") and count > 0 and message.endswith(f": {count} finding(s)"), f"message: {message}")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the baseline and changed lines in `jccs ui` (plan 36, POLISH-03).
JTT_JCCS_UI_Baseline: JarTest = JarTest()
JTT_JCCS_UI_Baseline.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_UI_Baseline.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_UI_Baseline))
