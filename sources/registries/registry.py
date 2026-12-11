import difflib
from collections.abc import Iterator, Sequence
from dataclasses import dataclass


# Package of everything shipped with JCCS (plan 21, REG-02).
VANILLA_PACKAGE: str = "jccs"

# Separator of a qualified name (`<package>:<name>`).
QUALIFIER: str = ":"


class RegistryError(ValueError):
    """
        A name registered twice, registered after the freeze, or looked up but unknown.
        (ValueError)

        Attributes
        ----------
        suggestions : tuple[str, ...]
            Close qualified names, for an unknown name.
    """

    def __init__(self, message: str, suggestions: Sequence[str] = ()) -> None:
        """
            Create the error.

            Parameters
            ----------
            message : str
                What went wrong.
            suggestions : Sequence[str]
                Close qualified names.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(message)
        self.suggestions: tuple[str, ...] = tuple(suggestions)


@dataclass(frozen=True, slots=True)
class Entry[T]:
    """
        One registered item.
        (dataclass)

        Attributes
        ----------
        package : str
            Package that registered it (`jccs` or an addon name).
        name : str
            Bare name.
        item : T
            The item.
        origin : str
            `builtin`, `addon:<name>` or `custom` (plan 21, REG-07).
    """

    package: str
    name: str
    item: T
    origin: str

    @property
    def qualified(self) -> str:
        """
            Qualified name.

            Returns
            ----------
            str
                `<package>:<name>`.
        """
        return f"{self.package}{QUALIFIER}{self.name}"


def split_qualified(name: str) -> tuple[str | None, str]:
    """
        Split a possibly qualified name.

        Parameters
        ----------
        name : str
            `<package>:<name>` or a bare name.

        Returns
        ----------
        tuple[str | None, str]
            (package or None, bare name).
    """
    package, separator, bare = name.strip().partition(QUALIFIER)
    return (package, bare) if separator else (None, package)


class Registry[T]:
    """
        Items of one sort (primitives, fixers, presets, ...) keyed by qualified names, built once per run from
        vanilla then from each addon, then frozen (plan 21, section 3, REG-01 and REG-04).

        Attributes
        ----------
        label : str
            What the registry holds, for messages ("primitive", "fixer").
        frozen : bool
            Whether registration is closed.
    """

    def __init__(self, label: str) -> None:
        """
            Create an empty registry.

            Parameters
            ----------
            label : str
                What it holds.

            Returns
            ----------
            None
                Nothing.
        """
        self.label: str = label
        self.frozen: bool = False
        self._entries: dict[str, Entry[T]] = {}

    def register(self, package: str, name: str, item: T, *, origin: str) -> None:
        """
            Add an item.

            Parameters
            ----------
            package : str
                Package registering it.
            name : str
                Bare name.
            item : T
                The item.
            origin : str
                `builtin`, `addon:<name>` or `custom`.

            Returns
            ----------
            None
                Nothing.

            Raises
            ----------
            RegistryError
                The registry is frozen, or the qualified name exists already.
        """
        if self.frozen:
            raise RegistryError(f"The {self.label} registry is frozen: '{package}{QUALIFIER}{name}' cannot be registered.")
        entry: Entry[T] = Entry(package, name, item, origin)
        existing: Entry[T] | None = self._entries.get(entry.qualified)
        if existing is not None:
            raise RegistryError(f"The {self.label} '{entry.qualified}' is registered twice ({existing.origin} and {origin}).")
        self._entries[entry.qualified] = entry

    def freeze(self) -> "Registry[T]":
        """
            Close registration.

            Returns
            ----------
            Registry[T]
                The registry itself.
        """
        self.frozen = True
        return self

    def __contains__(self, qualified: object) -> bool:
        """
            Whether a qualified name is registered.

            Parameters
            ----------
            qualified : object
                The name.

            Returns
            ----------
            bool
                True when registered.
        """
        return qualified in self._entries

    def entry(self, qualified: str) -> Entry[T]:
        """
            Entry of a qualified name.

            Parameters
            ----------
            qualified : str
                `<package>:<name>`.

            Returns
            ----------
            Entry[T]
                The entry.

            Raises
            ----------
            RegistryError
                The name is unknown.
        """
        found: Entry[T] | None = self._entries.get(qualified)
        if found is None:
            raise RegistryError(f"Unknown {self.label} '{qualified}'.", self.suggestions(qualified))
        return found

    def get(self, qualified: str) -> T:
        """
            Item of a qualified name.

            Parameters
            ----------
            qualified : str
                `<package>:<name>`.

            Returns
            ----------
            T
                The item.

            Raises
            ----------
            RegistryError
                The name is unknown.
        """
        return self.entry(qualified).item

    def resolve(self, name: str, *, packages: Sequence[str] = (VANILLA_PACKAGE,)) -> Entry[T]:
        """
            Entry of a name as written: a qualified name is looked up as is; a bare name in each package of
            `packages`, in order (plan 21, section 2.2, REG-03).

            Parameters
            ----------
            name : str
                The name as written.
            packages : Sequence[str]
                Packages searched for a bare name.

            Returns
            ----------
            Entry[T]
                The entry.

            Raises
            ----------
            RegistryError
                Nothing matches.
        """
        package, bare = split_qualified(name)
        if package is not None:
            return self.entry(f"{package}{QUALIFIER}{bare}")
        for candidate in packages:
            found: Entry[T] | None = self._entries.get(f"{candidate}{QUALIFIER}{bare}")
            if found is not None:
                return found
        raise RegistryError(f"Unknown {self.label} '{name}'.", self.suggestions(name))

    def items(self, package: str | None = None) -> Iterator[Entry[T]]:
        """
            Entries, in registration order.

            Parameters
            ----------
            package : str | None
                Only this package (None: every package).

            Returns
            ----------
            Iterator[Entry[T]]
                The entries.
        """
        return (entry for entry in self._entries.values() if package is None or entry.package == package)

    def suggestions(self, name: str) -> tuple[str, ...]:
        """
            Close qualified names of a name, bare names compared with the bare part.

            Parameters
            ----------
            name : str
                The unknown name.

            Returns
            ----------
            tuple[str, ...]
                Up to two qualified names.
        """
        _, bare = split_qualified(name)
        by_bare: dict[str, str] = {entry.name: entry.qualified for entry in self._entries.values()}
        close: list[str] = difflib.get_close_matches(bare, list(by_bare), n=2)
        return tuple(by_bare[item] for item in close)
