import configparser
from pathlib import Path
from typing import Any

from jccs_api.testing import CheckResult


# Folders of the addon read by the end-to-end runs.
ADDON_DIRECTORY: Path = Path(__file__).resolve().parents[2]
PRESETS_DIRECTORY: Path = ADDON_DIRECTORY / "jccs_python" / "presets"
RULESETS_DIRECTORY: Path = ADDON_DIRECTORY / "jccs_python" / "rulesets"

# Configuration that selects each ruleset of the addon (`pep8` is the default one).
SET_CONFIGS: dict[str, str] = {
    "pep8": "",
    "google": "[rulesets]\npython = google\n",
    "pep257": "[rulesets]\npython = pep257\n",
}

# Code prefix of each ruleset: `<LANGUAGE><RULESET>-`.
SET_PREFIXES: dict[str, str] = {"pep8": "PYPEP8-", "google": "PYGOOGLE-", "pep257": "PYPEP257-"}

# A small package written as PEP 8 asks: no automatic finding of `pep8`.
PEP8_CLEAN: dict[str, str] = {
    "inventory/__init__.py": '"""Inventory of the warehouse."""\n',
    "inventory/stock.py": (
        '"""Stock levels of the warehouse."""\n'
        "\n"
        '__all__ = ["MAX_ITEMS", "StockItem", "count_items", "main"]\n'
        "\n"
        "import os\n"
        "import sys\n"
        "\n"
        "MAX_ITEMS = 10\n"
        "\n"
        "\n"
        "def count_items(items):\n"
        '    """Return the number of items."""\n'
        "    if items is None:\n"
        "        return 0\n"
        "    return len(items)\n"
        "\n"
        "\n"
        "class StockItem:\n"
        '    """An item of the stock."""\n'
        "\n"
        "    def value(self, price=1):\n"
        '        """Return the price of the item."""\n'
        "        return price\n"
        "\n"
        "\n"
        "def main():\n"
        '    """Print the size of the stock."""\n'
        "    print(count_items(sys.argv), os.sep)\n"
    ),
}

# The same package with the usual PEP 8 mistakes.
PEP8_BAD: dict[str, str] = {
    "inventory/__init__.py": '"""Inventory of the warehouse."""\n',
    "inventory/stock.py": (
        '"""Stock levels of the warehouse."""\n'
        "import os, sys\n"
        "from collections import *\n"
        "MAX_ITEMS=10\n"
        "def count_items( items ):\n"
        '    """Return the number of items."""\n'
        "    if items == None : return 0\n"
        "    total = 0 ;\n"
        "    for item in items :\n"
        "        total += 1\n"
        "    return total\n"
        "class stock_item:\n"
        '    """An item."""\n'
        "    def Value(self, l = 1):\n"
        "        return l\n"
        "def report(items):\n"
        "    return 'the warehouse holds ' + str(count_items(items)) + ' items, ' + str(MAX_ITEMS) + ' at most'\n"
    ),
}

# Code lines of 90 and of 104 characters in a clean module: too long for PEP 8, the first one allowed by
# `python:relaxed`.
WIDE_LINES: dict[str, str] = {
    "wide.py": (
        '"""Messages of the warehouse."""\n'
        "\n"
        '__all__ = ["SHORT", "LONG"]\n'
        "\n"
        'SHORT = "the warehouse holds many items, and this message is ninety characters long......"\n'
        'LONG = "the warehouse holds many items, and this message is one hundred and four characters long......."\n'
    ),
}

# A module written as the Google Python Style Guide asks: no automatic finding of `google`.
GOOGLE_CLEAN: dict[str, str] = {
    "shop/__init__.py": '"""Shop package."""\n',
    "shop/cart.py": (
        '"""Shopping cart.\n'
        "\n"
        "Holds the items a customer picked.\n"
        '"""\n'
        "\n"
        "from collections import abc\n"
        "\n"
        "\n"
        "def total_price(prices: abc.Sequence[float]) -> float:\n"
        '    """Computes the total price.\n'
        "\n"
        "    Args:\n"
        "        prices: Price of every item.\n"
        "\n"
        "    Returns:\n"
        "        The sum of the prices.\n"
        '    """\n'
        "    return sum(prices)\n"
    ),
}

# The same module with mistakes the Google guide names.
GOOGLE_BAD: dict[str, str] = {
    "shop/__init__.py": '"""Shop package."""\n',
    "shop/cart.py": (
        "'''Shopping cart.'''\n"
        "from collections.abc import Sequence\n"
        "import os, sys\n"
        "\n"
        "\n"
        "def total_price(prices=[]):\n"
        "    '''total price'''\n"
        "    try:\n"
        "        return sum(prices)\n"
        "    except:\n"
        "        return 0\n"
        "\n"
        "\n"
        "def getName(x):\n"
        "    return x\n"
    ),
}

# A package documented as PEP 257 asks: no automatic finding of `pep257`.
PEP257_CLEAN: dict[str, str] = {
    "tools/__init__.py": '"""Tools of the project."""\n',
    "tools/text.py": (
        '"""Text helpers."""\n'
        "\n"
        "\n"
        "def shout(text):\n"
        '    """Return the text in upper case."""\n'
        "    return text.upper()\n"
        "\n"
        "\n"
        "class Counter:\n"
        '    """Count words.\n'
        "\n"
        "    Keeps the number of words seen.\n"
        '    """\n'
        "\n"
        "    def __init__(self):\n"
        '        """Start at zero."""\n'
        "        self.count = 0\n"
    ),
}

# The same package with missing and malformed docstrings.
PEP257_BAD: dict[str, str] = {
    "tools/__init__.py": "",
    "tools/text.py": (
        "def shout(text):\n"
        "\n"
        "    '''returns the text in upper case'''\n"
        "    return text.upper()\n"
        "\n"
        "\n"
        "class Counter:\n"
        "    def __init__(self):\n"
        "        self.count = 0\n"
    ),
}


def automatic(result: CheckResult) -> list[tuple[str, int, str]]:
    """
        Findings of a run that are not manual review items, as (file name, line, code), sorted.

        Parameters
        ----------
        result : CheckResult
            The run.

        Returns
        ----------
        list[tuple[str, int, str]]
            The findings.
    """
    return sorted((diagnostic.location.path.rsplit("/", 1)[-1], diagnostic.location.line, diagnostic.code)
                  for diagnostic in result.diagnostics if not diagnostic.is_manual)


def preset_config(name: str) -> str:
    """
        Project configuration a preset of the addon gives (what `jccs init --preset python:<name>` writes): the
        sections of the preset and of the presets it extends, without the `[preset]` section.

        Parameters
        ----------
        name : str
            Preset name, without `python:`.

        Returns
        ----------
        str
            The `.JCCS/.jccs.ini` text.
    """
    sections: dict[str, dict[str, str]] = {}
    chain: list[configparser.ConfigParser] = []
    current: str | None = name
    while current is not None:
        parser: configparser.ConfigParser = configparser.ConfigParser(interpolation=None)
        parser.optionxform = str  # type: ignore[assignment, method-assign]
        parser.read(PRESETS_DIRECTORY / f"{current}.ini", encoding="utf-8")
        chain.insert(0, parser)
        parent: str | None = parser["preset"].get("extends")
        current = parent.removeprefix("python:") if parent else None
    for parser in chain:
        for section in parser.sections():
            if section != "preset":
                sections.setdefault(section, {}).update(parser[section])
    return "".join(f"[{section}]\n" + "".join(f"{key} = {value}\n" for key, value in values.items() if value) for section, values in sections.items())


def rule_values(path: Path) -> dict[str, Any]:
    """
        First `code`, `aliases` and `ref` values of a rule file.

        Parameters
        ----------
        path : Path
            Rule file.

        Returns
        ----------
        dict[str, Any]
            The values ("" when absent).
    """
    values: dict[str, Any] = {"code": "", "aliases": "", "ref": ""}
    seen: set[str] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        key, _, value = line.partition(" = ")
        if key in values and key not in seen:
            values[key] = value
            seen.add(key)
    return values
