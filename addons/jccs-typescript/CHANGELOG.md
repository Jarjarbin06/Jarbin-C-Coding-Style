# Changelog

All notable changes to `jccs-typescript` are documented in this file. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the addon uses [semantic versioning](https://semver.org/),
independently of JCCS.

## [Unreleased]

## [1.1.2] - 2026-12-23

### Changed

- `rename` no longer renames an exported name (`export class`, `export {x}`, `export default x`) and its importers
  unless the project sets `rename_public = true` in `[jccs]` (JCCS 3.9.1): the finding stays.
- The presets `typescript:google` and `typescript:core` write `languages = typescript`, like the Python and C++
  presets: the C and Make files of a package are no longer checked.

### Fixed

- `rename` is refused when another name of a file it edits differs from the new name only by case and underscores:
  `fooBar` and `FooBar` no longer both become `foo_bar`.
- `TSGOOGLE-J2`, `J3` and `J4` leave JCCS directive comments alone, including the form JCCS reports malformed
  (`/* jccs ignore[...] */`), like the ESLint and TSLint pragmas.

## [1.1.1] - 2026-12-17

### Changed

- Internal: every constant that several modules of the addon use is defined once, in
  `jccs_typescript/constants.py`, including the built-in global tables (`globals.py` keeps the lookups); the
  constants that several modules defined with the same value are merged, and the internal error of the tsconfig
  reader is `JsoncFailure` in `jccs_typescript/errors.py`. No change of behaviour, rules or settings.

## [1.1.0] - 2026-12-15

### Added

- Native inline suppression forms of JCCS 3.5.0 (tool `eslint`): `// eslint-disable-next-line <rules>` (next
  physical line), `// eslint-disable-line <rules>` (its line), `/* eslint-disable <rules> */` ...
  `/* eslint-enable <rules> */` (block, same list); tool `tslint`: `// tslint:disable-next-line:<rules>`. ESLint,
  typescript-eslint and TSLint rule names map to the rules that check the same statement (`eqeqeq` -> `TSGOOGLE-K20`,
  `one-var` -> `TSGOOGLE-V4` and `TSCORE-S7`); other names are skipped. A form without a rule list, with a glob, and
  `tslint:disable` without a rule are reported as `jccs/ignored-suppression`. A rule list wrapped over several lines
  of a `/* */` comment is read whole. Every form ships example comments, run by `jccs addons --test`. The manifest
  needs `jccs_api` 1.2.
- Presets `typescript:google` and `typescript:core`: `[suppressions] policy = allow`, `native = all`,
  `unused = info` (preset schema 3).

### Changed

- `TSGOOGLE-T15`: a `// jccs: ignore` directive no longer exempts an `any` in the rule itself; the finding is
  suppressed by JCCS when the directive names it, and a directive for another code exempts nothing.
- `TSGOOGLE-J3`: a tool pragma in a `/* */` comment on its own line (`/* eslint-disable eqeqeq */`, which ESLint reads
  in block comments only) is no longer reported.

## [1.0.0] - 2026-12-13

### Added

- Language `typescript` with the kinds `typescript:source` (`*.ts`, `*.mts`, `*.cts`), `typescript:declaration`
  (`*.d.ts`, `*.d.mts`, `*.d.cts`, which win over `*.ts` by the specific-claim rule of JCCS 3.4) and
  `typescript:tsx` (`*.tsx`, the only kind with JSX). Requires `jarbin-c-coding-style>=3.4,<4`.
- Pure-Python TypeScript frontend, with no Node.js and no `tsc`: lossless lexer with parser-driven rescanning of
  regular expressions, template literals, `>` operators and JSX; error-tolerant parser of the modules, declarations,
  classes, statements, expressions, types and JSX of TypeScript 5.x, with automatic semicolon insertion recorded on
  every statement, error nodes with recovery and a nesting limit; scopes and references, JSDoc blocks attached to
  their declarations, per-file facts and a module index that resolves relative and `paths` specifiers; a tolerant
  reader of `tsconfig.json` (comments, trailing commas, `extends` inside the project) and `package.json`.
- Ruleset `google` (Google TypeScript Style Guide, default, prefix `TSGOOGLE-`): 210 rules (106 automatic, 68
  heuristic, 36 manual) in source file basics (6), source file structure (25), variables and objects (17), classes
  (27), functions (21), literals and coercion (12), control structures (20), other features (15), naming (21), type
  system (21), toolchain (2), comments (20) and policies (3).
- Ruleset `core` (TypeScript team guidance: wiki Coding guidelines, Handbook Do's and Don'ts and More on Functions,
  prefix `TSCORE-`): 39 rules (26 automatic, 10 heuristic, 3 manual) in names (8), types (3), `null` and `undefined`
  (1), flags (1), comments (1), strings (1), general constructs (1), style (9), Do's and Don'ts (9) and functions (5).
- Presets `typescript:google` and `typescript:core`: their ruleset, `exclude = node_modules, dist, build` and
  `fail_on = minor`; they leave `languages` and every rule argument alone.
- Configuration keys of `[addon:typescript]`: `tsconfig` (default `tsconfig.json`), `entry_points` (default: the
  `main`, `types` and `exports` of `package.json`) and `test_files` (default `*.test.ts`, `*.spec.ts`, `*_test.ts`,
  `**/__tests__/**`), validated when the configuration loads: a path that leaves the project or an invalid glob stops
  the run with exit code 3 at the line of the key (`typescript:E0001`); a rule argument combination a primitive
  cannot use is `typescript:E0002`, an unreadable tsconfig `typescript:E0003`.
- `typescript:` primitives shared by both rulesets and parameterised per rule (layout, naming, declarations, classes,
  functions, expressions, control flow, modules and the export graph, types, comments and JSDoc).
- Fixers verified before writing by a whitespace proof or a normalised-tree proof: safe `reindent`, `place_braces`,
  `fix_spacing`, `fix_blank_lines`, `split_block_line`, `requote`, `normalize_escapes`, `number_prefix`,
  `insert_semicolons`, `remove_semicolons`, `add_class_semicolon`, `new_parens`, `arrow_parens`, `as_assertion`,
  `parens`, `jsdoc_layout`, `normalize_whitespace`, `reindent_comment`, `add_switch_default`, `strict_equality`
  (operands of one type); unsafe, never applied by `--fix`: `add_braces`, `split_declarations`, `var_to_let`,
  `let_to_const`, `strict_equality` (other operands), `error_new`, `remove_public`, `array_type`, `primitive_types`,
  `type_to_interface`, `remove_annotation`, `double_assertion`, `export_type`, `remove_double_negation`.
  `var_to_let` writes `const` when no name of the statement is assigned again and, like ESLint `no-var`, leaves a
  `var` alone when the name is declared twice in its function, used outside its block or before its declaration,
  captured by a closure in a loop, declared without a value in a loop, a global of a script, declared in a `switch`
  case or a body without braces, or ambient. `var_to_let` and `let_to_const` run
  `TypeScriptVerifier.bindings_proof` on the fixed text (every reference resolves to the same declaration, no
  duplicate block-scoped declaration is created, no new use before declaration) and propose nothing when it fails.
  `add_braces` puts the closing brace after the comment that ends the body's last line.
- `normalize_whitespace` (`TSGOOGLE-B2`) replaces every forbidden whitespace character of the reported line: a tab of
  the indentation by two spaces, other characters in code by one space, characters in a string or an untagged
  template by their escape (`\t`, `\u00a0`); it leaves the line alone when one of them is in a comment, JSX, a
  regular expression or a tagged template, or is a non-ASCII character in a string without a comment near it
  (`TSGOOGLE-B6`). `reindent_comment` (`TSGOOGLE-J2`, a review item fixed by `--fix`) indents an own-line comment
  like the code line after it. `TSCORE-S9` also checks own-line `//` comments and JSDoc, indented like the statement
  or member after them, and `reindent` fixes them; both move a multi-line JSDoc as a whole. `add_switch_default`
  (`TSGOOGLE-K17`) appends an empty `default:` to a switch whose last clause cannot fall through. `requote` swaps the
  quotes of a JSX attribute string whose value does not hold the wanted quote. `strict_equality` (`TSGOOGLE-K20`) is
  safe when both operands have one type the syntax shows (`typeof x == 'string'`, two literals of one type); for any
  other comparison it is an unsafe fallback, applied with `--unsafe-fixes` once it proves only the operator changed.
- Normalised-tree proof: an empty `default:` that ends a `switch` is dropped, and `==` or `!=` between operands of one
  primitive type (`typeof x`, string, template, number, bigint, boolean and `null` literals) equals `===` or `!==`.
- Unsafe documentation fixers, applied by `jccs check --fix --unsafe-fixes`: `jsdoc_template` (`TSGOOGLE-J11`)
  inserts a JSDoc template above an undocumented export, built from the code (a third-person description
  placeholder, one `@param` per parameter, `@return` only when a value is returned, no types), above its decorators
  and tool pragmas, reusing the implementation comment right above it as the description; `comment_to_jsdoc`
  (`TSCORE-C1`, `TSGOOGLE-S3`), `line_comments` (`TSGOOGLE-J3`), `remove_jsdoc_types` (`TSGOOGLE-J16`),
  `parameter_property_doc` (`TSGOOGLE-J15`) and `jsdoc_before_decorators` (`TSGOOGLE-J20`). Each proves its edits
  change only comments (`TypeScriptVerifier.comments_proof`) and proposes nothing otherwise; the Google preset finds
  nothing new in a fixed file.
- Unsafe code fixers (plan 28, milestone M2), applied by `jccs check --fix --unsafe-fixes` only, each proving its own
  edit before it proposes it with `TypeScriptVerifier.span_proof` (the text, tokens and parse outside the rewritten
  node are unchanged, no new error): `function_to_arrow` (`TSGOOGLE-F3`, `TSCORE-S1`) writes a function expression
  as an arrow function, keeping `async`, type parameters (`<T,>` in `.tsx`) and the return type, with parentheses
  where an arrow needs them, and leaves alone generators, functions using `this`, `arguments`, `new.target` or
  `super`, a function that calls its own name, a `this` parameter, a function called with `new` or whose
  `.prototype` is read, and an exported variable; `wrap_error` (`TSGOOGLE-K11`, `K12`) wraps a thrown or rejected
  string or untagged template in `new Error(...)` unless `Error` is shadowed; `remove_statement` (`TSGOOGLE-X10`)
  removes a `debugger` statement with its line, or writes `{}` for the whole body of an `if`, a loop or a label;
  `remove_constructor` (`TSGOOGLE-C11`) removes a constructor that does what the default one does, with its JSDoc
  and a blank line that would double, unless it has overloads, modifiers, parameter properties, decorators,
  comments or parameter types that may be narrower than the base class's. `add_readonly` (`TSGOOGLE-C13`) inserts
  `readonly` and proves that only that keyword was added; it leaves alone decorated properties and a class that
  stores `this`, gives it to `Object.assign` or writes a computed key of it. `value_import` (`TSGOOGLE-S17`) drops
  `type` from a type-only import used as a value, or moves the name to the value import of the same module (a new
  import line when there is none), and proves the file imports the same names from the same modules.
  `let_to_const` also fixes `TSGOOGLE-S15`: `export let x` and the `let` of a name exported by `export {x}` become
  `const` when no name of the statement is written again.
- Unsafe comment fixers `explain_empty_catch` (`TSGOOGLE-K14`: `// Describe why the error is ignored.` in an empty
  `catch` block, one indentation step deeper) and `remove_jsdoc_tags` (`TSGOOGLE-J17`: removes a tag that repeats a
  TypeScript keyword, and a JSDoc left empty; a tag followed by text stays), proven by `comments_proof`.
  `normalize_whitespace` gets an unsafe fallback for a line whose forbidden characters sit only in comments and in
  code whitespace: the characters of the comments become spaces too, once `comments_proof` holds.
- Unsafe renames inside one file (plan 28, milestone M3), applied by `jccs check --fix --unsafe-fixes` only:
  `rename` gives the name a naming check reports the form the check computed (diagnostic data `rename`: the style
  through the shared case converter of **JCCS**, a forbidden prefix or suffix dropped, `$` dropped but the observable
  suffix, `args` for `arguments`, the `_` of a used binding dropped) for `TSCORE-N3` to `N7` and `TSGOOGLE-N3`, `N4`,
  `N9`, `N10`, `N12` to `N15`, `N17` to `N19`, `F14`. It renames a variable, parameter, function, type parameter or
  namespace import with every use of the file (types, `typeof`, JSX tags, decorators, JSDoc `@param` and `{@link}`;
  a shorthand `{x}` becomes `{x: newX}`), an enum member with its `E.x`, `E['x']` and `E.x` type uses, and a
  `private` member, or a static member of a class that is not exported, with its `this.x` and `Class.x` accesses. It
  leaves alone exported and `export {x}` names, globals of a script, `declare` names, overloads, named imports, a new
  name declared in a scope the name is used in, an enum whose keys are read, decorated, `override` and `abstract`
  members, a member a base or a subclass declares (in another file too, through the project index), bracket
  accesses, and files with `eval` or `with`. `private_modifier` (`TSGOOGLE-C12`) writes `#x` as `private x` with every
  access of the class body, unless the member is static, used in `#x in obj`, or `x` is a member of the class, of a
  base or of a subclass. Both prove their edit with `TypeScriptVerifier.bindings_proof`, which takes a `renames`
  mapping: the tokens are aligned across the new names, a written-out shorthand and the inserted `private`, and every
  use must resolve to the same declaration under its new name.
- Unsafe fixes across files (plan 28, milestone M5), applied by `jccs check --fix --unsafe-fixes` only, as one fix per
  finding whose edits of every file are shown, written, journalled and rolled back together: `rename` now renames an
  exported name, a class, an interface, a type alias or an enum (`TSCORE-N1`, `N2`, `TSGOOGLE-N5`, `N11`, and the
  exported names of the checks of the file-local renames) in its file and in every importer of the project: named
  import specifiers and their uses, `export {x} from` and `export *` chains, `ns.x` accesses and `ns.X` types through
  a namespace import; the naming check proposes `User` for an interface `IUser`. `named_export` (`TSGOOGLE-S12`)
  turns `export default function foo` and `export default class Foo` into named exports and `export {x as default}`
  into `export {x}`, and writes each default import as a named import (`import {foo as bar}` for another local name,
  `{default as x}` and `export {default} from` too). Both refuse public entry points on the chain, modules loaded by
  `import()`, `require` or `import('./m').T`, namespace re-exports, a namespace import read as a whole or through
  `ns.default`, a new name the module already exports or an importer declares, merged declarations, decorated classes,
  files with `declare global`, lower-case names written as JSX tags, and (`named_export`) anonymous defaults and
  framework files that need a default export (`pages/`, `app/**/page.*`, `routes/`, `*.stories.*`, `*.config.*`).
  Each file is proven (`bindings_proof`, or the import-table proof of `named_export`), then the module index is
  linked again on the fixed files and every import and re-export must reach the same declaration under its new name.
- `rename` (file and project renames) also rewrites the backticked mentions `` `old` `` in the comments of the
  renamed scope (the enclosing function of a local, the whole file of a module name, every file a project rename
  edits), so a documentation placeholder such as ``Describes `not_found`.`` names the new spelling; mentions stay when
  another binding of the file has the name. `TypeScriptVerifier.bindings_proof` with `renames` now also compares the
  comments: they may differ only where a renamed name is written as `` `x` ``, `@param x` or `{@link x}`.
- Self-test cases of `jccs addons --test typescript`: `tokens-lossless`, `regex-or-division`, `asi`,
  `parser-recovery`, `type-arguments`, `verifier-refuses` and `settings-error`.
- Rule reference pages in `docs/rules/google/` and `docs/rules/core/`, generated by `scripts/generate_docs.py`
  (`--check` lists stale pages; `make docs` of JCCS runs it), with an `id` anchor per rule code.
- Its own JarTest suite (`tests/`): `CONTRACT`, `UNITS` (lexer, parser, ASI, scopes, JSDoc, tsconfig reader, facts,
  module index, verifier, memo, robustness, performance, primitives, fixers), `RUNS` (kinds, project settings,
  export graph) and `DOCS` (rule pages up to date, every rule listed with its anchor, links of the README and of this
  file).
- Manual review items asked only where they apply, through the node filters of rule schema 5 (so the rule files
  need **JCCS** 3.4): `where.field.<name>` for side-effect (`TSGOOGLE-S6`) and namespace imports (`S9`), imports
  that climb parent directories (`S8`), renamed import specifiers (`S11`), ambient namespaces (`S21`), private static
  methods (`C7`), `[Symbol.iterator]` methods (`C24`), non-private properties (`C25`), parameters with a default
  value (`F12`), logical expressions that mix operators without parentheses (`K7`), `as` assertions other than `as
  const` (`X1`), variables without a type annotation (`T3`), exported declarations (`Y2`) and constrained type
  parameters (`TSCORE-H2`); `where.min_lines = 41` for functions over 40 lines (`F19`); `where.context` for
  assignments in conditions (`K4`), array patterns of parameters (`V9`) and object literals in initializers (`T8`).
  The frontend gives the fields these filters read: `parent_relative`, `renamed`, `computed_key`,
  `has_initializer`, `has_constraint` and `mixed`.
- `TSCORE-S9` checks the closing `}` or `]` that starts a line (blocks, class, interface, enum, namespace and
  `switch` bodies, type, object and array literals): it is indented like the line of its opening bracket, and
  `typescript:reindent` fixes it with the other lines.
- Safe fixes of plan 28, milestone M4, proven by the normalised-tree proof: `number_prefix` removes a leading zero
  (`TSGOOGLE-P5`: `010` to `0o10`, `08` to `8`, `00` to `0`; not a BigInt); `normalize_escapes` rewrites a legacy
  octal escape (`TSGOOGLE-B4`: `\012` to `\n`, `\101` to `\x41`, `\8` to `8`; not above `\377` nor a digit after
  `\0`) and writes a printable non-ASCII character instead of its escape (`TSGOOGLE-B5`, a review item; not combining
  marks, format characters, variation selectors, nor a file that is not valid UTF-8); `join_continuations`
  (`TSGOOGLE-P2`) removes a line continuation from a string or an untagged template; `namespace_keyword`
  (`TSGOOGLE-S22`) writes `namespace Foo` for `module Foo`. The tree proof now equals `module Foo` and
  `namespace Foo`, and joins a UTF-16 surrogate pair written as two escapes into one code point (`TSGOOGLE-B5` and
  `B6` read such a pair as one character too).
- Unsafe fixes of plan 28, milestone M4: `optional_undefined` (`TSGOOGLE-C15`) adds `|undefined` to an optional
  parameter property; `add_annotation` (`TSGOOGLE-T5`) writes the return type of an exported function that returns
  literals of one type (`Promise<...>` when `async`); `callback_types` (`TSCORE-D4`) writes `void` for the `any`
  return of a callback type; `inline_type_parameter` (`TSCORE-D2`) removes an unused type parameter of a function,
  class, interface or type alias that is not exported nor merged, with its type arguments in the file, each edit
  proven by `TypeScriptVerifier.span_proof`; `primitive_types` writes `object` for `Object` when the check sets the
  new `object_type = object` parameter of `typescript:types` (`TSCORE-D1`; `TSGOOGLE-T19` leaves `Object`);
  `remove_annotation` also removes the inferrable annotation of a class field, which `TSGOOGLE-T1` now reports (not
  `declare`, `abstract`, optional or definite fields); `split_declarations` keeps each comment with the declarator it
  follows (proven by `span_proof`).
- Unsafe comment fixes of plan 28, milestone M4, each proven by `TypeScriptVerifier.comments_proof`:
  `split_jsdoc_tags` (`TSGOOGLE-J9`) puts every block tag at the start of its own line; `third_person`
  (`TSGOOGLE-J14`) conjugates the first verb of a function description; `parameter_name_comment` (`TSGOOGLE-J19`)
  writes `/* name= */` before the value; `unbox_comment` (`TSGOOGLE-J4`) removes rows and borders drawn with
  characters (not license headers or diagrams); `line_comments` also rewrites a JSDoc that documents nothing
  (`TSGOOGLE-J1`, not `@type` casts or tool pragmas) and a one-line block comment that ends a line of code, which
  `TSGOOGLE-J3` now reports (not parameter-name comments or pragmas). `jsdoc_layout` leaves a `/*****` box to
  `unbox_comment`.
- Unsafe code fixes of plan 28, milestone M4, applied by `jccs check --fix --unsafe-fixes` only, each proving its own
  edit (`span_proof`, a removal-aware `bindings_proof`, or the new reorder proof): `function_to_arrow` also writes
  `function () {...}.bind(this)` as an arrow (`TSGOOGLE-F6`); `arrow_to_declaration` (`TSGOOGLE-F1`),
  `block_body` (`TSGOOGLE-F4`), `spread_call` (`TSGOOGLE-F15`), `remove_trailing_parameters` (`TSGOOGLE-N16`, with
  the `@param` tags), `explicit_coercion` (`TSGOOGLE-P7`, `P9`), `concat_to_template` (`TSGOOGLE-P3`), `plain_enum`
  (`TSGOOGLE-X9`), `assertion_to_annotation` (`TSGOOGLE-X4`), `drop_new` (`TSGOOGLE-X7`), `constructor_to_literal`
  (`TSGOOGLE-V5`, `V10`), `omit_destructured` (`TSGOOGLE-V6`), `export_declaration` (`TSGOOGLE-S14`),
  `require_to_import` (`TSGOOGLE-S23`, `S24`), `hoist_import_type` (`TSGOOGLE-S19`), `relative_specifier`
  (`TSGOOGLE-S7`), `move_items` (`TSGOOGLE-S1`, `TSCORE-T2`), `parameter_property` (`TSGOOGLE-C14`),
  `move_field_initializer` (`TSGOOGLE-C16`) and `static_receiver` (`TSGOOGLE-C9`). The fixes of heuristic checks
  are review item fixes. An import editor adds a name to an import of the same module or a new line to the import
  section, and an item mover moves a top-level item with its attached comments and repairs the blank lines.
- `TSGOOGLE-K10` reports an error class called without `new` through a namespace import (`errors.MyError('m')`),
  resolved with the module index, and `error_new` writes `new errors.MyError('m')`. `TSGOOGLE-S7` findings carry the
  resolved file as their `target` data.
- Unsafe fixes (plan 28, milestone M6): `add_annotation` (`TSGOOGLE-T4`: `export const r = new Registry()` gets
  `: Registry` for a class of the file without type parameters), `inline_nullable` (`TSGOOGLE-T6`: `null` or
  `undefined` leaves a file-local alias and is added at every use, proven by `bindings_proof`), `callback_types`
  (`TSCORE-D5`: the `?` of an optional callback parameter), `inline_type_parameter` (`TSCORE-H1`: the single use
  becomes the constraint, `unknown` without one), `function_type` (`TSCORE-H5`: `Function` becomes
  `(...args: unknown[]) => unknown`), `merge_overloads` (`TSCORE-D8` optional trailing parameters, `D6` the longest
  callback, `D9` a union type, `D7` the general overload moved last), and the documentation fixes `fix_param_names`
  (`TSGOOGLE-J6`), `markdown_list` (`TSGOOGLE-J7`) and `explain_escape` (`TSGOOGLE-B6`). The tree proof compares a
  quoted, computed string or identifier property name by its string value (never `['constructor']` in a class or
  `['__proto__']` in an object literal).
- Fixes of plan 28, milestone M6: `property_keys` writes a quoted or computed string class member name as an
  identifier (`TSGOOGLE-C23`, safe, proven by the tree proof) and, unsafe, unquotes or quotes every key of a mixed
  object literal (`TSGOOGLE-V13`) and writes `{a: a}` in a parameter pattern as `{a}` (`TSGOOGLE-V16`). Unsafe:
  `number_parse` (`TSGOOGLE-P10`, `P11`: `Number(s)`), `error_cause` (`TSGOOGLE-K16`: `{cause: e}` for a value known to
  be an error), `move_default_last` (`TSGOOGLE-K18`), `for_in_to_keys` (`TSGOOGLE-V11`, `TSCORE-G1`),
  `rest_parameter` (`TSGOOGLE-F13`), `pattern_default` (`TSGOOGLE-V8`, `V17`), `export_after_destructuring`
  (`TSGOOGLE-V7`), `remove_export` (`TSGOOGLE-S13`, `TSCORE-T3`: only in a module another project file imports, the
  index read again), `inline_accessors` (`TSGOOGLE-C21`) and `member_to_local` (`TSGOOGLE-C3`); `move_field_initializer`
  moves a field initializer that reads a parameter property into the constructor (`TSGOOGLE-C17`), `static_receiver`
  calls a static method on its declaring class (`TSGOOGLE-C8`, whose findings carry the class as `owner` data), and
  `named_export` also turns `export default x;` into `export {x};` and `export {x as default} from` into
  `export {x} from`.
