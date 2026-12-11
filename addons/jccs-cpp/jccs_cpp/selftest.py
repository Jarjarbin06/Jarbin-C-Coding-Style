"""
    Self-test of the C++ addon (plan 24, section 12.2): the cases `jccs addons --test cpp` runs as
    `addons/cpp/selftest/<id>`. They ship with the distribution (the `tests/` folder does not), so they check what an
    installed addon needs: a lossless lexer on the lexing traps, parser recovery, template closing, the verifier and the
    settings error.
"""
from typing import Any

from jccs_api.testing import SelfTestCase


__all__ = ["cases"]


# Embedded hostile sample: raw strings, digit separators, user-defined literals, `<::`, `<=>`, attributes, splices.
HOSTILE_SAMPLE: str = (
    "#include <map>\n"
    "#define TWICE(x) ((x) \\\n    * 2)\n"
    "[[nodiscard]] auto f() { return R\"sql(SELECT \")\";)sql\"s.size() + 1'000'000 + 0b1010'0101 + 12_km; }\n"
    "std::vector<::std::string> v{u8R\"(x)\", u\"y\"};\n"
    "auto c = a <=> b; // tail \\\n continued comment\n"
    "char d = 'x'_c; long double e = 0x1.8p3L; operator\"\"_km;\n"
)

# A broken class followed by a valid function.
RECOVERY_SAMPLE: str = "class Broken { void (; };\nint valid(int x) { return x + 1; }\n"


def _source(text: str, path: str = "sample.cpp") -> Any:
    """
        Source file of a sample text.

        Parameters
        ----------
        text : str
            The text.
        path : str
            Its relative path.

        Returns
        ----------
        Any
            The SourceFile.
    """
    from jccs_api.analysis import build_source_file

    return build_source_file(path, text.encode("utf-8"), kind="cpp:source", language="cpp")


def _tokens_lossless() -> None:
    """
        Joining the tokens of the hostile sample gives the text; the raw string is one token.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        AssertionError
            The lexer lost, moved or split text.
    """
    from jccs_cpp.lexer import tokenize

    tokens = tokenize(HOSTILE_SAMPLE)
    assert "".join(token.text for token in tokens) == HOSTILE_SAMPLE, "joining the tokens does not give the text back"
    assert all(HOSTILE_SAMPLE.startswith(token.text, token.offset) for token in tokens), "a token offset is wrong"
    texts: list[str] = [token.text for token in tokens]
    for expected in ('R"sql(SELECT ")";)sql"s', "1'000'000", "0b1010'0101", "12_km", "'x'_c", "<=>", 'u8R"(x)"'):
        assert expected in texts, f"{expected!r} is not one token"
    assert [token.text for token in tokens if token.text in ("<", "<:")][:1] == ["<"], "'<::' is not lexed as '<' then '::'"


def _parser_recovery() -> None:
    """
        A broken class followed by a valid function: one error node, the function still parsed.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        AssertionError
            The error hides the function, or no error is reported.
    """
    from jccs_cpp.frontend import CppFrontend

    unit = CppFrontend().analyse(_source(RECOVERY_SAMPLE), {})
    errors = [node for node in unit.tree.walk() if node.kind == "error"]
    functions = [node.name for node in unit.tree.walk() if node.kind == "function_definition"]
    assert len(errors) == 1, f"expected one error node, got {len(errors)}"
    assert functions == ["valid"], f"the valid function is not parsed: {functions}"


def _template_closing() -> None:
    """
        `a<b<c>> x;` gives two template ids and no `>>` operator.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        AssertionError
            The `>>` is read as a shift.
    """
    from jccs_cpp.frontend import CppFrontend

    unit = CppFrontend().analyse(_source("a<b<c>> x;\n"), {})
    templates = [node.fields.get("template") for node in unit.tree.walk() if node.kind == "template_id"]
    shifts = [node for node in unit.tree.walk() if node.kind == "binary" and node.fields.get("operator") == ">>"]
    assert templates == ["a", "b"], f"expected template ids a and b, got {templates}"
    assert not shifts, "'>>' is read as a shift"


def _verifier_refuses() -> None:
    """
        The verifier refuses an edit inside a raw string and a token change, and accepts a reindent.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        AssertionError
            A wrong decision.
    """
    from jccs_cpp.frontend import CppFrontend

    frontend: CppFrontend = CppFrontend()
    verifier = frontend.verifier()
    assert verifier is not None, "no verifier"
    before = frontend.analyse(_source('int f() {\n  return R"(a\tb)".size();\n}\n'), {})
    raw = frontend.analyse(_source('int f() {\n  return R"(a  b)".size();\n}\n'), {})
    token = frontend.analyse(_source('int f() {\n  return R"(a\tb)".length();\n}\n'), {})
    reindent = frontend.analyse(_source('int f() {\n    return R"(a\tb)".size();\n}\n'), {})
    assert verifier.same_program(before, raw) is not None, "an edit inside a raw string is accepted"
    assert verifier.same_program(before, token) is not None, "a token change is accepted"
    assert verifier.same_program(before, reindent) is None, "a reindent is refused"


def _settings_error() -> None:
    """
        An invalid `project_name` raises `cpp:E0001`; a valid one gives the `{PROJECT}` identifier.

        Returns
        ----------
        None
            Nothing.

        Raises
        ----------
        AssertionError
            The error is not raised, or has another code.
    """
    from jccs_cpp.errors import CppSettingsError
    from jccs_cpp.settings import project_identifier, standard_of

    assert project_identifier({"project_name": "my-lib"}, "root") == "MY_LIB", "project_name is not normalised"
    assert project_identifier({}, "my.project") == "MY_PROJECT", "the root name is not the default"
    assert standard_of({}) == 20 and standard_of({"standard": "17"}) == 17, "standard is not read"
    try:
        project_identifier({"project_name": "--"}, "root")
    except CppSettingsError as error:
        assert error.code == "cpp:E0001", f"unexpected code {error.code}"
        return
    raise AssertionError("project_name = '--' is accepted")


def cases() -> tuple[SelfTestCase, ...]:
    """
        Self-test cases of the addon (the manifest `selftest` reference).

        Returns
        ----------
        tuple[SelfTestCase, ...]
            The cases.
    """
    return (
        SelfTestCase("tokens-lossless", "The lexer keeps every character of a hostile sample, one token per literal.", _tokens_lossless),
        SelfTestCase("parser-recovery", "A broken class gives one error node and the next function is still parsed.", _parser_recovery),
        SelfTestCase("template-closing", "a<b<c>> gives two template ids and no >> operator.", _template_closing),
        SelfTestCase("verifier-refuses", "Edits in raw strings and token changes are refused; a reindent is accepted.", _verifier_refuses),
        SelfTestCase("settings-error", "An invalid project_name raises cpp:E0001.", _settings_error),
    )
