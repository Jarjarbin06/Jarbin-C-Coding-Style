import io
from collections.abc import Mapping, Sequence
from pathlib import Path

from sources.addons.discovery import AddonCandidate
from sources.application import main
from sources.services import Services
from tests.JT.ADDONS.sandbox import AddonSandbox


# Line of the fake addon manifest after which the `presets` field is added.
RULESETS_LINE: str = "    rulesets=\"rulesets\",\n"

# Presets written by `fake_with_presets` by default: a strict one with its own `[addon:<name>]` value, and one built
# on the vanilla epitech preset.
DEFAULT_PRESETS: Mapping[str, str] = {
    "strict": "[preset]\nname = strict\ndescription = Every {name} rule, no tolerance.\nschema = 2\n\n[jccs]\nfail_on = minor\n\n"
              "[addon:{name}]\n# Short lines.\nwidth = 60\n",
    "relaxed": "[preset]\nname = relaxed\ndescription = The {name} rules with the default settings.\nschema = 2\nextends = epitech\n",
}


def fake_with_presets(sandbox: AddonSandbox, name: str = "demo", version: str = "1.2.0", presets: Mapping[str, str] = DEFAULT_PRESETS) -> Path:
    """
        A copy of the fake addon of the API group that also ships presets (`presets="presets"` in its manifest).

        Parameters
        ----------
        sandbox : AddonSandbox
            The sandbox.
        name : str
            Addon name.
        version : str
            Distribution version.
        presets : Mapping[str, str]
            Preset files by name (`{name}` is replaced by the addon name).

        Returns
        ----------
        Path
            The source directory.
    """
    directory: Path = sandbox.fake(name, version, replace={RULESETS_LINE: RULESETS_LINE + "    presets=\"presets\",\n"})
    package: str = directory.name.split("-", 1)[1]
    folder: Path = directory / package / "presets"
    folder.mkdir()
    for preset, text in presets.items():
        (folder / f"{preset}.ini").write_text(text.replace("{name}", name), encoding="utf-8")
    return directory


def run_with_addons(argv: list[str], cwd: Path, env: Mapping[str, str], candidates: Sequence[AddonCandidate]) -> tuple[int, str, str]:
    """
        Run the entry point with injected addon candidates and in-memory streams.

        Parameters
        ----------
        argv : list[str]
            Command-line arguments.
        cwd : Path
            Working directory.
        env : Mapping[str, str]
            Environment variables.
        candidates : Sequence[AddonCandidate]
            Addons JCCS can see.

        Returns
        ----------
        tuple[int, str, str]
            Exit code, stdout and stderr.
    """
    out: io.StringIO = io.StringIO()
    err: io.StringIO = io.StringIO()
    code: int = main(argv, Services(io.StringIO(), out, err, dict(env), cwd, addon_candidates=tuple(candidates)))
    return code, out.getvalue(), err.getvalue()
