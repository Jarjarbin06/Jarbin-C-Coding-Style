"""
    Name-case conversion shared by every language (plan 28, C7): `split_name` cuts a name into its affixes and words
    (separators `_` and `$`, case changes, acronyms, digits), and `convert_case` writes it in one of `CASE_STYLES`,
    adding a required prefix or suffix (`_t`, `Error`) and refusing a result that would not split back into the same
    words or that has a reserved form (`_X`, `__x`). Keyword and collision checks stay with each language.
"""
from sources.fixers.case import CASE_STYLES, KNOWN_ACRONYMS, NameParts, convert_case, is_reserved_name, split_name, split_words


__all__ = ["CASE_STYLES", "KNOWN_ACRONYMS", "NameParts", "convert_case", "is_reserved_name", "split_name", "split_words"]
