# scripts

Code:    scripts/write_build_info.py, sources/utils/build_info.py, scripts/generate_docs.py, sources/explain/links.py,
         sources/docs/, scripts/bench_check.py, scripts/bench_fix.py, scripts/bench.py, scripts/fuzz_fixers.py,
         tests/JT/FIXERS/fuzz_checks.py, scripts/build_archive.py, scripts/corpus.py, tests/corpus/, scripts/field.py,
         scripts/release.py
Plans:   devs/plans/12-distribution-and-maintenance.md, devs/plans/15-explanations.md, devs/plans/19-public-api.md,
         devs/plans/26-check-speed.md, devs/plans/30-fix-speed.md, devs/plans/31-fix-quality.md,
         devs/plans/33-portable-archive.md, devs/plans/34-format-and-lsp.md, devs/plans/36-speed-and-review.md,
         devs/plans/37-hardening.md, devs/plans/38-memory.md
Checked: 2026-12-24

Maintenance scripts run by maintainers or by the release procedure, never by `jccs` itself.

## 1. Responsibility

`scripts/` holds standalone Python programs for release and maintenance tasks. A script:

- MUST be run from a checkout, with the Python of the checkout (`.venv/bin/python` or `uv run python`).
- MUST NOT be imported by `sources/` or by the tests.
- MAY import `sources.*`: it inserts the repository root at the front of `sys.path` itself.

| File                  | Role                                                                       |
|-----------------------|----------------------------------------------------------------------------|
| `write_build_info.py` | Writes `sources/build_info.json`, the build record of a release install    |
| `generate_docs.py`    | Generates the reference pages of `docs/` from the code                     |
| `bench_check.py`      | Times a cold `check_project` and prints a digest of its diagnostics        |
| `bench_fix.py`        | Times `fix_project` and prints a digest of the fixes and contents          |
| `bench.py`            | Runs the benchmark workloads against `tests/bench/baseline.json`           |
| `fuzz_fixers.py`      | Fuzzes the fixers on mutated rule examples; saves the failing cases        |
| `build_archive.py`    | Builds and tests the portable archive `jccs-<version>-linux-x86_64.tar.gz` |
| `corpus.py`           | Checks the pinned real-world corpus against `tests/corpus/baseline.json`   |
| `field.py`            | Fixes the corpus projects and checks compile, assembly, lines and memory   |
| `release.py`          | Writes or checks the version of a release (three places, CHANGELOG)        |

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

| Option      | Required | Default                                | Value                                 |
|-------------|----------|----------------------------------------|---------------------------------------|
| `--source`  | yes      | -                                      | `pypi`, `github-release` or `archive` |
| `--version` | no       | `sources/constants.py:PROGRAM_VERSION` | Released version                      |
| `--date`    | no       | current UTC time                       | Release date, ISO 8601                |
| `--commit`  | no       | `unknown`                              | Released commit                       |
| `--output`  | no       | `sources/build_info.json`              | Destination file                      |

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
| `SAMPLE_VALUES`     | One sample per value name (`<path>`, `<n>`, `<size>`...)       | A flag uses a new value name     |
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

## 7. bench.py

The benchmark harness of plan 31 (FIXQ-01, IDEAS 8.1): fixed workloads compared with a committed baseline, so that a
speed or result regression of `check` or `--fix` is seen before a release.

```bash
make bench                                     # compare with tests/bench/baseline.json
make bench-update                              # write the baseline (on the machine that compares)
.venv/bin/python scripts/bench.py --only c-fix-100-unsafe --repeat 5
```

| Option              | Default | Meaning                                                                    |
|---------------------|---------|----------------------------------------------------------------------------|
| `--only <name> ...` | all     | Workloads to run (`--list` prints them)                                    |
| `--repeat <n>`      | 3       | Runs of each workload; the median is compared                              |
| `--tolerance <x>`   | 1.3     | Factor above the baseline median that fails a workload                     |
| `--update`          | off     | Write the results into the baseline (other workloads are kept)             |
| `--baseline <file>` | -       | Baseline file (default `tests/bench/baseline.json`)                        |
| `--json`            | off     | Print the results as JSON too                                              |

`WORKLOADS` lists each workload: a language, a size, a check or a fix run (safe or `--unsafe-fixes`) and a worker
count. The projects are generated in a temporary directory: C by `bench_fix.generate_project`, Python, C++ and
TypeScript by the generators of the script, with a `.JCCS/jccs.ini` that enables the addon (`ADDON_CONFIG`); a
workload whose addon is not installed is skipped. A check workload times `check_project` and digests its diagnostics
(`bench_check.diagnostics_digest`); a fix workload times `fix_project` (`bench_fix.run_fix`) and digests its outcome.
A warm workload (`Workload.warm`, plan 36 POLISH-01) runs the check twice with the result cache and times the second
run; its project is `generate_mixed` (the C project plus `count / 8` Python modules, `MIXED_CONFIG` checks `c, python`
and enables the python addon), and it fails when the second run does not serve every file from the cache
(`cache_hits` against `files`, before the baseline is read).

A workload fails when two of its runs disagree, when its digest differs from the baseline (the report or the fixes
changed: write the baseline again only when the change is intended), when its median is above the baseline median
times the tolerance, or when its peak memory is too high (`memory_problem`, below). The baseline (`BASELINE_VERSION`
1) keeps per workload the median, the digest, the counts and `peak_mb`; it is forced into git by `.gitignore`.

Memory (3.9.2, plan 38 MEM-09): `run_isolated` runs each repetition in a fresh `spawn` child process (`_child`), so
`peak_mb` (the larger `ru_maxrss` of the child and of its own children, in MiB) is the peak of that run, not of the
harness or of an earlier workload; the workload records the largest peak of its runs. `memory_problem` fails a
workload whose peak is above `Workload.memory_mb` (a budget in MiB; no workload sets one yet) or above the baseline
peak times `MEMORY_TOLERANCE` (1.25). A workload with `Workload.report` (a format) runs the command line
(`sources/application.py:main`, `check --ci --no-cache --no-log -s -p <n|auto> --report <format>:<file>`) and digests
the report file instead of the diagnostics, with the root replaced by `<root>` and the `"version"` of JCCS by
`<version>`, so that a release does not change it. `Workload.parallel` 0 means `-p auto`.

| Workload                  | Project                                        | Run                         |
|---------------------------|------------------------------------------------|-----------------------------|
| `c-large-check-120`       | `generate_large`: 120 files of about 30 KB     | `check_project`, one worker |
| `c-large-check-120-json`  | Same                                           | `--report json:<file>`      |
| `c-large-check-120-pauto` | Same                                           | `check_project`, `-p auto`  |
| `c-large-fix-1`           | `generate_large`: 1 file                       | `fix_project`, safe fixes   |
| `c-huge-check-1`          | `generate_huge`: one C file of about 1 MB      | `check_project`, one worker |
| `c-format-400`            | `generate_project`: 400 C files                | Cold `format --diff`        |
| `c-format-400-clean`      | Same, formatted first                          | Warm `format --check`       |

`generate_large` writes `count` files of `LARGE_FILE_FUNCTIONS` (80) functions with layout findings
(`_large_file`) and `include/large.h`; `generate_huge` writes files of 35 times as many functions and a `jccs.ini`
(`HUGE_CONFIG`, schema 7) whose `max_file_size` (4 MiB) lets them load.

Format workloads (3.10.0, plan 34 EDIT-03) set `Workload.format`. `run_format` runs `jccs format -p <n|auto>` through
`sources/application.py:main` in the generated project: `dirty` (`c-format-400`) times a cold
`format --diff --no-cache`; `clean` (`c-format-400-clean`) runs `format`, then `format --check` to fill the result
cache, then times a second `format --check`, which MUST cost one warm check. The digest is the one of the output
(the root replaced by `<root>`), and the counts are `exit_code` and `diff_lines`.

## 8. fuzz_fixers.py

The fuzzer of plan 31 (FIXQ-02, IDEAS 5.3): every rule with a fix and a bad example, built-in or of an installed
official addon, gets seeded layout mutations of its bad examples, each fixed with safe fixes then with
`--unsafe-fixes`, with the plan of the rule alone and with the rules of its ruleset and language.

```bash
make fuzz SEED=100 VARIANTS=12
.venv/bin/python scripts/fuzz_fixers.py --addon python --only PYPEP8-E127 --variants 20 --save
```

| Option               | Default | Meaning                                                              |
|----------------------|---------|----------------------------------------------------------------------|
| `--seed <n>`         | 1       | First seed; variant `k` of example `e` uses `seed + 1000 e + k`      |
| `--variants <n>`     | 3       | Variants of each bad example                                         |
| `--only <rule> ...`  | all     | Rule IDs or codes                                                    |
| `--addon <name> ...` | all     | Packages to fuzz (`jccs` for the built-in rules)                     |
| `--scope`            | `both`  | `rule` (the rule alone), `all` (its ruleset and language) or `both`  |
| `--format`           | off     | Format each variant (`jccs format`) instead of fixing it (3.10.0)    |
| `--save`             | off     | Save each failing variant under `tests/JT/FIXERS/fuzz_cases/`        |
| `--stop-after <n>`   | 0       | Stop after `n` failing variants (0: never)                           |

The logic lives in `tests/JT/FIXERS/fuzz_checks.py`, shared with `JT_FIXERS_JCCS_Fuzz`: `mutate` (trailing
whitespace, blank lines, indentation, comment lines, brace placement for the C family, doubled spaces), and
`check_variant`, the five checks: no crash, a fixpoint, idempotence, `Verifier.same_program` with safe fixes only (with
the named proofs of the applied fixes), and no rule with more findings after the fix than before. A saved case holds
the files of the variant and `case.json` (rule, addon, scope, mode, seed, problems); the JarTest replays every case,
so a fixed bug stays fixed. Make `make fuzz` pass before a release; the exit code is 1 when a variant failed.

`--format` (plan 34 EDIT-04) runs the mode `FORMAT_MODE` only: `check_variant` calls `check_format_variant`, which
reduces the plan with `sources/fixers/layout_set.py:layout_plan` (a plan without a layout check passes), runs
`fix_project` with `FORMAT_MAX_PASSES` (10, imported from `sources/subcommands/format/handler.py`), and fails on a crash,
no fixpoint, a second format that changes a file (not idempotent) or a change the language verifier refuses
(`_program_problems`). `make fuzz` runs the fuzzer twice with the same seed and variants: the fixes, then `--format`.

## 9. build_archive.py

The portable archive of plan 33 (`devs/plans/33-portable-archive.md`): a folder that runs without any **Python** on
the machine, attached to each GitHub release (release rows J15b, J15c, J19).

```bash
make archive                                   # build into dist/ and run tests 2 to 4
uv run python scripts/build_archive.py --wheel dist/<wheel> --out dist --full   # the release: tests 1 to 4
```

| Option         | Default                     | Meaning                                                                   |
|----------------|-----------------------------|---------------------------------------------------------------------------|
| `--python`     | `3.15` (`DEFAULT_PYTHON`)   | CPython to embed (`uv python install`, python-build-standalone)           |
| `--wheel`      | built from this checkout    | Wheel to install; the release passes the one of `dist/`                   |
| `--out`        | `dist/`                     | Folder of the `.tar.gz` and its `.sha256`                                 |
| `--test`       | off                         | Tests 2 to 4 of plan 33 section 4 on the unpacked archive                 |
| `--full`       | off                         | Also test 1: the JarTest suite run by the embedded CPython                |

Build: the interpreter is installed by uv into a work folder and copied to `<folder>/python/`; the wheel is installed
in it with its `[ui]` extra (`uv pip install --break-system-packages`); `strip_python` removes what JCCS never imports
(`UNUSED_STDLIB`, Tcl/Tk, `pip`, `setuptools`); `sources/build_info.json` is written with source `archive`;
`compileall --invalidation-mode unchecked-hash` compiles every module, so the bytecode stays valid wherever the folder
is unpacked; `bin/jccs` (`LAUNCHER`: `python3 -I -c` the entry point) and `install.sh` (`INSTALLER`: a link in
`~/.local/bin`) are added with `LICENSE`, `README.md`, `CHANGELOG.md`, `VERSION`; the folder is packed owned by
root, and `<name>.sha256` holds `<hex>  <name>`.

Tests (on a fresh unpack, a private `HOME`, `PATH` with the system tools only): `--version`, `info --build`
(`source: archive`), `test --filter 'selftest/*'`, `doctor --offline`; the feature matrix
(`tests/JT/ARCHIVE/JT_ARCHIVE_JCCS_Matrix.py` with `JCCS_TEST_COMMAND`); the digests of a JSON check (`-p 4`) and of
`--fix --unsafe-fixes` on a generated project against the same runs from this checkout; with `--full`, the JarTest
suite of this checkout run by a copy of the interpreter (JarTest and the official addons but `jccs-sample` installed
in the copy only, as `make install` does, the UI visual group left out with `JCCS_TESTS_SKIP_UI_GROUPS`). The exit code is 1 when a test fails; the archive stays in `--out`.

## 10. corpus.py

The real-world corpus gate of plan 36 (POLISH-09, IDEAS 1.3): pinned open-source projects checked with the current
code, so that a crash, a parse error or a slowdown on code JCCS never saw in its tests is found before a release.

```bash
make corpus                                    # compare with tests/corpus/baseline.json
make corpus-update                             # write the baseline
.venv/bin/python scripts/corpus.py --only lua fmt
```

| Option              | Default                 | Meaning                                                 |
|---------------------|-------------------------|---------------------------------------------------------|
| `--only <name> ...` | all                     | Projects to check (`--list` prints them)                |
| `--tolerance <x>`   | 1.5                     | Factor above the baseline time that fails a project     |
| `--update`          | off                     | Write the results into the baseline (others are kept)   |
| `--clones <dir>`    | `$TMPDIR/jccs-corpus`   | Folder of the clones, kept between runs                 |

`tests/corpus/projects.toml` lists each project: name, repository, pinned commit, the tag or branch it comes from,
language, licence, the folders checked out (`paths`, a sparse checkout; empty for the whole project) and the content
of its `.JCCS/jccs.ini` (the ruleset of its language, its addon enabled). The first run fetches each commit with
`git fetch --depth 1` into `<clones>/<name>-<commit[:12]>`; later runs reuse the clone, so only the first one needs
the network. Each project gets one cold `check_project` (no result cache), in a fresh `spawn` child process
(`measure_isolated`, 3.9.2), which adds `peak_mb` (the `ru_maxrss` of the child, in MiB) to the result of `measure`.
Since 3.10.0, a second child runs `measure_format` (plan 34 EDIT-04): a cold check, then
`sources/subcommands/format/handler.py:format_report` in memory, nothing written. It adds `format_seconds` (the
format after the check), `format_peak_mb`, `format_digest` (of the `format --diff` output), `format_files`,
`format_settled` (fixpoint reached) and `format_again` (the files that a second format of the result changes, checked
with `CheckOptions.contents`).

The baseline (`BASELINE_VERSION` 1) keeps per project the time, the digest of the findings
(`bench_check.diagnostics_digest`), the file and finding counts, the findings per rule, the parse errors
(`jccs/syntax-error`, `jccs/analysis-error`) and the crashes. A crash fails; more parse errors than the baseline fail; a
time above the baseline times the tolerance fails; a peak memory above the baseline `peak_mb` times `MEMORY_TOLERANCE`
(1.25, plan 38 MEM-09) fails; a format without fixpoint or not idempotent fails; a format time above the larger of the
baseline `format_seconds` and `FORMAT_MIN_SECONDS` (1.0 s), times the tolerance, fails, and so does a `format_peak_mb`
above the baseline times `MEMORY_TOLERANCE`; a changed digest of the findings or of the format is `REVIEW`, printed with
the rule counts or the formatted file counts that changed, and does not fail: the change may be the intended effect of a
rule change, then `make corpus-update` records it. The run is by hand, before `/release` (row of the release skill and
of `devs/RELEASING.md`), never in `make tests`.

First baseline (2026-12-22, about 33 s with the clones): lua 5.5.1, cJSON 1.7.19, kilo, a CPython 3.15.3 stdlib subset
(`Lib/json`, `Lib/email`, `Lib/collections`), fmt 12.2.1 (`include`, `src`), ky 2.3.0 (`source`), 95 000 lines in
all.

LIMIT:     the parsers report `jccs/syntax-error` on valid code of the corpus: the baseline of 2026-12-22 records them
           (54 in lua, 36 in cJSON, 14 in fmt, 1 in the CPython subset) so that only new ones fail. The C parser of
           3.9.1 reads `extern "C"` blocks and the macros of these projects (`devs/docs/sources/analysis.md`), so a run
           reports fewer; fewer never fails, and `make corpus-update` records the new counts.

## 11. field.py

The field gate of plan 37 (HARDEN-49): what the corpus does not check. It fixes copies of the corpus projects with
the current `bin/jccs` and checks that the result still builds.

```bash
make field                                      # every project of tests/corpus/projects.toml
.venv/bin/python scripts/field.py --only lua kilo --max-memory 1024
```

| Option              | Default                     | Meaning                                              |
|---------------------|-----------------------------|------------------------------------------------------|
| `--only <name> ...` | all                         | Projects to check (an unknown name stops the script) |
| `--clones <dir>`    | `$TMPDIR/jccs-corpus`       | Folder of the clones, shared with `corpus.py`        |
| `--max-memory <n>`  | 1024 (`DEFAULT_MEMORY_MIB`) | Peak memory of one check, in MiB                     |

It imports `Project`, `read_projects`, `checkout`, `PROJECTS_PATH` and `CLONE_FOLDER` from `corpus.py`, so the
projects, the pinned commits and the clones are those of `make corpus`. Every `jccs` run uses `QUIET`
(`--no-history`, `--no-log`, `--no-cache`, `--no-color`, `--super-silent`) and `RUN_TIMEOUT` (1800 s). For each
project, in a temporary folder `jccs-field-*`:

| Check           | Function        | Passes when                                                                          |
|-----------------|-----------------|--------------------------------------------------------------------------------------|
| `memory`        | `memory`        | A cold `check -p 1` on a copy exits `0` or `84` with a peak at most the limit        |
| `compile`       | `fix_safety`    | After `check --fix` on a copy, every file that compiled before still compiles        |
| `assembly`      | `fix_safety`    | For `ASSEMBLY_PROJECTS` (`kilo`, `lua`), each C file keeps its `gcc -S -O1 -g0` text |
| `changed-lines` | `changed_lines` | `check --fix --changed-lines HEAD` edits only lines near the inserted one            |

- `compiling` runs the command of `COMPILERS` for the language on each file of `SOURCE_SUFFIXES`, with `-I` for
  every header folder and its parents inside the project (`includes_of`, so that `#include "fmt/core.h"` finds
  `include/`): `gcc -fsyntax-only`, `g++ -std=c++20 -fsyntax-only`, `python -m py_compile`.
  Files that do not compile before the fixes are left out; a language without a compiler on `PATH` checks nothing.
  LIMIT: TypeScript has no compiler entry (`tsc` is not called), so `ky` only gets the `memory` check.
- `changed_lines` commits a copy in a scratch git repository, inserts one blank line in the middle of its first
  source file, runs the fix, then fails when `git diff` names another file or when a line diff (`difflib`) of that
  file changed a line farther than `CHANGED_LINES_MARGIN` (3) from the inserted one.
- `run_jccs` with a limit wraps the run in GNU time (`TIME_COMMAND`, peak in KiB after `PEAK_MARKER`) and, when
  `systemd-run` exists, in `systemd-run --user --scope -p MemoryMax=<n>M -p MemorySwapMax=0`, so a run past the limit
  is killed. Without GNU time the peak is `getrusage(RUSAGE_CHILDREN).ru_maxrss`.

Each check prints `PASS` or `FAIL <project> <check>: <detail>`; the exit code is `0` when every check passed, else
`1`. The run is by hand, outside the sandbox, after `make corpus` (release row J7d of `devs/RELEASING.md`), never in
`make tests`.

LIMIT:     the `memory` check runs `jccs check` in the shared clone, not in a copy.
LIMIT:     without GNU time, the peak of `memory` is the largest child process of the script so far, not of that run.

## 12. release.py

Rows J1 and J3 of the release procedure (plan 36, POLISH-15): the version in its three places and the CHANGELOG
heading. Nothing is committed, tagged, built nor published; the other rows stay in `devs/RELEASING.md` and the
release skill.

```bash
make release-prepare RELEASE=3.9.0 [DATE=2026-12-23]   # scripts/release.py prepare 3.9.0 [--date ...]
make release-check [RELEASE=3.9.0]                     # scripts/release.py check [3.9.0]
```

| Command                            | Effect                                                                                                                                                               |
|------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `prepare <version> [--date <day>]` | Writes `pyproject.toml` `version`, `PROGRAM_VERSION`, `VERSION` (`v<version>`); `## [Unreleased]` becomes `## [<version>] - <day>` and `Addon API: 1.<API_REVISION>` |
| `check [<version>]`                | The three places agree (and hold `<version>` when given)                                                                                                             |
| `--root <dir>`                     | Repository to work on (default: this checkout; the tests use scratch copies)                                                                                         |

`prepare` writes nothing when a check fails: a malformed version (`VERSION_PATTERN`: `x.y.z`, optionally `a1`, `b1`,
`rc1`), a version not newer than `VERSION` (`version_key`: a pre-release is older than its release), the three
places in disagreement, no or an empty `## [Unreleased]` section, or a section of that version already there. Exit
`0` done or consistent, `1` refused or inconsistent, `2` usage (`argparse`).

## 13. Adding a script

1. Create `scripts/<verb>_<object>.py` with a module docstring that shows one example command.
2. Insert the repository root in `sys.path` before importing `sources.*`, as `write_build_info.py` does.
3. Keep the logic in `sources/` when `jccs` or the tests need it; the script only parses arguments and calls it.
4. Add a row to the table of section 1 and a section to this page.
5. A script the tests need is run as a program (`subprocess`), never imported (`JT_APPLICATION_JCCS_Docs`).

## 14. Invariants and limits

INVARIANT: a benchmark workload fails on a changed digest whatever its time (`bench.py:compare`).
LIMIT:     `peak_mb` of `bench.py` and `corpus.py` is `ru_maxrss` (resident set, peak of the largest process), not the
           Pss sum that `[jccs] max_memory` measures: a run with workers is not compared with its budget there.
INVARIANT: `release.py prepare` writes every file or none, and the checkout agrees with itself
           (`JT_APPLICATION_JCCS_Release`).
INVARIANT: the corpus baseline holds digests, counts and timings only, never code of the corpus projects.
INVARIANT: the fuzzer and `JT_FIXERS_JCCS_Fuzz` run the same checks (`tests/JT/FIXERS/fuzz_checks.py:check_variant`).
LIMIT:     the benchmark medians belong to one machine; another machine writes its own baseline before comparing.
INVARIANT: the archive is published only after its tests passed (release rows J15b and J15c).
LIMIT:     the archive is built on Linux x86_64 only (`archive_asset_name`); macOS, Windows and musl need other builds.
LIMIT:     the fuzzer mutates layout and comments only, never tokens on purpose: it tests the fixers, not the parsers.
LIMIT:     the format time of `corpus.py` is compared from `FORMAT_MIN_SECONDS` (1.0 s) up: a faster format never fails.
INVARIANT: `--source` only accepts the values of `RELEASE_SOURCES` (`pypi`, `github-release`, `archive`; `argparse` choices and
`sources/utils/build_info.py:write_build_info`).
INVARIANT: a checkout never uses the file: `.git` is checked first (`sources/utils/build_info.py:collect_build_info`).
LIMIT:     `--version`, `--date` and `--commit` are not validated; any text is written as given.
LIMIT:     a write error (missing directory, permissions) ends with a Python traceback and exit `1`.
LIMIT:     `.gitignore` force-includes `sources/build_info.json` (`!sources/**/*.json`), so a file written in a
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
