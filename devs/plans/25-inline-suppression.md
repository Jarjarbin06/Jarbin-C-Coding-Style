# 25: Inline suppression

Code:    sources/diagnostics/directives.py, sources/diagnostics/suppression.py, sources/diagnostics/model.py,
         sources/engine/runner.py, sources/engine/outcome.py, sources/configs/, sources/outputs/, sources/insights/,
         jccs_api/addon.py
Plans:   03-rule-system.md, 05-configuration-system.md, 06-diagnostic-system.md, 07-automatic-fixing.md,
         08-output-and-reporting.md, 09-performance.md, 13-insights.md, 14-watch-and-shell.md, 15-explanations.md,
         16-project-setup.md, 17-terminal-ui.md, 19-public-api.md, 20-language-frontends.md, 22-rulesets.md,
         23-python-addon.md, 24-cpp-addon.md, 26-check-speed.md, 27-typescript-addon.md, 28-fix-coverage.md
Checked: 2026-12-17
Status:  partial (released with JCCS 3.5.0 on 2026-12-15; left: the `jccs addons --test` warning of SUP-07 and the
         TODO lines of section 18)
Version: 3.5.0 (core), jccs-python 1.3.0, jccs-cpp 1.2.0, jccs-typescript 1.1.0
Prefix:  SUP-

How a finding is suppressed by a comment in the source, in every language JCCS checks: one JCCS directive form
inside the comment syntax of the language, the tool-native forms that addons declare (`# noqa: E501`,
`// NOLINT(...)`, `// eslint-disable-next-line ...`), what a suppressed finding still is in reports, the hygiene
diagnostics, and the project policy.

Re-targeted on 2026-12-15. The plan was written for JCCS 3.1.0 and not implemented; 3.1.0 to 3.4.0 shipped
without it. Its design is unchanged; what moved is the release (JCCS 3.5.0, SUP-22), the addon API revision
(`API_REVISION` 2, since 3.4.0 used revision 1), the schema baseline (the published 3.4.0, section 12.1), the
rule codes of the examples (the addon codes of 3.4.0: `PYPEP8-`, `CPPCORE-`, `CPPGOOGLE-`, `TSGOOGLE-`), the
third official addon (`jccs-typescript`, ESLint forms, section 6.3) and the interaction with the fix engine of
plan 28 (multi-file and unsafe fixes, section 7.5).

## 1. Purpose and scope

Today a finding is excluded only by configuration: `[rules] disable`, `[rule:<id>] exclude = <globs>` and
`[override:<glob>]` (plan 05 §4.3 to §4.5, `docs/guides/selecting-rules.md`). Configuration works per rule and per
path; it cannot say "this one call on line 42 is intended". Plan 06 §7 (DIAG-04, DIAG-05) sketched comment
directives and plan 05 §4.9 listed three draft keys; neither was built. Plans 23 (PYTHON-14, open question 8) and 24
(§11.3) leave inline suppression to a JCCS-wide plan. This plan is that plan; it supersedes plan 06 §7 and the three
draft keys of plan 05 §4.9 (section 16).

User decisions taken as input:

- Inline suppression MUST exist for every language: vanilla C and Make, and every addon language.
- Tool-native forms are accepted, configurable per project in `.JCCS/.jccs.ini`, with per-tool granularity (SUP-08).
- Delivery in JCCS 3.5.0 (SUP-22, re-targeted from 3.1.0); the official addons declare their native forms in
  `jccs-python` 1.3.0, `jccs-cpp` 1.2.0 and `jccs-typescript` 1.1.0.
- The `epitech` preset forbids directives and reports each one (SUP-21); the default policy is `allow` (SUP-20).
- Manual review items MAY be suppressed inline, as "reviewed and accepted" (SUP-11).

In scope:

| Topic        | Content                                                                                           |
|--------------|---------------------------------------------------------------------------------------------------|
| Targets      | Findings of automatic, heuristic and manual checks; never `jccs/*` diagnostics (section 3)        |
| Scopes       | Same line, next code line, block (begin and end), file; never project-wide (section 3.2)          |
| Syntax       | One JCCS form for every language, inside the comment syntax of the language (section 4)           |
| Detection    | Comment tokens of the frontend; text fallback for languages without tokens (section 5)            |
| Native forms | Declared by addons through `jccs_api`, mapped to rule codes through aliases (section 6)           |
| Semantics    | Counting, outcome, limits, score, history, `--since-last`, fixes, cache, fingerprints (section 7) |
| Reports      | text, JSON, SARIF `suppressions`, JUnit, github, HTML (section 8)                                 |
| Hygiene      | Unused, invalid and ignored directives as `jccs/*` diagnostics (section 9)                        |
| Cleanup      | Unsafe fixer that removes unused JCCS directives (section 9.4, SUP-23)                            |
| Policy       | `[suppressions]` section, `[rule:<id>] suppressible`, rule file key, presets (section 10)         |
| Surface      | Flags, commands, schemas, API, documentation, tests, delivery (sections 11 to 15)                 |

Out of scope:

| Topic                                                       | Reason                                                                                 |
|-------------------------------------------------------------|----------------------------------------------------------------------------------------|
| Project-wide suppression                                    | That is configuration (`[rules] disable`, `[override:<glob>]`)                         |
| Baselines (`--baseline`, `--write-baseline`)                | Plan 06 §6.5; external suppression, same model (`suppressed = baseline`), built apart  |
| Writing directives automatically (Ruff `--add-noqa` style)  | Adoption of a legacy code base is the baseline's job, not thousands of comments        |
| Directives that change rule arguments or severities         | Configuration only; a comment never re-configures a rule (ESLint `/* eslint rule: */`) |
| Path-scoped policy (`[override:<glob>] suppressions = ...`) | Not needed for the first version (LIMIT in section 18)                                 |

## 2. Prior art

### 2.1 Tools read

| Tool        | Forms                                                                                                                                                                                                                                          | Unused directives                               | Source                                                                                                              |
|-------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------------------------------------------|---------------------------------------------------------------------------------------------------------------------|
| flake8      | `# noqa` (whole line), `# noqa: E731,E123` (codes), `# flake8: noqa` (whole file, no codes); case-insensitive; `--disable-noqa`                                                                                                                | Not reported                                    | `https://flake8.pycqa.org/en/latest/user/violations.html`                                                           |
| Ruff        | `# noqa: F841`, `# ruff: noqa: F841` (file, own line), `# flake8: noqa` read as file-level                                                                                                                                                     | `RUF100` unused-noqa, fixable                   | `https://docs.astral.sh/ruff/linter/`                                                                               |
| pylint      | `# pylint: disable=`, `enable=`, `disable-next=`; own-line `disable` lasts to the end of the enclosing block; symbolic names, numeric IDs, categories, `all`                                                                                   | `useless-suppression` (I0021), opt-in           | `https://github.com/pylint-dev/pylint/blob/main/doc/user_guide/messages/message_control.rst`                        |
| clang-tidy  | `NOLINT`, `NOLINTNEXTLINE`, `NOLINTBEGIN`/`NOLINTEND`, each with an optional `(check, glob*)` list; a space before `(` makes it bare; unbalanced blocks are an error (`clang-tidy-nolint`)                                                     | Not reported                                    | `https://clang.llvm.org/extra/clang-tidy/`                                                                          |
| ESLint      | `eslint-disable` / `eslint-enable` blocks, `-line`, `-next-line`, file form at the top; reason after `--`; `noInlineConfig` turns all off                                                                                                      | `reportUnusedDisableDirectives`, default `warn` | `https://eslint.org/docs/latest/use/configure/rules`                                                                |
| cppcheck    | `cppcheck-suppress id` or `[a, b]` on the line or the line before, `-begin`/`-end`, `-file`, `-macro`; opt-in `--inline-suppr`                                                                                                                 | `unmatchedSuppression`                          | `https://cppcheck.sourceforge.io/manual.html`                                                                       |
| SARIF 2.1.0 | `result.suppressions[]` of `suppression` objects: `kind` `inSource` or `external`, `status`, `justification`, `location`; absent means unknown, an empty array means not suppressed; all results of a run either have the array or none has it | -                                               | `https://docs.oasis-open.org/sarif/sarif/v2.1.0/errata01/os/sarif-v2.1.0-errata01-os-complete.html` §3.27.23, §3.35 |

All pages read on 2026-12-11.

### 2.2 Pitfalls and the answer of this plan

| Pitfall                                                                                    | Answer                                                                                             |
|--------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------|
| Blanket suppression: bare `# noqa`, bare `NOLINT`, `disable=all` hide every future finding | The JCCS form requires selectors (SUP-04); bare native forms are not honoured (SUP-09)             |
| A missing `:` turns `# noqa E501` into a bare `# noqa` silently (flake8)                   | A malformed JCCS directive is `jccs/invalid-suppression`, never a wider suppression (SUP-05)       |
| Stale directives stay after the code is fixed                                              | `jccs/unused-suppression` per selector (SUP-12), on by default at `info`                           |
| A directive inside a string literal or in prose                                            | Read only in comment tokens, at the start of the comment body (SUP-06)                             |
| Unbalanced blocks hide the rest of the file                                                | An unterminated `ignore-begin` covers nothing and is invalid (SUP-03)                              |
| Fixes move code away from its directive                                                    | Directives are re-read on every fix pass; a safe fix that changes a directive is rejected (SUP-17) |
| Suppressions abused where a grader ignores comments (Epitech)                              | Policy `forbid` in the `epitech` preset; ignored directives reported (SUP-21)                      |
| Suppressed results disappear from audits                                                   | Summary counts always; `--show-suppressed`; SARIF keeps them; `--no-suppressions` (SUP-14, SUP-15) |

## 3. What can be suppressed

### 3.1 Targets

| Diagnostic                                                      | Suppressible inline | Notes                                                                   |
|-----------------------------------------------------------------|---------------------|-------------------------------------------------------------------------|
| Finding of an `automatic` check                                 | yes                 | When its rule is suppressible (section 10.2)                            |
| Finding of a `heuristic` check, counted or a review item        | yes                 | Same                                                                    |
| Review item of a `manual` check                                 | yes                 | Records "reviewed, accepted" next to the code; reason recommended       |
| Finding of a rule with `suppressible = false`                   | no                  | The directive is `jccs/invalid-suppression` (non-suppressible target)   |
| Finding of a `fatal` rule                                       | no                  | `suppressible` is forced to false for `fatal` (plan 03 §5.3, unchanged) |
| Finding located on a file without a line (REPOSITORY layer)     | file scope only     | `ignore-file` in that file, when the file has a comment syntax          |
| Finding with no file (project scope)                            | no                  | Configuration only                                                      |
| Finding on a file without comment syntax (`other` kind, binary) | no                  | Configuration only                                                      |
| `jccs/*` diagnostics, the hygiene codes of section 9 included   | never               | A selector naming a `jccs/*` code is `jccs/invalid-suppression`         |

### 3.2 Scopes

| Scope     | JCCS verb      | Covers                                                                                 |
|-----------|----------------|----------------------------------------------------------------------------------------|
| line      | `ignore`       | The line of the directive (section 5.4 for multi-line tokens)                          |
| next line | `ignore-next`  | The next line that holds a significant token, skipping blank and comment-only lines    |
| block     | `ignore-begin` | From the line after `ignore-begin` to the line before the matching `ignore-end`        |
| file      | `ignore-file`  | Every finding of the file; the directive MUST stand before the first significant token |

- `ignore-next` skips blank and comment-only lines so that directives stack and a long reason MAY continue on the
  following comment lines. It differs from ESLint and clang-tidy, which take the next physical line; native forms
  keep their own tool's meaning (section 6.3).
- A finding matches a scope by the start line of its primary location (`Location.line`). The end line is not used:
  a function-length finding is suppressed where it is reported, not anywhere in the function.
- `ignore-file` after the first significant token is `jccs/invalid-suppression`: a file-wide suppression is visible
  at the top of the file, under the file header comment.
- No scope is wider than one file (SUP-02).

## 4. Syntax

### 4.1 Grammar

```text
directive = "jccs:" ws* verb "[" selectors "]" ( ws+ "--" ws* reason )? ws*
verb      = "ignore" | "ignore-next" | "ignore-begin" | "ignore-end" | "ignore-file"
selectors = selector ( "," selector )*
selector  = ws* ( code | alias | rule_id ) ( ":" check )? ws*
reason    = every character up to the end of the comment or of the line, whichever comes first
ws        = space or tab
```

- The directive is the body of one comment: it starts right after the comment opener and optional whitespace (and,
  in a block comment, an optional leading `*` of a continuation line), or right after a line-comment marker of the
  language inside the same comment (`# type: ignore  # jccs: ignore[PYPEP8-E501]`). Text before it is prose and makes
  the comment a non-directive.
- One directive per comment segment. Text after `]` that is not `-- <reason>` is `jccs/invalid-suppression`.
- `ignore-end` repeats the selector list of its `ignore-begin` (same set, order free), as clang-tidy requires for
  `NOLINTEND`; blocks nest; an `ignore-end` without a matching open block and an `ignore-begin` never closed are
  both `jccs/invalid-suppression`, and the unclosed block covers nothing (SUP-03).
- `ignore-end` takes no reason; a reason after it is ignored.

### 4.2 Selectors

| Form                          | Example                                                                    | Resolution                                    |
|-------------------------------|----------------------------------------------------------------------------|-----------------------------------------------|
| Code                          | `C-F4`, `CLINUX-L1`, `PYPEP8-E501`, `CPPCORE-ES47`, `TSGOOGLE-K20`         | Codes of the file's language (plan 22 §4.2)   |
| Alias                         | `E501`, `ES.47`                                                            | Aliases of the file's language (plan 21 §5.4) |
| Qualified rule ID             | `jccs:epitech/functions/number_of_lines`, `python:pep8/layout/line_length` | Plan 22 §4.1                                  |
| Any of the above with a check | `C-L3:spacing`, `jccs:epitech/layout_inside_a_function_scope/spaces:comma` | Plan 03 §5.1                                  |

- Selectors are parsed by the parser of `--only` (`sources/rules/selectors.py`) restricted to these forms, with the
  same case rules: codes and aliases match without regard to case, rule IDs and check IDs are lower-case.
- Refused, as `jccs/invalid-suppression`: `*`, globs (`C-F*`, `jccs:epitech/functions/*`), category names, bare 2.x
  IDs (`functions/number_of_lines`, which get the suggestion of plan 22 §4.1), `jccs/*` codes, a rule of another
  language, an unknown selector (with the nearest codes as a suggestion).
- A selector naming a known rule of the file's language that is not active in this run (another ruleset, `--only`,
  `[rules] disable`) is valid and silent: it is neither used nor unused (section 9.2). The same file is checked by
  several configurations (local, CI with `--ruleset linux`) without noise.

### 4.3 Reason

- After `--`, up to the end of the comment or the line. Leading and trailing whitespace is trimmed; an empty reason
  is no reason.
- Policy `require-reason` (section 10.1) makes a directive without reason `jccs/invalid-suppression`, not honoured.
- The reason is user text: reports print it escaped, never interpreted (SARIF §3.35 asks the same of
  `justification`). History never stores it (DIAG-11: no source text).

### 4.4 Case and spacing

- `jccs` and the verbs match without regard to case (`JCCS: Ignore[...]` is valid): users write the tool name in
  capitals.
- Spaces are allowed after `jccs:` and around selectors; none between the verb and `[` (`ignore [C-F4]` is invalid,
  never a bare form: the clang-tidy trap of section 2.2 becomes an error, not a wider scope).
- A comment whose body starts with `jccs` followed by `:`, or by a space and a word right before `[`
  (`jccs ignore[C-F4]`), and that does not parse is `jccs/invalid-suppression`: typos are reported instead of being
  ignored as prose. A sentence that starts with the word `JCCS` is prose (found by the 3.5.0 release hook on
  `sources/constants.py`).

### 4.5 Examples per language

```c
my_strcpy(dest, src);    // jccs: ignore[C-L3] -- aligned with the table above
/* jccs: ignore-next[C-F4] -- generated parser, kept in one function */
int parse(char const *input)
/* jccs: ignore-begin[C-L3, C-V1] -- table copied from the specification */
/* jccs: ignore-end[C-L3, C-V1] */
```

```make
# jccs: ignore-file[C-G1] -- generated by configure
```

```text
url = "https://example.org/a/very/long/path"  # jccs: ignore[PYPEP8-E501] -- URL
// jccs: ignore-next[CPPCORE-ES47, CPPGOOGLE-C1] -- legacy interface
if (value == null) { /* jccs: ignore[TSGOOGLE-K20] -- matches undefined too, on purpose */ }
```

Makefiles are checked by the Make ruleset, whose header rule keeps the Epitech code `C-G1`.

## 5. Detection

### 5.1 Comment tokens

- A language with the `TOKENS` layer gives its comments as tokens of the common kind `comment` (plan 20 §5.3) or as
  tokens whose contexts hold `comment` (`Vocabulary.contexts`). Directives are read only there (SUP-06): text in a
  string, a character literal, a raw string or code is never a directive.
- C: `//` and `/* */` tokens of `sources/analysis/lexer.py` (`line_comment`, `block_comment`), comments in
  preprocessor lines and macro bodies included. Python and C++ addons: their `comment` tokens (plan 23 §4.2,
  plan 24 §5.5).
- `sources/diagnostics/directives.py:read_directives(unit, language)` returns the directives of a unit: verb, scope
  lines, selectors with their spans, reason, form (`jccs` or a native tool), and parse problems. It is pure and
  deterministic, like a frontend (plan 20 §4.2).

### 5.2 Text fallback

A language without tokens (Make, LANG-13; an addon with `layers = {TEXT}`) uses the line markers of its
`comment_syntax` (`jccs_api.Language.comment_syntax`; vanilla languages declare theirs in `sources/languages/`, Make
`#`):

- an own-line comment: the line, after leading whitespace, starts with a marker;
- a trailing comment: a marker preceded by at least one space or tab, followed by optional whitespace and `jccs`.

A language with neither tokens nor `comment_syntax` has no inline suppression; `jccs addons --test` warns when an
enabled addon language declares neither (SUP-07).

### 5.3 Cost

- Before lexing, the raw text of each file is searched for `jccs` (case-insensitive) and for the literal `marker`
  of each enabled native form (section 6.2). A file without a hit has no directive and is not lexed for this purpose.
- A file with a hit is lexed even when no active rule of its language needs `TOKENS`; units stay lazy (plan 20 §6.2),
  so the cost is paid only by files that hold a candidate directive.
- Target: the pre-scan costs at most 1 % of a cold run on the performance corpus of plan 09.

### 5.4 Lines of a directive

- The line of a directive is the line where its `jccs:` (or native marker) text starts.
- When the first significant token of that line is the end of a multi-line token (a string or a block comment that
  started on an earlier line), an `ignore` on that line covers every line of that token, as Ruff does for a `noqa`
  after closing quotes. The text fallback has no tokens and covers the directive line only (LIMIT).

## 6. Tool-native forms

### 6.1 Decision

Native forms are accepted (SUP-08, user decision). Rationale: Python and C++ projects already carry `# noqa: E501`
and `// NOLINT(...)` for their other tools; when a JCCS alias names the same statement as the tool code (PYTHON-09:
aliases exist only where the set's rule checks the same statement as the tool), the developer's intent is the
same, and asking for a second comment on the same line duplicates it.

Each project chooses which native tools JCCS honours, in `[suppressions] native` (section 10.1): a list of tool
names, `all` (default) or `none`. Tool granularity (not per verb) is the unit users reason about: "we honour `noqa`,
not `pylint`".

### 6.2 Declaration by addons

`jccs_api.Language` gains one optional field, `native_suppressions: tuple[NativeSuppression, ...] = ()` (an
addition to API 1, `API_REVISION` 2: section 12.2). JCCS core declares none for C and Make in 3.5.0.

| Field of `NativeSuppression` | Type               | Meaning                                                                                         |
|------------------------------|--------------------|-------------------------------------------------------------------------------------------------|
| `tool`                       | str                | Tool name used by `[suppressions] native` (`noqa`, `pylint`, `clang-tidy`); snake or kebab case |
| `marker`                     | str                | Literal searched by the pre-scan (`noqa`, `pylint:`, `NOLINT`)                                  |
| `pattern`                    | str                | Regular expression applied to one comment segment; named group `names` holds the selector list  |
| `scope`                      | `NativeScope`      | `LINE`, `NEXT_LINE`, `BEGIN`, `END`, `FILE`                                                     |
| `next_line`                  | `NextLine`         | `PHYSICAL` (the tool's meaning, default) or `CODE` (JCCS meaning); used by `NEXT_LINE` only     |
| `separator`                  | str                | Separator of `names` (default `,`; spaces trimmed)                                              |
| `names`                      | Mapping            | Native name -> JCCS code, or a tuple of codes (one per ruleset that checks the same statement)  |
| `case_sensitive`             | bool               | Whether the marker and names match with case (flake8 `noqa`: no; clang-tidy `NOLINT`: yes)      |
| `position`                   | `NativePosition`   | `ANY` (default), `HEADER` (before the first code token), `TRAILING` (after code on the line)    |

- The loader validates every pattern at addon load (compiles, has the group `names`); an invalid declaration is an
  `AddonLoadError`. A match whose `names` group is empty is a bare form (section 6.4): addons write the group
  optional so that bare comments are recognised.
- Implemented 2026-12-15: the scope enumeration is `NativeScope` (the core already had a `SuppressionScope` for the
  scopes of directives); `NativePosition.TRAILING` lets pylint tell a line-end `disable` from an own-line one; `names`
  accepts a tuple of codes so that one tool name reaches the rule of each ruleset (pylint `line-too-long` ->
  `PYPEP8-E501` and `PYGOOGLE-L1`); forms are tried in declaration order, the first match whose position allows the
  comment wins (a HEADER form after the code falls through); `header_file` makes a BEGIN form never closed before the
  first code token cover the whole file (ESLint `/* eslint-disable rule */` at the top of a file).
- Resolution of one native name, in order: the `names` table of the form; the codes and aliases of the language
  (`E501` is already the alias of `PYPEP8-E501`, so flake8 codes need no table); otherwise the name is foreign.
- A foreign name (a tool code JCCS has no rule for, `F401`, `cppcoreguidelines-owning-memory` without a mapping) is
  skipped silently: it belongs to the other tool. A native directive whose names are all foreign does nothing.
- Native directives never yield `jccs/unused-suppression`: the other tool still needs them, and its own check
  (`RUF100`, `useless-suppression`) owns their hygiene (SUP-12).
- Native forms carry no reason: under `require-reason` they are not honoured and are reported as
  `jccs/ignored-suppression` (section 9).

### 6.3 Mapping table

Forms the official addons declare in `jccs-python` 1.3.0, `jccs-cpp` 1.2.0 and `jccs-typescript` 1.1.0, which
require `jarbin-c-coding-style>=3.5,<4` (plan 23 §4.7, plan 24 §11.3, plan 27 §11.3); their earlier releases work
with JCCS 3.4.0 without inline suppression:

| Addon         | Tool         | Native form                                                  | Scope                               | Names resolved through                                                   |
|---------------|--------------|--------------------------------------------------------------|-------------------------------------|--------------------------------------------------------------------------|
| `jccs-python` | `noqa`       | `# noqa: E501,W291`                                          | `LINE`                              | Aliases (`E501` -> `PYPEP8-E501`, `D100` -> `PYPEP257-D100`)             |
| `jccs-python` | `noqa`       | `# ruff: noqa: E501`, own line                               | `FILE`, position `HEADER`           | Aliases                                                                  |
| `jccs-python` | `pylint`     | `# pylint: disable=line-too-long` at line end                | `LINE`                              | `names` table (symbolic names and `C0301` -> `PYPEP8-E501`)              |
| `jccs-python` | `pylint`     | `# pylint: disable-next=...`                                 | `NEXT_LINE`, `PHYSICAL`             | `names` table                                                            |
| `jccs-python` | `pylint`     | `# pylint: disable=...` own line, before the first statement | `FILE`, position `HEADER`           | `names` table                                                            |
| `jccs-cpp`    | `clang-tidy` | `// NOLINT(google-readability-casting)`                      | `LINE`                              | `names` table (check -> `CPPCORE-`/`CPPGOOGLE-` code); aliases (`ES.47`) |
| `jccs-cpp`    | `clang-tidy` | `// NOLINTNEXTLINE(...)`                                     | `NEXT_LINE`, `PHYSICAL`             | Same                                                                     |
| `jccs-cpp`    | `clang-tidy` | `// NOLINTBEGIN(...)` / `// NOLINTEND(...)`                  | `BEGIN` / `END`, same list required | Same                                                                     |
| `jccs-ts`     | `eslint`     | `// eslint-disable-line <rules>`                             | `LINE`                              | `names` table (ESLint rule -> `TSCORE-`/`TSGOOGLE-` code), then codes    |
| `jccs-ts`     | `eslint`     | `// eslint-disable-next-line <rules>`                        | `NEXT_LINE`, `PHYSICAL`             | Same                                                                     |
| `jccs-ts`     | `eslint`     | `/* eslint-disable <r> */` / `/* eslint-enable <r> */`       | `BEGIN` / `END`, same list required | Same                                                                     |
| `jccs-ts`     | `eslint`     | `/* eslint-disable <rules> */` before the first statement    | `FILE`, position `HEADER`           | Same                                                                     |
| `jccs-ts`     | `tslint`     | `// tslint:disable-next-line:<rule>`                         | `NEXT_LINE`, `PHYSICAL`             | Same                                                                     |

`jccs-ts` is `jccs-typescript`. Its `names` table and the exact list of forms are owned by plan 27 §11.3: an ESLint
rule maps to a rule of the addon only when it checks the same statement (`eqeqeq` -> `TSGOOGLE-K20`, `no-var` ->
`TSGOOGLE-V1`). An `/* eslint-disable <rules> */` with no matching `eslint-enable` after the first statement covers
nothing and is `jccs/ignored-suppression` (ESLint would read it to the end of the file; JCCS keeps file scope at the
top, SUP-02).

- pylint's own-line `disable` lasts to the end of the enclosing block (section 2.1). JCCS honours it only in the
  module header, as a file scope; elsewhere it is not honoured and is reported as `jccs/ignored-suppression` with
  the hint `use # pylint: disable-next= or a jccs: ignore-begin block`. Reproducing block scoping needs the syntax
  tree of every language and is not worth it for one tool (SUP-10).
- clang-tidy globs (`NOLINT(google-*)`) are not expanded: a glob name is foreign (LIMIT).

### 6.4 Native forms not honoured

| Form                                                              | Treatment                                                                 |
|-------------------------------------------------------------------|---------------------------------------------------------------------------|
| Bare `# noqa`, bare `# flake8: noqa`, bare `# ruff: noqa`         | Recognised, never honoured: `jccs/ignored-suppression` (blanket) (SUP-09) |
| Bare `// NOLINT`, `NOLINTNEXTLINE`, `NOLINTBEGIN`                 | Same                                                                      |
| `# pylint: disable=all`, `disable=<category letter>`, `skip-file` | Same                                                                      |
| `# type: ignore`                                                  | Never read: a type checker directive, unrelated to style                  |
| `cppcheck-suppress ...`                                           | Never read: no cppcheck check is a JCCS rule                              |
| `# pylint: enable=`                                               | Never read: only meaningful with block scoping                            |

## 7. Semantics

### 7.1 Pipeline

```text
runner checks -> finish_diagnostics (de-duplicate, sort, fingerprint)
              -> apply_suppressions (directives of each file, policy, active rules) -> hygiene diagnostics
              -> baseline (plan 06 §6.5) -> outcome (fail_on, max_errors, limits) -> display pipeline (plan 08 §4)
```

- `sources/diagnostics/suppression.py:apply_suppressions(diagnostics, directives, policy, plan)` marks each
  suppressed diagnostic and returns the hygiene diagnostics (section 9); it never drops a diagnostic.
- It runs after fingerprints (section 7.6) and before the baseline: a finding both inline-suppressed and baselined
  is `inline`, the narrower and visible reason.
- A finding covered by several directives records the narrowest (line, next line, block, file); every covering
  directive counts as used.

### 7.2 Model

`Diagnostic.suppressed` (plan 06 §2, proposed) becomes `Suppression | None`:

| Field    | Type | Value                                                           |
|----------|------|-----------------------------------------------------------------|
| `kind`   | str  | `inline` (this plan) or `baseline` (plan 06)                    |
| `form`   | str  | `jccs` or the native tool name (`noqa`, `pylint`, `clang-tidy`) |
| `scope`  | str  | `line`, `next_line`, `block`, `file`                            |
| `line`   | int  | Line of the directive                                           |
| `column` | int  | Column of the directive                                         |
| `reason` | str  | The reason, `""` when none                                      |

### 7.3 Counting, outcome, limits, score

- A suppressed diagnostic is not counted (`counts_toward_failure` returns false), is not a review item, does not
  enter `[limits]` (`judge_limits`), `max_errors`, the score of plan 13 or the per-severity counts of the summary.
- The summary always carries the number of suppressed diagnostics (section 8), so a suppression never makes a
  finding vanish from the numbers.
- Hygiene diagnostics count by threshold like any `jccs/*` code (section 9.1).
- Exit codes are unchanged; no new exit code.

### 7.4 `--no-suppressions`

`check --no-suppressions` (and `watch`, `ui`) reads directives but honours none: every finding counts as if no
directive existed, and no hygiene diagnostic is emitted (audits, CI jobs that measure the raw state). Such a run is
not recorded in the history and is never a `--since-last` reference, like a `--ci` run (plan 02 §4.6): its counts
would break the trend. `ESLint --no-inline-config` and `flake8 --disable-noqa` are the models (section 2.1).

### 7.5 Fixes

- A fix never runs on a suppressed finding (plan 07 §4 step 2, FIX table row "Inline suppression").
- Directives are re-read on every fix pass, since passes re-analyse the touched files.
- A safe fix MUST NOT change the set of directives of a file (verb, selectors, reason, form; lines MAY shift): the check
  runs beside the verifier of plan 07 §6, and a fix that changes a directive is rejected with `jccs/fix-rejected`. A
  comment-spacing fixer that would turn `#jccs: ignore[...]` into `# jccs: ignore[...]` does not change the directive
  and is accepted.
- Unsafe fixes (plan 28) follow the same rule for verb, selectors and form, except the fixer of section 9.4, whose job
  is to remove directives; only the reason MAY change, when a rename rewrites a backticked name in comment text (plan 28
  C12 and the addon renames). A multi-file fix (plan 28 C6) checks the directives of every file it touches; one rejected
  file rejects the whole fix, as its journal rollback already does.
- A rename never runs when the finding that triggers it is suppressed. It MAY still rename uses on lines whose own
  findings are suppressed: suppression hides findings, it does not freeze code.

### 7.6 Fingerprints, `--since-last`, history, `watch`

- Fingerprints (plan 06 §6.1) hash the normalised first line of the span. Adding a trailing directive changes that
  line, so the finding would get a new fingerprint. The normalisation therefore removes the text of every comment of
  that line that holds a JCCS directive before hashing (SUP-18). The JCCS grammar is fixed in the core and does not
  depend on the configuration, so plan 06 §6.2 still holds. Native comments are not removed (their recognition
  depends on addon versions; LIMIT).
- `--since-last`: `new` and `fixed` compare unsuppressed findings; a reference fingerprint now suppressed counts in
  a third number, `suppressed`, never in `fixed`. A finding whose directive is removed shows as `new`.
- Snapshots (`projects/<id>.json`, plan 13 §4.4) store suppressed diagnostics with `suppressed: "inline"`, so the
  comparison and `stats` see them; the history store gains one `suppressed INTEGER` column per run. Reasons and
  directive texts are never stored (DIAG-11).
- `watch` computes New, Fixed and Suppressed between iterations with the same rule (plan 14).

### 7.7 Cache

- The parsed directives of a file are stored in the cache (JCCS 3.5.1, IDEAS 1.8), in a `facts` entry keyed by the
  path, the language, its frontend version and hints hash, the content and a digest of the comment markers and native
  forms of the language (`directive_signature`), never the plan. No `DIRECTIVE_GRAMMAR_VERSION`: a grammar change is a
  code change, and the engine fingerprint resets the cache.
- Native forms are parsed whatever `[suppressions] native` says; the policy and the tool selection are applied after
  the cache. Changing the policy never invalidates the cache.

## 8. Reports

| Format | Default                                                                                       | With `--show-suppressed`                                                                          |
|--------|-----------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------|
| text   | Summary line `Suppressed: 3 inline (unused directives: 1)` when non-zero                      | Section `Suppressed findings` after the findings: location, code, message, `[form scope: reason]` |
| JSON   | `summary.suppressed`; `run.suppressions`; suppressed diagnostics left out of `diagnostics[]`  | Suppressed diagnostics in `diagnostics[]` with `suppressed` set                                   |
| SARIF  | Every result has `suppressions`: `[]` when not suppressed; suppressed results always included | Same                                                                                              |
| JUnit  | Suppressed diagnostics left out                                                               | One `<testcase>` each with `<skipped message="suppressed (<form> <scope>): <reason>"/>`           |
| github | Never annotated; job summary gains the suppressed count                                       | Same: annotations are for findings to act on                                                      |
| HTML   | Collapsed section `Suppressed` with form, scope and reason                                    | Same: the report file is the complete artefact                                                    |

JSON (report schema 2):

```json
"run": {"suppressions": {"policy": "allow", "native": ["noqa"], "honoured": true}},
"summary": {"suppressed": {"total": 3, "by_form": {"jccs": 2, "noqa": 1}, "unused": 1, "invalid": 0, "ignored": 0}},
"diagnostics": [{"code": "C-L3", "suppressed": {"kind": "inline", "form": "jccs", "scope": "line",
                 "line": 14, "column": 26, "reason": "aligned with the table above"}}]
```

- `honoured` is false under `--no-suppressions`. `diagnostics[].suppressed` is `null` for every shown finding that
  is not suppressed (the key reserved by plan 08 §5.1 gets its meaning).
- SARIF (SUP-15): a suppressed result has one `suppression` object: `kind` `inSource`, `status` `accepted`,
  `justification` the reason (omitted when empty), `location` the directive. Every result of the run carries the
  array, as SARIF §3.27.23 requires all or none; suppressed results stay in `results[]` because SARIF consumers
  filter them themselves. Under `--no-suppressions` the arrays are present and empty.
- `summary.diagnostics`, `by_rule` and `counted` keep counting shown, unsuppressed findings.

## 9. Hygiene

### 9.1 Codes

| Code                       | When                                                                                                                                                             | Severity                                 | Counted      |
|----------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------|------------------------------------------|--------------|
| `jccs/invalid-suppression` | Malformed JCCS directive, unknown or refused selector, unpaired block, misplaced `ignore-file`, non-suppressible target, missing reason under `require-reason`   | `minor`                                  | By threshold |
| `jccs/unused-suppression`  | A selector of a JCCS directive whose rule is active matched no finding                                                                                           | `[suppressions] unused` (default `info`) | By threshold |
| `jccs/ignored-suppression` | A directive JCCS recognises but does not honour: policy `forbid`, a bare or blanket native form, a native form under `require-reason`, a scoped pylint `disable` | `info`                                   | Never        |

- Each is located on the directive (the selector span for `unused` and for selector problems) and is never
  suppressible.
- `jccs/ignored-suppression` joins `NEVER_COUNTED_CODES`: it informs (a student learns that the grader ignores the
  comment) and never fails a run.
- `jccs/invalid-suppression` stays at `minor` (plan 06 §4): a typo in a directive leaves the finding unsuppressed
  and visible; failing at the default threshold gets the typo fixed. With policy `forbid` directives are not parsed
  for errors: only `ignored` is emitted.
- None of them is emitted under `--no-suppressions`.

### 9.2 Unused detection

- Per selector of a JCCS directive, when the selector's rule is active in the run and no finding of that rule (and
  check, when given) falls in the directive's scope.
- Not for a selector whose rule is inactive (section 4.2), not for native forms (section 6.2), not for files only
  partly analysed (`jccs/syntax-error` on the file and the rule needs `SYNTAX`: the rule may have been skipped).
- Unused detection is exact only on full runs: `--changed-only` and path-limited runs report it only for the files
  analysed.

### 9.3 `explain`, `rule`, `stats`, `doctor`

- `jccs explain jccs/invalid-suppression`, `jccs/unused-suppression`, `jccs/ignored-suppression` read their text
  from the table in code (plan 15); each gives a valid example and the policy key.
- `jccs explain <code>` and `rule --show` print `Suppressible: yes` with the directive for the rule's language
  (`// jccs: ignore[C-L3] -- <reason>`), or `Suppressible: no (fatal)` / `no (rule file)` / `no (project)`.
- `stats` gains a `suppressed` total and, in `--by rule`, a `suppressed` column; `history` gains a `Supp.` column.
- `doctor` is unchanged: it checks the environment and the configuration, not the code; invalid `[suppressions]`
  values are already reported by its configuration check.

### 9.4 Removing unused directives

Decided on 2026-12-15 (SUP-23, open question 1): an unsafe fixer removes what `jccs/unused-suppression` reports,
on the model of Ruff `RUF100 --fix`, in 3.5.0.

- Fixer `remove_unused_suppression` (vanilla, `INTERNAL_FIXER_KINDS`: no rule names it). The engine finds a fixer
  through `Diagnostic.fix_kind`, so the first unused selector of each directive carries `fix = unsafe`,
  `fix_kind = remove_unused_suppression` and the planned edits in `data["edits"]` (no `code -> fixers` table was
  needed).
- Unsafe (`--unsafe-fixes`, plan 07 FIX-08 and plan 28): a selector unused in this run can be meant for another
  configuration of the same rule set (a check turned off locally, a `[limits]` value that differs in CI), and a
  directive is the developer's written intent. `--fix` alone never removes one; `--fix --unsafe-fixes` and
  `--fix -i` do.
- Edits, per directive, all in one fix:

| Case                                                                                   | Edit                                                                                                                |
|----------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------|
| Some selectors unused, others used                                                     | Remove the unused selectors and one adjacent `,` with its spaces; keep the reason                                   |
| Every selector unused, the comment holds only the directive                            | Remove the comment; an own-line comment removes its line, a trailing one its leading spaces                         |
| Every selector unused, a line comment after other text (`# type: ignore  # jccs: ...`) | Remove the directive segment and the marker before it                                                               |
| Every selector unused, block comment with other text                                   | Never: the fix is not offered (LIMIT); the finding stays for a manual edit                                          |
| `ignore-begin` selector unused                                                         | The same selector is removed from the matching `ignore-end` in the same fix; both lines go when no selector is left |

- Never offered for: native forms (they are never reported unused, SUP-12), a directive in a file with
  `jccs/syntax-error` (unused detection is skipped there, section 9.2), a run under `--no-suppressions` or
  `policy = forbid` (no `unused` diagnostic is emitted), `[suppressions] unused = off`.
- Verification: the code proof of the file is unchanged (only comment text and blank lines move); the directive set
  after the fix equals the set before minus the removed selectors; the ruleset-wide regression check of plan 28 (C3)
  runs as for every fix. This fixer is the only one allowed to change directives: the rule of section 7.5 exempts it.
- A removed own-line comment can leave two blank lines in a row; the fix collapses them only where a blank-line rule
  of the active ruleset would report it, so the fix does not introduce a new finding.
- `jccs explain jccs/unused-suppression` names the fixer and the flag; the interactive prompt of `--fix -i` shows the
  diff like any unsafe fix.

## 10. Policy and configuration

### 10.1 `[suppressions]` section

A section of its own rather than keys in `[jccs]` (SUP-19): the three settings belong together, the section is
project-only like `[limits]` (they change the verdict, CFG-14), and the native tool list grows with addons without
crowding `[jccs]`. It replaces the draft keys `allow_inline_suppression`, `require_suppression_reason` and
`report_unused_suppressions` of plan 05 §4.9.

| Key      | Type                              | Default | Effect                                                                                                                |
|----------|-----------------------------------|---------|-----------------------------------------------------------------------------------------------------------------------|
| `policy` | `allow\|require-reason\|forbid`   | `allow` | `allow`: directives honoured; `require-reason`: only with a reason; `forbid`: none honoured, each reported as ignored |
| `native` | list of tool names, `all`, `none` | `all`   | Native tools honoured (section 6); `none` makes native comments plain comments, with no diagnostic                    |
| `unused` | `off\|info\|minor\|major`         | `info`  | Severity of `jccs/unused-suppression`; `off` does not report it                                                       |

- `native` names are validated against the tools declared by the enabled addons: an unknown name is a configuration
  error (exit 3) with suggestions; a tool of an addon that is installed but not enabled is a warning, ignored.
- `policy = forbid` applies to native forms of the tools listed in `native`; tools not listed stay plain comments.
- The section is project-only: the global configuration refuses it (plan 05 §12.2).
- The project file template written by `init` has the section with every key empty and commented (plan 05 §4.7
  practice).

### 10.2 Rule-level switch

- Rule files: `[rule] suppressible` already exists in the rule schema, read by `sources/rules/loader.py` and forced
  to false for `fatal` rules (plan 03 §6, INVARIANT of plan 03 §18). This plan gives it effect; the rule schema does
  not change, so rule schema 4 stays 4 whatever the release. Addon rule files use the same key.
- Configuration: `[rule:<id>] suppressible = false` (project only) MAY tighten a rule; it can never make a
  non-suppressible rule suppressible. New key of the project schema 4 (section 12.1).

### 10.3 Presets

| Preset                        | `policy`         | `native` | `unused` | Reason                                                                       |
|-------------------------------|------------------|----------|----------|------------------------------------------------------------------------------|
| `epitech` (default of `init`) | `forbid`         | `none`   | `off`    | The official grader ignores comments; JCCS shows what it sees (section 10.4) |
| `linux`                       | `require-reason` | `none`   | `info`   | Kernel review expects a justification for every exception                    |
| `gnu`                         | `require-reason` | `none`   | `info`   | Same                                                                         |
| `python:*` (plan 23)          | `allow`          | `all`    | `info`   | `noqa` is common practice; native forms carry no reason                      |
| `cpp:*` (plan 24)             | `allow`          | `all`    | `info`   | `NOLINT` is common practice                                                  |
| `typescript:*` (plan 27)      | `allow`          | `all`    | `info`   | `eslint-disable` is common practice                                          |

The addon presets set these keys from `jccs-python` 1.3.0, `jccs-cpp` 1.2.0 and `jccs-typescript` 1.1.0 (plans 23,
24 and 27); their earlier releases have no `[suppressions]` section.

### 10.4 Epitech

The Epitech graders apply the coding style without any escape hatch: a comment does not remove a penalty
(plan 06 §10, plan 10 grading context). A JCCS run that honours `// jccs: ignore[C-F4]` would pass where the grade
fails. Options:

| Option                        | Effect                                                            | Verdict     |
|-------------------------------|-------------------------------------------------------------------|-------------|
| `forbid`, directives reported | Findings counted; each directive gives `jccs/ignored-suppression` | Recommended |
| `forbid`, directives silent   | Findings counted; a student believes the comment works            | Rejected    |
| `allow`                       | JCCS passes, the grader fails                                     | Rejected    |

The `epitech` C ruleset also forbids comments inside function bodies (`C-F8`), so a directive there is itself a
finding; `forbid` keeps that coherent.

## 11. Commands and flags

| Command                        | Change                                                                                                                |
|--------------------------------|-----------------------------------------------------------------------------------------------------------------------|
| `check`                        | `--show-suppressed`, `--no-suppressions` (mutually exclusive: usage error, exit 2); summary line; JSON and SARIF keys |
| `watch`                        | Same two flags; New, Fixed, Suppressed counts; `watch -f json` events gain `suppressed`                               |
| `ui`                           | Findings view: a `Suppressed` filter toggle and the directive in the detail pane; `--no-suppressions` at start        |
| `explain`                      | Three `jccs/*` codes; `Suppressible:` line for rules (section 9.3)                                                    |
| `rule --show`, `--list --json` | `suppressible` with its source (`rule`, `fatal`, `project`)                                                           |
| `stats`, `history`, `score`    | Suppressed counts (section 9.3); score unchanged (suppressed findings never scored)                                   |
| `init`                         | `[suppressions]` in the template; presets of section 10.3                                                             |
| `addons --test`                | Self-test case per native form declared (pattern compiles, sample comment parses); warning of section 5.2             |
| `test` (`jccs test`)           | Rule examples run with suppressions not honoured, so an example can never hide its own finding                        |
| `doctor`                       | Unchanged                                                                                                             |

No environment variable: `--no-suppressions` and `[suppressions]` cover the CI and audit cases.

## 12. Schemas and API

### 12.1 Schemas

Rule (`devs/docs/schemas.md` §1): a format that changes is bumped once per release compared with the last published
release. The plan ships in 3.5.0, so every format it changes is bumped once compared with the published 3.4.0. The
bumps are recorded in `devs/docs/schemas.md` (a 3.5.0 column and a row per schema) when the plan is implemented,
together with the constants and the `CHANGELOG.md` entry; the values below assume no other 3.5.0 change has already
bumped the same schema, in which case that bump is shared. The 3.4.0 values are those of `devs/docs/schemas.md` §2.

| Schema                      | Change                                                                   | 3.4.0                                 | 3.5.0                                 |
|-----------------------------|--------------------------------------------------------------------------|---------------------------------------|---------------------------------------|
| JSON report                 | `run.suppressions`, `summary.suppressed`, `diagnostics[].suppressed` set | `2`                                   | `3`                                   |
| `.jccs.ini`                 | `[suppressions]`, `[rule:<id>] suppressible`                             | `3`                                   | `4`                                   |
| Presets                     | Same keys                                                                | `2`                                   | `3`                                   |
| Rule files                  | None: `suppressible` exists                                              | `5`                                   | `5`                                   |
| Result cache                | None in 3.5.0; 3.5.1 adds `directives:` entries to `facts` (section 7.7) | `2`                                   | `2`                                   |
| Cache file keys             | None: directives apply after the cache                                   | `2`                                   | `2`                                   |
| History store               | `suppressed` column                                                      | `3`                                   | `4`                                   |
| History snapshots           | `suppressed` per diagnostic                                              | `2`                                   | `3`                                   |
| `stats --json`              | `suppressed` counts                                                      | `2`                                   | `3`                                   |
| `history --json`            | `suppressed` counts                                                      | `2`                                   | `3`                                   |
| `watch -f json`             | `suppressed` counts                                                      | `2`                                   | `3`                                   |
| `explain --json`            | `suppressible` source                                                    | `2`                                   | `3`                                   |
| `rule --list/--show --json` | `suppressible` source                                                    | `2`                                   | `3`                                   |
| Addon API                   | `NativeSuppression` and `Language.native_suppressions`                   | `API_VERSION` `1`, `API_REVISION` `1` | `API_VERSION` `1`, `API_REVISION` `2` |

- `.jccs.ini` 4: a project that uses `[suppressions]` is refused by JCCS 3.4.0 and older (newer schema version,
  validation of plan 05 §7); a 3.4.0 project file is read by 3.5.0 unchanged.
- The fingerprint normalisation change (SUP-18) is not a schema; it is listed in `CHANGELOG.md` under 3.5.0.

### 12.2 API

- `jccs_api`: `NativeSuppression`, `NativeScope`, `NextLine`, `NativePosition` and the field
  `Language.native_suppressions` are additions of `API_REVISION` 2 in 3.5.0 (plan 19 §7, API-S3); the surface
  snapshot, the `Addon API: 1.2` line and the `### API` subsection of `CHANGELOG.md` change with it.
- An addon that declares native forms calls `jccs_api.require(2)` and depends on `jarbin-c-coding-style>=3.5,<4`.
- `jccs_api.testing.CheckResult` gains `suppressed` and `suppressed_codes` (`path:line:rule@form`) for addon tests
  (same revision).

## 13. Documentation

| Page                                                                                                                                              | Change                                                                                                        |
|---------------------------------------------------------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------|
| `docs/guides/suppressing-findings.md`                                                                                                             | New guide: forms, scopes, selectors, reasons, native forms, policy, Epitech, audits                           |
| `docs/guides/selecting-rules.md`                                                                                                                  | Table: configuration versus inline suppression; link to the new guide                                         |
| `docs/reference/configuration-file.md`, `docs/guides/configuration.md`                                                                            | `[suppressions]`, `[rule:<id>] suppressible`                                                                  |
| `docs/reference/rule-file-format.md`                                                                                                              | `suppressible` now has an effect                                                                              |
| `docs/reference/report-formats.md`, `docs/guides/reports.md`                                                                                      | Keys and sections of section 8                                                                                |
| `docs/concepts/findings-and-review-items.md`                                                                                                      | Suppressed state, counting                                                                                    |
| `docs/guides/fixing.md`, `docs/concepts/safe-fixes.md`                                                                                            | Suppressed findings never fixed; directives preserved                                                         |
| `docs/guides/history.md`, `statistics.md`, `watch.md`, `ui.md`, `explaining.md`, `init.md`                                                        | Counts, flags, toggles, presets                                                                               |
| `docs/addons/manifest.md`, `docs/addons/frontend.md`                                                                                              | `native_suppressions`, comment tokens                                                                         |
| `docs/guides/reviewing.md`                                                                                                                        | Line 94 says JCCS has no inline suppression: a review item can now be accepted inline                         |
| `docs/guides/fixing.md`, `docs/reference/rules/` generated pages                                                                                  | The unused-directive fixer (9.4) in the unsafe fixes table                                                    |
| `addons/jccs-python/README.md`                                                                                                                    | Replace the stale Limits line (`# noqa` "comes in 1.1.0, with JCCS 3.1.0") with a section on its native forms |
| `addons/jccs-cpp/README.md`                                                                                                                       | A section on the `NOLINT` forms                                                                               |
| `addons/jccs-typescript/README.md`                                                                                                                | Replace the Limits line (ESLint forms "come in 1.1.0") with a section on its native forms                     |
| `docs/troubleshooting.md`, `docs/faq.md`                                                                                                          | Real messages of the three codes; "my noqa is not honoured"                                                   |
| `docs/README.md`, root `README.md`                                                                                                                | Index entry; feature list                                                                                     |
| `docs/reference/flags.md`, `cli/`, `api/`                                                                                                         | `make docs`                                                                                                   |
| `devs/docs/sources/diagnostics.md`, `engine.md`, `outputs.md`, `configs.md`, `fixers.md`, `cache.md`, `insights.md`, `languages.md`, `explain.md` | Data flow, tables, INVARIANT and LIMIT lines                                                                  |
| `devs/docs/jccs_api.md`, `schemas.md`, `glossary.md`, `tests.md`                                                                                  | API names, schema rows, terms `directive` and `native form`, new tests                                        |

## 14. Tests

| Group         | File                                      | Covers                                                                                                                                                       |
|---------------|-------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `ANALYSIS`    | `JT_ANALYSIS_JCCS_Directives.py`          | Grammar, case, spacing, reasons, selectors, near misses, strings never read, text fallback                                                                   |
| `ENGINE`      | `JT_ENGINE_JCCS_Suppressions.py`          | Scopes, block pairing, multi-line tokens, policy values, unused per selector, inactive rules, outcome, limits, cache, fingerprints with a trailing directive |
| `FIXERS`      | `JT_FIXERS_JCCS_Suppressions.py`          | Suppressed never fixed; directive-changing fix rejected; directives re-read across passes; every case of the 9.4 table, unsafe only, never on native forms   |
| `APPLICATION` | `JT_APPLICATION_JCCS_Suppressions.py`     | `--show-suppressed`, `--no-suppressions`, conflict exit 2, `[suppressions]` errors exit 3, every format, `--since-last`, history not recorded                |
| `API`         | `JT_API_JCCS_Surface` snapshot            | New names and field                                                                                                                                          |
| `ADDONS`      | `JT_ADDONS_JCCS_NativeSuppressions.py`    | Sample addon form: resolution through `names` and aliases, foreign names, bare forms, tool selection                                                         |
| `LANG`        | Make case in the `ENGINE` file            | Text fallback on Makefiles                                                                                                                                   |
| `UI`          | Targeted test of the findings toggle only | Never the whole UI group                                                                                                                                     |
| `Docs`        | Existing group                            | New guide linked, generated pages current                                                                                                                    |

Self-test (`bin/jccs test`): one case per vanilla language with a line, a block and a file directive.

## 15. Delivery

JCCS 3.5.0 (SUP-22). JCCS 3.0.0 to 3.4.0 ship without inline suppression; `jccs-python` 1.2.0, `jccs-cpp` 1.1.0 and
`jccs-typescript` 1.0.0 depend on `jarbin-c-coding-style>=3.0,<4` (or `>=3.4`) and declare no native form; their next
releases (`jccs-python` 1.3.0, `jccs-cpp` 1.2.0, `jccs-typescript` 1.1.0) declare the forms of section 6.3 and depend
on `>=3.5,<4`. They are released together with JCCS 3.5.0 (`/release` with the addons).

| Step | Content                                                                                                           | Gate                          |
|------|-------------------------------------------------------------------------------------------------------------------|-------------------------------|
| 1    | Directive parser, text fallback, pre-scan; `Suppression` model                                                    | `ANALYSIS` group              |
| 2    | `apply_suppressions`, hygiene codes, outcome, `[suppressions]`, `[rule:<id>] suppressible`, presets               | `ENGINE` group                |
| 3    | Reports (all formats), flags, summary, fingerprint normalisation, cache                                           | `APPLICATION` group           |
| 4    | Fixes, unused-directive fixer (9.4), history, snapshots, `--since-last`, `watch`, `stats`, `explain`, `ui` toggle | `FIXERS`, targeted `UI` test  |
| 5    | `jccs_api` native forms (`API_REVISION` 2), sample addon form, `addons --test` cases                              | `API`, `ADDONS` groups        |
| 6    | Documentation, `make docs`, schema bumps in `devs/docs/schemas.md`, `CHANGELOG.md`                                | `make tests`, `bin/jccs test` |
| 7    | `jccs-python` 1.3.0, `jccs-cpp` 1.2.0, `jccs-typescript` 1.1.0 with their native forms                            | `make tests-addons`           |
| 8    | Release JCCS 3.5.0 and the three addons together                                                                  | `/release`                    |

## 16. Plans updated

Updated on 2026-12-11 with this plan, and on 2026-12-15 for the 3.5.0 re-targeting:

| Plan                         | Change                                                                                        |
|------------------------------|-----------------------------------------------------------------------------------------------|
| `03-rule-system.md`          | §13 item 4 and 6, the LIMIT on `suppressible`: point to this plan                             |
| `05-configuration-system.md` | §4.9 draft keys superseded by `[suppressions]` (SUP-19); §9 draft preset table                |
| `06-diagnostic-system.md`    | §7 superseded; DIAG-04, DIAG-05 superseded by SUP decisions; `jccs/ignored-suppression` in §4 |
| `07-automatic-fixing.md`     | Pipeline step 2 and the inline suppression row: SUP-17                                        |
| `08-output-and-reporting.md` | §5.1 `suppressed`, §6 SARIF row: SUP-14, SUP-15                                               |
| `13-insights.md`             | Pointer to the `suppressed` column, snapshot field and `--since-last` count of section 7.6    |
| `23-python-addon.md`         | Section 4.7, PYTHON-14, delivery: `noqa` and `pylint` forms in `jccs-python` 1.3.0 (was 1.1.0)    |
| `24-cpp-addon.md`            | Section 11.3, CPP-25, delivery: `NOLINT` forms in `jccs-cpp` 1.2.0 (was 1.1.0)                |
| `27-typescript-addon.md`     | Section 11.3, TS-15: ESLint forms in `jccs-typescript` 1.1.0 with JCCS 3.5.0 (2026-12-15)      |
| `README.md` (plans index)    | Row of this plan: version 3.5.0 (2026-12-15)                                                  |
| `README.md` (plans index)    | Row of this plan                                                                              |

## 17. Decisions

| ID       | Topic                      | Decision                                                                                                                                                                                                | Status      |
|----------|----------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------|
| `SUP-01` | Coverage                   | Inline suppression for every language, vanilla and addon, through one engine path                                                                                                                       | implemented |
| `SUP-02` | Scopes                     | Line, next code line, block, file; never project-wide                                                                                                                                                   | implemented |
| `SUP-03` | Blocks                     | `ignore-end` repeats the selectors; unpaired blocks are invalid and cover nothing                                                                                                                       | implemented |
| `SUP-04` | No blanket                 | Selectors are mandatory; no `*`, no globs, no categories                                                                                                                                                | implemented |
| `SUP-05` | Grammar                    | `jccs: <verb>[<selectors>] -- <reason>`; case-insensitive keyword and verbs; malformed is invalid, never wider                                                                                          | implemented |
| `SUP-06` | Detection                  | Comment tokens only, directive at the start of the comment body; text fallback with `comment_syntax`                                                                                                    | implemented |
| `SUP-07` | Languages without comments | No inline suppression; `addons --test` warns                                                                                                                                                            | partial     |
| `SUP-08` | Native forms               | Accepted; declared by addons with `NativeSuppression`; names resolved through the form's `names` table then the language's codes and aliases; chosen per tool in `[suppressions] native`, default `all` | implemented |
| `SUP-09` | Bare native forms          | Recognised, never honoured, reported as `jccs/ignored-suppression`                                                                                                                                      | implemented |
| `SUP-10` | pylint scoping             | Own-line `disable` honoured only in the module header (file scope)                                                                                                                                      | implemented |
| `SUP-11` | Targets                    | Automatic, heuristic and manual findings (manual: "reviewed and accepted"); never `fatal`, `suppressible = false`, project-scope or `jccs/*`                                                            | implemented |
| `SUP-12` | Unused                     | `jccs/unused-suppression` per selector of JCCS directives with an active rule; never for native forms                                                                                                   | implemented |
| `SUP-13` | Counting                   | Suppressed findings never count (outcome, limits, score, review); summary always shows the count                                                                                                        | implemented |
| `SUP-14` | Visibility                 | `--show-suppressed`; JSON omits them by default; HTML always shows them collapsed                                                                                                                       | implemented |
| `SUP-15` | SARIF                      | `suppressions` on every result; `inSource`, `accepted`, reason as `justification`                                                                                                                       | implemented |
| `SUP-16` | Audit                      | `--no-suppressions` honours none, emits no hygiene, is not recorded                                                                                                                                     | implemented |
| `SUP-17` | Fixes                      | Never on suppressed findings; a safe fix that changes a directive is rejected                                                                                                                           | implemented |
| `SUP-18` | Fingerprints               | Comments holding a JCCS directive are removed from the line text before hashing                                                                                                                         | implemented |
| `SUP-19` | Configuration              | `[suppressions]` section (`policy`, `native`, `unused`), project-only; `[rule:<id>] suppressible = false` tightens                                                                                      | implemented |
| `SUP-20` | Default policy             | `allow` when unset                                                                                                                                                                                      | implemented |
| `SUP-21` | Epitech preset             | `forbid`, `native = none`, directives reported as ignored                                                                                                                                               | implemented |
| `SUP-22` | Release                    | JCCS 3.5.0 (re-targeted from 3.1.0), formats bumped once against 3.4.0 (section 12.1); addons released together                                                                                         | implemented |
| `SUP-23` | Unused-directive fixer     | Unsafe fixer `jccs:remove_unused_suppression` on `jccs/unused-suppression`, shipped in 3.5.0 (section 9.4)                                                                                              | implemented |

## 18. Invariants and limits

INVARIANT: text in a string, character literal or code token is never read as a directive
           (`JT_ANALYSIS_JCCS_Directives`).
INVARIANT: a malformed directive never suppresses more than a valid one would (`JT_ANALYSIS_JCCS_Directives`).
INVARIANT: `jccs/*` diagnostics and findings of `fatal` or non-suppressible rules are never suppressed
           (`JT_ENGINE_JCCS_Suppressions`).
INVARIANT: a suppressed diagnostic is never counted, never fixed, and always present in `summary.suppressed`
           (`JT_ENGINE_JCCS_Suppressions`, `JT_FIXERS_JCCS_Suppressions`).
INVARIANT: the policy and `[suppressions] native` never change a cache key (`JT_ENGINE_JCCS_Suppressions`).
INVARIANT: a fingerprint does not change when a JCCS directive comment is added to the line
           (`JT_ENGINE_JCCS_Suppressions`).
INVARIANT: every SARIF result of a run has a `suppressions` array (`JT_APPLICATION_JCCS_Suppressions`).
LIMIT:     the text fallback (Make, TEXT-only addons) can read a directive inside a quoted value after a space.
LIMIT:     adding a native comment (`# noqa`) changes the fingerprint of the line; `--since-last` shows it as fixed.
LIMIT:     clang-tidy globs and pylint block-scoped `disable` are not honoured.
LIMIT:     unused detection on partial runs covers only the analysed files.
LIMIT:     no path-scoped policy: a project cannot allow directives in `tests/` only.
LIMIT:     the unused-directive fixer is not offered for a block comment that holds other text than the directive.
LIMIT:     GitHub code scanning's treatment of SARIF `suppressions` is not verified; results stay in the file.
TODO:      `[override:<glob>]` support for `[suppressions] policy` if users ask for it.
LIMIT:     a name list wrapped over several line comments is read on its first line only (a wrapped list in one
           block comment is read whole since the lift of 2026-12-15, IDEAS 1.10, with the separator as a regex).
LIMIT:     the hygiene diagnostics are left out of the regression check of the fix engine (plan 28, C3): the directives
           are verified by `_directives_kept` instead, so a fix that leaves a directive unused is accepted.
LIMIT:     without the cache, a file that may hold a directive is analysed twice, once by the checks and once for
           its comments (section 7.7 covers cached runs, 3.5.1).
TODO:      `jccs addons --test` does not warn when an enabled addon language has neither tokens nor `comment_syntax`
           (section 5.2, SUP-07); a native pattern that does not compile is already refused when the manifest loads,
           and the examples of each form (`NativeExample`, IDEAS 1.9) are its test cases.

## 19. Open questions

Decided on 2026-12-11: `epitech` preset `forbid` with every directive reported (SUP-21), default policy `allow`
(SUP-20), manual review items suppressible inline (SUP-11). Re-targeted on 2026-12-15: delivery in 3.5.0 with the
three addons (SUP-22).

None. Closed on 2026-12-15: the unsafe fixer that removes unused JCCS directives ships in 3.5.0 (SUP-23,
section 9.4).
