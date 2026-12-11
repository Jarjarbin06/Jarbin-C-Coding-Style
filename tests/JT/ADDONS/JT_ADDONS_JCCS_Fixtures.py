from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.addons.addon_set import AddonSet
from sources.addons.discovery import ManifestCandidate, manifest_candidate
from sources.addons.examples import default_settings, run_addon_rule_examples
from sources.addons.loader import import_candidate, load_addons
from sources.addons.versions import parse_requirement
from sources.addons.testing import OFFICIAL_ADDONS_DIRECTORY, fixture_addon_set, fixture_addons, official_addon_names
from sources.enums import AddonSource, AddonState
from tests.JT.ADDONS.sandbox import addon_sandbox
from tests.JT.API.fake_addon import restored_imports
from tests.JT.helpers import expect_error, suite_exit_code


def JT_official_addons() -> None:
    """
        `addons/` holds the official addons; `jccs-sample` is one of them.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion(OFFICIAL_ADDONS_DIRECTORY.is_dir(), "addons/ is missing")
    Assertion("sample" in official_addon_names(), f"sample not in {official_addon_names()}")
    Assertion.eq(official_addon_names(OFFICIAL_ADDONS_DIRECTORY / "missing"), (), "no addons folder")


def JT_fixture_addons() -> None:
    """
        `fixture_addons` gives path candidates of the official addons (all, or the named ones) and refuses an unknown
        name.

        Returns
        ----------
        None
            Nothing.
    """
    found: tuple[Any, ...] = fixture_addons("sample")
    Assertion.eq([(item.name, item.distribution, item.version, item.value, item.source, item.problem) for item in found],
                 [("sample", "jccs-sample", "0.1.0", "jccs_sample.addon:ADDON", AddonSource.PATH, None)], "sample candidate")
    Assertion.eq(found[0].location, OFFICIAL_ADDONS_DIRECTORY / "jccs-sample", "location")
    Assertion.eq([item.name for item in fixture_addons()], list(official_addon_names()), "every official addon")
    expect_error(ValueError, fixture_addons, "nope", message="unknown addon accepted")


def JT_fixture_addon_set() -> None:
    """
        `fixture_addon_set` loads the sample addon like a project enabling it: language, primitives, fixers, settings.

        Returns
        ----------
        None
            Nothing.
    """
    with restored_imports():
        addons: AddonSet = fixture_addon_set("sample")
        Assertion.eq((addons.names, addons.addon_languages), (("sample",), ("sample",)), "names and languages")
        Assertion.eq([addon.state for addon in addons], [AddonState.ENABLED], "state")
        Assertion.eq(sorted(entry.qualified for entry in addons.primitives.items("sample")), ["sample:keyword_case", "sample:statement_count"], "primitives")
        Assertion.eq(sorted(addons.fixers), ["sample:lowercase_keyword"], "fixers")
        Assertion.eq(dict(default_settings(addons)["sample"]), {"max_statements": 20}, "default settings")


def JT_manifest_candidate() -> None:
    """
        A manifest object gives a candidate that returns it, named after its module attribute.

        Returns
        ----------
        None
            Nothing.
    """
    with restored_imports():
        manifest: Any = import_candidate(fixture_addons("sample")[0])
        candidate: ManifestCandidate = manifest_candidate(manifest)
        Assertion.eq((candidate.name, candidate.distribution, candidate.value, candidate.problem), ("sample", "jccs-sample", "jccs_sample.addon:ADDON", None), "fields")
        Assertion(candidate.import_manifest() is manifest, "import_manifest")
        Assertion.eq(candidate.location, OFFICIAL_ADDONS_DIRECTORY / "jccs-sample" / "jccs_sample", "package directory")


def JT_sample_examples() -> None:
    """
        Every example of every rule of the sample addon passes with the addon registries; a broken expectation fails.

        Returns
        ----------
        None
            Nothing.
    """
    with restored_imports():
        from jccs_api._rulesets import package_catalog

        addons: AddonSet = fixture_addon_set("sample")
        catalog: Any = package_catalog(addons.get("sample").manifest, addons)
        Assertion.eq(sorted(rule.code for rule in catalog.rules.values()), ["SMP-L1", "SMP-N1", "SMP-S1", "SMP-S2", "SMS-L1"], "rules")
        for rule in catalog.rules.values():
            for result in run_addon_rule_examples(rule, addons, catalog.rulesets):
                Assertion(result.passed, f"{rule.id} {result.example_id}: {result.problems}")
        with addon_sandbox() as sandbox:
            directory = sandbox.sample_copy({"rulesets/sample/style/keyword_case.ini": (("main.smp:2:1:case", "main.smp:2:2:case"),)})
            broken: AddonSet = load_addons((parse_requirement("sample"),), sandbox.candidates(directory))
            copy: Any = package_catalog(broken.get("sample").manifest, broken)
            rule: Any = next(item for item in copy.rules.values() if item.code == "SMP-S1")
            problems: list[str] = [problem for result in run_addon_rule_examples(rule, broken, copy.rulesets) for problem in result.problems]
            Assertion.eq(problems, ["missing main.smp:2:2:case", "unexpected main.smp:2:1:case"], "broken example")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the official addon fixtures (sources/addons/testing.py, ADD-15) and of the addon example runner.
JTT_JCCS_ADDONS_Fixtures: JarTest = JarTest()
JTT_JCCS_ADDONS_Fixtures.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_ADDONS_Fixtures.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_ADDONS_Fixtures))
