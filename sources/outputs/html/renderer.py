import json
from html import escape

from sources.constants import PROGRAM_NAME, PROGRAM_VERSION
from sources.diagnostics.model import Diagnostic
from sources.enums import ExitCode, SeverityLevel
from sources.outputs.json.renderer import json_document
from sources.outputs.report import ReportView


# Inline style sheet: light and dark themes, printable, no network access.
STYLE: str = """
:root { --bg: #ffffff; --fg: #1f2328; --muted: #59636e; --line: #d1d9e0; --card: #f6f8fa;
        --info: #0969da; --minor: #9a6700; --major: #d1242f; --fatal: #8250df; --review: #59636e; }
@media (prefers-color-scheme: dark) {
  :root { --bg: #0d1117; --fg: #e6edf3; --muted: #9198a1; --line: #3d444d; --card: #151b23;
          --info: #4493f8; --minor: #d29922; --major: #f85149; --fatal: #ab7df8; --review: #9198a1; }
}
* { box-sizing: border-box; }
body { margin: 0; padding: 16px; background: var(--bg); color: var(--fg);
       font: 14px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; }
main { max-width: 1100px; margin: 0 auto; }
h1 { font-size: 1.4rem; margin: 0 0 4px; }
h2 { font-size: 1.1rem; margin: 24px 0 8px; }
p.meta { color: var(--muted); margin: 0 0 16px; overflow-wrap: anywhere; }
.totals { display: flex; flex-wrap: wrap; gap: 8px; margin: 0; padding: 0; list-style: none; }
.totals li { background: var(--card); border: 1px solid var(--line); border-radius: 6px; padding: 6px 12px; }
.totals strong { font-size: 1.1rem; margin-right: 4px; }
.outcome { margin: 12px 0 0; font-weight: 600; }
.outcome.failed { color: var(--major); }
form { display: flex; flex-wrap: wrap; gap: 12px; margin: 16px 0; }
label { display: flex; flex-direction: column; gap: 2px; color: var(--muted); font-size: 0.85rem; }
select, input { font: inherit; color: var(--fg); background: var(--card); border: 1px solid var(--line);
                border-radius: 6px; padding: 4px 8px; min-width: 160px; max-width: 100%; }
.table { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; }
th, td { text-align: left; vertical-align: top; padding: 6px 8px; border-bottom: 1px solid var(--line); }
th { color: var(--muted); font-weight: 600; font-size: 0.85rem; }
td.where { white-space: nowrap; font-family: ui-monospace, monospace; font-size: 0.85rem; }
code, pre { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.85rem; }
pre { margin: 4px 0 0; padding: 4px 8px; background: var(--card); border-radius: 4px; overflow-x: auto; }
.sev { font-weight: 600; text-transform: uppercase; font-size: 0.75rem; }
.sev-info { color: var(--info); } .sev-minor { color: var(--minor); }
.sev-major { color: var(--major); } .sev-fatal { color: var(--fatal); }
.review { color: var(--review); font-size: 0.8rem; }
.empty { color: var(--muted); }
@media print { form { display: none; } body { padding: 0; } pre { white-space: pre-wrap; } }
"""

# Inline script: filters by severity, rule and file (the page works without it).
SCRIPT: str = """
(function () {
  var form = document.getElementById("filters");
  if (!form) { return; }
  var rows = Array.prototype.slice.call(document.querySelectorAll("tbody tr[data-severity]"));
  var count = document.getElementById("shown");
  function apply() {
    var severity = form.severity.value, rule = form.rule.value, file = form.file.value.toLowerCase();
    var shown = 0;
    rows.forEach(function (row) {
      var visible = (!severity || row.dataset.severity === severity)
        && (!rule || row.dataset.rule === rule)
        && (!file || row.dataset.file.toLowerCase().indexOf(file) !== -1);
      row.hidden = !visible;
      if (visible) { shown += 1; }
    });
    count.textContent = shown + " of " + rows.length + " shown";
  }
  form.addEventListener("input", apply);
  form.addEventListener("submit", function (event) { event.preventDefault(); });
  apply();
})();
"""


def _row(view: ReportView, item: Diagnostic) -> str:
    """
        Table row of one diagnostic, with its source excerpt.

        Parameters
        ----------
        view : ReportView
            The report.
        item : Diagnostic
            The diagnostic.

        Returns
        ----------
        str
            The `<tr>` element.
    """
    location = item.location
    code: str = view.code(item)
    excerpt: str | None = view.line_text(location.path, location.line)
    review: str = ' <span class="review">(to review)</span>' if item.review else ""
    source: str = f"<pre>{escape(excerpt.expandtabs(4))}</pre>" if excerpt is not None and excerpt.strip() else ""
    return (
        f'<tr data-severity="{escape(item.severity.value)}" data-rule="{escape(item.code)}" data-file="{escape(location.path)}">'
        f'<td class="where">{escape(location.path)}:{location.line}:{location.column}</td>'
        f'<td><span class="sev sev-{escape(item.severity.value)}">{escape(item.severity.value)}</span></td>'
        f"<td><code>{escape(code)}</code></td>"
        f"<td>{escape(view.message(item))}{review}{source}</td>"
        "</tr>"
    )


def _options(values: list[str]) -> str:
    """
        `<option>` elements of a filter.

        Parameters
        ----------
        values : list[str]
            Values, in display order.

        Returns
        ----------
        str
            The options, preceded by an "All" option.
    """
    return '<option value="">All</option>' + "".join(f'<option value="{escape(value)}">{escape(value)}</option>' for value in values)


def render_html(view: ReportView, *, include_timing: bool, summary_only: bool) -> str:
    """
        Render the minimal HTML report (plan 08, section 6): one self-contained page (inline CSS and JS, no
        network) with the summary, filters by severity/rule/file, source excerpts and the JSON report embedded.

        Parameters
        ----------
        view : ReportView
            The report.
        include_timing : bool
            Whether the embedded JSON keeps `run.timing`.
        summary_only : bool
            Whether the findings table is left out.

        Returns
        ----------
        str
            The HTML document, with a final newline.
    """
    report = view.report
    diagnostics: tuple[Diagnostic, ...] = report.result.diagnostics
    totals: dict[str, int] = view.severity_totals(view.findings)
    data: str = json.dumps(json_document(view, include_timing=include_timing, summary_only=summary_only), ensure_ascii=False, indent=None)
    data = data.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    failed: bool = report.exit_code is not ExitCode.OK
    parts: list[str] = [
        "<!doctype html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{escape(PROGRAM_NAME)} report</title>",
        f"<style>{STYLE}</style>",
        "</head>",
        "<body>",
        "<main>",
        f"<h1>{escape(PROGRAM_NAME)} report</h1>",
        f'<p class="meta">{escape(str(report.root))} &middot; {escape(PROGRAM_NAME)} {escape(PROGRAM_VERSION)} &middot; '
        f"{len(report.result.files_analyzed)} file(s) analysed</p>",
        '<section aria-labelledby="summary-title">',
        '<h2 id="summary-title">Summary</h2>',
        '<ul class="totals">',
        f"<li><strong>{len(view.findings)}</strong>finding(s)</li>",
        *(f'<li><strong>{count}</strong><span class="sev sev-{escape(name)}">{escape(name)}</span></li>' for name, count in totals.items()),
        f"<li><strong>{len(view.review_items)}</strong>to review</li>",
        *((f"<li><strong>{len(report.fixes)}</strong>fixed</li>",) if report.fixing else ()),
        "</ul>",
        f'<p class="outcome{" failed" if failed else ""}">Result: {"FAILED" if failed else "PASSED"} ({escape(report.outcome.reason)})</p>',
        "</section>",
    ]
    rules: list[tuple[str, str, SeverityLevel, int]] = view.rule_totals()
    if rules:
        parts += [
            '<section aria-labelledby="rules-title">',
            '<h2 id="rules-title">By rule</h2>',
            '<div class="table"><table><thead><tr><th scope="col">Rule</th><th scope="col">Title</th><th scope="col">Findings</th></tr></thead><tbody>',
            *(f"<tr><td><code>{escape(code)}</code></td><td>{escape(title)}</td><td>{count}</td></tr>" for code, title, _, count in rules),
            "</tbody></table></div>",
            "</section>",
        ]
    if not summary_only:
        severities: list[str] = sorted({item.severity.value for item in diagnostics}, key=lambda name: list(totals).index(name))
        codes: list[str] = sorted({item.code for item in diagnostics})
        parts += [
            '<section aria-labelledby="findings-title">',
            '<h2 id="findings-title">Findings</h2>',
        ]
        if diagnostics:
            parts += [
                '<form id="filters" aria-label="Filter findings">',
                f'<label>Severity<select name="severity">{_options(severities)}</select></label>',
                f'<label>Rule<select name="rule">{_options(codes)}</select></label>',
                '<label>File<input name="file" type="search" placeholder="path contains..."></label>',
                '<p id="shown" class="empty" aria-live="polite"></p>',
                "</form>",
                '<div class="table"><table><thead><tr><th scope="col">Location</th><th scope="col">Severity</th>'
                '<th scope="col">Rule</th><th scope="col">Message</th></tr></thead><tbody>',
                *(_row(view, item) for item in diagnostics),
                "</tbody></table></div>",
            ]
        else:
            parts.append('<p class="empty">No finding.</p>')
        parts.append("</section>")
    parts += [
        "</main>",
        f'<script type="application/json" id="jccs-report">{data}</script>',
        f"<script>{SCRIPT}</script>",
        "</body>",
        "</html>",
    ]
    return "\n".join(parts) + "\n"
