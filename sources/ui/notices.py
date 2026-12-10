from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


# Toasts kept in the notifications drawer for the session.
NOTICES_KEPT: int = 500


@dataclass(slots=True)
class Notice:
    """
        One toast of the session (ui/01 section 9).
        (dataclass)

        Attributes
        ----------
        time : float
            Wall-clock time.
        severity : str
            `information`, `warning` or `error`.
        text : str
            Text.
        action : Callable[[], Any] | None
            What a click on the toast does.
        read : bool
            Whether the user saw it in the drawer or clicked it.
    """

    time: float
    severity: str
    text: str
    action: Callable[[], Any] | None = None
    read: bool = False


@dataclass
class NoticeCenter:
    """
        Every toast of the session, newest last; never imports Textual.
        (dataclass)

        Attributes
        ----------
        notices : list[Notice]
            The toasts.
    """

    notices: list[Notice] = field(default_factory=list)

    @property
    def unread(self) -> int:
        """
            Toasts not read yet.

            Returns
            ----------
            int
                The count.
        """
        return sum(1 for notice in self.notices if not notice.read)

    def add(self, notice: Notice) -> None:
        """
            Keep a toast.

            Parameters
            ----------
            notice : Notice
                The toast.

            Returns
            ----------
            None
                Nothing.
        """
        self.notices.append(notice)
        del self.notices[:-NOTICES_KEPT]

    def mark_all_read(self) -> None:
        """
            Mark every toast read.

            Returns
            ----------
            None
                Nothing.
        """
        for notice in self.notices:
            notice.read = True

    def line(self, now: float) -> Notice | None:
        """
            Toast of the notification line: the last one for 10 s, then the oldest unread one.

            Parameters
            ----------
            now : float
                Current wall-clock time.

            Returns
            ----------
            Notice | None
                The toast, None for an empty line.
        """
        if self.notices and now - self.notices[-1].time < 10:
            return self.notices[-1]
        return next((notice for notice in self.notices if not notice.read), None)
