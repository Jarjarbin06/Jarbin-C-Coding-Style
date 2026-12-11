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
  cpp  1.0.1  ok
1 addon checked: 1 ok, 0 broken.
```

## Enable it

Start a C++ project from a preset, which enables the addon and writes `.JCCS/.jccs.ini`:

```sh
jccs init --preset cpp:core --yes
```

```text
jccs init: /tmp/p5cpp/core
created   .JCCS/
created   .JCCS/.jccs.ini                  preset cpp:core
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
argument: the conventions of a guide, such as the 80 columns of the Google guide, are the defaults of its rules.

> [!WARNING]
> **JCCS** 3.0.0 does not copy the `[files]` section of a preset into `.JCCS/.jccs.ini`. With `languages = cpp` the
> `*.h` files are C++ anyway; add `[files]` by hand in a project that checks C too.

A first check with `cpp:core`, on a header with `#pragma once` and a source with a `malloc` and a C-style cast:

```text
Addons: cpp 1.0.1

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
Addons: cpp 1.0.1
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

## Fixes

`jccs check --fix` applies the safe fixers, which change whitespace only and are verified before writing:
`reindent`, `place_braces`, `fix_spacing`, `blank_lines`. The fixers that change tokens are marked unsafe, and `--fix`
never applies them: `use_nullptr`, `remove_void_parameter`, `move_const`, `add_include_guard`, `namespace_comment`,
`use_preincrement`, `add_braces`, `sort_includes`.

## Contents

| Path                     | What it is                                                                     |
|--------------------------|--------------------------------------------------------------------------------|
| `pyproject.toml`         | Distribution `jccs-cpp`, entry point `cpp = "jccs_cpp.addon:ADDON"`            |
| `jccs_cpp/addon.py`      | The manifest: language, file kinds, rulesets, `[addon:cpp]` keys               |
| `jccs_cpp/constants.py`  | Shared constants: standards, token and node kinds, contexts, setting keys      |
| `jccs_cpp/lexer.py`      | Lossless tokenizer, keyword tables per standard                                |
| `jccs_cpp/parser.py`     | Error-tolerant recursive-descent parser                                        |
| `jccs_cpp/nodes.py`      | Node class and its container kinds                                             |
| `jccs_cpp/unit.py`       | Analysis of one file: comment and directive nodes, code contexts               |
| `jccs_cpp/hints.py`      | Lexical pre-pass: type and template names of the project                       |
| `jccs_cpp/facts.py`      | Per-file facts and the cross-file index                                        |
| `jccs_cpp/verifier.py`   | Safe-fix verifier (whitespace-only changes)                                    |
| `jccs_cpp/frontend.py`   | `CppFrontend`: the hooks JCCS calls                                            |
| `jccs_cpp/std_names.py`  | Standard library names treated as types or templates                           |
| `jccs_cpp/settings.py`   | Readers of the `[addon:cpp]` keys                                              |
| `jccs_cpp/errors.py`     | `CppSettingsError`, `CppArgumentError` (`cpp:E0001`, `E0002`), `ParseFailure`  |
| `jccs_cpp/selftest.py`   | Self-test cases run by `jccs addons --test cpp`                                |
| `jccs_cpp/primitives/`   | The `cpp:` primitives, shared by both rulesets                                 |
| `jccs_cpp/fixers/`       | The fixers (whitespace fixers are safe, token fixers unsafe)                   |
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
jccs: error: /tmp/p5cpp/bad/.JCCS/.jccs.ini:10: [addon:cpp] project_name = '--' gives an empty identifier.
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

The groups are `CONTRACT`, `UNITS` (frontend, primitives, fixers, robustness, performance), `RUNS` (one realistic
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
  `(T)x` is a cast when `T` is a type keyword or a known type. Known types are the project hints, the names of
  `std_names.py` and the template parameters in scope.
- Unknown all-caps macros at namespace or class scope are `macro_invocation` nodes (`TEST(a, b) { ... }` keeps its
  body); before a declaration they are `macro_specifier` nodes.

## For contributors: add a rule to a set

1. Find the exact section of the guide that states the rule; a rule its guide does not state belongs to another set.
2. Reuse a primitive of JCCS or of `jccs_cpp/primitives/` with arguments; add a parameter rather than a primitive.
3. Write `jccs_cpp/rulesets/<set>/<category>/<name>.ini` (schema 4) with `[standard] ref` to the section, at least one
   `good` and one `bad` example (and a `good` example of what a heuristic must not report).
4. Run `jccs addons --test cpp`, the suite, then `scripts/generate_docs.py`, and add a CHANGELOG line.
