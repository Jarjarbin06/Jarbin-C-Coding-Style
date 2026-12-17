# 27: TypeScript addon

Code:    addons/jccs-typescript/
Plans:   03-rule-system.md, 07-automatic-fixing.md, 09-performance.md, 11-testing-and-quality-assurance.md,
         18-addon-system.md, 19-public-api.md, 20-language-frontends.md, 21-extension-registries.md, 22-rulesets.md,
         23-python-addon.md, 24-cpp-addon.md, 25-inline-suppression.md, 26-check-speed.md, 28-fix-coverage.md
Checked: 2026-12-17
Status:  partial (left: the real-world corpus gate TS-28, `scripts/corpus.py` not written; the ESLint parity suite of
         section 13.1)
Version: jccs-typescript 1.1.0 (M0 to M6 in 1.0.0 after JCCS 3.4.0; M7, the ESLint forms, in 1.1.0 with JCCS 3.5.0)
Prefix:  TS-

How the official addon `jccs-typescript` checks TypeScript sources: a hand-written lossless lexer and error-tolerant
parser behind the frontend interface of plan 20, shared parameterised primitives, and two rulesets that each hold
only what their own guidance states, `google` (the Google TypeScript Style Guide, default) and `core` (the written
style guidance of the TypeScript core team).

## 1. Purpose and scope

Plans 23 and 24 gave Python and C++ an official addon each. This plan does the same for TypeScript: it reads both
requested guides statement by statement (sections 9 and 10), classifies what a style checker can decide without a
type checker, and decides the addon that enforces the answer.

In scope:

| Topic              | Content                                                                                                                                           |
|--------------------|---------------------------------------------------------------------------------------------------------------------------------------------------|
| Distribution       | `addons/jccs-typescript/`, package `jccs_typescript`, entry point `typescript`, its own version and CHANGELOG (ADD-20)                            |
| Language           | `typescript` with the kinds `typescript:source`, `typescript:declaration` and `typescript:tsx`                                                    |
| Frontend           | Lossless lexer with parser-driven rescanning, error-tolerant parser with automatic semicolon insertion, vocabulary, facts, module index, verifier |
| Project files      | `tsconfig.json` and `package.json` read once per run (path aliases, public entry points)                                                          |
| Primitives         | Vanilla TEXT, TOKENS, SYNTAX and REPOSITORY primitives reused; `typescript:` primitives with parameters shared by both sets                       |
| Fixers             | Safe fixers proven by the verifier (whitespace, or an unchanged normalised tree); token-changing fixers as `unsafe`                               |
| Rulesets           | `typescript:google` (prefix `TSGOOGLE-`, default) and `typescript:core` (prefix `TSCORE-`), each holding only rules stated by its own guidance    |
| Presets            | `typescript:google`, `typescript:core`                                                                                                            |
| Configuration      | `[addon:typescript]` keys                                                                                                                         |
| JCCS prerequisites | Multi-dot globs and specific claims for file kinds, in JCCS 3.4.0 (section 6)                                                                     |
| Quality            | Errors, self-test cases, JarTest suites, robustness corpus, performance targets, documentation                                                    |
| Suppression        | Native `eslint-disable` forms for the inline suppression of plan 25, in `jccs-typescript` 1.1.0 (section 11.3)                                    |

A ruleset never mixes conventions (TS-10): `google` holds only rules the Google guide states, `core` only rules the
TypeScript team's own pages state, and each rule cites the exact section of its guide in `[standard] ref`. A rule
exists in a set only when that set's guide states it, even when the other guide covers the topic. Users combine
conventions by adding single rules of another set with `[rules] enable` (SET-09). Only primitives are shared across
sets, through their parameters (TS-11).

Out of scope:

| Topic                                                                                                                     | Reason                                                                                                                                                               |
|---------------------------------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Type checking, inference, assignability, overload resolution                                                              | Needs the TypeScript compiler; JCCS is a style checker (plan 04 §1). Rules that need types are heuristic on a syntactic subset or not rules (sections 9.6 and 10.13) |
| Running `tsc`, Node.js or any npm package                                                                                 | No native or Node dependency (TS-02)                                                                                                                                 |
| JavaScript files (`*.js`, `*.mjs`, `*.cjs`, `*.jsx`)                                                                      | A later, separate addon (TS-21), even though the Google page is now titled "TS/JS Style Guide"                                                                       |
| Embedded TypeScript (Vue, Svelte, Astro single-file components, Angular templates, Markdown code blocks)                  | One language per file (plan 20, LIMIT)                                                                                                                               |
| Formatting whole files (Prettier, dprint, clang-format)                                                                   | JCCS fixes findings one by one (plan 07); neither guide states a full format                                                                                         |
| Module resolution of packages (`node_modules`, `exports` maps of dependencies)                                            | Only project files are read (CPP-06 principle); external modules are opaque                                                                                          |
| Rules of tools the guides do not state (typescript-eslint presets, the dprint configuration of the TypeScript repository) | Not guidance (section 2.3, TS-29)                                                                                                                                    |
| Designing inline suppression                                                                                              | JCCS core feature (plan 25); native forms declared in 1.1.0 (section 11.3)                                                                                           |

## 2. Sources and classification

### 2.1 Sources

| Source                                 | Location                                                                                                                                             | Version used                                                                                      |
|----------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------|
| Google TypeScript Style Guide          | `https://google.github.io/styleguide/tsguide.html` (page heading "TS/JS Style Guide"; source `tsguide.md` of `google/styleguide`, branch `gh-pages`) | Page read on 2026-12-12 (no version number; `tsguide.md` last changed 2026-12-07)                 |
| TypeScript wiki, Coding guidelines     | `https://github.com/microsoft/TypeScript/wiki/Coding-guidelines`                                                                                     | Page read on 2026-12-12 (last edit 2021-05-24, commit `5bd8d0c`)                                  |
| TypeScript Handbook, Do's and Don'ts   | `https://www.typescriptlang.org/docs/handbook/declaration-files/do-s-and-don-ts.html` (source in `microsoft/TypeScript-Website`, branch `v2`)        | Page read on 2026-12-12 (source last changed 2023-07-11)                                          |
| TypeScript Handbook, More on Functions | `https://www.typescriptlang.org/docs/handbook/2/functions.html`                                                                                      | Page read on 2026-12-12; only its "Rule:" callouts and "always" statements are used (section 9.1) |

Each ruleset names its guide in its `[standard]` (`name`, `version` = the date above, `url`); each rule file cites its
section in `[standard] ref` (the HTML anchor without `#`, such as `use-single-quotes`) and links it with `docs_url` (the
page URL plus the anchor). A `core` rule from a Handbook page names that page through its `docs_url`: the rule-level
`[standard]` holds `ref` only.

### 2.2 Detection classes

| Class        | Meaning in this plan                                                                                                         | `detection` |
|--------------|------------------------------------------------------------------------------------------------------------------------------|-------------|
| automatic    | Decided from tokens and the syntax tree of the project files, with no false positive on valid code                           | `automatic` |
| heuristic    | Decided with a stated approximation (unknown types of imported names, no inference, names outside the project); MAY be wrong | `heuristic` |
| manual       | Needs human judgement; reported as a review item by the vanilla `manual_review` primitive                                    | `manual`    |
| out of scope | Needs type checking, data flow, the build or the version history; not a rule of this addon                                   | -           |

Classification rules:

- A statement about a built-in name (`Array`, `Object`, `Error`, `parseInt`, `eval`) is automatic when the name is
  unshadowed in the file: no local binding, parameter, import or `declare` of that name (the scope table of
  section 5.6). A shadowed name is never reported.
- A statement that needs the type of an expression (enum values coerced to boolean, `for...in` over an array, the
  return value of a concise arrow body) is heuristic when a syntactic subset is decidable, and out of scope otherwise.
- A heuristic rule gives review items, not findings: they fail a run only with `--strict` or `strict_heuristics`
  (`docs/concepts/findings-and-review-items.md`). Version 1.0.0 ships every automatic, heuristic and manual rule of
  both rulesets (TS-24).
- The examples of the Google guide are not normative, and optional formatting choices seen in them "must not be
  enforced" (`#guide-notes`): a rule follows the text, and the examples only settle an ambiguity of the text.
- The Google guide reads RFC 2119 words, with "prefer" as should and "avoid" as should not, and imperative sentences
  as must (`#terminology-notes`). Strength does not change the class; it sets the severity (section 10.1).

### 2.3 What "the TypeScript core team's official style guidance" is

The TypeScript team publishes no single style guide for users. The `core` set is built from the written pages of the
team, and only those:

| Document                     | Role in `core`                                                                            | Caveat                                                                                                                                                                                                                                                                                         |
|------------------------------|-------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Wiki "Coding guidelines"     | Names, types, `null`, flags, comments, strings, general constructs, style                 | Its banner says it is the house style of the compiler code base and not a prescriptive guideline for the community; 14 of its 40 statements are internal to that code base (components, `diagnosticMessages.json`, `ts.*` helpers, no classes in the pipeline) and are not rules (section 9.6) |
| Handbook "Do's and Don'ts"   | Declaration typing: boxed types, unused type parameters, `any`, callback types, overloads | Written for declaration files; its statements hold for any type declaration, so the rules apply to every kind and a project narrows them with `[rule:<id>] include` / `exclude` globs (TS-23)                                                                                                  |
| Handbook "More on Functions" | The "Rule:" callouts on generics and overloads that the two pages above do not state      | Tutorial callouts; the statements that repeat Do's and Don'ts (unions over overloads, optional callback parameters, `object` over `Object`) are not separate rules                                                                                                                             |

Not sources of `core` (TS-29): the `.dprint.jsonc` and `eslint.config.mjs` of `microsoft/TypeScript`. They are tool
configuration of one repository (its `main` branch is now the Go compiler), they borrow typescript-eslint presets the
team did not write, and they contradict the wiki in places (camelCase or PascalCase functions, leading `_` allowed).
Where the wiki is silent (semicolons, trailing commas, line endings, `let` versus `var`), `core` has no rule; a
project that wants the repository's formatter settings adds rules of another set; no ruleset is built from that
configuration (TS-29).

Why `google` is the default (TS-13): it is a complete, maintained, public guide for user code; the wiki says it is
not one, and has not changed since 2021.

## 3. Distribution and layout

### 3.1 Tree

```text
addons/jccs-typescript/
  pyproject.toml               distribution jccs-typescript, entry point typescript, dependency jarbin-c-coding-style>=3.4,<4
  CHANGELOG.md                 Keep a Changelog
  README.md                    install, enable, rulesets, presets, settings, kinds
  jccs_typescript/
    __init__.py
    addon.py                   manifest (ADDON); imports only jccs_api (ADD-07: cheap)
    constants.py               shared constants: settings, kinds, aliases, built-in global tables, patterns
    frontend.py                TypeScriptFrontend: hooks of plan 20 §4.1
    lexer.py                   lossless scanner, rescanning entry points (slash, template, greater-than, JSX)
    parser.py                  error-tolerant recursive-descent parser, ASI, statements, expressions
    type_syntax.py             parser of type syntax (unions, conditional, mapped, template literal types)
    jsx.py                     JSX elements, attributes and text (kind typescript:tsx only)
    nodes.py                   node kinds, fields, vocabulary, common aliases, contexts
    scopes.py                  bindings per scope: declarations, imports, parameters, shadowing, references
    jsonc.py                   tolerant reader of tsconfig.json (comments, trailing commas)
    project.py                 tsconfig and package.json reading: path aliases, entry points
    jsdoc.py                   JSDoc blocks, tags and attachment to declarations
    facts.py                   per-file facts (JSON) and ModuleIndex (link)
    verifier.py                TypeScriptVerifier: whitespace and normalised-tree proofs
    globals.py                 lookups in the built-in global tables of constants.py (is_builtin, is_error_class)
    primitives/                one module per family (naming, layout, classes, functions, types, ...); PRIMITIVES
    fixers/                    safe and unsafe fixers; FIXERS
    errors.py                  addon errors (section 12.1)
    selftest.py                self-test cases (section 12.2)
    rulesets/
      google/ruleset.ini       [ruleset] name = google, code_prefix = TSGOOGLE-, default = true; [standard]
      google/<category>/<name>.ini
      core/ruleset.ini         [ruleset] name = core, code_prefix = TSCORE-, default = false; [standard]
      core/<category>/<name>.ini
    presets/
      google.ini
      core.ini
  docs/rules/                  generated rule pages (jccs_api.docs.generate_rule_pages)
  tests/                       JarTest suite (section 13)
  scripts/corpus.py            downloads the pinned real-world corpus (never committed)
```

### 3.2 Packaging

| Item           | Value                                                                             |
|----------------|-----------------------------------------------------------------------------------|
| Distribution   | `jccs-typescript` (ADD-02)                                                        |
| Entry point    | `[project.entry-points."jccs.addons"] typescript = "jccs_typescript.addon:ADDON"` |
| Import package | `jccs_typescript`                                                                 |
| Dependencies   | `jarbin-c-coding-style>=3.4,<4` only; no native or Node dependency (TS-02)        |
| Python         | `>=3.12`, like JCCS                                                               |
| API            | `api=1`; `jccs_api.require(...)` with the revision JCCS 3.4.0 ships (section 6)   |
| Build backend  | hatchling, like `addons/jccs-sample/`                                             |
| Imports        | `jccs_api` only; `check_manifest` refuses any `sources` import (plan 19)          |

### 3.3 Manifest

```python
from jccs_api import Addon, ConfigKey, Language, ref

ADDON = Addon(
    name="typescript",
    api=1,
    title="TypeScript",
    summary="Google TypeScript Style Guide and TypeScript team guidance checks for TypeScript sources.",
    homepage="https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/tree/main/addons/jccs-typescript",
    issues="https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/issues",
    docs_url="https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/blob/main/addons/jccs-typescript/docs/rules/{set}/README.md#{code}",
    languages=(
        Language(
            name="typescript",
            kinds={
                "source": ("*.ts", "*.mts", "*.cts"),
                "declaration": ("*.d.ts", "*.d.mts", "*.d.cts"),
                "tsx": ("*.tsx",),
            },
            frontend=ref("jccs_typescript.frontend:TypeScriptFrontend"),
            comment_syntax=("//",),
            project_files=("tsconfig.json", "package.json"),
        ),
    ),
    primitives=ref("jccs_typescript.primitives:PRIMITIVES"),
    fixers=ref("jccs_typescript.fixers:FIXERS"),
    rulesets="rulesets",
    presets="presets",
    config=(
        ConfigKey("tsconfig", "str", default="tsconfig.json", description="Path of the tsconfig file read for path aliases."),
        ConfigKey("entry_points", "list", default=(), description="Modules whose exports are the public API."),
        ConfigKey("test_files", "list", default=("*.test.ts", "*.spec.ts", "*_test.ts", "**/__tests__/**"),
                  description="Test files."),
    ),
    errors=ref("jccs_typescript.errors"),
    selftest=ref("jccs_typescript.selftest:cases"),
    validate_settings=ref("jccs_typescript.errors:validate_settings"),
)
```

The exact `ConfigKey` arguments follow `jccs_api/addon.py:ConfigKey`; the values are the ones of section 11.2.

## 4. Language and file kinds

| Kind                     | Globs (claim strength 2)       | Notes                                                                        |
|--------------------------|--------------------------------|------------------------------------------------------------------------------|
| `typescript:source`      | `*.ts`, `*.mts`, `*.cts`       | First kind: `[files] <glob> = typescript` gives it                           |
| `typescript:declaration` | `*.d.ts`, `*.d.mts`, `*.d.cts` | Wins over `*.ts` by the specific-claim rule of JCCS 3.4.0 (section 6, TS-04) |
| `typescript:tsx`         | `*.tsx`                        | JSX syntax on; angle-bracket type assertions off                             |

- No vanilla language claims these globs, so no `languages` setting is needed (unlike `cpp`). Qt Linguist
  translation files and MPEG transport streams also use `*.ts`: JCCS does no content sniffing (plan 20 §3.3), so a
  project with such files writes `[files] translations/*.ts = none`; a binary `.ts` file is already skipped as binary
  (LIMIT).
- No shebang: a TypeScript file with `#!` is read as a source file (the lexer accepts a hashbang line), but files
  without an extension are not claimed (`ts-node` scripts write `[files]`).
- Not claimed: JavaScript (section 1), `*.vue`, `*.svelte`, `*.astro`, `*.mdx`.
- Rules use `applies_to = typescript` (every kind), or one kind: declaration-file rules narrow to
  `typescript:declaration` only where the guide says so.

## 5. Frontend

### 5.1 Requirements

The requirements of plan 04 §2 (R1 to R8) apply: lossless tokens, error tolerance, no external files, exact
positions, determinism, no native dependency, Python speed, structural facts. Added for TypeScript:

| ID    | Requirement                                                                                                                                              |
|-------|----------------------------------------------------------------------------------------------------------------------------------------------------------|
| `TR1` | Lex every construct of section 5.2 without error tokens on valid code, including regular expressions, nested template literals and JSX                   |
| `TR2` | Parse every statement, declaration, expression and type form of TypeScript 5.x (section 5.3); unknown future syntax becomes `error` nodes, never a crash |
| `TR3` | Implement automatic semicolon insertion exactly (ECMAScript §12.10) and record where it applied (section 5.4)                                            |
| `TR4` | One unparseable statement never hides the next one: recovery at `;`, at a line break before a statement keyword, and at balanced braces                  |
| `TR5` | Same output for the same files, `tsconfig` content and settings (TS-05)                                                                                  |
| `TR6` | Facts JSON-serialisable, without positions (plan 04 §10), so the cache stores them                                                                       |

### 5.2 Lexer

Token kinds (common kinds of plan 20 §5.3 where they apply): `identifier`, `private_name`, `keyword`, `number`,
`bigint`, `string`, `template_head`, `template_middle`, `template_tail`, `template_string`, `regex`, `punctuator`,
`comment`, `jsdoc`, `directive` (triple-slash `///` lines and `@ts-` comment directives), `hashbang`, `jsx_text`,
`whitespace`, `newline`, `unknown`. Trivia kinds: `whitespace`, `newline`, `comment`, `jsdoc`. The lexer never
raises; unterminated strings, templates, regular expressions and comments are tokens with `terminated` false.

TypeScript is not tokenizable without the grammar: `/` starts a regular expression or divides, `}` closes a block
or continues a template, `>` closes type arguments or starts `>>`, and `<` opens JSX in `.tsx`. The scanner exposes
rescanning entry points that the parser calls when the grammar decides, as the TypeScript compiler does (TS-06):

| Construct                      | Example                                                                                                                                                                                                            | Handling                                                                                                                                                                       |
|--------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Regular expression or division | `a / b`, `x = /ab+c/gi`, `if (x) /re/.test(y)`                                                                                                                                                                     | Scanned as `/` or `/=`; the parser calls `rescan_slash` where an expression may start, which returns one `regex` token with its flags                                          |
| Template literals              | `` `a${b}c${`d${e}`}` ``                                                                                                                                                                                           | `template_head`, `template_middle`, `template_tail`, `template_string`; the parser calls `rescan_template` at the `}` that ends a substitution, so nesting has no depth limit  |
| `>` in type arguments          | `Map<string, Set<number>>`, `a >>= 1`                                                                                                                                                                              | Always scanned as a single `>`; the parser calls `rescan_greater` in expression context to join `>>`, `>>>`, `>=`, `>>=`, `>>>=` (only when the characters are adjacent)       |
| JSX (kind `tsx`)               | `<div className="a">{x}</div>`, `<>{y}</>`                                                                                                                                                                         | `rescan_jsx_text`, `rescan_jsx_identifier` (names with `-` and `:`), `rescan_jsx_attribute_value`; JSX text keeps its whitespace in the token text                             |
| Numbers                        | `1_000_000`, `0x1F`, `0o17`, `0b1010`, `1e-7`, `.5`, `017`, `08`                                                                                                                                                   | One `number` token; separators, legacy octal and leading zeros kept as written, with fields `radix`, `legacy_octal`, `value`                                                   |
| BigInt                         | `123n`, `0xFFn`                                                                                                                                                                                                    | `bigint` token                                                                                                                                                                 |
| Strings and escapes            | `'a\'b'`, `"\u{1F600}"`, `'\x41'`, `'\0'`                                                                                                                                                                          | One `string` token; field `quote`, field `value` (the cooked text) and the list of escapes with their kinds (`special`, `hex`, `unicode`, `legacy_octal`, `line_continuation`) |
| Identifiers                    | `größe`, `abc`, `$el`, `_x`                                                                                                                                                                                        | Unicode ID_Start and ID_Continue (Python `str.isidentifier` plus `$` and ZWJ/ZWNJ), unicode escapes decoded into field `name`                                                  |
| Private names                  | `#count`                                                                                                                                                                                                           | `private_name` token                                                                                                                                                           |
| Contextual keywords            | `type`, `interface`, `declare`, `abstract`, `readonly`, `override`, `satisfies`, `accessor`, `using`, `infer`, `keyof`, `asserts`, `is`, `out`, `namespace`, `module`, `global`, `of`, `as`, `async`, `get`, `set` | `identifier` tokens; the parser gives the role and records it in field `keyword`                                                                                               |
| Reserved words                 | `class`, `const`, `enum`, `var`, `with`, `debugger`, `null`, `this`, `typeof`, `void`                                                                                                                              | `keyword` tokens                                                                                                                                                               |
| Comments                       | `// x`, `/* x */`, `/** x */`                                                                                                                                                                                      | `comment`, or `jsdoc` for `/**` (not `/**/`); field `block`                                                                                                                    |
| Directives                     | `/// <reference path="x" />`, `// @ts-ignore`, `// @ts-expect-error`, `// @ts-nocheck`                                                                                                                             | `directive` tokens with field `directive` (`reference`, `ts-ignore`, `ts-expect-error`, `ts-nocheck`, `ts-check`)                                                              |
| Hashbang                       | `#!/usr/bin/env node`                                                                                                                                                                                              | `hashbang` token, first line only                                                                                                                                              |
| Punctuators                    | `?.`, `??`, `??=`, `**=`, `...`, `=>`, `@`, `!`                                                                                                                                                                    | Longest match; `?.` not followed by a digit (`a?.5:b` is a conditional)                                                                                                        |
| Line terminators               | LF, CRLF, CR, U+2028, U+2029                                                                                                                                                                                       | `newline` tokens; field `terminator`; U+2028 and U+2029 count for ASI                                                                                                          |

### 5.3 Parser

A hand-written recursive-descent parser with precedence climbing for expressions, over the significant tokens, with
the rescanning calls of section 5.2 (TS-02, TS-06).

| Area         | Parsed                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
|--------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Modules      | `import` (default, named, namespace, side-effect, `import type`, inline `type` specifiers, import attributes `with {...}`), `export` (named, default, `export =`, `export * as ns`, re-exports, `export type`), `import x = require("y")`, `import x = A.B`, `export as namespace`                                                                                                                                                                                                                                                                                         |
| Declarations | `var`, `let`, `const`, `using`, `await using`, several declarators, definite assignment `!:`, destructuring patterns with defaults and rest, functions and overload signatures, generators, async functions, classes, interfaces, type aliases, enums (`const`, `declare`), namespaces and `module` (identifier or string name), `declare global`, ambient declarations                                                                                                                                                                                                    |
| Classes      | `extends`, `implements`, `abstract`, members with modifiers (`public`, `private`, `protected`, `static`, `readonly`, `override`, `declare`, `accessor`, `abstract`), `#private` names, properties with initialisers and `?`/`!`, methods and overloads, constructors with parameter properties, accessors, index signatures, static blocks, decorators on classes, members and parameters, `;` class elements                                                                                                                                                              |
| Statements   | Every statement: block, empty, expression, `if`, `for`, `for...in`, `for...of`, `for await`, `while`, `do...while`, `switch`, labels, `break`, `continue`, `return`, `throw`, `try`/`catch`/`finally` (optional catch binding), `with`, `debugger`                                                                                                                                                                                                                                                                                                                         |
| Expressions  | Every ECMAScript 2025 expression: arrows (with type parameters and return types), function and class expressions, `new` with and without arguments, optional chaining, `??`, assignment operators, spread, object and array literals (shorthand, computed, quoted, methods, accessors), tagged templates, `yield`, `await`, `import(...)`, `import.meta`, `new.target`; TypeScript forms: `as`, `as const`, `satisfies`, `<T>x` (not in `tsx`), non-null `!`, instantiation expressions `f<T>`                                                                             |
| Types        | Unions and intersections (with leading `\|` and `&`), arrays, tuples (labels, optional and rest elements), function and constructor types (`abstract new`), type literals, mapped types (`as`, `+`/`-` modifiers), conditional types with `infer X extends Y`, indexed access, `keyof`, `typeof` queries (with type arguments), `unique symbol`, template literal types, `import("x").T`, type predicates (`x is T`, `asserts x is T`, `asserts this`), `this` types, literal types, parenthesised types, type parameters with constraints, defaults, `const`, `in`, `out` |
| JSX (`tsx`)  | Elements, fragments, attributes, spread attributes, expression containers, namespaced and member tag names, generic arrow `<T,>(x: T) => x`                                                                                                                                                                                                                                                                                                                                                                                                                                |

Ambiguities and how they are decided, without types (TS-07):

| Ambiguity                                                                              | Decision                                                                                                                                                                                                               |
|----------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Arrow function or parenthesised expression                                             | The tri-state lookahead of the TypeScript compiler: `(` followed by `)`, `...`, or an identifier then `:`, `,`, `?`, `=`, `)` then `=>` or `:` is an arrow; otherwise a bounded speculative parse that commits on `=>` |
| `<` in an expression: type arguments or less-than                                      | Type arguments when a speculative type-argument list parses and is followed by `(`, a template, or a token that cannot start an expression (TypeScript 4.7 instantiation-expression rule); otherwise less-than         |
| `<` at an expression start in `.ts`                                                    | Type assertion `<T>x`; in `.tsx` it is JSX, and `<T,>` or `<T extends U>` before `(` is a generic arrow                                                                                                                |
| `type`, `namespace`, `module`, `declare`, `abstract`, `global` at statement start      | A declaration when the next token on the same line can continue one (identifier, string, `{`); otherwise an expression statement (`type = 1;`, `declare;`)                                                             |
| `get`, `set`, `static`, `async`, `readonly`, `accessor` in classes and object literals | A modifier when followed by a property name on the same line (for `async`, no line break); otherwise the member name                                                                                                   |
| `let` as an identifier                                                                 | `let [` at statement start is a declaration; `let` followed by a line break and a non-identifier is an expression                                                                                                      |
| Object literal or block at statement start                                             | A block, as ECMAScript says; `({...})` is an expression                                                                                                                                                                |
| Decorator forms                                                                        | `@` followed by a member chain and optional call; anything else is an `error` node                                                                                                                                     |

Error recovery: a region the grammar cannot parse becomes an `error` node that ends at the next `;` of its level,
at a line break followed by a token that starts a statement or a class member, or at a balanced `{...}`; parsing
resumes after it. Nesting deeper than a fixed limit (generated code, minified bundles) becomes one `error` node
instead of a recursion error. A unit records its error regions and its confidence (`full` or `partial`), and
`jccs/syntax-error` is emitted by the engine (plan 20 §6.3).

### 5.4 Automatic semicolon insertion

The parser applies the three ECMAScript rules of semicolon insertion and the restricted productions (no line break
after `return`, `throw`, `break`, `continue`, `yield`, `async` before an arrow, and before postfix `++`/`--` and
`=>`). Each statement node records field `terminator`:

| Value         | Meaning                                                                          |
|---------------|----------------------------------------------------------------------------------|
| `explicit`    | The statement ends with a `;` token                                              |
| `asi_newline` | ASI inserted the semicolon at a line break (rule 1)                              |
| `asi_brace`   | ASI inserted it before `}` (rule 1)                                              |
| `asi_eof`     | ASI inserted it at the end of the file (rule 2)                                  |
| `none`        | The statement takes no terminator (block, `if`, function and class declarations) |

The insertion point (offset of the virtual semicolon) is recorded too: it is where `TSGOOGLE-X8` reports and where
the fixer inserts `;`. Class members, interface members and type-literal members record the same field with their
own separators (`;`, `,` or a line break), so a rule can tell the member separator apart from a statement terminator.

### 5.5 Vocabulary

| Group             | Node kinds                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
|-------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Files and modules | `file`, `import_declaration` (field `form`: `default`, `named`, `namespace`, `side_effect`; fields `type_only`, `parent_relative`), `import_specifier` (field `renamed`), `import_equals` (field `external`), `export_declaration` (field `form`: `named`, `default`, `star`, `assignment`, `reexport`; field `type_only`), `export_specifier` (fields `local`, `exported`, `renamed`), `namespace_declaration` (field `keyword`: `namespace`, `module`; fields `ambient`, `string_name`, `global`), `triple_slash_directive`                                                                                                                                                                                                                                                                                                                                                                                                 |
| Declarations      | `variable_statement` (field `keyword`: `var`, `let`, `const`, `using`, `await using`; field `ambient`), `variable_declarator`, `function_declaration` (fields `generator`, `async`, `overload`, `ambient`), `class_declaration`, `interface_declaration`, `type_alias` (both with field `ambient`), `enum_declaration` (fields `const`, `ambient`), `enum_member`, `type_parameter` (field `has_constraint`), `parameter` (fields `optional`, `rest`, `property_modifiers`, `this_parameter`, `has_initializer`), `decorator`, `binding_pattern` (field `shape`: `object`, `array`), `binding_element` (fields `shorthand`, `computed`, `quoted`, `rest`)                                                                                                                                                                                                                                                                     |
| Classes           | `class_expression`, `property_declaration`, `method_declaration`, `constructor`, `accessor` (field `kind`: `get`, `set`), `index_signature`, `static_block`, `semicolon_element`, `heritage_clause` (field `token`: `extends`, `implements`); member fields `visibility` (`public`, `private`, `protected`, `none`), `static`, `readonly`, `abstract`, `override`, `declare`, `optional`, `private_name`, `quoted_name`, `computed_name`, `computed_key`                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| Statements        | `block`, `empty_statement`, `expression_statement`, `if`, `else`, `for_statement`, `for_in_statement`, `for_of_statement`, `while_statement`, `do_statement`, `switch`, `case`, `default`, `labeled_statement`, `break`, `continue`, `return`, `throw`, `try`, `catch`, `finally`, `with_statement`, `debugger_statement`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| Expressions       | `call`, `new_expression` (field `has_arguments`), `member_access` (field `optional`), `element_access`, `identifier`, `this`, `super`, `arrow_function` (fields `concise`, `parenthesized_parameters`), `function_expression` (fields `generator`, `named`), `object_literal`, `property_assignment` (fields `shorthand`, `quoted`, `computed`, `method`), `spread`, `array_literal`, `template_literal`, `tagged_template`, `string`, `number`, `bigint`, `regex`, `null`, `boolean`, `binary` (field `operator`), `logical` (fields `operator`, `mixed`), `assignment` (field `operator`), `unary` (field `operator`), `update` (fields `operator`, `prefix`), `conditional`, `parenthesized`, `as_expression` (field `const`), `type_assertion` (field `style`: `as`, `angle`; field `const` for `<const>x`), `satisfies_expression`, `non_null`, `await`, `yield` (field `delegate`), `delete`, `typeof`, `void`, `comma` |
| Types             | `type_reference`, `array_type`, `tuple_type`, `union_type`, `intersection_type`, `function_type`, `constructor_type`, `type_literal`, `property_signature`, `method_signature`, `call_signature`, `construct_signature`, `mapped_type`, `conditional_type`, `infer_type`, `indexed_access_type`, `type_operator` (field `operator`: `keyof`, `readonly`, `unique`), `type_query`, `import_type`, `literal_type`, `template_literal_type`, `type_predicate`, `parenthesized_type`, `this_type`, `keyword_type` (field `keyword`: `any`, `unknown`, `never`, `object`, `string`, `number`, `boolean`, `symbol`, `bigint`, `void`, `undefined`, `null`)                                                                                                                                                                                                                                                                          |
| JSX               | `jsx_element`, `jsx_self_closing`, `jsx_fragment`, `jsx_attribute`, `jsx_spread_attribute`, `jsx_expression`, `jsx_text`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| Other             | `comment`, `jsdoc`, `directive`, `error`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |

Names that rules report at have an `identifier` child at their exact position besides their string field `name`:
declarations, parameters, `type_parameter`, `infer_type`, `mapped_type` (the key), `namespace_declaration` (one per
dotted part), `type_reference` (one per part of a qualified name, before the type arguments) and JSX tag names (opening
and closing tags). `this` is the expression and the binding of a `this` parameter; `this_type` is the `this` type.
`ambient` is set on every declaration inside `declare namespace`, `declare module "x"`, `declare global` and a
declaration file.

Fields for the `where.field.<name>` keys of rule schema 5 (JCCS 3.4.0), which compare a field written as text and
cannot test that a field is present: `parent_relative` (the module specifier starts with `../`), `renamed` (an `as`
alias), `computed_key` (the dotted name of a computed member name such as `Symbol.iterator`, else absent),
`has_initializer` (a default value), `has_constraint` (an `extends` constraint) and `mixed` (a `logical` whose direct
operand is a `logical` with another operator, without parentheses). They came with frontend `version` 5
(`JT_UNITS_TYPESCRIPT_Parser:JT_selection_fields`).

Common aliases (plan 20 §5.3): `loop` = `for_statement`, `for_in_statement`, `for_of_statement`,
`while_statement`, `do_statement`; `import` = `import_declaration`, `import_equals`; `class_definition` =
`class_declaration`, `class_expression`; `function_definition` = `function_declaration` with a body,
`method_declaration` with a body, `constructor`, `accessor`, `function_expression`, `arrow_function`;
`function_declaration` keeps its name for bodiless overloads too. `parameter`, `block`, `if`, `else`, `switch`,
`case`, `return`, `call`, `identifier`, `comment`, `string`, `number`, `error` are used as they are.

Contexts: `file_scope`, `module_body`, `namespace_body`, `class_body`, `interface_body`, `type_literal`,
`function_header`, `function_body`, `arrow_body`, `static_block`, `control_header`, `for_header`, `condition`,
`initializer`, `type_annotation` (every type position), `decorator`, `jsx`, `template`, `comment`, `string`.

Each JSDoc block is parsed into field `doc` of the token: lines without their ` * ` prefix, the description, and
the block tags (name, type expression in braces, parameter name, text, line), which the `typescript:jsdoc`
primitive reads. A JSDoc is attached (field `doc_of`) to the declaration it directly precedes, skipping decorators
and `export`, as the TypeScript compiler attaches it.

### 5.6 Scopes

`scopes.py` builds, in the same walk, the bindings of each scope (module, function, block, class, catch, type
parameter list) with their kind (`var`, `let`, `const`, `parameter`, `function`, `class`, `import`, `type`,
`enum`, `namespace`) and their references (read, write, call, type position). It answers what the rules need
without types: is a name shadowed, is a binding reassigned, is it read, is it used in a value or a type position,
is `this` or `arguments` used in a function and not in a nested non-arrow function. Names not bound in the file
are globals: `constants.py` lists the ECMAScript and DOM built-ins that rules treat as known (`Array`, `Object`,
`Error` and its subclasses, `Promise`, `Symbol`, `parseInt`, `window`, `globalThis`). Declaration merging,
`declare global` and ambient modules of the project are visible through the module index (section 5.8).

### 5.7 Hooks

| Hook                | Implementation                                                                                                                                                                                                                                                                                                  |
|---------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `hints`             | Reads `tsconfig.json` (with `extends` chains inside the project) and `package.json` once: `compilerOptions.paths`, `baseUrl`, `rootDirs`, `jsx`; `main`, `types`, `exports` for the public entry points. No file of the language is lexed here: hints run serially in the parent before the pool (section 5.10) |
| `analyse`           | Lex and parse with the kind (`tsx` turns JSX on), build scopes and contexts in one walk; never raises                                                                                                                                                                                                           |
| `facts`             | Section 5.8                                                                                                                                                                                                                                                                                                     |
| `link`              | `ModuleIndex`, built from the facts (computed in parallel before the fork, section 5.10): module resolution of relative and aliased specifiers, exports per module, importers per exported name, project classes by name with their static members and bases, merged declarations                               |
| `dependency_digest` | Hash of the facts the file's rules read from other files: the names other project files import from it (unused-export rules), the exports of the modules it imports from (re-exports, type-only re-exports), the bases of its classes                                                                           |
| `verifier`          | `TypeScriptVerifier` (section 5.9)                                                                                                                                                                                                                                                                              |

### 5.8 Facts and index

Per file, JSON without positions:

| Fact         | Content                                                                                                                                                                                                                             |
|--------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `imports`    | Specifier, form, type-only flag, imported names with their local names, `require` and `import =` forms                                                                                                                              |
| `exports`    | Exported names with their declaration kind (`class`, `interface`, `type`, `enum`, `function`, `variable`, `namespace`), type-only flag, default export, `export =`, re-exports with their source specifier, mutable (`let`) exports |
| `classes`    | Name, exported, bases, implemented interfaces, members (name, kind, static, visibility, readonly, override)                                                                                                                         |
| `ambient`    | `declare global` names, `declare module "x"` augmentations, top-level declarations of script files (no `import` or `export`)                                                                                                        |
| `references` | `/// <reference>` targets                                                                                                                                                                                                           |

Module resolution in `link` (TS-08): a relative specifier is resolved against the importing file by trying, in
order, the exact path, the TypeScript extensions (`.ts`, `.tsx`, `.d.ts`, `.mts`, `.cts`), the mapping of `.js`,
`.mjs`, `.cjs` to their TypeScript sources (ESM projects import `./x.js` for `./x.ts`), and `index` files; an
aliased specifier goes through `paths` and `baseUrl` of the tsconfig first. A specifier that resolves to no project
file is external, and rules that need it say what they do with external names.

### 5.9 Verifier

`TypeScriptVerifier.same_program(before, after)` returns None when one of two proofs holds; each fixer declares the
proof it needs (TS-17):

1. Whitespace proof: the sequence of non-whitespace tokens (every kind except `whitespace` and `newline`) has the
   same kinds and texts before and after; every `//` comment still ends at a line break; `jsx_text` tokens are
   compared with their whitespace (JSX text is significant); and the statement terminators of section 5.4 are the
   same (an added or removed line break that changes ASI is refused: `return` then a line break then a value).
2. Normalised-tree proof: the syntax trees before and after are equal after this normalisation, and nothing else:
   parentheses that do not change the tree are dropped; string and template literals compare by cooked value, not
   by quote or escape spelling; numbers compare by value (`0X1F` and `0x1F`); an ASI-inserted semicolon equals an
   explicit `;`; empty statements directly in a statement list and `;` class elements are dropped; `new X` equals
   `new X()`; `<T>x` equals `x as T`; arrow parameters compare without their optional parentheses; JSDoc compares by
   content (lines without leading whitespace and one `*`). Comments other than JSDoc compare by text.

Both proofs also require `health(after)` to have no more error nodes than `health(before)`.

### 5.10 Speed

The addon is built from the start with the practices plan 26 measured on `jccs-python` and `jccs-cpp` (3.3.0: the
cold run of this repository fell from 129.5 s to 22.9 s serial and 6.7 s with `--parallel`, the C++ corpus from
743.5 s to 5.1 s, peak memory from 1759 MB to 255 MB). None is an optimisation pass for later: each is a design
rule of the frontend and the primitives (TS-33).

| Practice                        | Proven by (plan 26)                                                                                 | In this addon                                                                                                                                                                                                       |
|---------------------------------|-----------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| One memo per unit               | SPEED-01: `PythonUnit.memo` and `CppUnit.memo` with `unit_memo(unit, key, build)`                   | `TypeScriptUnit.memo` and `unit_memo`; every derived model goes through it, keyed by model and parameters                                                                                                           |
| Models built once per file      | SPEED-01: layout, logical lines, continuation errors, sorted nodes, bindings, docstring definitions | Line starts and statement-line indentation, scopes and references, JSDoc blocks and their attachment, naming entities per target, overload groups, comment list, nodes by kind; never rebuilt by a second primitive |
| One lex and one parse           | SPEED-01: one `ast.parse` per Python file                                                           | The TOKENS layer reads the tokens of the parse (rescans included); no primitive scans the text again                                                                                                                |
| Shared walk of the tree         | `generic.py:nodes_of_kinds` (`WALK_MEMO_KEY`) shared by the vanilla primitives                      | Nodes grouped by kind once per unit in the same memo key, so `node_forbid`, `manual_review` and the `typescript:` primitives share one walk                                                                         |
| Walks without copies            | `jccs-cpp`: the tree walk no longer copies and reverses every child list                            | Explicit stacks over child tuples; no recursion in walks; parent links set once by the parser                                                                                                                       |
| Project models once per run     | `jccs-cpp` `project_memo(view, key, build)`: class table, enumerations, paths, nodes by kind        | `project_memo` for the project class table, the exports and importers maps, the enum names and the resolved specifiers                                                                                              |
| Index linked before the fork    | `pool.py:_warm_indexes`: facts in a first pool, linked once in the parent, inherited by the workers | Every cross-file need goes through `facts` and `link` (overridden), so the index is warmed automatically; `hints` never lexes the files                                                                             |
| Cheap serial pre-pass           | LIMIT of plan 26: the `hints` pre-pass runs serially in the parent                                  | `hints` reads two JSON files only (section 5.7)                                                                                                                                                                     |
| Release with the file           | SPEED-04: `ProjectContext.release` drops a unit and its memo once its file is done                  | `UnitMemo.clear` drops the models and cuts the parent links of the tree, so the unit is freed by reference counting, without the cyclic collector                                                                   |
| No module-level caches of units | `jccs-python`: the 256-entry LRU of `ast` views removed                                             | No `lru_cache` on anything that holds a unit, a tree or a token list; module-level caches hold only immutable tables (keywords, globals, compiled patterns)                                                         |
| Narrow cache keys               | SPEED-05: `MODULES_HINT` invalidated every Python file; `dependency_digest` per file now            | `dependency_digest` holds only what the rules of that file read from other files (section 5.7); `hints` hold nothing that changes when a file is added                                                              |
| Parameters bound once           | SPEED-01: settings parsed per check, not per (check, file)                                          | Primitive arguments, patterns and word sets are compiled at bind time                                                                                                                                               |
| Lexer technique                 | C lexer master regex (`sources/analysis/lexer.py:TOKEN_PATTERN`)                                    | One master regex for the simple tokens; the hand scanner only for strings, templates, regular expressions, JSX and rescans                                                                                          |
| Slotted records                 | `PythonUnit` and the tokens are slotted dataclasses                                                 | Tokens and nodes are `slots=True` dataclasses; fields that most nodes lack live in one optional dict                                                                                                                |

Each practice keeps the report identical (INVARIANT of plan 26): same diagnostics, order, fingerprints and exit
code, serial or with `--parallel`.

## 6. Requirements on JCCS

The addon relies on the JCCS 3.0.0 features already used by `jccs-python` and `jccs-cpp` (`manual_review` and the
generic primitives for every language, frontend settings, `project_files`, `validate_settings`, per-rule
`docs_url`), and on two changes JCCS 3.4.0 ships before this addon (TS-04, TS-18):

| Change                                                                                                   | Why                                                                                                                                                                               | Where                                                                                                                                                   |
|----------------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------|
| A glob claim `*.<a>.<b>` matches by the end of the file name, not by its last suffix                     | `sources/languages/kinds.py:Claim.matches` compares `PurePosixPath(path).suffix` with everything after `*`, so `*.d.ts` never matches (the suffix of `x.d.ts` is `.ts`)           | `Claim.matches`: the suffix fast path only when the pattern after `*.` has no dot; otherwise `name.lower().endswith(...)`                               |
| Between equal-strength claims of one language, the most specific pattern wins (the longest literal tail) | `x.d.ts` matches both `*.ts` and `*.d.ts`; today the first registered kind wins, and the first kind is also the one `[files] <glob> = typescript` gives, so it must stay `source` | `assign_kind`: the rank gets a specificity element after strength and before the vanilla bonus; vanilla against addon conflicts are unchanged (LANG-05) |

Both are covered by `JT_LANG_JCCS_Assign` (`JT_multi_dot_claims`, `JT_specific_claim_wins`) and documented in
`devs/docs/sources/languages.md` and `docs/addons/manifest.md`. The native forms of
section 11.3 need plan 25 shipped in JCCS; they are not needed by 1.0.0.

## 7. Primitives

### 7.1 Vanilla primitives reused

| Primitive       | Layer      | Used by                                                                                                                                                                 |
|-----------------|------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `path_pattern`  | REPOSITORY | `TSGOOGLE-N20` (file names)                                                                                                                                             |
| `token_forbid`  | TOKENS     | `TSGOOGLE-S25` (`directive` tokens with `reference`)                                                                                                                    |
| `node_forbid`   | SYNTAX     | `TSGOOGLE-S12`, `TSGOOGLE-S19`, `TSGOOGLE-S20`, `TSGOOGLE-S22`, `TSGOOGLE-S23`, `TSGOOGLE-C12`, `TSGOOGLE-X9`, `TSGOOGLE-X10`, `TSGOOGLE-X11`, `TSCORE-G1`, `TSCORE-U1` |
| `manual_review` | SYNTAX     | Every `detection = manual` rule                                                                                                                                         |

Vanilla primitives that do not fit, and the `typescript:` primitive used instead:

| Vanilla                                                           | Why it does not fit                                                                                                                                                         | Instead                         |
|-------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------|---------------------------------|
| `naming`                                                          | Its entity classes are C ones; TypeScript needs interfaces, type aliases, enum members, type parameters, members with modifiers, overriding members, module-level constants | `typescript:naming`             |
| `blank_lines`                                                     | Its regions are C ones; TypeScript needs file sections, class members, decorators                                                                                           | `typescript:blank_lines`        |
| `text_regex`                                                      | Cannot tell a tab in a string from a tab in code, and the Google rule needs both with different fixes                                                                       | `typescript:characters`         |
| C layout primitives (`spacing`, `brace_placement`, `indentation`) | Read C node kinds and C fields (plan 21 §4.2, third tier)                                                                                                                   | `typescript:` layout primitives |

### 7.2 Layout and lexical primitives

Every primitive declares `languages = ("typescript",)`. Parameters make one primitive serve both rulesets (TS-11).

| Primitive                       | Layer  | Parameters (default first)                                                                                                                                                                                                                                                                            | Used by                                                                                                                                    |
|---------------------------------|--------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------|
| `typescript:characters`         | TEXT   | `check` (`encoding`, `whitespace`), `allowed_whitespace` (space and line terminators)                                                                                                                                                                                                                 | `TSGOOGLE-B1`, `TSGOOGLE-B2`                                                                                                               |
| `typescript:string_escapes`     | TOKENS | `check` (`special`, `legacy_octal`, `printable_non_ascii`, `non_printable_comment`, `line_continuation`)                                                                                                                                                                                              | `TSGOOGLE-B3` to `TSGOOGLE-B6`, `TSGOOGLE-P2`                                                                                              |
| `typescript:quotes`             | TOKENS | `style` (`single`, `double`), `avoid_escape` (true), `skip_jsx_attributes` (true)                                                                                                                                                                                                                     | `TSGOOGLE-P1`, `TSCORE-Q1`                                                                                                                 |
| `typescript:number_literals`    | TOKENS | `check` (`prefix_case`, `leading_zero`)                                                                                                                                                                                                                                                               | `TSGOOGLE-P4`, `TSGOOGLE-P5`                                                                                                               |
| `typescript:indentation`        | SYNTAX | `width` (4, 2, `auto`), `use_tabs` (false), `lines` (`statements`: statement and member starts and closing brackets that start a line, continuation lines ignored)                                                                                                                                    | `TSCORE-S9`                                                                                                                                |
| `typescript:brace_placement`    | SYNTAX | `open` (`same_line`), `targets` (functions, classes, interfaces, enums, namespaces, control statements, `case` blocks; object and type literals exempt), `else` (`any`, `next_line`, `same_line`), `allow_hanging` (false)                                                                            | `TSCORE-S4`, `TSCORE-S8`                                                                                                                   |
| `typescript:spacing`            | TOKENS | `inside_parens` (`ignore`, `none`), `after_separators` (`ignore`, `one`), `spread` (`ignore`, `attached`), `generator_star` (`ignore`, `keyword`)                                                                                                                                                     | `TSCORE-S5`, `TSCORE-S6`, `TSGOOGLE-F17`, `TSGOOGLE-F18`                                                                                   |
| `typescript:blank_lines`        | SYNTAX | `file_sections` (`ignore`, `one`), `between_methods` (`ignore`, `one`), `around_constructor` (`ignore`, `one`), `function_edges` (`ignore`, `forbid`), `max_consecutive_in_functions` (0: off, 1), `after_decorator` (`ignore`, `forbid`)                                                             | `TSGOOGLE-S2`, `TSGOOGLE-C5`, `TSGOOGLE-F16`, `TSGOOGLE-X6`                                                                                |
| `typescript:semicolons`         | SYNTAX | `asi` (`ignore`, `forbid`), `after_class_declaration` (`ignore`, `forbid`), `after_class_expression_statement` (`ignore`, `require`), `between_methods` (`ignore`, `forbid`)                                                                                                                          | `TSGOOGLE-X8`, `TSGOOGLE-C1`, `TSGOOGLE-C2`, `TSGOOGLE-C4`                                                                                 |
| `typescript:file_structure`     | SYNTAX | `order` (`license, fileoverview, imports, code`)                                                                                                                                                                                                                                                      | `TSGOOGLE-S1`                                                                                                                              |
| `typescript:comment_form`       | TOKENS | `check` (`block_comments`: own-line non-JSDoc `/* */`, `boxes`, `indent`, `jsdoc_multi_line_form`, `jsdoc_wrap_indent`, `fileoverview_wrap`) , `wrap_indent` (4)                                                                                                                                      | `TSGOOGLE-J2` to `TSGOOGLE-J5`, `TSGOOGLE-J10`, `TSGOOGLE-S4`                                                                              |
| `typescript:jsdoc`              | SYNTAX | `check` (`attached`, `well_formed`, `markdown_lists`, `tag_lines`, `no_types`, `redundant_tags`, `parameter_properties`, `before_decorators`, `third_person`, `deprecated_text`, `license_form`), `redundant` (`@implements`, `@enum`, `@private`, `@override`, `@extends`, `@abstract`, `@template`) | `TSGOOGLE-J1`, `TSGOOGLE-J6`, `TSGOOGLE-J7`, `TSGOOGLE-J9`, `TSGOOGLE-J14` to `TSGOOGLE-J17`, `TSGOOGLE-J20`, `TSGOOGLE-S3`, `TSGOOGLE-Y3` |
| `typescript:preceding_comment`  | SYNTAX | `target` (node kinds), `where.exported` (any, true), `require` (`jsdoc`, `any`), `forbid_style` (none, `line`, `block`), `skip` (re-exports, decorated framework classes)                                                                                                                             | `TSGOOGLE-J11`, `TSCORE-C1`                                                                                                                |
| `typescript:call_comments`      | TOKENS | `form` (`before_value`: `/* name= */`), `allow_legacy_when_consistent` (true)                                                                                                                                                                                                                         | `TSGOOGLE-J19`                                                                                                                             |
| `typescript:comment_directives` | TOKENS | `forbid` (`ts-ignore`, `ts-expect-error`, `ts-nocheck`), `allow_in_tests` (`ts-expect-error`)                                                                                                                                                                                                         | `TSGOOGLE-R1`                                                                                                                              |

### 7.3 Naming primitive

| Primitive           | Layer  | Parameters (default first)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Used by                                                                                                                     |
|---------------------|--------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------|
| `typescript:naming` | SYNTAX | `target` (`class`, `interface`, `type_alias`, `enum`, `enum_member`, `type_parameter`, `decorator`, `component`, `function`, `method`, `property`, `parameter`, `local_variable`, `module_variable`, `constant`, `namespace_import`), `style` (`upper_camel`, `lower_camel`, `constant_case`, `single_upper_or_upper_camel`, `any`), `forbid_prefix`, `forbid_suffix`, `forbid_pattern`, `forbid_names`, `allow_names`, `ascii_only` (false), `max_consecutive_capitals` (0: off), `short_name_max_scope_lines` (0: off), `underscore` (`ignore`, `unused_only`, `forbid_trailing`), `skip_overrides` (true), `skip_quoted` (true), `skip_tests` (true for underscore checks), `where.*` (scope, visibility, static, readonly, exported, optional) | `TSGOOGLE-N1` to `TSGOOGLE-N5`, `TSGOOGLE-N8` to `TSGOOGLE-N19`, `TSGOOGLE-N21`, `TSGOOGLE-F14`, `TSCORE-N1` to `TSCORE-N7` |

- `style` names: `upper_camel` (`FooBar`; acronyms allowed unless `max_consecutive_capitals`), `lower_camel`
  (`fooBar`), `constant_case` (`FOO_BAR`), `single_upper_or_upper_camel` (`T` or `TKey` or `Key`).
- `skip_overrides` skips members with `override`, members of classes that `implements` or `extends` a base that
  declares the same name (project index), and members of object literals typed by an annotation: casing applies only
  where a name is first declared (`#overridden-and-implemented-members`).
- `component`: a function (or `const` arrow) in a `.tsx` file whose body returns JSX (heuristic target).

### 7.4 Declaration, module and class primitives

| Primitive                       | Layer   | Parameters (default first)                                                                                                                                                                                                                                                                                                                                                                                                                                                       | Used by                                                                                                                          |
|---------------------------------|---------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------|
| `typescript:declarations`       | SYNTAX  | `check` (`var`, `prefer_const`, `use_before_declaration`, `one_per_statement`), `exempt_for_initializer` (false)                                                                                                                                                                                                                                                                                                                                                                 | `TSGOOGLE-V1` to `TSGOOGLE-V4`, `TSCORE-S7`                                                                                      |
| `typescript:destructuring`      | SYNTAX  | `check` (`array_holes`, `export`, `array_parameter_default`, `object_parameter_default`, `parameter_depth`, `parameter_shorthand`)                                                                                                                                                                                                                                                                                                                                               | `TSGOOGLE-V6` to `TSGOOGLE-V8`, `TSGOOGLE-V15` to `TSGOOGLE-V17`                                                                 |
| `typescript:object_keys`        | SYNTAX  | `check` (`mixed_quoting`, `computed_non_symbol`, `class_member_names`)                                                                                                                                                                                                                                                                                                                                                                                                           | `TSGOOGLE-V13`, `TSGOOGLE-V14`, `TSGOOGLE-C23`                                                                                   |
| `typescript:imports`            | SYNTAX  | `check` (`default_import`, `require_call`, `type_only_value_use`, `jspb_named`, `relative_project`)                                                                                                                                                                                                                                                                                                                                                                              | `TSGOOGLE-S5`, `TSGOOGLE-S7`, `TSGOOGLE-S10`, `TSGOOGLE-S17`, `TSGOOGLE-S24`                                                     |
| `typescript:exports`            | SYNTAX  | `check` (`mutable`)                                                                                                                                                                                                                                                                                                                                                                                                                                                              | `TSGOOGLE-S15`                                                                                                                   |
| `typescript:export_graph`       | PROJECT | `check` (`unused_exports`, `unexported_api_types`, `type_reexports`, `explicit_generic_arguments`), `entry_points` (`[addon:typescript] entry_points`, then `package.json`)                                                                                                                                                                                                                                                                                                      | `TSGOOGLE-S13`, `TSGOOGLE-S14`, `TSGOOGLE-S18`, `TSGOOGLE-T21`, `TSCORE-T3`                                                      |
| `typescript:global_scope`       | SYNTAX  | `check` (`declare_global`, `script_declarations`, `global_assignment`)                                                                                                                                                                                                                                                                                                                                                                                                           | `TSGOOGLE-X15`, `TSCORE-T1`                                                                                                      |
| `typescript:declaration_order`  | SYNTAX  | `types_first` (true), `enums` (`ignore`)                                                                                                                                                                                                                                                                                                                                                                                                                                         | `TSCORE-T2`                                                                                                                      |
| `typescript:classes`            | PROJECT | `check` (`static_only`, `constructor_only_members`, `static_dispatch`, `static_this`, `new_without_arguments`, `useless_constructor`, `readonly_candidates`, `parameter_property_candidates`, `optional_parameter_property_undefined`, `field_initializer_candidates`, `initializer_reads_parameter_property`, `deleted_properties`, `bracket_visibility_bypass`, `pure_getters`, `trivial_accessors`, `define_property_accessors`, `public_modifier`, `prototype_manipulation`) | `TSGOOGLE-S16`, `TSGOOGLE-C3`, `TSGOOGLE-C8` to `TSGOOGLE-C11`, `TSGOOGLE-C13` to `TSGOOGLE-C22`, `TSGOOGLE-C26`, `TSGOOGLE-C27` |
| `typescript:boolean_properties` | SYNTAX  | `max` (2)                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | `TSCORE-F1`                                                                                                                      |

### 7.5 Function, expression and control-flow primitives

| Primitive                  | Layer   | Parameters (default first)                                                                                                                                                                                                                                                                                                                                                                                                                                     | Used by                                                                                                                                     |
|----------------------------|---------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------|
| `typescript:functions`     | SYNTAX  | `check` (`function_expressions`, `prefer_declarations`, `concise_body_value`, `this_rebinding`, `bind_this`, `callback_references`, `arrow_properties`, `method_references`, `event_handler_bind`, `parameter_initializer_effects`, `arguments_object`, `apply_calls`, `this_usage`), `skip` (`generator`, `uses_this`)                                                                                                                                        | `TSGOOGLE-F1`, `TSGOOGLE-F3` to `TSGOOGLE-F11`, `TSGOOGLE-F13`, `TSGOOGLE-F15`, `TSGOOGLE-F20`, `TSCORE-S1`                                 |
| `typescript:arrow_parens`  | SYNTAX  | `single_parameter` (`as_needed`, `always`, `ignore`)                                                                                                                                                                                                                                                                                                                                                                                                           | `TSCORE-S2`                                                                                                                                 |
| `typescript:builtins`      | SYNTAX  | `forbid_calls` (`Array`, `Object`, `Function`, `eval`, `parseFloat`, `String` and the like, unshadowed), `forbid_new` (`String`, `Boolean`, `Number`, `Object`, `Array`), `parse_int_radix` (`required`), `error_new` (true), `modify` (`forbid` on built-in objects and prototypes), `non_standard` (`__proto__`, `arguments.callee`, `escape`, `unescape`, `substr`, `__defineGetter__`, `__defineSetter__`)                                                 | `TSGOOGLE-V5`, `TSGOOGLE-V10`, `TSGOOGLE-P10`, `TSGOOGLE-P11`, `TSGOOGLE-K10`, `TSGOOGLE-X7`, `TSGOOGLE-X12` to `TSGOOGLE-X14`              |
| `typescript:coercion`      | SYNTAX  | `check` (`concatenation_cast`, `unary_plus`, `condition_double_negation`, `enum_to_boolean`, `template_preference`)                                                                                                                                                                                                                                                                                                                                            | `TSGOOGLE-P3`, `TSGOOGLE-P6`, `TSGOOGLE-P7`, `TSGOOGLE-P9`, `TSGOOGLE-P12`                                                                  |
| `typescript:errors_thrown` | SYNTAX  | `check` (`throw_non_error`, `reject_non_error`, `cause_non_error`, `error_as_options`)                                                                                                                                                                                                                                                                                                                                                                         | `TSGOOGLE-K11`, `TSGOOGLE-K12`, `TSGOOGLE-K15`, `TSGOOGLE-K16`                                                                              |
| `typescript:control_flow`  | SYNTAX  | `require_braces` (true), `allow_single_line_if` (`ignore`: core and Google both allow a body on the header line, with different wording), `block_statement_own_line` (false), `for_in` (`forbid`, `filtered`, `not_arrays`), `switch_default` (`ignore`, `required_last`), `fallthrough` (`ignore`, `forbid_non_empty`), `empty_catch` (`ignore`, `comment`), `assignment_in_condition` (`ignore`, `double_parens`), `unnecessary_parens` (`ignore`, `forbid`) | `TSGOOGLE-V11`, `TSGOOGLE-K1` to `TSGOOGLE-K3`, `TSGOOGLE-K6`, `TSGOOGLE-K8`, `TSGOOGLE-K14`, `TSGOOGLE-K17` to `TSGOOGLE-K19`, `TSCORE-S3` |
| `typescript:equality`      | SYNTAX  | `strict` (true), `allow_null_loose` (true)                                                                                                                                                                                                                                                                                                                                                                                                                     | `TSGOOGLE-K20`                                                                                                                              |
| `typescript:spread`        | SYNTAX  | `forbid_non_plain` (array literals, `new` expressions, `this`, functions)                                                                                                                                                                                                                                                                                                                                                                                      | `TSGOOGLE-V12`                                                                                                                              |
| `typescript:decorators`    | PROJECT | `allow_packages` (`@angular/*`, `@polymer/*`)                                                                                                                                                                                                                                                                                                                                                                                                                  | `TSGOOGLE-X5`                                                                                                                               |

### 7.6 Type primitives

| Primitive                    | Layer   | Parameters (default first)                                                                                                                                                                                                                                                                                                                     | Used by                                                                                                                                                                             |
|------------------------------|---------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `typescript:types`           | SYNTAX  | `check` (`inferrable_annotations`, `redundant_type_arguments`, `nullable_aliases`, `type_literal_aliases`, `index_key_names`, `any`, `any_explanation`, `empty_object_type`, `wrapper_types`, `function_type`, `structural_classes`), `wrapper_names` (`Number`, `String`, `Boolean`, `Symbol`, `Object`), `any_allow_with_suppression` (true) | `TSGOOGLE-T1`, `TSGOOGLE-T2`, `TSGOOGLE-T6`, `TSGOOGLE-T9`, `TSGOOGLE-T10`, `TSGOOGLE-T12`, `TSGOOGLE-T15` to `TSGOOGLE-T17`, `TSGOOGLE-T19`, `TSCORE-D1`, `TSCORE-D3`, `TSCORE-H5` |
| `typescript:array_type`      | SYNTAX  | `simple` (`brackets`), `complex` (`generic`), `readonly` (`readonly_brackets` for simple, `ReadonlyArray` otherwise)                                                                                                                                                                                                                           | `TSGOOGLE-T11`                                                                                                                                                                      |
| `typescript:type_parameters` | SYNTAX  | `check` (`unused`, `return_only`, `used_once`), `respect_merging` (true)                                                                                                                                                                                                                                                                       | `TSGOOGLE-T20`, `TSCORE-D2`, `TSCORE-H1`                                                                                                                                            |
| `typescript:assertions`      | SYNTAX  | `check` (`angle_syntax`, `double_through_any`, `object_literal`), `allow_as_const` (true)                                                                                                                                                                                                                                                      | `TSGOOGLE-X2` to `TSGOOGLE-X4`                                                                                                                                                      |
| `typescript:api_annotations` | PROJECT | `check` (`exported_values`, `return_types`), `literal_initializers_infer` (true)                                                                                                                                                                                                                                                               | `TSGOOGLE-T4`, `TSGOOGLE-T5`                                                                                                                                                        |
| `typescript:overloads`       | SYNTAX  | `check` (`callback_arity`, `trailing_parameters`, `single_position_union`, `general_before_specific`, `signature_count`), `same_return_required` (true)                                                                                                                                                                                        | `TSCORE-D6` to `TSCORE-D9`, `TSCORE-H4`                                                                                                                                             |
| `typescript:callback_types`  | SYNTAX  | `check` (`any_return`, `optional_parameters`)                                                                                                                                                                                                                                                                                                  | `TSCORE-D4`, `TSCORE-D5`                                                                                                                                                            |

- Overload groups are consecutive signatures with the same name in one scope (function declarations, `declare
  function`, method and method-signature members). Types compare as normalised token text (whitespace, parameter
  names and trailing commas ignored), never by assignability: two overloads are "the same except position i" when
  every other parameter type and the return type are equal texts.
- `general_before_specific` reports only the decidable subset: an earlier overload with `any`, `unknown` or `object`
  at one position and otherwise equal to a later one (heuristic).

## 8. Fixers

| Fixer                                | Applicability | Proof (section 5.9)              | Edit                                                                                                                                            | Used by                                                     |
|--------------------------------------|---------------|----------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------|-------------------------------------------------------------|
| `typescript:reindent`                | safe          | whitespace                       | Leading whitespace of statement and member lines, and of the closing brackets that start a line                                                 | `TSCORE-S9`                                                 |
| `typescript:place_braces`            | safe          | whitespace                       | Joins `{` to its header line; moves `else` to its own line                                                                                      | `TSCORE-S4`, `TSCORE-S8`                                    |
| `typescript:fix_spacing`             | safe          | whitespace                       | Spaces inside parentheses, after separators, around `...` and generator `*`                                                                     | `TSCORE-S5`, `TSCORE-S6`, `TSGOOGLE-F17`, `TSGOOGLE-F18`    |
| `typescript:fix_blank_lines`         | safe          | whitespace                       | Blank lines between file sections, methods, around constructors, at function edges, after decorators                                            | `TSGOOGLE-S2`, `TSGOOGLE-C5`, `TSGOOGLE-F16`, `TSGOOGLE-X6` |
| `typescript:split_block_line`        | safe          | whitespace                       | Line break after `{` of a control block whose first statement is on the brace line                                                              | `TSGOOGLE-K2`                                               |
| `typescript:jsdoc_layout`            | safe          | tree (JSDoc content)             | Multi-line JSDoc form, wrap indent of tag and `@fileoverview` continuations                                                                     | `TSGOOGLE-J5`, `TSGOOGLE-J10`, `TSGOOGLE-S4`                |
| `typescript:requote`                 | safe          | tree (cooked value)              | Changes the quote of a string literal, re-escaping as needed                                                                                    | `TSGOOGLE-P1`, `TSCORE-Q1`                                  |
| `typescript:normalize_escapes`       | safe          | tree (cooked value)              | `\x0a` and `\u000a` become `\n` and the like                                                                                                    | `TSGOOGLE-B3`                                               |
| `typescript:number_prefix`           | safe          | tree (value)                     | `0X`, `0O`, `0B` become lower case                                                                                                              | `TSGOOGLE-P4`                                               |
| `typescript:insert_semicolons`       | safe          | tree (ASI equal)                 | `;` at the recorded ASI point                                                                                                                   | `TSGOOGLE-X8`                                               |
| `typescript:remove_semicolons`       | safe          | tree (empty statements dropped)  | Removes `;` after a class declaration and between methods                                                                                       | `TSGOOGLE-C1`, `TSGOOGLE-C4`                                |
| `typescript:add_class_semicolon`     | safe          | tree (ASI equal)                 | `;` after a class expression statement                                                                                                          | `TSGOOGLE-C2`                                               |
| `typescript:new_parens`              | safe          | tree                             | `new Foo` becomes `new Foo()`                                                                                                                   | `TSGOOGLE-C10`                                              |
| `typescript:arrow_parens`            | safe          | tree                             | Removes the parentheses of a single plain arrow parameter                                                                                       | `TSCORE-S2`                                                 |
| `typescript:as_assertion`            | safe          | tree                             | `<T>x` becomes `x as T`, parenthesised where precedence needs it                                                                                | `TSGOOGLE-X2`                                               |
| `typescript:parens`                  | safe          | tree                             | Removes unnecessary grouping parentheses; adds the second pair around an intended assignment in a condition                                     | `TSGOOGLE-K3`, `TSGOOGLE-K8`                                |
| `typescript:add_braces`              | unsafe        | -                                | Braces around a one-statement body                                                                                                              | `TSGOOGLE-K1`, `TSCORE-S3`                                  |
| `typescript:split_declarations`      | unsafe        | -                                | One declarator per statement, keyword and `export` repeated                                                                                     | `TSGOOGLE-V4`, `TSCORE-S7`                                  |
| `typescript:var_to_let`              | unsafe        | -                                | `var` becomes `let` (function scoping changes)                                                                                                  | `TSGOOGLE-V1`                                               |
| `typescript:let_to_const`            | unsafe        | -                                | `let` becomes `const` when no write was found                                                                                                   | `TSGOOGLE-V2`                                               |
| `typescript:strict_equality`         | unsafe        | -                                | `==` becomes `===`, `!=` becomes `!==`                                                                                                          | `TSGOOGLE-K20`                                              |
| `typescript:error_new`               | unsafe        | -                                | `Error(...)` becomes `new Error(...)`                                                                                                           | `TSGOOGLE-K10`                                              |
| `typescript:remove_public`           | unsafe        | -                                | Removes a `public` modifier                                                                                                                     | `TSGOOGLE-C26`                                              |
| `typescript:array_type`              | unsafe        | -                                | `Array<T>` and `T[]` forms per the rule                                                                                                         | `TSGOOGLE-T11`                                              |
| `typescript:primitive_types`         | unsafe        | -                                | `String` becomes `string` and the like (never `Object`)                                                                                         | `TSGOOGLE-T19`, `TSCORE-D1`                                 |
| `typescript:type_to_interface`       | unsafe        | -                                | `type X = {...}` becomes `interface X {...}`                                                                                                    | `TSGOOGLE-T10`                                              |
| `typescript:remove_annotation`       | unsafe        | -                                | Removes an inferrable annotation or repeated type arguments                                                                                     | `TSGOOGLE-T1`, `TSGOOGLE-T2`                                |
| `typescript:double_assertion`        | unsafe        | -                                | `as any as T` becomes `as unknown as T`                                                                                                         | `TSGOOGLE-X3`                                               |
| `typescript:export_type`             | unsafe        | -                                | `export {X} from` becomes `export type {X} from` for type-only names                                                                            | `TSGOOGLE-S18`                                              |
| `typescript:remove_double_negation`  | unsafe        | -                                | `if (!!x)` becomes `if (x)`                                                                                                                     | `TSGOOGLE-P12`                                              |
| `typescript:jsdoc_template`          | unsafe        | comments only (`comments_proof`) | JSDoc template above an undocumented export: description placeholder, one `@param` per parameter, `@return` only for a returned value, no types | `TSGOOGLE-J11`                                              |
| `typescript:parameter_property_doc`  | unsafe        | comments only                    | Moves the comment of a parameter property to an `@param` of the constructor JSDoc                                                               | `TSGOOGLE-J15`                                              |
| `typescript:remove_jsdoc_types`      | unsafe        | comments only                    | Removes `{type}` from `@param` and `@return`                                                                                                    | `TSGOOGLE-J16`                                              |
| `typescript:line_comments`           | unsafe        | comments only                    | Own-line `/* */` comment becomes `//` lines                                                                                                     | `TSGOOGLE-J3`                                               |
| `typescript:comment_to_jsdoc`        | unsafe        | comments only                    | Comment before a declaration becomes a JSDoc; a licence becomes `@license`                                                                      | `TSCORE-C1`, `TSGOOGLE-S3`                                  |
| `typescript:jsdoc_before_decorators` | unsafe        | comments only                    | Moves a JSDoc above the decorators                                                                                                              | `TSGOOGLE-J20`                                              |

- Safe fixers are proven by the verifier on every application (TS-17); a fix that fails its proof is refused and
  the finding stays. Token-changing fixers whose result the normalised tree cannot prove equal are `unsafe`: valid
  only with `fix = unsafe` and never applied by `--fix` (FIX-08).
- No fixer for naming, imports, exports, overloads or anything that needs a human choice. Documentation gets
  templates (unsafe): the code parts are filled from the declaration, the prose is a placeholder (`Describes <name>.`),
  and the template passes every automatic rule of the set; each documentation fixer refuses an edit that changes a
  non-comment token (`TypeScriptVerifier.comments_proof`), since JCCS checks only the health of an unsafe fix.
- `check_fixers` (plan 19) checks that every fixer is used by a rule of the addon and is idempotent on the examples.

## 9. Ruleset `core`: TypeScript team guidance

### 9.1 Identity

| Field        | Value                                                                                                                                                                                                    |
|--------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Name         | `typescript:core`                                                                                                                                                                                        |
| Title        | TypeScript team guidance (Coding guidelines, Do's and Don'ts, More on Functions)                                                                                                                         |
| Code prefix  | `TSCORE-`; code = `TSCORE-` + category letter + number (the pages have no rule IDs)                                                                                                                      |
| Aliases      | None: the pages number nothing, and no tool code checks exactly one of these statements (TS-09)                                                                                                          |
| Default      | `false` (TS-13)                                                                                                                                                                                          |
| Categories   | One folder per page section: `names` (N), `types` (T), `null_and_undefined` (U), `flags` (F), `comments` (C), `strings` (Q), `general_constructs` (G), `style` (S), `dos_and_donts` (D), `functions` (H) |
| `[standard]` | The ruleset `[standard]` names the wiki page (`name`, `version = 2026-12-12`, `url`); each rule has `ref = <anchor>` and a `docs_url` on its own page (wiki, Do's and Don'ts or More on Functions)       |

Severity policy (TS-12): `major` for likely defects and security hazards; `minor` for decidable rules; `info` for
heuristics, for "prefer" statements and for manual items. No `core` statement is a defect, so `core` has no `major`
rule.

Legend of the tables: Det is the detection (A automatic, H heuristic, M manual); Fix is the fixer kind and name, `-`
for none; `Ref` is the anchor of the section.

### 9.2 Coding guidelines: names, types, `null`, flags, comments, strings

| Code        | ID                           | Ref                   | Sev   | Det | Primitive                                                                                            | Fix                       |
|-------------|------------------------------|-----------------------|-------|-----|------------------------------------------------------------------------------------------------------|---------------------------|
| `TSCORE-N1` | `names/type_names`           | `#names`              | minor | A   | `typescript:naming` (class, interface, type alias, enum: `upper_camel`)                              | -                         |
| `TSCORE-N2` | `names/interface_prefix`     | `#names`              | info  | H   | `typescript:naming` (interface, `forbid_pattern = ^I[A-Z][a-z]`)                                     | -                         |
| `TSCORE-N3` | `names/enum_members`         | `#names`              | minor | A   | `typescript:naming` (enum member: `upper_camel`)                                                     | -                         |
| `TSCORE-N4` | `names/function_names`       | `#names`              | minor | A   | `typescript:naming` (function: `lower_camel`)                                                        | -                         |
| `TSCORE-N5` | `names/property_names`       | `#names`              | info  | H   | `typescript:naming` (property, method: `lower_camel`, quoted and computed skipped)                   | -                         |
| `TSCORE-N6` | `names/local_variables`      | `#names`              | minor | A   | `typescript:naming` (local variable, parameter: `lower_camel`)                                       | -                         |
| `TSCORE-N7` | `names/private_underscore`   | `#names`              | minor | A   | `typescript:naming` (property and method with `private`, `forbid_prefix = _`)                        | -                         |
| `TSCORE-N8` | `names/whole_words`          | `#names`              | info  | M   | `manual_review` (target declarations)                                                                | -                         |
| `TSCORE-T1` | `types/global_namespace`     | `#types`              | info  | H   | `typescript:global_scope` (`declare_global`, `script_declarations`)                                  | -                         |
| `TSCORE-T2` | `types/types_first`          | `#types`              | minor | A   | `typescript:declaration_order`                                                                       | -                         |
| `TSCORE-T3` | `types/unshared_exports`     | `#types`              | info  | H   | `typescript:export_graph` (`unused_exports`)                                                         | -                         |
| `TSCORE-U1` | `null_and_undefined/no_null` | `#null-and-undefined` | minor | A   | `node_forbid` (`null` expression and `keyword_type` `null`)                                          | -                         |
| `TSCORE-F1` | `flags/boolean_properties`   | `#flags`              | info  | H   | `typescript:boolean_properties` (`max = 2`)                                                          | -                         |
| `TSCORE-C1` | `comments/jsdoc_style`       | `#comments`           | info  | H   | `typescript:preceding_comment` (functions, interfaces, enums, classes; `forbid_style = line, block`) | -                         |
| `TSCORE-Q1` | `strings/double_quotes`      | `#strings`            | minor | A   | `typescript:quotes` (`style = double`, `avoid_escape = false`)                                       | safe `typescript:requote` |

Notes:

- `TSCORE-N1` does not include type parameters: the wiki says "type names", and whether `T` is one is not stated
  (TS-25). The style takes the `style` parameter, so a project changes it with `[rule:<id>]`.
- `TSCORE-N2`: `^I[A-Z][a-z]` leaves `IO`, `IPAddress` and `ID` alone; a name such as `Icon` is not matched; a real
  word such as `IFrame` is reported, which is why the rule is heuristic.
- `TSCORE-N6` covers bindings inside functions and blocks, destructured names and parameters; module-level
  bindings are not "local variables" and are not checked.
- `TSCORE-T1`: top-level declarations of a file with no `import` and no `export` are global only when the project
  does not set `moduleDetection = force` (read from the tsconfig); `declare global` blocks are always reported.
- `TSCORE-T3` generalises "do not export unless you need to share it across multiple components" to modules: an
  exported name that no other project file imports, outside `entry_points` and the `package.json` entry points.
- `TSCORE-T2`: an `interface` or `type` after a statement that is not an import, a re-export or a directive, at
  module level and in each namespace body; enums are values too and are ignored.
- `TSCORE-U1` reports the `null` literal and the `null` type keyword; the wiki states no exemption.
- `TSCORE-C1`: the comment directly before the declaration (or before its `export` and decorators) is `//` or `/* */`
  instead of `/** */`; a missing comment is not reported (the wiki does not require comments).
- `TSCORE-Q1` has no exemption for strings containing `"`: the wiki states none.

### 9.3 Coding guidelines: general constructs and style

| Code        | ID                                    | Ref                   | Sev   | Det | Primitive                                                                                      | Fix                                    |
|-------------|---------------------------------------|-----------------------|-------|-----|------------------------------------------------------------------------------------------------|----------------------------------------|
| `TSCORE-G1` | `general_constructs/for_in`           | `#general-constructs` | minor | A   | `node_forbid` (`for_in_statement`)                                                             | -                                      |
| `TSCORE-S1` | `style/arrow_functions`               | `#style`              | minor | A   | `typescript:functions` (`function_expressions`, anonymous only, `skip = generator, uses_this`) | -                                      |
| `TSCORE-S2` | `style/arrow_parentheses`             | `#style`              | minor | A   | `typescript:arrow_parens` (`as_needed`)                                                        | safe `typescript:arrow_parens`         |
| `TSCORE-S3` | `style/braces`                        | `#style`              | minor | A   | `typescript:control_flow` (`require_braces`, body on the header line allowed)                  | unsafe `typescript:add_braces`         |
| `TSCORE-S4` | `style/brace_same_line`               | `#style`              | minor | A   | `typescript:brace_placement` (`open = same_line`)                                              | safe `typescript:place_braces`         |
| `TSCORE-S5` | `style/parenthesis_spacing`           | `#style`              | minor | A   | `typescript:spacing` (`inside_parens = none`)                                                  | safe `typescript:fix_spacing`          |
| `TSCORE-S6` | `style/separator_spacing`             | `#style`              | minor | A   | `typescript:spacing` (`after_separators = one`)                                                | safe `typescript:fix_spacing`          |
| `TSCORE-S7` | `style/one_declaration_per_statement` | `#style`              | minor | A   | `typescript:declarations` (`one_per_statement`, `exempt_for_initializer = true`)               | unsafe `typescript:split_declarations` |
| `TSCORE-S8` | `style/else_on_own_line`              | `#style`              | minor | A   | `typescript:brace_placement` (`else = next_line`)                                              | safe `typescript:place_braces`         |
| `TSCORE-S9` | `style/indentation`                   | `#style`              | minor | A   | `typescript:indentation` (`width = 4`)                                                         | safe `typescript:reindent`             |

Notes:

- `TSCORE-S2`: a single parameter that is a plain identifier, with no type, default, rest, destructuring or `?`,
  and an arrow with no type parameters and no return type.
- `TSCORE-S3`: a body on a later line than the end of its header needs braces; `else if` is exempt.
- `TSCORE-S6`: `,` and `:` in parameter and argument lists and `;` in `for` headers, followed by one space or a line
  break; the conditional `:` is not covered.
- `TSCORE-S7` exempts `for` initialisers: the wiki's own example declares two variables there.
- `TSCORE-S8` covers `else` only; `catch` and `finally` are not stated by the wiki.
- `TSCORE-S9` checks the first line of each statement and member (4 spaces per block level, no tab), and a closing
  `}` or `]` that starts a line (blocks, class, interface, enum, namespace and `switch` bodies, type, object and array
  literals) against the line of its opening bracket; continuation lines are not checked, as the wiki states nothing
  about them.

### 9.4 Do's and Don'ts

| Code        | ID                                           | Ref                                        | Sev   | Det | Primitive                                                        | Fix                                 |
|-------------|----------------------------------------------|--------------------------------------------|-------|-----|------------------------------------------------------------------|-------------------------------------|
| `TSCORE-D1` | `dos_and_donts/boxed_types`                  | `#number-string-boolean-symbol-and-object` | minor | A   | `typescript:types` (`wrapper_types`, all five names)             | unsafe `typescript:primitive_types` |
| `TSCORE-D2` | `dos_and_donts/unused_type_parameters`       | `#generics`                                | minor | A   | `typescript:type_parameters` (`unused`)                          | -                                   |
| `TSCORE-D3` | `dos_and_donts/any`                          | `#any`                                     | info  | H   | `typescript:types` (`any`, `any_allow_with_suppression = false`) | -                                   |
| `TSCORE-D4` | `dos_and_donts/callback_return_any`          | `#return-types-of-callbacks`               | info  | H   | `typescript:callback_types` (`any_return`)                       | -                                   |
| `TSCORE-D5` | `dos_and_donts/optional_callback_parameters` | `#optional-parameters-in-callbacks`        | info  | H   | `typescript:callback_types` (`optional_parameters`)              | -                                   |
| `TSCORE-D6` | `dos_and_donts/overloads_callback_arity`     | `#overloads-and-callbacks`                 | minor | A   | `typescript:overloads` (`callback_arity`)                        | -                                   |
| `TSCORE-D7` | `dos_and_donts/overload_order`               | `#ordering`                                | info  | H   | `typescript:overloads` (`general_before_specific`)               | -                                   |
| `TSCORE-D8` | `dos_and_donts/optional_parameters`          | `#use-optional-parameters`                 | minor | A   | `typescript:overloads` (`trailing_parameters`)                   | -                                   |
| `TSCORE-D9` | `dos_and_donts/union_types`                  | `#use-union-types`                         | minor | A   | `typescript:overloads` (`single_position_union`)                 | -                                   |

Notes:

- Every rule applies to every kind (TS-23). The page is written for declaration files; a project that wants them on
  `.d.ts` files only sets `include = **/*.d.ts` in `[rule:typescript:core/dos_and_donts/<name>]`.
- `TSCORE-D1` reports a type reference to `Number`, `String`, `Boolean`, `Symbol` or `Object` in a type position
  when the name is not declared or imported in the file; `String(x)` as a value is not a type. The fix never touches
  `Object` (`object` does not accept primitives).
- `TSCORE-D2` looks for each type parameter in the body, members, heritage clauses and other parameters'
  constraints and defaults, with shadowing; an interface merged elsewhere in the project or augmented by `declare
  module` is skipped.
- `TSCORE-D3` reports every `any` in a type position as a review item: the "migrating a JavaScript project"
  exemption needs a human. Its hint says to use `unknown` (the page's paired "do").
- `TSCORE-D4` reports `(...) => any` used as a parameter type or a property type; whether the value is ignored is
  not known.
- `TSCORE-D8` and `TSCORE-D9` require equal return types, as the page does, and skip rest parameters.

### 9.5 More on Functions

| Code        | ID                                    | Ref                                                     | Sev   | Det | Primitive                                                                        | Fix |
|-------------|---------------------------------------|---------------------------------------------------------|-------|-----|----------------------------------------------------------------------------------|-----|
| `TSCORE-H1` | `functions/type_parameter_used_once`  | `#type-parameters-should-appear-twice`                  | info  | A   | `typescript:type_parameters` (`used_once`)                                       | -   |
| `TSCORE-H2` | `functions/push_type_parameters_down` | `#push-type-parameters-down`                            | info  | M   | `manual_review` (target `type_parameter`, `where.field.has_constraint = true`)   | -   |
| `TSCORE-H3` | `functions/fewer_type_parameters`     | `#use-fewer-type-parameters`                            | info  | M   | `manual_review` (target functions with two or more type parameters)              | -   |
| `TSCORE-H4` | `functions/overload_signatures`       | `#overload-signatures-and-the-implementation-signature` | minor | A   | `typescript:overloads` (`signature_count`: one overload above an implementation) | -   |
| `TSCORE-H5` | `functions/function_type`             | `#function`                                             | info  | A   | `typescript:types` (`function_type`: unshadowed `Function` in a type position)   | -   |

`TSCORE-H1` is automatic (counting is exact) with severity `info`: the page asks to "strongly reconsider", not to
remove.

### 9.6 Considered, not rules

| Statements                                                                                                                                                     | Class         | Reason                                                                                               |
|----------------------------------------------------------------------------------------------------------------------------------------------------------------|---------------|------------------------------------------------------------------------------------------------------|
| Components: one file per logical component, no new files, `.generated.*` files (`#components`)                                                                 | repo-internal | Architecture and process of the compiler repository                                                  |
| Shared types in `types.ts` (`#types`)                                                                                                                          | repo-internal | A file of the compiler                                                                               |
| General assumptions: nodes and arrays immutable (`#general-assumptions`)                                                                                       | out of scope  | Data flow and ownership                                                                              |
| No classes in the core compiler pipeline (`#classes`)                                                                                                          | repo-internal | Scoped to the compiler pipeline by its own wording                                                   |
| Every user-visible string in `diagnosticMessages.json`; diagnostic message wording and codes (`#strings`, `#diagnostic-messages`, `#diagnostic-message-codes`) | repo-internal | Files and conventions of the compiler                                                                |
| `ts.forEach`, `ts.map`, `ts.filter` over loops (`#general-constructs`)                                                                                         | repo-internal | Helpers of the compiler                                                                              |
| Use `unknown` (`#any`, the "do" of `TSCORE-D3`)                                                                                                                | folded        | Hint of `TSCORE-D3`, not a separate rule                                                             |
| `object` over `Object`, unions over overloads, optional callback parameters (More on Functions)                                                                | duplicates    | The same checks as `TSCORE-D1`, `TSCORE-D9`, `TSCORE-D5`; one rule per check, citing Do's and Don'ts |
| Type aliases versus interfaces (Everyday Types)                                                                                                                | not a rule    | "Personal preference" in the page's own words                                                        |
| Formatter and lint configuration of `microsoft/TypeScript` (`.dprint.jsonc`, `eslint.config.mjs`)                                                              | not guidance  | Section 2.3 (TS-29)                                                                                  |

## 10. Ruleset `google`: Google TypeScript Style Guide

### 10.1 Identity

| Field        | Value                                                                                                                                                                                                                                                                                                                               |
|--------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Name         | `typescript:google`                                                                                                                                                                                                                                                                                                                 |
| Title        | Google TypeScript Style Guide                                                                                                                                                                                                                                                                                                       |
| Code prefix  | `TSGOOGLE-`; code = `TSGOOGLE-` + category letter + number (the guide has no rule IDs)                                                                                                                                                                                                                                              |
| Aliases      | None (TS-09)                                                                                                                                                                                                                                                                                                                        |
| Default      | `true` (TS-13)                                                                                                                                                                                                                                                                                                                      |
| Categories   | `source_file_basics` (B), `source_file_structure` (S), `variables_and_objects` (V), `classes` (C), `functions` (F), `literals_and_coercion` (P), `control_structures` (K), `other_features` (X: type assertions, decorators, disallowed features), `naming` (N), `type_system` (T), `toolchain` (R), `comments` (J), `policies` (Y) |
| `[standard]` | `name = Google TypeScript Style Guide`, `ref = <anchor>`, `version = 2026-12-12`, `url = https://google.github.io/styleguide/tsguide.html`                                                                                                                                                                                          |

Severity policy (TS-12): `major` for defects and security hazards the guide forbids (invalid encoding, `debugger`,
`with`, `eval`, modifying built-ins, `@ts-ignore`); `minor` for every other automatic rule, must or should; `info`
for heuristics and manual items.

The guide has no formatting chapter: its formatting anchors are empty and it says code "is autoformatted" without
naming the tool. The set therefore has no indentation, line length, brace placement or trailing-comma rule; its
layout rules are only those the text states (blank lines, semicolons, `*` and `...` spacing, JSDoc layout) (TS-26).

### 10.2 Source file basics and structure

| Code           | ID                                                 | Ref                               | Sev   | Det | Primitive                                                                                        | Fix                                 |
|----------------|----------------------------------------------------|-----------------------------------|-------|-----|--------------------------------------------------------------------------------------------------|-------------------------------------|
| `TSGOOGLE-B1`  | `source_file_basics/utf8`                          | `#file-encoding-utf-8`            | major | A   | `typescript:characters` (`encoding`)                                                             | -                                   |
| `TSGOOGLE-B2`  | `source_file_basics/whitespace_characters`         | `#whitespace-characters`          | minor | A   | `typescript:characters` (`whitespace`)                                                           | -                                   |
| `TSGOOGLE-B3`  | `source_file_basics/special_escapes`               | `#special-escape-sequences`       | minor | A   | `typescript:string_escapes` (`special`)                                                          | safe `typescript:normalize_escapes` |
| `TSGOOGLE-B4`  | `source_file_basics/octal_escapes`                 | `#special-escape-sequences`       | minor | A   | `typescript:string_escapes` (`legacy_octal`)                                                     | -                                   |
| `TSGOOGLE-B5`  | `source_file_basics/non_ascii_escapes`             | `#non-ascii-characters`           | info  | H   | `typescript:string_escapes` (`printable_non_ascii`)                                              | -                                   |
| `TSGOOGLE-B6`  | `source_file_basics/non_printable_escapes`         | `#non-ascii-characters`           | info  | H   | `typescript:string_escapes` (`non_printable_comment`)                                            | -                                   |
| `TSGOOGLE-S1`  | `source_file_structure/order`                      | `#source-file-structure`          | minor | A   | `typescript:file_structure`                                                                      | -                                   |
| `TSGOOGLE-S2`  | `source_file_structure/section_blank_lines`        | `#source-file-structure`          | minor | A   | `typescript:blank_lines` (`file_sections = one`)                                                 | safe `typescript:fix_blank_lines`   |
| `TSGOOGLE-S3`  | `source_file_structure/license_jsdoc`              | `#copyright-information`          | info  | H   | `typescript:jsdoc` (`license_form`)                                                              | -                                   |
| `TSGOOGLE-S4`  | `source_file_structure/fileoverview_wrap`          | `#fileoverview-jsdoc`             | minor | A   | `typescript:comment_form` (`fileoverview_wrap`)                                                  | safe `typescript:jsdoc_layout`      |
| `TSGOOGLE-S5`  | `source_file_structure/default_imports`            | `#imports`                        | info  | H   | `typescript:imports` (`default_import`)                                                          | -                                   |
| `TSGOOGLE-S6`  | `source_file_structure/side_effect_imports`        | `#imports`                        | info  | M   | `manual_review` (target `import_declaration`, `where.field.form = side_effect`)                  | -                                   |
| `TSGOOGLE-S7`  | `source_file_structure/relative_imports`           | `#import-paths`                   | info  | H   | `typescript:imports` (`relative_project`)                                                        | -                                   |
| `TSGOOGLE-S8`  | `source_file_structure/parent_steps`               | `#import-paths`                   | info  | M   | `manual_review` (target `import_declaration`, `where.field.parent_relative = true`)              | -                                   |
| `TSGOOGLE-S9`  | `source_file_structure/namespace_or_named_imports` | `#namespace-versus-named-imports` | info  | M   | `manual_review` (target `import_declaration`, `where.field.form = namespace`)                    | -                                   |
| `TSGOOGLE-S10` | `source_file_structure/jspb_named_imports`         | `#special-case-apps-jspb-protos`  | info  | H   | `typescript:imports` (`jspb_named`)                                                              | -                                   |
| `TSGOOGLE-S11` | `source_file_structure/renamed_imports`            | `#renaming-imports`               | info  | M   | `manual_review` (target `import_specifier`, `where.field.renamed = true`)                        | -                                   |
| `TSGOOGLE-S12` | `source_file_structure/named_exports`              | `#exports`                        | minor | A   | `node_forbid` (`export_declaration` form `default`, `export_specifier` named `default`)          | -                                   |
| `TSGOOGLE-S13` | `source_file_structure/export_visibility`          | `#export-visibility`              | info  | H   | `typescript:export_graph` (`unused_exports`)                                                     | -                                   |
| `TSGOOGLE-S14` | `source_file_structure/exported_api_types`         | `#export-visibility`              | info  | H   | `typescript:export_graph` (`unexported_api_types`)                                               | -                                   |
| `TSGOOGLE-S15` | `source_file_structure/mutable_exports`            | `#mutable-exports`                | minor | A   | `typescript:exports` (`mutable`)                                                                 | -                                   |
| `TSGOOGLE-S16` | `source_file_structure/container_classes`          | `#container-classes`              | info  | H   | `typescript:classes` (`static_only`)                                                             | -                                   |
| `TSGOOGLE-S17` | `source_file_structure/import_type_values`         | `#import-type`                    | minor | A   | `typescript:imports` (`type_only_value_use`)                                                     | -                                   |
| `TSGOOGLE-S18` | `source_file_structure/export_type`                | `#export-type`                    | info  | H   | `typescript:export_graph` (`type_reexports`)                                                     | unsafe `typescript:export_type`     |
| `TSGOOGLE-S19` | `source_file_structure/import_type_annotations`    | `#dynamic-import-type`            | minor | A   | `node_forbid` (`import_type`)                                                                    | -                                   |
| `TSGOOGLE-S20` | `source_file_structure/namespaces`                 | `#use-modules-not-namespaces`     | minor | A   | `node_forbid` (`namespace_declaration`, not ambient, not `global`)                               | -                                   |
| `TSGOOGLE-S21` | `source_file_structure/external_namespaces`        | `#use-modules-not-namespaces`     | info  | M   | `manual_review` (target `namespace_declaration`, `where.field.ambient = true`, `global = false`) | -                                   |
| `TSGOOGLE-S22` | `source_file_structure/module_keyword`             | `#use-modules-not-namespaces`     | minor | A   | `node_forbid` (`namespace_declaration` keyword `module`, identifier name)                        | -                                   |
| `TSGOOGLE-S23` | `source_file_structure/import_equals_require`      | `#use-modules-not-namespaces`     | minor | A   | `node_forbid` (`import_equals`, external)                                                        | -                                   |
| `TSGOOGLE-S24` | `source_file_structure/require_calls`              | `#use-modules-not-namespaces`     | info  | H   | `typescript:imports` (`require_call`)                                                            | -                                   |
| `TSGOOGLE-S25` | `source_file_structure/triple_slash_references`    | `#use-modules-not-namespaces`     | minor | A   | `token_forbid` (`directive` with `reference`)                                                    | -                                   |

Notes:

- `TSGOOGLE-B1` reports a file that is not valid UTF-8 at the first invalid byte; a BOM is not stated and not
  reported.
- `TSGOOGLE-B2` reports every whitespace character other than the space and line terminators, in code, comments,
  strings and templates (the guide says they must be escaped in strings). No safe fix: a tab needs a width the guide
  does not give.
- `TSGOOGLE-S1`: an import after a non-import statement, or a license or `@fileoverview` JSDoc after code.
- `TSGOOGLE-S5`: a default import from a relative specifier is sure; from a package it may be required by external
  code (the guide's exemption), hence heuristic.
- `TSGOOGLE-S12` does not cover `export =`, which the guide does not mention.
- `TSGOOGLE-S13`: an exported name that no other project file imports, outside `entry_points` and the `package.json`
  entry points. Same check as `TSCORE-T3`, different guide and set (TS-10).
- `TSGOOGLE-S24` reports `require("...")` calls when `require` is unshadowed.

### 10.3 Variables, arrays and objects

| Code           | ID                                                        | Ref                                  | Sev   | Det | Primitive                                                                                                  | Fix                                    |
|----------------|-----------------------------------------------------------|--------------------------------------|-------|-----|------------------------------------------------------------------------------------------------------------|----------------------------------------|
| `TSGOOGLE-V1`  | `variables_and_objects/no_var`                            | `#use-const-and-let`                 | minor | A   | `typescript:declarations` (`var`)                                                                          | unsafe `typescript:var_to_let`         |
| `TSGOOGLE-V2`  | `variables_and_objects/prefer_const`                      | `#use-const-and-let`                 | minor | A   | `typescript:declarations` (`prefer_const`)                                                                 | unsafe `typescript:let_to_const`       |
| `TSGOOGLE-V3`  | `variables_and_objects/use_before_declaration`            | `#use-const-and-let`                 | info  | H   | `typescript:declarations` (`use_before_declaration`)                                                       | -                                      |
| `TSGOOGLE-V4`  | `variables_and_objects/one_variable_per_declaration`      | `#one-variable-per-declaration`      | minor | A   | `typescript:declarations` (`one_per_statement`)                                                            | unsafe `typescript:split_declarations` |
| `TSGOOGLE-V5`  | `variables_and_objects/array_constructor`                 | `#do-not-use-the-array-constructor`  | minor | A   | `typescript:builtins` (`Array` call and `new`)                                                             | -                                      |
| `TSGOOGLE-V6`  | `variables_and_objects/array_destructuring_holes`         | `#array-destructuring`               | minor | A   | `typescript:destructuring` (`array_holes`)                                                                 | -                                      |
| `TSGOOGLE-V7`  | `variables_and_objects/exported_destructuring`            | `#array-destructuring`               | minor | A   | `typescript:destructuring` (`export`)                                                                      | -                                      |
| `TSGOOGLE-V8`  | `variables_and_objects/array_parameter_default`           | `#array-destructuring`               | minor | A   | `typescript:destructuring` (`array_parameter_default`)                                                     | -                                      |
| `TSGOOGLE-V9`  | `variables_and_objects/prefer_object_destructuring`       | `#array-destructuring`               | info  | M   | `manual_review` (target `binding_pattern`, `where.field.shape = array`, `where.context = function_header`) | -                                      |
| `TSGOOGLE-V10` | `variables_and_objects/object_constructor`                | `#do-not-use-the-object-constructor` | minor | A   | `typescript:builtins` (`Object` call and `new`)                                                            | -                                      |
| `TSGOOGLE-V11` | `variables_and_objects/filtered_for_in`                   | `#iterating-objects`                 | info  | H   | `typescript:control_flow` (`for_in = filtered`)                                                            | -                                      |
| `TSGOOGLE-V12` | `variables_and_objects/spread_non_plain`                  | `#using-spread-syntax`               | info  | H   | `typescript:spread`                                                                                        | -                                      |
| `TSGOOGLE-V13` | `variables_and_objects/mixed_quoted_keys`                 | `#computed-property-names`           | minor | A   | `typescript:object_keys` (`mixed_quoting`)                                                                 | -                                      |
| `TSGOOGLE-V14` | `variables_and_objects/computed_keys`                     | `#computed-property-names`           | info  | H   | `typescript:object_keys` (`computed_non_symbol`)                                                           | -                                      |
| `TSGOOGLE-V15` | `variables_and_objects/parameter_destructuring_depth`     | `#object-destructuring`              | minor | A   | `typescript:destructuring` (`parameter_depth`)                                                             | -                                      |
| `TSGOOGLE-V16` | `variables_and_objects/parameter_destructuring_shorthand` | `#object-destructuring`              | minor | A   | `typescript:destructuring` (`parameter_shorthand`)                                                         | -                                      |
| `TSGOOGLE-V17` | `variables_and_objects/object_parameter_default`          | `#object-destructuring`              | minor | A   | `typescript:destructuring` (`object_parameter_default`)                                                    | -                                      |

Notes:

- `TSGOOGLE-V1` reports `var` in `for` headers too; `declare var` in ambient declarations is not reported (the guide
  does not discuss ambient globals).
- `TSGOOGLE-V2`: a `let` with no later write in its scope (assignment, `++`, `--`, compound assignment,
  destructuring target, `for...in` or `for...of` head).
- `TSGOOGLE-V4` has no `for` exemption: the guide states none (compare `TSCORE-S7`).
- `TSGOOGLE-V8` and `TSGOOGLE-V17`: an optional destructured parameter whose initialiser is not exactly `[]` or
  `{}`.

### 10.4 Classes

| Code           | ID                                         | Ref                                                       | Sev   | Det | Primitive                                                                                                                   | Fix                                   |
|----------------|--------------------------------------------|-----------------------------------------------------------|-------|-----|-----------------------------------------------------------------------------------------------------------------------------|---------------------------------------|
| `TSGOOGLE-C1`  | `classes/declaration_semicolon`            | `#class-declarations`                                     | minor | A   | `typescript:semicolons` (`after_class_declaration = forbid`)                                                                | safe `typescript:remove_semicolons`   |
| `TSGOOGLE-C2`  | `classes/expression_semicolon`             | `#class-declarations`                                     | minor | A   | `typescript:semicolons` (`after_class_expression_statement = require`)                                                      | safe `typescript:add_class_semicolon` |
| `TSGOOGLE-C3`  | `classes/constructor_only_members`         | `#dont-create-member-variables-only-used-in-constructors` | info  | H   | `typescript:classes` (`constructor_only_members`)                                                                           | -                                     |
| `TSGOOGLE-C4`  | `classes/method_semicolons`                | `#class-method-declarations`                              | minor | A   | `typescript:semicolons` (`between_methods = forbid`)                                                                        | safe `typescript:remove_semicolons`   |
| `TSGOOGLE-C5`  | `classes/member_blank_lines`               | `#class-method-declarations`                              | minor | A   | `typescript:blank_lines` (`between_methods = one`, `around_constructor = one`)                                              | safe `typescript:fix_blank_lines`     |
| `TSGOOGLE-C6`  | `classes/to_string`                        | `#overriding-tostring`                                    | info  | M   | `manual_review` (target `method_declaration`, `where.name = ^toString$`)                                                    | -                                     |
| `TSGOOGLE-C7`  | `classes/private_static_methods`           | `#avoid-private-static-methods`                           | info  | M   | `manual_review` (target `method_declaration`, `where.field.visibility = private`, `static = true`)                          | -                                     |
| `TSGOOGLE-C8`  | `classes/static_dispatch`                  | `#do-not-rely-on-dynamic-dispatch`                        | info  | H   | `typescript:classes` (`static_dispatch`)                                                                                    | -                                     |
| `TSGOOGLE-C9`  | `classes/static_this`                      | `#avoid-static-this-references`                           | minor | A   | `typescript:classes` (`static_this`)                                                                                        | -                                     |
| `TSGOOGLE-C10` | `classes/constructor_parentheses`          | `#constructors`                                           | minor | A   | `typescript:classes` (`new_without_arguments`)                                                                              | safe `typescript:new_parens`          |
| `TSGOOGLE-C11` | `classes/useless_constructors`             | `#constructors`                                           | minor | A   | `typescript:classes` (`useless_constructor`)                                                                                | -                                     |
| `TSGOOGLE-C12` | `classes/private_names`                    | `#no-private-fields`                                      | minor | A   | `node_forbid` (member `private_name`)                                                                                       | -                                     |
| `TSGOOGLE-C13` | `classes/readonly`                         | `#use-readonly`                                           | info  | H   | `typescript:classes` (`readonly_candidates`)                                                                                | -                                     |
| `TSGOOGLE-C14` | `classes/parameter_properties`             | `#parameter-properties`                                   | info  | H   | `typescript:classes` (`parameter_property_candidates`)                                                                      | -                                     |
| `TSGOOGLE-C15` | `classes/optional_parameter_properties`    | `#parameter-properties`                                   | info  | H   | `typescript:classes` (`optional_parameter_property_undefined`)                                                              | -                                     |
| `TSGOOGLE-C16` | `classes/field_initializers`               | `#field-initializers`                                     | info  | H   | `typescript:classes` (`field_initializer_candidates`)                                                                       | -                                     |
| `TSGOOGLE-C17` | `classes/initializer_parameter_properties` | `#field-initializers`                                     | minor | A   | `typescript:classes` (`initializer_reads_parameter_property`)                                                               | -                                     |
| `TSGOOGLE-C18` | `classes/stable_shape`                     | `#field-initializers`                                     | info  | H   | `typescript:classes` (`deleted_properties`)                                                                                 | -                                     |
| `TSGOOGLE-C19` | `classes/visibility_bypass`                | `#properties-used-outside-of-class-lexical-scope`         | info  | H   | `typescript:classes` (`bracket_visibility_bypass`)                                                                          | -                                     |
| `TSGOOGLE-C20` | `classes/pure_getters`                     | `#getters-and-setters`                                    | info  | H   | `typescript:classes` (`pure_getters`)                                                                                       | -                                     |
| `TSGOOGLE-C21` | `classes/trivial_accessors`                | `#getters-and-setters`                                    | minor | A   | `typescript:classes` (`trivial_accessors`)                                                                                  | -                                     |
| `TSGOOGLE-C22` | `classes/define_property_accessors`        | `#getters-and-setters`                                    | minor | A   | `typescript:classes` (`define_property_accessors`)                                                                          | -                                     |
| `TSGOOGLE-C23` | `classes/member_names`                     | `#computed-properties`                                    | minor | A   | `typescript:object_keys` (`class_member_names`)                                                                             | -                                     |
| `TSGOOGLE-C24` | `classes/symbol_iterator`                  | `#computed-properties`                                    | info  | M   | `manual_review` (target `method_declaration`, `where.field.computed_key = Symbol.iterator`)                                 | -                                     |
| `TSGOOGLE-C25` | `classes/limit_visibility`                 | `#visibility`                                             | info  | M   | `manual_review` (target `property_declaration`, `where.field.visibility = none, public, protected`, `private_name = false`) | -                                     |
| `TSGOOGLE-C26` | `classes/public_modifier`                  | `#visibility`                                             | minor | A   | `typescript:classes` (`public_modifier`)                                                                                    | unsafe `typescript:remove_public`     |
| `TSGOOGLE-C27` | `classes/prototype_manipulation`           | `#do-not-manipulate-prototypes-directly`                  | info  | H   | `typescript:classes` (`prototype_manipulation`)                                                                             | -                                     |

Notes:

- `TSGOOGLE-C5`: one blank line between a method (with its JSDoc and decorators) and the members around it, and
  around the constructor; lines next to the class braces are free (`#class-declarations`); consecutive overload
  signatures are one method.
- `TSGOOGLE-C11`: an empty constructor, or one whose body is exactly `super(<same parameters>)`, with no parameter
  properties, visibility modifier or decorator.
- `TSGOOGLE-C13` is exact for `private` members (no write outside the constructor in the class body) and heuristic
  for the others (writes from other files are searched through the module index only for project classes).
- `TSGOOGLE-C21`: a `get` that is exactly `return this.x;` paired with a `set` that is exactly `this.x = v;`.
- `TSGOOGLE-C26`: `public` on any member or constructor, and on a parameter property that is also `readonly`.

### 10.5 Functions

| Code           | ID                                        | Ref                                                 | Sev   | Det | Primitive                                                                                          | Fix                               |
|----------------|-------------------------------------------|-----------------------------------------------------|-------|-----|----------------------------------------------------------------------------------------------------|-----------------------------------|
| `TSGOOGLE-F1`  | `functions/prefer_declarations`           | `#prefer-function-declarations-for-named-functions` | info  | H   | `typescript:functions` (`prefer_declarations`)                                                     | -                                 |
| `TSGOOGLE-F2`  | `functions/nested_functions`              | `#nested-functions`                                 | info  | M   | `manual_review` (target `function_declaration`, `where.context = class_body`)                      | -                                 |
| `TSGOOGLE-F3`  | `functions/function_expressions`          | `#do-not-use-function-expressions`                  | minor | A   | `typescript:functions` (`function_expressions`, `skip = generator, uses_this`)                     | -                                 |
| `TSGOOGLE-F4`  | `functions/concise_bodies`                | `#arrow-function-bodies`                            | info  | H   | `typescript:functions` (`concise_body_value`)                                                      | -                                 |
| `TSGOOGLE-F5`  | `functions/rebinding_this`                | `#rebinding-this`                                   | info  | H   | `typescript:functions` (`this_rebinding`)                                                          | -                                 |
| `TSGOOGLE-F6`  | `functions/bind_this`                     | `#rebinding-this`                                   | minor | A   | `typescript:functions` (`bind_this`)                                                               | -                                 |
| `TSGOOGLE-F7`  | `functions/callback_references`           | `#prefer-passing-arrow-functions-as-callbacks`      | info  | H   | `typescript:functions` (`callback_references`)                                                     | -                                 |
| `TSGOOGLE-F8`  | `functions/arrow_properties`              | `#arrow-functions-as-properties`                    | info  | H   | `typescript:functions` (`arrow_properties`)                                                        | -                                 |
| `TSGOOGLE-F9`  | `functions/method_references`             | `#arrow-functions-as-properties`                    | info  | H   | `typescript:functions` (`method_references`)                                                       | -                                 |
| `TSGOOGLE-F10` | `functions/event_handler_bind`            | `#event-handlers`                                   | minor | A   | `typescript:functions` (`event_handler_bind`)                                                      | -                                 |
| `TSGOOGLE-F11` | `functions/parameter_initializer_effects` | `#parameter-initializers`                           | info  | H   | `typescript:functions` (`parameter_initializer_effects`)                                           | -                                 |
| `TSGOOGLE-F12` | `functions/parameter_initializers`        | `#parameter-initializers`                           | info  | M   | `manual_review` (target `parameter`, `where.field.has_initializer = true`)                         | -                                 |
| `TSGOOGLE-F13` | `functions/arguments_object`              | `#prefer-rest-and-spread-when-appropriate`          | minor | A   | `typescript:functions` (`arguments_object`)                                                        | -                                 |
| `TSGOOGLE-F14` | `functions/arguments_name`                | `#prefer-rest-and-spread-when-appropriate`          | minor | A   | `typescript:naming` (variables and parameters, `forbid_names = arguments`)                         | -                                 |
| `TSGOOGLE-F15` | `functions/apply_calls`                   | `#prefer-rest-and-spread-when-appropriate`          | info  | H   | `typescript:functions` (`apply_calls`)                                                             | -                                 |
| `TSGOOGLE-F16` | `functions/body_blank_lines`              | `#formatting-functions`                             | minor | A   | `typescript:blank_lines` (`function_edges = forbid`, `max_consecutive_in_functions = 1`)           | safe `typescript:fix_blank_lines` |
| `TSGOOGLE-F17` | `functions/generator_star`                | `#formatting-functions`                             | minor | A   | `typescript:spacing` (`generator_star = keyword`)                                                  | safe `typescript:fix_spacing`     |
| `TSGOOGLE-F18` | `functions/spread_spacing`                | `#formatting-functions`                             | minor | A   | `typescript:spacing` (`spread = attached`)                                                         | safe `typescript:fix_spacing`     |
| `TSGOOGLE-F19` | `functions/function_length`               | `#function-length`                                  | info  | M   | `manual_review` (target `function_definition`, `where.min_lines = 41`)                             | -                                 |
| `TSGOOGLE-F20` | `functions/this_usage`                    | `#this`                                             | info  | H   | `typescript:functions` (`this_usage`)                                                              | -                                 |
| `TSGOOGLE-F21` | `functions/this_misuse`                   | `#this`                                             | info  | M   | `manual_review` (target `this`, `where.context = function_body`, `where.not_context = class_body`) | -                                 |

Notes:

- `TSGOOGLE-F1`: a module-level `const f = () => ...` or `= function ...`; exempt when the variable has a type
  annotation (the guide's exception); nested functions are free (`#nested-functions`).
- `TSGOOGLE-F3` skips generators and functions whose body uses `this`, which an arrow cannot replace.
- `TSGOOGLE-F4`: a concise body whose expression is an assignment, `++`, `--` or `delete`, with no `void` prefix;
  whether a call's value is used is unknown, so calls are not reported.
- `TSGOOGLE-F13`: unbound `arguments` in a non-arrow function.
- `TSGOOGLE-F16`: no blank line after `{` or before `}` of a function body, and at most one blank line in a row.
- `TSGOOGLE-F19`: the guide gives no hard limit; the review item names functions longer than 40 lines, the figure
  the guide uses.

### 10.6 Literals and coercion

| Code           | ID                                         | Ref                      | Sev   | Det | Primitive                                                        | Fix                                        |
|----------------|--------------------------------------------|--------------------------|-------|-----|------------------------------------------------------------------|--------------------------------------------|
| `TSGOOGLE-P1`  | `literals_and_coercion/single_quotes`      | `#use-single-quotes`     | minor | A   | `typescript:quotes` (`style = single`, `avoid_escape = true`)    | safe `typescript:requote`                  |
| `TSGOOGLE-P2`  | `literals_and_coercion/line_continuations` | `#no-line-continuations` | minor | A   | `typescript:string_escapes` (`line_continuation`)                | -                                          |
| `TSGOOGLE-P3`  | `literals_and_coercion/template_literals`  | `#template-literals`     | info  | H   | `typescript:coercion` (`template_preference`)                    | -                                          |
| `TSGOOGLE-P4`  | `literals_and_coercion/number_prefixes`    | `#number-literals`       | minor | A   | `typescript:number_literals` (`prefix_case`)                     | safe `typescript:number_prefix`            |
| `TSGOOGLE-P5`  | `literals_and_coercion/leading_zeros`      | `#number-literals`       | minor | A   | `typescript:number_literals` (`leading_zero`)                    | -                                          |
| `TSGOOGLE-P6`  | `literals_and_coercion/enum_to_boolean`    | `#type-coercion`         | info  | H   | `typescript:coercion` (`enum_to_boolean`)                        | -                                          |
| `TSGOOGLE-P7`  | `literals_and_coercion/concatenation_cast` | `#type-coercion`         | minor | A   | `typescript:coercion` (`concatenation_cast`)                     | -                                          |
| `TSGOOGLE-P8`  | `literals_and_coercion/coercion_checks`    | `#coercing-to-numbers`   | info  | M   | `manual_review` (target `Number(...)` and `parseInt(...)` calls) | -                                          |
| `TSGOOGLE-P9`  | `literals_and_coercion/unary_plus`         | `#coercing-to-numbers`   | info  | H   | `typescript:coercion` (`unary_plus`)                             | -                                          |
| `TSGOOGLE-P10` | `literals_and_coercion/parse_float`        | `#coercing-to-numbers`   | minor | A   | `typescript:builtins` (`parseFloat`, `Number.parseFloat`)        | -                                          |
| `TSGOOGLE-P11` | `literals_and_coercion/parse_int`          | `#coercing-to-numbers`   | minor | A   | `typescript:builtins` (`parse_int_radix`)                        | -                                          |
| `TSGOOGLE-P12` | `literals_and_coercion/condition_coercion` | `#implicit-coercion`     | minor | A   | `typescript:coercion` (`condition_double_negation`)              | unsafe `typescript:remove_double_negation` |

Notes:

- `TSGOOGLE-P1` leaves JSX attribute strings alone (the guide does not address them) and allows `"` when the string
  contains `'`.
- `TSGOOGLE-P5` reports `017`, `08` and the like; `0`, `0.5` and `0e1` are not leading zeros (a literal reading would
  forbid `0.5`, which the guide cannot mean) (TS-27).
- `TSGOOGLE-P6` covers `#type-coercion` and `#implicit-coercion` for enums: only operands that are a member of a
  project enum (`Color.RED`) or a variable annotated with a project enum type.
- `TSGOOGLE-P11`: `parseInt` with no radix or with the literal radix `10`; a non-literal radix is not reported.

### 10.7 Control structures, exceptions and equality

| Code           | ID                                            | Ref                                           | Sev   | Det | Primitive                                                              | Fix                                 |
|----------------|-----------------------------------------------|-----------------------------------------------|-------|-----|------------------------------------------------------------------------|-------------------------------------|
| `TSGOOGLE-K1`  | `control_structures/braces`                   | `#control-flow-statements-and-blocks`         | minor | A   | `typescript:control_flow` (`require_braces`, a one-line `if` allowed)  | unsafe `typescript:add_braces`      |
| `TSGOOGLE-K2`  | `control_structures/block_statement_line`     | `#control-flow-statements-and-blocks`         | minor | A   | `typescript:control_flow` (`block_statement_own_line`)                 | safe `typescript:split_block_line`  |
| `TSGOOGLE-K3`  | `control_structures/assignment_parentheses`   | `#assignment-in-control-statements`           | minor | A   | `typescript:control_flow` (`assignment_in_condition = double_parens`)  | safe `typescript:parens`            |
| `TSGOOGLE-K4`  | `control_structures/assignment_in_conditions` | `#assignment-in-control-statements`           | info  | M   | `manual_review` (target `assignment`, `where.context = condition`)     | -                                   |
| `TSGOOGLE-K6`  | `control_structures/for_in_arrays`            | `#iterating-containers`                       | info  | H   | `typescript:control_flow` (`for_in = not_arrays`)                      | -                                   |
| `TSGOOGLE-K7`  | `control_structures/grouping_parentheses`     | `#grouping-parentheses`                       | info  | M   | `manual_review` (target `logical`, `where.field.mixed = true`)         | -                                   |
| `TSGOOGLE-K8`  | `control_structures/unnecessary_parentheses`  | `#grouping-parentheses`                       | minor | A   | `typescript:control_flow` (`unnecessary_parens = forbid`)              | safe `typescript:parens`            |
| `TSGOOGLE-K9`  | `control_structures/exceptions`               | `#exception-handling`                         | info  | M   | `manual_review` (target functions returning error containers)          | -                                   |
| `TSGOOGLE-K10` | `control_structures/error_new`                | `#instantiate-errors-using-new`               | minor | A   | `typescript:builtins` (`error_new`)                                    | unsafe `typescript:error_new`       |
| `TSGOOGLE-K11` | `control_structures/throw_errors`             | `#only-throw-errors`                          | minor | A   | `typescript:errors_thrown` (`throw_non_error`)                         | -                                   |
| `TSGOOGLE-K12` | `control_structures/reject_errors`            | `#only-throw-errors`                          | minor | A   | `typescript:errors_thrown` (`reject_non_error`)                        | -                                   |
| `TSGOOGLE-K13` | `control_structures/caught_values`            | `#catching-and-rethrowing`                    | info  | M   | `manual_review` (target `typeof` tests of catch variables)             | -                                   |
| `TSGOOGLE-K14` | `control_structures/empty_catch`              | `#empty-catch-blocks`                         | minor | A   | `typescript:control_flow` (`empty_catch = comment`)                    | -                                   |
| `TSGOOGLE-K15` | `control_structures/error_cause`              | `#erroroptions-cause-must-be-an-error-object` | info  | H   | `typescript:errors_thrown` (`cause_non_error`)                         | -                                   |
| `TSGOOGLE-K16` | `control_structures/error_options`            | `#erroroptions-cause-must-be-an-error-object` | info  | H   | `typescript:errors_thrown` (`error_as_options`)                        | -                                   |
| `TSGOOGLE-K17` | `control_structures/switch_default`           | `#switch-statements`                          | minor | A   | `typescript:control_flow` (`switch_default = required_last`, presence) | -                                   |
| `TSGOOGLE-K18` | `control_structures/default_last`             | `#switch-statements`                          | minor | A   | `typescript:control_flow` (`switch_default = required_last`, position) | -                                   |
| `TSGOOGLE-K19` | `control_structures/fallthrough`              | `#switch-statements`                          | info  | H   | `typescript:control_flow` (`fallthrough = forbid_non_empty`)           | -                                   |
| `TSGOOGLE-K20` | `control_structures/strict_equality`          | `#equality-checks`                            | minor | A   | `typescript:equality`                                                  | unsafe `typescript:strict_equality` |
| `TSGOOGLE-K21` | `control_structures/focused_try`              | `#keep-try-blocks-focused`                    | info  | M   | `manual_review` (target `try` blocks)                                  | -                                   |

Notes:

- `TSGOOGLE-K1`: an `if` that fits on one line may omit braces, as the guide says; `else if` is fine.
- `TSGOOGLE-K2` applies to control-statement blocks only: the guide's own examples contain one-line function bodies
  (TS-27).
- `TSGOOGLE-K8`: parentheses around the whole operand of `delete`, `typeof`, `void`, `return`, `throw`, `case`, `in`,
  `of`, `yield`, when removing them does not change the tree; a `return (` whose content starts on the next line is
  kept (ASI).
- `TSGOOGLE-K10`: calls to unshadowed `Error`, the built-in error classes and project classes extending them,
  without `new`.
- `TSGOOGLE-K11`: `throw` of a literal, a template, an object or array literal, `null` or `undefined`; an identifier is
  never reported.
- `TSGOOGLE-K20`: `==` and `!=` unless one operand is the literal `null`.

### 10.8 Type assertions, decorators and disallowed features

| Code           | ID                                         | Ref                                    | Sev   | Det | Primitive                                                                                 | Fix                                  |
|----------------|--------------------------------------------|----------------------------------------|-------|-----|-------------------------------------------------------------------------------------------|--------------------------------------|
| `TSGOOGLE-X1`  | `other_features/assertion_reasons`         | `#type-and-non-nullability-assertions` | info  | M   | `manual_review` (target `as_expression` with `where.field.const = false`, and `non_null`) | -                                    |
| `TSGOOGLE-X2`  | `other_features/assertion_syntax`          | `#type-assertion-syntax`               | minor | A   | `typescript:assertions` (`angle_syntax`)                                                  | safe `typescript:as_assertion`       |
| `TSGOOGLE-X3`  | `other_features/double_assertions`         | `#double-assertions`                   | minor | A   | `typescript:assertions` (`double_through_any`)                                            | unsafe `typescript:double_assertion` |
| `TSGOOGLE-X4`  | `other_features/object_literal_assertions` | `#type-assertions-and-object-literals` | minor | A   | `typescript:assertions` (`object_literal`)                                                | -                                    |
| `TSGOOGLE-X5`  | `other_features/custom_decorators`         | `#decorators`                          | info  | H   | `typescript:decorators`                                                                   | -                                    |
| `TSGOOGLE-X6`  | `other_features/decorator_placement`       | `#decorators`                          | minor | A   | `typescript:blank_lines` (`after_decorator = forbid`)                                     | safe `typescript:fix_blank_lines`    |
| `TSGOOGLE-X7`  | `other_features/wrapper_objects`           | `#wrapper-objects-for-primitive-types` | minor | A   | `typescript:builtins` (`forbid_new = String, Boolean, Number`)                            | -                                    |
| `TSGOOGLE-X8`  | `other_features/semicolons`                | `#automatic-semicolon-insertion`       | minor | A   | `typescript:semicolons` (`asi = forbid`)                                                  | safe `typescript:insert_semicolons`  |
| `TSGOOGLE-X9`  | `other_features/const_enums`               | `#const-enums`                         | minor | A   | `node_forbid` (`enum_declaration` with `const`)                                           | -                                    |
| `TSGOOGLE-X10` | `other_features/debugger`                  | `#debugger-statements`                 | major | A   | `node_forbid` (`debugger_statement`)                                                      | -                                    |
| `TSGOOGLE-X11` | `other_features/with`                      | `#with`                                | major | A   | `node_forbid` (`with_statement`)                                                          | -                                    |
| `TSGOOGLE-X12` | `other_features/dynamic_code`              | `#dynamic-code-evaluation`             | major | A   | `typescript:builtins` (`eval`, `Function` call and `new`)                                 | -                                    |
| `TSGOOGLE-X13` | `other_features/non_standard_features`     | `#non-standard-features`               | info  | H   | `typescript:builtins` (`non_standard`)                                                    | -                                    |
| `TSGOOGLE-X14` | `other_features/builtin_modification`      | `#modifying-built-in-objects`          | major | A   | `typescript:builtins` (`modify = forbid`)                                                 | -                                    |
| `TSGOOGLE-X15` | `other_features/global_symbols`            | `#modifying-built-in-objects`          | info  | H   | `typescript:global_scope` (`global_assignment`, `declare_global`)                         | -                                    |

Notes:

- `TSGOOGLE-X2` applies to `.ts` and `.d.ts` files; `.tsx` files cannot contain the angle form.
- `TSGOOGLE-X4` exempts `as const`.
- `TSGOOGLE-X8` reports statements ended by ASI (section 5.4): declarations, expressions, `return`, `throw`,
  `break`, `continue`, `do...while`, imports, exports and type aliases; class and interface members are not
  statements and are not covered.
- `TSGOOGLE-X12` exempts nothing: code loaders, the guide's exception, suppress the finding inline with a reason.

### 10.9 Naming

| Code           | ID                                  | Ref                          | Sev   | Det | Primitive                                                                                                    | Fix |
|----------------|-------------------------------------|------------------------------|-------|-----|--------------------------------------------------------------------------------------------------------------|-----|
| `TSGOOGLE-N1`  | `naming/ascii_identifiers`          | `#identifiers`               | minor | A   | `typescript:naming` (all declarations, `ascii_only = true`)                                                  | -   |
| `TSGOOGLE-N2`  | `naming/no_type_in_names`           | `#naming-style`              | info  | H   | `typescript:naming` (`forbid_pattern = ^k[A-Z]`, Hungarian prefixes)                                         | -   |
| `TSGOOGLE-N3`  | `naming/private_underscores`        | `#naming-style`              | minor | A   | `typescript:naming` (members, `forbid_prefix = _`, `forbid_suffix = _`)                                      | -   |
| `TSGOOGLE-N4`  | `naming/opt_prefix`                 | `#naming-style`              | minor | A   | `typescript:naming` (parameters, `forbid_prefix = opt_`)                                                     | -   |
| `TSGOOGLE-N5`  | `naming/interface_markers`          | `#naming-style`              | info  | H   | `typescript:naming` (interfaces, `forbid_pattern = ^I[A-Z][a-z]`, `forbid_suffix = Interface`)               | -   |
| `TSGOOGLE-N6`  | `naming/observable_suffix`          | `#naming-style`              | info  | M   | `manual_review` (target names ending with `$`)                                                               | -   |
| `TSGOOGLE-N7`  | `naming/descriptive_names`          | `#descriptive-names`         | info  | M   | `manual_review` (target declarations)                                                                        | -   |
| `TSGOOGLE-N8`  | `naming/short_names`                | `#descriptive-names`         | info  | H   | `typescript:naming` (`short_name_max_scope_lines = 10`)                                                      | -   |
| `TSGOOGLE-N9`  | `naming/acronyms`                   | `#camel-case`                | info  | H   | `typescript:naming` (`max_consecutive_capitals = 2`)                                                         | -   |
| `TSGOOGLE-N10` | `naming/dollar_sign`                | `#dollar-sign`               | info  | H   | `typescript:naming` (`forbid_pattern`: `$` other than a trailing one)                                        | -   |
| `TSGOOGLE-N11` | `naming/upper_camel_case`           | `#rules-by-identifier-type`  | minor | A   | `typescript:naming` (class, interface, type alias, enum, decorator, component: `upper_camel`)                | -   |
| `TSGOOGLE-N12` | `naming/lower_camel_case`           | `#rules-by-identifier-type`  | info  | H   | `typescript:naming` (variables, parameters, functions, methods, properties: `lower_camel`, `skip_overrides`) | -   |
| `TSGOOGLE-N13` | `naming/enum_values`                | `#rules-by-identifier-type`  | minor | A   | `typescript:naming` (enum member: `constant_case`)                                                           | -   |
| `TSGOOGLE-N14` | `naming/constants`                  | `#constants`                 | minor | A   | `typescript:naming` (`constant_case` outside module scope)                                                   | -   |
| `TSGOOGLE-N15` | `naming/type_parameters`            | `#type-parameters`           | minor | A   | `typescript:naming` (type parameter: `single_upper_or_upper_camel`)                                          | -   |
| `TSGOOGLE-N16` | `naming/unused_trailing_parameters` | `#underscore-_-prefixsuffix` | minor | A   | `typescript:naming` (trailing `_`-prefixed parameters of functions and arrows)                               | -   |
| `TSGOOGLE-N17` | `naming/underscore_unused`          | `#underscore-_-prefixsuffix` | info  | H   | `typescript:naming` (`underscore = unused_only`)                                                             | -   |
| `TSGOOGLE-N18` | `naming/trailing_underscore`        | `#underscore-_-prefixsuffix` | minor | A   | `typescript:naming` (`underscore = forbid_trailing`)                                                         | -   |
| `TSGOOGLE-N19` | `naming/namespace_import_aliases`   | `#imports-1`                 | minor | A   | `typescript:naming` (namespace import: `lower_camel`, `allow_names = $, THREE`)                              | -   |
| `TSGOOGLE-N20` | `naming/file_names`                 | `#imports-1`                 | info  | H   | `path_pattern` (`^[a-z0-9_]+(\.[a-z0-9_]+)*\.(d\.)?[mc]?tsx?$`)                                              | -   |
| `TSGOOGLE-N21` | `naming/aliases`                    | `#aliases`                   | info  | H   | `typescript:naming` (aliases: same format, `const` or `readonly`)                                            | -   |

Notes:

- `TSGOOGLE-N11` takes components from `.tsx` files (heuristic target, section 7.3); the rule stays automatic for
  every other target.
- `TSGOOGLE-N12` is heuristic because of its stated exemptions: module-level constants, aliases, arrow functions
  implementing an interface, overriding and implementing members, members of contextually typed literals.
- `TSGOOGLE-N14`: `CONSTANT_CASE` bindings in function or block scope, or static fields of classes nested in
  functions; local aliases with the same name as their source member and `static readonly` constants are exempt.
- `TSGOOGLE-N16` and `TSGOOGLE-N17` skip test names (`test_files`, `#test-names`) and class methods meant to be
  overridden (methods of abstract classes).
- `TSGOOGLE-N20` is heuristic (TS-32): the guide does not state a file-name rule; "files are snake_case" is derived
  from a sentence of `#imports-1`. Test and declaration suffixes are allowed.

### 10.10 Type system

| Code           | ID                                       | Ref                                               | Sev   | Det | Primitive                                                                     | Fix                                   |
|----------------|------------------------------------------|---------------------------------------------------|-------|-----|-------------------------------------------------------------------------------|---------------------------------------|
| `TSGOOGLE-T1`  | `type_system/inferrable_annotations`     | `#type-inference`                                 | minor | A   | `typescript:types` (`inferrable_annotations`)                                 | unsafe `typescript:remove_annotation` |
| `TSGOOGLE-T2`  | `type_system/redundant_type_arguments`   | `#type-inference`                                 | minor | A   | `typescript:types` (`redundant_type_arguments`)                               | unsafe `typescript:remove_annotation` |
| `TSGOOGLE-T3`  | `type_system/complex_annotations`        | `#type-inference`                                 | info  | M   | `manual_review` (target `variable_declarator`, `where.field.type = none`)     | -                                     |
| `TSGOOGLE-T4`  | `type_system/exported_api_annotations`   | `#exported-api`                                   | info  | H   | `typescript:api_annotations` (`exported_values`)                              | -                                     |
| `TSGOOGLE-T5`  | `type_system/return_types`               | `#return-types`                                   | info  | H   | `typescript:api_annotations` (`return_types`)                                 | -                                     |
| `TSGOOGLE-T6`  | `type_system/nullable_aliases`           | `#nullableundefined-type-aliases`                 | minor | A   | `typescript:types` (`nullable_aliases`)                                       | -                                     |
| `TSGOOGLE-T7`  | `type_system/null_handling`              | `#nullableundefined-type-aliases`                 | info  | M   | `manual_review` (target optional and nullable return types)                   | -                                     |
| `TSGOOGLE-T8`  | `type_system/structural_annotations`     | `#use-structural-types`                           | info  | M   | `manual_review` (target `object_literal`, `where.context = initializer`)      | -                                     |
| `TSGOOGLE-T9`  | `type_system/structural_interfaces`      | `#use-structural-types`                           | info  | H   | `typescript:types` (`structural_classes`)                                     | -                                     |
| `TSGOOGLE-T10` | `type_system/interfaces`                 | `#prefer-interfaces-over-type-literal-aliases`    | minor | A   | `typescript:types` (`type_literal_aliases`)                                   | unsafe `typescript:type_to_interface` |
| `TSGOOGLE-T11` | `type_system/array_type`                 | `#arrayt-type`                                    | minor | A   | `typescript:array_type`                                                       | unsafe `typescript:array_type`        |
| `TSGOOGLE-T12` | `type_system/index_key_names`            | `#indexable-types--index-signatures-key-string-t` | info  | H   | `typescript:types` (`index_key_names`)                                        | -                                     |
| `TSGOOGLE-T13` | `type_system/maps_over_index_signatures` | `#indexable-types--index-signatures-key-string-t` | info  | M   | `manual_review` (target `index_signature`)                                    | -                                     |
| `TSGOOGLE-T14` | `type_system/simple_types`               | `#mapped-and-conditional-types`                   | info  | M   | `manual_review` (target `mapped_type`, `conditional_type`)                    | -                                     |
| `TSGOOGLE-T15` | `type_system/any`                        | `#any-type`                                       | minor | A   | `typescript:types` (`any`, `any_allow_with_suppression = true`)               | -                                     |
| `TSGOOGLE-T16` | `type_system/any_explanation`            | `#suppressing-any-lint-warnings`                  | info  | H   | `typescript:types` (`any_explanation`)                                        | -                                     |
| `TSGOOGLE-T17` | `type_system/empty_object_type`          | `#-type`                                          | info  | H   | `typescript:types` (`empty_object_type`)                                      | -                                     |
| `TSGOOGLE-T18` | `type_system/tuple_types`                | `#tuple-types`                                    | info  | M   | `manual_review` (target interfaces named `*Pair` with two members)            | -                                     |
| `TSGOOGLE-T19` | `type_system/wrapper_types`              | `#wrapper-types`                                  | minor | A   | `typescript:types` (`wrapper_types`: `String`, `Boolean`, `Number`, `Object`) | unsafe `typescript:primitive_types`   |
| `TSGOOGLE-T20` | `type_system/return_only_generics`       | `#return-type-only-generics`                      | minor | A   | `typescript:type_parameters` (`return_only`)                                  | -                                     |
| `TSGOOGLE-T21` | `type_system/explicit_generic_arguments` | `#return-type-only-generics`                      | info  | H   | `typescript:export_graph` (`explicit_generic_arguments`)                      | -                                     |

Notes:

- `TSGOOGLE-T1`: an annotation that is exactly `string`, `number` or `boolean` on a non-exported variable or
  parameter initialised with a literal of that kind.
- `TSGOOGLE-T4` and `TSGOOGLE-T5` follow the guide's text and examples of `isolatedDeclarations`, not the compiler
  option (TS-27): exported declarations and non-private members of exported classes whose initialiser is not a
  literal, and exported functions with a `return expr` and no return type.
- `TSGOOGLE-T6`: the top-level union of a type alias includes `null` or `undefined`.
- `TSGOOGLE-T11`: simple element types (names, dotted names, keywords) use `T[]` and `readonly T[]`; complex ones
  (object types, unions, parenthesised and generic types, tuples) use `Array<...>` and `ReadonlyArray<...>`, at each
  nesting level.
- `TSGOOGLE-T15` reports `any` in type positions unless a suppression comment precedes it; `TSGOOGLE-T16` then asks
  for the explanation.
- `TSGOOGLE-T17` is a review item: `#-type` says to avoid `{}` and `#wrapper-types` recommends it as the replacement
  of `Object`; the guide contradicts itself (TS-27).

### 10.11 Toolchain, comments and policies

| Code           | ID                                     | Ref                                          | Sev   | Det | Primitive                                                                                                                | Fix                            |
|----------------|----------------------------------------|----------------------------------------------|-------|-----|--------------------------------------------------------------------------------------------------------------------------|--------------------------------|
| `TSGOOGLE-R1`  | `toolchain/ts_comment_directives`      | `#ts-ignore`                                 | major | A   | `typescript:comment_directives`                                                                                          | -                              |
| `TSGOOGLE-R2`  | `toolchain/expect_error_in_tests`      | `#ts-ignore`                                 | info  | M   | `manual_review` (target `@ts-expect-error` in test files)                                                                | -                              |
| `TSGOOGLE-J1`  | `comments/jsdoc_or_line_comments`      | `#jsdoc-versus-comments`                     | info  | H   | `typescript:jsdoc` (`attached`)                                                                                          | -                              |
| `TSGOOGLE-J2`  | `comments/comment_indentation`         | `#multi-line-comments`                       | info  | H   | `typescript:comment_form` (`indent`)                                                                                     | -                              |
| `TSGOOGLE-J3`  | `comments/line_comments`               | `#multi-line-comments`                       | minor | A   | `typescript:comment_form` (`block_comments`)                                                                             | -                              |
| `TSGOOGLE-J4`  | `comments/boxes`                       | `#multi-line-comments`                       | info  | H   | `typescript:comment_form` (`boxes`)                                                                                      | -                              |
| `TSGOOGLE-J5`  | `comments/jsdoc_form`                  | `#jsdoc-general-form`                        | minor | A   | `typescript:comment_form` (`jsdoc_multi_line_form`)                                                                      | safe `typescript:jsdoc_layout` |
| `TSGOOGLE-J6`  | `comments/jsdoc_well_formed`           | `#jsdoc-general-form`                        | info  | H   | `typescript:jsdoc` (`well_formed`)                                                                                       | -                              |
| `TSGOOGLE-J7`  | `comments/markdown`                    | `#markdown`                                  | info  | H   | `typescript:jsdoc` (`markdown_lists`)                                                                                    | -                              |
| `TSGOOGLE-J8`  | `comments/tag_subset`                  | `#jsdoc-tags`                                | info  | M   | `manual_review` (target JSDoc block tags)                                                                                | -                              |
| `TSGOOGLE-J9`  | `comments/tag_lines`                   | `#jsdoc-tags`                                | minor | A   | `typescript:jsdoc` (`tag_lines`)                                                                                         | -                              |
| `TSGOOGLE-J10` | `comments/wrap_indent`                 | `#line-wrapping`                             | minor | A   | `typescript:comment_form` (`jsdoc_wrap_indent`, `wrap_indent = 4`)                                                       | safe `typescript:jsdoc_layout` |
| `TSGOOGLE-J11` | `comments/document_exports`            | `#document-all-top-level-exports-of-modules` | minor | A   | `typescript:preceding_comment` (exported declarations, `require = jsdoc`)                                                | -                              |
| `TSGOOGLE-J12` | `comments/meaningful_documentation`    | `#document-all-top-level-exports-of-modules` | info  | M   | `manual_review` (target JSDoc of declarations)                                                                           | -                              |
| `TSGOOGLE-J13` | `comments/class_comments`              | `#class-comments`                            | info  | M   | `manual_review` (target class JSDoc)                                                                                     | -                              |
| `TSGOOGLE-J14` | `comments/third_person`                | `#method-and-function-comments`              | info  | H   | `typescript:jsdoc` (`third_person`)                                                                                      | -                              |
| `TSGOOGLE-J15` | `comments/parameter_property_docs`     | `#parameter-property-comments`               | minor | A   | `typescript:jsdoc` (`parameter_properties`)                                                                              | -                              |
| `TSGOOGLE-J16` | `comments/no_jsdoc_types`              | `#jsdoc-type-annotations`                    | minor | A   | `typescript:jsdoc` (`no_types`)                                                                                          | -                              |
| `TSGOOGLE-J17` | `comments/redundant_tags`              | `#jsdoc-type-annotations`                    | minor | A   | `typescript:jsdoc` (`redundant_tags`)                                                                                    | -                              |
| `TSGOOGLE-J18` | `comments/parameter_name_comments`     | `#comments-when-calling-a-function`          | info  | M   | `manual_review` (target calls with literal arguments)                                                                    | -                              |
| `TSGOOGLE-J19` | `comments/parameter_name_comment_form` | `#comments-when-calling-a-function`          | info  | H   | `typescript:call_comments`                                                                                               | -                              |
| `TSGOOGLE-J20` | `comments/docs_before_decorators`      | `#place-documentation-prior-to-decorators`   | minor | A   | `typescript:jsdoc` (`before_decorators`)                                                                                 | -                              |
| `TSGOOGLE-Y1`  | `policies/consistency`                 | `#consistency`                               | info  | M   | `manual_review` (target file)                                                                                            | -                              |
| `TSGOOGLE-Y2`  | `policies/deprecation`                 | `#deprecation`                               | info  | M   | `manual_review` (target `export_declaration`, `where.field.form = named, default`, `specifiers = none`, `module = none`) | -                              |
| `TSGOOGLE-Y3`  | `policies/deprecation_directions`      | `#deprecation`                               | info  | H   | `typescript:jsdoc` (`deprecated_text`)                                                                                   | -                              |

Notes:

- `TSGOOGLE-R1` reports `@ts-ignore`, `@ts-nocheck` and `@ts-expect-error`, except `@ts-expect-error` in
  `test_files`, as the guide allows; `TSGOOGLE-R2` then asks whether a cast would do.
- `TSGOOGLE-J3`: a non-JSDoc `/* */` comment on its own lines; inline `/* name= */` comments are not covered.
- `TSGOOGLE-J11`: an exported declaration with no `/** */` before it or before its decorators; re-exports and
  symbols exported only for tooling (decorated with a framework decorator, such as `@NgModule`) are exempt.
- `TSGOOGLE-J17`: `@implements`, `@enum`, `@private`, `@override` on a declaration that uses the matching keyword is
  automatic; the guide's "etc." (`@extends`, `@abstract`, `@template`) is in the parameter list too, so the rule
  covers them with the same exactness.
- `TSGOOGLE-J8` stays manual: the guide says only a subset of tags is allowed and does not list it (TS-27).

### 10.12 Exemptions that are not rules

| Statement                                                                                                                                                                                                                                                             | Where it is enforced                                              |
|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------------------------------------------------------------|
| Overriding and implementing members follow their base's casing (`#overridden-and-implemented-members`)                                                                                                                                                                | `skip_overrides` of `typescript:naming` (section 7.3)             |
| Test names may use `_` (`#test-names`)                                                                                                                                                                                                                                | `skip_tests` of `typescript:naming`                               |
| Blank lines inside class braces are free; parentheses around a single arrow parameter are optional; indentation inside multi-line templates is free; `import type` is optional; `forEach` and indexed `for` are allowed; `String()`, `Boolean()` and `!!` are allowed | No rule may report them (section 13.1 has a test per permission)  |
| Generated code is exempt (`#generated-code-mostly-exempt`)                                                                                                                                                                                                            | `exclude` or `[files] <glob> = none`; not decidable from the code |

### 10.13 Considered, not rules

| Guide sections                                                                  | Class        | Reason                            |
|---------------------------------------------------------------------------------|--------------|-----------------------------------|
| `#import-paths` (import by path, not by module name of the build)               | out of scope | Needs the build configuration     |
| `#do-not-define-properties-on-arrays`                                           | out of scope | Needs the type of the object      |
| `#properties-used-outside-of-class-lexical-scope` (Angular template use)        | out of scope | Needs templates and type checking |
| `#modifying-built-in-objects` (libraries that modify built-ins)                 | out of scope | Needs dependency knowledge        |
| `#typescript-compiler` (all files type-check)                                   | out of scope | Needs `tsc`                       |
| `#conformance` (tsetse, tsec)                                                   | out of scope | External frameworks               |
| `#consistency` (new files and new code in style), `#reformatting-existing-code` | out of scope | Needs the version history         |
| `#style-guide-goals` (strict deps, autoformatting)                              | out of scope | Build tooling                     |
| Formatting (`#formatting-*` anchors, empty)                                     | not stated   | Section 10.1 (TS-26)              |

## 11. Presets and configuration

### 11.1 Presets

| Preset              | `[rulesets]`          | `[jccs]`                                                 | `[addon:typescript]` | Effect                                      |
|---------------------|-----------------------|----------------------------------------------------------|----------------------|---------------------------------------------|
| `typescript:google` | `typescript = google` | `exclude = node_modules, dist, build`, `fail_on = minor` | defaults             | A TypeScript project, Google style          |
| `typescript:core`   | `typescript = core`   | `exclude = node_modules, dist, build`, `fail_on = minor` | defaults             | A TypeScript project, TypeScript team style |

- Each ruleset ships the preset of its name (SET-10). `jccs init --preset typescript:google` adds `typescript` to
  `[addons] enable` (plan 18 §7.5).
- The presets leave `[jccs] languages` alone: no vanilla language claims TypeScript files, so C and Make stay
  active for the files they claim (TS-14). `exclude` keeps dependencies and build output out of projects that are not
  git repositories (`use_gitignore` already covers the others).
- Presets set only their ruleset, `exclude` and `fail_on`, never a rule argument, so conventions are
  not mixed (CPP-32 practice, TS-14).

### 11.2 `[addon:typescript]`

A key is an addon key only when several rules or both rulesets read it; everything else is a rule argument, tuned
with `[rule:<id>]` and set by presets (TS-14).

| Key            | Type                                    | Default                                                    | Read by                                                                                            |
|----------------|-----------------------------------------|------------------------------------------------------------|----------------------------------------------------------------------------------------------------|
| `tsconfig`     | str (path relative to the project root) | `tsconfig.json`                                            | The frontend `hints` and `link` (path aliases, `moduleDetection`): every PROJECT rule of both sets |
| `entry_points` | list of globs                           | empty: the `main`, `types` and `exports` of `package.json` | `typescript:export_graph` (`TSGOOGLE-S13`, `TSGOOGLE-S14`, `TSCORE-T3`)                            |
| `test_files`   | list of globs                           | `*.test.ts`, `*.spec.ts`, `*_test.ts`, `**/__tests__/**`   | `TSGOOGLE-R1`, `TSGOOGLE-R2`, `TSGOOGLE-N16`, `TSGOOGLE-N17`                                       |

Not keys, and why:

| Proposed key                  | Where it is instead                                                                                                                                   |
|-------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------|
| `indent_width`, `quote_style` | Arguments of `TSCORE-S9` and of the quote rules; the Google set has no indentation rule                                                               |
| TypeScript version            | No key: new syntax of TypeScript 5.x arrives as contextual keywords, which parse in every version; the frontend `version` records the syntax it knows |
| `jsx`                         | The kind `typescript:tsx` decides it per file, as `tsc` does                                                                                          |
| Decorator packages            | Argument `allow_packages` of `TSGOOGLE-X5`                                                                                                            |

`validate_settings` refuses a `tsconfig` path outside the project and an invalid glob with `typescript:E0001` and
the key, so JCCS reports the key line (exit code 3), like CPP-31.

### 11.3 Inline suppression

Inline suppression is a JCCS feature for every language, decided by plan 25; this addon does not design it (TS-15).
`jccs-typescript` 1.0.0 declares `comment_syntax = ("//",)` and no native form. Once plan 25 ships, the JCCS form
(`// jccs: ignore[TSGOOGLE-K20] -- <reason>`) works in TypeScript files through the `comment` tokens of the lexer,
with no addon change.

`jccs-typescript` 1.1.0 depends on `jarbin-c-coding-style>=3.5,<4` (JCCS 3.5.0 ships plan 25), calls
`jccs_api.require(2)` and declares the ESLint forms (tool `eslint`) with `NativeSuppression`:

| Form                                                                               | Scope                           | Names resolved through                                                           |
|------------------------------------------------------------------------------------|---------------------------------|----------------------------------------------------------------------------------|
| `// eslint-disable-line <rules>`                                                   | line                            | The `names` table of the form, then rule codes                                   |
| `// eslint-disable-next-line <rules>`                                              | next physical line              | Same                                                                             |
| `/* eslint-disable <rules> */` ... `/* eslint-enable <rules> */`                   | block; the end repeats the list | Same                                                                             |
| `/* eslint-disable <rules> */` before the first statement, with no matching enable | file                            | Same                                                                             |
| `// tslint:disable-next-line:<rule>`                                               | next physical line              | Same (the Google guide names this form in `#overridden-and-implemented-members`) |

- The `names` table maps an ESLint or typescript-eslint rule to a rule of this addon only when it checks the
  statement of that rule (`eqeqeq` with `null: ignore` -> `TSGOOGLE-K20`, `no-var` -> `TSGOOGLE-V1`,
  `@typescript-eslint/array-type` -> `TSGOOGLE-T11`); it is not an alias table, so aliases stay exact (TS-09). An
  ESLint name may map to one rule per set; the active set decides.
- A bare `eslint-disable` (no rule list), `eslint-disable` with a glob, and `tslint:disable` without a rule are
  recognised and never honoured (plan 25 §6.4). `@ts-ignore`, `@ts-expect-error` and `@ts-nocheck` are compiler
  directives, never suppressions: they are the subject of `TSGOOGLE-R1`.
- Each project chooses the honoured tools with `[suppressions] native` (plan 25 §10.1); the presets set
  `policy = allow` and `native = all` from 1.1.0.

## 12. Errors and self-test

### 12.1 Errors

| Code               | Class                     | Base (`jccs_api.errors`) | When                                                                                                                       |
|--------------------|---------------------------|--------------------------|----------------------------------------------------------------------------------------------------------------------------|
| `typescript:E0001` | `TypeScriptSettingsError` | `ConfigError`            | `tsconfig` outside the project, or an invalid glob in `entry_points` or `test_files`                                       |
| `typescript:E0002` | `TypeScriptArgumentError` | `ConfigError`            | A rule argument combination a primitive cannot use (`style = any` with a `forbid_prefix`, an unknown `check` value)        |
| `typescript:E0003` | `TsconfigError`           | `ConfigError`            | The tsconfig named by the key exists but cannot be read even tolerantly; a missing default `tsconfig.json` is not an error |

Frontend bugs are not addon errors: a raise in a hook is `jccs/analysis-error` (plan 20 §6.3), printed with the
`issues` URL of the manifest.

### 12.2 Self-test cases (`jccs addons --test typescript`)

| Case                | Checks                                                                                                                            |
|---------------------|-----------------------------------------------------------------------------------------------------------------------------------|
| `tokens-lossless`   | Joining the tokens of an embedded hostile sample (regular expressions, nested templates, JSX, `>>` in types) gives the text       |
| `regex-or-division` | `a / b / c` gives two divisions; `x = /b/g` and `if (x) /re/.test(y)` give one `regex` token each                                 |
| `asi`               | `return` then a line break then `x` gives a `return` with no argument and an expression statement; `a\n(b)` is one call           |
| `parser-recovery`   | A broken class member followed by a valid function: one `error` node, the function still parsed                                   |
| `type-arguments`    | `f<T>(x)` is a call with type arguments; `a < b > (c)` in an expression without a valid type list is two comparisons              |
| `verifier-refuses`  | A whitespace edit that changes ASI, an edit inside JSX text and a token change are refused; a reindent and a requote are accepted |
| `settings-error`    | An invalid `tsconfig` path raises `typescript:E0001`                                                                              |

## 13. Tests

### 13.1 Suites

`addons/jccs-typescript/tests/`, JarTest only, layout of `addons/jccs-sample/tests/` (ADD-21: `make tests` runs it in
its own process).

| Group      | Test files                                                                                                                      | Checks                                                                                                                                                                                                 |
|------------|---------------------------------------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `CONTRACT` | `JT_CONTRACT.py`                                                                                                                | `addon_contract_suite(ADDON, samples)`: manifest, rules and examples, primitives, fixers, frontend                                                                                                     |
| `UNITS`    | `JT_UNITS_TYPESCRIPT_Lexer`, `_Parser`, `_Types`, `_Jsx`, `_Asi`, `_Scopes`, `_Jsonc`, `_Facts`, `_Index`, `_Verifier`, `_Memo` | Every row of sections 5.2 to 5.6, 5.9 and 5.10 (memo shared, released units without cycles), recovery, scopes and shadowing, tsconfig reading, module resolution                                       |
| `UNITS`    | `JT_UNITS_TYPESCRIPT_Primitives_<family>`                                                                                       | Parameters, defaults, refusals, unshadowed built-ins, per primitive family                                                                                                                             |
| `RUNS`     | `JT_RUNS_TYPESCRIPT_Google`, `JT_RUNS_TYPESCRIPT_Core`                                                                          | Preset run of a realistic project per set: expected findings and exit code; every rule has a non-empty `ref`; the permissions of section 10.12 are never reported; `run_fix`: verifier and idempotence |
| `RUNS`     | `JT_RUNS_TYPESCRIPT_Kinds`                                                                                                      | `.ts`, `.d.ts`, `.mts`, `.tsx` in one project: kinds, JSX only in `tsx`, declaration-only rules, the JCCS 3.4.0 claims                                                                                 |
| `RUNS`     | `JT_RUNS_TYPESCRIPT_Performance`                                                                                                | Cold run of the typical project under its budget (section 13.3); the same report serial and with `--parallel`                                                                                          |

Rule examples: every rule has at least one `good` and one `bad` example (plan 03 §6.5); heuristic rules also have a
`good` example of the case the heuristic MUST NOT report (a shadowed `Array`, a `.ts` file named like a Qt
translation, `IPAddress` for `TSCORE-N2`).

An optional parity suite compares the rules mapped by the `names` table of section 11.3 with ESLint and
typescript-eslint run in a scratch directory; it is skipped when Node.js is not installed, and never part of
`make tests` (like the Python parity suite, plan 23 §10.3).

### 13.2 Robustness corpus

| Corpus     | Content                                                                                                                                                                                                                                                                                | Run by                                       |
|------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|----------------------------------------------|
| Hostile    | Committed snippets: every row of section 5.2, ASI traps, regex and division, `<` ambiguities, JSX edge cases, unbalanced braces, CRLF, U+2028, BOM, 10 000-level nesting, a minified bundle, empty files                                                                               | `UNITS`                                      |
| Real-world | Open-source TypeScript projects pinned by commit in `scripts/corpus.py` (candidates: `microsoft/TypeScript` at a 5.x tag, `angular/components`, `vitejs/vite`, `colinhacks/zod`, `date-fns/date-fns`, a slice of `DefinitelyTyped` for declaration files), downloaded, never committed | `make corpus` in the addon, not `make tests` |

Real-world acceptance (TS-28): no `jccs/analysis-error`; lossless on every file; at most 0.5 % of significant tokens
inside `error` nodes over the corpus; every remaining error region listed in the corpus report.

### 13.3 Performance

| Case (plan 09 §2 budgets)            | Target                                                          |
|--------------------------------------|-----------------------------------------------------------------|
| Typical: ~50 files, ~10k LOC, cold   | under 3 s (C budget: 2 s)                                       |
| Medium: ~1k files, ~100k LOC, cold   | under 15 s (C budget: 10 s)                                     |
| Warm run, no change                  | same as C: results from the cache                               |
| `--parallel auto` on the medium case | the module index linked once before the workers start (plan 26) |

Measured on the real-world corpus by `scripts/corpus.py --bench`; per-rule time with `--super-verbose`. The JCCS
harness `scripts/bench_check.py` (plan 26) runs on a frozen TypeScript corpus kept out of git (`.bench/corpus-ts`):
its diagnostics digest MUST stay the same across every speed change, serial and with `--parallel auto`, and the
serial cold time and the peak memory are recorded per milestone, as plan 26 did for Python and C++.

## 14. Documentation

| Audience   | Pages                                                                                                                                                                                                                                         |
|------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Users      | `addons/jccs-typescript/README.md` (install, enable, presets, kinds, settings, the `.ts` translation-file note); rule pages generated by `jccs_api.docs.generate_rule_pages` into `addons/jccs-typescript/docs/rules/google/` and `.../core/` |
| JCCS users | `docs/guides/addons.md` and the root `README.md`: the official addons and their install command                                                                                                                                               |
| JCCS 3.4.0 | `devs/docs/sources/languages.md`, `docs/addons/manifest.md`, `docs/addons/writing-an-addon.md`: multi-dot globs and specific claims                                                                                                           |
| Developers | `addons/jccs-typescript/README.md` section for contributors: lexer rescanning, ASI, verifier proofs, how to add a rule to a set                                                                                                               |
| Plans      | `devs/plans/README.md`: row for this plan and reading-order step (same change as the plan, README section 4)                                                                                                                                  |

## 15. Delivery

| Milestone | Content                                                                                                                                                                            | Depends on | User-visible     |
|-----------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|------------|------------------|
| M0        | JCCS 3.4.0: multi-dot glob claims and specific claims within a language (section 6), with tests and docs                                                                           | -          | in JCCS          |
| M1        | Skeleton, manifest, kinds, lexer with rescanning, TOKENS layer, verifier (whitespace proof); token rules (`TSGOOGLE-B1` to `B6`, `P1`, `P2`, `P4`, `P5`, `R1`, `S25`, `TSCORE-Q1`) | M0         | no (pre-release) |
| M2        | Parser (statements, expressions, types, JSX), ASI, vocabulary, scopes, JSDoc parsing, tsconfig reader; hostile and real-world corpora green                                        | M1         | no               |
| M3        | Normalised-tree proof; batch 1: layout, semicolons, naming, comments of both sets; safe fixers                                                                                     | M2         | no               |
| M4        | Batch 2: variables, classes, functions, literals, control structures, other features, type system, Do's and Don'ts, More on Functions; facts, module index, PROJECT primitives     | M3         | no               |
| M5        | Unsafe fixers, presets, settings, errors, self-test                                                                                                                                | M4         | no               |
| M6        | Manual review items, rule pages, README, CHANGELOG, performance check; release `jccs-typescript` 1.0.0 (`jarbin-c-coding-style>=3.4,<4`)                                           | M5         | yes              |
| M7        | Native ESLint forms of section 11.3 with JCCS 3.5.0; release 1.1.0                                                                                                                 | M6         | yes              |

Each milestone leaves the addon suite and `make tests` green.

## 16. Decisions

| ID      | Topic                  | Decision                                                                                                                                                                                                                                                                                                                          | Status      |
|---------|------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------|
| `TS-01` | Identity               | Distribution `jccs-typescript`, entry point and addon `typescript`, package `jccs_typescript`, language `typescript`, in `addons/jccs-typescript/`                                                                                                                                                                                | implemented |
| `TS-02` | Frontend technology    | Hand-written lossless lexer and error-tolerant recursive-descent parser in pure Python; no tree-sitter, no `tsc`, no Node.js                                                                                                                                                                                                      | implemented |
| `TS-03` | Code reuse             | Imports `jccs_api` only; reuses the design of the C and C++ frontends, not their code                                                                                                                                                                                                                                             | implemented |
| `TS-04` | Kinds                  | `source`, `declaration`, `tsx`; `*.d.ts` claimed through multi-dot globs and the specific-claim rule of JCCS 3.4.0                                                                                                                                                                                                                | implemented |
| `TS-05` | Determinism            | The output depends only on the files, `tsconfig` content and `[addon:typescript]` settings                                                                                                                                                                                                                                        | implemented |
| `TS-06` | Lexing                 | The parser drives rescanning of `/`, `}`, `>` and JSX, as the TypeScript compiler does; no lexer-only guess survives in the token stream of a parsed region                                                                                                                                                                       | implemented |
| `TS-07` | Ambiguities            | Decided by the TypeScript compiler's own lookahead rules (arrows, type arguments, contextual keywords), never by types                                                                                                                                                                                                            | implemented |
| `TS-08` | Module resolution      | Relative and `paths` specifiers resolved to project files with the TypeScript extension and `.js` mapping rules; packages are external                                                                                                                                                                                            | implemented |
| `TS-09` | Codes and aliases      | `TSGOOGLE-` and `TSCORE-` + category letter + number; no aliases (the guides number nothing); ESLint names only in the `names` table of native suppression                                                                                                                                                                        | implemented |
| `TS-10` | No mixed conventions   | A ruleset holds only rules stated by its guidance, each citing the exact section in `[standard] ref`; users combine sets with `[rules] enable`                                                                                                                                                                                    | implemented |
| `TS-11` | Primitives             | Vanilla generic primitives wherever they fit; `typescript:` primitives parameterised and shared by both sets                                                                                                                                                                                                                      | implemented |
| `TS-12` | Severities             | `major` defects and security hazards, `minor` decidable rules, `info` heuristics, "prefer" statements and review items                                                                                                                                                                                                            | implemented |
| `TS-13` | Default set            | `google` is the default; `core` is opt-in, because the TypeScript team's wiki says it is not prescriptive for the community (user decision, 2026-12-12)                                                                                                                                                                           | implemented |
| `TS-14` | Addon keys and presets | `[addon:typescript]` holds `tsconfig`, `entry_points`, `test_files`; presets set the ruleset, `exclude`, `fail_on` only, never `languages` (user decision, 2026-12-12)                                                                                                                                                            | implemented |
| `TS-15` | Inline suppression     | Designed by plan 25; 1.0.0 declares `comment_syntax` only; 1.1.0 declares the ESLint forms                                                                                                                                                                                                                                        | implemented |
| `TS-16` | JSDoc                  | JSDoc blocks are parsed and attached to declarations by the frontend; comment rules read that model                                                                                                                                                                                                                               | implemented |
| `TS-17` | Fixers                 | Safe fixers are proven by the whitespace proof or the normalised-tree proof of section 5.9; every other token change is `unsafe`                                                                                                                                                                                                  | implemented |
| `TS-18` | JCCS prerequisites     | Multi-dot glob claims and specific claims within a language ship in JCCS 3.4.0 (a minor release: kind assignment changes), before the addon (user decision, 2026-12-12)                                                                                                                                                           | implemented |
| `TS-19` | Scopes                 | The frontend builds scopes and references so rules can tell shadowed built-ins, reassignment and unused bindings without types                                                                                                                                                                                                    | implemented |
| `TS-20` | Project files          | `tsconfig.json` (with in-project `extends`) and `package.json` are read once per run by `hints`; a JSONC reader tolerates comments and trailing commas                                                                                                                                                                            | implemented |
| `TS-21` | JavaScript             | Not claimed by this addon; JavaScript gets its own addon later (user decision, 2026-12-12). Presets combining several addons are a possible later JCCS feature, not planned                                                                                                                                                       | implemented |
| `TS-22` | Syntax coverage        | TypeScript 5.x and ECMAScript 2025 syntax; later syntax is an `error` node until the frontend `version` is bumped                                                                                                                                                                                                                 | implemented |
| `TS-23` | Do's and Don'ts scope  | Its rules apply to every kind; a project narrows them with `include` / `exclude` globs of `[rule:<id>]`                                                                                                                                                                                                                           | implemented |
| `TS-24` | Scope of 1.0.0         | Every automatic, heuristic and manual rule of both rulesets ships in 1.0.0 (210 `google` rules, 39 `core` rules; section 17)                                                                                                                                                                                                      | implemented |
| `TS-25` | `core` type names      | `TSCORE-N1` does not cover type parameters (not stated by the wiki)                                                                                                                                                                                                                                                               | implemented |
| `TS-26` | Google formatting      | No indentation, line length, brace or trailing-comma rule in `google`: the guide states none                                                                                                                                                                                                                                      | implemented |
| `TS-27` | Google ambiguities     | Leading zeros exempt `0`, `0.x`, `0e`; one-statement-per-line applies to control blocks only; `{}` is a review item; the tag subset is manual; `isolatedDeclarations` follows the guide's text                                                                                                                                    | implemented |
| `TS-28` | Robustness gate        | Real-world corpus: no analysis error, lossless, at most 0.5 % of significant tokens in error nodes                                                                                                                                                                                                                                | accepted    |
| `TS-29` | Tool configuration     | The dprint and ESLint configuration of `microsoft/TypeScript` is not a source of `core`, and no third ruleset is built from it (user decision, 2026-12-12)                                                                                                                                                                        | implemented |
| `TS-30` | Guide snapshots        | `[standard] version` is the date the page was read; every page re-read before each minor release of the addon                                                                                                                                                                                                                     | implemented |
| `TS-31` | `TSCORE-T3`            | Kept as a heuristic generalisation of the wiki's "components" to project modules (user decision, 2026-12-12)                                                                                                                                                                                                                      | implemented |
| `TS-32` | `TSGOOGLE-N20`         | File names in snake_case is a heuristic `info` rule: derived from `#imports-1`, not stated as a rule (user decision, 2026-12-12)                                                                                                                                                                                                  | implemented |
| `TS-33` | Speed                  | The plan 26 practices of `jccs-python` and `jccs-cpp` are design rules from M1 (section 5.10): unit memo released with the file, models once per file, one shared walk, project models once per run, cross-file data in facts and link so the index is warmed before the fork, `hints` without lexing, narrow `dependency_digest` | implemented |
| `TS-34` | `TSGOOGLE-K5` removed  | The review item on indexed `for` loops is not shipped: the guide allows indexed `for` and `forEach` explicitly, and no rule reports a permission (section 10.12) (user decision, 2026-12-13)                                                                                                                                      | implemented |

## 17. Invariants and limits

INVARIANT: the addon imports `jccs_api` only (`check_manifest` of `jccs_api.testing`).
INVARIANT: joining the tokens of a file gives its decoded text back (`JT_UNITS_TYPESCRIPT_Lexer`, self-test
           `tokens-lossless`).
INVARIANT: the frontend never raises on bad input; unparseable regions are `error` nodes (`JT_UNITS_TYPESCRIPT_Parser`).
INVARIANT: the frontend output depends only on the files, the project files and `[addon:typescript]` (TS-05).
INVARIANT: a safe fix is applied only when its proof of section 5.9 holds (`JT_UNITS_TYPESCRIPT_Verifier`).
INVARIANT: a ruleset holds only rules stated by its guidance, and every rule cites the exact section in `[standard]
           ref` (`JT_RUNS_TYPESCRIPT_Google`, `JT_RUNS_TYPESCRIPT_Core`).
INVARIANT: every rule code of `google` starts with `TSGOOGLE-` and every rule code of `core` with `TSCORE-` (SET-07).
INVARIANT: no rule reports a permission the Google guide grants (section 10.12; `JT_RUNS_TYPESCRIPT_Google`).
INVARIANT: serial and `--parallel` runs give the same report (`scripts/bench_check.py` digest,
           `JT_RUNS_TYPESCRIPT_Performance`).
INVARIANT: a released unit holds no reference cycle (`UnitMemo.clear`; `JT_UNITS_TYPESCRIPT_Memo`).
LIMIT:     no types: rules that depend on the type of an expression decide a syntactic subset and are heuristic.
LIMIT:     names imported from packages are unknown; a built-in name is trusted only when unshadowed in the file.
LIMIT:     `*.ts` files that are not TypeScript (Qt Linguist XML) are read as TypeScript unless `[files]` says `none`.
LIMIT:     project-wide rules (unused exports, static dispatch, explicit generic arguments) see only project files;
           consumers outside the project are covered by `entry_points`.
LIMIT:     text inside template literals and JSX text is code-adjacent text: whitespace edits there are refused.
LIMIT:     the verifier is not told which fixer a safe fix comes from: JCCS calls `Verifier.same_program`, which
           accepts a fix when either the whitespace proof or the normalised-tree proof of section 5.9 holds, not only
           the proof its fixer declares (`Verifier.prove` checks one declared proof, in the unit tests only).
LIMIT:     JCCS hands the frontend only the files of `PROJECT_FILES` (`tsconfig.json`, `tsconfig.base.json`,
           `package.json` at the project root): a tsconfig with another name or folder (`[addon:typescript] tsconfig =
           tsconfig.app.json`, or an `extends` parent such as `configs/base.json`) is not read, without error, and its
           `paths` and `baseUrl` are unknown.
LIMIT:     a `manual_review` rule can select on a field value but not on the presence of a node field, so the
           frontend adds boolean fields for the rules that need one (section 5.5); rules whose target needs more
           (`TSGOOGLE-F21` in functions nested in methods, `K9`, `K13`, `T7`, `J8`, `J12`, `J13`, `J18`, `R2`,
           `TSCORE-N8`, `H3`) keep a wider target and ask the question on it.
TODO:      `scripts/corpus.py` and the real-world gate (TS-28); the ESLint parity suite (section 13.1).

Rule counts of 1.0.0:

| Set      | Automatic | Heuristic | Manual | Total |
|----------|-----------|-----------|--------|-------|
| `google` | 106       | 68        | 36     | 210   |
| `core`   | 26        | 10        | 3      | 39    |

## 18. Open questions

None: decided on 2026-12-12 (`google` by default, no ruleset from the TypeScript repository's tool configuration,
JavaScript in a later separate addon, `TSCORE-T3` kept as a heuristic, JCCS 3.4.0 for the prerequisites,
`TSGOOGLE-N20` heuristic, presets without `languages`).
