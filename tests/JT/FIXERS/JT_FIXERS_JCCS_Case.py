from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_api.naming import CASE_STYLES, KNOWN_ACRONYMS, NameParts, convert_case, is_reserved_name, split_name, split_words
from tests.JT.helpers import suite_exit_code


# Names of every style written by the converter, as (style, name): each one converts to every other style and back.
ROUND_TRIP_NAMES: tuple[tuple[str, str], ...] = (
    ("snake_case", "max_buffer_size"),
    ("upper_snake", "MAX_BUFFER_SIZE"),
    ("upper_camel", "MaxBufferSize"),
    ("lower_camel", "maxBufferSize"),
    ("k_camel", "kMaxBufferSize"),
    ("cap_words", "MaxBufferSize"),
    ("snake_case", "vec2_d"),
    ("lower_camel", "utf8Decoder"),
    ("snake_case", "x"),
)

# Styles whose conversion loses nothing (`capitalized` keeps the rest of the name as written).
LOSSLESS_STYLES: tuple[str, ...] = tuple(style for style in CASE_STYLES if style != "capitalized")


def JT_case_split_words() -> None:
    """
        Word splitting: separators, case changes, capitals before a capitalised word, known acronym runs, digits with
        the word before them, affixes kept apart.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(split_words("max_buffer_size"), ("max", "buffer", "size"), "snake_case")
    Assertion.eq(split_words("maxBufferSize"), ("max", "Buffer", "Size"), "lowerCamel")
    Assertion.eq(split_words("HTTPServer"), ("HTTP", "Server"), "capitals before a capitalised word")
    Assertion.eq(split_words("loadHTTPURL"), ("load", "HTTP", "URL"), "a run of known acronyms is cut")
    Assertion.eq(split_words("parseABCD"), ("parse", "ABCD"), "an unknown run stays one word")
    Assertion.eq(split_words("userID"), ("user", "ID"), "ID")
    Assertion.eq(split_words("utf8Decoder"), ("utf8", "Decoder"), "digits stay with the word before")
    Assertion.eq(split_words("Vec2D"), ("Vec2", "D"), "a capital after digits starts a word")
    Assertion.eq(split_words("x86_64"), ("x86", "64"), "a digit word after a separator")
    Assertion.eq(split_words("foo$bar"), ("foo", "bar"), "`$` separates words")
    Assertion.eq(split_words("MAX_HTTPURL"), ("MAX", "HTTPURL"), "an all-capitals name is never cut into acronyms")
    Assertion.eq(split_name("__init__"), NameParts("__", ("init",), "__", (False,)), "dunder affixes")
    Assertion.eq(split_name("$el"), NameParts("$", ("el",), "", (False,)), "`$` prefix")
    Assertion.eq(split_name("loadHTTPURL"), NameParts("", ("load", "HTTP", "URL"), "", (False, True, True)), "acronym flags")
    Assertion.eq(split_name("MAX_SIZE"), NameParts("", ("MAX", "SIZE"), "", (False, False)), "no acronym in an all-capitals name")
    Assertion.eq(split_name("_"), NameParts("_", (), "", ()), "only affixes")
    Assertion.eq((split_name("café"), split_name("2fast"), split_name("a-b"), split_name("")), (None, None, None, None), "not an ASCII identifier")
    Assertion.eq(split_words("café"), (), "no words for a refused name")
    Assertion.eq(split_words("parseABCD", frozenset({"AB", "CD"})), ("parse", "AB", "CD"), "acronyms given by the caller")
    Assertion("HTTP" in KNOWN_ACRONYMS and "URL" in KNOWN_ACRONYMS, "known acronyms")


def JT_case_convert_styles() -> None:
    """
        Conversion to each style, acronyms as words in camel styles (`loadHTTPURL` -> `loadHttpUrl`) and kept upper
        in `cap_words`.

        Returns
        ----------
        None
            Nothing.
    """
    expected: dict[str, str] = {
        "snake_case": "load_http_url", "upper_snake": "LOAD_HTTP_URL", "upper_camel": "LoadHttpUrl", "lower_camel": "loadHttpUrl",
        "k_camel": "kLoadHttpUrl", "capitalized": "LoadHTTPURL", "cap_words": "LoadHTTPURL",
    }
    for style in CASE_STYLES:
        Assertion.eq(convert_case("loadHTTPURL", style), expected[style], f"loadHTTPURL in {style}")
    Assertion.eq(convert_case("http_server_error", "cap_words"), "HttpServerError", "cap_words of lower-case words")
    Assertion.eq(convert_case("HTTPServer_error", "cap_words"), "HTTPServerError", "cap_words keeps acronyms")
    Assertion.eq(convert_case("MAX_VALUE", "lower_camel"), "maxValue", "from upper_snake")
    Assertion.eq(convert_case("getX", "snake_case"), "get_x", "one-letter word")
    Assertion.eq(convert_case("my_map", "capitalized"), "My_map", "capitalized keeps the rest")
    Assertion.eq(convert_case("coolType", "capitalized"), "CoolType", "capitalized of a lowerCamel name")
    Assertion.eq(convert_case("kMaxValue", "upper_snake"), "MAX_VALUE", "the k of kCamelCase is dropped")
    Assertion.eq(convert_case("kMaxValue", "k_camel"), "kMaxValue", "kCamelCase is not prefixed twice")
    Assertion.eq(convert_case("max_value", "snake_case"), "max_value", "already in the style")
    try:
        convert_case("name", "kebab")
        Assertion(False, "an unknown style must raise")
    except ValueError as error:
        Assertion("kebab" in str(error), "the message names the style")


def JT_case_affixes() -> None:
    """
        Kept affixes (`_private`, `class_`, `$el`), required prefixes and suffixes added once (`_t`, `Error`), or the
        affixes dropped.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(convert_case("_private_thing", "lower_camel"), "_privateThing", "leading underscore kept")
    Assertion.eq(convert_case("class_", "upper_camel"), "Class_", "trailing underscore kept")
    Assertion.eq(convert_case("$elementList", "snake_case"), "$element_list", "`$` prefix kept")
    Assertion.eq(convert_case("_private_thing", "lower_camel", keep_affixes=False), "privateThing", "affixes dropped")
    Assertion.eq(convert_case("my_type", "snake_case", suffix="_t"), "my_type_t", "suffix added")
    Assertion.eq(convert_case("my_type_t", "snake_case", suffix="_t"), "my_type_t", "suffix not added twice")
    Assertion.eq(convert_case("BadThing", "cap_words", suffix="Error"), "BadThingError", "Error suffix")
    Assertion.eq(convert_case("bad_thing_error", "upper_camel", suffix="Error"), "BadThingError", "Error suffix already there")
    Assertion.eq(convert_case("size", "snake_case", suffix="_"), "size_", "trailing underscore required")
    Assertion.eq(convert_case("size_", "snake_case", suffix="_"), "size_", "trailing underscore kept once")
    Assertion.eq(convert_case("value", "lower_camel", prefix="m"), "mvalue", "prefix added as text")
    Assertion.eq(convert_case("Value", "upper_camel", prefix="k"), "kValue", "prefix added")


def JT_case_refusals() -> None:
    """
        The converter refuses (None) a name it cannot split, a result that does not split back into the same words, and
        a reserved form unless the caller allows it.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(convert_case("x86_64", "lower_camel"), None, "two digit runs would merge")
    Assertion.eq(convert_case("x86_64", "upper_camel"), None, "two digit runs would merge (UpperCamel)")
    Assertion.eq(convert_case("x86_64", "snake_case"), "x86_64", "snake_case keeps the separator")
    Assertion.eq(convert_case("parse_abc_def", "cap_words"), "ParseAbcDef", "lower-case words are not acronyms")
    Assertion.eq(convert_case("parseABC_DEF", "cap_words"), None, "two unknown acronyms would merge")
    Assertion.eq(convert_case("café", "snake_case"), None, "not an ASCII identifier")
    Assertion.eq(convert_case("_", "snake_case"), None, "no word")
    Assertion.eq(convert_case("_foo", "upper_camel"), None, "_Foo is reserved")
    Assertion.eq(convert_case("__foo", "snake_case"), None, "__foo is reserved")
    Assertion.eq(convert_case("_foo", "upper_camel", allow_reserved=True), "_Foo", "reserved form allowed")
    Assertion.eq(convert_case("__init__", "snake_case", allow_reserved=True), "__init__", "dunder allowed")
    Assertion(is_reserved_name("_X") and is_reserved_name("__x") and is_reserved_name("__"), "reserved forms")
    Assertion(not is_reserved_name("_x") and not is_reserved_name("x__y") and not is_reserved_name("X_"), "not reserved")


def JT_case_round_trips() -> None:
    """
        Every lossless style converts to every other one and back to the original name.

        Returns
        ----------
        None
            Nothing.
    """
    for source_style, name in ROUND_TRIP_NAMES:
        for style in LOSSLESS_STYLES:
            converted: str | None = convert_case(name, style)
            Assertion(converted is not None, f"{name} in {style}")
            back: str | None = convert_case(converted or "", source_style)
            Assertion.eq(back, name, f"{name} -> {style} ({converted}) -> {source_style}")
            Assertion.eq(convert_case(converted or "", style), converted, f"{converted} is stable in {style}")


def JT_case_idempotent_on_acronyms() -> None:
    """
        Acronym names: a camel-case result is stable, and its snake_case form gives it back.

        Returns
        ----------
        None
            Nothing.
    """
    for name in ("loadHTTPURL", "parseJSONFile", "userID", "XMLHttpRequest", "getIOStream"):
        camel: str | None = convert_case(name, "lower_camel")
        Assertion(camel is not None, f"{name} converts")
        Assertion.eq(convert_case(camel or "", "lower_camel"), camel, f"{camel} is stable")
        Assertion.eq(convert_case(convert_case(name, "snake_case") or "", "lower_camel"), camel, f"{name} through snake_case")
    Assertion.eq(convert_case("XMLHttpRequest", "lower_camel"), "xmlHttpRequest", "leading acronym")
    Assertion.eq(convert_case("getIOStream", "snake_case"), "get_io_stream", "IO before a word")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the name-case converter (sources/fixers/case.py, jccs_api.naming, plan 28 C7).
JTT_JCCS_FIXERS_Case: JarTest = JarTest()
JTT_JCCS_FIXERS_Case.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_FIXERS_Case.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_FIXERS_Case))
