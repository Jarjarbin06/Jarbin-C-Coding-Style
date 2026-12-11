from collections.abc import Callable
from typing import Any

from rich.text import Text
from textual import events
from textual.binding import Binding, BindingType
from textual.message import Message
from textual.widget import Widget

from sources.constants import SEVERITY_NAMES
from sources.ui.tabs.insights.model import ChartData, bar_cells, bar_layout, column_units, visible_runs


# Lines of the chart at 40 lines of terminal and more, and at 24 (ui/07 section 4.2).
TALL_HEIGHT: int = 7

# Lines of the chart on a short terminal.
SHORT_HEIGHT: int = 4

# Terminal height from which the chart is tall.
TALL_FROM: int = 40

# Theme variable of each series colour.
SERIES_COLOURS: dict[str, str] = {"counted": "jccs-accent", "score": "jccs-accent", "fatal": "jccs-fatal", "major": "jccs-major",
                                  "minor": "jccs-minor", "info": "jccs-info"}


class RunChart(Widget, can_focus=True):
    """
        Block chart of the History rows (ui/07 section 4.2, ui/03 section 5.16): one bar per run, oldest left, the
        newest runs that fit; `p` under partial runs; a cursor (`^`) synced with the run table.
        (Widget -> RunChart)

        Attributes
        ----------
        data : ChartData
            What is drawn.
        cursor : int
            Index of the run under the cursor (in `data.run_ids`).
        levels : str
            The eight level characters, lowest first.
        tooltip_of : Callable[[int], str] | None
            Tooltip text of a run id.
        note : str
            `showing the last 96 of 120 runs` when runs were left out, else "".
    """

    BINDINGS: list[BindingType] = [
        Binding("left", "cursor(-1)", "Previous run", show=False),
        Binding("right", "cursor(1)", "Next run", show=False),
        Binding("home", "cursor_end(0)", "Oldest run", show=False),
        Binding("end", "cursor_end(1)", "Newest run", show=False),
        Binding("enter", "compare", "Compare", show=False),
    ]

    class Moved(Message):
        """
            The cursor moved to a run (click or keys).
            (Message -> Moved)

            Attributes
            ----------
            run_id : int
                The run.
        """

        def __init__(self, run_id: int) -> None:
            """
                Create the message.

                Parameters
                ----------
                run_id : int
                    The run.

                Returns
                ----------
                None
                    Nothing.
            """
            super().__init__()
            self.run_id: int = run_id

    class Compare(Message):
        """
            Compare the run under the cursor (`Enter`, double-click).
            (Message -> Compare)

            Attributes
            ----------
            run_id : int
                The run.
        """

        def __init__(self, run_id: int) -> None:
            """
                Create the message.

                Parameters
                ----------
                run_id : int
                    The run.

                Returns
                ----------
                None
                    Nothing.
            """
            super().__init__()
            self.run_id: int = run_id

    def __init__(self, *, id: str | None = None, classes: str | None = None) -> None:
        """
            Create the chart.

            Parameters
            ----------
            id : str | None
                Widget id.
            classes : str | None
                CSS classes.

            Returns
            ----------
            None
                Nothing.
        """
        super().__init__(id=id, classes=classes)
        self.data: ChartData = ChartData()
        self.cursor: int = -1
        self.levels: str = "▁▂▃▄▅▆▇█"
        self.tooltip_of: Callable[[int], str] | None = None
        self.note: str = ""
        self._columns: list[tuple[int, int, int]] = []

    # ------------------------------------------------------------------ data

    def show(self, data: ChartData, selected: int | None, levels: str) -> None:
        """
            Draw new data; the cursor goes to the selected run (newest when not shown).

            Parameters
            ----------
            data : ChartData
                The data.
            selected : int | None
                Run id of the selected table row.
            levels : str
                Level characters.

            Returns
            ----------
            None
                Nothing.
        """
        self.data = data
        self.levels = levels
        self.cursor = data.run_ids.index(selected) if selected in data.run_ids else len(data.run_ids) - 1
        self.refresh(layout=True)

    def select(self, run_id: int | None) -> None:
        """
            Move the cursor to a run without telling the table (the table moved).

            Parameters
            ----------
            run_id : int | None
                The run.

            Returns
            ----------
            None
                Nothing.
        """
        if run_id in self.data.run_ids:
            self.cursor = self.data.run_ids.index(run_id)
            self.refresh()

    def chart_height(self) -> int:
        """
            Lines of the plot: 7 on a tall terminal, 4 on a short one.

            Returns
            ----------
            int
                Lines.
        """
        return TALL_HEIGHT if self.app.size.height >= TALL_FROM else SHORT_HEIGHT

    def get_content_height(self, container: Any, viewport: Any, width: int) -> int:
        """
            Height of the widget: the plot, the axis line, the cursor line and the dates.

            Parameters
            ----------
            container : Any
                Container size.
            viewport : Any
                Viewport size.
            width : int
                Width.

            Returns
            ----------
            int
                Lines.
        """
        if not self.data.run_ids:
            return 1
        return self.chart_height() + 3

    # ------------------------------------------------------------------ drawing

    def _colour(self, series: str) -> str:
        """
            Colour of a series (none in monochrome).

            Parameters
            ----------
            series : str
                Series name.

            Returns
            ----------
            str
                Rich style.
        """
        if self.screen.has_class("-mono"):
            return ""
        return self.app.get_css_variables().get(SERIES_COLOURS.get(series, "jccs-accent"), "")

    def render(self) -> Text:
        """
            Draw the chart.

            Returns
            ----------
            Text
                The chart.
        """
        data: ChartData = self.data
        self._columns = []
        if not data.run_ids:
            return Text("")
        names: list[str] = list(data.series)
        every: list[int] = [value for name in names for value in data.series[name]]
        low, high = min(every), max(every)
        severity: bool = names == list(SEVERITY_NAMES)
        label_width: int = max(len(str(low)), len(str(high)), 5 if severity else 0) + 1
        plot_width: int = max(1, self.size.width - label_width - 1)
        count: int = len(data.run_ids)
        bar_width, gap = bar_layout(count, plot_width)
        shown: int = visible_runs(count, plot_width, bar_width, gap)
        start: int = count - shown
        self.note = "" if shown == count else f"showing the last {shown} of {count} runs"
        height: int = self.chart_height()
        bands: list[tuple[str, int]] = [(name, max(1, height // len(names))) for name in names] if severity else [(names[0], height)]
        text: Text = Text()
        line_index: int = 0
        for name, band in bands:
            values: list[int] = data.series[name]
            columns: list[list[str]] = [bar_cells(column_units(values[index], low, high, band), band, self.levels) for index in range(start, count)]
            for line in range(band):
                if severity:
                    label: str = name if line == band - 1 else ""
                else:
                    label = str(high) if line_index == 0 else (str(low) if line_index == height - 1 else "")
                text.append(label.rjust(label_width - 1) + " |")
                style: str = self._colour(name)
                for position, column in enumerate(columns):
                    index: int = start + position
                    character: str = column[line]
                    cell_style: str = f"{style} reverse" if index == self.cursor and self.has_focus else style
                    if data.threshold is not None and character == " " and not severity:
                        threshold_units: int = column_units(data.threshold, low, high, band) if low <= data.threshold <= high else -1
                        if threshold_units > 0 and (band - 1 - line) == (threshold_units - 1) // 8:
                            character = "·"
                    text.append(character * bar_width, cell_style)
                    if gap and position < len(columns) - 1:
                        text.append(" ")
                text.append("\n")
                line_index += 1
        axis: list[str] = [" "] * plot_width
        cursor: list[str] = [" "] * plot_width
        for position in range(shown):
            index = start + position
            x0: int = position * (bar_width + gap)
            self._columns.append((label_width + 1 + x0, label_width + 1 + x0 + bar_width, index))
            for offset in range(bar_width):
                if x0 + offset < plot_width:
                    axis[x0 + offset] = "p" if data.partial[index] and offset == 0 else "-"
                    if index == self.cursor:
                        cursor[x0 + offset] = "^"
        text.append(" " * label_width + "+" + "".join(axis).rstrip() + "\n")
        text.append(" " * (label_width + 1) + "".join(cursor).rstrip() + (f"  {self.note}" if self.note else "") + "\n")
        first, last = data.labels[start], data.labels[-1]
        dates: str = first if first == last else first + last.rjust(max(len(last) + 1, shown * (bar_width + gap) - gap - len(first)))
        text.append(" " * (label_width + 1) + dates)
        return text

    # ------------------------------------------------------------------ input

    def _index_at(self, x: int) -> int | None:
        """
            Run index under a column of the widget.

            Parameters
            ----------
            x : int
                Column.

            Returns
            ----------
            int | None
                The index, None between bars.
        """
        for x0, x1, index in self._columns:
            if x0 <= x < x1:
                return index
        return None

    def on_mouse_move(self, event: events.MouseMove) -> None:
        """
            Hover: the tooltip of the run under the pointer.

            Parameters
            ----------
            event : events.MouseMove
                The move.

            Returns
            ----------
            None
                Nothing.
        """
        index: int | None = self._index_at(event.x)
        self.tooltip = self.tooltip_of(self.data.run_ids[index]) if index is not None and self.tooltip_of is not None else None

    def on_click(self, event: events.Click) -> None:
        """
            Click selects a run; a double-click compares it.

            Parameters
            ----------
            event : events.Click
                The click.

            Returns
            ----------
            None
                Nothing.
        """
        index: int | None = self._index_at(event.x)
        if index is None:
            return
        self.cursor = index
        self.refresh()
        self.post_message(self.Moved(self.data.run_ids[index]))
        if event.chain >= 2:
            self.post_message(self.Compare(self.data.run_ids[index]))

    def action_cursor(self, step: int) -> None:
        """
            Previous or next run (`Left`, `Right`).

            Parameters
            ----------
            step : int
                -1 or 1.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.data.run_ids:
            return
        first: int = len(self.data.run_ids) - (len(self._columns) or len(self.data.run_ids))
        self.cursor = max(first, min(len(self.data.run_ids) - 1, self.cursor + step))
        self.refresh()
        self.post_message(self.Moved(self.data.run_ids[self.cursor]))

    def action_cursor_end(self, newest: int) -> None:
        """
            Oldest (`Home`) or newest (`End`) run shown.

            Parameters
            ----------
            newest : int
                1 for the newest.

            Returns
            ----------
            None
                Nothing.
        """
        if not self.data.run_ids:
            return
        first: int = len(self.data.run_ids) - (len(self._columns) or len(self.data.run_ids))
        self.cursor = len(self.data.run_ids) - 1 if newest else first
        self.refresh()
        self.post_message(self.Moved(self.data.run_ids[self.cursor]))

    def action_compare(self) -> None:
        """
            Compare the run under the cursor (`Enter`).

            Returns
            ----------
            None
                Nothing.
        """
        if 0 <= self.cursor < len(self.data.run_ids):
            self.post_message(self.Compare(self.data.run_ids[self.cursor]))
