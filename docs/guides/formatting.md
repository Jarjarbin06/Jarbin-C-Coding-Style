# Format a project

[Documentation](../README.md) › Guides › Formatting

Apply the safe layout fixes of your rules with `jccs format` until none applies, check in a hook or a pipeline that
the files are formatted, and undo a format. Since 3.10.0.

## Contents

- [Before you start](#before-you-start)
- [Format the project](#format-the-project)
- [Check without writing](#check-without-writing)
- [Format one buffer](#format-one-buffer)
- [Choose the layout fixes](#choose-the-layout-fixes)
- [Undo a format](#undo-a-format)
- [Format or fix](#format-or-fix)
- [Exit codes](#exit-codes)
- [Limits](#limits)
- [See also](#see-also)

## Before you start

- Commit or stash your work: **git** is the best way to review a format. The fix journal is a second safety net.
- Run the commands from the project, as for `jccs check`. `jccs format` reads the same `.JCCS/jccs.ini`, rulesets,
  rules, exclusions and addons.

## Format the project

Run `jccs format` at the root of the project:

```bash
jccs format
```

On a project whose `src/main.c` ends with `int a=1;` and `return a;}`, the output looks like this:

```text
formatted src/main.c
jccs: format: 1 file formatted, 1 unchanged
jccs: format: undo with jccs check --rollback 20261224T111534Z-434f97
```

- One `formatted <path>` line per rewritten file, on standard output.
- The summary and the undo command on standard error.
- Pass files or directories to format only them: `jccs format src/main.c`. The whole project stays loaded, as with
  `jccs check src/main.c`.
- `-q` or `--quiet` prints no line per file and no summary; errors are still printed.

`jccs format` first runs the normal check of the project, with the result cache of `jccs check`, then keeps the
findings of the layout checks and fixes them, again and again, until a pass changes nothing. A second run changes
nothing:

```text
jccs: format: 0 files formatted, 2 unchanged
```

On an already formatted project, `jccs format` costs one check, and a warm cache makes it fast.

When a layout finding is left that no safe fix can remove, the summary ends with
`<n> layout finding(s) left (run jccs check)`. `jccs format` never lists these findings: run `jccs check` to see them.

## Check without writing

`--check` writes nothing, lists the files that would change, and exits with code `84` when one would:

```bash
jccs format --check
```

```text
would format src/main.c
jccs: format: 1 file would be formatted, 1 unchanged
```

`--diff` writes nothing either, and prints the unified diff of every change on standard output. It exits as
`--check`:

```bash
jccs format --diff
```

```diff
--- a/src/main.c
+++ b/src/main.c
@@ -7,5 +7,7 @@

 int main(void)
 {
-    int a=1;
-    return a;}
+    int a = 1;
+
+    return a;
+}
jccs: format: 1 file would be formatted, 1 unchanged
```

With `--check`, `--quiet` prints nothing at all: only the exit code tells the result. To run the check before each
commit or in a pipeline, use the `jccs-format` hook of [Git hooks](../integrations/git-hooks.md) or the `format-check`
input of the [GitHub Action](../integrations/ci-github.md).

## Format one buffer

An editor sends the unsaved text on standard input and reads the result on standard output:

```bash
jccs format --stdin --stdin-filename src/main.c < src/main.c
```

```text
/*
** EPITECH PROJECT, 2026
** demo
** File description:
** main
*/

int main(void)
{
    int a = 1;

    return a;
}
```

- `--stdin-filename` names the file the buffer belongs to: it decides the language, the rules and the paths.
- No file is written and no journal is saved.
- With `--check`, nothing is printed: the exit code is `84` when the buffer would change, `0` otherwise.
- `--stdin` cannot be combined with paths, `--diff` or `-p`; the command line is refused with exit code `2`.

## Choose the layout fixes

`--select` keeps only the layout fixes of some rules or checks, with the selectors of `jccs check --only`:

```bash
jccs format --diff --select C-L3 C-L4
```

The blank line after the declaration (`C-L6`) is left as it is:

```diff
--- a/src/main.c
+++ b/src/main.c
@@ -7,5 +7,6 @@

 int main(void)
 {
-    int a=1;
-    return a;}
+    int a = 1;
+    return a;
+}
jccs: format: 1 file would be formatted, 1 unchanged
```

`--ignore` leaves out the layout fixes of some rules or checks: `jccs format --ignore C-L6`.

A selected rule without a layout fix is refused with exit code `2`:

```text
jccs: error: --select: C-F4 has no layout fix.
hint: Select layout rules only (jccs format applies no other fix); run jccs check --fix for the others.
```

The **Safe fix** column of the [rules reference](../reference/rules/epitech/README.md#all-rules) shows which checks
have a safe fix; the layout ones are listed in [Safe fixes](../concepts/safe-fixes.md#layout-fixes-and-jccs-format).

## Undo a format

A format in place saves a fix journal before it rewrites the first file, like `jccs check --fix`. Undo the last one
with:

```bash
jccs check --rollback latest
```

```text
restored src/main.c
jccs: rollback of 20261224T111534Z-434f97: 1 restored, 0 already original, 0 kept
```

A file edited since the format is kept, never overwritten: see [Undo a fix](fixing.md#undo-a-fix).

## Format or fix

`jccs format` and `jccs check --fix` share the same fixers and the same verification. They differ in what they apply
and what they report:

| Command            | Applies                                              | Reports                          |
|--------------------|------------------------------------------------------|----------------------------------|
| `jccs format`      | The safe layout fixes only, until none applies       | The files it changed             |
| `jccs check --fix` | Every safe fix, and the unsafe ones on request       | Every finding left after the fix |

A layout fix changes whitespace and line breaks only. A safe fix that changes a token under a proof, such as joining a
line ended by a backslash (`C-G6`, `C-H3`), is applied by `jccs check --fix` and never by `jccs format`. On a header
whose `#define ADD(a, b) \` continues on the next line, `jccs check --fix --diff` joins the two lines, and
`jccs format` changes nothing:

```bash
jccs format --diff
```

```text
jccs: format: 0 files would be formatted, 1 unchanged
```

Use `jccs format` in an editor, a hook or a pipeline step that must only touch the layout; use `jccs check --fix`
when you are fixing the findings of a check.

## Exit codes

| Exit code | Meaning                                                                       |
|----------:|-------------------------------------------------------------------------------|
| `0`       | Formatted, or nothing to change                                               |
| `84`      | `--check` or `--diff`: a file would change                                    |
| `1`       | **JCCS** crashed, or the format did not settle after 10 passes                |
| `2`       | Bad command line, or `--select` names a rule without a layout fix             |
| `3`       | Invalid configuration or rule file                                            |
| `4`       | Environment problem, or a file could not be written                           |
| `130`     | Interrupted (<kbd>Ctrl</kbd>+<kbd>C</kbd>)                                     |

A format that does not settle after 10 passes is a bug of **JCCS**: see
[Troubleshooting](../troubleshooting.md#format-did-not-settle-after-10-passes).

## Limits

- **No printer:** `jccs format` changes only what a rule of the active ruleset reports. Layout that no rule constrains
  stays as you wrote it, and two clean layouts of the same code can stay different.
- **Addon languages:** in 3.10.0, the files of an addon language get only the layout fixes declared for every
  language: trailing spaces, the final line break, line endings, leading and trailing blank lines, tabs in
  indentation and its rounding. The other fixers of an addon are not layout fixers yet.
- **No baseline:** the `[jccs] baseline` hides findings from a check; it does not stop `jccs format` from fixing their
  layout.

## See also

- [Fixing](fixing.md): every safe fix, unsafe fixes, and the fix journal
- [Safe fixes](../concepts/safe-fixes.md): how each fix is proved before it is written
- [Git hooks](../integrations/git-hooks.md): run `jccs format --check` before each commit
- [`jccs format`](../reference/cli/format.md): every flag of the command
