from sources.enums import ExitCode
from sources.errors.base import JccsError
from sources.errors.config import ConfigError
from sources.errors.environment import ProjectEnvironmentError


class AddonError(JccsError):
    """
        Base of the errors an addon defines that are neither configuration nor usage errors (plan 18, section 9.1).
        Re-exported by `jccs_api.errors`.
        (JException -> JccsError)

        Attributes
        ----------
        exit_code : ExitCode
            ExitCode.ENVIRONMENT by default.
    """

    exit_code: ExitCode = ExitCode.ENVIRONMENT


class AddonLoadError(ConfigError):
    """
        A manifest, a lazy reference, a rule file, a preset or a config key of an addon is invalid (plan 18, section
        9.2).
        (JException -> JccsError -> ConfigError)

        Attributes
        ----------
        exit_code : ExitCode
            Always ExitCode.CONFIG.
    """


class AddonApiError(AddonLoadError):
    """
        A manifest targets a version of `jccs_api` that the running JCCS does not provide (plan 18, section 8).
        (JException -> JccsError -> ConfigError -> AddonLoadError)

        Attributes
        ----------
        exit_code : ExitCode
            Always ExitCode.CONFIG.
    """


class AddonConflictError(ConfigError):
    """
        Two packages provide the same language, file kind claim, qualified name or rule code (plan 18, section 9.2).
        (JException -> JccsError -> ConfigError)

        Attributes
        ----------
        exit_code : ExitCode
            Always ExitCode.CONFIG.
    """


class AddonMissingError(ProjectEnvironmentError):
    """
        An enabled addon is not installed, or not in the required version range (plan 18, section 9.2).
        (JException -> JccsError -> ProjectEnvironmentError)

        Attributes
        ----------
        exit_code : ExitCode
            Always ExitCode.ENVIRONMENT.
    """
