# HOME 4.1.0 LGS53 — field consumer triage

Original ELF SHA256: `bdb558f795710a89aee1af7ed3b5de359a4ca0b4fef6dcdca62e597b9d45df7a`.

## Evidence grades

LGS49/LGS50 original ELF CI verified seven constructors, their common initializer and direct call references. LGS51 run 46799923706 and LGS52 run 46800638919 were still queued at this checkpoint. The following additional observations are from the existing SHA-labelled Ghidra 12.2 decompilation, not original source and not fresh instruction-level acceptance. Ghidra addresses in the cited files are ELF RVAs plus 0x100000 (as corroborated by previously audited function entries).

## PLA Field19
- Mode 3 primary slot +0xB8 points to RVA 0x542CC0 (previous native audit).
- [Ghidra getter](../derived/4.1.0/Ghidra_12.2_Run_42763137320/c/_text__00642cc0.c): reads the record via 0x543738, checks vtable length against 0x2B, reads uint16 vtable entry at offset 0x2A, returns a single byte or zero if absent. FlatBuffers field index = (0x2A - 4)/2 = 19.
- [A8 wrapper](../derived/4.1.0/Ghidra_12.2_Run_42763137320/c/_text__005ff89c.c) 0x4FF89C, [B0 wrapper](../derived/4.1.0/Ghidra_12.2_Run_42763137320/c/_text__005ff9b4.c) 0x4FF9B4, [C0 wrapper](../derived/4.1.0/Ghidra_12.2_Run_42763137320/c/_text__005ffacc.c) 0x4FFACC: neighboring registry-based query functions dispatch to A8, B0, C0 respectively. No B8 wrapper was observed among these three; this does not establish that B8 is unused.
- The earlier original ELF scan found no direct B/BL references to 0x542CC0. Keep consumer and Hatch semantics unresolved; no promotion from raw Field19.

## ZA Flag23/Flag24
- [Flag23 wrapper](../derived/4.1.0/Ghidra_12.2_Run_42763137320/c/_text__006006a0.c) 0x5006A0 calls [getter](../derived/4.1.0/Ghidra_12.2_Run_42763137320/c/_text__006446d8.c) 0x5446D8.
- [Flag24 wrapper](../derived/4.1.0/Ghidra_12.2_Run_42763137320/c/_text__00600770.c) 0x500770 calls [getter](../derived/4.1.0/Ghidra_12.2_Run_42763137320/c/_text__00644728.c) 0x544728.
- Both getters use shared record accessor 0x544E78; vtable offsets 0x32 and 0x34 correspond to field IDs 23 and 24. Absent entries produce false; present entries compare a byte against zero.
- Both wrappers consult the ZA global pointer (Ghidra 0xC15CB0), call the +0x48 subobject via slots +0x10/+0x18, and check a linked chain reached through +0x50 against the result of 0x500930 before calling the getter. These are observed decompiler behaviors, not proof of lock/RTTI semantics.
- Earlier original direct call counts: 6 for flag23 wrapper and 1 for flag24 wrapper. Next step: verify getter/record-access edges and caller branching against exact original instructions. Do not infer business names from boolean encoding.

## Allocation and registry caveats
- [PLA constructor](../derived/4.1.0/Ghidra_12.2_Run_42763137320/c/_text__005fe25c.c) and [ZA constructor](../derived/4.1.0/Ghidra_12.2_Run_42763137320/c/_text__005fe53c.c) decompilation calls input object's slot +0x10 with (input,0x60,8), then checks return against null. Its recovered normal path is incomplete; rely on LGS51 raw instructions for publication and return evidence.
- [Cleanup candidate](../derived/4.1.0/Ghidra_12.2_Run_42763137320/c/_text__005fe6ac.c) clears eight consecutive global pointer cells. [Learn count wrapper](../derived/4.1.0/Ghidra_12.2_Run_42763137320/c/_text__005ffc50.c) indexes a registry through Ghidra global 0x8A5D78, excludes mode 6 and modes >=8, and dispatches C8.
- Registry identity, normal-path publication and Mode-to-object mapping await LGS51/LGS52 original CI. Do not treat a Ghidra pseudocode pointer as a proven ELF relocation target.

No client changes, no schema promotion, no new workflow run requested while the two existing runs remain queued.
