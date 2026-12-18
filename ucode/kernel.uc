; The kernel, $0000-$00FF (design.md, "Control store map"): reset, the idle loop, the dispatch, the traps.
; The skeleton (AP6). What the codes do is docs/microword.md.

        .equ ERR_BADOP    $10           ; ERRCODE's BADOP (contracts/host.md)
        .equ ERR_NOUCODE  $40           ; and NOUCODE

; -- reset and the traps, at fixed addresses -------------------------------------------------------------------------
; $0000 is where the card starts: power-on, every reset, and JZ. $0001 is where every mapping entry the image
; doesn't name points (contracts/firmware.md): a scalar command with no routine ends with NOUCODE.

        .org $000
        .context any
reset:  seq=CJP next=idle
nouc:   dsrc=IMM imm=ERR_NOUCODE mi=NOP,OR,DZ host=ERR
        seq=CRTN host=DONE

; -- the idle loop and the dispatch ----------------------------------------------------------------------------------
; A scalar command is called through `serve`, whose CJV takes the mapping RAM's entry for CMD; its routine ends with
; CRTN and DONE, back here or between a job's elements. A job's operation is reached by JMAP, the mapping RAM's
; entry $100 + OP; its routine ends with JOBEND and goes back to `idle`.

idle:   seq=CJS cond=HOST next=serve
        seq=CJP cond=JOB next=job
        seq=CJP next=idle
serve:  seq=CJV
job:    seq=JMAP

; -- scalar commands -------------------------------------------------------------------------------------------------

        .context scalar
badop:  dsrc=IMM imm=ERR_BADOP mi=NOP,OR,DZ host=ERR
        seq=CRTN host=DONE
nop:    seq=CRTN host=DONE

; NOP, with and without the register bit
        .map $00 nop
        .map $40 nop
; the commands contracts/host.md doesn't have, with and without the register bit, and every CMD with bit 7 set
        .map $06-$07 badop
        .map $0E-$0F badop
        .map $12-$17 badop
        .map $1F badop
        .map $23-$2F badop
        .map $32-$3F badop
        .map $46-$47 badop
        .map $4E-$4F badop
        .map $52-$57 badop
        .map $5F badop
        .map $63-$6F badop
        .map $72-$7F badop
        .map $80-$FF badop
; the rest point to the no-routine trap until AP8 writes them

; -- jobs ------------------------------------------------------------------------------------------------------------

        .context job
sync:   seq=CJP next=idle host=JOBEND

        .mapjob $7F sync
