import hashlib
import os
import stat
import tempfile
from pathlib import Path


def sha256_hex(content: bytes) -> str:
    """
        SHA-256 of a content.

        Parameters
        ----------
        content : bytes
            The content.

        Returns
        ----------
        str
            Hexadecimal digest.
    """
    return hashlib.sha256(content).hexdigest()


def inside(root: Path, path: Path) -> bool:
    """
        Whether a path stays inside a directory once resolved (plan 07, section 7: never touch files outside
        the analysis root).

        Parameters
        ----------
        root : Path
            The directory.
        path : Path
            The path.

        Returns
        ----------
        bool
            True when the path is under the directory.
    """
    try:
        path.resolve().relative_to(root.resolve())
    except ValueError:
        return False
    return True


def replace_file(path: Path, content: bytes, *, expected: bytes | None = None) -> str | None:
    """
        Replace a file atomically (temporary file in the same directory, fsync, os.replace) keeping its mode
        (plan 07, section 8). The file is not touched when it is a symbolic link, or when its current content is
        not `expected` (modified since it was read).

        Parameters
        ----------
        path : Path
            The file.
        content : bytes
            New content.
        expected : bytes | None
            Content the file must still have, or None to skip the check.

        Returns
        ----------
        str | None
            Why the file was not written, or None on success.
    """
    try:
        if path.is_symlink():
            return "is a symbolic link"
        if expected is not None and sha256_hex(path.read_bytes()) != sha256_hex(expected):
            return "modified since it was read"
        mode: int = stat.S_IMODE(path.stat().st_mode)
        descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".jccs-tmp")
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            os.chmod(temporary, mode)
            os.replace(temporary, path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise
    except OSError as error:
        return error.strerror or type(error).__name__
    return None
