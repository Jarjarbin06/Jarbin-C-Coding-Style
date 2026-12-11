import configparser
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from jccs_python.addon import ADDON

from ..helpers import suite_exit_code
from ..projects import ADDON_DIRECTORY, RULESETS_DIRECTORY, SET_PREFIXES, rule_values


# Start of every `docs_url`: the rule pages of the addon in the repository.
DOCS_ROOT: str = "https://github.com/Jarjarbin06/Jarbin-C-Coding-Style/blob/main/addons/jccs-python/"


def JT_rulesets_prefixes() -> None:
    """
        Each set declares the `<LANGUAGE><RULESET>-` prefix and every rule code of the set carries it.

        Returns
        ----------
        None
            Nothing.
    """
    for set_name, prefix in SET_PREFIXES.items():
        parser: configparser.ConfigParser = configparser.ConfigParser(interpolation=None)
        parser.read(RULESETS_DIRECTORY / set_name / "ruleset.ini", encoding="utf-8")
        Assertion.eq(prefix, "PY" + set_name.upper() + "-", f"{set_name}: <LANGUAGE><RULESET>- form")
        Assertion.eq(parser["ruleset"]["code_prefix"], prefix, f"{set_name}: declared prefix")
        codes: list[str] = [rule_values(path)["code"] for path in sorted((RULESETS_DIRECTORY / set_name).glob("*/*.ini"))]
        Assertion(bool(codes) and all(code.startswith(prefix) and len(code) > len(prefix) for code in codes), f"{set_name}: codes")


def JT_rulesets_codes_and_aliases_unique() -> None:
    """
        Codes and aliases are unique in the language; an alias is the tool code its rule code ends with, and
        `google` has none.

        Returns
        ----------
        None
            Nothing.
    """
    codes: list[str] = []
    aliases: list[str] = []
    for set_name, prefix in SET_PREFIXES.items():
        for path in sorted((RULESETS_DIRECTORY / set_name).glob("*/*.ini")):
            values: dict[str, str] = rule_values(path)
            codes.append(values["code"])
            names: list[str] = [alias.strip() for alias in values["aliases"].split(",") if alias.strip()]
            aliases.extend(names)
            Assertion(all(values["code"] == prefix + alias for alias in names), f"{path.name}: alias of {values['code']}")
            Assertion(set_name != "google" or not names, f"{path.name}: no alias in google")
    Assertion.eq(len(codes), len(set(codes)), "unique codes")
    Assertion.eq(len(aliases), len(set(aliases)), "unique aliases")


def JT_rulesets_cite_their_guide() -> None:
    """
        Every rule cites a section of its own guide in `[standard] ref`.

        Returns
        ----------
        None
            Nothing.
    """
    for set_name in SET_PREFIXES:
        missing: list[str] = [path.name for path in sorted((RULESETS_DIRECTORY / set_name).glob("*/*.ini")) if not rule_values(path)["ref"].strip()]
        Assertion.eq(missing, [], f"{set_name}: rules without [standard] ref")


def JT_rulesets_docs_url_reaches_each_rule() -> None:
    """
        The manifest `docs_url`, filled with the set and the code of a rule, names the page of its set and an anchor
        that the generated page holds.

        Returns
        ----------
        None
            Nothing.
    """
    template: str = ADDON.docs_url or ""
    Assertion(template.startswith(DOCS_ROOT) and "{set}" in template and "{code}" in template, "per-rule template")
    for set_name in SET_PREFIXES:
        for path in sorted((RULESETS_DIRECTORY / set_name).glob("*/*.ini")):
            code: str = rule_values(path)["code"]
            url: str = template.format(set=set_name, code=code, category=path.parent.name, name=path.stem, id=f"{path.parent.name}/{path.stem}")
            page, _, anchor = url.removeprefix(DOCS_ROOT).partition("#")
            text: str = (ADDON_DIRECTORY / Path(page)).read_text(encoding="utf-8") if (ADDON_DIRECTORY / Path(page)).is_file() else ""
            Assertion(f'<a id="{anchor}"></a>' in text, f"{code}: anchor in {page}")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Rulesets of the addon: prefixes, codes, aliases, guide citations and documentation links.
JTT_PYTHON_UNITS_Rulesets: JarTest = JarTest()
JTT_PYTHON_UNITS_Rulesets.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_PYTHON_UNITS_Rulesets.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_PYTHON_UNITS_Rulesets))
