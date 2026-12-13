"""
    Module primitives (plan 27, section 7.4): imports, exports, the export graph, the global scope. Everything that
    crosses files (resolved specifiers, importers of each exported name, exports of other modules, entry points, which
    files are modules) is read from the module index (`project_view(run).index("typescript")`), linked from the facts
    of every file before the process pool forks: serial and `--parallel` runs read the same data.
"""
import re
from collections.abc import Iterator, Mapping
from typing import Any

from jccs_api.primitives import ArgumentSpec, ArgumentType, CheckRun, Finding, Layer, Primitive, node_finding, project_view, token_finding
from jccs_typescript.constants import LANGUAGE, LANGUAGES
from jccs_typescript.facts import glob_pattern
from jccs_typescript.nodes import FUNCTION_LIKE_KINDS, TsNode
from jccs_typescript.primitives.declarations import is_ambient, name_node, statements_of, ts_units, unwrap
from jccs_typescript.scopes import Binding, ScopeModel, scopes
from jccs_typescript.unit import TypeScriptUnit, project_memo


__all__ = ["PRIMITIVES", "ExportGraph", "Exports", "GlobalScope", "Imports", "exported_items", "is_relative"]


# Values of the `check` parameter of `typescript:imports`.
IMPORT_CHECKS: tuple[str, ...] = ("default_import", "require_call", "type_only_value_use", "jspb_named", "relative_project")

# Values of the `check` parameter of `typescript:export_graph`.
GRAPH_CHECKS: tuple[str, ...] = ("unused_exports", "unexported_api_types", "type_reexports", "explicit_generic_arguments")

# Values of the `check` parameter of `typescript:global_scope`.
GLOBAL_CHECKS: tuple[str, ...] = ("declare_global", "script_declarations", "global_assignment")

# Default pattern of the module specifiers of Apps JSPB protos (`typescript:imports` jspb_named).
DEFAULT_JSPB_PATTERN: str = r"(?:_pb|_jspb|_proto)(?:\.js)?$"

# Names of the global object.
GLOBAL_OBJECT_NAMES: frozenset[str] = frozenset({"window", "globalThis", "self", "global"})

# Declaration kinds of the facts that are types only (re-exported with `export type`).
TYPE_ONLY_KINDS: frozenset[str] = frozenset({"interface", "type"})

# Binding kinds of the declarations whose names an exported API may show.
API_TYPE_KINDS: frozenset[str] = frozenset({"interface", "type", "class", "enum"})

# Keywords of mutable variable declarations.
MUTABLE_KEYWORDS: frozenset[str] = frozenset({"let", "var"})

# Project memo key of the (origin path, local name) pairs exported by an entry point.
PUBLIC_KEY: str = "typescript:public_exports"

# Prefixes of relative module specifiers.
RELATIVE_PREFIXES: tuple[str, ...] = ("./", "../")


def is_relative(specifier: str) -> bool:
    """
        Whether a module specifier is relative (`./x`, `../x`, `.`, `..`).

        Parameters
        ----------
        specifier : str
            The specifier.

        Returns
        ----------
        bool
            True for a relative specifier.
    """
    return specifier.startswith(RELATIVE_PREFIXES) or specifier in (".", "..")


def _check(run: CheckRun, default: str) -> str:
    """
        The `check` parameter of a run.

        Parameters
        ----------
        run : CheckRun
            The run.
        default : str
            Value when unset.

        Returns
        ----------
        str
            The check.
    """
    return str(run.parameters.get("check", default))


def _layer_of(check: Any, project_checks: frozenset[str], default: str) -> Layer:
    """
        Layer of a check whose `check` parameter decides whether it reads the module index.

        Parameters
        ----------
        check : Any
            The check definition.
        project_checks : frozenset[str]
            Values that read the index.
        default : str
            Default value of `check`.

        Returns
        ----------
        Layer
            PROJECT or SYNTAX.
    """
    written: Any = check.parameters.get("check")
    if written is not None and getattr(written, "reference", None) is not None:
        return Layer.PROJECT
    value: Any = getattr(written, "value", None) if written is not None else default
    return Layer.PROJECT if value in project_checks else Layer.SYNTAX


def _import_statement(node: TsNode | None) -> TsNode | None:
    """
        The import declaration a node belongs to.

        Parameters
        ----------
        node : TsNode | None
            A node of an import (specifier, identifier).

        Returns
        ----------
        TsNode | None
            The `import_declaration` or `import_equals`, or None.
    """
    while node is not None and node.kind not in ("import_declaration", "import_equals"):
        node = node.parent
    return node


def _module_string(statement: TsNode) -> TsNode:
    """
        The specifier string node of an import or export with a module (else the statement).

        Parameters
        ----------
        statement : TsNode
            The statement.

        Returns
        ----------
        TsNode
            The node to report at.
    """
    for child in statement.children:
        if child.kind == "string":
            return child
    return statement


# ---------------------------------------------------------------------------
# typescript:imports
# ---------------------------------------------------------------------------

class Imports(Primitive):
    """
        Imports (TSGOOGLE-S5, S7, S10, S17, S24). `check`:
        - `default_import`: a default import (`import X from`, `import {default as X} from`);
        - `require_call`: a call of an unshadowed `require`;
        - `type_only_value_use`: a name imported with `import type` (or an inline `type`) used as a value;
        - `jspb_named`: a namespace or default import of a module matching `jspb_pattern` (Apps JSPB protos);
        - `relative_project`: a non-relative specifier that resolves to a project file (path alias or `baseUrl`),
          read from the module index; the finding carries the file as its `target` data (plan 28, TS9).
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "imports".
    """

    kind = "imports"
    layer = Layer.PROJECT
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("check", ArgumentType.ENUM, default="default_import", choices=IMPORT_CHECKS, description="What to report."),
        ArgumentSpec("jspb_pattern", ArgumentType.REGEX, default=re.compile(DEFAULT_JSPB_PATTERN), description="Specifiers of JSPB proto modules."),
    )
    data_keys = frozenset({"module", "target"})
    default_message = "{code}: import '{name}'"

    def required_layer(self, check: Any) -> Layer:
        """
            PROJECT for `relative_project` (it resolves specifiers), else SYNTAX.

            Parameters
            ----------
            check : Any
                The check definition.

            Returns
            ----------
            Layer
                The layer.
        """
        return _layer_of(check, frozenset({"relative_project"}), "default_import")

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the imports the `check` parameter asks for.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        check: str = _check(run, "default_import")
        pattern: Any = run.parameters.get("jspb_pattern") or re.compile(DEFAULT_JSPB_PATTERN)
        if isinstance(pattern, str):
            pattern = re.compile(pattern)
        index: Any = project_view(run).index(LANGUAGE) if check == "relative_project" else None
        for source, unit in ts_units(run):
            path: str = source.path
            if check in ("require_call", "type_only_value_use"):
                model: ScopeModel = scopes(unit)
                if check == "require_call":
                    for call in unit.nodes("call"):
                        callee: Any = call.fields.get("callee")
                        if isinstance(callee, TsNode) and callee.kind == "identifier" and callee.name == "require" and model.binding_of(callee) is None:
                            yield node_finding(path, call, name="require", data={"module": _first_string(call)})
                else:
                    yield from _type_only_values(path, model)
                continue
            for statement in unit.nodes("import_declaration"):
                module: Any = statement.fields.get("module")
                if not isinstance(module, str):
                    continue
                if check == "default_import":
                    for node, name in _default_imports(statement):
                        yield node_finding(path, node, name=name, data={"module": module})
                elif check == "jspb_named" and pattern.search(module) and statement.fields.get("form") != "side_effect" \
                        and (statement.fields.get("has_namespace") or statement.fields.get("has_default")):
                    yield node_finding(path, statement, name=module, data={"module": module})
                elif check == "relative_project" and index is not None and not is_relative(module):
                    target: str | None = _project_file(index, path, module)
                    if target is not None:
                        yield node_finding(path, _module_string(statement), name=module, data={"module": module, "target": target})


def _project_file(index: Any, path: str, module: str) -> str | None:
    """
        The project file a non-relative specifier names: through the tsconfig (`paths`, `baseUrl`), or as a path from
        the project root (`src/app/foo`, the absolute imports of the guide). The `relative_project` findings carry it
        as their `target` data (plan 28, TS9), which `typescript:relative_specifier` reads.

        Parameters
        ----------
        index : Any
            The module index.
        path : str
            Importing file.
        module : str
            The specifier.

        Returns
        ----------
        str | None
            The project path of the file, or None for a package or an unknown file.
    """
    resolved: str | None = index.resolve(path, module)
    if resolved is not None:
        return resolved
    resolver: Any = index.data.get("resolver")
    if "/" not in module or module.startswith("@") or resolver is None:
        return None
    found: Any = resolver.file(module.rstrip("/"))
    return str(found) if found is not None else None


def _first_string(call: TsNode) -> str:
    """
        Value of the first argument of a call when it is a string literal.

        Parameters
        ----------
        call : TsNode
            The call.

        Returns
        ----------
        str
            The value, or "".
    """
    arguments: Any = call.fields.get("arguments", ())
    if arguments and isinstance(arguments[0], TsNode) and arguments[0].kind == "string" and arguments[0].first is not None:
        value: Any = arguments[0].first.value
        return value if isinstance(value, str) else ""
    return ""


def _default_imports(statement: TsNode) -> Iterator[tuple[TsNode, str]]:
    """
        Default imports of an import declaration: the default name and `{default as X}` specifiers.

        Parameters
        ----------
        statement : TsNode
            The `import_declaration`.

        Returns
        ----------
        Iterator[tuple[TsNode, str]]
            (node to report at, local name).
    """
    default: Any = statement.fields.get("default")
    if isinstance(default, str):
        node: TsNode = next((child for child in statement.children if child.kind == "identifier" and child.name == default), statement)
        yield node, default
    for specifier in statement.fields.get("specifiers", ()):
        if isinstance(specifier, TsNode) and specifier.fields.get("name") == "default":
            yield specifier, str(specifier.fields.get("local") or "default")


def _type_only_values(path: str, model: ScopeModel) -> Iterator[Finding]:
    """
        Value uses of names imported as types only.

        Parameters
        ----------
        path : str
            File.
        model : ScopeModel
            Scope model.

        Returns
        ----------
        Iterator[Finding]
            One finding per value use.
    """
    for binding in model.bindings:
        if binding.kind != "import" or not binding.type_only:
            continue
        statement: TsNode | None = _import_statement(binding.declaration)
        module: Any = statement.fields.get("module") if statement is not None else None
        for reference in binding.references:
            parent: TsNode | None = reference.node.parent
            if reference.in_type or (parent is not None and parent.kind == "export_specifier"):
                continue
            yield node_finding(path, reference.node, name=binding.name, data={"module": str(module or "")})


# ---------------------------------------------------------------------------
# typescript:exports
# ---------------------------------------------------------------------------

class Exports(Primitive):
    """
        Mutable exports (TSGOOGLE-S15, `check = mutable`): `export let`, `export var`, and `export {x}` of a module-level
        `let` or `var`. Ambient declarations are not reported.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "exports".
    """

    kind = "exports"
    layer = Layer.SYNTAX
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("check", ArgumentType.ENUM, default="mutable", choices=("mutable",), description="What to report."),
    )
    data_keys = frozenset({"keyword"})
    default_message = "{code}: mutable export '{name}'"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report the mutable exports.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        for source, unit in ts_units(run):
            model: ScopeModel | None = None
            for statement in statements_of(unit.tree):
                if statement.kind != "export_declaration":
                    continue
                declaration: Any = statement.fields.get("declaration")
                if isinstance(declaration, TsNode):
                    keyword: Any = declaration.fields.get("keyword")
                    if declaration.kind == "variable_statement" and keyword in MUTABLE_KEYWORDS and not is_ambient(unit, declaration) \
                            and declaration.first is not None:
                        names: str = ", ".join(child.name or "pattern" for child in declaration.children if child.kind == "variable_declarator")
                        yield token_finding(source.path, declaration.first, name=names, node_key=id(declaration), data={"keyword": str(keyword)})
                    continue
                if statement.fields.get("form") != "named" or statement.fields.get("module"):
                    continue
                model = model or scopes(unit)
                for specifier in statement.fields.get("specifiers", ()):
                    local: Any = specifier.fields.get("local")
                    bound: Binding | None = model.module.own(local) if isinstance(local, str) else None
                    if bound is not None and bound.kind in MUTABLE_KEYWORDS and not bound.ambient:
                        yield node_finding(source.path, specifier, name=local, data={"keyword": bound.kind})


# ---------------------------------------------------------------------------
# typescript:export_graph
# ---------------------------------------------------------------------------

def exported_items(unit: TypeScriptUnit) -> list[tuple[str, str, TsNode]]:
    """
        Local exports of a module, from its tree: (exported name, local name, node to report at). Re-exports and
        `export =` are not local exports; overloads give one item per signature.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.

        Returns
        ----------
        list[tuple[str, str, TsNode]]
            The exports, in source order.
    """
    found: list[tuple[str, str, TsNode]] = []
    for statement in statements_of(unit.tree):
        if statement.kind != "export_declaration":
            continue
        form: Any = statement.fields.get("form")
        declaration: Any = statement.fields.get("declaration")
        if form == "default":
            local: Any = declaration.name if isinstance(declaration, TsNode) else None
            target: TsNode = name_node(declaration) if isinstance(declaration, TsNode) and declaration.name else statement
            found.append(("default", local or "default", target))
        elif form == "named" and isinstance(declaration, TsNode):
            if declaration.kind == "variable_statement":
                for declarator in declaration.children:
                    if declarator.kind != "variable_declarator":
                        continue
                    for node in declarator.fields.get("binding").walk() if isinstance(declarator.fields.get("binding"), TsNode) else ():
                        if node.kind == "identifier" and _binds(node):
                            found.append((node.name or "", node.name or "", node))
            elif declaration.name:
                found.append((declaration.name, declaration.name, name_node(declaration)))
        elif form == "named" and not statement.fields.get("module"):
            for specifier in statement.fields.get("specifiers", ()):
                exported: Any = specifier.fields.get("exported")
                local = specifier.fields.get("local")
                if isinstance(exported, str) and isinstance(local, str):
                    found.append((exported, local, specifier))
    return found


def _binds(identifier: TsNode) -> bool:
    """
        Whether an identifier of a binding target names a binding (not a property key of a pattern).

        Parameters
        ----------
        identifier : TsNode
            The identifier.

        Returns
        ----------
        bool
            True for a declared name.
    """
    parent: TsNode | None = identifier.parent
    if parent is None:
        return False
    if parent.kind == "variable_declarator":
        return parent.fields.get("binding") is identifier
    if parent.kind == "binding_element":
        return parent.fields.get("target") is identifier or (parent.fields.get("target") is None and parent.fields.get("property") is identifier)
    return False


def _public_exports(view: Any, index: Any, extra: tuple[str, ...]) -> frozenset[tuple[str, str]]:
    """
        (origin path, local name) of every name an entry point exports (project memo per set of extra globs).

        Parameters
        ----------
        view : Any
            The project view.
        index : Any
            The module index.
        extra : tuple[str, ...]
            Extra entry point globs of the rule.

        Returns
        ----------
        frozenset[tuple[str, str]]
            The public declarations.
    """
    def build() -> frozenset[tuple[str, str]]:
        patterns: list[re.Pattern[str]] = [glob_pattern(glob) for glob in extra]
        paths: set[str] = set(index.data.get("entry_points", ()))
        paths.update(path for path in index.data.get("facts", {}) if any(pattern.match(path) for pattern in patterns))
        found: set[tuple[str, str]] = set()
        for path in sorted(paths):
            for entry in index.exports_of(path).values():
                origin: Any = entry.get("origin")
                local: Any = entry.get("local")
                if isinstance(origin, str) and isinstance(local, str):
                    found.add((origin, local))
        return frozenset(found)
    return project_memo(view, PUBLIC_KEY + "|" + ",".join(extra), build)


def _is_entry(index: Any, path: str, extra: tuple[str, ...]) -> bool:
    """
        Whether a file is an entry point (index, or an extra glob of the rule).

        Parameters
        ----------
        index : Any
            The module index.
        path : str
            Project path.
        extra : tuple[str, ...]
            Extra globs.

        Returns
        ----------
        bool
            True for an entry point.
    """
    return index.is_entry_point(path) or any(glob_pattern(glob).match(path) for glob in extra)


class ExportGraph(Primitive):
    """
        Project-wide export checks (TSGOOGLE-S13, S14, S18, T21, TSCORE-T3). `check`:
        - `unused_exports`: an exported name no other project file imports, of a module that is not an entry point
          (`[addon:typescript] entry_points`, else `package.json`, plus the rule's `entry_points`) and that no entry
          point re-exports;
        - `unexported_api_types`: an interface, type alias, class or enum of the file that is not exported but appears
          in the type of an exported declaration (parameters, return types, non-private members);
        - `type_reexports`: `export {X} from` (or `export {X}` of an import) without `type` where `X` is an interface or a
          type alias of a project module;
        - `explicit_generic_arguments`: a call without type arguments of a function of the file whose type parameter
          appears only in its return type.
        Heuristic: modules outside the project are not known.
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "export_graph".
    """

    kind = "export_graph"
    layer = Layer.PROJECT
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("check", ArgumentType.ENUM, default="unused_exports", choices=GRAPH_CHECKS, description="What to report."),
        ArgumentSpec("entry_points", ArgumentType.LIST, default=(), description="Extra globs of public modules (besides the addon setting)."),
    )
    data_keys = frozenset({"detail"})
    default_message = "{code}: {detail}"

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Run the export check the `check` parameter names.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        check: str = _check(run, "unused_exports")
        view: Any = project_view(run)
        index: Any = view.index(LANGUAGE)
        extra: tuple[str, ...] = tuple(str(item) for item in run.parameters.get("entry_points", ()) if str(item).strip())
        for source, unit in ts_units(run):
            if check == "unused_exports":
                if index is not None:
                    yield from self._unused(source.path, unit, view, index, extra)
            elif check == "unexported_api_types":
                yield from _unexported_api_types(source.path, unit)
            elif check == "type_reexports":
                if index is not None:
                    yield from _type_reexports(source.path, unit, index)
            else:
                yield from _explicit_generic_arguments(source.path, unit)

    @staticmethod
    def _unused(path: str, unit: TypeScriptUnit, view: Any, index: Any, extra: tuple[str, ...]) -> Iterator[Finding]:
        """
            Exports of a module that nothing imports.

            Parameters
            ----------
            path : str
                File.
            unit : TypeScriptUnit
                Unit.
            view : Any
                Project view.
            index : Any
                Module index.
            extra : tuple[str, ...]
                Extra entry point globs.

            Returns
            ----------
            Iterator[Finding]
                Findings.
        """
        if not index.is_module(path) or _is_entry(index, path, extra):
            return
        public: frozenset[tuple[str, str]] = _public_exports(view, index, extra)
        reported: set[str] = set()
        for exported, local, node in exported_items(unit):
            if index.importers_of(path, exported) or (path, local) in public:
                continue
            if exported in reported:
                continue
            reported.add(exported)
            yield node_finding(path, node, name=exported, data={"detail": f"'{exported}' is exported but no other project file imports it"})


def _api_nodes(declaration: TsNode) -> Iterator[TsNode]:
    """
        Type nodes of the public surface of an exported declaration: everything but bodies, initialisers and private
        members.

        Parameters
        ----------
        declaration : TsNode
            The declaration.

        Returns
        ----------
        Iterator[TsNode]
            The `type_reference` nodes.
    """
    skipped: set[int] = set()
    for node in declaration.walk():
        if id(node) in skipped or (node.parent is not None and id(node.parent) in skipped):
            skipped.add(id(node))
            continue
        initializer: Any = node.fields.get("initializer") if node.kind != "binding_element" else None
        if isinstance(initializer, TsNode):
            skipped.add(id(initializer))
        if node.kind == "block" or node.kind == "decorator" or (node.fields.get("visibility") == "private" or node.fields.get("private_name")):
            skipped.add(id(node))
            continue
        if node.kind == "type_reference":
            yield node


def _unexported_api_types(path: str, unit: TypeScriptUnit) -> Iterator[Finding]:
    """
        Types of the file used by its exported API and not exported themselves.

        Parameters
        ----------
        path : str
            File.
        unit : TypeScriptUnit
            Unit.

        Returns
        ----------
        Iterator[Finding]
            Findings.
    """
    model: ScopeModel = scopes(unit)
    if not model.is_module:
        return
    for statement in statements_of(unit.tree):
        declaration: Any = statement.fields.get("declaration") if statement.kind == "export_declaration" else None
        if not isinstance(declaration, TsNode):
            continue
        seen: set[str] = set()
        for reference in _api_nodes(declaration):
            bound: Binding | None = model.binding_of(reference)
            if bound is None or bound.kind not in API_TYPE_KINDS or bound.exported or bound.scope is not model.module or bound.name in seen:
                continue
            seen.add(bound.name)
            label: str = declaration.name or "the export"
            yield node_finding(path, reference, name=bound.name,
                               data={"detail": f"'{bound.name}' appears in the exported API of '{label}'; export it too"})


def _type_reexports(path: str, unit: TypeScriptUnit, index: Any) -> Iterator[Finding]:
    """
        Re-exports of interfaces and type aliases without `type`.

        Parameters
        ----------
        path : str
            File.
        unit : TypeScriptUnit
            Unit.
        index : Any
            Module index.

        Returns
        ----------
        Iterator[Finding]
            Findings.
    """
    model: ScopeModel | None = None
    for statement in statements_of(unit.tree):
        if statement.kind != "export_declaration" or statement.fields.get("type_only") or statement.fields.get("form") not in ("reexport", "named"):
            continue
        if statement.fields.get("declaration") is not None:
            continue
        module: Any = statement.fields.get("module")
        for specifier in statement.fields.get("specifiers", ()):
            if specifier.fields.get("type_only"):
                continue
            source_module: Any = module
            name: Any = specifier.fields.get("local")
            if not isinstance(source_module, str):
                model = model or scopes(unit)
                bound: Binding | None = model.module.own(name) if isinstance(name, str) else None
                if bound is None or bound.kind != "import" or bound.type_only:
                    continue
                importer: TsNode | None = _import_statement(bound.declaration)
                source_module = importer.fields.get("module") if importer is not None and importer.kind == "import_declaration" else None
                name = bound.declaration.fields.get("name") if bound.declaration.kind == "import_specifier" else None
            if not isinstance(source_module, str) or not isinstance(name, str):
                continue
            target: str | None = index.resolve(path, source_module)
            entry: Any = index.exports_of(target).get(name) if target is not None else None
            if entry is not None and entry.get("kind") in TYPE_ONLY_KINDS:
                exported: str = str(specifier.fields.get("exported") or name)
                yield node_finding(path, specifier, name=exported, data={"detail": f"'{exported}' is a type; re-export it with 'export type'"})


def _type_names(node: Any) -> set[str]:
    """
        Names of the type references inside a node.

        Parameters
        ----------
        node : Any
            The node (or None).

        Returns
        ----------
        set[str]
            The names.
    """
    if not isinstance(node, TsNode):
        return set()
    return {item.name for item in node.walk() if item.kind == "type_reference" and item.name}


def _return_only_functions(unit: TypeScriptUnit, model: ScopeModel) -> dict[int, str]:
    """
        Functions of the file (declarations, and `const` arrows or function expressions) with a type parameter that
        only their return type uses, by id of their binding.

        Parameters
        ----------
        unit : TypeScriptUnit
            Unit.
        model : ScopeModel
            Scope model.

        Returns
        ----------
        dict[int, str]
            The name of the return-only type parameter, by binding id.
    """
    found: dict[int, str] = {}
    for function in unit.nodes(*FUNCTION_LIKE_KINDS):
        parameters: list[Any] = list(function.fields.get("type_parameters", ()))
        if not parameters or function.kind not in ("function_declaration", "arrow_function", "function_expression"):
            continue
        used: set[str] = set()
        for parameter in function.fields.get("parameters", ()):
            used |= _type_names(parameter)
        for type_parameter in parameters:
            used |= _type_names(type_parameter.fields.get("constraint")) | _type_names(type_parameter.fields.get("default"))
        returned: set[str] = _type_names(function.fields.get("return_type"))
        only: list[str] = [item.name for item in parameters if item.name in returned and item.name not in used]
        if not only:
            continue
        holder: TsNode = function
        if function.kind != "function_declaration":
            holder = function.parent if function.parent is not None and function.parent.kind == "variable_declarator" else function
            if holder is function:
                continue
        bound: Binding | None = model.binding_of(name_node(holder))
        if bound is not None:
            found[id(bound)] = only[0]
    return found


def _explicit_generic_arguments(path: str, unit: TypeScriptUnit) -> Iterator[Finding]:
    """
        Calls without type arguments of functions of the file with a return-type-only type parameter.

        Parameters
        ----------
        path : str
            File.
        unit : TypeScriptUnit
            Unit.

        Returns
        ----------
        Iterator[Finding]
            Findings.
    """
    model: ScopeModel = scopes(unit)
    functions: dict[int, str] = _return_only_functions(unit, model)
    if not functions:
        return
    for call in unit.nodes("call"):
        callee: Any = unwrap(call.fields.get("callee"))
        if call.fields.get("type_arguments") or not isinstance(callee, TsNode) or callee.kind != "identifier":
            continue
        bound: Binding | None = model.binding_of(callee)
        if bound is not None and id(bound) in functions:
            yield node_finding(path, call, name=callee.name,
                               data={"detail": f"'{callee.name}' infers '{functions[id(bound)]}' from nothing; give the type argument explicitly"})


# ---------------------------------------------------------------------------
# typescript:global_scope
# ---------------------------------------------------------------------------

class GlobalScope(Primitive):
    """
        Names added to the global scope (TSGOOGLE-X15, TSCORE-T1). `check`:
        - `declare_global`: a `declare global` block;
        - `script_declarations`: a top-level declaration of a script file (no import or export, and no
          `moduleDetection = force` in the tsconfig: the module index decides);
        - `global_assignment`: an assignment to a member of the global object (`window.x =`, `globalThis.x =`).
        (ABC -> Primitive)

        Attributes
        ----------
        kind : str
            "global_scope".
    """

    kind = "global_scope"
    layer = Layer.PROJECT
    languages = LANGUAGES
    parameters = (
        ArgumentSpec("check", ArgumentType.ENUM, default="declare_global", choices=GLOBAL_CHECKS, description="What to report."),
    )
    data_keys = frozenset({"detail"})
    default_message = "{code}: {detail}"

    def required_layer(self, check: Any) -> Layer:
        """
            PROJECT for `script_declarations` (the index knows `moduleDetection`), else SYNTAX.

            Parameters
            ----------
            check : Any
                The check definition.

            Returns
            ----------
            Layer
                The layer.
        """
        return _layer_of(check, frozenset({"script_declarations"}), "declare_global")

    def run(self, run: CheckRun) -> Iterator[Finding]:
        """
            Report what adds to the global scope.

            Parameters
            ----------
            run : CheckRun
                Project, files and parameters.

            Returns
            ----------
            Iterator[Finding]
                The problems found.
        """
        check: str = _check(run, "declare_global")
        index: Any = project_view(run).index(LANGUAGE) if check == "script_declarations" else None
        for source, unit in ts_units(run):
            path: str = source.path
            if check == "declare_global":
                for node in unit.nodes("namespace_declaration"):
                    if node.fields.get("global"):
                        yield node_finding(path, node, name="global", data={"detail": "'declare global' adds names to the global scope"})
            elif check == "global_assignment":
                model: ScopeModel = scopes(unit)
                for node in unit.nodes("assignment"):
                    left: Any = unwrap(node.fields.get("left"))
                    head: Any = left.fields.get("object") if isinstance(left, TsNode) and left.kind in ("member_access", "element_access") else None
                    if isinstance(head, TsNode) and head.kind == "identifier" and head.name in GLOBAL_OBJECT_NAMES and model.binding_of(head) is None:
                        label: str = left.name or head.name or "global"
                        yield node_finding(path, left, name=label, data={"detail": f"'{label}' adds a symbol to the global object"})
            else:
                module: bool = index.is_module(path) if index is not None and index.facts_of(path) is not None else scopes(unit).is_module
                if not module:
                    yield from _script_declarations(path, unit)


def _script_declarations(path: str, unit: TypeScriptUnit) -> Iterator[Finding]:
    """
        Top-level declarations of a script file.

        Parameters
        ----------
        path : str
            File.
        unit : TypeScriptUnit
            Unit.

        Returns
        ----------
        Iterator[Finding]
            Findings.
    """
    for statement in statements_of(unit.tree):
        nodes: list[TsNode] = []
        if statement.kind == "variable_statement":
            nodes = [child for child in statement.children if child.kind == "variable_declarator"]
        elif statement.kind in ("function_declaration", "class_declaration", "interface_declaration", "type_alias", "enum_declaration") \
                or (statement.kind == "namespace_declaration" and not statement.fields.get("global") and not statement.fields.get("string_name")):
            nodes = [statement]
        for node in nodes:
            name: str = node.name or "pattern"
            yield node_finding(path, name_node(node) if node.name else node, name=name,
                               data={"detail": f"'{name}' is declared in a script file and becomes global; make the file a module"})


# Primitive instances of this family, in the order of the plan.
PRIMITIVES: tuple[Any, ...] = (Imports(), Exports(), ExportGraph(), GlobalScope())
