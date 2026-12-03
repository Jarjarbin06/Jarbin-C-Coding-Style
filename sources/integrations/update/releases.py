import json
import re
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from sources.constants import PROGRAM_NAME, PROGRAM_VERSION
from sources.errors.exceptions import ProjectEnvironmentError


# PyPI distribution of JCCS (plan 12, DIST-02).
DISTRIBUTION_NAME: str = "jarbin-c-coding-style"

# GitHub repository of JCCS (owner/name).
GITHUB_REPOSITORY: str = "Jarjarbin06/Jarbin-C-Coding-Style"

# Default service URLs; each can be replaced by an environment variable (mirrors, offline tests with file://).
PYPI_URL_VARIABLE: str = "JCCS_PYPI_URL"
GITHUB_API_URL_VARIABLE: str = "JCCS_GITHUB_API_URL"
GITHUB_RAW_URL_VARIABLE: str = "JCCS_GITHUB_RAW_URL"
DEFAULT_PYPI_URL: str = "https://pypi.org/pypi"
DEFAULT_GITHUB_API_URL: str = "https://api.github.com"
DEFAULT_GITHUB_RAW_URL: str = "https://raw.githubusercontent.com"

# Optional token for the GitHub API rate limit (sent to the GitHub API host only, never printed).
GITHUB_TOKEN_VARIABLE: str = "GITHUB_TOKEN"

# URL schemes accepted for the service URLs.
ALLOWED_SCHEMES: tuple[str, ...] = ("https://", "http://", "file://")

# Longest time given to one request, in seconds.
HTTP_TIMEOUT: float = 15.0

# Largest response accepted, in bytes.
MAX_RESPONSE_SIZE: int = 200 * 1024 * 1024

# Version: X.Y.Z, optionally a pre-release (semver `-beta.1`, `-rc.2`, or PEP 440 `b1`, `rc2`, `a1`).
VERSION_PATTERN: re.Pattern[str] = re.compile(
    r"^v?(\d+)\.(\d+)\.(\d+)(?:[-.]?(alpha|beta|rc|a|b|c|pre|preview)[-.]?(\d+)?)?$", re.IGNORECASE,
)

# Rank of each pre-release label (a final release ranks above every pre-release).
PRERELEASE_RANK: dict[str, int] = {"alpha": 0, "a": 0, "beta": 1, "b": 1, "pre": 1, "preview": 1, "rc": 2, "c": 2}

# Rank of a final release.
FINAL_RANK: int = 3

# Fetches a URL and returns its body (injectable for tests).
Fetcher = Callable[[str], bytes]


@dataclass(frozen=True, slots=True, order=True)
class Version:
    """
        A release version, ordered (pre-releases before the final release).
        (dataclass)

        Attributes
        ----------
        key : tuple[int, int, int, int, int]
            (major, minor, patch, pre-release rank, pre-release number).
        text : str
            Normalised text (without a leading "v").
    """

    key: tuple[int, int, int, int, int]
    text: str = field(compare=False)

    @property
    def prerelease(self) -> bool:
        """
            Whether this is a pre-release (beta channel only).

            Returns
            ----------
            bool
                True for alpha, beta and release candidates.
        """
        return self.key[3] != FINAL_RANK


def parse_release_version(text: str) -> Version | None:
    """
        Parse a release version or tag.

        Parameters
        ----------
        text : str
            e.g. "2.1.0", "v2.1.0", "2.1.0-beta.1", "2.1.0rc2".

        Returns
        ----------
        Version | None
            The version, or None when the text is not a release version.
    """
    match: re.Match[str] | None = VERSION_PATTERN.match(text.strip())
    if match is None:
        return None
    major, minor, patch, label, number = match.groups()
    rank: int = FINAL_RANK if label is None else PRERELEASE_RANK[label.lower()]
    return Version((int(major), int(minor), int(patch), rank, int(number or 0)), text.strip().removeprefix("v").removeprefix("V"))


@dataclass(frozen=True, slots=True)
class Release:
    """
        One published release.
        (dataclass)

        Attributes
        ----------
        version : Version
            Its version.
        tag : str
            Git tag (e.g. "v2.1.0").
        prerelease : bool
            Whether it belongs to the beta channel only.
        assets : Mapping[str, str]
            Download URL by asset name (GitHub releases).
    """

    version: Version
    tag: str
    prerelease: bool
    assets: Mapping[str, str] = field(default_factory=dict)


def service_url(environment: Mapping[str, str], variable: str, default: str) -> str:
    """
        Base URL of a service, from its environment variable or the default.

        Parameters
        ----------
        environment : Mapping[str, str]
            Process environment.
        variable : str
            Variable name.
        default : str
            Default URL.

        Returns
        ----------
        str
            The URL, without a trailing slash.

        Raises
        ----------
        ProjectEnvironmentError
            The variable holds an unsupported scheme.
    """
    url: str = environment.get(variable) or default
    if not url.startswith(ALLOWED_SCHEMES):
        raise ProjectEnvironmentError(f"{variable} must be an http(s) or file URL.")
    return url.rstrip("/")


def http_fetcher(environment: Mapping[str, str]) -> Fetcher:
    """
        Fetcher using the standard library (proxies from the environment, TLS verification on, timeout, size
        cap). The GitHub token, when set, is sent to the GitHub API host only.

        Parameters
        ----------
        environment : Mapping[str, str]
            Process environment.

        Returns
        ----------
        Fetcher
            The fetcher.
    """
    token: str | None = environment.get(GITHUB_TOKEN_VARIABLE)
    api: str = service_url(environment, GITHUB_API_URL_VARIABLE, DEFAULT_GITHUB_API_URL)

    def fetch(url: str) -> bytes:
        if not url.startswith(ALLOWED_SCHEMES):
            raise ProjectEnvironmentError(f"Refusing to fetch '{url}'.")
        headers: dict[str, str] = {"User-Agent": f"{PROGRAM_NAME}/{PROGRAM_VERSION}"}
        if token and url.startswith(api + "/") and url.startswith("https://"):
            headers["Authorization"] = f"Bearer {token}"
        request: urllib.request.Request = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT) as response:
                body: bytes = response.read(MAX_RESPONSE_SIZE + 1)
        except urllib.error.HTTPError as error:
            raise ProjectEnvironmentError(f"Cannot download {url.split('?')[0]}: HTTP {error.code}.") from None
        except (urllib.error.URLError, OSError, ValueError) as error:
            reason: Any = getattr(error, "reason", error)
            raise ProjectEnvironmentError(f"Cannot reach {url.split('?')[0]}: {reason}.", "Check the network connection (and the proxy variables).") from None
        if len(body) > MAX_RESPONSE_SIZE:
            raise ProjectEnvironmentError(f"Response from {url.split('?')[0]} is too large.")
        return body

    return fetch


def _json(fetch: Fetcher, url: str) -> Any:
    """
        Fetch and decode a JSON document.

        Parameters
        ----------
        fetch : Fetcher
            The fetcher.
        url : str
            The URL.

        Returns
        ----------
        Any
            The document.

        Raises
        ----------
        ProjectEnvironmentError
            Network failure or invalid JSON.
    """
    try:
        return json.loads(fetch(url).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise ProjectEnvironmentError(f"Invalid answer from {url}.") from None


def pypi_releases(fetch: Fetcher, environment: Mapping[str, str]) -> list[Release]:
    """
        Releases published on PyPI (yanked files ignored).

        Parameters
        ----------
        fetch : Fetcher
            The fetcher.
        environment : Mapping[str, str]
            Process environment (service URL).

        Returns
        ----------
        list[Release]
            The releases.
    """
    document: Any = _json(fetch, f"{service_url(environment, PYPI_URL_VARIABLE, DEFAULT_PYPI_URL)}/{DISTRIBUTION_NAME}/json")
    releases: list[Release] = []
    for text, files in (document.get("releases") or {}).items():
        version: Version | None = parse_release_version(text)
        if version is None or not files or all(item.get("yanked") for item in files):
            continue
        releases.append(Release(version, f"v{version.text}", version.prerelease))
    return releases


def github_releases(fetch: Fetcher, environment: Mapping[str, str]) -> list[Release]:
    """
        Releases published on GitHub (drafts ignored), with their assets.

        Parameters
        ----------
        fetch : Fetcher
            The fetcher.
        environment : Mapping[str, str]
            Process environment (service URL).

        Returns
        ----------
        list[Release]
            The releases.
    """
    document: Any = _json(fetch, f"{service_url(environment, GITHUB_API_URL_VARIABLE, DEFAULT_GITHUB_API_URL)}/repos/{GITHUB_REPOSITORY}/releases?per_page=100")
    releases: list[Release] = []
    for item in document if isinstance(document, list) else []:
        version: Version | None = parse_release_version(str(item.get("tag_name", "")))
        if version is None or item.get("draft"):
            continue
        assets: dict[str, str] = {str(asset.get("name")): str(asset.get("browser_download_url")) for asset in item.get("assets") or []}
        releases.append(Release(version, str(item["tag_name"]), bool(item.get("prerelease")) or version.prerelease, assets))
    return releases


def git_tag_releases(tags: list[str]) -> list[Release]:
    """
        Releases of a git checkout, from its `v*` tags.

        Parameters
        ----------
        tags : list[str]
            Tag names.

        Returns
        ----------
        list[Release]
            The releases.
    """
    releases: list[Release] = []
    for tag in tags:
        version: Version | None = parse_release_version(tag)
        if version is not None:
            releases.append(Release(version, tag, version.prerelease))
    return releases


def select_latest(releases: list[Release], *, beta: bool) -> Release | None:
    """
        Most recent release of a channel (stable: no pre-release; beta: everything).

        Parameters
        ----------
        releases : list[Release]
            Available releases.
        beta : bool
            Whether pre-releases are allowed.

        Returns
        ----------
        Release | None
            The release, or None when there is none.
    """
    candidates: list[Release] = [release for release in releases if beta or not release.prerelease]
    return max(candidates, key=lambda release: release.version) if candidates else None


def find_release(releases: list[Release], text: str) -> Release | None:
    """
        Release of an exact version (any channel).

        Parameters
        ----------
        releases : list[Release]
            Available releases.
        text : str
            Version or tag.

        Returns
        ----------
        Release | None
            The release, or None.
    """
    wanted: Version | None = parse_release_version(text)
    if wanted is None:
        return None
    return next((release for release in releases if release.version == wanted), None)


def changelog_section(changelog: str, version: Version) -> str | None:
    """
        Section of a CHANGELOG.md for a version: from its `## ...` heading (`## 2.1.0`, `## [2.1.0] - date`,
        `## v2.1.0`) to the next `## ` heading.

        Parameters
        ----------
        changelog : str
            The changelog.
        version : Version
            The version.

        Returns
        ----------
        str | None
            The section (heading included), or None when the version has none.
    """
    lines: list[str] = changelog.splitlines()
    heading: re.Pattern[str] = re.compile(r"^##\s+\[?v?" + re.escape(version.text) + r"\]?(\s|$)")
    for index, line in enumerate(lines):
        if heading.match(line):
            end: int = next((position for position in range(index + 1, len(lines)) if lines[position].startswith("## ")), len(lines))
            return "\n".join(lines[index:end]).strip() + "\n"
    return None


def release_notes(fetch: Fetcher, environment: Mapping[str, str], release: Release) -> str:
    """
        Notes of a release: its section of the CHANGELOG.md published at its tag.

        Parameters
        ----------
        fetch : Fetcher
            The fetcher.
        environment : Mapping[str, str]
            Process environment (service URL).
        release : Release
            The release.

        Returns
        ----------
        str
            The notes.

        Raises
        ----------
        ProjectEnvironmentError
            The changelog cannot be downloaded or has no section for the version.
    """
    base: str = service_url(environment, GITHUB_RAW_URL_VARIABLE, DEFAULT_GITHUB_RAW_URL)
    text: str = fetch(f"{base}/{GITHUB_REPOSITORY}/{release.tag}/CHANGELOG.md").decode("utf-8", "replace")
    section: str | None = changelog_section(text, release.version)
    if section is None:
        raise ProjectEnvironmentError(f"CHANGELOG.md of {release.tag} has no section for {release.version.text}.")
    return section
