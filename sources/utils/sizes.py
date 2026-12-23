import re


# Bytes of each unit of a memory size (`768M`, `1G`; base 1024; plan 38, MEM-07).
MEMORY_UNITS: dict[str, int] = {"K": 1024, "M": 1024 ** 2, "G": 1024 ** 3}

# Smallest memory budget accepted (`[jccs] max_memory`, `--max-memory`; plan 38, MEM-07).
MAX_MEMORY_FLOOR: int = 256 * 1024 ** 2

# Value of `--max-memory` (or of `[jccs] max_memory`) meaning no limit.
MAX_MEMORY_NONE: str = "none"

# A memory size as written: a number, an optional fraction and a unit.
MEMORY_SIZE_PATTERN: re.Pattern[str] = re.compile(r"(\d+(?:\.\d+)?)\s*([KkMmGg])")


def parse_memory_size(text: str) -> int | None:
    """
        Read a memory size (plan 38, MEM-07): `768M`, `1G`, `1.5G` (units K, M and G, base 1024); empty or `none` means
        no limit.

        Parameters
        ----------
        text : str
            The value as written.

        Returns
        ----------
        int | None
            The size in bytes, or None for no limit.

        Raises
        ----------
        ValueError
            The value is not a size, or is below `MAX_MEMORY_FLOOR`; the message says why.
    """
    value: str = text.strip()
    if not value or value.lower() == MAX_MEMORY_NONE:
        return None
    match: re.Match[str] | None = MEMORY_SIZE_PATTERN.fullmatch(value)
    if match is None:
        raise ValueError(f"'{value}' is not a memory size (write it as 768M, 1G or 1.5G, or {MAX_MEMORY_NONE})")
    size: int = int(float(match.group(1)) * MEMORY_UNITS[match.group(2).upper()])
    if size < MAX_MEMORY_FLOOR:
        raise ValueError(f"'{value}' is below the smallest budget, {MAX_MEMORY_FLOOR // MEMORY_UNITS['M']}M")
    return size

