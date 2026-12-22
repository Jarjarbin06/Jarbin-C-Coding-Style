import json
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.constants import (
    INFO_SCHEMA_VERSION,
    PROGRAM_AUTHOR,
    PROGRAM_CONTACT,
    PROGRAM_VERSION,
    REPORT_SCHEMA_FILE,
    RUNTIME_DEPENDENCIES,
    STATUS_FAIL,
)
from sources.enums import ExitCode
from sources.outputs.json.renderer import JSON_SCHEMA_VERSION
from sources.subcommands.info.handler import environment_checks, render_plain
from sources.services import Services
from sources.utils.build_info import collect_build_info, write_build_info
from sources.utils.schema import schema_errors
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Check import DIRTY_SOURCE, _project
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Entry import run_main
from sources.addons.install import install_command
from tests.JT.ADDONS.sandbox import addon_sandbox
from tests.JT.APPLICATION.addon_fixtures import run_with_addons
from tests.JT.helpers import suite_exit_code


# Root of the repository.
REPOSITORY: Path = Path(__file__).resolve().parents[3]

# Directory without a project configuration: the developer's own `.JCCS/jccs.ini` of the repository (an enabled addon)
# must not change what `info` reports.
NO_PROJECT: Path = Path(tempfile.gettempdir()).resolve()

def JT_info_queries() -> None:
    """
        Summary, bare values, --json (full and single key) and --plain records.

        Returns
        ----------
        None
            Nothing.
    """
    code, out, _ = run_main(["--no-color", "info"], REPOSITORY)
    Assertion(code == 0 and out.startswith(f"jccs {PROGRAM_VERSION}\n") and PROGRAM_CONTACT in out and "Rules:" in out, "summary wrong")
    Assertion.eq(run_main(["info", "--version"], REPOSITORY)[1], f"{PROGRAM_VERSION}\n", "--version not bare")
    Assertion.eq(run_main(["info", "--author"], REPOSITORY)[1], f"{PROGRAM_AUTHOR}\n", "--author")
    Assertion.eq(run_main(["info", "--contact"], REPOSITORY)[1], f"{PROGRAM_CONTACT}\n", "--contact")
    full: dict[str, Any] = json.loads(run_main(["info", "--json"], NO_PROJECT)[1])
    expected: list[str] = ["schema_version", "name", "url", "version", "author", "contact", "build", "rules_count", "config_path", "license", "report_schema_versions"]
    Assertion(list(full) == expected and full["report_schema_versions"] == [JSON_SCHEMA_VERSION], "full JSON keys wrong")
    Assertion.eq(json.loads(run_main(["info", "--json", "--version"], REPOSITORY)[1]), {"schema_version": INFO_SCHEMA_VERSION, "version": PROGRAM_VERSION}, "--json --version")
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, {"src/main.c": DIRTY_SOURCE})
        counts: dict[str, int] = json.loads(run_main(["info", "--json", "--rules-count"], root)[1])["rules_count"]
    Assertion(counts["rules"] == counts["builtin"] + counts["custom"] and counts["fixable_checks"] > 0, "rule counts inconsistent")
    plain: list[str] = run_main(["info", "--plain"], REPOSITORY)[1].splitlines()
    Assertion(plain[0] == f"schema_version={INFO_SCHEMA_VERSION}" and all("=" in line for line in plain) and "build.runtime.python=" in "\n".join(plain), "--plain records wrong")
    Assertion.eq(render_plain({"a": {"b": [1, 2], "c": None, "d": True}}), "a.b=1,2\na.c=\na.d=true\n", "flattening")
    Assertion.eq(run_main(["info", "--version", "--author"], REPOSITORY)[0], 2, "two query flags accepted")
    Assertion.eq(run_main(["info", "--json", "--plain"], REPOSITORY)[0], 2, "--json with --plain accepted")


def JT_info_paths_and_license() -> None:
    """
        --config-path lists the same entries as --paths; --license names the SPDX license.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, {"src/main.c": DIRTY_SOURCE})
        Assertion.eq(run_main(["info", "--config-path"], root)[1], run_main(["--paths"], root)[1], "--config-path differs from --paths")
        (root / ".JCCS").mkdir(exist_ok=True)
        (root / ".JCCS/jccs.ini").write_text("[jccs]\nfail_onn = minor\n", encoding="utf-8")
        Assertion.eq(run_main(["info", "--config-path"], root)[0], 3, "invalid config not exit 3")
        Assertion(json.loads(run_main(["info", "--json"], root)[1])["config_path"] is None, "summary failed on an invalid config")
    out: str = run_main(["info", "--license"], REPOSITORY)[1]
    Assertion(out.startswith("GPL-3.0-or-later\n") and "gnu.org" in out, "--license wrong")


def JT_info_build() -> None:
    """
        Build information from git, from a release build_info.json, or unknown.

        Returns
        ----------
        None
            Nothing.
    """
    git = collect_build_info(REPOSITORY)
    Assertion(git.source == "git" and len(git.commit) == 40 and git.dirty is not None, "git build info wrong")
    with tempfile.TemporaryDirectory() as directory:
        build_file: Path = Path(directory) / "build_info.json"
        Assertion(collect_build_info(Path(directory), build_file).source == "unknown", "no source not unknown")
        write_build_info(build_file, source="pypi", version="2.1.0", date="2026-12-24T00:00:00Z", commit="abc")
        release = collect_build_info(Path(directory), build_file)
        Assertion((release.source, release.version, release.date, release.commit) == ("pypi", "2.1.0", "2026-12-24T00:00:00Z", "abc"), "release info wrong")
        build_file.write_text('{"source": "elsewhere"}', encoding="utf-8")
        Assertion(collect_build_info(Path(directory), build_file).source == "unknown", "invalid build_info accepted")
    Assertion(run_main(["info", "--build"], REPOSITORY)[1].startswith("source: git\n"), "--build output wrong")


def JT_info_schema_contract() -> None:
    """
        --schema prints the shipped schema, and real `check --format json` reports validate against it.

        Returns
        ----------
        None
            Nothing.
    """
    schema: dict[str, Any] = json.loads(REPORT_SCHEMA_FILE.read_text(encoding="utf-8"))
    Assertion.eq(json.loads(run_main(["info", "--schema"], REPOSITORY)[1]), schema, "--schema differs from the shipped file")
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, {"src/main.c": DIRTY_SOURCE})
        for argv in (
                ["check", "--no-log", "-f", "json"], ["check", "--no-log", "--ruleset", "linux", "-f", "json"],
                ["check", "--no-log", "--ci", "-f", "json", "--fix", "--no-backup"],
            ):
            report: Any = json.loads(run_main(argv, root)[1])
            errors: list[str] = schema_errors(schema, report)
            Assertion(not errors, f"{argv}: {errors[:3]}")


def JT_info_rules_by_ruleset() -> None:
    """
        `--rules-count` counts the rules of each qualified set (`by_ruleset`), custom rules under `project`, in JSON,
        `--plain` and the human output; the sets add up to the rules.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, {"src/main.c": DIRTY_SOURCE})
        counts: dict[str, Any] = json.loads(run_main(["info", "--json", "--rules-count"], root)[1])["rules_count"]
        by_ruleset: dict[str, int] = counts["by_ruleset"]
        Assertion({"jccs:epitech", "jccs:linux", "jccs:gnu"} <= set(by_ruleset) and "project" not in by_ruleset, f"sets: {by_ruleset}")
        Assertion.eq(list(by_ruleset), sorted(by_ruleset), "sets not sorted")
        Assertion.eq(sum(by_ruleset.values()), counts["rules"], "sets do not add up to the rules")
        Assertion.eq(run_main(["rule", "--create", "naming", "no_foo"], root)[0], 0, "custom rule not created")
        custom: dict[str, Any] = json.loads(run_main(["info", "--json", "--rules-count"], root)[1])["rules_count"]
        Assertion.eq((custom["by_ruleset"].get("project"), custom["custom"]), (1, 1), "custom rule not counted under project")
        plain: str = run_main(["info", "--plain", "--rules-count"], root)[1]
        Assertion(f"rules_count.by_ruleset.jccs:linux={by_ruleset['jccs:linux']}\n" in plain, plain)
        human: str = run_main(["info", "--rules-count"], root)[1]
        Assertion(f"ruleset jccs:epitech: {by_ruleset['jccs:epitech']}\n" in human and "ruleset project: 1\n" in human, human)


def JT_info_rules_by_package_and_language() -> None:
    """
        `--rules-count` counts the rules of each package (`by_package`: `jccs`, custom rules under `project`) and of
        each language (`by_language`), in JSON, `--plain` and the human output; each adds up to the rules.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, {"src/main.c": DIRTY_SOURCE})
        counts: dict[str, Any] = json.loads(run_main(["info", "--json", "--rules-count"], root)[1])["rules_count"]
        Assertion.eq(counts["by_package"], {"jccs": counts["rules"]}, "vanilla rules not counted under jccs")
        Assertion.eq(set(counts["by_language"]), {"c", "make"}, "languages counted")
        Assertion.eq(counts["by_language"]["make"], counts["by_ruleset"]["jccs:make"], "make rules miscounted")
        Assertion.eq(sum(counts["by_language"].values()), counts["rules"], "languages do not add up to the rules")
        Assertion.eq(run_main(["rule", "--create", "build", "no_todo", "--language", "make"], root)[0], 0, "make rule not created")
        Assertion.eq(run_main(["rule", "--create", "naming", "no_foo"], root)[0], 0, "c rule not created")
        custom: dict[str, Any] = json.loads(run_main(["info", "--json", "--rules-count"], root)[1])["rules_count"]
        Assertion.eq(custom["by_package"], {"jccs": counts["rules"], "project": 2}, "custom rules not counted under project")
        Assertion.eq(list(custom["by_package"]), sorted(custom["by_package"]), "packages not sorted")
        Assertion.eq(custom["by_language"], {"c": counts["by_language"]["c"] + 1, "make": counts["by_language"]["make"] + 1}, "custom rules not counted by language")
        plain: str = run_main(["info", "--plain", "--rules-count"], root)[1]
        Assertion("rules_count.by_package.project=2\n" in plain and f"rules_count.by_language.make={custom['by_language']['make']}\n" in plain, plain)
        human: str = run_main(["info", "--rules-count"], root)[1]
        Assertion("package project: 2\n" in human and f"language c: {custom['by_language']['c']}\n" in human, human)


def JT_info_check_env() -> None:
    """
        --check-env passes here, fails on a missing or wrong dependency, and the pins match pyproject.toml.

        Returns
        ----------
        None
            Nothing.
    """
    code, out, _ = run_main(["--no-color", "info", "--check-env"], NO_PROJECT)
    Assertion(code == 0 and out.rstrip().endswith("Environment: healthy"), "environment not healthy")
    services: Services = Services(sys.stdin, sys.stdout, sys.stderr, {}, REPOSITORY)
    checks = environment_checks(services, dependencies={"jccs-missing-package": "1.0", "jarbin-toolkit-error": "0.0.1"})
    failed: set[str] = {check.name for check in checks if check.status == STATUS_FAIL}
    Assertion.eq(failed, {"jccs-missing-package", "jarbin-toolkit-error"}, "dependency problems not reported")
    project: dict[str, Any] = tomllib.loads((REPOSITORY / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    pins: dict[str, str] = dict(item.split("==") for item in project["dependencies"])
    Assertion.eq(pins, RUNTIME_DEPENDENCIES, "RUNTIME_DEPENDENCIES differs from pyproject.toml")
    Assertion.eq(project["authors"][0]["email"], "nathan.amaraggi@epitech.eu", "contact differs from pyproject.toml")


def JT_info_startup() -> None:
    """
        `info` never imports the engine, and --plain never imports the styling library (plan 01, P8).

        Returns
        ----------
        None
            Nothing.
    """
    script: str = (
        "import io, sys; sys.path.insert(0, sys.argv[1]);"
        "from sources.application import main; from sources.services import Services;"
        "main(['info', '--plain'], Services(io.StringIO(), io.StringIO(), io.StringIO(), {}, __import__('pathlib').Path(sys.argv[1])));"
        "print(any(name.startswith('sources.engine') for name in sys.modules), 'jarbin_toolkit_console' in sys.modules)"
    )
    completed = subprocess.run([sys.executable, "-I", "-c", script, str(REPOSITORY)], capture_output=True, text=True, timeout=60, check=False)
    Assertion.eq(completed.stdout.strip(), "False False", f"info imported too much: {completed.stdout}{completed.stderr[-300:]}")


def _addon_project(directory: str, enable: str) -> Path:
    """
        A project (git marker) whose `.JCCS/jccs.ini` enables some addons.

        Parameters
        ----------
        directory : str
            Temporary directory.
        enable : str
            Value of `[addons] enable`.

        Returns
        ----------
        Path
            The project root.
    """
    root: Path = Path(directory).resolve()
    (root / ".git").mkdir()
    (root / ".JCCS").mkdir()
    (root / ".JCCS" / "jccs.ini").write_text(f"[jccs]\nversion = 3\n\n[addons]\nenable = {enable}\n", encoding="utf-8")
    return root


def JT_info_addons() -> None:
    """
        `info --addons` prints one aligned `name version state api` line per installed or enabled addon (plan 18,
        section 11.5), a single line without addon; `--json` and `--plain` give the same rows; the summary gains an
        Addons row and `info --json` an `addons` key only when an addon is installed or enabled.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory, addon_sandbox() as sandbox:
        root: Path = _addon_project(directory, "alpha, ghost")
        Assertion.eq(run_with_addons(["info", "--addons"], NO_PROJECT, {}, ()), (0, "No addon installed.\n", ""), "none")
        Assertion.eq(json.loads(run_with_addons(["info", "--addons", "--json"], NO_PROJECT, {}, ())[1]), {"schema_version": INFO_SCHEMA_VERSION, "addons": []}, "none json")
        Assertion("addons" not in json.loads(run_with_addons(["info", "--json"], NO_PROJECT, {}, ())[1]), "vanilla summary gained addons")
        candidates = sandbox.candidates(sandbox.fake("alpha", "1.2.0"), sandbox.minimal("broken", "0.1.0", api="2"), sandbox.minimal("spare", "10.0.0"))
        code, out, err = run_with_addons(["info", "--addons"], root, {}, candidates)
        Assertion.eq((code, err), (0, ""), "exit code")
        Assertion.eq(out.splitlines(), [
            "alpha   1.2.0   enabled    api 1",
            "broken  0.1.0   invalid    api 2",
            "ghost   -       missing    api -",
            "spare   10.0.0  available  api 1",
        ], "rows")
        rows: list[dict[str, Any]] = json.loads(run_with_addons(["info", "--addons", "--json"], root, {}, candidates)[1])["addons"]
        Assertion.eq(rows[0], {"name": "alpha", "version": "1.2.0", "state": "enabled", "api": "1"}, "json row")
        Assertion.eq((rows[2]["version"], rows[2]["api"]), (None, None), "missing row")
        plain: list[str] = run_with_addons(["info", "--addons", "--plain"], root, {}, candidates)[1].splitlines()
        Assertion.eq(plain[:3], ["addons.alpha.version=1.2.0", "addons.alpha.state=enabled", "addons.alpha.api=1"], "plain")
        summary: dict[str, Any] = json.loads(run_with_addons(["info", "--json"], root, {}, candidates)[1])
        Assertion.eq((list(summary)[-1], summary["addons"]), ("addons", rows), "summary key")
        text: str = run_with_addons(["--no-color", "info"], root, {}, candidates)[1]
        Assertion(text.rstrip().endswith("Addons:  alpha 1.2.0 (enabled), broken 0.1.0 (invalid), ghost - (missing), spare 10.0.0 (available)"), f"summary row: {text}")
        states: list[str] = [row["state"] for row in json.loads(run_with_addons(["--no-addons", "info", "--addons", "--json"], root, {}, candidates)[1])["addons"]]
        Assertion.eq(states, ["disabled"] * 4, "--no-addons")
        Assertion.eq(run_with_addons(["info", "--addons", "--version"], root, {}, candidates)[0], 2, "--addons with another query")


def JT_info_check_env_addons() -> None:
    """
        `info --check-env` adds one `addon.<name>` line per installed or enabled addon: `ok`, `invalid` or `missing`
        (exit 4), `disabled` with addons off; without addon nothing is added.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory, addon_sandbox() as sandbox:
        root: Path = _addon_project(directory, "alpha, ghost")
        vanilla: list[str] = run_with_addons(["info", "--check-env", "--plain"], NO_PROJECT, {}, ())[1].splitlines()
        Assertion(not any(line.startswith("check_env.addon.") for line in vanilla), "vanilla addon line")
        candidates = sandbox.candidates(sandbox.fake("alpha", "1.2.0"), sandbox.minimal("broken", "0.1.0", api="2"))
        code, out, _ = run_with_addons(["info", "--check-env", "--plain"], root, {}, candidates)
        lines: list[str] = [line for line in out.splitlines() if line.startswith("check_env.addon.")]
        Assertion.eq(code, int(ExitCode.ENVIRONMENT), "exit code")
        Assertion.eq(lines[0], "check_env.addon.alpha=ok 1.2.0 (enabled)", "ok line")
        Assertion(lines[1].startswith("check_env.addon.broken=invalid jccs-broken 0.1.0 targets API 2"), f"invalid line: {lines[1]}")
        Assertion.eq(lines[2], f"check_env.addon.ghost=missing not installed; install it with: {install_command('ghost')}", "missing line")
        Assertion(out.rstrip().endswith("check_env.healthy=false"), "healthy")
        text: str = run_with_addons(["--no-color", "info", "--check-env"], root, {}, candidates)[1]
        Assertion("  missing  addon.ghost" in text and "  ok       addon.alpha" in text, f"text: {text}")
        checks: list[dict[str, str]] = json.loads(run_with_addons(["info", "--check-env", "--json"], root, {}, candidates)[1])["check_env"]["checks"]
        Assertion.eq([check["status"] for check in checks if check["name"].startswith("addon.")], ["ok", "invalid", "missing"], "json")
        code, out, _ = run_with_addons(["--no-addons", "info", "--check-env", "--plain"], root, {}, sandbox.candidates(sandbox.fake("solo")))
        Assertion("check_env.addon.solo=disabled 1.2.0 (addons are disabled)" in out.splitlines(), f"disabled: {out}")


def JT_info_cache_key() -> None:
    """
        `info --cache-key` prints 32 hexadecimal characters; a copy of the project in another folder has the same key
        and is served from the result cache it carries; a change of `.JCCS/jccs.ini` or of a custom rule file changes
        the key; `--json` gives `{schema_version, cache_key}`.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        (Path(directory) / "first").mkdir()
        first: Path = _project(str(Path(directory) / "first"), {"src/main.c": DIRTY_SOURCE, ".JCCS/jccs.ini": "[jccs]\nfail_on = major\n"})
        code, out, _ = run_main(["info", "--cache-key"], first)
        key: str = out.strip()
        Assertion(code == 0 and len(key) == 32 and all(character in "0123456789abcdef" for character in key), f"key: {out}")
        run_main(["check", "--no-log", "--no-history", "-s"], first)
        second: Path = Path(directory) / "second"
        shutil.copytree(first, second)
        Assertion.eq(run_main(["info", "--cache-key"], second)[1].strip(), key, "key of a copied project")
        _, out, _ = run_main(["check", "--no-log", "--no-history", "-f", "json"], second)
        files: dict[str, Any] = json.loads(out)["summary"]["files"]
        Assertion(files["cache_hits"] == files["scanned"] > 0, f"copied project not served from the cache: {files}")
        Assertion.eq(json.loads(run_main(["info", "--cache-key", "--json"], second)[1]), {"schema_version": INFO_SCHEMA_VERSION, "cache_key": key}, "--json")
        (second / ".JCCS" / "jccs.ini").write_text("[jccs]\nfail_on = minor\n", encoding="utf-8")
        changed: str = run_main(["info", "--cache-key"], second)[1].strip()
        Assertion(changed != key, "configuration change kept the key")
        (second / ".JCCS" / "rules" / "custom").mkdir(parents=True)
        (second / ".JCCS" / "rules" / "custom" / "x.ini").write_text("; rule\n", encoding="utf-8")
        Assertion(run_main(["info", "--cache-key"], second)[1].strip() != changed, "custom rule kept the key")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the `info` subcommand.
JTT_JCCS_APPLICATION_Info: JarTest = JarTest()
JTT_JCCS_APPLICATION_Info.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_Info.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_Info))
