; The OO-AP's resident microcode, bank 0: the firmware image's (contracts/firmware.md). tools/make_fw.py assembles
; this file with tools/uasm.py and adds the constant ROM (tools/crom.py). The control store's map is design.md's
; ("Control store map"): each block is a file, included here in address order, as AP8 writes it.
;
; AP6 has only the kernel's skeleton: reset, the idle loop, the dispatch and the traps, with the routines that prove
; it end to end (NOP, and the job SYNC). The operations' own microcode is AP8's.

        .bank 0
        .revision 0

        .include "kernel.uc"
