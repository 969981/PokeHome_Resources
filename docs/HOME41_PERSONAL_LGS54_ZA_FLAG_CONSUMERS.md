# HOME 4.1.0 LGS54 — ZA flag consumer behavior

ELF SHA256: bdb558f795710a89aee1af7ed3b5de359a4ca0b4fef6dcdca62e597b9d45df7a.

## Evidence and limitations

The previously successful LGS42–50 raw ELF scans found six Flag23 direct sites (0x1D0B68, 0x1D0C38, 0x1D144C, 0x1D1798, 0x1D1804, 0x1D2244) and one Flag24 site (0x1D0FD4). This checkpoint reads existing Ghidra decompilation of four owning-function candidates, not new raw instruction acceptance. The first five Flag23 call expressions and one Flag24 expression are visible; the owner of 0x1D2244 has not been recovered here. Do not equate a decompiled expression with an independently checked exact PC.

## Flag23

- [0x1D0940](../derived/4.1.0/Ghidra_12.2_Run_42763137320/c/_text__002d0940.c): tests current form, takes a different path when true, otherwise enumerates forms via 0x4FFBE4 and looks for a true flag, with special species cases 0x3D2 and 0x321.
- [0x1D1380](../derived/4.1.0/Ghidra_12.2_Run_42763137320/c/_text__002d1380.c): first qualifying nonzero form sets bit (form & 31) of output +0xC; subsequently calls 0x1D1740 and sets its nonzero result bit.
- [0x1D1740](../derived/4.1.0/Ghidra_12.2_Run_42763137320/c/_text__002d1740.c): first loop identifies a qualifying form, second returns a different qualifying form; returns 0 if no such second result.
- [0x4FFBE4](../derived/4.1.0/Ghidra_12.2_Run_42763137320/c/_text__005ffbe4.c): accepts mode, has indirect jump table for modes 1..7; Ghidra did not recover the full table. Do not assert all enumeration paths.

## Flag24

- [0x1D0EE0](../derived/4.1.0/Ghidra_12.2_Run_42763137320/c/_text__002d0ee0.c): calls Flag24 wrapper and then 0x4FF0FC and 0x4FF214 with mode 7. Tests return values against 0 and 0xFE, combines flag result with input at param_2+2 (pointer arithmetic in decompiler), writes low two bits of local_69 as 1, 2 or 3 in different branches; calls 0x1D4E94 with output record. Special case species 0x2A6 forms 2/3 bypasses that branch. This is a state-code predicate; exact gender/display/other business semantics require independent evidence.
- [0x4FF0FC](../derived/4.1.0/Ghidra_12.2_Run_42763137320/c/_text__005ff0fc.c): dispatches provider primary slot +0x78.
- [0x4FF214](../derived/4.1.0/Ghidra_12.2_Run_42763137320/c/_text__005ff214.c): calls 0x500A20 under +0x48 subobject before/after calls.

## Cross-check with existing resource acceptance

[Candidate V0.5 acceptance](../derived/4.1.0/PersonalDataCore/lgs36_release_acceptance.json) records Flag23=99 nonbase records across 89 species; Flag24=39 base records across 39 species; 16 shared species. [LGS28 audit](../derived/4.1.0/PersonalDataCore/lgs28_cross_game_learnset_and_special_level_audit.json) records no both-true rows. Data distribution supports different form-related predicates, not official field names.

## Next gates

1. Verify exact original call site, post-call branch and enclosing FDE for all seven sites, including 0x1D2244.
2. Resolve +0x78 and 0x500A20 field paths before assigning Flag24 business semantics.
3. Verify mode-7 enumeration and output record +0xC consumer before assigning Flag23 business semantics.
4. LGS51 and LGS52 remain queued at this checkpoint. No additional CI requested, no client or schema change.
