import json
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.constants import (
    PROGRAM_AUTHOR,
    PROGRAM_CONTACT,
    PROGRAM_VERSION,
    REPORT_SCHEMA_FILE,
    RUNTIME_DEPENDENCIES,
    STATUS_FAIL,
)
from sources.subcommands.info.handler import environment_checks, render_plain
from sources.services import Services
from sources.utils.build_info import collect_build_info, write_build_info
from sources.utils.schema import schema_errors
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Check import DIRTY_SOURCE, _project
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Entry import run_main
from tests.JT.helpers import suite_exit_code


# Root of the repository.
REPOSITORY: Path = Path(__file__).resolve().parents[3]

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
    full: dict[str, Any] = json.loads(run_main(["info", "--json"], REPOSITORY)[1])
    expected: list[str] = ["schema_version", "name", "url", "version", "author", "contact", "build", "rules_count", "config_path", "license", "report_schema_versions"]
    Assertion(list(full) == expected and full["report_schema_versions"] == [2], "full JSON keys wrong")
    Assertion.eq(json.loads(run_main(["info", "--json", "--version"], REPOSITORY)[1]), {"schema_version": 1, "version": PROGRAM_VERSION}, "--json --version")
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, {"src/main.c": DIRTY_SOURCE})
        counts: dict[str, int] = json.loads(run_main(["info", "--json", "--rules-count"], root)[1])["rules_count"]
    Assertion(counts["rules"] == counts["builtin"] + counts["custom"] and counts["fixable_checks"] > 0, "rule counts inconsistent")
    plain: list[str] = run_main(["info", "--plain"], REPOSITORY)[1].splitlines()
    Assertion(plain[0] == "schema_version=1" and all("=" in line for line in plain) and "build.runtime.python=" in "\n".join(plain), "--plain records wrong")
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
        (root / ".JCCS/.jccs.ini").write_text("[jccs]\nfail_onn = minor\n", encoding="utf-8")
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


def JT_info_check_env() -> None:
    """
        --check-env passes here, fails on a missing or wrong dependency, and the pins match pyproject.toml.

        Returns
        ----------
        None
            Nothing.
    """
    code, out, _ = run_main(["--no-color", "info", "--check-env"], REPOSITORY)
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


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the `info` subcommand.
JTT_JCCS_APPLICATION_Info: JarTest = JarTest()
JTT_JCCS_APPLICATION_Info.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_Info.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_Info))
