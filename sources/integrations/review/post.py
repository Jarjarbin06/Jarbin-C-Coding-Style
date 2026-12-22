"""
    Post the `review:` report of `jccs check` as review comments with fix suggestions (plan 36, POLISH-06): a GitHub
    pull request review (```` ```suggestion ```` blocks) or GitLab merge request discussions (```` ```suggestion:-0+N ````).
    A later run updates its own comments, found by the hidden marker of each one, and removes those whose finding is
    gone. Standard library only, so that the GitHub Action runs it with any Python, without JCCS on the import path:

        python sources/integrations/review/post.py github jccs-review.json
        python -m sources.integrations.review.post gitlab jccs-review.json
"""
import json
import os
import sys
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from typing import Any


# Signature of the HTTP function: (method, url, headers, JSON body or None) -> (status, decoded JSON or None).
Request = Callable[[str, str, Mapping[str, str], Any], tuple[int, Any]]

# Comments listed per page of the APIs.
PAGE_SIZE: int = 100

# Exit codes of the script: posted (or nothing to post), refused by the platform (a fork: read-only token), bad usage.
EXIT_POSTED: int = 0
EXIT_REFUSED: int = 0
EXIT_USAGE: int = 2


def http_request(method: str, url: str, headers: Mapping[str, str], body: Any = None) -> tuple[int, Any]:
    """
        One HTTP request with a JSON body and a JSON answer.

        Parameters
        ----------
        method : str
            HTTP method.
        url : str
            Full URL.
        headers : Mapping[str, str]
            Request headers (the token).
        body : Any
            JSON-compatible body, or None.

        Returns
        ----------
        tuple[int, Any]
            Status code and decoded answer (None when empty).
    """
    data: bytes | None = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(url, data=data, method=method, headers={**headers, "Content-Type": "application/json", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=30) as answer:
            text: str = answer.read().decode("utf-8")
            return answer.status, json.loads(text) if text.strip() else None
    except urllib.error.HTTPError as error:
        return error.code, None


def marker(document: Mapping[str, Any], fingerprint: str) -> str:
    """
        Hidden marker of one comment.

        Parameters
        ----------
        document : Mapping[str, Any]
            The review report.
        fingerprint : str
            Fingerprint of the finding.

        Returns
        ----------
        str
            The HTML comment.
    """
    return f"<!-- {document.get('marker', 'jccs-review')}:{fingerprint} -->"


def comment_body(document: Mapping[str, Any], item: Mapping[str, Any], suggestion: str) -> str:
    """
        Text of one comment: the finding, the suggestion block, a note for an unsafe fix, the marker.

        Parameters
        ----------
        document : Mapping[str, Any]
            The review report.
        item : Mapping[str, Any]
            One suggestion of the report.
        suggestion : str
            Opening fence of the suggestion block (`suggestion`, or `suggestion:-0+N` for GitLab).

        Returns
        ----------
        str
            The Markdown body.
    """
    message: str = str(item["message"])
    code: str = str(item["code"])
    if message.startswith(code + ": "):
        message = message[len(code) + 2:]
    lines: list[str] = [f"**{code}** {message}", "", f"```{suggestion}", str(item["replacement"]), "```"]
    if item.get("fix") == "unsafe":
        lines += ["", f"_Unsafe fix ({item.get('description', '')}): check that it keeps the meaning before you commit it._"]
    lines += ["", marker(document, str(item["fingerprint"]))]
    return "\n".join(lines)


def summary_body(document: Mapping[str, Any], posted: int, left: int) -> str:
    """
        Body of the review (GitHub) or of the note that lists the suggestions left out by the limit.

        Parameters
        ----------
        document : Mapping[str, Any]
            The review report.
        posted : int
            Suggestions posted as comments.
        left : int
            Suggestions left out by `comment_limit`.

        Returns
        ----------
        str
            The Markdown body.
    """
    text: str = f"{document.get('generated_by', 'jccs')}: {posted} fix suggestion(s) on the changed lines."
    if left:
        text += f" {left} more not posted (limit {document.get('comment_limit')}): run `jccs check --fix` locally."
    return text + f"\n\n<!-- {document.get('marker', 'jccs-review')} -->"


def _fingerprint_of(document: Mapping[str, Any], body: str) -> str | None:
    """
        Fingerprint in the marker of an existing comment, None for a comment JCCS did not write.

        Parameters
        ----------
        document : Mapping[str, Any]
            The review report.
        body : str
            Body of the comment.

        Returns
        ----------
        str | None
            The fingerprint.
    """
    prefix: str = f"<!-- {document.get('marker', 'jccs-review')}:"
    start: int = body.rfind(prefix)
    if start == -1:
        return None
    end: int = body.find(" -->", start)
    return body[start + len(prefix):end] if end != -1 else None


def post_github(document: Mapping[str, Any], env: Mapping[str, str], request: Request = http_request) -> int:
    """
        Post the suggestions as one review of the pull request of a GitHub Actions run.

        Parameters
        ----------
        document : Mapping[str, Any]
            The review report.
        env : Mapping[str, str]
            Environment: `GITHUB_TOKEN`, `GITHUB_REPOSITORY`, `GITHUB_API_URL`, `GITHUB_EVENT_PATH`.
        request : Request
            HTTP function (a fake in the tests).

        Returns
        ----------
        int
            EXIT_POSTED, EXIT_REFUSED (written on stderr: a fork gets a read-only token) or EXIT_USAGE.
    """
    try:
        with open(env["GITHUB_EVENT_PATH"], encoding="utf-8") as handle:
            event: dict[str, Any] = json.load(handle)
        number: int = int(event["pull_request"]["number"])
        head: str = str(event["pull_request"]["head"]["sha"])
        token: str = env["GITHUB_TOKEN"]
        repository: str = env["GITHUB_REPOSITORY"]
    except (KeyError, OSError, ValueError, TypeError):
        print("jccs review: not a pull_request event, or GITHUB_TOKEN is missing: nothing posted", file=sys.stderr)
        return EXIT_USAGE
    api: str = f"{env.get('GITHUB_API_URL', 'https://api.github.com')}/repos/{repository}/pulls"
    headers: dict[str, str] = {"Authorization": f"Bearer {token}", "X-GitHub-Api-Version": "2022-11-28"}
    existing: dict[str, Any] = {}
    page: int = 1
    while True:
        status, comments = request("GET", f"{api}/{number}/comments?per_page={PAGE_SIZE}&page={page}", headers, None)
        if status >= 400 or not isinstance(comments, list):
            break
        for comment in comments:
            found: str | None = _fingerprint_of(document, str(comment.get("body", "")))
            if found is not None:
                existing[found] = comment
        if len(comments) < PAGE_SIZE:
            break
        page += 1
    suggestions: list[Mapping[str, Any]] = list(document.get("suggestions", ()))
    limit: int = int(document.get("comment_limit") or len(suggestions))
    kept: list[Mapping[str, Any]] = suggestions[:limit]
    wanted: set[str] = {str(item["fingerprint"]) for item in kept}
    new: list[dict[str, Any]] = []
    for item in kept:
        body: str = comment_body(document, item, "suggestion")
        current: Any = existing.get(str(item["fingerprint"]))
        if current is not None:
            if current.get("body") != body:
                request("PATCH", f"{api}/comments/{current['id']}", headers, {"body": body})
            continue
        comment: dict[str, Any] = {"path": item["path"], "line": int(item["end_line"]), "side": "RIGHT", "body": body}
        if int(item["start_line"]) != int(item["end_line"]):
            comment.update(start_line=int(item["start_line"]), start_side="RIGHT")
        new.append(comment)
    for fingerprint, comment in existing.items():
        if fingerprint not in wanted:
            request("DELETE", f"{api}/comments/{comment['id']}", headers, None)
    if new:
        status, _ = request("POST", f"{api}/{number}/reviews", headers,
                            {"commit_id": head, "event": "COMMENT", "body": summary_body(document, len(new), len(suggestions) - len(kept)), "comments": new})
        if status >= 400:
            print(f"jccs review: GitHub refused the review (HTTP {status}): the token needs pull-requests: write; a fork pull request gets none",
                  file=sys.stderr)
            return EXIT_REFUSED
    print(f"jccs review: {len(new)} new, {len(kept) - len(new)} kept or updated, {len([key for key in existing if key not in wanted])} removed", file=sys.stderr)
    return EXIT_POSTED


def post_gitlab(document: Mapping[str, Any], env: Mapping[str, str], request: Request = http_request) -> int:
    """
        Post the suggestions as discussions of the merge request of a GitLab CI pipeline.

        Parameters
        ----------
        document : Mapping[str, Any]
            The review report.
        env : Mapping[str, str]
            Environment: `CI_API_V4_URL`, `CI_PROJECT_ID`, `CI_MERGE_REQUEST_IID`, and `JCCS_REVIEW_TOKEN` (a project or
            personal token with `api`) or `CI_JOB_TOKEN`.
        request : Request
            HTTP function (a fake in the tests).

        Returns
        ----------
        int
            EXIT_POSTED, EXIT_REFUSED or EXIT_USAGE.
    """
    try:
        api: str = f"{env['CI_API_V4_URL']}/projects/{env['CI_PROJECT_ID']}/merge_requests/{env['CI_MERGE_REQUEST_IID']}"
    except KeyError:
        print("jccs review: not a merge request pipeline: nothing posted", file=sys.stderr)
        return EXIT_USAGE
    headers: dict[str, str] = {"PRIVATE-TOKEN": env["JCCS_REVIEW_TOKEN"]} if env.get("JCCS_REVIEW_TOKEN") else {"JOB-TOKEN": env.get("CI_JOB_TOKEN", "")}
    status, merge_request = request("GET", api, headers, None)
    if status >= 400 or not isinstance(merge_request, dict) or not isinstance(merge_request.get("diff_refs"), dict):
        print(f"jccs review: cannot read the merge request (HTTP {status}): set JCCS_REVIEW_TOKEN to a token with the api scope", file=sys.stderr)
        return EXIT_REFUSED
    refs: dict[str, Any] = merge_request["diff_refs"]
    existing: dict[str, tuple[str, Any]] = {}
    page: int = 1
    while True:
        status, discussions = request("GET", f"{api}/discussions?per_page={PAGE_SIZE}&page={page}", headers, None)
        if status >= 400 or not isinstance(discussions, list):
            break
        for discussion in discussions:
            for note in discussion.get("notes", ()):
                found: str | None = _fingerprint_of(document, str(note.get("body", "")))
                if found is not None:
                    existing[found] = (str(discussion["id"]), note)
        if len(discussions) < PAGE_SIZE:
            break
        page += 1
    suggestions: list[Mapping[str, Any]] = list(document.get("suggestions", ()))
    limit: int = int(document.get("comment_limit") or len(suggestions))
    kept: list[Mapping[str, Any]] = suggestions[:limit]
    wanted: set[str] = {str(item["fingerprint"]) for item in kept}
    added: int = 0
    for item in kept:
        span: int = int(item["end_line"]) - int(item["start_line"])
        body: str = comment_body(document, item, f"suggestion:-0+{span}")
        current: tuple[str, Any] | None = existing.get(str(item["fingerprint"]))
        if current is not None:
            if current[1].get("body") != body:
                request("PUT", f"{api}/discussions/{current[0]}/notes/{current[1]['id']}", headers, {"body": body})
            continue
        position: dict[str, Any] = {"position_type": "text", "base_sha": refs.get("base_sha"), "start_sha": refs.get("start_sha"),
                                    "head_sha": refs.get("head_sha"), "new_path": item["path"], "new_line": int(item["start_line"])}
        status, _ = request("POST", f"{api}/discussions", headers, {"body": body, "position": position})
        if status >= 400:
            print(f"jccs review: GitLab refused a discussion (HTTP {status}): the token needs the api scope", file=sys.stderr)
            return EXIT_REFUSED
        added += 1
    for fingerprint, (discussion, note) in existing.items():
        if fingerprint not in wanted:
            request("DELETE", f"{api}/discussions/{discussion}/notes/{note['id']}", headers, None)
    if len(suggestions) > len(kept):
        request("POST", f"{api}/notes", headers, {"body": summary_body(document, len(kept), len(suggestions) - len(kept))})
    print(f"jccs review: {added} new, {len(kept) - added} kept or updated, {len([key for key in existing if key not in wanted])} removed", file=sys.stderr)
    return EXIT_POSTED


def main(argv: Sequence[str] | None = None, env: Mapping[str, str] | None = None, request: Request = http_request) -> int:
    """
        `post.py github|gitlab <review report>`.

        Parameters
        ----------
        argv : Sequence[str] | None
            Arguments (None: the process arguments).
        env : Mapping[str, str] | None
            Environment (None: the process environment).
        request : Request
            HTTP function.

        Returns
        ----------
        int
            The exit code.
    """
    arguments: list[str] = list(sys.argv[1:] if argv is None else argv)
    if len(arguments) != 2 or arguments[0] not in ("github", "gitlab"):
        print("usage: post.py github|gitlab <review report>", file=sys.stderr)
        return EXIT_USAGE
    try:
        with open(arguments[1], encoding="utf-8") as handle:
            document: dict[str, Any] = json.load(handle)
    except (OSError, ValueError) as error:
        print(f"jccs review: cannot read {arguments[1]}: {error}", file=sys.stderr)
        return EXIT_USAGE
    platform: Callable[..., int] = post_github if arguments[0] == "github" else post_gitlab
    return platform(document, os.environ if env is None else env, request)


if __name__ == "__main__":
    raise SystemExit(main())
