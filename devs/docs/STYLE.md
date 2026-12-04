# Developer documentation style

Code:    -
Plans:   -
Checked: 2026-12-04

How pages under `devs/docs/` are written. User documentation (`docs/`) has its own guide: `docs/STYLE.md`.

## 1. Purpose

`devs/docs/` describes JCCS as it IS: how the code is organised, how data flows, which invariants hold, and the
exact steps to change it. Readers are contributors and maintainers who will read the code next.

The three kinds of developer text, and where each one lives:

| Text           | Location        | Describes                         | Changes when       |
|----------------|-----------------|-----------------------------------|--------------------|
| Plans          | `devs/plans/`   | Intent, options, decisions taken  | A decision is made |
| Developer docs | `devs/docs/`    | Current code and how to change it | The code changes   |
| Docstrings     | `sources/**.py` | One symbol: parameters, returns   | The symbol changes |

Rules:

- Developer docs MUST describe implemented behaviour only. Intent goes in a plan.
- Developer docs MUST NOT repeat a docstring. Point to the symbol instead.
- When code and docs disagree, the code is right and the doc is a bug: fix the doc in the same change.

## 2. File tree

```text
devs/docs/
  README.md                  index: one line per page
  STYLE.md                   this page
  architecture.md            layers, dependency rules, data flow of a run
  conventions.md             code conventions (types, docstrings, constants, enums, errors)
  glossary.md                one line per internal term
  bin.md                     one page per top-level folder of the repository outside sources/
  scripts.md
  tests.md
  repository.md              files at the root of the repository (metadata, Makefile, integrations)
  sources/                   mirror of sources/: one page per package, same names
    README.md                top-level modules (__main__, application, services, constants, enums) and package map
    analysis.md
    cache.md
    cli.md
    configs.md
    diagnostics.md
    engine.md
    errors.md
    fixers.md
    integrations.md
    outputs.md
    rules.md
    selftest.md
    subcommands.md
    utils.md
  howto/                     one page per recurring change
    add-flag.md
    add-rule.md
    add-primitive.md
    add-fixer.md
    add-output-format.md
    add-subcommand.md
  decisions/                 architecture decision records
    0001-<slug>.md
```

Rules:

- One level of folders. Lowercase kebab-case names, except where a page mirrors a code name.
- `README.md` lists every page with one line. A page not in the index does not exist.
- `sources/<name>.md` matches `sources/<name>/` one to one; its sub-packages are sections of that page. A new
  package gets a page in the same change; a removed package loses its page.
- Top-level modules of `sources/` (files, not packages) are documented in `sources/README.md`.
- `decisions/` numbers are never reused, even when a decision is superseded.

The file tree is not definitive is might change.

## 3. Page header

Every page starts with the title and a header block of fixed keys, aligned, one per line:

```markdown
# Fix engine

Code:    sources/fixers/
Plans:   devs/plans/07-automatic-fixing.md
Checked: 2026-12-03

One sentence: what this page covers.
```

| Key       | Value                                                                      |
|-----------|----------------------------------------------------------------------------|
| `Code:`   | Paths the page documents (comma-separated), or `-`                         |
| `Plans:`  | Plans that hold the decisions behind it, or `-`                            |
| `Checked:`| Date the page was last verified against the code (YYYY-MM-DD)              |

`Checked:` is updated each time the page is re-read against the code, even when nothing changes.

## 4. Language

- English. Present tense. Short declarative sentences.
- Requirement words in capitals, with their RFC 2119 meaning: MUST, MUST NOT, SHOULD, SHOULD NOT, MAY.
- No tone words: no "simply", "just", "easily", "note that", "basically".
- No opinions without a reason. "X is slow" becomes "X re-parses the file on every pass (fixers/engine.py)".
- No future tense. Planned work is a `TODO:` line (section 7) or a plan.

## 5. Formatting

Raw Markdown, readable as plain text in a terminal.

- Lines wrapped at 120 characters. Tables, paths and code blocks never wrap.
- Sections are numbered (`## 1.`, `### 1.1`) so they can be cited: "see engine.md §2.3". `####` is not used.
- Headings: sentence case, no code style, no punctuation.
- Emphasis: none. No bold, no italic. Requirement words (MUST...) carry the weight.
- Lists: `-` for unordered, `1.` `2.` for ordered steps. No nested lists deeper than one level.
- No callouts, no badges, no emoji, no HTML, no colour, no images.
- Diagrams are ASCII in `text` blocks (section 8).
- One blank line between blocks. No trailing spaces. One final line break.

## 6. Code and references

- Paths, symbols, flags, commands, values and file names are in code style.
- Point to code as `path:symbol`, never by line number (lines move):

  ```text
  sources/engine/runner.py:run_plan
  sources/fixers/conflicts.py:resolve_conflicts
  sources/rules/primitives/spacing.py:Spacing._syntax_classes
  ```

- Code blocks name their language only: `python`, `bash`, `ini`, `c`, `json`, `text`, `markdown`.
- Python snippets are real code from the repository or minimal and runnable. No pseudo-code in `python` blocks;
  pseudo-code goes in `text` blocks.
- Shell commands have no `$` prompt and run from the repository root unless the text says otherwise.

## 7. Facts, limits and gaps

Developer docs list what holds and what does not, with fixed line prefixes so they can be searched:

```text
INVARIANT: safe fixes never change the non-whitespace token stream (fixers/verify.py:whitespace_only).
LIMIT:     --changed-only reports on changed files but loads the whole project.
TODO:      SARIF fixes[] once fixes carry edit ranges (plan 08 §5).
```

| Prefix       | Meaning                                              |
|--------------|------------------------------------------------------|
| `INVARIANT:` | Always true; code or tests enforce it (name which)   |
| `LIMIT:`     | Known behaviour that surprises, by design or for now |
| `TODO:`      | Missing work, with the plan or issue that tracks it  |
| `HACK:`      | A workaround and the reason it exists                |

Each prefixed line is one sentence plus its reference. Put them in a section named `Invariants and limits`.

## 8. Diagrams

ASCII only, in `text` blocks, at most 100 characters wide. Boxes with `+--+`, arrows with `->` and `|`/`v`.

```text
argv -> cli.parser -> subcommands.check.handler -> engine.api.check_project
                                                     |
                                                     v
          outputs.registry <- engine.runner.run_plan <- analysis.project.build_project_context
```

Label every arrow end with a module or symbol name that exists.

## 9. Tables

- For registries, mappings and option lists: key in the first column, in code style.
- Header row, aligned pipes, short cells without full stops.
- A table longer than 30 rows is generated from the code, or replaced by a pointer to the code.

## 10. Templates

### 10.1 Package page

```markdown
# <Package>

Code:    sources/<package>/
Plans:   devs/plans/<NN>-<name>.md
Checked: YYYY-MM-DD

<One sentence: responsibility of the package.>

## 1. Responsibility

<What it does. What it MUST NOT do (dependency rules).>

## 2. Files

| File        | Holds                       |
|-------------|-----------------------------|
| `<file>.py` | <main symbols, one phrase>  |

## 3. Data flow

<ASCII diagram, inputs and outputs.>

## 4. Extension points

<Registries and how to add to them; link to howto/.>

## 5. Invariants and limits

INVARIANT: ...
LIMIT:     ...
```

### 10.2 How-to page

```markdown
# Add a <thing>

Code:    <paths>
Plans:   <plans>
Checked: YYYY-MM-DD

<One sentence: when this recipe applies.>

## 1. Steps

1. <Action>, in `<path>:<symbol>`.
2. <Action>.

## 2. Files touched

| File       | Change           |
|------------|------------------|
| `<path>`   | <what to add>    |

## 3. Tests

<Which JarTest group to extend, and the command to run it.>

## 4. Done when

- `make tests` passes.
- <Other observable result.>
```

### 10.3 Decision record

```markdown
# 0001: <Decision in a few words>

Date:       YYYY-MM-DD
Status:     accepted | superseded by 00NN | rejected
Plans:      devs/plans/<NN>-<name>.md (<decision ID>)

## 1. Context

<The problem, the constraints, in a few sentences.>

## 2. Decision

<What was chosen.>

## 3. Alternatives

- <Option>: <why not>.

## 4. Consequences

- <What becomes easier, harder, or impossible.>
```

### 10.4 Plan

Plans under `devs/plans/` follow every rule of this guide (language, formatting, references, prefixed lines,
diagrams, tables), with two differences:

- A plan describes intended behaviour. It is written in the present tense with requirement words ("`watch` MUST
  re-run the check"); what exists today is stated in its `Status:` key and its decisions register.
- The header block has three more keys: `Status:`, `Version:` and `Prefix:`.

```markdown
# NN: <Plan title in sentence case>

Code:    <paths that implement the plan, or ->
Plans:   <plans this one depends on or feeds, as file names, or ->
Checked: YYYY-MM-DD
Status:  draft | accepted | partial | implemented | deferred | rejected
Version: <release that ships it (2.2.0), or ->
Prefix:  <decision prefix (CLI-), or ->

<One sentence: what the plan decides.>

## 1. Purpose and scope

<What is in scope, what is out of scope.>

## 2. <Design sections, numbered>

## N. Decisions

| ID       | Topic   | Decision                   | Status      |
|----------|---------|----------------------------|-------------|
| `XXX-01` | <topic> | <what was chosen, one row> | implemented |

## N+1. Invariants and limits

INVARIANT: ...
LIMIT:     ...
TODO:      ...

## N+2. Open questions

1. <Question still to answer.>
```

| Key        | Value                                                                                      |
|------------|--------------------------------------------------------------------------------------------|
| `Status:`  | State of the whole plan; each decision carries its own state in the register               |
| `Version:` | First release that ships the plan, or the release it targets                               |
| `Prefix:`  | Prefix of the decision IDs of the plan; IDs are never reused                               |

Decision states: `proposed` (not decided), `accepted` (decided, not built), `implemented`, `partial`, `deferred`
(decided not to build for now), `rejected`, `superseded` (name the replacing ID).

`devs/plans/README.md` lists every plan with one line, like `devs/docs/README.md`.

## 11. Review checklist

- Header block present, `Checked:` updated.
- Every path and symbol named on the page exists.
- No intent, no future tense; gaps are `TODO:` lines.
- No emphasis, callouts, emoji, images or colour.
- Lines fit in 120 characters; tables aligned; sections numbered.
- Page listed in `devs/docs/README.md`.
