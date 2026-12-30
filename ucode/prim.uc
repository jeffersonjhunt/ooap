; The primitives, $0100-$02FF (design.md, "Control store map"): normalize, round in both modes, the range's
; saturation and flush, the shift that takes a value to a given exponent, and the integer store. Every other block
; calls them, scalar routines and jobs alike (written once, shared: the owner, 2026-12-19).
;
; They work on RW, the working value: its sign (the sign unit's), its exponent and its 40-bit mantissa, the value
; -1^sign x mantissa x 2^(exponent - 40). A normalized mantissa has its leading 1 at bit 39; 0 is mantissa 0,
; exponent 0, sign 0. A register holds 32 significant bits (bits 39-8), or 24 under SINGLE (bits 39-16), within
; MBF's range: exponent -127 to 127 (contracts/host.md, "Formats").
;
; RM's exponent is the mode word (kernel.uc): the precision is SINGLE's, the rule ROUND's. They may change RT, RK,
; Q and sticky, and nothing else but RW. AP8 group 1 (ooap issue 16).

        .org $100
        .context scalar

; -- norm: RW (its mantissa not 0) normalized: the leading 1 to bit 39, the exponent less the shift ---------------
; LZC counts the Y latch's leading zeros: the exponent takes them all, and the barrel shifter takes them all in one
; word (ooap issue 46, U2), so the loop that follows finds bit 39 set at once.

norm:   a=RW mi=NOP,OR,ZA                                       ; the Y latch: RW's mantissa
        dsrc=LZC a=RW b=RW mi=NOP,OR,ZA ei=RAMF,SUBR,DA carry=ONE ; the exponent less the zeros; the latch kept
        dsrc=ALIGN align=LLZC b=RW mi=RAMF,OR,DZ flags          ; all the zeros
nloop:  seq=CRTN cond=NORM
        a=RW b=RW mi=RAMU,OR,ZA carry=Z flags seq=CJP next=nloop  ; a bit at a time

; -- round: RW rounded to the mode's precision by the mode's rule ----------------------------------------------------
; RW is normalized or 0; the bits below bit 0 that sticky holds count. The rule: MBF mode a half away from zero (a
; conversion's, GW-BASIC's $CSD), nearest-even mode a half to even (contracts/host.md, "Rounding"). Under SINGLE
; the mantissa goes a byte right first, so the rounding is always at bit 7 (the guard), and back after. A carry
; out of the top makes the mantissa 0: then it is 1 at bit 39 and the exponent goes up. RT's mantissa is left
; holding the bits that were dropped (not 0: the value wasn't exact). Sticky is clear after.

round:  a=RW mi=NOP,OR,ZA flags                                 ; Z: RW is 0
        seq=CRTN cond=Z
        dsrc=IMM imm=MODE_SINGLE a=RM ei=NOP,AND,DA flags       ; EZERO: 32 bits
        seq=CJP cond=EZERO next=rstk
        a=RW mi=NOP,OR,ZA
        dsrc=ALIGN align=RIMM imm=8 b=RW mi=RAMF,OR,DZ          ; 24 bits: a byte right, its bits into sticky
rstk:   seq=CJP cond=STICKY next=rfold
        seq=CJP next=rbits
rfold:  dsrc=IMM imm=1 a=RW b=RW mi=RAMF,OR,DA host=CLRSTK      ; sticky into bit 0, below the guard
rbits:  dsrc=IMM imm=$FF a=RW b=RT mi=RAMF,AND,DA               ; what the rounding drops
        dsrc=IMM imm=MODE_ROUND a=RM ei=NOP,AND,DA flags        ; EZERO: MBF mode, a half away from zero
        seq=CJP cond=EZERO next=rup
        dsrc=IMM imm=$100 a=RW mi=NOP,AND,DA flags              ; Z: the last bit kept is 0
        seq=CJP cond=Z next=rdown
rup:    dsrc=IMM imm=$7F a=RW b=RW mi=RAMF,ADD,DA carry=ONE     ; + a half
        seq=CJP next=rcut
rdown:  dsrc=IMM imm=$7F a=RW b=RW mi=RAMF,ADD,DA carry=Z       ; + a half less the least: a tie stays down
rcut:   dsrc=IMM imm=MODE_SINGLE a=RM ei=NOP,AND,DA flags
        dsrc=IMM imm=$FF a=RW b=RW mi=RAMF,NOTRS,DA             ; the bits below the precision dropped
        seq=CJP cond=EZERO next=rtop a=RW mi=NOP,OR,ZA          ; (the Y latch kept: RW's mantissa)
        dsrc=ALIGN align=LIMM imm=8 b=RW mi=RAMF,OR,DZ          ; 24 bits: back a byte left
rtop:   a=RW mi=NOP,OR,ZA flags                                 ; Z: the carry left the top
        seq=CJP cond=Z next=rcarry
        seq=CRTN
rcarry: dsrc=IMM imm=1 a=RW b=RW mi=RAMD,OR,ZA ei=RAMF,ADD,DA carry=F1 seq=CRTN   ; 1 at bit 39, the exponent + 1

; -- range: RW (rounded) held to MBF's range ---------------------------------------------------------------------
; Past it (2^127 or more), +-max at the mode's precision with OVF; below it (under 2^-128), 0 with UNF. The
; operation that saturates or flushes says so (contracts/host.md).

range:  a=RW mi=NOP,OR,ZA flags
        seq=CRTN cond=Z
        dsrc=IMM imm=128 a=RW ei=NOP,SUBR,DA carry=ONE flags    ; the exponent less 128: not negative is past it
        seq=CJP cond=ENEG next=rglo
        dsrc=IMM imm=ERR_OVF mi=NOP,OR,DZ host=ERR
        seq=CJP next=max
rglo:   dsrc=IMM imm=127 a=RW ei=NOP,ADD,DA flags               ; the exponent plus 127: negative is below it
        seq=CJP cond=ENEG next=rgunf
        seq=CRTN
rgunf:  dsrc=IMM imm=ERR_UNF mi=NOP,OR,DZ host=ERR

; -- zero: RW = 0 --------------------------------------------------------------------------------------------------
zero:   dsrc=ZERO b=RW mi=RAMF,OR,DZ ei=RAMF,OR,DZ sgn=CLR seq=CRTN

; -- max: RW = +-max at the mode's precision, its sign kept: the exponent 127, the mantissa's bits all 1 ------------
max:    dsrc=ZERO b=RW mi=RAMF,EXNOR,DZ                         ; all 40 bits 1
        dsrc=IMM imm=MODE_SINGLE a=RM ei=NOP,AND,DA flags
        dsrc=IMM imm=$FF a=RW b=RW mi=RAMF,NOTRS,DA             ; 32 bits
        seq=CJP cond=EZERO next=maxe
        dsrc=IMM imm=$FF mi=NOP,OR,DZ
        dsrc=ALIGN align=LIMM imm=8 a=RW b=RW mi=RAMF,NOTRS,DA  ; 24 bits
maxe:   dsrc=IMM imm=127 b=RW ei=RAMF,OR,DZ seq=CRTN

; -- denorm: RW's mantissa shifted right until its exponent is RK's ------------------------------------------------
; RW's exponent must be RK's or less. Whole bytes by the aligner while 8 bits or more are to go, then a bit at a
; time; every bit shifted out goes into sticky. Q's exponent counts the bits.

denorm: a=RW b=RK ei=QREG,SUBR,AB carry=ONE                     ; Q: the bits to go, RK's exponent less RW's
        a=RK b=RW ei=RAMF,OR,ZA                                 ; RW's exponent RK's
dloop:  dsrc=IMM imm=8 a=RW mi=NOP,OR,ZA ei=QREG,SUBR,DQ carry=ONE flags   ; a byte less to go; the Y latch RW's
        seq=CJP cond=ENEG next=dbits a=RW mi=NOP,OR,ZA
        dsrc=ALIGN align=RIMM imm=8 b=RW mi=RAMF,OR,DZ          ; a byte right
        seq=CJP next=dloop
dbits:  dsrc=IMM imm=8 ei=QREG,ADD,DQ                           ; the 0-7 bits left
dbit:   ei=NOP,OR,ZQ flags                                      ; EZERO: none
        seq=CRTN cond=EZERO
        a=RW b=RW mi=RAMD,OR,ZA ei=QREG,SUBR,ZQ carry=Z seq=CJP next=dbit   ; a bit right, one less to go

; -- toint: RW to an integer of RT's exponent bits (8, 16 or 32), truncated toward 0 --------------------------------
; Its magnitude ends in RW's mantissa (exponent 40) and its sign in RW's: what the crossbar stores for INT8, INT16,
; INT32 and FIXED (FIXED's caller adds 16 to the exponent first). Outside the integer's range it saturates, to its
; most negative or most positive, with OPERR (contracts/host.md, "Stores"). With an exponent e, the truncated
; magnitude n has e bits: e of b or less fits, but for e = b, where only n = 2^(b-1) with the sign set does.

toint:  a=RW mi=NOP,OR,ZA ei=NOP,OR,ZA flags                    ; Z: 0; the exponent 0 or less: under 1
        seq=CJP cond=Z next=zero
        seq=CJP cond=ENEG next=zero
        seq=CJP cond=EZERO next=zero
        a=RW b=RT ei=NOP,SUBS,AB carry=ONE flags                ; e - b
        seq=CJP cond=ENEG next=tifit
        seq=CJP cond=EZERO next=tiedge
tisat:  dsrc=IMM imm=ERR_OPERR mi=NOP,OR,DZ host=ERR
        dsrc=ZERO b=RW mi=RAMD,OR,DZ carry=F1                   ; 1 at bit 39
        a=RT b=RW ei=RAMF,OR,ZA                                 ; at exponent b: 2^(b-1)
        dsrc=IMM imm=40 b=RK ei=RAMF,OR,DZ
        seq=CJS next=denorm
        a=RW sgn=TSTA flags                                     ; N: the sign
        seq=CRTN cond=N                                         ; -2^(b-1), the most negative
        dsrc=IMM imm=1 a=RW b=RW mi=RAMF,SUBR,DA carry=ONE seq=CRTN   ; 2^(b-1) - 1, the most positive
tifit:  dsrc=IMM imm=40 b=RK ei=RAMF,OR,DZ
        seq=CJP next=denorm
tiedge: dsrc=IMM imm=40 b=RK ei=RAMF,OR,DZ
        seq=CJS next=denorm
        dsrc=IMM imm=1 a=RW b=RK mi=RAMF,SUBR,DA carry=ONE      ; n - 1
        a=RW b=RK mi=NOP,AND,AB sgn=TSTA flags                  ; Z: n is 2^(b-1); N: the sign
        seq=CJP cond=N next=tineg
        seq=CJP next=tisat
tineg:  seq=CRTN cond=Z
        seq=CJP next=tisat
