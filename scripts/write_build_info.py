"""
    Write sources/build_info.json for a release (PyPI or GitHub release), so that `jccs info --build` knows where
    an installation without git comes from. Called by the release pipeline (plan 12):

        python scripts/write_build_info.py --source pypi --date 2026-12-02T10:00:00Z --commit <sha>
"""
import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sources.constants import PROGRAM_VERSION  # noqa: E402
from sources.utils.build_info import BUILD_INFO_FILE, RELEASE_SOURCES, write_build_info  # noqa: E402


def main() -> int:
    """
        Parse the arguments and write the file.

        Returns
        ----------
        int
            Exit code.
    """
    parser: argparse.ArgumentParser = argparse.ArgumentParser(description="Write sources/build_info.json for a release.")
    parser.add_argument("--source", required=True, choices=sorted(RELEASE_SOURCES))
    parser.add_argument("--version", default=PROGRAM_VERSION)
    parser.add_argument("--date", default=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    parser.add_argument("--commit", default="unknown")
    parser.add_argument("--output", type=Path, default=BUILD_INFO_FILE)
    arguments: argparse.Namespace = parser.parse_args()
    write_build_info(arguments.output, source=arguments.source, version=arguments.version, date=arguments.date, commit=arguments.commit)
    print(arguments.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
