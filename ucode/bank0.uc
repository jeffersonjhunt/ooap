; The OO-AP's resident microcode, bank 0: the firmware image's (contracts/firmware.md). tools/make_fw.py assembles
; this file with tools/uasm.py and adds the constant ROM (tools/crom.py). The control store's map is design.md's
; ("Control store map"): each block is a file, included here in address order, as AP8 writes it.
;
; AP8 writes it a group at a time (the plan's section 6). Group 1 (ooap issue 16): the kernel, the primitives, and
; FLD and FST, the scalar entries that run the primitives over the FLD vectors.

        .bank 0
        .revision 1

        .include "kernel.uc"
        .include "prim.uc"
        .include "sfloat.uc"
