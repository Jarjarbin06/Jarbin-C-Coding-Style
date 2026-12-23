# jccs-typescript

The official **TypeScript** addon of **JCCS**: the language `typescript`, checked against the **Google TypeScript
Style Guide** (ruleset `google`, the default) or the written guidance of the **TypeScript** team (ruleset `core`). Its
frontend is a hand-written lexer and parser in pure **Python**: no **Node.js**, no `tsc`, no native dependency. It
requires **JCCS** 3.5 or later (`jarbin-c-coding-style>=3.5,<4`) and **Python** 3.12 or later.

## Contents

- [Install](#install)
- [Enable](#enable)
- [Files](#files)
- [Rulesets](#rulesets)
- [Presets](#presets)
- [Combine rulesets](#combine-rulesets)
- [Settings](#settings)
- [Fixes](#fixes)
- [Inline suppression](#inline-suppression)
- [Limits](#limits)
- [Develop](#develop)
- [For contributors: the frontend](#for-contributors-the-frontend)
- [For contributors: add a rule](#for-contributors-add-a-rule)
- [See also](#see-also)

## Install

**JCCS** never installs an addon. Install `jccs-typescript` in the same **Python** environment as `jccs`, with the
command of your install method (`jccs addons` prints the right one):

| Install method of **JCCS** | Command                                                               |
|----------------------------|-----------------------------------------------------------------------|
| **pipx**                   | `pipx inject jarbin-c-coding-style jccs-typescript`                   |
| **uv** tool                | `uv tool install --with jccs-typescript jarbin-c-coding-style`        |
| **pip** in a venv          | `<venv>/bin/python -m pip install jccs-typescript`                    |
| Git checkout               | `uv pip install --python <checkout>/.venv/bin/python jccs-typescript` |
| Unknown                    | `pip install jccs-typescript` in the environment that runs `jccs`     |

From a checkout of the repository, without **PyPI**, install the folder itself next to the **JCCS** of the checkout:

```sh
uv pip install --python /path/to/Jarbin-C-Coding-Style/.venv/bin/python --no-deps ./addons/jccs-typescript
```

Then check the installed addon:

```sh
jccs addons --check typescript
```

```text
Checking addons (jccs.addons entry points):
  typescript  1.0.0  ok
1 addon checked: 1 ok, 0 broken.
```

`jccs addons --test typescript` runs the examples of every rule and the self-test cases of the frontend on your
machine; it ends with `Tests: 525 passed, 0 failed, 0 errors (525 total)`.

## Enable

An installed addon is used only by the projects that enable it. The quickest way is a preset, which writes
`.JCCS/jccs.ini` with `[addons] enable = typescript`:

```sh
jccs init --preset typescript:google --yes
```

```text
jccs init: /tmp/claude-1000/tsaddon-docs/shop
created   .JCCS/
created   .JCCS/jccs.ini                   preset typescript:google
created   .JCCS/rules/
created   .JCCS/.gitignore                 cache/, logs/, fix-journal/, status
kept      .gitignore                       not a git work tree

Next steps:
  Check the project: jccs check
```

Or enable it by hand in an existing project:

```ini
[addons]
enable = typescript
```

Every machine that checks the project needs the addon installed, a CI job included. No vanilla language claims
**TypeScript** files, so without a preset C and Make files of the same project stay checked: no `[jccs] languages`
setting is needed (the presets set `languages = typescript`).

## Files

| Kind                     | Files                          |
|--------------------------|--------------------------------|
| `typescript:source`      | `*.ts`, `*.mts`, `*.cts`       |
| `typescript:declaration` | `*.d.ts`, `*.d.mts`, `*.d.cts` |
| `typescript:tsx`         | `*.tsx`                        |

- `*.d.ts` beats `*.ts` because the more specific pattern wins between two kinds of one language (**JCCS** 3.4).
- JSX is parsed in `typescript:tsx` files only; there, `<T>x` is JSX, not a type assertion.
- Rules apply to every kind unless their guide limits them; `include` and `exclude` in `[rule:<code>]` narrow a rule
  to some files.
- Not claimed: **JavaScript** (`*.js`, `*.mjs`, `*.cjs`, `*.jsx`), `*.vue`, `*.svelte`, `*.astro`, `*.mdx`, and
  files without an extension (map a `ts-node` script in `[files]`).

> [!WARNING]
> **Qt Linguist** translation files also end in `.ts`. **JCCS** does not sniff file contents, so they are read as
> **TypeScript** and give `jccs/syntax-error`. Map them to no language: `[files] translations/*.ts = none`.

## Rulesets

Each ruleset holds only the rules its own guidance states, each citing its section in `[standard] ref`. The rule
pages are generated from the rule files: [`google`](docs/rules/google/README.md) and
[`core`](docs/rules/core/README.md).

| Ruleset  | Guidance                      | Prefix      | Default | Rules | Automatic | Heuristic | Manual |
|----------|-------------------------------|-------------|---------|------:|----------:|----------:|-------:|
| `google` | Google TypeScript Style Guide | `TSGOOGLE-` | Yes     |   210 |       106 |        68 |     36 |
| `core`   | **TypeScript** team guidance  | `TSCORE-`   | No      |    39 |        26 |        10 |      3 |

- **`google`:** the [Google TypeScript Style Guide](https://google.github.io/styleguide/tsguide.html), read on
  2026-12-12. Codes are `TSGOOGLE-`, a category letter and a number (`TSGOOGLE-K20`: strict equality). The guide
  states no indentation, line length, brace or trailing-comma rule, so the set has none.
- **`core`:** the written pages of the **TypeScript** team: the wiki
  [Coding guidelines](https://github.com/microsoft/TypeScript/wiki/Coding-guidelines), the Handbook
  [Do's and Don'ts](https://www.typescriptlang.org/docs/handbook/declaration-files/do-s-and-don-ts.html) and the
  "Rule:" callouts of [More on Functions](https://www.typescriptlang.org/docs/handbook/2/functions.html). Codes are
  `TSCORE-`, a category letter and a number (`TSCORE-Q1`: double quotes).
- Neither guide numbers its statements, so no rule has an alias.
- A heuristic rule (unknown types of imported names, no type inference) gives review items, which fail a run only
  with `strict_heuristics`; a manual rule asks for a human check and never fails a run.
- `jccs explain <code>` links each rule to the section of its guide.
- Choose the set of a project with `[rulesets] typescript = core`, or for one run with `jccs check --ruleset core`.

> [!NOTE]
> The wiki says it is the house style of the **TypeScript** compiler code base, not a prescriptive guideline for the
> community. That is why `google` is the default, and why `core` leaves out the statements internal to the compiler.

## Presets

| Preset              | `[rulesets]`          | `[jccs]`                                                                          |
|---------------------|-----------------------|-----------------------------------------------------------------------------------|
| `typescript:google` | `typescript = google` | `languages = typescript`, `exclude = node_modules, dist, build`, `fail_on = minor` |
| `typescript:core`   | `typescript = core`   | `languages = typescript`, `exclude = node_modules, dist, build`, `fail_on = minor` |

Like the **Python** and **C++** presets, both check **TypeScript** only (`languages = typescript`): the C and Make
files of a package (native bindings, build scripts) are not checked. Remove the key, or list the other languages, to
check them too. The presets leave every rule argument alone: the conventions of a guide are the defaults of its
rules. A first check with `typescript:google`, on a small project with a `tsconfig.json`, a `package.json` and three
modules:

```sh
jccs check
```

```text
Addons: typescript 1.0.0

src/cart.ts:7:14: minor [TSGOOGLE-J11] 'Cart' has no JSDoc: document every top-level export with /** ... */
src/cart.ts:15:5: minor [TSGOOGLE-V1] declare the variable with const or let, not var
src/cart.ts:23:30: minor [TSGOOGLE-K20] ==: use ===

Findings by rule:
  TSGOOGLE-J11     1  Documented exports
  TSGOOGLE-K20     1  Strict equality
  TSGOOGLE-V1      1  No var

Files analysed: 5  |  Findings: 3 (0 fatal, 0 major, 3 minor, 0 info)  |  To review: 0  |  Hidden: 28 below minor
Result: FAILED (3 finding(s) >= minor exceeded max_errors 0)
```

The same files with the `core` set (`jccs check --ruleset core`): the wiki asks for double quotes and an indentation
of 4 spaces.

```text
Addons: typescript 1.0.0
Rulesets: typescript=core

src/cart.ts:5:20: minor [TSCORE-Q1] use double quotes for strings
src/cart.ts:8:1: minor [TSCORE-S9] indentation is 2 spaces, expected 4 spaces
...
src/item.ts:13:1: minor [TSCORE-S9] indentation is 2 spaces, expected 4 spaces

Findings by rule:
  TSCORE-S9    17  Indentation
  TSCORE-Q1     4  Double quotes

Files analysed: 5  |  Findings: 21 (0 fatal, 0 major, 21 minor, 0 info)  |  To review: 0  |  Hidden: 5 below minor
Result: FAILED (21 finding(s) >= minor exceeded max_errors 0)
```

## Combine rulesets

A project follows one set and adds rules of the other with `[rules] enable`, by code or qualified ID. To follow the
Google guide and the wiki's "use `undefined`, not `null`":

```ini
[rulesets]
typescript = google

[rules]
enable = TSCORE-U1
```

On a function that returns `string | null`, `jccs check` now reports:

```text
Addons: typescript 1.0.0

src/user.ts:6:48: minor [TSCORE-U1:type] null type: use undefined
src/user.ts:7:33: minor [TSCORE-U1:literal] null: use undefined

Findings by rule:
  TSCORE-U1     2  Use undefined, not null

Files analysed: 1  |  Findings: 2 (0 fatal, 0 major, 2 minor, 0 info)  |  To review: 0  |  Hidden: 11 below minor
Result: FAILED (2 finding(s) >= minor exceeded max_errors 0)
```

Tune a rule of either set with `[rule:<code>]` and its arguments: `jccs explain <code>` lists them.

## Settings

Keys of `[addon:typescript]` in `.JCCS/jccs.ini`:

| Key            | Type | Default                                                  | Meaning                                                 |
|----------------|------|----------------------------------------------------------|---------------------------------------------------------|
| `tsconfig`     | str  | `tsconfig.json`                                          | The tsconfig read for `paths` and `baseUrl`             |
| `entry_points` | list | empty: `main`, `types` and `exports` of `package.json`   | Globs of the modules whose exports are the public API   |
| `test_files`   | list | `*.test.ts`, `*.spec.ts`, `*_test.ts`, `**/__tests__/**` | Globs of the test files                                 |

- **`tsconfig`:** read once per run, with its `extends` chain inside the project, by a reader that accepts comments
  and trailing commas. **JCCS** hands the addon only the project files its manifest declares: `tsconfig.json`,
  `tsconfig.base.json` (only as the parent of an `extends` chain) and `package.json`. A tsconfig with another name,
  such as `tsconfig.app.json`, is not read, and module aliases of `paths` are then unknown.
- **`entry_points`:** read by the rules on exports and the public API (`TSGOOGLE-S13`, `TSGOOGLE-S14`,
  `TSGOOGLE-T21`, `TSCORE-T3`). Set it when the exports of `package.json` do not name your public modules.
- **`test_files`:** read by the rules that treat tests apart: `TSGOOGLE-R1` (`@ts-expect-error` is allowed in tests
  only) and the underscore checks of the naming rules. The review item `TSGOOGLE-R2` matches the default test file
  names only (`*.test.ts`, `*.spec.ts`, `*_test.ts`, `__tests__/`).
- Every other setting is a rule argument, in `[rule:<code>]`: indentation width and quote style are arguments of
  their rules.

A value the addon cannot use stops the run with exit code `3` at the line of the key (`jccs explain
typescript:E0001`). With `tsconfig = ../tsconfig.json`:

```text
jccs: error: /tmp/claude-1000/tsaddon-docs/bad/.JCCS/jccs.ini:8: [addon:typescript] tsconfig = '../tsconfig.json' leaves the project.
hint: Set tsconfig in [addon:typescript] to a path inside the project, and entry_points and test_files to relative globs.
```

An invalid glob in `entry_points` or `test_files` is the same error. A rule argument combination a primitive cannot
use is `typescript:E0002`, and a tsconfig that exists but cannot be read, even tolerantly, is `typescript:E0003`.

## Fixes

`jccs check --fix` applies the safe fixers. Each fix is verified before writing: either only whitespace changed and
automatic semicolon insertion still gives the same statements, or the normalised syntax tree is the same. A fix that
fails its proof is refused and the finding stays.

| Fixers                                                                                                    | Kind   |
|-----------------------------------------------------------------------------------------------------------|--------|
| `reindent`, `place_braces`, `fix_spacing`, `fix_blank_lines`, `split_block_line`                          | safe   |
| `requote`, `normalize_escapes`, `number_prefix`, `insert_semicolons`, `remove_semicolons`                 | safe   |
| `add_class_semicolon`, `new_parens`, `arrow_parens`, `as_assertion`, `parens`, `jsdoc_layout`             | safe   |
| `normalize_whitespace`, `reindent_comment`, `add_switch_default`, `strict_equality` (one type)            | safe   |
| `join_continuations`, `namespace_keyword`, `property_keys` (class members)                               | safe   |
| `add_braces`, `split_declarations`, `var_to_let`, `let_to_const`, `strict_equality` (other), `error_new`  | unsafe |
| `remove_public`, `array_type`, `primitive_types`, `type_to_interface`, `remove_annotation`                | unsafe |
| `double_assertion`, `export_type`, `remove_double_negation`                                               | unsafe |
| `function_to_arrow`, `wrap_error`, `remove_statement`, `value_import`, `add_readonly`                     | unsafe |
| `remove_constructor`, `normalize_whitespace` (comments)                                                   | unsafe |
| `jsdoc_template`, `comment_to_jsdoc`, `line_comments`, `remove_jsdoc_types`                               | unsafe |
| `parameter_property_doc`, `jsdoc_before_decorators`, `explain_empty_catch`, `remove_jsdoc_tags`           | unsafe |
| `rename`, `private_modifier`                                                                              | unsafe |
| `optional_undefined`, `callback_types`, `add_annotation`, `inline_type_parameter`                         | unsafe |
| `split_jsdoc_tags`, `third_person`, `parameter_name_comment`, `unbox_comment`                             | unsafe |
| `arrow_to_declaration`, `block_body`, `remove_trailing_parameters`, `spread_call`, `explicit_coercion`    | unsafe |
| `concat_to_template`, `plain_enum`, `assertion_to_annotation`, `drop_new`, `constructor_to_literal`       | unsafe |
| `omit_destructured`, `export_declaration`, `require_to_import`, `hoist_import_type`, `relative_specifier` | unsafe |
| `move_items`, `parameter_property`, `move_field_initializer`, `static_receiver`, `named_export`           | unsafe |
| `inline_nullable`, `function_type`, `merge_overloads`                                                     | unsafe |
| `fix_param_names`, `markdown_list`, `explain_escape`                                                      | unsafe |
| `property_keys` (objects, patterns), `number_parse`, `error_cause`, `move_default_last`, `for_in_to_keys` | unsafe |
| `rest_parameter`, `pattern_default`, `export_after_destructuring`, `remove_export`                        | unsafe |
| `inline_accessors`, `member_to_local`                                                                     | unsafe |

The unsafe fixers change what the code may do (`==` to `===`, `var` to `let`) or write documentation a human must
review: `--fix` never applies them; `--fix --unsafe-fixes` does, and `--diff` previews them. `merge_overloads` merges
or reorders the overloads of `declare` functions, interfaces and type literals. Exported names and types are renamed in every file that imports them, in one fix, when `rename_public = true` (see Renames below).

`var_to_let` writes `const` when no name of the statement is assigned again, `let` otherwise. Like ESLint `no-var`,
it leaves a `var` alone when the name is declared twice in its function, used outside the block that declares it or
before its declaration, captured by a closure inside a loop, declared without a value inside a loop, a global of a
script (a file without `import` or `export`), declared in a `switch` case or in a body without braces, or ambient.
`var_to_let` and `let_to_const` then check that every name still refers to the same declaration and that no
duplicate `let` or `const` appears, so `let d = 1; let d = 2;` stays as it is. `add_braces` puts the closing brace
after the comment that ends the body's last line.

Each unsafe code fixer proves its edit before it proposes it: nothing outside the rewritten node changed and the rest
of the file parses as before (semicolon insertion included), or, for `value_import`, the file imports the same names
from the same modules. Otherwise the finding stays.

| Rule                       | Fixer                        | Edit                                                                            | Left alone                                                                                                                                        |
|----------------------------|------------------------------|---------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------|
| `TSGOOGLE-F3`, `TSCORE-S1` | `function_to_arrow`          | `function (x) {...}` to `(x) => {...}`                                          | Generators; `this`, `arguments`, `new.target` or `super`; a function that calls its own name; a `this` parameter; `new` or `.prototype`; exported |
| `TSGOOGLE-K11`, `K12`      | `wrap_error`                 | `throw 'x'`, `reject('x')` to `new Error('x')`                                  | Values other than a string or an untagged template; a shadowed `Error`                                                                            |
| `TSGOOGLE-X10`             | `remove_statement`           | Removes `debugger;` and its line; `{}` as a whole body                          | A comment inside; a removal that changes semicolon insertion                                                                                      |
| `TSGOOGLE-S15`             | `let_to_const`               | `export let x` and the `let` of `export {x}` to `const`                         | A name of the statement written again; no initializer                                                                                             |
| `TSGOOGLE-S17`             | `value_import`               | Drops `type`, or moves the name to a value import                               | A comment in the import                                                                                                                           |
| `TSGOOGLE-C13`             | `add_readonly`               | `private x` to `private readonly x`                                             | Decorated properties; `this` stored, given to `Object.assign` or written with a computed key                                                      |
| `TSGOOGLE-C11`             | `remove_constructor`         | Removes the constructor, its JSDoc and a blank line                             | Overloads; modifiers, parameter properties, decorators or comments; parameter types that may be narrower than the base class's                    |
| `TSGOOGLE-V4`, `TSCORE-S7` | `split_declarations`         | One statement per declarator, each comment with its own                         | A `for` initialiser; a comment before the first declarator; a `//` comment before the end of the statement                                        |
| `TSGOOGLE-C15`             | `optional_undefined`         | `x?: T` to `x?: T\|undefined`, `(() => void)\|undefined`                        | A union that holds `undefined` (not reported)                                                                                                     |
| `TSGOOGLE-T1`              | `remove_annotation`          | `count: number = 5` to `count = 5` (class fields too)                           | `declare`, `abstract`, optional and definite fields (not reported)                                                                                |
| `TSGOOGLE-T5`              | `add_annotation`             | `(): string` from returned literals of one type                                 | Values of several types or not literals; a body that may end without `return`; generators                                                         |
| `TSCORE-D1`                | `primitive_types`            | `Object` to `object` (`object_type = object`)                                   | `Object` in the Google set (`TSGOOGLE-T19` sets no `object_type`)                                                                                 |
| `TSCORE-D2`                | `inline_type_parameter`      | Removes the type parameter and its type arguments                               | Exported or merged declarations; methods; a name used as a value                                                                                  |
| `TSCORE-D4`                | `callback_types`             | `(x: T) => any` to `(x: T) => void` in a callback type                          | A function type that is not the type of a parameter or a property                                                                                 |
| `TSGOOGLE-F6`              | `function_to_arrow`          | `function () {...}.bind(this)` to `() => {...}`                                 | `this.m.bind(this)`; `.bind(this, x)`; `arguments`; `new`; a comment in `.bind(this)`                                                             |
| `TSGOOGLE-F1`              | `arrow_to_declaration`       | Module-level `const f = (x) => e;` to `function f(x) { return e; }`             | `let`, `var`, typed or exported-default variables; `this` or `arguments` in an arrow; a named expression; a use before it                         |
| `TSGOOGLE-F4`              | `block_body`                 | `(x) => last = x` to `(x) => { last = x; }`                                     | Callbacks of `then`, `map`, `filter`, `reduce`, `find`, `some`, `every`; a body over several lines                                                |
| `TSGOOGLE-F15`             | `spread_call`                | `f.apply(null, [a])`, `o.m.apply(o, [a])` to a spread call                      | Another receiver; arguments other than an array literal or `arguments`                                                                            |
| `TSGOOGLE-N16`             | `remove_trailing_parameters` | Removes the unused trailing parameters and their `@param`                       | Methods, overloads, exported functions; a call passing them; the function used as a value; a default                                              |
| `TSGOOGLE-P7`, `P9`        | `explicit_coercion`          | `'' + x` to `String(x)`, `+x` to `Number(x)`                                    | A shadowed `String` or `Number`; `o.p += ''`                                                                                                      |
| `TSGOOGLE-P3`              | `concat_to_template`         | `'a' + x + 'b'` to a template literal                                           | `1 + 2 + 'a'`; a chain over several lines or with a comment                                                                                       |
| `TSGOOGLE-X9`              | `plain_enum`                 | `const enum` to `enum`                                                          | `declare const enum`                                                                                                                              |
| `TSGOOGLE-X4`              | `assertion_to_annotation`    | `const x = {...} as Foo` to `const x: Foo = {...}`                              | Arguments, return values, annotated variables, `as const`                                                                                         |
| `TSGOOGLE-X7`              | `drop_new`                   | `new String(x)` to `String(x)`                                                  | `new String` without parentheses; a shadowed name                                                                                                 |
| `TSGOOGLE-V5`, `V10`       | `constructor_to_literal`     | `new Array<T>()` to `const x: T[] = []`, `Object()` to `{}`                     | `Array(n)`; a spread; `Object(x)`; type arguments outside an initializer                                                                          |
| `TSGOOGLE-V6`              | `omit_destructured`          | `const [a, b] = x` with `a` unused to `const [, b] = x`                         | A written binding; a default; a rest element; a nested pattern                                                                                    |
| `TSGOOGLE-S14`             | `export_declaration`         | `interface O` used by the exported API to `export interface O`                  | `declare`; merged declarations; decorated classes; a name already exported                                                                        |
| `TSGOOGLE-S23`, `S24`      | `require_to_import`          | `import x = require('m')`, `const x = require('m')` to `import * as x from 'm'` | A module called or constructed; `export import`; a nested `require`; a script file                                                                |
| `TSGOOGLE-S19`             | `hoist_import_type`          | `x: import('./a').Foo` to `x: Foo` and `import type {Foo} from './a'`           | No member; `typeof import`; a dotted member; a name taken                                                                                         |
| `TSGOOGLE-S7`              | `relative_specifier`         | `'@app/util'` to `'./util'` (the file of the diagnostic data)                   | A package; a file outside the tsconfig folder; a run without the project index                                                                    |
| `TSGOOGLE-S1`, `TSCORE-T2` | `move_items`                 | Moves an import, the licence, the `@fileoverview` or a type to its place        | Classes and enums; an import after another misplaced one; a line shared with another item                                                         |
| `TSGOOGLE-C14`             | `parameter_property`         | `x: T;` and `this.x = x;` to `constructor(private x: T)`                        | A field with an initializer, decorator or JSDoc; another parameter name or type; code before the assignment                                       |
| `TSGOOGLE-C16`             | `move_field_initializer`     | `this.x = 5;` in the constructor to `x = 5;` at the field                       | A value that is not a literal; a field read by another initializer; code before the assignment                                                    |
| `TSGOOGLE-C9`              | `static_receiver`            | `this.x` in a static method to `Foo.x`                                          | An anonymous class expression; a hidden class name                                                                                                |
| `TSGOOGLE-T4`              | `add_annotation`             | `export const r = new Registry()` to `r: Registry`                              | A generic, imported or global class; type arguments (`TSGOOGLE-T2`); class properties                                                             |
| `TSGOOGLE-T6`              | `inline_nullable`            | `type A = B \| null` to `type A = B`, `A \| null` at every use                  | An exported alias; a use in `extends` or in its own definition; a nested union                                                                    |
| `TSCORE-D5`                | `callback_types`             | `(x?: T) => void` to `(x: T) => void` in a callback type                        | A parameter after another optional one; a rest parameter                                                                                          |
| `TSCORE-H1`                | `inline_type_parameter`      | `<S extends string>(s: S)` to `(s: string)` (`unknown` without a constraint)    | A use in the return type or the body; exported functions; methods; a name used as a value                                                         |
| `TSCORE-H5`                | `function_type`              | `Function` to `(...args: unknown[]) => unknown`                                 | `Function` in `extends` or `implements`; type arguments                                                                                           |
| `TSCORE-D8`, `D6`, `D9`    | `merge_overloads`            | Optional trailing parameters, the longest callback, a union type                | An implementation; a JSDoc per overload; other return types; more than two (D6, D9)                                                               |
| `TSCORE-D7`                | `merge_overloads`            | Moves the general overload after the specific ones                              | An implementation; a JSDoc per overload; a line shared with another overload                                                                      |
| `TSGOOGLE-V13`             | `property_keys`              | `{a: 1, 'b': 2}` to `{a: 1, b: 2}`; quotes every key when one is not a name     | `__proto__`; a shorthand property to quote                                                                                                        |
| `TSGOOGLE-V16`             | `property_keys`              | `{a: a}`, `{'b': b = 1}` in a parameter pattern to `{a}`, `{b = 1}`             | A rename (`{a: b}`); a computed key                                                                                                               |
| `TSGOOGLE-P10`, `P11`      | `number_parse`               | `parseFloat(s)`, `parseInt(s, 10)` to `Number(s)`                               | Another radix or none; a spread; a shadowed `Number`                                                                                              |
| `TSGOOGLE-K16`             | `error_cause`                | `new Error('m', e)` to `new Error('m', {cause: e})`                             | A value not known to be an error (only `catch` parameters, `...Error` types, `new` errors); members; project classes                              |
| `TSGOOGLE-K18`             | `move_default_last`          | Moves `default:` and its comment before the closing `}`                         | A default sharing a group or falling through; a group falling into it; a last clause that falls through                                           |
| `TSGOOGLE-V11`, `TSCORE-G1`| `for_in_to_keys`             | `for (const k in o)` to `for (const k of Object.keys(o))`                       | `let`, `var` or bare heads; arrays; a shadowed `Object`; a comment in the head                                                                    |
| `TSGOOGLE-F13`             | `rest_parameter`             | `arguments` to `...args: unknown[]` and `args`                                  | Parameters; accessors and arrows; `arguments` passed, returned or written; a name `args`                                                          |
| `TSGOOGLE-V8`, `V17`       | `pattern_default`            | `([a, b]: T = [1, 2])` to `([a = 1, b = 2]: T = [])`                            | Holes, rests, nested or computed keys; a key the pattern lacks; a value that reads a parameter                                                    |
| `TSGOOGLE-V7`              | `export_after_destructuring` | `export const {a} = o;` to `const {a} = o;` and `export {a};`                   | A statement nested in a namespace; a comment after `export`                                                                                       |
| `TSGOOGLE-S13`, `TSCORE-T3`| `remove_export`              | Drops `export` from a declaration no project file imports                       | A module no other file imports; entry points; test files; `export {x}` lists; the last export of the file                                         |
| `TSGOOGLE-S12`             | `named_export`               | `export default x;` to `export {x};`, `{x as default} from` to `{x} from`       | A reassigned `x`; an import; a name already exported                                                                                              |
| `TSGOOGLE-C17`             | `move_field_initializer`     | `y: T = this.p * 2;` to `y: T;` and `this.y = this.p * 2;` in the constructor   | A field without type; a value read by another field; a name the constructor declares                                                              |
| `TSGOOGLE-C8`              | `static_receiver`            | `Sub.make()` to `Base.make()` (the declaring class)                             | A base class not declared or imported in the file                                                                                                 |
| `TSGOOGLE-C21`             | `inline_accessors`           | `private _x` with a trivial `get x`/`set x` to a field `x`                      | A class that extends, implements or is extended; decorated accessors; a `readonly` field                                                          |
| `TSGOOGLE-C3`              | `member_to_local`            | A member used only in the constructor to a parameter or `const`                 | A member written twice, called, read through `this[...]` or in a nested function; a JSDoc                                                         |

`property_keys` is safe on class members (`TSGOOGLE-C23`: `'bar'()` and `['bar']()` become `bar()`, never
`'constructor'`, `'a-b'` or `'1'`): the verifier compares a quoted, computed string or identifier property name by its
string value. On object literals and parameter patterns it is unsafe. `error_cause`, `for_in_to_keys` (`TSGOOGLE-V11`),
`remove_export` and `member_to_local` fix review items. `remove_export` reads the module index again before it
proposes the fix, and `static_receiver` on `TSGOOGLE-C8` takes the declaring class from the finding data.

`function_to_arrow` keeps `async`, the type parameters (`<T,>` in a `.tsx` file) and the return type, and adds
parentheses where an arrow needs them (`a || (() => {})`). `add_readonly` is a fix of a review item
(`TSGOOGLE-C13` is heuristic).

The fixers of `TSGOOGLE-F1`, `F4`, `F15`, `P3`, `P9`, `S7`, `S14`, `S24`, `C14`, `C16` and `T4`, and of `TSCORE-D5`
and `D7`, fix review items (their checks are heuristic). `inline_nullable` proves that every name still refers to the
same declaration; `merge_overloads` on `TSCORE-D7` proves that the overloads keep their lines, in another order. `remove_trailing_parameters` and `omit_destructured` prove that every name still refers to the
same declaration and that only the removed tokens are gone; `move_items` proves that the file holds the same items, the
code in the same order and the imports in the same order among themselves; `require_to_import` and
`hoist_import_type` prove that the file imports the same names from the same specifiers, plus the new one.
`relative_specifier` and `error_new` on a member callee (`errors.MyError('m')`) read the project index; **JCCS**
counts the rules that read other files on the whole project with the fixed file in place, so `--fix --unsafe-fixes`
applies both (`import {a} from 'src/a'` becomes `import {a} from './a'`, `errors.MyError('m')` becomes
`new errors.MyError('m')`).

```bash
jccs check --fix --unsafe-fixes --diff
```

```diff
  * @return Describes the returned value.
  */
 export function double(values: number[]): number[] {
-  debugger;
   if (!values.length) {
-    throw 'no values';
+    throw new Error('no values');
   }
-  return values.map(function (x) {
+  return values.map((x) => {
     return x * 2;
   });
 }
```

```text
Fixed: 3 fix(es) in 1 file(s), 3 unsafe
Result: PASSED (0 finding(s) >= minor within max_errors 0)
```

`normalize_whitespace` replaces every tab or Unicode space of a reported line: two spaces for a tab of the
indentation, one space elsewhere in code, the escape (`\t`, `\u00a0`) inside a string or an untagged template. It
leaves the line alone when one of these characters sits in a comment, JSX, a regular expression or a tagged template,
or is a non-ASCII character in a string without a comment near it (its escape would need one). When the characters
of the line sit only in comments and in the indentation or spaces of the code, `--fix --unsafe-fixes` replaces those
of the comments by spaces too, once it has proven that only comments and layout changed. `reindent` and
`reindent_comment` indent an own-line `//` comment or JSDoc like the code line after it and move a multi-line JSDoc
as a whole; a multi-line `/* */` comment and a comment inside JSX stay where they are. `add_switch_default` writes an
empty `default:` before the closing brace, indented like the first `case`, only when the last clause cannot fall
through into it. `strict_equality` is safe when both operands have one type the syntax shows (`typeof x == 'string'`,
two literals of one type), which the verifier proves equal to `===`; any other `==` stays an unsafe fix.

`number_prefix` also removes a leading zero at the same value (`010` becomes `0o10`, `08` becomes `8`, `00` becomes
`0`; a BigInt is left alone). `normalize_escapes` also rewrites a legacy octal escape (`TSGOOGLE-B4`: `\012` becomes
`\n`, `\101` becomes `\x41`, `\8` becomes `8`), and writes a printable non-ASCII character instead of its escape
(`TSGOOGLE-B5`, a review item: `\u03bc`, and a surrogate pair `\ud83d\ude00` as one character); it leaves alone a
`\4xx` to `\7xx` escape, a digit that would follow `\0`, combining marks, format characters, variation selectors,
tagged templates and a file that is not valid UTF-8. `join_continuations` (`TSGOOGLE-P2`) removes the backslash and
the line break of a line continuation in a string or an untagged template. `namespace_keyword` (`TSGOOGLE-S22`)
writes `namespace Foo` for `module Foo`, never for `declare module 'x'` or `declare global`. The verifier proves each
of them: the cooked value of a string or the value of a number is the same, and `module Foo` equals `namespace Foo`.

```diff
 /** Holds the constants. */
-module Limits {
-  export const mask = 0755;
-  export const unit = '\u03bcs\012';
-  export const long = 'a long text \
-continued here';
+namespace Limits {
+  export const mask = 0o755;
+  export const unit = 'μs\n';
+  export const long = 'a long text continued here';
 }
```

```text
Fixed: 5 fix(es) in 1 file(s)
Result: FAILED (1 finding(s) >= minor exceeded max_errors 0)
```

The finding left is `TSGOOGLE-S20` (use a module instead of a namespace), which has no fix.

With `typescript:google`, on a statement with double quotes and no semicolon:

```diff
 export function greet(name: string): string {
-  const greeting = "Hello, " + name
+  const greeting = 'Hello, ' + name;
   return greeting;
 }
```

```text
Fixed: 2 fix(es) in 1 file(s)
Result: PASSED (0 finding(s) >= minor within max_errors 0)
```

### Renames

`rename` gives a name the form its naming check asks for: the case of the check's style (through the shared converter
of **JCCS**, `loadHTTPURL` becomes `loadHttpUrl`), without a forbidden prefix or suffix (`opt_`, `_`), without `$`
but an observable suffix, `args` for `arguments`. The check computes the new name and passes it to the fixer. The
rename covers the declaration and every use of the file: plain uses, types, `typeof`, JSX tags, decorators, JSDoc
`@param` and `{@link}`, the backticked mentions `` `x` `` in the comments of the enclosing function (of the file
for a module name), and a shorthand `{x}` becomes `{x: newX}` so that the property keeps its key.
`private_modifier` writes `#x` as `private x` with its accesses. Both check that every name of the file still refers
to the same declaration under the new name and that nothing else changed; otherwise the finding stays. A rename is
refused when another name of the file differs from the new name only by case and underscores.

| Rules                                                                                     | Renamed                                                                       | Left alone                                                                                                                                |
|-------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------|
| `TSCORE-N4`, `N6`; `TSGOOGLE-N4`, `N9`, `N10`, `N12`, `N14`, `N15`, `N17` to `N19`, `F14` | Variables, parameters, functions, type parameters, namespace imports          | Globals of a script; `declare`; overloads; named imports; a new name declared where the name is used, or that captures a use              |
| `TSCORE-N1`, `N2`; `TSGOOGLE-N5`, `N11`; exported names of the rows above                 | Classes, interfaces, type aliases, enums, exported names, and their importers | See Renames across files below                                                                                                            |
| `TSCORE-N3`, `TSGOOGLE-N13`                                                               | Enum members with `E.x`, `E['x']` and `E.x` types                             | Exported, `declare` or merged enums; an enum whose keys are read (`Object.keys(E)`, `E[key]`); quoted keys                                |
| `TSCORE-N5`, `N7`; `TSGOOGLE-N3`, `N12`, `N14`                                            | `private` members, static members of a class that is not exported             | Decorated, `override` or `abstract` members; a member a base or a subclass declares; `this['x']`; a `.x` on another receiver in the class |
| `TSGOOGLE-C12`                                                                            | `#x` to `private x`, a get and set pair together                              | Static members; `#x in obj`; a class or subclass with a member `x`; a nested class with `#x`; decorated members                           |

A file with `eval` or `with` gets no rename. A private member of an exported class is renamed only when the project
shows no subclass with the new name, and never in a public entry point (`entry_points`). Strings, reflection and
code outside the project may still use the old name: the fixes are unsafe.

```bash
jccs check --fix --unsafe-fixes --diff
```

```diff
 /**
  * Sums the values.
- * @param input_values The values.
+ * @param inputValues The values.
  * @return The sum.
  */
-export function sum(input_values: number[]): number {
-  const Total = input_values.reduce((a, b) => a + b, 0);
-  return Total;
+export function sum(inputValues: number[]): number {
+  const total = inputValues.reduce((a, b) => a + b, 0);
+  return total;
 }
 
 class Counter {
-  #count = 0;
+  private count = 0;
 
   /** Counts one more. */
   bump(): number {
-    return ++this.#count;
+    return ++this.count;
   }
 }
 
 enum Mode {
-  Fast,
+  FAST,
 }
```

```text
Fixed: 4 fix(es) in 1 file(s), 4 unsafe
Result: PASSED (0 finding(s) >= minor within max_errors 0)
```

### Renames across files

An exported name (`export class`, `export {x}`, `export default x`) is part of the interface of its module: `rename`
leaves it alone, and the finding stays, unless the project sets `rename_public = true` in `[jccs]`. With it, a name
other files can see is renamed in its file and in every file of the project that imports it, as one fix shown in one
diff and written, journalled and rolled back together: named imports (`{x}` and its uses, or the name before
`as` in `{x as y}`), `export {x} from` and `export *` chains, accesses `ns.x` through a namespace import (types
`ns.X` too), and the backticked mentions `` `x` `` in the comments of every file it edits. `named_export` (`TSGOOGLE-S12`) works the same way: `export default function foo` and `export default
class Foo` lose `default`, `export {x as default}` becomes `export {x}`, and each `import foo from './m'` becomes
`import {foo} from './m'` (`{foo as bar}` for another local name; `{default as x}` and `export {default} from` name
the export).

Each file is proven like a file-local rename (the import lines only, for `named_export`), then the module index of
the project is built again on the fixed files: every import and re-export must still reach the same declaration,
under its new name. The fix is refused, and the finding stays, when:

- a module on the chain is a public entry point (`entry_points`): code outside the project may import it;
- a file loads the module with `import()`, `require` or `import('./m').T`, re-exports it as a namespace
  (`export * as ns from`), or reads a namespace import other than as `ns.x` (`Object.keys(ns)`, `ns.default`);
- the module already exports the new name, or the new name is declared where an importer uses the old one;
- another name of an edited file differs from the new name only by case and underscores (`point` for `IPoint` to
  `Point`, `fooBar` and `FooBar` to `foo_bar`): both could get the same name;
- the declaration is merged (interface and interface, class and namespace), decorated (a class), in a file with
  `declare global`, or a lower-case name is written as a JSX tag (`<userCard />` is an HTML element);
- for `named_export`: an anonymous default, a default expression other than a name of the file (`export default x;`
  becomes `export {x};` unless `x` is imported or reassigned), a default import next to a namespace import, and the files of frameworks that load a default export (`pages/`, `app/**/page.*`,
  `layout.*`, `route.*`, `routes/`, `*.stories.*`, `*.config.*`, `middleware.*`).

With `rename_public = true` in `[jccs]`:

```bash
jccs check --fix --unsafe-fixes --diff
```

```diff
--- a/src/index.ts
+++ b/src/index.ts
@@ -1 +1 @@
-export {shape_box, type IPoint} from './shape';
+export {ShapeBox, type Point} from './shape';
--- a/src/main.ts
+++ b/src/main.ts
@@ -1,10 +1,10 @@
-import makeBox from './shape';
-import {IPoint, shape_box} from './shape';
+import {makeBox} from './shape';
+import {Point, ShapeBox} from './shape';
 import * as shapes from './shape';
 
 /** Runs. */
-export function run(origin: IPoint): number {
-  const box: shape_box = makeBox();
-  const other = new shapes.shape_box();
+export function run(origin: Point): number {
+  const box: ShapeBox = makeBox();
+  const other = new shapes.ShapeBox();
   return box.width + other.width + origin.x;
 }
--- a/src/shape.ts
+++ b/src/shape.ts
@@ -1,15 +1,15 @@
 /** A point. */
-export interface IPoint {
+export interface Point {
   x: number;
 }
 
 /** A shape. */
-export class shape_box {
+export class ShapeBox {
   /** Width. */
   width = 1;
 }
 
 /** Makes a box. */
-export default function makeBox(): shape_box {
-  return new shape_box();
+export function makeBox(): ShapeBox {
+  return new ShapeBox();
 }
```

```text
Fixed: 3 fix(es) in 3 file(s), 3 unsafe
Result: PASSED (0 finding(s) >= minor within max_errors 0)
```

### Documentation fixes

The documentation fixers are unsafe: they write a template or move a comment, and the prose stays yours to write.
Each one proves before it proposes an edit that only comments changed (same code tokens and directives, same parse,
no new error); otherwise it proposes nothing and the finding stays.

| Rule                       | Fixer                     | Edit                                                                                 |
|----------------------------|---------------------------|--------------------------------------------------------------------------------------|
| `TSGOOGLE-J11`             | `jsdoc_template`          | JSDoc template above an undocumented export, built from the code                     |
| `TSCORE-C1`, `TSGOOGLE-S3` | `comment_to_jsdoc`        | `//` or `/* */` comment before a declaration to JSDoc; license comment to `@license` |
| `TSGOOGLE-J3`              | `line_comments`           | `/* */` comment on its own lines to `//` lines                                       |
| `TSGOOGLE-J16`             | `remove_jsdoc_types`      | Removes the `{type}` of `@param` and `@return`                                       |
| `TSGOOGLE-J15`             | `parameter_property_doc`  | Comment of a parameter property to an `@param` of the constructor JSDoc              |
| `TSGOOGLE-J20`             | `jsdoc_before_decorators` | JSDoc between decorators and declaration moved above the decorators                  |
| `TSGOOGLE-K14`             | `explain_empty_catch`     | `// Describe why the error is ignored.` in an empty `catch` block                    |
| `TSGOOGLE-J17`             | `remove_jsdoc_tags`       | Removes a tag repeating a keyword (`@private`), and a JSDoc left empty               |
| `TSGOOGLE-J3`              | `line_comments`           | One-line `/* */` comment ending a line of code to `//`                               |
| `TSGOOGLE-J1`              | `line_comments`           | JSDoc that documents nothing to `//` lines (not `@type` casts, `@ts-` pragmas)       |
| `TSGOOGLE-J9`              | `split_jsdoc_tags`        | Every block tag at the start of its own line                                         |
| `TSGOOGLE-J14`             | `third_person`            | `Return the sum` to `Returns the sum` (verbs of the check's list)                    |
| `TSGOOGLE-J19`             | `parameter_name_comment`  | `/* name */ v` and `v /* name */` to `/* name= */ v`                                 |
| `TSGOOGLE-J4`              | `unbox_comment`           | Removes rows and borders drawn with characters (not license headers, diagrams)       |
| `TSGOOGLE-J6`              | `fix_param_names`         | `@param` naming no parameter to the one undocumented parameter                       |
| `TSGOOGLE-J7`              | `markdown_list`           | Blank line before a plain list, `- ` before its lines (not numbered lists)           |
| `TSGOOGLE-B6`              | `explain_escape`          | `// U+FEFF: describe why this character is needed.` after the string                 |

The template follows the Google guide, so the preset finds nothing new in it: a description placeholder in the third
person (``Describes `name`.``), one `@param` per parameter of a function-like export (a destructured parameter is
`root0`, its properties `root0.name`; `this` is skipped), `@return` only when the function returns a value (never
for `void`, `undefined`, `never` or `Promise<void>`), no types, no keyword tags, the one-line form when there is no
tag. A class gets a description only: its parameter properties are documented on the constructor. The JSDoc goes
above the decorators and above tool pragmas such as `// eslint-disable-next-line`; an implementation comment right
above the export becomes the description. A statement with several declarators gets no template until
`TSGOOGLE-V4` splits it: `split_declarations` splits it in one pass and each declarator gets its template in the
next one, within the passes of one `jccs check --fix --unsafe-fixes` run.

`fix_param_names` renames the tag only when exactly one `@param` names no parameter and exactly one parameter has no
`@param`; it leaves alone destructured parameters, a missing `}` and a missing `*/`. `explain_escape` writes one
comment for every non-printable escape of the line (`U+200B, U+FEFF: describe why these characters are needed.`) and
leaves alone a string or a template on several lines.

```bash
jccs check --fix --unsafe-fixes --diff
```

```diff
 import {Request, Response} from 'express';
 
+/**
+ * Describes `not_found`.
+ * @param req Describes `req`.
+ * @param res Describes `res`.
+ */
 export const not_found = (req: Request, res: Response): void => {
   res.status(404).send('Not found');
 };
```

```text
Fixed: 1 fix(es) in 1 file(s), 1 unsafe
Result: PASSED (0 finding(s) >= minor within max_errors 0)
```

`TSCORE-C1`, `TSGOOGLE-S3`, `J6`, `J7` and `B6` are heuristic: **JCCS** shows them as review items, and a review item whose check has a
fix is fixed like a finding by `jccs check --fix --unsafe-fixes`.

## Inline suppression

A finding of a **TypeScript** file is suppressed with the **JCCS** form, `// jccs: ignore[TSGOOGLE-K20] -- <reason>`,
or with the comments **ESLint** and **TSLint** already read. The presets honour both (`[suppressions] policy = allow`,
`native = all`); the [suppression guide](../../docs/guides/suppressing-findings.md) explains the scopes, the policy and
the reports.

| Native form                                                      | Covers                                       |
|------------------------------------------------------------------|----------------------------------------------|
| `// eslint-disable-next-line <rules>`                            | The next line                                |
| `// eslint-disable-line <rules>`                                 | Its own line                                 |
| `/* eslint-disable <rules> */` ... `/* eslint-enable <rules> */` | The lines between them; the lists are equal  |
| `/* eslint-disable <rules> */` at the top, without enable        | The whole file                               |
| `// tslint:disable-next-line:<rules>`                            | The next line                                |

- An **ESLint** rule suppresses the rule of the active set that checks the same statement: `eqeqeq` is
  `TSGOOGLE-K20`, `no-var` is `TSGOOGLE-V1`, `@typescript-eslint/array-type` is `TSGOOGLE-T11`, `one-var` is
  `TSGOOGLE-V4` or `TSCORE-S7`. The table is `ESLINT_NAMES` (and `TSLINT_NAMES`) in `jccs_typescript/constants.py`;
  a rule code of the addon works too. Any other rule belongs to **ESLint** and is skipped silently.
- A form with no rule list, or with a glob, suppresses everything for **ESLint**: **JCCS** honours none and reports
  it as `jccs/ignored-suppression`. So does `tslint:disable` without a rule.
- A rule list wrapped over several lines of one `/* */` comment is read whole, as **ESLint** reads it.
- `@ts-ignore`, `@ts-expect-error` and `@ts-nocheck` are compiler directives, never suppressions (`TSGOOGLE-R1`).
- `[suppressions] native = none` makes the **ESLint** and **TSLint** comments plain comments; `native = eslint` keeps
  one tool.

`src/cart.ts`, checked with `typescript:google`:

```ts
/**
 * @fileoverview Cart of the shop.
 */

/** Whether a quantity is missing (undefined, or null too). */
export function isMissing(quantity: number | undefined): boolean {
  // eslint-disable-next-line eqeqeq -- also matches undefined
  return quantity == undefined;
}

/** Whether two prices are equal. */
export function samePrice(a: number, b: number): boolean {
  return a == b; // jccs: ignore[TSGOOGLE-K20] -- prices are numbers
}

/** Whether the cart is empty. */
export function isEmpty(size: number): boolean {
  return size == 0; // eslint-disable-line
}
```

```text
Addons: typescript 1.0.0

src/cart.ts:18:15: minor [TSGOOGLE-K20] ==: use ===
src/cart.ts:18:21: info [jccs/ignored-suppression] blanket eslint directive (no rule list, or a name for every rule) is never honoured (name each rule it suppresses)

Findings by rule:
  TSGOOGLE-K20                 1  Strict equality
  jccs/ignored-suppression     1  Suppression directive not honoured

Files analysed: 1  |  Findings: 2 (0 fatal, 0 major, 1 minor, 1 info)  |  To review: 0  |  Hidden: 23 below minor
Suppressed: 2 inline (ignored: 1)
Result: FAILED (1 finding(s) >= minor exceeded max_errors 0)
```

`TSGOOGLE-T15` accepts an `any` introduced by an **ESLint** or **TSLint** comment, as the Google guide does; a
`// jccs: ignore[TSGOOGLE-T15]` suppresses the finding instead, and `TSGOOGLE-T16` asks either one to say why.

## Limits

- **No type checker:** rules that depend on the type of an expression decide a syntactic subset and are heuristic.
  Names imported from packages are unknown; a built-in name (`Array`, `Error`, `parseInt`) is trusted only when the
  file does not shadow it.
- **Project files only:** module specifiers resolve to project files (relative paths, tsconfig `paths`, `.js`
  imports of `.ts` sources); packages and `node_modules` are external. Project-wide rules see only the project:
  consumers outside it are covered by `entry_points`.
- **Renames across the project only:** an exported name is renamed, with `rename_public = true` in `[jccs]` only,
  with its importers in the project; a public entry point, a global of a script and a name read through `import()`
  are not renamed.
- **Syntax:** **TypeScript** 5.x and ECMAScript 2025; later syntax is an `error` node, reported once per file as
  `jccs/syntax-error`, and the other rules skip that region.
- **Not checked:** **JavaScript** files (a later, separate addon), embedded **TypeScript** (Vue, Svelte, Angular
  templates, Markdown blocks), whole-file formatting.
- **Inline suppression:** an `/* eslint-disable <rules> */` without its `/* eslint-enable <rules> */` covers the whole
  file only before the first line of code; later, it is reported as not honoured. A directive is read on one line,
  so a rule list split over several lines of a `/* */` comment is never honoured.

## Develop

Without installing it, point `JCCS_ADDON_PATH` to this folder:

```sh
export JCCS_ADDON_PATH=/path/to/Jarbin-C-Coding-Style/addons/jccs-typescript
```

Then `jccs addons --check typescript` checks the addon and `jccs addons --test typescript` runs its self-test. From
this folder, with the environment of **JCCS** (which provides `jccs_api` and `jarbin-toolkit-jartest`):

```sh
PYTHONPATH="$PWD" JCCS_ADDON_PATH="$PWD" uv run --project ../.. python -m tests
```

```sh
PYTHONPATH=. uv run --project ../.. python scripts/generate_docs.py
```

The first command runs the suite of the addon: `CONTRACT` (manifest, rules and their examples, primitives, fixers,
frontend), `UNITS` (lexer, parser, ASI, scopes, JSDoc, tsconfig reader, facts, module index, verifier, primitives,
fixers, robustness, speed), `RUNS` (kinds, project settings, export graph) and `DOCS`. The second writes
`docs/rules/` again; the `DOCS` group fails when those pages are out of date (`--check` lists them). In the **JCCS**
repository, `make tests-addons` runs this suite and `make docs` regenerates the pages.

## For contributors: the frontend

- **Lossless lexer:** joining the tokens gives the file back. It never raises: unterminated strings, templates,
  regular expressions and comments are tokens with `terminated` false. One master regex reads the simple tokens; a
  hand scanner reads strings, templates, regular expressions and JSX.
- **Rescanning:** **TypeScript** cannot be tokenized without the grammar. The parser calls the rescanning entry points
  of `TokenStream` where the grammar decides, as the **TypeScript** compiler does: `rescan_slash` (regular expression
  or division), `rescan_template` (the `}` that ends a substitution), `rescan_greater` (`>>` and `>=` in expressions,
  never in type arguments), `rescan_less`, and the JSX scans `rescan_jsx_text`, `rescan_jsx_identifier`,
  `rescan_jsx_attribute_value`.
- **Parser:** recursive descent with precedence climbing, never raising. An unparseable region becomes an `error`
  node that ends at the next `;` of its level, at a line break before a statement or member keyword, or after a
  balanced `{...}`. Nesting deeper than `MAX_DEPTH` (100) becomes one `error` node. Ambiguities (arrow or
  parenthesised expression, `<` as type arguments, contextual keywords) follow the compiler's own lookahead rules.
- **ASI:** each statement records field `terminator`: `explicit`, `asi_newline`, `asi_brace`, `asi_eof` or `none`,
  with the offset of the virtual semicolon, where `TSGOOGLE-X8` reports and `insert_semicolons` writes.
- **Scopes:** `scopes.py` builds the bindings of each scope and their references (read, write, call, type position)
  in one walk, so rules tell shadowed built-ins, reassigned and unused bindings apart without types. Unbound names are
  globals; `constants.py` lists the built-ins rules treat as known.
- **JSDoc:** `jsdoc.py` parses each `/** */` block (description, tags, types, parameter names) and attaches it to the
  declaration it precedes, skipping decorators and `export`.
- **Module index:** `facts.py` stores per-file facts (imports, exports, classes, ambient names, references) without
  positions; `ModuleIndex` links them once per run, resolving relative and aliased specifiers to project files.
- **Verifier:** `TypeScriptVerifier` holds the two proofs of a safe fix: whitespace (same non-whitespace tokens,
  `//` comments still end a line, same statement terminators) and normalised tree (same tree modulo quotes, escapes,
  number spelling, optional parentheses, ASI against `;`, `new X` against `new X()`, `<T>x` against `x as T`). Each
  safe fixer names its proof in its `proof` attribute; neither proof accepts more `error` nodes than before. A third
  proof, `comments_proof` (same code tokens and directives, same parse measured by its code), is run by the unsafe
  documentation fixers themselves, since **JCCS** only checks the health of an unsafe fix. `bindings_proof` (every
  use resolves to the same declaration; with a `renames` mapping, after aligning the tokens across the new names and
  a written-out shorthand) and `span_proof` (nothing outside the rewritten node changed) serve the unsafe code fixers
  the same way.
- **Speed:** every derived model (lines, scopes, JSDoc, naming entities, nodes by kind) is built once per file through
  `unit_memo`, and project models once per run through `project_memo`. `UnitMemo.clear` releases a unit when its file
  is done. Walks use explicit stacks, tokens and nodes are slotted dataclasses, and no module-level cache holds a unit.
  The `hints` hook reads two JSON files and never lexes a source, so the module index is linked before `--parallel`
  workers start.

## For contributors: add a rule

1. Find the exact section of the guide that states the rule. A rule its guide does not state belongs to another set:
   a ruleset never mixes conventions.
2. Reuse a primitive of **JCCS** or of `jccs_typescript/primitives/` with arguments; add a parameter rather than a
   primitive. A safe fixer must pass one of the two verifier proofs; any other token change is `unsafe`.
3. Write `jccs_typescript/rulesets/<set>/<category>/<name>.ini` (schema 4), with the next free code of the category
   letter, `[standard] ref` set to the HTML anchor of the section, and at least one `good` and one `bad` example. A
   heuristic rule also has a `good` example of what it must not report (a shadowed `Array`).
4. Run `jccs addons --test typescript` and the suite, then `scripts/generate_docs.py`, and add a line to the
   [changelog](CHANGELOG.md).

## See also

- [Use addons](../../docs/guides/addons.md): install, enable and inspect addons
- [Suppress findings](../../docs/guides/suppressing-findings.md): inline directives, native forms and their policy
- [`google` rules](docs/rules/google/README.md): every rule of the Google set, by category
- [`core` rules](docs/rules/core/README.md): every rule of the TypeScript team set, by category
- [Changelog](CHANGELOG.md): the changes of each version of the addon
