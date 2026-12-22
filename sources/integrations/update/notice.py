import os
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sources.constants import INSTALL_ROOT, NO_UPDATE_CHECK_VARIABLE, NOTICE_FILE_NAME, PROGRAM_NAME, PROGRAM_VERSION
from sources.integrations.update.releases import Fetcher, Release, Version, http_fetcher, parse_release_version, select_latest
from sources.integrations.update.state import UpdateState, load_state, save_state, state_directory


# Lock file of the state directory, held by the background check (NOTICE-01).
LOCK_FILE_NAME: str = "update.lock"

# Age, in seconds, of the last check past which a terminal command starts a new one (NOTICE-01).
NOTICE_CHECK_INTERVAL: int = 24 * 3600

# Age, in seconds, of the last notice line past which the end of an output prints it again (NOTICE-05).
NOTICE_LINE_INTERVAL: int = 24 * 3600

# Time budget, in seconds, of the network requests of the background check.
NOTICE_HTTP_TIMEOUT: float = 5.0

# Age, in seconds, past which a lock file is left by a dead check and is taken over.
LOCK_STALE_SECONDS: int = 600

# Variable set by CI services; no check and no notice there.
CI_VARIABLE: str = "CI"

# Format of the times of the state file (UTC).
TIME_FORMAT: str = "%Y-%m-%dT%H:%M:%SZ"

# Starts a detached process from its argv and its environment (the tests pass a recorder).
Starter = Callable[[Sequence[str], Mapping[str, str]], None]


def notice_text(current: str, latest: str) -> str:
    """
        The notice line of every surface (NOTICE-02): `jccs 3.9.0 is available (you have 3.8.0): run jccs update`.

        Parameters
        ----------
        current : str
            Running version.
        latest : str
            Newer release.

        Returns
        ----------
        str
            The text, without a newline.
    """
    return f"{PROGRAM_NAME} {latest} is available (you have {current}): run {PROGRAM_NAME} update"


def notice_path(environment: Mapping[str, str]) -> Path:
    """
        Path of the notice file (`$XDG_STATE_HOME/jccs/update-notice`, else `~/.local/state/jccs/update-notice`).

        Parameters
        ----------
        environment : Mapping[str, str]
            Process environment.

        Returns
        ----------
        Path
            The path.
    """
    return state_directory(environment) / NOTICE_FILE_NAME


def _parse_time(text: str | None) -> datetime | None:
    """
        A time of the state file, or None when absent or invalid.

        Parameters
        ----------
        text : str | None
            The text.

        Returns
        ----------
        datetime | None
            The UTC time.
    """
    if not text:
        return None
    try:
        return datetime.strptime(text, TIME_FORMAT).replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _stamp(now: datetime) -> str:
    """
        A time as the state file writes it.

        Parameters
        ----------
        now : datetime
            UTC time.

        Returns
        ----------
        str
            The text.
    """
    return now.astimezone(timezone.utc).strftime(TIME_FORMAT)


def newer_release(state: UpdateState, current: str = PROGRAM_VERSION) -> str | None:
    """
        The release to announce: the latest one found by the last check when it is newer than the running version and
        the version is not pinned.

        Parameters
        ----------
        state : UpdateState
            Update state.
        current : str
            Running version.

        Returns
        ----------
        str | None
            The version text, or None.
    """
    if state.pinned is not None or state.latest is None:
        return None
    latest: Version | None = parse_release_version(state.latest)
    running: Version | None = parse_release_version(current)
    return state.latest if latest is not None and running is not None and latest > running else None


def check_due(state: UpdateState, now: datetime) -> bool:
    """
        Whether the last check is older than `NOTICE_CHECK_INTERVAL`, or never ran.

        Parameters
        ----------
        state : UpdateState
            Update state.
        now : datetime
            UTC time.

        Returns
        ----------
        bool
            True when a check is due.
    """
    last: datetime | None = _parse_time(state.last_check)
    return last is None or now - last >= timedelta(seconds=NOTICE_CHECK_INTERVAL) or last > now


def check_wanted(environment: Mapping[str, str], interactive: bool, enabled: bool, state: UpdateState) -> bool:
    """
        Whether this process may start a background check (NOTICE-01): a terminal, not CI, not turned off by the
        variable or `[update] check`, not pinned.

        Parameters
        ----------
        environment : Mapping[str, str]
            Process environment.
        interactive : bool
            Whether stdin or stderr is a terminal and the command is not run with `--ci`.
        enabled : bool
            `[update] check` of the global config.
        state : UpdateState
            Update state.

        Returns
        ----------
        bool
            True when a check may start.
    """
    return interactive and enabled and not environment.get(CI_VARIABLE) and environment.get(NO_UPDATE_CHECK_VARIABLE) != "1" and state.pinned is None


def _take_lock(directory: Path, now: datetime) -> bool:
    """
        Take the lock of the background check; a lock older than `LOCK_STALE_SECONDS` is taken over.

        Parameters
        ----------
        directory : Path
            State directory.
        now : datetime
            UTC time.

        Returns
        ----------
        bool
            True when this process holds the lock.
    """
    lock: Path = directory / LOCK_FILE_NAME
    try:
        directory.mkdir(parents=True, exist_ok=True)
        descriptor: int = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        try:
            age: float = now.timestamp() - lock.stat().st_mtime
        except OSError:
            return False
        if age < LOCK_STALE_SECONDS:
            return False
        try:
            lock.unlink()
            descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except OSError:
            return False
    except OSError:
        return False
    os.close(descriptor)
    return True


def _release_lock(directory: Path) -> None:
    """
        Remove the lock of the background check.

        Parameters
        ----------
        directory : Path
            State directory.

        Returns
        ----------
        None
            Nothing.
    """
    try:
        (directory / LOCK_FILE_NAME).unlink()
    except OSError:
        pass


def check_command(executable: str = sys.executable, home: Path = INSTALL_ROOT, compiled: bool | None = None) -> list[str] | None:
    """
        Command of the background check: this interpreter runs `record_main` of this module, from the installation of
        the running JCCS. None for a compiled binary, which cannot run a module.

        Parameters
        ----------
        executable : str
            Interpreter.
        home : Path
            Directory holding `sources/`.
        compiled : bool | None
            Whether JCCS runs as a compiled binary (None: `compiled_binary()`).

        Returns
        ----------
        list[str] | None
            The argv, or None.
    """
    from sources.utils.build_info import compiled_binary

    if compiled_binary() if compiled is None else compiled:
        return None
    code: str = f"import sys; sys.path.insert(0, {str(home)!r}); from sources.integrations.update.notice import record_main; record_main()"
    return [executable, "-I", "-c", code]


def _detached(argv: Sequence[str], environment: Mapping[str, str]) -> None:
    """
        Start a process that outlives this one, without a terminal and without waiting for it.

        Parameters
        ----------
        argv : Sequence[str]
            The command.
        environment : Mapping[str, str]
            Its environment.

        Returns
        ----------
        None
            Nothing.
    """
    subprocess.Popen(list(argv), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=dict(environment),
                     start_new_session=True, close_fds=True)


def start_check(environment: Mapping[str, str], *, interactive: bool, enabled: bool, now: datetime | None = None, starter: Starter | None = None) -> bool:
    """
        Start the background check when it is wanted and due (NOTICE-01): the lock is taken here, released by the
        check; nothing waits for it.

        Parameters
        ----------
        environment : Mapping[str, str]
            Process environment.
        interactive : bool
            Whether the command runs in a terminal, without `--ci`.
        enabled : bool
            `[update] check` of the global config.
        now : datetime | None
            UTC time (None: now).
        starter : Starter | None
            Starts the process (None: a detached `subprocess.Popen`).

        Returns
        ----------
        bool
            True when a check was started.
    """
    moment: datetime = now or datetime.now(timezone.utc)
    directory: Path = state_directory(environment)
    state: UpdateState = load_state(directory)
    if not check_wanted(environment, interactive, enabled, state) or not check_due(state, moment):
        return False
    argv: list[str] | None = check_command()
    if argv is None or not _take_lock(directory, moment):
        return False
    try:
        (starter or _detached)(argv, environment)
    except OSError:
        _release_lock(directory)
        return False
    return True


def write_notice(environment: Mapping[str, str], latest: str | None, current: str = PROGRAM_VERSION) -> None:
    """
        Write the notice file for a newer release, or remove it (None, or a release not newer than the running one).

        Parameters
        ----------
        environment : Mapping[str, str]
            Process environment.
        latest : str | None
            Release to announce.
        current : str
            Running version.

        Returns
        ----------
        None
            Nothing.
    """
    path: Path = notice_path(environment)
    newer: Version | None = parse_release_version(latest) if latest else None
    running: Version | None = parse_release_version(current)
    try:
        if newer is None or running is None or newer <= running:
            path.unlink(missing_ok=True)
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary: Path = path.with_name(f".{path.name}.tmp")
        temporary.write_text(notice_text(current, newer.text) + "\n", encoding="utf-8")
        os.replace(temporary, path)
    except OSError:
        pass


def record_check(environment: Mapping[str, str], *, fetch: Fetcher | None = None, target: Any = None, now: datetime | None = None,
                 current: str = PROGRAM_VERSION) -> str | None:
    """
        The background check (NOTICE-01): list the releases of the install method, as `jccs update --check` does, write
        `last_check`, `latest` and `checked_version` in the state file, then the notice file; a failure only writes
        `last_check`. The lock is released at the end.

        Parameters
        ----------
        environment : Mapping[str, str]
            Process environment.
        fetch : Fetcher | None
            HTTP fetcher (None: `http_fetcher` with `NOTICE_HTTP_TIMEOUT`).
        target : Any
            Install method (None: `detect_install` of the running JCCS).
        now : datetime | None
            UTC time (None: now).
        current : str
            Running version.

        Returns
        ----------
        str | None
            The latest release found, or None (none, or the check failed).
    """
    from sources.errors.base import JccsError
    from sources.integrations.update.installers import available_releases, detect_install
    from sources.utils.build_info import collect_build_info

    directory: Path = state_directory(environment)
    state: UpdateState = load_state(directory)
    state.last_check = _stamp(now or datetime.now(timezone.utc))
    found: str | None = None
    try:
        install: Any = target if target is not None else detect_install(collect_build_info().source, INSTALL_ROOT)
        releases: list[Release] = available_releases(install, fetch or http_fetcher(environment, NOTICE_HTTP_TIMEOUT), environment, NOTICE_HTTP_TIMEOUT)
        latest: Release | None = select_latest(releases, beta=state.channel == "beta")
        found = latest.version.text if latest is not None else None
        state.latest = found
        state.checked_version = current
        write_notice(environment, None if state.pinned else found, current)
    except (JccsError, OSError, ValueError):
        found = None
    try:
        save_state(directory, state)
    except OSError:
        pass
    _release_lock(directory)
    return found


def remember_latest(environment: Mapping[str, str], latest: str | None, *, now: datetime | None = None, current: str = PROGRAM_VERSION) -> None:
    """
        Record what `jccs update --check` found, as the background check does, and refresh the notice file; after an
        update or a rollback (`latest` None) only the notice file is removed.

        Parameters
        ----------
        environment : Mapping[str, str]
            Process environment.
        latest : str | None
            Latest release found, or None to remove the notice.
        now : datetime | None
            UTC time (None: now).
        current : str
            Running version.

        Returns
        ----------
        None
            Nothing.
    """
    if latest is None:
        write_notice(environment, None, current)
        return
    directory: Path = state_directory(environment)
    state: UpdateState = load_state(directory)
    state.last_check = _stamp(now or datetime.now(timezone.utc))
    state.latest = latest
    state.checked_version = current
    try:
        save_state(directory, state)
    except OSError:
        return
    write_notice(environment, None if state.pinned else latest, current)


def output_notice(environment: Mapping[str, str], now: datetime | None = None, current: str = PROGRAM_VERSION) -> str | None:
    """
        The notice line to print at the end of an output (NOTICE-05), at most once per `NOTICE_LINE_INTERVAL`: the text
        when a newer release is known and the line was not printed recently, and the time is recorded; None otherwise.

        Parameters
        ----------
        environment : Mapping[str, str]
            Process environment.
        now : datetime | None
            UTC time (None: now).
        current : str
            Running version.

        Returns
        ----------
        str | None
            The text, or None.
    """
    moment: datetime = now or datetime.now(timezone.utc)
    directory: Path = state_directory(environment)
    state: UpdateState = load_state(directory)
    newer: str | None = newer_release(state, current)
    if newer is None:
        return None
    last: datetime | None = _parse_time(state.last_notice)
    if last is not None and last <= moment and moment - last < timedelta(seconds=NOTICE_LINE_INTERVAL):
        return None
    state.last_notice = _stamp(moment)
    try:
        save_state(directory, state)
    except OSError:
        return None
    return notice_text(current, newer)


def known_notice(environment: Mapping[str, str], current: str = PROGRAM_VERSION) -> str | None:
    """
        The notice text when the state file knows a newer release (the `jccs ui` banner, NOTICE-07); never writes.

        Parameters
        ----------
        environment : Mapping[str, str]
            Process environment.
        current : str
            Running version.

        Returns
        ----------
        str | None
            The text, or None.
    """
    newer: str | None = newer_release(load_state(state_directory(environment)), current)
    return notice_text(current, newer) if newer is not None else None


def record_main() -> None:
    """
        Entry point of the detached background check (`check_command`): never prints, never raises.

        Returns
        ----------
        None
            Nothing.
    """
    try:
        record_check(os.environ)
    except Exception:  # noqa: BLE001 - a detached check must end silently, whatever happened
        _release_lock(state_directory(os.environ))
