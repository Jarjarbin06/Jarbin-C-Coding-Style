import io
import json
import tempfile
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.application import main
from sources.enums import ExitCode
from sources.insights.badge import render_badge, shields_payload, text_width
from sources.services import Services
from tests.JT.helpers import suite_exit_code


# Sample files: every file lacks the Epitech header (C-G1); add.c has spacing findings, main.c a goto (major).
FILES: tuple[tuple[str, str], ...] = (
    ("src/add.c", "int f(int a,int b){return a+b ;}\n"),
    ("src/main.c", "int main(void)\n{\n    goto end;\nend:\n    return 0; \n}\n"),
)


def _run(argv: list[str], cwd: Path, env: dict[str, str]) -> tuple[int, str, str]:
    """
        Run the entry point with an environment and in-memory streams.

        Parameters
        ----------
        argv : list[str]
            Command-line arguments.
        cwd : Path
            Working directory.
        env : dict[str, str]
            Environment variables.

        Returns
        ----------
        tuple[int, str, str]
            Exit code, stdout and stderr.
    """
    out: io.StringIO = io.StringIO()
    err: io.StringIO = io.StringIO()
    code: int = main(argv, Services(io.StringIO(), out, err, env, cwd))
    return code, out.getvalue(), err.getvalue()


def _project(directory: Path) -> tuple[Path, dict[str, str]]:
    """
        Create a project and its private global directory, then run one full `jccs check`.

        Parameters
        ----------
        directory : Path
            Temporary directory.

        Returns
        ----------
        tuple[Path, dict[str, str]]
            The resolved root and the environment of the runs.
    """
    root: Path = directory / "demo"
    (root / ".git").mkdir(parents=True)
    for path, content in FILES:
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(content, encoding="utf-8")
    env: dict[str, str] = {"JCCS_GLOBAL_DIR": str(directory / "global")}
    _run(["check", "-s"], root, env)
    return root.resolve(), env


def JT_score_badge() -> None:
    """
        The badge is a deterministic SVG with the grade colour and no script; the shields object uses the shields key
        names; text widths come from the static table.

        Returns
        ----------
        None
            Nothing.
    """
    svg: str = render_badge(56, "E")
    Assertion(svg == render_badge(56, "E") and svg.startswith("<svg") and "#fe7d37" in svg, "badge")
    Assertion("<script" not in svg and "http" not in svg.replace('xmlns="http://www.w3.org/2000/svg"', ""), "badge references")
    Assertion("<title>coding style: 56 E</title>" in svg, "badge title")
    Assertion.eq(shields_payload(56, "E"), {"schemaVersion": 1, "label": "coding style", "message": "56 E", "color": "orange"}, "shields")
    Assertion(text_width("88") == 14 and text_width("") == 0, "text width")


def JT_score_text() -> None:
    """
        `jccs score` reads the last full check: its score equals the recorded one, the text explains the score, the
        density and what counted, and a second check gives a trend; nothing is analysed.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root, env = _project(Path(directory))
        code, out, err = _run(["score"], root, env)
        Assertion.eq(code, int(ExitCode.OK), f"exit code: {err}")
        recorded = json.loads(_run(["score", "--json"], root, env)[1])
        Assertion.eq(recorded["score"], recorded["run"]["score"], "score differs from the recorded check")
        for needle in ("(last check ", f"Score    {recorded['score']}/100 ({recorded['grade']})", "100 is best", "per kLOC", "Counted", "Lines"):
            Assertion(needle in out, f"'{needle}' missing: {out!r}")
        Assertion("Trend" not in out, "trend without a reference")
        (root / "src" / "more.c").write_text("int  more(void){return 1;}\n", encoding="utf-8")
        Assertion.eq(_run(["score"], root, env)[1], out, "score analysed the project")
        _run(["check", "-s"], root, env)
        _, out, _ = _run(["score"], root, env)
        Assertion("Trend    " in out and "since " in out, f"trend: {out!r}")
        strict = json.loads(_run(["score", "--json", "--strict"], root, env)[1])
        Assertion.eq(strict["trend"], None, "trend with --strict")


def JT_score_trend_rulesets() -> None:
    """
        The trend compares only runs with the same rulesets (plan 22, section 9): after a check with another set the
        text says why there is no trend and the JSON trend is null; a second run with that set gives a trend again.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root, env = _project(Path(directory))
        _run(["check", "-s", "--ruleset", "linux"], root, env)
        _, out, _ = _run(["score", "--no-color"], root, env)
        trend: list[str] = [line for line in out.splitlines() if line.startswith("Trend")]
        Assertion(len(trend) == 1 and trend[0].split()[1] == "-" and trend[0].endswith("not compared: the earlier runs used other rulesets"), f"trend: {out!r}")
        Assertion.eq(json.loads(_run(["score", "--json"], root, env)[1])["trend"], None, "JSON trend across sets")
        Assertion("other rulesets" not in _run(["score", "--strict", "--no-color"], root, env)[1], "note with --strict")
        _run(["check", "-s", "--ruleset", "linux"], root, env)
        _, out, _ = _run(["score", "--no-color"], root, env)
        Assertion("since " in out and "other rulesets" not in out, f"trend with the same set: {out!r}")


def JT_score_outputs() -> None:
    """
        `--json` follows plan 13 section 7.3, `--shields` prints the endpoint object, `--badge` writes the SVG,
        `--strict` recomputes with every severity and review items, `--fail-under` exits 84 when not met.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root, env = _project(Path(directory))
        document = json.loads(_run(["score", "--json"], root, env)[1])
        for key in ("schema_version", "project", "source", "run", "score", "grade", "weighted", "lines", "density", "strict", "counts", "trend", "fail_under", "passed"):
            Assertion(key in document, f"JSON key {key} missing")
        Assertion.eq((document["source"], document["strict"], document["trend"]), ("last", False, None), "JSON values")
        shields = json.loads(_run(["score", "--shields"], root, env)[1])
        Assertion.eq(shields["message"], f"{document['score']} {document['grade']}", "shields message")
        code, out, _ = _run(["score", "--badge", "badge.svg", "--shields"], root, env)
        Assertion(code == 0 and (root / "badge.svg").read_text(encoding="utf-8").startswith("<svg") and out.startswith("{"), "badge with shields")
        strict = json.loads(_run(["score", "--json", "--strict"], root, env)[1])
        Assertion.eq(document["counts"]["review"], 0, "review items counted without --strict")
        Assertion(strict["strict"] and strict["counts"]["review"] > 0 and strict["score"] < document["score"], f"strict score: {strict['score']} {strict['counts']}")
        Assertion.eq(_run(["score", "--fail-under", "100"], root, env)[0], int(ExitCode.FINDINGS), "--fail-under not met")
        failing = json.loads(_run(["score", "--json", "--fail-under", "100"], root, env)[1])
        Assertion.eq(failing["passed"], False, "passed false")
        Assertion.eq(_run(["score", "--fail-under", "0"], root, env)[0], int(ExitCode.OK), "--fail-under met")


def JT_score_refusals() -> None:
    """
        Usage errors exit 2 (`--json` with `--shields`, `--fail-under` above 100, a path or a removed analysis flag);
        no recorded check or no global directory exit 4; an unwritable badge exits 4 after the score is printed.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root, env = _project(Path(directory))
        for argv in (["score", "--json", "--shields"], ["score", "--fail-under", "101"], ["score", "src"], ["score", "--last"], ["score", "--no-cache"]):
            Assertion.eq(_run(argv, root, env)[0], int(ExitCode.USAGE), f"{argv}")
        other: Path = Path(directory) / "other"
        (other / ".git").mkdir(parents=True)
        code, _, err = _run(["score"], other, env)
        Assertion(code == int(ExitCode.ENVIRONMENT) and "jccs check" in err, f"no recorded check: {err!r}")
        code, _, err = _run(["score"], root, {})
        Assertion(code == int(ExitCode.ENVIRONMENT) and "JCCS_GLOBAL_DIR" in err, f"no global directory: {err!r}")
        code, out, _ = _run(["score", "--badge", "src/add.c/badge.svg"], root, env)
        Assertion(code == int(ExitCode.ENVIRONMENT) and out.startswith("jccs score"), "unwritable badge")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of `jccs score` (sources/subcommands/score/, sources/insights/badge.py).
JTT_JCCS_APPLICATION_Score: JarTest = JarTest()
JTT_JCCS_APPLICATION_Score.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_Score.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_Score))
