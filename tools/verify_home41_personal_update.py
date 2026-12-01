import argparse
import json
import pathlib
import shutil
import subprocess
import tempfile
from update_home41_personal_core import update, release_tag, REPO
from install_home41_personal_core import sha256

parser = argparse.ArgumentParser()
parser.add_argument("package", type=pathlib.Path)
args = parser.parse_args()
source = args.package
expected = json.loads((source / "manifest.json").read_text(encoding="utf-8"))["sha256"]

with tempfile.TemporaryDirectory(prefix="lgs35-update-") as tmp:
    root = pathlib.Path(tmp)
    calls = []

    def fake_download(command, check):
        assert check
        assert command[:4] == ["gh", "release", "download", release_tag(expected)]
        assert command[4:6] == ["--repo", REPO]
        assert command[6] == "--pattern" and command[8] == "--dir"
        filename = command[7]
        assert filename in ("manifest.json", expected + ".sqlite", "SHA256SUMS")
        calls.append(filename)
        shutil.copyfile(source / filename, pathlib.Path(command[9]) / filename)

    result = update(root, expected, fake_download)
    assert result["sha256"] == expected
    assert calls == ["manifest.json", expected + ".sqlite", "SHA256SUMS"]
    print("Exact release and asset selection PASS")
    target = root / "resources" / "personal"
    active = target / "manifest.json"
    original = active.read_bytes()
    assert sha256(target / (expected + ".sqlite")) == expected
    print("Verified activation PASS")

    def failed_download(command, check):
        if command[7].endswith(".sqlite"):
            raise subprocess.CalledProcessError(1, command)
        fake_download(command, check)

    try:
        update(root, expected, failed_download)
    except subprocess.CalledProcessError:
        pass
    else:
        raise AssertionError("Expected download failure")
    assert active.read_bytes() == original
    print("Failed download leaves activation unchanged PASS")

    def corrupt_download(command, check):
        fake_download(command, check)
        if command[7].endswith(".sqlite"):
            with (pathlib.Path(command[9]) / command[7]).open("ab") as stream:
                stream.write(b"corrupt")

    try:
        update(root, expected, corrupt_download)
    except ValueError:
        pass
    else:
        raise AssertionError("Corrupt download accepted")
    assert active.read_bytes() == original
    assert sha256(target / (expected + ".sqlite")) == expected
    print("Corrupt download leaves activation unchanged PASS")
    before = len(calls)
    try:
        update(root, "../invalid", fake_download)
    except ValueError:
        pass
    else:
        raise AssertionError("Invalid expected digest accepted")
    assert len(calls) == before
    print("Invalid digest rejected before network PASS")
print("5/5 pinned release update checks PASS")
