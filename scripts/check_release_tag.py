"""Refuse to publish when the release tag and the package version disagree.

    python scripts/check_release_tag.py v0.13.0
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def package_version():
    text = (ROOT / "testthread" / "__init__.py").read_text(encoding="utf-8")
    return re.search(r'^__version__ = "([^"]+)"', text, re.MULTILINE).group(1)


def main(argv):
    tag = argv[1] if len(argv) > 1 else ""
    version = package_version()
    if tag.removeprefix("v") != version:
        print(
            f"The release tag is '{tag}' but the package version is {version}.\n"
            f"Change __version__ in testthread/__init__.py, or tag the release v{version}.",
            file=sys.stderr,
        )
        return 1
    print(f"Tag {tag} matches package version {version}.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
