from dataclasses import dataclass

from sources.services import Services
from sources.ui.backend.check import CheckBackend
from sources.ui.backend.core import CoreBackend
from sources.ui.backend.fixes import FixesBackend
from sources.ui.backend.insights import InsightsBackend
from sources.ui.backend.live import LiveBackend
from sources.ui.backend.project import ProjectBackend
from sources.ui.backend.rules import RulesBackend
from sources.ui.backend.system import SystemBackend
from sources.ui.children import ChildLauncher


@dataclass
class Backend:
    """
        Every call of the UI to JCCS code, one object per area (plan 17 section 3.1, UIQ-15): tests replace any of
        them with a fake.
        (dataclass)

        Attributes
        ----------
        core : CoreBackend
            Shell: global directory, discovery, command lines.
        check : CheckBackend
            Check, findings, file, exports (ui/04 sections 2 to 6).
        fixes : FixesBackend
            Fix session, per-hunk apply, journals, rollback (ui/04 section 7).
        live : LiveBackend
            Live mode (ui/05).
        rules : RulesBackend
            Rules and explanations (ui/06).
        insights : InsightsBackend
            History, stats, score (ui/07).
        project : ProjectBackend
            Projects, configuration, init, presets, maintenance, paths (ui/08).
        system : SystemBackend
            Doctor, update, self-test, info, shell, logs (ui/09).
    """

    core: CoreBackend
    check: CheckBackend
    fixes: FixesBackend
    live: LiveBackend
    rules: RulesBackend
    insights: InsightsBackend
    project: ProjectBackend
    system: SystemBackend

    @classmethod
    def engine(cls, services: Services, launcher: ChildLauncher | None = None) -> "Backend":
        """
            The production backend over the real JCCS code.

            Parameters
            ----------
            services : Services
                Seams of the UI process.
            launcher : ChildLauncher | None
                Child launcher (default: subprocess).

            Returns
            ----------
            Backend
                The backend.
        """
        core: CoreBackend = CoreBackend(services, launcher)
        return cls(
            core=core,
            check=CheckBackend(services),
            fixes=FixesBackend(services, core),
            live=LiveBackend(services, core),
            rules=RulesBackend(services, core),
            insights=InsightsBackend(services, core),
            project=ProjectBackend(services, core),
            system=SystemBackend(services, core),
        )
