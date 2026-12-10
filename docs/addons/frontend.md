# Frontend

[Documentation](../README.md) › [Addon authors](README.md) › Frontend

Write the frontend of an addon language: the class that turns each file into a unit of tokens and an optional
syntax tree, describes what it produces, links the files of a project, and verifies the fixes. The examples come
from `jccs_sample/frontend.py` of the sample addon.

## Contents

- [What a frontend does](#what-a-frontend-does)
- [Declare the frontend](#declare-the-frontend)
- [Hooks](#hooks)
- [Units and tokens](#units-and-tokens)
- [Text-only languages](#text-only-languages)
- [Vocabulary](#vocabulary)
- [Layers](#layers)
- [Verify the fixes](#verify-the-fixes)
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
    vocabulary = Vocabulary(token_kinds=TOKEN_KINDS, trivia_kinds=TRIVIA_KINDS, contexts=frozenset({"comment", "string"}))

    def analyse(self, source: SourceFile, hints: Mapping[str, Any]) -> SampleUnit:
        return SampleUnit(source, tokenize(source.text))

    def verifier(self) -> Verifier | None:
        return SampleVerifier()
```

| Attribute    | Default                 | Meaning                                                     |
|--------------|-------------------------|-------------------------------------------------------------|
| `name`       | required                | Language name: the `name` of the `Language` of the manifest |
| `version`    | `"1"`                   | Analysis version, part of every cache key                   |
| `layers`     | `REPOSITORY` and `TEXT` | [Layers](#layers) the frontend produces                     |
| `vocabulary` | empty `Vocabulary()`    | Token kinds, node kinds and contexts it produces            |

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

- **`hints`:** receives every file of the language and the pre-pass results already cached, by path. The C frontend
  collects the typedef names of the project here. Most languages keep the default.
- **`facts` and `link`:** facts are cached by the content of the file and the hints. `link` receives the facts of
  every file, by path. A primitive reads the index through `project_view(run).index(<language>)`.
- **`dependency_digest`:** when the findings of a file depend on other files, return a digest of them, so that the
  cache entry of the file changes with them.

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

## Text-only languages

A language that only needs lines returns a `jccs_api.frontend.TextUnit(source)`: the file, no token, no tree. Its
frontend keeps the default `layers`, `REPOSITORY` and `TEXT`, and the rules of the language use the text primitives
of **JCCS**, such as `line_metric` and `text_regex`. **JCCS** analyses Makefiles this way.

## Vocabulary

The `Vocabulary` lists the kinds the frontend produces. When `token_kinds` or `node_kinds` is set, the test kit checks
that every token and node of the sample units has a kind of the list.

| Field          | Meaning                                                           |
|----------------|-------------------------------------------------------------------|
| `token_kinds`  | Every token kind                                                  |
| `trivia_kinds` | Token kinds that carry no meaning: whitespace, newlines, comments |
| `node_kinds`   | Every syntax node kind                                            |
| `contexts`     | Code contexts, such as `comment` and `string`                     |
| `aliases`      | Common kind -> the kinds of the language it stands for            |

`jccs_api.analysis.CommonTokenKind` and `CommonNodeKind` give the names most languages share. Use them for the kinds
that mean the same thing, and `aliases` to map a common kind (`loop`) to several kinds of the language.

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
`line_metric`) work on the files of every language. The other built-in primitives read C only: the rules of an addon
language that need tokens or a tree use the primitives of the addon. See
[Primitives and fixers](primitives-and-fixers.md).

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
- When the verifier refuses a fix, the file keeps its content and the fix is reported as rejected.
- Without a verifier, a rule of the language with `fix = safe` is refused when it loads:
  `Check 'forbidden_word' has fix = safe, but language make has no fix verifier.`

See [Safe fixes](../concepts/safe-fixes.md) for how **JCCS** applies and verifies fixes.

## Rules every frontend follows

- **Never raise.** `analyse` gets broken, truncated and binary input too; it returns a unit with error nodes instead.
- **Lossless.** Joining the text of the tokens gives the decoded text of the file back, and the positions match.
- **Pure and deterministic.** The same input gives the same unit; no I/O outside the given sources, no global state.
- **Declared.** Every token kind is in the vocabulary, and facts survive a round trip through JSON.

`jccs_api.testing.check_frontend` checks each of these on sample files, broken copies included: see
[Test an addon](testing.md#check-the-contract).

## See also

- [Primitives and fixers](primitives-and-fixers.md): read the units in checks and fixes
- [Manifest](manifest.md#language): declare the language and its file kinds
- [Test an addon](testing.md): check the frontend contract on sample files
- [`jccs_api.frontend`](../reference/api/frontend.md): the generated reference of the frontend interface
