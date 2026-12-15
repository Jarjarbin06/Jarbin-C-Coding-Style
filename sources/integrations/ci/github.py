from collections.abc import Mapping
from pathlib import Path
from typing import Any


# Variable GitHub Actions sets to "true".
GITHUB_ACTIONS_VARIABLE: str = "GITHUB_ACTIONS"

# File GitHub renders as the job summary (markdown, appended).
STEP_SUMMARY_VARIABLE: str = "GITHUB_STEP_SUMMARY"

# File of the step outputs (`key=value` lines, appended).
OUTPUT_VARIABLE: str = "GITHUB_OUTPUT"

# Rules listed in the step summary, most findings first.
SUMMARY_RULE_LIMIT: int = 20


def in_github_actions(environment: Mapping[str, str]) -> bool:
    """
        Whether the process runs in a GitHub Actions job.

        Parameters
        ----------
        environment : Mapping[str, str]
            Process environment.

        Returns
        ----------
        bool
            True under GitHub Actions.
    """
    return environment.get(GITHUB_ACTIONS_VARIABLE) == "true"


def _cell(text: Any) -> str:
    """
        Text safe inside a markdown table cell.

        Parameters
        ----------
        text : Any
            Raw value.

        Returns
        ----------
        str
            The escaped text.
    """
    return str(text).replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ").replace("\r", " ")


def _one_line(text: Any) -> str:
    """
        Value safe for a `key=value` output line.

        Parameters
        ----------
        text : Any
            Raw value.

        Returns
        ----------
        str
            The value on one line.
    """
    return str(text).replace("\r", " ").replace("\n", " ")


def step_summary(report: Mapping[str, Any], codes: Mapping[str, str]) -> str:
    """
        Markdown job summary of a check report (plan 10, section 5); a run with addons gets an `Addons:` line under
        the totals (plan 18, section 10.6).

        Parameters
        ----------
        report : Mapping[str, Any]
            The JSON report (contract v1, plan 08).
        codes : Mapping[str, str]
            Display code by rule ID.

        Returns
        ----------
        str
            The markdown.
    """
    run: Mapping[str, Any] = report["run"]
    summary: Mapping[str, Any] = report["summary"]
    totals: Mapping[str, int] = summary["diagnostics"]
    passed: bool = run["status"] == "ok"
    lines: list[str] = [
        f"## jccs: {'passed' if passed else 'failed'}",
        "",
        f"{_cell(run['exit_reason'])}",
        "",
        "| Files analysed | Findings | Fatal | Major | Minor | Info | To review | Fixed |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|",
        f"| {summary['files']['scanned']} | {totals['total']} | {totals['fatal']} | {totals['major']} | {totals['minor']} | {totals['info']} | {summary['review']} | {summary['fixed']} |",
    ]
    addons: list[Mapping[str, Any]] = list(report.get("tool", {}).get("addons", []))
    if addons:
        lines += ["", "Addons: " + ", ".join(f"{_cell(addon['name'])} {_cell(addon['version'])}" for addon in addons)]
    elif run.get("addons") == "disabled":
        lines += ["", "Addons: disabled"]
    limits: Mapping[str, Any] | None = run.get("limits")
    if limits:
        ratios: str = ", ".join(f"{name} {value['findings']}/{value['tolerated']}" for name, value in limits["severities"].items())
        lines += ["", f"**{_cell(limits['name'])} limits: {limits['status']}** ({ratios}, findings/tolerated)"]
    suppressed: Mapping[str, Any] | None = summary.get("suppressed")
    if suppressed and (suppressed.get("total") or suppressed.get("unused") or suppressed.get("invalid") or suppressed.get("ignored")):
        notes: str = ", ".join(f"{key}: {suppressed[key]}" for key in ("unused", "invalid", "ignored") if suppressed.get(key))
        lines += ["", f"Suppressed: {suppressed.get('total', 0)} inline" + (f" ({notes})" if notes else "")]
    rules: list[tuple[str, int]] = sorted(summary["by_rule"].items(), key=lambda item: (-item[1], item[0]))
    if rules:
        lines += ["", "| Rule | Findings |", "|---|---:|"]
        lines += [f"| `{_cell(codes.get(rule_id, rule_id))}` {_cell(rule_id)} | {count} |" for rule_id, count in rules[:SUMMARY_RULE_LIMIT]]
        if len(rules) > SUMMARY_RULE_LIMIT:
            lines.append(f"| ... {len(rules) - SUMMARY_RULE_LIMIT} more rule(s) | |")
    return "\n".join(lines) + "\n\n"


def step_outputs(report: Mapping[str, Any]) -> str:
    """
        Step outputs of a check report: findings, counted, exit_code, exit_reason, limits (accepted, rejected or none).

        Parameters
        ----------
        report : Mapping[str, Any]
            The JSON report (contract v1, plan 08).

        Returns
        ----------
        str
            `key=value` lines.
    """
    run: Mapping[str, Any] = report["run"]
    values: dict[str, Any] = {
        "findings": report["summary"]["diagnostics"]["total"],
        "counted": report["summary"]["counted"],
        "exit_code": run["exit_code"],
        "exit_reason": run["exit_reason"],
        "limits": run["limits"]["status"] if run.get("limits") else "none",
    }
    return "".join(f"{key}={_one_line(value)}\n" for key, value in values.items())


def _append(path_text: str | None, content: str) -> str | None:
    """
        Append to a file named by an environment variable.

        Parameters
        ----------
        path_text : str | None
            The file, or None when the variable is not set.
        content : str
            Text to append.

        Returns
        ----------
        str | None
            The problem, or None on success (or when there is no file).
    """
    if not path_text:
        return None
    try:
        with Path(path_text).open("a", encoding="utf-8") as stream:
            stream.write(content)
    except OSError as error:
        return f"cannot write {path_text}: {error.strerror}"
    return None


def write_github_files(environment: Mapping[str, str], report: Mapping[str, Any], codes: Mapping[str, str]) -> list[str]:
    """
        Under GitHub Actions, append the job summary to $GITHUB_STEP_SUMMARY and the outputs to $GITHUB_OUTPUT
        (only the files that are defined; nothing outside GitHub Actions).

        Parameters
        ----------
        environment : Mapping[str, str]
            Process environment.
        report : Mapping[str, Any]
            The JSON report (contract v1).
        codes : Mapping[str, str]
            Display code by rule ID.

        Returns
        ----------
        list[str]
            Problems met (empty on success).
    """
    if not in_github_actions(environment):
        return []
    problems: list[str | None] = [
        _append(environment.get(STEP_SUMMARY_VARIABLE), step_summary(report, codes)),
        _append(environment.get(OUTPUT_VARIABLE), step_outputs(report)),
    ]
    return [problem for problem in problems if problem is not None]
