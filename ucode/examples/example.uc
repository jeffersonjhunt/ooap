; EXAMPLE.MC: a small, general overlay, for ooap's own tests (ooap issue 29). It ships here, never on a card. Its two
; operations are the two things any overlay does: a walk through a table by computed addresses (LDPTR, a loop, and
; jnext at each step), and arithmetic that calls the resident microcode through the call table. A program's own
; overlay would use either as it is.
;
;     tools/make_fw.py --build 0 --dev --calls calls.sym OUT
;     tools/uasm.py ucode/examples/example.uc --import OUT/calls.sym -o EXAMPLE.MC --header EXAMPLE.h
;
; Both take INT32 elements (JOB's FMT 4).
;
; $80 BSEARCH: D = the index in B's table of each key in A, or -1 where the table hasn't it. B's handle holds the
;     table's length n at element 0, then its n values, ascending. COUNT is the keys; B's stride is 0, since
;     LDPTR places B (so the front end's whole-run check is of B's element 0: the table, the bounded unit holds
;     every access to B's handle).
; $81 IADD: D = A + B, exactly, as an INT32: past its range it saturates, with OPERR (fstv's store). A is loaded
;     by fldv, and the sum normalized and stored by norm and fstv, so it runs the call table's entries.

        .bank 1
        .name EXAMPLE
        .revision 1
        .include "../names.uc"
        .context job

        .equ RLO  13    ; BSEARCH: the lowest index still possible
        .equ RHI  14    ; the highest
        .equ RKEY 15    ; the key, two's complement
        .equ RX   13    ; IADD: A, two's complement
        .equ RY   14    ; B, then the sum

; -- BSEARCH ---------------------------------------------------------------------------------------------------------

bsearch: seq=CJS next=jargs
bkey:   vmem=RDA+                                               ; the key: its magnitude and sign
        dsrc=VMEM b=RKEY mi=RAMF,OR,DZ sgn=XBAR
        a=RKEY sgn=TSTA flags
        seq=CJP cond=N next=bkneg
        seq=CJP next=blen
bkneg:  a=RKEY b=RKEY mi=RAMF,SUBS,ZA carry=ONE                 ; 0 - |key|
blen:   dsrc=ZERO mi=NOP,OR,DZ vmem=LDPTR unit=B                ; B at its element 0: the table's length
        vmem=RDB
        dsrc=VMEM b=RHI mi=RAMF,OR,DZ
        a=RHI b=RHI mi=RAMF,SUBR,ZA carry=Z                     ; hi = n - 1
        dsrc=ZERO b=RLO mi=RAMF,OR,DZ                           ; lo = 0
bloop:  a=RLO b=RHI mi=NOP,SUBR,AB carry=ONE flags              ; N: hi - lo is negative, no more to look at
        seq=CJP cond=N next=bnone
        a=RLO b=RT mi=RAMF,OR,ZA
        a=RHI b=RT mi=RAMD,ADD,AB carry=Z                       ; mid = (lo + hi) / 2
        a=RT mi=NOP,ADD,ZA carry=ONE vmem=LDPTR unit=B          ; B at mid + 1: past the length
        vmem=RDB
        dsrc=VMEM b=RK mi=RAMF,OR,DZ sgn=XBAR                   ; the table's value there
        a=RK sgn=TSTA flags
        seq=CJP cond=N next=btneg
        seq=CJP next=bcmp
btneg:  a=RK b=RK mi=RAMF,SUBS,ZA carry=ONE
bcmp:   a=RKEY b=RK mi=NOP,SUBS,AB carry=ONE flags              ; key - value
        seq=CJP cond=Z next=bfound
        seq=CJP cond=N next=bless
        a=RT b=RLO mi=RAMF,ADD,ZA carry=ONE                     ; lo = mid + 1
        seq=CJP next=bstep
bless:  a=RT b=RHI mi=RAMF,SUBR,ZA carry=Z                      ; hi = mid - 1
bstep:  seq=CJS next=jnext                                      ; a step of the walk: a scalar command may come in
        seq=CJP next=bloop
bfound: a=RT b=RW mi=RAMF,OR,ZA sgn=CLR
        seq=CJP next=bout
bnone:  dsrc=IMM imm=1 b=RW mi=RAMF,OR,DZ sgn=SET               ; -1
bout:   a=RW mi=NOP,OR,ZA vmem=WRD+ host=ENDEL
        seq=CJS next=jnext
        seq=CJP cond=CZERO next=jend
        seq=CJP next=bkey

; -- IADD ------------------------------------------------------------------------------------------------------------

iadd:   seq=CJS next=jargs
iloop:  seq=CJS next=fldv                                       ; RW = A, a register's value; A steps
        dsrc=IMM imm=40 b=RK ei=RAMF,OR,DZ
        seq=CJS next=denorm                                     ; its magnitude as an integer, exponent 40
        a=RW sgn=TSTA flags
        seq=CJP cond=N next=ixneg
        a=RW b=RX mi=RAMF,OR,ZA
        seq=CJP next=iyget
ixneg:  a=RW b=RX mi=RAMF,SUBS,ZA carry=ONE                     ; 0 - |A|
iyget:  vmem=RDB+                                               ; B through the crossbar: its magnitude and sign
        dsrc=VMEM b=RY mi=RAMF,OR,DZ sgn=XBAR
        a=RY sgn=TSTA flags
        seq=CJP cond=N next=iyneg
        seq=CJP next=isum
iyneg:  a=RY b=RY mi=RAMF,SUBS,ZA carry=ONE
isum:   a=RX b=RY mi=RAMF,ADD,AB                                ; the sum, exactly, in 40 bits
        dsrc=IMM imm=40 a=RY b=RW mi=RAMF,OR,ZA ei=RAMF,OR,DZ sgn=N flags  ; RW = it, its sign the top bit
        seq=CJP cond=Z next=istore                              ; 0: nothing to normalize
        seq=CJP cond=N next=ineg
        seq=CJP next=inorm
ineg:   a=RW b=RW mi=RAMF,SUBS,ZA carry=ONE                     ; the magnitude
inorm:  seq=CJS next=norm
istore: seq=CJS next=fstv                                       ; D = RW, by the job's format; D steps
        host=ENDEL
        seq=CJS next=jnext
        seq=CJP cond=CZERO next=jend
        seq=CJP next=iloop

        .mapjob $80 bsearch
        .mapjob $81 iadd
