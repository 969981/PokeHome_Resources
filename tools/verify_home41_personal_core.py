#!/usr/bin/env python3
"""Read-only independent SQL validation of a finished candidate database."""
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3

EXPECTED={0:(1479,72250),1:(1109,38083),2:(1192,66463),3:(1276,11075),4:(560,29625),5:(1424,76796),7:(1445,66192)}
def verify(path):
    db=sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)
    try:
        results={}
        def check(name,sql,expected):
            actual=db.execute(sql).fetchall()
            if actual!=expected: raise ValueError(f"{name}: {actual!r} != {expected!r}")
            results[name]="pass"
        check("integrity","PRAGMA integrity_check",[("ok",)])
        check("foreign_keys","PRAGMA foreign_key_check",[])
        check("resources","SELECT count(*) FROM resource",[(7,)])
        check("parents","SELECT mode,count(*) FROM personal GROUP BY mode ORDER BY mode",[(m,v[0]) for m,v in EXPECTED.items()])
        check("children","SELECT mode,count(*) FROM learnset GROUP BY mode ORDER BY mode",[(m,v[1]) for m,v in EXPECTED.items()])
        check("global_sources","SELECT source_mode,count(*) FROM provenance GROUP BY source_mode ORDER BY source_mode",[(1,6),(2,181),(3,6),(4,68),(5,623),(7,594)])
        check("ambiguous_sources","SELECT count(*) FROM (SELECT global_ordinal FROM provenance_match GROUP BY global_ordinal HAVING count(*)>1)",[(30,)])
        check("selected_in_candidates","SELECT count(*) FROM provenance p LEFT JOIN provenance_match m ON p.global_mode=m.global_mode AND p.global_ordinal=m.global_ordinal AND p.source_mode=m.source_mode AND p.source_ordinal=m.source_ordinal WHERE m.source_mode IS NULL",[(0,)])
        check("source_key","SELECT count(*) FROM provenance v JOIN personal g ON g.mode=0 AND g.ordinal=v.global_ordinal JOIN personal p ON p.mode=v.source_mode AND p.ordinal=v.source_ordinal WHERE g.species<>p.species OR g.form<>p.form OR p.raw_flag2=0",[(0,)])
        check("source_scalars","SELECT count(*) FROM provenance v JOIN personal g ON g.mode=0 AND g.ordinal=v.global_ordinal JOIN personal p ON p.mode=v.source_mode AND p.ordinal=v.source_ordinal WHERE "+" OR ".join("g."+c+"<>p."+c for c in ("type1","type2","ability1","ability2","ability_h","hp","atk","def","spa","spd","spe","gender_raw","growth","color_candidate","height","weight","hatch_candidate","friendship")),[(0,)])
        check("global_sequence","SELECT count(*) FROM learnset g JOIN provenance v ON g.mode=0 AND g.ordinal=v.global_ordinal LEFT JOIN learnset s ON s.mode=v.source_mode AND s.ordinal=v.source_ordinal AND s.child_ordinal=g.child_ordinal WHERE s.child_ordinal IS NULL OR g.move_id<>s.move_id OR g.raw_level<>s.raw_level",[(0,)])
        check("global_sequence_reverse","SELECT count(*) FROM provenance v JOIN learnset s ON s.mode=v.source_mode AND s.ordinal=v.source_ordinal LEFT JOIN learnset g ON g.mode=0 AND g.ordinal=v.global_ordinal AND g.child_ordinal=s.child_ordinal WHERE g.child_ordinal IS NULL",[(0,)])
        check("child_mode_projection","SELECT count(*) FROM learnset WHERE move_id<>CASE WHEN mode=3 THEN raw0 ELSE raw1 END OR raw_level<>CASE WHEN mode=3 THEN raw1 ELSE raw0 END",[(0,)])
        check("absent_child_defaults","SELECT count(*) FROM learnset WHERE ((presence_mask&1)=0 AND raw0<>0) OR ((presence_mask&2)=0 AND raw1<>0) OR ((presence_mask&4)=0 AND raw2<>0)",[(0,)])
        check("global_102","SELECT resolved_mode,source_kind,normalized_level,count(*) FROM learnset WHERE mode=0 AND raw_level=102 GROUP BY 1,2,3 ORDER BY 1",[(5,"reminder",None,245),(7,"level_zero",0,274)])
        check("101_unresolved","SELECT count(*) FROM learnset WHERE raw_level=101 AND (normalized_level IS NOT NULL OR source_kind<>'special_101')",[(0,)])
        check("za_flags","SELECT raw23,raw24,count(*) FROM personal WHERE mode=7 GROUP BY 1,2 ORDER BY 1,2",[(0,0,1307),(0,1,39),(1,0,99)])
        check("za_plus103","SELECT count(*) FROM learnset WHERE mode=7 AND raw_plus=103",[(22,)])
        check("pla_zero_mastery","SELECT count(*) FROM learnset l JOIN personal p USING(mode,ordinal) WHERE l.mode=3 AND p.raw_flag2<>0 AND raw_level<=100 AND raw_mastery=0",[(19,)])
        check("default_global","SELECT count(*) FROM personal p LEFT JOIN provenance v ON p.mode=0 AND p.ordinal=v.global_ordinal WHERE p.mode=0 AND v.global_ordinal IS NULL AND p.species=0 AND p.form=0",[(1,)])
        report=json.loads(db.execute("SELECT value FROM metadata WHERE key='audit'").fetchone()[0])
        if report["release_ready"] or report["schema"]!="candidate-v0.5": raise ValueError("metadata contract")
        results["release_gate"]="pass"
        return {"checks":results,"passed":len(results),"sqlite_version":sqlite3.sqlite_version,"sha256":hashlib.sha256(path.read_bytes()).hexdigest(),"release_ready":False}
    finally:
        db.close()

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("database",type=Path)
    p.add_argument("--output",type=Path)
    a=p.parse_args()
    r=verify(a.database)
    s=json.dumps(r,indent=2,sort_keys=True)+"\n"
    if a.output: a.output.write_text(s,encoding="utf-8")
    print(s,end="")
