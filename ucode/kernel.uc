; The kernel, $0000-$00FF (design.md, "Control store map"): reset, the idle loop, the dispatch, the traps, a
; command's and a job's arguments, the scalar command served between a job's elements, and the REPLY. The skeleton
; came at AP6; the rest at AP8 (ooap issue 16). What the codes do is docs/microword.md.

        .include "names.uc"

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

; -- a command's and a job's arguments -------------------------------------------------------------------------------
; args: a scalar routine's first call, once it has read OPBUF by FMT if it reads it. The argument latch (format 9)
; into RM: REGSEL and CMD in its mantissa, FMT and the mode in its exponent; sticky cleared. The format latch is
; left at 9: a routine that writes OPBUF sets the format it writes in (VMEM's LDFMT) first.

        .context scalar
args:   dsrc=IMM imm=FMT_ARGS mi=NOP,OR,DZ vmem=LDFMT host=CLRSTK
        dsrc=OPBUF b=RM mi=RAMF,OR,DZ ei=RAMF,OR,DZ seq=CRTN

; jargs: a job's routine's first call. The argument latch into RJ (ARGS, ooap issue 46: FLAGS, WIDTHS, SCALAR,
; FMT and OP in its mantissa's bytes 0-4; FMT and the mode in its exponent), then jrest.
; jrest: what a job keeps across a served command put back: RM from RJ, the format latch from RJ's FMT byte,
; sticky cleared.

        .context job
jargs:  dsrc=IMM imm=FMT_ARGS mi=NOP,OR,DZ vmem=LDFMT
        dsrc=OPBUF b=RJ mi=RAMF,OR,DZ ei=RAMF,OR,DZ
jrest:  a=RJ b=RM mi=RAMF,OR,ZA ei=RAMF,OR,ZA
        dsrc=ALIGN align=RIMM imm=24 mi=NOP,OR,DZ vmem=LDFMT
        seq=CRTN host=CLRSTK

; jargs2: the job's second argument latch (ARGS2, ooap issue 46: PARAM in its mantissa's bytes 0-1, ROWS in 2-3,
; MODES in 4; FMT and the mode in its exponent) into RJ2 (R13), then the format latch put back from RJ's FMT byte.
; Called after jargs, by a job that needs PARAM, ROWS or MODES (call-table entry 20).
jargs2: dsrc=IMM imm=FMT_ARGS2 mi=NOP,OR,DZ vmem=LDFMT
        dsrc=OPBUF b=RJ2 mi=RAMF,OR,DZ ei=RAMF,OR,DZ
        a=RJ mi=NOP,OR,ZA
        dsrc=ALIGN align=RIMM imm=24 mi=NOP,OR,DZ vmem=LDFMT seq=CRTN

; jnext: a job's loop calls it at each element's end (spec, section 6): a scalar command that waits is served, by
; the same call the idle loop makes, and the job's state put back.
jnext:  seq=CJP cond=HOST next=jserve
        seq=CRTN
jserve: seq=CJS next=serve
        seq=CJP next=jrest

; jend: a job ends: the front end queues its REPLY, with the first exception that HOST ERR kept.
jend:   seq=CJP next=idle host=JOBEND

