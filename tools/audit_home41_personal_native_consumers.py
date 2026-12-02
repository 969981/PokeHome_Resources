#!/usr/bin/env python3
"""SHA-pinned static consumer evidence; no semantic promotion or game writes."""
import argparse
from bisect import bisect_right
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess
from home41_elf_resource_xrefs import elf_segments, signed
from home41_elf_disasm_windows import window

SHA = "bdb558f795710a89aee1af7ed3b5de359a4ca0b4fef6dcdca62e597b9d45df7a"
PROVIDERS = dict(zip((0,1,2,3,4,5,7),
                     (0x799000,0x798b60,0x7995d8,0x799150,0x798da0,0x799838,0x799390)))
KNOWN = {
    "za_flag23_wrapper": 0x5006A0, "za_flag24_wrapper": 0x500770,
    "learn_count_wrapper": 0x4FFC50, "learn_second_wrapper": 0x4FFCE8,
    "learn_third_wrapper": 0x4FFDAC, "learn_first_wrapper": 0x500044,
    "learn_consumer": 0x535280,
}
FLAG_CALLS = {0x5006A0: {0x1D0B68,0x1D0C38,0x1D144C,0x1D1798,0x1D1804,0x1D2244},
              0x500770: {0x1D0FD4}}

def read_va(raw, segs, va, fmt):
    width = struct.calcsize(fmt)
    for s in segs:
        if s["vaddr"] <= va and va + width <= s["vaddr"] + s["size"]:
            return struct.unpack_from(fmt, raw, s["file_offset"] + va-s["vaddr"])[0]
    raise ValueError(f"unmapped RVA {va:x}")

def text_section(raw):
    # Read actual ELF64 section table; do not treat historical end RVAs as sizes.
    shoff=struct.unpack_from("<Q",raw,40)[0]
    entsize,count,names_index=struct.unpack_from("<HHH",raw,58)
    if entsize<64 or not 0<names_index<count or shoff+entsize*count>len(raw):
        raise ValueError("invalid section table")
    sections=[struct.unpack_from("<IIQQQQIIQQ",raw,shoff+i*entsize) for i in range(count)]
    names=sections[names_index]
    strings=raw[names[4]:names[4]+names[5]]
    text=[s for s in sections if strings[s[0]:].split(b"\x00",1)[0]==b".text"]
    if len(text)!=1:
        raise ValueError("missing or ambiguous .text")
    _,typ,flags,start,off,size,*_=text[0]
    if typ!=1 or not flags&4 or off+size>len(raw) or size%4:
        raise ValueError("invalid executable .text")
    return start,off,size

def direct_calls(raw, segs):
    start,off,size=text_section(raw)
    refs = defaultdict(list)
    for delta in range(0,size,4):
        pc=start+delta
        op=struct.unpack_from("<I",raw,off+delta)[0]
        if op & 0x7C000000 == 0x14000000:
            target = pc + 4*signed(op & 0x3ffffff,26)
            refs[target].append({"pc":pc,"kind":"BL" if op & 0x80000000 else "B",
                                 "opcode":f"{op:08x}"})
    return refs

def ranges(path):
    txt = subprocess.check_output(["readelf","--debug-dump=frames",str(path)],text=True)
    result = sorted(set((int(a,16),int(b,16)) for a,b in
                 re.findall(r"FDE[^\n]*pc=([0-9a-fA-F]+)\.\.([0-9a-fA-F]+)",txt) if int(a,16)<int(b,16)))
    if not result:
        raise ValueError("no FDE bounds available")
    return result

def scan_slot_dispatch(raw, owner, refs):
    """Aligned opcode scan; only straight-line same-register dispatch candidates.
    A slot offset alone does not identify a provider class.
    """
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
    md=Cs(CS_ARCH_ARM64,CS_MODE_ARM)
    md.detail=True
    start,off,size=text_section(raw)
    slots=(0xB8,0xC8,0xD0)
    counts={hex(slot):{"loads":0,"bounded":0,"matched":0,"clobbered":0,
                       "control_barrier":0,"decode_stop":0,"unmatched":0} for slot in slots}
    candidates=[]
    for delta in range(0,size,4):
        op=struct.unpack_from("<I",raw,off+delta)[0]
        if op&0xFFC00000 != 0xF9400000:
            continue
        slot=((op>>10)&0xFFF)*8
        if slot not in slots:
            continue
        row=counts[hex(slot)]
        row["loads"]+=1
        reg=op&31
        base=(op>>5)&31
        pc=start+delta
        f=owner(pc)
        if not f or reg==31:
            continue
        row["bounded"]+=1
        limit=min(16,(f[1]-pc)//4-1,(size-delta)//4-1)
        reason="unmatched"
        for step in range(1,limit+1):
            pos=delta+step*4
            word=struct.unpack_from("<I",raw,off+pos)[0]
            if word&0xFFFFFC1F in (0xD61F0000,0xD63F0000):
                if ((word>>5)&31)==reg:
                    candidates.append({"slot":slot,"load_pc":pc,"load_opcode":f"{op:08x}",
                        "base_register":base,"dispatch_pc":start+pos,"dispatch_opcode":f"{word:08x}",
                        "dispatch_kind":"BLR" if word&0xFFFFFC1F==0xD63F0000 else "BR",
                        "register":reg,"distance_instructions":step,"fde":f,
                        "direct_caller_count":len(refs[f[0]]),
                        "historical_window":0x4FE800<=pc<0x500400})
                    reason="matched"
                else:
                    reason="control_barrier"
                break
            # Decode each word independently: invalid words terminate only this candidate.
            ins=next(md.disasm(raw[off+pos:off+pos+4],start+pos),None)
            if ins is None:
                reason="decode_stop"
                break
            if ins.mnemonic.startswith(("b.","cb","tb")) or ins.mnemonic in (
                "b","bl","br","blr","ret","eret","brk","svc","hvc","smc"):
                reason="control_barrier"
                break
            _,writes=ins.regs_access()
            if any(md.reg_name(r) in (f"x{reg}",f"w{reg}") for r in writes):
                reason="clobbered"
                break
        row[reason]+=1
    return {"counts":counts,"candidates":candidates,
            "scope":"whole executable .text; FDE-contained; max 16 subsequent instructions",
            "limitations":["same-register straight-line candidate only; no alias, spill or CFG tracking",
                           "slot collisions across unrelated provider classes remain possible"]}

def provider_identity_evidence(raw, owner, refs, dispatch):
    """Rank candidate owners by independently observed direct-call overlap.
    Shared callees are evidence for triage, never proof of object identity.
    """
    from collections import Counter
    start,off,size=text_section(raw)
    by_owner=defaultdict(list)
    for target,rows in refs.items():
        for row in rows:
            if row["kind"]!="BL":
                continue
            f=owner(row["pc"])
            if f:
                by_owner[f[0]].append({"pc":row["pc"],"target":target})
    controls={}
    for name in ("learn_count_wrapper","learn_second_wrapper","learn_third_wrapper","learn_first_wrapper"):
        f=owner(KNOWN[name])
        if not f:
            raise ValueError("control has no FDE")
        matched=[x for x in dispatch["candidates"] if x["fde"]==f and x["slot"] in (0xC8,0xD0)]
        if not matched:
            raise ValueError("missing known learn dispatch: "+name)
        cutoff=min(x["load_pc"] for x in matched)
        controls[name]={"fde":f,"before_slot":[x for x in by_owner[f[0]] if x["pc"]<cutoff]}
    support=Counter(t for c in controls.values() for t in {x["target"] for x in c["before_slot"]})
    shared={t:n for t,n in support.items() if n>=2}
    ranked=[]
    for x in dispatch["candidates"]:
        if x["slot"]!=0xB8:
            continue
        before=[r for r in by_owner[x["fde"][0]] if r["pc"]<x["load_pc"] and r["target"] in shared]
        if before:
            ranked.append({"dispatch":x,"shared_calls":before,
                           "control_support":max(shared[r["target"]] for r in before)})
    ranked.sort(key=lambda x:(-x["control_support"],x["dispatch"]["load_pc"]))
    # Original ADR/ADRP+ADD vtable-address materialization evidence.
    # ADRP+ADD must be adjacent, with the same source register; no inferred loads.
    addresses={v:k for k,v in PROVIDERS.items()}
    pages={v&~4095 for v in addresses}
    table_refs=[]
    for delta in range(0,size,4):
        pc=start+delta
        op=struct.unpack_from("<I",raw,off+delta)[0]
        kind=op&0x9F000000
        if kind not in (0x10000000,0x90000000):
            continue
        imm=signed(((op>>29)&3)|(((op>>5)&0x7FFFF)<<2),21)
        target=pc+imm if kind==0x10000000 else ((pc&~4095)+(imm<<12))
        end=pc
        if kind==0x90000000:
            if target not in pages or delta+8>size:
                continue
            nxt=struct.unpack_from("<I",raw,off+delta+4)[0]
            if nxt&0xFF000000!=0x91000000 or ((nxt>>5)&31)!=(op&31):
                continue
            target+=((nxt>>10)&4095)<<(12 if nxt&(1<<22) else 0)
            end+=4
        if target in addresses:
            f=owner(pc)
            if end!=pc and owner(end)!=f:
                continue
            table_refs.append({"mode":addresses[target],"vtable":target,"pc":pc,"end_pc":end,
                               "kind":"ADR" if end==pc else "ADRP_ADD","fde":f,
                               "direct_caller_count":len(refs[f[0]]) if f else None})
    return {"controls":controls,"shared_callee_support":{hex(t):n for t,n in sorted(shared.items())},
            "ranked_b8_candidates":ranked,"exact_vtable_address_refs":table_refs,
            "limitations":["Shared direct callees may be generic helpers; no receiver dataflow proof.",
                           "Only adjacent ADRP+ADD and direct ADR; misses relocation/indirect construction.",
                           "No semantic promotion."]}

def relocation_identity_evidence(raw, segs, owner):
    """Inventory ELF relocation and aligned pointer evidence, without assigning class identity."""
    targets={v:k for k,v in PROVIDERS.items()}
    shoff=struct.unpack_from("<Q",raw,40)[0]
    entsize,count,names_index=struct.unpack_from("<HHH",raw,58)
    if entsize<64 or not 0<names_index<count or shoff+entsize*count>len(raw):
        raise ValueError("invalid section table")
    sections=[struct.unpack_from("<IIQQQQIIQQ",raw,shoff+i*entsize) for i in range(count)]
    names=sections[names_index]
    if names[4]+names[5]>len(raw):
        raise ValueError("invalid section names")
    strings=raw[names[4]:names[4]+names[5]]
    inventory=[]
    hits=[]
    pointers=defaultdict(list)
    for sec in sections:
        name=strings[sec[0]:].split(b"\x00",1)[0].decode("ascii","replace")
        typ,off,size,entry=sec[1],sec[4],sec[5],sec[9]
        if typ not in (4,9,19):
            continue
        if off+size>len(raw):
            raise ValueError("relocation section outside file")
        minimum={4:24,9:16,19:8}[typ]
        step=entry or minimum
        if step<minimum or size%step:
            raise ValueError("invalid relocation entry size: "+name)
        inventory.append({"name":name,"type":typ,"entries":size//step})
        if typ==19:
            continue # RELR bitmap inventory only; raw pointer scan covers stored addends.
        for pos in range(off,off+size,step):
            dest,info=struct.unpack_from("<QQ",raw,pos)
            kind=info&0xFFFFFFFF
            if typ==4:
                value=struct.unpack_from("<q",raw,pos+16)[0]
            else:
                try:
                    value=read_va(raw,segs,dest,"<Q")
                except ValueError:
                    continue
            if value not in targets:
                continue
            row={"section":name,"mode":targets[value],"target":value,"location":dest,
                 "relocation_type":kind,"symbol_index":info>>32,
                 "relative_no_symbol":kind==1027 and info>>32==0}
            hits.append(row)
            if row["relative_no_symbol"]:
                pointers[dest].append({"mode":targets[value],"target":value,"kind":"relative_relocation"})
    for seg in segs:
        if seg["executable"]:
            continue
        base,off,size=seg["vaddr"],seg["file_offset"],seg["size"]
        for delta in range((-base)%8,size-7,8):
            value=struct.unpack_from("<Q",raw,off+delta)[0]
            if value in targets:
                pointers[base+delta].append({"mode":targets[value],"target":value,"kind":"raw_aligned_qword"})
    # Match adjacent ADRP + LDR Xn,[Xm,#imm] to a known pointer location.
    # This establishes the address of a load, not a subsequently stored object vptr.
    start,off,size=text_section(raw)
    pages={v&~4095 for v in pointers}
    indirect=[]
    for delta in range(0,size-4,4):
        pc=start+delta
        op=struct.unpack_from("<I",raw,off+delta)[0]
        if op&0x9F000000!=0x90000000:
            continue
        imm=signed(((op>>29)&3)|(((op>>5)&0x7FFFF)<<2),21)
        page=(pc&~4095)+(imm<<12)
        if page not in pages and not any(page+4096*i in pages for i in range(1,8)):
            continue
        nxt=struct.unpack_from("<I",raw,off+delta+4)[0]
        if nxt&0xFFC00000!=0xF9400000 or ((nxt>>5)&31)!=(op&31):
            continue
        location=page+(((nxt>>10)&4095)*8)
        if location not in pointers:
            continue
        f=owner(pc)
        if not f or owner(pc+4)!=f:
            continue
        indirect.append({"pc":pc,"load_pc":pc+4,"pointer_location":location,
                         "fde":f,"dest_register":nxt&31,"evidence":pointers[location]})
    return {"relocation_sections":inventory,"exact_addend_hits":hits,
            "pointer_locations":[{"location":k,"evidence":v} for k,v in sorted(pointers.items())],
            "adjacent_adrp_ldr_refs":indirect,
            "limitations":["RELR sections inventoried but bitmap not expanded.",
                           "Only symbol-free AArch64 RELATIVE entries establish relocation-based pointer candidates.",
                           "Raw aligned values may be coincidental; adjacent loads do not prove GOT membership or object identity.",
                           "Non-adjacent loads and constructor stores remain untracked."]}

def dynamic_provider_evidence(raw, owner):
    """Reuse PT_DYNAMIC relocation decoder; distinguish exact address points from nearby aliases."""
    from audit_home41_save_serializers import Elf
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
    e=Elf(raw)
    relr,rela=e.relocations()
    targets=defaultdict(list)
    for mode,base in PROVIDERS.items():
        for delta in (-0x10,-8,0,8,0x10):
            targets[base+delta].append({"mode":mode,"offset_from_known_base":delta})
    cells=defaultdict(list)
    for va in sorted(relr|set(rela)):
        if va in relr:
            value=struct.unpack("<Q",e.read(va,8))[0]
            kind="RELR"
        elif rela[va][0]==1027 and rela[va][1]==0:
            value=rela[va][2]
            kind="RELA_RELATIVE"
        else:
            continue
        if value in targets:
            cells[va].append({"target":value,"kind":kind,"aliases":targets[value]})
    table_slots=[]
    for mode,base in PROVIDERS.items():
        for offset in (-16,-8,0,8,0xB8,0xC8,0xD0):
            va=base+offset
            stored=struct.unpack("<Q",e.read(va,8))[0]
            resolved=stored if va in relr else (rela[va][2] if va in rela and rela[va][:2]==(1027,0) else None)
            table_slots.append({"mode":mode,"offset":offset,"va":va,"raw":stored,
                "relative_target":resolved,"target_executable":e.executable(resolved) if resolved is not None else None})
    start,off,size=text_section(raw)
    # Match ADRP + bounded non-adjacent ADD/LDR while the original page register is live.
    # Control-flow boundaries and register writes end the candidate.
    md=Cs(CS_ARCH_ARM64,CS_MODE_ARM)
    md.detail=True
    pages={v&~4095 for v in targets}|{v&~4095 for v in cells}
    hits=[]
    for delta in range(0,size,4):
        pc=start+delta
        op=struct.unpack_from("<I",raw,off+delta)[0]
        if op&0x9F000000!=0x90000000:
            continue
        imm=signed(((op>>29)&3)|(((op>>5)&0x7FFFF)<<2),21)
        page=(pc&~4095)+(imm<<12)
        if page not in pages:
            continue
        f=owner(pc)
        reg=op&31
        if not f or reg==31:
            continue
        for n in range(1,min(12,(f[1]-pc)//4-1,(size-delta)//4-1)+1):
            pos=delta+4*n
            w=struct.unpack_from("<I",raw,off+pos)[0]
            addr=None
            if ((w>>5)&31)==reg:
                if w&0xFF000000==0x91000000:
                    addr=page+(((w>>10)&4095)<<(12 if w&(1<<22) else 0))
                    if addr in targets:
                        hits.append({"pc":pc,"use_pc":start+pos,"kind":"ADD","address":addr,
                            "aliases":targets[addr],"fde":f,"distance":n})
                elif w&0xFFC00000==0xF9400000:
                    addr=page+8*((w>>10)&4095)
                    if addr in cells:
                        hits.append({"pc":pc,"use_pc":start+pos,"kind":"LDR","address":addr,
                            "relocated_cell":cells[addr],"fde":f,"distance":n})
            ins=next(md.disasm(raw[off+pos:off+pos+4],start+pos),None)
            if ins is None or ins.mnemonic.startswith(("b.","cb","tb")) or ins.mnemonic in (
                "b","bl","br","blr","ret","eret","brk","svc","hvc","smc"):
                break
            _,writes=ins.regs_access()
            if any(md.reg_name(r) in (f"x{reg}",f"w{reg}") for r in writes):
                break
    return {"dynamic_relr_count":len(relr),"dynamic_rela_count":len(rela),
            "table_slots":table_slots,"relocated_cells":[{"va":k,"evidence":v} for k,v in sorted(cells.items())],
            "bounded_address_uses":hits,
            "limitations":["Offsets around known table bases are hypotheses, not confirmed address points.",
                           "Same-register forward scan only; no interprocedural dataflow or constructor identity.",
                           "Exact pointer and address uses do not establish consumer semantics."]}

def constructor_evidence(raw, dynamic, refs, owner):
    """Decode complete candidate FDEs and trace relocated table values to stores.
    Straight-line local evidence, not a full CFG or proof of receiver type.
    """
    from audit_home41_save_serializers import Elf
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
    from capstone.arm64 import ARM64_OP_REG, ARM64_OP_IMM, ARM64_OP_MEM
    e=Elf(raw)
    md=Cs(CS_ARCH_ARM64,CS_MODE_ARM)
    md.detail=True
    result=[]
    for use in dynamic["bounded_address_uses"]:
        if use["kind"]!="LDR":
            continue
        f=use["fde"]
        body=list(md.disasm(e.read(f[0],f[1]-f[0]),f[0]))
        decoded=[{"pc":i.address,"mnemonic":i.mnemonic,"operands":i.op_str,"bytes_le":i.bytes.hex()} for i in body]
        seed=next((i for i in body if i.address==use["use_pc"]),None)
        if seed is None or not seed.operands or seed.operands[0].type!=ARM64_OP_REG:
            raise ValueError("missing relocated load in candidate FDE")
        aliases=use["relocated_cell"][0]["aliases"]
        value=use["relocated_cell"][0]["target"]
        tracked={md.reg_name(seed.operands[0].reg):(value,[seed.address])}
        stores=[]
        stop=None
        for i in body:
            if i.address<=seed.address:
                continue
            if not tracked:
                break
            if i.mnemonic.startswith(("b.","cb","tb")) or i.mnemonic in ("b","bl","br","blr","ret","eret","brk","svc","hvc","smc"):
                stop={"pc":i.address,"mnemonic":i.mnemonic}
                break
            ops=i.operands
            if i.mnemonic in ("str","stur","stp") and ops and ops[-1].type==ARM64_OP_MEM:
                mem=ops[-1].mem
                for idx,op in enumerate(ops[:-1]):
                    if op.type!=ARM64_OP_REG:
                        continue
                    reg=md.reg_name(op.reg)
                    if reg in tracked:
                        target,chain=tracked[reg]
                        stores.append({"pc":i.address,"mnemonic":i.mnemonic,"operands":i.op_str,
                            "base":md.reg_name(mem.base),"displacement":mem.disp+8*idx,
                            "indexed":bool(mem.index),"writeback":i.writeback,
                            "stored_address":target,"chain":chain+[i.address],
                            "matches_modes":[a["mode"] for a in aliases if PROVIDERS[a["mode"]]==target]})
            derived={}
            if len(ops)>=2 and ops[0].type==ARM64_OP_REG and ops[1].type==ARM64_OP_REG:
                dst=md.reg_name(ops[0].reg)
                src=md.reg_name(ops[1].reg)
                if src in tracked and dst.startswith("x"):
                    target,chain=tracked[src]
                    if i.mnemonic=="mov":
                        derived[dst]=(target,chain+[i.address])
                    elif i.mnemonic in ("add","sub") and len(ops)==3 and ops[2].type==ARM64_OP_IMM:
                        imm=ops[2].imm
                        shift=ops[2].shift.value
                        derived[dst]=(target+(1 if i.mnemonic=="add" else -1)*(imm<<shift),chain+[i.address])
            _,writes=i.regs_access()
            for r in writes:
                name=md.reg_name(r)
                tracked.pop(name,None)
                if name.startswith("w") and name[1:].isdigit():
                    tracked.pop("x"+name[1:],None)
            tracked.update(derived)
        result.append({"modes":[a["mode"] for a in aliases],"fde":f,"decoded":decoded,
            "complete_decode":len(body)*4==f[1]-f[0],"seed_pc":seed.address,"stores":stores,
            "stop":stop,"direct_callers":[dict(x,fde=owner(x["pc"])) for x in refs[f[0]]]})
    return {"functions":result,"limitations":["Only local MOV and immediate ADD/SUB value propagation.",
        "Stops at branches and calls; no stack spills, receiver identity, or interprocedural proof.",
        "Store of expected address point is evidence, not semantic field identification."]}

def constructor_caller_evidence(raw, constructors, refs, owner, providers):
    """Record exact incoming direct edges and bounded caller instructions."""
    from audit_home41_save_serializers import Elf
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
    e=Elf(raw)
    md=Cs(CS_ARCH_ARM64,CS_MODE_ARM)
    md.detail=True
    def decode(lo,hi):
        return [{"pc":i.address,"mnemonic":i.mnemonic,"operands":i.op_str,"bytes_le":i.bytes.hex()}
                for i in md.disasm(e.read(lo,hi-lo),lo)]
    bodies={}
    edges=[]
    for row in constructors["functions"]:
        for edge in row["direct_callers"]:
            f=edge["fde"]
            pc=edge["pc"]
            if not f:
                edges.append({"modes":row["modes"],"pc":pc,"kind":edge["kind"],"fde":None})
                continue
            if f[1]-f[0]<=0x4000 and f[0] not in bodies:
                code=decode(*f)
                bodies[f[0]]={"fde":f,"complete_decode":4*len(code)==f[1]-f[0],
                    "instructions":code,"incoming":[dict(x,fde=owner(x["pc"])) for x in refs[f[0]]]}
            local=decode(max(f[0],pc-0x30),min(f[1],pc+0x24))
            edges.append({"modes":row["modes"],"pc":pc,"kind":edge["kind"],"fde":f,
                "window":local,"constructor":row["fde"][0]})
    getter_refs=[]
    for mode,slots in providers.items():
        for slot,detail in slots.items():
            getter=detail["getter"]
            getter_refs.append({"mode":mode,"slot":slot,"getter":getter,"fde":owner(getter),
                "direct_callers":[dict(x,fde=owner(x["pc"])) for x in refs[getter]]})
    return {"edges":edges,"caller_bodies":list(bodies.values()),"getter_direct_references":getter_refs,
        "limitations":["Direct B/BL edges only; no inferred indirect call or object provenance.",
        "Complete bodies capped at 16 KiB per caller; local instruction windows are not path-sensitive.",
        "A shared getter address may occur in several modes; counts are not unique call sites."]}

def initializer_evidence(raw, constructors, callers, refs, owner):
    """Recover the common initialization caller and its incoming edge.
    Record per-mode object registration candidates without assigning field semantics.
    """
    from audit_home41_save_serializers import Elf
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
    e=Elf(raw)
    md=Cs(CS_ARCH_ARM64,CS_MODE_ARM)
    md.detail=True
    def decode(lo,hi):
        return [{"pc":i.address,"mnemonic":i.mnemonic,"operands":i.op_str,"bytes_le":i.bytes.hex()}
                for i in md.disasm(e.read(lo,hi-lo),lo)]
    common={tuple(x["fde"]) for x in callers["edges"] if x["fde"]}
    if len(common)!=1:
        raise ValueError("expected one common provider initialization FDE")
    f=list(common)[0]
    edges=sorted(callers["edges"],key=lambda x:x["pc"])
    modes=[x["modes"][0] for x in edges]
    if modes!=[0,1,2,4,3,5,7]:
        raise ValueError("provider order changed")
    incoming=[]
    for x in refs[f[0]]:
        p=x["pc"]
        parent=owner(p)
        code=decode(*parent) if parent and parent[1]-parent[0]<=0x4000 else []
        incoming.append(dict(x,fde=parent,complete_decode=bool(code) and len(code)*4==parent[1]-parent[0],
            instructions=code,window=decode(max(parent[0],p-0x50),min(parent[1],p+0x50)) if parent else [],
            incoming=[dict(y,fde=owner(y["pc"])) for y in refs[parent[0]]] if parent else []))
    rows=[]
    for c in constructors["functions"]:
        instructions=c["decoded"]
        # Identify exact direct edges and indirect dispatches anywhere in each constructor.
        direct=[]
        for t,sites in refs.items():
            for site in sites:
                if c["fde"][0]<=site["pc"]<c["fde"][1]:
                    direct.append(dict(site,target=t))
        direct.sort(key=lambda x:x["pc"])
        indirect=[i for i in instructions if i["mnemonic"] in ("blr","br")]
        stores=[i for i in instructions if i["mnemonic"] in ("str","stur","stp","strb","strh")]
        rows.append({"mode":c["modes"][0],"fde":c["fde"],"direct_edges":direct,
            "indirect_edges":indirect,"store_instructions":stores,
            "prologue":instructions[:16],"epilogue":instructions[-16:]})
    return {"initializer_fde":f,"initialization_order":modes,"incoming":incoming,"constructor_shapes":rows,
            "limitations":["Common X0 argument is not yet a confirmed registry pointer.",
                "Store inventory is syntactic; receiver provenance and registration semantics remain unproven."]}

def allocation_registration_evidence(constructors, initializer, known):
    """Expose normal-path argument/return and object publication evidence.
    All windows are exact original instructions; labels describe syntax only.
    """
    rows=[]
    for c in constructors["functions"]:
        code=c["decoded"]
        calls=[]
        for idx,i in enumerate(code):
            if i["mnemonic"] not in ("blr","br"):
                continue
            calls.append({"pc":i["pc"],"before":code[max(0,idx-9):idx],
                "after":code[idx+1:idx+7]})
        # Return instructions delimit the normal-path prefix, not a full CFG.
        ret=next((i["pc"] for i in code if i["mnemonic"]=="ret"),None)
        normal=[i for i in code if ret is None or i["pc"]<=ret]
        stores=[i for i in normal if i["mnemonic"] in ("str","stur","stp","strb","strh")
                and re.search(r"\[x(?:19|20|21)(?:,|\])",i["operands"])]
        rows.append({"mode":c["modes"][0],"fde":c["fde"],"first_ret":ret,
            "indirect_call_windows":calls,"normal_prefix_stores":stores,
            "normal_prefix":normal})
    # Retain known wrapper body prefixes and caller contexts as independent receiver evidence.
    wrappers=[]
    for name,entry in known.items():
        if name=="learn_consumer":
            continue
        wrappers.append({"name":name,"target":entry["target"],"caller_count":len(entry["direct_callers"]),
            "call_windows":entry["call_windows"]})
    return {"constructors":rows,"upstream":initializer["incoming"],"known_wrapper_callers":wrappers,
        "limitations":["First RET is a syntactic boundary, not proof of all normal paths.",
            "Call windows expose argument and return producers; allocator and registry identities are not inferred.",
            "No execution or schema changes."]}

def registry_reference_evidence(raw, owner, refs, dispatch):
    """Test existing Ghidra-derived global pointer hypotheses against original ELF."""
    from audit_home41_save_serializers import Elf
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
    e=Elf(raw)
    relr,rela=e.relocations()
    got=0x7A5D78
    stored=struct.unpack("<Q",e.read(got,8))[0]
    resolved=stored if got in relr else (rela[got][2] if got in rela and rela[got][:2]==(1027,0) else None)
    candidate=0xB15C78
    addresses={got}
    if resolved is not None:
        addresses.update(resolved+8*m for m in range(8))
    addresses.update(candidate+8*m for m in range(8))
    pages={a&~4095 for a in addresses}
    start,off,size=text_section(raw)
    md=Cs(CS_ARCH_ARM64,CS_MODE_ARM)
    md.detail=True
    hits=[]
    for delta in range(0,size,4):
        pc=start+delta
        op=struct.unpack_from("<I",raw,off+delta)[0]
        if op&0x9F000000!=0x90000000:
            continue
        imm=signed(((op>>29)&3)|(((op>>5)&0x7FFFF)<<2),21)
        page=(pc&~4095)+(imm<<12)
        if page not in pages:
            continue
        f=owner(pc)
        reg=op&31
        if not f or reg==31:
            continue
        for n in range(1,min(24,(f[1]-pc)//4-1,(size-delta)//4-1)+1):
            pos=delta+4*n
            w=struct.unpack_from("<I",raw,off+pos)[0]
            addr=None
            kind=None
            if ((w>>5)&31)==reg:
                if w&0xFF000000==0x91000000:
                    addr=page+(((w>>10)&4095)<<(12 if w&(1<<22) else 0))
                    kind="ADD"
                elif w&0xFFC00000 in (0xF9400000,0xF9000000):
                    addr=page+8*((w>>10)&4095)
                    kind="LDR" if w&0xFFC00000==0xF9400000 else "STR"
            if addr in addresses:
                hits.append({"pc":pc,"use_pc":start+pos,"address":addr,"kind":kind,
                    "fde":f,"distance":n,"opcode":f"{w:08x}"})
            ins=next(md.disasm(raw[off+pos:off+pos+4],start+pos),None)
            if ins is None or ins.mnemonic.startswith(("b.","cb","tb")) or ins.mnemonic in (
                "b","bl","br","blr","ret","eret","brk","svc","hvc","smc"):
                break
            _,writes=ins.regs_access()
            if any(md.reg_name(r) in (f"x{reg}",f"w{reg}") for r in writes):
                break
    owners={x["fde"][0] for x in hits if x["address"]==got}
    related=[x for x in dispatch["candidates"] if x["fde"][0] in owners]
    bodies=[]
    for f in sorted({tuple(x["fde"]) for x in hits}):
        if f[1]-f[0]>0x4000:
            continue
        body=[{"pc":i.address,"mnemonic":i.mnemonic,"operands":i.op_str,"bytes_le":i.bytes.hex()}
              for i in md.disasm(e.read(f[0],f[1]-f[0]),f[0])]
        bodies.append({"fde":f,"instructions":body,"complete_decode":len(body)*4==f[1]-f[0],
            "incoming":[dict(x,fde=owner(x["pc"])) for x in refs[f[0]]]})
    return {"got_cell":got,"stored":stored,"relative_target":resolved,
        "ghidra_registry_candidate":candidate,"matches_candidate":resolved==candidate,
        "address_uses":hits,"got_owner_count":len(owners),"same_fde_dispatches":related,
        "bodies":bodies,"limitations":["Ghidra image-base conversion is a hypothesis tested by relocation evidence.",
            "Same FDE is not receiver dataflow proof; unrelated calls can coexist.",
            "No inter-block address propagation, no runtime observation."]}

def run(path):
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=SHA:
        raise ValueError("original ELF hash mismatch")
    segs=elf_segments(raw)
    refs=direct_calls(raw,segs)
    bounds=ranges(path)
    starts=[a for a,b in bounds]
    def owner(pc):
        idx=bisect_right(starts,pc)-1
        return list(bounds[idx]) if idx>=0 and bounds[idx][0]<=pc<bounds[idx][1] else None
    def decode(pc,before,after):
        return [{"pc":a,"mnemonic":m,"operands":o,"bytes_le":h}
                for a,m,o,h in window(raw,segs,pc,before,after)]
    def describe(pc):
        f=owner(pc)
        # Include bounded local window even if FDE is unavailable; report that explicitly.
        return {"pc":pc,"fde":f,"window":decode(pc,0x28,0x80)}
    def calls(target):
        return [dict(r,fde=owner(r["pc"])) for r in refs[target]]
    for target,expected in FLAG_CALLS.items():
        actual={r["pc"] for r in refs[target]}
        if not expected <= actual:
            raise ValueError(f"known flag call sites missing for {target:x}")
    providers={}
    for mode,base in PROVIDERS.items():
        providers[str(mode)]={}
        for slot in (0xB8,0xC8,0xD0):
            getter=read_va(raw,segs,base+slot,"<Q")
            ins=decode(getter,0,0x90)
            field19_match = slot==0xB8 and any(i["mnemonic"]=="ldrh" and "#0x2a" in i["operands"] for i in ins)
            providers[str(mode)][hex(slot)]={"getter":getter,"fde":owner(getter),"instructions":ins,
                                            "field19_offset_observed":field19_match if slot==0xB8 else None}
    # Recover public wrapper candidates loading slot +B8 and then invoking
    # that register. This is a local syntactic match, not global dataflow.
    code=decode(0x4FE800,0,0x1C00)
    candidates=[]
    for idx,i in enumerate(code):
        m=re.fullmatch(r"(x\d+), \[x\d+, #0xb8\]",i["operands"])
        if i["mnemonic"]!="ldr" or not m:
            continue
        reg=m.group(1)
        for j in code[idx+1:idx+7]:
            if j["mnemonic"] in ("blr","br") and j["operands"]==reg:
                f=owner(i["pc"])
                candidates.append({"load":i,"invoke":j,"fde":f,
                                   "direct_callers":calls(f[0]) if f else []})
                break
    known={name:{"target":target,"direct_callers":calls(target),
                "call_windows":[describe(r["pc"]) for r in refs[target]]}
           for name,target in KNOWN.items()}
    slot_dispatch=scan_slot_dispatch(raw,owner,refs)
    identity=provider_identity_evidence(raw,owner,refs,slot_dispatch)
    relocation=relocation_identity_evidence(raw,segs,owner)
    dynamic=dynamic_provider_evidence(raw,owner)
    constructors=constructor_evidence(raw,dynamic,refs,owner)
    caller_evidence=constructor_caller_evidence(raw,constructors,refs,owner,providers)
    initializer=initializer_evidence(raw,constructors,caller_evidence,refs,owner)
    allocation=allocation_registration_evidence(constructors,initializer,known)
    registry=registry_reference_evidence(raw,owner,refs,slot_dispatch)
    return {"elf_sha256":SHA,"fde_count":len(bounds),"providers":providers,
            "slot_dispatch_scan":slot_dispatch,
            "provider_identity_evidence":identity,
            "relocation_identity_evidence":relocation,
            "dynamic_provider_evidence":dynamic,
            "constructor_evidence":constructors,
            "constructor_caller_evidence":caller_evidence,
            "initializer_evidence":initializer,
            "allocation_registration_evidence":allocation,
            "registry_reference_evidence":registry,
            "known_wrappers":known,"field19_wrapper_candidates":candidates,
            "limitations":["Direct B/BL references only; indirect callers are not exhaustive.",
             "FDE ranges describe unwind coverage, not authoritative function names.",
             "Slot-load matches and local windows do not prove semantic identity.",
             "No dynamic execution, no change to candidate schema."]}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--elf",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    report=run(a.elf)
    a.out.parent.mkdir(parents=True,exist_ok=True)
    a.out.write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"elf_sha256":SHA,"fde_count":report["fde_count"],
      "provider_count":len(report["providers"]),
      "registry_summary":{"got_cell":report["registry_reference_evidence"]["got_cell"],"relative_target":report["registry_reference_evidence"]["relative_target"],
        "matches_candidate":report["registry_reference_evidence"]["matches_candidate"],"got_owners":report["registry_reference_evidence"]["got_owner_count"],
        "address_uses":report["registry_reference_evidence"]["address_uses"],"same_fde_dispatches":report["registry_reference_evidence"]["same_fde_dispatches"]},
      "allocation_summary":[{"mode":x["mode"],"first_ret":x["first_ret"],"indirect_calls":len(x["indirect_call_windows"]),
        "normal_prefix_stores":x["normal_prefix_stores"],"normal_prefix":x["normal_prefix"] if x["mode"] in (3,7) else []} for x in report["allocation_registration_evidence"]["constructors"]],
      "initializer_summary":{"fde":report["initializer_evidence"]["initializer_fde"],"order":report["initializer_evidence"]["initialization_order"],
        "incoming":[{"pc":x["pc"],"kind":x["kind"],"fde":x["fde"],"complete_decode":x["complete_decode"],"window":x["window"],"incoming_count":len(x["incoming"])} for x in report["initializer_evidence"]["incoming"]],
        "constructor_shapes":[{"mode":x["mode"],"direct_edges":x["direct_edges"],"indirect_edges":x["indirect_edges"],"prologue":x["prologue"],"epilogue":x["epilogue"]} for x in report["initializer_evidence"]["constructor_shapes"]]},
      "caller_summary":{"edges":[{"modes":x["modes"],"pc":x["pc"],"kind":x["kind"],"fde":x["fde"],"window":x.get("window",[])} for x in report["constructor_caller_evidence"]["edges"]],
        "caller_bodies":[{"fde":x["fde"],"complete_decode":x["complete_decode"],"incoming":len(x["incoming"])} for x in report["constructor_caller_evidence"]["caller_bodies"]],
        "getter_direct_references":[{"mode":x["mode"],"slot":x["slot"],"getter":x["getter"],"direct_callers":len(x["direct_callers"])} for x in report["constructor_caller_evidence"]["getter_direct_references"]]},
      "constructor_summary":[{"modes":x["modes"],"fde":x["fde"],"complete_decode":x["complete_decode"],"stores":x["stores"],"stop":x["stop"],"direct_callers":len(x["direct_callers"])} for x in report["constructor_evidence"]["functions"]],
      "dynamic_summary": {"relr":report["dynamic_provider_evidence"]["dynamic_relr_count"],
        "rela":report["dynamic_provider_evidence"]["dynamic_rela_count"],
        "table_slots":len(report["dynamic_provider_evidence"]["table_slots"]),
        "relocated_cells":len(report["dynamic_provider_evidence"]["relocated_cells"]),
        "bounded_address_uses":len(report["dynamic_provider_evidence"]["bounded_address_uses"]),
        "sample_cells":report["dynamic_provider_evidence"]["relocated_cells"][:8],
        "sample_uses":report["dynamic_provider_evidence"]["bounded_address_uses"][:8]},
      "relocation_summary": {"sections":report["relocation_identity_evidence"]["relocation_sections"],
        "exact_addend_hits":len(report["relocation_identity_evidence"]["exact_addend_hits"]),
        "pointer_locations":len(report["relocation_identity_evidence"]["pointer_locations"]),
        "adjacent_adrp_ldr_refs":len(report["relocation_identity_evidence"]["adjacent_adrp_ldr_refs"])},
      "identity_summary": {"controls":len(report["provider_identity_evidence"]["controls"]),
        "shared_callee_support":report["provider_identity_evidence"]["shared_callee_support"],
        "ranked_b8_count":len(report["provider_identity_evidence"]["ranked_b8_candidates"]),
        "ranked_b8_top":report["provider_identity_evidence"]["ranked_b8_candidates"][:10],
        "exact_vtable_refs":report["provider_identity_evidence"]["exact_vtable_address_refs"]},
      "slot_dispatch_counts":report["slot_dispatch_scan"]["counts"],
      "historical_window_candidates": [x for x in report["slot_dispatch_scan"]["candidates"] if x["historical_window"]],
      "known_direct_call_counts":{k:len(v["direct_callers"]) for k,v in report["known_wrappers"].items()},
      "field19_wrapper_candidates":[{"load":x["load"]["pc"],"invoke":x["invoke"]["pc"],"fde":x["fde"],"direct_callers":len(x["direct_callers"])} for x in report["field19_wrapper_candidates"]]},sort_keys=True))
    print("LGS42 static native consumer evidence PASS")
if __name__=="__main__":
    main()
