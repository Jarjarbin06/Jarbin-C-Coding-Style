from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from sources.analysis.project import ProjectContext, build_project_context
from sources.configs.project import ProjectConfig, ensure_project_directory, find_project_root, load_project_config
from sources.engine.outcome import evaluate_outcome
from sources.engine.plan import ActivePlan, build_plan
from sources.engine.runner import RunResult, run_plan
from sources.engine.scanner import LoadedFiles, discover_files, load_files
from sources.enums import ExitCode
from sources.errors.exceptions import ProjectEnvironmentError
from sources.rules.catalog import RuleCatalog
from sources.utils.globs import match_any_glob


@dataclass(frozen=True, slots=True)
class CheckReport:
    """
        Everything a `check` run produced, for the output layer.
        (dataclass)

        Attributes
        ----------
        root : Path
            Project root.
        config : ProjectConfig
            Configuration used.
        catalog : RuleCatalog
            Known rules.
        plan : ActivePlan
            Rules that ran.
        project : ProjectContext
            The project, as loaded in memory.
        result : RunResult
            Diagnostics and counters.
        exit_code : ExitCode
            Outcome of the run.
    """

    root: Path
    config: ProjectConfig
    catalog: RuleCatalog
    plan: ActivePlan
    project: ProjectContext
    result: RunResult
    exit_code: ExitCode


def _relative_targets(root: Path, targets: Iterable[Path]) -> list[str]:
    """
        Turn target paths (files or directories) into project-relative POSIX prefixes.

        Parameters
        ----------
        root : Path
            Project root.
        targets : Iterable[Path]
            Paths given by the user.

        Returns
        ----------
        list[str]
            Relative paths ("" for the root itself).

        Raises
        ----------
        ProjectEnvironmentError
            A target is outside the project.
    """
    relative: list[str] = []
    for target in targets:
        resolved: Path = target.resolve()
        try:
            part: str = resolved.relative_to(root).as_posix()
        except ValueError:
            raise ProjectEnvironmentError(f"'{target}' is outside the project root '{root}'.") from None
        relative.append("" if part == "." else part)
    return relative


def check_project(
        start: Path,
        *,
        targets: Iterable[Path] = (),
        only: Iterable[str] = (),
        argument_overrides: Mapping[str, Mapping[str, str]] | None = None,
        strict_heuristics: bool | None = None,
        create_project_directory: bool = True,
    ) -> CheckReport:
    """
        Check a project end to end: find the root, create `.JCCS` if needed, load the config and the rules,
        load every project file in memory (project context), run the active rules on the files to analyse and
        compute the exit code.

        Parameters
        ----------
        start : Path
            Directory inside the project.
        targets : Iterable[Path]
            Files or directories to analyse (default: the whole project); the context always holds every file.
        only : Iterable[str]
            Selectors replacing the active rule set.
        argument_overrides : Mapping[str, Mapping[str, str]] | None
            Raw rule argument values by rule ID or alias.
        strict_heuristics : bool | None
            Overrides the config value when not None.
        create_project_directory : bool
            Whether `.JCCS` is created when missing.

        Returns
        ----------
        CheckReport
            The report.

        Raises
        ----------
        ProjectConfigError
            The project config is invalid.
        RuleDefinitionError
            A rule file is invalid.
        UnknownSelectorError
            A selector matches nothing.
        ProjectEnvironmentError
            The project cannot be read or `.JCCS` cannot be created.
    """
    root: Path = find_project_root(start)
    builtin: RuleCatalog = RuleCatalog.load()
    directory: Path | None = ensure_project_directory(root, builtin.rules.values()) if create_project_directory else None
    config: ProjectConfig = load_project_config(directory)
    custom: Path | None = config.custom_rules_directory
    catalog: RuleCatalog = RuleCatalog.load([custom]) if custom is not None and custom.is_dir() else builtin
    plan: ActivePlan = build_plan(catalog, config, only=only, argument_overrides=argument_overrides)
    paths: list[str] = discover_files(root, exclude=config.exclude, use_gitignore=config.use_gitignore)
    loaded: LoadedFiles = load_files(root, paths, max_file_size=config.max_file_size)
    project: ProjectContext = build_project_context(loaded.contents, root=str(root), skipped=loaded.skipped)
    prefixes: list[str] = _relative_targets(root, targets)
    analysed: list[str] = [
        path for path in project.files
        if (not prefixes or any(not prefix or path == prefix or path.startswith(prefix + "/") for prefix in prefixes))
        and (not config.include or match_any_glob(path, config.include))
    ]
    result: RunResult = run_plan(plan, project, analysed)
    strict: bool = config.strict_heuristics if strict_heuristics is None else strict_heuristics
    exit_code: ExitCode = evaluate_outcome(result.diagnostics, fail_on=config.fail_on, max_errors=config.max_errors, strict_heuristics=strict)
    return CheckReport(root, config, catalog, plan, project, result, exit_code)
