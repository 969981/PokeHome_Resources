"""Independent, read-only comparison of every stored row, schema and file bytes."""
import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3

TABLES = {
    "resource": "mode",
    "personal": "mode,ordinal",
    "provenance": "global_mode,global_ordinal",
    "provenance_match": "global_mode,global_ordinal,source_mode",
    "learnset": "mode,ordinal,child_ordinal",
    "metadata": "key",
}


def logical(path):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        schema = db.execute("SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name").fetchall()
        tables = {r[1] for r in schema if r[0] == "table" and not r[1].startswith("sqlite_")}
        assert tables == set(TABLES)
        result = {"schema": hashlib.sha256(json.dumps(schema, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest(),
                  "user_version": db.execute("PRAGMA user_version").fetchone()[0],
                  "application_id": db.execute("PRAGMA application_id").fetchone()[0],
                  "tables": {}}
        for table, order in TABLES.items():
            h = hashlib.sha256()
            count = 0
            for row in db.execute(f"SELECT * FROM {table} ORDER BY {order}"):
                h.update(json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n")
                count += 1
            result["tables"][table] = {"rows": count, "sha256": h.hexdigest()}
        return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("reference", type=Path)
    p.add_argument("actual", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    a, b = args.reference.read_bytes(), args.actual.read_bytes()
    la, lb = logical(args.reference), logical(args.actual)
    assert hashlib.sha256(args.reference.read_bytes()).digest() == hashlib.sha256(a).digest()
    assert hashlib.sha256(args.actual.read_bytes()).digest() == hashlib.sha256(b).digest()
    positions = []
    different = 0
    for i,(x,y) in enumerate(zip(a,b)):
        if x != y:
            different += 1
            if len(positions) < 32:
                positions.append({"offset": i, "reference": x, "actual": y})
    different += abs(len(a)-len(b))
    result = {"reference_sha256": hashlib.sha256(a).hexdigest(),
              "actual_sha256": hashlib.sha256(b).hexdigest(),
              "reference_size": len(a), "actual_size": len(b),
              "reference_header_sqlite_version": int.from_bytes(a[96:100], "big"),
              "actual_header_sqlite_version": int.from_bytes(b[96:100], "big"),
              "byte_difference_count": different, "first_differences": positions,
              "header_version_only": len(a)==len(b) and a[:96]==b[:96] and a[100:]==b[100:] and a[96:100]!=b[96:100],
              "logical_equal": la == lb, "byte_equal": a == b,
              "reference_logical": la, "actual_logical": lb}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({k:v for k,v in result.items() if not k.endswith("_logical")},sort_keys=True))
    print(json.dumps(la, sort_keys=True))
    if la != lb:
        raise SystemExit("Logical equivalence failed")
    print("All schema and stored table rows logically equivalent PASS")


if __name__ == "__main__":
    main()
