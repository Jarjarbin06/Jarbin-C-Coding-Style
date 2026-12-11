from jarbin_toolkit_jartest import JarTest, Assertion

from sources.addons.versions import Requirement, Specifier, parse_requirement, parse_version
from sources.errors.addons import AddonLoadError
from sources.errors.base import error_message
from tests.JT.helpers import expect_error, suite_exit_code


def _key(text: str) -> tuple:
    """
        Sort key of a version that must parse.

        Parameters
        ----------
        text : str
            The version.

        Returns
        ----------
        tuple
            Its key.
    """
    version = parse_version(text)
    Assertion(version is not None, f"'{text}' does not parse")
    return version.key if version is not None else ()


def JT_version_parse() -> None:
    """
        Releases, pre, post and dev parts and local versions parse; trailing zeros and a `v` prefix do not matter.

        Returns
        ----------
        None
            Nothing.
    """
    for text in ("1", "1.2", "1.2.0", "v1.2", "1.0rc1", "1.0a", "2.0.post1", "1.1.dev3", "1.0+local.1", " 1.2 ", "1.0-beta.2"):
        Assertion(parse_version(text) is not None, f"'{text}' refused")
    Assertion.eq(_key("1.2.0"), _key("1.2"), "trailing zero changes the version")
    Assertion.eq(_key("v1.2"), _key("1.2"), "v prefix changes the version")
    Assertion.eq(_key("1.0+abc"), _key("1.0"), "local version is compared")
    Assertion.eq(parse_version(" 1.2 ").release, (1, 2), "release numbers")
    Assertion.eq(str(parse_version("1.2.0")), "1.2.0", "text not kept")


def JT_version_refusals() -> None:
    """
        Text that is not a PEP 440 version is refused (None).

        Returns
        ----------
        None
            Nothing.
    """
    for text in ("", "abc", "1..2", "1.x", "1.0-", "==1.0", "1.0 2"):
        Assertion(parse_version(text) is None, f"'{text}' accepted")


def JT_version_order() -> None:
    """
        dev < pre-releases (a < b < rc) < release < post, and numeric parts compare as numbers.

        Returns
        ----------
        None
            Nothing.
    """
    ordered: list[str] = ["1.0.dev1", "1.0a1", "1.0b2", "1.0rc1", "1.0", "1.0.post1", "1.1", "1.10", "2"]
    for low, high in zip(ordered, ordered[1:]):
        Assertion(_key(low) < _key(high), f"{low} is not before {high}")
    Assertion(_key("1.0a1") < _key("1.0a2"), "pre-release numbers")
    Assertion(_key("1.0rc1") == _key("1.0c1"), "c is rc")


def JT_specifier_contains() -> None:
    """
        Every operator of a specifier, including the `.*` wildcards of == and != and the compatible release ~=.

        Returns
        ----------
        None
            Nothing.
    """
    cases: list[tuple[str, str, str, bool]] = [
        ("==", "1.0", "1.0.0", True), ("==", "1.0", "1.0.1", False), ("!=", "1.0", "1.1", True), ("!=", "1.0", "1.0", False),
        (">=", "1.0", "1.0", True), (">=", "1.0", "0.9", False), ("<=", "1.0", "1.0", True), ("<", "2", "1.9.9", True),
        ("<", "2", "2.0", False), (">", "1.0", "1.0.post1", True), (">", "1.0", "1.0", False),
        ("==", "1.*", "1.4.2", True), ("==", "1.*", "2.0", False), ("!=", "1.*", "2.0", True), ("==", "1.2.*", "1.2", True),
        ("~=", "1.4", "1.9", True), ("~=", "1.4", "2.0", False), ("~=", "1.4", "1.3", False),
        ("~=", "1.4.2", "1.4.9", True), ("~=", "1.4.2", "1.5", False),
    ]
    for operator, bound, version, expected in cases:
        parsed = parse_version(version)
        Assertion.eq(Specifier(operator, bound).contains(parsed), expected, f"{version} {operator}{bound}")
    Assertion.eq(str(Specifier(">=", "1.0")), ">=1.0", "specifier text")


def JT_requirement_parse() -> None:
    """
        A bare name, a name with one or several specifiers (spaces allowed), and the normalised text.

        Returns
        ----------
        None
            Nothing.
    """
    bare: Requirement = parse_requirement("python")
    Assertion.eq((bare.name, bare.specifiers, bare.constraint, str(bare)), ("python", (), "", "python"), "bare name")
    ranged: Requirement = parse_requirement(" cpp >= 1.0 , <2 ")
    Assertion.eq(ranged.name, "cpp", "name")
    Assertion.eq(ranged.constraint, ">=1.0,<2", "constraint")
    Assertion.eq(str(ranged), "cpp>=1.0,<2", "normalised text")
    Assertion.eq(parse_requirement("my-addon==1.*").specifiers, (Specifier("==", "1.*"),), "wildcard kept")


def JT_requirement_accepts() -> None:
    """
        A requirement accepts any version without constraint, else only versions inside every constraint; an
        unparsable installed version is never accepted by a constrained requirement.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion(parse_requirement("python").accepts("anything"), "no constraint refuses")
    ranged: Requirement = parse_requirement("cpp>=1.0,<2")
    Assertion(ranged.accepts("1.5"), "1.5 refused")
    Assertion(not ranged.accepts("2.0"), "2.0 accepted")
    Assertion(not ranged.accepts("0.9"), "0.9 accepted")
    Assertion(not ranged.accepts("not-a-version"), "unparsable version accepted")


def JT_requirement_refusals() -> None:
    """
        Malformed names and constraints, `.*` with an ordering operator and `~=` with a single number are refused
        with AddonLoadError naming where they were written.

        Returns
        ----------
        None
            Nothing.
    """
    for text in ("", "Python", "1python", "python>=", "python>>1", "python=1.0", "python>=1.*", "python~=1", "python>=abc", "a_b"):
        error = expect_error(AddonLoadError, parse_requirement, text, owner="[addons] enable", message=f"'{text}' accepted")
        if error is not None:
            Assertion(error_message(error).startswith("[addons] enable:"), f"owner missing: {error_message(error)}")
            Assertion(bool(error.hint), f"hint missing for '{text}'")
    wildcard = expect_error(AddonLoadError, parse_requirement, "python>=1.*", message="wildcard with >= accepted")
    Assertion(wildcard is not None and wildcard.hint == "Only == and != accept a '.*' version.", "wildcard hint")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/addons/versions.py: versions, specifiers and requirements (PEP 440 subset).
JTT_JCCS_ADDONS_Versions: JarTest = JarTest()
JTT_JCCS_ADDONS_Versions.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_ADDONS_Versions.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_ADDONS_Versions))
