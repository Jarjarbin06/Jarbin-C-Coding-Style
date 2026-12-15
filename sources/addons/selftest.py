from collections.abc import Callable, Sequence
from typing import Any

from sources.addons.addon_set import AddonSet
from sources.addons.discovery import AddonCandidate
from sources.addons.inspection import check_candidate
from sources.addons.loader import import_candidate, load_addons
from sources.addons.versions import parse_requirement
from sources.constants import PACKAGE_SEPARATOR, STATUS_ERROR, STATUS_FAILED, STATUS_PASSED
from sources.enums import NativePosition
from sources.errors.base import JccsError, error_message
from sources.subcommands.test.runner import TestCase, plain_call


# Suite of the tests of `jccs addons --test`, first segment of their IDs (plan 18, section 12.3).
ADDONS_SUITE: str = "addons"


def _failing(message: str, status: str = STATUS_FAILED) -> Callable[[], tuple[str, str]]:
    """
        A test that fails with a fixed message (a part of the addon that cannot be enumerated).

        Parameters
        ----------
        message : str
            Why it fails.
        status : str
            `failed` or `error`.

        Returns
        ----------
        Callable[[], tuple[str, str]]
            The test.
    """
    return lambda: (status, message)


def _manifest_test(candidate: AddonCandidate, candidates: Sequence[AddonCandidate]) -> Callable[[], tuple[str, str]]:
    """
        `addons/<name>/manifest`: the full load of `jccs addons --check`, then the manifest checks of the test kit
        (API version, references and their types, package data, no `sources` import).

        Parameters
        ----------
        candidate : AddonCandidate
            The addon.
        candidates : Sequence[AddonCandidate]
            Every addon JCCS can see (its `requires`).

        Returns
        ----------
        Callable[[], tuple[str, str]]
            The test.
    """
    def execute() -> tuple[str, str]:
        from jccs_api.testing import check_manifest

        problem: str | None = check_candidate(candidate, candidates)
        if problem is not None:
            return STATUS_FAILED, problem
        problems: tuple[str, ...] = check_manifest(import_candidate(candidate))
        return (STATUS_FAILED, "; ".join(problems)) if problems else (STATUS_PASSED, "")

    return execute


def _example_test(rule: Any, example: Any, addons: AddonSet, rulesets: Any) -> Callable[[], tuple[str, str]]:
    """
        `addons/<name>/rules/<set>/<category>/<rule>/<example>`: one example of a rule of the addon, run with the
        registries of the addon.

        Parameters
        ----------
        rule : RuleDefinition
            The rule.
        example : ExampleDefinition
            The example.
        addons : AddonSet
            The addon and the addons it requires.
        rulesets : RulesetRegistry
            Rulesets of the addon.

        Returns
        ----------
        Callable[[], tuple[str, str]]
            The test.
    """
    def execute() -> tuple[str, str]:
        from sources.addons.examples import run_addon_example

        result: Any = run_addon_example(rule, example, addons, rulesets)
        return (STATUS_PASSED, "") if result.passed else (STATUS_FAILED, "; ".join(result.problems))

    return execute


def _native_test(language: Any, form: Any, example: Any, catalog: Any) -> Callable[[], tuple[str, str]]:
    """
        `addons/<name>/native/<language>/<tool>/<n>`: one example comment of a native suppression form (plan 25,
        section 6.2). The form must be the first of its language that reads the comment, and the names it reads must
        resolve, through the `names` tables of the tool and the codes and aliases of the language, to the codes of
        the example.

        Parameters
        ----------
        language : Language
            The language that declares the form.
        form : NativeSuppression
            The form.
        example : NativeExample
            The example.
        catalog : RuleCatalog
            Rules of the addon.

        Returns
        ----------
        Callable[[], tuple[str, str]]
            The test.
    """
    def execute() -> tuple[str, str]:
        from sources.diagnostics.directives import read_native_comment

        forms: tuple[Any, ...] = tuple(language.native_suppressions)
        found: tuple[Any, tuple[str, ...]] | None = read_native_comment(example.comment, forms, form.position is not NativePosition.TRAILING)
        if found is None:
            return STATUS_FAILED, f"no native form of {language.name} reads {example.comment!r}"
        if found[0] is not form:
            return STATUS_FAILED, f"{example.comment!r} is read by form {forms.index(found[0]) + 1} of {language.name} ({found[0].tool}, {found[0].scope.value}) first"
        table: dict[str, tuple[str, ...]] = {}
        for other in forms:
            if other.tool == form.tool:
                table.update({name.casefold(): tuple(codes) for name, codes in other.names.items()})
        owners: dict[str, list[str]] = {}
        for rule in catalog.rules.values():
            if rule.language == language.name:
                for name in rule.selectors:
                    owners.setdefault(name.casefold(), []).append(rule.code)
        codes: set[str] = {code for name in found[1] for key in table.get(name.casefold(), (name,)) for code in owners.get(key.casefold(), ())}
        if codes != set(example.codes):
            names: str = ", ".join(found[1]) or "no name"
            return STATUS_FAILED, f"{example.comment!r} reads {names}, so it suppresses {', '.join(sorted(codes)) or 'no rule'}; expected {', '.join(sorted(example.codes)) or 'no rule'}"
        return STATUS_PASSED, ""

    return execute


def _native_cases(prefix: str, manifest: Any, catalog: Any) -> list[TestCase]:
    """
        One test per example of every native suppression form of the addon's languages, numbered per tool and
        language from 1.

        Parameters
        ----------
        prefix : str
            `addons/<name>`.
        manifest : Any
            The manifest.
        catalog : RuleCatalog
            Rules of the addon.

        Returns
        ----------
        list[TestCase]
            The tests.
    """
    cases: list[TestCase] = []
    for language in manifest.languages:
        numbers: dict[str, int] = {}
        for form in language.native_suppressions:
            for example in form.examples:
                numbers[form.tool] = numbers.get(form.tool, 0) + 1
                cases.append(TestCase(f"{prefix}/native/{language.name}/{form.tool}/{numbers[form.tool]}", ADDONS_SUITE, _native_test(language, form, example, catalog)))
    return cases


def _rule_cases(prefix: str, manifest: Any, candidate: AddonCandidate, candidates: Sequence[AddonCandidate]) -> list[TestCase]:
    """
        One test per example of every rule of the addon, then one per example of its native suppression forms; one
        failing test when the rules cannot be loaded.

        Parameters
        ----------
        prefix : str
            `addons/<name>`.
        manifest : Any
            The manifest.
        candidate : AddonCandidate
            The addon.
        candidates : Sequence[AddonCandidate]
            Every addon JCCS can see.

        Returns
        ----------
        list[TestCase]
            The tests.
    """
    from jccs_api._rulesets import package_catalog

    try:
        addons: AddonSet = load_addons((parse_requirement(candidate.name),), (candidate, *(item for item in candidates if item.name != candidate.name)))
        catalog: Any = package_catalog(manifest, addons)
    except JccsError as error:
        return [TestCase(f"{prefix}/rules", ADDONS_SUITE, _failing(f"the rules cannot be loaded: {error_message(error)}"))]
    except Exception as error:  # noqa: BLE001 - addon code may raise anything while its rules are loaded
        return [TestCase(f"{prefix}/rules", ADDONS_SUITE, _failing(f"the rules cannot be loaded: {type(error).__name__}: {error}", STATUS_ERROR))]
    cases: list[TestCase] = []
    for rule in sorted(catalog.rules.values(), key=lambda item: item.id):
        bare: str = rule.id.partition(PACKAGE_SEPARATOR)[2] or rule.id
        cases.extend(TestCase(f"{prefix}/rules/{bare}/{example.id}", ADDONS_SUITE, _example_test(rule, example, addons, catalog.rulesets))
                     for example in rule.examples)
    cases.extend(_native_cases(prefix, manifest, catalog))
    return cases


def _selftest_cases(prefix: str, manifest: Any) -> list[TestCase]:
    """
        One test per case of the manifest `selftest` function; one failing test when the function cannot give them.

        Parameters
        ----------
        prefix : str
            `addons/<name>`.
        manifest : Any
            The manifest.

        Returns
        ----------
        list[TestCase]
            The tests (none when the addon declares no self-test).
    """
    from jccs_api.testing import SelfTestCase

    if manifest.selftest is None:
        return []
    try:
        found: Any = manifest.selftest.resolve()()
        items: tuple[Any, ...] = tuple(found)
    except Exception as error:  # noqa: BLE001 - addon code may raise anything
        return [TestCase(f"{prefix}/selftest", ADDONS_SUITE, _failing(f"the self-test cases cannot be read: {type(error).__name__}: {error}", STATUS_ERROR))]
    cases: list[TestCase] = []
    for index, item in enumerate(items):
        if not isinstance(item, SelfTestCase):
            cases.append(TestCase(f"{prefix}/selftest/{index}", ADDONS_SUITE, _failing(f"item {index} is a {type(item).__name__}, not a SelfTestCase")))
            continue
        cases.append(TestCase(f"{prefix}/selftest/{item.id}", ADDONS_SUITE, plain_call(item.run)))
    return cases


def addon_test_cases(candidate: AddonCandidate, candidates: Sequence[AddonCandidate]) -> list[TestCase]:
    """
        Tests of one installed addon for `jccs addons --test` (plan 18, section 12.3): its manifest, the examples of
        its rules, the examples of its native suppression forms (plan 25) and its self-test cases. A manifest that cannot be imported gives the failing manifest test only.

        Parameters
        ----------
        candidate : AddonCandidate
            The addon.
        candidates : Sequence[AddonCandidate]
            Every addon JCCS can see (its `requires`).

        Returns
        ----------
        list[TestCase]
            The tests, in order: manifest, rules, native forms, self-test.
    """
    prefix: str = f"{ADDONS_SUITE}/{candidate.name}"
    cases: list[TestCase] = [TestCase(f"{prefix}/manifest", ADDONS_SUITE, _manifest_test(candidate, candidates))]
    try:
        manifest: Any = import_candidate(candidate)
    except JccsError:
        return cases
    cases.extend(_rule_cases(prefix, manifest, candidate, candidates))
    cases.extend(_selftest_cases(prefix, manifest))
    return cases
