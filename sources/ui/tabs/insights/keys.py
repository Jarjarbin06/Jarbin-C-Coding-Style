from sources.ui.keymap import KeyBinding


# Keymap scope of the whole Insights tab.
SCOPE: str = "insights"

# Keymap scope of the History sub-tab.
SCOPE_HISTORY: str = "insights.history"

# Keymap scope of the Stats sub-tab.
SCOPE_STATS: str = "insights.stats"

# Keymap scope of the Score sub-tab.
SCOPE_SCORE: str = "insights.score"

# Keys of the whole tab (ui/07 section 8).
TAB_KEYS: tuple[KeyBinding, ...] = (
    KeyBinding("insights.record", ("exclamation_mark",), SCOPE, "Record a full check"),
    KeyBinding("insights.copy_json", ("c",), SCOPE, "Copy JSON"),
    KeyBinding("insights.save_json", ("ctrl+s",), SCOPE, "Save JSON"),
    KeyBinding("insights.copy_command", ("K",), SCOPE, "Copy the equivalent command", show=False),
)

# Keys of History (ui/07 sections 4 and 8).
HISTORY_KEYS: tuple[KeyBinding, ...] = (
    KeyBinding("insights.range", ("l",), SCOPE_HISTORY, "Range"),
    KeyBinding("insights.partial", ("a",), SCOPE_HISTORY, "Partial runs"),
    KeyBinding("insights.metric", ("M",), SCOPE_HISTORY, "Next metric"),
    KeyBinding("insights.compare", ("enter",), SCOPE_HISTORY, "Compare", show=False),
    KeyBinding("insights.mark", ("m",), SCOPE_HISTORY, "Mark for a two-run compare", show=False),
    KeyBinding("insights.forget", ("F",), SCOPE_HISTORY, "Forget this project"),
    KeyBinding("insights.copy_commit", ("y",), SCOPE_HISTORY, "Copy the commit", show=False),
    KeyBinding("insights.copy_run", ("Y",), SCOPE_HISTORY, "Copy the run", show=False),
    KeyBinding("insights.sort", ("s",), SCOPE_HISTORY, "Sort on the column", show=False, palette=False),
    KeyBinding("insights.reverse_sort", ("S",), SCOPE_HISTORY, "Sort on the column, descending", show=False, palette=False),
    KeyBinding("insights.run_menu", ("full_stop",), SCOPE_HISTORY, "Run menu", show=False, palette=False),
    KeyBinding("insights.chart_previous", ("left",), SCOPE_HISTORY, "Previous run (chart)", show=False, palette=False),
    KeyBinding("insights.chart_next", ("right",), SCOPE_HISTORY, "Next run (chart)", show=False, palette=False),
    KeyBinding("insights.chart_oldest", ("home",), SCOPE_HISTORY, "Oldest run (chart)", show=False, palette=False),
    KeyBinding("insights.chart_newest", ("end",), SCOPE_HISTORY, "Newest run (chart)", show=False, palette=False),
)

# Keys of Stats (ui/07 sections 5 and 8).
STATS_KEYS: tuple[KeyBinding, ...] = (
    KeyBinding("insights.sections", ("b",), SCOPE_STATS, "Sections"),
    KeyBinding("insights.view", ("v",), SCOPE_STATS, "Table or bars"),
    KeyBinding("insights.top_up", ("plus",), SCOPE_STATS, "Top up", show=False),
    KeyBinding("insights.top_down", ("minus",), SCOPE_STATS, "Top down", show=False),
    KeyBinding("insights.all_rows", ("a",), SCOPE_STATS, "All rows"),
    KeyBinding("insights.fail_on", ("f",), SCOPE_STATS, "Fail on"),
    KeyBinding("insights.min_down", ("less_than_sign",), SCOPE_STATS, "Min severity down", show=False),
    KeyBinding("insights.min_up", ("greater_than_sign",), SCOPE_STATS, "Min severity up", show=False),
    KeyBinding("insights.open_row", ("enter",), SCOPE_STATS, "Findings of the row, or the Next action", show=False),
    KeyBinding("insights.explain_row", ("e",), SCOPE_STATS, "Explain the rule of the row", show=False),
)

# Keys of Score (ui/07 sections 6 and 8).
SCORE_KEYS: tuple[KeyBinding, ...] = (
    KeyBinding("insights.strict", ("t",), SCOPE_SCORE, "Strict"),
    KeyBinding("insights.fail_under", ("u",), SCOPE_SCORE, "Fail under"),
    KeyBinding("insights.badge", ("b",), SCOPE_SCORE, "Save badge"),
    KeyBinding("insights.shields", ("B",), SCOPE_SCORE, "Copy shields JSON"),
    KeyBinding("insights.open_badge", ("o",), SCOPE_SCORE, "Open the saved badge (badge dialog)", show=False, palette=False),
    KeyBinding("insights.spark_open", ("enter",), SCOPE_SCORE, "History at the run of the sparkline", show=False),
)

# Keys of the insights tab (scope "insights", sub-tabs "insights.<sub-tab>").
KEYS: tuple[KeyBinding, ...] = (*TAB_KEYS, *HISTORY_KEYS, *STATS_KEYS, *SCORE_KEYS)
