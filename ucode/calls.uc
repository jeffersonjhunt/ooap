; The call table, $0080-$00FF, in the kernel's block (design.md, "Control store map"; contracts/firmware.md, "The
; call table"): an overlay's interface to bank 0. bank0.uc includes it after the kernel.
;
; Entry i is one word at $0080 + i that jumps to its routine. An overlay calls the table only, never a routine's own
; address, so a firmware that moves a routine keeps every shipped overlay working. Entry i never moves or changes
; meaning, and its stack depth and what it changes only shrink; new entries go at the end. Every entry is
; job-safe: none ends or writes a scalar command (HOST DONE, TEXT or OPBUF). uasm.py works out each entry's depth
; and what it changes, and checks both rules (calls.sym).

        .org $080
        .call jargs                     ; 0: a job's arguments into RJ, then jrest
        .call jrest                     ; 1: RM, the format latch and sticky put back from RJ
        .call jnext                     ; 2: an element's end: a waiting scalar command served
        .call jend                      ; 3: the job ends (a branch, not a call)
        .call norm                      ; 4-10: the primitives, on RW (prim.uc)
        .call round
        .call range
        .call zero
        .call max
        .call denorm
        .call toint
        .call fldv                      ; 11: RW = A's element, loaded by the job's format; A steps
        .call fstv                      ; 12: D's element = RW, stored by the job's format; D steps
        .call fxmul                     ; 13-19: exact integers and fixed point, raw at bits 39-8 (fixint.uc)
        .call fxdiv
        .call imul
        .call idiv
        .call ildv
        .call istv
        .call icmp
        .call jargs2                    ; 20: the job's ARGS2 into RJ2 (R13), after jargs
