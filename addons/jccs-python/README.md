# jccs-python

The official **Python** addon of **JCCS**: the language `python` on the standard `tokenize` and `ast` modules, and
three rulesets that each hold only what their own guide states: **PEP 8**, the **Google Python Style Guide** and
**PEP 257**. It requires **JCCS** 3.5 or later (`jarbin-c-coding-style>=3.5,<4`) and **Python** 3.12 or later.

## Contents

- [Install](#install)
- [Enable](#enable)
- [Language](#language)
- [Rulesets](#rulesets)
- [Presets](#presets)
- [Combine rulesets](#combine-rulesets)
- [Fixes](#fixes)
- [Settings](#settings)
- [Inline suppression](#inline-suppression)
- [Limits](#limits)
- [Develop](#develop)

## Install

**JCCS** never installs an addon. Install `jccs-python` in the same **Python** environment as `jccs`, with the
command of your install method:

| Install method of **JCCS** | Command                                                           |
|----------------------------|-------------------------------------------------------------------|
| **uv** tool                | `uv tool install --with jccs-python jarbin-c-coding-style`        |
| **pip** in a venv          | `<venv>/bin/python -m pip install jccs-python`                    |
| Git checkout               | `uv pip install --python <checkout>/.venv/bin/python jccs-python` |
| Unknown                    | `pip install jccs-python` in the environment that runs `jccs`     |

`jccs addons` prints the command of your install method. Then check that the addon works on your machine:

```sh
jccs addons --test python
```

## Enable

An installed addon is used only by the projects that enable it. The quickest way is a preset, which writes
`[addons] enable = python` with the rest of the configuration:

```sh
jccs init --preset python:pep8 --yes
```

Or enable it by hand in `.JCCS/jccs.ini`:

```ini
[jccs]
version = 3

[addons]
enable = python
```

Every machine that checks the project needs the addon installed, a CI job included.

## Language

| Kind            | Files                                                             |
|-----------------|-------------------------------------------------------------------|
| `python:source` | `*.py`, `*.pyw`, and scripts with a `python` or `python3` shebang |
| `python:stub`   | `*.pyi`                                                           |

Rules about runtime code (docstring presence, `main` guard, function length, mutable defaults) apply to
`python:source` only.

## Rulesets

| Set      | Guide                                                                         | Default | Prefix      | Rules |
|----------|-------------------------------------------------------------------------------|---------|-------------|-------|
| `pep8`   | [PEP 8](https://peps.python.org/pep-0008/), Style Guide for Python Code       | yes     | `PYPEP8-`   | 103   |
| `google` | [Google Python Style Guide](https://google.github.io/styleguide/pyguide.html) | no      | `PYGOOGLE-` | 91    |
| `pep257` | [PEP 257](https://peps.python.org/pep-0257/), Docstring Conventions           | no      | `PYPEP257-` | 23    |

- A code is the language, the ruleset and the rule: `PYPEP8-E501`, `PYGOOGLE-D1`, `PYPEP257-D100`.

- Every rule cites the section of its guide in `[standard] ref`; no ruleset holds a rule of another guide.
- `pep8` checks code lines of 79 characters (`PYPEP8-E501`) and comments and docstrings of 72 (`PYPEP8-W505`); `google`
  checks lines of 80 characters.
- A rule of `pep8` or `pep257` that checks exactly what a **pycodestyle**, **pep8-naming** or **pydocstyle** code
  checks has that code as an alias (`--disable E501`); `google` has no aliases.
- Layout fixes, semicolon removal, compound statement splits and redundant parentheses removal are safe; the other
  code fixes and the docstring templates are unsafe ([Fixes](#fixes)).

The rule reference, generated from the rule files, is in [docs/rules](docs/rules/README.md). The documentation link of
a rule (`jccs explain`, SARIF `helpUri`) opens its row in the page of its ruleset, `docs/rules/<set>/README.md#<code>`.

## Presets

| Preset           | Ruleset  | Fails on | Notes                                                                                   |
|------------------|----------|----------|-----------------------------------------------------------------------------------------|
| `python:pep8`    | `pep8`   | `minor`  | `max_errors = 0`                                                                        |
| `python:google`  | `google` | `minor`  | `max_errors = 0`                                                                        |
| `python:pep257`  | `pep257` | `minor`  | `max_errors = 0`; docstrings only                                                       |
| `python:relaxed` | `pep8`   | `major`  | Built on `python:pep8`; code lines of 99 characters, as PEP 8 allows a team that agrees |

Every preset sets `[jccs] languages = python` and selects one ruleset: no preset mixes two guides. In a scratch
project with one file, `app.py`:

```sh
jccs init --preset python:pep8 --yes
jccs check
```

```text
Addons: python 1.2.0

app.py:1:1: minor [PYPEP8-P801] missing docstring in public module 'app.py'
app.py:2:1: minor [PYPEP8-E302] expected 2 blank lines, found 0
app.py:2:1: minor [PYPEP8-P801] missing docstring in public function 'f'
app.py:3:80: minor [PYPEP8-E501] line too long (101 > 79 characters)

Findings by rule:
  PYPEP8-P801     2  Docstrings for public items
  PYPEP8-E302     1  Two blank lines around top-level definitions
  PYPEP8-E501     1  Code lines of 79 characters
```

With `python:relaxed`, the same findings are reported, and the run passes:

```text
Files analysed: 1  |  Findings: 4 (0 fatal, 0 major, 4 minor, 0 info)  |  To review: 0  |  Hidden: 9 below minor
Result: PASSED (0 finding(s) >= major within max_errors 0)
```

## Combine rulesets

A project selects one ruleset per language, and adds the rules of another one by name. To check **PEP 8** and the
docstrings of **PEP 257**, start from `python:pep8` and enable the `pep257` rules in `.JCCS/jccs.ini`:

```ini
[rulesets]
python = pep8

[rules]
enable = python:pep257/*
```

On the same `app.py`, `jccs check` reports both sets:

```text
Findings by rule:
  PYPEP8-P801      2  Docstrings for public items
  PYPEP8-E302      1  Two blank lines around top-level definitions
  PYPEP8-E501      1  Code lines of 79 characters
  PYPEP257-D100     1  Public module docstring
  PYPEP257-D103     1  Public function docstring

Files analysed: 1  |  Findings: 6 (0 fatal, 0 major, 6 minor, 0 info)  |  To review: 0  |  Hidden: 12 below minor
Result: FAILED (6 finding(s) >= minor exceeded max_errors 0)
```

## Fixes

- Layout fixes (whitespace, blank lines, indentation, comments, trailing commas, quotes, semicolons) are safe:
  `jccs check --fix` applies them, each one only when the syntax tree and the comments are unchanged.
  `python:remove_semicolon` puts the statements after a semicolon on their own lines (`PYPEP8-E702`, `PYGOOGLE-L3`);
  a compound statement on one line (`if x: a = 1; b = 2`) is left to `python:split_compound`.
  `python:triple_double_quotes` escapes a final `"` of the text (`'''say "hi"'''` becomes `"""say "hi\""""`), except
  in a raw string and in a docstring, where `PYPEP257-D301` would report the backslash.
- Eight more safe fixes keep the syntax tree, so the verifier proves them like the layout fixes:

| Fix                              | Rules                                        | Change                                                            |
|----------------------------------|----------------------------------------------|-------------------------------------------------------------------|
| `python:split_compound`          | `PYPEP8-E701`, `P401`; `PYGOOGLE-L12`, `L13` | Moves the body after the colon to its own lines, one level deeper |
| `python:remove_redundant_parens` | `PYGOOGLE-L4`                                | Removes the parentheses around a condition, return value or loop  |
| `python:add_trailing_comma`      | `PYPEP8-P502`; `PYGOOGLE-L8`                 | Adds a comma after the last item before a closing bracket         |
| `python:fix_quotes`              | `PYPEP8-P601`, `P602`; `PYGOOGLE-Q3`         | Uses the quote of the file, or the other quote instead of `\'`    |
| `python:parenthesize_tuple`      | `PYPEP8-P501`                                | `x = 1,` becomes `x = (1,)`                                       |
| `python:break_before_operator`   | `PYPEP8-W504`                                | Moves an operator that ends a line inside brackets to the next    |
| `python:backslash_to_parens`     | `PYGOOGLE-L2`                                | Replaces the backslashes of a statement with parentheses          |
| `python:raw_docstring`           | `PYPEP257-D301`                              | Adds the `r` prefix to a docstring whose value stays the same     |

With `python:pep8`, on a `shop.py`:

```sh
jccs check --fix --diff
```

```text
jccs: 1 file(s) would change; 1 finding(s) >= minor exceeded max_errors 0
--- a/shop.py
+++ b/shop.py
@@ -2,8 +2,9 @@
 
 SIZES = [
     'small',
-    'large'
+    'large',
 ]
-label = "medium"
-if label not in SIZES: SIZES.append(label)
-message = 'it\'s open'
+label = 'medium'
+if label not in SIZES:
+    SIZES.append(label)
+message = "it's open"
```

- **What they leave alone:** `python:split_compound` keeps a body that spans several lines, an indentation with tabs,
  and a split that would write a line longer than 79 columns (72 for a docstring) or add a blank-line finding
  (`PYPEP8-E301`, `E303`, for one-line methods in a row). `python:remove_redundant_parens` keeps the parentheses an
  expression needs (`return (x := 1)`, `return (yield)`, `not (a or b)`) and those that span lines.
  `python:fix_quotes` keeps a string inside a replacement field of an f-string delimited by the new quote
  (`f"{d['key']}"`) unless the project targets Python 3.12 or later (`target_version`) and JCCS runs on 3.12 or later,
  and an implicit concatenation with a comment between its strings.
- `python:parenthesize_tuple` wraps the tuple from the token after `=`, `return`, `yield`, `del` or a block colon to
  its comma; it keeps a statement continued with a backslash and a tuple holding a comment. With `python:pep8`, on a
  `prices.py`:

```sh
jccs check --fix --diff
```

```text
jccs: 1 file(s) would change; 0 finding(s) >= minor within max_errors 0
--- a/prices.py
+++ b/prices.py
@@ -1,4 +1,4 @@
 """Prices of the shop."""
-CURRENCIES = 'EUR',
-total = (base_price +
-         shipping)
+CURRENCIES = ('EUR',)
+total = (base_price
+         + shipping)
```

- `python:break_before_operator` moves only the operator and the spaces around it: the indentation of the next line is
  kept, and `python:fix_continuation` re-indents it on a next pass when needed. It keeps a backslash continuation and
  an operator followed by a comment.
- `python:backslash_to_parens` wraps the value of an assignment, a `return` value and the condition of `if`, `elif`,
  `while` and `assert` (`x = a + \` becomes `x = (a +`), and only removes a backslash inside brackets. In a `with`
  statement it wraps the expression of a single context manager, or all the managers (`with (a as b,`) when
  `target_version` is 3.9 or later; below 3.9 a backslash between managers or before `as` is kept. It keeps the other
  statements (`import`, `del`, decorators), a backslash before an `assert` message or in a target, a block body on
  the header line and a statement with a comment.
- `python:raw_docstring` adds the `r` prefix only when every escape of the docstring is invalid (`\d`, `\s`: the
  backslash stays in the value) and writes each `\\` as `\`, so the value is the same; it keeps a docstring with a
  meaningful escape (`\n`, `\t`, `\x41`, `\N{...}`, `\u`, `\'`, a line continuation), a `u` or `b` prefix, and a
  docstring whose raw form would end with a backslash.
- `PYPEP8-P502`, `PYPEP8-P601`, `PYPEP8-W504` and `PYGOOGLE-Q3` are heuristic: their fixes apply to review items.
- `python:split_imports` and `python:compare_singleton` change statements: they are unsafe and need `--unsafe-fixes`.
  `python:compare_singleton` keeps the parentheses an operand needs and puts the singleton on the right
  (`(a or b) == None` becomes `(a or b) is None`, `None != a` becomes `a is not None`).
- `python:docstring_template` is unsafe too: it inserts the docstring a rule finds missing, filled from the code, with
  short placeholders for the prose. It adds no `Args:` entry to a section that documents a name the function does not
  take; when that name is a misspelling of the one parameter missing from the section (at most two edits, `frist`
  for `first`), it renames the entry instead, keeping its stars and description. Each ruleset gets the template of its own guide:

| Ruleset  | Rules                                                   | Template                                                                               |
|----------|---------------------------------------------------------|----------------------------------------------------------------------------------------|
| `pep257` | `PYPEP257-D100`, `D101`, `D102`, `D103`, `D104`, `D107` | One line: `"""Describe area."""`                                                       |
| `pep8`   | `PYPEP8-P801`, `P802` (non-public methods)              | The same one line, within 72 columns                                                   |
| `google` | `PYGOOGLE-D4`, `D6`, `D13`                              | Summary, then `Args:`, `Returns:` or `Yields:`, `Raises:`, `Attributes:` from the code |
| `google` | `PYGOOGLE-D7`, `D8`, `D9`, `D10`, `D14`                 | The missing section or `Args:` entries, inserted into the existing docstring           |

Preview the templates with `--diff`, then apply them. With `python:google`, on a `shapes.py` without docstrings:

```sh
jccs check --fix --unsafe-fixes --diff
```

```text
jccs: 1 file(s) would change; 1 finding(s) >= minor exceeded max_errors 0
--- a/shapes.py
+++ b/shapes.py
@@ -1,4 +1,19 @@
+"""Describe the shapes module."""
+
+
 def area(radius: float, scale=1) -> float:
+    """Describe area.
+
+    Args:
+        radius: Describe radius.
+        scale: Describe scale and its type.
+
+    Returns:
+        Describe the return value.
+
+    Raises:
+        ValueError: Describe when it is raised.
+    """
     if radius < 0:
         raise ValueError("negative radius")
     return 3.14 * radius ** 2 * scale
```

- **Placeholders:** the summary of a function is `Describe <name>.` (imperative, with a period, so `PYPEP257-D400`,
  `D401` and `D402` pass); in a **Google** file whose summaries are descriptive (`Fetches rows.`), it is
  `Describes <name>.` (`PYGOOGLE-D12`). A property gets `The <name>.`, as the **Google** guide documents properties
  like attributes. Modules, packages and classes get `Describe the <name> module.`, `Describe the <name> package.`
  and `Describe <name>.`. When a line would not fit (72 columns for `pep8`, 80 for `google`), a shorter wording is
  used (`Describe the method.`), else no template is proposed.
- **Google sections:** an annotated parameter gets `name: Describe name.`; one without annotation gets
  `name: Describe name and its type.`, since the guide asks for the type in the description then. `*args` and
  `**kwargs` keep their stars, `self` and `cls` are left out. `Returns:` is written only when the function returns a
  value, `Yields:` for a generator, `Raises:` for the exceptions the function raises itself. Entries are indented
  like the other sections of the file (4 spaces otherwise).
- **Placement:** the docstring goes on the line after the `class` or `def` header, decorators and comments kept, and
  the blank lines between the header and the body are removed (`PYPEP257-D201`, `D202`); a blank line follows a
  class docstring (`D204`). A module docstring goes after the leading comments (shebang, license). A missing section
  goes before the next section in the guide's order, else after the previous one; the rest of the docstring is kept
  byte for byte.
- **Body on the header line:** `def f(): return 1` becomes a block: the docstring, then the body one level (4 spaces)
  deeper, one statement per line; a trailing comment stays on the last line. A body that spans several lines is kept.
- **Generators:** a generator that documents `Returns:` gets the header renamed to `Yields:` (`PYGOOGLE-D9`), unless
  it also returns a value.
- **Proof:** the fixer applies its edit to a copy and refuses it unless the syntax tree without docstrings is
  unchanged. It proposes nothing for an `@overload`, a name in `Args:` that is not a parameter (unless it is renamed,
  above), or an inserted text that would hold a backslash.

> [!NOTE]
> Replace every placeholder: the template makes the docstring rules pass, not the docstring useful. The rules
> `PYGOOGLE-D6`, `D8`, `D10` and `D14` are heuristic, so their findings are to review.

- **Comment, docstring and code rewrites:** eleven more unsafe fixes change one comment, one docstring or one
  expression. Each one proves its own edit before it is proposed, or proposes nothing: a comment fix keeps the syntax
  tree and every other comment (`comments_only`); a docstring fix keeps the syntax tree without docstrings
  (`code_dump`) and gives the docstring the value it means to write; a code fix gives the tree of the file with the
  one node replaced (`expected_tree`).

| Fix                               | Rules                                   | Change                                                           |
|-----------------------------------|-----------------------------------------|------------------------------------------------------------------|
| `python:docstring_summary_period` | `PYPEP257-D400`; `PYGOOGLE-D2` (ending) | Ends the summary line with a period                              |
| `python:docstring_summary_mood`   | `PYPEP257-D401`; `PYGOOGLE-D12`         | Rewrites the first verb: `Returns` to `Return`, or the file mood |
| `python:docstring_summary_blank`  | `PYPEP257-D205`; `PYGOOGLE-D3`          | One blank line between the summary and the description           |
| `python:docstring_one_line`       | `PYPEP257-D200`; `PYPEP8-P804`          | Joins a one-line docstring and its quotes on one line            |
| `python:docstring_closing_quotes` | `PYPEP257-D209`; `PYPEP8-P803`          | Moves the closing quotes of a multi-line docstring to their line |
| `python:docstring_reindent`       | `PYPEP257-D207`, `D208`                 | Indents the docstring lines like the opening quotes              |
| `python:docstring_section_indent` | `PYGOOGLE-D11`                          | Indents a section content by the item indent of the file         |
| `python:fix_comment`              | `PYPEP8-E266`                           | `## text` becomes `# text`                                       |
| `python:remove_coding_cookie`     | `PYPEP8-P101`                           | Removes a UTF-8 coding declaration                               |
| `python:explicit_except`          | `PYPEP8-E722`                           | `except:` becomes `except BaseException:`, same meaning          |
| `python:drop_iteration_call`      | `PYGOOGLE-X1`                           | `for k in d.keys():` becomes `for k in d:`, and `.readlines()`   |

With `python:pep257`, on an `area.py`:

```sh
jccs check --fix --unsafe-fixes --diff
```

```text
jccs: 1 file(s) would change; 4 finding(s) >= minor exceeded max_errors 0
--- a/area.py
+++ b/area.py
@@ -2,18 +2,18 @@
 
 
 def area(radius):
-    """Returns the area of a circle"""
+    """Return the area of a circle."""
     return 3.14 * radius ** 2
 
 
 def perimeter(radius):
     """Return the perimeter.
-    The radius is in metres."""
+
+    The radius is in metres.
+    """
     return 2 * 3.14 * radius
 
 
 def volume(radius):
-    """
-    Return the volume.
-    """
+    """Return the volume."""
     return radius ** 3
```

- **What they leave alone:** a summary that continues on the next line, ends with `:`, `,`, `;`, `?`, `!` or a
  backslash, or is a doctest gets no period, and a summary longer than the limit of `PYGOOGLE-D2` is not shortened.
  The mood fix rewrites only the verbs of the mood list, keeps the case of the word, and skips properties, setters and
  `test` functions; in a descriptive file it conjugates the verb (`Apply` becomes `Applies`). The blank line is
  inserted only after a summary that ends with `.`, `?` or `!` (otherwise it wraps); `pep257` also removes the extra
  blank lines, `google` accepts them. A one-line docstring is joined only when the line fits 72 columns (80 for
  `google`) and its text does not end with a quote or a backslash. The closing quotes are not moved for a docstring
  that starts on its `def` line. Every docstring fix skips a docstring made of several strings or whose escapes
  (`\n`, an escaped line break) would change.
- **`python:docstring_reindent`** moves every line after the first by the same number of spaces, so lists and doctests
  keep their relative indentation, and puts closing quotes alone on their line at the indentation of the opening
  ones; it keeps a docstring with a tab in its indentation, a line ending with a backslash, or a last line of text
  that would stay deeper than the quotes. **`python:docstring_section_indent`** fixes only "indented N spaces under its
  header": the content moves to the item indent the file uses (4 when it has none), continuation lines with their
  item; a header not alone on its line, a section without content and an item not written `name: description` stay.
- **`python:fix_comment`** keeps a banner of `#` only, a shebang on line 1 and `#:` comments; with `--unsafe-fixes` it
  also writes an inline `## text` as `# text` (`PYPEP8-E262`, which is safe for whitespace only).
  **`python:remove_coding_cookie`** removes `# -*- coding: utf-8 -*-`, `# coding=utf8` or a Vim
  `fileencoding=utf-8` modeline (any case, `-` or `_`) when nothing else is on the line; it keeps another encoding
  (the decoding would change) and a modeline with other settings.

With `python:pep8`, on a `rates.py`:

```sh
jccs check --fix --unsafe-fixes --diff
```

```text
jccs: 1 file(s) would change; 1 finding(s) >= minor exceeded max_errors 0
--- a/rates.py
+++ b/rates.py
@@ -1,12 +1,12 @@
-# -*- coding: utf-8 -*-
 """Exchange rates."""
 
 
 class Rates:
     """Exchange rates of a day."""
 
-    ## Rates by currency code.
+    # Rates by currency code.
     table = {}
 
     def _scale(self):
+        """Describe _scale."""
         return 100
```

With `python:pep257`, on a `circle.py`:

```sh
jccs check --fix --unsafe-fixes --diff
```

```text
jccs: 1 file(s) would change; 2 finding(s) >= minor exceeded max_errors 0
--- a/circle.py
+++ b/circle.py
@@ -4,9 +4,11 @@
 def area(radius):
     """Return the area of a circle.
 
-        The radius is in metres.
-        """
+    The radius is in metres.
+    """
     return 3.14 * radius ** 2
 
 
-def diameter(radius): return 2 * radius
+def diameter(radius):
+    """Describe diameter."""
+    return 2 * radius
```

- **`python:explicit_except`** is wired in `python:pep8` only: in `python:google`, `PYGOOGLE-E1` reports
  `except BaseException:` too. Authors usually mean `except Exception:`, so review the fix. It is refused when the
  module may rebind `BaseException` (an assignment, an import, `from m import *`).
- **`python:drop_iteration_call`** keeps the parentheses of the receiver (`(a or b).keys()` becomes `(a or b)`) and
  skips `async` comprehensions and a comment inside the call. It changes behaviour when the loop changes the
  dictionary, for a `.keys()` that is not a dictionary's, and for a file read lazily: review it.

- **Imports, optional types and renames:** four more unsafe fixes read the project settings (`target_version`,
  `known_first_party`, `known_third_party`) as the checks do, and prove each edit before it is proposed:

| Fix                        | Rules                                                                                                  | Change                                                          |
|----------------------------|--------------------------------------------------------------------------------------------------------|-----------------------------------------------------------------|
| `python:sort_imports`      | `PYPEP8-P201`; `PYGOOGLE-I5`, `I6`                                                                     | Groups and sorts the imports at the top of the file             |
| `python:explicit_optional` | `PYGOOGLE-T2`                                                                                          | `a: str = None` becomes `a: str \| None = None`                 |
| `python:rename_local`      | `PYPEP8-N803`, `N804`, `N805`, `N806`, `N816`; `PYGOOGLE-N4` (`argument`, `local`, `global`), `N8`     | Renames a variable, a parameter and its callers, or a global    |
| `python:rename_symbol`     | `PYPEP8-N801`, `N802`, `N808`, `N815`, `N818`, `P901`; `PYGOOGLE-N2`, `N3`, `N4` (`class`), `N5`, `E4` | Renames a class, function, constant or private attribute        |

With `python:google` and `target_version = 3.10`, on a `store.py`:

```sh
jccs check --fix --unsafe-fixes --diff
```

```text
jccs: 1 file(s) would change; 3 finding(s) >= minor exceeded max_errors 0
--- a/store.py
+++ b/store.py
@@ -1,14 +1,14 @@
 """Store of prices."""
+import collections
 import sys
-import collections
 
 
 class _Cache:
     """Cache of prices."""
 
-    __items = collections.OrderedDict()
+    _items = collections.OrderedDict()
 
-    def price(self, name: str = None) -> float:
+    def price(self, name: str | None = None) -> float:
         """Return the price of an item.
 
         Args:
@@ -17,5 +17,5 @@
         Returns:
             The price.
         """
-        unitPrice = self.__items.get(name, 0.0)
-        return unitPrice * float(sys.argv[1])
+        unit_price = self._items.get(name, 0.0)
+        return unit_price * float(sys.argv[1])
```

- **`python:sort_imports`** rewrites the imports from the first one to the last one before any other statement:
  `__future__` first, then the groups of the rule, each sorted by full package path ignoring case, one blank line
  between two groups. A comment line right above an import moves with it. It leaves the block alone when code, a
  comment followed by a blank line, or two statements on one line sit between its imports; imports under `try` or
  `if` are never moved. Import order may matter (a module that patches another on import): review it.
- **`python:explicit_optional`** writes `X | None` when `target_version` is 3.10 or later or the module has
  `from __future__ import annotations`, else `Optional[X]` (`typing.Optional` after `import typing`, else with
  `from typing import Optional` added in the standard-library imports, refused when there are none). A string
  annotation is edited inside the string.
- **Renames** stay in the file for a name no other module can import: a private global, module-level class,
  function, constant or type variable (`_name`, or left out of a literal `__all__`); a parameter of a private or nested
  function, a positional-only parameter, or the first parameter of a method (`self`, `cls`), with its keyword arguments
  in the calls of the file; a class attribute only when private, through `self.`, `cls.` and the class name, in a class
  without bases or decorators; a mangled name `__x` becomes `_x` in its class. Every rename is refused when the new
  name is already used in the scope (or the file, for a global) or is a keyword or a builtin, when another name of the
  file differs from the new name only by case and underscores (`fooBar` and `FooBar` would both become `foo_bar`),
  and when the scope uses
  `locals()`, `vars()`, `globals()`, `eval` or `exec`, `nonlocal` of a local, a bare `import` of the name, or a string
  holding it. Each one is proven by the alpha proof: the new syntax tree, with the new name mapped back, is the old
  one, and every use of the old binding now uses the new name.
- **Public names:** a module-level class, function, constant or global of a module inside a package (an
  `__init__.py` beside it), without a leading underscore or listed in `__all__`, is part of the interface of the
  package, and so are the parameters callers may pass by keyword to its public functions and to the public methods
  of its public classes (`__init__` included; the first parameter of a method, positional-only parameters, `*args`
  and `**kwargs` excepted). JCCS does not rename them unless the project sets `rename_public = true` in `[jccs]`: the
  finding stays, for you to rename by hand or to keep (requests: `InvalidHeader` keeps its name under
  `PYPEP8-N818`). A module outside a package, a private name and the parameters of a private function are renamed as
  usual.
- **Project renames:** a public module-level name (a global, class, function, constant or type variable) is renamed
  in its module and in every module of the project that reaches it, as one fix over several files:
  `from m import name` (and the module that re-exports it that way, with its `__all__` entries),
  `from m import name as other` (the local name is kept), an import inside a function, `m.name` through
  `import pkg.m`, `import pkg.m as m`, `from pkg import m` or a package that binds the module under another name,
  relative imports, and the stub `m.pyi`. It is refused when a module of the project star-imports the module, uses the
  module as a value (`getattr(m, ...)`, `f(m)`) or rebinds its name, when a string holds the name or the dotted module
  (`importlib`, a string annotation), when the name is an attribute in its own module, when a Python file that
  mentions it does not parse, when `pyproject.toml` or `setup.cfg` names it (an entry point), when the module is
  declared third party, and on any collision with the new name, a name of a touched file that differs from it only by
  case and underscores included. Each file is proven by the alpha proof. Users outside
  the project (another project importing the package, `getattr` with a computed name) are not seen: review a rename
  of a public API.

With `pkg/shapes.py` and the `main.py` that imports it, in a `pep8` project with `rename_public = true` in `[jccs]`
(without it, only `__all__` is added and both names keep their findings):

```sh
jccs check --fix --unsafe-fixes --diff
```

```text
jccs: 2 file(s) would change; 2 finding(s) >= minor exceeded max_errors 0
--- a/main.py
+++ b/main.py
@@ -1,6 +1,6 @@
 """Main."""
-from pkg.shapes import computeArea, circle_shape
+from pkg.shapes import compute_area, CircleShape
 from pkg import shapes
 
 
-print(computeArea(2), circle_shape(), shapes.computeArea(1))
+print(compute_area(2), CircleShape(), shapes.compute_area(1))
--- a/pkg/shapes.py
+++ b/pkg/shapes.py
@@ -1,10 +1,13 @@
 """Shapes."""
 
 
-def computeArea(radius):
+__all__ = ["CircleShape", "compute_area"]
+
+
+def compute_area(radius):
     """Return the area."""
     return 3.14 * radius ** 2
 
 
-class circle_shape:
+class CircleShape:
     """A circle."""
```

- **Expressions, functions and imports:** eleven more unsafe fixes rewrite one expression, one function or one import,
  and `python:compare_singleton` also drops an identity test on `True` or `False`. Each one gives the syntax tree of
  the file with the planned change (`expected_tree`), or proposes nothing:

| Fix                           | Rules                         | Change                                                               |
|-------------------------------|-------------------------------|----------------------------------------------------------------------|
| `python:compare_singleton`    | `PYPEP8-P1001`                | `x is True` becomes `x`, `x is False` and `x is not True` `not x`    |
| `python:type_identity`        | `PYPEP8-E721`                 | `type(a) == type(b)` becomes `type(a) is type(b)`, `!=` `is not`     |
| `python:len_truth`            | `PYPEP8-P1003`; `PYGOOGLE-X5` | `if len(x):` becomes `if x:`, `len(x) == 0` becomes `not x`          |
| `python:startswith`           | `PYPEP8-P1002`                | `x[:3] == 'abc'` becomes `x.startswith('abc')`, a suffix `endswith`  |
| `python:map_to_comprehension` | `PYGOOGLE-X2`                 | `list(map(lambda x: e, xs))` becomes `[e for x in xs]`, and `filter` |
| `python:lambda_to_def`        | `PYPEP8-E731`                 | `f = lambda x: e` becomes `def f(x):` with `return e`                |
| `python:none_default`         | `PYGOOGLE-F5`                 | `a=[]` becomes `a=None`, with `if a is None: a = []` in the body     |
| `python:annotate_none_return` | `PYGOOGLE-T1` (return only)   | Adds `-> None` to a function that returns nothing                    |
| `python:explicit_return_none` | `PYPEP8-P1005`                | `return` becomes `return None`, and `return None` ends the function  |
| `python:plus_to_fstring`      | `PYGOOGLE-Q1`                 | `'a' + x + 'b'` becomes `f'a{x}b'`, `str(x)` a plain field           |
| `python:logging_args`         | `PYGOOGLE-Q5`                 | `log.info('x %s' % y)` and `log.info(f'x {y}')` become `('x %s', y)` |
| `python:absolute_import`      | `PYGOOGLE-I3`                 | `from . import x` becomes `from pkg.sub import x`                    |

With `python:pep8`, on a `checks.py`:

```sh
jccs check --fix --unsafe-fixes --diff
```

```text
jccs: 1 file(s) would change; 4 finding(s) >= minor exceeded max_errors 0
--- a/checks.py
+++ b/checks.py
@@ -3,15 +3,16 @@
 
 def check(order, lines):
     """Return the first problem of an order."""
-    if order.paid is False:
+    if not order.paid:
         return 'unpaid'
-    if type(order) != type(lines):
+    if type(order) is not type(lines):
         return 'mixed'
-    if len(lines) == 0:
+    if not lines:
         return 'empty'
-    if order.code[:3] == 'TMP':
+    if order.code.startswith('TMP'):
         return 'draft'
-    total = lambda: sum(line.price for line in lines)
+    def total():
+        return sum(line.price for line in lines)
     if total() < 0:
         return 'negative'
-    return
+    return None
```

With `python:google`, on a `report.py`:

```sh
jccs check --fix --unsafe-fixes --diff
```

```text
jccs: 1 file(s) would change; 2 finding(s) >= minor exceeded max_errors 0
--- a/report.py
+++ b/report.py
@@ -3,7 +3,7 @@
 import logging
 
 
-def report(name: str, rows: list, seen: set = set()):
+def report(name: str, rows: list, seen: set | None = None) -> None:
     """Log a report.
 
     Args:
@@ -11,7 +11,9 @@
         rows: Rows to log.
         seen: Names already logged.
     """
-    title = 'Report ' + name + ':'
-    prices = list(map(lambda row: row.price, rows))
-    logging.info('%s has %d rows' % (title, len(prices)))
+    if seen is None:
+        seen = set()
+    title = f'Report {name}:'
+    prices = [row.price for row in rows]
+    logging.info('%s has %d rows', title, len(prices))
     seen.add(name)
```

- **Why they are unsafe:** `len_truth` is wrong for objects whose truth is not their length (numpy arrays, pandas
  objects); `startswith` breaks lists and tuples; `type_identity` differs when a metaclass defines `==`;
  `map_to_comprehension` gives a generator, not a map object; `lambda_to_def` changes the `__name__` of the function;
  `none_default` changes what a caller passing None gets; `plus_to_fstring` formats an operand that used to raise
  `TypeError`; `logging_args` formats the message only when the record is emitted. `PYPEP8-P1002`, `P1003`,
  `PYGOOGLE-X2`, `X5`, `T1` and `Q1` are heuristic: their fixes apply to review items.
- **What they leave alone:** every fix keeps a comment inside the rewritten expression and refuses a module that may
  rebind the builtin it relies on (`type`, `len`, `map`, `filter`, `list`, `str`). `type_identity` never writes
  `isinstance` and skips a chained comparison. `len_truth` skips an argument that is a call and a non-empty test
  whose value is kept (`ok = len(x) > 0`); it parenthesises a low-precedence argument (`not (a or b)`). `startswith`
  needs a str or bytes literal as long as the slice. `map_to_comprehension` skips a lambda with several, default or
  starred parameters, several iterables, and a body with `yield`, `await` or `:=`. `lambda_to_def` fixes a lambda in
  a function body, or a private module-level name with the two blank lines around it (a public `def` would need a
  docstring), never in a class body, an annotated target or a statement that shares its line. `none_default` writes
  `T | None` for an annotation only when `target_version` is 3.10 or later or the module has
  `from __future__ import annotations`, and skips lambdas and a default on several lines. `annotate_none_return`
  needs every other annotation written and skips generators, abstract methods and bodies that are `...` or
  `raise NotImplementedError`. `explicit_return_none` skips a `finally` that returns and a function ending with a
  nested function. `plus_to_fstring` needs a string literal or `str()` first, one quote style and no `%` in the
  literals. `logging_args` needs a tuple display or a literal after `%` (a name may hold a tuple or a mapping), and
  skips `%(name)s`, a format spec and `{{`. `absolute_import` reads the `__init__.py` chain under the project root:
  it skips a project held in memory, a file outside a package, dots above the top package and a top package that is
  not first-party (a namespace package above it). No fix writes a line longer than 79 columns.

- **Module structure, comments and the `#!` line:** nine more unsafe fixes add or move whole statements, or change
  one comment. Each one proves its edit before it is proposed: the statement fixes give the syntax tree of the file
  with the planned change (`expected_tree`), the comment fixes keep the tree and every other comment
  (`comments_only`):

| Fix                          | Rules                         | Change                                                               |
|------------------------------|-------------------------------|----------------------------------------------------------------------|
| `python:capitalize_comment`  | `PYPEP8-P701`                 | `# add the price.` becomes `# Add the price.`                        |
| `python:fix_shebang`         | `PYGOOGLE-M2`                 | Writes `#!/usr/bin/env python3`, or removes the line from a module   |
| `python:exception_base`      | `PYPEP8-P1004`                | `class E(BaseException)` becomes `class E(Exception)`                |
| `python:add_total_ordering`  | `PYPEP8-P1007`                | Adds `@functools.total_ordering` and `import functools`              |
| `python:wrap_main_guard`     | `PYGOOGLE-M1`                 | Puts the trailing calls under `if __name__ == '__main__':`           |
| `python:insert_dunder_all`   | `PYPEP8-P1101`                | Writes `__all__` with the sorted public names of the module          |
| `python:move_module_dunders` | `PYPEP8-P203`                 | Moves `__version__ = '1.0'` and the like above the imports           |
| `python:hoist_import`        | `PYPEP8-E402`; `PYGOOGLE-I7`  | Moves a late import into the import block, at its sorted place       |
| `python:import_module`       | `PYGOOGLE-I1`                 | `from a.b import f` becomes `from a import b`, each `f` `b.f`        |

With `python:pep8`, on a `versions.py`:

```sh
jccs check --fix --unsafe-fixes --diff
```

```text
jccs: 1 file(s) would change; 5 finding(s) >= minor exceeded max_errors 0
--- a/versions.py
+++ b/versions.py
@@ -1,25 +1,29 @@
 #!/usr/bin/env python3
 """Versions of the tool."""
 
-import os
-
+__all__ = ["LIMIT", "Version", "VersionError"]
 __version__ = "1.0"
 
-# check the version.
+import functools
+import os
+import sys
+
+# Check the version.
 LIMIT = 3
 
-import sys
 
-
-class VersionError(BaseException):
+class VersionError(Exception):
     """A bad version."""
 
 
+@functools.total_ordering
 class Version:
     """A version."""
 
     def __eq__(self, other):
+        """Describe __eq__."""
         return os.sep == sys.prefix
 
     def __lt__(self, other):
+        """Describe __lt__."""
         return False
```

With `python:google`, on a `tool.py`:

```sh
jccs check --fix --unsafe-fixes --diff
```

```text
jccs: 1 file(s) would change; 0 finding(s) >= minor within max_errors 0
--- a/tool.py
+++ b/tool.py
@@ -1,12 +1,13 @@
-#!/usr/bin/python
+#!/usr/bin/env python3
 """Decode the input."""
 
-from json import JSONDecoder
+import json
 
 
 def main() -> None:
     """Decode the standard input."""
-    print(JSONDecoder().decode('{}'))
+    print(json.JSONDecoder().decode('{}'))
 
 
-main()
+if __name__ == '__main__':
+    main()
```

- **Why they are unsafe:** a capital letter or a new `#!` line changes text a reader or the system reads, and removing
  the `#!` line changes how the file runs; a handler of `Exception` now catches the class; `total_ordering` derives
  the missing comparisons; the guarded code no longer runs on import; `__all__` changes what `from m import *` gives
  (imported names are no longer exported); a moved dunder is set before the imports run, a hoisted import runs
  earlier; `b.f` is looked up at each use. `PYPEP8-P701`, `P1007`, `P1101`, `PYGOOGLE-M1`, `M2` and `I1` are
  heuristic: their fixes apply to review items.
- **What they leave alone:** `capitalize_comment` keeps a unit or an abbreviation (`ms`, `px`, `etc`) and a word that
  is a name of the file or of another module of the project. `fix_shebang` removes the `#!` line only from a module
  without a `__main__` guard nor top-level calls, loops or `with`, whose file on disk has no execute bit (never in a
  project held in memory). `exception_base` and `add_total_ordering` refuse a module that rebinds the name they
  write; `add_total_ordering` needs `__eq__` and exactly one of `__lt__`, `__le__`, `__gt__`, `__ge__`, reuses an
  `import functools` or `from functools import total_ordering`, and refuses an import block it cannot read.
  `wrap_main_guard` needs a function or class before the trailing statements, only expressions (calls) after it, no
  code that runs between the definitions, no `:=` and no string spanning lines. `insert_dunder_all` refuses a public
  name bound inside an `if`, `try` or loop, and writes one name per line when the line would pass 79 columns.
  `move_module_dunders` moves a literal value only. `hoist_import` moves an import that follows only the docstring,
  dunders, imports and constants bound to a literal (never after a call, `sys.path` changes, `if` or `try`), and only
  into a block that already holds an import of its group. `import_module` refuses an import of several names or
  inside a function, a name bound elsewhere in the file or mentioned in a string (`__all__`, a string annotation), a
  module name already used in the file, a package `__init__.py`, and a name that another module of the project
  imports from the file (or a module that imports or star-imports the file). Each moved statement takes the comment
  lines right above it.
- **`PYGOOGLE-I1` reads the whole project:** it tells a module from another name with the module index of the
  project, so its check is of project scope. A fix verifies it on the whole project (a first-party function such as
  `from app.util import helper` is fixed too), the result cache invalidates a file when a module is added to or
  removed from a package it imports from, and `--parallel` gives the serial findings.

## Settings

Keys of `[addon:python]` in `.JCCS/jccs.ini`:

| Key                 | Type | Default                              | Meaning                                                      |
|---------------------|------|--------------------------------------|--------------------------------------------------------------|
| `target_version`    | str  | `auto`                               | Oldest **Python** version the code supports: `auto` or `3.N` |
| `known_first_party` | list | empty                                | Top-level modules of the project (import groups)             |
| `known_third_party` | list | empty                                | Top-level modules forced into the third-party group          |
| `test_files`        | list | `test_*.py`, `*_test.py`, `tests/**` | Test modules (Google docstring exemptions, `assert`)         |

- **`target_version = auto`:** the lowest lower bound of `[project] requires-python` in the `pyproject.toml` at the
  project root (`>=3.10`, `~=3.11`, `==3.12.*`); without that file or key, the running interpreter.
- A version older than 3.7 or newer than the interpreter that runs **JCCS** stops the run (`python:E0001`): the
  standard parser cannot read syntax newer than itself. With `requires-python = ">=3.15"` on **Python** 3.12:

  ```text
  jccs: error: pyproject.toml:2: the lowest version allowed by requires-python of pyproject.toml (3.15) is newer than the running Python 3.12: its syntax cannot be parsed.
  hint: Set target_version to 3.7 to 3.12, or fix requires-python.
  ```

- An item of `known_first_party` or `known_third_party` that is not a module name stops the run (`python:E0002`).
- Line lengths and other limits are rule arguments: `[rule:PYPEP8-E501] max_line_length = 99`.

`jccs explain python:E0001` explains an error code.

## Inline suppression

From **JCCS** 3.5.0, a comment in a **Python** file can suppress a finding. The **JCCS** form works with a reason:

```python
DOCS = "https://example.com/a/very/long/path/to/the/documentation.html"  # jccs: ignore[PYPEP8-E501] -- URL
```

The addon also honours the comments your project already has for **flake8**, **ruff** and **pylint**, when they name
a rule that checks the same thing:

| Tool     | Comment                                                          | Covers                 | Names                                                   |
|----------|------------------------------------------------------------------|------------------------|---------------------------------------------------------|
| `noqa`   | `# noqa: E501,W291`                                              | Its line               | Rule codes and aliases (`E501`, `D100`, `PYPEP8-E501`)  |
| `noqa`   | `# ruff: noqa: E501`, own line in the module header              | The file               | Same                                                    |
| `pylint` | `# pylint: disable=line-too-long` after code                     | Its line               | pylint names and message IDs (`line-too-long`, `C0301`) |
| `pylint` | `# pylint: disable-next=line-too-long`                           | The next physical line | Same                                                    |
| `pylint` | `# pylint: disable=line-too-long`, own line in the module header | The file               | Same                                                    |

- A pylint name counts only when a rule checks the same statement as its message, in each ruleset: `line-too-long`
  and `C0301` are `PYPEP8-E501` and `PYGOOGLE-L1`, `singleton-comparison` is `PYPEP8-E711`, `PYPEP8-E712`,
  `PYGOOGLE-X3` and `PYGOOGLE-X4`. A message that no rule checks exactly (`invalid-name`, `bare-except` for
  `PYGOOGLE-E1`) maps to none.
- A name that matches no rule (`# noqa: F401`) belongs to the other tool and is skipped silently.
- A comment without a rule list is recognised and never honoured: bare `# noqa`, `# flake8: noqa`, bare
  `# ruff: noqa`, `# pylint: disable=all`, a category letter (`disable=C`) and `# pylint: skip-file` are reported as
  `jccs/ignored-suppression`.
- A file form after the first line of code (an own-line `# pylint: disable=` inside a function) is not honoured and
  is reported as `jccs/ignored-suppression`: use `disable-next=` or a `# jccs: ignore-begin[...]` block.
- `# type: ignore` and `# pylint: enable=` are never read.
- Codes are separated by commas or spaces, as ruff reads them: `# noqa: E501 W291` reads both. After a space,
  only a word shaped like a code goes on the list: `# noqa: E501 long URL` reads `E501`.

In a scratch project with `python:pep8` and this `app.py`:

```python
"""Links of the project."""

DOCS = "https://example.com/a/very/long/path/to/the/documentation/of/the/project.html"  # noqa: E501
HOME = "https://example.com/a/very/long/path/to/the/home/page/of/the/project/index.html"
WIKI = "https://example.com/a/very/long/path/to/the/wiki/of/the/project/index.html"  # noqa
```

```sh
jccs check --show-suppressed
```

```text
app.py:4:80: minor [PYPEP8-E501] line too long (88 > 79 characters)
app.py:5:80: minor [PYPEP8-E501] line too long (91 > 79 characters)
app.py:5:86: info [jccs/ignored-suppression] blanket noqa directive (no rule list, or a name for every rule) is never honoured (name each rule it suppresses)

Suppressed findings (1):
app.py:3:80: minor [PYPEP8-E501] line too long (100 > 79 characters)  [noqa line, line 3]
```

Every preset sets `[suppressions] policy = allow`, `native = all` and `unused = info`. Choose the honoured tools in
`.JCCS/jccs.ini`: `native = noqa` reads `noqa` comments only, `native = none` makes them plain comments.

```ini
[suppressions]
native = noqa
```

See [Suppress findings in the code](../../docs/guides/suppressing-findings.md) for the scopes, the policy and the
hygiene diagnostics.

## Limits

- Results depend on the interpreter that runs **JCCS**: syntax newer than it is a syntax error.
- After a syntax error, recovery is per top-level statement: a broken method hides the rest of its class.
- Trailing whitespace inside a multi-line string is reported, never removed.
- Shebangs with a version (`python3.12`) are not claimed: assign such scripts in `[files]`.
- Notebooks (`*.ipynb`) are not checked in the 1.x series.

## Develop

Without installing it, point `JCCS_ADDON_PATH` to this folder:

```sh
export JCCS_ADDON_PATH=/path/to/Jarbin-C-Coding-Style/addons/jccs-python
```

From this folder, with the environment of **JCCS** (which provides `jccs_api` and `jarbin-toolkit-jartest`):

```sh
PYTHONPATH=. uv run --project ../.. python -m tests
```

```sh
PYTHONPATH=. uv run --project ../.. python scripts/generate_docs.py
```

The first command runs the suite of the addon, the second regenerates `docs/rules/` (the suite fails when the pages
are out of date). The suite runs each ruleset, the presets and `--fix` end to end on small projects, and compares the
aliased rules with **pycodestyle**, **pep8-naming** and **pydocstyle** when they are installed
(`pip install 'jccs-python[dev]'`); the comparison with a tool that is not installed is skipped and names it, the
others still run. `scripts/bench.py` measures the frontend speed and the manifest import time. In the **JCCS**
repository, `make tests-addons` runs this suite.

## See also

- [Use addons](../../docs/guides/addons.md): install, enable and inspect addons
- [Suppress findings in the code](../../docs/guides/suppressing-findings.md): directives, scopes and policy
- [Rule reference](docs/rules/README.md): every rule of the three rulesets
- [Changelog](CHANGELOG.md)
