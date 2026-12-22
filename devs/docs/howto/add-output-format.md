# Add an output format

Code:    sources/outputs/, sources/enums.py, sources/subcommands/check/handler.py
Plans:   devs/plans/08-output-and-reporting.md, devs/plans/32-team-adoption.md
Checked: 2026-12-22

Recipe for a new report format of `jccs check`, usable with `--format` and/or `--report [FORMAT:]PATH`.

## 1. Steps

1. Add the value to the enums in `sources/enums.py`, with a comment and a docstring entry:
   - `ReportFormat` for `--report` (every format);
   - `OutputFormat` too when `--format` may select it (the HTML page is `--report` only).
2. Write the renderer in `sources/outputs/<format>/renderer.py` (with an empty `__init__.py`): a pure function
   `render_<format>(view: ReportView, *, ...) -> str`. It reads only the `ReportView` (`findings`, `review_items`,
   `code()`, `message()`, `counted()`, `severity_totals()`, `report.fixes`...), writes nothing, reads no clock, and
   produces deterministic output.
3. Register it in `sources/outputs/registry.py:RENDERERS`, mapping `RenderOptions` to its keyword arguments
   (`summary_only`, `include_timing`, `max_annotations`).
4. When the format has a usual extension that no other format uses, add it to
   `sources/outputs/registry.py:FORMAT_BY_EXTENSION`. `codeclimate` (`.json`) and `checkstyle` (`.xml`) have none:
   the extension stays `json` and `junit`, and the format is named (`--report codeclimate:<path>`); `jsonl` and
   `markdown` have theirs (`.jsonl`, `.md`).
5. No handler change: `sources/subcommands/check/handler.py:render_check_report` sends every non-text `--format` to
   `sources/outputs/registry.py:render_report`, and `write_report_files` does the same for `--report`.
6. Document the contract in `devs/plans/08-output-and-reporting.md` (section 6) and in the user reference.

A new error class goes in the `sources/errors/` file of its kind (`devs/docs/sources/errors.md` §2). A module-level
constant used by more than one file goes in `sources/constants.py`, in the section of its domain; a constant used by
one file stays in that file.

## 2. Files touched

| File                                   | Change                                         |
|----------------------------------------|------------------------------------------------|
| `sources/enums.py`                     | Value in `ReportFormat` (and `OutputFormat`)   |
| `sources/outputs/<format>/__init__.py` | Empty                                          |
| `sources/outputs/<format>/renderer.py` | `render_<format>`                              |
| `sources/outputs/registry.py`          | `RENDERERS` entry, `FORMAT_BY_EXTENSION` entry |
| `sources/selftest/cases.py`            | Check of the new format in `report_formats`    |

The `--format` and `--report` flag descriptions in `sources/constants.py` list the formats; update them, and report the
status change of those flags to the maintainer (`devs/plans/flags-status.xit` is maintained by hand).

## 3. Tests

- `tests/JT/APPLICATION/JT_APPLICATION_JCCS_Formats.py`: render a project with findings, parse the output with the
  standard library (`json`, `xml.etree`, `html.parser`), check determinism under `--ci`.
- `tests/JT/JT_JCCS_Enums.py`: enum values.
- `sources/selftest/cases.py:report_formats`: the shipped self-test renders every format.

```bash
uv run python -m tests.JT.APPLICATION.JT_APPLICATION_JCCS_Formats
bin/jccs test --filter selftest/golden
```

## 4. Done when

- `make tests` passes.
- `bin/jccs check --ci -f <format>` and `bin/jccs check --report <format>:out.<ext>` produce the same text.
- A versioned format, or a JSON report changed beyond an added field, has its row in `devs/docs/schemas.md`: a schema
  is bumped once per release, compared with the last published release.
