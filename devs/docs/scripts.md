# scripts

Code:    scripts/write_build_info.py, sources/utils/build_info.py, scripts/generate_docs.py, sources/explain/links.py,
         sources/docs/, scripts/bench_check.py, scripts/bench_fix.py
Plans:   devs/plans/12-distribution-and-maintenance.md, devs/plans/15-explanations.md, devs/plans/19-public-api.md,
         devs/plans/26-check-speed.md, devs/plans/30-fix-speed.md
Checked: 2026-12-21

Maintenance scripts run by maintainers or by the release procedure, never by `jccs` itself.

## 1. Responsibility

`scripts/` holds standalone Python programs for release and maintenance tasks. A script:

- MUST be run from a checkout, with the Python of the checkout (`.venv/bin/python` or `uv run python`).
- MUST NOT be imported by `sources/` or by the tests.
- MAY import `sources.*`: it inserts the repository root at the front of `sys.path` itself.

| File                  | Role                                                                    |
|-----------------------|-------------------------------------------------------------------------|
| `write_build_info.py` | Writes `sources/build_info.json`, the build record of a release install |
| `generate_docs.py`    | Generates the reference pages of `docs/` from the code                  |
| `bench_check.py`      | Times a cold `check_project` and prints a digest of its diagnostics     |

## 2. write_build_info.py

### 2.1 Why it exists

`jccs info --build` and `jccs update` need to know where the running JCCS comes from
(`sources/utils/build_info.py:collect_build_info`):

1. `.git` exists in the installation root: source `git`, data read from git.
2. else `sources/build_info.json` is valid: source and data read from it.
3. else source `unknown`.

PyPI and GitHub release installs have no `.git`, so the release procedure runs the script from the tag before
`uv build` (step J14), then deletes the file.

### 2.2 Usage

```bash
.venv/bin/python scripts/write_build_info.py --source pypi --date 2026-12-02T10:00:00Z --commit <sha>
```

| Option      | Required | Default                                | Value                      |
|-------------|----------|----------------------------------------|----------------------------|
| `--source`  | yes      | -                                      | `pypi` or `github-release` |
| `--version` | no       | `sources/constants.py:PROGRAM_VERSION` | Released version           |
| `--date`    | no       | current UTC time                       | Release date, ISO 8601     |
| `--commit`  | no       | `unknown`                              | Released commit            |
| `--output`  | no       | `sources/build_info.json`              | Destination file           |

On success the script prints the destination path on stdout and exits `0`. Argument errors exit `2` (`argparse`).

### 2.3 Output

```json
{
  "source": "pypi",
  "version": "2.0.0",
  "date": "2026-12-02T10:00:00Z",
  "commit": "<sha>"
}
```

Written by `sources/utils/build_info.py:write_build_info` (indented JSON, final line break). Read back by
`sources/utils/build_info.py:_from_file`, which accepts the file only when `source` is one of
`sources/constants.py:RELEASE_SOURCES` and replaces empty fields with `unknown`.

### 2.4 Consumers

| Consumer                                                   | Uses                                                  |
|------------------------------------------------------------|-------------------------------------------------------|
| `jccs info --build`, `jccs info --json`                    | `source`, `version`, `date`, `commit`                 |
| `sources/integrations/update/installers.py:detect_install` | `source` selects the update method                    |
| `sources/subcommands/update/handler.py:_context`           | `version` is the running version compared to releases |

## 3. Data flow

```text
release procedure
  -> scripts/write_build_info.py --source <s> --commit <sha>
  -> sources/utils/build_info.py:write_build_info      sources/build_info.json
  -> packaging (wheel or binary)

installed jccs
  -> sources/utils/build_info.py:collect_build_info    no .git: reads sources/build_info.json
  -> jccs info --build / jccs update
```

## 4. generate_docs.py

### 4.1 Why it exists

The flag and rule reference pages of `docs/` describe data that already lives in the code. Writing them by hand
would let them drift at every new flag or rule change, so they are generated (`docs/STYLE.md`, "Generated pages").

### 4.2 Usage

```bash
make docs
.venv/bin/python scripts/generate_docs.py --check
```

| Option     | Default | Effect                                                                    |
|------------|---------|---------------------------------------------------------------------------|
| (none)     | -       | Writes the pages that changed, removes stale generated pages, lists both  |
| `--check`  | off     | Writes nothing; prints `missing:`, `out of date:`, `stale:` lines, exit 1 |
| `--output` | `docs/` | Documentation directory (the tests generate into a temporary directory)   |

`make docs` runs this script, then the `scripts/generate_docs.py` of every official addon of `addons/` that has one
(`jccs-python`, `jccs-cpp`, `jccs-typescript`), with the addon folder on `PYTHONPATH`: it regenerates the rule pages
of `addons/jccs-<addon>/docs/rules/` (each script also takes `--check`; the addon suites run that check).

Exit `0` on success, `1` when `--check` finds a difference or the code cannot be documented (`GenerationError`,
message on stderr).

### 4.3 Pages and sources

The script holds the command and flag pages. The Markdown helpers (`page`, `table`, `wrap`, `code`, `fenced`,
`Page`) and the rule pages (`rules_index`, `ruleset_index`,
`category_page_content`, `set_categories`) live in `sources/docs/` and are imported from there
(`devs/docs/sources/docs.md`), so that `jccs_api.docs.generate_rule_pages` builds the rule pages of an addon with the
same code.

| Page                                       | Built from                                                                     |
|--------------------------------------------|--------------------------------------------------------------------------------|
| `docs/reference/flags.md`                  | `sources/constants.py:ROOT_COMMAND` (every `FlagSpec` of every command)        |
| `docs/reference/cli/<command>.md`          | the same, plus `sources/cli/help.py:render_usage` and `EXIT_CODES`             |
| `docs/reference/rules/README.md`           | `rules_index`: every ruleset of `RuleCatalog.load().rulesets`, by language     |
| `docs/reference/rules/<set>/README.md`     | `ruleset_index`: the set, its guide, its categories and the table of its rules |
| `docs/reference/rules/<set>/<category>.md` | `category_page_content`: each `RuleDefinition` of the category in the set      |
| `docs/reference/api/README.md`             | `api_index`: the modules of `API_MODULES`, `API_VERSION` and `API_REVISION`    |
| `docs/reference/api/<module>.md`           | `api_page`: one section per name of the `__all__` of a `jccs_api` module       |

- Rule pages are written per set (`set_categories`, `rules_in`); a category the set has no rule in gets no page.
  Each rule section shows its properties, checks, arguments and first good and bad example.
- The breadcrumb of a category page is `Documentation › Reference › Rules › <set> › <category>`; the `Reference`
  crumb is dropped when the line would pass `DOCS_LINE_WIDTH` (120), so that the page keeps the width of
  `docs/STYLE.md`.

- Flag tables: syntax, default, and "Since" from `FlagSpec.since`, or `sources/constants.py:FIRST_VERSION` (`2.0.0`) when it is empty.
  Rule pages use `RuleDefinition.since` the same way.
- Flag paragraphs: the `FlagSpec` description, choices, `variadic`, `repeat`, `inherited`, `requires`, `conflicts`
  (declared on either side), exclusive groups, then `FLAG_NOTES` for rules enforced by the handlers only.
- `check` flags in `sources/constants.py:UNAVAILABLE_FLAGS` get a `[!WARNING]` callout.
- Examples: `EXAMPLE_OVERRIDES`, else the command, the required flags and `SAMPLE_VALUES`. Each example is parsed
  with `sources/cli/parser.py:ArgumentParser` (the part after a `|`, before a `<`); a failure stops the generation.
- Example files: CR characters and trailing whitespace are removed from the block and announced in a sentence
  above it, so the pages keep LF line endings and no trailing spaces.
- API pages (`api_pages`): each name of `__all__` is documented by introspection (`inspect`): a class gets its
  declaration (bases, and the constructor signature of a dataclass), its kind, the first paragraph of its
  docstring, the `Attributes` section of the docstring as a table (the members of an enum instead) and its own public
  methods and properties; a function gets its signature and its `Parameters`, `Returns` and `Raises` sections; a
  constant or type alias gets its value and the comment above its assignment (in the module, or in the module it is
  imported from). Annotations lose their module prefixes (`annotation_text`), defaults are rendered by `value_text`,
  and parenthesised references to the plans (`(plan 19, section 5.3)`, `(API-S1)`) are removed
  (`PLAN_REFERENCE_PATTERN`).
- Category page names, rule headings, anchors and rule order come from `sources/explain/links.py` (`category_page`,
  `rule_heading`, `heading_anchor`, `rule_order`), which `jccs explain` uses for its links
  (`docs/reference/rules/<set>/<page>.md`), so a link always points to a generated heading. Page names and order come
  from `sources/constants.py:CATEGORY_PAGES` (Epitech order); a new category gets its kebab-case name.

### 4.4 Data held by the generator

| Name                | Holds                                                          | Update when                      |
|---------------------|----------------------------------------------------------------|----------------------------------|
| `EXAMPLE_OVERRIDES` | Full example lines for flags that need context                 | A flag needs a better example    |
| `SAMPLE_VALUES`     | One sample per value name (`<path>`, `<n>`...)                 | A flag uses a new value name     |
| `SAMPLE_RULE`       | Rule and argument used by rule examples                        | That rule or argument is renamed |
| `DEFAULT_TEXTS`     | Default text when the spec default is `None` but means a value | A flag gets such a default       |
| `FLAG_NOTES`        | Constraints checked by handlers, not by the parser             | A handler adds a constraint      |
| `EXIT_CODES`        | Exit codes each command returns, and their meanings            | A command returns a new code     |
| `DETECTION_TEXTS`   | Meaning of each `Detection` level (`sources/docs/rules.py`)    | A level is added                 |
| `API_MODULES`       | Public modules of `jccs_api`: page name and index description  | A public module is added         |

`CATEGORY_PAGES` (page name and order of the built-in categories) lives in `sources/constants.py`; update it there
when a category is added or renamed.

A missing sample value, flag, rule or detection text, or a public `jccs_api` name without docstring nor comment,
raises `GenerationError` instead of writing a wrong page.

## 5. bench_check.py

The benchmark of plan 26 (`devs/plans/26-check-speed.md`, step 1): an optimisation of the check MUST keep the report
identical, and this script proves it.

```bash
.venv/bin/python scripts/bench_check.py . --target sources/engine --json
.venv/bin/python scripts/bench_check.py <project> --repeat 3
```

| Option       | Default | Meaning                                                                            |
|--------------|---------|------------------------------------------------------------------------------------|
| `root`       | -       | Project directory (the configuration of the project applies)                       |
| `--target`   | none    | File or directory to analyse, relative to the root; repeatable (none: everything)  |
| `--repeat`   | `1`     | Runs; `best_s` is the fastest                                                      |
| `--parallel` | engine  | Worker count passed to `CheckOptions.parallel` (plan 26 SPEED-03); none: auto      |
| `--json`     | off     | One JSON object instead of `key: value` lines                                      |

Each run is cold: `use_cache=False`, no `.JCCS` is created. The output gives the best and every wall time, the
phases of `CheckReport.timing`, the analysed files, the diagnostics, and `digest`: the first 16 hexadecimal digits of
a SHA-256 over every diagnostic (rule, check, location, message, severity, detection, fingerprint) in report order.
Two runs with the same digest give the same report.

## 6. bench_fix.py

The benchmark of plan 30 (`devs/plans/30-fix-speed.md`, FIXSPEED-01): an optimisation of `--fix` MUST keep the fixed
contents, the fixes and the report identical whenever the engine before it reached a fixpoint, and this script proves
it.

```bash
.venv/bin/python scripts/bench_fix.py --generate 400 /tmp/fixbench/p400
.venv/bin/python scripts/bench_fix.py /tmp/fixbench/p400 --unsafe --parallel 8 --dump /tmp/fixbench/p400.json
```

| Option                         | Default | Meaning                                                                                     |
|--------------------------------|---------|---------------------------------------------------------------------------------------------|
| `project`                      | -       | Project directory (the configuration of the project applies)                                |
| `--generate <files> <dir>`     | -       | Write the C project of plan 30 section 2 (replaced, then made a git repository) and stop    |
| `--unsafe`                     | off     | Apply the unsafe fixes too (`--unsafe-fixes`)                                               |
| `--parallel`                   | engine  | Worker count passed to `FixOptions.parallel` (plan 30 FIXSPEED-06); none: the engine default |
| `--json`                       | off     | One JSON object instead of `key=value` pairs                                                |
| `--dump <file>`                | none    | Write `outcome_data` (per file and final diagnostics) as JSON, to compare two runs          |

The project is checked cold (`use_cache=False`, no `.JCCS` created), then `fix_project` runs on its files with the
project and the run of the check as its start, as `check --fix` does. The output gives the check and fix times, the
passes, `converged`, the applied, rejected and left fixes (diagnostics whose fix is at the applied levels), and
`digest`: the first 16 hexadecimal digits of a SHA-256 over `outcome_data`, the digest of each fixed content, the
applied fixes (rule, kind, location of the diagnostic), the rejected ones (rule, kind, reason), and the final
diagnostics. The offsets of the edits are left out: a fix applied in another pass has the same effect with other
offsets.

## 7. Adding a script

1. Create `scripts/<verb>_<object>.py` with a module docstring that shows one example command.
2. Insert the repository root in `sys.path` before importing `sources.*`, as `write_build_info.py` does.
3. Keep the logic in `sources/` when `jccs` or the tests need it; the script only parses arguments and calls it.
4. Add a row to the table of section 1 and a section to this page.
5. A script the tests need is run as a program (`subprocess`), never imported (`JT_APPLICATION_JCCS_Docs`).

## 8. Invariants and limits

INVARIANT: `--source` only accepts `pypi` and `github-release` (`argparse` choices and
`sources/utils/build_info.py:write_build_info`).
INVARIANT: a checkout never uses the file: `.git` is checked first (`sources/utils/build_info.py:collect_build_info`).
LIMIT:     `--version`, `--date` and `--commit` are not validated; any text is written as given.
LIMIT:     a write error (missing directory, permissions) ends with a Python traceback and exit `1`.
LIMIT:     `.gitignore` force-includes `sources/build_info.json` (`!sources/build_info.json`), so a file written in a
checkout shows as untracked and can be committed; the release procedure deletes it after `uv build`.

INVARIANT: generated pages start with `GENERATED_MARKER`; only such files are removed as stale, and only inside
`docs/reference/cli/`, `docs/reference/rules/` and `docs/reference/api/` (`GENERATED_DIRECTORIES`; the 2.x pages
`docs/reference/rules/<category>.md` were removed that way).
INVARIANT: the output does not depend on the hash seed (sets are sorted before rendering); a second run writes nothing
(`JT_APPLICATION_JCCS_Docs`).
LIMIT:     a flag added after `2.0.0` without `since` is shown as `2.0.0`; nothing checks the value.
LIMIT:     only the first good and the first bad example of a rule are shown.
LIMIT:     links from generated pages to hand-written pages (`docs/README.md`) are not checked by
`JT_docs_style_and_links`; `JT_docs_handwritten_pages` checks them in `docs/`.
LIMIT:     an API page documents the names of `__all__` only; a method inherited from a base class is listed on the
page of the class that defines it, not on its subclasses.

LIMIT:     `bench_check.py` timings depend on the machine and its load; compare runs made on the same machine, one at a
time.
