# Fix files safely

[Documentation](../README.md) › Guides › Fixing

Preview, apply and undo the automatic layout fixes of `jccs check --fix`, and know which findings stay for you to
fix by hand.

## Contents

- [Before you start](#before-you-start)
- [Preview the fixes](#preview-the-fixes)
- [Apply the fixes](#apply-the-fixes)
- [Confirm each fix](#confirm-each-fix)
- [Undo a fix](#undo-a-fix)
- [Fix without a journal](#fix-without-a-journal)
- [Apply unsafe fixes](#apply-unsafe-fixes)
- [What is fixed](#what-is-fixed)
- [Limits](#limits)
- [See also](#see-also)

## Before you start

- Commit or stash your work: **git** is the best way to review and undo a fix. The fix journal described below is a
  second safety net, not a replacement.
- Run the commands from the project, as for `jccs check`.

## Preview the fixes

Print the changes as a unified diff, without writing any file:

```bash
jccs check --fix --diff
```

The output looks like this:

```diff
jccs: 1 file(s) would change; 5 finding(s) >= minor exceeded max_errors 0
--- a/src/main.c
+++ b/src/main.c
@@ -7,14 +7,15 @@

 #include "demo.h"

-int add(int a,int b)
+int add(int a, int b)
 {
-	return a+b;
+    return a + b;
 }

 int main(void)
 {
     int x = add(1, 2);
+
     if (x == 3) {
         return 0;
     }
```

- The first line is a summary on standard error; the diff is on standard output.
- `--diff` writes nothing and creates no fix journal.
- The exit code is the one of the files before fixing: `84` here. A CI job can fail on "files would change".
- Write the diff to a file with `--output fix.diff`. `--diff` cannot be combined with a `--format` other than `text`;
  add `--report json:jccs.json` for a machine-readable report of the files before fixing.

## Apply the fixes

1. Rewrite the files:

   ```bash
   jccs check --fix
   ```

   The output looks like this:

   ```text
   Files analysed: 2  |  Findings: 0 (0 fatal, 0 major, 0 minor, 0 info)  |  To review: 0  |  Hidden: 11 below minor
   Fixed: 5 fix(es) in 1 file(s)
   Result: PASSED (0 finding(s) >= minor within max_errors 0)
   ```

2. Read the report: it describes the files after fixing. The `Fixed` line counts the fixes applied. The exit code
   reflects the findings that remain. The 11 hidden diagnostics are `info` review items, never fixed: add
   `--min-severity info` to show them.

3. Review the change with `git diff`.

Since 2.1.0, `--fix` stores the result of the fixed files in the [result cache](caching.md). Its own verification
never reads the cache. A `jccs check` right after the fix reads the files from the cache instead of analysing them
again. `--fix --diff` stores nothing.

To fix part of the project, name the files or folders, or select rules with `--only`. Put the paths first, because
`--only` reads every value that follows it:

```bash
jccs check src/main.c --fix --only C-G7
```

## Confirm each fix

Since 2.2.0, `--interactive` (`-i`) shows each safe fix and asks before applying it:

```bash
jccs check --fix -i
```

The output looks like this:

```text
src/main.c:10:18 [C-L3] no space before a comma and one space after it
--- a/src/main.c
+++ b/src/main.c
@@ -7,7 +7,7 @@

 #include "utils.h"

-int main(int argc,char **argv)
+int main(int argc, char **argv)
 {
     int sum = add(argc,2);

Apply? [y]es [n]o [a]ll in file [A]ll [q]uit [?]help
```

Each question shows the location, the rule and the message, then the change of this fix alone with 3 lines of
context. The questions go to standard error; the report stays on standard output.

| Answer | Effect                                                         |
|--------|----------------------------------------------------------------|
| `y`    | Apply this fix                                                 |
| `n`    | Skip this fix; its finding stays and it is not asked again     |
| `a`    | Apply this fix and every remaining fix of this file            |
| `A`    | Apply this fix and every remaining fix of every file           |
| `q`    | Stop asking; the fixes accepted so far are written             |
| `?`    | Print the help of the answers                                  |

- **Order:** files in path order, then fixes in their order in the file. A fix that fails the verification alone is
  never asked.
- **New fixes:** after the accepted fixes of a file are applied, the file is checked again, and the fixes that appear
  are asked too.
- **Other input:** any other answer, an empty line included, asks again. The end of input counts as `q`.
- **Journal:** only the accepted fixes are written and saved in the fix journal, so `jccs check --rollback latest`
  undoes them.
- **Stop:** <kbd>Ctrl</kbd>+<kbd>C</kbd> leaves the file being asked unchanged, keeps the files finished before, and
  exits with exit code `130`:

  ```text
  jccs: interrupted: 1 file(s) fixed before Ctrl-C were kept
  ```

`--interactive` needs `--fix` and a terminal on both standard input and standard output. It cannot be combined with
`--diff`, `--ci`, `--stdin`, `--stdin-filelist`, `--rollback`, `--super-silent` or `--extreme-silent` (exit code
`2`).

## Undo a fix

Before it rewrites a file, `jccs check --fix` saves the original in a fix journal under `.JCCS/fix-journal/<id>/`.

1. Restore the files of the latest journal:

   ```bash
   jccs check --rollback latest
   ```

   The output looks like this:

   ```text
   restored src/main.c
   jccs: rollback of 20261203T143319Z-e9e1bd: 1 restored, 0 already original, 0 kept
   ```

2. To restore an older journal, give its ID. List the IDs with `ls .JCCS/fix-journal`, or read the ID of a fix in
   the `--verbose` output of `jccs check --fix`:

   ```bash
   jccs check --rollback 20261203T143319Z-e9e1bd
   ```

A file you edited after the fix is not overwritten: it is reported as `kept (modified since the fix)` and the
rollback exits with exit code `4`. A file already back to its original content is counted as `already original`.

**JCCS** keeps the most recent journals only and deletes the oldest when it writes a new one. `.JCCS/.gitignore`
lists `fix-journal/`, so journals are never committed.

## Fix without a journal

In a throwaway CI workspace, or when **git** is your only safety net, skip the journal:

```bash
jccs check --fix --no-backup
```

> [!CAUTION]
> `--no-backup` writes no fix journal: `jccs check --rollback` cannot undo the run. Only **git** or your own backup
> can bring the original files back.

## Apply unsafe fixes

Since 3.0.0, some checks of the official addons have an **unsafe** fix (`fix = unsafe` in the rule file): it changes
tokens, for example `python:split_imports` splits `import os, sys` and `cpp:use_nullptr` replaces `NULL`. `--fix` alone
never applies them. Add `--unsafe-fixes` to apply them too, and preview them first with `--diff`:

```bash
jccs check --fix --unsafe-fixes --diff
```

```text
jccs: 1 file(s) would change; 1 finding(s) >= minor exceeded max_errors 0
--- a/greet.py
+++ b/greet.py
@@ -1,4 +1,5 @@
 """Greeting."""
-import os, sys
+import os
+import sys

 print(os.sep, sys.argv)
```

Then apply them. The summary counts the unsafe fixes apart:

```bash
jccs check --fix --unsafe-fixes
```

```text
Addons: python 1.0.0

Files analysed: 1  |  Findings: 0 (0 fatal, 0 major, 0 minor, 0 info)  |  To review: 0  |  Hidden: 4 below minor
Fixed: 1 fix(es) in 1 file(s), 1 unsafe
Result: PASSED (0 finding(s) >= minor within max_errors 0)
```

An unsafe fix goes through the same journal and rollback as a safe one. Its check is weaker: the tokens may change,
so **JCCS** only checks that the file has no new parse error and fewer findings for the fixed rule. In the JSON report,
each entry of `fixes` has an `applicability`, and `summary.fixed_unsafe` counts the unsafe ones.

> [!WARNING]
> An unsafe fix can change what the program does. Review the diff before you apply it, and commit first.

## What is fixed

`--fix` applies safe fixes only: they change whitespace and layout, never the tokens of the program. The unsafe fixes
of the addons need `--unsafe-fixes` ([Apply unsafe fixes](#apply-unsafe-fixes)).

| Rule                     | What the fix does                                                        |
|--------------------------|--------------------------------------------------------------------------|
| `C-G7`                   | Removes trailing spaces                                                  |
| `C-G8`, `C-A3`           | Removes leading and trailing blank lines, adds the final line break      |
| `C-G6`                   | Converts CRLF line endings to LF                                         |
| `C-L2`, `C-G3`           | Indents with spaces, rounds the indentation, indents preprocessor lines  |
| `C-L3`, `C-V3`           | Fixes spaces around operators, commas, keywords and pointer asterisks    |
| `C-L4`                   | Moves braces to the expected line                                        |
| `C-L6`, `C-G2`           | Adds or removes blank lines (after declarations, between functions)      |

The **Safe fix** column of the [rules reference](../reference/rules/epitech/README.md#all-rules) is the up-to-date
list; each ruleset has its own page. For one rule, `jccs rule --show <rule>` prints `fix: <kind>` next to each fixable
check.

Never fixed: names (variables, functions, files), function length and parameters, headers, include guards,
anything that changes the code, and review items. Fix them by hand.

## Limits

- **Rejected fixes:** **JCCS** checks every fix before writing it. A fix that would change the code or break the
  parse is dropped and reported as an `info` diagnostic `jccs/fix-rejected`, which never fails the run.
- **Passes:** one fix can expose another, so **JCCS** fixes in several passes up to a fixed limit. The `--verbose`
  output says when the limit was reached; run `jccs check --fix` again.
- **Side effects:** a fix is checked against its own rule only. Moving braces (`C-L4`) can make a function longer
  than `C-F4` allows: run `jccs check` after fixing.
- **Files not rewritten:** symbolic links, files outside the project root and files changed during the run are left
  as they are. Each one is reported on standard error, and the run exits with exit code `4`.
- **Standard input:** `--stdin` content cannot be rewritten; use `jccs check --stdin --fix --diff`.
- **CI:** with `--ci`, `--fix` prints a notice, since it rewrites files in the CI workspace.

## See also

- [Safe fixes](../concepts/safe-fixes.md): why a safe fix never changes what the program does
- [First fix](../getting-started/first-fix.md): the same steps on a sample project, as a tutorial
- [Choose a report](reports.md): reports and exit codes after fixing
- [`jccs check`](../reference/cli/check.md#--fix): exact syntax of `--fix`, `--diff`, `--interactive`, `--no-backup`,
  `--unsafe-fixes`, `--rollback`
