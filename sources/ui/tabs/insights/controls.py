from sources.ui.controls import Control


# Commands and flags reached from the insights tab (rows of ui/00 section 4.6, ui/07 section 13).
CONTROLS: tuple[Control, ...] = (
    Control("history", None, "insights.history", "History sub-tab: chart and run table"),
    Control("history", "root", "insights.session-root", "The session project root"),
    Control("history", "limit", "insights.history.range", "Range menu (last 20, 50, 100, 500, all, custom)"),
    Control("history", "since", "insights.history.range", "Since menu (any, 1, 7, 30, 90 days, custom)"),
    Control("history", "all_scopes", "insights.history.partial", "Partial runs toggle (a)"),
    Control("history", "graph", "insights.history.chart", "Run chart"),
    Control("history", "metric", "insights.history.metric", "Metric switch (M, legend)"),
    Control("history", "forget", "insights.history.forget", "Forget this project (F), asked first"),
    Control("history", "all", "insights.history.forget-all", "Forget all projects (typed confirmation)"),
    Control("history", "yes", "insights.history.forget", "Passed after the confirmation of the UI"),
    Control("history", "json", "insights.history.export", "Copy JSON (c), save JSON (Ctrl+S)"),
    Control("stats", None, "insights.stats", "Stats sub-tab"),
    Control("stats", "root", "insights.session-root", "The session project root"),
    Control("stats", "by", "insights.stats.sections", "Sections checklist (b)"),
    Control("stats", "top", "insights.stats.top", "Top field (+, -)"),
    Control("stats", "all_rows", "insights.stats.all-rows", "All rows toggle (a)"),
    Control("stats", "graph", "insights.stats.view", "Bars view (v)"),
    Control("stats", "json", "insights.stats.export", "Copy JSON (c), save JSON (Ctrl+S)"),
    Control("stats", "fail_on", "insights.stats.fail-on", "Fail on menu (f)"),
    Control("stats", "min_severity", "insights.stats.min-severity", "Min severity (<, >)"),
    Control("score", None, "insights.score", "Score sub-tab"),
    Control("score", "root", "insights.session-root", "The session project root"),
    Control("score", "json", "insights.score.export", "Copy JSON (c), save JSON (Ctrl+S)"),
    Control("score", "badge", "insights.score.badge", "Save badge (b)"),
    Control("score", "shields", "insights.score.shields", "Copy shields JSON (B), save shields JSON (menu, palette)"),
    Control("score", "fail_under", "insights.score.fail-under", "Fail under marker and status (u)"),
    Control("score", "strict", "insights.score.strict", "Strict toggle (t)"),
)
