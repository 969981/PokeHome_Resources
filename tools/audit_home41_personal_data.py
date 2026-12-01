#!/usr/bin/env python3
"""Read-only HOME 4.1.0 research export. Unknown fields retain numeric IDs."""
import argparse, collections, hashlib, json, pathlib, sqlite3, sys
import struct as s

def parse(data, mode=None):
    def read(fmt,p):
        if p<0 or p+s.calcsize(fmt)>len(data): raise ValueError("out of bounds")
        return s.unpack_from(fmt,data,p)[0]
    def table(t):
        v=t-read("<i",t); size=read("<H",v); obj=read("<H",v+2)
        if size<4 or size%2 or v+size>len(data) or obj<4 or t+obj>len(data):
            raise ValueError("invalid table")
        return v,size,obj
    def present(t):
        v,size,obj=table(t)
        ids=[]
        for i in range((size-4)//2):
            x=read("<H",v+4+2*i)
            if x:
                if x<4 or x>=obj:raise ValueError("invalid field offset")
                ids.append(i)
        return ids
    def field(t,i,n):
        v,size,obj=table(t)
        if 4+2*i+2>size:return None
        x=read("<H",v+4+2*i)
        if not x:return None
        if x<4 or x+n>obj:raise ValueError("invalid field")
        return t+x
    def vector(t,i):
        p=field(t,i,4)
        if p is None:return []
        o=read("<I",p)
        if not o:raise ValueError("zero relative offset")
        v=p+o; n=read("<I",v)
        if n>(len(data)-v-4)//4:raise ValueError("invalid vector length")
        out=[]
        for j in range(n):
            q=v+4+4*j; d=read("<I",q)
            if not d:raise ValueError("zero record offset")
            out.append(q+d)
        return out
    def scalar(t,i,n):
        p=field(t,i,n)
        return 0 if p is None else read("<H" if n==2 else "<B",p)
    root=read("<I",0)
    if root<4:raise ValueError("invalid root")
    rows=[]
    for t in vector(root,0):
        d={i:scalar(t,i,2 if i in (0,1,5,6,7,17,18) else 1) for i in range(21)}
        children=vector(t,21)
        if mode is None:
            # Historical structural audit; retain its original synthetic contract.
            widths=(2,2,2)
        else:
            if mode not in (0,1,2,3,4,5,7): raise ValueError("unknown mode")
            widths=(2,1,1) if mode==3 else (1,2,1)
            if mode in (5,7):
                for i in (22,23,24):
                    d[i]=scalar(t,i,2 if mode==5 or i==22 else 1)
        d[21]=[tuple(scalar(c,i,widths[i]) for i in range(3)) for c in children]
        d["present_fields"]=present(t)
        d["child_present_fields"]=[present(c) for c in children]
        rows.append(d)
    return rows


MANIFEST = [
(0,"global",933580,"623aeda088291a66db281ff81ad69fe9c24a545f"),
(1,"beluga",507088,"1fe6d181a26fe556661616ea988ca211a05a87a3"),
(2,"orion",851972,"2832cfd5fe0e89f32aecad19f08dcccee7eb39f8"),
(3,"hayabusa",194260,"0f6c12fdeb26f61f480cc4a55e65b2896459f147"),
(4,"delphis",380908,"cff07a79afc90b37562fecf22f51727dbbac01a0"),
(5,"titan",991248,"d5d5d687345eef85466b7d7ee2d48674cbcf5a10"),
(7,"ikkaku",942164,"655d740f085eb576a56747bfc5e00dccadad5dae"),
]
def selftest():
    b=bytearray(168)
    def put(fmt,p,*v):s.pack_into(fmt,b,p,*v)
    put("<I",0,16);put("<3H",8,6,8,4);put("<iI",16,8,4)
    put("<II",24,1,60)
    put("<2H",36,48,12);put("<H",40,4);put("<H",42,6);put("<H",82,8)
    put("<iHHI",88,52,25,1,8)
    put("<II",104,1,28)
    put("<5H",120,10,10,4,6,8);put("<iHHH",136,16,33,5,9)
    d=parse(b)[0];assert d[0]==25 and d[1]==1 and d[21]==[(33,5,9)]
    assert d["present_fields"]==[0,1,21] and d["child_present_fields"]==[[0,1,2]]
    c=b[:];s.pack_into("<H",c,82,0);assert parse(c)[0][21]==[]
    c=b[:];s.pack_into("<H",c,94,0);d=parse(c)[0];assert d[1]==0 and 1 in d["present_fields"]
    c=b[:];s.pack_into("<H",c,42,0);d=parse(c)[0];assert d[1]==0 and 1 not in d["present_fields"]
    c=b[:];s.pack_into("<H",c,120,12);s.pack_into("<H",c,130,4);assert parse(c)[0]["child_present_fields"]==[[0,1,2,3]]
    bad=[b[:140]]
    for p,v in [(0,0xffffffff),(24,0xffffffff),(108,0xffffffff)]:
        c=bytearray(b);s.pack_into("<I",c,p,v);bad.append(c)
    c=b[:];s.pack_into("<H",c,120,12);s.pack_into("<H",c,130,65535);bad.append(c)
    for c in bad:
        try:parse(c)
        except ValueError:pass
        else:raise AssertionError("bad input accepted")
    print("11/11 synthetic structural checks passed")
def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--source",type=pathlib.Path,required=True)
    ap.add_argument("--output",type=pathlib.Path,required=True)
    args=ap.parse_args()
    selftest()
    out=args.output.resolve()
    if args.source.resolve()==out or args.source.resolve() in out.parents:
        raise ValueError("output inside source")
    out.mkdir(parents=True,exist_ok=True)
    report={"version":"4.1.0","schema":"candidate-v0.5","synthetic_checks":11,"resources":[]}
    all_rows=[]
    for mode,prefix,size,sha in MANIFEST:
        name=prefix+"_personal_total.perbin"
        entry={"mode":mode,"file":name,"expected_size":size,"expected_git_blob":sha}
        report["resources"].append(entry)
        try:
            raw=(args.source/name).read_bytes()
            entry["size"]=len(raw)
            entry["sha256"]=hashlib.sha256(raw).hexdigest()
            entry["git_blob"]=hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()
            if entry["size"]!=size or entry["git_blob"]!=sha:
                raise ValueError("resource identity mismatch")
            rows=parse(raw,mode=mode)
            if not rows:raise ValueError("empty record vector")
            counts=collections.Counter((d[0],d[1]) for d in rows)
            entry.update(records=len(rows),unique_species_form=len(counts),
                duplicate_keys=[{"species":k[0],"form":k[1],"count":v} for k,v in sorted(counts.items()) if v>1],
                species_min=min(d[0] for d in rows),species_max=max(d[0] for d in rows),
                form_min=min(d[1] for d in rows),form_max=max(d[1] for d in rows),
                outside_native_query_bounds=sum(d[0]>1025 or d[1]>27 for d in rows),
                nested_records=sum(len(d[21]) for d in rows),
                type_candidate_values=[sorted(set(d[i] for d in rows)) for i in (3,4)],
                growth_values=sorted(set(d[15] for d in rows)),
                field_value_ranges={str(i):[min(d[i] for d in rows),max(d[i] for d in rows)] for i in range(21)},
                present_counts={str(i):sum(i in d["present_fields"] for d in rows) for i in range(22)},
                explicit_zero_counts={str(i):sum(i in d["present_fields"] and d[i]==0 for d in rows) for i in range(21)},
                extra_parent_fields=sorted({i for d in rows for i in d["present_fields"] if i>(24 if mode in (5,7) else 21)}),
                known_extended_fields=sorted({i for d in rows for i in d["present_fields"] if 22<=i<=24 and mode in (5,7)}),
                extra_child_fields=sorted({i for d in rows for p in d["child_present_fields"] for i in p if i>(2 if mode in (3,7) else 1)}),
                status="decoded")
            # Preserve ordinal and duplicate records. Do not silently select a winner.
            all_rows.extend((mode,ordinal,d) for ordinal,d in enumerate(rows))
            (out/(prefix+".json")).write_text(json.dumps(rows,separators=(",",":")),encoding="utf-8")
        except (OSError,ValueError,struct_error) as exc:
            entry.update(status="failed",error=str(exc))
    report["decoded_files"]=sum(e["status"]=="decoded" for e in report["resources"])
    report["total_records"]=len(all_rows)
    report["total_nested_records"]=sum(len(d[21]) for _,_,d in all_rows)
    report["duplicate_key_count"]=sum(len(e.get("duplicate_keys",[])) for e in report["resources"])
    report["semantic_validation"]="partial_schema_only"
    report["release_ready"]=False
    report["schema_coverage"]="requires_review" if any(e.get("extra_parent_fields") or e.get("extra_child_fields") for e in report["resources"]) else ("no_extra_present_fields_observed" if report["decoded_files"]==7 else "incomplete")
    report["status"]="pass_structural" if report["decoded_files"]==7 and not report["duplicate_key_count"] and report["total_records"]==8485 and report["total_nested_records"]==360484 and not any(e.get("outside_native_query_bounds") for e in report["resources"]) and report["schema_coverage"]=="no_extra_present_fields_observed" else "requires_review"
    dbpath=out/"personal_candidates.sqlite"
    if dbpath.exists():dbpath.unlink()
    with sqlite3.connect(dbpath) as db:
        cols=", ".join(f"f{i:02d} INTEGER NOT NULL" for i in range(21))
        db.execute("CREATE TABLE personal(mode INTEGER NOT NULL, ordinal INTEGER NOT NULL, "+cols+", PRIMARY KEY(mode,ordinal))")
        db.execute("CREATE INDEX personal_species_form ON personal(mode,f00,f01)")
        db.execute("CREATE TABLE nested(mode INTEGER NOT NULL, ordinal INTEGER NOT NULL, child_ordinal INTEGER NOT NULL, f00 INTEGER NOT NULL, f01 INTEGER NOT NULL, f02 INTEGER NOT NULL, PRIMARY KEY(mode,ordinal,child_ordinal), FOREIGN KEY(mode,ordinal) REFERENCES personal(mode,ordinal))")
        db.execute("CREATE TABLE personal_presence(mode INTEGER NOT NULL, ordinal INTEGER NOT NULL, field_id INTEGER NOT NULL, PRIMARY KEY(mode,ordinal,field_id), FOREIGN KEY(mode,ordinal) REFERENCES personal(mode,ordinal))")
        db.execute("CREATE TABLE nested_presence(mode INTEGER NOT NULL, ordinal INTEGER NOT NULL, child_ordinal INTEGER NOT NULL, field_id INTEGER NOT NULL, PRIMARY KEY(mode,ordinal,child_ordinal,field_id), FOREIGN KEY(mode,ordinal,child_ordinal) REFERENCES nested(mode,ordinal,child_ordinal))")
        db.execute("CREATE TABLE personal_extended(mode INTEGER NOT NULL, ordinal INTEGER NOT NULL, field_id INTEGER NOT NULL, value INTEGER NOT NULL, PRIMARY KEY(mode,ordinal,field_id), FOREIGN KEY(mode,ordinal) REFERENCES personal(mode,ordinal))")
        db.execute("PRAGMA foreign_keys=ON")
        db.executemany("INSERT INTO personal VALUES("+",".join("?" for _ in range(23))+")",((m,o,*(d[i] for i in range(21))) for m,o,d in all_rows))
        db.executemany("INSERT INTO personal_extended VALUES(?,?,?,?)",((m,o,i,d[i]) for m,o,d in all_rows for i in (22,23,24) if i in d))
        db.executemany("INSERT INTO nested VALUES(?,?,?,?,?,?)",((m,o,j,*c) for m,o,d in all_rows for j,c in enumerate(d[21])))
        db.executemany("INSERT INTO personal_presence VALUES(?,?,?)",((m,o,i) for m,o,d in all_rows for i in d["present_fields"]))
        db.executemany("INSERT INTO nested_presence VALUES(?,?,?,?)",((m,o,j,i) for m,o,d in all_rows for j,p in enumerate(d["child_present_fields"]) for i in p))
        assert db.execute("SELECT count(*) FROM personal_presence").fetchone()[0]==sum(len(d["present_fields"]) for _,_,d in all_rows)
        assert db.execute("SELECT count(*) FROM nested_presence").fetchone()[0]==sum(len(p) for _,_,d in all_rows for p in d["child_present_fields"])
        assert db.execute("SELECT count(*) FROM personal").fetchone()[0]==report["total_records"]
        assert db.execute("SELECT count(*) FROM nested").fetchone()[0]==report["total_nested_records"]
        assert db.execute("PRAGMA integrity_check").fetchone()[0]=="ok"
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
    (out/"audit.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print(json.dumps(report,indent=2))
    return 0 if report["status"]=="pass_structural" else 1

struct_error=s.error
if __name__=="__main__":
    sys.exit(main())
