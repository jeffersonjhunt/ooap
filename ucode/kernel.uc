; The kernel, $0000-$00FF (design.md, "Control store map"): reset, the idle loop, the dispatch, the traps, a
; command's and a job's arguments, the scalar command served between a job's elements, and the REPLY. The skeleton
; came at AP6; the rest at AP8 (ooap issue 16). What the codes do is docs/microword.md.

        .equ ERR_OVF      $01           ; ERRCODE's bits (contracts/host.md)
        .equ ERR_UNF      $02
        .equ ERR_DZ       $04
        .equ ERR_OPERR    $08
        .equ ERR_BADOP    $10
        .equ ERR_NOUCODE  $40
        .equ ERR_INEXACT  $80

        .equ MODE_ROUND   $10           ; the mode word's bits (R8's exponent): CONTROL's ROUND and SINGLE,
        .equ MODE_SINGLE  $80           ; beside FMT in bits 0-3 (docs/microword.md, format 9)
        .equ FMT_ARGS     9             ; the crossbar's formats of its own
        .equ FMT_BYTE     10

; The registers the routines share (spec, section 8: R0-R7 the host's). The scalar unit's scratch R8-R11 holds
; them; a job's routine may use them too within an element, and keeps nothing there across an element's end.
        .equ RM  8      ; the mode word: the arguments (format 9) in the mantissa, FMT and the mode in the exponent
        .equ RW  9      ; the working value: the sign, the exponent and the mantissa the primitives work on
        .equ RT  10     ; a temporary
        .equ RK  11     ; a temporary
        .equ RJ  12     ; a job's arguments, kept for its whole run (R12-R15 are the jobs')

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

; jargs: a job's routine's first call. The argument latch into RJ (AP7: FLAGS, PARAM, SCALAR, FMT and OP in its
; mantissa's bytes 0-4; FMT and the mode in its exponent), then jrest.
; jrest: what a job keeps across a served command put back: RM from RJ, the format latch from RJ's FMT byte,
; sticky cleared.

        .context job
jargs:  dsrc=IMM imm=FMT_ARGS mi=NOP,OR,DZ vmem=LDFMT
        dsrc=OPBUF b=RJ mi=RAMF,OR,DZ ei=RAMF,OR,DZ
jrest:  a=RJ b=RM mi=RAMF,OR,ZA ei=RAMF,OR,ZA
        dsrc=ALIGN align=RIMM imm=3 mi=NOP,OR,DZ vmem=LDFMT
        seq=CRTN host=CLRSTK

; jnext: a job's loop calls it at each element's end (spec, section 6): a scalar command that waits is served, by
; the same call the idle loop makes, and the job's state put back.
jnext:  seq=CJP cond=HOST next=jserve
        seq=CRTN
jserve: seq=CJS next=serve
        seq=CJP next=jrest

; jend: a job ends: the front end queues its REPLY, with the first exception that HOST ERR kept.
jend:   seq=CJP next=idle host=JOBEND
