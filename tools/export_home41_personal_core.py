#!/usr/bin/env python3
"""HOME 4.1.0 research SQLite projection; original inputs never modified."""
import argparse
import collections
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from audit_home41_personal_data import MANIFEST, parse, selftest

PRIORITY=(7,5,2,4,3,1)
EXPECTED={0:(1479,72250),1:(1109,38083),2:(1192,66463),3:(1276,11075),4:(560,29625),5:(1424,76796),7:(1445,66192)}
SELECTED={7:594,5:623,2:181,4:68,3:6,1:6}
COMMON=("species","form","raw_flag2","type1","type2","ability1","ability2","ability_h","hp","atk","def","spa","spd","spe","gender_raw","growth","color_candidate","height","weight","hatch_candidate","friendship")

def require(condition,message):
    if not condition:
        raise ValueError(message)

def mask(ids):
    return sum(1<<i for i in ids)

def level_move(mode,c):
    return (c[1],c[0]) if mode==3 else (c[0],c[1])

def signature(mode,row):
    return tuple(row[i] for i in range(3,21)),tuple(level_move(mode,c) for c in row[21])

def semantics(mode,level):
    if 0<=level<=100: return level,"level_move","ordinary_reference"
    if level==101: return None,"special_101","unresolved_source"
    if level==102 and mode==7: return 0,"level_zero","reference_equivalent"
    if level==102 and mode==5: return None,"reminder","reference_equivalent"
    return None,"unknown_special","unresolved"

def provenance(g,indices):
    k=g[0],g[1]
    eligible=[(m,*indices[m][k]) for m in PRIORITY if k in indices[m] and indices[m][k][1][2]]
    if not eligible:
        require(k==(0,0),"unmatched Global key: "+str(k))
        return None,[]
    matches=[(m,o) for m,o,r in eligible if signature(0,g)==signature(m,r)]
    m,o,r=eligible[0]
    require((m,o) in matches,"Global priority mismatch: "+str(k))
    return (m,o),matches

def check_row(mode,r):
    allowed=set(range(25 if mode in (5,7) else 22))
    require(set(r["present_fields"])<=allowed,"unknown parent field")
    require(21 in r["present_fields"],"missing learnset vector")
    require(r[0]<=1025 and r[1]<=27,"key outside native bounds")
    for ids in r["child_present_fields"]:
        require(set(ids)<=({0,1,2} if mode in (3,7) else {0,1}),"unknown child field")
    if mode==7:
        require(r[23] in (0,1) and r[24] in (0,1),"ZA nonboolean flag")

def load(source):
    rows={}; resources=[]
    for mode,name,size,sha in MANIFEST:
        path=source/(name+"_personal_total.perbin")
        raw=path.read_bytes()
        blob=hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()
        require(len(raw)==size and blob==sha,"identity mismatch: "+name)
        rs=parse(raw,mode=mode)
        require((len(rs),sum(len(r[21]) for r in rs))==EXPECTED[mode],"count mismatch: "+name)
        require(len({(r[0],r[1]) for r in rs})==len(rs),"duplicate key: "+name)
        for r in rs: check_row(mode,r)
        rows[mode]=rs
        resources.append((mode,name,path.name,len(raw),blob,hashlib.sha256(raw).hexdigest()))
    return rows,resources

SCHEMA="""
CREATE TABLE resource(mode INTEGER PRIMARY KEY,name TEXT NOT NULL,path TEXT NOT NULL,byte_count INTEGER NOT NULL,git_blob TEXT NOT NULL,sha256 TEXT NOT NULL);
CREATE TABLE personal(mode INTEGER NOT NULL,ordinal INTEGER NOT NULL,
 species INTEGER NOT NULL,form INTEGER NOT NULL,raw_flag2 INTEGER NOT NULL,
 type1 INTEGER NOT NULL,type2 INTEGER NOT NULL,ability1 INTEGER NOT NULL,ability2 INTEGER NOT NULL,ability_h INTEGER NOT NULL,
 hp INTEGER NOT NULL,atk INTEGER NOT NULL,def INTEGER NOT NULL,spa INTEGER NOT NULL,spd INTEGER NOT NULL,spe INTEGER NOT NULL,
 gender_raw INTEGER NOT NULL,growth INTEGER NOT NULL,color_candidate INTEGER NOT NULL,height INTEGER NOT NULL,weight INTEGER NOT NULL,hatch_candidate INTEGER NOT NULL,friendship INTEGER NOT NULL,
 raw22 INTEGER,raw23 INTEGER,raw24 INTEGER,presence_mask INTEGER NOT NULL,
 PRIMARY KEY(mode,ordinal),UNIQUE(mode,species,form),FOREIGN KEY(mode) REFERENCES resource(mode));
CREATE TABLE provenance(global_mode INTEGER NOT NULL CHECK(global_mode=0),global_ordinal INTEGER NOT NULL,source_mode INTEGER NOT NULL,source_ordinal INTEGER NOT NULL,
 PRIMARY KEY(global_mode,global_ordinal),FOREIGN KEY(global_mode,global_ordinal) REFERENCES personal(mode,ordinal),FOREIGN KEY(source_mode,source_ordinal) REFERENCES personal(mode,ordinal));
CREATE TABLE provenance_match(global_mode INTEGER NOT NULL CHECK(global_mode=0),global_ordinal INTEGER NOT NULL,source_mode INTEGER NOT NULL,source_ordinal INTEGER NOT NULL,
 PRIMARY KEY(global_mode,global_ordinal,source_mode),FOREIGN KEY(global_mode,global_ordinal) REFERENCES personal(mode,ordinal),FOREIGN KEY(source_mode,source_ordinal) REFERENCES personal(mode,ordinal));
CREATE TABLE learnset(mode INTEGER NOT NULL,ordinal INTEGER NOT NULL,child_ordinal INTEGER NOT NULL,
 raw0 INTEGER NOT NULL,raw1 INTEGER NOT NULL,raw2 INTEGER NOT NULL,presence_mask INTEGER NOT NULL,
 move_id INTEGER NOT NULL,raw_level INTEGER NOT NULL,normalized_level INTEGER,source_kind TEXT NOT NULL,semantic_status TEXT NOT NULL,
 raw_mastery INTEGER,raw_plus INTEGER,resolved_mode INTEGER,
 PRIMARY KEY(mode,ordinal,child_ordinal),FOREIGN KEY(mode,ordinal) REFERENCES personal(mode,ordinal),FOREIGN KEY(resolved_mode) REFERENCES resource(mode));
CREATE INDEX learnset_move ON learnset(mode,move_id);
CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE VIEW game_schema AS SELECT *,CASE WHEN mode=5 THEN raw22 END AS dex_paldea,CASE WHEN mode=5 THEN raw23 END AS dex_kitakami,CASE WHEN mode=5 THEN raw24 END AS dex_blueberry,CASE WHEN mode=7 THEN raw22 END AS dex_index,CASE WHEN mode=7 THEN raw23 END AS za_flag23_candidate,CASE WHEN mode=7 THEN raw24 END AS za_flag24_candidate FROM personal;
"""
def build(db,rows,resources):
    db.execute("PRAGMA foreign_keys=ON")
    db.executescript(SCHEMA)
    db.executemany("INSERT INTO resource VALUES(?,?,?,?,?,?)",resources)
    indices={m:{(r[0],r[1]):(o,r) for o,r in enumerate(rs)} for m,rs in rows.items()}
    db.executemany("INSERT INTO personal VALUES("+",".join("?" for _ in range(27))+")",
        ((m,o,*(r[i] for i in range(21)),*(r.get(i) for i in (22,23,24)),mask(r["present_fields"])) for m,rs in rows.items() for o,r in enumerate(rs)))
    chosen={}; counts=collections.Counter(); ambiguous=0
    for o,g in enumerate(rows[0]):
        selected,matches=provenance(g,indices)
        if selected is None: continue
        m,so=selected
        chosen[o]=m
        counts[m]+=1
        ambiguous+=len(matches)>1
        db.execute("INSERT INTO provenance VALUES(0,?,?,?)",(o,m,so))
        db.executemany("INSERT INTO provenance_match VALUES(0,?,?,?)",((o,cm,co) for cm,co in matches))
    require(dict(counts)==SELECTED,"source distribution mismatch")
    def children():
        for m,rs in rows.items():
            for o,r in enumerate(rs):
                resolved=chosen.get(o) if m==0 else m
                for j,(c,ids) in enumerate(zip(r[21],r["child_present_fields"])):
                    level,move=level_move(m,c)
                    norm,kind,status=semantics(resolved,level)
                    yield (m,o,j,*c,mask(ids),move,level,norm,kind,status,c[2] if m==3 else None,c[2] if m==7 else None,resolved)
    db.executemany("INSERT INTO learnset VALUES("+",".join("?" for _ in range(15))+")",children())
    report={"version":"4.1.0","schema":"candidate-v0.5","personal":8485,"learnset":360484,"global_provenance":1478,"global_ambiguous_matches":ambiguous,"global_selected":dict(counts),"semantic_validation":"partial","release_ready":False}
    for table,total in (("resource",7),("personal",8485),("learnset",360484),("provenance",1478)):
        require(db.execute("SELECT count(*) FROM "+table).fetchone()[0]==total,table+" count")
    require(db.execute("SELECT count(*) FROM learnset WHERE mode=0 AND raw_level=102 AND resolved_mode=7").fetchone()[0]==274,"Global ZA102")
    require(db.execute("SELECT count(*) FROM learnset WHERE mode=0 AND raw_level=102 AND resolved_mode=5").fetchone()[0]==245,"Global SV102")
    require(db.execute("SELECT count(*) FROM personal WHERE mode=7 AND raw23=1").fetchone()[0]==99,"ZA23")
    require(db.execute("SELECT count(*) FROM personal WHERE mode=7 AND raw24=1").fetchone()[0]==39,"ZA24")
    require(db.execute("PRAGMA integrity_check").fetchall()==[("ok",)],"integrity")
    require(not db.execute("PRAGMA foreign_key_check").fetchall(),"foreign key")
    db.execute("INSERT INTO metadata VALUES('audit',?)",(json.dumps(report,sort_keys=True),))
    return report

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--source",type=Path,required=True)
    ap.add_argument("--output",type=Path,required=True,help="SQLite output file")
    args=ap.parse_args()
    selftest()
    require(semantics(5,102)==(None,"reminder","reference_equivalent"),"SV102 test")
    require(semantics(7,102)==(0,"level_zero","reference_equivalent"),"ZA102 test")
    require(semantics(0,102)[0] is None and semantics(7,103)[0] is None,"unknown special test")
    require(level_move(3,(84,1,9))==(1,84),"PLA order test")
    out=args.output.resolve()
    source=args.source.resolve()
    require(out!=source and source not in out.parents,"output inside source")
    rows,resources=load(source)
    out.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix=out.name+".",suffix=".tmp",dir=out.parent)
    os.close(fd)
    try:
        db=sqlite3.connect(tmp)
        try:
            with db: report=build(db,rows,resources)
        finally: db.close()
        os.replace(tmp,out)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
    print(json.dumps(report,indent=2,sort_keys=True))

if __name__=="__main__":
    main()
