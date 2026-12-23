# jccs-cpp

The official C++ addon of JCCS. It adds the language `cpp`, checked against the C++ Core Guidelines (ruleset `core`,
the default) or the Google C++ Style Guide (ruleset `google`). Its frontend is a hand-written lexer and parser in pure
Python: no compiler, no `libclang`, no native dependency.

## Install

**JCCS** 3.x must be installed first. Install the addon in the same **Python** environment as `jccs`, with the
command of the install method of **JCCS** (`jccs addons` prints the right one):

| Install method of **JCCS** | Command                                                                |
|----------------------------|------------------------------------------------------------------------|
| **pipx**                   | `pipx inject jarbin-c-coding-style jccs-cpp`                           |
| **uv** tool                | `uv tool install --with jccs-cpp jarbin-c-coding-style`                |
| **pip** in a venv          | `<venv>/bin/python -m pip install jccs-cpp`                            |
| Git checkout               | `uv pip install --python <checkout>/.venv/bin/python jccs-cpp`         |
| Unknown                    | `pip install jccs-cpp` in the environment that runs `jccs`             |

From a checkout of the repository, without PyPI, install the folder itself next to the **JCCS** of the checkout:

```sh
uv pip install --python /path/to/Jarbin-C-Coding-Style/.venv/bin/python --no-deps ./addons/jccs-cpp
```

Then check the installed addon:

```sh
jccs addons --check cpp
```

```text
Checking addons (jccs.addons entry points):
  cpp  1.1.0  ok
1 addon checked: 1 ok, 0 broken.
```

## Enable it

Start a C++ project from a preset, which enables the addon and writes `.JCCS/jccs.ini`:

```sh
jccs init --preset cpp:core --yes
```

```text
jccs init: /tmp/p5cpp/core
created   .JCCS/
created   .JCCS/jccs.ini                   preset cpp:core
created   .JCCS/rules/
created   .JCCS/.gitignore                 cache/, logs/, fix-journal/, status
kept      .gitignore                       not a git work tree

Next steps:
  Check the project: jccs check
```

Or enable it by hand in an existing project:

```ini
[addons]
enable = cpp
```

## Presets

| Preset       | `[rulesets]`   | `[jccs]`                             | `[files]`          | `[addon:cpp]`   |
|--------------|----------------|--------------------------------------|--------------------|-----------------|
| `cpp:core`   | `cpp = core`   | `languages = cpp`, `fail_on = major` | `*.h = cpp:header` | `standard = 20` |
| `cpp:google` | `cpp = google` | `languages = cpp`, `fail_on = minor` | `*.h = cpp:header` | `standard = 20` |

Both presets are for C++-only projects: `languages = cpp` drops C, so `*.h` files are C++ headers. They set no rule
argument: the conventions of a guide, such as the 80 columns of the Google guide, are the defaults of its rules. Both
honour inline suppression, `NOLINT` forms included (`[suppressions] policy = allow`, `native = all`, `unused = info`):
see [Inline suppression](#inline-suppression).

> [!WARNING]
> **JCCS** 3.0.0 does not copy the `[files]` section of a preset into `.JCCS/jccs.ini`. With `languages = cpp` the
> `*.h` files are C++ anyway; add `[files]` by hand in a project that checks C too.

A first check with `cpp:core`, on a header with `#pragma once` and a source with a `malloc` and a C-style cast:

```text
Addons: cpp 1.1.0

include/shapes.h:1:1: major [CPPCORE-SF8] #pragma once is not standard: use a #define guard
include/shapes.h:8:10: minor [CPPCORE-NL10:methods] method name 'Area' is not snake_case
src/shapes.cpp:5:29: minor [CPPCORE-NL17:braces] brace of the function must be on its own line
src/shapes.cpp:6:17: minor [CPPCORE-ES49] C-style cast to int*: use a named cast
src/shapes.cpp:6:24: major [CPPCORE-R10] call to malloc

Findings by rule:
  CPPCORE-ES49     1  If you must use a cast, use a named cast
  CPPCORE-NL10     1  Underscore style names
  CPPCORE-NL17     1  K&R-derived layout
  CPPCORE-R10      1  Avoid malloc() and free()
  CPPCORE-SF8      1  Use #include guards for all header files

Files analysed: 2  |  Findings: 5 (0 fatal, 2 major, 3 minor, 0 info)  |  To review: 0  |  Hidden: 15 below minor
Result: FAILED (2 finding(s) >= major exceeded max_errors 0)
```

The same files with `cpp:google`:

```text
Addons: cpp 1.1.0
Rulesets: cpp=google

include/shapes.h:1:1: major [CPPGOOGLE-H1] #pragma once is not standard: use a #define guard
src/shapes.cpp:1:1: minor [CPPGOOGLE-N1:source_suffix] C++ source file 'src/shapes.cpp' must end in .cc
src/shapes.cpp:6:7: minor [CPPGOOGLE-L7:attach] '*' or '&' of 'buffer' must be attached to the type
src/shapes.cpp:6:17: minor [CPPGOOGLE-X3] C-style cast to int*: use a named cast
include/shapes.h:5:7: minor [CPPGOOGLE-C8] Circle does not declare which copy and move operations it supports (to review)

Findings by rule:
  CPPGOOGLE-H1     1  The #define guard
  CPPGOOGLE-L7     1  Pointer and reference layout
  CPPGOOGLE-N1     1  File names
  CPPGOOGLE-X3     1  Casting

Files analysed: 2  |  Findings: 4 (0 fatal, 1 major, 3 minor, 0 info)  |  To review: 1  |  Hidden: 7 below minor
Result: FAILED (4 finding(s) >= minor exceeded max_errors 0)
```

### A mixed C and C++ project

The presets drop C. A project with both languages keeps the default `languages` and maps only its C++ headers:

```ini
[addons]
enable = cpp

[files]
cpp/**/*.h = cpp:header
```

## Rulesets

Each ruleset holds only the rules its guide states, each citing its section. The reference pages are generated from
the rule files: [`core`](docs/rules/core/README.md) and [`google`](docs/rules/google/README.md).

| Ruleset  | Guide                  | Prefix       | Default | Rules | Categories                                                                                                       |
|----------|------------------------|--------------|---------|------:|------------------------------------------------------------------------------------------------------------------|
| `core`   | C++ Core Guidelines    | `CPPCORE-`   | Yes     |    74 | naming and layout, source files, expressions, classes, enumerations, resources, functions, interfaces, templates |
| `google` | Google C++ Style Guide | `CPPGOOGLE-` | No      |    70 | header files, scoping, classes, functions, other features, naming, comments, formatting                          |

- **`core`:** codes are `CPPCORE-` and the guideline ID (`CPPCORE-ES49` for ES.49); the guideline ID is an alias when the
  rule checks exactly the guideline. Types and concepts are CamelCase (NL.17 allows it), every other name snake_case
  (NL.10); the naming rules take other styles as arguments.
- **`google`:** codes are `CPPGOOGLE-`, the chapter letter and a number (`CPPGOOGLE-L1`: line length, 80 columns).
- Codes are `<LANGUAGE><RULESET>-<ID>`: the prefix names the language and the set, so codes of two sets never clash.
- `jccs explain <code>` links each rule to its row in the rule table of its set (`docs_url` of the manifest, `{set}` and `{code}` placeholders; each row carries an `id` anchor named after the code).
- Choose the set of a project with `[rulesets] cpp = google`, or for one run with `jccs check --ruleset google`.

### Combine rules of both sets

A project follows one set and adds rules of the other with `[rules] enable`, by code or qualified ID:

```ini
[rulesets]
cpp = core

[rules]
# Google's 80-column limit and its file names, on top of the Core Guidelines.
enable = CPPGOOGLE-L1, CPPGOOGLE-N1
```

Tune a rule of either set with `[rule:<code>]` and its arguments (`jccs explain <code>` lists them).

## Inline suppression

From **JCCS** 3.5.0, a comment in a C++ file can suppress a finding on its line, the next line or a block. The JCCS
form works in `//` and `/* */` comments and names codes or aliases, with a reason:

```cpp
int* other = NULL;  // jccs: ignore[CPPCORE-ES47] -- C API
```

The addon also honours the **clang-tidy** forms a project already writes for clang-tidy (tool `clang-tidy`, case
sensitive):

| Form                                                 | Suppresses                                                   |
|------------------------------------------------------|--------------------------------------------------------------|
| `// NOLINT(<checks>)`                                | Findings of its line                                         |
| `// NOLINTNEXTLINE(<checks>)`                        | Findings of the next physical line                           |
| `// NOLINTBEGIN(<checks>)`, `// NOLINTEND(<checks>)` | Findings of the lines between them; the end repeats the list |

- **Checks:** a clang-tidy check counts only when it tests the statement of a rule of the addon
  (`cppcoreguidelines-avoid-goto` is `CPPCORE-ES76`, `google-readability-casting` is `CPPGOOGLE-X3`,
  `modernize-use-nullptr` is `CPPCORE-ES47` with `core` and `CPPGOOGLE-X8` with `google`). Codes and aliases work in
  the list too: `// NOLINT(CPPGOOGLE-X8)`, `// NOLINT(ES.76)`. The mapped checks are `CLANG_TIDY_NAMES` in
  [`jccs_cpp/constants.py`](jccs_cpp/constants.py).
- **Other checks:** a check with no rule, such as `cppcoreguidelines-owning-memory`, belongs to clang-tidy and is
  skipped silently. Globs (`NOLINT(google-*)`) are not expanded: they are skipped too.
- **Wrapped lists:** a check list wrapped over several lines of one `/* */` comment is read whole.
- **Bare forms:** `NOLINT`, `NOLINTNEXTLINE` and `NOLINTBEGIN` without a list are never honoured, and are reported as
  `jccs/ignored-suppression`, like a `NOLINTBEGIN` that is never closed.
- **Choice:** both presets set `[suppressions] policy = allow` and `native = all`; `native = none` honours the JCCS
  form only.

```ini
[suppressions]
# Honour // jccs: ignore[...] only, not NOLINT.
native = none
```

A check with `cpp:core` of a file with a `NOLINTNEXTLINE(cppcoreguidelines-no-malloc)` above a `malloc`, the JCCS
form above on a `NULL` and a bare `NOLINT` after a `goto`:

```text
Addons: cpp 1.1.0

src/legacy.cpp:8:26: minor [CPPCORE-ES76] goto statement: use a structured statement instead
src/legacy.cpp:8:41: info [jccs/ignored-suppression] blanket clang-tidy directive (no rule list, or a name for every rule) is never honoured (name each rule it suppresses)

Findings by rule:
  CPPCORE-ES76                 1  Avoid goto
  jccs/ignored-suppression     1  Suppression directive not honoured

Files analysed: 1  |  Findings: 2 (0 fatal, 0 major, 1 minor, 1 info)  |  To review: 0  |  Hidden: 4 below minor
Suppressed: 2 inline (ignored: 1)
Result: PASSED (0 finding(s) >= major within max_errors 0)
```

The directive syntax, the policies and the reports are in the JCCS guide
[Suppressing findings](../../docs/guides/suppressing-findings.md).

## Fixes

`jccs check --fix` applies the safe fixers, which are verified before writing. Most change whitespace only:
`reindent`, `place_braces`, `fix_spacing`, `blank_lines`, `split_statements`, and the `strip_trailing_whitespace` fixer of
**JCCS** (`CPPGOOGLE-L13`, in code and in comments). Three change a token into one the verifier reads as the same:
`punctuation_operator` (`CPPGOOGLE-L8`: `a and not b` becomes `a && !b`), `float_literal` (`CPPGOOGLE-L15`: `1.`
becomes `1.0`, `.5f` becomes `0.5f`, `1.e3` becomes `1.0e3`) and `digit_separators` (`CPPCORE-NL11`, from C++14:
`100000000` becomes `100'000'000`, `0xFFFFFFFF` becomes `0xFFFF'FFFF`; octal literals and user-defined suffixes are
left alone).

When a safe fixer finds no whitespace edit, `--fix --unsafe-fixes` may apply an unsafe fallback, proven on its own:
`reindent` writes a tab inside a comment as a space and a tab inside a string or character literal as `\t`
(`CPPGOOGLE-L3`; raw strings are left alone), and `place_braces` moves a brace that follows a `//` comment of its
header line before the comment (`void f() {  // note`, `CPPGOOGLE-L5`, `CPPCORE-NL17`).

The fixers that change tokens or comments are marked unsafe: `--fix` never applies them, `--fix --unsafe-fixes` does
(preview with `--diff`): `use_nullptr`, `remove_void_parameter` (across lines; beside a comment only `void` goes),
`move_const` (`const` and `volatile`, moved together), `add_include_guard` (a guard, `#if !defined(X)` included, or
`#pragma once` for a check that asks for it; a configuration default such as `#ifndef SIZE` / `#define SIZE 64` is not a
guard), `namespace_comment`, `use_preincrement` (both sides of `i++, j++`), `add_braces`, `sort_includes` (the groups of
`CPPGOOGLE-H4`, a `//` comment line moving with the include below it; the includes on both sides of a conditional block
on predefined macros such as `#ifdef _WIN32` are sorted as one sequence, the block kept in place), `comment_template`,
`convert_comment_style`,
and the code fixers below. Each code fixer proves its own fix before **JCCS** proposes it (the tokens it may remove and
insert, the declarations or values it must keep), and leaves alone a construct split by a macro, a directive or a
comment.

| Fixer                         | Rules                                               | What it writes                                                      |
|-------------------------------|-----------------------------------------------------|---------------------------------------------------------------------|
| `use_nullptr`                 | `CPPCORE-ES47`, `CPPGOOGLE-X8` (`null` and `zero`)  | `nullptr` for `NULL`, and for the `0` the `zero` check reports      |
| `virtual_specifiers`          | `CPPCORE-C128`, `CPPGOOGLE-C4`                      | One of `virtual`, `override`, `final`; ` override` on an override   |
| `add_explicit`                | `CPPCORE-C46`, `CPPGOOGLE-C1`                       | `explicit` before a converting constructor or conversion operator   |
| `named_cast`                  | `CPPCORE-ES49`, `CPPGOOGLE-X3`                      | `static_cast<T>(x)` for `(T)x` and `int(x)`                         |
| `typedef_to_using`            | `CPPGOOGLE-X16`                                     | `using B = A;` for `typedef A B;`, function pointers included       |
| `split_declaration`           | `CPPCORE-NL21`, `CPPGOOGLE-L7` (`pointer_in_multi`) | One declaration per line, specifiers repeated, `int* p` layout      |
| `simplify_condition`          | `CPPCORE-ES87`                                      | `x` for `x == true` and `p != nullptr`, `!x` for `x == false`       |
| `return_parentheses`          | `CPPGOOGLE-L9`                                      | `return x;` for `return (x);`                                       |
| `rename`                      | Naming rules (see below)                            | The name of the rule's style, at every reference in the project     |
| `drop_enum_values`            | `CPPCORE-ENUM8`                                     | `{ kA = 0, kB, kC }` for consecutive explicit values                |
| `order_initializers`          | `CPPCORE-C47`                                       | Member initialisers in declaration order, bases first               |
| `default_member_initializer`  | `CPPCORE-C48`                                       | `int count_{};` for a member a constructor leaves uninitialised     |
| `struct_to_class`             | `CPPCORE-C8`, `CPPGOOGLE-C2`                        | `class`, `public:` before the first members, `public` on the bases  |
| `vexing_parse`                | `CPPCORE-ES23`                                      | `Widget w{};` for `Widget w();`                                     |
| `value_initialize`            | `CPPCORE-ES20`, `CPPGOOGLE-S9`                      | `int a{};` for `int a;`                                             |
| `leading_return_type`         | `CPPGOOGLE-F3`                                      | `int Add(int x)` for `auto Add(int x) -> int`                       |
| `make_smart_pointer`          | `CPPCORE-R22`, `CPPCORE-R23`                        | `std::make_unique<T>(a)`, `std::make_shared<T>()`, `<memory>` added |
| `make_inline`                 | `CPPCORE-SF2`                                       | `inline` before a function or variable a header defines             |
| `add_default_case`            | `CPPGOOGLE-X14` (`default`)                         | `default:` and `break;` at the end of the switch                    |
| `include_form`                | `CPPCORE-SF12`, `CPPGOOGLE-H5`                      | Quotes or angle brackets; `"util/x.h"` for `"../util/x.h"`          |
| `include_own_header`          | `CPPCORE-SF5`                                       | `#include "<own header>"` as the first include                      |
| `add_undef`                   | `CPPGOOGLE-X7` (`undef`)                            | `#undef NAME` after the last use of the macro                       |
| `wrap_comment`                | `CPPGOOGLE-L1` (comment lines)                      | A long `//` line cut into `//` lines at the same indentation        |
| `const_reference_parameter`   | `CPPCORE-F16` (review item)                         | `const std::string& s` in the definition and every declaration      |
| `mark_fallthrough`            | `CPPCORE-ES78`, `CPPGOOGLE-X14` (`fallthrough`)     | `[[fallthrough]];` at the end of the case, from C++17               |
| `virtual_destructor`          | `CPPCORE-C35` (review item)                         | `virtual ~Shape();` in a class with virtual functions               |
| `add_constinit`               | `CPPGOOGLE-S8`                                      | `constinit thread_local int x = 0;`, from C++20                     |
| `member_initializer_list`     | `CPPCORE-C49` (review item)                         | `W(int s) : size_(s) {` for a leading `size_ = s;` of the body      |
| `default_member_initializers` | `CPPCORE-C45`                                       | `C() = default;` and `int count_ = 0;` for `C() : count_(0) {}`     |
| `unnamed_namespace`           | `CPPCORE-SF22` (review item)                        | `namespace {` around `static` declarations, `static` dropped        |
| `range_for`                   | `CPPCORE-ES71` (review item)                        | `for (const auto& value : values)` for an index loop                |
| `move_include`                | `CPPCORE-SF4`                                       | A late `#include` moved into the first include block                |

For example, on a Google project, `jccs check --fix --unsafe-fixes --diff` shows:

```diff
--- a/a.cc
+++ b/a.cc
@@ -1,9 +1,10 @@
-typedef int Number;
+using Number = int;
 
 Number Get(Number value, bool a, bool b) {
-  int x = 1, *q = &x;
-  if (a and not b) {
-    return (value);
+  int x = 1;
+  int* q = &x;
+  if (a && !b) {
+    return value;
   }
-  return *q + int(1.);
+  return *q + static_cast<int>(1.0);
 }
```

Review each unsafe fix before you keep it:

- `simplify_condition`: for an `int`, `x == true` means `x == 1`, while `x` means `x != 0`; a class with its own
  `operator==` (`std::optional<bool>`) may differ too.
- `use_nullptr` on a `zero` finding: the pointer is matched by name in the file, so a non-pointer of the same name in
  another scope gets `nullptr` and no longer compiles.
- `add_explicit` and `named_cast`: a caller that relied on the implicit conversion, or a cast that needed `const_cast`,
  `reinterpret_cast` or a private base, no longer compiles. Neither changes the program silently.
- `virtual_specifiers` matches the base function by name and parameter count: a wrong match no longer compiles.
- `value_initialize` and `default_member_initializer`: an indeterminate value becomes zero. For `CPPGOOGLE-S9`, the
  fix meets the letter of the rule only: moving the declaration to its first use stays your choice.
- `make_smart_pointer`: `make_shared` allocates the object and its control block together (the memory goes with the
  last weak pointer), and the factories value-initialise where `new T` default-initialises.
- `make_inline` chooses the `inline` reading of `CPPCORE-SF2`; moving the definition to a source file is the other.
- `include_form` and `include_own_header`: the compiler searches quoted and angled includes in different directories,
  and an own header may declare names that conflict with the file. **JCCS** verifies a fix on the fixed file alone, so
  a finding that needs the other files of the project (`CPPCORE-SF12` `form`, `CPPGOOGLE-H5`
  `angled_project_header`, `CPPCORE-SF5`) is not cleared by `--fix` yet; `jccs check --diff` lists the fix.
- `const_reference_parameter` edits the declarations of the function in every file of the project (its header
  included) with the definition, as one fix. A body that writes to the parameter in a way the fixer does not see
  (passing it to a function that takes a non-const reference) no longer compiles; a body that changes a global the
  caller passed as the argument now sees the change through the reference: review each fix.
- `mark_fallthrough` writes the fallthrough the code already has: when the finding is a missing `break`, write the
  `break` instead. Review each one.
- `virtual_destructor` adds an entry to the vtable of the class (an ABI change); a class without virtual functions is
  left alone, since making its destructor protected is the other answer.
- `add_constinit` and `member_initializer_list`: a dynamic initialiser of the variable no longer compiles; a member is
  initialised from the expression instead of being default-constructed then assigned, so an `explicit` constructor of
  its type may now be chosen.
- `default_member_initializers` keeps the constructor as `= default`: it may become trivial or `noexcept`.
- `move_include` reads the header before the declarations it followed: a header that needed one of them no longer
  compiles.
- `unnamed_namespace`, `range_for`, `struct_to_class`, `order_initializers`, `drop_enum_values`, `leading_return_type`,
  `vexing_parse`,
  `add_default_case`, `add_undef` and `wrap_comment` keep the meaning of the program (their proofs show it), but
  review the layout they write.

What is left alone: `virtual ... final` without `override`; out-of-class constructors, copy, move and
`std::initializer_list` constructors; a cast to a function type; a typedef of several names, of a class it defines
(`typedef struct {...} X;`) or inside `extern "C"`; a declaration in a `for`, with `auto`, or that defines a class;
`return (x)` in a function whose return type uses `decltype`; an alternative token in `#if` or in the argument of a
macro that may stringify it; a hexadecimal float or a user-defined literal (`1._km`); enumerator values that are not
integer literals; a delegating constructor; a reference, `const`, union or class-type member; a struct inside
`extern "C"`, anonymous, or named by another file of the project; a name called after `Widget w();`; arrays, `auto`
and `extern` declarations; a trailing return type with `decltype`, `(`, `[` or a parameter name, or of a member
defined outside its class; a custom deleter, `new T[n]`, `new T{...}` or a private constructor; a template or
`extern "C"` definition of a header; a switch on an enumeration or whose last case falls through; an include form that
could name another file; a macro used by another macro, in a conditional block or before an `#include`; a comment
after code, with a URL, a code span or code; a by-value parameter the body assigns, increments, reads into (`>>`),
takes the address of, writes through `[]` or changes with a container member (`push_back`, `clear`...), `swap` or
`getline`, of a function that may be virtual, is a template, is overloaded, is used other than by a call, or is
defined as `A::f` without a declaration of it; a project below C++17 (`mark_fallthrough`) or C++20 (`add_constinit`);
a case whose last statement shares its line with the next label; an `extern` or non-`inline` class-scope `thread_local`
declaration, or a project that spells one of the `constinit_macros`; a protected, deleted or missing destructor; an
assignment after another statement of the body, through `this->`, from a call, another member or a braced list, or to a
member a parameter hides; an `explicit`, `constexpr` or out-of-class default constructor, a member that already has a
default member initialiser, an array or a bit-field; a `static` declaration of a header, in a conditional block, in
`extern "C"` or declared again without `static`; an index used other than as `v[i]`, a container used in the loop
body, a `std::vector<bool>`; a late include in a namespace, with a comment, or after a `#define` or a conditional
block; a conditional block whose condition tests a macro a header may define (`#ifdef HAVE_X`) or that holds a
`#define`, for `sort_includes`.

On a core project, `jccs check --fix --unsafe-fixes --diff` shows:

```diff
--- a/stats.cpp
+++ b/stats.cpp
@@ -1,15 +1,17 @@
 #include <string>
+#include <vector>
 
 std::string label;
-#include <vector>
 
-static int calls = 0;
+namespace {
+int calls = 0;
+}
 
 int sum(const std::vector<int>& values)
 {
     int total = 0;
-    for (int i = 0; i < values.size(); ++i) {
-        total += values[i];
+    for (const auto& value : values) {
+        total += value;
     }
     return total + ++calls;
 }
```

`rename` fixes the naming rules: `CPPCORE-NL10`, `NL17B`, `NL9`, `ENUM5`, `NL5` (the type prefix is dropped:
`iCount` becomes `count`) and `CPPGOOGLE-N2` to `N7`. It writes the name in the first style of the check, with its
required prefix or suffix (`count` becomes `count_` for a Google class member, `round_up` becomes `MYPROJECT_ROUND_UP`
with `[addon:cpp] project_name = myproject`), at the declaration and at every reference the file binds to it. On a
core project, `jccs check --fix --unsafe-fixes --diff` shows:

```diff
--- a/src/queue.cpp
+++ b/src/queue.cpp
@@ -1,11 +1,11 @@
-#define max_jobs 8
+#define MAX_JOBS 8
 
 namespace {
 
-int clampSize(int requestedSize)
+int clamp_size(int requested_size)
 {
-    int theResult = requestedSize;
-    return theResult > max_jobs ? max_jobs : theResult;
+    int the_result = requested_size;
+    return the_result > MAX_JOBS ? MAX_JOBS : the_result;
 }
 
 }
```

Where a name is renamed:

- A local variable, a parameter or a template parameter is renamed in its scope (lambda captures included); a member
  name (`p.x`) and a designated initialiser (`.x = 1`) are not references. The parameter names of the other
  declarations of the function keep their spelling.
- A type, a function, a member, an enumerator, a namespace or a global constant of a source file is renamed in the
  whole file when no other file of the project names the old or the new name.
- A macro is renamed from its `#define` to the end of a source file, when nothing names it before, nothing uses it
  after an `#undef`, and no `#include` follows it.
- Otherwise (a name of a header, or a name other files use), the name is renamed in every file of the project that
  names it, as one fix: the header that declares it (or defines the macro), and every file that includes that header.

A project rename shows one hunk per file. With `int clampSize(int requested);` in `include/limits.h`, defined in
`src/limits.cpp` and called in `src/main.cpp`, `jccs check --fix --unsafe-fixes --diff -R CPPCORE-NL10` shows:

```diff
--- a/include/limits.h
+++ b/include/limits.h
@@ -1,3 +1,3 @@
 #pragma once
 
-int clampSize(int requested);
+int clamp_size(int requested);
--- a/src/limits.cpp
+++ b/src/limits.cpp
@@ -1,6 +1,6 @@
 #include "limits.h"
 
-int clampSize(int requested)
+int clamp_size(int requested)
 {
     return requested > 8 ? 8 : requested;
 }
--- a/src/main.cpp
+++ b/src/main.cpp
@@ -2,5 +2,5 @@
 
 int main()
 {
-    return clampSize(3);
+    return clamp_size(3);
 }
```

A project rename proposes nothing when the cross-file index does not hold the identifiers of every C++ file, when any
file already names the new name, when a C file uses the name, when a file names it without including its header (or
the source file reported has no header that declares it), and when, in any of those files, a token of that spelling
may name something else (another kind of entity, a local, a use in a directive). For a function or a method it also
proposes nothing for an override or a method of a class with bases, a call inside a template (the call may be
dependent), and a file with `using namespace` of a namespace outside the project. A macro of a header is renamed only
when the header defines it before any use (not a default of a build flag: `#ifndef SIZE` / `#define SIZE 64`), no
other file defines or `#undef`s it, and no file tests or uses it before including the header. One run applies one
project rename per pass, so a project with many of them may need a second `jccs check --fix --unsafe-fixes`.

The backticked mentions of the old name in the comments of its scope (`` `maxSize` ``, as `comment_template` writes
them) are renamed too. When `comment_template` and `rename` fix the same declaration, the template waits for the next
pass and names the new name (`` // Describe what `kMaxSize` holds ... `` above `const int kMaxSize = 8;`).

`rename` proposes nothing when the new name is a keyword, a reserved name, a macro, a standard library name (`size`,
`begin`, `string`...) or already used in the scope; when another name of the file, a macro of the project or, for a
project rename, a name another project file uses differs from the new name only by case and underscores (`fooBar` and
`FooBar` would both become `foo_bar`); when the name is used in a directive or a macro body, declared again
in a nested scope, used inside a class defined in its scope, or qualified by a scope the file (the project, for a
project rename) does not declare (`lib::name`); for an override, a method of a class with bases, and a member used
inside a template. A name of a header that a file outside the C++ files of the project uses (a C file of the project
included) is never renamed, whatever `rename_public` in `[jccs]` says. A rename cannot see the users of a name outside
the project (a public library API): review it before you keep it.

`split_statements` (`CPPCORE-NL20`) moves each extra statement of a line to a line of its own, at the indentation of
the first statement of the line. It leaves alone a one-line block (`{ a(); b(); }`, whose braces would need their own
fixes), a line that starts with a `case`, `default` or goto label, and macro bodies.

The two comment fixers of the `google` set change comments only, and propose nothing unless the code tokens stay the
same:

- `comment_template` (`CPPGOOGLE-D4`, `D5`, `D6`) writes a comment template above the declaration, above its
  `template<...>` lines and a brace-less `extern "C"`, at its indentation. The code fills in the name, the named
  parameters and whether a value is returned; the `Describe ...` sentences are for you to rewrite. The template uses
  the comment style of the file (`D1`), fits in 80 columns (`L1`), and is not written for the overrides and accessors
  the rule skips:

  ```cpp
  // Describe what `Click` does with `x` and `label`.
  // Describe the value it returns.
  [[nodiscard]] static int Click(int x, const std::string& label = "a");
  ```

- `convert_comment_style` (`CPPGOOGLE-D1`) rewrites `// text` as `/* text */`, or a `/* */` comment as `//` lines
  without its ` * ` decorations. A comment it cannot convert safely (a `//` holding `*/`, code after a block comment
  on its line) is left alone.

`CPPGOOGLE-D3` (licence) has no fix: the guide asks for the licence boilerplate of the project, which a placeholder
cannot stand for. `D4`, `D5` and `D6` are heuristic: **JCCS** reports them as review items, and from **JCCS** 3.4.0 a
review item whose check has a fix is fixed like a finding.

## Contents

| Path                     | What it is                                                                     |
|--------------------------|--------------------------------------------------------------------------------|
| `pyproject.toml`         | Distribution `jccs-cpp`, entry point `cpp = "jccs_cpp.addon:ADDON"`            |
| `jccs_cpp/addon.py`      | The manifest: language, kinds, `NOLINT` forms, rulesets, `[addon:cpp]` keys    |
| `jccs_cpp/constants.py`  | Shared constants: standards, kinds, contexts, `NOLINT` checks, std names       |
| `jccs_cpp/lexer.py`      | Lossless tokenizer, keyword tables per standard                                |
| `jccs_cpp/parser.py`     | Error-tolerant recursive-descent parser                                        |
| `jccs_cpp/nodes.py`      | Node class and its container kinds                                             |
| `jccs_cpp/unit.py`       | Analysis of one file: comment and directive nodes, code contexts               |
| `jccs_cpp/hints.py`      | Lexical pre-pass: type and template names of the project                       |
| `jccs_cpp/facts.py`      | Per-file facts and the cross-file index                                        |
| `jccs_cpp/verifier.py`   | Fix verifiers: whitespace-only and named proofs (safe), `same_code`, renames   |
| `jccs_cpp/scopes.py`     | Scope resolver: the tokens a rename edits                                      |
| `jccs_cpp/naming.py`     | Naming adapter: the new name of a rename, in the style of its check            |
| `jccs_cpp/frontend.py`   | `CppFrontend`: the hooks JCCS calls                                            |
| `jccs_cpp/settings.py`   | Readers of the `[addon:cpp]` keys                                              |
| `jccs_cpp/errors.py`     | `CppSettingsError`, `CppArgumentError` (`cpp:E0001`, `E0002`), `ParseFailure`  |
| `jccs_cpp/selftest.py`   | Self-test cases run by `jccs addons --test cpp`                                |
| `jccs_cpp/primitives/`   | The `cpp:` primitives, shared by both rulesets                                 |
| `jccs_cpp/fixers/`       | The fixers (whitespace and proven token fixers are safe, the others unsafe)    |
| `jccs_cpp/rulesets/`     | Rulesets `core` (`CPPCORE-`, default) and `google` (`CPPGOOGLE-`)                       |
| `jccs_cpp/presets/`      | Presets `cpp:core` and `cpp:google`                                            |
| `docs/rules/`            | Rule reference pages, generated by `scripts/generate_docs.py`                  |
| `scripts/`               | `generate_docs.py`: writes or checks (`--check`) the rule pages                |
| `tests/`                 | The addon's own JarTest suite, built on `jccs_api.testing`                     |

The addon imports `jccs_api` only, never `sources`.

## Files

| Kind         | Files                                                      |
|--------------|------------------------------------------------------------|
| `cpp:source` | `*.cpp`, `*.cc`, `*.cxx`, `*.c++`                          |
| `cpp:header` | `*.hpp`, `*.hh`, `*.hxx`, `*.h++`, `*.ipp`, `*.tpp`, `*.h` |

**JCCS** checks `*.h` files as C unless the project gives them to C++, with `[files] *.h = cpp:header` or with
`[jccs] languages = cpp`. `*.inl`, `*.C`, `*.H` and module units (`*.cppm`, `*.ixx`, `*.mpp`) are not claimed: map
them in `[files]` when needed.

## Settings

| Key of `[addon:cpp]` | Default                 | Meaning                                                        |
|----------------------|-------------------------|----------------------------------------------------------------|
| `standard`           | `20`                    | C++ standard: `11`, `14`, `17`, `20` or `23`                   |
| `project_name`       | the project folder name | `{PROJECT}` of guard and macro name patterns (upper case)      |

The standard drives the lexer: digit separators from C++14, `<=>` and the C++20 keywords (`concept`, `requires`,
`co_await`...) from C++20; rules that need a newer standard (`std::make_unique`, C++14) are skipped below it. Every
other setting is a rule argument, in `[rule:<code>]`.

A value the addon cannot use stops the run with exit code `3` at the line of the key (`jccs explain cpp:E0001`):

```text
jccs: error: /tmp/p5cpp/bad/.JCCS/jccs.ini:10: [addon:cpp] project_name = '--' gives an empty identifier.
hint: Set project_name in [addon:cpp] to a name with at least one letter or digit, or remove it to use the project directory name.
```

A rule argument combination a primitive cannot use (`style = any` with a `prefix`) is `cpp:E0002`.

## Use it from the repository

```sh
export JCCS_ADDON_PATH=/path/to/Jarbin-C-Coding-Style/addons/jccs-cpp
```

```ini
[jccs]
version = 3

[addons]
enable = cpp

[files]
*.h = cpp:header
```

Then `jccs addons --check cpp` checks the addon and `jccs addons --test cpp` runs its self-test.

## Install it locally

```sh
uv pip install --python /path/to/Jarbin-C-Coding-Style/.venv/bin/python --no-deps ./addons/jccs-cpp
```

## Tests

From this folder, with the environment of JCCS:

```sh
PYTHONPATH=. uv run --project ../.. python -m tests
```

The groups are `CONTRACT`, `UNITS` (frontend, primitives, verifier proofs, fixers, comment fixers with a `jccs check
--fix --unsafe-fixes` run of `bin/jccs` in a scratch project, code fixers with their refused cases, renames (in a scope, a
file and a project) with their scope resolver and naming adapter, robustness, performance), `RUNS` (one realistic
project per set with its expected findings, presets, safe fixes with verifier and idempotence, corpus, a cold run of
about 10k lines under 3 s, the best of 3 cold runs) and `DOCS`. The real-world corpus test (CPP-23) is skipped: it needs the network.

In the JCCS repository, `make tests-addons` runs this suite. Its `DOCS` group fails when the rule pages are out of
date: after a change of a rule file, write them again.

```sh
PYTHONPATH=. uv run --project ../.. python scripts/generate_docs.py
```

## For contributors: the frontend

- The lexer is lossless: joining the tokens gives the file back. It never raises: unterminated literals and comments
  are tokens with `terminated` false.
- The parser reads the tokens outside trivia and directive lines. A region it cannot read becomes an `error` node that
  ends at the next `;` of its level, after a balanced `{...}` block, or before the `}` of the enclosing scope. Nesting
  deeper than 48 levels becomes one `error` node; `else if` chains and prefix operators are read in loops.
- Ambiguities: a statement is a declaration when it can be one (a known type, two adjacent names, `T* p =`); `<` opens
  template arguments after a known template or when a balanced `<...>` is followed by `(`, `::`, `{`, a name, `>`;
  `(T)x` is a cast when `T` is a type keyword or a known type. Known types are the project hints, the standard
  library names of `constants.py` and the template parameters in scope.
- Unknown all-caps macros at namespace or class scope are `macro_invocation` nodes (`TEST(a, b) { ... }` keeps its
  body); before a declaration they are `macro_specifier` nodes, a run of them too (`FMT_NORETURN FMT_API void f();`).
  Before `template`, `namespace`, `using`, `static_assert` or `extern template` (`FMT_EXPORT template <...> class`),
  each one is a `macro_invocation` node followed by the declaration. In a block, macros before a type or specifier
  keyword start a declaration (`FMT_INDETERMINATE auto buf = ...;`). A function-like macro in a template parameter
  list (`FMT_ENABLE_IF(...)`), after `if` (`if FMT_CONSTEXPR20 (...)`) or after a parameter is not read: its region
  is an `error` node.

## For contributors: add a rule to a set

1. Find the exact section of the guide that states the rule; a rule its guide does not state belongs to another set.
2. Reuse a primitive of JCCS or of `jccs_cpp/primitives/` with arguments; add a parameter rather than a primitive.
3. Write `jccs_cpp/rulesets/<set>/<category>/<name>.ini` (schema 4) with `[standard] ref` to the section, at least one
   `good` and one `bad` example (and a `good` example of what a heuristic must not report).
4. Run `jccs addons --test cpp`, the suite, then `scripts/generate_docs.py`, and add a CHANGELOG line.
