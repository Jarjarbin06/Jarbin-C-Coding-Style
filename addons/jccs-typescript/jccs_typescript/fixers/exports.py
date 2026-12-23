"""
    Multi-file fixers of exported names (plan 28, C6): the project rename of an exported name (T-11), called by the
    `rename` fixer, and `named_export` (T-42), which turns a default export into a named export. Both edit the file of
    the diagnostic and every project file that imports the name (named import specifiers, default imports,
    `export {x} from` chains, `export *` chains, namespace accesses `ns.X`), in one fix whose other edits carry their
    path (`Edit.path`).

    Refused: a public entry point anywhere on the chain (importers outside the project), a module loaded by `require`,
    `import()` or `import("m").T`, a namespace re-export (`export * as ns from`), a namespace import used other than as
    `ns.X`, a new name the module already exports, merged declarations, `declare global` and script globals, and for
    T-42 the files of frameworks that need a default export.

    Proofs, run before the fix is proposed: the file of the diagnostic by `TypeScriptVerifier.bindings_proof` (T-11)
    or the removal proof (T-42); each importer by `bindings_proof` with the renames (T-11) or by the import-table proof
    (T-42: the same local names, each bound to the new export, nothing else changed); and all of them by a re-run of
    the `ModuleIndex` over the fixed files (`index_proof`): every import and re-export of the touched modules resolves
    to the same declaration, under the new name.

    Single-file export fixes of plan 28 M6 live here too: `export_after_destructuring` (T-37) and `remove_export` (T-41,
    which reads the module index again before it proposes the fix).
"""
import re
from collections.abc import Mapping
from typing import Any

from jccs_api.analysis import build_source_file
from jccs_api.fixers import Edit, FixContext, Fixer
from jccs_typescript.constants import (ALL_NAMES, ASSIGNMENT_NAME, DEFAULT_NAME, JSX_ELEMENT_KINDS, LANGUAGE, LANGUAGES, PROJECT_KINDS, RENAME_PUBLIC_PARAMETER,
                                       VALUE)
from jccs_typescript.facts import ModuleIndex, TsFacts, build_facts, build_index, glob_pattern
from jccs_typescript.fixers.proofs import apply_edits, line_indent, removal_proven, span_proven
from jccs_typescript.fixers.rename import binding_rename, file_refusal, key_collision, member_token, name_refusal, proven_rename
from jccs_typescript.lexer import TsToken
from jccs_typescript.nodes import TsNode
from jccs_typescript.primitives.modules import _binds, exported_items
from jccs_typescript.scopes import Binding, ScopeModel, scopes
from jccs_typescript.unit import TypeScriptUnit, analyse_source
from jccs_typescript.verifier import TypeScriptVerifier


__all__ = ["ExportAfterDestructuring", "FIXERS", "NamedExport", "RemoveExport", "index_proof", "module_index", "project_rename", "public_binding"]


# Import forms that load a whole module at run time or by type, whose member names a fix cannot follow.
LOADING_FORMS: frozenset[str] = frozenset({"require", "dynamic", "type_import"})

# Files of frameworks that load the default export of a module by convention (routes, pages, layouts, stories,
# configuration files, middleware): `named_export` leaves them alone (plan 28, T-42).
FRAMEWORK_DEFAULT_GLOBS: tuple[str, ...] = (
    "**/pages/**", "**/app/**/page.*", "**/app/**/layout.*", "**/app/**/template.*", "**/app/**/loading.*", "**/app/**/error.*",
    "**/app/**/not-found.*", "**/app/**/route.*", "**/routes/**", "*.stories.*", "*.config.*", "**/middleware.*",
)

# Key of `export_changes` for a name a module starts to export: the default export made named, which an `export *`
# re-exporter now passes on (it passed no default before).
ADDED_NAME: str = ""

# Declaration kinds of a default export that `named_export` turns into a named export (they have a name).
NAMED_DEFAULT_KINDS: frozenset[str] = frozenset({"function_declaration", "class_declaration", "interface_declaration"})

# Texts of the tokens the removal proof of `named_export` lets the fix remove, by form.
REMOVED_DEFAULT: frozenset[str] = frozenset({"default"})

# Texts removed when `export {x as default}` becomes `export {x}`.
REMOVED_ALIAS: frozenset[str] = frozenset({"as", "default"})


def module_index(context: FixContext) -> ModuleIndex | None:
    """
        The module index of the project of a fix context (C5), or None without a project view.

        Parameters
        ----------
        context : FixContext
            The context.

        Returns
        ----------
        ModuleIndex | None
            The index, or None.
    """
    project: Any = getattr(context, "project", None)
    if project is None or not getattr(project, "available", False):
        return None
    try:
        index: Any = project.index(LANGUAGE)
    except Exception:  # noqa: BLE001 - a missing index only makes the fixer refuse
        return None
    return index if isinstance(index, ModuleIndex) else None


def _significant_after(unit: TypeScriptUnit, token: TsToken) -> TsToken | None:
    """
        The first significant token after a token.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        token : TsToken
            The token.

        Returns
        ----------
        TsToken | None
            The token, or None.
    """
    for item in unit.tokens[token.index + 1:]:
        if item.is_significant:
            return item
    return None


def _changed_unit(unit: TypeScriptUnit, edits: tuple[Edit, ...]) -> TypeScriptUnit:
    """
        Unit of a file with edits applied (same path, kind, language and byte order mark).

        Parameters
        ----------
        unit : TypeScriptUnit
            Unit of the original text.
        edits : tuple[Edit, ...]
            The edits, offsets in that text.

        Returns
        ----------
        TypeScriptUnit
            The unit of the fixed text.
    """
    original: Any = unit.source
    raw: bytes = (("﻿" if original.has_bom else "") + apply_edits(original.text, edits)).encode("utf-8", "surrogateescape")
    return analyse_source(build_source_file(original.path, raw, kind=original.kind, language=original.language))


def _unique(edits: list[Edit]) -> tuple[Edit, ...] | None:
    """
        Edits sorted by offset without duplicates, or None when two of them overlap.

        Parameters
        ----------
        edits : list[Edit]
            The edits.

        Returns
        ----------
        tuple[Edit, ...] | None
            The edits, or None.
    """
    found: dict[tuple[int, int], Edit] = {}
    for edit in edits:
        known: Edit | None = found.get((edit.start, edit.end))
        if known is not None and known.replacement != edit.replacement:
            return None
        found[(edit.start, edit.end)] = edit
    ordered: list[Edit] = sorted(found.values(), key=lambda item: (item.start, item.end))
    for first, second in zip(ordered, ordered[1:]):
        if second.start < first.end:
            return None
    return tuple(ordered)


def export_changes(index: ModuleIndex, path: str, changes: Mapping[str, str]) -> dict[str, dict[str, str]] | str:
    """
        The exported names a change renames in each module (phase 1 of a cross-file fix): the module of the fix, then
        every module that re-exports a renamed name under the same name (`export {x} from`, `import {x}` then
        `export {x}`, `export *`), transitively; an `export *` of a default export made named starts to export the
        name (key ADDED_NAME). Refused: a public entry point, a module that already exports a new
        name, a module loaded by `require`, `import()` or `import("m").T`, and a namespace re-export.

        Parameters
        ----------
        index : ModuleIndex
            The module index.
        path : str
            The module of the fix.
        changes : Mapping[str, str]
            Its exported names: old -> new (`default` -> name for T-42).

        Returns
        ----------
        dict[str, dict[str, str]] | str
            Renamed exported names by module path, or the reason of the refusal.
    """
    found: dict[str, dict[str, str]] = {path: dict(changes)}
    queue: list[str] = [path]
    while queue:
        module: str = queue.pop(0)
        if index.is_entry_point(module):
            return f"{module} is a public entry point"
        renamed: dict[str, str] = found[module]
        exported: frozenset[str] = index.exported_names(module)
        if ASSIGNMENT_NAME in exported:
            return f"{module} has an export assignment"
        for new in renamed.values():
            if new in exported:
                return f"{module} already exports '{new}'"
        for importer in index.module_importers_of(module):
            facts: TsFacts | None = index.facts_of(importer)
            if facts is None or importer == module:
                return f"{importer} is not indexed"
            for item in facts.imports:
                if index.resolve(importer, item.get("module") or "") == module and item.get("form") in LOADING_FORMS:
                    return f"{importer} loads {module} with {item.get('form')}"
            for item in facts.reexports:
                if index.resolve(importer, item.get("module") or "") != module:
                    continue
                if item.get("form") == "star":
                    if item.get("alias"):
                        return f"{importer} re-exports {module} as a namespace"
                    passed: dict[str, str] = {old: new for old, new in renamed.items() if old not in (DEFAULT_NAME, ASSIGNMENT_NAME)}
                    if DEFAULT_NAME in renamed:
                        passed[ADDED_NAME] = renamed[DEFAULT_NAME]
                else:
                    passed = {}
                    for entry in item.get("names", ()):
                        name: Any = entry.get("name")
                        if name in renamed and name != DEFAULT_NAME and (entry.get("alias") or name) == name:
                            passed[name] = renamed[name]
                for old, new in passed.items():
                    own: dict[str, str] = found.setdefault(importer, {})
                    if own.get(old, new) != new:
                        return f"{importer} re-exports '{old}' twice"
                    if old not in own:
                        own[old] = new
                        if importer not in queue:
                            queue.append(importer)
    return found


class ProjectEdit:
    """
        The other files of a cross-file fix (phase 2): their units, the edits of each one, the local renames of their
        imports and the kind of proof each one gets.

        Attributes
        ----------
        context : FixContext
            The fix context (file of the diagnostic).
        index : ModuleIndex
            The module index.
        found : dict[str, dict[str, str]]
            Renamed exported names by module (`export_changes`).
        sources : dict[str, Any]
            Source files of the project by path.
        before : dict[str, TypeScriptUnit]
            Units of the edited files, before the fix.
        edits : dict[str, list[Edit]]
            Edits by file.
        locals : dict[str, dict[str, str]]
            Local import bindings renamed in each file (T-11).
    """

    def __init__(self, context: FixContext, index: ModuleIndex, found: dict[str, dict[str, str]]) -> None:
        """
            Prepare the edits of the importers.

            Parameters
            ----------
            context : FixContext
                The fix context.
            index : ModuleIndex
                The module index.
            found : dict[str, dict[str, str]]
                Renamed exported names by module.

            Returns
            ----------
            None
                Nothing.
        """
        self.context: FixContext = context
        self.index: ModuleIndex = index
        self.found: dict[str, dict[str, str]] = found
        self.sources: dict[str, Any] = {source.path: source for source in context.project.files(LANGUAGE)}
        self.before: dict[str, TypeScriptUnit] = {}
        self.edits: dict[str, list[Edit]] = {}
        self.locals: dict[str, dict[str, str]] = {}

    def importers(self) -> list[str]:
        """
            Files that name a module of the fix in an import or a re-export, other than the file of the diagnostic.

            Returns
            ----------
            list[str]
                Their paths, sorted.
        """
        paths: set[str] = set()
        for module in self.found:
            paths.update(self.index.module_importers_of(module))
        paths.discard(self.context.source.path)
        return sorted(paths)

    def collect(self) -> str | None:
        """
            Build the edits of every importer.

            Returns
            ----------
            str | None
                None when every importer could be edited, else the reason.
        """
        for path in self.importers():
            source: Any = self.sources.get(path)
            if source is None:
                return f"{path} is not a TypeScript file of the project"
            unit: TypeScriptUnit = analyse_source(source)
            model: ScopeModel = scopes(unit)
            reason: str | None = file_refusal(unit, model)
            if reason is not None:
                return f"{path}: {reason}"
            self.before[path] = unit
            self.edits[path] = []
            for statement in unit.nodes("import_declaration", "export_declaration"):
                if statement.parent is None or statement.parent.kind != "file":
                    continue
                module: Any = statement.fields.get("module")
                target: str | None = self.index.resolve(path, module) if isinstance(module, str) else None
                if target is None or target not in self.found:
                    continue
                renamed: dict[str, str] = self.found[target]
                if statement.kind == "import_declaration":
                    reason = self._import(path, unit, model, statement, renamed)
                elif statement.fields.get("form") == "reexport":
                    reason = self._reexport(path, unit, statement, renamed)
                if reason is not None:
                    return f"{path}: {reason}"
        return None

    def _import(self, path: str, unit: TypeScriptUnit, model: ScopeModel, statement: TsNode, renamed: dict[str, str]) -> str | None:
        """
            Edits of one import declaration of a renamed module: its default import, its specifiers and the accesses
            through its namespace import.

            Parameters
            ----------
            path : str
                The importer.
            unit : TypeScriptUnit
                Its unit.
            model : ScopeModel
                Its scopes.
            statement : TsNode
                The `import_declaration`.
            renamed : dict[str, str]
                Renamed exported names of the module.

            Returns
            ----------
            str | None
                None, or the reason of the refusal.
        """
        edits: list[Edit] = self.edits[path]
        default: Any = statement.fields.get("default")
        namespace: Any = statement.fields.get("namespace")
        if isinstance(default, str) and DEFAULT_NAME in renamed:
            if isinstance(namespace, str):
                return "a default import next to a namespace import"
            reason: str | None = self._default_import(unit, statement, default, renamed[DEFAULT_NAME], edits)
            if reason is not None:
                return reason
        if isinstance(namespace, str):
            reason = self._namespace(unit, model, statement, namespace, renamed, edits)
            if reason is not None:
                return reason
        for specifier in statement.fields.get("specifiers", ()) or ():
            name: Any = specifier.fields.get("name")
            if not isinstance(specifier, TsNode) or name not in renamed:
                continue
            new: str = renamed[name]
            local: str = str(specifier.fields.get("local") or name)
            if name == DEFAULT_NAME:
                reason = self._respecify(specifier, new, local, edits)
            elif specifier.fields.get("alias") is None:
                reason = self._local_rename(path, unit, model, specifier, name, new)
            else:
                reason = self._rename_token(specifier, name, new, edits)
            if reason is not None:
                return reason
        return None

    def _reexport(self, path: str, unit: TypeScriptUnit, statement: TsNode, renamed: dict[str, str]) -> str | None:
        """
            Edits of one `export {...} from` of a renamed module.

            Parameters
            ----------
            path : str
                The re-exporter.
            unit : TypeScriptUnit
                Its unit.
            statement : TsNode
                The `export_declaration`.
            renamed : dict[str, str]
                Renamed exported names of the module.

            Returns
            ----------
            str | None
                None, or the reason of the refusal.
        """
        edits: list[Edit] = self.edits[path]
        for specifier in statement.fields.get("specifiers", ()) or ():
            name: Any = specifier.fields.get("local")
            if not isinstance(specifier, TsNode) or name not in renamed:
                continue
            new: str = renamed[name]
            exported: str = str(specifier.fields.get("exported") or name)
            reason: str | None = self._respecify(specifier, new, exported, edits) if name == DEFAULT_NAME else self._rename_token(specifier, name, new, edits)
            if reason is not None:
                return reason
        return None

    @staticmethod
    def _rename_token(specifier: TsNode, name: str, new: str, edits: list[Edit]) -> str | None:
        """
            Edit of the name before `as` in a specifier.

            Parameters
            ----------
            specifier : TsNode
                The specifier.
            name : str
                Its name.
            new : str
                The new name.
            edits : list[Edit]
                Edits of the file (appended to).

            Returns
            ----------
            str | None
                None, or the reason of the refusal.
        """
        first: TsNode | None = specifier.children[0] if specifier.children else None
        token: TsToken | None = first.first if first is not None and first.kind == "identifier" else None
        if token is None or token.text != name:
            return f"the specifier of '{name}' has no plain name"
        edits.append(Edit(token.offset, token.end_offset, new))
        return None

    @staticmethod
    def _respecify(specifier: TsNode, new: str, local: str, edits: list[Edit]) -> str | None:
        """
            Edit of a `default` specifier (`{default as x}`, `export {default} from`): `new as x`, or `new` when the
            local or exported name is the new name.

            Parameters
            ----------
            specifier : TsNode
                The specifier.
            new : str
                The new exported name.
            local : str
                Its local name (import) or the name it is exported under (re-export).
            edits : list[Edit]
                Edits of the file (appended to).

            Returns
            ----------
            str | None
                None, or the reason of the refusal.
        """
        names: list[TsNode] = [child for child in specifier.children if child.kind == "identifier"]
        if not names or names[0].first is None or names[-1].last is None or names[0].first.text != DEFAULT_NAME:
            return "a default specifier has no plain name"
        edits.append(Edit(names[0].first.offset, names[-1].last.end_offset, new if local == new else f"{new} as {local}"))
        return None

    @staticmethod
    def _default_import(unit: TypeScriptUnit, statement: TsNode, local: str, new: str, edits: list[Edit]) -> str | None:
        """
            Edit of a default import: `import x from` becomes `import {new as x} from` (`{new}` when `x` is the new
            name), and `import x, {a} from` becomes `import {new as x, a} from`.

            Parameters
            ----------
            unit : TypeScriptUnit
                The unit.
            statement : TsNode
                The `import_declaration`.
            local : str
                The local name of the default import.
            new : str
                The new exported name.
            edits : list[Edit]
                Edits of the file (appended to).

            Returns
            ----------
            str | None
                None, or the reason of the refusal.
        """
        node: TsNode | None = next((child for child in statement.children if child.kind == "identifier" and child.name == local), None)
        token: TsToken | None = node.first if node is not None else None
        if token is None:
            return "the default import has no plain name"
        written: str = new if local == new else f"{new} as {local}"
        if not statement.fields.get("specifiers"):
            edits.append(Edit(token.offset, token.end_offset, "{" + written + "}"))
            return None
        comma: TsToken | None = _significant_after(unit, token)
        brace: TsToken | None = _significant_after(unit, comma) if comma is not None else None
        if comma is None or brace is None or comma.text != "," or brace.text != "{":
            return "the default import is not followed by named imports"
        text: str = unit.source.text
        spaced: bool = brace.end_offset < len(text) and text[brace.end_offset] in " \t"
        edits.append(Edit(token.offset, brace.end_offset, "{" + written + ("," if spaced else ", ")))
        return None

    def _namespace(self, unit: TypeScriptUnit, model: ScopeModel, statement: TsNode, namespace: str, renamed: dict[str, str], edits: list[Edit]) -> str | None:
        """
            Edits of the accesses through a namespace import: `ns.old` and the qualified type `ns.Old` take the new
            name. Refused: a use of the namespace other than such accesses (its keys may be read), and `ns.default`.

            Parameters
            ----------
            unit : TypeScriptUnit
                The unit.
            model : ScopeModel
                Its scopes.
            statement : TsNode
                The `import_declaration`.
            namespace : str
                The namespace name.
            renamed : dict[str, str]
                Renamed exported names of the module.
            edits : list[Edit]
                Edits of the file (appended to).

            Returns
            ----------
            str | None
                None, or the reason of the refusal.
        """
        node: TsNode | None = next((child for child in statement.children if child.kind == "identifier" and child.name == namespace), None)
        binding: Binding | None = model.binding_of(node) if node is not None else None
        if binding is None:
            return "the namespace import has no binding"
        for reference in binding.references:
            used: TsNode = reference.node
            parent: TsNode | None = used.parent
            if used.kind == "identifier" and parent is not None and parent.kind == "member_access" and parent.fields.get("object") is used:
                member: Any = parent.fields.get("member")
                if member in renamed:
                    token: TsToken | None = member_token(parent)
                    if token is None or member == DEFAULT_NAME:
                        return f"the access {namespace}.{member} is not rewritten"
                    edits.append(Edit(token.offset, token.end_offset, renamed[member]))
                continue
            if used.kind == "type_reference":
                parts: list[str] = str(used.fields.get("name", "")).split(".")
                if len(parts) >= 2 and parts[1] in renamed:
                    names: list[TsToken] = [item for item in unit.tokens[used.first.index:used.last.index + 1] if item.kind == "identifier"] \
                        if used.first is not None and used.last is not None else []
                    if len(names) < 2 or names[1].text != parts[1] or parts[1] == DEFAULT_NAME:
                        return f"the type {'.'.join(parts)} is not rewritten"
                    edits.append(Edit(names[1].offset, names[1].end_offset, renamed[parts[1]]))
                continue
            return f"the namespace '{namespace}' is used other than through its members"
        return None

    def _local_rename(self, path: str, unit: TypeScriptUnit, model: ScopeModel, specifier: TsNode, name: str, new: str) -> str | None:
        """
            Rename of the local binding of `import {old}` and of every use of it in the importer.

            Parameters
            ----------
            path : str
                The importer.
            unit : TypeScriptUnit
                Its unit.
            model : ScopeModel
                Its scopes.
            specifier : TsNode
                The import specifier.
            name : str
                The old name.
            new : str
                The new name.

            Returns
            ----------
            str | None
                None, or the reason of the refusal.
        """
        local: TsNode | None = next((child for child in reversed(specifier.children) if child.kind == "identifier"), None)
        binding: Binding | None = model.binding_of(local) if local is not None else None
        if binding is None or binding.node is not local:
            return f"the import of '{name}' has no binding"
        if _lower_tag(unit, name):
            return f"'{name}' is written as a JSX tag"
        renamed: tuple[Edit, ...] | str = binding_rename(unit, model, binding, new, project=True)
        if isinstance(renamed, str):
            return renamed
        self.edits[path].extend(renamed)
        self.locals.setdefault(path, {})[name] = new
        return None

    def finished(self) -> dict[str, tuple[Edit, ...]] | None:
        """
            The edits of each importer that changes, sorted, or None when two of them overlap.

            Returns
            ----------
            dict[str, tuple[Edit, ...]] | None
                Edits by path.
        """
        result: dict[str, tuple[Edit, ...]] = {}
        for path, edits in self.edits.items():
            if not edits:
                continue
            unique: tuple[Edit, ...] | None = _unique(edits)
            if unique is None:
                return None
            result[path] = unique
        return result


def _lower_tag(unit: TypeScriptUnit, name: str) -> bool:
    """
        Whether a lower-case name is written as a JSX tag in a file (an intrinsic element for JSX, not a reference).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        name : str
            The name.

        Returns
        ----------
        bool
            True when it is.
    """
    if not name[:1].islower():
        return False
    for node in unit.nodes(*JSX_ELEMENT_KINDS):
        tag: TsToken | None = _significant_after(unit, node.first) if node.first is not None else None
        if tag is not None and tag.text == name:
            return True
    return False


def _links(index: ModuleIndex, path: str, exported: Mapping[str, str], local: Mapping[str, str], origins: Mapping[str, Mapping[str, str]]) -> list[tuple[Any, ...]]:
    """
        What the imports and re-exports of a file resolve to in an index: (form, local or exported name, origin path,
        origin name) of each, with the renames of the fix applied (for the index before the fix), and the exported
        names of the file.

        Parameters
        ----------
        index : ModuleIndex
            The index.
        path : str
            The file.
        exported : Mapping[str, str]
            Renamed exported names of the file.
        local : Mapping[str, str]
            Renamed local import bindings of the file.
        origins : Mapping[str, Mapping[str, str]]
            Renamed declarations: origin path -> old local name -> new.

        Returns
        ----------
        list[tuple[Any, ...]]
            The links, sorted.
    """
    facts: TsFacts | None = index.facts_of(path)
    if facts is None:
        return []

    def origin(target: str, name: str) -> tuple[Any, Any]:
        """
            Declaration an exported name of a module comes from, renamed.

            Parameters
            ----------
            target : str
                The module.
            name : str
                The exported name.

            Returns
            ----------
            tuple[Any, Any]
                (origin path, origin name), (None, None) when the module does not export it.
        """
        entry: Mapping[str, Any] | None = index.exports_of(target).get(name)
        if entry is None:
            return None, None
        where: Any = entry.get("origin")
        named: Any = entry.get("local")
        return where, origins.get(where, {}).get(named, named) if isinstance(where, str) else named

    links: list[tuple[Any, ...]] = [("export", exported.get(name, name)) for name in index.exported_names(path)]
    if ADDED_NAME in exported:
        links.append(("export", exported[ADDED_NAME]))
    for item in facts.imports:
        target: str | None = index.resolve(path, item.get("module") or "")
        if target is None:
            continue
        if isinstance(item.get("default"), str):
            links.append(("import", local.get(item["default"], item["default"]), *origin(target, DEFAULT_NAME)))
        if isinstance(item.get("namespace"), str):
            links.append(("namespace", item["namespace"], target, ALL_NAMES))
        for entry in item.get("names", ()):
            name: str = str(entry.get("name"))
            links.append(("import", local.get(str(entry.get("local")), entry.get("local")), *origin(target, name)))
    for item in facts.reexports:
        target = index.resolve(path, item.get("module") or "")
        if target is None:
            continue
        if item.get("form") == "star":
            links.append(("star", item.get("alias"), target, ALL_NAMES))
            continue
        for entry in item.get("names", ()):
            alias: str = str(entry.get("alias") or entry.get("name"))
            links.append(("reexport", exported.get(alias, alias), *origin(target, str(entry.get("name")))))
    return sorted(links, key=repr)


def index_proof(index: ModuleIndex, after: Mapping[str, TypeScriptUnit], found: Mapping[str, Mapping[str, str]], locals_: Mapping[str, Mapping[str, str]],
                origins: Mapping[str, Mapping[str, str]]) -> str | None:
    """
        The `ModuleIndex` re-run of a cross-file fix (plan 28, T-11 and T-42): the facts of the fixed files replace
        theirs, the index is linked again, and every import and re-export of the touched files and of the importers of
        the touched modules resolves to the same declaration as before (renamed by the fix), while each module exports
        the same names (renamed).

        Parameters
        ----------
        index : ModuleIndex
            The index before the fix.
        after : Mapping[str, TypeScriptUnit]
            Units of the fixed files.
        found : Mapping[str, Mapping[str, str]]
            Renamed exported names by module.
        locals_ : Mapping[str, Mapping[str, str]]
            Renamed local import bindings by file.
        origins : Mapping[str, Mapping[str, str]]
            Renamed declarations: path -> old name -> new.

        Returns
        ----------
        str | None
            None when every link is kept, else the reason.
    """
    facts: dict[str, Any] = dict(index.data.get("facts", {}))
    for path, unit in after.items():
        facts[path] = build_facts(unit.tree, unit.tokens)
    fixed: ModuleIndex = build_index(facts, index.data.get("config"))
    paths: set[str] = set(after)
    for module in found:
        paths.add(module)
        paths.update(index.module_importers_of(module))
        paths.update(fixed.module_importers_of(module))
    for path in sorted(paths):
        before: list[tuple[Any, ...]] = _links(index, path, found.get(path, {}), locals_.get(path, {}), origins)
        now: list[tuple[Any, ...]] = _links(fixed, path, {}, {}, {})
        if before != now:
            return f"the imports and exports of {path} no longer resolve as before"
    return None


def _table(unit: TypeScriptUnit) -> list[tuple[Any, ...]]:
    """
        The imports and re-exports of a file by local or exported name: (form, name, module, imported name).

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.

        Returns
        ----------
        list[tuple[Any, ...]]
            The entries, sorted.
    """
    facts: TsFacts = build_facts(unit.tree, unit.tokens)
    table: list[tuple[Any, ...]] = []
    for item in facts.imports:
        module: Any = item.get("module")
        if isinstance(item.get("default"), str):
            table.append(("import", item["default"], module, DEFAULT_NAME, bool(item.get("type_only"))))
        if isinstance(item.get("namespace"), str):
            table.append(("namespace", item["namespace"], module, item.get("form"), bool(item.get("type_only"))))
        for entry in item.get("names", ()):
            table.append(("import", entry.get("local"), module, entry.get("name"), bool(entry.get("type_only"))))
    for item in facts.reexports:
        for entry in item.get("names", ()):
            table.append(("reexport", entry.get("alias") or entry.get("name"), item.get("module"), entry.get("name"), bool(entry.get("type_only"))))
        if item.get("form") == "star":
            table.append(("star", item.get("alias"), item.get("module"), ALL_NAMES, bool(item.get("type_only"))))
    return sorted(table, key=repr)


def _outside_imports(unit: TypeScriptUnit) -> list[tuple[str, str]]:
    """
        Significant tokens of a file outside its top-level import declarations and `export ... from` declarations.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.

        Returns
        ----------
        list[tuple[str, str]]
            (kind, text) of each token.
    """
    spans: list[tuple[int, int]] = [(node.start_offset, node.end_offset) for node in unit.nodes("import_declaration", "export_declaration")
                                    if node.parent is not None and node.parent.kind == "file"
                                    and (node.kind == "import_declaration" or node.fields.get("module") is not None)]
    return [(token.kind, token.text) for token in unit.tokens if token.is_significant and not any(start <= token.offset < end for start, end in spans)]


def import_proof(before: TypeScriptUnit, after: TypeScriptUnit, modules: Mapping[str, Mapping[str, str]]) -> str | None:
    """
        Proof of the edits of an importer of a default export made named (T-42): no parse error is added, every token
        outside the import and `export ... from` declarations is kept, and the file imports and re-exports the same
        local names from the same modules, the default ones now by the new name.

        Parameters
        ----------
        before : TypeScriptUnit
            Unit before the fix.
        after : TypeScriptUnit
            Unit after the fix.
        modules : Mapping[str, Mapping[str, str]]
            Renamed exported names by module specifier written in the file.

        Returns
        ----------
        str | None
            None when the proof holds, else the reason.
    """
    verifier: TypeScriptVerifier = TypeScriptVerifier()
    if verifier.health(after).errors > verifier.health(before).errors:
        return "a parse error was added"
    if _outside_imports(before) != _outside_imports(after):
        return "a token outside the imports changed"
    expected: list[tuple[Any, ...]] = []
    for form, name, module, imported, type_only in _table(before):
        renamed: Mapping[str, str] = modules.get(module, {}) if isinstance(module, str) else {}
        expected.append((form, name, module, renamed.get(imported, imported) if form in ("import", "reexport") else imported, type_only))
    return None if sorted(expected, key=repr) == _table(after) else "the imports no longer name the same exports"


def _specifiers_by_module(index: ModuleIndex, path: str, unit: TypeScriptUnit, found: Mapping[str, Mapping[str, str]]) -> dict[str, Mapping[str, str]]:
    """
        Renamed exported names by module specifier written in a file.

        Parameters
        ----------
        index : ModuleIndex
            The index.
        path : str
            The file.
        unit : TypeScriptUnit
            Its unit.
        found : Mapping[str, Mapping[str, str]]
            Renamed exported names by module path.

        Returns
        ----------
        dict[str, Mapping[str, str]]
            The renames by specifier.
    """
    result: dict[str, Mapping[str, str]] = {}
    for statement in unit.nodes("import_declaration", "export_declaration"):
        module: Any = statement.fields.get("module")
        target: str | None = index.resolve(path, module) if isinstance(module, str) else None
        if target in found:
            result[module] = found[target]
    return result


def _with_paths(own: tuple[Edit, ...], others: Mapping[str, tuple[Edit, ...]]) -> tuple[Edit, ...]:
    """
        The edits of a multi-file fix: those of the file of the diagnostic, then those of the other files with their path.

        Parameters
        ----------
        own : tuple[Edit, ...]
            Edits of the file of the diagnostic.
        others : Mapping[str, tuple[Edit, ...]]
            Edits of the other files by path.

        Returns
        ----------
        tuple[Edit, ...]
            Every edit.
    """
    result: list[Edit] = list(own)
    for path in sorted(others):
        result.extend(Edit(edit.start, edit.end, edit.replacement, path) for edit in others[path])
    return tuple(result)


def _global_refusal(unit: TypeScriptUnit, index: ModuleIndex | None, names: tuple[str, ...]) -> str | None:
    """
        Why a cross-file fix is refused for global names: a `declare global` block in the file, or a global declared
        by the project under one of the names.

        Parameters
        ----------
        unit : TypeScriptUnit
            The file of the fix.
        index : ModuleIndex | None
            The index.
        names : tuple[str, ...]
            The old and new names.

        Returns
        ----------
        str | None
            The reason, or None.
    """
    if any(node.fields.get("global") for node in unit.nodes("namespace_declaration")):
        return "the file has a declare global block"
    if index is not None and any(index.global_declarations(name) for name in names):
        return "the project declares a global of that name"
    return None


def _decorated(binding: Binding) -> bool:
    """
        Whether a class binding carries decorators (framework metadata may read its name).

        Parameters
        ----------
        binding : Binding
            The binding.

        Returns
        ----------
        bool
            True when it does.
    """
    declaration: TsNode = binding.declaration
    return declaration.kind in ("class_declaration", "class_expression") and (bool(declaration.fields.get("decorators"))
                                                                             or any(child.kind == "decorator" for child in declaration.children))


def project_rename(context: FixContext, unit: TypeScriptUnit, model: ScopeModel, binding: Binding, new: str) -> tuple[Edit, ...]:
    """
        Rename a top-level binding that other files may name (T-11): the declaration and its uses in the file, and in
        every importer its import specifier (and the local binding with its uses when it is not aliased), its
        `export {x} from` re-exports, the `export *` chains and the `ns.x` accesses. A binding exported under another
        name only (`export {x as y}`, `export default x`) is renamed in its file alone. Proven per file by
        `bindings_proof`, then by the `ModuleIndex` re-run; refused as `export_changes` and `ProjectEdit` say, and for
        merged declarations, decorated classes, lower-case names written as JSX tags and global names, an exported
        name (`public_binding`) unless the `rename_public` parameter is true (plan 37, HARDEN-02), and a new name whose
        collision key another identifier of an edited file shares (HARDEN-01).

        Parameters
        ----------
        context : FixContext
            The fix context.
        unit : TypeScriptUnit
            Unit of the file.
        model : ScopeModel
            Its scopes.
        binding : Binding
            The binding.
        new : str
            The new name.

        Returns
        ----------
        tuple[Edit, ...]
            The edits (other files with their path), or none.
    """
    old: str = binding.name
    path: str = context.source.path
    if binding.kind not in PROJECT_KINDS or binding.kind == "import" or binding.scope is not model.module or binding.ambient or _decorated(binding):
        return ()
    index: ModuleIndex | None = module_index(context)
    if _global_refusal(unit, index, (old, new)) is not None or _lower_tag(unit, old):
        return ()
    if index is not None and old in index.merged(path):
        return ()
    own: tuple[Edit, ...] | str = binding_rename(unit, model, binding, new, project=True)
    if isinstance(own, str):
        return ()
    facts: TsFacts | None = index.facts_of(path) if index is not None else None
    exported: dict[str, str] = {old: new} if facts is not None and any(item.get("name") == old and item.get("local") == old for item in facts.exports) else {}
    if binding.exported and facts is None:
        return ()
    if public_binding(binding, facts) and not context.parameters.get(RENAME_PUBLIC_PARAMETER):
        return ()
    proven: tuple[Edit, ...] = proven_rename(context, unit, own, {old: new})
    if not proven or not exported or index is None:
        return proven
    found: dict[str, dict[str, str]] | str = export_changes(index, path, exported)
    if isinstance(found, str):
        return ()
    others: ProjectEdit = ProjectEdit(context, index, found)
    if others.collect() is not None:
        return ()
    edits: dict[str, tuple[Edit, ...]] | None = others.finished()
    if edits is None:
        return ()
    renames: dict[str, str] = {name: value for renamed in found.values() for name, value in renamed.items()}
    after: dict[str, TypeScriptUnit] = {path: _changed_unit(unit, proven)}
    verifier: TypeScriptVerifier = TypeScriptVerifier()
    for other, changes in edits.items():
        after[other] = _changed_unit(others.before[other], changes)
        if verifier.bindings_proof(others.before[other], after[other], renames, members=True) is not None:
            return ()
    if any(key_collision(others.before[other], old, new) is not None for other in edits):
        return ()
    if index_proof(index, after, found, others.locals, {path: {old: new}}) is not None:
        return ()
    return _with_paths(proven, edits)


def public_binding(binding: Binding, facts: TsFacts | None) -> bool:
    """
        Whether a top-level binding is part of the interface of its module (plan 37, HARDEN-02): declared with `export`,
        or named by an export of the module (`export {x}`, `export {x as y}`, `export default x`). An unsafe rename leaves
        it alone unless `[jccs] rename_public` is on.

        Parameters
        ----------
        binding : Binding
            The binding.
        facts : TsFacts | None
            Facts of its module (its exports), or None without a project index.

        Returns
        ----------
        bool
            True for an exported name.
    """
    return binding.exported or (facts is not None and any(item.get("local") == binding.name for item in facts.exports))


def _framework_file(path: str) -> bool:
    """
        Whether a file is one a framework loads by its default export (FRAMEWORK_DEFAULT_GLOBS).

        Parameters
        ----------
        path : str
            Project path.

        Returns
        ----------
        bool
            True when it is.
    """
    return any(glob_pattern(glob).match(path) is not None for glob in FRAMEWORK_DEFAULT_GLOBS)


class NamedExport(Fixer):
    """
        Turn a default export into a named export (TSGOOGLE-S12; plan 28, T-42): `export default function foo` and
        `export default class Foo` lose `default`, `export {x as default}` becomes `export {x}`, and every importer
        follows: `import foo from './m'` becomes `import {foo} from './m'` (`{foo as bar}` for another local name),
        `{default as x}` and `export {default} from` name the export; `export default x;` becomes `export {x};` for a
        name the file declares (`_expression_edit`) and `export {x as default} from` becomes `export {x} from`.
        Refused: anonymous defaults and other default expressions, a module that already exports the name, public entry points,
        files of frameworks that need a default export, modules loaded by `require` or `import()`, a namespace import
        reading `default`, a default import next to a namespace import. Proven: the removal proof in the file, the
        import-table proof in each importer and the `ModuleIndex` re-run. Unsafe: code outside the project may import
        the default export.
        (Fixer -> NamedExport)

        Attributes
        ----------
        kind : str
            "named_export".
    """

    kind = "named_export"
    description = "Export the declaration by name and import it with braces in every importer."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Make the default export at the diagnostic a named export, in the file and its importers.

            Parameters
            ----------
            context : FixContext
                The context.

            Returns
            ----------
            tuple[Edit, ...]
                The edits (other files with their path), or none.
        """
        path: str = context.source.path
        index: ModuleIndex | None = module_index(context)
        if index is None or index.facts_of(path) is None or _framework_file(path):
            return ()
        unit: TypeScriptUnit = analyse_source(context.source)
        location: Any = context.diagnostic.location
        found_edit: tuple[str, Edit, frozenset[str]] | None = self._own_edit(unit, int(location.line), int(location.column))
        if found_edit is None:
            return ()
        name, edit, removed = found_edit
        if name_refusal(name) is not None or _global_refusal(unit, None, ()) is not None:
            return ()
        statement: TsNode | None = next((node for node in unit.nodes("export_declaration") if node.start_offset <= edit.start < node.end_offset), None)
        own: tuple[Edit, ...] = removal_proven(context, unit, (edit,), removed) if removed else \
            (span_proven(context, unit, (edit,), statement) if statement is not None else ())
        if not own:
            return ()
        found: dict[str, dict[str, str]] | str = export_changes(index, path, {DEFAULT_NAME: name})
        if isinstance(found, str):
            return ()
        others: ProjectEdit = ProjectEdit(context, index, found)
        if others.collect() is not None or others.locals:
            return ()
        edits: dict[str, tuple[Edit, ...]] | None = others.finished()
        if edits is None:
            return ()
        after: dict[str, TypeScriptUnit] = {path: _changed_unit(unit, own)}
        for other, changes in edits.items():
            after[other] = _changed_unit(others.before[other], changes)
            if import_proof(others.before[other], after[other], _specifiers_by_module(index, other, others.before[other], found)) is not None:
                return ()
        if index_proof(index, after, found, {}, {}) is not None:
            return ()
        return _with_paths(own, edits)

    @staticmethod
    def _own_edit(unit: TypeScriptUnit, line: int, column: int) -> tuple[str, Edit, frozenset[str]] | None:
        """
            The edit of the default export at a position: the name it gets, the edit, and the texts it removes.

            Parameters
            ----------
            unit : TypeScriptUnit
                The unit.
            line : int
                1-based line of the diagnostic.
            column : int
                1-based column.

            Returns
            ----------
            tuple[str, Edit, frozenset[str]] | None
                (name, edit, removed texts), or None when the export cannot be named.
        """
        for node in unit.nodes("export_declaration"):
            if node.parent is None or node.parent.kind != "file":
                continue
            fields: Mapping[str, Any] = node.fields
            if fields.get("form") == "default" and (node.line, node.column) == (line, column) and fields.get("declaration") is None:
                return NamedExport._expression_edit(unit, node)
            if fields.get("form") == "default" and (node.line, node.column) == (line, column):
                declaration: Any = fields.get("declaration")
                name: Any = declaration.fields.get("name") if isinstance(declaration, TsNode) else None
                if not isinstance(declaration, TsNode) or declaration.kind not in NAMED_DEFAULT_KINDS or not isinstance(name, str) or not name:
                    return None
                keyword: TsToken | None = next((token for token in unit.tokens[node.first.index:declaration.first.index] if token.text == DEFAULT_NAME), None) \
                    if node.first is not None and declaration.first is not None else None
                following: TsToken | None = _significant_after(unit, keyword) if keyword is not None else None
                if keyword is None or following is None or any(not token.kind in ("whitespace", "newline") for token in unit.tokens[keyword.index + 1:following.index]):
                    return None
                return name, Edit(keyword.offset, following.offset, ""), REMOVED_DEFAULT
            if not (fields.get("form") == "named" and fields.get("module") is None) and fields.get("form") != "reexport":
                continue
            for specifier in fields.get("specifiers", ()) or ():
                if not isinstance(specifier, TsNode) or specifier.fields.get("exported") != DEFAULT_NAME or (specifier.line, specifier.column) != (line, column):
                    continue
                names: list[TsNode] = [child for child in specifier.children if child.kind == "identifier"]
                local: Any = specifier.fields.get("local")
                if len(names) != 2 or names[0].first is None or names[1].last is None or not isinstance(local, str) or local == DEFAULT_NAME:
                    return None
                return local, Edit(names[0].first.end_offset, names[1].last.end_offset, ""), REMOVED_ALIAS
        return None

    @staticmethod
    def _expression_edit(unit: TypeScriptUnit, node: TsNode) -> tuple[str, Edit, frozenset[str]] | None:
        """
            The edit of `export default x;` when `x` is a name the file declares at its top level (not an import, a
            type only, a reassigned variable or a name already exported by name): `export {x};`. The value of a
            default export of an expression is taken once, while `export {x}` is a live binding: a reassigned `x`
            refuses the fix.

            Parameters
            ----------
            unit : TypeScriptUnit
                The unit.
            node : TsNode
                The `export default` statement.

            Returns
            ----------
            tuple[str, Edit, frozenset[str]] | None
                (name, edit, no removed texts: the caller proves it by span), or None.
        """
        expression: Any = node.fields.get("expression")
        if not isinstance(expression, TsNode) or expression.kind != "identifier" or not expression.name or node.first is None:
            return None
        model: ScopeModel = scopes(unit)
        reference: Any = model.reference_of(expression)
        binding: Binding | None = reference.binding if reference is not None else None
        if binding is None or binding.scope.kind != "module" or binding.kind in ("import", "type", "interface", "namespace") or not binding.meaning & VALUE \
                or model.is_reassigned(binding) or len(binding.declarations) > 1:
            return None
        name: str = str(expression.name)
        for other in unit.nodes("export_specifier"):
            if other.fields.get("exported") == name or other.fields.get("local") == name:
                return None
        current: TsNode | None = binding.declaration
        while current is not None:
            if current.kind == "export_declaration":
                return None
            current = current.parent
        keyword: TsToken | None = _significant_after(unit, node.first)
        if keyword is None or keyword.text != DEFAULT_NAME:
            return None
        return name, Edit(keyword.offset, expression.end_offset, "{" + name + "}"), frozenset()


# ---------------------------------------------------------------------------
# Export lists and unused exports (plan 28, T-37, T-41)
# ---------------------------------------------------------------------------

# Text of the keyword `export_after_destructuring` and `remove_export` remove.
EXPORT_KEYWORD: str = "export"

# Texts the removal proof of `remove_export` lets it remove.
REMOVED_EXPORT: frozenset[str] = frozenset({EXPORT_KEYWORD})

# Declaration kinds of a statement `remove_export` makes local (one name each).
LOCAL_DECLARATION_KINDS: frozenset[str] = frozenset({"function_declaration", "class_declaration", "interface_declaration", "type_alias", "enum_declaration",
                                                     "variable_statement"})

# Test files, whose exports test runners and frameworks may load by name: `remove_export` leaves them alone.
TEST_FILE_PATTERN: re.Pattern[str] = re.compile(r"(^|/)(__tests__|tests?)/|\.(test|spec)\.[cm]?[jt]sx?$")

# Top-level statement kinds that keep a file a module (without one left, its names would become script globals).
MODULE_STATEMENT_KINDS: frozenset[str] = frozenset({"import_declaration", "export_declaration", "import_equals"})


def _keyword_removal(unit: TypeScriptUnit, statement: TsNode) -> Edit | None:
    """
        Edit that removes the `export` keyword of a statement and the spaces after it.

        Parameters
        ----------
        unit : TypeScriptUnit
            The unit.
        statement : TsNode
            The `export` statement.

        Returns
        ----------
        Edit | None
            The edit, or None when a comment or a line break follows the keyword.
    """
    keyword: TsToken | None = statement.first
    following: TsToken | None = _significant_after(unit, keyword) if keyword is not None else None
    if keyword is None or following is None or keyword.text != EXPORT_KEYWORD:
        return None
    if any(token.kind != "whitespace" for token in unit.tokens[keyword.index + 1:following.index]):
        return None
    return Edit(keyword.offset, following.offset, "")


def _bound_names(declaration: TsNode) -> list[str] | None:
    """
        Names a variable statement declares, in source order (pattern targets, renamed and rest elements included).

        Parameters
        ----------
        declaration : TsNode
            The `variable_statement`.

        Returns
        ----------
        list[str] | None
            The names, or None when one is not a plain identifier binding.
    """
    names: list[str] = []
    for declarator in declaration.children:
        if declarator.kind != "variable_declarator":
            continue
        binding: Any = declarator.fields.get("binding")
        if not isinstance(binding, TsNode):
            return None
        for node in binding.walk():
            if node.kind == "identifier" and _binds(node) and node.name:
                names.append(str(node.name))
    return names


class ExportAfterDestructuring(Fixer):
    """
        Export the names of a destructuring declaration in an export list (`TSGOOGLE-V7`; plan 28, T-37):
        `export const {a, b} = o;` becomes `const {a, b} = o;` and a new line `export {a, b};` follows the statement
        (after a comment that ends its line); a JSDoc above the statement stays above the declaration. Refused for a
        statement that is not at the top level of the file, an ambient one, a comment or a line break after
        `export`, and a name the fix cannot read. Unsafe: tools that read the declaration for its export may document
        it differently; proven by `TypeScriptVerifier.span_proof` from the statement to the new line and by the
        exported names of the file being the same.
        (Fixer -> ExportAfterDestructuring)

        Attributes
        ----------
        kind : str
            "export_after_destructuring".
    """

    kind = "export_after_destructuring"
    description = "Declare the destructured names, then export them in an export list."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Move the export of the destructuring declaration at the diagnostic into an export list.

            Parameters
            ----------
            context : FixContext
                The context.

            Returns
            ----------
            tuple[Edit, ...]
                The edits, or none.
        """
        unit: TypeScriptUnit = analyse_source(context.source)
        location: Any = context.diagnostic.location
        position: tuple[int, int] = (int(location.line), int(location.column))
        text: str = unit.source.text
        for statement in unit.nodes("export_declaration"):
            declaration: Any = statement.fields.get("declaration")
            if statement.parent is None or statement.parent.kind != "file" or not isinstance(declaration, TsNode) or declaration.kind != "variable_statement":
                continue
            patterns: list[Any] = [child.fields.get("binding") for child in declaration.children if child.kind == "variable_declarator"]
            if not any(isinstance(pattern, TsNode) and (pattern.line, pattern.column) == position for pattern in patterns):
                continue
            names: list[str] | None = _bound_names(declaration)
            removal: Edit | None = _keyword_removal(unit, statement)
            if not names or removal is None or declaration.fields.get("ambient") or statement.last is None:
                return ()
            line_end: int = statement.end_offset
            while line_end < len(text) and text[line_end] not in "\r\n":
                line_end += 1
            terminator: str = ";" if statement.last.text == ";" or declaration.last is not None and declaration.last.text == ";" else ""
            indent: str = line_indent(text, statement.start_offset)
            addition: Edit = Edit(line_end, line_end, context.eol + indent + "export {" + ", ".join(names) + "}" + terminator)
            edits: tuple[Edit, ...] = (removal, addition)
            after_text: str = apply_edits(text, edits)
            start: int = removal.start
            proven: tuple[Edit, ...] = edits if TypeScriptVerifier().span_proof(unit, _changed_unit(unit, edits), start, line_end) is None else ()
            if not proven or after_text == text:
                return ()
            before_names: list[str] = sorted(item[0] for item in exported_items(unit))
            after_names: list[str] = sorted(item[0] for item in exported_items(_changed_unit(unit, edits)))
            return proven if before_names == after_names else ()
        return ()


class RemoveExport(Fixer):
    """
        Make a declaration no project file imports local (`TSGOOGLE-S13`, `TSCORE-T3`; plan 28, T-41): drops `export`
        from `export function f`, `export class C`, `export interface I`, `export type T`, `export enum E` and
        `export const x = ...` (one name). Re-checked on the module index (C5) before the fix is proposed: the module
        is a module and not an entry point (nor matched by the rule's `entry_points`), at least one other project file
        imports it (a module consumed inside the project, not a library surface), none imports or re-exports the name
        or the whole module (namespace import, `require`, `import()`, `export *` chains), and no entry point names the
        module. Refused without a project index, for a test file, for an `export {x}` list, a default export, merged declarations and
        overloads, a name the file exports again (`export {x as y}`), a statement nested in a namespace, a comment or a
        line break after `export`, and the last import or export of the file (it would become a script). Unsafe and a
        review item: code outside the project, test files and dynamic loaders may use the export; proven by the
        removal proof (`TypeScriptVerifier.bindings_proof` with only `export` removed).
        (Fixer -> RemoveExport)

        Attributes
        ----------
        kind : str
            "remove_export".
    """

    kind = "remove_export"
    description = "Remove the export keyword of the declaration no project file imports."
    languages = LANGUAGES

    def propose(self, context: FixContext) -> tuple[Edit, ...]:
        """
            Drop `export` from the declaration at the diagnostic.

            Parameters
            ----------
            context : FixContext
                The context.

            Returns
            ----------
            tuple[Edit, ...]
                The edit, or none.
        """
        path: str = context.source.path
        index: ModuleIndex | None = module_index(context)
        if index is None or index.facts_of(path) is None or not index.is_module(path) or index.is_entry_point(path):
            return ()
        extra: tuple[str, ...] = tuple(str(item) for item in context.parameters.get("entry_points", ()) or () if str(item).strip())
        importers: tuple[str, ...] = tuple(other for other in index.module_importers_of(path) if other != path)
        if not importers or any(glob_pattern(glob).match(path) for glob in extra) or any(index.is_entry_point(other) for other in importers) \
                or TEST_FILE_PATTERN.search(path) is not None:
            return ()
        unit: TypeScriptUnit = analyse_source(context.source)
        location: Any = context.diagnostic.location
        position: tuple[int, int] = (int(location.line), int(location.column))
        items: list[tuple[str, str, TsNode]] = exported_items(unit)
        found: tuple[str, str, TsNode] | None = next((item for item in items if (item[2].line, item[2].column) == position), None)
        if found is None or found[0] != found[1] or sum(1 for item in items if item[1] == found[1]) != 1 or index.importers_of(path, found[0]):
            return ()
        statement: TsNode | None = found[2].parent
        while statement is not None and statement.kind != "export_declaration":
            statement = statement.parent
        declaration: Any = statement.fields.get("declaration") if statement is not None else None
        if statement is None or statement.parent is None or statement.parent.kind != "file" or statement.fields.get("form") != "named" \
                or not isinstance(declaration, TsNode) or declaration.kind not in LOCAL_DECLARATION_KINDS:
            return ()
        if declaration.kind == "variable_statement" and _bound_names(declaration) != [found[0]]:
            return ()
        model: ScopeModel = scopes(unit)
        bindings: list[Binding] = [binding for binding in model.bindings_named(found[1]) if binding.scope.kind == "module"]
        if len(bindings) != 1 or len(bindings[0].declarations) > 1:
            return ()
        if not any(other is not statement and other.kind in MODULE_STATEMENT_KINDS for other in unit.tree.children):
            return ()
        removal: Edit | None = _keyword_removal(unit, statement)
        return removal_proven(context, unit, (removal,), REMOVED_EXPORT) if removal is not None else ()


# Fixer instances of this family.
FIXERS: tuple[Fixer, ...] = (NamedExport(), ExportAfterDestructuring(), RemoveExport())
