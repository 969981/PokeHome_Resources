import argparse
import json
import pathlib
import shutil
import sqlite3
import tempfile
from contextlib import closing
from install_home41_personal_core import install, activate, sha256

parser = argparse.ArgumentParser()
parser.add_argument("package", type=pathlib.Path)
args = parser.parse_args()
package = args.package
metadata = json.loads((package / "manifest.json").read_text(encoding="utf-8"))
first = metadata["sha256"]
with tempfile.TemporaryDirectory(prefix="lgs34-install-") as tmp:
    root = pathlib.Path(tmp)
    data = root / "data"
    target = data / "resources" / "personal"
    assert install(package, data, first)["sha256"] == first
    assert sha256(target / (first + ".sqlite")) == first
    print("Initial installation PASS")
    assert install(package, data, first)["sha256"] == first
    print("Idempotence PASS")
    second_package = root / "synthetic"
    second_package.mkdir()
    db = second_package / "test.sqlite"
    shutil.copyfile(package / (first + ".sqlite"), db)
    # Test-only candidate revision: never published.
    with closing(sqlite3.connect(db)) as conn:
        conn.execute("PRAGMA user_version=1234")
        conn.commit()
    second = sha256(db)
    assert first != second
    db = db.rename(second_package / (second + ".sqlite"))
    updated = dict(metadata, sha256=second, byteLength=db.stat().st_size)
    (second_package / "manifest.json").write_text(json.dumps(updated), encoding="utf-8")
    install(second_package, data, second)
    assert json.loads((target / "manifest.json").read_text())["sha256"] == second
    assert sha256(target / (first + ".sqlite")) == first
    print("Version switch and old database preservation PASS")
    activate(data, first)
    assert json.loads((target / "manifest.json").read_text())["sha256"] == first
    print("Rollback PASS")
    try:
        install(second_package, data, first)
    except ValueError:
        pass
    else:
        raise AssertionError("Mismatched trusted SHA accepted")
    print("Wrong trusted digest rejected PASS")
    with db.open("ab") as f:
        f.write(b"tampered")
    try:
        install(second_package, data, second)
    except ValueError:
        pass
    else:
        raise AssertionError("Tampered resource accepted")
    assert json.loads((target / "manifest.json").read_text())["sha256"] == first
    assert sha256(target / (first + ".sqlite")) == first
    print("Tampering rejected; active resource unchanged PASS")
    activate(data, second)
    assert sha256(target / (second + ".sqlite")) == second
    print("Previously verified version reactivation PASS")
    assert sha256(package / (first + ".sqlite")) == first
    print("Original package unchanged PASS")
print("8/8 installer and rollback checks PASS")
