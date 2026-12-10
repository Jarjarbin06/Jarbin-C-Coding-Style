# Create custom rules

[Documentation](../README.md) › Guides › Custom rules

Write your own rules for a project with `jccs rule`: create, test and enable a rule, start from a built-in rule, and
share rules between projects.

## Contents

- [Before you start](#before-you-start)
- [Create a rule](#create-a-rule)
- [Validate and try the rule](#validate-and-try-the-rule)
- [Enable the rule](#enable-the-rule)
- [Start from a built-in rule](#start-from-a-built-in-rule)
- [Share rules between projects](#share-rules-between-projects)
- [Reset or delete a rule](#reset-or-delete-a-rule)
- [See also](#see-also)

## Before you start

- Run the commands from inside the project: `jccs rule` works on the project of the working directory and creates
  `.JCCS/` when it is missing.
- Custom rules live in `.JCCS/rules/<category>/<name>.ini` (the `rules_dir` key of `[paths]` moves them). Commit
  them with the project.
- Category and rule names are snake_case: lowercase letters, digits and underscores, starting with a letter. A custom
  rule cannot reuse the name of a built-in rule.

## Create a rule

1. Generate a rule file. The category can be new (`team`) or an existing one (`functions`):

   ```bash
   jccs rule --create team no_todo
   ```

   The command prints the path of the new file, `.JCCS/rules/team/no_todo.ini`. It refuses to overwrite an existing
   file (exit code `4`).

2. Open the file. Every field of the rule format is present, with a comment, and the values already make a valid rule:
   one check that forbids the word `TODO` in the code, one good and one bad example. The rule starts in `preview`
   status, so it does not run yet. Since 2.2.0 the file uses schema 3; files in schema 2 still load.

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
   message = {{code}}: '{{value}}' must not appear in the code
   ```

   A check runs a built-in primitive (`kind`). A value written `@<argument>` reads the effective value of that
   argument, so users can change it without editing the rule.

   - **`summary`:** what the rule requires, in one paragraph.
   - **`rationale`:** why the rule exists, in 1 to 4 sentences. Keep the first sentence under 100 characters:
     `jccs check --explain` shows it alone under each finding.
   - **`advice`:** how to fix a finding by hand. `jccs explain` shows it in its **Fix** section. It needs
     `schema = 3`: a schema 2 file with `advice` is refused.

4. Update the `[example:...]` sections so they match what the rule reports. A `bad` example lists the expected
   findings as `<line>:<column>:<check_id>` in `expect`.

The [rule file format](../reference/rule-file-format.md) describes every section, key and primitive.

> [!WARNING]
> Checks written in **Python** (`kind = python` or `kind = plugin`) are refused. Build checks from the primitives of
> the rule file format.

## Validate and try the rule

Validate the file after each change. `--validate` checks the syntax and the schema, then runs the examples:

```bash
jccs rule --validate .JCCS/rules/team/no_todo.ini
```

It prints `<path>: valid` and exits with `0`, or one line per problem and exit code `3`. For example, after changing
`default` to `FIXME` without updating the bad example, it reports `example 'bad_1': missing bad.c:1:4:forbidden_word`.
Add `--json` for a machine-readable result.

Read the rule as its users will see it:

```bash
jccs explain team/no_todo --no-examples
```

The output looks like this:

```text
team/no_todo  No TODO markers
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
  For the whole project, in .JCCS/.jccs.ini:
    [rules]
    disable = team/no_todo
  For some files only:
    [override:<glob>]
    disable = team/no_todo
```

`--only` runs a preview rule without enabling it, so you can try it on your code:

```bash
jccs check --only team no_todo
```

The output looks like this:

```text
src/compute.c:13:8: minor [team/no_todo] 'TODO' must not appear in the code

Findings by rule:
  team/no_todo     1  No TODO markers

Files analysed: 4  |  Findings: 1 (0 fatal, 0 major, 1 minor, 0 info)  |  To review: 0
Result: FAILED (1 finding(s) >= minor exceeded max_errors 0)
```

> [!IMPORTANT]
> `jccs check` loads every custom rule. An invalid rule file stops every run with exit code `3`, even when the rule
> is off.

## Enable the rule

Turn the rule on for the project. This writes `enabled = true` in `[rule:team/no_todo]` of `.JCCS/.jccs.ini`:

```bash
jccs rule --enable team no_todo
```

Check the result in the list of the category:

```bash
jccs rule --list --category team
```

The output looks like this:

```text
team
  team/no_todo  no_todo  minor  preview    on  custom  No TODO markers
            - forbidden_word = TODO [regex]

1 rule(s), 1 active.
```

Once the rule is ready, you can instead set `status = stable` in its file: stable rules run by default. A stable rule
needs at least one good and one bad example.

Its arguments are set like those of a built-in rule, for the project or for one run:

```bash
jccs rule --set team no_todo forbidden_word 'FIXME|TODO'
jccs check --override team no_todo forbidden_word XXX
```

`jccs rule --show team no_todo` prints everything about the rule: source file, status, arguments with their values,
checks and examples. Add `--json` for a machine-readable view.

## Start from a built-in rule

Copy a rule under a new name in the same category:

```bash
jccs rule --duplicate functions number_of_lines short_functions
```

The copy is a custom rule in `.JCCS/rules/functions/short_functions.ini`, with the arguments, checks and examples of
the original. Its code, aliases and **Epitech** reference are cleared, so findings show its ID
(`functions/short_functions`).

The copy keeps the status of the original: a copy of a stable rule runs right away, next to the original. Change its
`title` and turn off the original if the copy replaces it:

```bash
jccs rule --disable functions number_of_lines
```

## Share rules between projects

Write a rule to a file, with the argument values set in the project configuration as its new defaults:

```bash
jccs rule --export team no_todo ../shared/no_todo.ini
```

The exported file starts with a comment naming its source. Examples that no longer match the exported values are
removed. `--export` refuses to overwrite a file (exit code `4`).

In another project, install the file as a custom rule:

```bash
jccs rule --import ../shared/no_todo.ini
```

`--import` reads the category and the name from the `id` key of `[rule]`, validates the rule, copies the fixture files
it references and writes it to `.JCCS/rules/<category>/<name>.ini`. The rule keeps its status: enable it if it is in
preview.

## Reset or delete a rule

| Command                                 | Effect                                                                   |
|-----------------------------------------|--------------------------------------------------------------------------|
| `jccs rule --reset <category> <rule>`   | Rewrites a custom rule file as `--create` made it; removes its settings  |
| `jccs rule --delete <category> <rule>`  | Deletes a custom rule file and its `[rule:<id>]` section                 |

On a built-in rule, `--reset` removes its settings from `.JCCS/.jccs.ini` and leaves the rule file alone. Built-in
rules cannot be deleted: turn them off with `jccs rule --disable`.

> [!CAUTION]
> `--reset` and `--delete` discard your edits to the rule file. Commit the file first to keep a copy.

## See also

- [Rule file format](../reference/rule-file-format.md): every section, key and primitive of a rule file
- [`jccs rule`](../reference/cli/rule.md): every flag of the command
- [Select rules](selecting-rules.md): turn rules on and off, per run or per path
- [Configure a project](configuration.md): rule arguments and `[rule:<id>]` sections
- [Understand a rule](explaining.md): everything `jccs explain` shows about a rule
