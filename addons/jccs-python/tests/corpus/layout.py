"""Layout of a module: imports, definitions, decorators, docstrings and comments."""
from __future__ import annotations

import os
import sys
from collections.abc import Iterator

__all__ = ["Shape", "area", "walk"]

# A module constant.
LIMIT: int = 10


class Shape:
    """A shape with a name."""

    sides: int = 0

    def __init__(self, name: str, *args: int, scale: float = 1.0, **kwargs: str) -> None:
        """Create the shape."""
        self.name = name
        self._args = args

    @property
    def label(self) -> str:
        return f"{self.name!r:>{LIMIT}}"

    @staticmethod
    def _helper(value):
        return value  # inline comment

    async def load(self) -> None:
        async with self.lock() as handle:
            async for item in handle:
                await item


def area(width: float, height: float = 1.0) -> float:
    '''Area of a rectangle.

    Args:
        width: The width.
    '''
    if width < 0 or height < 0:
        raise ValueError("negative size")
    elif width == 0:
        return 0.0
    else:
        pass
    total = width * height
    return total


def walk(root: str) -> Iterator[str]:
    def inner(path):
        yield from os.listdir(path)

    try:
        for name in inner(root):
            if (size := len(name)) > LIMIT:
                continue
            yield name
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
    finally:
        pass
    with open(root) as first, open(root) as second:
        pass
    while False:
        break
    squares = [x * x for x in range(10) if x % 2]
    pairs = {key: value for key, value in zip("ab", "cd")}
    unique = {item for item in squares}
    lazy = (item for item in unique)
    func = lambda a, b=2: a + b
    match root:
        case "a" | "b":
            pass
        case [first, *rest]:
            pass
        case {"key": value, **others}:
            pass
        case Shape(name="x"):
            pass
        case _:
            pass
    del squares
    assert func(1), "message"
    return None


def reset() -> None:
    global LIMIT
    LIMIT = 0


type Alias = list[int]


def generic[T](items: list[T]) -> T:
    return items[0]


if __name__ == "__main__":
    area(1, 2)
