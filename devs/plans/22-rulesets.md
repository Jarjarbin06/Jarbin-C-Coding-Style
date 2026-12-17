# 22: Rulesets

Code:    sources/rules/sets/, sources/rules/catalog.py, sources/rules/rulesets.py, sources/configs/project.py,
         sources/configs/presets/, sources/cli/
Plans:   03-rule-system.md, 05-configuration-system.md, 13-insights.md, 16-project-setup.md, 18-addon-system.md,
         20-language-frontends.md, 21-extension-registries.md, ui/06-rules-and-explain.md
Checked: 2026-12-17
Status:  partial (shipped in 3.0.0; left: a preset named after the `sample` set of the sample addon, SET-10, and the
         TODO lines of section 13)
Version: 3.0.0
Prefix:  SET-

How JCCS separates a language from the conventions that check it: every language has several rulesets (the Epitech
C Coding Style, the Linux kernel style, the GNU Coding Standards for C), one of them is selected per language, by
the configuration or for one run.

## 1. Purpose and scope

Up to 2.2.0, JCCS has one set of rules, the Epitech C Coding Style, and rule IDs are `<category>/<name>`. A
language is not a convention: C is written in the Epitech style at school, in the kernel style in Linux, in the GNU
style in GNU projects. Addons (plan 18) bring languages; rulesets bring conventions, for vanilla languages and for
addon languages alike (SET-01).

In scope for 3.0.0: the ruleset model, its identity and naming, selection per language (configuration and command
line), the vanilla C rulesets `epitech`, `linux` and `gnu`, the relation with presets, custom rules and single rules
of other rulesets, the breaking changes and the migration message, history, and every consumer.

Out of scope: several rulesets at once for one language (SET-03), rulesets for Make (Make keeps one implicit
ruleset, section 3.3), per-ruleset `[limits]` (limits belong to presets, section 6).

3.0.0 is a major version because rule IDs change (SET-04): every configuration, selector and report that names a
rule by ID changes. Codes (`C-F4`) do not change.

## 2. Vocabulary

| Term         | Meaning                                                                                                          |
|--------------|------------------------------------------------------------------------------------------------------------------|
| ruleset      | A named collection of rules of one language that implements one convention (`epitech`, `linux`, `gnu`, `pep8`)   |
| selected set | The ruleset a run uses for a language: from `--ruleset`, else `[rulesets]`, else the language default            |
| default set  | The ruleset of a language when nothing selects one (C: `epitech`; an addon language: the one its manifest names) |
| rule ID      | `<package>:<set>/<category>/<name>`, or `project:<category>/<name>` for custom rules                             |
| set prefix   | The code prefix every rule of a set uses (`C-` for epitech, `CLINUX-` for linux, `CGNU-` for gnu), enforced      |

## 3. Model

### 3.1 Identity

A ruleset has:

| Field         | Example (vanilla `linux`)   | Meaning                                                  |
|---------------|-----------------------------|----------------------------------------------------------|
| `package`     | `jccs`                      | Who provides it (plan 21)                                |
| `name`        | `linux`                     | `IDENTIFIER_PATTERN`; unique inside its package          |
| `language`    | `c`                         | The one language its rules check                         |
| `title`       | `Linux kernel coding style` | Display name                                             |
| `summary`     | one line                    | Shown by `rule --list-rulesets`, `init`, the UI          |
| `standard`    | `name`, `version`, `url`    | The published guide it follows (`[standard]` of plan 21) |
| `code_prefix` | `CLINUX-`                   | Every rule code of the set starts with it (SET-07)       |
| `default`     | `false`                     | Whether it is the default set of its language            |

Its qualified name is `<package>:<name>` (`jccs:linux`, `python:pep8`); a bare name is accepted where it is
unambiguous (section 4.2).

### 3.2 Files

```text
sources/rules/sets/
  epitech/
    ruleset.ini                    [ruleset] name, language, title, summary, code_prefix, default; [standard]
    functions/number_of_lines.ini  rule files (schema 4), one folder per category
    ...
  linux/
    ruleset.ini
    layout/indentation.ini
    ...
  gnu/
    ruleset.ini
    ...
```

An addon ships `rulesets/<name>/` the same way (plan 18, manifest field `rulesets`, which replaces `rules`). The
folder `sources/rules/categories/` of 2.2.0 becomes `sources/rules/sets/epitech/` (SET-05).

### 3.3 Languages without a choice

A language with one ruleset needs no selection; Make has the implicit set `jccs:make` (the G1, G6 and F3 rules of the
Epitech style that apply to Makefiles move there, with their codes). A language with no ruleset at all checks only
custom rules and selected single rules.

`jccs:make` declares `follows = c=epitech` in its `ruleset.ini` (SET-16): it is selected only while C uses
`epitech`. With `c=linux` or `c=gnu`, Makefiles get no rule, since neither guide speaks about them; `--ruleset
make=make` or `[rulesets] make = make` selects it anyway. Its codes stay `C-G1`, `C-G6` and `C-F3`: codes are unique
per language, so a code may select one rule of C and one of Make.

## 4. Rule identity

### 4.1 IDs

| Rule                         | ID                                         | Example                                     |
|------------------------------|--------------------------------------------|---------------------------------------------|
| Rule of a vanilla set        | `jccs:<set>/<category>/<name>`             | `jccs:epitech/functions/number_of_lines`    |
| Rule of an addon set         | `<addon>:<set>/<category>/<name>`          | `python:pep8/layout/line_length`            |
| Custom rule of the project   | `project:<category>/<name>`                | `project:naming/no_foo`                     |

- The bare form `<category>/<name>` of 2.x is removed (SET-04). A bare ID anywhere (configuration, `--only`,
  `--disable`, `rule --show`, `explain`) is an error that suggests the qualified ID of the selected set
  (`functions/number_of_lines is not a rule ID in 3.0.0; did you mean jccs:epitech/functions/number_of_lines (C-F4)?`).
- `project` is a reserved package name (plan 18, ADD-03): no addon can use it.
- The `id` key of a rule file stays `<category>/<name>`; the package and the set come from the folder the file is
  loaded from, so moving a rule between sets never edits its file.
- A check selector keeps its suffix: `jccs:epitech/layout_inside_a_function_scope/spaces:comma`.

### 4.2 Codes

- Every rule of a set has a code that starts with the set prefix; the loader refuses another code (SET-07).
- Codes are unique per language (across every set of the language and every custom rule): `C-F4` (epitech),
  `CLINUX-L1` (linux), `CGNU-L1` (gnu). Custom rules use the prefix of `[rules] custom_prefix` (default `PRJ-`).
- Codes stay selectors and stay what users type (`--only C-F4`, `[rules] disable = CLINUX-L1`, `jccs explain C-F4`)
  (SET-08). A code of a set that is not selected is a valid selector: it adds that single rule (section 5.3).

### 4.3 Bare names that stay

| Name                      | Meaning in 3.0.0                                                                 |
|---------------------------|----------------------------------------------------------------------------------|
| `epitech`, `linux`, `gnu` | Ruleset names (`--ruleset linux`) and preset names (`--preset linux`)            |
| `*`                       | Every rule of the selected sets of the checked languages, and custom rules       |
| category names            | Refused alone (`functions/*` is ambiguous): `jccs:epitech/functions/*` or `C-F*` |

## 5. Selection

### 5.1 One set per language

Each checked language uses exactly one ruleset per run (SET-03): conventions contradict each other (Linux wants
tabs of 8, Epitech 4 spaces, GNU 2), so a mix is never implicit.

### 5.2 Where the set comes from

In order, the first that gives a set for a language wins:

1. `--ruleset <set>` or `--ruleset <language>=<set>` (repeatable) on `check`, `watch`, `rule`, `explain`, `ui`
   (section 7);
2. `[rulesets] <language> = <set>` of the project configuration (schema 3, plan 05);
3. the default set of the language (`epitech` for C; the manifest default of an addon language).

`--ruleset <set>` without a language is accepted when exactly one checked language has a set of that name, else it
is a usage error listing the languages that have it (`--ruleset gnu: which language? c (jccs:gnu)`).

```ini
[jccs]
version = 3

[rulesets]
c = linux
python = pep8
```

- An unknown set: exit 3 (configuration) or 2 (flag), with the sets of the language as suggestions.
- A set of a language that is not checked: a warning, ignored.
- A set provided by an addon that is not enabled: the error of plan 18 (ADD-18), with the install command.

### 5.3 Adding single rules of another set

`[rules] enable` (and `--only` for one run) may name single rules of sets that are not selected, by ID or by code:

```ini
[rules]
enable = jccs:linux/types/no_struct_typedef
```

Only those rules join the run; the rest of their set stays off (SET-09). Conflicting rules (two indentation rules)
are the user's choice: JCCS does not detect them.

### 5.4 Custom rules

Custom rules (`.JCCS/rules/`) are always active, whatever set is selected for their language (SET-06). A custom rule
MAY restrict itself with `[rule] rulesets = linux, gnu` (schema 4): it then runs only with those sets.

## 6. Rulesets and presets

A ruleset says what is checked; a preset is a ready configuration (SET-10):

| Preset    | Sets                     | Content                                                         |
|-----------|--------------------------|-----------------------------------------------------------------|
| `epitech` | `[rulesets] c = epitech` | The 2.2.0 `epitech` preset: rule settings, `[limits]` of the TA |
| `linux`   | `c = linux`              | The kernel style as published, no `[limits]`, `fail_on = minor` |
| `gnu`     | `c = gnu`                | The GNU style as published, no `[limits]`, `fail_on = minor`    |

- The 2.2.0 presets `strict` and `relaxed` were removed in 3.0.0 (`CHANGELOG.md`): a project writes its own in
  `~/.JCCS-global/presets/`.
- Every ruleset ships a default preset of the same name; an addon set too (`python:pep8`, plan 21). The implicit set
  `jccs:make` has none: it follows the C set (section 3.3).
- `[limits]` stay a preset matter: the TA verdict belongs to the `epitech` preset, not to the `epitech` set.
- `jccs init` asks for a preset, as in 2.2.0; the wizard groups presets by language and set.

## 7. Commands

| Command          | Change                                                                                                                          |
|------------------|---------------------------------------------------------------------------------------------------------------------------------|
| `check`, `watch` | `--ruleset <[language=]set>` (repeatable); reports name the selected sets                                                       |
| `ui`             | `--ruleset` as above; the Run panel gains a Ruleset field per language; the Rules tab groups by package, set, category         |
| `rule`           | `--duplicate` gives a `project:` rule with a `PRJ-` code and the original code as alias (SET-14); every flag that names a rule (`--show`, `--set`, `--enable`, `--disable`, `--reset`, `--delete`, `--duplicate`, `--export`) takes one qualified rule ID or a code instead of `<category> <rule>` (SET-04); `--list` and `--search` show every set (column `set`, state `not selected`); `--list-rulesets` lists the sets of every language; `--ruleset` chooses the set shown; `--create` writes custom rules only (`project:`); `--duplicate <id>` copies a rule of any set into the project |
| `explain`        | Accepts every ID and code of every set; `explain --list` groups by language and set; `--ruleset` limits the list                 |
| `init`           | Presets grouped by set; writes `[rulesets]`                                                                                     |
| `stats`, `score` | Rule rows show qualified IDs; `stats --by ruleset` is new                                                                       |
| `info`           | `--rules-count` gains `by_ruleset`                                                                                              |
| completion       | Ruleset names after `--ruleset`, qualified IDs and codes of every set                                                           |

### 7.1 Reports

| Format | Change                                                                                                                           |
|--------|----------------------------------------------------------------------------------------------------------------------------------|
| text   | Header line `Rulesets: c=linux` when a language uses a non-default set                                                           |
| JSON   | `run.rulesets: {language: qualified set}`; `diagnostics[].rule` is the qualified ID; `schema_version` 2 (3 since 3.5.0, plan 25) |
| SARIF  | `rules[].id` qualified; `properties.ruleset`                                                                                     |
| JUnit  | Test case names use the code (unchanged); `properties` gain `ruleset.<language>`                                                 |
| HTML   | Set shown in the header; filter by set                                                                                           |

## 8. Breaking changes and migration

3.0.0 refuses what 2.x wrote with bare IDs; it never rewrites a file (SET-11):

| What                                       | 3.0.0 behaviour                                                                                                                     |
|--------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------|
| `.jccs.ini` schema 1 or 2                  | Exit 3: `.JCCS/.jccs.ini: configuration schema 2 is from JCCS 2.x; JCCS 3.0.0 needs schema 3. See the migration guide: <docs link>` |
| Bare ID in a 3.0.0 file or a flag          | Exit 3 or 2 with the qualified suggestion (section 4.1)                                                                             |
| `[rule:<category>/<name>]` section         | Exit 3, suggestion `[rule:jccs:epitech/<category>/<name>]`                                                                          |
| Custom rule files (schemas 2 to 4)         | Still read; their ID becomes `project:<category>/<name>`                                                                            |
| Rule codes in selectors                    | Unchanged                                                                                                                           |
| Global presets (`~/.JCCS-global/presets/`) | `[preset] schema = 1` (2.x) refused with the migration message; 3.0.0 reads preset schema 2 (3 since 3.5.0)                         |
| History and snapshots                      | Reset (section 9)                                                                                                                   |
| JSON report `schema_version`               | 2 (qualified rule IDs, `run.rulesets`); 3 since 3.5.0 (plan 25)                                                                     |

The migration guide (`docs/guides/migrating-to-3.md`) gives, for each 2.x item, its 3.0.0 form, and a table of every
Epitech rule with its old and new ID.

## 9. History and insights

- 3.0.0 starts a new history (SET-12): rows and snapshots written by 2.x stay on disk but are not read; the store gains
  `schema 3` and the first 3.0.0 run of a project records its first comparable run. `history` says so once:
  `History starts again with JCCS 3.0.0 (rule IDs changed); 2.x runs are kept in <file>.`
- New rows record `rulesets: {language: set}`; `stats` and trends compare runs only when the sets match (a note
  otherwise, like the addon versions of plan 18).

## 10. Vanilla C rulesets

| Set       | Guide                                                                                  | Prefix    | Highlights                                                                                                                                      |
|-----------|----------------------------------------------------------------------------------------|-----------|-------------------------------------------------------------------------------------------------------------------------------------------------|
| `epitech` | Epitech C Coding Style v8 (`resources/epitech_c_coding_style.pdf`)                     | `C-`      | The 2.2.0 rules, unchanged codes and behaviour                                                                                                  |
| `linux`   | Linux kernel coding style (`Documentation/process/coding-style.rst`)                   | `CLINUX-` | Tabs of 8, 80 columns, K&R braces with function braces on their own line, no struct typedefs, function length and locals, naming, comment style |
| `gnu`     | GNU Coding Standards (chapters Writing C, Documenting Programs where it is about code) | `CGNU-`   | 2-space indentation, braces on their own line, space before call parentheses, 79 columns, comment and naming conventions                        |

- Every rule of `linux` and `gnu` follows its guide to the letter and cites the section in `[standard] ref`, like
  `[epitech] ref` today; rules a style checker cannot decide are `detection = manual` review items, as in 2.2.0.
- Coverage (SET-15): each set covers every category the Epitech style specifies (files organization, global scope,
  functions, layout inside a function scope, variables and types, control structures, header files, advanced) and
  every syntax and naming topic, wherever its guide says something about it: layout alone is not enough. A
  category on which a guide is silent stays empty and the set's `ruleset.ini` lists it under `silent =`, so that
  `rule --list-rulesets` and the docs show it as not covered by that guide rather than forgotten.
- Primitives are shared: the sets mostly differ in arguments (indent width, column limit, brace placement); new
  primitive variants are added only when an argument cannot express the rule.
- Safe fixers are reused with the set's arguments (indentation width, brace placement).
- Each set has its rule pages in `docs/reference/rules/<set>/` (generated).

State on 2026-12-10: the three sets are complete.

| Set       | Rules | `silent` |
|-----------|-------|----------|
| `epitech` | 42    | empty    |
| `linux`   | 32    | empty    |
| `gnu`     | 49    | empty    |

- Every category of the Epitech style has rules in `linux` and `gnu`, so both `silent` lists are empty (SET-15).
- The sets added 24 primitives and new parameters of `spacing`, `brace_placement`, `indentation` and `node_forbid`
  (`devs/docs/sources/rules.md` §5.1-5.2, plan 03 §7.3-7.5).
- The kernel guide gives no number for its heuristics: the defaults below are JCCS choices, written as arguments
  that a project tunes with `[rule:<id>]`:

| Rule      | Argument           | Default | Measures                                                     |
|-----------|--------------------|---------|--------------------------------------------------------------|
| CLINUX-F3 | `max_lines`        | 48      | Lines of a function body (two screens of 24 lines)           |
| CLINUX-F4 | `max_variables`    | 10      | Local variable declarations of a function                    |
| CLINUX-H2 | `max_lines`        | 10      | Lines of a conditional block whose `#endif` needs no comment |
| CLINUX-O1 | `max_instructions` | 10      | Instruction strings of one inline assembly statement         |

## 11. Tests

| Test                            | Checks                                                                                         |
|---------------------------------|------------------------------------------------------------------------------------------------|
| `JT_RULES_JCCS_Rulesets`        | Set files, prefixes enforced, codes unique per language, default set, one set per language     |
| `JT_RULES_JCCS_Selection`       | `--ruleset` forms and errors, `[rulesets]`, single rules of other sets, custom rules always on |
| `JT_RULES_JCCS_Linux`, `_Gnu`   | Every rule's examples; a sample project per guide gives the expected findings                  |
| `JT_APPLICATION_JCCS_Migration` | Schema 1-2 configuration refused with the message; bare IDs refused with suggestions           |
| Existing Epitech tests          | Unchanged expectations, with qualified IDs where tests name rules by ID                        |

## 12. Decisions

| ID       | Topic             | Decision                                                                                                                       | Status      |
|----------|-------------------|--------------------------------------------------------------------------------------------------------------------------------|-------------|
| `SET-01` | Rulesets          | A language has rulesets (conventions); addons bring languages and may bring rulesets                                           | implemented |
| `SET-02` | Vanilla C sets    | `epitech` (default), `linux`, `gnu`                                                                                            | implemented |
| `SET-03` | Selection         | Exactly one set per checked language per run                                                                                   | implemented |
| `SET-04` | Rule IDs          | `<package>:<set>/<category>/<name>`; the bare 2.x form is removed; JCCS becomes 3.0.0                                          | implemented |
| `SET-05` | Layout            | `sources/rules/sets/<set>/` with `ruleset.ini`; addons ship `rulesets/<set>/`                                                  | implemented |
| `SET-06` | Custom rules      | `project:<category>/<name>`, always active, optional `rulesets =` restriction                                                  | implemented |
| `SET-07` | Code prefixes     | Each set declares its prefix; every code of the set uses it; codes unique per language                                         | implemented |
| `SET-08` | Code selectors    | Codes stay selectors and do not change                                                                                         | implemented |
| `SET-09` | Single rules      | `[rules] enable` / `--only` may add single rules of unselected sets                                                            | implemented |
| `SET-10` | Presets           | A preset selects sets and settings; each set ships a default preset of its name                                                | partial     |
| `SET-11` | Migration         | 2.x configurations and bare IDs are refused with a message and the migration guide; no automatic rewrite                       | implemented |
| `SET-12` | History           | 3.0.0 starts a new history; 2.x rows are kept on disk, not read                                                                | implemented |
| `SET-13` | Selection sources | `--ruleset`, then `[rulesets]`, then the language default                                                                      | implemented |
| `SET-14` | Duplicated rules  | `rule --duplicate` of a rule of any set gives a `project:` rule with a `PRJ-` code; the original code becomes its alias        | implemented |
| `SET-15` | Set coverage      | `linux` and `gnu` cover every Epitech category, syntax and naming topic their guide speaks about; silent categories are listed | implemented |
| `SET-16` | Make set          | `jccs:make` follows `c=epitech` (`follows` key of `ruleset.ini`): no Makefile rule with `linux` or `gnu` unless selected       | implemented |

## 13. Invariants and limits

INVARIANT: with `[rulesets] c = epitech` (or nothing), 3.0.0 gives the 2.2.0 diagnostics, codes and outcomes; only
           rule IDs are qualified (`JT_APPLICATION_*` with updated IDs).
INVARIANT: every rule has one qualified ID, one set (or `project`) and one code that starts with its set prefix.
INVARIANT: one run uses one set per language; single rules of other sets run only when named.
LIMIT:     JCCS does not detect contradictory rules added from several sets.
LIMIT:     2.x history is not compared with 3.0.0 runs.
TODO:      per-set `[limits]` if a guide publishes thresholds (none of the three does).
TODO:      a preset named after the `sample` set of `addons/jccs-sample/` (SET-10): it ships `relaxed` and `strict`.

## 14. Open questions

None: the copy of a rule of another set (SET-14) and the coverage of `gnu` and `linux` (SET-15) were decided on
2026-12-10.
