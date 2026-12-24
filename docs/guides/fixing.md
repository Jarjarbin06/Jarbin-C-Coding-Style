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
jccs: 1 file(s) would change; 4 finding(s) >= minor exceeded max_errors 0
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
   Fixed: 4 fix(es) in 1 file(s)
   Result: PASSED (0 finding(s) >= minor within max_errors 0)
   ```

2. Read the report: it describes the files after fixing. The `Fixed` line counts the fixes applied. The exit code
   reflects the findings that remain. The 11 hidden diagnostics are `info` review items that no fix clears: add
   `--min-severity info` to show them.

3. Review the change with `git diff`.

Since 2.1.0, `--fix` stores the result of the fixed files in the [result cache](caching.md). Its own verification
never reads the cache. A `jccs check` right after the fix reads the files from the cache instead of analysing them
again. `--fix --diff` stores nothing.

Since 3.7.0, `--fix` fixes the files in the worker processes of `--parallel`, as the check does: by default one per
CPU, and one process for a small project. `-p 1` fixes in one process; `jccs ui` always fixes in one process.

Since 3.7.0, the progress line of the check goes on while the fixes run, with the same rules (a terminal stderr only,
not with `-s`, `--ci` or `--interactive`): `Collecting fixes` counts the files whose findings can be fixed while their
fixes are prepared and proved, `Fixing` counts the files with fixes, then the groups of fixes that edit several files,
and `Checking` counts the files checked again after the pass. From the second pass on, each step names its pass; the
last `Collecting fixes` is the one that finds nothing left to fix:

```text
Fixing (pass 2) 12/40 files (30%)
```

Since 3.9.1, the warning printed before a long run counts the cost of fixing too, which follows the size of every file
to analyse:

```text
jccs: warning: 80 files to analyse: this check and its fixes may take about 14 s (estimated from the file sizes and the cost of fixing)
```

See [Check may take a while](../troubleshooting.md#check-may-take-a-while).

To fix part of the project, name the files or folders, or select rules with `--only`. Put the paths first, because
`--only` reads every value that follows it:

```bash
jccs check src/main.c --fix --only C-G7
```

Since 3.9.1, `--fix --changed-lines <git-ref>` fixes only the lines a branch adds or changes: a fix is applied when
its finding is on such a line and all its edits stay in them, in that file. The run makes one pass, since the line
numbers belong to the text before the fixes; run it again for fixes that the first pass exposes. Findings of the
other lines are left as they are, with no `jccs/fix-rejected`:

```bash
jccs check --fix --changed-lines origin/main
```

## Confirm each fix

Since 2.2.0, `--interactive` (`-i`) shows each safe fix and asks before applying it:

```bash
jccs check --fix -i
```

The output looks like this:

In the project of [Preview the fixes](#preview-the-fixes), the first question is:

```text
src/main.c:10:14 [C-L3] no space before a comma and one space after it
--- a/src/main.c
+++ b/src/main.c
@@ -7,7 +7,7 @@

 #include "demo.h"

-int add(int a,int b)
+int add(int a, int b)
 {
 →   return a+b;
 }
Apply? [y]es [n]o [a]ll in file [A]ll [q]uit [?]help
```

Each question shows the location, the rule and the message, then the change of this fix alone with 3 lines of
context; a tab shows as `→`. The questions go to standard error; the report stays on standard output.

| Answer | Effect                                                         |
|--------|----------------------------------------------------------------|
| `y`    | Apply this fix                                                 |
| `n`    | Skip this fix; its finding stays and it is not asked again     |
| `a`    | Apply this fix and every remaining fix of this file            |
| `A`    | Apply this fix and every remaining fix of every file           |
| `q`    | Stop asking; the fixes accepted so far are written             |
| `?`    | Print the help of the answers                                  |

`?` prints:

```text
y: apply this fix
n: skip this fix (its finding stays)
a: apply this fix and every remaining fix of this file
A: apply this fix and every remaining fix of every file
q: stop asking; the fixes accepted so far are written
?: print this help
```

- **Order:** files in path order, then fixes in their order in the file. A fix that fails the verification alone is
  never asked.
- **New fixes:** after the accepted fixes of a file are applied, the file is checked again, and the fixes that appear
  are asked too.
- **Several files:** a fix that also edits other files, such as a rename of a name other files use, is asked once,
  before the other fixes of its file, with one `--- a/<file>` hunk per file. `y` applies it to every file at once; `n`
  leaves every file unchanged.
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
   jccs: rollback of 20261222T084735Z-d2b8b0: 1 restored, 0 already original, 0 kept
   ```

2. To restore an older journal, give its ID. List the IDs with `ls .JCCS/fix-journal`, or read the ID of a fix in
   the `--verbose` output of `jccs check --fix`:

   ```text
   jccs: info: fix journal: 20261222T084735Z-d2b8b0 (undo with: jccs check --rollback 20261222T084735Z-d2b8b0)
   ```

   Then restore it:

   ```bash
   jccs check --rollback 20261222T084735Z-d2b8b0
   ```

A file you edited after the fix is not overwritten: it is reported as `kept (modified since the fix)` and the
rollback exits with exit code `4`. A file already back to its original content is counted as `already original`:

```text
kept src/main.c (modified since the fix)
jccs: rollback of 20261222T084740Z-e13cf9: 0 restored, 0 already original, 1 kept
```

An unknown ID also exits with exit code `4`, and the hint lists the journals:

```text
jccs: error: No fix journal 'nosuch'.
hint: Available journals: 20261222T084740Z-e13cf9, 20261222T084735Z-d2b8b0 (or 'latest').
```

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

In a project where every fix ran with `--no-backup`, `jccs check --rollback latest` stops with exit code `4`:

```text
jccs: error: No fix journal in '/home/user/project/.JCCS/fix-journal'.
hint: Journals are written by check --fix (unless --no-backup).
```

## Apply unsafe fixes

Some checks have an **unsafe** fix (`fix = unsafe` in the rule file): it changes tokens, or writes text that you
must finish. `--fix` alone never applies them. There are two kinds:

- **Code changes** of the official addons (since 3.0.0): for example `python:split_imports` splits `import os, sys`
  and `cpp:use_nullptr` replaces `NULL`. The C rulesets have their own, listed below.
- **Documentation templates** (since 3.4.0): a rule that requires a comment and finds none inserts a template in the
  form its guide asks for. The parts the code decides are filled in (argument names, return value, the condition of an
  `#endif`), and short "Describe ..." sentences stand for the prose you write.

| Rule            | Template inserted                                                                                                                                            |
|-----------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `CGNU-F3`       | Function comment: what it does, each argument in upper case, the return value                                                                                |
| `CGNU-G3`       | File header: the file name, then its purpose, or what the program is for                                                                                     |
| `CGNU-G6`       | Comment saying what a static or global variable holds                                                                                                        |
| `CGNU-G7`       | Condition of an `#else` or `#endif` (of the last `#elif` in a chain), such as `#endif /* not FOO */`                                                         |
| `CLINUX-F6`     | Kernel-doc comment of an exported function: `name() -`, `@argument:` and `Return:`; a `/* */` comment already before it becomes `/** name() - <its text> */` |
| `C-G1`          | Epitech header of a C file or Makefile: year, project name, "Describe ..." description                                                                       |
| Official addons | Rules requiring documentation in the official addons (Python, C++, TypeScript) insert a template                                                             |

The templates change comments only: **JCCS** refuses one that would change anything else, and never adds a second
comment where one already stands.

Since 3.7.0, the fix review of `jccs ui` lists the unsafe fixes too when **Include unsafe fixes** is checked, each one
skipped until you accept it: see [Fix files](ui.md#fix-files). In the Python addon, renaming a parameter of a public
function (`PYPEP8-N803`) also renames the keyword arguments of its calls in the other files of the project.

Since 3.5.0, an unsafe fix also removes the inline suppression directives that suppress nothing
(`jccs/unused-suppression`): see [Remove unused directives](suppressing-findings.md#remove-unused-directives). No fix
runs on a suppressed finding, and a fix that would change or move a directive is refused.

The code changes of the C rulesets each prove their own edit before **JCCS** proposes it: the proof named in the
table must hold on the fixed file, or the fix is left out. A case the fix cannot prove is left for you.

| Rule                                      | What the fix does                                                                                 | Left alone                                                         |
|-------------------------------------------|---------------------------------------------------------------------------------------------------|--------------------------------------------------------------------|
| `C-F6`                                    | Writes `void` in an empty parameter list: `f()` becomes `f(void)`                                 | A comment between the parentheses, a name defined as a macro       |
| `C-H2`, `language_extensions`             | Adds an include guard to a header, in place of `#pragma once` if there is one                     | A partial guard, CRLF line endings, a guard name already in use    |
| `C-F2`, `C-V1`, `CGNU-V8`, `CLINUX-V2`    | Renames a name to the case of its check, at its declaration and every use, in every file          | A library name, a name in a string or a macro, a file JCCS skips   |
| `C-L5`, `CGNU-L7`, `CLINUX-L5`            | Splits `int *a, b = 2;` into `int *a;` and `int b = 2;`, one per line                             | A `struct { ... }` body, a `typedef`, a `for` header, a comment    |
| `CLINUX-C2`                               | Removes the braces around one simple statement, adds them where a branch needs them               | A macro call (macros of every project file), a comment             |
| `CGNU-C1` `nested_if_else`                | Puts braces, on their own lines, around an if-else nested in another if                           | A comment or a directive in the way                                |
| `CLINUX-F5` `extern`                      | Removes `extern` from a function prototype                                                        | A declaration that also declares a variable                        |
| `CLINUX-A1` `cast`                        | Removes the cast before `kmalloc` and the other allocators                                        | A cast whose result is dereferenced or accessed                    |
| `CLINUX-H1` `constant_parentheses`        | Wraps the body of a macro in parentheses: `#define SIZE (4 \| 3)`                                 | A type, a comma, a string, `#` or `##`, an attribute               |
| `CLINUX-H2` `endif_comment`               | Notes the condition after a long `#endif`: `#endif /* CONFIG_FOO */`, the last `#elif` in a chain | A directive continued over several lines                           |
| `CGNU-G7` `sense`                         | Rewrites `#endif /* foo */` as `#endif /* not foo */` when the sense is wrong                     | A comment that says more than the condition                        |
| `CGNU-G5` `two_spaces`, `capital_letter`  | Puts two spaces after a sentence, a capital letter at its start                                   | Abbreviations, version numbers, commented-out code                 |
| `CGNU-G3` `file_name`                     | Writes the file name at the start of the header: `/* b.c -- Helpers.  */`                         | An empty header, a header of several lines that gets too long      |
| `CLINUX-F6` `multi_line`                  | Rewrites a long comment as `/*`, one ` * text` per line, then ` */`                               | Code on the line of the comment, ASCII art, a line past 80 columns |
| `CLINUX-G4`                               | Deletes an editor modeline: its line, or the whole comment when it holds nothing else             | A modeline that shares its line with other text                    |
| `C-L4`, `CLINUX-L3` `closing`             | Joins `}` and its `else` across a `//` comment, moved after the keyword: `} else { // c`          | A comment on the line of the keyword                               |
| `C-A4`                                    | Writes `static` before a function or global variable that no other file uses                      | A name another file mentions, `main`, a name in a string           |
| `C-A1`                                    | Writes `const` after the type of a read-only pointer parameter, in every prototype of the project | A prototype of another type, a function used as a pointer          |
| `C-L1`, `CGNU-C2` assignment              | Moves `x = f()` out of an `if` condition, before the `if`                                         | `while`, `else if`, an assignment after `&&` or `\|\|`             |
| `C-L5` `beginning_of_function`            | Moves a declaration to the top of the body; its initializer stays as `x = value;`                 | `const`, `static`, a list initializer, a VLA, a shadowed name      |
| `CLINUX-L2` `comma_statements`            | Splits `a = 1, b = 2;` into one statement per line                                                | An unbraced body, a comment inside                                 |
| `CLINUX-F5` `parameter_names`             | Names the unnamed parameters of a prototype as its definition does                                | No single definition, a different type, a macro name               |
| `CLINUX-A1` `structure_name`              | Writes `sizeof(*p)` for `sizeof(struct foo)` when the result goes to `p`                          | A cast around the call, another pointer type                       |
| `CLINUX-A2` `array_size`                  | Writes `ARRAY_SIZE(a)` for `sizeof(a) / sizeof(a[0])`                                             | A pointer, a file that does not include the macro                  |
| `CLINUX-V5` `integer_value`               | Writes `true` or `false` for the `1` or `0` given to a `bool`                                     | A file without `<stdbool.h>` or `<linux/types.h>`                  |
| `CLINUX-G3`                               | Moves `EXPORT_SYMBOL(name);` to the line after the function's `}`                                 | An export inside `#ifdef`, a comment on its line                   |
| `CLINUX-H1` `parameter_parentheses`       | Wraps the parameter uses of a macro: `#define square(x) ((x) * (x))`                              | A parameter used as a type, next to `##`, or called                |
| `CLINUX-H1` `multiple_statements`         | Wraps the statements of a macro in `do { ... } while (0)`                                         | A use in an expression, a declaration, `break`                     |
| `C-C2` `unused_value`                     | Writes `c ? a() : b();` as `if (c)` `a();` `else` `b();`, leaving out an arm that is a literal    | A nested ternary, a comma, a statement over several lines          |
| `C-L1` `logic_statement`                  | Writes `ok && run();` as `if (ok)` `run();`, and `a \|\| b();` as `if (!(a))` `b();`              | Several logical operators in a chain, a comment inside             |
| `C-L1`, `CLINUX-L2` `several_assignments` | Splits `a = b = 0;` into `b = 0;` then `a = b;`                                                   | Names of different types, `volatile`, fields, `+=`, a declaration  |
| `CGNU-G8`, `CGNU-L6`                      | Moves a function or extern declaration before the first function definition, above its comment    | A comment on it, a type or a directive between, a name clash       |
| `CGNU-V6`                                 | Declares the tag alone: `struct s { ... };` then `struct s x;` or `typedef struct s s_t;`         | An anonymous structure, a comment before the variable names        |
| `C-F8`                                    | Moves a comment of a function body above the function, after the function comment                 | A comment after code, commented-out code, a comment in a directive |
| `CLINUX-A1` `array`                       | Writes `kzalloc_objs(*p, n, g)` for `kzalloc(n * sizeof(*p), g)`, and `kmalloc_objs` likewise     | A `sizeof` of a type, three factors, another allocator             |
| `CLINUX-V5` `double_negation`             | Removes the `!!` of a value given to a `bool`                                                     | A `bool` pointer, a value given to another type                    |
| `language_extensions` `keyword`           | Writes `inline`, `restrict`, `const`, `signed`, `volatile` for `__inline__` and the like          | `__attribute__`, a directive, `__alignof__` of an expression       |
| `CGNU-H1`                                 | Writes `#define N 10` as `enum { N = 10 };`                                                       | `10L`, a name tested by `#if`, a header without guard              |
| `CGNU-V3`                                 | Writes the `int` a declaration or a function definition leaves out                                | A K&R definition, a macro call such as `FOO (x);`                  |
| `CGNU-A10`, `CGNU-A16`                    | Removes the final period of a message, writes `'` for the grave accent of `` `%s' ``              | A string continued with a backslash                                |
| `CGNU-A14`                                | Replaces the declaration of a system function with the include of its header                      | A function the table does not know, `f ()`, an `#ifdef` block      |
| `CLINUX-A3` `warn_on_once`                | Writes `WARN_ON_ONCE(` for `WARN_ON(`, `WARN_ONCE(` for `WARN(`                                   | A project macro without its `_ONCE` form                           |
| `CLINUX-F1` `split_string`                | Joins the pieces of a string broken across lines                                                  | A macro between pieces, an escape the next piece extends           |
| `CLINUX-G5`                               | Writes one assembly instruction per string, each but the last ending with `\n\t`                  | A `;` in the template, `"nop" "nop"` without a newline             |

The checks of `C-A1`, `C-A4`, `CLINUX-A1`, `CLINUX-A2`, `CLINUX-A3` `warn_on_once`, `CLINUX-F1` `split_string`,
`CLINUX-H1` `parameter_parentheses`, `CGNU-A10`, `CGNU-A16` and `CGNU-H1` are heuristic: their fixes resolve review
items, so read their diff before you keep it. A fix that moves code or adds lines (`C-C2`, `C-L1`, `C-L5`, `CLINUX-L2`)
is refused when the function would get too long, and a joined string (`CLINUX-F1`) when its line passes 80 columns.
`CGNU-A10`, `CGNU-A16` and `CLINUX-A3` change what the program prints, so tests that compare its output may need an
update.

With the `linux` ruleset:

```bash
jccs check --fix --unsafe-fixes --diff
```

```text
jccs: 1 file(s) would change; 3 finding(s) >= minor exceeded max_errors 0
--- a/count.c
+++ b/count.c
@@ -1,14 +1,14 @@
 // SPDX-License-Identifier: GPL-2.0
 #include <linux/slab.h>

-extern int count_users(int limit);
+int count_users(int limit);

 int count_users(int limit)
 {
-	int total, i;
+	int total;
+	int i;

-	for (i = 0; i < limit; i++) {
+	for (i = 0; i < limit; i++)
 		total += i;
-	}
 	return total;
 }
```

The `C-G1` header (the `epitech` ruleset for C files, the `make` ruleset for Makefiles) is filled in this way:

- **Year:** the current year.
- **Project name:** the name of the project root, the directory that holds `.JCCS/`. When the project has no
  directory (a project built in memory, such as the examples of a rule), the name is `project_name`.
- **Description:** `Describe the purpose of <file name>.`

A file whose first comment holds `EPITECH PROJECT` gets that header rewritten in the valid form: its four-digit year,
project name and description lines are kept, and only the missing parts are filled in. Any other first comment stays,
under a new header. With the `epitech` ruleset in a project whose root is `my_shell/`:

```bash
jccs check --fix --unsafe-fixes --diff
```

```text
jccs: 2 file(s) would change; 2 finding(s) >= minor exceeded max_errors 0
--- a/Makefile
+++ b/Makefile
@@ -1,5 +1,6 @@
 ##
 ## EPITECH PROJECT, 2024
+## my_shell
 ## File description:
 ## Builds the shell.
 ##
--- a/main.c
+++ b/main.c
@@ -1,3 +1,10 @@
+/*
+** EPITECH PROJECT, 2026
+** my_shell
+** File description:
+** Describe the purpose of main.c.
+*/
+
 #include <unistd.h>

 int main(void)
```

Add `--unsafe-fixes` to apply the unsafe fixes, and preview them first with `--diff`:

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
Addons: python 1.4.0

Files analysed: 1  |  Findings: 0 (0 fatal, 0 major, 0 minor, 0 info)  |  To review: 0  |  Hidden: 4 below minor
Fixed: 1 fix(es) in 1 file(s), 1 unsafe
Result: PASSED (0 finding(s) >= minor within max_errors 0)
```

A documentation template works the same way. With the `gnu` ruleset, a function without a comment gets one:

```bash
jccs check --ruleset gnu --fix --unsafe-fixes --diff
```

```text
jccs: 1 file(s) would change; 1 finding(s) >= minor exceeded max_errors 0
--- a/count.c
+++ b/count.c
@@ -2,6 +2,9 @@

 #include <stdio.h>

+/* Describe what count_lines does.
+   STREAM: describe its meaning and any unusual value.
+   Return: describe the meaning of the return value.  */
 int
 count_lines (FILE *stream)
 {
```

A rename changes the declaration and every use of the name. A name of one file is renamed in that file; a name that
other files use or declare (a function, a type, a field, a macro or a global variable of a header) is renamed in
every file of the project at once, as one fix. `main` stays as it is, and so does a name in a string, given to a macro
that turns its argument into a string, or built with `##`. A name other files can see is renamed only in a program
(a file of the project defines `main`): in a library, code outside the project may use it. A function or global
variable needs exactly one definition in the project, so a library function that the project only declares stays.
A name that **JCCS** cannot follow everywhere stays too: a name that a Makefile or a C++ file mentions, or that a
source file under the project root uses although the check does not read it (excluded, ignored by git or skipped).
The new name must not exist yet, in the file or in the project. Since 3.9.1, a name is not renamed either when another
name of the file, a macro or a type name differs from the new name only by case or underscores (`has_e` and `has_E`
would both become `HAS_E`), and a public name stays unless `rename_public = true` is set in
[`[jccs]`](../reference/configuration-file.md#jccs). With the `epitech` ruleset, a name of one file:

```bash
jccs check --fix --unsafe-fixes --diff
```

```text
jccs: 1 file(s) would change; 8 finding(s) >= minor exceeded max_errors 0; Epitech TA limits exceeded (fatal 0/0, major 2/0, minor 6/3)
--- a/main.c
+++ b/main.c
@@ -5,20 +5,20 @@
 ** x
 */

-#define is_aligned(X) (!(X))
+#define IS_ALIGNED(x) (!(x))

-typedef int age;
+typedef int age_t;

-static int countItems(int maxCount)
+static int count_items(int max_count)
 {
-    int myTotal = maxCount;
+    int my_total = max_count;

-    return myTotal;
+    return my_total;
 }

 int main(void)
 {
-    age a = countItems(3);
+    age_t a = count_items(3);

-    return a + is_aligned(4);
+    return a + IS_ALIGNED(4);
 }
```

A tag, a field and a function of a header, renamed in the header and in the two files that use them:

```text
jccs: 3 file(s) would change; 4 finding(s) >= minor exceeded max_errors 0; Epitech TA limits exceeded (fatal 0/0, major 0/0, minor 4/3)
--- a/include/tools.h
+++ b/include/tools.h
@@ -8,10 +8,10 @@
 #ifndef TOOLS_H_
     #define TOOLS_H_

-typedef struct pointData {
-    int posX;
+typedef struct point_data {
+    int pos_x;
 } point_t;

-int getValue(point_t const *point);
+int get_value(point_t const *point);

 #endif /* !TOOLS_H_ */
--- a/src/main.c
+++ b/src/main.c
@@ -9,7 +9,7 @@

 int main(void)
 {
-    struct pointData point = {.posX = 3};
+    struct point_data point = {.pos_x = 3};

-    return getValue(&point);
+    return get_value(&point);
 }
--- a/src/tools.c
+++ b/src/tools.c
@@ -7,7 +7,7 @@

 #include "../include/tools.h"

-int getValue(point_t const *point)
+int get_value(point_t const *point)
 {
-    return point->posX;
+    return point->pos_x;
 }
```

Since 3.7.0, the renames of the names of one header go together in one pass when their edits do not overlap, so one
run renames them all (before, they went one per pass and a run stopped after about 20). A rename whose edits overlap
another one waits for the next pass. The summary counts every file a fix changed: `Fixed: 3 fix(es) in 3 file(s), 3
unsafe` for the three renames above. `--fix --interactive` stops after 5 passes.

The include guard takes its name from the file name (`my_list.h` gives `MY_LIST_H_`), goes after the leading comments,
and indents the directives it encloses, as `C-G3` asks:

```text
--- a/include/my_list.h
+++ b/include/my_list.h
@@ -5,6 +5,9 @@
 ** list
 */

-#include <stddef.h>
+#ifndef MY_LIST_H_
+    #define MY_LIST_H_
+    #include <stddef.h>

 int get_one(void);
+#endif /* !MY_LIST_H_ */
```

Replace each "Describe ..." sentence with your own text before you commit: the check passes as soon as the comment
is there, and only you know what the function does.

An unsafe fix goes through the same journal and rollback as a safe one. Its check is weaker: the tokens may change,
so **JCCS** only checks that the file has no new parse error, fewer findings for the fixed rule and no new finding of
another rule that no fix clears. The safe fixes of
the same file keep their own check: with `--unsafe-fixes`, they must still leave the tokens unchanged. In the JSON
report, each entry of `fixes` has an `applicability`, and `summary.fixed_unsafe` counts the unsafe ones.

> [!WARNING]
> An unsafe fix can change what the program does. Review the diff before you apply it, and commit first.

## What is fixed

`--fix` applies safe fixes only: they change whitespace and layout, never the tokens of the program. The unsafe fixes,
documentation templates included, need `--unsafe-fixes` ([Apply unsafe fixes](#apply-unsafe-fixes)). A heuristic
check (a review item) that declares a fix is fixed like any finding, and counted in the `Fixed:` line the same way.

| Rule                            | What the fix does                                                                         |
|---------------------------------|-------------------------------------------------------------------------------------------|
| `C-G7`                          | Removes trailing spaces                                                                   |
| `C-G8`, `C-A3`                  | Removes leading and trailing blank lines, adds the final line break                       |
| `C-G6`                          | Converts CRLF line endings to LF (C files and, with the `make` ruleset, Makefiles)        |
| `C-G6`, `C-H3`                  | Joins a line ended by a backslash to the next one: `#define ADD(a, b) a + b`              |
| `CGNU-L5`                       | Breaks an expression before an operator instead of after it                               |
| `CGNU-C1` `else_if`             | Joins `else` and `if` on one line, the nested statement one level left                    |
| `C-L2`, `C-G3`                  | Indents with spaces (comment bodies too), rounds the indentation, indents directives      |
| `C-L2`, `CGNU-L2`, `CLINUX-L1`  | Re-indents a statement line to its expected level (the `level` review items)              |
| `CLINUX-L1`                     | Indents with tabs: 8 spaces become a tab; alignment spaces stay                           |
| `C-L1`, `CLINUX-L2`             | Puts a second statement, or the statement of a control header or `else`, on its own line  |
| `C-L3`, `C-V3`                  | Fixes spaces around operators, commas, keywords and pointer asterisks                     |
| `CLINUX-L4`                     | Fixes spaces after keywords and around operators, inside parentheses, around `.` and `->` |
| `C-L4`, `CLINUX-L3`, `CGNU-L3`  | Moves braces to the expected line, at the indentation of the ruleset                      |
| `CGNU-F2`, `CGNU-V2`, `CGNU-L1` | Puts function names and braces in column one, indents a `{`, `(` or `[` found there       |
| `C-L6`, `C-G2`                  | Adds or removes blank lines (after declarations, between functions)                       |
| `CGNU-G2`                       | Puts a form feed alone on its line, removes a form feed from a function body              |

A fix that adds or moves a line uses the indentation of the ruleset: 4 spaces per level for `epitech`, one tab for
`linux`, 2 spaces for `gnu`, whose braces of a block are one level in and its body one more:

```c
  if (a)
    {
      a++;
    }
  else
    a--;
```

With the `gnu` ruleset, an expression broken after an operator and an `if` on the line after its `else`:

```bash
jccs check --fix --diff
```

```text
jccs: 1 file(s) would change; 2 finding(s) >= minor exceeded max_errors 0
--- a/play.c
+++ b/play.c
@@ -4,11 +4,10 @@
 int
 play (int foo, int bar)
 {
-  if (foo &&
-      bar)
+  if (foo
+      && bar)
     return 1;
-  else
-    if (bar)
-      return 2;
+  else if (bar)
+    return 2;
   return 0;
 }
```

The **Safe fix** column of the [rules reference](../reference/rules/epitech/README.md#all-rules) is the up-to-date
list; each ruleset has its own page. For one rule, `jccs rule --show <rule>` prints `fix: <kind>` next to each fixable
check.

Never fixed: file names, names used by another file, function length and parameters, the manual review items, and,
without `--unsafe-fixes`, names, include guards, missing comments and the Epitech header. Fix them by hand.

Since 3.10.0, [`jccs format`](formatting.md) applies only the layout fixes of this table, until none applies, and
reports the files it changed rather than the findings. It never joins a line ended by a backslash: that fix removes a
token. Use it in an editor, a hook or a pipeline step that must touch the layout only, and `jccs check --fix` to fix
the findings of a check.

## Limits

- **Rejected fixes:** **JCCS** checks every fix before writing it. A fix that would change the code or break the
  parse is dropped and reported as an `info` diagnostic `jccs/fix-rejected`, which never fails the run. Since 3.9.1,
  a finding whose fixer found no edit it could prove gets one too (`no safe edit could be proved here`), and these
  items follow [`--min-severity`](../reference/cli/check.md#--min-severity) like other `info` items: add
  `--min-severity info` to see them.
- **Passes:** one fix can expose another, so **JCCS** fixes in several passes up to a fixed limit. The `--verbose`
  output says when the limit was reached; run `jccs check --fix` again.
- **Templates:** a documentation template is not inserted when other code shares the line of the item, when the
  item starts a `gnu` file (the header template goes first, and the check counts the header as the comment of
  that item), when a comment of another form already stands before the item (a `//` comment before an exported
  function of the kernel; a `/* */` comment there becomes its kernel-doc comment), for an `#else` or `#endif` of a
  conditional continued over several lines, or when the line would pass the limit of the ruleset (79 columns for
  `gnu`, 80 for `linux`).
- **Epitech header:** a file with CRLF line endings gets its header once `C-G6` has converted them (the next pass of
  the same run), since the header must use LF. A Makefile works the same way since the `make` ruleset converts its
  line endings (`C-G6`). A first comment that is never closed gets no header.
- **Layout fixes:** a fix that moves a line break is refused whole when a comment, a line splice or a directive is in
  the way, such as a `//` comment between a `}` and its `else` (with `--unsafe-fixes`, the comment moves after the
  `else`). A joined line ending in a backslash stays split when the backslash is inside a string or a comment, or
  when the joined line would pass the column limit. A second statement stays on its line after a `case`
  or goto label, inside a one-line block such as `{ a; b; }` (the brace fix splits it first), and when a comment
  stands between the two. A line accepted at several levels (a `case` label), a continuation line and a `linux`
  continuation line aligned on an open parenthesis keep their indentation. A function name stays in place when
  something else than its type stands before it, such as a comment or an attribute macro.
- **Side effects:** a fix is refused when it gives another rule a finding that no fix can clear. A blank line after
  the declarations (`C-L6`) of a function of 20 lines would break `C-F4`, so the finding stays, and `--verbose` says
  why:

  ```text
  jccs: warning: a.c: fix blank_after_declarations rejected: rule jccs:epitech/functions/number_of_lines gets a new finding: 0 finding(s) before, 1 after
  ```

  The same holds for a statement moved to its own line (`C-L1`). `--fix --interactive` applies the same check, and
  with `--unsafe-fixes` it accepts a new finding that an unsafe fix of the run clears.
- **Fixes of several files:** a fix that edits other files is checked file by file and applied whole or not at all:
  when one of its files would break or get a new finding, no file changes, and the `jccs/fix-rejected` message names
  that file (`in src/util.c: ...`). It waits for a pass where no fix of one file changes its files (fixes of several
  files whose edits do not overlap go together, since 3.7.0), and `jccs check --rollback` restores its files all or
  none: when you edited one of them after the fix, the rollback keeps the
  others too, so the project never mixes old and new names:

  ```text
  kept include/tools.h (kept with src/main.c, edited by the same fix)
  kept src/main.c (modified since the fix)
  kept src/tools.c (kept with src/main.c, edited by the same fix)
  jccs: rollback of 20261213T212710Z-0d9fdc: 0 restored, 0 already original, 3 kept
  ```

  Undo your edit, or restore that file from git, then run the rollback again.
- **Files not rewritten:** symbolic links, files outside the project root and files changed during the run are left
  as they are. Each one is reported on standard error, and the run exits with exit code `4`.
- **A link named on the command line:** `jccs check --fix link.c`, where `link.c` points to `real/main.c` in the
  project, checks and fixes `real/main.c`, the file the link points to; the link itself is never rewritten.
- **Standard input:** `--stdin` content cannot be rewritten (exit code `2`); use
  `jccs check --stdin --stdin-filename <path> --fix --diff`.
- **CI:** with `--ci`, `--fix` prints a notice, since it rewrites files in the CI workspace.

## See also

- [Safe fixes](../concepts/safe-fixes.md): why a safe fix never changes what the program does
- [Formatting](formatting.md): apply the layout fixes only, and check the layout in hooks and CI
- [First fix](../getting-started/first-fix.md): the same steps on a sample project, as a tutorial
- [Choose a report](reports.md): reports and exit codes after fixing
- [`jccs check`](../reference/cli/check.md#--fix): exact syntax of `--fix`, `--diff`, `--interactive`, `--no-backup`,
  `--unsafe-fixes`, `--rollback`
