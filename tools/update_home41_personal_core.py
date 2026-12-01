"""Fetch an explicitly approved PersonalDataCore candidate GitHub Release.

Require the full SHA256 obtained through a trusted channel. No unpinned latest
selection, no automatic trust of downloaded metadata, no overwrite of active DB.
"""
import argparse
import json
import pathlib
import re
import subprocess
import tempfile
from install_home41_personal_core import install

REPO = "969981/PokeHome_Resources"


def release_tag(expected):
    if not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise ValueError("Expected trusted SHA256 must be lowercase hex")
    return "personal-core-4.1.0-candidate-v0.5-" + expected[:12]


def update(data_root, expected, downloader=subprocess.run):
    tag = release_tag(expected)
    with tempfile.TemporaryDirectory(prefix="personal-release-") as tmp:
        package = pathlib.Path(tmp)
        for filename in ("manifest.json", expected + ".sqlite", "SHA256SUMS"):
            downloader(["gh", "release", "download", tag, "--repo", REPO,
                        "--pattern", filename, "--dir", str(package)], check=True)
        # SHA256SUMS is informational; trust comes from expected, not the package.
        return install(package, data_root, expected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", required=True, type=pathlib.Path)
    parser.add_argument("--expected-sha256", required=True)
    args = parser.parse_args()
    print(json.dumps(update(args.data_root, args.expected_sha256), sort_keys=True))


if __name__ == "__main__":
    main()
