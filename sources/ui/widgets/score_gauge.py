from typing import Any

from rich.text import Text
from textual import events
from textual.message import Message
from textual.widget import Widget

from sources.ui.tabs.insights.model import gauge_bar, gauge_scale, marker_line


# Cells of the bar (ui/07 section 6.1): 40, or the pane width up to MAXIMUM_BAR.
DEFAULT_BAR: int = 40

# Widest bar.
MAXIMUM_BAR: int = 60

# Theme variable of the fill colour of each grade (ui/03 section 5.17).
GRADE_ROLES: dict[str, str] = {"A": "jccs-pass", "B": "jccs-pass", "C": "jccs-warning", "D": "jccs-warning", "E": "jccs-fail", "F": "jccs-fail"}

# Left margin of the gauge lines.
MARGIN: str = "  "


class ScoreGauge(Widget):
    """
        Score gauge (ui/07 section 6.1, ui/03 section 5.17): value and grade, a 0 to 100 bar with the grade
        boundaries, `^` under the score and `|` under the fail under value. Letters and markers carry the meaning
        without colour. A click posts Clicked (Score: edit fail under).
        (Widget -> ScoreGauge)

        Attributes
        ----------
        score : int | None
            Score shown, None for an empty gauge.
        grade : str
            Grade.
        grade_text : str
            Grade with its range (`E (50 to 59)`).
        fail_under : int | None
            Fail under value.
        fill : str
            Filled cell character.
        rest : str
            Empty cell character.
    """

    class Clicked(Message):
        """
            The gauge was clicked.
            (Message -> Clicked)
        """

    def __init__(self, *, id: str | None = None, classes: str | None = None) -> None:
        """
            Create the gauge.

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
        self.score: int | None = None
        self.grade: str = ""
        self.grade_text: str = ""
        self.fail_under: int | None = None
        self.fill: str = "█"
        self.rest: str = "░"

    def show(self, score: int | None, grade: str, grade_text: str, fail_under: int | None, fill: str, rest: str) -> None:
        """
            Show a score.

            Parameters
            ----------
            score : int | None
                Score, None to empty the gauge.
            grade : str
                Grade.
            grade_text : str
                Grade with its range.
            fail_under : int | None
                Fail under value.
            fill : str
                Filled cell character.
            rest : str
                Empty cell character.

            Returns
            ----------
            None
                Nothing.
        """
        self.score, self.grade, self.grade_text, self.fail_under = score, grade, grade_text, fail_under
        self.fill, self.rest = fill, rest
        self.refresh(layout=True)

    def get_content_height(self, container: Any, viewport: Any, width: int) -> int:
        """
            Lines of the gauge.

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
        return 7 if self.score is not None else 1

    def bar_width(self) -> int:
        """
            Cells of the bar: 40, or the pane width up to 60.

            Returns
            ----------
            int
                Cells.
        """
        room: int = self.size.width - len(MARGIN) - 4
        if room <= 0:
            return DEFAULT_BAR
        return max(10, min(MAXIMUM_BAR, room))

    def render(self) -> Text:
        """
            Draw the gauge.

            Returns
            ----------
            Text
                The gauge.
        """
        if self.score is None:
            return Text("")
        width: int = self.bar_width()
        numbers, letters = gauge_scale(width)
        mono: bool = self.screen.has_class("-mono")
        colour: str = "" if mono else self.app.get_css_variables().get(GRADE_ROLES.get(self.grade, "jccs-fail"), "")
        text: Text = Text()
        text.append(f"{MARGIN}{self.score} / 100", "bold")
        text.append(f"      grade {self.grade_text}\n", "bold")
        text.append(f"{MARGIN}{numbers}\n{MARGIN}{letters}\n")
        bar: str = gauge_bar(self.score, width, self.fill, self.rest)
        filled: int = len(bar) - len(bar.lstrip(self.fill)) if bar.startswith(self.fill) else 0
        text.append(MARGIN)
        text.append(bar[:filled], colour)
        text.append(bar[filled:] + "\n")
        text.append(f"{MARGIN}{marker_line(width, self.score, self.fail_under)}\n")
        legend: str = f"{MARGIN}^ score {self.score}"
        if self.fail_under is not None:
            legend += f"   | fail under {self.fail_under}"
            if self.score < self.fail_under:
                legend += f" (below fail-under {self.fail_under})"
        text.append(legend)
        return text

    def on_click(self, event: events.Click) -> None:
        """
            Tell the Score pane that the gauge was clicked.

            Parameters
            ----------
            event : events.Click
                The click.

            Returns
            ----------
            None
                Nothing.
        """
        self.post_message(self.Clicked())
