from collections.abc import Callable
from typing import Any

from textual import events, on
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, OptionList, Static
from textual.widgets.option_list import Option


class JccsModal(ModalScreen[Any]):
    """
        Base of the modals (ui/01 section 11): `Escape` closes, a click outside closes when nothing is pending, focus
        returns to the opener (Textual restores it, UIN-04).
        (ModalScreen -> JccsModal)
    """

    BINDINGS = [Binding("escape", "close", "Close", show=False)]

    # Whether a click outside the dialog closes it.
    CLOSE_ON_OUTSIDE_CLICK: bool = True

    def dismiss(self, result: Any = None) -> Any:
        """
            Close the modal with a result, once: a second close of a modal that is no longer the active screen (a
            fast double click outside it, a key and a click in the same frame) does nothing, instead of popping the
            screen below it.

            Parameters
            ----------
            result : Any
                Result given to the opener's callback.

            Returns
            ----------
            Any
                What Textual's `dismiss` returns, or None when the modal is already closed.
        """
        if not self.is_attached or self.app.screen is not self:
            return None
        return super().dismiss(result)

    def action_close(self) -> None:
        """
            Close without a result.

            Returns
            ----------
            None
                Nothing.
        """
        self.dismiss(None)

    def on_click(self, event: events.Click) -> None:
        """
            Close on a click outside the dialog.

            Parameters
            ----------
            event : events.Click
                The click.

            Returns
            ----------
            None
                Nothing.
        """
        if self.CLOSE_ON_OUTSIDE_CLICK and event.widget is self:
            self.dismiss(None)


class ConfirmModal(JccsModal):
    """
        Confirmation of a destructive or installing action (ui/01 section 11, ui/03 section 7.6): a question, the
        items affected, `Cancel` and a button named by the verb. `Enter` cancels a destructive confirmation
        (UIN-07). Result: True when confirmed.
        (JccsModal -> ConfirmModal)
    """

    BINDINGS = [Binding("escape", "close", "Cancel", show=False), Binding("enter", "default", "Default", show=False)]

    def __init__(self, title: str, body: str, confirm: str, *, destructive: bool = False) -> None:
        """
            Create the modal.

            Parameters
            ----------
            title : str
                Question (`Delete 3 backups?`).
            body : str
                What changes and what is kept.
            confirm : str
                Label of the confirm button (`Delete 3 backups`).
            destructive : bool
                Whether the action destroys data (then `Enter` cancels).

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(classes="-destructive" if destructive else "")
        self._title: str = title
        self._body: str = body
        self._confirm: str = confirm
        self._destructive: bool = destructive

    def compose(self) -> Any:
        """
            Build the dialog.

            Returns
            ----------
            Any
                The widgets.
        """
        with Vertical(classes="dialog"):
            yield Label(self._title, classes="dialog-title")
            with VerticalScroll(classes="dialog-body"):
                yield Static(self._body, markup=False)
            with Horizontal(classes="dialog-buttons"):
                yield Button("Cancel", id="cancel")
                yield Button(self._confirm, id="confirm", variant="error" if self._destructive else "primary")

    def on_mount(self) -> None:
        """
            Focus the default button.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#cancel" if self._destructive else "#confirm", Button).focus()

    def action_default(self) -> None:
        """
            `Enter`: the focused button, else the default one.

            Returns
            ----------
            None
                Nothing.
        """
        focused: Any = self.focused
        if isinstance(focused, Button):
            self.dismiss(focused.id == "confirm")
        else:
            self.dismiss(not self._destructive)

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        """
            Close with the answer of the button.

            Parameters
            ----------
            event : Button.Pressed
                The press.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        self.dismiss(event.button.id == "confirm")


class TypedConfirmModal(JccsModal):
    """
        Confirmation of an irreversible action on many items (UIN-07): the button is enabled only once the user
        typed the expected word. Result: True when confirmed.
        (JccsModal -> TypedConfirmModal)
    """

    def __init__(self, title: str, body: str, confirm: str, expected: str) -> None:
        """
            Create the modal.

            Parameters
            ----------
            title : str
                Question.
            body : str
                What is destroyed.
            confirm : str
                Label of the confirm button.
            expected : str
                Word to type (`all`, the project name).

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(classes="-destructive")
        self._title: str = title
        self._body: str = body
        self._confirm: str = confirm
        self._expected: str = expected

    def compose(self) -> Any:
        """
            Build the dialog.

            Returns
            ----------
            Any
                The widgets.
        """
        with Vertical(classes="dialog"):
            yield Label(self._title, classes="dialog-title")
            yield Static(self._body, classes="dialog-body", markup=False)
            yield Label(f"Type {self._expected} to confirm:")
            yield Input(placeholder=self._expected, id="typed")
            with Horizontal(classes="dialog-buttons"):
                yield Button("Cancel", id="cancel")
                yield Button(self._confirm, id="confirm", variant="error", disabled=True)

    def on_mount(self) -> None:
        """
            Focus the field.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#typed", Input).focus()

    @on(Input.Changed, "#typed")
    def _typed(self, event: Input.Changed) -> None:
        """
            Enable the button when the expected word is typed.

            Parameters
            ----------
            event : Input.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#confirm", Button).disabled = event.value.strip() != self._expected

    @on(Input.Submitted, "#typed")
    def _submitted(self, event: Input.Submitted) -> None:
        """
            Confirm with Enter once the word is typed.

            Parameters
            ----------
            event : Input.Submitted
                The submit.

            Returns
            ----------
            None
                Nothing.
        """
        if event.value.strip() == self._expected:
            self.dismiss(True)

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        """
            Close with the answer of the button.

            Parameters
            ----------
            event : Button.Pressed
                The press.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        self.dismiss(event.button.id == "confirm")


class ErrorModal(JccsModal):
    """
        Error of a job or a write (ui/01 section 11, ui/03 section 7.4): what happened, why, what to do; `Copy`,
        `Show log` and `Run doctor` when relevant. Result: the id of the button pressed, or None.
        (JccsModal -> ErrorModal)
    """

    def __init__(self, title: str, message: str, hint: str | None = None, *, log: bool = False, doctor: bool = False) -> None:
        """
            Create the modal.

            Parameters
            ----------
            title : str
                What happened.
            message : str
                Why (the CLI text, verbatim).
            hint : str | None
                What to do.
            log : bool
                Show the `Show log` button.
            doctor : bool
                Show the `Run doctor` button.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(classes="-error")
        self._title: str = title
        self._message: str = message
        self._hint: str | None = hint
        self._log: bool = log
        self._doctor: bool = doctor

    def compose(self) -> Any:
        """
            Build the dialog.

            Returns
            ----------
            Any
                The widgets.
        """
        with Vertical(classes="dialog"):
            yield Label(self._title, classes="dialog-title")
            with VerticalScroll(classes="dialog-body"):
                yield Static(self._message, markup=False)
                if self._hint:
                    yield Static(f"hint: {self._hint}", classes="hint", markup=False)
            with Horizontal(classes="dialog-buttons"):
                yield Button("Copy", id="copy")
                if self._log:
                    yield Button("Show log", id="log")
                if self._doctor:
                    yield Button("Run doctor", id="doctor")
                yield Button("Close", id="close", variant="primary")

    def on_mount(self) -> None:
        """
            Focus Close.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#close", Button).focus()

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        """
            Copy the text, or close with the button id.

            Parameters
            ----------
            event : Button.Pressed
                The press.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        if event.button.id == "copy":
            self.app.copy_to_clipboard(f"{self._title}\n{self._message}" + (f"\nhint: {self._hint}" if self._hint else ""))
            self.app.notify("Copied")
            return
        self.dismiss(event.button.id)


class InputModal(JccsModal):
    """
        One value (ui/01 section 11): a field with inline validation; `Enter` accepts. Result: the value, or None.
        (JccsModal -> InputModal)
    """

    def __init__(self, title: str, label: str, value: str = "", *, validate: Callable[[str], str | None] | None = None,
                 placeholder: str = "", confirm: str = "OK") -> None:
        """
            Create the modal.

            Parameters
            ----------
            title : str
                Title.
            label : str
                Label of the field.
            value : str
                Initial value.
            validate : Callable[[str], str | None] | None
                Returns the error of a value, None when valid.
            placeholder : str
                Placeholder of the empty field.
            confirm : str
                Label of the accept button.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__()
        self._title: str = title
        self._label: str = label
        self._value: str = value
        self._validate: Callable[[str], str | None] | None = validate
        self._placeholder: str = placeholder
        self._confirm: str = confirm

    def compose(self) -> Any:
        """
            Build the dialog.

            Returns
            ----------
            Any
                The widgets.
        """
        with Vertical(classes="dialog"):
            yield Label(self._title, classes="dialog-title")
            yield Label(self._label)
            yield Input(self._value, placeholder=self._placeholder, id="value")
            yield Static("", id="error", classes="field-error")
            with Horizontal(classes="dialog-buttons"):
                yield Button("Cancel", id="cancel")
                yield Button(self._confirm, id="confirm", variant="primary")

    def on_mount(self) -> None:
        """
            Focus the field and validate the initial value.

            Returns
            ----------
            None
                Nothing.
        """
        self.query_one("#value", Input).focus()
        self._check(self._value)

    def _check(self, value: str) -> bool:
        """
            Validate a value and show its error.

            Parameters
            ----------
            value : str
                The value.

            Returns
            ----------
            bool
                Whether it is valid.
        """
        error: str | None = self._validate(value) if self._validate is not None else None
        self.query_one("#error", Static).update(f"{self.app.symbols['fail']} {error}" if error else "")  # type: ignore[attr-defined]
        self.query_one("#confirm", Button).disabled = error is not None
        self.query_one("#value", Input).set_class(error is not None, "-invalid")
        return error is None

    @on(Input.Changed, "#value")
    def _changed(self, event: Input.Changed) -> None:
        """
            Validate while typing.

            Parameters
            ----------
            event : Input.Changed
                The change.

            Returns
            ----------
            None
                Nothing.
        """
        self._check(event.value)

    @on(Input.Submitted, "#value")
    def _submitted(self, event: Input.Submitted) -> None:
        """
            Accept with Enter when valid.

            Parameters
            ----------
            event : Input.Submitted
                The submit.

            Returns
            ----------
            None
                Nothing.
        """
        if self._check(event.value):
            self.dismiss(event.value)

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        """
            Accept or cancel.

            Parameters
            ----------
            event : Button.Pressed
                The press.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        value: str = self.query_one("#value", Input).value
        if event.button.id == "confirm" and self._check(value):
            self.dismiss(value)
        elif event.button.id == "cancel":
            self.dismiss(None)


class ChoiceModal(JccsModal):
    """
        One choice among a few (ui/01 section 11): arrows and `Enter`, or a click. Result: the chosen value, or None.
        (JccsModal -> ChoiceModal)
    """

    def __init__(self, title: str, choices: list[tuple[str, str]], current: str | None = None) -> None:
        """
            Create the modal.

            Parameters
            ----------
            title : str
                Title.
            choices : list[tuple[str, str]]
                (value, label) pairs.
            current : str | None
                Value highlighted first.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__()
        self._title: str = title
        self._choices: list[tuple[str, str]] = choices
        self._current: str | None = current

    def compose(self) -> Any:
        """
            Build the dialog.

            Returns
            ----------
            Any
                The widgets.
        """
        with Vertical(classes="dialog"):
            yield Label(self._title, classes="dialog-title")
            yield OptionList(*(Option(label, id=value) for value, label in self._choices), id="choices")

    def on_mount(self) -> None:
        """
            Focus the list on the current value.

            Returns
            ----------
            None
                Nothing.
        """
        options: OptionList = self.query_one("#choices", OptionList)
        options.focus()
        values: list[str] = [value for value, _ in self._choices]
        if self._current in values:
            options.highlighted = values.index(self._current)

    @on(OptionList.OptionSelected)
    def _selected(self, event: OptionList.OptionSelected) -> None:
        """
            Close with the chosen value.

            Parameters
            ----------
            event : OptionList.OptionSelected
                The selection.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        self.dismiss(event.option.id)


class ProgressModal(JccsModal):
    """
        A blocking job the user waits for (ui/01 section 11): progress line, log tail, `Run in background`, `Cancel`
        when cancellable. Result: `background`, `cancel`, or None when the job ended.
        (JccsModal -> ProgressModal)
    """

    CLOSE_ON_OUTSIDE_CLICK: bool = False

    def __init__(self, title: str, job_id: int, *, cancellable: bool = True) -> None:
        """
            Create the modal.

            Parameters
            ----------
            title : str
                Title.
            job_id : int
                Job followed.
            cancellable : bool
                Show `Cancel`.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__()
        self._title: str = title
        self.job_id: int = job_id
        self._cancellable: bool = cancellable

    def compose(self) -> Any:
        """
            Build the dialog.

            Returns
            ----------
            Any
                The widgets.
        """
        with Vertical(classes="dialog"):
            yield Label(self._title, classes="dialog-title")
            yield Static("", id="progress-line")
            yield Static("", id="progress-log", classes="output-tail", markup=False)
            with Horizontal(classes="dialog-buttons"):
                yield Button("Run in background", id="background")
                if self._cancellable:
                    yield Button("Cancel", id="cancel", variant="error")

    def on_mount(self) -> None:
        """
            Follow the job.

            Returns
            ----------
            None
                Nothing.
        """
        self._timer = self.set_interval(0.2, self._refresh_job)
        self._refresh_job()

    def _refresh_job(self) -> None:
        """
            Show the progress and the last lines; close when the job ended.

            Returns
            ----------
            None
                Nothing.
        """
        job: Any = self.app.jobs.get(self.job_id)  # type: ignore[attr-defined]
        if job is None or job.finished:
            if self.is_current:
                self._timer.stop()
                self.dismiss(None)
            return
        progress: Any = job.progress
        line: str = job.state.value
        if progress is not None:
            line = progress.phase + (f" {progress.done}/{progress.total}" if progress.done is not None and progress.total else "")
        self.query_one("#progress-line", Static).update(line)
        self.query_one("#progress-log", Static).update("\n".join(text for _, text in job.output.lines()[-8:]))

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        """
            Run in background or cancel.

            Parameters
            ----------
            event : Button.Pressed
                The press.

            Returns
            ----------
            None
                Nothing.
        """
        event.stop()
        if event.button.id == "cancel":
            self.app.jobs.cancel(self.job_id)  # type: ignore[attr-defined]
        self.dismiss(event.button.id)
