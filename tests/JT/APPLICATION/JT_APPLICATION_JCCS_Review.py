import json
import tempfile
from pathlib import Path
from typing import Any

from jarbin_toolkit_jartest import JarTest, Assertion

from sources.constants import REVIEW_COMMENT_LIMIT, REVIEW_SCHEMA_VERSION
from sources.enums import ExitCode
from sources.integrations.review.post import comment_body, main as post_main
from sources.integrations.review.suggest import line_span
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_ChangedLines import _action_arguments
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Check import HEADER
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Entry import run_main
from tests.JT.APPLICATION.JT_APPLICATION_JCCS_Integrations import _git
from tests.JT.helpers import suite_exit_code


# Flags of every run of this group: no colour, no log, no history, no cache.
QUIET: tuple[str, ...] = ("--no-color", "--no-log", "--no-history", "--no-cache", "-s")

# Committed file: an old spacing finding (C-L3) on line 10.
OLD_SOURCE: str = HEADER + "int main(void)\n{\n    int old = 1+2;\n\n    return old;\n}\n"

# The file after the change: line 10 keeps its finding, line 11 is new with its own finding.
NEW_SOURCE: str = HEADER + "int main(void)\n{\n    int old = 1+2;\n    int new = 3*4;\n\n    return old + new;\n}\n"


def _repository(directory: str, subfolder: str = "") -> tuple[Path, Path]:
    """
        A git repository with `main.c` committed, then edited, the project in an optional subfolder.

        Parameters
        ----------
        directory : str
            Empty directory.
        subfolder : str
            Folder of the project inside the work tree ("" for its root).

        Returns
        ----------
        tuple[Path, Path]
            The work tree and the project root.
    """
    tree: Path = Path(directory).resolve() / "repository"
    project: Path = tree / subfolder if subfolder else tree
    project.mkdir(parents=True)
    (project / "main.c").write_text(OLD_SOURCE, encoding="utf-8")
    _git(tree, "init", "-q", "-b", "main")
    _git(tree, "add", ".")
    _git(tree, "commit", "-qm", "init")
    (project / "main.c").write_text(NEW_SOURCE, encoding="utf-8")
    return tree, project


def JT_review_report_suggestions() -> None:
    """
        `--report review:` with `--changed-lines` writes the fix of the finding on the changed line only, as the new
        text of the line, with the path from the work tree root; the format, the marker and the limit are given.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        tree, root = _repository(directory, "app")
        code, _, err = run_main(["check", *QUIET, "--changed-lines", "HEAD", "--report", "review:review.json"], root)
        Assertion.eq(code, int(ExitCode.FINDINGS), f"exit code: {err}")
        document: dict[str, Any] = json.loads((root / "review.json").read_text(encoding="utf-8"))
        Assertion.eq((document["schema_version"], document["marker"], document["comment_limit"], document["ref"]),
                     (REVIEW_SCHEMA_VERSION, "jccs-review", REVIEW_COMMENT_LIMIT, "HEAD"), "header")
        found: list[tuple[str, int, int, str, str]] = [(item["path"], item["start_line"], item["end_line"], item["code"], item["replacement"])
                                                       for item in document["suggestions"]]
        Assertion.eq(found, [("app/main.c", 11, 11, "C-L3", "    int new = 3 * 4;")], "only the changed line, path from the work tree")
        Assertion.eq(document["suggestions"][0]["fix"], "safe", "safe fix")


def JT_review_sarif_fixes() -> None:
    """
        With `--changed-lines`, the SARIF result of a finding whose fix lies inside the changed lines gets `fixes`
        (plan 36, POLISH-11): one replacement of the whole line, by path from the project root (`%SRCROOT%`); the other results get none, and
        without `--changed-lines` no result has one. The `review:` report written in the same run keeps its paths
        from the work tree.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        _, root = _repository(directory, "app")
        run_main(["check", *QUIET, "--changed-lines", "HEAD", "--report", "sarif:r.sarif", "--report", "review:review.json"], root)
        run: dict[str, Any] = json.loads((root / "r.sarif").read_text(encoding="utf-8"))["runs"][0]
        results: list[dict[str, Any]] = run["results"]
        source: str = (root / "main.c").resolve().as_uri().removeprefix(run["originalUriBaseIds"]["%SRCROOT%"]["uri"])
        fixed: list[dict[str, Any]] = [result for result in results if "fixes" in result]
        Assertion.eq(len(fixed), 1, f"one result with a fix of {len(results)}")
        change: dict[str, Any] = fixed[0]["fixes"][0]["artifactChanges"][0]
        replacement: dict[str, Any] = change["replacements"][0]
        Assertion.eq((fixed[0]["properties"]["code"].split(":")[0], change["artifactLocation"]["uri"], replacement["deletedRegion"], replacement["insertedContent"]["text"]),
                     ("C-L3", source, {"startLine": 11, "startColumn": 1, "endLine": 11, "endColumn": 19}, "    int new = 3 * 4;"), "whole line replaced")
        Assertion("safe fix" in fixed[0]["fixes"][0]["description"]["text"], "description")
        Assertion.eq([item["path"] for item in json.loads((root / "review.json").read_text(encoding="utf-8"))["suggestions"]], ["app/main.c"], "review paths")
        run_main(["check", *QUIET, "--report", "sarif:r.sarif"], root)
        results = json.loads((root / "r.sarif").read_text(encoding="utf-8"))["runs"][0]["results"]
        Assertion(results and not any("fixes" in result for result in results), "fixes without --changed-lines")


def JT_review_shown_and_combined() -> None:
    """
        Plan 37 HARDEN-17: the review gets a suggestion for the shown findings only (`--min-severity` applies), and the
        fixes of one line range give one suggestion with all their edits when they do not overlap.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        tree, root = _repository(directory)
        (root / "main.c").write_text(NEW_SOURCE.replace("    int new = 3*4;\n", "    int new = 3*4+5*6; \n"), encoding="utf-8")
        run_main(["check", *QUIET, "--changed-lines", "HEAD", "--report", "review:review.json"], root)
        suggestions: list[dict[str, Any]] = json.loads((root / "review.json").read_text(encoding="utf-8"))["suggestions"]
        Assertion.eq([(item["start_line"], item["replacement"]) for item in suggestions], [(11, "    int new = 3 * 4 + 5 * 6;")], f"one combined suggestion: {suggestions}")
        run_main(["check", *QUIET, "--changed-lines", "HEAD", "--min-severity", "major", "--report", "review:review.json"], root)
        Assertion.eq(json.loads((root / "review.json").read_text(encoding="utf-8"))["suggestions"], [], "hidden findings get no suggestion")


def JT_review_report_refusals() -> None:
    """
        The `review:` report needs `--changed-lines` and refuses `--fix` (exit 2); `--summary-only` keeps no suggestion.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        _, root = _repository(directory)
        code, _, err = run_main(["check", *QUIET, "--report", "review:review.json"], root)
        Assertion(code == int(ExitCode.USAGE) and "needs --changed-lines" in err, f"without --changed-lines: {code} {err}")
        code, _, err = run_main(["check", *QUIET, "--changed-lines", "HEAD", "--fix", "--report", "review:review.json"], root)
        Assertion.eq(code, int(ExitCode.USAGE), f"with --fix: {err}")
        run_main(["check", *QUIET, "--changed-lines", "HEAD", "--summary-only", "--report", "review:review.json"], root)
        Assertion.eq(json.loads((root / "review.json").read_text(encoding="utf-8"))["suggestions"], [], "summary only")


def JT_review_line_span() -> None:
    """
        `line_span` gives the whole lines an edit touches: an insertion, a replacement inside a line, an edit that ends
        right after a line break, the last line without a line break.

        Returns
        ----------
        None
            Nothing.
    """
    text: str = "a = 1\nb = 2\nc = 3"
    Assertion.eq(line_span(text, 7, 7), (2, 2, 6, 11), "insertion")
    Assertion.eq(line_span(text, 6, 12), (2, 2, 6, 11), "edit ending after a line break")
    Assertion.eq(line_span(text, 3, 8), (1, 2, 0, 11), "two lines")
    Assertion.eq(line_span(text, 13, 14), (3, 3, 12, 17), "last line")


class FakeApi:
    """
        In-memory GitHub or GitLab API: records every request and answers from its state.
        (class)

        Attributes
        ----------
        calls : list[tuple[str, str, Any]]
            Method, URL and body of each request.
        comments : list[dict[str, Any]]
            Existing comments (GitHub) or notes (GitLab).
        refuse : bool
            Whether the posting request is refused (HTTP 403, a fork).
    """

    def __init__(self, comments: list[dict[str, Any]] | None = None, refuse: bool = False) -> None:
        """
            Create the fake.

            Parameters
            ----------
            comments : list[dict[str, Any]] | None
                Existing comments.
            refuse : bool
                Whether posting is refused.

            Returns
            ----------
            None
                Nothing.
        """
        self.calls: list[tuple[str, str, Any]] = []
        self.comments: list[dict[str, Any]] = comments or []
        self.refuse: bool = refuse

    def __call__(self, method: str, url: str, headers: Any, body: Any) -> tuple[int, Any]:
        """
            Answer one request.

            Parameters
            ----------
            method : str
                HTTP method.
            url : str
                URL.
            headers : Any
                Headers.
            body : Any
                JSON body.

            Returns
            ----------
            tuple[int, Any]
                Status and answer.
        """
        self.calls.append((method, url, body))
        if method == "GET" and "/discussions" in url:
            return 200, [{"id": "d1", "notes": self.comments}]
        if method == "GET" and url.endswith("/comments?per_page=100&page=1"):
            return 200, self.comments
        if method == "GET":
            return 200, {"diff_refs": {"base_sha": "b", "start_sha": "s", "head_sha": "h"}}
        if method == "POST" and self.refuse:
            return 403, None
        return 200, {}


def _document(*fingerprints: str) -> dict[str, Any]:
    """
        A review report with one suggestion per fingerprint.

        Parameters
        ----------
        *fingerprints : str
            Fingerprints.

        Returns
        ----------
        dict[str, Any]
            The report.
    """
    return {"marker": "jccs-review", "comment_limit": 2, "generated_by": "jccs 3.9.0", "suggestions": [
        {"path": "main.c", "start_line": 10 + index, "end_line": 11 + index, "rule": "r", "code": "C-L3", "severity": "minor",
         "message": "C-L3: spaces", "fix": "unsafe" if index else "safe", "description": "fix it", "replacement": "x = 1;", "fingerprint": fingerprint}
        for index, fingerprint in enumerate(fingerprints)
    ]}


def _post(platform: str, document: dict[str, Any], api: FakeApi, directory: str) -> int:
    """
        Run the poster on a report with a fake API and a pull request event.

        Parameters
        ----------
        platform : str
            `github` or `gitlab`.
        document : dict[str, Any]
            The report.
        api : FakeApi
            The fake API.
        directory : str
            Temporary directory.

        Returns
        ----------
        int
            Exit code.
    """
    report: Path = Path(directory) / "review.json"
    report.write_text(json.dumps(document), encoding="utf-8")
    event: Path = Path(directory) / "event.json"
    event.write_text(json.dumps({"pull_request": {"number": 7, "head": {"sha": "abc"}}}), encoding="utf-8")
    env: dict[str, str] = {"GITHUB_TOKEN": "t", "GITHUB_REPOSITORY": "o/r", "GITHUB_EVENT_PATH": str(event), "GITHUB_API_URL": "https://api",
                           "CI_API_V4_URL": "https://gl/api/v4", "CI_PROJECT_ID": "1", "CI_MERGE_REQUEST_IID": "3", "CI_JOB_TOKEN": "j"}
    return post_main([platform, str(report)], env, api)


def JT_review_post_github() -> None:
    """
        GitHub: one review with the new comments (multi-line ranges, `suggestion` blocks, the unsafe note), at most
        `comment_limit`, the rest named in its body; a comment of a finding still there is updated when its text
        changed, one of a gone finding is deleted; a refused post (a fork) does not fail.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        document: dict[str, Any] = _document("f1", "f2", "f3")
        stale: dict[str, Any] = {"id": 5, "body": "old\n<!-- jccs-review:gone -->"}
        kept: dict[str, Any] = {"id": 6, "body": "older text\n<!-- jccs-review:f1 -->"}
        api: FakeApi = FakeApi([stale, kept, {"id": 9, "body": "a human comment"}])
        Assertion.eq(_post("github", document, api, directory), 0, "exit code")
        posts: list[Any] = [body for method, url, body in api.calls if method == "POST"]
        Assertion(len(posts) == 1 and posts[0]["commit_id"] == "abc" and len(posts[0]["comments"]) == 1, f"review: {posts}")
        comment: dict[str, Any] = posts[0]["comments"][0]
        Assertion.eq((comment["path"], comment["start_line"], comment["line"], comment["side"]), ("main.c", 11, 12, "RIGHT"), "range")
        Assertion("```suggestion\nx = 1;\n```" in comment["body"] and "Unsafe fix" in comment["body"], f"body: {comment['body']}")
        Assertion("1 more not posted (limit 2)" in posts[0]["body"], f"summary: {posts[0]['body']}")
        Assertion(("PATCH", "https://api/repos/o/r/pulls/comments/6") in [(method, url) for method, url, _ in api.calls], "kept comment not updated")
        deleted: list[str] = [url for method, url, _ in api.calls if method == "DELETE"]
        Assertion.eq(deleted, ["https://api/repos/o/r/pulls/comments/5"], "only the stale comment of JCCS is deleted")
        Assertion.eq(_post("github", _document("f9"), FakeApi(refuse=True), directory), 0, "a refused post fails the job")
        Assertion.eq(comment_body(document, document["suggestions"][0], "suggestion").count("<!-- jccs-review:f1 -->"), 1, "marker")


def JT_review_post_gitlab() -> None:
    """
        GitLab: one discussion per new suggestion on its first line with a `suggestion:-0+N` block and the diff refs of
        the merge request; notes of gone findings are deleted; the suggestions over the limit get one note.

        Returns
        ----------
        None
            Nothing.
    """
    with tempfile.TemporaryDirectory() as directory:
        api: FakeApi = FakeApi([{"id": 4, "body": "x\n<!-- jccs-review:gone -->"}])
        Assertion.eq(_post("gitlab", _document("f1", "f2", "f3"), api, directory), 0, "exit code")
        discussions: list[Any] = [body for method, url, body in api.calls if method == "POST" and url.endswith("/discussions")]
        Assertion.eq(len(discussions), 2, "one discussion per kept suggestion")
        first: dict[str, Any] = discussions[0]
        Assertion.eq((first["position"]["new_line"], first["position"]["base_sha"], first["position"]["head_sha"]), (10, "b", "h"), "position")
        Assertion("```suggestion:-0+1\nx = 1;\n```" in first["body"], f"body: {first['body']}")
        Assertion(any(method == "DELETE" and url.endswith("/discussions/d1/notes/4") for method, url, _ in api.calls), "stale note kept")
        Assertion(any(method == "POST" and url.endswith("/notes") for method, url, _ in api.calls), "no note for the suggestions over the limit")
        Assertion.eq(post_main(["bitbucket", "x.json"], {}, api), 2, "unknown platform")


def JT_review_action_input() -> None:
    """
        GitHub Action: `review: true` on a pull request adds `--report review:jccs-review.json` and turns on
        `--changed-lines` with the pull request base; on another event it adds nothing.

        Returns
        ----------
        None
            Nothing.
    """
    arguments: list[str] = _action_arguments("auto", "none", "pull_request", "true")
    Assertion("review:jccs-review.json" in arguments and arguments[arguments.index("--changed-lines") + 1] == "abc123", f"review: {arguments}")
    Assertion("--changed-only" not in arguments, f"changed-only kept: {arguments}")
    arguments = _action_arguments("auto", "none", "push", "true")
    Assertion("review:jccs-review.json" not in arguments, f"review on push: {arguments}")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of the review suggestions (plan 36, POLISH-06).
JTT_JCCS_APPLICATION_Review: JarTest = JarTest()
JTT_JCCS_APPLICATION_Review.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_APPLICATION_Review.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_APPLICATION_Review))
