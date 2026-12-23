import dataclasses
import hashlib
import io
import json
import sqlite3
import tempfile
import xml.etree.ElementTree as ElementTree
from html.parser import HTMLParser
from pathlib import Path

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.constants import HISTORY_FILE_NAME, JSONL_SCHEMA_VERSION, MARKDOWN_MAX_ROWS
from sources.application import main
from sources.diagnostics.fingerprint import assign_fingerprints, compute_fingerprint, normalize_line_text
from sources.diagnostics.model import Diagnostic, Location
from sources.enums import Detection, FixApplicability, ReportFormat, SeverityLevel
from sources.errors.usage import UsageError
from sources.outputs.github.renderer import escape_data, escape_property
from sources.outputs.json.renderer import JSON_SCHEMA_VERSION
from sources.outputs.markdown.renderer import cell
from sources.outputs.registry import parse_report_target
from sources.services import Services
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Check import CLEAN_SOURCE, DIRTY_SOURCE, HEADER, _project
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Entry import run_main
from tests.JT.helpers import suite_exit_code


def JT_formats_fingerprint() -> None:
    """
        Fingerprints ignore line numbers and whitespace, and tell identical findings apart by occurrence.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(normalize_line_text("  int   x =\t1;  "), "int x = 1;", "line text not normalised")
    first: str = compute_fingerprint("a/b", "src/a.c", "goto end;", 0)
    Assertion(len(first) == 32 and first != compute_fingerprint("a/b", "src/a.c", "goto end;", 1), "occurrence ignored")
    lines: dict[int, str] = {3: "    goto end;", 9: "goto   end;", 12: "return 0;"}
    items: list[Diagnostic] = [
        Diagnostic("a/b", None, "C-X", SeverityLevel.MAJOR, "m", Location("src/a.c", line, 1)) for line in (3, 9, 12)
    ]
    assigned = assign_fingerprints(items, lambda path, line: lines.get(line, ""))
    Assertion(assigned[0].fingerprint == first and assigned[1].fingerprint != first, "identical lines not told apart")
    moved = assign_fingerprints([dataclasses.replace(items[2], location=Location("src/a.c", 40, 1))], lambda path, line: "return 0;")
    Assertion.eq(moved[0].fingerprint, assigned[2].fingerprint, "fingerprint depends on the line number")


def JT_formats_fingerprint_single_pass() -> None:
    """
        `assign_fingerprints` gives the fingerprints of a direct computation (sha256 of rule, path, normalised line
        and occurrence), keeps the order and every other field, reads each (path, line) once, and counts occurrences
        per (rule, path, text) across lines.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(compute_fingerprint("a/b", "src/a.c", "goto end;", 0), "49dfd4503fa7075474676b246b996781", "known fingerprint changed")
    lines: dict[tuple[str, int], str] = {
        ("src/a.c", 3): "    goto end;", ("src/a.c", 9): "goto\tend;  ", ("src/a.c", 12): "return 0;", ("src/b.c", 3): "goto end;", ("src/b.c", 5): "",
    }
    reads: list[tuple[str, int]] = []

    def line_text(path: str, line: int) -> str:
        """
            Text of a line, recording each read.

            Parameters
            ----------
            path : str
                File.
            line : int
                1-based line.

            Returns
            ----------
            str
                The raw line.
        """
        reads.append((path, line))
        return lines[(path, line)]

    full: Diagnostic = Diagnostic(
        "a/b", "c", "C-X", SeverityLevel.MINOR, "full", Location("src/a.c", 12, 4, 12, 9), Detection.HEURISTIC, True,
        {"value": 3}, FixApplicability.SAFE, "demo:fix", ("tag",), "old",
    )
    items: list[Diagnostic] = [
        Diagnostic("a/b", None, "C-X", SeverityLevel.MAJOR, "m", Location("src/a.c", 3, 1)),
        Diagnostic("a/b", None, "C-X", SeverityLevel.MAJOR, "m", Location("src/a.c", 3, 7)),
        Diagnostic("c/d", None, "C-Y", SeverityLevel.MAJOR, "m", Location("src/a.c", 3, 1)),
        Diagnostic("a/b", None, "C-X", SeverityLevel.MAJOR, "m", Location("src/a.c", 9, 1)),
        full,
        Diagnostic("a/b", None, "C-X", SeverityLevel.MAJOR, "m", Location("src/b.c", 3, 1)),
        Diagnostic("a/b", None, "C-X", SeverityLevel.MAJOR, "m", Location("src/b.c", 5, 1)),
        Diagnostic("a/b", None, "C-X", SeverityLevel.MAJOR, "m", Location("src/b.c", 5, 2)),
    ]
    seen: dict[tuple[str, str, str], int] = {}
    expected: list[str] = []
    for item in items:
        triple: tuple[str, str, str] = (item.rule_id, item.location.path, " ".join(lines[(item.location.path, item.location.line)].split()))
        occurrence: int = seen.get(triple, 0)
        seen[triple] = occurrence + 1
        expected.append(hashlib.sha256("\0".join((*triple, str(occurrence))).encode("utf-8")).hexdigest()[:32])
    assigned = assign_fingerprints(iter(items), line_text)
    Assertion.eq([item.fingerprint for item in assigned], expected, "fingerprints differ from the direct computation")
    Assertion.eq(list(assigned), items, "order or fields changed")
    Assertion.eq(assigned[4], dataclasses.replace(full, fingerprint=expected[4]), "fields of a full diagnostic changed")
    Assertion.eq(
        (assigned[4].data, assigned[4].fix, assigned[4].fix_kind, assigned[4].tags, assigned[4].review, assigned[4].detection),
        (full.data, full.fix, full.fix_kind, full.tags, full.review, full.detection), "fields not copied",
    )
    Assertion.eq(sorted(reads), sorted(set(reads)), "a line was read twice")
    Assertion.eq(len(set(expected)), len(expected), "fingerprints collide")
    Assertion.eq(assigned[3].fingerprint, compute_fingerprint("a/b", "src/a.c", "goto end;", 2), "occurrence not counted across lines")
    Assertion.eq(assigned[7].fingerprint, compute_fingerprint("a/b", "src/b.c", "", 1), "occurrence on an empty line")
    Assertion.eq(assign_fingerprints([], line_text), (), "empty input")
    Assertion(all(after.message is before.message and after.data is before.data and after.suppressed is before.suppressed
                  for after, before in zip(assigned, items)), "message, data or suppression built again (plan 36, POLISH-02)")


def JT_formats_streamed_documents() -> None:
    """
        Plan 38 MEM-04: `stream_document` writes the bytes of `json.dumps(indent=2, ensure_ascii=False)` with the items
        in place of the marker, at any depth and for an empty array; the streamed JSON, SARIF and JSON Lines reports
        of a project are well formed and their JSON documents keep that exact layout, written in several pieces; the
        compact form embedded in the HTML report too.

        Returns
        ----------
        None
            Nothing.
    """
    from sources.outputs.stream import STREAM_MARKER, collect, stream_document

    items: list[object] = [{"a": 1, "b": ["x", "é\n"]}, 2, [], {}]
    for document, path in (({"k": STREAM_MARKER, "z": 0}, ("k",)), ({"runs": [{"r": {"results": STREAM_MARKER}}]}, ("runs", 0, "r", "results"))):
        for values in (items, []):
            expected: object = json.loads(json.dumps(document))
            target: object = expected
            for key in path[:-1]:
                target = target[key]  # type: ignore[index]
            target[path[-1]] = values  # type: ignore[index]
            Assertion.eq(collect(lambda write, document=document, values=values: stream_document(document, values, write)),
                         json.dumps(expected, indent=2, ensure_ascii=False), f"{path} {values}")
            Assertion.eq(collect(lambda write, document=document, values=values: stream_document(document, values, write, indent=None)),
                         json.dumps(expected, ensure_ascii=False), f"compact {path} {values}")
    with tempfile.TemporaryDirectory() as directory:
        root: Path = _project(directory, {"a.c": DIRTY_SOURCE, "b.c": DIRTY_SOURCE})
        for report_format in ("json", "sarif"):
            pieces: list[str] = []
            out: io.StringIO = io.StringIO()
            out.write = lambda text, pieces=pieces: pieces.append(text) or len(text)  # type: ignore[method-assign]
            main(["check", "--no-color", "--no-log", "--no-history", "--ci", "-f", report_format], Services(io.StringIO(), out, io.StringIO(), {}, root, addon_candidates=()))
            text: str = "".join(pieces)
            Assertion(len(pieces) > 3, f"{report_format} written in one piece")
            Assertion.eq(text, json.dumps(json.loads(text), indent=2, ensure_ascii=False) + "\n", f"{report_format} layout")
        run_main(["check", "--no-color", "--no-log", "--no-history", "--ci", "-s", "--report", f"html:{root / 'r.html'}"], root)
        page: str = (root / "r.html").read_text(encoding="utf-8")
        data: str = page.split('<script type="application/json" id="jccs-report">', 1)[1].split("</script>", 1)[0]
        plain: str = data.replace("\\u003c", "<").replace("\\u003e", ">").replace("\\u0026", "&")
        Assertion(json.loads(plain)["diagnostics"] and json.dumps(json.loads(plain), ensure_ascii=False) == plain, "html embedded report")
        code, out_text, _ = run_main(["check", "--no-color", "--no-log", "--no-history", "--ci", "-f", "jsonl"], root)
        lines: list[str] = out_text.splitlines()
        Assertion(all(json.loads(line) for line in lines) and json.loads(lines[0])["kind"] == "run" and json.loads(lines[-1])["kind"] == "summary", "jsonl")


def JT_formats_report_targets() -> None:
    """
        `--report [FORMAT:]PATH`: explicit prefix, extension inference, and refusals.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(parse_report_target("out/r.sarif").format, ReportFormat.SARIF, ".sarif not inferred")
    Assertion.eq(parse_report_target("r.xml").format, ReportFormat.JUNIT, ".xml not inferred")
    Assertion.eq(parse_report_target("r.HTML").format, ReportFormat.HTML, "extension case not ignored")
    target = parse_report_target("github:annotations.log")
    Assertion(target.format is ReportFormat.GITHUB and target.path == "annotations.log", "prefix not parsed")
    Assertion.eq(parse_report_target("./dir:x/r.json").path, "./dir:x/r.json", "explicit path with a colon")
    try:
        parse_report_target("dir:x/r.json")
        Assertion(False, "an unknown prefix was taken as a path (plan 37, HARDEN-13)")
    except UsageError:
        pass
    for raw in ("r.pdf", "json:", "-"):
        try:
            parse_report_target(raw)
        except UsageError:
            continue
        Assertion(False, f"'{raw}' accepted")


def JT_formats_github_escaping() -> None:
    """
        Workflow commands escape hostile messages and properties.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(escape_data("100%\r\n::x"), "100%25%0D%0A::x", "message not escaped")
    Assertion.eq(escape_property("a:b,c%\n"), "a%3Ab%2Cc%25%0A", "property not escaped")


def JT_formats_outputs() -> None:
    """
        junit, sarif and github reports of a project with findings are valid and consistent.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, {"src/main.c": DIRTY_SOURCE, "src/ok.c": CLEAN_SOURCE})
        code, out, _ = run_main(["check", "--no-log", "--ci", "-f", "junit"], root)
        suites = ElementTree.fromstring(out.split("\n", 1)[1])
        Assertion(code == 84 and suites.get("failures") == "2", "junit failures wrong")
        names = {suite.get("name"): suite for suite in suites}
        clean = names["src/ok.c"]
        Assertion(clean.get("failures") == "0" and clean.find("testcase/failure") is None, "clean file has a failing case")
        clean_cases = clean.findall("testcase")
        Assertion(len(clean_cases) > 0 and (all(case.get("name") == "clean" for case in clean_cases) or clean.find("testcase/system-out") is not None), "clean file without passing case")
        code, out, _ = run_main(["check", "--no-log", "--ci", "-f", "sarif"], root)
        run = json.loads(out)["runs"][0]
        rule_ids = [rule["id"] for rule in run["tool"]["driver"]["rules"]]
        Assertion(code == 84 and rule_ids == sorted(rule_ids), "sarif rules not sorted")
        result = next(item for item in run["results"] if item["ruleId"].endswith("goto"))
        Assertion(
            result["level"] == "error" and result["locations"][0]["physicalLocation"]["region"]["startLine"] == 10
            and len(result["partialFingerprints"]["jccs/v1"]) == 32 and rule_ids[result["ruleIndex"]] == result["ruleId"],
            "sarif result wrong",
        )
        code, out, _ = run_main(["check", "--no-log", "--ci", "-f", "github"], root)
        lines = out.splitlines()
        Assertion(code == 84 and lines[0].startswith("::error file=src/main.c,line=10,col=5"), "github annotation wrong")
        Assertion(lines[-1].startswith("jccs: 2 finding(s)"), "github summary missing")
        _, out, _ = run_main(["check", "--no-log", "--ci", "-f", "github", "--summary-only"], root)
        Assertion(len(out.splitlines()) == 1, "--summary-only kept annotations")
        _, first, _ = run_main(["check", "--no-log", "--ci", "-f", "sarif"], root)
        _, second, _ = run_main(["check", "--no-log", "--ci", "-f", "sarif"], root)
        Assertion(first == second, "sarif not deterministic under --ci")


def JT_formats_report_artifacts() -> None:
    """
        `--report` writes every artifact even when silent, and refuses two writers on one destination (K9).

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as reports:
        root = _project(directory, {"src/main.c": DIRTY_SOURCE})
        out_dir = Path(reports)
        argv = ["check", "--no-log", "--extreme-silent"]
        for name in ("r.html", "r.json", "r.xml", "r.sarif", "r.txt"):
            argv += ["--report", str(out_dir / name)]
        argv += ["--report", f"github:{out_dir / 'gh.log'}"]
        code, out, _ = run_main(argv, root)
        Assertion(code == 84 and out == "", "silent run printed something")
        Assertion(json.loads((out_dir / "r.json").read_text(encoding="utf-8"))["summary"]["diagnostics"]["total"] == 2, "json artifact wrong")
        ElementTree.parse(out_dir / "r.xml")
        Assertion("[C-C3]" in (out_dir / "r.txt").read_text(encoding="utf-8"), "text artifact wrong")
        Assertion((out_dir / "gh.log").read_text(encoding="utf-8").startswith("::"), "github artifact wrong")
        page: str = (out_dir / "r.html").read_text(encoding="utf-8")
        HTMLParser().feed(page)
        Assertion('id="jccs-report"' in page and "goto" in page and "http" not in page.split("<main>")[0], "html artifact wrong")
        code, _, err = run_main(["check", "--no-log", "-o", "a.json", "--report", "json:a.json"], root)
        Assertion(code == 2 and "same destination" in err, "K9 not enforced with --output")
        Assertion.eq(run_main(["check", "--no-log", "--report", "json:-"], root)[0], 2, "K9 not enforced with stdout")
        code, out, _ = run_main(["check", "--no-log", "-o", str(out_dir / "main.txt"), "--report", "json:-"], root)
        Assertion(code == 84 and json.loads(out)["schema_version"] == JSON_SCHEMA_VERSION, "--report - not written to a free stdout")
        Assertion.eq(run_main(["check", "--no-log", "--report", "r.pdf"], root)[0], 2, "unknown extension accepted")


def JT_formats_html_page() -> None:
    """
        The HTML report is one self-contained page: no external resource, one item per diagnostic grouped by file in
        dropdowns, filters, source excerpts, escaped project text, and no item list with --summary-only.

        Returns
        ----------
        None
            Nothing.
    """
    hostile: str = DIRTY_SOURCE.replace("    return 0; \n", "    return 0; // <script>alert(1)</script> & \"x\"\n")
    with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as reports:
        root = _project(directory, {"src/main.c": hostile, "src/other.c": CLEAN_SOURCE})
        target: Path = Path(reports) / "r.html"
        Assertion.eq(run_main(["check", "--no-log", "-s", "--report", f"html:{target}", "--report", f"json:{Path(reports) / 'r.json'}"], root)[0], 84, "run failed")
        page: str = target.read_text(encoding="utf-8")
        HTMLParser().feed(page)
        total: int = len(json.loads((Path(reports) / "r.json").read_text(encoding="utf-8"))["diagnostics"])
        Assertion.eq(page.count('<article class="item"'), total, "one item per diagnostic")
        Assertion('<details class="group" open><summary><span class="group-name">src/main.c</span>' in page, "items not grouped by file")
        for part in ('class="badge failed"', 'id="filters"', 'name="search"', 'name="severity"', 'name="group"', 'id="rules-table"', 'class="code mono"', 'id="jccs-report"'):
            Assertion(part in page, f"html page lacks {part}")
        Assertion("<script>alert" not in page and "&lt;script&gt;alert(1)&lt;/script&gt;" in page, "project text not escaped")
        Assertion(page.count("<script") == 2 and "<link" not in page and " src=" not in page and "http" not in page.split("<main>")[0], "page loads external resources")
        Assertion.eq(run_main(["check", "--no-log", "-s", "--summary-only", "--report", f"html:{target}"], root)[0], 84, "summary-only run failed")
        Assertion('id="items"' not in target.read_text(encoding="utf-8"), "--summary-only kept the item list")


def _run_with_history(argv: list[str], root: Path, history: Path) -> tuple[int, str]:
    """
        Run `jccs` with a global directory (the history) and in-memory streams.

        Parameters
        ----------
        argv : list[str]
            Arguments.
        root : Path
            Working directory.
        history : Path
            Global directory (`JCCS_GLOBAL_DIR`).

        Returns
        ----------
        tuple[int, str]
            Exit code and stderr.
    """
    stderr: io.StringIO = io.StringIO()
    services: Services = Services(io.StringIO(), io.StringIO(), stderr, {"JCCS_GLOBAL_DIR": str(history)}, root, addon_candidates=())
    return main(argv, services), stderr.getvalue()


def JT_formats_html_history() -> None:
    """
        The HTML report gets a History section (plan 36, POLISH-07) once the project has two recorded full runs: an SVG
        line per severity and one for the score, a point per run with a hover title, a line per top rule over the runs
        that recorded their rules (POLISH-10), else a bar per top rule of this run, no script; without history
        (`--no-history`, one run, `--ci` without `JCCS_GLOBAL_DIR`) there is none.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as reports:
        root = _project(directory, {"src/main.c": DIRTY_SOURCE})
        history: Path = Path(reports) / "global"
        target: Path = Path(reports) / "r.html"
        flags: list[str] = ["check", "--no-log", "--no-cache", "-s"]
        _run_with_history(flags, root, history)
        _run_with_history([*flags, "--report", f"html:{target}"], root, history)
        Assertion('id="history-title"' not in target.read_text(encoding="utf-8"), "history with one recorded run")
        _run_with_history([*flags, "--report", f"html:{target}"], root, history)
        page: str = target.read_text(encoding="utf-8")
        HTMLParser().feed(page)
        section: str = page[page.index('id="history-title"'):page.index("</section>", page.index('id="history-title"'))]
        rules: int = section.count('<polyline class="line rule-')
        Assertion.eq(section.count("<polyline") - rules, 5, "a line per severity and one for the score")
        Assertion(0 < rules <= 5 and section.count('<circle class="rule-0"') == 2 and "<rect" not in section, f"rule trend lines: {rules}")
        Assertion.eq(section.count('<circle class="score"'), 2, "a score point per recorded run")
        Assertion("<title>run #1, " in section and "rules over time" in section and '<li class="rule-0">C-' in section and "<script" not in section, f"section: {section[:300]}")
        connection = sqlite3.connect(history / HISTORY_FILE_NAME)
        connection.execute("UPDATE runs SET rules = ''")
        connection.commit()
        connection.close()
        _run_with_history([*flags, "--report", f"html:{target}"], root, history)
        page = target.read_text(encoding="utf-8")
        section = page[page.index('id="history-title"'):page.index("</section>", page.index('id="history-title"'))]
        Assertion("rules over time" not in section and "Top " in section and "<rect" in section, "bar chart when fewer than two runs recorded their rules")
        _run_with_history([*flags, "--no-history", "--report", f"html:{target}"], root, history)
        Assertion('id="history-title"' not in target.read_text(encoding="utf-8"), "history with --no-history")
        Assertion.eq(run_main([*flags, "--ci", "--report", f"html:{target}"], root)[0], 84, "ci run")
        Assertion('id="history-title"' not in target.read_text(encoding="utf-8"), "history under --ci without JCCS_GLOBAL_DIR")


def JT_formats_ci_github_actions() -> None:
    """
        `--ci` selects the github format under GitHub Actions, unless --format is given.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, {"src/main.c": DIRTY_SOURCE})
        for argv, expected in ((["check", "--no-log", "--ci"], "::"), (["check", "--no-log", "--ci", "-f", "text"], "src/main.c:")):
            stdout: io.StringIO = io.StringIO()
            main(argv, Services(io.StringIO(), stdout, io.StringIO(), {"GITHUB_ACTIONS": "true"}, root))
            Assertion(stdout.getvalue().startswith(expected), f"{argv} under GitHub Actions")
        Assertion(run_main(["check", "--no-log", "--ci"], root)[1].startswith("src/main.c:"), "github selected outside GitHub Actions")


def JT_formats_rulesets() -> None:
    """
        Reports name the sets of the run (plan 22, section 7.1): the text header `Rulesets: c=linux` only for a
        non-default set, JSON v2 with `run.rulesets` and qualified rule IDs, SARIF `properties.ruleset`, JUnit
        `ruleset.c` properties, and the HTML header with a ruleset filter when the items come from several sets.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as reports:
        root = _project(directory, {"src/main.c": DIRTY_SOURCE})
        code, out, _ = run_main(["check", "--no-log"], root)
        Assertion(code == 84 and "Rulesets:" not in out, "header shown for the default set")
        code, out, _ = run_main(["check", "--no-log", "--ruleset", "linux"], root)
        Assertion(code == 84 and out.startswith("Rulesets: c=linux\n\n") and "[CLINUX-G1]" in out and "[C-" not in out, out)
        Assertion.eq(run_main(["check", "--no-log", "-s", "--ruleset", "c=linux"], root)[1].splitlines()[0], "Rulesets: c=linux", "header at -s")
        code, out, _ = run_main(["check", "--no-log", "--super-silent", "--ruleset", "linux"], root)
        Assertion(code == 84 and out.startswith("Result: FAILED") and "Rulesets:" not in out, f"header at --super-silent: {out}")
        document: dict = json.loads(run_main(["check", "--no-log", "-f", "json"], root)[1])
        Assertion.eq((document["schema_version"], document["run"]["rulesets"]), (JSON_SCHEMA_VERSION, {"c": "jccs:epitech", "make": "jccs:make"}), "default json run")
        Assertion("jccs:epitech/control_structures/goto" in {item["rule"] for item in document["diagnostics"]}, "rule ID not qualified")
        Assertion("jccs:epitech/control_structures/goto" in document["summary"]["by_rule"], "by_rule not qualified")
        argv: list[str] = ["check", "--no-log", "--ruleset", "linux", "--only", "CLINUX-G1", "--only", "C-C3"]
        document = json.loads(run_main([*argv, "-f", "json"], root)[1])
        Assertion.eq(document["run"]["rulesets"], {"c": "jccs:linux"}, "linux json run")
        Assertion.eq(sorted(item["rule"] for item in document["diagnostics"]),
                     ["jccs:epitech/control_structures/goto", "jccs:linux/global_scope/trailing_whitespace"], "json rules")
        run = json.loads(run_main([*argv, "-f", "sarif"], root)[1])["runs"][0]
        sets = {rule["id"]: rule["properties"]["ruleset"] for rule in run["tool"]["driver"]["rules"]}
        Assertion.eq(sets, {"jccs:epitech/control_structures/goto": "jccs:epitech", "jccs:linux/global_scope/trailing_whitespace": "jccs:linux"}, "sarif sets")
        Assertion.eq(run["properties"]["rulesets"], {"c": "jccs:linux"}, "sarif run sets")
        suites = ElementTree.fromstring(run_main([*argv, "-f", "junit"], root)[1].split("\n", 1)[1])
        Assertion(all(suite.find("properties/property[@name='ruleset.c']").get("value") == "jccs:linux" for suite in suites), "junit property")
        page_path: Path = Path(reports) / "r.html"
        run_main([*argv, "-s", "--report", f"html:{page_path}"], root)
        page: str = page_path.read_text(encoding="utf-8")
        HTMLParser().feed(page)
        Assertion('<span class="rulesets">rulesets c: jccs:linux</span>' in page, "html header without the set")
        Assertion('<select name="ruleset"><option value="">Every ruleset</option><option value="jccs:epitech">' in page, "html ruleset filter")
        Assertion('data-ruleset="jccs:linux"' in page and 'data-ruleset="jccs:epitech"' in page, "html items without their set")
        run_main(["check", "--no-log", "-s", "--ruleset", "linux", "--report", f"html:{page_path}"], root)
        Assertion('name="ruleset"' not in page_path.read_text(encoding="utf-8"), "ruleset filter with one set")


def JT_formats_codeclimate() -> None:
    """
        `-f codeclimate`: a JSON array of GitLab Code Quality issues (description, check_name, fingerprint, severity,
        location.path, location.lines.begin), fatal and major mapped to blocker and major, minor to minor; review
        items only with `--min-severity info`; empty with `--summary-only`; `--report codeclimate:PATH` writes it.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, {"src/main.c": DIRTY_SOURCE, "src/ok.c": CLEAN_SOURCE})
        code, out, _ = run_main(["check", "--no-log", "--ci", "-f", "codeclimate"], root)
        issues = json.loads(out)
        Assertion(code == 84 and isinstance(issues, list) and len(issues) == 2, f"issues: {out}")
        for item in issues:
            Assertion({"description", "check_name", "fingerprint", "severity", "location"} <= set(item), f"keys: {item}")
            Assertion(item["location"]["path"] == "src/main.c" and item["location"]["lines"]["begin"] >= 1, f"location: {item}")
            Assertion(len(item["fingerprint"]) == 32 and item["description"].startswith("C-"), f"fingerprint and description: {item}")
        Assertion.eq(sorted(item["severity"] for item in issues), ["major", "minor"], "severities")
        _, out, _ = run_main(["check", "--no-log", "--ci", "-f", "codeclimate", "--min-severity", "info"], root)
        Assertion(len(json.loads(out)) > 2 and "info" in {item["severity"] for item in json.loads(out)}, "review items with --min-severity info")
        _, out, _ = run_main(["check", "--no-log", "--ci", "-f", "codeclimate", "--summary-only"], root)
        Assertion.eq(json.loads(out), [], "--summary-only")
        code, _, _ = run_main(["check", "--no-log", "--ci", "-s", "--report", "codeclimate:gl-code-quality.json"], root)
        Assertion(code == 84 and len(json.loads((root / "gl-code-quality.json").read_text(encoding="utf-8"))) == 2, "--report codeclimate:PATH")


def JT_formats_checkstyle() -> None:
    """
        `-f checkstyle`: well-formed Checkstyle XML, one `file` per path and one `error` per finding (major `error`,
        minor `warning`, `source` the qualified rule ID); `.xml` still means junit, the format needs its name.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, {"src/main.c": DIRTY_SOURCE, "src/ok.c": CLEAN_SOURCE})
        code, out, _ = run_main(["check", "--no-log", "--ci", "-f", "checkstyle"], root)
        document = ElementTree.fromstring(out.split("\n", 1)[1])
        Assertion(code == 84 and document.tag == "checkstyle" and document.get("version") == "4.3", "root element")
        files = document.findall("file")
        Assertion.eq([element.get("name") for element in files], ["src/main.c"], "files")
        errors = files[0].findall("error")
        Assertion.eq(sorted(element.get("severity") for element in errors), ["error", "warning"], "severities")
        Assertion(all(element.get("source", "").startswith("jccs:epitech/") and element.get("line", "0").isdigit() for element in errors), "source and line")
        _, out, _ = run_main(["check", "--no-log", "--ci", "-f", "checkstyle", "--summary-only"], root)
        Assertion.eq(ElementTree.fromstring(out.split("\n", 1)[1]).findall("file"), [], "--summary-only")
        Assertion.eq(parse_report_target("r.xml").format, ReportFormat.JUNIT, ".xml is junit")
        Assertion.eq(parse_report_target("checkstyle:r.xml").format, ReportFormat.CHECKSTYLE, "named checkstyle")
        Assertion.eq(parse_report_target("codeclimate:r.json").format, ReportFormat.CODECLIMATE, "named codeclimate")


def JT_formats_jsonl() -> None:
    """
        `-f jsonl` (plan 36, POLISH-16): one compact JSON object per line, the run first (schema version, tool, the
        `run` of the JSON report), one line per diagnostic with the keys of the JSON report, the summary last;
        `--summary-only` keeps the run and the summary; `.jsonl` selects it; `--report` writes the same bytes.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, {"src/main.c": DIRTY_SOURCE, "src/ok.c": CLEAN_SOURCE})
        code, out, _ = run_main(["check", "--no-log", "--ci", "-f", "jsonl"], root)
        lines = [json.loads(line) for line in out.splitlines()]
        document = json.loads(run_main(["check", "--no-log", "--ci", "-f", "json"], root)[1])
        Assertion(code == 84 and all("\n" not in line for line in out.splitlines()), "exit code and one object per line")
        Assertion.eq([line["kind"] for line in lines], ["run", *(["diagnostic"] * len(document["diagnostics"])), "summary"], "kinds")
        Assertion.eq((lines[0]["schema_version"], lines[0]["tool"], lines[0]["run"]), (JSONL_SCHEMA_VERSION, document["tool"], document["run"]), "run line")
        Assertion.eq([{key: value for key, value in line.items() if key != "kind"} for line in lines[1:-1]], document["diagnostics"], "diagnostic lines")
        Assertion.eq({key: value for key, value in lines[-1].items() if key != "kind"}, document["summary"], "summary line")
        _, out, _ = run_main(["check", "--no-log", "--ci", "-f", "jsonl", "--summary-only"], root)
        Assertion.eq([json.loads(line)["kind"] for line in out.splitlines()], ["run", "summary"], "--summary-only")
        Assertion.eq(parse_report_target("r.jsonl").format, ReportFormat.JSONL, ".jsonl")
        _, stdout, _ = run_main(["check", "--no-log", "--ci", "-f", "jsonl", "--report", "out.jsonl"], root)
        Assertion.eq((root / "out.jsonl").read_text(encoding="utf-8"), stdout, "--report and -f agree")


def JT_formats_markdown() -> None:
    """
        `-f markdown` (plan 36, POLISH-16): a title, the result, the findings by severity, then a table row per finding
        with its location, code, severity and message, cells escaped; `--summary-only` drops the table; `.md` selects
        it; past MARKDOWN_MAX_ROWS rows the rest is counted.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, {"src/main.c": DIRTY_SOURCE, "src/ok.c": CLEAN_SOURCE})
        code, out, _ = run_main(["check", "--no-log", "--ci", "-f", "markdown"], root)
        lines: list[str] = out.splitlines()
        Assertion(code == 84 and lines[0] == "## JCCS report" and lines[2].startswith("**Result: FAILED** ("), f"head: {lines[:3]}")
        Assertion("| Severity | Findings |" in lines and "| major | 1 |" in lines and "| minor | 1 |" in lines and "| **total** | **2** |" in lines, f"totals: {out}")
        rows: list[str] = [line for line in lines if line.startswith("| `src/main.c:")]
        Assertion(len(rows) == 2 and "### Findings (2)" in lines and all(row.count(" | ") == 3 for row in rows), f"rows: {rows}")
        _, out, _ = run_main(["check", "--no-log", "--ci", "-f", "markdown", "--summary-only"], root)
        Assertion("### Findings" not in out and "| **total** | **2** |" in out, "--summary-only")
        Assertion.eq(parse_report_target("r.md").format, ReportFormat.MARKDOWN, ".md")
    Assertion.eq(cell("a | b\n c <x>"), "a \\| b c &lt;x&gt;", "escaped cell")
    many: str = HEADER + "".join(f"int f{index}(void)\n{{\n    return 1+1;\n}}\n\n" for index in range(MARKDOWN_MAX_ROWS + 3))
    with tempfile.TemporaryDirectory() as directory:
        root = _project(directory, {"src/main.c": many})
        out = run_main(["check", "--no-log", "--ci", "-f", "markdown"], root)[1]
        Assertion(out.count("| `src/main.c:") == MARKDOWN_MAX_ROWS and "more finding(s) not listed" in out, "row limit")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the report formats (sources/outputs/, sources/diagnostics/fingerprint.py).
JTT_JCCS_APPLICATION_Formats: JarTest = JarTest()
JTT_JCCS_APPLICATION_Formats.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_Formats.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_Formats))
