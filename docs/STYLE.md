# Documentation style

[Documentation](README.md) › Style guide

The rules every page under `docs/` follows: where a page lives, how it is built, and how it looks. Development
plans and trackers live in `../devs` and are not covered here.

> [!NOTE]
> This page follows its own rules. When in doubt, copy its layout.

## Contents

- [Principles](#principles)
- [File tree](#file-tree)
- [Page types](#page-types)
- [Page anatomy](#page-anatomy)
- [Language and tone](#language-and-tone)
- [Names and terms](#names-and-terms)
- [Text formatting](#text-formatting)
- [Code blocks](#code-blocks)
- [Colour and callouts](#colour-and-callouts)
- [Tables](#tables)
- [Diagrams and images](#diagrams-and-images)
- [Links and navigation](#links-and-navigation)
- [Emoji](#emoji)
- [Reference content](#reference-content)
- [Templates](#templates)
- [Checklist](#checklist)

## Principles

1. **One page, one purpose.** A page teaches, explains how to do one task, or describes one thing exactly. Never
   all three.
2. **The reader acts.** Every page ends with the reader able to do something they could not do before.
3. **True and tested.** Every command, flag and output shown exists in the current version and was run.
4. **Calm and professional.** Plain words, consistent formatting, colour and emphasis only where they carry meaning.

## File tree

```text
docs/
├── README.md                     Entry point: what JCCS is, and a map of every page
├── STYLE.md                      This guide
├── getting-started/              Tutorials: first contact, in order
│   ├── README.md                 Reading order
│   ├── installation.md
│   ├── first-check.md
│   └── first-fix.md
├── guides/                       How-to guides: one task per page
│   ├── init.md
│   ├── configuration.md
│   ├── limits.md
│   ├── selecting-rules.md
│   ├── custom-rules.md
│   ├── reports.md
│   ├── fixing.md
│   ├── formatting.md
│   ├── caching.md
│   ├── reviewing.md
│   ├── adopting.md
│   ├── updating.md
│   ├── migrating-to-3.md
│   ├── shell-completion.md
│   ├── history.md
│   ├── cleaning.md
│   ├── explaining.md
│   ├── statistics.md
│   ├── score.md
│   ├── doctor.md
│   ├── watch.md
│   ├── ui.md
│   └── addons.md
├── integrations/                 How-to guides for external tools
│   ├── ci-github.md
│   ├── ci-gitlab.md
│   ├── ci-other.md
│   ├── ci-trust.md
│   ├── git-hooks.md
│   ├── shell-prompt.md
│   └── editors/                  One page per editor
│       ├── README.md             What every setup relies on, editor list, common problems
│       ├── vscode.md
│       ├── vim.md                Vim and Neovim
│       ├── emacs.md
│       └── clion.md              External Tool and File Watcher
├── addons/                       Author guide: write, test and release an addon
│   ├── README.md                 Reading order, what an addon is, the sample addon
│   ├── writing-an-addon.md       How-to: from the sample addon to a release
│   ├── manifest.md               Reference: every field of the manifest
│   ├── frontend.md               The frontend of a language and its verifier
│   ├── primitives-and-fixers.md
│   └── testing.md                The test kit, self-test cases, jccs addons --test
├── reference/                    Exact descriptions, looked up rather than read
│   ├── flags.md                  Generated: every flag of every command, one table per command
│   ├── cli/                      Generated: one page per command
│   │   ├── global.md
│   │   ├── check.md
│   │   ├── format.md
│   │   ├── watch.md
│   │   ├── rule.md
│   │   ├── info.md
│   │   ├── update.md
│   │   ├── test.md
│   │   ├── history.md
│   │   ├── prompt.md
│   │   ├── explain.md
│   │   ├── stats.md
│   │   ├── score.md
│   │   ├── doctor.md
│   │   ├── init.md
│   │   ├── ui.md
│   │   └── addons.md
│   ├── rules/                    Generated: the rulesets, then per ruleset its rules by category
│   │   ├── README.md             Every ruleset of every language
│   │   └── <set>/                One folder per ruleset (epitech, linux, gnu, make)
│   │       ├── README.md         The ruleset and its rule table
│   │       └── <category>.md
│   ├── api/                      Generated: the jccs_api package of addons
│   │   ├── README.md             The modules and the stability promise
│   │   └── <module>.md           One page per module, one section per public name
│   ├── configuration-file.md
│   ├── rule-file-format.md
│   ├── preset-format.md
│   ├── report-formats.md
│   ├── exit-codes.md
│   └── environment-variables.md
├── concepts/                     Explanations: why things work the way they do
│   ├── how-jccs-works.md
│   ├── findings-and-review-items.md
│   └── safe-fixes.md
├── troubleshooting.md            Symptom → cause → fix
├── faq.md                        Short answers: official checker, compatibility, licence
└── assets/                       Images and diagrams used by the pages (SVG preferred)
```

Rules for the tree:

- A page goes in the folder of its [page type](#page-types). When a page seems to fit two folders, it is two pages.
- File and folder names are lowercase **kebab-case**, in English, naming the topic: `git-hooks.md`, not
  `GitHooks.md` or `hooks2.md`.
- A folder with more than one page and a reading order has a `README.md` listing its pages in that order.
- Maximum depth: `docs/<type>/<group>/<page>.md`. No deeper, except the generated rule pages,
  `docs/reference/rules/<set>/<category>.md`.
- Every page is linked from `docs/README.md` (directly or through a folder `README.md`). No orphan page.
- Moving or renaming a page updates every link to it in the same change.

The file tree is not definitive is might change.

## Page types

Each page has exactly one type. The type decides its folder, its template and its tone.

| Type        | Folder                                  | Answers                     | Tone                              |
|-------------|-----------------------------------------|-----------------------------|-----------------------------------|
| Tutorial    | `getting-started/`                      | "Show me, step by step."    | Guided, one path, no options      |
| How-to      | `guides/`, `integrations/`              | "How do I do X?"            | Direct steps, assumes basics      |
| Reference   | `reference/`                            | "What exactly is X?"        | Complete, dry, tables over prose  |
| Concept     | `concepts/`                             | "Why does X work this way?" | Explanatory, no step lists        |
| Help        | `troubleshooting.md`, `faq.md`          | "Why does X fail?"          | Symptom first, then the fix       |
| Author      | `addons/`                               | "How do I extend JCCS?"     | How-to or reference, for authors  |

## Page anatomy

Every page, in this order:

| Part              | Required             | Content                                                                    |
|-------------------|----------------------|----------------------------------------------------------------------------|
| Title             | yes                  | One `#` heading, sentence case, naming the subject                         |
| Breadcrumb        | yes                  | `[Documentation](../README.md) › <Section> › <Page>` on the next line      |
| Summary           | yes                  | One or two sentences: what the page covers and who it is for               |
| Status callout    | when relevant        | `> [!WARNING]` when something is not usable yet, with the workaround       |
| Contents          | more than 5 sections | Bullet list of links to the `##` sections                                  |
| Body              | yes                  | `##` sections, most common case first                                      |
| See also          | yes                  | Last section: 2 to 5 links to the next logical pages, one line each        |

Headings:

- Sentence case, no trailing punctuation, no numbering, no code style unless the heading is a command or flag
  (reference pages: `` ## `--fix` ``).
- `##` for sections, `###` for subsections, `####` never. Never skip a level.
- Headings are short (at most 6 words) and unique within the page, so their anchors are stable.

## Language and tone

- **English** only, in the present tense: "`--fix` rewrites the files", not "will rewrite".
- Address the reader as "you"; steps use the imperative: "Add the hook", "Run `jccs info --check-env`".
- Short sentences (aim for under 25 words). One idea per sentence.
- No filler or marketing words: *powerful*, *seamless*, *simply*, *just*, *easy*, *obviously*, *of course*.
- No exclamation marks.
- No claim of equivalence with the official Epitech checker: **JCCS** is an unofficial tool and its results are
  advisory.
- No AI attribution anywhere.

## Names and terms

**Names are bold** in prose: the project, programs, services and standards the reader deals with. The command
itself is code, never bold.

| Write                        | Not                                    | Notes                                          |
|------------------------------|----------------------------------------|------------------------------------------------|
| **JCCS**                     | Jccs, jccs, JCCS (plain)               | The project, every time it appears in prose    |
| `jccs`                       | **jccs**, jccs                         | The command, always in code style              |
| **GitHub Actions**           | GitHub Actions (plain)                 | Other names: bold on first use in each section |
| **Epitech C Coding Style**   | the norm, the coding style             | The official document                          |
| `jccs check --fix`           | `check --fix`, "the fix command"       | Full command on first use in a page            |
| finding                      | error, violation, issue                | A diagnostic that is not a review item         |
| review item                  | warning, manual finding                | Heuristic or manual output, never counted      |
| rule `C-L3`                  | C-L3 rule, rule L3                     | Rule codes in code style                       |
| `.JCCS/jccs.ini`             | the config, jccs.ini                   | Full path on first use in a page               |
| exit code `84`               | return value 84, status 84             |                                                |

Severities are written `info`, `minor`, `major`, `fatal`, in code style and in that order.

## Text formatting

| Element                         | Use                                                                    |
|---------------------------------|------------------------------------------------------------------------|
| **Bold**                        | Names (see above), the key term at the start of a list item, UI labels |
| `Code`                          | Commands, flags, paths, file names, variables, values, rule codes      |
| *Italic*                        | Only for a word quoted as a word: the word *finding* means...          |
| <kbd>Ctrl</kbd>+<kbd>C</kbd>    | Keys and key combinations                                              |
| `<placeholder>`                 | A value the reader replaces, explained right after its first use       |

- Lines are wrapped at **120 characters**. Tables, links, URLs, headings and code blocks never wrap.
- One blank line between blocks. No trailing spaces. Files end with exactly one line break.
- Paragraphs: at most 4 lines. Three or more parallel items become a list.
- Bullets use `-`. Ordered steps use explicit numbers (`1.`, `2.`, `3.`). Continuation lines are indented to align
  with the item text.
- Definition-style bullets start with a bold term followed by a colon: `- **Pin:** locks the version.`
- Never use horizontal rules (`---`) inside a page; sections are separated by headings.

## Code blocks

Fenced with three backticks and **only a language name**: no title, no id, no attributes, no line numbers.

````markdown
```bash
jccs check --ci --report json:jccs.json
```
````

| Language   | For                                           |
|------------|-----------------------------------------------|
| `bash`     | Commands to type in a Linux shell             |
| `text`     | Program output, file trees, anything not code |
| `diff`     | Before / after, fixes (renders red and green) |
| `c`        | C sources and headers                         |
| `ini`      | `jccs.ini` and rule files                     |
| `yaml`     | CI files, pre-commit configuration            |
| `json`     | Reports and `--json` output                   |
| `python`   | Python code of addons (manifests, frontends)  |
| `toml`     | `pyproject.toml` of addons                    |
| `markdown` | Examples of documentation syntax              |

Rules:

- Commands are copy-ready: no `$` prompt, no output in the same block, one command per line.
- Long commands are split with ` \` at the end of the line and continued with 4 spaces of indentation.
- Output goes in its own `text` block right after, introduced by a sentence ("The output looks like this:").
- Shorten long output with a single `...` line, never with invented content.
- Every example uses real flags and the real output format, and was run before publishing.
- Sample C code follows the **Epitech C Coding Style**, unless it shows a finding on purpose; then the text names the
  rule it breaks.
- Show changes with `diff`:

  ```diff
  -    sum = term1+2*term2;
  +    sum = term1 + 2 * term2;
  ```

## Colour and callouts

Markdown has no text colour. Colour comes from three sources only, each with a meaning:

1. **Callouts** (GitHub alerts) for information the reader must not miss.
2. **`diff` blocks** for removed (red) and added (green) lines.
3. **Diagrams** ([Mermaid](#diagrams-and-images)) for flows, with the palette below.

No HTML colour, no LaTeX colour tricks, no coloured badges inside pages (badges belong to `README.md` only).

| Callout          | Colour | Use for                                                        |
|------------------|--------|----------------------------------------------------------------|
| `> [!NOTE]`      | blue   | A fact the reader is likely to miss                            |
| `> [!TIP]`       | green  | A better or faster way to do the same thing                    |
| `> [!IMPORTANT]` | purple | Something required for the steps to work                       |
| `> [!WARNING]`   | yellow | Not usable yet, or a risk: lost work, weaker gate, wrong result |
| `> [!CAUTION]`   | red    | An action that cannot be undone                                |

```markdown
> [!WARNING]
> `--no-backup` writes no fix journal: `jccs check --rollback` cannot undo the run.
```

- At most one callout per section, never two in a row, never inside a list or a table.
- One to three lines. A callout that needs more is a section.

## Tables

- Use a table when two or more items share the same attributes (flags, inputs, exit codes, comparisons).
- Always a header row. Text columns left-aligned, number columns right-aligned (`---:`).
- First column: the thing being described (flag, file, code), in code style when it is code.
- Cells are short phrases, without full stops. Explanations go below the table.
- Pipes are aligned in the source when the table fits in 120 characters.
- Boolean cells use **Yes** and **No**, or `✓` and `✗` in compatibility matrices (see [Emoji](#emoji)).

## Diagrams and images

- Diagrams are **Mermaid** blocks (rendered by GitHub), for flows and decisions only:

  ```mermaid
  flowchart LR
      A[Discover files] --> B[Analyse] --> C[Run rules] --> D[Report]
      classDef step fill:#1f6feb,color:#ffffff,stroke:#1f6feb
      class A,B,C,D step
  ```

- Palette (the colours of the terminal output): blue `#1f6feb` for steps, green `#1a7f37` for success, yellow
  `#9a6700` for review, red `#cf222e` for failure. No other colours.
- Images live in `docs/assets/`, as SVG when possible, named after the page that uses them
  (`fixing-flow.svg`). Every image has alt text that says what it shows.
- No screenshots of text: show text as a code block so it can be copied and searched.

## Links and navigation

- **Breadcrumb** under the title of every page: `[Documentation](../README.md) › Integrations › GitHub Actions`.
- **See also** as the last section of every page, with 2 to 5 links and one line explaining each.
- Links between pages are relative and point to the file: `[CI trust model](ci-trust.md)`.
- Links to repository files are relative to the page: `[action.yml](../../action.yml)`.
- Link text names the target: never "here", "this page", "click".
- A term is linked once per section, on its first use.
- External links go to stable, official pages only (GitHub, PyPI, pre-commit, the integrated tools).
- Section links use the generated anchor: `[Code blocks](#code-blocks)`.

## Emoji

Emoji make documentation look unserious. They are **not used**, with two exceptions where they carry information
better than text:

| Symbol | Allowed in                                 | Meaning                    |
|--------|--------------------------------------------|----------------------------|
| `✓`    | Compatibility and feature matrices         | Supported / yes            |
| `✗`    | Compatibility and feature matrices         | Not supported / no         |

Never in headings, titles, prose, list bullets, callouts or commit messages.

## Reference content

- One page per command in `reference/cli/`, with one `##` section per flag, in the order of `jccs <command> --help`.
- Each flag section starts with a table:

  | Syntax                    | Default | Since |
  |---------------------------|---------|-------|
  | `--max-annotations <n>`   | all     | 2.0.0 |

  then one paragraph on the effect, then an example.
- Exit codes always use this table:

  | Exit code | Meaning                                       |
  |----------:|-----------------------------------------------|
  | `0`       | No failing finding                            |
  | `84`      | Findings at or above the threshold            |
  | `1`       | A check crashed                               |
  | `2`       | Bad command line                              |
  | `3`       | Invalid configuration                         |
  | `4`       | Environment problem (git, network, files)     |
  | `10`      | `jccs update --check`: an update is available |

- Values that change with the code (rule counts, versions, defaults) are not written in prose; point to the command
  that prints them (`jccs info`, `jccs rule --list`).
- A behaviour added after the first release carries its version: "Since 2.1.0".

### Generated pages

`reference/flags.md`, `reference/cli/`, `reference/rules/` and `reference/api/` are generated from the code by
[generate_docs.py](../scripts/generate_docs.py). They follow this guide like any other page.

- Never edit them by hand: change the code (flag specifications, rule files) or the generator, then run `make docs`.
- Their first line is an HTML comment naming the generator; it is invisible once rendered.
- Every example they show is parsed with the real command-line parser before it is written.
- A JarTest fails when a generated page is out of date, breaks this guide, or links to a missing section.

## Templates

### How-to guide

````markdown
# <Do the task>

[Documentation](../README.md) › Guides › <Page>

<One sentence: what the reader achieves, and when they need it.>

## Before you start

- <Requirement>

## <Do the task>

1. <Step.>

   ```bash
   <command>
   ```

2. <Step.>

## Check the result

<How the reader knows it worked.>

## See also

- [<Page>](<file>.md): <why to read it next>
````

### Reference page

````markdown
# `jccs <command>`

[Documentation](../../README.md) › Reference › <Command>

<One sentence: what the command does.>

## Synopsis

```text
jccs <command> [<flags>] [<path> ...]
```

## `--<flag>`

| Syntax          | Default | Since |
|-----------------|---------|-------|
| `--<flag> <v>`  | <value> | 2.0.0 |

<Effect.>

## Exit codes

<The exit code table.>

## See also

- [<Page>](<file>.md): <why>
````

### Troubleshooting entry

````markdown
## <Symptom, as the reader sees it>

**Cause:** <one sentence.>

**Fix:**

```bash
<command>
```
````

## Checklist

Before a page is merged:

- [ ] It is not a generated page (those change through the code and `make docs`).
- [ ] It has one type and sits in that type's folder.
- [ ] Title, breadcrumb, summary and See also are present.
- [ ] Every command and example was run with the current version.
- [ ] Code blocks name only their language.
- [ ] **JCCS** and other names are bold; commands, flags and paths are code.
- [ ] Callouts, `diff` blocks and diagrams are the only colour.
- [ ] No emoji outside matrices.
- [ ] Lines fit in 120 characters; tables are aligned.
- [ ] Every link resolves, and the page is linked from `docs/README.md` or a folder `README.md`.
