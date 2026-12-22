# First fix

[Documentation](../README.md) › [Getting started](README.md) › First fix

Let **JCCS** correct the layout findings of the sample project, undo the change, apply it again, then fix the last
finding by hand. This tutorial continues [First check](first-check.md): run it from the root of `my-project`.

## Contents

- [Preview the fixes](#preview-the-fixes)
- [Apply the fixes](#apply-the-fixes)
- [Undo the fixes](#undo-the-fixes)
- [Fix the rest by hand](#fix-the-rest-by-hand)
- [What JCCS fixes](#what-jccs-fixes)
- [See also](#see-also)

## Preview the fixes

1. Print the changes **JCCS** would make, without writing any file:

   ```bash
   jccs check --fix --diff
   ```

   The output looks like this:

   ```diff
   --- a/src/add.c
   +++ b/src/add.c
   @@ -9,5 +9,5 @@

    int add(int a, int b)
    {
   -    return a+b;
   +    return a + b;
    }
   --- a/src/main.c
   +++ b/src/main.c
   @@ -8,7 +8,8 @@
    #include <stdio.h>
    #include "my.h"

   -int main(void) {
   +int main(void)
   +{
        int myResult = add(2, 3);

        printf("%d\n", myResult);
   jccs: 2 file(s) would change; 3 finding(s) >= minor exceeded max_errors 0
   ```

2. Read the diff. Each file has its own section: lines starting with `-` are removed, lines starting with `+` are
   added. The last line is a summary, printed on standard error. The fixes correct rule `C-L3` in `src/add.c` and
   rule `C-L4` in `src/main.c`. Rule `C-V1` (`myResult`) is not in the diff.

The files are unchanged, so the exit code is still `84`.

## Apply the fixes

1. Apply the same fixes to the files:

   ```bash
   jccs check --fix
   ```

   The output is:

   ```text
   src/main.c
     13:9     minor  C-V1:snake_case  variable name 'myResult' is not in snake_case
               int myResult = add(2, 3);
                   ^^^^^^^^

   Findings by rule:
     C-V1     1  Naming identifiers

   Files analysed: 3  |  Findings: 1 (0 fatal, 0 major, 1 minor, 0 info)  |  To review: 0  |  Hidden: 12 below minor
   Fixed: 2 fix(es) in 2 file(s)
   Result: FAILED (1 finding(s) >= minor exceeded max_errors 0)
   ```

2. Read the `Fixed` line: **JCCS** applied 2 fixes in 2 files. The report that follows is the check of the fixed
   files: one finding remains.

Before writing, `jccs check --fix` saves the original files in a fix journal under `.JCCS/fix-journal/`.

## Undo the fixes

1. Restore the files from the latest fix journal:

   ```bash
   jccs check --rollback latest
   ```

   The output looks like this:

   ```text
   restored src/add.c
   restored src/main.c
   jccs: rollback of 20261203T142927Z-cd8185: 2 restored, 0 already original, 0 kept
   ```

   The journal ID differs on your machine. The files are back to their state before the fix. A file you edited
   after the fix is kept as it is and counted in `kept`.

2. Apply the fixes again, this time one by one. `--interactive` (`-i`) shows each fix and asks before applying it:

   ```bash
   jccs check --fix -i
   ```

   The first question looks like this:

   ```text
   src/add.c:12:13 [C-L3] operator '+' must have one space on both sides
   --- a/src/add.c
   +++ b/src/add.c
   @@ -9,5 +9,5 @@

    int add(int a, int b)
    {
   -    return a+b;
   +    return a + b;
    }
   Apply? [y]es [n]o [a]ll in file [A]ll [q]uit [?]help
   ```

3. Type `y` and press <kbd>Enter</kbd>, then do the same for the `C-L4` fix of `src/main.c`. The report that follows
   describes the fixed files, as in [Apply the fixes](#apply-the-fixes): `Fixed: 2 fix(es) in 2 file(s)`, and the
   `C-V1` finding left.

## Fix the rest by hand

`jccs check --fix` does not rename identifiers: that changes the code, not only its layout.
`jccs check --fix --unsafe-fixes` can rename a name that no other file uses, but you review that change yourself:
see [Apply unsafe fixes](../guides/fixing.md#apply-unsafe-fixes). Preview the rename:

```bash
jccs check --fix --unsafe-fixes --diff
```

The output is:

```diff
--- a/src/main.c
+++ b/src/main.c
@@ -10,8 +10,8 @@

 int main(void)
 {
-    int myResult = add(2, 3);
+    int my_result = add(2, 3);

-    printf("%d\n", myResult);
+    printf("%d\n", my_result);
     return 0;
 }
jccs: 1 file(s) would change; 1 finding(s) >= minor exceeded max_errors 0
```

This tutorial renames it by hand instead.

1. Open `src/main.c` and rename `myResult` to `result` on both lines:

   ```diff
   -    int myResult = add(2, 3);
   +    int result = add(2, 3);

   -    printf("%d\n", myResult);
   +    printf("%d\n", result);
   ```

2. Check the project again:

   ```bash
   jccs check --summary-only
   ```

   The output is:

   ```text
   Files analysed: 3  |  Findings: 0 (0 fatal, 0 major, 0 minor, 0 info)  |  To review: 0  |  Hidden: 12 below minor
   Result: PASSED (0 finding(s) >= minor within max_errors 0)
   ```

The project passes, and `jccs check` exits with exit code `0`. The 12 hidden diagnostics are the review items of
[First check](first-check.md#read-the-review-items): run `jccs check --min-severity info` to read them.

## What JCCS fixes

`jccs check --fix` applies safe fixes only. A safe fix changes whitespace and layout, never what the program does:

| Fixed                                            | Not fixed                                         |
|--------------------------------------------------|---------------------------------------------------|
| Spaces around operators and after keywords       | Names of variables, functions and files           |
| Indentation: tabs, depth not a multiple of 4     | Long functions, too many parameters               |
| Brace placement, one statement per line          | Missing file headers and include guards           |
| Trailing spaces, blank lines, final line break   | Review items, except the indentation level ones   |

The **Safe fix** column of the [rules reference](../reference/rules/epitech/README.md#all-rules) tells which rules
have a safe fix. **JCCS** checks each fix before writing it and drops any fix that would change the code.

## See also

- [Fixing guide](../guides/fixing.md): fix selected paths, confirm each fix, skip the journal, roll back an older
  journal
- [Safe fixes](../concepts/safe-fixes.md): how **JCCS** makes sure a fix never changes the program
- [Configuration guide](../guides/configuration.md): adapt the checks to your project
- [`--rollback`](../reference/cli/check.md#--rollback): the exact syntax of the rollback flag
- [Watch a project](../guides/watch.md): check again after every save while you fix by hand
