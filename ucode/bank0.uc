; The OO-AP's resident microcode, bank 0: the firmware image's (contracts/firmware.md). tools/make_fw.py assembles
; this file with tools/uasm.py and adds the constant ROM (tools/crom.py). The control store's map is design.md's
; ("Control store map"): each block is a file, included here in address order, as AP8 writes it.
;
; AP8 writes it a group at a time (the plan's section 6). Group 1 (ooap issue 16): the kernel, the primitives, and
; FLD and FST, the scalar entries that run the primitives over the FLD vectors; and the call table (ooap issue
; 29), with fldv and fstv, FLD's and FST's job-safe entries; the call table's exact integer entries (ooap issue
; 46, step 4), fixint.uc; the float arithmetic, FADD to FSQRT, and the scalar FXMUL, FXDIV and FXRECIP (step 6); and
; the job operations the lane unit doesn't take, jobs.uc (step 7).

        .bank 0
        .revision 3

        .include "kernel.uc"
        .include "calls.uc"
        .include "prim.uc"
        .include "sfloat.uc"
        .include "fixint.uc"
        .include "jobs.uc"
