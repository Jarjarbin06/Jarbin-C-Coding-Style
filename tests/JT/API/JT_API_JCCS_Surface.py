import dataclasses
import enum
import importlib
import inspect
import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

import jccs_api
from sources.analysis.project import ProjectContext, build_project_context
from tests.JT.helpers import suite_exit_code


# Public modules of jccs_api (plan 19, section 2.1), in snapshot order.
API_MODULES: tuple[str, ...] = (
    "jccs_api",
    "jccs_api.addon",
    "jccs_api.analysis",
    "jccs_api.frontend",
    "jccs_api.primitives",
    "jccs_api.fixers",
    "jccs_api.naming",
    "jccs_api.errors",
    "jccs_api.testing",
    "jccs_api.docs",
)

# Snapshot of the public surface (API-04): update it with `python -m tests.JT.API.JT_API_JCCS_Surface --update`,
# together with API_REVISION (additions) or API_VERSION (removals).
SNAPSHOT: Path = Path(__file__).with_name("surface.json")

# Re-exports that must be the JCCS objects themselves (plan 19, section 2.2): (public name, internal module, name).
RE_EXPORTS: tuple[tuple[str, str, str], ...] = (
    ("jccs_api.errors.JccsError", "sources.errors.base", "JccsError"),
    ("jccs_api.errors.ConfigError", "sources.errors.config", "ConfigError"),
    ("jccs_api.errors.UsageError", "sources.errors.usage", "UsageError"),
    ("jccs_api.errors.ProjectEnvironmentError", "sources.errors.environment", "ProjectEnvironmentError"),
    ("jccs_api.errors.AddonError", "sources.errors.addons", "AddonError"),
    ("jccs_api.errors.AddonLoadError", "sources.errors.addons", "AddonLoadError"),
    ("jccs_api.errors.InvalidErrorDefinition", "sources.errors.base", "InvalidErrorDefinition"),
    ("jccs_api.errors.ExitCode", "sources.enums", "ExitCode"),
    ("jccs_api.errors.suggestion_hint", "sources.errors.base", "suggestion_hint"),
    ("jccs_api.ExitCode", "sources.enums", "ExitCode"),
    ("jccs_api.JccsError", "sources.errors.base", "JccsError"),
    ("jccs_api.AddonError", "sources.errors.addons", "AddonError"),
    ("jccs_api.analysis.SourceFile", "sources.analysis.source", "SourceFile"),
    ("jccs_api.analysis.Line", "sources.analysis.source", "Line"),
    ("jccs_api.analysis.build_source_file", "sources.analysis.source", "build_source_file"),
    ("jccs_api.analysis.Unit", "sources.languages.frontend", "Unit"),
    ("jccs_api.analysis.CommonNodeKind", "sources.enums", "CommonNodeKind"),
    ("jccs_api.analysis.CommonTokenKind", "sources.enums", "CommonTokenKind"),
    ("jccs_api.frontend.LanguageFrontend", "sources.languages.frontend", "LanguageFrontend"),
    ("jccs_api.frontend.Vocabulary", "sources.languages.frontend", "Vocabulary"),
    ("jccs_api.frontend.Verifier", "sources.languages.frontend", "Verifier"),
    ("jccs_api.frontend.Health", "sources.languages.frontend", "Health"),
    ("jccs_api.frontend.LanguageIndex", "sources.languages.frontend", "LanguageIndex"),
    ("jccs_api.frontend.TextUnit", "sources.languages.frontend", "TextUnit"),
    ("jccs_api.frontend.FileKindSpec", "sources.languages.kinds", "KindSpec"),
    ("jccs_api.primitives.Primitive", "sources.rules.primitives.base", "Primitive"),
    ("jccs_api.primitives.CheckRun", "sources.rules.primitives.base", "CheckRun"),
    ("jccs_api.primitives.Finding", "sources.rules.primitives.base", "Finding"),
    ("jccs_api.primitives.node_finding", "sources.rules.primitives.base", "node_finding"),
    ("jccs_api.primitives.token_finding", "sources.rules.primitives.base", "token_finding"),
    ("jccs_api.primitives.Layer", "sources.enums", "Layer"),
    ("jccs_api.primitives.ArgumentSpec", "sources.rules.arguments", "ArgumentSpec"),
    ("jccs_api.primitives.ArgumentType", "sources.enums", "ArgumentType"),
    ("jccs_api.primitives.ProjectView", "sources.languages.view", "ProjectView"),
    ("jccs_api.fixers.Fixer", "sources.fixers.base", "Fixer"),
    ("jccs_api.fixers.FixContext", "sources.fixers.model", "FixContext"),
    ("jccs_api.fixers.Edit", "sources.fixers.model", "Edit"),
    ("jccs_api.fixers.FixApplicability", "sources.enums", "FixApplicability"),
    ("jccs_api.fixers.IndentStyle", "sources.fixers.model", "IndentStyle"),
    ("jccs_api.fixers.FixProject", "sources.fixers.project", "FixProject"),
    ("jccs_api.fixers.NameUse", "sources.fixers.project", "NameUse"),
    ("jccs_api.naming.NameParts", "sources.fixers.case", "NameParts"),
    ("jccs_api.naming.convert_case", "sources.fixers.case", "convert_case"),
    ("jccs_api.naming.split_name", "sources.fixers.case", "split_name"),
    ("jccs_api.naming.split_words", "sources.fixers.case", "split_words"),
    ("jccs_api.naming.is_reserved_name", "sources.fixers.case", "is_reserved_name"),
)

# Internal types that no public name may be (plan 19, section 2.2): the wide project context and the C model.
INTERNAL_TYPES: tuple[tuple[str, str], ...] = (
    ("sources.analysis.project", "ProjectContext"),
    ("sources.analysis.project", "LazyUnits"),
    ("sources.analysis.unit", "CUnit"),
    ("sources.analysis.facts", "FileFacts"),
    ("sources.analysis.tokens", "Token"),
    ("sources.analysis.syntax", "Node"),
    ("sources.enums", "TokenKind"),
    ("sources.enums", "NodeKind"),
    ("sources.rules.catalog", "RuleCatalog"),
    ("sources.engine.plan", "ActivePlan"),
)

# C indexes of ProjectContext that the read-only view must not expose (plan 19, section 5.3).
C_INDEXES: tuple[str, ...] = (
    "function_definitions", "function_prototypes", "calls", "references", "variables", "typedefs", "macros", "includes",
    "type_names", "facts", "units",
)

# Package prefixes that `import jccs_api` must not load (plan 19, section 11): analysis, engine, rules, fixers.
HEAVY_PREFIXES: tuple[str, ...] = ("sources.analysis", "sources.engine", "sources.rules", "sources.fixers", "sources.languages", "jccs_api.testing")


def _stable(value: Any) -> str:
    """
        Text of a value that does not depend on hash randomisation (sets are sorted).

        Parameters
        ----------
        value : Any
            The value.

        Returns
        ----------
        str
            Its text.
    """
    if isinstance(value, frozenset | set):
        return f"{type(value).__name__}({sorted(repr(item) for item in value)})"
    return repr(value)


def _signature(item: Any) -> str:
    """
        Signature of a callable as text, with stable defaults, or "" when Python cannot tell.

        Parameters
        ----------
        item : Any
            The callable.

        Returns
        ----------
        str
            The signature.
    """
    try:
        signature: inspect.Signature = inspect.signature(item)
    except (TypeError, ValueError):
        return ""
    parameters: list[inspect.Parameter] = []
    for parameter in signature.parameters.values():
        if isinstance(parameter.default, frozenset | set):
            parameter = parameter.replace(default=_Text(_stable(parameter.default)))
        parameters.append(parameter)
    return str(signature.replace(parameters=parameters))


class _Text(str):
    """
        A string shown without quotes in a signature (the stable text of a default value).
        (str)
    """

    def __repr__(self) -> str:
        """
            The text itself.

            Returns
            ----------
            str
                The text.
        """
        return str(self)


def _describe(item: Any) -> dict[str, Any]:
    """
        Description of one public name: kind, signature, base classes, dataclass fields, own public members, enum
        values or constant value.

        Parameters
        ----------
        item : Any
            The exported object.

        Returns
        ----------
        dict[str, Any]
            JSON-compatible description.
    """
    if isinstance(item, type) and issubclass(item, enum.Enum):
        return {"kind": "enum", "bases": [base.__name__ for base in item.__bases__], "members": {member.name: member.value for member in item}}
    if isinstance(item, type):
        members: dict[str, str] = {}
        for name, value in sorted(vars(item).items()):
            if name.startswith("_"):
                continue
            target: Any = value.fget if isinstance(value, property) else value.__func__ if isinstance(value, classmethod | staticmethod) else value
            kind: str = "property" if isinstance(value, property) else "method" if callable(target) else "attribute"
            members[name] = f"{kind} {_signature(target)}".strip() if kind != "attribute" else "attribute"
        for name, annotation in sorted(vars(item).get("__annotations__", {}).items()):
            if not name.startswith("_"):
                members.setdefault(name, "attribute")
        description: dict[str, Any] = {"kind": "class", "bases": [f"{base.__module__}.{base.__qualname__}" for base in item.__bases__], "members": members}
        if dataclasses.is_dataclass(item):
            description["fields"] = [entry.name for entry in dataclasses.fields(item) if not entry.name.startswith("_")]
        return description
    if callable(item):
        return {"kind": "function", "signature": _signature(item)}
    if isinstance(item, int | str | float | bool) or item is None:
        return {"kind": "constant", "value": item}
    if isinstance(item, frozenset | set):
        return {"kind": "constant", "value": sorted(item)}
    return {"kind": "alias", "value": repr(item)}


def describe_surface() -> dict[str, dict[str, Any]]:
    """
        Public surface of jccs_api: every name of `__all__` of every public module, described.

        Returns
        ----------
        dict[str, dict[str, Any]]
            Module -> name -> description.
    """
    surface: dict[str, dict[str, Any]] = {}
    for name in API_MODULES:
        module: ModuleType = importlib.import_module(name)
        surface[name] = {item: _describe(getattr(module, item)) for item in sorted(module.__all__)}
    return surface


# ---------------------------------------------------------------------------
# Surface
# ---------------------------------------------------------------------------

def JT_surface_matches_snapshot() -> None:
    """
        The public surface equals `surface.json` (API-04): any added, removed or changed name, signature, base class
        or field is a visible test change, made together with API_REVISION or API_VERSION.

        Returns
        ----------
        None
            Nothing.
    """
    expected: dict[str, Any] = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    actual: dict[str, Any] = json.loads(json.dumps(describe_surface()))
    Assertion.eq(sorted(actual), sorted(expected), "public modules")
    for module in API_MODULES:
        Assertion.eq(sorted(actual[module]), sorted(expected.get(module, {})), f"names of {module}")
        for name in sorted(set(actual[module]) & set(expected.get(module, {}))):
            Assertion.eq(actual[module][name], expected[module][name], f"description of {module}.{name}")


def JT_surface_all_names_exist() -> None:
    """
        Every name listed in `__all__` exists in its module (API-S1), and no module exports a private name.

        Returns
        ----------
        None
            Nothing.
    """
    for name in API_MODULES:
        module: ModuleType = importlib.import_module(name)
        Assertion(isinstance(module.__all__, list) and len(set(module.__all__)) == len(module.__all__), f"{name}.__all__ is not a list of unique names")
        for item in module.__all__:
            Assertion(hasattr(module, item), f"{name}.{item} is listed but missing")
            Assertion(not item.startswith("_"), f"{name}.{item} is private")


def JT_surface_versions() -> None:
    """
        API_VERSION is 1 for JCCS 3.x and API_REVISION a non-negative integer (plan 19, section 7).

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(jccs_api.API_VERSION, 1, "API_VERSION")
    Assertion(isinstance(jccs_api.API_REVISION, int) and not isinstance(jccs_api.API_REVISION, bool) and jccs_api.API_REVISION >= 0, "API_REVISION")


def JT_surface_typed_package() -> None:
    """
        `py.typed` ships with the package, so type checkers read the annotations of addon code.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion(Path(jccs_api.__file__).with_name("py.typed").is_file(), "jccs_api/py.typed is missing")


# ---------------------------------------------------------------------------
# Re-exports and views
# ---------------------------------------------------------------------------

def JT_reexports_are_the_jccs_objects() -> None:
    """
        A re-exported class or function is the JCCS object itself (plan 19, section 2.2), so `isinstance` and the error
        handling of the application work unchanged.

        Returns
        ----------
        None
            Nothing.
    """
    for public, module, name in RE_EXPORTS:
        owner, _, attribute = public.rpartition(".")
        exported: Any = getattr(importlib.import_module(owner), attribute)
        Assertion(exported is getattr(importlib.import_module(module), name), f"{public} is not {module}.{name}")


def JT_no_internal_type_exported() -> None:
    """
        No public name is the project context, the C unit, facts, tokens, nodes or their enums, the catalog or the plan:
        addons see the generic model and views only.

        Returns
        ----------
        None
            Nothing.
    """
    internal: list[Any] = [getattr(importlib.import_module(module), name) for module, name in INTERNAL_TYPES]
    for name in API_MODULES:
        module: ModuleType = importlib.import_module(name)
        for item in module.__all__:
            value: Any = getattr(module, item)
            Assertion(not any(value is forbidden for forbidden in internal), f"{name}.{item} leaks an internal type")


def JT_project_view_is_narrow() -> None:
    """
        `ProjectView` is a protocol with the members of plan 19 section 5.3 only, and `project_view` wraps a
        `ProjectContext` instead of handing it out: the C indexes stay out of reach.

        Returns
        ----------
        None
            Nothing.
    """
    from jccs_api.primitives import ProjectView, project_view
    from sources.rules.primitives.base import CheckRun

    members: set[str] = {name for name in vars(ProjectView) if not name.startswith("_")}
    Assertion.eq(members, {"root", "files", "unit", "index", "settings"}, "ProjectView members")
    context: ProjectContext = build_project_context({"main.c": b"int main(void)\n{\n    return 0;\n}\n", "Makefile": b"all:\n"})
    run: CheckRun = CheckRun(context, tuple(context.files.values()), {}, None, None, None)  # type: ignore[arg-type]
    view: Any = project_view(run)
    Assertion(view is not context and isinstance(view, ProjectView), "project_view must wrap the context")
    Assertion(not any(hasattr(view, name) for name in C_INDEXES), "the view exposes a C index")
    Assertion.eq([source.path for source in view.files("c")], ["main.c"], "files of a language")
    Assertion.eq([source.path for source in view.files(kinds=("make",))], ["Makefile"], "files of a kind")
    Assertion(view.unit("main.c") is not None and view.unit("Makefile") is not None, "units")
    Assertion(view.index("c") is not None and view.index("python") is None, "indexes")
    Assertion.eq(dict(view.settings("python")), {}, "settings of an absent section")
    Assertion.eq(view.root, Path("."), "root")


def JT_fix_project_is_narrow() -> None:
    """
        The project view of a fix context (`jccs_api.fixers.FixProject`) exposes no C index of `ProjectContext` and no
        internal type: its C answers are names, paths and `NameUse` positions.

        Returns
        ----------
        None
            Nothing.
    """
    from jccs_api.fixers import FixProject, NameUse

    context: ProjectContext = build_project_context({"main.c": b"int helper(void);\nint main(void)\n{\n    return helper();\n}\n"})
    view: Any = FixProject(context, "main.c")
    Assertion(not any(hasattr(view, name) for name in C_INDEXES), "the fix view exposes a C index")
    Assertion(all(type(use) is NameUse for use in view.callers("helper")) and view.callers("helper"), "calls are NameUse")
    Assertion(not hasattr(view, "context"), "the project context is not a public member")


def JT_edit_names_its_file() -> None:
    """
        `jccs_api.fixers.Edit` names its file in `path` (plan 28, C6): "" (the default) for the file of the diagnostic,
        a project path for another file of a multi-file fix; an edit stays an ordered, hashable value.

        Returns
        ----------
        None
            Nothing.
    """
    from jccs_api.fixers import Edit

    own: Edit = Edit(4, 12, "new_name")
    other: Edit = Edit(4, 12, "new_name", "include/lib.h")
    Assertion.eq((own.path, other.path), ("", "include/lib.h"), "path of the edits")
    Assertion(own != other and len({own, other}) == 2, "edits of two files differ")
    Assertion.eq(sorted([other, Edit(0, 1, "x")]), [Edit(0, 1, "x"), other], "edits sort by offset")


def JT_project_view_fast_path() -> None:
    """
        `project_view` hands back a `ContextView` as is, wraps a `ProjectContext` without the protocol check, keeps
        another object that has the `ProjectView` members, and wraps an object that has not.

        Returns
        ----------
        None
            Nothing.
    """
    from types import SimpleNamespace

    from jccs_api.primitives import ProjectView, project_view
    from sources.languages.view import ContextView

    context: ProjectContext = build_project_context({"main.c": b"int x;\n"})
    view: Any = ContextView(context)
    Assertion(project_view(SimpleNamespace(project=view)) is view, "a ContextView is wrapped again")  # type: ignore[arg-type]
    wrapped: Any = project_view(SimpleNamespace(project=context))  # type: ignore[arg-type]
    Assertion(type(wrapped) is ContextView and wrapped.context is context, "a ProjectContext is not wrapped")
    custom: Any = SimpleNamespace(root=Path("."), files=lambda *args: (), unit=lambda path: None, index=lambda language: None, settings=lambda name: {})
    Assertion(isinstance(custom, ProjectView) and project_view(SimpleNamespace(project=custom)) is custom, "a custom view is wrapped")  # type: ignore[arg-type]
    other: Any = SimpleNamespace(files={})
    Assertion(type(project_view(SimpleNamespace(project=other))) is ContextView, "an object that is not a view is not wrapped")  # type: ignore[arg-type]


def JT_import_is_light() -> None:
    """
        `import jccs_api` loads no analysis, engine, rule or fixer module (plan 19, section 11), so a manifest import
        stays cheap (plan 18, ADD-07).

        Returns
        ----------
        None
            Nothing.
    """
    code: str = "import sys, jccs_api; print('\\n'.join(sorted(name for name in sys.modules if name.startswith(('sources', 'jccs_api')))))"
    result: subprocess.CompletedProcess[str] = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60,
                                                              cwd=Path(jccs_api.__file__).parents[1], check=False)
    Assertion.eq(result.returncode, 0, f"import failed: {result.stderr.strip()}")
    loaded: list[str] = [name for name in result.stdout.split() if name.startswith(HEAVY_PREFIXES)]
    Assertion.eq(loaded, [], "heavy modules imported by `import jccs_api`")


def JT_sources_never_imports_jccs_api() -> None:
    """
        `sources` never imports `jccs_api` (API-03; `sources/addons/` will be the only exception).

        Returns
        ----------
        None
            Nothing.
    """
    root: Path = Path(jccs_api.__file__).parents[1] / "sources"
    offenders: list[str] = []
    for path in sorted(root.rglob("*.py")):
        if path.relative_to(root).parts[0] == "addons":
            continue
        text: str = path.read_text(encoding="utf-8")
        if "import jccs_api" in text or "from jccs_api" in text:
            offenders.append(str(path.relative_to(root)))
    Assertion.eq(offenders, [], "modules of sources importing jccs_api")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the public surface of jccs_api (plan 19, sections 2, 3 and 9).
JTT_JCCS_API_Surface: JarTest = JarTest()
JTT_JCCS_API_Surface.fetch()

if __name__ == "__main__":
    if sys.argv[1:] == ["--update"]:
        SNAPSHOT.write_text(json.dumps(describe_surface(), indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"written: {SNAPSHOT}")
        raise SystemExit(0)
    JTT_EXIT_CODE: int = JTT_JCCS_API_Surface.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_API_Surface))
