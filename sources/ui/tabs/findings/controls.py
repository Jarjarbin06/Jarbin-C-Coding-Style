from sources.ui.controls import Control


# Commands and flags reached from the findings tab (rows of ui/00 section 4.2, ui/04 section 11).
CONTROLS: tuple[Control, ...] = (
    Control("check", "min_severity", "findings.min_severity", "Findings min (< >), run panel Display"),
    Control("check", "since_last", "findings.since_last", "Findings n toggle and the Overview NEW tile"),
    Control("check", "group_by", "findings.group", "Findings group mode (b), export text layout"),
    Control("check", "top", "findings.top", "Findings Top N (t), export text layout"),
    Control("check", "summary_only", "findings.summary", "Findings summary view (=), export option"),
    Control("check", "explain", "findings.detail", "Detail line and why pane (always); Explain in exports"),
    Control("check", "format", "findings.export", "Export dialog: format of each target"),
    Control("check", "output", "findings.export", "Export dialog: path of each target"),
    Control("check", "report", "findings.export", "Export dialog: several targets"),
    Control("check", "max_annotations", "findings.export.github", "Export dialog: max annotations of github targets"),
    Control("check", "show_suppressed", "findings.suppressed", "Findings Suppressed toggle (u); the detail line names the directive"),
    Control("check", "no_suppressions", "findings.suppressed", "jccs ui --no-suppressions: every check of the session honours no directive"),
)
