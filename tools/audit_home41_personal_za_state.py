#!/usr/bin/env python3
"""Focused SHA-pinned native evidence for ZA state predicates; read only."""
import argparse
from bisect import bisect_right
import hashlib
import json
from pathlib import Path
import struct
from collections import Counter

from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
from audit_home41_save_serializers import Elf
from audit_home41_personal_native_consumers import SHA, PROVIDERS, FLAG_CALLS, ranges, direct_calls

TARGETS = {
    "flag23_getter": 0x5446D8, "flag24_getter": 0x544728,
    "za_record_lookup": 0x544E78, "special_value_predicate": 0x500A20,
    "slot78_wrapper": 0x4FF0FC, "special_value_wrapper": 0x4FF214,
    "state_writer": 0x1D0EE0, "record_write": 0x1D4E94,
    "record_read": 0x1D4EC4, "form_mask_update": 0x1D1CF0,
    "form_enumeration": 0x4FFBE4,
}

def audit(path):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA:
        raise ValueError("unexpected ELF SHA256")
    elf = Elf(raw)
    relr, rela = elf.relocations()
    bounds = ranges(path)
    starts = [a for a,b in bounds]
    refs = direct_calls(raw, [])
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    def owner(pc):
        n = bisect_right(starts, pc)-1
        return bounds[n] if n >= 0 and pc < bounds[n][1] else None
    def decode(lo, hi):
        return [{"pc":i.address,"mnemonic":i.mnemonic,"operands":i.op_str,
                 "bytes_le":i.bytes.hex()}
                for i in md.disasm(elf.read(lo,hi-lo),lo)]
    def body(pc):
        f = owner(pc)
        if not f:
            raise ValueError(f"no FDE for {pc:#x}")
        code = decode(*f)
        return {"fde":f,"complete_decode":len(code)*4==f[1]-f[0],
                "instructions":code}
    slots=[]
    for mode, base in PROVIDERS.items():
        va=base+0x78
        stored=struct.unpack("<Q",elf.read(va,8))[0]
        target=stored if va in relr else (
            rela[va][2] if va in rela and rela[va][:2]==(1027,0) else None)
        slots.append({"mode":mode,"slot":va,"raw":stored,"relative_target":target,
                      "target_body":body(target) if target is not None and elf.executable(target) else None})
    calls=[]
    for target, expected in FLAG_CALLS.items():
        actual={r["pc"] for r in refs[target]}
        if actual != expected:
            raise ValueError(f"flag call sites changed: {target:#x}")
        for pc in sorted(actual):
            f=owner(pc)
            if not f:
                raise ValueError(f"call site outside FDE: {pc:#x}")
            code=decode(max(f[0],pc-0x24),min(f[1],pc+0x48))
            calls.append({"target":target,"pc":pc,"fde":f,"window":code})
    functions={name:{"target":pc,**body(pc),"incoming":refs[pc]}
               for name,pc in TARGETS.items()}
    return {"elf_sha256":SHA,"slot78":slots,"flag_calls":calls,"functions":functions,
            "limitations":["Exact raw ELF instruction and relocation evidence only.",
                           "The gender ratio hypothesis must be checked against field offset and consumers.",
                           "No complete CFG, no official field names, no runtime tests."]}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--elf",required=True,type=Path)
    p.add_argument("--out",required=True,type=Path)
    a=p.parse_args()
    r=audit(a.elf)
    a.out.parent.mkdir(parents=True,exist_ok=True)
    a.out.write_text(json.dumps(r,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"flag_calls":len(r["flag_calls"]),
        "flag_owner_counts":dict(Counter(hex(x["fde"][0]) for x in r["flag_calls"])),
        "slot78":[{"mode":x["mode"],"relative_target":x["relative_target"],
                    "target_body":x["target_body"]} for x in r["slot78"]],
        "special_value_predicate":r["functions"]["special_value_predicate"],
        "state_writer":r["functions"]["state_writer"]},sort_keys=True))

if __name__=="__main__":
    main()
