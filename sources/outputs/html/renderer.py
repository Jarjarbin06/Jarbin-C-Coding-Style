import json
from collections.abc import Callable, Iterable
from html import escape
from typing import Any

from sources.constants import PROGRAM_NAME, PROGRAM_VERSION, SEVERITY_ORDER
from sources.diagnostics.model import Diagnostic
from sources.engine.outcome import limits_sentence
from sources.enums import ExitCode, SeverityLevel
from sources.outputs.json.renderer import diagnostic_object, json_document, shown_diagnostics
from sources.outputs.report import ReportView
from sources.outputs.stream import collect, stream_document
from sources.outputs.terminal.renderer import suppression_line


# Source lines shown before and after the line of a diagnostic in its excerpt.
CONTEXT_LINES: int = 2

# Columns a tabulation advances to in excerpts (the Epitech C Coding Style indents with 4 spaces).
TAB_SIZE: int = 4

# Size and margins of the History charts, in SVG units (plan 36, POLISH-07).
CHART_WIDTH: int = 480
CHART_HEIGHT: int = 170
CHART_LEFT: int = 36
CHART_RIGHT: int = 10
CHART_TOP: int = 10
CHART_BOTTOM: int = 22

# Rules of the rule chart of the History section.
HISTORY_TOP_RULES: int = 5

# CSS classes of the lines of the rule trend chart, one per ranked rule (plan 36, POLISH-10).
RULE_LINE_CLASSES: tuple[str, ...] = tuple(f"rule-{index}" for index in range(HISTORY_TOP_RULES))

# Inline style sheet: light and dark themes (system or chosen), sticky toolbar, printable, no network access.
STYLE: str = """
:root { color-scheme: light; --bg: #ffffff; --fg: #1f2328; --muted: #59636e; --line: #d1d9e0; --card: #f6f8fa;
        --hover: #eef1f4; --accent: #1f6feb; --ok: #1a7f37; --ko: #cf222e; --hit: #fff8c5;
        --info: #0969da; --minor: #9a6700; --major: #d1242f; --fatal: #8250df; --review: #59636e; }
:root[data-theme="dark"] { color-scheme: dark; --bg: #0d1117; --fg: #e6edf3; --muted: #9198a1; --line: #3d444d;
        --card: #151b23; --hover: #1f2630; --accent: #4493f8; --ok: #3fb950; --ko: #f85149; --hit: #3b2e00;
        --info: #4493f8; --minor: #d29922; --major: #f85149; --fatal: #ab7df8; --review: #9198a1; }
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) { color-scheme: dark; --bg: #0d1117; --fg: #e6edf3; --muted: #9198a1;
        --line: #3d444d; --card: #151b23; --hover: #1f2630; --accent: #4493f8; --ok: #3fb950; --ko: #f85149;
        --hit: #3b2e00; --info: #4493f8; --minor: #d29922; --major: #f85149; --fatal: #ab7df8; --review: #9198a1; }
}
* { box-sizing: border-box; }
html { scroll-padding-top: 96px; }
body { margin: 0; background: var(--bg); color: var(--fg); font: 14px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; }
main { max-width: 1180px; margin: 0 auto; padding: 16px; }
h1 { font-size: 1.45rem; margin: 0; }
h2 { font-size: 1.1rem; margin: 28px 0 10px; }
code, pre, .mono { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 0.85rem; }
button, select, input { font: inherit; color: var(--fg); background: var(--card); border: 1px solid var(--line);
                        border-radius: 6px; padding: 4px 10px; }
button { cursor: pointer; } button:hover { background: var(--hover); }
button:focus-visible, select:focus-visible, input:focus-visible, summary:focus-visible, a:focus-visible {
  outline: 2px solid var(--accent); outline-offset: 2px; }
a { color: var(--accent); }
.no-js .js-only { display: none !important; }
header.top { display: flex; flex-wrap: wrap; align-items: center; gap: 12px; justify-content: space-between; }
.title { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.badge { display: inline-block; border-radius: 999px; padding: 2px 12px; font-weight: 700; font-size: 0.8rem;
         color: #ffffff; letter-spacing: 0.04em; }
.badge.passed { background: var(--ok); } .badge.failed { background: var(--ko); }
.meta { color: var(--muted); margin: 6px 0 0; overflow-wrap: anywhere; }
.actions { display: flex; gap: 8px; flex-wrap: wrap; }
.cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(130px, 1fr)); gap: 8px; margin: 0; padding: 0;
         list-style: none; }
.card { width: 100%; text-align: left; background: var(--card); border: 1px solid var(--line); border-radius: 8px;
        padding: 8px 12px; border-left: 4px solid var(--muted); }
.card strong { display: block; font-size: 1.4rem; line-height: 1.2; }
.card span { color: var(--muted); font-size: 0.85rem; }
.card.sev-info { border-left-color: var(--info); } .card.sev-minor { border-left-color: var(--minor); }
.card.sev-major { border-left-color: var(--major); } .card.sev-fatal { border-left-color: var(--fatal); }
.card.kind-findings { border-left-color: var(--accent); } .card.kind-fixed { border-left-color: var(--ok); }
.bar { display: flex; height: 10px; border-radius: 5px; overflow: hidden; background: var(--line); margin: 12px 0 0; }
.bar span { display: block; height: 100%; }
.bar .sev-info { background: var(--info); } .bar .sev-minor { background: var(--minor); }
.bar .sev-major { background: var(--major); } .bar .sev-fatal { background: var(--fatal); }
.outcome { margin: 12px 0 0; font-weight: 600; }
.outcome.failed { color: var(--ko); } .outcome.passed { color: var(--ok); }
.thresholds { color: var(--muted); margin: 4px 0 0; }
.suppressed-line { color: var(--muted); margin: 4px 0 0; }
.toolbar { position: sticky; top: 0; z-index: 2; background: var(--bg); border-bottom: 1px solid var(--line);
           padding: 10px 0; display: flex; flex-wrap: wrap; gap: 10px 16px; align-items: end; }
.toolbar label { display: flex; flex-direction: column; gap: 2px; color: var(--muted); font-size: 0.8rem; }
.toolbar input[type="search"] { min-width: 240px; }
.toolbar fieldset { border: 0; margin: 0; padding: 0; display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
.toolbar legend { color: var(--muted); font-size: 0.8rem; padding: 0; margin-bottom: 2px; float: left; width: 100%; }
.toolbar .chip { flex-direction: row; color: var(--fg); }
.chip { display: inline-flex; align-items: center; gap: 4px; border: 1px solid var(--line); border-radius: 999px;
        padding: 2px 10px; cursor: pointer; font-size: 0.8rem; user-select: none; }
.chip input { margin: 0; accent-color: var(--accent); }
#shown { color: var(--muted); margin: 0; margin-left: auto; }
details.group { border: 1px solid var(--line); border-radius: 8px; margin: 10px 0; background: var(--bg); }
details.group > summary { list-style: none; cursor: pointer; padding: 8px 12px; display: flex; gap: 10px;
                          align-items: center; flex-wrap: wrap; background: var(--card); border-radius: 8px; }
details.group[open] > summary { border-bottom: 1px solid var(--line); border-radius: 8px 8px 0 0; }
details.group > summary::-webkit-details-marker, details.more > summary::-webkit-details-marker { display: none; }
details.group > summary::before, details.more > summary::before { content: "\\25B8"; color: var(--muted);
  transition: transform 0.15s; display: inline-block; }
details[open].group > summary::before, details[open].more > summary::before { transform: rotate(90deg); }
.group-name { font-weight: 600; overflow-wrap: anywhere; }
.group-title { color: var(--muted); }
.counts { margin-left: auto; display: flex; gap: 6px; }
.count { border-radius: 999px; padding: 0 8px; font-size: 0.75rem; font-weight: 600; background: var(--hover); }
.count.sev-info { color: var(--info); } .count.sev-minor { color: var(--minor); }
.count.sev-major { color: var(--major); } .count.sev-fatal { color: var(--fatal); }
article.item { padding: 8px 12px; border-top: 1px solid var(--line); }
article.item:first-of-type { border-top: 0; }
article.item:target { background: var(--hit); }
.head { display: flex; flex-wrap: wrap; gap: 6px 10px; align-items: baseline; }
.sev { font-weight: 700; text-transform: uppercase; font-size: 0.7rem; border-radius: 4px; padding: 1px 6px;
       border: 1px solid currentColor; }
.sev-info { color: var(--info); } .sev-minor { color: var(--minor); }
.sev-major { color: var(--major); } .sev-fatal { color: var(--fatal); }
.where { color: var(--muted); text-decoration: none; }
.where:hover { text-decoration: underline; }
.msg { flex: 1 1 320px; }
.tag { font-size: 0.7rem; border-radius: 4px; padding: 1px 6px; background: var(--hover); color: var(--review); }
.tag.counted { color: var(--ko); }
.copy { font-size: 0.75rem; padding: 0 8px; }
details.more { margin: 6px 0 0; }
details.more > summary { cursor: pointer; color: var(--muted); font-size: 0.8rem; list-style: none; }
.code { margin: 6px 0 0; border: 1px solid var(--line); border-radius: 6px; overflow-x: auto; background: var(--card); }
.code .row { display: flex; white-space: pre; }
.code .ln { flex: 0 0 auto; min-width: 4.5em; text-align: right; padding: 0 10px 0 6px; color: var(--muted);
            user-select: none; border-right: 1px solid var(--line); }
.code .txt { padding: 0 10px; }
.code .row.hit { background: var(--hit); }
.code .row.caret .txt { color: var(--ko); font-weight: 700; }
.about { margin: 8px 0 0; color: var(--muted); }
.about dt { font-weight: 600; color: var(--fg); }
.about dd { margin: 0 0 6px; }
details.explain > summary { color: var(--fg); }
details.explain > summary .lead { color: var(--muted); }
.explain-body { margin: 6px 0 0 18px; }
.explain-body p { margin: 0 0 6px; }
.explain-body .label { font-weight: 600; }
.table { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; }
th, td { text-align: left; vertical-align: top; padding: 6px 8px; border-bottom: 1px solid var(--line); }
th { color: var(--muted); font-weight: 600; font-size: 0.85rem; }
th button { all: unset; cursor: pointer; }
th[aria-sort="ascending"] button::after { content: " \\25B2"; } th[aria-sort="descending"] button::after { content: " \\25BC"; }
td.num, th.num { text-align: right; }
.linkish { background: none; border: 0; padding: 0; color: var(--accent); cursor: pointer; }
.empty { color: var(--muted); }
footer { color: var(--muted); font-size: 0.8rem; margin: 32px 0 0; border-top: 1px solid var(--line); padding-top: 8px; }
.charts { display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 12px; }
.chart { background: var(--card); border: 1px solid var(--line); border-radius: 8px; padding: 8px 12px; margin: 0; }
.chart figcaption { font-weight: 600; margin-bottom: 4px; }
.chart svg { width: 100%; height: auto; display: block; }
.chart .axis { stroke: var(--line); stroke-width: 1; } .chart text { fill: var(--muted); font-size: 11px; }
.chart .line { fill: none; stroke-width: 2; } .chart .line.score { stroke: var(--accent); }
.chart .line.sev-info { stroke: var(--info); } .chart .line.sev-minor { stroke: var(--minor); }
.chart .line.sev-major { stroke: var(--major); } .chart .line.sev-fatal { stroke: var(--fatal); }
.chart circle.score { fill: var(--accent); } .chart circle.sev-info, .chart rect.sev-info { fill: var(--info); }
.chart circle.sev-minor, .chart rect.sev-minor { fill: var(--minor); } .chart circle.sev-major, .chart rect.sev-major { fill: var(--major); }
.chart circle.sev-fatal, .chart rect.sev-fatal { fill: var(--fatal); }
.legend { display: flex; gap: 12px; flex-wrap: wrap; color: var(--muted); font-size: 0.8rem; margin: 4px 0 0; padding: 0; list-style: none; }
.legend li::before { content: ""; display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 4px;
                     background: var(--muted); vertical-align: middle; }
.legend .sev-info::before { background: var(--info); } .legend .sev-minor::before { background: var(--minor); }
.legend .sev-major::before { background: var(--major); } .legend .sev-fatal::before { background: var(--fatal); }
.chart .line.rule-0 { stroke: var(--accent); } .chart circle.rule-0, .legend .rule-0::before { fill: var(--accent); background: var(--accent); }
.chart .line.rule-1 { stroke: #bf3989; } .chart circle.rule-1, .legend .rule-1::before { fill: #bf3989; background: #bf3989; }
.chart .line.rule-2 { stroke: var(--ok); } .chart circle.rule-2, .legend .rule-2::before { fill: var(--ok); background: var(--ok); }
.chart .line.rule-3 { stroke: var(--minor); } .chart circle.rule-3, .legend .rule-3::before { fill: var(--minor); background: var(--minor); }
.chart .line.rule-4 { stroke: var(--fatal); } .chart circle.rule-4, .legend .rule-4::before { fill: var(--fatal); background: var(--fatal); }
@media (max-width: 640px) { .counts { margin-left: 0; } #shown { margin-left: 0; } .toolbar { position: static; } }
@media print { .toolbar, .actions, .copy { display: none !important; } main { padding: 0; }
               details.group, article.item { break-inside: avoid; } }
"""

# Inline script: theme switch, filters (text, severity, kind, ruleset), grouping (file, rule, none), expand and collapse,
# sortable rule table, copy of a location, download of the embedded JSON report. Without it the page still shows every
# group open, grouped by file.
SCRIPT: str = """
(function () {
  "use strict";
  var root = document.documentElement;
  root.classList.remove("no-js");
  root.classList.add("js");
  function remember(key, value) {
    try {
      if (value === undefined) { return window.localStorage.getItem(key); }
      window.localStorage.setItem(key, value);
    } catch (error) { return null; }
    return null;
  }
  var themes = ["auto", "light", "dark"];
  var themeButton = document.getElementById("theme");
  function setTheme(theme) {
    if (themes.indexOf(theme) === -1) { theme = "auto"; }
    if (theme === "auto") { root.removeAttribute("data-theme"); } else { root.setAttribute("data-theme", theme); }
    themeButton.textContent = "Theme: " + theme;
    themeButton.dataset.theme = theme;
    remember("jccs-theme", theme);
  }
  setTheme(remember("jccs-theme") || "auto");
  themeButton.addEventListener("click", function () {
    setTheme(themes[(themes.indexOf(themeButton.dataset.theme) + 1) % themes.length]);
  });
  document.getElementById("download").addEventListener("click", function () {
    var data = document.getElementById("jccs-report").textContent;
    var link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([data], { type: "application/json" }));
    link.download = "jccs-report.json";
    document.body.appendChild(link);
    link.click();
    link.remove();
  });
  window.addEventListener("beforeprint", function () {
    document.querySelectorAll("details").forEach(function (node) { node.open = true; });
  });
  var sortable = document.getElementById("rules-table");
  if (sortable) {
    sortable.querySelectorAll("th button").forEach(function (button, column) {
      var ascending = false;
      button.addEventListener("click", function () {
        var body = sortable.tBodies[0];
        var rows = Array.prototype.slice.call(body.rows);
        ascending = !ascending;
        sortable.querySelectorAll("th").forEach(function (cell) { cell.removeAttribute("aria-sort"); });
        button.parentNode.setAttribute("aria-sort", ascending ? "ascending" : "descending");
        rows.sort(function (a, b) {
          var x = a.cells[column].dataset.sort, y = b.cells[column].dataset.sort;
          var order = isNaN(x) || isNaN(y) ? x.localeCompare(y) : Number(x) - Number(y);
          return ascending ? order : -order;
        });
        rows.forEach(function (row) { body.appendChild(row); });
      });
    });
  }
  var list = document.getElementById("items");
  var form = document.getElementById("filters");
  if (!list || !form) { return; }
  var items = Array.prototype.slice.call(list.querySelectorAll("article.item"));
  var counter = document.getElementById("shown");
  var severities = ["fatal", "major", "minor", "info"];
  function element(tag, className, text) {
    var node = document.createElement(tag);
    if (className) { node.className = className; }
    if (text !== undefined) { node.textContent = text; }
    return node;
  }
  function regroup(by) {
    items.forEach(function (item) { item.remove(); });
    list.textContent = "";
    if (by === "none") {
      var flat = element("div", "group flat");
      items.slice().sort(function (a, b) { return Number(a.dataset.order) - Number(b.dataset.order); })
        .forEach(function (item) { flat.appendChild(item); });
      list.appendChild(flat);
      return;
    }
    var groups = {}, keys = [];
    items.forEach(function (item) {
      var key = by === "rule" ? item.dataset.rule : item.dataset.file;
      if (!groups[key]) { groups[key] = []; keys.push(key); }
      groups[key].push(item);
    });
    if (by === "rule") {
      keys.sort(function (a, b) { return groups[b].length - groups[a].length || a.localeCompare(b); });
    } else {
      keys.sort();
    }
    keys.forEach(function (key) {
      var first = groups[key][0];
      var group = element("details", "group");
      group.open = true;
      var summary = element("summary");
      summary.appendChild(element(by === "rule" ? "code" : "span", "group-name", by === "rule" ? first.dataset.code : key));
      if (by === "rule") { summary.appendChild(element("span", "group-title", first.dataset.title)); }
      summary.appendChild(element("span", "counts"));
      group.appendChild(summary);
      groups[key].forEach(function (item) { group.appendChild(item); });
      list.appendChild(group);
    });
  }
  function apply() {
    var text = form.elements.search.value.trim().toLowerCase();
    var kind = form.elements.kind.value;
    var ruleset = form.elements.ruleset ? form.elements.ruleset.value : "";
    var allowed = {};
    form.querySelectorAll("input[name=severity]").forEach(function (box) { allowed[box.value] = box.checked; });
    var shown = 0;
    items.forEach(function (item) {
      var visible = allowed[item.dataset.severity] !== false
        && (kind === "all" || item.dataset.kind === kind)
        && (!ruleset || item.dataset.ruleset === ruleset)
        && (!text || item.dataset.search.indexOf(text) !== -1);
      item.hidden = !visible;
      if (visible) { shown += 1; }
    });
    list.querySelectorAll("details.group").forEach(function (group) {
      var visible = Array.prototype.filter.call(group.querySelectorAll("article.item"), function (item) { return !item.hidden; });
      group.hidden = visible.length === 0;
      var counts = group.querySelector(".counts");
      if (!counts) { return; }
      counts.textContent = "";
      severities.forEach(function (name) {
        var number = visible.filter(function (item) { return item.dataset.severity === name; }).length;
        if (number) { counts.appendChild(element("span", "count sev-" + name, number + " " + name)); }
      });
    });
    counter.textContent = shown + " of " + items.length + " shown";
  }
  form.addEventListener("input", apply);
  form.addEventListener("submit", function (event) { event.preventDefault(); });
  form.elements.group.addEventListener("change", function () { regroup(form.elements.group.value); apply(); });
  document.getElementById("expand").addEventListener("click", function () {
    list.querySelectorAll("details.group").forEach(function (group) { group.open = true; });
  });
  document.getElementById("collapse").addEventListener("click", function () {
    list.querySelectorAll("details.group").forEach(function (group) { group.open = false; });
  });
  document.querySelectorAll("[data-show-severity]").forEach(function (button) {
    button.addEventListener("click", function () {
      var wanted = button.dataset.showSeverity;
      form.querySelectorAll("input[name=severity]").forEach(function (box) { box.checked = !wanted || box.value === wanted; });
      form.elements.kind.value = button.dataset.showKind || "all";
      if (form.elements.ruleset) { form.elements.ruleset.value = ""; }
      form.elements.search.value = "";
      apply();
      form.scrollIntoView({ behavior: "smooth" });
    });
  });
  document.querySelectorAll("[data-show-rule]").forEach(function (button) {
    button.addEventListener("click", function () {
      form.elements.search.value = button.dataset.showRule.toLowerCase();
      form.elements.group.value = "rule";
      regroup("rule");
      apply();
      form.scrollIntoView({ behavior: "smooth" });
    });
  });
  list.addEventListener("click", function (event) {
    var button = event.target.closest("button.copy");
    if (!button) { return; }
    var done = function () { button.textContent = "Copied"; setTimeout(function () { button.textContent = "Copy"; }, 1200); };
    if (navigator.clipboard) { navigator.clipboard.writeText(button.dataset.copy).then(done, function () {}); }
  });
  document.addEventListener("keydown", function (event) {
    var typing = /^(INPUT|SELECT|TEXTAREA)$/.test(document.activeElement.tagName);
    if (event.key === "/" && !typing) { event.preventDefault(); form.elements.search.focus(); }
    if (event.key === "Escape" && document.activeElement === form.elements.search) { form.elements.search.value = ""; apply(); }
  });
  regroup(form.elements.group.value);
  apply();
})();
"""


# Changes of SCRIPT for a run with addons: the language filter (`select[name=language]`, items `data-language`). They
# are applied only with addons, so that the page of a vanilla run stays byte-identical (plan 18, section 10.6).
LANGUAGE_SCRIPT_PATCHES: tuple[tuple[str, str], ...] = (
    ('    var ruleset = form.elements.ruleset ? form.elements.ruleset.value : "";\n',
     '    var ruleset = form.elements.ruleset ? form.elements.ruleset.value : "";\n'
     '    var language = form.elements.language ? form.elements.language.value : "";\n'),
    ("        && (!ruleset || item.dataset.ruleset === ruleset)\n",
     "        && (!ruleset || item.dataset.ruleset === ruleset)\n"
     "        && (!language || item.dataset.language === language)\n"),
    ('      if (form.elements.ruleset) { form.elements.ruleset.value = ""; }\n',
     '      if (form.elements.ruleset) { form.elements.ruleset.value = ""; }\n'
     '      if (form.elements.language) { form.elements.language.value = ""; }\n'),
)


def page_script(view: ReportView) -> str:
    """
        Inline script of a report page: SCRIPT, with the language filter when an addon is enabled.

        Parameters
        ----------
        view : ReportView
            The report.

        Returns
        ----------
        str
            The script.
    """
    if not view.has_addons:
        return SCRIPT
    script: str = SCRIPT
    for anchor, replacement in LANGUAGE_SCRIPT_PATCHES:
        script = script.replace(anchor, replacement, 1)
    return script


def _column_offset(text: str, column: int) -> int:
    """
        Display column of a 1-based source column once tabulations are expanded.

        Parameters
        ----------
        text : str
            Source line.
        column : int
            1-based column.

        Returns
        ----------
        int
            0-based display offset.
    """
    return len(text[:max(column - 1, 0)].expandtabs(TAB_SIZE))


def _excerpt(view: ReportView, item: Diagnostic) -> str:
    """
        Source excerpt of a diagnostic: the line with a few lines of context and a caret under the column.

        Parameters
        ----------
        view : ReportView
            The report.
        item : Diagnostic
            The diagnostic.

        Returns
        ----------
        str
            The excerpt element, or "" when the line is not loaded.
    """
    location = item.location
    target: str | None = view.line_text(location.path, location.line)
    if target is None:
        return ""
    rows: list[str] = []
    for number in range(location.line - CONTEXT_LINES, location.line + CONTEXT_LINES + 1):
        text: str | None = view.line_text(location.path, number) if number >= 1 else None
        if text is None:
            continue
        hit: str = " hit" if number == location.line else ""
        rows.append(f'<div class="row{hit}"><span class="ln">{number}</span><span class="txt">{escape(text.expandtabs(TAB_SIZE))}</span></div>')
        if number == location.line and location.column >= 1:
            start: int = _column_offset(target, location.column)
            end: int = start + 1
            if location.end_line == location.line and location.end_column is not None and location.end_column > location.column:
                end = _column_offset(target, location.end_column)
            marker: str = " " * start + "^" + "~" * max(end - start - 1, 0)
            rows.append(f'<div class="row caret" aria-hidden="true"><span class="ln"></span><span class="txt">{marker}</span></div>')
    return f'<div class="code mono" role="figure" aria-label="Source of {escape(location.path)} around line {location.line}">{"".join(rows)}</div>'


def _about(view: ReportView, item: Diagnostic) -> str:
    """
        Description of the rule of a diagnostic: title, summary, rationale and reference.

        Parameters
        ----------
        view : ReportView
            The report.
        item : Diagnostic
            The diagnostic.

        Returns
        ----------
        str
            The description list, or "" for an unknown rule.
    """
    rule = view.report.catalog.rules.get(item.rule_id)
    if rule is None:
        return ""
    entries: list[tuple[str, str]] = [("Rule", f"{rule.code} {rule.title}".strip())]
    if rule.summary:
        entries.append(("Summary", rule.summary))
    if rule.rationale and item.rule_id not in view.explanations:
        entries.append(("Why", rule.rationale))
    entries.append(("Detection", f"{item.detection.value}, severity {item.severity.value}"))
    if rule.epitech.ref:
        entries.append(("Epitech C Coding Style", rule.epitech.ref))
    return '<dl class="about">' + "".join(f"<dt>{escape(name)}</dt><dd>{escape(value)}</dd>" for name, value in entries) + "</dl>"


def _explanation(view: ReportView, item: Diagnostic) -> str:
    """
        `--explain` panel of a diagnostic (plan 15, section 9.2): a dropdown, collapsed by default, whose summary is
        the lead of the rationale and whose body gives the whole rationale, the manual fix advice, the `jccs explain`
        command (with a copy button) and the documentation link.

        Parameters
        ----------
        view : ReportView
            The report.
        item : Diagnostic
            The diagnostic.

        Returns
        ----------
        str
            The `<details>` element, or "" without `--explain` or without a text for the rule.
    """
    short = view.explanations.get(item.rule_id)
    if short is None:
        return ""
    command: str = f"jccs explain {view.code(item)}"
    body: list[str] = [f"<p>{escape(short.rationale)}</p>"]
    if short.advice:
        body.append(f'<p><span class="label">How to fix:</span> {escape(short.advice)}</p>')
    body.append(
        f'<p><span class="label">Learn more:</span> <code>{escape(command)}</code> '
        f'<button type="button" class="copy js-only" data-copy="{escape(command)}">Copy</button>'
    )
    if short.doc:
        body.append(f' or <a href="{escape(short.doc)}" rel="noopener noreferrer">the reference</a>')
    body.append("</p>")
    return (
        '<details class="more explain"><summary>Why this matters: '
        f'<span class="lead">{escape(short.lead)}</span></summary>'
        f'<div class="explain-body">{"".join(body)}</div></details>'
    )


def _item(view: ReportView, item: Diagnostic, order: int) -> str:
    """
        Article of one diagnostic: header line, then a dropdown with its source excerpt and its rule.

        Parameters
        ----------
        view : ReportView
            The report.
        item : Diagnostic
            The diagnostic.
        order : int
            Position in the report order (used to restore it when the page is ungrouped).

        Returns
        ----------
        str
            The `<article>` element.
    """
    location = item.location
    code: str = view.code(item)
    rule = view.report.catalog.rules.get(item.rule_id)
    title: str = rule.title if rule is not None else ""
    where: str = f"{location.path}:{location.line}:{location.column}"
    message: str = view.message(item)
    anchor: str = f"d{order}"
    kind: str = "review" if item.review else "findings"
    search: str = " ".join((where, code, title, message, item.severity.value)).lower()
    tags: list[str] = []
    if item.review:
        tags.append(f'<span class="tag">to review ({escape(item.detection.value)})</span>')
    if view.counted(item):
        tags.append('<span class="tag counted">counts toward failure</span>')
    language: str = f' data-language="{escape(view.language_of(item))}"' if view.has_addons else ""
    return (
        f'<article class="item" id="{anchor}" data-order="{order}" data-severity="{escape(item.severity.value)}" '
        f'data-kind="{kind}" data-file="{escape(location.path)}" data-rule="{escape(item.rule_id)}" data-ruleset="{escape(view.ruleset_of(item))}" '
        f'data-code="{escape(item.code)}" data-title="{escape(title)}" data-search="{escape(search)}"{language}>'
        '<div class="head">'
        f'<span class="sev sev-{escape(item.severity.value)}">{escape(item.severity.value)}</span>'
        f"<code>{escape(code)}</code>"
        f'<a class="where mono" href="#{anchor}">{escape(where)}</a>'
        f'<span class="msg">{escape(message)}</span>'
        f"{''.join(tags)}"
        f'<button type="button" class="copy js-only" data-copy="{escape(where)}">Copy</button>'
        "</div>"
        '<details class="more"><summary>Source and rule</summary>'
        f"{_excerpt(view, item)}{_about(view, item)}"
        "</details>"
        f"{_explanation(view, item)}"
        "</article>"
    )


def _file_groups(view: ReportView, diagnostics: tuple[Diagnostic, ...]) -> list[str]:
    """
        Diagnostics grouped by file, each file an open dropdown (the layout without the script).

        Parameters
        ----------
        view : ReportView
            The report.
        diagnostics : tuple[Diagnostic, ...]
            Every diagnostic, in report order.

        Returns
        ----------
        list[str]
            One `<details>` element per file.
    """
    groups: dict[str, list[str]] = {}
    totals: dict[str, dict[str, int]] = {}
    for order, item in enumerate(diagnostics):
        path: str = item.location.path
        groups.setdefault(path, []).append(_item(view, item, order))
        counts: dict[str, int] = totals.setdefault(path, {})
        counts[item.severity.value] = counts.get(item.severity.value, 0) + 1
    parts: list[str] = []
    for path in sorted(groups):
        counts = totals[path]
        badges: str = "".join(f'<span class="count sev-{level.value}">{counts[level.value]} {level.value}</span>'
                              for level in SEVERITY_ORDER if counts.get(level.value))
        parts.append(f'<details class="group" open><summary><span class="group-name">{escape(path)}</span>'
                     f'<span class="counts">{badges}</span></summary>{"".join(groups[path])}</details>')
    return parts


def _card(count: int, label: str, css: str, severity: str = "", kind: str = "all") -> str:
    """
        Summary card; with the script, a click shows only the matching items.

        Parameters
        ----------
        count : int
            Number shown.
        label : str
            What is counted.
        css : str
            Card class (colour).
        severity : str
            Severity the card filters on ("" for every severity).
        kind : str
            Kind the card filters on: all, findings or review.

        Returns
        ----------
        str
            The `<li>` element.
    """
    attributes: str = f' data-show-severity="{escape(severity)}" data-show-kind="{escape(kind)}"'
    return (f'<li><button type="button" class="card {css}"{attributes} title="Show these items">'
            f"<strong>{count}</strong><span>{escape(label)}</span></button></li>")


def _toolbar(view: ReportView, diagnostics: tuple[Diagnostic, ...]) -> list[str]:
    """
        Filter and grouping controls of the item list (shown only when the script runs). The ruleset filter appears
        when the items come from several sets (plan 22, section 7.1); with an addon, the language filter appears
        beside the severity filter when the items belong to several languages (plan 18, section 10.6).

        Parameters
        ----------
        view : ReportView
            The report.
        diagnostics : tuple[Diagnostic, ...]
            Every diagnostic.

        Returns
        ----------
        list[str]
            The form element.
    """
    present: set[str] = {item.severity.value for item in diagnostics}
    chips: str = "".join(
        f'<label class="chip sev-{level.value}"><input type="checkbox" name="severity" value="{level.value}" checked>{level.value}</label>'
        for level in SEVERITY_ORDER if level.value in present
    )
    sets: list[str] = sorted({name for name in (view.ruleset_of(item) for item in diagnostics) if name})
    ruleset: list[str] = [
        '<label>Ruleset<select name="ruleset"><option value="">Every ruleset</option>'
        + "".join(f'<option value="{escape(name)}">{escape(name)}</option>' for name in sets) + "</select></label>"
    ] if len(sets) > 1 else []
    languages: list[str] = sorted({name for name in (view.language_of(item) for item in diagnostics) if name}) if view.has_addons else []
    language: list[str] = [
        '<label>Language<select name="language"><option value="">Every language</option>'
        + "".join(f'<option value="{escape(name)}">{escape(name)}</option>' for name in languages) + "</select></label>"
    ] if len(languages) > 1 else []
    return [
        '<form id="filters" class="toolbar js-only" aria-label="Filter and group items">',
        '<label>Search<input name="search" type="search" placeholder="path, rule, message  ( / )" autocomplete="off"></label>',
        f"<fieldset><legend>Severity</legend>{chips}</fieldset>",
        *language,
        '<label>Show<select name="kind"><option value="all">Findings and review items</option>'
        '<option value="findings">Findings only</option><option value="review">Review items only</option></select></label>',
        *ruleset,
        '<label>Group by<select name="group"><option value="file">File</option><option value="rule">Rule</option>'
        '<option value="none">Nothing</option></select></label>',
        '<span class="actions"><button type="button" id="expand">Expand all</button>'
        '<button type="button" id="collapse">Collapse all</button></span>',
        '<p id="shown" aria-live="polite"></p>',
        "</form>",
    ]


def _scale(value: float, top: float, height: int) -> float:
    """
        Vertical position of a value in a chart whose plot goes from `CHART_TOP` to `height - CHART_BOTTOM`.

        Parameters
        ----------
        value : float
            The value (0 to `top`).
        top : float
            Largest value of the axis.
        height : int
            Height of the chart.

        Returns
        ----------
        float
            The y coordinate.
    """
    span: int = height - CHART_TOP - CHART_BOTTOM
    return round(height - CHART_BOTTOM - (value / top if top else 0) * span, 1)


def _line_chart(title: str, runs: tuple[Any, ...], series: list[tuple[str, str, list[float]]], top: float, *, legend: bool = False) -> list[str]:
    """
        One line chart of the History section: a line per series, a point per run with a hover title.

        Parameters
        ----------
        title : str
            Caption.
        runs : tuple[StoredRun, ...]
            The runs, oldest first.
        series : list[tuple[str, str, list[float]]]
            (label, CSS class, value per run) of each line.
        top : float
            Largest value of the vertical axis.
        legend : bool
            Whether a single series also gets a legend (default: only two or more).

        Returns
        ----------
        list[str]
            The `<figure>`.
    """
    width: int = CHART_WIDTH
    height: int = CHART_HEIGHT
    step: float = (width - CHART_LEFT - CHART_RIGHT) / max(len(runs) - 1, 1)
    xs: list[float] = [round(CHART_LEFT + index * step, 1) for index in range(len(runs))]
    body: list[str] = [
        f'<line class="axis" x1="{CHART_LEFT}" y1="{height - CHART_BOTTOM}" x2="{width - CHART_RIGHT}" y2="{height - CHART_BOTTOM}"/>',
        f'<text x="{CHART_LEFT - 4}" y="{height - CHART_BOTTOM}" text-anchor="end">0</text>',
        f'<text x="{CHART_LEFT - 4}" y="{CHART_TOP + 4}" text-anchor="end">{escape(_number(top))}</text>',
        f'<text x="{CHART_LEFT}" y="{height - 4}">{escape(runs[0].record.started_at[:10])}</text>',
        f'<text x="{width - CHART_RIGHT}" y="{height - 4}" text-anchor="end">{escape(runs[-1].record.started_at[:10])}</text>',
    ]
    for label, css, values in series:
        points: str = " ".join(f"{x},{_scale(value, top, height)}" for x, value in zip(xs, values))
        body.append(f'<polyline class="line {css}" points="{points}"/>')
        for x, value, run in zip(xs, values, runs):
            hover: str = f"run #{run.id}, {run.record.started_at}, jccs {run.record.version}: {label} {_number(value)}"
            body.append(f'<circle class="{css}" cx="{x}" cy="{_scale(value, top, height)}" r="3"><title>{escape(hover)}</title></circle>')
    legend: str = "".join(f'<li class="{css}">{escape(label)}</li>' for label, css, _ in series) if len(series) > 1 or legend else ""
    return [
        '<figure class="chart">',
        f"<figcaption>{escape(title)}</figcaption>",
        f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="{escape(title)}">{"".join(body)}</svg>',
        *((f'<ul class="legend">{legend}</ul>',) if legend else ()),
        "</figure>",
    ]


def _number(value: float) -> str:
    """
        A chart value as text (`12`, not `12.0`).

        Parameters
        ----------
        value : float
            The value.

        Returns
        ----------
        str
            Its text.
    """
    return str(int(value)) if float(value).is_integer() else f"{value:.1f}"


def _rule_trend_chart(view: ReportView) -> list[str]:
    """
        Line chart of the findings of the rules with the most findings in the newest run, over the runs that recorded
        their rules (plan 36, POLISH-10: runs recorded before 3.9.0 did not).

        Parameters
        ----------
        view : ReportView
            The report and its `history`.

        Returns
        ----------
        list[str]
            The `<figure>`, or nothing with fewer than two such runs or no finding in the newest.
    """
    runs: tuple[Any, ...] = tuple(run for run in view.history if run.record.rule_map() is not None)
    if len(runs) < 2:
        return []
    newest: dict[str, int] = runs[-1].record.rule_map()
    ranked: list[str] = [rule for rule, _ in sorted(newest.items(), key=lambda pair: (-pair[1], pair[0]))[:HISTORY_TOP_RULES]]
    if not ranked:
        return []
    codes: dict[str, str] = {item.rule_id: item.code for item in view.report.result.diagnostics}
    counts: list[dict[str, int]] = [run.record.rule_map() for run in runs]
    series: list[tuple[str, str, list[float]]] = [
        (codes.get(rule, rule.rsplit("/", 1)[-1]), css, [float(count.get(rule, 0)) for count in counts])
        for rule, css in zip(ranked, RULE_LINE_CLASSES)
    ]
    top: float = max(max(values) for _, _, values in series) or 1.0
    return _line_chart(f"Top {len(ranked)} rules over time", runs, series, top, legend=True)


def _top_rules_chart(view: ReportView) -> list[str]:
    """
        Bar chart of the rules with the most findings in this run, when the history has no rule trend (runs recorded
        before 3.9.0).

        Parameters
        ----------
        view : ReportView
            The report.

        Returns
        ----------
        list[str]
            The `<figure>`, or nothing without findings.
    """
    counts: dict[str, int] = {}
    severities: dict[str, str] = {}
    for item in view.findings:
        counts[item.code] = counts.get(item.code, 0) + 1
        severities.setdefault(item.code, item.severity.value)
    ranked: list[tuple[str, int]] = sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))[:HISTORY_TOP_RULES]
    if not ranked:
        return []
    width: int = CHART_WIDTH
    row: int = 22
    height: int = row * len(ranked) + 8
    largest: int = ranked[0][1]
    label_width: int = 120
    body: list[str] = []
    for index, (code, count) in enumerate(ranked):
        y: int = 4 + index * row
        length: float = round((width - label_width - 48) * count / largest, 1)
        body += [
            f'<text x="{label_width - 6}" y="{y + 14}" text-anchor="end">{escape(code)}</text>',
            f'<rect class="sev-{escape(severities[code])}" x="{label_width}" y="{y + 3}" width="{length}" height="14" rx="3">'
            f"<title>{escape(code)}: {count} finding(s)</title></rect>",
            f'<text x="{label_width + length + 6}" y="{y + 14}">{count}</text>',
        ]
    return [
        '<figure class="chart">',
        f"<figcaption>Top {len(ranked)} rules of this run</figcaption>",
        f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="Rules with the most findings">{"".join(body)}</svg>',
        "</figure>",
    ]


def _history_section(view: ReportView) -> list[str]:
    """
        History section (plan 36, POLISH-07): the findings per severity and the score of the recorded full runs of the
        project, and the findings of the rules with the most findings of this run over those runs (or this run alone, when
        fewer than two runs recorded their rules), as inline SVG drawn here (no script, no file).
        Shown with at least two recorded runs.

        Parameters
        ----------
        view : ReportView
            The report and its `history`.

        Returns
        ----------
        list[str]
            The section, or nothing.
    """
    runs: tuple[Any, ...] = view.history
    if len(runs) < 2:
        return []
    levels: list[str] = ["fatal", "major", "minor", "info"]
    series: list[tuple[str, str, list[float]]] = [(level, f"sev-{level}", [float(getattr(run.record, level)) for run in runs]) for level in levels]
    top: float = max(max(values) for _, _, values in series) or 1.0
    return [
        '<section aria-labelledby="history-title">',
        '<h2 id="history-title">History</h2>',
        f'<p class="thresholds">The last {len(runs)} recorded full runs of this project (<code>jccs history</code>), oldest first.</p>',
        '<div class="charts">',
        *_line_chart("Findings by severity", runs, series, top),
        *_line_chart("Score", runs, [("score", "score", [float(run.record.score) for run in runs])], 100.0),
        *(_rule_trend_chart(view) or _top_rules_chart(view)),
        "</div>",
        "</section>",
    ]


def _rules_section(view: ReportView) -> list[str]:
    """
        Sortable table of the number of findings per rule.

        Parameters
        ----------
        view : ReportView
            The report.

        Returns
        ----------
        list[str]
            The section, or nothing when no rule has a finding.
    """
    rules: list[tuple[str, str, SeverityLevel, int]] = view.rule_totals()
    if not rules:
        return []
    rows: list[str] = [
        f'<tr><td data-sort="{escape(code)}"><button type="button" class="linkish mono" data-show-rule="{escape(code)}" '
        f'title="Show the items of {escape(code)}">{escape(code)}</button></td>'
        f'<td data-sort="{escape(title)}">{escape(title)}</td>'
        f'<td data-sort="{SEVERITY_ORDER.index(severity)}"><span class="sev sev-{severity.value}">{severity.value}</span></td>'
        f'<td class="num" data-sort="{count}">{count}</td></tr>'
        for code, title, severity, count in rules
    ]
    return [
        '<section aria-labelledby="rules-title">',
        '<h2 id="rules-title">By rule</h2>',
        '<div class="table"><table id="rules-table"><thead><tr>'
        '<th scope="col"><button type="button">Rule</button></th><th scope="col"><button type="button">Title</button></th>'
        '<th scope="col"><button type="button">Worst severity</button></th>'
        '<th scope="col" class="num"><button type="button">Findings</button></th></tr></thead><tbody>',
        *rows,
        "</tbody></table></div>",
        "</section>",
    ]


def _fixes_section(view: ReportView) -> list[str]:
    """
        Fixes applied by a `--fix` run, grouped by file in dropdowns.

        Parameters
        ----------
        view : ReportView
            The report.

        Returns
        ----------
        list[str]
            The section, or nothing when the run did not fix.
    """
    report = view.report
    if not report.fixing:
        return []
    parts: list[str] = ['<section aria-labelledby="fixes-title">', '<h2 id="fixes-title">Fixes</h2>']
    if not report.fixes:
        return [*parts, '<p class="empty">No fix applied.</p>', "</section>"]
    by_file: dict[str, list[str]] = {}
    for record in report.fixes:
        by_file.setdefault(record.path, []).append(
            f"<li><code>{escape(record.code)}</code> line {record.line} <span class=\"tag\">{escape(record.kind)}</span></li>")
    for path in sorted(by_file):
        parts.append(f'<details class="group"><summary><span class="group-name">{escape(path)}</span>'
                     f'<span class="counts"><span class="count">{len(by_file[path])} fix(es)</span></span></summary>'
                     f'<ul>{"".join(by_file[path])}</ul></details>')
    return [*parts, "</section>"]


def _suppressed_section(view: ReportView) -> list[str]:
    """
        Diagnostics suppressed by an inline directive, in one collapsed dropdown: location, code, message, and the
        form, scope, line and reason of the directive (plan 25, section 8). Present whatever `--show-suppressed` says:
        the report file is the complete artefact.

        Parameters
        ----------
        view : ReportView
            The report.

        Returns
        ----------
        list[str]
            The section, or nothing when no diagnostic is suppressed.
    """
    if not view.suppressed:
        return []
    rows: list[str] = []
    for item in view.suppressed:
        record = item.suppressed
        if record is None:
            continue
        location = item.location
        rows.append(
            f'<tr><td class="mono">{escape(location.path)}:{location.line}:{location.column}</td>'
            f'<td><code>{escape(view.code(item))}</code></td><td>{escape(view.message(item))}</td>'
            f"<td>{escape(record.form)}</td><td>{escape(record.scope)}</td><td class=\"num\">{record.line}</td>"
            f"<td>{escape(record.reason)}</td></tr>"
        )
    return [
        '<section aria-labelledby="suppressed-title">',
        '<h2 id="suppressed-title">Suppressed</h2>',
        f'<details class="group" id="suppressed"><summary><span class="group-name">Suppressed findings</span>'
        f'<span class="counts"><span class="count">{len(rows)} suppressed</span></span></summary>',
        '<div class="table"><table><thead><tr><th scope="col">Location</th><th scope="col">Code</th><th scope="col">Message</th>'
        '<th scope="col">Form</th><th scope="col">Scope</th><th scope="col" class="num">Directive line</th><th scope="col">Reason</th>'
        "</tr></thead><tbody>",
        *rows,
        "</tbody></table></div></details>",
        "</section>",
    ]


def render_html(view: ReportView, *, include_timing: bool, summary_only: bool) -> str:
    """
        Render the HTML report as one string (`write_html`).

        Parameters
        ----------
        view : ReportView
            The report.
        include_timing : bool
            Whether the embedded JSON keeps `run.timing`.
        summary_only : bool
            Whether the item list is left out.

        Returns
        ----------
        str
            The HTML document, with a final newline.
    """
    return collect(lambda write: write_html(view, write, include_timing=include_timing, summary_only=summary_only))


def _html_json(text: str) -> str:
    """
        JSON text made safe inside a `<script>` element.

        Parameters
        ----------
        text : str
            A piece of JSON text.

        Returns
        ----------
        str
            The piece with `<`, `>` and `&` escaped.
    """
    return text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def write_html(view: ReportView, write: Callable[[str], None], *, include_timing: bool, summary_only: bool) -> None:
    """
        Render the HTML report (plan 08, section 6): one self-contained page (inline CSS and JS, no network) to open
        in a browser. It shows the result, summary cards and a severity bar, a sortable per-rule table, the fixes of a
        `--fix` run, and every diagnostic in dropdown groups (by file, rule or none) with text, severity and kind
        filters, a source excerpt and the rule description, then the suppressed diagnostics in a collapsed section
        (plan 25, section 8). The JSON report is embedded and downloadable. Without
        JavaScript, every group is open and grouped by file. With addons, the header names them and the items can be
        filtered by language.

        Parameters
        ----------
        view : ReportView
            The report.
        include_timing : bool
            Whether the embedded JSON keeps `run.timing`.
        write : Callable[[str], None]
            Called with each piece of the page (plan 38, MEM-04: the embedded JSON report is written one diagnostic at
            a time).
        summary_only : bool
            Whether the item list is left out.

        Returns
        ----------
        None
            Nothing.
    """
    report = view.report
    diagnostics: tuple[Diagnostic, ...] = report.result.diagnostics
    totals: dict[str, int] = view.severity_totals(view.findings)
    failed: bool = report.exit_code is not ExitCode.OK
    state: str = "failed" if failed else "passed"
    findings: int = len(view.findings)
    bar: str = "".join(f'<span class="sev-{name}" style="flex-grow: {count}" title="{count} {name}"></span>'
                       for name, count in totals.items() if count)
    strict: str = ", heuristic review items counted" if report.strict_heuristics else ""
    sets: str = ", ".join(f"{language}: {qualified}" for language, qualified in view.rulesets().items())
    rulesets: str = f' &middot; <span class="rulesets">rulesets {escape(sets)}</span>' if sets else ""
    named: str = ", ".join(f"{entry.name} {entry.version}" for entry in view.addon_entries())
    addons: str = f' &middot; <span class="addons">addons {escape(named)}</span>' if named else ""
    if view.addons_disabled:
        addons = ' &middot; <span class="addons">addons disabled</span>'
    parts: list[str] = [
        "<!doctype html>",
        '<html lang="en" class="no-js">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        '<meta name="color-scheme" content="light dark">',
        f"<title>{escape(PROGRAM_NAME)} report: {state}</title>",
        f"<style>{STYLE}</style>",
        "</head>",
        "<body>",
        "<main>",
        '<header class="top">',
        f'<div><div class="title"><h1>{escape(PROGRAM_NAME)} report</h1><span class="badge {state}">{state.upper()}</span></div>',
        f'<p class="meta"><span class="mono">{escape(str(report.root))}</span> &middot; {escape(PROGRAM_NAME)} '
        f"{escape(PROGRAM_VERSION)} &middot; {len(report.result.files_analyzed)} file(s) analysed{rulesets}{addons}</p></div>",
        '<div class="actions js-only"><button type="button" id="theme">Theme: auto</button>'
        '<button type="button" id="download">Download JSON</button></div>',
        "</header>",
        '<section aria-labelledby="summary-title">',
        '<h2 id="summary-title">Summary</h2>',
        '<ul class="cards">',
        _card(findings, "finding(s)", "kind-findings", kind="findings"),
        *(_card(count, name, f"sev-{name}", severity=name, kind="findings") for name, count in totals.items()),
        _card(len(view.review_items), "to review", "kind-review", kind="review"),
        *((f'<li><div class="card kind-fixed"><strong>{len(report.fixes)}</strong><span>fixed</span></div></li>',) if report.fixing else ()),
        "</ul>",
        *((f'<div class="bar" role="img" aria-label="Findings by severity">{bar}</div>',) if bar else ()),
        f'<p class="outcome {state}">Result: {state.upper()} ({escape(report.outcome.reason)})</p>',
        *((f'<p class="outcome {"passed" if limits.passed else "failed"} limits">Limits ({escape(limits.name)}): '
           f'{"ACCEPTED" if limits.passed else "REJECTED"} - {escape(limits.summary())} (findings/tolerated). {escape(limits_sentence(limits))}</p>',)
          if (limits := report.outcome.limits) is not None else ()),
        *((f'<p class="since-last">New: {since.new}  Fixed: {since.fixed}{"  (no previous run)" if since.reference is None else ""}</p>',)
          if (since := report.since_last) is not None else ()),
        f'<p class="thresholds">Fails on <code>{escape(report.fail_on.value)}</code> and above, '
        f"{report.max_errors} tolerated{strict}. Shows <code>{escape(report.min_severity.value)}</code> and above"
        f"{f', {report.hidden} hidden' if report.hidden else ''}.</p>",
        *((f'<p class="suppressed-line">{escape(suppressed)}</p>',) if (suppressed := suppression_line(view)) is not None else ()),
        "</section>",
        *_history_section(view),
        *_rules_section(view),
        *_fixes_section(view),
    ]
    if not summary_only:
        parts += ['<section aria-labelledby="items-title">', '<h2 id="items-title">Findings and review items</h2>']
        if diagnostics:
            parts += [*_toolbar(view, diagnostics), '<div id="items">', *_file_groups(view, diagnostics), "</div>"]
        else:
            parts.append('<p class="empty">No finding and no review item.</p>')
        parts.append("</section>")
        parts += _suppressed_section(view)
    parts += [
        f"<footer>Generated by {escape(PROGRAM_NAME)} {escape(PROGRAM_VERSION)}. The full JSON report is embedded in this "
        'page (<code>script#jccs-report</code>).</footer>',
        "</main>",
    ]
    for part in parts:
        write(part + "\n")
    write('<script type="application/json" id="jccs-report">')
    document: dict[str, Any] = json_document(view, include_timing=include_timing, summary_only=summary_only, streamed=True)
    items: Iterable[dict[str, Any]] = () if summary_only else (diagnostic_object(view, item) for item in shown_diagnostics(view))
    stream_document(document, items, lambda text: write(_html_json(text)), indent=None)
    write("</script>\n")
    write(f"<script>{page_script(view)}</script>\n</body>\n</html>\n")
