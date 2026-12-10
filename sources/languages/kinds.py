from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath
from types import MappingProxyType

from sources.enums import FileKind
from sources.utils.globs import match_glob


# Separator of a qualified file kind (`c:source`) and of a language wildcard (`c:*`).
KIND_SEPARATOR: str = ":"

# Value of `applies_to` meaning every kind of every language, `other` included.
ANY_KIND: str = "any"

# Kind of a file no checked language claims.
OTHER_KIND: str = FileKind.OTHER.value

# Strength of a claim on an exact file name, a glob and a shebang (plan 20, section 3.2).
NAME_STRENGTH: int = 3
GLOB_STRENGTH: int = 2
SHEBANG_STRENGTH: int = 1


@dataclass(frozen=True, slots=True)
class Claim:
    """
        How a file kind recognises its files (plan 20, section 3.2).
        (dataclass)

        Attributes
        ----------
        pattern : str
            Exact file name, glob (relative to the root, `*.c`, `src/**/*.inl`) or shebang word (`python3`).
        strength : int
            NAME_STRENGTH, GLOB_STRENGTH or SHEBANG_STRENGTH.
    """

    pattern: str
    strength: int

    def matches(self, path: str, head: bytes = b"") -> bool:
        """
            Whether the claim covers a file.

            Parameters
            ----------
            path : str
                Relative POSIX path.
            head : bytes
                First bytes of the file (shebang claims).

            Returns
            ----------
            bool
                True when it matches.
        """
        if self.strength == NAME_STRENGTH:
            return PurePosixPath(path).name == self.pattern
        if self.strength == GLOB_STRENGTH:
            if self.pattern.startswith("*.") and "/" not in self.pattern and not set(self.pattern[2:]) & set("*?["):
                return PurePosixPath(path).suffix.lower() == self.pattern[1:].lower()
            return match_glob(path, self.pattern) or ("/" not in self.pattern and match_glob(PurePosixPath(path).name, self.pattern))
        line: bytes = head.split(b"\n", 1)[0]
        return line.startswith(b"#!") and self.pattern.encode("utf-8") in line.split(b"/")[-1].split()


@dataclass(frozen=True, slots=True)
class KindSpec:
    """
        One file kind of a language (plan 20, section 3.1).
        (dataclass)

        Attributes
        ----------
        id : str
            Identifier used everywhere in JCCS: the short alias of a vanilla kind (`c`, `h`, `make`), else the
            qualified form (`python:source`).
        language : str
            Language of the kind.
        name : str
            Name inside the language (`source`, `header`, `makefile`).
        claims : tuple[Claim, ...]
            How its files are recognised.
        package : str
            Who registered it (`jccs`, or an addon name).
    """

    id: str
    language: str
    name: str
    claims: tuple[Claim, ...]
    package: str = "jccs"

    @property
    def qualified(self) -> str:
        """
            Qualified form of the kind.

            Returns
            ----------
            str
                `<language>:<name>` (`c:source`).
        """
        return f"{self.language}{KIND_SEPARATOR}{self.name}"


# Vanilla kinds: C sources and headers, Makefiles. Their identifiers are the 2.2.0 values, kept forever (LANG-03).
VANILLA_KINDS: tuple[KindSpec, ...] = (
    KindSpec(FileKind.C.value, "c", "source", (Claim("*.c", GLOB_STRENGTH),)),
    KindSpec(FileKind.H.value, "c", "header", (Claim("*.h", GLOB_STRENGTH),)),
    KindSpec(FileKind.MAKE.value, "make", "makefile", (
        Claim("Makefile", NAME_STRENGTH), Claim("makefile", NAME_STRENGTH), Claim("GNUmakefile", NAME_STRENGTH),
        Claim("*.mk", GLOB_STRENGTH),
    )),
)


class KindRegistry:
    """
        Every file kind of every loaded language, with the resolution of the names written in rule files and in
        `[files]` (plan 20, section 3). Vanilla kinds are registered first; addons add theirs.

        Attributes
        ----------
        kinds : Mapping[str, KindSpec]
            Kinds by identifier, in registration order.
    """

    def __init__(self, kinds: Iterable[KindSpec] = VANILLA_KINDS) -> None:
        """
            Index the kinds.

            Parameters
            ----------
            kinds : Iterable[KindSpec]
                The kinds.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            ValueError
                Two kinds share an identifier or a qualified form.
        """
        indexed: dict[str, KindSpec] = {}
        qualified: dict[str, str] = {}
        for spec in kinds:
            if spec.id in indexed or spec.qualified in qualified:
                raise ValueError(f"File kind '{spec.qualified}' is registered twice.")
            indexed[spec.id] = spec
            qualified[spec.qualified] = spec.id
        self.kinds: Mapping[str, KindSpec] = MappingProxyType(indexed)
        self._qualified: Mapping[str, str] = MappingProxyType(qualified)

    @property
    def languages(self) -> tuple[str, ...]:
        """
            Languages that have at least one kind, in registration order.

            Returns
            ----------
            tuple[str, ...]
                The languages.
        """
        return tuple(dict.fromkeys(spec.language for spec in self.kinds.values()))

    def language_of(self, kind: str) -> str:
        """
            Language of a kind.

            Parameters
            ----------
            kind : str
                Kind identifier.

            Returns
            ----------
            str
                The language, or "" for `other` and unknown kinds.
        """
        spec: KindSpec | None = self.kinds.get(kind)
        return spec.language if spec is not None else ""

    def of_language(self, language: str) -> frozenset[str]:
        """
            Kinds of a language.

            Parameters
            ----------
            language : str
                The language.

            Returns
            ----------
            frozenset[str]
                Kind identifiers.
        """
        return frozenset(spec.id for spec in self.kinds.values() if spec.language == language)

    def resolve(self, name: str) -> frozenset[str] | None:
        """
            Kinds a name of `applies_to`, `where.file_kind` or `[files]` designates: a kind identifier or alias
            (`c`, `h`, `make`, `other`), a qualified kind (`c:source`), a language (`python`, or `python:*`), or
            `any`. Aliases win over a language name, so `c` stays the C sources (plan 20, section 3.1).

            Parameters
            ----------
            name : str
                The name as written.

            Returns
            ----------
            frozenset[str] | None
                Kind identifiers (`other` included for `any`), or None when the name is unknown.
        """
        text: str = name.strip()
        if text == ANY_KIND:
            return frozenset(self.kinds) | {OTHER_KIND}
        if text == OTHER_KIND:
            return frozenset({OTHER_KIND})
        if text in self.kinds:
            return frozenset({text})
        if text in self._qualified:
            return frozenset({self._qualified[text]})
        language: str = text[:-2] if text.endswith(KIND_SEPARATOR + "*") else text
        kinds: frozenset[str] = self.of_language(language)
        return kinds or None

    def first_kind(self, language: str) -> str | None:
        """
            First kind a language declares (`[files] *.inl = c` gives `c:source`).

            Parameters
            ----------
            language : str
                The language.

            Returns
            ----------
            str | None
                The kind identifier, or None for an unknown language.
        """
        return next((spec.id for spec in self.kinds.values() if spec.language == language), None)

    def names(self) -> tuple[str, ...]:
        """
            Every name `resolve` accepts, for error hints.

            Returns
            ----------
            tuple[str, ...]
                Identifiers, qualified forms, languages, `other` and `any`.
        """
        return (*self.kinds, *self._qualified, *self.languages, OTHER_KIND, ANY_KIND)


# Registry of the vanilla kinds (C and Make).
VANILLA_KIND_REGISTRY: KindRegistry = KindRegistry()


def assign_kind(path: str, head: bytes = b"", *, registry: KindRegistry = VANILLA_KIND_REGISTRY, languages: Iterable[str] | None = None,
                files: Iterable[tuple[str, str]] = ()) -> str:
    """
        Kind of a file (plan 20, section 3.3): the first matching `[files]` glob, else the strongest claim of the
        checked languages (a vanilla kind wins a tie), else `other`.

        Parameters
        ----------
        path : str
            Relative POSIX path.
        head : bytes
            First bytes of the file (shebang claims).
        registry : KindRegistry
            Known kinds.
        languages : Iterable[str] | None
            Checked languages (None: every language of the registry).
        files : Iterable[tuple[str, str]]
            `[files]` entries as (glob, value): value is a kind, a language or `none`.

        Returns
        ----------
        str
            The kind identifier.
    """
    checked: frozenset[str] = frozenset(registry.languages if languages is None else languages)
    for glob, value in files:
        if match_glob(path, glob):
            if value.strip() == "none":
                return OTHER_KIND
            resolved: frozenset[str] | None = registry.resolve(value)
            if resolved is not None and value.strip() in registry.languages:
                first: str | None = registry.first_kind(value.strip())
                resolved = frozenset({first}) if first is not None else resolved
            if resolved and len(resolved) == 1:
                kind: str = next(iter(resolved))
                return kind if registry.language_of(kind) in checked else OTHER_KIND
    best: tuple[int, int, str] | None = None
    for order, spec in enumerate(registry.kinds.values()):
        if spec.language not in checked:
            continue
        for claim in spec.claims:
            if claim.strength == SHEBANG_STRENGTH and "." in PurePosixPath(path).name:
                continue
            if claim.matches(path, head):
                rank: tuple[int, int, str] = (claim.strength, 1 if spec.package == "jccs" else 0, spec.id)
                if best is None or rank[:2] > best[:2]:
                    best = rank
    return best[2] if best is not None else OTHER_KIND
