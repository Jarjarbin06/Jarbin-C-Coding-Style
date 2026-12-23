import io
import json
import tempfile
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.addons.discovery import AddonCandidate
from sources.addons.install import install_command
from sources.application import main
from sources.constants import CONFIG_FILE_NAME, DISABLE_ADDONS_VARIABLE, GLOBAL_CONFIG_FILE_NAME
from sources.enums import ExitCode
from sources.services import Services
from tests.JT.ADDONS.sandbox import addon_sandbox
from tests.JT.helpers import suite_exit_code


# Project configuration of the scenario: C and the addon language checked (not make), the fake addon enabled with a
# setting, its ruleset chosen, a file without suffix assigned by [files], and its preview rule enabled.
CONFIG: str = (
    "[jccs]\nversion = 3\nlanguages = c, fake\n\n"
    "[addons]\nenable = fake>=1.0\n\n"
    "[addon:fake]\nwidth = 99\n\n"
    "[rulesets]\nfake = fakelang\n\n"
    "[files]\ntools/Launch = fake\n\n"
    "[rules]\nenable = fake:fakelang/lines/marker\n"
)

# Files of the scenario project: a C file, a fake file (suffix), a fake script (shebang), a file without suffix nor
# shebang (assigned by [files]) and a Makefile whose line is too long for every make rule set.
FILES: dict[str, str] = {
    "src/main.c": "int main(void)\n{\n    return 0;\n}\n",
    "src/a.fake": "hello world, this is long\n",
    "scripts/Run": "#!/usr/bin/env fake\necho\n",
    "tools/Launch": "plain text\n",
    "Makefile": "all:\n\techo " + "1234567890" * 9 + "\n",
}

# Text findings of the addon rule on the scenario project, in report order.
ADDON_LINES: list[str] = [
    "scripts/Run:1:1: minor [FL-L1:marker] marker",
    "scripts/Run:1:11: minor [FL-L1:width] line is 19 columns long (max 10)",
    "src/a.fake:1:1: minor [FL-L1:marker] marker",
    "src/a.fake:1:11: minor [FL-L1:width] line is 25 columns long (max 10)",
    "tools/Launch:1:1: minor [FL-L1:marker] marker",
]

# Text finding of the C rules on the scenario project.
C_LINE: str = "src/main.c:1:1: minor [C-G1:c_header] missing or invalid standard header"

# Every text finding of the scenario project with the addon, in report order (by path, line, column).
ALL_LINES: list[str] = [*ADDON_LINES[:4], C_LINE, *ADDON_LINES[4:]]

# Qualified ID of the addon rule.
ADDON_RULE: str = "fake:fakelang/lines/marker"

# Custom project rule on the addon language, with a check on the addon primitive (preview: enabled by selection).
CUSTOM_RULE: str = (
    "[rule]\nschema = 4\nid = team/x\ntitle = Fake marker\nsummary = Marks every fake file.\napplies_to = fake\n"
    "severity = minor\ndetection = automatic\nstatus = preview\n\n"
    "[check:mark]\nkind = fake:fake_lines\nmessage = {code}: custom marker\n"
)


def _run(argv: list[str], cwd: Path, candidates: Sequence[AddonCandidate], env: dict[str, str] | None = None) -> tuple[int, str, str]:
    """
        Run the entry point with injected addon candidates and in-memory streams.

        Parameters
        ----------
        argv : list[str]
            Command-line arguments.
        cwd : Path
            Working directory.
        candidates : Sequence[AddonCandidate]
            Addons JCCS can see.
        env : dict[str, str] | None
            Environment variables (default: none, so no global directory and no JCCS_ADDON_PATH).

        Returns
        ----------
        tuple[int, str, str]
            Exit code, stdout and stderr.
    """
    out: io.StringIO = io.StringIO()
    err: io.StringIO = io.StringIO()
    code: int = main(argv, Services(io.StringIO(), out, err, env or {}, cwd, addon_candidates=tuple(candidates)))
    return code, out.getvalue(), err.getvalue()


def _write_config(root: Path, text: str) -> None:
    """
        Replace the project configuration.

        Parameters
        ----------
        root : Path
            Project root.
        text : str
            The new `.JCCS/jccs.ini`.

        Returns
        ----------
        None
            Nothing.
    """
    (root / ".JCCS" / CONFIG_FILE_NAME).write_text(text, encoding="utf-8")


@contextmanager
def _scenario(config: str = CONFIG) -> Iterator[tuple[Path, tuple[AddonCandidate, ...]]]:
    """
        The scenario project (git marker, FILES, configuration) and the candidates of a fake addon with its
        `fakelang` ruleset.

        Parameters
        ----------
        config : str
            The `.JCCS/jccs.ini` of the project.

        Returns
        ----------
        Iterator[tuple[Path, tuple[AddonCandidate, ...]]]
            The project root and the addon candidates.
    """
    with tempfile.TemporaryDirectory(prefix="jt-app-addon-runs-") as directory, addon_sandbox() as sandbox:
        root: Path = Path(directory).resolve()
        (root / ".git").mkdir()
        (root / ".JCCS").mkdir()
        _write_config(root, config)
        for path, text in FILES.items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(text, encoding="utf-8")
        yield root, sandbox.candidates(sandbox.fake_with_rules())


def _findings(out: str) -> list[str]:
    """
        Finding lines of a text report (`path:line:col: ...`).

        Parameters
        ----------
        out : str
            The report.

        Returns
        ----------
        list[str]
            The lines, in order.
    """
    return [line for line in out.splitlines() if ": minor [" in line or ": major [" in line or ": info [" in line]


def _diagnostics(out: str) -> list[tuple[str, str, str]]:
    """
        (rule, code, path) of every diagnostic of a JSON report, sorted.

        Parameters
        ----------
        out : str
            The JSON report.

        Returns
        ----------
        list[tuple[str, str, str]]
            The diagnostics.
    """
    return sorted((item["rule"], item["code"], item["path"]) for item in json.loads(out)["diagnostics"])


def JT_runs_addon_findings() -> None:
    """
        `check` with the addon enabled reports the addon rule on the files of its language (suffix, shebang and
        `[files]` assignment) through the qualified addon primitive, the C rules on the C file, and nothing on the
        Makefile (make is not in `[jccs] languages`), without warning.

        Returns
        ----------
        None
            Nothing.
    """
    with _scenario() as (root, candidates):
        code, out, err = _run(["check", "--no-cache", "--no-history"], root, candidates)
        Assertion.eq((code, err), (int(ExitCode.FINDINGS), ""), "exit code and stderr")
        Assertion.eq(_findings(out), ALL_LINES, "findings")
        Assertion("  FL-L1     5  Marker" in out.splitlines(), f"by-rule summary: {out}")
        code, out, _ = _run(["check", "--no-cache", "--min-severity", "info"], root, candidates)
        Assertion(not any(line.startswith("Makefile:") and "[C-O1" not in line for line in out.splitlines()), f"make rules ran: {out}")


def JT_runs_addon_json() -> None:
    """
        The JSON report names the addon rule by its qualified ID and code, counts it by rule, gives the chosen
        ruleset of the addon language and the values of the core primitive of the addon rule.

        Returns
        ----------
        None
            Nothing.
    """
    with _scenario() as (root, candidates):
        code, out, _ = _run(["check", "--no-cache", "--format", "json"], root, candidates)
        Assertion.eq(code, int(ExitCode.FINDINGS), "exit code")
        document: dict[str, Any] = json.loads(out)
        Assertion.eq(document["summary"]["by_rule"], {ADDON_RULE: 5, "jccs:epitech/global_scope/file_header": 1}, "by rule")
        Assertion.eq((document["run"]["rulesets"]["c"], document["run"]["rulesets"]["fake"]), ("jccs:epitech", "fake:fakelang"), "rulesets")
        addon: list[dict[str, Any]] = [item for item in document["diagnostics"] if item["rule"] == ADDON_RULE]
        Assertion.eq(sorted({item["code"] for item in addon}), ["FL-L1:marker", "FL-L1:width"], "addon codes")
        Assertion.eq(sorted({item["path"] for item in addon}), ["scripts/Run", "src/a.fake", "tools/Launch"], "addon paths")
        width: list[dict[str, Any]] = [item for item in addon if item["check"] == "width" and item["path"] == "src/a.fake"]
        Assertion.eq([item["data"] for item in width], [{"value": 25, "limit": 10}], "line_metric data")
        Assertion(all(item["path"] != "Makefile" for item in document["diagnostics"]), "a Makefile diagnostic")


def JT_runs_addon_only() -> None:
    """
        `--only` selects the addon rule by code, by code and check, and by qualified ID and check.

        Returns
        ----------
        None
            Nothing.
    """
    with _scenario() as (root, candidates):
        code, out, err = _run(["check", "--no-cache", "--no-history", "--only", "FL-L1"], root, candidates)
        Assertion.eq((code, err, _findings(out)), (int(ExitCode.FINDINGS), "", ADDON_LINES), "--only FL-L1")
        markers: list[str] = [line for line in ADDON_LINES if ":marker]" in line]
        Assertion.eq(_findings(_run(["check", "--no-cache", "--only", "FL-L1:marker"], root, candidates)[1]), markers, "--only FL-L1:marker")
        widths: list[str] = [line for line in ADDON_LINES if ":width]" in line]
        Assertion.eq(_findings(_run(["check", "--no-cache", "--only", f"{ADDON_RULE}:width"], root, candidates)[1]), widths, "--only <id>:width")


def JT_runs_addon_assignment() -> None:
    """
        `[files]` assigns a language (`fake`), a file kind (`fake:build`) or `none` (a `.fake` file is then not
        checked); without the `[files]` entry, a file without suffix nor shebang is not a fake file.

        Returns
        ----------
        None
            Nothing.
    """
    with _scenario() as (root, candidates):
        (root / "src" / "skip.fake").write_text("x\n", encoding="utf-8")
        _write_config(root, CONFIG.replace("tools/Launch = fake", "tools/* = fake:build\nsrc/skip.fake = none"))
        paths: list[str] = [line.split(":")[0] for line in _findings(_run(["check", "--no-cache", "--only", "FL-L1:marker"], root, candidates)[1])]
        Assertion.eq(paths, ["scripts/Run", "src/a.fake", "tools/Launch"], "kind and none")
        _write_config(root, CONFIG.replace("tools/Launch = fake", ""))
        paths = [line.split(":")[0] for line in _findings(_run(["check", "--no-cache", "--only", "FL-L1:marker"], root, candidates)[1])]
        Assertion.eq(paths, ["scripts/Run", "src/a.fake", "src/skip.fake"], "without [files]")


def JT_runs_addon_cache() -> None:
    """
        With the result cache, a second run reuses every file and gives the same diagnostics; a run without the
        addons in between does not spoil the cache for the next run with the addons.

        Returns
        ----------
        None
            Nothing.
    """
    with _scenario() as (root, candidates):
        code, first, _ = _run(["check", "--format", "json"], root, candidates)
        Assertion.eq((code, json.loads(first)["summary"]["files"]["cache_hits"]), (int(ExitCode.FINDINGS), 0), "first run")
        code, second, _ = _run(["check", "--format", "json"], root, candidates)
        Assertion.eq(json.loads(second)["summary"]["files"]["cache_hits"], len(FILES), "second run hits")
        Assertion.eq((code, _diagnostics(second)), (int(ExitCode.FINDINGS), _diagnostics(first)), "same result")
        code, vanilla, _ = _run(["--no-addons", "check", "--format", "json"], root, candidates)
        Assertion.eq([rule for rule, _, _ in _diagnostics(vanilla)], ["jccs:epitech/global_scope/file_header"], "cached run without addons")
        code, third, _ = _run(["check", "--format", "json"], root, candidates)
        Assertion.eq((code, _diagnostics(third)), (int(ExitCode.FINDINGS), _diagnostics(first)), "run with addons after a run without")


def JT_runs_no_addons() -> None:
    """
        `--no-addons` (before or after the subcommand) checks the vanilla languages only: one warning with the
        number of `.fake` files, the C findings only, `[rules] enable = fake:...` and `[rule:fake:...]` ignored.

        Returns
        ----------
        None
            Nothing.
    """
    config: str = CONFIG + f"\n[rule:{ADDON_RULE}]\nseverity = major\n"
    with _scenario(config) as (root, candidates):
        code, out, _ = _run(["check", "--no-cache"], root, candidates)
        Assertion.eq((code, _findings(out)), (int(ExitCode.FINDINGS), [line if line == C_LINE else line.replace("minor", "major", 1) for line in ALL_LINES]), "[rule:fake:...] applies")
        for argv in (["--no-addons", "check", "--no-cache"], ["check", "--no-addons", "--no-cache"]):
            code, out, err = _run(argv, root, candidates)
            Assertion.eq((code, _findings(out)), (int(ExitCode.FINDINGS), [C_LINE]), f"{argv}: findings")
            Assertion.eq(err, "jccs: warning: addons are disabled (--no-addons): fake files are not checked (1 file)\n", f"{argv}: warning")
        (root / "src" / "b.fake").write_text("x\n", encoding="utf-8")
        err = _run(["--no-addons", "check", "--no-cache"], root, candidates)[2]
        Assertion.eq(err, "jccs: warning: addons are disabled (--no-addons): fake files are not checked (2 files)\n", "plural")


def JT_runs_disabled_elsewhere() -> None:
    """
        JCCS_DISABLE_ADDONS=1 and the global `[addons] disable = fake` behave like `--no-addons`, with their own
        reason in the warning.

        Returns
        ----------
        None
            Nothing.
    """
    with _scenario() as (root, candidates), tempfile.TemporaryDirectory(prefix="jt-app-addon-runs-global-") as directory:
        (Path(directory) / GLOBAL_CONFIG_FILE_NAME).write_text("[addons]\ndisable = fake\n", encoding="utf-8")
        for env, reason in (({DISABLE_ADDONS_VARIABLE: "1"}, DISABLE_ADDONS_VARIABLE),
                            ({"JCCS_GLOBAL_DIR": directory}, "[addons] disable of the global config")):
            code, out, err = _run(["check", "--no-cache"], root, candidates, env)
            Assertion.eq((code, _findings(out)), (int(ExitCode.FINDINGS), [C_LINE]), f"{reason}: findings")
            Assertion.eq(err, f"jccs: warning: addons are disabled ({reason}): fake files are not checked (1 file)\n", f"{reason}: warning")
        code, out, _ = _run(["check", "--no-cache"], root, candidates, {DISABLE_ADDONS_VARIABLE: "0"})
        Assertion.eq((code, _findings(out)), (int(ExitCode.FINDINGS), ALL_LINES), "JCCS_DISABLE_ADDONS=0 keeps the addons")


def JT_runs_no_language_left() -> None:
    """
        `[jccs] languages = fake` with the addon disabled (`--no-addons`, global `[addons] disable`) leaves no
        language to check: exit 4 with the reason, nothing printed on stdout.

        Returns
        ----------
        None
            Nothing.
    """
    with _scenario(CONFIG.replace("languages = c, fake", "languages = fake")) as (root, candidates), \
            tempfile.TemporaryDirectory(prefix="jt-app-addon-runs-global-") as directory:
        code, out, err = _run(["--no-addons", "check", "--no-cache"], root, candidates)
        Assertion.eq((code, out), (int(ExitCode.ENVIRONMENT), ""), "exit code")
        Assertion.eq(err, "jccs: error: no language to check: fake needs an addon (addons are disabled: --no-addons).\n"
                          "hint: Run without --no-addons, or add a vanilla language (c, make) to [jccs] languages.\n", "message")
        (Path(directory) / GLOBAL_CONFIG_FILE_NAME).write_text("[addons]\ndisable = fake\n", encoding="utf-8")
        code, _, err = _run(["check", "--no-cache"], root, candidates, {"JCCS_GLOBAL_DIR": directory})
        Assertion(code == int(ExitCode.ENVIRONMENT) and "no language to check: fake needs an addon (addons are disabled: [addons] disable of the global config)." in err,
                  f"global disable: {err}")
        code, out, _ = _run(["check", "--no-cache"], root, candidates)
        Assertion.eq((code, _findings(out)), (int(ExitCode.FINDINGS), ADDON_LINES), "only the addon language with the addon")


def JT_runs_missing_addon() -> None:
    """
        An enabled addon that is not installed, or whose version is out of the constraint, stops the check with exit
        4, the installed addons and the install command.

        Returns
        ----------
        None
            Nothing.
    """
    with _scenario(CONFIG.replace("enable = fake>=1.0", "enable = fake, ghost")) as (root, candidates):
        code, out, err = _run(["check", "--no-cache"], root, candidates)
        Assertion.eq((code, out), (int(ExitCode.ENVIRONMENT), ""), "missing: exit code")
        Assertion.eq(err, "jccs: error: The addon 'ghost' (enabled in [addons] enable) is not installed (installed addons: fake).\n"
                          f"hint: Install it with: {install_command('ghost')}\n", "missing: message")
        _write_config(root, CONFIG.replace("fake>=1.0", "fake>=2.0"))
        code, out, err = _run(["check", "--no-cache"], root, candidates)
        Assertion.eq((code, out), (int(ExitCode.ENVIRONMENT), ""), "version: exit code")
        Assertion("jccs: error: The addon 'fake' 1.2.0 is installed, but 'fake>=2.0' is enabled in [addons] enable." in err, f"version: {err}")
        Assertion("(or change the constraint)" in err, f"version hint: {err}")
        code, _, err = _run(["check", "--no-cache"], root, ())
        Assertion(code == int(ExitCode.ENVIRONMENT) and "The addon 'fake' (enabled in [addons] enable) is not installed (installed addons: none)." in err, f"nothing installed: {err}")


def JT_runs_config_refusals() -> None:
    """
        Configuration bound to the addons at check time: `[rulesets]` of an addon language without the addon,
        `[jccs] languages` naming an unknown language, an unknown or invalid key of `[addon:fake]`, `[addon:fake]`
        without the addon enabled and `[files]` naming an unknown language exit 3 with the file (and line).

        Returns
        ----------
        None
            Nothing.
    """
    with _scenario() as (root, candidates):
        config: str = str(root / ".JCCS" / CONFIG_FILE_NAME)
        cases: list[tuple[str, str, str]] = [
            ("[jccs]\nversion = 3\n\n[rulesets]\nfake = fakelang\n",
             f"jccs: error: {config}:5: Unknown language 'fake' in [rulesets].\n", "hint: Did you mean 'make'? Languages: c, make.\n"),
            ("[jccs]\nversion = 3\nlanguages = c, perl\n",
             f"jccs: error: {config}:3: Unknown language 'perl' in [jccs] languages.\n", "hint: Languages: c, make. An addon language needs its addon in [addons] enable.\n"),
            (CONFIG.replace("languages = c, fake", "languages = c, perl"),
             f"jccs: error: {config}:3: Unknown language 'perl' in [jccs] languages.\n", "hint: Languages: c, make, fake. An addon language needs its addon in [addons] enable.\n"),
            (CONFIG.replace("width = 99", "widht = 99"),
             f"jccs: error: {config}:9: Unknown key 'widht' in [addon:fake].\n", "hint: Did you mean 'width'?\n"),
            (CONFIG.replace("width = 99", "width = 0"),
             f"jccs: error: {config}:9: Invalid value '0' for 'width' in [addon:fake]: must be >= 1.\n", ""),
            ("[jccs]\nversion = 3\n\n[addon:fake]\nwidth = 3\n",
             f"jccs: error: {config}:4: Unknown section [addon:fake]: the addon 'fake' is not enabled.\n",
             "hint: Enable it in [addons] enable = fake, or remove the section.\n"),
            (CONFIG.replace("tools/Launch = fake", "x = nolang"),
             f"jccs: error: {config}:15: Unknown language or file kind 'nolang' for 'x' in [files].\n",
             "hint: Write none, a language (c, make, fake) or <language>:<kind> (c:header).\n"),
        ]
        for text, message, hint in cases:
            _write_config(root, text)
            code, out, err = _run(["check", "--no-cache"], root, candidates)
            Assertion.eq((code, out), (int(ExitCode.CONFIG), ""), f"exit code: {message}")
            Assertion.eq(err, message + hint, f"message and hint of {message!r}")


def JT_runs_rule_commands() -> None:
    """
        `rule --list` (text and JSON), `rule --show` and `explain` show the addon rule with its package, language,
        origin and qualified primitive; with `--no-addons` the listing has no addon rule and no error, and the code
        is unknown to `--show` and `explain` (exit 2).

        Returns
        ----------
        None
            Nothing.
    """
    with _scenario() as (root, candidates):
        code, out, err = _run(["rule", "--list"], root, candidates)
        lines: list[str] = out.splitlines()
        Assertion.eq((code, err), (0, ""), "list: exit code")
        Assertion("fake:fakelang / lines (fake)" in lines and "fake:fakeset / lines (make)" in lines, f"list: headers: {out}")
        Assertion(any(line.startswith("  FL-L1 ") and "marker" in line and " on " in line for line in lines), f"list: row: {out}")
        code, out, _ = _run(["rule", "--list", "--json"], root, candidates)
        entry: dict[str, Any] = next(item for item in json.loads(out)["rules"] if item["id"] == ADDON_RULE)
        Assertion.eq((entry["package"], entry["ruleset"], entry["language"], entry["code"], entry["origin"], entry["builtin"], entry["active"]),
                     ("fake", "fakelang", "fake", "FL-L1", "addon:fake", False, True), "list --json")
        code, out, err = _run(["rule", "--show", "FL-L1"], root, candidates)
        lines = out.splitlines()
        Assertion.eq((code, err, lines[:3]), (0, "", ["FL-L1 - Marker", f"id: {ADDON_RULE}", "package: fake   ruleset: fake:fakelang   language: fake"]), "show")
        Assertion(lines[3].startswith("source: ") and lines[3].endswith("/rulesets/fakelang/lines/marker.ini (addon fake)"), f"show: origin: {lines[3]}")
        Assertion("  marker  fake:fake_lines  minor  automatic" in lines and "applies to: fake:build, fake:source" in lines, f"show: checks: {out}")
        code, out, err = _run(["explain", "FL-L1"], root, candidates)
        Assertion.eq((code, err, out.splitlines()[0]), (0, "", f"FL-L1  Marker  ({ADDON_RULE})"), "explain")
        Assertion("Status: preview, enabled in this project" in out and "Every fake file is marked." in out, f"explain: body: {out}")
        code, out, err = _run(["--no-addons", "rule", "--list"], root, candidates)
        Assertion.eq((code, err), (0, ""), "list --no-addons: exit code")
        Assertion("FL-L1" not in out and "fake:" not in out, f"list --no-addons: {out}")
        code, out, err = _run(["--no-addons", "rule", "--list", "--json"], root, candidates)
        Assertion(code == 0 and all(item["package"] != "fake" for item in json.loads(out)["rules"]), "list --json --no-addons")
        code, out, err = _run(["--no-addons", "rule", "--show", "FL-L1"], root, candidates)
        Assertion((code, out) == (int(ExitCode.USAGE), "") and "Unknown rule 'FL-L1'." in err, f"show --no-addons: {err}")
        code, out, err = _run(["--no-addons", "explain", "FL-L1"], root, candidates)
        Assertion((code, out) == (int(ExitCode.USAGE), "") and "Unknown rule or code 'FL-L1'." in err, f"explain --no-addons: {err}")


def JT_runs_custom_rule() -> None:
    """
        A custom project rule of the addon language using the addon primitive loads and runs with the addon; without
        the addons (`--no-addons`) it is left out with a warning (it needs the disabled addon: unknown qualified
        primitive, or unknown language when it sets `language = fake`), and its selector is ignored; the vanilla
        languages are still checked.

        Returns
        ----------
        None
            Nothing.
    """
    with _scenario() as (root, candidates):
        rule: Path = root / ".JCCS" / "rules" / "team" / "x.ini"
        rule.parent.mkdir(parents=True)
        rule.write_text(CUSTOM_RULE, encoding="utf-8")
        code, out, err = _run(["check", "--no-cache", "--no-history", "--only", "project:team/x"], root, candidates)
        Assertion.eq((code, err), (int(ExitCode.FINDINGS), ""), "--only: exit code")
        Assertion.eq(_findings(out), ["scripts/Run:1:1: minor [project:team/x] custom marker", "src/a.fake:1:1: minor [project:team/x] custom marker",
                                      "tools/Launch:1:1: minor [project:team/x] custom marker"], "--only: findings")
        code, out, _ = _run(["rule", "--show", "project:team/x"], root, candidates)
        Assertion(code == 0 and "package: project   ruleset: project (custom rule)   language: fake" in out and "  mark  fake:fake_lines  minor  automatic" in out,
                  f"show: {out}")
        _write_config(root, CONFIG.replace(f"enable = {ADDON_RULE}", f"enable = {ADDON_RULE}, project:team/x"))
        code, out, _ = _run(["check", "--no-cache"], root, candidates)
        Assertion.eq((code, len(_findings(out))), (int(ExitCode.FINDINGS), len(ADDON_LINES) + 3 + 1), "enabled with the addon rule")
        left_out: str = "jccs: warning: custom rule project:team/x needs an addon that is not loaded; left out\n"
        code, out, err = _run(["--no-addons", "check", "--no-cache"], root, candidates)
        Assertion.eq(code, int(ExitCode.FINDINGS), "--no-addons check: exit code")
        Assertion(left_out in err and "project:team/x" not in out and "[C-G1:c_header]" in out, f"--no-addons check: {err}{out}")
        code, out, err = _run(["--no-addons", "rule", "--list"], root, candidates)
        Assertion.eq(code, 0, f"--no-addons rule --list: exit code ({err})")
        Assertion("project / team" not in out, f"--no-addons rule --list hides the rule: {out}")
        rule.write_text(CUSTOM_RULE.replace("applies_to = fake", "language = fake\napplies_to = fake"), encoding="utf-8")
        Assertion.eq(_run(["check", "--no-cache", "--only", "project:team/x"], root, candidates)[0], int(ExitCode.FINDINGS), "language = fake with the addon")
        code, _, err = _run(["--no-addons", "check", "--no-cache"], root, candidates)
        Assertion(code == int(ExitCode.FINDINGS) and left_out in err, f"language = fake without the addon: {code} {err}")
        rule.write_text(CUSTOM_RULE.replace("kind = fake:fake_lines", "kind = fake_lines"), encoding="utf-8")
        code, _, err = _run(["--no-addons", "check", "--no-cache"], root, candidates)
        Assertion(code == int(ExitCode.CONFIG) and "Unknown primitive 'fake_lines'" in err, f"an unqualified unknown primitive is still refused: {code} {err}")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of `check`, `rule` and `explain` on a project that enables an addon (sources/engine/api.py,
# sources/addons/project.py, sources/subcommands/check/, rule/, explain/).
JTT_JCCS_APPLICATION_AddonRuns: JarTest = JarTest()
JTT_JCCS_APPLICATION_AddonRuns.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_AddonRuns.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_AddonRuns))
