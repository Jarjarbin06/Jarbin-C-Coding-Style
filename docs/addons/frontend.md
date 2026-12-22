# Frontend

[Documentation](../README.md) › [Addon authors](README.md) › Frontend

Write the frontend of an addon language: the class that turns each file into a unit of tokens and an optional
syntax tree, describes what it produces, links the files of a project, and verifies the fixes. The examples come
from `jccs_sample/frontend.py` of the sample addon.

## Contents

- [What a frontend does](#what-a-frontend-does)
- [Declare the frontend](#declare-the-frontend)
- [Hooks](#hooks)
- [Settings of the addon](#settings-of-the-addon)
- [Project files](#project-files)
- [Units and tokens](#units-and-tokens)
- [Text-only languages](#text-only-languages)
- [Vocabulary](#vocabulary)
- [Layers](#layers)
- [Verify the fixes](#verify-the-fixes)
- [Syntax errors](#syntax-errors)
- [When a frontend raises](#when-a-frontend-raises)
- [Rules every frontend follows](#rules-every-frontend-follows)
- [See also](#see-also)

## What a frontend does

The `frontend` of a `Language` in the manifest names a subclass of `jccs_api.frontend.LanguageFrontend`. For each run,
**JCCS** creates one instance and calls it on the files of its language:

```mermaid
flowchart LR
    A[Files of the language] --> B[hints] --> C[analyse each file] --> D[facts] --> E[link] --> F[Rules]
    C --> F
    classDef step fill:#1f6feb,color:#ffffff,stroke:#1f6feb
    class A,B,C,D,E,F step
```

1. `hints` runs once over every file of the language, for a lexical pre-pass.
2. `analyse` turns one file into a unit; the primitives read it.
3. `facts` summarises a unit; `link` builds the cross-file index of the language from the facts of every file.
4. After a fix, the `verifier` compares the unit before and after the fix.

Only `analyse` is required. The other hooks have neutral defaults, so the frontend of a language without a parser is
a tokenizer and a few lines.

## Declare the frontend

```python
from jccs_api.analysis import SourceFile
from jccs_api.frontend import Health, LanguageFrontend, Verifier, Vocabulary
from jccs_api.primitives import Layer


class SampleFrontend(LanguageFrontend):
    name = "sample"
    version = "1"
    layers = frozenset({Layer.REPOSITORY, Layer.TEXT, Layer.TOKENS})
    vocabulary = Vocabulary(token_kinds=TOKEN_KINDS, trivia_kinds=TRIVIA_KINDS, contexts=frozenset({"comment", "string"}), aliases=TOKEN_ALIASES)

    def analyse(self, source: SourceFile, hints: Mapping[str, Any]) -> SampleUnit:
        return SampleUnit(source, tokenize(source.text))

    def verifier(self) -> Verifier | None:
        return SampleVerifier()
```

| Attribute       | Default                 | Meaning                                                                 |
|-----------------|-------------------------|-------------------------------------------------------------------------|
| `name`          | required                | Language name: the `name` of the `Language` of the manifest             |
| `version`       | `"1"`                   | Analysis version, part of every cache key                               |
| `layers`        | `REPOSITORY` and `TEXT` | [Layers](#layers) the frontend produces                                 |
| `vocabulary`    | empty `Vocabulary()`    | Token kinds, node kinds and contexts it produces                        |
| `settings`      | empty mapping           | The `[addon:<name>]` values of the project (read-only)                  |
| `project_files` | empty mapping           | Text of the [project files](#project-files) of the language (read-only) |

Increase `version` whenever the output of `analyse` changes: the cached results of the files of the language are
then computed again.

## Hooks

| Hook | Default | Returns |
|---|---|---|
| `hints(sources, cached)` | empty mapping | Data of a pre-pass over every file, given to each `analyse` |
| `analyse(source, hints)` | required | The unit of one file |
| `facts(unit)` | `None` | A JSON-serialisable summary of the unit |
| `link(facts, sources)` | empty `LanguageIndex` | The cross-file index, built from the facts by path |
| `dependency_digest(path, project)` | `""` | What else the results of a file depend on, as a digest |
| `verifier()` | `None` | The `Verifier` of the safe fixes |
| `syntax_errors(unit)` | `unit.errors`, else the `error` nodes | The regions of a unit that could not be parsed |

- **`hints`:** receives every file of the language and the pre-pass results already cached, by path. The C frontend
  collects the typedef names of the project here. Most languages keep the default.
- **`facts` and `link`:** facts are cached by the content of the file and the hints. `link` receives the facts of
  every file, by path. A primitive reads the index through `project_view(run).index(<language>)`.
- **`dependency_digest`:** when the findings of a file depend on other files, return a digest of them, so that the
  cache entry of the file changes with them.
- **`syntax_errors`:** see [Syntax errors](#syntax-errors); most frontends keep the default.

A frontend that indexes the words of every file of the language returns them as facts, then groups them by name:

```python
class LinkedFrontend(SampleFrontend):
    def facts(self, unit: SampleUnit) -> Any:
        return {"names": sorted({token.text for token in unit.tokens if token.kind == "word"})}

    def link(self, facts: Mapping[str, Any], sources: Mapping[str, SourceFile]) -> LanguageIndex:
        owners: dict[str, list[str]] = {}
        for path, summary in facts.items():
            for name in summary["names"]:
                owners.setdefault(name, []).append(path)
        return LanguageIndex(MappingProxyType(owners))
```

With `a.smp` holding `let x = 1` and `b.smp` holding `print x`, `project_view(run).index("sample").data["x"]` is
`['a.smp', 'b.smp']`.

## Settings of the addon

`self.settings` holds the typed values of the `[addon:<name>]` section of the project, for the keys the manifest
declares with `ConfigKey` (empty when the section is absent). Read them in `hints` and `analyse`, for example to
choose a language standard:

```python
class CppFrontend(LanguageFrontend):
    name = "cpp"

    def analyse(self, source: SourceFile, hints: Mapping[str, Any]) -> CppUnit:
        standard: int = int(self.settings.get("standard", 20))
        return CppUnit(source, tokenize(source.text, standard))
```

- **JCCS** gives each run its own configured copy (`with_settings`); the instance the addon registers never changes.
  Override `with_settings` and call `super()` to prepare something once from the values. Keep a class default:
  without values, `with_settings` returns the instance itself.

  ```python
  class SampleFrontend(LanguageFrontend):
      limit: int = 20

      def with_settings(self, settings: Mapping[str, Any]) -> Self:
          configured: Self = super().with_settings(settings)
          configured.limit = int(configured.settings.get("max_statements", 20))
          return configured
  ```
- The values are part of the cache key of every file of the language: changing `standard` analyses the files of the
  language again, and only them.
- The vanilla languages, C and Make, have no settings.
- To refuse a value when the configuration loads, rather than when a file is analysed, give the manifest a settings
  validator: see [Validate the settings](manifest.md#validate-the-settings).

## Project files

A frontend may need a small file of the project to resolve a setting, such as the `requires-python` of
`pyproject.toml`. Declare it in the `Language` of the manifest, never read the disk from the frontend:

```python
Language(
    name="sample",
    kinds={"source": ("*.smp",)},
    frontend=ref("jccs_sample.frontend:SampleFrontend"),
    project_files=("sample.toml",),
)
```

`self.project_files` then maps each declared file the project has to its text; a declared file the project does not
have is absent. Read it in `hints` and `analyse`:

```python
def hints(self, sources: Sequence[SourceFile], cached: Mapping[str, Any]) -> Mapping[str, Any]:
    text: str | None = self.project_files.get("sample.toml")
    return MappingProxyType({"case": read_case(text) if text is not None else "lower"})
```

- **JCCS** reads the declared files once per run, from the project root, for the languages the run checks. A path is
  relative to the root, without glob: `pyproject.toml`, `config/lang.toml`.
- Each file is a small UTF-8 text file. A file larger than 256 KiB, not valid UTF-8 or not a regular file stops the
  run with exit code `3`:

```text
jccs: error: sample.toml: Unreadable project file: it is not valid UTF-8.
hint: The frontend of an enabled addon reads this file (project_files of its language): make it a small UTF-8 text file.
```

- The text of the files is part of the cache key of every file of the language: changing `sample.toml` analyses the
  files of the language again, and only them.
- **JCCS** gives each run its own configured copy (`with_project_files`, after `with_settings`). Override it and call
  `super()` to prepare something once from the texts.
- A file the frontend cannot use is a configuration error: raise a `ConfigError` subclass of the addon with the
  `path` and `line` of the problem, from `hints` (see [When a frontend raises](#when-a-frontend-raises)).

## Units and tokens

A unit has three attributes: the `source` file, a lossless `tokens` sequence, and a `tree` (`None` without a parser).
Any object with these attributes works; the sample uses a frozen dataclass:

```python
@dataclass(frozen=True, slots=True)
class SampleUnit:
    source: SourceFile
    tokens: tuple[SampleToken, ...]
    tree: Any = None
```

Each token has the shape of `jccs_api.analysis.Token`:

| Attribute    | Meaning                                             |
|--------------|-----------------------------------------------------|
| `kind`       | Kind, a plain string (`keyword`, `comment`)         |
| `text`       | Exact text: joining every token gives the file back |
| `index`      | Position in the token stream                        |
| `offset`     | 0-based character offset of the first character     |
| `line`       | 1-based line of the first character                 |
| `column`     | 1-based column of the first character               |
| `end_line`   | 1-based line of the last character                  |
| `end_column` | 1-based column just after the last character        |

A syntax tree is made of nodes with the shape of `jccs_api.analysis.Node`: `kind`, `first` and `last` tokens,
`children`, `fields`, and the positions derived from the tokens. The `SourceFile` given to `analyse` carries the
`path`, the decoded `text`, its `lines`, the `language` and the qualified `kind` of the file (`sample:source`).

### Positional contexts

By default, the contexts of a node are the kinds of its ancestors that the vocabulary lists in `contexts`. A context
that depends on where the node sits, such as `condition` (the condition of an `if`, not its body) or
`type_annotation`, has no node kind of its own. Since 3.4.0, give the unit an optional `node_contexts` method that
returns the contexts of a node; **JCCS** adds them to those of the ancestor kinds whenever a check of the generic
primitives uses `where.context` or `where.not_context`:

```python
@dataclass(frozen=True, slots=True)
class SampleUnit:
    source: SourceFile
    tokens: tuple[SampleToken, ...]
    tree: Any = None

    def node_contexts(self, node: Any) -> frozenset[str]:
        return frozenset({"condition"}) if is_condition(node) else frozenset()
```

- List every context it returns in `Vocabulary.contexts`: a rule naming another one is refused when it loads.
- The method is optional and duck-typed: a unit without it keeps the contexts of the ancestor kinds.

## Text-only languages

A language that only needs lines returns a `jccs_api.frontend.TextUnit(source)`: the file, no token, no tree. Its
frontend keeps the default `layers`, `REPOSITORY` and `TEXT`, and the rules of the language use the text primitives
of **JCCS**, such as `line_metric` and `text_regex`. **JCCS** analyses Makefiles this way:

```python
from jccs_api.frontend import LanguageFrontend, TextUnit


class NotesFrontend(LanguageFrontend):
    name = "notes"

    def analyse(self, source: SourceFile, hints: Mapping[str, Any]) -> TextUnit:
        return TextUnit(source)
```

## Vocabulary

The `Vocabulary` lists the kinds the frontend produces. When `token_kinds` or `node_kinds` is set, the test kit checks
that every token and node of the sample units has a kind of the list.

| Field          | Meaning                                                              |
|----------------|----------------------------------------------------------------------|
| `token_kinds`  | Every token kind                                                     |
| `trivia_kinds` | Token kinds that carry no meaning: whitespace, newlines, comments    |
| `node_kinds`   | Every syntax node kind                                               |
| `contexts`     | Code contexts, such as `comment` and `string`                        |
| `aliases`      | Common kind -> the token or node kinds of the language it stands for |

`jccs_api.analysis.CommonTokenKind` and `CommonNodeKind` give the names most languages share. Use them for the kinds
that mean the same thing, and `aliases` to map a common kind to the kinds of the language: a node kind (`loop` to
several loop statements) or a token kind. The sample maps two token kinds:

```python
TOKEN_ALIASES: Mapping[str, frozenset[str]] = MappingProxyType({
    "identifier": frozenset({"word"}),
    "punctuator": frozenset({"symbol"}),
})
```

The rules of the language name kinds with the vocabulary: the targets and `where.node` of a check, `where.context`,
and the kinds given to the generic primitives (`kinds = punctuator`). **JCCS** refuses a name the vocabulary does not
know when the rule loads, and lists the names it knows:

```text
jccs: error: /home/user/project/.JCCS/rules/style/no_print.ini:12: Invalid value 'identifer' for 'kinds': must be one of: comment, identifier, keyword, newline, number, punctuator, string, symbol, whitespace, word.
```

`Vocabulary.node_kinds_of(name)` and `token_kinds_of(name)` give the kinds a name stands for, and the properties
`node_names` and `token_names` every name a rule may use. With the sample vocabulary:

```python
SampleFrontend.vocabulary.token_kinds_of("punctuator")  # frozenset({'symbol'})
SampleFrontend.vocabulary.node_names                    # frozenset(): the sample has no tree
```

## Layers

A layer is a level of analysis, from the cheapest to the most expensive. A primitive declares the highest layer it
needs, and the frontend declares the layers it produces.

| Layer        | Content                          |
|--------------|----------------------------------|
| `REPOSITORY` | File list, names and raw content |
| `TEXT`       | Decoded text and physical lines  |
| `TOKENS`     | Lossless token stream            |
| `SYNTAX`     | Syntax tree of each file         |
| `PROJECT`    | Cross-file facts                 |

Built-in primitives of the `REPOSITORY` and `TEXT` layers (`path_pattern`, `content_sniff`, `text_regex`,
`line_metric`) work on the files of every language. The generic built-in primitives (`manual_review`, `token_forbid`,
`node_forbid`, `node_metric`, `naming`) work on every language whose frontend provides the layer they need: a rule of
a tokens-only language may use `token_forbid` and `manual_review` on `file`, not `node_metric`. The other built-in
primitives read C only. See [Primitives and fixers](primitives-and-fixers.md#built-in-primitives-on-an-addon-language).

## Verify the fixes

`jccs check --fix` applies a fix to a file only when the frontend of its language has a verifier. The verifier
analyses the file before and after the fix and compares the two units:

```python
class SampleVerifier(Verifier):
    def same_program(self, before: Any, after: Any) -> str | None:
        return None if _meaning(before) == _meaning(after) else "the meaningful tokens changed"

    def health(self, unit: Any) -> Health:
        errors: int = sum(1 for token in unit.tokens if token.kind == "string" and (len(token.text) < 2 or not token.text.endswith("\"")))
        return Health(errors, len(statements(unit.tokens)))
```

| Method                        | Used for     | Returns                                                              |
|-------------------------------|--------------|----------------------------------------------------------------------|
| `same_program(before, after)` | Safe fixes   | `None` when the fix changed nothing but layout, else the reason      |
| `health(unit)`                | Unsafe fixes | `Health(errors, items)`: error nodes and top-level items of the unit |
| `structure(before, after)`    | Unsafe fixes | `None` when the file is still healthy; the default compares `health` |

- A safe fix must keep the program: `same_program` defines what that means for the language. The sample allows
  layout and keyword case to change, nothing else.
- For fixes that only change whitespace and line breaks, return the generic verifier of **JCCS** instead of writing
  one: `TokenVerifier(self.vocabulary)` accepts a fix when the tokens that are not trivia keep their kinds and texts,
  in order, and the comments keep their text up to whitespace; its `health` counts the nodes of the common kind
  `error` and the top-level items of the tree.

```python
from jccs_api.frontend import LanguageFrontend, TokenVerifier, Verifier


class LayoutOnlyFrontend(LanguageFrontend):
    name = "sample"
    vocabulary = VOCABULARY

    def verifier(self) -> Verifier | None:
        return TokenVerifier(self.vocabulary)
```

- When the verifier refuses a fix, the file keeps its content and the fix is reported as rejected.
- Without a verifier, a rule of the language with `fix = safe` is refused when it loads. On a copy of the sample
  whose `verifier` returns `None`:

  ```text
  jccs: error: /home/user/addons/jccs-sample/jccs_sample/rulesets/sample/style/keyword_case.ini:20: Check 'case' has fix = safe, but language sample has no fix verifier.
  hint: Use fix = unsafe: safe fixes need a verifier of the language.
  ```

See [Safe fixes](../concepts/safe-fixes.md) for how **JCCS** applies and verifies fixes.

## Syntax errors

When a unit has regions its frontend could not parse, **JCCS** reports the file once as `jccs/syntax-error`, as for C:
an `info` item at the first region, whose message counts the regions, and the checks that need the tree skip them.
On a copy of the sample that declares the `SYNTAX` layer and reports each `@` as a region, with a project rule using
`node_metric`:

```bash
jccs check --min-severity info
```

```text
b.smp:1:9: info [jccs/syntax-error] 2 region(s) could not be parsed; syntax checks skip them
```

- The item appears only when a rule of the file's language needs the `SYNTAX` layer or more: a run of text and token
  rules never reports it, and a syntax rule of another language does not report it for this one.
- `syntax_errors(unit)` gives the regions, each with `line`, `column`, `end_line` and `end_column`. The default
  returns `unit.errors` when the unit has that attribute, else the nodes of the tree whose kind the common kind
  `error` stands for (`Vocabulary.aliases`), in file order. Override it only when the regions live elsewhere.
- A tokens-only language never gets the item: its rules cannot use a primitive that needs the `SYNTAX` layer.

## When a frontend raises

A frontend that raises in `hints` or `analyse` is a bug of the addon. **JCCS** does not stop: the file gets one
`jccs/analysis-error` diagnostic that names the language, the addon, its version and its `issues` address, no rule
checks that file, and the other files are checked. The run exits with `1`, and its results are not cached:

```text
broken.smp:1:1: fatal [jccs/analysis-error] the sample frontend (addon sample 0.1.0) raised on this file, so its checks were skipped: RuntimeError: cannot tokenize this file; report it at https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/issues
```

```text
Result: ERROR (1 file(s) could not be analysed)
```

An exception in `hints` fails every file of the language. **JCCS** analyses a file only when a check needs its tokens
or its tree: a file checked by text rules only never reaches `analyse`. `jccs explain jccs/analysis-error` explains
the code; see [Troubleshooting](../troubleshooting.md#a-frontend-raised-on-a-file).

A `ConfigError` subclass raised by `hints`, `with_settings` or `with_project_files` is not a bug: it reports a
setting or a [project file](#project-files) the frontend cannot use. The run stops with exit code `3` and the message
of the error, located by its `path` and `line`:

```text
jccs: error: sample.toml:2: Invalid line 'keyword_case: lower'.
hint: Write keyword_case = upper or keyword_case = lower in sample.toml.
```

Validate the `[addon:<name>]` values with the [settings validator](manifest.md#validate-the-settings) of the manifest
instead: it refuses them when the configuration loads, with the line of the key.

## Rules every frontend follows

- **Never raise.** `analyse` gets broken, truncated and binary input too; it returns a unit with error nodes instead.
- **Lossless.** Joining the text of the tokens gives the decoded text of the file back, and the positions match.
- **Pure and deterministic.** The same input gives the same unit; no I/O outside the given sources and
  [project files](#project-files), no global state.
- **Declared.** Every token kind is in the vocabulary, and facts survive a round trip through JSON.

`jccs_api.testing.check_frontend` checks each of these on sample files, broken copies included: see
[Test an addon](testing.md#check-the-contract).

## See also

- [Primitives and fixers](primitives-and-fixers.md): read the units in checks and fixes
- [Manifest](manifest.md#language): declare the language and its file kinds
- [Test an addon](testing.md): check the frontend contract on sample files
- [`jccs_api.frontend`](../reference/api/frontend.md): the generated reference of the frontend interface
