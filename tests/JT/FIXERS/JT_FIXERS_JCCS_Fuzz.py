import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from tests.JT.FIXERS.fuzz_checks import CASES_DIRECTORY, builtin_targets, check_variant, examples, load_case, mutate, plan_of, save_case, target_of
from tests.JT.helpers import suite_exit_code


def JT_fuzz_saved_cases() -> None:
    """
        Every failing variant the fuzzer saved (`tests/JT/FIXERS/fuzz_cases/`, plan 31 FIXQ-02) passes the five checks
        now: no crash, a fixpoint, idempotence, the same program with safe fixes only, no rule with more findings.

        Returns
        ----------
        None
            Nothing.
    """
    folders: list[Path] = sorted(path for path in CASES_DIRECTORY.iterdir() if (path / "case.json").is_file())
    Assertion(folders, "no saved case")
    for folder in folders:
        case, files = load_case(folder)
        target = target_of(case)
        problems: list[str] = check_variant(plan_of(target, case["scope"]), files, target.analysis, case["mode"])
        Assertion.eq(problems, [], f"case {folder.name}")


def JT_fuzz_mutations_are_seeded() -> None:
    """
        The same seed gives the same variant, another seed another one, and a variant keeps the paths of the example.

        Returns
        ----------
        None
            Nothing.
    """
    contents: dict[str, bytes] = {"src/main.c": b"int main(void)\n{\n    int a = 1;\n    return a;\n}\n"}
    first: dict[str, bytes] = mutate(contents, "c", 7)
    Assertion.eq(mutate(contents, "c", 7), first, "same seed")
    Assertion(any(mutate(contents, "c", seed) != first for seed in range(8, 16)), "other seeds give other variants")
    Assertion.eq(list(first), ["src/main.c"], "paths kept")


def JT_fuzz_case_round_trip() -> None:
    """
        A saved case reads back with its rule, scope, mode, seed and files, and its variant of a built-in rule passes.

        Returns
        ----------
        None
            Nothing.
    """
    target = builtin_targets()[0]
    variant: dict[str, bytes] = mutate(next(examples(target)), target.rule.language, 3)
    with tempfile.TemporaryDirectory() as directory:
        folder: Path = save_case(target, "rule", "safe", 3, variant, ["example problem"], Path(directory))
        case, files = load_case(folder)
    Assertion.eq((case["rule"], case["addon"], case["scope"], case["mode"], case["seed"]), (target.rule.id, "", "rule", "safe", 3), "case")
    Assertion.eq(files, variant, "files")
    Assertion.eq(check_variant(plan_of(target, "rule"), variant, None, "safe"), [], "variant of a built-in rule")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the fuzzer of the fixers (plan 31, FIXQ-02): the saved cases and the helpers of scripts/fuzz_fixers.py.
JTT_JCCS_FIXERS_Fuzz: JarTest = JarTest()
JTT_JCCS_FIXERS_Fuzz.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_FIXERS_Fuzz.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_FIXERS_Fuzz))
