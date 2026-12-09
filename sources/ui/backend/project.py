from sources.services import Services
from sources.ui.backend.core import CoreBackend


class ProjectBackend:
    """
        Calls of the project screens to JCCS code (ui/08-project-and-setup.md, ui/02 section 10).

        Attributes
        ----------
        services : Services
            Seams of the UI process.
        core : CoreBackend
            Shell calls (child jobs, command lines).
    """

    def __init__(self, services: Services, core: CoreBackend) -> None:
        """
            Create the backend.

            Parameters
            ----------
            services : Services
                Seams of the UI process.
            core : CoreBackend
                Shell calls.

            Returns
            ----------
            None
                Nothing.
        """
        self.services: Services = services
        self.core: CoreBackend = core
