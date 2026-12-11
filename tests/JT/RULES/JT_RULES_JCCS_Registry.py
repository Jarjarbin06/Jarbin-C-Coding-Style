from jarbin_toolkit_jartest import JarTest, Assertion

from sources.constants import BUILTIN_PACKAGE
from sources.errors.internal import RegistryError
from sources.registries.registry import Entry, Registry, split_qualified
from sources.rules.primitives.registry import PRIMITIVE_REGISTRY, PRIMITIVES, vanilla_primitive_registry
from tests.JT.helpers import expect_error, suite_exit_code


def _registry() -> Registry[int]:
    """
        A registry with two vanilla items and an addon item sharing a bare name with one of them.

        Returns
        ----------
        Registry[int]
            The open registry: `jccs:alpha` (1), `jccs:beta` (2), `demo:alpha` (3), `demo:gamma` (4).
    """
    registry: Registry[int] = Registry("widget")
    registry.register(BUILTIN_PACKAGE, "alpha", 1, origin="builtin")
    registry.register(BUILTIN_PACKAGE, "beta", 2, origin="builtin")
    registry.register("demo", "alpha", 3, origin="addon:demo")
    registry.register("demo", "gamma", 4, origin="addon:demo")
    return registry


def JT_registry_register_and_get() -> None:
    """
        Registered items are found by qualified name, with their package, bare name and origin, and listed in
        registration order, optionally for one package.

        Returns
        ----------
        None
            Nothing.
    """
    registry: Registry[int] = _registry()
    Assertion.eq((registry.get("jccs:alpha"), registry.get("demo:alpha")), (1, 3), "invalid lookup")
    entry: Entry[int] = registry.entry("demo:gamma")
    Assertion.eq((entry.package, entry.name, entry.item, entry.origin, entry.qualified), ("demo", "gamma", 4, "addon:demo", "demo:gamma"), "invalid entry")
    Assertion("jccs:beta" in registry and "demo:beta" not in registry and "beta" not in registry, "invalid membership")
    Assertion.eq([item.qualified for item in registry.items()], ["jccs:alpha", "jccs:beta", "demo:alpha", "demo:gamma"], "invalid order")
    Assertion.eq([item.qualified for item in registry.items("demo")], ["demo:alpha", "demo:gamma"], "invalid package filter")
    Assertion.eq(list(registry.items("missing")), [], "unknown package listed items")


def JT_registry_freeze() -> None:
    """
        `freeze` returns the registry and closes registration; lookups keep working.

        Returns
        ----------
        None
            Nothing.
    """
    registry: Registry[int] = _registry()
    Assertion(not registry.frozen and registry.freeze() is registry and registry.frozen, "invalid freeze")
    error: RegistryError | None = expect_error(RegistryError, registry.register, "demo", "delta", 5, origin="addon:demo", message="registration after freeze")
    Assertion(error is not None and "frozen" in str(error) and "demo:delta" in str(error), "invalid freeze message")
    Assertion.eq(registry.get("demo:gamma"), 4, "lookup after freeze")


def JT_registry_duplicate() -> None:
    """
        A second registration of a qualified name is refused and names both origins; the same bare name in two
        packages is allowed.

        Returns
        ----------
        None
            Nothing.
    """
    registry: Registry[int] = _registry()
    error: RegistryError | None = expect_error(RegistryError, registry.register, BUILTIN_PACKAGE, "alpha", 9, origin="addon:other", message="duplicate accepted")
    Assertion(error is not None and "registered twice" in str(error) and "builtin" in str(error) and "addon:other" in str(error), "invalid duplicate message")
    Assertion.eq(registry.get("jccs:alpha"), 1, "duplicate replaced the first item")


def JT_registry_resolution_order() -> None:
    """
        A qualified name is looked up as is; a bare name in the packages given, in order (vanilla only by default, the
        addon first then vanilla inside an addon rule, REG-03); a bare name never reaches a package not listed.

        Returns
        ----------
        None
            Nothing.
    """
    registry: Registry[int] = _registry()
    Assertion.eq(registry.resolve("alpha").qualified, "jccs:alpha", "bare name not resolved in jccs")
    Assertion.eq(registry.resolve("alpha", packages=("demo", BUILTIN_PACKAGE)).qualified, "demo:alpha", "addon not searched first")
    Assertion.eq(registry.resolve("beta", packages=("demo", BUILTIN_PACKAGE)).qualified, "jccs:beta", "vanilla not searched after the addon")
    Assertion.eq(registry.resolve("demo:alpha").item, 3, "qualified name not resolved as is")
    Assertion.eq(registry.resolve(" jccs:beta ").item, 2, "qualified name with spaces")
    expect_error(RegistryError, registry.resolve, "gamma", message="bare addon name resolved from a vanilla rule")
    expect_error(RegistryError, registry.resolve, "jccs:gamma", packages=("demo", BUILTIN_PACKAGE), message="qualified name resolved in another package")
    Assertion.eq((split_qualified("demo:alpha"), split_qualified("alpha")), (("demo", "alpha"), (None, "alpha")), "invalid split")


def JT_registry_suggestions() -> None:
    """
        An unknown name gives close qualified names taken from every package.

        Returns
        ----------
        None
            Nothing.
    """
    registry: Registry[int] = _registry()
    error: RegistryError | None = expect_error(RegistryError, registry.resolve, "gama", message="unknown name resolved")
    Assertion(error is not None and error.suggestions == ("demo:gamma",) and "Unknown widget 'gama'" in str(error), "invalid suggestion")
    error = expect_error(RegistryError, registry.get, "jccs:bta", message="unknown qualified name found")
    Assertion(error is not None and error.suggestions == ("jccs:beta",), "invalid qualified suggestion")
    Assertion.eq(registry.suggestions("zzz"), (), "suggestion for an unrelated name")


def JT_registry_vanilla_primitives() -> None:
    """
        PRIMITIVE_REGISTRY holds every vanilla primitive once, under `jccs`, with the origin `builtin`, and is frozen;
        `vanilla_primitive_registry` gives an open copy.

        Returns
        ----------
        None
            Nothing.
    """
    entries: list[Entry] = list(PRIMITIVE_REGISTRY.items())
    Assertion.eq({entry.name: entry.item for entry in entries}, dict(PRIMITIVES), "registry and PRIMITIVES differ")
    Assertion(all(entry.package == BUILTIN_PACKAGE and entry.origin == "builtin" for entry in entries), "invalid package or origin")
    Assertion.eq(len({entry.qualified for entry in entries}), len(entries), "a primitive has two qualified names")
    Assertion(PRIMITIVE_REGISTRY.frozen, "PRIMITIVE_REGISTRY is open")
    copy: Registry = vanilla_primitive_registry()
    copy.register("demo", "text_regex", PRIMITIVES["text_regex"], origin="addon:demo")
    Assertion("demo:text_regex" in copy and "demo:text_regex" not in PRIMITIVE_REGISTRY, "the copy is shared")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the registries (sources/registries/registry.py) and the vanilla primitive registry (plan 21).
JTT_JCCS_RULES_Registry: JarTest = JarTest()
JTT_JCCS_RULES_Registry.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_RULES_Registry.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_RULES_Registry))
