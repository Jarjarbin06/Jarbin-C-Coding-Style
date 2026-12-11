from sources.ui.controls import Control


# Commands and flags reached from the rules tab and the Explain viewer (rows of ui/00 sections 4.4 and 4.5).
CONTROLS: tuple[Control, ...] = (
    Control("rule", None, "rules", "Rules tab (3)"),
    Control("rule", "list", "rules.catalogue.tree", "Catalogue tree of every rule with its project state"),
    Control("rule", "category", "rules.catalogue.category_filter", "Category filter of the Catalogue"),
    Control("rule", "search", "rules.catalogue.search", "Search field of the Catalogue (rule --search semantics)"),
    Control("rule", "show", "rules.detail", "Detail sub-tab of the selected rule"),
    Control("rule", "create", "rules.custom.new", "New custom rule modal (n), from the template"),
    Control("rule", "language", "rules.custom.new.language", "Language field of the New custom rule modal (Not set: a C rule)"),
    Control("rule", "set", "rules.editor", "Editor fields: arguments, severity, globs, checks"),
    Control("rule", "enable", "rules.catalogue.toggle", "Catalogue box (Space) and Editor Enabled radio"),
    Control("rule", "disable", "rules.catalogue.toggle", "Catalogue box (Space), Editor Enabled radio, Explain viewer Disable"),
    Control("rule", "delete", "rules.custom.delete", "Delete a custom rule (Delete), with confirmation"),
    Control("rule", "reset", "rules.reset", "Reset the rule (U), with the diffs"),
    Control("rule", "duplicate", "rules.duplicate", "Duplicate as custom (D)"),
    Control("rule", "validate", "rules.custom.validation", "Live validation, F9 and Validate a file... (V)"),
    Control("rule", "import_rule", "rules.custom.import", "Import a rule file (I)"),
    Control("rule", "export", "rules.export", "Export the rule file (O)"),
    Control("rule", "json", "rules.copy_json", "Copy as JSON (c): --list, --show, --search; c in the validation modal"),
    Control("rule", "list_rulesets", "rules.catalogue.tree", "Package and ruleset levels of the Catalogue tree (selected or not selected)"),
    Control("rule", "ruleset", "run_panel.rules", "The Rules tab follows the Ruleset fields of the Run panel and jccs ui --ruleset"),
    Control("explain", None, "explain.viewer", "Explain viewer (E, e, palette Explain: <code>)"),
    Control("explain", "list", "rules.explain", "Explain sub-tab of the Rules tab"),
    Control("explain", "examples", "explain.viewer.examples_mode", "Examples mode of the viewer (v): all"),
    Control("explain", "no_examples", "explain.viewer.examples_mode", "Examples mode of the viewer (v): hidden"),
    Control("explain", "config", "explain.viewer.effective_values", "The session configuration file (-c) gives the values"),
    Control("explain", "root", "explain.viewer.effective_values", "The open project gives the values"),
    Control("explain", "json", "explain.viewer.copy_json", "Copy JSON (c) in the viewer; c copies --list --json in the browser"),
    Control("explain", "ruleset", "rules.explain", "Explain sub-tab groups the codes by ruleset; the viewer explains a code of every set"),
)
