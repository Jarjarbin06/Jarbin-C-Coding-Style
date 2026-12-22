# Create custom rules

[Documentation](../README.md) › Guides › Custom rules

Write your own rules for a project with `jccs rule`: create, test and enable a rule, start from a built-in rule, and
share rules between projects.

## Contents

- [Before you start](#before-you-start)
- [Create a rule](#create-a-rule)
- [Validate and try the rule](#validate-and-try-the-rule)
- [Enable the rule](#enable-the-rule)
- [Write a rule for Makefiles](#write-a-rule-for-makefiles)
- [Start from a built-in rule](#start-from-a-built-in-rule)
- [Share rules between projects](#share-rules-between-projects)
- [Reset or delete a rule](#reset-or-delete-a-rule)
- [See also](#see-also)

## Before you start

- Run the commands from inside the project: `jccs rule` works on the project of the working directory and creates
  `.JCCS/` when it is missing.
- Custom rules live in `.JCCS/rules/<category>/<name>.ini` (the `rules_dir` key of `[paths]` moves them). Commit
  them with the project.
- Category and rule names are snake_case: lowercase letters, digits and underscores, starting with a letter. Since
  3.0.0, a custom rule may reuse the category and the name of a built-in rule.
- A custom rule has the ID `project:<category>/<name>` (`project:team/no_todo`). The commands below name it by that
  ID, or by its code when it has one.

## Create a rule

1. Generate a rule file. The category can be new (`team`) or an existing one (`functions`):

   ```bash
   jccs rule --create team no_todo
   ```

   The command prints the path of the new file, `.JCCS/rules/team/no_todo.ini`. It refuses to overwrite an existing
   file (exit code `4`):

   ```text
   jccs: error: '/home/user/demo/.JCCS/rules/team/no_todo.ini' already exists.
   hint: Delete it first, or choose another name.
   ```

2. Open the file. Every field of the rule format is present, with a comment, and the values already make a valid rule:
   one check that forbids the word `TODO` in the code, one good and one bad example. The rule starts in `preview`
   status, so it does not run yet. Since 3.4.0 the file uses schema 5; files in schemas 2 to 4 still load.

3. Edit the rule. Give it a title, a summary, a rationale and an advice in `[rule]`, then adapt the argument and the
   check:

   ```ini
   [rule]
   title = No TODO markers
   summary = Work markers such as TODO stay out of the code.
   rationale =
       A TODO left in the code is a task nobody tracks.
       Tickets keep the work visible and let the code describe what it does today.
   advice =
       Open a ticket for the remaining work, then remove the marker.

   [argument:forbidden_word]
   type = regex
   default = TODO

   [check:forbidden_word]
   kind = text_regex
   on = line
   pattern = @forbidden_word
   mode = forbid
   message = {code}: '{value}' must not appear in the code
   ```

   A check runs a built-in primitive (`kind`). A value written `@<argument>` reads the effective value of that
   argument, so users can change it without editing the rule. In `message`, `{value}` is the matched text; the text
   report leaves out a leading `{code}: `, since it shows the code in brackets.

   - **`summary`:** what the rule requires, in one paragraph.
   - **`rationale`:** why the rule exists, in 1 to 4 sentences. Keep the first sentence under 100 characters:
     `jccs check --explain` shows it alone under each finding.
   - **`advice`:** how to fix a finding by hand. `jccs explain` shows it in its **Fix** section. It needs
     `schema = 3` or later: a schema 2 file with `advice` is refused.
   - **`code`:** optional. A code must start with the prefix of `[rules] custom_prefix` in `.JCCS/jccs.ini`
     (`PRJ-` by default), such as `PRJ-T1`; another prefix stops every run with exit code `3`. Without a code, reports
     show the rule ID.
   - **`rulesets`:** optional. A custom rule runs whatever the ruleset of the project; `rulesets = linux, gnu` limits
     it to those rulesets.
   - **`language`:** empty in a rule for C files. See [Write a rule for Makefiles](#write-a-rule-for-makefiles).

4. Update the `[example:...]` sections so they match what the rule reports. A `bad` example lists the expected
   findings as `<line>:<column>:<check_id>` in `expect`.

The [rule file format](../reference/rule-file-format.md) describes every section, key and primitive.

> [!WARNING]
> Checks written in **Python** (`kind = python` or `kind = plugin`) are refused. Build checks from the primitives of
> the rule file format.

## Validate and try the rule

Validate the file after each change:

```bash
jccs rule --validate .JCCS/rules/team/no_todo.ini
```

`--validate` checks everything `jccs check` would refuse about the rule, so a valid file never stops a check:

- the syntax, the schema and every key of the file;
- the file name and its folder, which must repeat the `id`;
- the code prefix (`PRJ-` by default) and the clashes of ID, code and aliases with every other rule of the project;
- the rules named by `supersedes`, `conflicts_with` and `deprecated_by`, the rulesets named by `rulesets`, and
  `requires_jccs`;
- every check, bound with the default argument values, and the `[rule:<id>]` settings of the project for this rule;
- the examples.

It prints `<path>: valid` and exits with `0`, with the notes that apply:

```text
/home/user/demo/.JCCS/rules/team/no_todo.ini: valid
/home/user/demo/.JCCS/rules/team/no_todo.ini: note: jccs check does not run this rule in the project: it is in preview (Turn it on with: jccs rule --enable project:team/no_todo)
```

Otherwise it prints one line per problem and exits with exit code `3`. With a code that does not start
with `PRJ-` and an unknown ruleset, the output looks like this:

```text
/home/user/demo/.JCCS/rules/team/no_todo.ini: Code 'T-1' of custom rule 'project:team/no_todo' does not start with 'PRJ-'. (Custom rule codes start with the [rules] custom_prefix ('PRJ-').)
/home/user/demo/.JCCS/rules/team/no_todo.ini: 'rulesets' names an unknown ruleset: bsd (Known rulesets of c: epitech, gnu, linux.)
/home/user/demo/.JCCS/rules/team/no_todo.ini: note: the rule has no summary: jccs rule --list and jccs explain show nothing about it (Describe what the rule checks in [rule] summary.)
/home/user/demo/.JCCS/rules/team/no_todo.ini: note: the rule has no rationale: jccs explain cannot say why it exists (Write why the rule exists in [rule] rationale.)
/home/user/demo/.JCCS/rules/team/no_todo.ini: note: the examples did not run and the project was not checked: fix the problems above first, then validate again
```

Lines with `note:` never make the file invalid: they say what is legal but probably not what you want, such as a rule
that `jccs check` does not run in the project (and why), an argument no check uses, or a rule without example. A
failing example gives one line per difference, here with `expect = 1:5:forbidden_word`:

```text
/home/user/demo/.JCCS/rules/team/no_todo.ini: example 'bad_1': missing bad.c:1:5:forbidden_word
/home/user/demo/.JCCS/rules/team/no_todo.ini: example 'bad_1': unexpected bad.c:1:4:forbidden_word
```

 Add `--json` for a
machine-readable result, with the `problems` and the `notes`.

Read the rule as its users will see it:

```bash
jccs explain project:team/no_todo --no-examples
```

The output looks like this:

```text
project:team/no_todo  No TODO markers
Severity: minor   Detection: automatic   Status: preview, disabled in this project   Source: /home/user/demo/.JCCS/rules/team/no_todo.ini

Why
  A TODO left in the code is a task nobody tracks. Tickets keep the work visible and let the code
  describe what it does today.

Rule
  Work markers such as TODO stay out of the code.

Checks
  forbidden_word  minor  automatic  forbidden_word = TODO (default)  [disabled]

Fix
  No safe fix. Open a ticket for the remaining work, then remove the marker.

Turn off
  For the whole project, in .JCCS/jccs.ini:
    [rules]
    disable = project:team/no_todo
  For some files only:
    [override:<glob>]
    disable = project:team/no_todo

Suppressible: yes
  // jccs: ignore[project:team/no_todo] -- <reason>
```

`--only` runs a preview rule without enabling it, so you can try it on your code:

```bash
jccs check --only project:team/no_todo
```

The output looks like this:

```text
src/compute.c:12:21: minor [project:team/no_todo] 'TODO' must not appear in the code

Findings by rule:
  project:team/no_todo     1  No TODO markers

Files analysed: 3  |  Findings: 1 (0 fatal, 0 major, 1 minor, 0 info)  |  To review: 0
Result: FAILED (1 finding(s) >= minor exceeded max_errors 0)
```

> [!IMPORTANT]
> `jccs check` loads every custom rule. An invalid rule file stops every run with exit code `3`, even when the rule
> is off.

## Enable the rule

Turn the rule on for the project. This writes `enabled = true` in `[rule:project:team/no_todo]` of
`.JCCS/jccs.ini`:

```bash
jccs rule --enable project:team/no_todo
```

The output looks like this:

```text
[rule:project:team/no_todo] enabled = true  (/home/user/demo/.JCCS/jccs.ini)
```

Check the result in the list of the category:

```bash
jccs rule --list --category team
```

The output looks like this:

```text
project / team (c)
  -  no_todo  minor  preview    on  custom  No TODO markers
       - forbidden_word = TODO [regex]

1 rule(s), 1 active, 0 not selected.
```

The heading names the package, the category and, in brackets, the language of the rules.

Once the rule is ready, you can instead set `status = stable` in its file: stable rules run by default. A stable rule
needs at least one good and one bad example.

Its arguments are set like those of a built-in rule, for the project or for one run:

```bash
jccs rule --set project:team/no_todo forbidden_word 'FIXME|TODO'
jccs check --override project:team/no_todo forbidden_word XXX
```

`jccs rule --show project:team/no_todo` prints everything about the rule: package, language, source file and origin
(`custom`), status, arguments with their values, checks and examples. Add `--json` for a machine-readable view.

## Write a rule for Makefiles

Since 3.0.0, a custom rule checks the files of one language: C (`.c` and `.h` files) by default, or Makefiles
(`Makefile`, `makefile`, `GNUmakefile`, `*.mk`). Add `--language make` to create a rule for Makefiles:

```bash
jccs rule --create build no_todo --language make
```

The file sets `language = make` and `applies_to = make`, and its examples are Makefiles:

```ini
[rule]
schema = 6
id = build/no_todo
language = make
...
applies_to = make
```

Validate it and try it as any other rule, here on a Makefile whose second line is `# Comment TODO`:

```bash
jccs check --only project:build/no_todo
```

The output looks like this:

```text
Makefile:2:11: minor [project:build/no_todo] 'TODO' must not appear in the code

Findings by rule:
  project:build/no_todo     1  No todo

Files analysed: 4  |  Findings: 1 (0 fatal, 0 major, 1 minor, 0 info)  |  To review: 0
Result: FAILED (1 finding(s) >= minor exceeded max_errors 0)
```

A Make rule has fewer tools than a C rule:

- **Primitives:** only those that read paths or lines, `path_pattern`, `content_sniff`, `text_regex` and
  `line_metric`. Another primitive is refused when the rule loads, with exit code `3`.
- **Fixes:** `fix = safe` is refused: **JCCS** cannot check that a fix leaves a Makefile working.
- **File kinds:** `applies_to` names `make`, `other` or `any`; `c` or `h` is refused.

`--language` only works with `--create`, and takes `c` or `make`. Anything else stops the command with exit code
`2`, as with a typo:

```bash
jccs rule --create build no_todo --language mak
```

The output looks like this:

```text
jccs: error: Unknown language 'mak'. Did you mean 'make'?
hint: Languages: c, make.
```

Without `language`, the language of a custom rule comes from its `applies_to`: a rule written for **JCCS** 2.x with
`applies_to = make` is a Make rule. `jccs rule --reset` keeps the language of the rule.

## Start from a built-in rule

Copy a rule of any ruleset into the project, by code or qualified ID:

```bash
jccs rule --duplicate C-F4
```

The command prints the path of the copy, `.JCCS/rules/functions/number_of_lines.ini`. The copy is the custom rule
`project:functions/number_of_lines`, with the arguments, checks and examples of the original. Its code is the
original code with the custom prefix, `PRJ-C-F4`, and the original code `C-F4` becomes one of its aliases.

The copy keeps the status of the original: a copy of a stable rule runs right away, next to the original. Change its
`title` and turn off the original if the copy replaces it:

```bash
jccs rule --disable C-F4
```

A code names the rule that owns it before an alias: `C-F4` still names the built-in rule, and `PRJ-C-F4` the copy.
`jccs rule --list --category functions` shows both:

```text
  C-F4    number_of_lines               major  stable     on   Number of lines
...
  PRJ-C-F4  number_of_lines               major  stable     on  custom  Number of lines
```

## Share rules between projects

Write a rule to a file, with the argument values set in the project configuration as its new defaults:

```bash
jccs rule --export project:team/no_todo ../shared/no_todo.ini
```

The exported file starts with a comment naming its source:

```ini
# Exported by jccs from /home/user/demo/.JCCS/rules/team/no_todo.ini
# with the argument values of /home/user/demo/.JCCS/jccs.ini.
```

Examples that no longer match the exported values are removed. `--export` refuses to overwrite a file (exit code `4`).

In another project, install the file as a custom rule:

```bash
jccs rule --import ../shared/no_todo.ini
```

`--import` reads the category and the name from the `id` key of `[rule]`, validates the rule, copies the fixture files
it references and writes it to `.JCCS/rules/<category>/<name>.ini`. The rule keeps its status: enable it if it is in
preview.

A rule exported from a ruleset keeps its code, so its import stops with exit code `3`:

```text
jccs: error: g.ini: Code 'C-F4' of 'g.ini' does not start with 'PRJ-', the prefix of the custom rules.
hint: A rule exported from a ruleset keeps its code: give it a code that starts with 'PRJ-' in the file, or copy the rule with: jccs rule --duplicate C-F4
```

Change its `ref` under `[epitech]` to a code with your prefix, such as `PRJ-F4`, or use `jccs rule --duplicate C-F4`.

## Reset or delete a rule

| Command                     | Effect                                                                                   |
|-----------------------------|------------------------------------------------------------------------------------------|
| `jccs rule --reset <rule>`  | Rewrites a custom rule file as `--create` made it, in its language; removes its settings |
| `jccs rule --delete <rule>` | Deletes a custom rule file and its `[rule:<id>]` section                                 |

Each prints what it did:

```text
reset project:team/no_todo (/home/user/demo/.JCCS/rules/team/no_todo.ini re-rendered)
deleted /home/user/demo/.JCCS/rules/build/no_todo.ini
```

On a built-in rule, `--reset` removes its settings from `.JCCS/jccs.ini` and leaves the rule file alone. Built-in
rules cannot be deleted (exit code `2`): turn them off with `jccs rule --disable`.

> [!CAUTION]
> `--reset` and `--delete` discard your edits to the rule file. Commit the file first to keep a copy.

## See also

- [Rule file format](../reference/rule-file-format.md): every section, key and primitive of a rule file
- [`jccs rule`](../reference/cli/rule.md): every flag of the command
- [Select rules](selecting-rules.md): turn rules on and off, per run or per path
- [Configure a project](configuration.md): rule arguments and `[rule:<id>]` sections
- [Understand a rule](explaining.md): everything `jccs explain` shows about a rule
