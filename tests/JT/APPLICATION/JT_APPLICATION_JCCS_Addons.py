import io
import sys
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
from sources.constants import ADDONS_SCHEMA_VERSION, CONFIG_FILE_NAME, DISABLE_ADDONS_VARIABLE, GLOBAL_CONFIG_FILE_NAME
from sources.enums import ExitCode
from sources.services import Services
from tests.JT.ADDONS.sandbox import AddonSandbox, addon_sandbox
from tests.JT.helpers import suite_exit_code


# Keys of every addon object of `jccs addons --json`, in order.
ENTRY_KEYS: list[str] = [
    "name", "version", "distribution", "source", "location", "api", "state", "title", "summary", "problem", "disabled_reason",
    "required_by", "constraint", "languages",
]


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
            Environment variables (default: none, so no global directory).

        Returns
        ----------
        tuple[int, str, str]
            Exit code, stdout and stderr.
    """
    out: io.StringIO = io.StringIO()
    err: io.StringIO = io.StringIO()
    code: int = main(argv, Services(io.StringIO(), out, err, env or {}, cwd, addon_candidates=tuple(candidates)))
    return code, out.getvalue(), err.getvalue()


@contextmanager
def _project(enable: str = "") -> Iterator[tuple[Path, AddonSandbox]]:
    """
        A project (git marker, `.JCCS/.jccs.ini` enabling some addons) and an addon sandbox.

        Parameters
        ----------
        enable : str
            Value of `[addons] enable` ("" writes no configuration).

        Returns
        ----------
        Iterator[tuple[Path, AddonSandbox]]
            The project root and the sandbox.
    """
    with tempfile.TemporaryDirectory(prefix="jt-app-addons-") as directory, addon_sandbox() as sandbox:
        root: Path = Path(directory).resolve()
        (root / ".git").mkdir()
        if enable:
            (root / ".JCCS").mkdir()
            (root / ".JCCS" / CONFIG_FILE_NAME).write_text(f"[jccs]\nversion = 3\n\n[addons]\nenable = {enable}\n", encoding="utf-8")
        yield root, sandbox


def _json(output: str) -> dict[str, Any]:
    """
        A `jccs addons --json` document, checked for its envelope.

        Parameters
        ----------
        output : str
            The JSON text.

        Returns
        ----------
        dict[str, Any]
            The document.
    """
    document: dict[str, Any] = json.loads(output)
    Assertion.eq(list(document), ["schema_version", "addons", "vanilla_languages"], "envelope keys")
    Assertion.eq((document["schema_version"], document["vanilla_languages"]), (ADDONS_SCHEMA_VERSION, ["c", "make"]), "envelope values")
    return document


def JT_addons_none_installed() -> None:
    """
        Without addon, `jccs addons` (and `--list`) says none is installed, the vanilla languages and how to install
        one; `--json` gives an empty list; `--check` has nothing to check (exit 0).

        Returns
        ----------
        None
            Nothing.
    """
    with _project() as (root, _):
        expected: str = ("Addons (jccs.addons entry points): none installed.\nVanilla languages: c, make.\n"
                         f"Install an addon with: {install_command('<name>')}\n")
        for argv in (["addons"], ["addons", "--list"]):
            Assertion.eq(_run(argv, root, ()), (0, expected, ""), f"{argv}")
        code, out, _ = _run(["addons", "--json"], root, ())
        Assertion.eq((code, _json(out)["addons"]), (0, []), "json")
        Assertion.eq(_run(["addons", "--check"], root, ()), (0, "Addons (jccs.addons entry points): none installed, nothing to check.\n", ""), "check")


def JT_addons_list() -> None:
    """
        The listing aligns name, version, source, API, state and summary (or problem) per addon, sorted by name, with
        the states of the project (enabled, required, available, missing, invalid), then the vanilla languages and
        how to enable the first available addon.

        Returns
        ----------
        None
            Nothing.
    """
    with _project("alpha>=1.0, ghost") as (root, sandbox):
        candidates = sandbox.candidates(sandbox.fake("alpha", "1.2.0"),
                                        sandbox.minimal("broken", "0.1.0", api="2"), sandbox.minimal("spare", "10.0.0"))
        code, out, err = _run(["addons"], root, candidates)
        Assertion.eq((code, err), (0, ""), "exit code")
        lines: list[str] = out.splitlines()
        Assertion.eq(lines[0], "Addons (jccs.addons entry points):", "header")
        Assertion.eq(lines[1], "  alpha   1.2.0   path  api 1  enabled    Test addon of the API group.", "enabled row")
        Assertion(lines[2].startswith("  broken  0.1.0   path  api 2  invalid    jccs-broken 0.1.0 targets API 2"), f"invalid row: {lines[2]}")
        Assertion.eq(lines[3], f"  ghost   -       -     api -  missing    not installed; install it with: {install_command('ghost')}", "missing row")
        Assertion.eq(lines[4], "  spare   10.0.0  path  api 1  available  Minimal addon spare.", "available row")
        Assertion.eq(lines[5:], ["Vanilla languages: c, make.", "Enable an addon in .JCCS/.jccs.ini: [addons] enable = spare"], "footer")


def JT_addons_list_required() -> None:
    """
        An addon loaded because an enabled one requires it is listed as required, with the requiring addon; without
        available addon, no enable hint is printed.

        Returns
        ----------
        None
            Nothing.
    """
    with _project("alpha") as (root, sandbox):
        candidates = sandbox.candidates(sandbox.minimal("alpha", requires=("beta",)), sandbox.minimal("beta"))
        code, out, _ = _run(["addons"], root, candidates)
        Assertion.eq(code, 0, "exit code")
        Assertion.eq(out.splitlines()[1:], [
            "  alpha  1.0.0  path  api 1  enabled   Minimal addon alpha.",
            "  beta   1.0.0  path  api 1  required  Minimal addon beta. (required by alpha)",
            "Vanilla languages: c, make.",
        ], "rows")
        document: dict[str, Any] = _json(_run(["addons", "--json"], root, candidates)[1])
        Assertion.eq([entry["state"] for entry in document["addons"]], ["enabled", "required"], "json states")
        Assertion.eq(document["addons"][1]["required_by"], ["alpha"], "json required_by")


def JT_addons_list_json() -> None:
    """
        `--json` gives one object per addon with the same keys for every state (null when unknown).

        Returns
        ----------
        None
            Nothing.
    """
    with _project("alpha>=1.0, ghost") as (root, sandbox):
        candidates = sandbox.candidates(sandbox.fake("alpha"), sandbox.minimal("broken", "0.1.0", api="2"))
        code, out, err = _run(["addons", "--json"], root, candidates)
        Assertion.eq((code, err), (0, ""), "exit code")
        entries: list[dict[str, Any]] = _json(out)["addons"]
        Assertion(all(list(entry) == ENTRY_KEYS for entry in entries), f"keys: {[list(entry) for entry in entries]}")
        alpha, broken, ghost = entries
        Assertion.eq((alpha["name"], alpha["version"], alpha["distribution"], alpha["source"], alpha["api"], alpha["state"]),
                     ("alpha", "1.2.0", "jccs-alpha", "path", "1", "enabled"), "alpha")
        Assertion.eq((alpha["title"], alpha["constraint"], alpha["languages"], alpha["problem"]), ("Fake", ">=1.0", ["alpha"], None), "alpha details")
        Assertion.eq((broken["state"], broken["api"], broken["title"]), ("invalid", "2", None), "broken")
        Assertion(broken["problem"] is not None and "targets API 2" in broken["problem"], "broken problem")
        Assertion.eq((ghost["state"], ghost["version"], ghost["source"], ghost["location"], ghost["languages"]), ("missing", None, None, None, []), "ghost")


def JT_addons_disabled() -> None:
    """
        `--no-addons` (before or after the subcommand), JCCS_DISABLE_ADDONS and the global `[addons] disable` list
        the addons as disabled with the reason; `--show` and `--check` refuse to import addons for a disabled run
        (exit 2), and `--check` skips an addon disabled on this machine.

        Returns
        ----------
        None
            Nothing.
    """
    with _project("alpha") as (root, sandbox):
        candidates = sandbox.candidates(sandbox.minimal("alpha"), sandbox.minimal("beta"))
        expected: list[str] = ["  alpha  1.0.0  path  api -  disabled  disabled by --no-addons", "  beta   1.0.0  path  api -  disabled  disabled by --no-addons"]
        for argv in (["--no-addons", "addons"], ["addons", "--no-addons"]):
            code, out, _ = _run(argv, root, candidates)
            Assertion.eq((code, out.splitlines()[1:3]), (0, expected), f"{argv}")
        code, out, _ = _run(["addons", "--json"], root, candidates, {DISABLE_ADDONS_VARIABLE: "1"})
        Assertion.eq([(entry["state"], entry["disabled_reason"]) for entry in _json(out)["addons"]], [("disabled", DISABLE_ADDONS_VARIABLE)] * 2, "variable")
        for argv in (["--no-addons", "addons", "--show", "alpha"], ["--no-addons", "addons", "--check"]):
            code, out, err = _run(argv, root, candidates)
            Assertion.eq((code, out), (2, ""), f"{argv} exit code")
            Assertion("addons are disabled for this run (--no-addons)" in err, f"{argv}: {err}")
        with tempfile.TemporaryDirectory(prefix="jt-app-addons-global-") as directory:
            env: dict[str, str] = {"JCCS_GLOBAL_DIR": directory}
            (Path(directory) / GLOBAL_CONFIG_FILE_NAME).write_text("[addons]\ndisable = beta\n", encoding="utf-8")
            code, out, _ = _run(["addons"], root, candidates, env)
            Assertion.eq(out.splitlines()[1:3], [
                "  alpha  1.0.0  path  api 1  enabled   Minimal addon alpha.",
                "  beta   1.0.0  path  api -  disabled  disabled by [addons] disable of the global config",
            ], "machine disabled")
            code, out, _ = _run(["addons", "--check"], root, candidates, env)
            Assertion.eq((code, out.splitlines()[1:]), (0, [
                "  alpha  1.0.0  ok",
                "  beta   1.0.0  disabled  [addons] disable of the global config",
                "2 addons checked: 1 ok, 0 broken, 1 disabled.",
            ]), "check skips a machine-disabled addon")
            code, out, _ = _run(["addons", "--show", "beta"], root, candidates, env)
            Assertion(code == 0 and "  manifest      not imported (disabled by [addons] disable of the global config)" in out, f"show disabled: {out}")


def JT_addons_show() -> None:
    """
        `--show <name>` prints the manifest fields, languages and kinds, config keys, rulesets, presets, the rules
        count, the references as unchecked and the install command, without importing any reference.

        Returns
        ----------
        None
            Nothing.
    """
    with _project() as (root, sandbox):
        directory: Path = sandbox.fake("alpha")
        candidates = sandbox.candidates(directory)
        code, out, err = _run(["addons", "--show", "alpha"], root, candidates)
        Assertion.eq((code, err), (0, ""), "exit code")
        lines: list[str] = out.splitlines()
        Assertion.eq(lines[:3], ["alpha 1.2.0: Fake", "Test addon of the API group.", ""], "header")
        for line in (
            "  distribution  jccs-alpha", "  source        path", f"  location      {directory}", "  api           1", "  state         available",
            "  homepage      -", "  issues        https://example.org/alpha/issues", "  docs_url      https://example.org/alpha/{category}.html#{name}",
            "  requires      -", "  languages     alpha", "                alpha:source    *.alpha", "                alpha:build     Alphafile",
            "                alpha shebangs  alpha", "  project_files -", "  config        [addon:alpha]",
            "                width (int, default 80, minimum 1): Longest line.", "  validation    -",
            "  rulesets      alphaset", "  presets       -", "  rules         1", "  primitives    unchecked (run jccs addons --check)",
            "  fixers        unchecked (run jccs addons --check)", "  errors        unchecked (run jccs addons --check)",
            "  selftest      unchecked (run jccs addons --check)", f"  install       {install_command('alpha')}",
        ):
            Assertion(line in lines, f"missing line: {line!r}")
        package: str = candidates[0].module.split(".")[0]
        Assertion(f"{package}.primitives" not in sys.modules and f"{package}.frontend" not in sys.modules, "--show imported a reference")


def JT_addons_show_json() -> None:
    """
        `--show <name> --json` gives the listing object plus `details` (languages with kinds, config keys, rulesets,
        presets, rules count, references, install command).

        Returns
        ----------
        None
            Nothing.
    """
    with _project("alpha") as (root, sandbox):
        candidates = sandbox.candidates(sandbox.fake("alpha"), sandbox.minimal("beta"))
        code, out, _ = _run(["addons", "--show", "alpha", "--json"], root, candidates)
        Assertion.eq(code, 0, "exit code")
        entries: list[dict[str, Any]] = _json(out)["addons"]
        Assertion.eq(len(entries), 1, "one addon")
        entry: dict[str, Any] = entries[0]
        Assertion.eq((list(entry)[:-1], entry["state"]), (ENTRY_KEYS, "enabled"), "entry")
        details: dict[str, Any] = entry["details"]
        Assertion.eq(details["languages"], [{"name": "alpha", "kinds": {"source": ["*.alpha"], "build": ["Alphafile"]}, "shebangs": ["alpha"], "project_files": []}],
                     "languages")
        Assertion.eq(details["config"], [{"name": "width", "type": "int", "default": 80, "minimum": 1, "maximum": None, "choices": [], "description": "Longest line."}], "config")
        Assertion.eq((details["rulesets"], details["presets"], details["rules"], details["requires"]), (["alphaset"], [], 1, []), "data")
        Assertion.eq(details["references"], {"primitives": "unchecked", "fixers": "unchecked", "errors": "unchecked", "selftest": "unchecked"}, "references")
        Assertion.eq(details["install_command"], install_command("alpha"), "install command")
        Assertion.eq(details["validate_settings"], False, "no settings validator")
        minimal: dict[str, Any] = _json(_run(["addons", "--show", "beta", "--json"], root, candidates)[1])["addons"][0]["details"]
        Assertion.eq(minimal["references"], {"primitives": None, "fixers": None, "errors": None, "selftest": None}, "no reference")


def JT_addons_show_refusals() -> None:
    """
        `--show` of a name that is not installed exits 2 with the installed names and the install command; `--show`
        of an invalid addon prints what is known and its problem, and exits 3.

        Returns
        ----------
        None
            Nothing.
    """
    with _project() as (root, sandbox):
        candidates = sandbox.candidates(sandbox.minimal("alpha"), sandbox.minimal("broken", "0.1.0", api="2"))
        code, out, err = _run(["addons", "--show", "python"], root, candidates)
        Assertion.eq((code, out), (2, ""), "unknown name")
        Assertion("The addon 'python' is not installed (installed addons: alpha, broken)." in err, f"message: {err}")
        Assertion(f"Install it with: {install_command('python')}" in err, f"hint: {err}")
        Assertion("installed addons: none" in _run(["addons", "--show", "python"], root, ())[2], "nothing installed")
        code, out, _ = _run(["addons", "--show", "broken"], root, candidates)
        Assertion.eq(code, int(ExitCode.CONFIG), "invalid addon")
        Assertion(out.startswith("broken 0.1.0\n") and "  state         invalid" in out and "  api           2" in out, f"invalid output: {out}")
        Assertion("  problem       jccs-broken 0.1.0 targets API 2; this JCCS provides API 1." in out, f"problem: {out}")


def JT_addons_check() -> None:
    """
        `--check` loads every installed addon fully (references, rulesets, presets): `ok` per sound addon (exit 0);
        a broken reference, a broken ruleset, a missing requirement or a refused manifest is reported with the
        addon's name and exits 3; `--check <name>` checks one addon.

        Returns
        ----------
        None
            Nothing.
    """
    with _project() as (root, sandbox):
        sound = sandbox.candidates(sandbox.fake("alpha"), sandbox.minimal("beta"))
        code, out, err = _run(["addons", "--check"], root, sound)
        Assertion.eq((code, out, err), (0, "Checking addons (jccs.addons entry points):\n  alpha  1.2.0  ok\n  beta   1.0.0  ok\n2 addons checked: 2 ok, 0 broken.\n", ""), "sound")
        broken = sandbox.candidates(
            sandbox.fake("gamma", replace={"fixers:FIXERS": "fixers:NOTHING"}), sandbox.minimal("delta", requires=("omega",)),
            sandbox.minimal("eta", api="2"), sandbox.fake("theta", replace={"errors\")": "errors_gone\")"}), sandbox.minimal("zeta"),
        )
        code, out, _ = _run(["addons", "--check"], root, broken)
        Assertion.eq(code, int(ExitCode.CONFIG), "broken addons exit code")
        rows: dict[str, str] = {line.split()[0]: line for line in out.splitlines()[1:-1]}
        Assertion("error" in rows["gamma"] and "jccs-gamma 1.2.0: fixers:" in rows["gamma"] and "NOTHING" in rows["gamma"], f"gamma: {rows['gamma']}")
        Assertion("requires the addon 'omega', which is not installed" in rows["delta"], f"delta: {rows['delta']}")
        Assertion("targets API 2" in rows["eta"], f"eta: {rows['eta']}")
        Assertion("jccs-theta 1.2.0: errors:" in rows["theta"], f"theta: {rows['theta']}")
        Assertion.eq(rows["zeta"], "  zeta   1.0.0  ok", "sound addon among broken ones")
        Assertion.eq(out.splitlines()[-1], "5 addons checked: 1 ok, 4 broken.", "summary")
        Assertion.eq(_run(["addons", "--check", "zeta"], root, broken)[:2], (0, "Checking addons (jccs.addons entry points):\n  zeta  1.0.0  ok\n1 addon checked: 1 ok, 0 broken.\n"), "one addon")
        Assertion.eq(_run(["addons", "--check", "gamma"], root, broken)[0], int(ExitCode.CONFIG), "one broken addon")


def JT_addons_check_rulesets() -> None:
    """
        `--check` loads the rule files and the presets: an invalid rule file or an unreadable preset fails the addon.

        Returns
        ----------
        None
            Nothing.
    """
    with _project() as (root, sandbox):
        directory: Path = sandbox.fake("alpha")
        package: str = sandbox.candidates(directory)[0].module.split(".")[0]
        rule: Path = directory / package / "rulesets" / "alphaset" / "lines" / "long_lines.ini"
        rule.write_text(rule.read_text(encoding="utf-8").replace("severity = minor", "severity = enormous"), encoding="utf-8")
        code, out, _ = _run(["addons", "--check"], root, sandbox.candidates(directory))
        Assertion(code == int(ExitCode.CONFIG) and "jccs-alpha 1.2.0: rulesets:" in out, f"rule file: {out}")
        presets: Path = sandbox.fake("beta", replace={"rulesets=\"rulesets\",": "rulesets=\"rulesets\", presets=\"presets\","})
        beta: str = sandbox.candidates(presets)[0].module.split(".")[0]
        (presets / beta / "presets").mkdir()
        (presets / beta / "presets" / "strict.ini").write_text("[jccs]\nkey = 1\n", encoding="utf-8")
        code, out, _ = _run(["addons", "--check", "beta"], root, sandbox.candidates(presets))
        Assertion.eq((code, out.splitlines()[1]), (0, "  beta  1.2.0  ok"), "sound preset")
        shown: str = _run(["addons", "--show", "beta"], root, sandbox.candidates(presets))[1]
        Assertion("  presets       strict.ini" in shown, f"presets of --show: {shown}")
        (presets / beta / "presets" / "broken.ini").write_text("orphan line\n", encoding="utf-8")
        code, out, _ = _run(["addons", "--check", "beta"], root, sandbox.candidates(presets))
        Assertion(code == int(ExitCode.CONFIG) and "presets" in out, f"broken preset: {out}")


def JT_addons_check_json() -> None:
    """
        `--check --json` adds `check` (`result`, `problem`) to every addon object.

        Returns
        ----------
        None
            Nothing.
    """
    with _project() as (root, sandbox):
        candidates = sandbox.candidates(sandbox.minimal("alpha"), sandbox.minimal("broken", api="2"))
        code, out, _ = _run(["addons", "--check", "--json"], root, candidates)
        Assertion.eq(code, int(ExitCode.CONFIG), "exit code")
        entries: list[dict[str, Any]] = _json(out)["addons"]
        Assertion.eq([list(entry)[:-1] for entry in entries], [ENTRY_KEYS, ENTRY_KEYS], "keys")
        Assertion.eq(entries[0]["check"], {"result": "ok", "problem": None}, "sound addon")
        Assertion(entries[1]["check"]["result"] == "error" and "targets API 2" in entries[1]["check"]["problem"], f"broken: {entries[1]['check']}")


def JT_addons_usage_errors() -> None:
    """
        Usage errors exit 2: a name without `--check`, `--check` of an addon that is not installed, two actions,
        `--show` without a name; an invalid project configuration exits 3.

        Returns
        ----------
        None
            Nothing.
    """
    with _project() as (root, sandbox):
        candidates = sandbox.candidates(sandbox.minimal("alpha"))
        code, out, err = _run(["addons", "alpha"], root, candidates)
        Assertion((code, out) == (2, "") and "Unexpected argument 'alpha'." in err and "after --check or --test (jccs addons --test alpha)" in err, f"operand: {err}")
        code, _, err = _run(["addons", "--check", "python"], root, candidates)
        Assertion(code == 2 and "The addon 'python' is not installed (installed addons: alpha)." in err, f"check unknown: {err}")
        for argv in (["addons", "--list", "--check"], ["addons", "--show", "alpha", "--list"], ["addons", "--show"], ["addons", "--show", "alpha", "beta"],
                     ["addons", "--check", "alpha", "beta"]):
            Assertion.eq(_run(argv, root, candidates)[0], 2, f"{argv}")
    with _project("make") as (root, sandbox):
        code, _, err = _run(["addons"], root, sandbox.candidates(sandbox.minimal("alpha")))
        Assertion(code == int(ExitCode.CONFIG) and "'make' is built into JCCS, not an addon" in err, f"invalid config: {err}")


def JT_addons_help() -> None:
    """
        `jccs addons --help` documents the flags and the operand; the command is listed by `jccs --help`.

        Returns
        ----------
        None
            Nothing.
    """
    with _project() as (root, _):
        code, out, _ = _run(["addons", "--help"], root, ())
        Assertion(code == 0 and all(token in out for token in ("--list", "--show <name>", "--check", "--json", "<name>", "--no-addons")), f"help: {out}")
        code, out, _ = _run(["--help"], root, ())
        Assertion(code == 0 and "\n  addons    " in out, "addons missing from jccs --help")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of `jccs addons` (sources/subcommands/addons/, sources/addons/inspection.py).
JTT_JCCS_APPLICATION_Addons: JarTest = JarTest()
JTT_JCCS_APPLICATION_Addons.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_Addons.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_Addons))
