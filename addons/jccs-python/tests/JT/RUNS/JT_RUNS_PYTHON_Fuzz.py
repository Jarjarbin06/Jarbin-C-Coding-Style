import random
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from ..helpers import analyse, corpus, suite_exit_code


# Seed of the random mutations (the fuzz inputs are the same on every run).
SEED: int = 20261211

# Random mutations per corpus file and per kind (deleted, doubled, inserted character).
MUTATIONS: int = 120

# Characters inserted by the mutations: brackets, quotes, escapes, layout, non-ASCII, an undecodable byte.
INSERTED: tuple[str, ...] = ("(", ")", "[", "]", "{", "}", "'", "\"", "\\", "\t", "\r", "\x0c", "#", "@", ":", "é", "\udcff", "f'", "'''")

# Message prefix of the safety net of `analyse`: it must never be reached.
INTERNAL_ERROR: str = "internal error of the Python frontend"


def _problems(text: str | bytes, label: str) -> list[str]:
    """
        Contract problems of the analysis of one input: internal error, lost text, wrong positions, nodes without tokens.

        Parameters
        ----------
        text : str | bytes
            Input text, or raw bytes (decoded as JCCS decodes files).
        label : str
            Label for messages.

        Returns
        ----------
        list[str]
            The problems.
    """
    unit: Any = analyse(text)
    problems: list[str] = []
    if any(issue.message.startswith(INTERNAL_ERROR) for issue in unit.errors):
        problems.append(f"{label}: {unit.errors[0].message}")
    if "".join(token.text for token in unit.tokens) != unit.source.text:
        problems.append(f"{label}: not lossless")
    if any(unit.source.position(token.offset) != (token.line, token.column) for token in unit.tokens):
        problems.append(f"{label}: wrong position")
    if any(node.first is None or node.last.index < node.first.index for node in unit.tree.walk() if node is not unit.tree):
        problems.append(f"{label}: node without tokens")
    return problems


def JT_fuzz_truncated_at_each_token() -> None:
    """
        Every corpus file truncated at the start of each of its tokens is analysed within the contract.

        Returns
        ----------
        None
            Nothing.
    """
    problems: list[str] = []
    for name, raw in corpus().items():
        unit: Any = analyse(raw, name)
        text: str = unit.source.text
        for token in unit.tokens:
            problems.extend(_problems(text[:token.offset], f"{name} truncated at {token.offset}"))
    Assertion(not problems, "; ".join(problems[:5]))


def JT_fuzz_seeded_mutations() -> None:
    """
        Seeded copies of the corpus with a deleted, a doubled or an inserted character are analysed within the contract.

        Returns
        ----------
        None
            Nothing.
    """
    generator: random.Random = random.Random(SEED)
    problems: list[str] = []
    for name, raw in corpus().items():
        text: str = analyse(raw, name).source.text
        for _ in range(MUTATIONS):
            at: int = generator.randrange(len(text))
            problems.extend(_problems(text[:at] + text[at + 1:], f"{name} without {at}"))
            problems.extend(_problems(text[:at] + text[at] + text[at:], f"{name} doubling {at}"))
            problems.extend(_problems(text[:at] + generator.choice(INSERTED) + text[at:], f"{name} insertion at {at}"))
    Assertion(not problems, "; ".join(problems[:5]))


def JT_fuzz_random_bytes() -> None:
    """
        Seeded random bytes (decoded as JCCS decodes files) are analysed within the contract.

        Returns
        ----------
        None
            Nothing.
    """
    generator: random.Random = random.Random(SEED)
    problems: list[str] = []
    for size in (1, 2, 5, 17, 64, 300):
        for _ in range(20):
            raw: bytes = bytes(generator.randrange(1, 256) for _ in range(size))
            problems.extend(_problems(raw, f"random {raw!r}"))
    Assertion(not problems, "; ".join(problems[:5]))


def JT_fuzz_deep_and_mixed() -> None:
    """
        Deep nesting and mixed tabs and spaces are analysed within the contract.

        Returns
        ----------
        None
            Nothing.
    """
    inputs: list[str] = [
        "".join(" " * depth + "if x:\n" for depth in range(0, 150)) + " " * 150 + "pass\n",
        "".join("\t" * depth + "if x:\n" for depth in range(0, 100)) + "\t" * 100 + "pass\n",
        "if a:\n\tif b:\n        x = 1\n    \ty = 2\n",
        "x = " + "[" * 150 + "]" * 150 + "\n",
        "x = " + "(" * 1000 + "\n",
        "f'" + "{x:{y" * 30 + "\n",
        "x = 1 + \\\n" * 200 + "1\n",
        "def f():\n" + "    x = lambda: " * 100 + "0\n",
    ]
    problems: list[str] = []
    for text in inputs:
        problems.extend(_problems(text, f"input {text[:20]!r}"))
    Assertion(not problems, "; ".join(problems[:5]))


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Fuzzing of the frontend (plan 23, section 10.1): seeded broken copies of the corpus, random bytes, deep nesting.
JTT_PYTHON_RUNS_Fuzz: JarTest = JarTest()
JTT_PYTHON_RUNS_Fuzz.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_PYTHON_RUNS_Fuzz.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_PYTHON_RUNS_Fuzz))
