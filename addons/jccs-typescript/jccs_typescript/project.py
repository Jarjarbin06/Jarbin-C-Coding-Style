"""
    Project configuration of the TypeScript frontend (plan 27, sections 5.7, 5.8 and 11.2): the tsconfig file named by
    `[addon:typescript] tsconfig` with its `extends` chain inside the project, and the public entry points of
    `package.json` (`main`, `types`/`typings`, `exports`). Only the texts JCCS hands to the frontend are read
    (`LanguageFrontend.project_files`, the files the manifest declares): no disk access, so the result is a pure
    function of those texts and of the settings.

    A missing tsconfig file is not an error (no alias, no option). A tsconfig file that is present but cannot be read,
    even tolerantly, raises `TsconfigError` (`typescript:E0003`). An `extends` target that names a package, or a
    project file the frontend was not given, is skipped. An unreadable `package.json` gives no entry point.
"""
import posixpath
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from jccs_typescript.constants import DEFAULT_TSCONFIG, PACKAGE_FILE
from jccs_typescript.errors import TsconfigError
from jccs_typescript.jsonc import JsoncResult, read_jsonc
from jccs_typescript.settings import entry_points_of, tsconfig_of


__all__ = ["ProjectConfig", "join_path", "package_entry_points", "read_project_config", "read_tsconfig"]


# Longest `extends` chain followed (a longer one is cut there: deeper parents are ignored).
MAX_EXTENDS: int = 32

# Keys of `package.json` naming a public module of the package.
PACKAGE_ENTRY_KEYS: tuple[str, ...] = ("main", "types", "typings")


@dataclass(frozen=True, slots=True)
class ProjectConfig:
    """
        What the frontend reads from the project files, with every path relative to the project root in POSIX form
        ("" is the root).
        (dataclass)

        Attributes
        ----------
        tsconfig : str
            Path of the tsconfig file read ("" when there is none).
        chain : tuple[str, ...]
            Tsconfig files read, the configured one first, then its `extends` parents.
        base_url : str | None
            `compilerOptions.baseUrl` as a project directory (None when unset).
        paths : tuple[tuple[str, tuple[str, ...]], ...]
            `compilerOptions.paths`: (pattern, project paths of its targets), in the order of the file; each target is
            resolved against `baseUrl`, or against the folder of the tsconfig that sets `paths` without `baseUrl`.
        root_dirs : tuple[str, ...]
            `compilerOptions.rootDirs` as project directories.
        root_dir : str | None
            `compilerOptions.rootDir` as a project directory (None when unset).
        out_dir : str | None
            `compilerOptions.outDir` as a project directory (None when unset).
        jsx : str
            `compilerOptions.jsx`, lower case ("" when unset).
        module_detection : str
            `compilerOptions.moduleDetection`, lower case (`auto` when unset).
        package_entries : tuple[str, ...]
            Project paths named by `main`, `types`, `typings` and `exports` of `package.json`, as written there
            (normalised, without `./`); the module index maps them to TypeScript sources.
        entry_globs : tuple[str, ...]
            Globs of `[addon:typescript] entry_points` (when set, they replace the package entries).
        problems : tuple[str, ...]
            What was skipped and why (an `extends` outside the project, a package `extends`, a missing parent).
    """

    tsconfig: str = ""
    chain: tuple[str, ...] = ()
    base_url: str | None = None
    paths: tuple[tuple[str, tuple[str, ...]], ...] = ()
    root_dirs: tuple[str, ...] = ()
    root_dir: str | None = None
    out_dir: str | None = None
    jsx: str = ""
    module_detection: str = "auto"
    package_entries: tuple[str, ...] = ()
    entry_globs: tuple[str, ...] = ()
    problems: tuple[str, ...] = ()

    @property
    def tsconfig_dir(self) -> str:
        """
            Folder of the tsconfig file read ("" for the root, and without tsconfig).

            Returns
            ----------
            str
                The folder.
        """
        return posixpath.dirname(self.tsconfig)

    def summary(self) -> dict[str, Any]:
        """
            JSON-compatible form (used in the hints and in the dependency digests).

            Returns
            ----------
            dict[str, Any]
                The fields.
        """
        return {
            "tsconfig": self.tsconfig, "chain": list(self.chain), "base_url": self.base_url,
            "paths": [[pattern, list(targets)] for pattern, targets in self.paths], "root_dirs": list(self.root_dirs),
            "root_dir": self.root_dir, "out_dir": self.out_dir, "jsx": self.jsx, "module_detection": self.module_detection,
            "package_entries": list(self.package_entries), "entry_globs": list(self.entry_globs),
        }


def join_path(directory: str, relative: str) -> str | None:
    """
        Project path of a path written relative to a project folder, or None when it leaves the project or is absolute.

        Parameters
        ----------
        directory : str
            Project folder ("" for the root).
        relative : str
            The written path (`./a/b`, `../c`, `d`).

        Returns
        ----------
        str | None
            The normalised project path ("" for the root), or None.
    """
    text: str = relative.strip().replace("\\", "/")
    if not text or text.startswith("/") or (len(text) > 1 and text[1] == ":"):
        return None
    joined: str = posixpath.normpath(posixpath.join(directory, text)) if directory else posixpath.normpath(text)
    if joined == "..":
        return None
    if joined.startswith("../"):
        return None
    return "" if joined == "." else joined


def _options(data: Any) -> Mapping[str, Any]:
    """
        `compilerOptions` of a tsconfig value (empty when absent or not an object).

        Parameters
        ----------
        data : Any
            The tsconfig value.

        Returns
        ----------
        Mapping[str, Any]
            The options.
    """
    options: Any = data.get("compilerOptions") if isinstance(data, Mapping) else None
    return options if isinstance(options, Mapping) else {}


def _extends_targets(data: Any) -> list[str]:
    """
        Values of `extends` (a string, or a list of strings since TypeScript 5.0), in order.

        Parameters
        ----------
        data : Any
            The tsconfig value.

        Returns
        ----------
        list[str]
            The written targets.
    """
    value: Any = data.get("extends") if isinstance(data, Mapping) else None
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [item for item in value if isinstance(item, str)]
    return []


def _parent_path(config_path: str, target: str) -> tuple[str | None, str]:
    """
        Project path of an `extends` target, or None with the reason it is skipped.

        Parameters
        ----------
        config_path : str
            Project path of the tsconfig that extends.
        target : str
            The written target.

        Returns
        ----------
        tuple[str | None, str]
            (project path, "") or (None, reason).
    """
    text: str = target.strip()
    if not (text.startswith("./") or text.startswith("../") or text in (".", "..")):
        return None, f"{config_path}: extends {target!r} names a package (not read)"
    path: str | None = join_path(posixpath.dirname(config_path), text)
    if path is None or path == "":
        return None, f"{config_path}: extends {target!r} leaves the project (not read)"
    if not path.endswith(".json"):
        path += ".json"
    return path, ""


def read_tsconfig(path: str, files: Mapping[str, str]) -> list[tuple[str, Mapping[str, Any]]]:
    """
        A tsconfig file and its `extends` parents, child first, each with its value. Cycle-safe; a parent the files do
        not hold is skipped.

        Parameters
        ----------
        path : str
            Project path of the tsconfig file.
        files : Mapping[str, str]
            Texts of the project files, by project path.

        Returns
        ----------
        list[tuple[str, Mapping[str, Any]]]
            (path, value) of each file read; empty when `path` is not in `files`.

        Raises
        ----------
        TsconfigError
            A file of the chain is present but cannot be read even tolerantly, or is not a JSON object
            (`typescript:E0003`).
    """
    chain: list[tuple[str, Mapping[str, Any]]] = []
    seen: set[str] = set()
    pending: list[str] = [path]
    while pending and len(chain) < MAX_EXTENDS:
        current: str = pending.pop(0)
        if current in seen or current not in files:
            continue
        seen.add(current)
        result: JsoncResult = read_jsonc(files[current])
        if result.error is not None:
            raise TsconfigError(f"{current}: cannot be read ({result.error}).", TsconfigError.advice)
        if not isinstance(result.value, Mapping):
            raise TsconfigError(f"{current}: the file is not a JSON object.", TsconfigError.advice)
        chain.append((current, result.value))
        for target in _extends_targets(result.value):
            parent, _ = _parent_path(current, target)
            if parent is not None:
                pending.append(parent)
    return chain


def _string_list(value: Any) -> list[str]:
    """
        The strings of a list value (anything else is empty).

        Parameters
        ----------
        value : Any
            The value.

        Returns
        ----------
        list[str]
            The strings.
    """
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def _collect_exports(value: Any, found: list[str], depth: int = 0) -> None:
    """
        String targets of a `package.json` `exports` value: a string, a subpath or condition object, or a list of
        fallbacks; patterns with `*` and null targets are skipped.

        Parameters
        ----------
        value : Any
            The value.
        found : list[str]
            Targets found so far (appended to).
        depth : int
            Nesting depth (bounded).

        Returns
        ----------
        None
            Nothing.
    """
    if depth > 16:
        return
    if isinstance(value, str):
        if "*" not in value:
            found.append(value)
    elif isinstance(value, Mapping):
        for key in value:
            if isinstance(key, str) and "*" not in key:
                _collect_exports(value[key], found, depth + 1)
    elif isinstance(value, list):
        for item in value:
            _collect_exports(item, found, depth + 1)


def package_entry_points(text: str | None) -> tuple[str, ...]:
    """
        Project paths of the public modules a `package.json` names (`main`, `types`, `typings`, every target of
        `exports`), normalised, in order, without duplicates. An unreadable file gives none.

        Parameters
        ----------
        text : str | None
            Text of `package.json` (None when absent).

        Returns
        ----------
        tuple[str, ...]
            The paths, as written (the module index maps them to sources).
    """
    if text is None:
        return ()
    result: JsoncResult = read_jsonc(text)
    data: Any = result.value
    if result.error is not None or not isinstance(data, Mapping):
        return ()
    written: list[str] = [data[key] for key in PACKAGE_ENTRY_KEYS if isinstance(data.get(key), str)]
    _collect_exports(data.get("exports"), written)
    paths: list[str] = []
    for item in written:
        path: str | None = join_path("", item)
        if path and path not in paths:
            paths.append(path)
    return tuple(paths)


def read_project_config(files: Mapping[str, str], settings: Mapping[str, Any]) -> ProjectConfig:
    """
        Read the project configuration: the tsconfig file of `[addon:typescript] tsconfig` (default `tsconfig.json`)
        with its `extends` parents, then `package.json`. Options of a child override those of its parents; each path
        option is resolved against the folder of the file that sets it.

        Parameters
        ----------
        files : Mapping[str, str]
            Texts of the project files, by project path (`LanguageFrontend.project_files`).
        settings : Mapping[str, Any]
            Typed `[addon:typescript]` values.

        Returns
        ----------
        ProjectConfig
            The configuration.

        Raises
        ----------
        TsconfigError
            The tsconfig file, or a parent of its chain, is present but unreadable (`typescript:E0003`).
    """
    configured: str = tsconfig_of(settings)
    path: str | None = join_path("", configured) if configured else DEFAULT_TSCONFIG
    chain: list[tuple[str, Mapping[str, Any]]] = read_tsconfig(path, files) if path else []
    problems: list[str] = []
    for current, data in chain:
        for target in _extends_targets(data):
            parent, reason = _parent_path(current, target)
            if parent is None:
                problems.append(reason)
            elif parent not in files:
                problems.append(f"{current}: extends {target!r}, which is not a project file the frontend reads")
    values: dict[str, tuple[Any, str]] = {}
    for current, data in reversed(chain):
        folder: str = posixpath.dirname(current)
        for key, value in _options(data).items():
            values[key] = (value, folder)
    base_url: str | None = None
    if isinstance(values.get("baseUrl", (None, ""))[0], str):
        base_url = join_path(values["baseUrl"][1], values["baseUrl"][0])
    paths: list[tuple[str, tuple[str, ...]]] = []
    raw_paths: Any = values.get("paths", (None, ""))[0]
    if isinstance(raw_paths, Mapping):
        paths_base: str = base_url if base_url is not None else values["paths"][1]
        for pattern, targets in raw_paths.items():
            resolved: list[str] = []
            for target in _string_list(targets):
                joined: str | None = join_path(paths_base, target)
                if joined is not None:
                    resolved.append(joined)
            if isinstance(pattern, str):
                paths.append((pattern, tuple(resolved)))
    root_dirs: list[str] = []
    for item in _string_list(values.get("rootDirs", (None, ""))[0]):
        joined_dir: str | None = join_path(values["rootDirs"][1], item)
        if joined_dir is not None:
            root_dirs.append(joined_dir)

    def directory(key: str) -> str | None:
        """
            A directory option as a project folder.

            Parameters
            ----------
            key : str
                The option.

            Returns
            ----------
            str | None
                The folder, or None when unset or outside the project.
        """
        value: Any = values.get(key, (None, ""))[0]
        return join_path(values[key][1], value) if isinstance(value, str) else None

    jsx: Any = values.get("jsx", ("", ""))[0]
    detection: Any = values.get("moduleDetection", ("auto", ""))[0]
    return ProjectConfig(
        tsconfig=chain[0][0] if chain else "",
        chain=tuple(item[0] for item in chain),
        base_url=base_url,
        paths=tuple(paths),
        root_dirs=tuple(root_dirs),
        root_dir=directory("rootDir"),
        out_dir=directory("outDir"),
        jsx=jsx.lower() if isinstance(jsx, str) else "",
        module_detection=detection.lower() if isinstance(detection, str) else "auto",
        package_entries=package_entry_points(files.get(PACKAGE_FILE)),
        entry_globs=entry_points_of(settings),
        problems=tuple(problems),
    )
