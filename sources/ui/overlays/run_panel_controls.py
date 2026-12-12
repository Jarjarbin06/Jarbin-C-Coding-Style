from sources.constants import CONSOLE_ONLY
from sources.ui.controls import Control


# `check` flags of the run panel (ui/00 section 4.2, ui/04 section 11) and the console-only ones (UIC-07).
CONTROLS: tuple[Control, ...] = (
    Control("check", "root", "run_panel.scope", "Scope: whole project, paths, changed files, a list; the root is the open project"),
    Control("check", "exclude", "run_panel.files", "Files: exclude globs of the run"),
    Control("check", "include", "run_panel.files", "Files: include globs of the run"),
    Control("check", "ruleset", "run_panel.rules", "Rules: Ruleset of each language"),
    Control("check", "only", "run_panel.rules", "Rules: Only these rules"),
    Control("check", "override", "run_panel.overrides", "Overrides: argument overrides of the run"),
    Control("check", "verbose", "run_panel.advanced.trace", "Advanced: Trace Verbose (job log)"),
    Control("check", "super_verbose", "run_panel.advanced.trace", "Advanced: Trace Super verbose (job log)"),
    Control("check", "json_log", "run_panel.advanced.log_format", "Advanced: run log format JSON"),
    Control("check", "no_log", "run_panel.advanced.run_log", "Advanced: Write a run log (off gives --no-log)"),
    Control("check", "show_log", "run_panel.advanced.show_log", "Advanced: Open the log after each run"),
    Control("check", "config", "run_panel.advanced.config", "Advanced: configuration file of the project (Change... opens Project > Configuration)"),
    Control("check", "fail_on", "run_panel.outcome", "Outcome: Fail on"),
    Control("check", "strict", "run_panel.outcome", "Outcome: Strict"),
    Control("check", "max_errors", "run_panel.outcome", "Outcome: Max errors"),
    Control("check", "changed_only", "run_panel.scope", "Scope: Changed since <ref>, ref picker with :staged"),
    Control("check", "baseline", "run_panel.advanced.disabled", "Advanced: Baseline, shown disabled (not available yet)"),
    Control("check", "parallel", "run_panel.advanced.parallel", "Advanced: Parallel workers, auto or a number >= 1 (-p, --parallel)"),
    Control("check", "timeout", "run_panel.advanced.disabled", "Advanced: Timeout, shown disabled (not available yet)"),
    Control("check", "cache", "run_panel.advanced.cache", "Advanced: Cache Directory"),
    Control("check", "no_cache", "run_panel.advanced.cache", "Advanced: Cache Off"),
    Control("check", "no_history", "run_panel.advanced.history", "Advanced: Record in history (off gives --no-history)"),
    Control("check", "stdin_filelist", "run_panel.scope", "Scope: Paths from a list (paste or load)"),
    Control("check", "null", "run_panel.scope", "Scope: NUL-separated list"),
    Control("check", "silent", CONSOLE_ONLY, "Output level of the text report: the UI always shows everything"),
    Control("check", "super_silent", CONSOLE_ONLY, "Output level of the text report"),
    Control("check", "extreme_silent", CONSOLE_ONLY, "Output level of the text report"),
    Control("check", "ci", CONSOLE_ONLY, "Non-interactive bundle"),
    Control("check", "exit_zero", CONSOLE_ONLY, "Exit codes do not exist in the UI"),
    Control("check", "stdin", CONSOLE_ONLY, "Unsaved editor buffers: the UI edits nothing"),
    Control("check", "stdin_filename", CONSOLE_ONLY, "Name of an unsaved editor buffer"),
)
