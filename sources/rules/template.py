from dataclasses import dataclass

from sources.constants import GLOB_STRENGTH, NAME_STRENGTH, RULE_SCHEMA_VERSION, RULE_SKELETON
from sources.languages.kinds import VANILLA_KIND_REGISTRY, KindRegistry


# Examples of the skeleton: one good and one bad file of the language of the rule (EXAMPLE_FILES).
EXAMPLES_SKELETON: str = """\
[example:good_1]
# good | bad
kind = good
description = Code without the forbidden word.
# For bad examples: one "<path>:<line>:<column>:<check_id>" per line.
expect =

[example:good_1:file:{good_file}]
# Inline content, one "|" line per source line.
code =
{good_code}
# Or: path of a byte-exact fixture, relative to this .ini file.
fixture =
# Whether a final "\\n" is appended to inline code.
final_newline = true

[example:bad_1]
kind = bad
description = The forbidden word in a comment.
expect =
    {bad_expect}

[example:bad_1:file:{bad_file}]
code =
{bad_code}
fixture =
final_newline = true
"""


@dataclass(frozen=True, slots=True)
class SkeletonExamples:
    """
        Example files of the skeleton for one language.
        (dataclass)

        Attributes
        ----------
        good_file : str
            Name of the file of the good example.
        good_lines : tuple[str, ...]
            Its lines, as written after "|" (escapes allowed).
        bad_file : str
            Name of the file of the bad example.
        bad_lines : tuple[str, ...]
            Its lines.
        bad_column : int
            Column of "TODO" on the first line of the bad file.
    """

    good_file: str
    good_lines: tuple[str, ...]
    bad_file: str
    bad_lines: tuple[str, ...]
    bad_column: int


# Example files of the vanilla languages (rule --create --language).
EXAMPLE_FILES: dict[str, SkeletonExamples] = {
    # A C source with and without the forbidden word.
    "c": SkeletonExamples("good.c", ("int get_answer(void)", "{", "    return 42;", "}"), "bad.c", ("/* TODO: write the code */",), 4),
    # A Makefile with and without the forbidden word.
    "make": SkeletonExamples("Makefile", ("all:", "\\t@echo done"), "Makefile", ("# TODO: write the rules",), 3),
}

# Lines of the example files of a language without an entry in EXAMPLE_FILES (the file names come from its kinds).
GENERIC_GOOD_LINES: tuple[str, ...] = ("Nothing left to do.",)
GENERIC_BAD_LINES: tuple[str, ...] = ("TODO: write the code",)


def _example_name(language: str, stem: str, kinds: KindRegistry) -> str:
    """
        Name of an example file of a language without an entry in EXAMPLE_FILES: the exact file name its first kind
        claims, else `<stem><extension>` of its first `*.<extension>` glob, else `<stem>.txt`.

        Parameters
        ----------
        language : str
            The language.
        stem : str
            `good` or `bad`.
        kinds : KindRegistry
            File kinds of the loaded languages.

        Returns
        ----------
        str
            The file name.
    """
    for spec in kinds.kinds.values():
        if spec.language != language:
            continue
        for claim in spec.claims:
            if claim.strength == NAME_STRENGTH:
                return claim.pattern
            if claim.strength == GLOB_STRENGTH and claim.pattern.startswith("*.") and "/" not in claim.pattern and not set(claim.pattern[2:]) & set("*?["):
                return stem + claim.pattern[1:]
    return f"{stem}.txt"


def skeleton_examples(language: str, kinds: KindRegistry = VANILLA_KIND_REGISTRY) -> SkeletonExamples:
    """
        Example files of the skeleton of a language.

        Parameters
        ----------
        language : str
            The language.
        kinds : KindRegistry
            File kinds of the loaded languages.

        Returns
        ----------
        SkeletonExamples
            The files.
    """
    known: SkeletonExamples | None = EXAMPLE_FILES.get(language)
    if known is not None:
        return known
    return SkeletonExamples(_example_name(language, "good", kinds), GENERIC_GOOD_LINES, _example_name(language, "bad", kinds), GENERIC_BAD_LINES, 1)


def render_rule_skeleton(category: str, name: str, language: str | None = None, kinds: KindRegistry = VANILLA_KIND_REGISTRY) -> str:
    """
        Text of a new custom rule file (`rule --create`, plan 21 section 8): a C rule with `language` unset, or a rule
        of the language given, with `language =`, `applies_to` and example files of that language.

        Parameters
        ----------
        category : str
            Category of the rule.
        name : str
            Name of the rule.
        language : str | None
            Language written in `[rule] language` (None: unset, a C rule).
        kinds : KindRegistry
            File kinds of the loaded languages.

        Returns
        ----------
        str
            The rule file content.
    """
    chosen: str = language or "c"
    applies_to: str = "c, h" if chosen == "c" else ", ".join(sorted(kinds.of_language(chosen))) or "any"
    examples: SkeletonExamples = skeleton_examples(chosen, kinds)
    rendered_examples: str = EXAMPLES_SKELETON.format(
        good_file=examples.good_file, good_code="\n".join(f"    |{line}" for line in examples.good_lines),
        bad_file=examples.bad_file, bad_code="\n".join(f"    |{line}" for line in examples.bad_lines),
        bad_expect=f"1:{examples.bad_column}:forbidden_word",
    )
    return RULE_SKELETON.format(
        category=category, name=name, schema=RULE_SCHEMA_VERSION, language=f" {language}" if language else "", language_flag=f" --language {language}" if language else "",
        applies_to=applies_to, examples=rendered_examples,
    )
