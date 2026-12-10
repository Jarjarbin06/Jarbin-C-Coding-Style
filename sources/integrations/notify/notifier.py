import shutil
import subprocess
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from sources.constants import NOTIFY_EXPIRE_MS, NOTIFY_MAX_FAILURES, NOTIFY_MIN_GAP, NOTIFY_TIMEOUT, PROGRAM_NAME
from sources.enums import NotifyOn


# Notification backends, in the order they are tried (plan 14, section 3.1).
BACKEND_NOTIFY_SEND: str = "notify-send"
BACKEND_GDBUS: str = "gdbus"

# Urgency byte of the freedesktop notification specification.
URGENCY_NORMAL: int = 1
URGENCY_CRITICAL: int = 2


def select_backend(env: Mapping[str, str], which: Callable[[str], str | None] = shutil.which) -> tuple[str | None, str]:
    """
        Backend of the desktop notifications: `notify-send`, else `gdbus`; none without a D-Bus session bus.

        Parameters
        ----------
        env : Mapping[str, str]
            Environment variables.
        which : Callable[[str], str | None]
            Program lookup on PATH.

        Returns
        ----------
        tuple[str | None, str]
            The backend (None when there is none) and, without one, the reason.
    """
    runtime: str = env.get("XDG_RUNTIME_DIR", "")
    if not env.get("DBUS_SESSION_BUS_ADDRESS") and not (runtime and Path(runtime, "bus").exists()):
        return None, "no D-Bus session bus"
    for backend in (BACKEND_NOTIFY_SEND, BACKEND_GDBUS):
        if which(backend):
            return backend, ""
    return None, "neither notify-send nor gdbus found"


def gvariant_string(text: str) -> str:
    """
        GVariant string literal of a text (for `gdbus call`).

        Parameters
        ----------
        text : str
            The text.

        Returns
        ----------
        str
            The literal, single-quoted.
    """
    return "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"


def notification_command(backend: str, title: str, body: str, critical: bool) -> list[str]:
    """
        Argument list of one notification (plan 14, section 3.2); never a shell string.

        Parameters
        ----------
        backend : str
            BACKEND_NOTIFY_SEND or BACKEND_GDBUS.
        title : str
            Title.
        body : str
            Body.
        critical : bool
            Whether the urgency is critical.

        Returns
        ----------
        list[str]
            The command.
    """
    if backend == BACKEND_NOTIFY_SEND:
        return [BACKEND_NOTIFY_SEND, f"--app-name={PROGRAM_NAME}", f"--urgency={'critical' if critical else 'normal'}", f"--expire-time={NOTIFY_EXPIRE_MS}", "--", title, body]
    return [
        BACKEND_GDBUS, "call", "--session",
        "--dest=org.freedesktop.Notifications",
        "--object-path=/org/freedesktop/Notifications",
        "--method=org.freedesktop.Notifications.Notify",
        gvariant_string(PROGRAM_NAME), "0", "''", gvariant_string(title), gvariant_string(body), "[]",
        f"{{'urgency': <byte {URGENCY_CRITICAL if critical else URGENCY_NORMAL}>}}", str(NOTIFY_EXPIRE_MS),
    ]


def should_notify(mode: NotifyOn, first: bool, before: frozenset[str] | None, after: frozenset[str] | None,
                  was_error: bool, is_error: bool) -> bool:
    """
        Whether a run notifies (plan 14, section 3.3), from the counted fingerprints of the previous successful run
        and of this run.

        Parameters
        ----------
        mode : NotifyOn
            `--notify-on`.
        first : bool
            Whether this is the first run.
        before : frozenset[str] | None
            Counted fingerprints of the previous successful run (None before the first one).
        after : frozenset[str] | None
            Counted fingerprints of this run (None for an error run).
        was_error : bool
            Whether the previous run was an error run.
        is_error : bool
            Whether this run is an error run.

        Returns
        ----------
        bool
            True when a notification is sent.
    """
    if mode is NotifyOn.ALWAYS:
        return True
    if first:
        return False
    new: bool = after is not None and before is not None and bool(after - before)
    if mode is NotifyOn.NEW:
        return new
    if is_error:
        return not was_error
    gone: bool = after is not None and before is not None and bool(before - after)
    return was_error or new or gone


@dataclass(slots=True)
class Notifier:
    """
        Sends the desktop notifications of `jccs watch` (plan 14, section 3.4): at most one per NOTIFY_MIN_GAP
        seconds (a notification inside the window is dropped), turned off after NOTIFY_MAX_FAILURES consecutive
        failures. It never raises.
        (dataclass)

        Attributes
        ----------
        backend : str
            BACKEND_NOTIFY_SEND or BACKEND_GDBUS.
        runner : Callable[..., subprocess.CompletedProcess]
            Runs a command (subprocess.run).
        clock : Callable[[], float]
            Monotonic clock.
        failures : int
            Consecutive failures.
        enabled : bool
            Whether notifications are still sent.
        last : float | None
            Time of the last notification sent.
    """

    backend: str
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run
    clock: Callable[[], float] = time.monotonic
    failures: int = 0
    enabled: bool = True
    last: float | None = field(default=None)

    def send(self, title: str, body: str, critical: bool) -> list[str]:
        """
            Send one notification.

            Parameters
            ----------
            title : str
                Title.
            body : str
                Body.
            critical : bool
                Whether the urgency is critical.

            Returns
            ----------
            list[str]
                Warnings to print (empty when sent, dropped by the rate limit, or off).
        """
        if not self.enabled:
            return []
        now: float = self.clock()
        if self.last is not None and now - self.last < NOTIFY_MIN_GAP:
            return []
        self.last = now
        try:
            completed = self.runner(notification_command(self.backend, title, body, critical), stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=NOTIFY_TIMEOUT, check=False)
            problem: str = "" if completed.returncode == 0 else (completed.stderr.decode("utf-8", "replace").strip().splitlines() or [f"exit {completed.returncode}"])[0]
        except subprocess.TimeoutExpired:
            problem = f"no answer in {NOTIFY_TIMEOUT:g} s"
        except OSError as error:
            problem = error.strerror or str(error)
        if not problem:
            self.failures = 0
            return []
        self.failures += 1
        warnings: list[str] = [f"notification failed: {problem}"]
        if self.failures >= NOTIFY_MAX_FAILURES:
            self.enabled = False
            warnings.append(f"--notify: {NOTIFY_MAX_FAILURES} notifications failed in a row; notifications disabled")
        return warnings
