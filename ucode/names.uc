; The names the resident microcode and an overlay share: ERRCODE's bits, the mode word's, the crossbar's own
; formats, and the registers the routines share (docs/microword.md, "The kernel and the primitives"). kernel.uc
; includes it; an overlay includes it too, beside its --import of calls.sym. Constants only: no words.

        .equ ERR_OVF      $01           ; ERRCODE's bits (contracts/host.md)
        .equ ERR_UNF      $02
        .equ ERR_DZ       $04
        .equ ERR_OPERR    $08
        .equ ERR_BADOP    $10
        .equ ERR_NOUCODE  $40
        .equ ERR_INEXACT  $80

        .equ MODE_ROUND   $10           ; the mode word's bits (R8's exponent): CONTROL's ROUND and SINGLE,
        .equ MODE_SINGLE  $80           ; beside FMT in bits 0-3 (docs/microword.md, format 9)
        .equ FMT_ARGS     9             ; the crossbar's formats of its own (docs/microword.md)
        .equ FMT_BYTE     10
        .equ FMT_RAWS     11            ; an element's raw bits, sign-extended, at mantissa bits 39-8
        .equ FMT_RAWU     12            ; the same, zero-extended
        .equ FMT_ARGS2    13            ; the job's PARAM, ROWS and MODES
        .equ FLAG_ACC      $02          ; a job's FLAGS (ARGS's byte 0: RJ's and RM's mantissa): accumulate
        .equ FLAG_SAT      $08          ; integers saturate
        .equ FLAG_UNSIGNED $10          ; the integer formats read unsigned

; The registers the routines share (spec, section 8: R0-R7 the host's). The scalar unit's scratch R8-R11 holds
; them; a job's routine may use them too within an element, and keeps nothing there across an element's end.
        .equ RM  8      ; the mode word: the arguments (format 9) in the mantissa, FMT and the mode in the exponent
        .equ RW  9      ; the working value: the sign, the exponent and the mantissa the primitives work on
        .equ RT  10     ; a temporary
        .equ RK  11     ; a temporary
        .equ RJ  12     ; a job's arguments, kept for its whole run (R12-R15 are the jobs')
        .equ RJ2 13     ; a job's second arguments (ARGS2), for a job that reads them (jargs2)
