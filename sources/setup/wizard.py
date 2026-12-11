from collections.abc import Sequence

from sources.constants import CONFIRMATIONS
from sources.errors.usage import UsageError
from sources.services import Services


# Invalid answers accepted before the wizard stops (plan 16, section 3.2).
MAXIMUM_ATTEMPTS: int = 3

# Answers of a yes/no question.
NO_ANSWERS: tuple[str, ...] = ("n", "no")


def _read_answer(services: Services, prompt: str) -> str:
    """
        Ask on stderr and read one line on stdin.

        Parameters
        ----------
        services : Services
            Process seams.
        prompt : str
            The question, with its answers and default.

        Returns
        ----------
        str
            The answer, stripped, in lower case.

        Raises
        ----------
        KeyboardInterrupt
            End of input: the wizard stops as on Ctrl-C (exit 130, nothing written).
    """
    services.stderr.write(prompt)
    services.stderr.flush()
    line: str = services.stdin.readline()
    if not line:
        services.stderr.write("\n")
        raise KeyboardInterrupt
    return line.strip().lower()


def match_answer(answer: str, answers: Sequence[str]) -> str | None:
    """
        The answer an input stands for: an exact answer, else the only answer it is a prefix of.

        Parameters
        ----------
        answer : str
            The input, in lower case.
        answers : Sequence[str]
            Accepted answers.

        Returns
        ----------
        str | None
            The answer, or None when the input matches none or several.
    """
    if answer in answers:
        return answer
    matches: list[str] = [candidate for candidate in answers if candidate.startswith(answer)]
    return matches[0] if answer and len(matches) == 1 else None


def ask_choice(services: Services, question: str, answers: Sequence[str], default: str) -> str:
    """
        Ask a question with a fixed list of answers (`Preset (none, team) [none]: `). An empty answer takes the
        default; a unique prefix is accepted; an invalid answer is asked again, up to MAXIMUM_ATTEMPTS times.

        Parameters
        ----------
        services : Services
            Process seams.
        question : str
            The question, without its answers.
        answers : Sequence[str]
            Accepted answers.
        default : str
            Answer of an empty input.

        Returns
        ----------
        str
            The answer.

        Raises
        ----------
        UsageError
            Too many invalid answers.
        KeyboardInterrupt
            End of input.
    """
    for _ in range(MAXIMUM_ATTEMPTS):
        answer: str = _read_answer(services, f"{question} ({', '.join(answers)}) [{default}]: ")
        if not answer:
            return default
        matched: str | None = match_answer(answer, answers)
        if matched is not None:
            return matched
        services.stderr.write(f"Please answer one of: {', '.join(answers)}.\n")
    raise UsageError(f"No valid answer after {MAXIMUM_ATTEMPTS} attempts.", "Give the choices as flags, or run jccs init -y.")


def ask_yes_no(services: Services, question: str, default: bool = False) -> bool:
    """
        Ask a yes/no question (`Install ...? [y/N]: `).

        Parameters
        ----------
        services : Services
            Process seams.
        question : str
            The question.
        default : bool
            Answer of an empty input.

        Returns
        ----------
        bool
            True for yes.

        Raises
        ----------
        UsageError
            Too many invalid answers.
        KeyboardInterrupt
            End of input.
    """
    for _ in range(MAXIMUM_ATTEMPTS):
        answer: str = _read_answer(services, f"{question} [{'Y/n' if default else 'y/N'}]: ")
        if not answer:
            return default
        if answer in CONFIRMATIONS:
            return True
        if answer in NO_ANSWERS:
            return False
        services.stderr.write("Please answer y or n.\n")
    raise UsageError(f"No valid answer after {MAXIMUM_ATTEMPTS} attempts.", "Give the choices as flags, or run jccs init -y.")
