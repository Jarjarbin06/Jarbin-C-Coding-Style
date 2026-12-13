"""
    Self-test of the TypeScript addon (plan 27, section 12.2): the cases `jccs addons --test typescript` runs as
    `addons/typescript/selftest/<id>`. They ship with the distribution (the `tests/` folder does not), so they check
    what an installed addon needs: a lossless lexer on the lexing traps, regular expressions against divisions,
    automatic semicolon insertion, parser recovery, type arguments in expressions, the safe-fix verifier and the settings
    error.
"""
from typing import Any

from jccs_api.testing import SelfTestCase


__all__ = ["cases"]


# Embedded hostile sample: regular expressions, nested templates, JSX, `>>` in types, contextual keywords.
HOSTILE_SAMPLE: str = (
    "const re = /[/\\]]+\\/(?<x>a)/giu, half = total / 2 / count;\n"
    "const nested = `a${`b${c}d${`e${f}`}`}g`;\n"
    "let map: Map<string, Set<Array<number>>> = new Map<string, Set<Array<number>>>();\n"
    "x >>>= 2; y = a >> b >= c;\n"
    "const view = <div className=\"a\\\" b={x > 1 ? 'y' : \"z\"}>{items.map((i) => <span key={i}>{i}</span>)} text's</div>;\n"
    "type T = `id-${number}`; declare let async: any; let of = 1, type = 2, readonly = 3;\n"
)

# A broken class member followed by a valid function.
RECOVERY_SAMPLE: str = "class Broken {\n  method(: void {}\n}\nfunction valid(x: number) {\n  return x + 1;\n}\n"


def _analyse(text: str, path: str = "sample.ts") -> Any:
    """
        Unit of a sample text, with the kind its extension gives.

        Parameters
        ----------
        text : str
            The text.
        path : str
            Its relative path (`*.tsx` is `typescript:tsx`).

        Returns
        ----------
        Any
            The TypeScriptUnit.
    """
    from jccs_api.analysis import build_source_file
    from jccs_typescript.frontend import TypeScriptFrontend

    kind: str = "typescript:tsx" if path.endswith(".tsx") else "typescript:source"
    source: Any = build_source_file(path, text.encode("utf-8"), kind=kind, language="typescript")
    return TypeScriptFrontend().analyse(source, {})


def _tokens_lossless() -> None:
    """
        Joining the tokens of the hostile sample gives the text; each regular expression, template part and JSX text
        is one token, and the `>>` of the types stays two tokens.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        AssertionError
            The lexer lost, moved or split text.
    """
    unit: Any = _analyse(HOSTILE_SAMPLE, "sample.tsx")
    assert "".join(token.text for token in unit.tokens) == HOSTILE_SAMPLE, "joining the tokens does not give the text back"
    assert all(HOSTILE_SAMPLE.startswith(token.text, token.offset) for token in unit.tokens), "a token offset is wrong"
    assert not unit.errors, f"the hostile sample has error nodes: {[node.fields.get('reason') for node in unit.errors]}"
    texts: list[str] = [token.text for token in unit.tokens]
    for expected in ("/[/\\]]+\\/(?<x>a)/giu", "`a${", "`b${", "}d${", "`e${", "}`", "}g`", ">>>=", ">>", ">=", '"a\\"', " text's"):
        assert expected in texts, f"{expected!r} is not one token"
    assert texts.count(">>") == 1, "a '>' closing type arguments is joined with the next one"


def _regex_or_division() -> None:
    """
        `a / b / c` gives two divisions; `x = /b/g` and `if (x) /re/.test(y)` give one `regex` token each.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        AssertionError
            A slash is read the wrong way.
    """
    division: Any = _analyse("a / b / c;\n")
    assert [token.kind for token in division.tokens if token.text == "/"] == ["punctuator", "punctuator"], "a / b / c is not two divisions"
    for text, expected in (("x = /b/g;\n", "/b/g"), ("if (x) /re/.test(y);\n", "/re/")):
        unit: Any = _analyse(text)
        regexes: list[str] = [token.text for token in unit.tokens if token.kind == "regex"]
        assert regexes == [expected], f"{text!r}: expected one regex {expected!r}, got {regexes}"
        assert not unit.errors, f"{text!r} has error nodes"


def _asi() -> None:
    """
        `return` then a line break then `x` gives a `return` without argument and an expression statement; `a` then a
        line break then `(b)` is one call.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        AssertionError
            Semicolon insertion is wrong.
    """
    unit: Any = _analyse("function f() {\n  return\n  x\n}\n")
    returns: list[Any] = [node for node in unit.tree.walk() if node.kind == "return"]
    assert len(returns) == 1 and returns[0].fields.get("argument") is None, "return takes the value of the next line"
    assert returns[0].fields.get("terminator") == "asi_newline", "the return is not ended by ASI at the line break"
    assert [node.kind for node in unit.tree.walk() if node.kind == "expression_statement"] == ["expression_statement"], "x is not a statement"
    call: Any = _analyse("a\n(b)\n")
    statements: list[Any] = [node for node in call.tree.children if node.kind == "expression_statement"]
    assert len(statements) == 1 and statements[0].children[0].kind == "call", "a then (b) on the next line is not one call"


def _parser_recovery() -> None:
    """
        A broken class member followed by a valid function: one `error` node, the function still parsed.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        AssertionError
            The error hides the function, or no error is reported.
    """
    unit: Any = _analyse(RECOVERY_SAMPLE)
    errors: list[Any] = [node for node in unit.tree.walk() if node.kind == "error"]
    functions: list[Any] = [node.name for node in unit.tree.walk() if node.kind == "function_declaration"]
    assert len(errors) == 1, f"expected one error node, got {len(errors)}"
    assert functions == ["valid"], f"the valid function is not parsed: {functions}"
    assert unit.confidence == "partial", "the unit is not partial"


def _type_arguments() -> None:
    """
        `f<T>(x)` is a call with type arguments; `a < b > c` and `a < b + 1 > (c)` are two comparisons.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        AssertionError
            A wrong decision.
    """
    call: Any = _analyse("f<T>(x);\n")
    calls: list[Any] = [node for node in call.tree.walk() if node.kind == "call"]
    assert len(calls) == 1 and len(calls[0].fields.get("type_arguments", ())) == 1, "f<T>(x) is not a call with one type argument"
    for text in ("a < b > c;\n", "a < b + 1 > (c);\n"):
        unit: Any = _analyse(text)
        operators: list[str] = [node.fields.get("operator") for node in unit.tree.walk() if node.kind == "binary" and node.fields.get("operator") in ("<", ">")]
        assert sorted(operators) == ["<", ">"], f"{text!r}: expected two comparisons, got {operators}"


def _verifier_refuses() -> None:
    """
        The verifier refuses a whitespace edit that changes ASI, an edit inside JSX text and a token change, and accepts
        a reindent and a requote.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        AssertionError
            A wrong verdict.
    """
    from jccs_typescript.verifier import TypeScriptVerifier

    verifier: TypeScriptVerifier = TypeScriptVerifier()
    refused: tuple[tuple[str, str, str], ...] = (
        ("function f() {\n  return x;\n}\n", "function f() {\n  return\n  x;\n}\n", "a line break after return"),
        ("const v = <p>\n  hi</p>;\n", "const v = <p>\n    hi</p>;\n", "an edit inside JSX text"),
        ("const n = a + b;\n", "const n = a - b;\n", "a token change"),
    )
    for before, after, label in refused:
        path: str = "sample.tsx" if "<p>" in before else "sample.ts"
        assert verifier.same_program(_analyse(before, path), _analyse(after, path)) is not None, f"{label} is accepted"
    accepted: tuple[tuple[str, str, str], ...] = (
        ("if (a) {\n  b();\n}\n", "if (a) {\n    b();\n}\n", "a reindent"),
        ("const s = \"it\";\n", "const s = 'it';\n", "a requote"),
    )
    for before, after, label in accepted:
        reason: str | None = verifier.same_program(_analyse(before), _analyse(after))
        assert reason is None, f"{label} is refused: {reason}"


def _settings_error() -> None:
    """
        A `tsconfig` path outside the project raises `typescript:E0001`; the defaults are accepted.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        AssertionError
            The error is not raised, or has another code.
    """
    from jccs_typescript.errors import TypeScriptSettingsError, validate_settings

    validate_settings({})
    for values in ({"tsconfig": "../outside/tsconfig.json"}, {"tsconfig": "/etc/tsconfig.json"}, {"test_files": ("src/[ab.ts",)}):
        try:
            validate_settings(values)
        except TypeScriptSettingsError as error:
            assert error.code == "typescript:E0001", f"unexpected code {error.code}"
            continue
        raise AssertionError(f"{values} is accepted")


def cases() -> tuple[SelfTestCase, ...]:
    """
        Self-test cases of the addon (the manifest `selftest` reference).

        Returns
        ----------
        tuple[SelfTestCase, ...]
            The cases.
    """
    return (
        SelfTestCase("tokens-lossless", "The tokens of a hostile sample (regexes, nested templates, JSX, >> in types) give the text back.", _tokens_lossless),
        SelfTestCase("regex-or-division", "a / b / c gives two divisions; x = /b/g and if (x) /re/.test(y) give one regex each.", _regex_or_division),
        SelfTestCase("asi", "return then a line break ends the return; a then (b) on the next line is one call.", _asi),
        SelfTestCase("parser-recovery", "A broken class member gives one error node and the next function is still parsed.", _parser_recovery),
        SelfTestCase("type-arguments", "f<T>(x) is a call with type arguments; a < b > c is two comparisons.", _type_arguments),
        SelfTestCase("verifier-refuses", "An edit changing ASI, JSX text or a token is refused; a reindent and a requote are accepted.", _verifier_refuses),
        SelfTestCase("settings-error", "A tsconfig path outside the project raises typescript:E0001.", _settings_error),
    )
