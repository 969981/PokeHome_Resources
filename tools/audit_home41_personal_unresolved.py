"""Read-only evidence audit. Correlations are not native field identities."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sqlite3
from contextlib import closing

FIELDS = ("type1", "type2", "ability1", "ability2", "ability_h",
          "hp", "atk", "def", "spa", "spd", "spe", "gender_raw", "growth",
          "color_candidate", "height", "weight", "hatch_candidate", "friendship")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def rows(conn, sql, params=()):
    return [dict(row) for row in conn.execute(sql, params)]


def audit(conn):
    za = rows(conn, "SELECT * FROM personal WHERE mode=7 ORDER BY species,form")
    lookup = {(r["species"], r["form"]): r for r in za}
    on = [r for r in za if r["raw_flag2"]]
    groups = {}
    for flag in ("raw23", "raw24"):
        marked = [r for r in za if r[flag]]
        groups[flag] = {
            "count": len(marked),
            "base": sum(r["form"] == 0 for r in marked),
            "native_flag2_nonzero": sum(bool(r["raw_flag2"]) for r in marked),
            "distinct_species": len({r["species"] for r in marked}),
            "physical_presence": sum(bool(r["presence_mask"] & (1 << int(flag[3:]))) for r in marked),
            "records": [
                {"species": r["species"], "form": r["form"],
                 "raw22": r["raw22"], "raw_flag2": r["raw_flag2"],
                 "presence_mask": r["presence_mask"],
                 "different_common_fields_from_base": [
                    field for field in FIELDS
                    if (r["species"], 0) in lookup and r[field] != lookup[r["species"], 0][field]
                 ],
                 "base_has_raw24": lookup.get((r["species"], 0), {}).get("raw24")}
                for r in marked
            ]
        }
    both_species = sorted({r["species"] for r in za if r["raw23"]} &
                          {r["species"] for r in za if r["raw24"]})
    plus = rows(conn, """SELECT p.species,p.form,p.raw_flag2,p.raw23,p.raw24,
                            l.child_ordinal,l.move_id,l.raw_level,l.raw_plus,l.presence_mask
                         FROM personal p JOIN learnset l
                         ON p.mode=l.mode AND p.ordinal=l.ordinal
                         WHERE p.mode=7 AND l.raw_plus=103
                         ORDER BY p.species,p.form,l.child_ordinal""")
    for r in plus:
        r["same_species_move_sources"] = rows(conn, """SELECT p.mode,p.form,p.raw_flag2,
                           l.raw_level,l.raw_plus,l.raw_mastery
                    FROM personal p JOIN learnset l ON p.mode=l.mode AND p.ordinal=l.ordinal
                    WHERE p.species=? AND l.move_id=?
                    ORDER BY p.mode,p.form,l.child_ordinal""", (r["species"], r["move_id"]))
    hatch = rows(conn, """SELECT species,form,raw_flag2,hatch_candidate,presence_mask
                          FROM personal WHERE mode=3 AND raw_flag2!=0 ORDER BY species,form""")
    hatch_hist = Counter()
    comparison = Counter()
    for r in hatch:
        hatch_hist[(r["hatch_candidate"], bool(r["presence_mask"] & (1<<19)))] += 1
        siblings = rows(conn, """SELECT mode,hatch_candidate,presence_mask
                             FROM personal WHERE mode IN (1,2,4,5,7)
                             AND species=? AND form=? AND raw_flag2!=0 ORDER BY mode""",
                        (r["species"], r["form"]))
        for s in siblings:
            comparison[(s["mode"], r["hatch_candidate"] == s["hatch_candidate"])] += 1
        r["same_key_other_modes"] = siblings
    assert len(za) == 1445 and len(on) == 594
    assert groups["raw23"]["count"] == 99 and groups["raw24"]["count"] == 39
    assert len(plus) == 22 and not any(r["raw_flag2"] for r in plus)
    assert len(hatch) == 318
    return {
        "status": "candidate_evidence_only",
        "za_flags": {"total": len(za), "flag2_nonzero": len(on),
                     "groups": groups, "shared_species": both_species,
                     "both_on_same_record": sum(bool(r["raw23"] and r["raw24"]) for r in za)},
        "za_plus103": {"rows": plus, "distinct_species": len({r["species"] for r in plus}),
                       "raw_plus_histogram": rows(conn, """SELECT p.raw_flag2,l.raw_plus,count(*) AS n
                         FROM personal p JOIN learnset l ON p.mode=l.mode AND p.ordinal=l.ordinal
                         WHERE p.mode=7 GROUP BY p.raw_flag2,l.raw_plus ORDER BY p.raw_flag2,l.raw_plus""")},
        "pla_hatch": {"cohort": len(hatch), "histogram": [
                        {"value": k[0], "physical_presence": k[1], "count": v}
                        for k,v in sorted(hatch_hist.items())],
                      "same_key_comparison": [
                        {"mode": k[0], "equal": k[1], "count": v}
                        for k,v in sorted(comparison.items())],
                      "records": hatch},
        "limitations": [
            "Only same-key correlations within HOME resource snapshots.",
            "raw_flag2 is not proof of playable availability.",
            "No original ELF consumer execution, no native names or gameplay semantics inferred.",
            "PLA sibling hatch values are not an independent PLA reference."
        ]
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    manifest = json.loads((args.package / "manifest.json").read_text(encoding="utf-8"))
    sha = manifest["sha256"]
    assert len(sha) == 64 and all(c in "0123456789abcdef" for c in sha)
    db = args.package / (sha + ".sqlite")
    assert db.stat().st_size == manifest["byteLength"] and digest(db) == sha
    assert manifest["schema"] == "candidate-v0.5" and manifest["gameVersion"] == "4.1.0"
    with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        report = audit(conn)
    assert digest(db) == sha
    report["database_sha256"] = sha
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({
        "za_flags": {k: {f: v[f] for f in ("count", "base", "distinct_species", "native_flag2_nonzero", "physical_presence")}
                     for k,v in report["za_flags"]["groups"].items()},
        "shared_species": report["za_flags"]["shared_species"],
        "plus103_rows": len(report["za_plus103"]["rows"]),
        "plus103_species": report["za_plus103"]["distinct_species"],
        "pla_hatch_histogram": report["pla_hatch"]["histogram"],
        "pla_same_key_comparison": report["pla_hatch"]["same_key_comparison"],
        "database_sha256": sha,
    }, sort_keys=True))
    print("LGS36 unresolved field evidence PASS")


if __name__ == "__main__":
    main()
