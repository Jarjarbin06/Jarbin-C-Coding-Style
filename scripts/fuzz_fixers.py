"""
    Fuzzer of the fixers (IDEAS 5.3, plan 31 FIXQ-02): seeded layout mutations of the bad examples of every rule with
    a fix (built-in rules, and the rules of the official addons that are installed), each variant fixed with safe fixes
    then with `--unsafe-fixes`, with the plan of the rule alone and with the default rulesets of its package.

        python scripts/fuzz_fixers.py [--seed 1] [--variants 3] [--only RULE ...] [--addon NAME ...] [--scope rule|all|both]
                                      [--format] [--save] [--stop-after N]
        make fuzz

    A variant fails when the engine or a fixer crashes, the fixes reach no fixpoint, fixing the fixed files changes them
    again, safe fixes change the program (`Verifier.same_program`), or a rule has more findings after the fix than
    before. With `--format`, each variant is formatted instead (plan 34, EDIT-04: the safe layout fixes of the plan
    until none applies), and fails on a crash, no fixpoint, a second format that changes it, or a change the language
    verifier refuses. With `--save`, each failing variant is written under `tests/JT/FIXERS/fuzz_cases/`, where
    `JT_FIXERS_JCCS_Fuzz` replays it. The exit code is 1 when a variant failed.
"""

import argparse
import sys
import time
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.JT.FIXERS.fuzz_checks import (  # noqa: E402
    FORMAT_MODE, MODES, FuzzTarget, addon_targets, builtin_targets, check_variant, examples, mutate, plan_of, save_case,
)


# Official addons whose rules are fuzzed when installed.
OFFICIAL_ADDONS: tuple[str, ...] = ("python", "cpp", "typescript")


def targets(addons: Sequence[str] | None, only: Sequence[str] | None) -> list[FuzzTarget]:
    """
        The rules to fuzz.

        Parameters
        ----------
        addons : Sequence[str] | None
            Addons to read ("" or "jccs" for the built-in rules); None: the built-in rules and every installed official
            addon.
        only : Sequence[str] | None
            Rule IDs or codes to keep (None: every rule).

        Returns
        ----------
        list[FuzzTarget]
            The targets.
    """
    chosen: Sequence[str] = addons if addons is not None else ("jccs", *OFFICIAL_ADDONS)
    found: list[FuzzTarget] = []
    for name in chosen:
        if name in ("", "jccs"):
            found.extend(builtin_targets())
            continue
        try:
            found.extend(addon_targets(name))
        except Exception as error:  # noqa: BLE001 - a missing or broken addon is skipped with a notice
            print(f"SKIP addon {name}: {type(error).__name__}: {error}", flush=True)
    if only:
        wanted: set[str] = set(only)
        found = [target for target in found if target.rule.id in wanted or target.rule.code in wanted]
    return found


def main(argv: Sequence[str] | None = None) -> int:
    """
        Parse the arguments and fuzz.

        Parameters
        ----------
        argv : Sequence[str] | None
            Arguments (default: the command line).

        Returns
        ----------
        int
            0 when every variant passed, 1 when one failed.
    """
    parser: argparse.ArgumentParser = argparse.ArgumentParser(description="Fuzz the fixers of JCCS on mutated rule examples.")
    parser.add_argument("--seed", type=int, default=1, help="first seed (each variant adds one)")
    parser.add_argument("--variants", type=int, default=3, help="variants of each bad example")
    parser.add_argument("--only", nargs="+", default=None, metavar="RULE", help="rule IDs or codes to fuzz")
    parser.add_argument("--addon", nargs="+", default=None, metavar="NAME", help="addons to fuzz (jccs: the built-in rules)")
    parser.add_argument("--scope", choices=("rule", "all", "both"), default="both", help="plan of the rule alone, of the default rulesets, or both")
    parser.add_argument("--format", action="store_true", help="format each variant (jccs format) instead of fixing it")
    parser.add_argument("--save", action="store_true", help="save each failing variant as a JarTest case")
    parser.add_argument("--stop-after", type=int, default=0, metavar="N", help="stop after N failing variants (0: never)")
    arguments: argparse.Namespace = parser.parse_args(argv)
    scopes: tuple[str, ...] = ("rule", "all") if arguments.scope == "both" else (arguments.scope,)
    modes: tuple[str, ...] = (FORMAT_MODE,) if arguments.format else tuple(MODES)
    started: float = time.perf_counter()
    found: list[FuzzTarget] = targets(arguments.addon, arguments.only)
    variants: int = 0
    failures: int = 0
    for target in found:
        plans = {scope: plan_of(target, scope) for scope in scopes}
        for number, contents in enumerate(examples(target)):
            for offset in range(arguments.variants):
                seed: int = arguments.seed + number * 1000 + offset
                variant: dict[str, bytes] = mutate(contents, target.rule.language, seed)
                for scope in scopes:
                    for mode in modes:
                        variants += 1
                        problems: list[str] = check_variant(plans[scope], variant, target.analysis, mode)
                        if not problems:
                            continue
                        failures += 1
                        print(f"FAIL {target.rule.id} scope={scope} mode={mode} seed={seed}: {'; '.join(problems)}", flush=True)
                        if arguments.save:
                            print(f"     saved to {save_case(target, scope, mode, seed, variant, problems)}", flush=True)
                        if arguments.stop_after and failures >= arguments.stop_after:
                            print(f"fuzz: stopped after {failures} failing variant(s) of {variants}", flush=True)
                            return 1
    print(f"fuzz: {len(found)} rule(s), {variants} variant run(s), {failures} failing, {time.perf_counter() - started:.1f} s", flush=True)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
