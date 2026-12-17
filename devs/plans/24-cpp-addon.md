# 24: C++ addon

Code:    addons/jccs-cpp/
Plans:   04-c-source-analysis.md, 07-automatic-fixing.md, 09-performance.md, 11-testing-and-quality-assurance.md,
         18-addon-system.md, 19-public-api.md, 20-language-frontends.md, 21-extension-registries.md, 22-rulesets.md,
         25-inline-suppression.md, 28-fix-coverage.md
Checked: 2026-12-17
Status:  partial (left: the real-world corpus gate CPP-23: `scripts/corpus.py` is not written and
         `JT_real_world_corpus` is skipped)
Version: jccs-cpp 1.2.0 (M1 to M6 in 1.0.0 after JCCS 3.0.0; M7, the `NOLINT` forms, in 1.2.0 with JCCS 3.5.0)
Prefix:  CPP-

How the official addon `jccs-cpp` checks C++ sources: a hand-written error-tolerant frontend behind the frontend
interface of plan 20, shared parameterised primitives, and two rulesets in its first version, `core` (the checkable
part of the C++ Core Guidelines, default) and `google` (the Google C++ Style Guide).

## 1. Purpose and scope

Plan 18 (§1, ADD-14) leaves `jccs-cpp` to its own plan and asks which part of the C++ Core Guidelines a style
checker can decide (§17). This plan answers that question for the Core Guidelines and for the Google C++ Style
Guide, rule by rule (sections 9 and 10), and decides the addon that enforces the answer.

In scope:

| Topic         | Content                                                                                                                |
|---------------|------------------------------------------------------------------------------------------------------------------------|
| Distribution  | `addons/jccs-cpp/`, package `jccs_cpp`, entry point `cpp`, its own version and CHANGELOG (ADD-20)                      |
| Language      | `cpp` with the kinds `cpp:source` and `cpp:header`; `*.h` handling                                                     |
| Frontend      | Lossless lexer, error-tolerant parser, vocabulary, facts, cross-file index, verifier                                   |
| Primitives    | Vanilla TEXT and REPOSITORY primitives reused; `cpp:` primitives with parameters shared by both sets                   |
| Fixers        | Safe layout fixers proven by the verifier; token-changing fixers as `unsafe`                                           |
| Rulesets      | `cpp:core` (prefix `CPPCORE-`, default) and `cpp:google` (prefix `CPPGOOGLE-`), each holding only rules stated by its own guide |
| Presets       | `cpp:core`, `cpp:google`                                                                                               |
| Configuration | `[addon:cpp]` keys                                                                                                     |
| Quality       | Errors, self-test cases, JarTest suites, robustness corpus, performance targets, documentation                         |
| Suppression   | Native `NOLINT` forms for the inline suppression of plan 25 (JCCS 3.5.0), in `jccs-cpp` 1.2.0 (section 11.3)           |

A ruleset never mixes conventions (CPP-10): `core` holds only rules the C++ Core Guidelines state, `google` only
rules the Google C++ Style Guide states, and a future Epitech set would be a third, separate ruleset. A rule exists in
a set only when that set's guide states it, even when another guide covers the topic, and its `[standard] ref` cites
the exact section of that guide. Users combine conventions themselves by adding single rules of another set with
`[rules] enable` (SET-09). Only primitives are shared across sets, through their parameters (CPP-11).

Out of scope:

| Topic                                                | Reason                                                                   |
|------------------------------------------------------|--------------------------------------------------------------------------|
| Type checking, overload resolution, name lookup      | Needs a compiler frontend; JCCS is a style checker (plan 04 §1)          |
| Template instantiation, constant evaluation          | Same                                                                     |
| Macro expansion, reading headers outside the project | No include paths or compilation database (plan 04, R3)                   |
| Data-flow and lifetime analysis (clang-tidy level)   | Guideline profiles `Lifetime`, most of `Con`, `R` ownership: section 9.4 |
| C++20 modules analysis                               | Parsed as opaque nodes only (CPP-16)                                     |
| Languages other than C++ (CUDA, Objective-C++)       | An addon MAY provide several languages (plan 18 §2); not this version    |
| An Epitech C++ ruleset                               | No official source found (section 10.5, CPP-15)                          |
| LLVM Coding Standards ruleset                        | Not requested for 1.0.0; the shared primitives make it a later ruleset   |

## 2. Sources and classification

### 2.1 Sources

| Source                   | Location                                                                                                                     | Version used                                                                |
|--------------------------|------------------------------------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------|
| C++ Core Guidelines      | `https://isocpp.github.io/CppCoreGuidelines/CppCoreGuidelines` (source `CppCoreGuidelines.md` of `isocpp/CppCoreGuidelines`) | Text of the `master` branch read on 2026-12-11                              |
| Google C++ Style Guide   | `https://google.github.io/styleguide/cppguide.html`                                                                          | Page read on 2026-12-11 (the guide has no version number; it targets C++20) |
| Epitech C++ coding style | Searched: no official public document found                                                                                  | -                                                                           |

Every rule file cites its source in `[standard]` (plan 21 §5.2): `name`, `ref` (the guideline ID such as `ES.47`, or
the anchor of the Google section such as `the-define-guard`), `version` (the date above), `url`.

### 2.2 Detection classes

| Class        | Meaning in this plan                                                                                 | `detection` |
|--------------|------------------------------------------------------------------------------------------------------|-------------|
| automatic    | Decided from tokens and the syntax tree of the project files, with no false positive on valid code   | `automatic` |
| heuristic    | Decided with a stated approximation (unknown types, macros, names outside the project); MAY be wrong | `heuristic` |
| manual       | Needs human judgement; reported as a review item by the vanilla `manual_review` primitive            | `manual`    |
| out of scope | Needs semantic analysis (types, lookup, data flow); not a rule of this addon                         | -           |

Classification rules:

- A guideline whose own Enforcement section says "Impossible" or "use a tool" is still automatic when its example is
  decidable from tokens (NL.10 naming, NL.17 layout, NL.18 declarators): the guideline means that legacy code makes
  it impractical to enforce in general, not that the pattern cannot be recognised.
- A rule that needs the type of an expression (narrowing, `0` used as a pointer, trivially destructible types) is
  heuristic when a syntactic subset is decidable, and out of scope otherwise.
- A heuristic rule gives review items, not findings: they fail a run only with `--strict` or `strict_heuristics`
  (`docs/concepts/findings-and-review-items.md`). Version 1.0.0 ships every automatic, heuristic and manual rule of
  both rulesets (CPP-24).
- A rule that names "your project" (namespace prefix, guard prefix) reads `[addon:cpp] project_name` (section 11.2).

### 2.3 Guideline profiles

The Core Guidelines define three enforcement profiles (section `Pro`): `type` (Type.1 to Type.8: casts,
`static_cast` downcasts, `const_cast`, C-style casts, use before initialisation, uninitialised members, naked unions,
varargs), `bounds` (Bounds.1 to Bounds.4: pointer arithmetic, non-constant indexing, array-to-pointer decay,
unchecked library functions) and `lifetime` (Lifetime.1: dereference of an invalid pointer).

| Profile check                            | Class        | Rule                                                     |
|------------------------------------------|--------------|----------------------------------------------------------|
| Type.1 (`reinterpret_cast` part)         | automatic    | `CPPCORE-TYPE1`                                              |
| Type.2 (`static_cast` downcast)          | out of scope | needs class hierarchy types of expressions               |
| Type.3 (`const_cast`)                    | automatic    | `CPPCORE-ES50` (alias `Type.3`)                              |
| Type.4 (C-style and functional casts)    | automatic    | `CPPCORE-ES49` (C-style casts and built-in functional casts) |
| Type.5 (use before initialisation)       | heuristic    | `CPPCORE-ES20` (uninitialised locals)                        |
| Type.6 (always initialise a data member) | heuristic    | `CPPCORE-C48`                                                |
| Type.7 (naked union)                     | heuristic    | `CPPCORE-C181` (alias `Type.7`)                              |
| Type.8 (varargs)                         | automatic    | `CPPCORE-ES34` and `CPPCORE-F55`                                 |
| Bounds.1 to Bounds.3                     | out of scope | need expression types                                    |
| Bounds.4 (unchecked library functions)   | heuristic    | `CPPCORE-BOUNDS4`                                            |
| Lifetime.1                               | out of scope | needs data flow                                          |

A profile check is an alias of a rule only when the rule checks exactly what the profile check says (CPP-09).

## 3. Distribution and layout

### 3.1 Tree

```text
addons/jccs-cpp/
  pyproject.toml               distribution jccs-cpp, entry point cpp, dependency jarbin-c-coding-style>=3.0,<4
  CHANGELOG.md                 Keep a Changelog
  README.md                    install, enable, rulesets, presets, settings
  jccs_cpp/
    __init__.py
    addon.py                   manifest (ADDON); imports only jccs_api (ADD-07: cheap)
    constants.py               shared constants: standards, kinds, contexts, standard library type and template names
    frontend.py                CppFrontend: hooks of plan 20 §4.1
    lexer.py                   lossless tokenizer, token kinds, keyword tables
    parser.py                  error-tolerant recursive-descent parser
    nodes.py                   node kinds, fields, vocabulary, common aliases
    hints.py                   lexical pre-pass: type and template names of the project
    facts.py                   per-file facts (JSON) and CppIndex (link)
    verifier.py                CppVerifier
    primitives/                one module per family (naming, layout, classes, includes, ...); PRIMITIVES
    fixers/                    safe and unsafe fixers; FIXERS
    errors.py                  addon errors (section 12.1)
    selftest.py                self-test cases (section 12.2)
    rulesets/
      core/ruleset.ini         [ruleset] name = core, code_prefix = CPPCORE-, default = true; [standard]
      core/<category>/<name>.ini
      google/ruleset.ini       [ruleset] name = google, code_prefix = CPPGOOGLE-, default = false; [standard]
      google/<category>/<name>.ini
    presets/
      core.ini
      google.ini
  tests/                       JarTest suite (section 13)
  scripts/corpus.py            downloads the pinned real-world corpus (never committed)
```

### 3.2 Packaging

| Item           | Value                                                                                     |
|----------------|-------------------------------------------------------------------------------------------|
| Distribution   | `jccs-cpp` (ADD-02)                                                                       |
| Entry point    | `[project.entry-points."jccs.addons"] cpp = "jccs_cpp.addon:ADDON"`                       |
| Import package | `jccs_cpp`                                                                                |
| Dependencies   | `jarbin-c-coding-style>=3.0,<4` only; no native dependency (CPP-02)                       |
| Python         | `>=3.12`, like JCCS                                                                       |
| API            | `api=1`; `jccs_api.require(...)` with the revision of JCCS 3.0.0 that section 6 relies on |
| Build backend  | hatchling, like `addons/jccs-sample/`                                                     |
| Imports        | `jccs_api` only; `check_manifest` refuses any `sources` import (plan 19)                  |

### 3.3 Manifest

```python
from jccs_api import Addon, ConfigKey, Language, ref

ADDON = Addon(
    name="cpp",
    api=1,
    title="C++",
    summary="C++ Core Guidelines and Google C++ Style Guide checks for C++ sources.",
    issues="https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/issues",
    languages=(
        Language(
            name="cpp",
            kinds={
                "source": ("*.cpp", "*.cc", "*.cxx", "*.c++"),
                "header": ("*.hpp", "*.hh", "*.hxx", "*.h++", "*.ipp", "*.tpp", "*.h"),
            },
            frontend=ref("jccs_cpp.frontend:CppFrontend"),
            comment_syntax=("//",),
        ),
    ),
    primitives=ref("jccs_cpp.primitives:PRIMITIVES"),
    fixers=ref("jccs_cpp.fixers:FIXERS"),
    rulesets="rulesets",
    presets="presets",
    config=(
        ConfigKey("standard", "enum", default="20", choices=("11", "14", "17", "20", "23"),
                  description="C++ standard the project targets."),
        ConfigKey("project_name", "str", default="", description="Project name for guard and macro prefixes."),
    ),
    errors=ref("jccs_cpp.errors"),
    selftest=ref("jccs_cpp.selftest:cases"),
)
```

The exact `ConfigKey` arguments follow `jccs_api/addon.py:ConfigKey`; the values are the ones of section 11.2.

## 4. Language and file kinds

| Kind         | Globs (claim strength 2)                                   | Notes                                       |
|--------------|------------------------------------------------------------|---------------------------------------------|
| `cpp:source` | `*.cpp`, `*.cc`, `*.cxx`, `*.c++`                          | First kind: `[files] <glob> = cpp` gives it |
| `cpp:header` | `*.hpp`, `*.hh`, `*.hxx`, `*.h++`, `*.ipp`, `*.tpp`, `*.h` | `*.h` also claimed by vanilla C             |

- `*.h`: vanilla C wins the equal claim (plan 20 §3.3, LANG-05). A C++ project writes `[files] *.h = cpp:header`
  (`[files] *.h = cpp` would give `cpp:source`, the first kind), or sets `[jccs] languages = cpp`, which drops C and
  leaves `cpp` as the only claimant. Both presets do the second and the first (section 11.1) (CPP-04).
- No content sniffing of `*.h` files: assignment stays deterministic and per pattern (plan 20 §3.3).
- Not claimed: `*.inl` (C and C++ projects both use it; `[files] *.inl = cpp:header`), `*.C` and `*.H` (case-sensitive
  globs on Linux; `[files]` covers them), `*.cppm`, `*.ixx`, `*.mpp` (module interface units, CPP-16).
- No shebang: C++ files are never scripts.
- Rules use `applies_to = cpp` (both kinds), `cpp:header` or `cpp:source`.

## 5. Frontend

### 5.1 Requirements

The requirements of plan 04 §2 (R1 to R8) apply unchanged to C++: lossless tokens, error tolerance, no headers or
flags, exact positions, determinism, no native dependency, Python speed, structural facts. Added for C++:

| ID    | Requirement                                                                                           |
|-------|-------------------------------------------------------------------------------------------------------|
| `CR1` | Lex every construct of C++11 to C++23 listed in section 5.3 without error tokens on valid code        |
| `CR2` | Parse declarations, classes, functions, namespaces, templates and statements; anything else is opaque |
| `CR3` | One unparseable declaration never hides the next one: recovery at `;` and balanced `{}`               |
| `CR4` | Same output for the same files and the same `standard` setting (CPP-05)                               |
| `CR5` | Facts JSON-serialisable, without positions (plan 04 §10), so the cache stores them                    |

### 5.2 Reuse of the C frontend

The addon MUST NOT import `sources` (ADD-06). It reuses the design of the C frontend, not its code:

| C frontend element (`sources/analysis/`)            | C++ frontend                                                                   |
|-----------------------------------------------------|--------------------------------------------------------------------------------|
| `lexer.py:TOKEN_PATTERN` master regex               | Same technique; raw strings need a scanner step after the regex match          |
| Directive state machine (`directives.py`)           | Same states (directive line, macro body, line splice); `#include` header names |
| `parser.py:Parser` recursive descent, `ERROR` nodes | Same recovery policy; larger grammar (section 5.4)                             |
| Typedef pre-pass (`collect_typedef_names`)          | `hints.py`: type names and template names of every C++ file (section 5.6)      |
| `unit.py:build_unit` contexts and facts             | Same single walk; C++ contexts (section 5.5)                                   |
| `fixers/verify.py:whitespace_only`                  | `verifier.py:CppVerifier` (section 5.8)                                        |

### 5.3 Lexer

Token kinds (common kinds of plan 20 §5.3 where they apply): `identifier`, `keyword`, `number`, `string`, `char`,
`punctuator`, `comment`, `whitespace`, `newline`, `directive`, `header_name`, `line_splice`, `unknown`.
Trivia kinds: `whitespace`, `newline`, `comment`. The lexer reads `[addon:cpp] standard` (column From: the
construct is lexed as such from that standard on, and as in the previous standards below it). The lexer never
raises; unterminated strings, raw strings, chars and comments are tokens with `terminated` false.

| Construct                     | Example                                                                | Handling                                                                                                            | From  |
|-------------------------------|------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------|-------|
| Raw string                    | `R"sql(SELECT ")";)sql"`, `u8R"(x)"`                                   | One `string` token up to `)` + delimiter + `"`; no splice or escape processing inside; unterminated: to end of file | C++11 |
| Encoding prefixes             | `u8"a"`, `u'a'`, `U"a"`, `L"a"`                                        | Part of the string or char token                                                                                    | C++11 |
| Digit separators              | `1'000'000`, `0b1010'0101`                                             | Part of the pp-number (`'` followed by a digit or a letter inside a number), never a char literal                   | C++14 |
| User-defined literals         | `12_km`, `"abc"s`, `1.5_f`, `'x'_c`                                    | Suffix part of the number, string or char token                                                                     | C++11 |
| Literal operator              | `operator""_km`, `operator"" _km`                                      | `operator` keyword, string token, identifier                                                                        | C++11 |
| Binary and hex-float literals | `0b101`, `0x1.8p3`                                                     | pp-number grammar                                                                                                   | 14/17 |
| `>>` closing templates        | `vector<vector<int>>`                                                  | Lexed `>>`; the parser splits it when it closes two template argument lists ([temp.names])                          | C++11 |
| `<::`                         | `vector<::std::string>`                                                | `<` then `::` unless followed by `:` or `>` (digraph rule)                                                          | C++11 |
| Digraphs                      | `<%`, `%>`, `<:`, `:>`, `%:`                                           | Punctuators, as in C                                                                                                | C++98 |
| Alternative tokens            | `and`, `or`, `not`, `bitand`, `compl`                                  | `keyword` tokens with field `operator` (CPPGOOGLE-L8 reads them)                                                         | C++98 |
| Attributes                    | `[[nodiscard]]`, `[[using gnu: hot]]`                                  | `[` `[` tokens; `[[` always starts an attribute ([dcl.attr.grammar]); parser builds `attribute`                     | C++11 |
| Vendor attributes             | `__attribute__((x))`, `__declspec(x)`                                  | Identifiers; parser builds an opaque `attribute` node                                                               | -     |
| Three-way comparison          | `a <=> b`                                                              | One punctuator from `standard = 20`; `<=` then `>` below                                                            | C++20 |
| Longest-match punctuators     | `::`, `->*`, `.*`, `...`, `<<=`                                        | Longest match, as in C                                                                                              | -     |
| Contextual keywords           | `override`, `final`, `import`, `module`                                | `identifier` tokens; the parser gives the role                                                                      | 11/20 |
| C++20 keywords                | `concept`, `requires`, `co_await`, `char8_t`, `consteval`, `constinit` | `keyword` from `standard = 20`; `identifier` below                                                                  | C++20 |
| Unicode identifiers           | `größe`, `ét`                                                          | Identifier characters per Python `str.isidentifier`, plus universal character names                                 | C++23 |
| Preprocessor                  | `#include <map>`, `__has_include(<x>)`                                 | Directive state machine of the C lexer; header names after `#include` and inside `__has_include`                    | 11/17 |

### 5.4 Parser

A hand-written recursive-descent parser over the significant tokens outside directive lines, like the C parser
(plan 04 §5, SRC-01).

| Area         | Parsed                                                                                                                                                                                                                                                         |
|--------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Top level    | Namespaces (named, nested `a::b`, `inline`, unnamed), `extern "C"` blocks, using-directives, using-declarations, alias declarations, typedefs, `static_assert`, module declarations (opaque)                                                                   |
| Templates    | `template<...>` with type, non-type, template-template and constrained parameters, default arguments, packs, `requires` clauses, explicit specialisations and instantiations, concepts, deduction guides                                                       |
| Classes      | `class`, `struct`, `union`; bases with access and `virtual`; access specifiers; data members with in-class initialisers and bit-fields; member functions; nested types; friends; `final`                                                                       |
| Enumerations | Scoped and unscoped, underlying type, opaque declarations, enumerators with values                                                                                                                                                                             |
| Functions    | Declarators with cv and ref qualifiers, `noexcept`, trailing return types, `= default`, `= delete`, `= 0`, `override`, `final`, constructor initialiser lists, function-try-blocks, qualified out-of-class names, operators, conversion functions, destructors |
| Variables    | Several declarators, initialisers `=`, `()`, `{}`, structured bindings, `constexpr`, `constinit`, `thread_local`, `inline`, `static`                                                                                                                           |
| Statements   | Every statement, including range-for, `if constexpr`, `if consteval`, init-statements, `switch`, labels, `goto`, `try`/`catch`, `co_return`, `co_yield`                                                                                                        |
| Expressions  | Precedence climbing; lambdas (captures, template parameters, specifiers); `new`/`delete`; named, C-style and functional casts; fold expressions; `requires` expressions; braced and designated initialisers                                                    |

Ambiguities and how they are decided:

| Ambiguity                                       | Decision                                                                                                                                                                                                                          |
|-------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Declaration or expression statement             | [stmt.ambig]: a statement that can be a declaration is one when its first name is a known type (hints, `std_names`, keyword); two adjacent identifiers start a declaration; otherwise an expression                               |
| `<` as template argument list or less-than      | Template list after a known template name, after `template`, `.template`, `::template`; otherwise a list when a balanced `<...>` without `;`, `{`, `}` is followed by `(`, `::`, `{`, an identifier or `>`; else less-than        |
| `T x();`                                        | A function declaration, as the standard says; `CPPCORE-ES23` reports it                                                                                                                                                               |
| `(T)x` C-style cast or parenthesised expression | A cast when `T` is a type keyword or a known type and the next token starts an operand                                                                                                                                            |
| `T(x)` functional cast or call                  | A functional cast when `T` is a type keyword or a known type                                                                                                                                                                      |
| Unknown macro invocations                       | An all-caps identifier with optional `(...)` at namespace or class scope without a following `;` is an opaque `macro_invocation`; an all-caps identifier before `class`, a type or a function name is an opaque `macro_specifier` |
| Conditional compilation                         | Every branch analysed as written, as in C (plan 04 §9); branches that break brace balance produce `error` nodes                                                                                                                   |

Error recovery: a region the grammar cannot parse becomes an `error` node that ends at the next `;` of its level, at
a balanced `{...}` block, or before the `}` that closes the enclosing scope; parsing resumes after it. Nesting deeper
than a fixed limit (generated code) becomes one `error` node instead of a recursion error. A unit records its error
regions and its confidence (`full` or `partial`), and `jccs/syntax-error` is emitted by the engine (plan 20 §6.3).

### 5.5 Vocabulary

| Group             | Node kinds                                                                                                                                                                                                                                            |
|-------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Files and scopes  | `file`, `namespace_definition`, `linkage_specification`, `using_directive`, `using_declaration`, `alias_declaration`, `typedef`, `static_assert`, `module_declaration`, `import_declaration`                                                          |
| Templates         | `template_declaration`, `template_parameter`, `requires_clause`, `concept_definition`, `explicit_instantiation`                                                                                                                                       |
| Classes and enums | `class_definition` (field `key`: `class`, `struct`, `union`), `class_declaration`, `base_specifier`, `access_specifier`, `field_declaration`, `friend_declaration`, `enum_definition` (field `scoped`), `enumerator`                                  |
| Functions         | `function_definition`, `function_declaration` (field `role`: `free`, `method`, `constructor`, `destructor`, `conversion`, `operator`, `literal_operator`), `parameter`, `member_initializer`, `lambda`                                                |
| Declarations      | `variable_declaration`, `declarator`, `initializer`, `attribute`, `macro_invocation`, `macro_specifier`                                                                                                                                               |
| Statements        | `block`, `if`, `else`, `for_statement`, `range_for_statement`, `while_statement`, `do_statement`, `switch`, `case`, `default`, `break`, `continue`, `return`, `goto`, `label`, `try`, `catch`, `throw`, `co_return`, `expression_statement`           |
| Expressions       | `call`, `new_expression`, `delete_expression`, `cast` (field `style`: `c_style`, `functional`, `named`; field `operator`), `identifier`, `qualified_name`, `template_id`, `number`, `string`, `char`, `binary`, `unary`, `conditional`, `braced_init` |
| Other             | `comment`, `directive`, `include`, `macro_definition`, `error`                                                                                                                                                                                        |

Common aliases (plan 20 §5.3): `loop` = `for_statement`, `range_for_statement`, `while_statement`, `do_statement`;
`import` = `include`, `import_declaration`; `class_definition` keeps its common name; `function_definition`,
`function_declaration`, `parameter`, `block`, `if`, `else`, `switch`, `case`, `return`, `call`, `identifier`,
`comment`, `string`, `number`, `error` are used as they are.

Contexts: `file_scope`, `namespace_scope`, `class_body`, `template_header`, `function_header`, `function_body`,
`lambda_body`, `control_header`, `for_header`, `condition`, `initializer`, `attribute`, `preprocessor`,
`macro_body`, `comment`, `string`.

### 5.6 Hooks

| Hook                | Implementation                                                                                                                                                                                                 |
|---------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `hints`             | Lexical pre-pass over every C++ file: names after `class`, `struct`, `union`, `enum`, `using X =`, `typedef`, `concept`, template parameter names; template names (class, function, variable, alias templates) |
| `analyse`           | Lex and parse with the hints, `std_names` and `standard`; one walk for contexts and per-node fields; never raises                                                                                              |
| `facts`             | Section 5.7                                                                                                                                                                                                    |
| `link`              | `CppIndex`: classes by qualified and simple name, member functions defined out of class linked to their class, include graph, files by stem                                                                    |
| `dependency_digest` | Hash of the facts of the transitively included project headers and of the classes the file derives from or defines members of                                                                                  |
| `verifier`          | `CppVerifier` (section 5.8)                                                                                                                                                                                    |

### 5.7 Facts and index

Per file, JSON without positions:

| Fact         | Content                                                                                                                                                                                                                                                                            |
|--------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `classes`    | Qualified name, key, template flag, bases (name, access, virtual), methods (name, parameter count, virtual, override, final, pure, static, const, role, `= default`/`= delete`), data members (name, static, const, reference, in-class initialiser, access), in declaration order |
| `functions`  | Qualified name, defined or declared, member of, role, inline, static, template                                                                                                                                                                                                     |
| `namespaces` | Names opened, unnamed, inline                                                                                                                                                                                                                                                      |
| `includes`   | Target text, angled or quoted, order                                                                                                                                                                                                                                               |
| `macros`     | Name, object-like or function-like, `#undef` seen                                                                                                                                                                                                                                  |
| `guard`      | `pragma_once`, `guard` with its macro name, or none                                                                                                                                                                                                                                |
| `names`      | Type and template names (the hints of the file)                                                                                                                                                                                                                                    |

Include resolution in `link`: relative to the including file, then the
unique project file whose path ends with the include text; several candidates or none: unresolved (external).

### 5.8 Verifier

`CppVerifier.same_program(before, after)` returns None when:

1. the sequence of non-whitespace tokens (every kind except `whitespace` and `newline`, so comments, line splices and
   directives included) has the same kinds and texts before and after (the vanilla invariant of plan 07);
2. every `//` comment and every directive still ends at a newline before the next token;
3. `health(after)` has no more error nodes than `health(before)`.

Text inside raw strings is part of one token: an edit inside a raw string changes its text and is refused (CPP-07).

## 6. Requirements on JCCS

The addon relies on these JCCS 3.0.0 features, which JCCS ships before any language addon (CPP-18):

| Feature                                                                                                                                                                                                             | Use in the addon                                            |
|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------------------------------------------------------|
| `manual_review` accepts every language (target `file`, and the common node kinds the frontend provides)                                                                                                             | Every `detection = manual` rule (section 7.1)               |
| Generic primitives (`token_forbid`, `node_forbid`, `node_metric`, `naming`, `blank_lines`, ...) accept every language that provides the layer they need, with kinds validated against its vocabulary (plan 21 §4.2) | Reused wherever they fit (section 7.1); no `cpp:` duplicate |
| A frontend receives the `[addon:<name>]` settings of its addon; they are part of its analysis cache keys                                                                                                            | The lexer reads `standard` (section 5.3)                    |
| Inline suppression for every language (plan 25, JCCS 3.5.0; not needed by 1.0.0)                                                                                                                                    | Native forms declared in 1.2.0 (section 11.3)               |
| `--unsafe-fixes` stays proposed (FIX-08)                                                                                                                                                                            | Unsafe fixes of section 8 are listed, never applied         |

## 7. Primitives

### 7.1 Vanilla primitives reused

| Primitive       | Layer      | Used by                                                                                                                                                                                                                            |
|-----------------|------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `text_regex`    | TEXT       | `CPPGOOGLE-L3` (tabs), `CPPGOOGLE-L13` (trailing whitespace), `CPPGOOGLE-D3` (licence comment at file start)                                                                                                                                      |
| `path_pattern`  | REPOSITORY | `CPPGOOGLE-N1` (file names), `CPPGOOGLE-H2` (header suffix)                                                                                                                                                                                  |
| `token_forbid`  | TOKENS     | `CPPCORE-F55`, `CPPGOOGLE-L2`, `CPPGOOGLE-L8`, `CPPGOOGLE-X5`, `CPPGOOGLE-X11`, `CPPGOOGLE-X13`, `CPPGOOGLE-D7`                                                                                                                                                      |
| `node_forbid`   | PROJECT    | `CPPCORE-SF21`, `CPPCORE-SF22`, `CPPCORE-ES34`, `CPPCORE-ES75`, `CPPCORE-ES76`, `CPPCORE-C181`, `CPPCORE-ENUM3`, `CPPCORE-ENUM6`, `CPPCORE-T144`, `CPPCORE-BOUNDS4`, `CPPGOOGLE-H3`, `CPPGOOGLE-S2` to `CPPGOOGLE-S5`, `CPPGOOGLE-C7`, `CPPGOOGLE-X1`, `CPPGOOGLE-X2`, `CPPGOOGLE-X10`, `CPPGOOGLE-X16`, `CPPGOOGLE-L9` |
| `node_metric`   | SYNTAX     | `CPPGOOGLE-H7`, `CPPGOOGLE-F1`                                                                                                                                                                                                               |
| `manual_review` | SYNTAX     | Every `detection = manual` rule                                                                                                                                                                                                    |

Vanilla primitives that do not fit, and the `cpp:` primitive used instead:

| Vanilla                                                                                   | Why it does not fit                                                                                                                                                         | Instead                  |
|-------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------|--------------------------|
| `naming`                                                                                  | Its entity classes are C classes (`tag`, `typedef`, `field`); C++ needs namespaces, concepts, template parameters, class versus struct members, static constants, accessors | `cpp:naming`             |
| `blank_lines`                                                                             | Its regions are file edges, functions and declarations; C++ needs block edges and access specifiers                                                                         | `cpp:blank_lines`        |
| `line_metric`                                                                             | No exemptions; the Google guide exempts includes, guards, URLs and long string literals                                                                                     | `cpp:line_length`        |
| C-specific primitives (`spacing`, `brace_placement`, `indentation`, `include_guard`, ...) | Read C node kinds and C fields (plan 21 §4.2, third tier)                                                                                                                   | `cpp:` layout primitives |

### 7.2 Layout and lexical primitives

Every primitive declares `languages = ("cpp",)`. Parameters are what makes one primitive serve both rulesets
(CPP-11).

| Primitive                 | Layer  | Parameters (default first)                                                                                                                                                                                                 | Used by                         |
|---------------------------|--------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|---------------------------------|
| `cpp:indentation`         | SYNTAX | `width` (`auto`, int), `use_tabs` (false), `namespace_indent` (1, 0), `access_specifier_offset` (0, 1), `case_indent` (0, 1), `continuation` (4)                                                                           | `CPPCORE-NL4`, `CPPGOOGLE-L4`            |
| `cpp:brace_placement`     | SYNTAX | `function` (`next_line`, `same_line`), `class` (`same_line`, `next_line`), `namespace`, `control`, `lambda`, `allow_single_line` (true)                                                                                    | `CPPCORE-NL17`, `CPPGOOGLE-L5`           |
| `cpp:brace_usage`         | SYNTAX | `require_braces` (true), `allow_single_line_body` (true), `allow_two_line_body` (true)                                                                                                                                     | `CPPGOOGLE-L6`                       |
| `cpp:spacing`             | SYNTAX | `keyword_paren` (`space`), `call_paren` (`none`), `inside_parens` (`none`), `binary_operators` (`space`), `template_brackets` (`none`), `comma` (`after`), `semicolon_in_for` (`after`), `lambda_capture_ref` (`attached`) | `CPPCORE-NL17`, `CPPGOOGLE-L12`          |
| `cpp:declarator_layout`   | SYNTAX | `pointer_attach` (`type`, `name`, `any`)                                                                                                                                                                                   | `CPPCORE-NL18`, `CPPGOOGLE-L7`           |
| `cpp:statements_per_line` | SYNTAX | `max` (1)                                                                                                                                                                                                                  | `CPPCORE-NL20`                      |
| `cpp:blank_lines`         | SYNTAX | `at_block_start` (`forbid`), `at_block_end` (`forbid`), `before_access_specifier` (`ignore`, `require`), `after_access_specifier` (`ignore`, `forbid`)                                                                     | `CPPGOOGLE-L11`, `CPPGOOGLE-L14`          |
| `cpp:line_length`         | TOKENS | `max` (80), `measure` (`characters`, `visual_columns`), `exempt` (`include`, `guard`, `url_comment`, `string`)                                                                                                             | `CPPGOOGLE-L1`                       |
| `cpp:directive_layout`    | TOKENS | `hash_column` (1)                                                                                                                                                                                                          | `CPPGOOGLE-L10`                      |
| `cpp:literal_form`        | TOKENS | `max_digits_without_separator` (7, from C++14), `float_radix_point` (`ignore`, `require`)                                                                                                                                  | `CPPCORE-NL11`, `CPPGOOGLE-L15`          |
| `cpp:comment_style`       | TOKENS | `style` (`consistent`, `line`, `block`)                                                                                                                                                                                    | `CPPGOOGLE-D1`                       |
| `cpp:comment_regex`       | TOKENS | `pattern`, `mode` (`forbid`, `require`), `anchor` (`any`, `file_start`)                                                                                                                                                    | `CPPGOOGLE-D2`, `CPPGOOGLE-D3`            |
| `cpp:preceding_comment`   | SYNTAX | `target` (node kinds), `where.kind`, `skip_overrides` (true), `skip_accessors` (true)                                                                                                                                      | `CPPGOOGLE-D4`, `CPPGOOGLE-D5`, `CPPGOOGLE-D6` |
| `cpp:namespace_comment`   | SYNTAX | `min_lines` (2), `format` (`// namespace {name}`)                                                                                                                                                                          | `CPPGOOGLE-S6`                       |

### 7.3 Declaration and naming primitives

| Primitive                  | Layer  | Parameters (default first)                                                                                                                                                                                                                                                                                                                                                                               | Used by                                                                                        |
|----------------------------|--------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------|
| `cpp:naming`               | SYNTAX | `target` (`type`, `concept`, `function`, `method`, `variable`, `parameter`, `data_member`, `constant`, `enumerator`, `namespace`, `template_parameter`, `macro`), `style` (`snake_case`, `upper_camel`, `lower_camel`, `capitalized`, `upper_snake`, `k_camel`, `any`), `forbid_style`, `prefix`, `suffix`, `where.*` (storage, key, access, constness), `forbid_names`, `forbid_pattern`, `allow_names` | `CPPCORE-NL5`, `CPPCORE-NL9`, `CPPCORE-NL10`, `CPPCORE-NL17B`, `CPPCORE-NL19`, `CPPCORE-ENUM5`, `CPPGOOGLE-N2` to `CPPGOOGLE-N7` |
| `cpp:declarators`          | SYNTAX | `max_names` (1), `forbid_pointer_in_multi` (false), `void_parameter` (`forbid`), `const_position` (`any`, `west`), `empty_parens_declaration` (`ignore`, `forbid`), `trailing_return` (`any`, `only_when_needed`), `thread_local_constinit` (`ignore`, `require`)                                                                                                                                        | `CPPCORE-NL21`, `CPPCORE-NL25`, `CPPCORE-NL26`, `CPPCORE-ES23`, `CPPGOOGLE-F3`, `CPPGOOGLE-L7`, `CPPGOOGLE-S8`                |
| `cpp:initialization`       | SYNTAX | `scope` (`local`), `builtin_only` (true)                                                                                                                                                                                                                                                                                                                                                                 | `CPPCORE-ES20`, `CPPGOOGLE-S9`                                                                          |
| `cpp:shadowing`            | SYNTAX | `scopes` (`function`)                                                                                                                                                                                                                                                                                                                                                                                    | `CPPCORE-ES12`                                                                                     |
| `cpp:global_variables`     | SYNTAX | `allow` (`const`, `constexpr`), `non_trivial_types` (word set of standard types with destructors)                                                                                                                                                                                                                                                                                                        | `CPPCORE-I2`, `CPPGOOGLE-S7`                                                                            |
| `cpp:using_directive`      | SYNTAX | `where.kind`, `where.scope` (`global`, `namespace`, `any`), `allow_namespaces` (empty)                                                                                                                                                                                                                                                                                                                   | `CPPCORE-SF6`, `CPPCORE-SF7`, `CPPGOOGLE-S1`                                                                |
| `cpp:header_content`       | SYNTAX | `allow_inline` (true), `allow_templates` (true), `allow_constexpr` (true)                                                                                                                                                                                                                                                                                                                                | `CPPCORE-SF2`                                                                                      |
| `cpp:parameter_passing`    | SYNTAX | `expensive_types` (`std::string`, `std::vector`, `std::map`, ...)                                                                                                                                                                                                                                                                                                                                        | `CPPCORE-F16`                                                                                      |
| `cpp:template_constraints` | SYNTAX | `min_standard` (20)                                                                                                                                                                                                                                                                                                                                                                                      | `CPPCORE-T10`                                                                                      |

### 7.4 Class primitives

| Primitive                  | Layer   | Parameters (default first)                                                                                                                                                                              | Used by                                                          |
|----------------------------|---------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|------------------------------------------------------------------|
| `cpp:class_layout`         | SYNTAX  | `struct_all_public` (false), `access_order` (`public, protected, private`), `kind_order` (`core`, `google`, `none`), `base_access` (`any`, `public`), `data_private` (false), `allow_const_data` (true) | `CPPCORE-C8`, `CPPCORE-NL16`, `CPPGOOGLE-C2`, `CPPGOOGLE-C3`, `CPPGOOGLE-C5`, `CPPGOOGLE-C6` |
| `cpp:class_members`        | SYNTAX  | `const_or_reference_data` (`ignore`, `forbid`), `trivial_accessors` (`ignore`, `forbid`)                                                                                                                | `CPPCORE-C12`, `CPPCORE-C131`                                            |
| `cpp:special_members`      | SYNTAX  | `mode` (`all_or_none`), `members` (copy constructor, copy assignment, move constructor, move assignment, destructor)                                                                                    | `CPPCORE-C21`, `CPPGOOGLE-C8`                                             |
| `cpp:base_destructor`      | PROJECT | -                                                                                                                                                                                                       | `CPPCORE-C35`                                                        |
| `cpp:explicit_constructor` | SYNTAX  | `conversion_operators` (false), `skip` (copy, move, `std::initializer_list`)                                                                                                                            | `CPPCORE-C46`, `CPPGOOGLE-C1`                                             |
| `cpp:member_init`          | PROJECT | `check` (`order`, `constant_in_default_constructor`, `all_members_initialized`, `assignment_in_body`)                                                                                                   | `CPPCORE-C45`, `CPPCORE-C47`, `CPPCORE-C48`, `CPPCORE-C49`                       |
| `cpp:virtual_specifiers`   | SYNTAX  | `exactly_one` (true), `forbid_virtual_with_override` (true), `forbid_default_arguments` (false)                                                                                                         | `CPPCORE-C128`, `CPPGOOGLE-C4`, `CPPGOOGLE-F2`                                 |
| `cpp:missing_override`     | PROJECT | -                                                                                                                                                                                                       | `CPPCORE-C128`, `CPPGOOGLE-C4`                                            |
| `cpp:virtual_call`         | SYNTAX  | `in` (`constructor`, `destructor`)                                                                                                                                                                      | `CPPGOOGLE-C9`                                                        |
| `cpp:enum_values`          | SYNTAX  | `forbid_duplicates` (true), `forbid_all_consecutive` (true)                                                                                                                                             | `CPPCORE-ENUM8`                                                      |

### 7.5 Expression and project primitives

| Primitive              | Layer      | Parameters (default first)                                                                                                                                                                   | Used by                                        |
|------------------------|------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|------------------------------------------------|
| `cpp:cast_style`       | SYNTAX     | `forbid` (`c_style`, `functional_builtin`, `const_cast`, `reinterpret_cast`, `dynamic_cast`), `allow_void_cast` (false)                                                                      | `CPPCORE-ES49`, `CPPCORE-ES50`, `CPPCORE-TYPE1`, `CPPGOOGLE-X3` |
| `cpp:null_pointer`     | SYNTAX     | `forbid_null` (true), `forbid_zero` (`heuristic`, `off`)                                                                                                                                     | `CPPCORE-ES47`, `CPPGOOGLE-X8`                          |
| `cpp:allocation`       | SYNTAX     | `forbid` (`new`, `delete`, `malloc`, `calloc`, `realloc`, `free`, `smart_pointer_new`)                                                                                                       | `CPPCORE-ES60`, `CPPCORE-R10`, `CPPCORE-R22`, `CPPCORE-R23`    |
| `cpp:macro_usage`      | TOKENS     | `forbid_object_like_values` (true), `forbid_function_like` (true), `allow` (word set), `in_headers` (`allow`, `forbid_except_guard`), `require_undef` (false), `prefix` (`""`, `{PROJECT}_`) | `CPPCORE-ES31`, `CPPGOOGLE-X7`                          |
| `cpp:magic_number`     | SYNTAX     | `allow` (`0`, `1`), `skip_contexts` (constant initialisers, enumerators, default member initialisers, template arguments)                                                                    | `CPPCORE-ES45`                                     |
| `cpp:range_for`        | SYNTAX     | `min_standard` (11)                                                                                                                                                                          | `CPPCORE-ES71`                                     |
| `cpp:switch_form`      | SYNTAX     | `fallthrough` (`annotated`), `require_default` (false)                                                                                                                                       | `CPPCORE-ES78`, `CPPGOOGLE-X14`                         |
| `cpp:loop_variable`    | SYNTAX     | -                                                                                                                                                                                            | `CPPCORE-ES86`                                     |
| `cpp:condition_form`   | SYNTAX     | `forbid_compare_to` (`true`, `false`, `nullptr`)                                                                                                                                             | `CPPCORE-ES87`                                     |
| `cpp:increment_form`   | SYNTAX     | `prefer` (`prefix`)                                                                                                                                                                          | `CPPGOOGLE-X4`                                      |
| `cpp:include_guard`    | TOKENS     | `style` (`guard`, `pragma_once`, `either`), `pattern` (`any`, `{PROJECT}_{PATH}_{FILE}_H_`), `strip_dirs` (empty)                                                                            | `CPPCORE-SF8`, `CPPGOOGLE-H1`                           |
| `cpp:include_position` | TOKENS     | -                                                                                                                                                                                            | `CPPCORE-SF4`                                      |
| `cpp:include_order`    | TOKENS     | `groups` (`related, c_system, cpp_std, other, project`), `blank_line_between` (true), `alphabetical` (true)                                                                                  | `CPPGOOGLE-H4`                                      |
| `cpp:include_graph`    | PROJECT    | `check` (`cycles`, `form`, `relative_paths`, `forbidden_headers`), `forbidden_headers` (word set)                                                                                            | `CPPCORE-SF9`, `CPPCORE-SF12`, `CPPGOOGLE-H5`, `CPPGOOGLE-X12`   |
| `cpp:own_header`       | PROJECT    | `header_suffixes` (the `cpp:header` globs)                                                                                                                                                   | `CPPCORE-SF5`                                      |
| `cpp:file_suffix`      | REPOSITORY | `mode` (`consistent`, `fixed`), `source` (`.cpp`), `header` (`.h`)                                                                                                                           | `CPPCORE-NL27`                                     |

- `{PROJECT}` is `[addon:cpp] project_name` in upper case (section 11.2), `{PATH}` the directory of the file
  relative to the project root without `strip_dirs`, `{FILE}` its stem; non-identifier characters become `_`.
- Primitives that depend on the standard (`literal_form`, `range_for`, `template_constraints`, `allocation` for
  `make_unique`) read `ProjectView.settings("cpp")["standard"]` and report nothing below their `min_standard`.

## 8. Fixers

| Fixer                       | Applicability | Edit                                                        | Used by                                       |
|-----------------------------|---------------|-------------------------------------------------------------|-----------------------------------------------|
| `cpp:reindent`              | safe          | Leading whitespace of lines and directives                  | `CPPCORE-NL4`, `CPPGOOGLE-L4`, `CPPGOOGLE-L10`              |
| `cpp:place_braces`          | safe          | Whitespace and newlines around `{` and `}`                  | `CPPCORE-NL17`, `CPPGOOGLE-L5`                         |
| `cpp:fix_spacing`           | safe          | Spaces between tokens (keyword, call, operator, declarator) | `CPPCORE-NL17`, `CPPCORE-NL18`, `CPPGOOGLE-L7`, `CPPGOOGLE-L12` |
| `cpp:blank_lines`           | safe          | Blank lines at block edges and around access specifiers     | `CPPGOOGLE-L11`, `CPPGOOGLE-L14`                        |
| `strip_trailing_whitespace` | safe          | Vanilla text fixer                                          | `CPPGOOGLE-L13`                                    |
| `cpp:use_nullptr`           | unsafe        | `NULL` becomes `nullptr` (never the `0` heuristic)          | `CPPCORE-ES47`, `CPPGOOGLE-X8`                         |
| `cpp:remove_void_parameter` | unsafe        | `f(void)` becomes `f()`                                     | `CPPCORE-NL25`                                    |
| `cpp:move_const`            | unsafe        | `int const` becomes `const int`                             | `CPPCORE-NL26`                                    |
| `cpp:add_include_guard`     | unsafe        | Guard with the expected name around the header              | `CPPCORE-SF8`, `CPPGOOGLE-H1`                          |
| `cpp:namespace_comment`     | unsafe        | Adds `// namespace <name>` after the closing brace          | `CPPGOOGLE-S6`                                     |
| `cpp:use_preincrement`      | unsafe        | `i++;` becomes `++i;` when the value is unused              | `CPPGOOGLE-X4`                                     |
| `cpp:add_braces`            | unsafe        | Braces around a one-statement body                          | `CPPGOOGLE-L6`                                     |
| `cpp:sort_includes`         | unsafe        | Reorders one contiguous block of includes into the groups   | `CPPGOOGLE-H4`                                     |
| `cpp:comment_template`      | unsafe        | `//` template above the item: name, parameters, result      | `CPPGOOGLE-D4`, `CPPGOOGLE-D5`, `CPPGOOGLE-D6`     |
| `cpp:convert_comment_style` | unsafe        | `//` becomes `/* */`, or `/* */` becomes `//` lines         | `CPPGOOGLE-D1`                                     |

- Safe fixers change whitespace and newlines only; the verifier (section 5.8) proves it on every fix (CPP-17).
- Unsafe fixers change tokens: they are valid only with `fix = unsafe` and are never applied by `--fix` (FIX-08).
- A tab or trailing space inside a raw string is never removed: the verifier refuses the edit (section 5.8).
- The comment fixers (added after 1.0.2) change comments only and prove it themselves with `verifier.same_code` (same code
  tokens, no new error node), since JCCS checks an unsafe fix by its parse-error count only. The template follows the
  file's comment style (D1), wraps within 80 columns (L1), never writes `TODO` (D2), goes above `template<...>` lines
  and a brace-less `extern "C"`, and is skipped where the rule skips (overrides, accessors). D3 (licence) gets no
  template: the guide asks for the project's own licence boilerplate, which no placeholder can stand for.
- `check_fixers` (plan 19) checks that every fixer is used by a rule of the addon and is idempotent on the examples.

## 9. Ruleset `core`: C++ Core Guidelines

### 9.1 Identity

| Field        | Value                                                                                                                                                                                                                                                                                               |
|--------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Name         | `cpp:core`                                                                                                                                                                                                                                                                                          |
| Title        | C++ Core Guidelines (checkable subset)                                                                                                                                                                                                                                                              |
| Code prefix  | `CPPCORE-`; code = `CPPCORE-` + guideline ID without the dot (`ES.47` gives `CPPCORE-ES47`); a second rule drawn from the same guideline takes the suffix `B` (`CPPCORE-NL17B`)                                                                                                                                     |
| Aliases      | A guideline ID (or a code of another tool, such as a clang-tidy check) is an alias only when the rule checks exactly what that guideline or check states (CPP-09); each candidate is verified against the guideline's Enforcement section or the tool's documentation when the rule file is written |
| Default      | `true`                                                                                                                                                                                                                                                                                              |
| Categories   | One folder per guideline section: `naming_and_layout`, `source_files`, `expressions`, `classes`, `enumerations`, `resources`, `functions`, `interfaces`, `templates`, `profiles`                                                                                                                    |
| `[standard]` | `name = C++ Core Guidelines`, `ref = <guideline ID>` (the one guideline the rule enforces), `version = 2026-12-11`, `url = <guideline anchor>`                                                                                                                                                      |

Severity policy (CPP-12): `major` for likely defects or build hazards (ODR, header leaks, missing guards, rule of
five, member order); `minor` for decidable style and safety rules; `info` for heuristics and for guidelines the text
marks as "a recommendation for when you have no constraints or better ideas"; `info` for manual items.

In the tables, `Ref` is the `[standard] ref` of the rule and `Aliases` the selectors it also answers to; a rule that
checks only part of its guideline (a heuristic, or one bullet of the Enforcement section) has no alias.

### 9.2 Naming, layout and source files

| Code        | ID                                           | Ref   | Aliases          | Severity | Detection | Primitive                                                | Fix                                        |
|-------------|----------------------------------------------|-------|------------------|----------|-----------|----------------------------------------------------------|--------------------------------------------|
| `CPPCORE-NL1`   | `naming_and_layout/comments_restate_code`    | NL.1  | `NL.1`           | info     | manual    | `manual_review`                                          | none                                       |
| `CPPCORE-NL2`   | `naming_and_layout/comments_state_intent`    | NL.2  | `NL.2`           | info     | manual    | `manual_review`                                          | none                                       |
| `CPPCORE-NL3`   | `naming_and_layout/crisp_comments`           | NL.3  | `NL.3`           | info     | manual    | `manual_review`                                          | none                                       |
| `CPPCORE-NL4`   | `naming_and_layout/consistent_indentation`   | NL.4  | `NL.4`           | minor    | automatic | `cpp:indentation` (`width = auto`)                       | safe `cpp:reindent`                        |
| `CPPCORE-NL5`   | `naming_and_layout/type_in_names`            | NL.5  | -                | info     | heuristic | `cpp:naming` (Hungarian prefixes)                        | none                                       |
| `CPPCORE-NL7`   | `naming_and_layout/name_length`              | NL.7  | `NL.7`           | info     | manual    | `manual_review`                                          | none                                       |
| `CPPCORE-NL9`   | `naming_and_layout/all_caps`                 | NL.9  | `NL.9`           | minor    | automatic | `cpp:naming`                                             | none                                       |
| `CPPCORE-NL10`  | `naming_and_layout/underscore_names`         | NL.10 | -                | minor    | automatic | `cpp:naming` (`snake_case`)                              | none                                       |
| `CPPCORE-NL11`  | `naming_and_layout/readable_literals`        | NL.11 | `NL.11`          | info     | automatic | `cpp:literal_form`                                       | none                                       |
| `CPPCORE-NL16`  | `naming_and_layout/member_order`             | NL.16 | `NL.16`          | info     | automatic | `cpp:class_layout`                                       | none                                       |
| `CPPCORE-NL17`  | `naming_and_layout/kr_layout`                | NL.17 | -                | minor    | automatic | `cpp:brace_placement`, `cpp:spacing`                     | safe `cpp:place_braces`, `cpp:fix_spacing` |
| `CPPCORE-NL17B` | `naming_and_layout/capitalized_types`        | NL.17 | -                | minor    | automatic | `cpp:naming` (`upper_camel`)                             | none                                       |
| `CPPCORE-NL18`  | `naming_and_layout/declarator_layout`        | NL.18 | `NL.18`          | info     | automatic | `cpp:declarator_layout`                                  | safe `cpp:fix_spacing`                     |
| `CPPCORE-NL19`  | `naming_and_layout/misread_names`            | NL.19 | -                | info     | heuristic | `cpp:naming`                                             | none                                       |
| `CPPCORE-NL20`  | `naming_and_layout/one_statement_per_line`   | NL.20 | `NL.20`          | minor    | automatic | `cpp:statements_per_line`                                | none                                       |
| `CPPCORE-NL21`  | `naming_and_layout/one_name_per_declaration` | NL.21 | `NL.21`, `ES.10` | minor    | automatic | `cpp:declarators`                                        | none                                       |
| `CPPCORE-NL25`  | `naming_and_layout/void_parameter`           | NL.25 | `NL.25`          | minor    | automatic | `cpp:declarators`                                        | unsafe `cpp:remove_void_parameter`         |
| `CPPCORE-NL26`  | `naming_and_layout/const_notation`           | NL.26 | `NL.26`          | minor    | automatic | `cpp:declarators`                                        | unsafe `cpp:move_const`                    |
| `CPPCORE-NL27`  | `naming_and_layout/file_suffixes`            | NL.27 | `NL.27`, `SF.1`  | info     | automatic | `cpp:file_suffix` (`consistent`)                         | none                                       |
| `CPPCORE-SF2`   | `source_files/header_definitions`            | SF.2  | `SF.2`           | major    | automatic | `cpp:header_content`                                     | none                                       |
| `CPPCORE-SF4`   | `source_files/includes_first`                | SF.4  | `SF.4`           | minor    | automatic | `cpp:include_position`                                   | none                                       |
| `CPPCORE-SF5`   | `source_files/own_header`                    | SF.5  | -                | minor    | heuristic | `cpp:own_header`                                         | none                                       |
| `CPPCORE-SF6`   | `source_files/using_namespace_scope`         | SF.6  | -                | info     | heuristic | `cpp:using_directive` (`allow_namespaces = std`)         | none                                       |
| `CPPCORE-SF7`   | `source_files/using_namespace_in_header`     | SF.7  | `SF.7`           | major    | automatic | `cpp:using_directive`                                    | none                                       |
| `CPPCORE-SF8`   | `source_files/include_guard`                 | SF.8  | `SF.8`           | major    | automatic | `cpp:include_guard` (`guard`)                            | unsafe `cpp:add_include_guard`             |
| `CPPCORE-SF9`   | `source_files/include_cycle`                 | SF.9  | `SF.9`           | minor    | automatic | `cpp:include_graph` (`cycles`)                           | none                                       |
| `CPPCORE-SF12`  | `source_files/include_form`                  | SF.12 | -                | info     | heuristic | `cpp:include_graph` (`form`)                             | none                                       |
| `CPPCORE-SF21`  | `source_files/unnamed_namespace_in_header`   | SF.21 | `SF.21`          | major    | automatic | `node_forbid` (`namespace_definition`, unnamed, headers) | none                                       |
| `CPPCORE-SF22`  | `source_files/internal_linkage`              | SF.22 | -                | info     | heuristic | `node_forbid` (`static` at namespace scope in sources)   | none                                       |

Notes:

- `CPPCORE-NL4`: `width = auto` takes the most frequent indentation step of the file and reports deviations and tabs
  mixed with spaces; the guideline asks for consistency, not for a width.
- `CPPCORE-NL10` and `CPPCORE-NL17B` hold the naming defaults (CPP-20): types, concepts and type template parameters
  `upper_camel` (NL.17: capitalise user-defined types); every other name `snake_case` (NL.10); macros are left to
  `CPPCORE-NL9`. Both rules take the `style` parameters of `cpp:naming`, so a project changes them with `[rule:<id>]`.
- `CPPCORE-NL9` has two checks, the two bullets of its Enforcement section: `macros` (macro names with lower-case
  letters) and `non_macros` (`ALL_CAPS` names that are not macros).
- `CPPCORE-NL19` forbids the names `l`, `O`, `I` and names that differ from another name of the same scope only by
  `1`/`l`/`I` or `0`/`O`.
- `CPPCORE-SF8` accepts a guard only (the guideline calls `#pragma once` non-standard); a project sets
  `style = either` with `[rule:cpp:core/source_files/include_guard]`.

### 9.3 Expressions, classes and the other sections

| Code       | ID                                        | Ref   | Aliases           | Severity | Detection                           | Primitive                                             | Fix                      |
|------------|-------------------------------------------|-------|-------------------|----------|-------------------------------------|-------------------------------------------------------|--------------------------|
| `CPPCORE-ES12` | `expressions/shadowing`                   | ES.12 | -                 | minor    | heuristic                           | `cpp:shadowing`                                       | none                     |
| `CPPCORE-ES20` | `expressions/uninitialized_variables`     | ES.20 | -                 | minor    | heuristic                           | `cpp:initialization`                                  | none                     |
| `CPPCORE-ES23` | `expressions/vexing_parse`                | ES.23 | -                 | minor    | automatic                           | `cpp:declarators` (`empty_parens_declaration`)        | none                     |
| `CPPCORE-ES31` | `expressions/macro_constants`             | ES.31 | `ES.31`           | minor    | automatic                           | `cpp:macro_usage`                                     | none                     |
| `CPPCORE-ES34` | `expressions/c_variadic_definition`       | ES.34 | `ES.34`           | minor    | automatic                           | `node_forbid` (`parameter`, C ellipsis)               | none                     |
| `CPPCORE-ES45` | `expressions/magic_numbers`               | ES.45 | -                 | info     | heuristic                           | `cpp:magic_number`                                    | none                     |
| `CPPCORE-ES47` | `expressions/nullptr`                     | ES.47 | -                 | minor    | automatic (`NULL`), heuristic (`0`) | `cpp:null_pointer`                                    | unsafe `cpp:use_nullptr` |
| `CPPCORE-ES49` | `expressions/c_style_casts`               | ES.49 | -                 | minor    | automatic                           | `cpp:cast_style`                                      | none                     |
| `CPPCORE-ES50` | `expressions/const_cast`                  | ES.50 | `ES.50`, `Type.3` | minor    | automatic                           | `cpp:cast_style`                                      | none                     |
| `CPPCORE-ES60` | `expressions/naked_new_delete`            | ES.60 | `ES.60`, `R.11`   | minor    | automatic                           | `cpp:allocation`                                      | none                     |
| `CPPCORE-ES71` | `expressions/range_for`                   | ES.71 | -                 | info     | heuristic                           | `cpp:range_for`                                       | none                     |
| `CPPCORE-ES75` | `expressions/do_statement`                | ES.75 | `ES.75`           | info     | automatic                           | `node_forbid` (`do_statement`)                        | none                     |
| `CPPCORE-ES76` | `expressions/goto`                        | ES.76 | `ES.76`           | minor    | automatic                           | `node_forbid` (`goto`)                                | none                     |
| `CPPCORE-ES78` | `expressions/implicit_fallthrough`        | ES.78 | -                 | minor    | heuristic                           | `cpp:switch_form`                                     | none                     |
| `CPPCORE-ES86` | `expressions/loop_variable_modified`      | ES.86 | -                 | minor    | heuristic                           | `cpp:loop_variable`                                   | none                     |
| `CPPCORE-ES87` | `expressions/redundant_comparison`        | ES.87 | -                 | info     | automatic                           | `cpp:condition_form`                                  | none                     |
| `CPPCORE-C2`   | `classes/class_or_struct`                 | C.2   | `C.2`             | info     | manual                              | `manual_review`                                       | none                     |
| `CPPCORE-C4`   | `classes/member_only_if_needed`           | C.4   | `C.4`             | info     | manual                              | `manual_review`                                       | none                     |
| `CPPCORE-C8`   | `classes/struct_with_private_members`     | C.8   | `C.8`             | minor    | automatic                           | `cpp:class_layout`                                    | none                     |
| `CPPCORE-C9`   | `classes/minimal_exposure`                | C.9   | `C.9`             | info     | manual                              | `manual_review`                                       | none                     |
| `CPPCORE-C12`  | `classes/const_or_reference_members`      | C.12  | -                 | minor    | heuristic                           | `cpp:class_members`                                   | none                     |
| `CPPCORE-C21`  | `classes/rule_of_five`                    | C.21  | `C.21`            | major    | automatic                           | `cpp:special_members`                                 | none                     |
| `CPPCORE-C35`  | `classes/base_destructor`                 | C.35  | -                 | major    | heuristic                           | `cpp:base_destructor`                                 | none                     |
| `CPPCORE-C45`  | `classes/constant_in_default_constructor` | C.45  | `C.45`            | info     | automatic                           | `cpp:member_init` (`constant_in_default_constructor`) | none                     |

| Code          | ID                                   | Ref      | Aliases           | Severity | Detection            | Primitive                                                                              | Fix  |
|---------------|--------------------------------------|----------|-------------------|----------|----------------------|----------------------------------------------------------------------------------------|------|
| `CPPCORE-C46`     | `classes/explicit_constructors`      | C.46     | `C.46`            | minor    | automatic            | `cpp:explicit_constructor`                                                             | none |
| `CPPCORE-C47`     | `classes/initialization_order`       | C.47     | `C.47`            | major    | automatic            | `cpp:member_init` (`order`)                                                            | none |
| `CPPCORE-C48`     | `classes/members_initialized`        | C.48     | -                 | info     | heuristic            | `cpp:member_init` (`all_members_initialized`)                                          | none |
| `CPPCORE-C49`     | `classes/assignment_in_constructor`  | C.49     | -                 | info     | heuristic            | `cpp:member_init` (`assignment_in_body`)                                               | none |
| `CPPCORE-C128`    | `classes/virtual_specifiers`         | C.128    | -                 | minor    | automatic, heuristic | `cpp:virtual_specifiers`, `cpp:missing_override`                                       | none |
| `CPPCORE-C131`    | `classes/trivial_accessors`          | C.131    | -                 | info     | heuristic            | `cpp:class_members`                                                                    | none |
| `CPPCORE-C181`    | `classes/naked_union`                | C.181    | `C.181`, `Type.7` | minor    | heuristic            | `node_forbid` (`class_definition` with `key = union` outside a tagged class)           | none |
| `CPPCORE-ENUM3`   | `enumerations/plain_enum`            | Enum.3   | `Enum.3`          | minor    | automatic            | `node_forbid` (`enum_definition`, `scoped = false`)                                    | none |
| `CPPCORE-ENUM5`   | `enumerations/all_caps_enumerators`  | Enum.5   | `Enum.5`          | minor    | automatic            | `cpp:naming`                                                                           | none |
| `CPPCORE-ENUM6`   | `enumerations/unnamed_enum`          | Enum.6   | `Enum.6`          | minor    | automatic            | `node_forbid` (`enum_definition`, unnamed)                                             | none |
| `CPPCORE-ENUM8`   | `enumerations/enumerator_values`     | Enum.8   | `Enum.8`          | info     | automatic            | `cpp:enum_values`                                                                      | none |
| `CPPCORE-R10`     | `resources/malloc_free`              | R.10     | `R.10`            | major    | automatic            | `cpp:allocation`                                                                       | none |
| `CPPCORE-R22`     | `resources/make_shared`              | R.22     | -                 | info     | automatic            | `cpp:allocation` (`shared_ptr` built from `new`)                                       | none |
| `CPPCORE-R23`     | `resources/make_unique`              | R.23     | -                 | info     | automatic            | `cpp:allocation` (`unique_ptr` built from `new`)                                       | none |
| `CPPCORE-F16`     | `functions/expensive_by_value`       | F.16     | -                 | info     | heuristic            | `cpp:parameter_passing`                                                                | none |
| `CPPCORE-F55`     | `functions/va_arg`                   | F.55     | -                 | minor    | automatic            | `token_forbid` (`va_list`, `va_start`, `va_arg`)                                       | none |
| `CPPCORE-I2`      | `interfaces/mutable_globals`         | I.2      | `I.2`, `R.6`      | minor    | automatic            | `cpp:global_variables`                                                                 | none |
| `CPPCORE-T10`     | `templates/unconstrained_parameters` | T.10     | -                 | info     | heuristic            | `cpp:template_constraints`                                                             | none |
| `CPPCORE-T144`    | `templates/function_specialization`  | T.144    | `T.144`           | minor    | automatic            | `node_forbid` (explicit specialisation of a function template)                         | none |
| `CPPCORE-TYPE1`   | `profiles/reinterpret_cast`          | Type.1   | -                 | info     | automatic            | `cpp:cast_style` (`reinterpret_cast`)                                                  | none |
| `CPPCORE-BOUNDS4` | `profiles/unchecked_functions`       | Bounds.4 | -                 | info     | heuristic            | `node_forbid` (`call` with `where.name` in `strcpy`, `strcat`, `sprintf`, `gets`, ...) | none |

Notes:

- `CPPCORE-ES20` reports local variables of built-in, pointer and enum types declared without initialiser; class types
  are never reported (a default constructor may exist).
- `CPPCORE-ES31` has the checks `object_like_values`, `function_like` and `integer_values`; the last one is what Enum.1
  states, selectable as `CPPCORE-ES31:integer_values`.
- `CPPCORE-ES47`: `NULL` is automatic; `0` is reported only when assigned to, compared with or returned as a variable or
  function the same file declares as a pointer.
- `CPPCORE-ES49`: every C-style cast is reported, `(void)x` included, and functional casts of built-in types; class-type
  functional casts are constructor calls the frontend cannot tell apart, so the rule has no `Type.4` alias.
- `CPPCORE-C48` reports a data member without a default member initialiser that a constructor neither initialises in its
  initialiser list nor delegates (the first bullet of C.48's Enforcement, and what Type.6 states).
- `CPPCORE-C128` has three checks: more than one of `virtual`, `override`, `final` (automatic); `virtual` with `override`
  (automatic); a method that overrides a virtual method of a base class of the project without `override` or `final`
  (heuristic: same name and parameter count, base found in `CppIndex`; bases outside the project are not checked).
- `CPPCORE-C35` checks classes with virtual functions and classes used as public bases in the project.
- `CPPCORE-C47` checks in-class constructors on the class alone, and out-of-class constructors through `CppIndex`.
- `CPPCORE-ES78` accepts a case that ends in `break`, `return`, `throw`, `continue`, `goto`, `[[fallthrough]];`, or a call
  to `std::exit`, `std::abort`, `std::terminate`; empty cases (several labels) never count.

### 9.4 Considered, not rules

| Guidelines                                                                        | Class           | Reason                                                                  |
|-----------------------------------------------------------------------------------|-----------------|-------------------------------------------------------------------------|
| ES.46 (narrowing), ES.23 first check (narrowing with `=`)                         | out of scope    | Needs expression types                                                  |
| Con.1, Con.4, ES.25 (const when not modified)                                     | out of scope    | Needs modification tracking through calls and references                |
| Con.2 (const member functions), Con.3                                             | out of scope    | Needs to know which operations are non-const on members                 |
| R.1 to R.5, R.20, R.21, R.24 to R.37 (ownership)                                  | out of scope    | Needs types and lifetimes                                               |
| ES.42, Bounds.1 to Bounds.3, Type.2, Lifetime.1                                   | out of scope    | Need expression types or data flow                                      |
| SF.10, SF.11 (self-contained headers, implicit includes)                          | out of scope    | Need compilation of each header                                         |
| NL.8 (consistent naming style)                                                    | covered         | `CPPCORE-NL10` and `CPPCORE-NL17B` fix one style per entity kind                |
| ES.32 (`ALL_CAPS` macro names), Enum.1 (enumerations over macros)                 | covered         | Checks `CPPCORE-NL9:macros` and `CPPCORE-ES31:integer_values`                   |
| ES.48, ES.64, C.149, C.150, C.151                                                 | covered in part | By `CPPCORE-ES49`, `CPPCORE-ES60`, `CPPCORE-R22`, `CPPCORE-R23`; not aliases (CPP-09)   |
| I.4, I.13, F.20, F.21, ES.5, ES.21, ES.26, ES.77, C.20, C.166, C.167, F.51, T.120 | manual          | Judgement; not review items in 1.0.0, candidates for later manual rules |
| NL.15 (use spaces sparingly)                                                      | out of scope    | No decidable rule and no review question beyond NL.17                   |
| P, NR, CP, E, Per, A sections                                                     | out of scope    | Philosophy, concurrency, error handling and performance need semantics  |

## 10. Ruleset `google`: Google C++ Style Guide

### 10.1 Identity

| Field        | Value                                                                                                                                                           |
|--------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Name         | `cpp:google`                                                                                                                                                    |
| Title        | Google C++ Style Guide                                                                                                                                          |
| Code prefix  | `CPPGOOGLE-`; letters per guide chapter: `H` header files, `S` scoping, `C` classes, `F` functions, `X` other C++ features, `N` naming, `D` comments, `L` formatting |
| Default      | `false`                                                                                                                                                         |
| Categories   | `header_files`, `scoping`, `classes`, `functions`, `other_features`, `naming`, `comments`, `formatting`                                                         |
| `[standard]` | `name = Google C++ Style Guide`, `ref = <section anchor>`, `version = 2026-12-11`, `url = <page>#<anchor>`                                                      |

The guide has no rule IDs: rules have no aliases. Every rule is stated by the guide and follows it to the letter
(plan 22 §10); a threshold the guide states without a number (a "short" inline function) is a JCCS default written
as an argument, as for `linux` (plan 22 §10), and never a rule the guide does not state.

### 10.2 Header files, scoping, classes, functions

| Code      | ID                                       | Guide section (anchor)                    | Severity | Detection            | Primitive                                                               | Fix                            |
|-----------|------------------------------------------|-------------------------------------------|----------|----------------------|-------------------------------------------------------------------------|--------------------------------|
| `CPPGOOGLE-H1` | `header_files/define_guard`              | `the-define-guard`                        | major    | automatic            | `cpp:include_guard` (`guard`, `{PROJECT}_{PATH}_{FILE}_H_`)             | unsafe `cpp:add_include_guard` |
| `CPPGOOGLE-H2` | `header_files/header_suffix`             | `header-files` (self-contained headers)   | minor    | automatic            | `path_pattern` (`.h`; no `-inl.h`)                                      | none                           |
| `CPPGOOGLE-H3` | `header_files/forward_declarations`      | `forward-declarations`                    | info     | heuristic            | `node_forbid` (`class_declaration`)                                     | none                           |
| `CPPGOOGLE-H4` | `header_files/include_order`             | `names-and-order-of-includes`             | minor    | heuristic            | `cpp:include_order`                                                     | unsafe `cpp:sort_includes`     |
| `CPPGOOGLE-H5` | `header_files/include_paths`             | `names-and-order-of-includes`             | minor    | automatic            | `cpp:include_graph` (`relative_paths`, `form`)                          | none                           |
| `CPPGOOGLE-H7` | `header_files/inline_definitions`        | `Inline_Functions`                        | info     | heuristic            | `node_metric` (`max = 10` lines, headers)                               | none                           |
| `CPPGOOGLE-S1` | `scoping/using_directive`                | `namespaces`                              | major    | automatic            | `cpp:using_directive` (`any`)                                           | none                           |
| `CPPGOOGLE-S2` | `scoping/inline_namespace`               | `namespaces`                              | minor    | automatic            | `node_forbid` (`inline = true`)                                         | none                           |
| `CPPGOOGLE-S3` | `scoping/namespace_std`                  | `namespaces`                              | major    | automatic            | `node_forbid` (`name = std`)                                            | none                           |
| `CPPGOOGLE-S4` | `scoping/code_in_namespace`              | `namespaces`                              | info     | heuristic            | `node_forbid` (global scope, except `main`)                             | none                           |
| `CPPGOOGLE-S5` | `scoping/internal_linkage_in_header`     | `Unnamed_Namespaces_and_Static_Variables` | major    | automatic            | `node_forbid` (unnamed namespace, `static` at namespace scope, headers) | none                           |
| `CPPGOOGLE-S6` | `scoping/namespace_end_comment`          | `namespaces`                              | minor    | automatic            | `cpp:namespace_comment`                                                 | unsafe `cpp:namespace_comment` |
| `CPPGOOGLE-S7` | `scoping/static_storage`                 | `static-and-global-variables`             | minor    | heuristic            | `cpp:global_variables` (`non_trivial_types`)                            | none                           |
| `CPPGOOGLE-S8` | `scoping/thread_local_constinit`         | `thread_local-variables`                  | minor    | automatic            | `cpp:declarators` (`thread_local_constinit`)                            | none                           |
| `CPPGOOGLE-S9` | `scoping/local_variables`                | `local-variables`                         | info     | heuristic            | `cpp:initialization`                                                    | none                           |
| `CPPGOOGLE-C1` | `classes/explicit`                       | `Explicit_Constructors`                   | minor    | automatic            | `cpp:explicit_constructor` (`conversion_operators = true`)              | none                           |
| `CPPGOOGLE-C2` | `classes/struct_vs_class`                | `structs-vs-classes`                      | minor    | automatic            | `cpp:class_layout` (`struct_all_public`)                                | none                           |
| `CPPGOOGLE-C3` | `classes/public_inheritance`             | `Multiple_Inheritance`                    | minor    | automatic            | `cpp:class_layout` (`base_access = public`)                             | none                           |
| `CPPGOOGLE-C4` | `classes/override_specifiers`            | `Multiple_Inheritance`                    | minor    | automatic, heuristic | `cpp:virtual_specifiers`, `cpp:missing_override`                        | none                           |
| `CPPGOOGLE-C5` | `classes/private_data`                   | `access-control`                          | minor    | automatic            | `cpp:class_layout` (`data_private`)                                     | none                           |
| `CPPGOOGLE-C6` | `classes/declaration_order`              | `declaration-order`                       | info     | heuristic            | `cpp:class_layout` (`kind_order = google`)                              | none                           |
| `CPPGOOGLE-C7` | `classes/user_defined_literals`          | `operator-overloading`                    | minor    | automatic            | `node_forbid` (`role = literal_operator`)                               | none                           |
| `CPPGOOGLE-C8` | `classes/copy_and_move`                  | `Copy_Constructors`                       | minor    | heuristic            | `cpp:special_members`                                                   | none                           |
| `CPPGOOGLE-C9` | `classes/virtual_call_in_constructor`    | `doing-work-in-constructors`              | info     | heuristic            | `cpp:virtual_call`                                                      | none                           |
| `CPPGOOGLE-F1` | `functions/function_length`              | `write-short-functions`                   | info     | heuristic            | `node_metric` (`max = 40` lines)                                        | none                           |
| `CPPGOOGLE-F2` | `functions/default_arguments_on_virtual` | `default-arguments`                       | minor    | automatic            | `cpp:virtual_specifiers` (`forbid_default_arguments`)                   | none                           |
| `CPPGOOGLE-F3` | `functions/trailing_return_type`         | `trailing-return-type-syntax`             | info     | heuristic            | `cpp:declarators` (`only_when_needed`)                                  | none                           |

### 10.3 Other features, naming, comments, formatting

| Code       | ID                                      | Guide section (anchor)                                                                                   | Severity | Detection            | Primitive                                                                                          | Fix                           |
|------------|-----------------------------------------|----------------------------------------------------------------------------------------------------------|----------|----------------------|----------------------------------------------------------------------------------------------------|-------------------------------|
| `CPPGOOGLE-X1`  | `other_features/exceptions`             | `exceptions`                                                                                             | minor    | automatic            | `node_forbid` (`throw`, `try`)                                                                     | none                          |
| `CPPGOOGLE-X2`  | `other_features/rtti`                   | `run-time-type-information-rtti`                                                                         | info     | automatic            | `node_forbid` (`typeid`), `cpp:cast_style` (`dynamic_cast`)                                        | none                          |
| `CPPGOOGLE-X3`  | `other_features/casts`                  | `casting`                                                                                                | minor    | automatic            | `cpp:cast_style` (`allow_void_cast = true`)                                                        | none                          |
| `CPPGOOGLE-X4`  | `other_features/preincrement`           | `preincrement-and-predecrement`                                                                          | info     | automatic            | `cpp:increment_form`                                                                               | unsafe `cpp:use_preincrement` |
| `CPPGOOGLE-X5`  | `other_features/builtin_types`          | `integer-types`, `floating-point-types`                                                                  | minor    | automatic            | `token_forbid` (`short`, `long`)                                                                   | none                          |
| `CPPGOOGLE-X7`  | `other_features/macros`                 | `preprocessor-macros`                                                                                    | minor    | automatic            | `cpp:macro_usage` (headers, `#undef`, prefix)                                                      | none                          |
| `CPPGOOGLE-X8`  | `other_features/nullptr`                | `0-and-nullptrnull`                                                                                      | minor    | automatic, heuristic | `cpp:null_pointer`                                                                                 | unsafe `cpp:use_nullptr`      |
| `CPPGOOGLE-X10` | `other_features/modules`                | `c20-modules`                                                                                            | major    | automatic            | `node_forbid` (`module_declaration`, `import_declaration`)                                         | none                          |
| `CPPGOOGLE-X11` | `other_features/coroutines`             | `coroutines`                                                                                             | info     | automatic            | `token_forbid` (`co_await`, `co_yield`, `co_return`)                                               | none                          |
| `CPPGOOGLE-X12` | `other_features/disallowed_library`     | `disallowed-standard-library-features`                                                                   | minor    | automatic            | `cpp:include_graph` (`forbidden_headers`)                                                          | none                          |
| `CPPGOOGLE-X13` | `other_features/nonstandard_extensions` | `nonstandard-extensions`                                                                                 | minor    | automatic            | `token_forbid` (`__attribute__`, `__builtin_*`, `asm`, `__COUNTER__`, `__PRETTY_FUNCTION__`, `?:`) | none                          |
| `CPPGOOGLE-X14` | `other_features/switch`                 | `switch-statements`                                                                                      | minor    | heuristic            | `cpp:switch_form` (`require_default = true`)                                                       | none                          |
| `CPPGOOGLE-X16` | `other_features/typedef`                | `aliases`                                                                                                | info     | automatic            | `node_forbid` (`typedef`)                                                                          | none                          |
| `CPPGOOGLE-N1`  | `naming/file_names`                     | `file-names`                                                                                             | minor    | automatic            | `path_pattern` (`[a-z0-9_-]+\.(cc|h|inc)`)                                                         | none                          |
| `CPPGOOGLE-N2`  | `naming/type_names`                     | `type-names`, `concept-names`, `template-parameter-names`                                                | minor    | automatic            | `cpp:naming` (`upper_camel`)                                                                       | none                          |
| `CPPGOOGLE-N3`  | `naming/variable_names`                 | `variable-names`, `class-data-members`, `struct-data-members`                                            | minor    | automatic            | `cpp:naming` (`snake_case`, class members suffix `_`)                                              | none                          |
| `CPPGOOGLE-N4`  | `naming/constant_names`                 | `constant-names`, `enumerator-names`                                                                     | minor    | heuristic            | `cpp:naming` (`k_camel`)                                                                           | none                          |
| `CPPGOOGLE-N5`  | `naming/function_names`                 | `function-names`                                                                                         | minor    | heuristic            | `cpp:naming` (`upper_camel`; accessors `snake_case`)                                               | none                          |
| `CPPGOOGLE-N6`  | `naming/namespace_names`                | `namespace-names`                                                                                        | minor    | automatic            | `cpp:naming` (`snake_case`)                                                                        | none                          |
| `CPPGOOGLE-N7`  | `naming/macro_names`                    | `macro-names`                                                                                            | minor    | automatic            | `cpp:naming` (`upper_snake`, prefix `{PROJECT}_`)                                                  | none                          |
| `CPPGOOGLE-D1`  | `comments/comment_style`                | `comment-style`                                                                                          | info     | automatic            | `cpp:comment_style` (`consistent`)                                                                 | unsafe `cpp:convert_comment_style`|
| `CPPGOOGLE-D2`  | `comments/todo`                         | `todo-comments`                                                                                          | info     | heuristic            | `cpp:comment_regex`                                                                                | none                          |
| `CPPGOOGLE-D3`  | `comments/license`                      | `legal-notice-and-author-line`                                                                           | info     | heuristic            | `text_regex` (`require`, `file_start`)                                                             | none                          |
| `CPPGOOGLE-D4`  | `comments/function_comments`            | `function-declarations`                                                                                  | info     | heuristic            | `cpp:preceding_comment` (function declarations)                                                    | unsafe `cpp:comment_template` |
| `CPPGOOGLE-D5`  | `comments/class_comments`               | `struct-and-class-comments`                                                                              | info     | heuristic            | `cpp:preceding_comment` (class definitions)                                                        | unsafe `cpp:comment_template` |
| `CPPGOOGLE-D6`  | `comments/global_variable_comments`     | `global-variables`                                                                                       | info     | heuristic            | `cpp:preceding_comment` (namespace-scope variables)                                                | unsafe `cpp:comment_template` |
| `CPPGOOGLE-D7`  | `comments/inclusive_language`           | `inclusive-language`                                                                                     | info     | heuristic            | `token_forbid` (identifiers and comments)                                                          | none                          |
| `CPPGOOGLE-D8`  | `comments/comment_content`              | `implementation-comments`, `donts`, `punctuation-spelling-and-grammar--punctuation_spelling_and_grammar` | info     | manual               | `manual_review`                                                                                    | none                          |

| Code       | ID                                   | Guide section (anchor)                                                                                     | Severity | Detection | Primitive                                                                       | Fix                              |
|------------|--------------------------------------|------------------------------------------------------------------------------------------------------------|----------|-----------|---------------------------------------------------------------------------------|----------------------------------|
| `CPPGOOGLE-L1`  | `formatting/line_length`             | `line-length`                                                                                              | minor    | automatic | `cpp:line_length` (80, `characters`)                                            | none                             |
| `CPPGOOGLE-L2`  | `formatting/non_ascii`               | `non-ascii-characters`                                                                                     | info     | automatic | `token_forbid` (`u8` prefix, `char16_t`, `char32_t`, `wchar_t`)                 | none                             |
| `CPPGOOGLE-L3`  | `formatting/tabs`                    | `spaces-vs-tabs`                                                                                           | minor    | automatic | `text_regex` (`\t`)                                                             | safe `cpp:reindent`              |
| `CPPGOOGLE-L4`  | `formatting/indentation`             | `spaces-vs-tabs`, `namespace-formatting`, `class-format`, `constructor-initializer-lists`                  | minor    | automatic | `cpp:indentation` (2, namespace 0, access offset 1, continuation 4)             | safe `cpp:reindent`              |
| `CPPGOOGLE-L5`  | `formatting/braces`                  | `function-declarations-and-definitions`, `Conditionals`, `class-format`                                    | minor    | automatic | `cpp:brace_placement` (all `same_line`)                                         | safe `cpp:place_braces`          |
| `CPPGOOGLE-L6`  | `formatting/control_bodies`          | `Conditionals`                                                                                             | minor    | heuristic | `cpp:brace_usage`                                                               | unsafe `cpp:add_braces`          |
| `CPPGOOGLE-L7`  | `formatting/pointer_layout`          | `pointer-and-reference-expressions-and-types`                                                              | minor    | automatic | `cpp:declarator_layout` (`type`), `cpp:declarators` (`forbid_pointer_in_multi`) | safe `cpp:fix_spacing`           |
| `CPPGOOGLE-L8`  | `formatting/word_operators`          | `boolean-expressions`                                                                                      | minor    | automatic | `token_forbid` (alternative tokens)                                             | none                             |
| `CPPGOOGLE-L9`  | `formatting/return_parentheses`      | `return-values`                                                                                            | info     | automatic | `node_forbid` (`return`, `parenthesized`)                                       | none                             |
| `CPPGOOGLE-L10` | `formatting/preprocessor_directives` | `preprocessor-directives`                                                                                  | minor    | automatic | `cpp:directive_layout`                                                          | safe `cpp:reindent`              |
| `CPPGOOGLE-L11` | `formatting/access_specifiers`       | `class-format`                                                                                             | info     | automatic | `cpp:blank_lines` (around access specifiers)                                    | safe `cpp:blank_lines`           |
| `CPPGOOGLE-L12` | `formatting/horizontal_whitespace`   | `horizontal-whitespace`, `function-calls`, `function-declarations-and-definitions`, `lambda-expressions-1` | minor    | automatic | `cpp:spacing`                                                                   | safe `cpp:fix_spacing`           |
| `CPPGOOGLE-L13` | `formatting/trailing_whitespace`     | `general` (horizontal whitespace)                                                                          | minor    | automatic | `text_regex` (`[ \t]+$`)                                                        | safe `strip_trailing_whitespace` |
| `CPPGOOGLE-L14` | `formatting/vertical_whitespace`     | `vertical-whitespace`                                                                                      | info     | automatic | `cpp:blank_lines` (block edges)                                                 | safe `cpp:blank_lines`           |
| `CPPGOOGLE-L15` | `formatting/float_literals`          | `floating-point-literals`                                                                                  | info     | automatic | `cpp:literal_form` (`float_radix_point`)                                        | none                             |

Notes:

- `CPPGOOGLE-H1`: the guard of `foo/src/bar/baz.h` in project `foo` is `FOO_BAR_BAZ_H_` (the guide's example drops
  `src`): `strip_dirs = src` by default; `{PROJECT}` comes from `[addon:cpp] project_name`, else from the project root
  directory name.
- `CPPGOOGLE-H4` groups: related header (same stem), C system headers (angle brackets with `.h`), C++ standard headers
  (angle brackets, no extension), other libraries, project headers (quoted); one blank line between non-empty
  groups; alphabetical inside a group; conditional includes after the others are accepted. Heuristic because
  "other libraries" and "project" are told apart by resolution in the project (section 5.7).
- `CPPGOOGLE-H7`: the guide says "short" without a number; 10 lines is a JCCS choice (the guide's former wording),
  tunable with `[rule:cpp:google/header_files/inline_definitions]`.
- `CPPGOOGLE-X3`: `(void)x` is allowed; `T(x)` is reported only when `T` is a built-in type.
- `CPPGOOGLE-X5`: the type keywords `short` and `long` are reported, which covers `long long`, the unsigned variants and
  `long double` (the guide allows `int`, the `<cstdint>` names, `float` and `double`).
- `CPPGOOGLE-X12`: `forbidden_headers` defaults to the headers the guide lists in its decision (`<ratio>`, `<cfenv>`,
  `<fenv.h>`, `<filesystem>`); the list is re-read from the guide when the rule is written (CPP-22).
- `CPPGOOGLE-X14`: a switch without `default` is reported unless its condition names an enumeration declared in the
  project (heuristic); unannotated fallthrough from a non-empty case is reported.
- `CPPGOOGLE-N4` reports `const` and `constexpr` variables of static storage duration not named `kCamelCase`, and
  enumerators not named `kCamelCase`.
- `CPPGOOGLE-N5` accepts `snake_case` for a method named like a data member without its `_` suffix, and for `set_<member>`.
- `CPPGOOGLE-L1` exempts lines that are `#include` directives, guard directives, comments holding a URL or a command, and
  lines inside a string literal, as the guide lists.

### 10.4 Considered, not rules

| Guide sections                                                                                                                                                                                                                   | Class                  | Reason                                                                      |
|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|------------------------|-----------------------------------------------------------------------------|
| `include-what-you-use`, `self-contained-headers` (compile alone)                                                                                                                                                                 | out of scope           | Need symbol resolution or compilation                                       |
| `nonmember-static-member-and-global-functions`, `structs-vs-pairs-and-tuples`, `function-overloading`, `Output_Parameters`, `friends`, `operator-overloading` (meaning)                                                          | manual                 | Design judgement                                                            |
| `ownership-and-smart-pointers`, `rvalue-references`, `noexcept`, `use-of-const`, `use-of-constexpr-constinit-and-consteval`, `auto`, `class-template-argument-deduction`, `template-metaprogramming`, `concepts-and-constraints` | out of scope           | Need types or judgement                                                     |
| `on-unsigned-integers`, `architecture-portability--64-bit_portability`, `sizeof`                                                                                                                                                 | out of scope           | Need expression types                                                       |
| `streams`, `third-party-libraries`, `designated-initializers`, `lambda-expressions` (captures)                                                                                                                                   | manual                 | Judgement on usage                                                          |
| `braced-initializer-list-format`, `function-calls` (argument wrapping), `boolean-expressions` (line breaks)                                                                                                                      | out of scope for 1.0.0 | Wrapping rules need a formatter model; clang-format is the guide's own tool |
| `file-comments` (content), `class-comments` (content), `function-definitions`                                                                                                                                                    | manual                 | Content of comments                                                         |

### 10.5 Epitech C++ style

No official, public Epitech C++ coding style document was found (searches on 2026-12-11; only the C coding style is
published, and third-party copies are not a reliable source). Following plan 22 §10 (every rule follows its guide to
the letter), no `epitech` C++ ruleset exists until an official source exists; it would be a third, separate ruleset
(CPP-15). The shared primitives
(naming styles, include guards, one class per file through `node_metric` on `class_definition`, brace
placement) are enough to write it without new code once a source is available.

## 11. Presets and configuration

### 11.1 Presets

| Preset       | `[rulesets]`   | `[jccs]`                             | `[files]`          | `[addon:cpp]`   | Effect                                                         |
|--------------|----------------|--------------------------------------|--------------------|-----------------|----------------------------------------------------------------|
| `cpp:core`   | `cpp = core`   | `languages = cpp`, `fail_on = major` | `*.h = cpp:header` | `standard = 20` | A C++-only project, Core Guidelines                            |
| `cpp:google` | `cpp = google` | `languages = cpp`, `fail_on = minor` | `*.h = cpp:header` | `standard = 20` | A C++-only project, Google style (C++20, as the guide targets) |

- Each ruleset ships the preset of its name (SET-10). `jccs init --preset cpp:core` adds `cpp` to `[addons] enable`
  (plan 18 §7.5).
- Both presets drop C (`languages = cpp`, plan 21 §7.2). A mixed C and C++ project writes its configuration by hand;
  the addon README shows one (`[files] *.h = cpp:header` for the C++ part only, by directory).

### 11.2 `[addon:cpp]`

A key is an addon key only when several rules or both rulesets read it; everything else is a rule argument, tuned
with `[rule:<id>]` and set by presets (CPP-14).

| Key            | Type                              | Default                                | Read by                                                                       |
|----------------|-----------------------------------|----------------------------------------|-------------------------------------------------------------------------------|
| `standard`     | enum `11`, `14`, `17`, `20`, `23` | `20`                                   | The frontend (section 5.3) and primitives with a `min_standard` (section 7.5) |
| `project_name` | str                               | empty: the project root directory name | `{PROJECT}` of `cpp:include_guard` and `cpp:macro_usage`                      |

Not keys, and why:

| Proposed key         | Where it is instead                                                             |
|----------------------|---------------------------------------------------------------------------------|
| `max_line_length`    | Argument `max` of `CPPGOOGLE-L1`; `core` has no line rule (the guidelines have none) |
| naming styles        | Arguments of the naming rules of each set                                       |
| `header_extensions`  | File kinds of the manifest and `[files]` (plan 20 §3.3)                         |
| macro and type lists | Not in 1.0.0; frontend settings make them possible in a later minor release     |

### 11.3 Inline suppression

Inline suppression is a JCCS feature for every language, decided by plan 25 and shipping in JCCS 3.5.0
(re-targeted from 3.1.0 on 2026-12-15); this addon does not design it (CPP-25). `jccs-cpp` 1.0.0 depends on
`jarbin-c-coding-style>=3.0,<4` and works with JCCS 3.0.0 without inline suppression: it declares
`comment_syntax = ("//",)` and no native form. In 3.5.0 the JCCS form (`// jccs: ignore[CPPCORE-ES47] -- <reason>`)
works in C++ files through the `//` and `/* */` comment tokens of the lexer, with no addon change.

`jccs-cpp` 1.2.0 depends on `jarbin-c-coding-style>=3.5,<4`, calls `jccs_api.require(2)` and declares the clang-tidy
forms of plan 25 §6.3 with `NativeSuppression` (tool `clang-tidy`):

| Form                                                 | Scope                           | Names resolved through                                               |
|------------------------------------------------------|---------------------------------|----------------------------------------------------------------------|
| `// NOLINT(<checks>)`                                | line                            | The `names` table of the form, then rule codes and aliases (`ES.47`) |
| `// NOLINTNEXTLINE(<checks>)`                        | next physical line              | Same                                                                 |
| `// NOLINTBEGIN(<checks>)`, `// NOLINTEND(<checks>)` | block; the end repeats the list | Same                                                                 |

- The `names` table maps a clang-tidy check to a rule only when the check tests the statement of that rule
  (`cppcoreguidelines-avoid-goto` -> `CPPCORE-ES76`); it is not an alias table, so aliases stay exact (CPP-09).
- Bare `NOLINT`, `NOLINTNEXTLINE`, `NOLINTBEGIN` and glob lists (`NOLINT(google-*)`) are recognised and never
  honoured (plan 25 §6.4).
- Each project chooses the honoured tools with `[suppressions] native` (plan 25 §10.1); the presets of section 11.1
  set `policy = allow` and `native = all` from 1.2.0.

## 12. Errors and self-test

### 12.1 Errors

| Code        | Class              | Base (`jccs_api.errors`) | When                                                                                                              |
|-------------|--------------------|--------------------------|-------------------------------------------------------------------------------------------------------------------|
| `cpp:E0001` | `CppSettingsError` | `ConfigError`            | `project_name` gives an empty identifier after normalisation                                                      |
| `cpp:E0002` | `CppArgumentError` | `ConfigError`            | A rule argument combination a primitive cannot use (`style = any` with a `prefix`, a pattern placeholder unknown) |

Frontend bugs are not addon errors: a raise in a hook is `jccs/analysis-error` (plan 20 §6.3), printed with the
`issues` URL of the manifest.

### 12.2 Self-test cases (`jccs addons --test cpp`)

| Case               | Checks                                                                                          |
|--------------------|-------------------------------------------------------------------------------------------------|
| `tokens-lossless`  | Joining the tokens of an embedded hostile sample (raw strings, separators, UDLs) gives the text |
| `parser-recovery`  | A broken class followed by a valid function: one `error` node, the function still parsed        |
| `template-closing` | `a<b<c>>` gives two template ids and no `>>` operator                                           |
| `verifier-refuses` | An edit inside a raw string and a token change are refused; a reindent is accepted              |
| `settings-error`   | An invalid `project_name` raises `cpp:E0001`                                                    |

## 13. Tests

### 13.1 Suites

`addons/jccs-cpp/tests/`, JarTest only, layout of `addons/jccs-sample/tests/` (ADD-21: `make tests` runs it in its
own process).

| Group      | Test files                                                                 | Checks                                                                                             |
|------------|----------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------|
| `CONTRACT` | `JT_CONTRACT.py`                                                           | `addon_contract_suite(ADDON, samples)`: manifest, rules and examples, primitives, fixers, frontend |
| `UNITS`    | `JT_UNITS_CPP_Lexer`, `_Parser`, `_Hints`, `_Facts`, `_Index`, `_Verifier` | Every row of section 5.3 and 5.4, recovery, facts shape, include resolution, verifier              |
| `UNITS`    | `JT_UNITS_CPP_Primitives_<family>`                                         | Parameters, defaults, refusals, standard gating, per primitive family                              |
| `RUNS`     | `JT_RUNS_CPP_Core`, `JT_RUNS_CPP_Google`                                   | Preset run of a realistic project per set: expected findings and exit code; guideline-ID alias; `run_fix`: verifier and idempotence; corpus; cold run of the typical project under 3 s |
| `RUNS`     | `JT_RUNS_CPP_Mixed`                                                        | C and C++ in one project: `*.h` to C by default, to C++ with `[files]`; one report                 |

Rule examples: every rule has at least one `good` and one `bad` example (plan 03 §6.5); heuristic rules also have a
`good` example of the case the heuristic MUST NOT report (for example a class-type `T(x)` for `CPPGOOGLE-X3`).

### 13.2 Robustness corpus

| Corpus     | Content                                                                                                                                                  | Run by                                       |
|------------|----------------------------------------------------------------------------------------------------------------------------------------------------------|----------------------------------------------|
| Hostile    | Committed snippets: every row of section 5.3, unbalanced braces, broken templates, macros everywhere, CRLF, BOM, 10 000-level nesting, empty files       | `UNITS`                                      |
| Real-world | Open-source C++ projects pinned by commit in `scripts/corpus.py` (candidates: fmt, nlohmann/json, googletest, Catch2, SFML), downloaded, never committed | `make corpus` in the addon, not `make tests` |

`JT_real_world_corpus` (`UNITS` robustness group) is skipped with its reason: the corpus needs the network.

Real-world acceptance (CPP-23): no `jccs/analysis-error`; lossless on every file; at most 1 % of significant
tokens inside `error` nodes over the corpus; every remaining error region listed in the corpus report.

### 13.3 Performance

| Case (plan 09 §2 budgets)          | Target                            |
|------------------------------------|-----------------------------------|
| Typical: ~50 files, ~10k LOC, cold | under 3 s (C budget: 2 s)         |
| Medium: ~1k files, ~100k LOC, cold | under 15 s (C budget: 10 s)       |
| Warm run, no change                | same as C: results from the cache |

Measured on the real-world corpus by `scripts/corpus.py --bench`; per-rule time with `--super-verbose`.

## 14. Documentation

| Audience   | Pages                                                                                                                                                                                          |
|------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Users      | `addons/jccs-cpp/README.md` (install, enable, presets, `*.h`, settings); rule pages generated by `jccs_api.docs.generate_rule_pages` into `addons/jccs-cpp/docs/rules/core/` and `.../google/` |
| JCCS users | `docs/guides/addons.md`: the official addons and their install command                                                                                                                         |
| Developers | `addons/jccs-cpp/README.md` section for contributors: frontend design, how to add a rule to a set                                                                                              |
| Plans      | `devs/plans/README.md`: row for this plan and reading-order step (same change as the plan, README section 4)                                                                                   |

## 15. Delivery

| Milestone | Content                                                                                                                                                        | Depends on | User-visible     |
|-----------|----------------------------------------------------------------------------------------------------------------------------------------------------------------|------------|------------------|
| M0        | JCCS 3.0.0: `manual_review` and the generic primitives for every language, frontend settings (section 6)                                                       | -          | in JCCS          |
| M1        | Skeleton, manifest, file kinds, lexer, TOKENS layer, verifier; text and token rules (`CPPGOOGLE-L1`, `L2`, `L3`, `L8`, `L13`, `N1`, `H2`, `X11`, `X13`, `CPPCORE-NL11`) | -          | no (pre-release) |
| M2        | Parser, vocabulary, hints, facts, index; hostile and real-world corpora green                                                                                  | M1         | no               |
| M3        | Batch 1: naming, layout, source files and header files of both sets; safe fixers                                                                               | M2         | no               |
| M4        | Batch 2: classes, expressions, enumerations, scoping, other features of both sets; PROJECT primitives                                                          | M3         | no               |
| M5        | Unsafe fixers, presets, settings, errors, self-test                                                                                                            | M4         | no               |
| M6        | Manual review items, rule pages, README, CHANGELOG; release `jccs-cpp` 1.0.0                                                                                   | M0, M5     | yes              |
| M7        | JCCS 3.5.0: `NOLINT` forms of section 11.3, `jccs_api.require(2)`, presets with `[suppressions]`; release `jccs-cpp` 1.2.0                                     | M6         | yes              |

Each milestone leaves the addon suite and `make tests` green.

## 16. Decisions

| ID       | Topic                   | Decision                                                                                                                                                                                                                                                                    | Status      |
|----------|-------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------|
| `CPP-01` | Identity                | Distribution `jccs-cpp`, entry point and addon `cpp`, package `jccs_cpp`, language `cpp`, in `addons/jccs-cpp/`                                                                                                                                                             | implemented |
| `CPP-02` | Frontend technology     | Hand-written lossless lexer and error-tolerant recursive-descent parser in pure Python; no tree-sitter, no libclang                                                                                                                                                         | implemented |
| `CPP-03` | Code reuse              | Imports `jccs_api` only; reuses the design of the C frontend, not its code                                                                                                                                                                                                  | implemented |
| `CPP-04` | `*.h`                   | Claimed by `cpp:header`; vanilla C wins; the presets set `languages = cpp` and `[files] *.h = cpp:header`; no `init` prompt, no content sniffing                                                                                                                            | implemented |
| `CPP-05` | Standards               | The frontend reads `[addon:cpp] standard` and lexes C++11 to C++23 accordingly; primitives also gate rules on it                                                                                                                                                            | implemented |
| `CPP-06` | Preprocessor            | No expansion; directives first-class; unknown macros become opaque nodes; only project files are read                                                                                                                                                                       | implemented |
| `CPP-07` | Verifier                | Equal non-whitespace token stream, line-ending comments and directives kept, no new error node                                                                                                                                                                              | implemented |
| `CPP-08` | Rulesets of 1.0.0       | `core` (Core Guidelines, default, `CPPCORE-`) and `google` (Google C++ Style Guide, `CPPGOOGLE-`), each with its own folders                                                                                                                                                | implemented |
| `CPP-09` | Codes and aliases       | `core`: `CPPCORE-` + guideline ID (`B` suffix for a second rule of one guideline); `google`: chapter letter + number; a guideline ID or a tool code is an alias only when the rule checks exactly the same thing                                                            | implemented |
| `CPP-10` | No mixed conventions    | A ruleset holds only rules stated by its official guide, each citing the exact section in `[standard] ref`; users combine sets with `[rules] enable`; an Epitech set would be a third set                                                                                   | implemented |
| `CPP-11` | Primitives              | Vanilla generic primitives wherever they fit; `cpp:` primitives only for C++ concerns, parameterised and shared by both sets                                                                                                                                                | implemented |
| `CPP-12` | Severities              | `major` defects and build hazards, `minor` decidable rules, `info` heuristics, recommendations and review items                                                                                                                                                             | implemented |
| `CPP-13` | Presets                 | `cpp:core` and `cpp:google`, C++-only projects                                                                                                                                                                                                                              | implemented |
| `CPP-14` | Addon keys              | `[addon:cpp]` holds `standard` and `project_name` only; the rest are rule arguments                                                                                                                                                                                         | implemented |
| `CPP-15` | Epitech                 | No `epitech` ruleset until an official source exists; it would be a third, separate ruleset                                                                                                                                                                                 | implemented |
| `CPP-16` | Modules                 | Module declarations are opaque nodes; `*.cppm`, `*.ixx`, `*.mpp` not claimed                                                                                                                                                                                                | implemented |
| `CPP-17` | Fixers                  | Safe fixers change whitespace only and are verified; token-changing fixers are `unsafe`                                                                                                                                                                                     | implemented |
| `CPP-18` | JCCS prerequisites      | `manual_review`, the generic primitives and frontend settings work for every language in JCCS 3.0.0, before the addons                                                                                                                                                      | implemented |
| `CPP-19` | Default standard        | C++20 (`standard = 20`)                                                                                                                                                                                                                                                     | implemented |
| `CPP-20` | `core` naming defaults  | Types, concepts and type template parameters `upper_camel` (NL.17); every other name `snake_case` (NL.10); rule parameters change them                                                                                                                                      | implemented |
| `CPP-21` | Versions                | `jccs-cpp` 1.0.0, `api=1`, `jarbin-c-coding-style>=3.0,<4`; frontend `version` bumped on every analysis change                                                                                                                                                              | implemented |
| `CPP-22` | Guide snapshots         | `[standard] version` is the date the guide was read; both guides re-read before each minor release                                                                                                                                                                          | implemented |
| `CPP-23` | Robustness gate         | Real-world corpus: no analysis error, lossless, at most 1 % of significant tokens in error nodes                                                                                                                                                                            | accepted    |
| `CPP-24` | Scope of 1.0.0          | Every rule of both rulesets ships in 1.0.0: automatic, heuristic (review items) and manual                                                                                                                                                                                  | implemented |
| `CPP-25` | Inline suppression      | Designed by plan 25 (JCCS 3.5.0); 1.0.0 (`>=3.0,<4`) declares `comment_syntax` only; 1.2.0 (`>=3.5,<4`) declares the `NOLINT` forms, enabled per project                                                                                                                    | implemented |
| `CPP-26` | `CPPGOOGLE-H5` includes | Project includes are checked with the `quoted_project` form the guide states (deviation reported in phase 2)                                                                                                                                                                | implemented |
| `CPP-27` | `CPPGOOGLE-X7` checks   | The rule is split into checks of the statements of its guide section (deviation reported in phase 2)                                                                                                                                                                        | implemented |
| `CPP-28` | `CPPGOOGLE-X13`         | No Elvis operator (`?:` GNU extension) check: the guide does not state it                                                                                                                                                                                                   | implemented |
| `CPP-29` | `core` type style       | Type names default to `capitalized` (user decision, 2026-12-11), not `upper_camel`: NL.17 allows both; the naming rules take the style as an argument                                                                                                                       | implemented |
| `CPP-30` | Rule parameters         | Primitives gained parameters during phase 2 instead of new primitives (CPP-11); every parameter has a default equal to its guide and is documented in the rule pages                                                                                                        | implemented |
| `CPP-31` | Settings validation     | `validate_settings` of the manifest refuses an unknown `standard` and an empty `project_name` identifier with `cpp:E0001` and the key, so JCCS reports the key line (exit code 3)                                                                                           | implemented |
| `CPP-32` | Presets                 | Presets set only their ruleset, `languages = cpp`, `[files] *.h = cpp:header`, `standard = 20` and `fail_on`; never a rule argument, so conventions are not mixed                                                                                                           | implemented |
| `CPP-33` | Rule code prefixes      | Codes are `<LANGUAGE><RULESET>-`: `CPPCORE-` (was `CPP-`) and `CPPGOOGLE-` (was `GOOG-`), so codes never clash across languages and sets; guideline-ID aliases (`ES.47`) unchanged; plan decision IDs keep `CPP-NN`; manifest `docs_url` links `docs/rules/{set}/README.md` | implemented |

Decision IDs (`CPP-01`) keep the plan prefix; rule codes are `CPPCORE-` (`CPPCORE-ES47`) and `CPPGOOGLE-` (CPP-33).

## 17. Invariants and limits

INVARIANT: the addon imports `jccs_api` only (`check_manifest` of `jccs_api.testing`).
INVARIANT: joining the tokens of a file gives its decoded text back (`JT_UNITS_CPP_Lexer`, self-test
           `tokens-lossless`).
INVARIANT: the frontend never raises on bad input; unparseable regions are `error` nodes (`JT_UNITS_CPP_Parser`).
INVARIANT: the frontend output depends only on the files, the project hints and `[addon:cpp] standard` (CPP-05).
INVARIANT: a safe fix never changes a non-whitespace token, a raw string included (`JT_UNITS_CPP_Verifier`).
INVARIANT: a ruleset holds only rules stated by its official guide, and every rule cites the exact section of that
           guide in `[standard] ref` (every rule file of both sets has a `ref` on 2026-12-17; no test checks it yet).
INVARIANT: every rule code of `core` starts with `CPPCORE-` and every rule code of `google` with `CPPGOOGLE-` (SET-07).
LIMIT:     names from headers outside the project are unknown: declarations and casts that depend on them are
           decided by the heuristics of section 5.4.
LIMIT:     one `standard` applies to the whole project; files written for another standard are lexed with it.
LIMIT:     text rules (`CPPGOOGLE-L3`, `CPPGOOGLE-L13`) see lines inside raw strings; their safe fixes there are refused.
LIMIT:     overrides of base classes outside the project are not checked (`CPPCORE-C128`, `CPPGOOGLE-C4`).
LIMIT:     `*.h` files stay C unless the project maps them to C++ (`[files]` or `languages = cpp`).
TODO:      `scripts/corpus.py` and the real-world corpus gate (CPP-23); `JT_real_world_corpus` is skipped until then.
TODO:      a JarTest that every rule of `core` and `google` has a non-empty `[standard] ref`: `JT_RUNS_CPP_Core` and
           `JT_RUNS_CPP_Google` do not check it (`jccs-typescript` does, plan 27).

## 18. Open questions

None: decided on 2026-12-11 (hand-written frontend, C++20 by default, `core` naming defaults, every rule in 1.0.0,
exact aliases only, `*.h` through presets without an `init` prompt, no Epitech set without an official source, JCCS
prerequisites in 3.0.0, inline suppression in plan 25 with JCCS 3.5.0 and `NOLINT` forms in `jccs-cpp` 1.2.0).
