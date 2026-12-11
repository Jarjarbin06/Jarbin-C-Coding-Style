from collections.abc import Mapping
from typing import Any

from sources.analysis.source import SourceFile
from sources.languages.frontend import LanguageFrontend, TextUnit, Unit


class MakeFrontend(LanguageFrontend):
    """
        The Make frontend: text only in 3.0.0 (plan 20, section 9.2, LANG-13). Its units hold the file, no token and no
        tree; its rules are text rules.
        (LanguageFrontend)
    """

    name = "make"
    version = "1"

    def analyse(self, source: SourceFile, hints: Mapping[str, Any]) -> Unit:
        """
            Wrap a Makefile in a text unit.

            Parameters
            ----------
            source : SourceFile
                The file.
            hints : Mapping[str, Any]
                Unused.

            Returns
            ----------
            Unit
                The TextUnit.
        """
        return TextUnit(source)
