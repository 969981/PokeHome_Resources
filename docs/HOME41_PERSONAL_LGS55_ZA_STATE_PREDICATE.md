# HOME 4.1.0 LGS55 — ZA state predicate and record layout

SHA256-pinned original ELF: bdb558f795710a89aee1af7ed3b5de359a4ca0b4fef6dcdca62e597b9d45df7a.

## Existing Ghidra observations
- [0x500A20](../derived/4.1.0/Ghidra_12.2_Run_42763137320/c/_text__00600a20.c) calls primary slot +0x78 and returns true for unsigned values 0, 254 or 255. It does not independently read a separate personal field. [0x4FF214](../derived/4.1.0/Ghidra_12.2_Run_42763137320/c/_text__005ff214.c) wraps this call under the +0x48 subobject.
- The values resemble Pokémon gender-ratio sentinel values. This is a strong hypothesis for +0x78, not a verified mapping to Field14. Confirm actual vtable target and its field read.
- [0x1D4E94](../derived/4.1.0/Ghidra_12.2_Run_42763137320/c/_text__002d4e94.c) writes 0x82 bytes into owner+0x60 array at index*0x84, for index <0x4BA (1210). [0x1D4EC4](../derived/4.1.0/Ghidra_12.2_Run_42763137320/c/_text__002d4ec4.c) reads 0x84 bytes and uses a default record for out-of-range index or null array. The two trailing bytes excluded by the writer are not identified.
- [0x1D1CF0](../derived/4.1.0/Ghidra_12.2_Run_42763137320/c/_text__002d1cf0.c) reads the same record, sets a form-index bit in two 32-bit masks and sets a bit in a byte according to whether the current form equals the result of 0x1D1740. This is a separate downstream use of the Flag23 selection helper, not the unresolved sixth direct Flag23 call.
- Flag24 state writer 0x1D0EE0 and Flag23 consumers share these record read/write functions. The record's exact business type and individual field layout remain unresolved.

## Focused original ELF audit

Added tools/audit_home41_personal_za_state.py. It verifies original SHA, resolves seven +0x78 slots with RELR/RELA, records full getter FDEs, checks the exact six Flag23 and one Flag24 direct site addresses against the existing known-site sets, captures their owning FDEs and instruction windows, and exports eleven named state/lookup/record function bodies. It is a standalone audit; no new workflow was started while LGS51/LGS52 remain queued. Source readback verified, execution not yet verified.

## Next gates

1. Confirm +0x78 field offset and access width for each mode.
2. Resolve sixth Flag23 caller owner 0x1D2244.
3. Verify raw state writer branches and actual record byte offset before proposing business names.
4. Cross-check gender_raw and flags with resource records; no official field names or schema changes yet.
