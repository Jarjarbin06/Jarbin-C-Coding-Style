from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from types import MappingProxyType
from typing import Any

from sources.addons.discovery import AddonCandidate
from sources.constants import ADDON_ORIGIN_PREFIX, BUILTIN_PACKAGE
from sources.enums import AddonState
from sources.errors.addons import AddonConflictError, AddonLoadError
from sources.errors.base import error_message
from sources.errors.internal import RegistryError
from sources.registries.registry import Registry


# Identifier of the primitives, fixers and file kinds an addon registers (`kind`, `fix.kind`).
NAME_PATTERN: str = r"[a-z][a-z0-9_]*"


@dataclass(frozen=True, slots=True)
class LoadedAddon:
    """
        An addon whose manifest was imported and validated for this run (plan 18, section 5.1).
        (dataclass)

        Attributes
        ----------
        candidate : AddonCandidate
            Where it comes from (distribution, version, source).
        manifest : Any
            The `jccs_api.Addon`.
        state : AddonState
            ENABLED (listed by the project) or REQUIRED (needed by another addon).
        required_by : tuple[str, ...]
            Addons that require it.
    """

    candidate: AddonCandidate
    manifest: Any
    state: AddonState = AddonState.ENABLED
    required_by: tuple[str, ...] = ()

    @property
    def name(self) -> str:
        """
            Addon name.

            Returns
            ----------
            str
                The name.
        """
        return self.candidate.name

    @property
    def version(self) -> str:
        """
            Distribution version.

            Returns
            ----------
            str
                The version.
        """
        return self.candidate.version

    @property
    def origin(self) -> str:
        """
            Origin of its registry entries and rules (`addon:<name>`).

            Returns
            ----------
            str
                The origin.
        """
        return ADDON_ORIGIN_PREFIX + self.name


def resolve_reference(addon: LoadedAddon, label: str, value: Any) -> Any:
    """
        Resolve a lazy reference of a manifest, turning any failure into an `AddonLoadError` that names the addon.

        Parameters
        ----------
        addon : LoadedAddon
            The addon.
        label : str
            Manifest field (`languages.python.frontend`).
        value : Any
            A `LazyRef`, or the object itself.

        Returns
        ----------
        Any
            The target.

        Raises
        ----------
        AddonLoadError
            The reference cannot be imported.
    """
    from jccs_api.addon import LazyRef

    if not isinstance(value, LazyRef):
        return value
    try:
        return value.resolve()
    except AddonLoadError as error:
        raise AddonLoadError(f"{addon.candidate.label}: {label}: {error_message(error)}", error.hint) from None
    except Exception as error:  # noqa: BLE001 - addon code may raise anything while importing
        raise AddonLoadError(f"{addon.candidate.label}: {label}: cannot import {value.target}: {type(error).__name__}: {error}") from None


class AddonSet:
    """
        The addons of a run and the registries they extend (plan 18, section 5.1; ADD-05, ADD-15). Built once per
        process and passed through `Services.addons`; the registries are built on first use, so a command that only
        lists addons never imports a frontend, a primitive or a fixer.

        Attributes
        ----------
        addons : tuple[LoadedAddon, ...]
            Loaded addons, required ones before the addons that need them.
        disabled : bool
            Whether addons are disabled for this run (`--no-addons`, JCCS_DISABLE_ADDONS).
        skipped : tuple[str, ...]
            Addons the project enables that are not loaded because they are disabled (run or machine).
    """

    def __init__(self, addons: Sequence[LoadedAddon] = (), *, disabled: bool = False, skipped: Sequence[str] = ()) -> None:
        """
            Keep the addons; nothing is resolved yet.

            Parameters
            ----------
            addons : Sequence[LoadedAddon]
                Loaded addons, in dependency order.
            disabled : bool
                Whether addons are disabled for this run.
            skipped : Sequence[str]
                Enabled addons that are disabled.

            Returns
            ----------
            None
                Nothing.
        """
        self.addons: tuple[LoadedAddon, ...] = tuple(addons)
        self.disabled: bool = disabled
        self.skipped: tuple[str, ...] = tuple(skipped)
        self._by_name: Mapping[str, LoadedAddon] = MappingProxyType({addon.name: addon for addon in self.addons})

    def __len__(self) -> int:
        """
            Number of loaded addons.

            Returns
            ----------
            int
                The count.
        """
        return len(self.addons)

    def __iter__(self) -> Iterator[LoadedAddon]:
        """
            The loaded addons, in dependency order.

            Returns
            ----------
            Iterator[LoadedAddon]
                The addons.
        """
        return iter(self.addons)

    def __contains__(self, name: object) -> bool:
        """
            Whether an addon is loaded.

            Parameters
            ----------
            name : object
                Addon name.

            Returns
            ----------
            bool
                True when loaded.
        """
        return name in self._by_name

    @property
    def names(self) -> tuple[str, ...]:
        """
            Names of the loaded addons.

            Returns
            ----------
            tuple[str, ...]
                The names, in dependency order.
        """
        return tuple(self._by_name)

    @property
    def packages(self) -> tuple[str, ...]:
        """
            Packages whose names resolve in this run: `jccs`, then every loaded addon.

            Returns
            ----------
            tuple[str, ...]
                The packages.
        """
        return (BUILTIN_PACKAGE, *self.names)

    @property
    def versions(self) -> Mapping[str, str]:
        """
            Version of every loaded addon (reports, history, cache key).

            Returns
            ----------
            Mapping[str, str]
                Name -> version.
        """
        return MappingProxyType({addon.name: addon.version for addon in self.addons})

    def get(self, name: str) -> LoadedAddon | None:
        """
            A loaded addon by name.

            Parameters
            ----------
            name : str
                Addon name.

            Returns
            ----------
            LoadedAddon | None
                The addon, or None.
        """
        return self._by_name.get(name)

    def language_owner(self, language: str) -> str | None:
        """
            Addon that provides a language.

            Parameters
            ----------
            language : str
                Language name.

            Returns
            ----------
            str | None
                The addon name, or None for a vanilla or unknown language.
        """
        for addon in self.addons:
            if any(item.name == language for item in addon.manifest.languages):
                return addon.name
        return None

    @property
    def addon_languages(self) -> tuple[str, ...]:
        """
            Languages provided by the loaded addons.

            Returns
            ----------
            tuple[str, ...]
                The names, in load order.
        """
        return tuple(language.name for addon in self.addons for language in addon.manifest.languages)

    @cached_property
    def kinds(self) -> Any:
        """
            File kinds of the vanilla languages and of every addon language (plan 20, section 3).

            Returns
            ----------
            KindRegistry
                The registry.

            Raises
            ----------
            AddonConflictError
                Two addons claim the same pattern with the same strength, or provide the same language.
        """
        from sources.languages.kinds import VANILLA_KINDS, KindRegistry

        vanilla_languages: frozenset[str] = frozenset(spec.language for spec in VANILLA_KINDS)
        owners: dict[str, str] = {}
        claims: dict[tuple[str, int], str] = {}
        specs: list[Any] = list(VANILLA_KINDS)
        for addon in self.addons:
            for language in addon.manifest.languages:
                if language.name in vanilla_languages:
                    raise AddonConflictError(f"{addon.candidate.label} provides the language '{language.name}', which is built into JCCS.")
                if language.name in owners:
                    raise AddonConflictError(f"The language '{language.name}' is provided by two addons: {owners[language.name]} and {addon.name}.",
                                             "Enable only one of them.")
                owners[language.name] = addon.name
                for spec in language.kind_specs(addon.name):
                    for claim in spec.claims:
                        key: tuple[str, int] = (claim.pattern, claim.strength)
                        other: str | None = claims.get(key)
                        if other is not None and other != addon.name:
                            raise AddonConflictError(
                                f"The file pattern '{claim.pattern}' is claimed by two addons: {other} and {addon.name}.",
                                f"Add a [files] entry to jccs.ini, such as: {claim.pattern} = {language.name}",
                            )
                        claims[key] = addon.name
                    specs.append(spec)
        try:
            return KindRegistry(specs)
        except ValueError as error:
            raise AddonConflictError(str(error)) from None

    @cached_property
    def languages(self) -> Any:
        """
            Frontends of the vanilla languages and of every addon language (resolves the frontend references).

            Returns
            ----------
            LanguageRegistry
                The registry.

            Raises
            ----------
            AddonLoadError
                A frontend reference is broken or names something that is not a frontend of that language.
            AddonConflictError
                Two packages provide the same language or file pattern.
        """
        from sources.languages.c.frontend import CFrontend
        from sources.languages.frontend import LanguageFrontend
        from sources.languages.make.frontend import MakeFrontend
        from sources.languages.registry import LanguageOrigin, LanguageRegistry

        frontends: list[LanguageFrontend] = [CFrontend(), MakeFrontend()]
        origins: dict[str, LanguageOrigin] = {}
        kinds: Any = self.kinds
        for addon in self.addons:
            for language in addon.manifest.languages:
                label: str = f"languages.{language.name}.frontend"
                value: Any = resolve_reference(addon, label, language.frontend)
                frontend: Any = value() if isinstance(value, type) and issubclass(value, LanguageFrontend) else value
                if not isinstance(frontend, LanguageFrontend):
                    raise AddonLoadError(f"{addon.candidate.label}: {label} names a {type(value).__name__}, not a LanguageFrontend.")
                if getattr(frontend, "name", None) != language.name:
                    raise AddonLoadError(f"{addon.candidate.label}: {label} is the frontend of '{getattr(frontend, 'name', '?')}', not of '{language.name}'.")
                frontends.append(frontend)
                origins[language.name] = LanguageOrigin(addon.name, addon.version, addon.manifest.issues or "", tuple(language.project_files),
                                                        tuple(language.comment_syntax or ()), tuple(language.native_suppressions))
        return LanguageRegistry(frontends, kinds, origins)

    def _items(self, label: str) -> Iterator[tuple[LoadedAddon, Any]]:
        """
            The objects of the `primitives` or `fixers` reference of every addon.

            Parameters
            ----------
            label : str
                `primitives` or `fixers`.

            Returns
            ----------
            Iterator[tuple[LoadedAddon, Any]]
                (addon, object) pairs.

            Raises
            ----------
            AddonLoadError
                A reference is broken or does not name a sequence.
        """
        for addon in self.addons:
            reference: Any = getattr(addon.manifest, label)
            if reference is None:
                continue
            value: Any = resolve_reference(addon, label, reference)
            if isinstance(value, str | bytes) or not isinstance(value, Sequence | tuple | list):
                raise AddonLoadError(f"{addon.candidate.label}: {label} must name a sequence of instances, not {type(value).__name__}.")
            for item in value:
                yield addon, item

    @cached_property
    def primitives(self) -> Any:
        """
            Vanilla primitives plus the primitives of every addon, qualified by package (plan 21).

            Returns
            ----------
            Registry[Primitive]
                The frozen registry.

            Raises
            ----------
            AddonLoadError
                A primitive reference is broken, or an object is not a valid primitive.
        """
        import re

        from sources.rules.primitives.base import Primitive
        from sources.rules.primitives.registry import PRIMITIVE_REGISTRY, vanilla_primitive_registry

        if not self.addons:
            return PRIMITIVE_REGISTRY
        registry: Registry[Any] = vanilla_primitive_registry()
        for addon, item in self._items("primitives"):
            kind: Any = getattr(item, "kind", None)
            if not isinstance(item, Primitive) or not isinstance(kind, str) or not re.fullmatch(NAME_PATTERN, kind):
                raise AddonLoadError(f"{addon.candidate.label}: primitives holds {type(item).__name__}, not a Primitive instance with a snake_case kind.")
            try:
                registry.register(addon.name, kind, item, origin=addon.origin)
            except RegistryError as error:
                raise AddonLoadError(f"{addon.candidate.label}: {error}") from None
        return registry.freeze()

    @cached_property
    def fixers(self) -> Mapping[str, Any]:
        """
            Fixer objects of every addon, by qualified name (`<addon>:<kind>`); vanilla fixers stay in
            `sources.fixers.registry`.

            Returns
            ----------
            Mapping[str, Fixer]
                The fixers.

            Raises
            ----------
            AddonLoadError
                A fixer reference is broken, or an object is not a valid fixer.
        """
        import re

        from sources.fixers.base import Fixer

        found: dict[str, Any] = {}
        for addon, item in self._items("fixers"):
            kind: Any = getattr(item, "kind", None)
            if not isinstance(item, Fixer) or not isinstance(kind, str) or not re.fullmatch(NAME_PATTERN, kind):
                raise AddonLoadError(f"{addon.candidate.label}: fixers holds {type(item).__name__}, not a Fixer instance with a snake_case kind.")
            qualified: str = f"{addon.name}:{kind}"
            if qualified in found:
                raise AddonLoadError(f"{addon.candidate.label}: the fixer '{kind}' is declared twice.")
            found[qualified] = item
        return MappingProxyType(found)

    @cached_property
    def fixer_languages(self) -> Mapping[str, tuple[str, ...]]:
        """
            Languages of every fixer of the run (plan 21, REG-11), by the name a check gives in `fix.kind` (bare for
            vanilla fixers, qualified for addon ones). An addon fixer that declares none fixes the languages of its
            addon, or every language when the addon has none.

            Returns
            ----------
            Mapping[str, tuple[str, ...]]
                The languages (`*`: every language).
        """
        from sources.constants import VANILLA_FIXER_LANGUAGES

        languages: dict[str, tuple[str, ...]] = dict(VANILLA_FIXER_LANGUAGES)
        owners: dict[str, LoadedAddon] = {addon.name: addon for addon in self.addons}
        for qualified, fixer in self.fixers.items():
            declared: tuple[str, ...] = tuple(getattr(fixer, "languages", ()) or ())
            if not declared:
                addon: LoadedAddon = owners[qualified.partition(":")[0]]
                declared = tuple(language.name for language in addon.manifest.languages) or ("*",)
            languages[qualified] = declared
        return MappingProxyType(languages)

    @cached_property
    def fixer_names(self) -> Any:
        """
            Vanilla fixer names plus the qualified names of every addon fixer (rule loading, `fix.kind`).

            Returns
            ----------
            Registry[str]
                The frozen registry.
        """
        from sources.fixers.names import FIXER_NAME_REGISTRY, vanilla_fixer_names

        if not self.addons:
            return FIXER_NAME_REGISTRY
        registry: Registry[str] = vanilla_fixer_names()
        for qualified in self.fixers:
            package, _, name = qualified.partition(":")
            registry.register(package, name, qualified, origin=ADDON_ORIGIN_PREFIX + package)
        return registry.freeze()

    def ruleset_folders(self) -> tuple[tuple[LoadedAddon, Path], ...]:
        """
            Ruleset folders of every addon (`<rulesets>/<set>/ruleset.ini`).

            Returns
            ----------
            tuple[tuple[LoadedAddon, Path], ...]
                (addon, folder) pairs, sorted per addon.
        """
        found: list[tuple[LoadedAddon, Path]] = []
        for addon in self.addons:
            directory: Path | None = addon.manifest.data_directory(addon.manifest.rulesets)
            if directory is not None and directory.is_dir():
                found.extend((addon, path) for path in sorted(directory.iterdir()) if path.is_dir() and not path.name.startswith(("_", ".")))
        return tuple(found)

    def preset_directories(self) -> tuple[tuple[LoadedAddon, Path], ...]:
        """
            Preset directories of every addon.

            Returns
            ----------
            tuple[tuple[LoadedAddon, Path], ...]
                (addon, directory) pairs.
        """
        found: list[tuple[LoadedAddon, Path]] = []
        for addon in self.addons:
            directory: Path | None = addon.manifest.data_directory(addon.manifest.presets)
            if directory is not None and directory.is_dir():
                found.append((addon, directory))
        return tuple(found)

    def config_keys(self, name: str) -> tuple[Any, ...]:
        """
            Keys of the `[addon:<name>]` section, as argument specs.

            Parameters
            ----------
            name : str
                Addon name.

            Returns
            ----------
            tuple[ArgumentSpec, ...]
                The specs (none for an addon that is not loaded).
        """
        addon: LoadedAddon | None = self.get(name)
        return tuple(key.spec() for key in addon.manifest.config) if addon is not None else ()

    def settings_validator(self, name: str) -> Callable[[Mapping[str, Any]], None] | None:
        """
            Function that validates the `[addon:<name>]` values of an addon beyond their types (`Addon.validate_settings`
            of its manifest, plan 18 section 7.3), resolved on first use.

            Parameters
            ----------
            name : str
                Addon name.

            Returns
            ----------
            Callable[[Mapping[str, Any]], None] | None
                The function, or None when the addon is not loaded or declares none.

            Raises
            ----------
            AddonLoadError
                The reference is broken or does not name a function.
        """
        addon: LoadedAddon | None = self.get(name)
        reference: Any = getattr(addon.manifest, "validate_settings", None) if addon is not None else None
        if addon is None or reference is None:
            return None
        value: Any = resolve_reference(addon, "validate_settings", reference)
        if not callable(value):
            raise AddonLoadError(f"{addon.candidate.label}: validate_settings names a {type(value).__name__}, not a function.")
        return value


# The addon set of a run without addons: vanilla registries only.
EMPTY_ADDONS: AddonSet = AddonSet()
