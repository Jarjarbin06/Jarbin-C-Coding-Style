import re
from typing import Any

from sources.constants import CATEGORY_PAGES, PROGRAM_VERSION, REPOSITORY_FILE_URL
from sources.rules.definition import RuleDefinition


def heading_anchor(heading: str) -> str:
    """
        Anchor GitHub generates for a heading.

        Parameters
        ----------
        heading : str
            Heading text, as written.

        Returns
        ----------
        str
            The anchor, without `#`.
    """
    return re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-")


def category_page(category: str) -> str:
    """
        File name (without extension) of the reference page of a category.

        Parameters
        ----------
        category : str
            Category directory.

        Returns
        ----------
        str
            The name.
    """
    return CATEGORY_PAGES.get(category, category.replace("_", "-"))


def rule_heading(rule: RuleDefinition) -> str:
    """
        Section heading of a rule in its reference page: code and title (title only when the rule has no short code).

        Parameters
        ----------
        rule : RuleDefinition
            A rule.

        Returns
        ----------
        str
            The heading text.
    """
    return rule.title if rule.code == rule.id else f"{rule.code} {rule.title}"


def rule_order(rule: RuleDefinition) -> tuple[Any, ...]:
    """
        Sort key of rules: code letters, then code number (natural order: C-G9 before C-G10), then ID.

        Parameters
        ----------
        rule : RuleDefinition
            A rule.

        Returns
        ----------
        tuple[Any, ...]
            The key.
    """
    match: re.Match[str] | None = re.fullmatch(r"([A-Za-z-]*?)(\d+)", rule.code)
    if match is None:
        return (1, rule.code, 0, rule.id)
    return (0, match.group(1), int(match.group(2)), rule.id)


def repository_link(path: str) -> str:
    """
        Link to a file of the repository at the tag of the running version.

        Parameters
        ----------
        path : str
            Path inside the repository.

        Returns
        ----------
        str
            The URL.
    """
    return REPOSITORY_FILE_URL.format(version=PROGRAM_VERSION, path=path)


def reference_link(rule: RuleDefinition, addons: Any = None) -> str | None:
    """
        Documentation link of a rule (plan 15, section 4.2): its `docs_url`, else the `docs_url` template of the
        manifest of its addon (plan 18, section 11.3), else the generated reference page of a built-in rule
        (`docs/reference/rules/<set>/<category>.md`, plan 22 section 10) at the tag of the running version, else None.

        Parameters
        ----------
        rule : RuleDefinition
            A rule.
        addons : Any
            `AddonSet` the rule was loaded with (None: vanilla).

        Returns
        ----------
        str | None
            The URL.
    """
    if rule.docs_url:
        return rule.docs_url
    addon: Any = addons.get(rule.package) if addons is not None and rule.from_addon else None
    if addon is not None and addon.manifest.docs_url:
        return addon.manifest.docs_url.format(category=rule.category, name=rule.name, code=rule.code, id=rule.id,
                                              set=rule.ruleset or "")
    if not rule.builtin or rule.ruleset is None:
        return None
    return repository_link(f"docs/reference/rules/{rule.ruleset}/{category_page(rule.category)}.md") + "#" + heading_anchor(rule_heading(rule))
