; Fixed point and integer, $0600-$07FF (design.md, "Control store map"): the call table's exact integer entries
; 13-19 (ooap issue 46, step 4; contracts/firmware.md, "The call table"), on the one-cycle multiplier's parts, DSTEP,
; TSTLT and the raw formats; and the scalar commands FXMUL, FXDIV and FXRECIP (step 6), built on them, at the end.
;
; An integer here is raw: a 32-bit value at mantissa bits 39-8, bits 7-0 0, as RAWS and RAWU load it, two's
; complement, or unsigned where an entry reads RM's FLAG_UNSIGNED (the job's FLAGS, which jrest puts in RM). The
; sign bits beside the registers aren't the value's. The entries take RW (R9) and RT (R10) and answer in RW (imul's
; high half in RK, R11; icmp's answer in the flags). Each ends with CRTN, never DONE, and touches neither OPBUF nor
; TEXT; none calls another routine (depth 0). An overlay's job may call any of them. ildv, istv, idiv and imul are
; job-only: they read RM's FLAGS (FLAG_UNSIGNED, FLAG_SAT) or its FMT byte, which jrest puts there from the job's
; arguments. fxmul, fxdiv and icmp are context-free: they read only RW and RT, so a scalar routine may call them too.

        .org $600
        .context scalar

; -- fxmul (entry 13): RW = FixedMul(RW, RT), the spec's ((int64_t)a * b) >> 16, its low 32 bits ---------------------

fxmul:  a=RW mi=NOP,OR,ZA align=LDMA
        a=RT mi=NOP,OR,ZA align=LDMB
        dsrc=PROD msel=FIX b=RW mi=RAMF,OR,DZ seq=CRTN

; -- imul (entry 15): RW and RT's 64-bit product, its low 32 bits in RW and its high 32 in RK ---------------------
; Signed (HI32), or unsigned with RM's FLAG_UNSIGNED: HI40's bits 39-8 are the unsigned product's bits 63-32, and its
; low byte (bits 31-24, which LO32 has) is cleared. The low half is the same either way.

imul:   a=RW mi=NOP,OR,ZA align=LDMA
        a=RT mi=NOP,OR,ZA align=LDMB
        dsrc=IMM imm=FLAG_UNSIGNED a=RM mi=NOP,AND,DA flags      ; Z: signed
        dsrc=PROD msel=LO32 b=RW mi=RAMF,OR,DZ
        seq=CJP cond=Z next=imuls
        dsrc=PROD msel=HI40 b=RK mi=RAMF,OR,DZ                   ; bits 63-24; 23-0 into sticky
        dsrc=IMM imm=$FF a=RK b=RK mi=RAMF,NOTRS,DA seq=CRTN     ; bits 63-32 alone
imuls:  dsrc=PROD msel=HI32 b=RK mi=RAMF,OR,DZ seq=CRTN

; -- icmp (entry 19): RW against RT, in the flags, signed and unsigned at once -----------------------------------
; Z: equal. N: RW < RT signed (TSTLT: N XOR V, right where RW - RT overflows). C: RW >= RT unsigned (no borrow).
; Nothing else changes.

icmp:   a=RW b=RT mi=NOP,SUBS,AB carry=ONE sgn=TSTLT flags seq=CRTN

; -- ildv (entry 17) and istv (entry 18): an element raw, by its unit's width ---------------------------------------
; ildv: RW = the element at pointer A, its width's bytes (1, 2 or 4; a slot's bytes 0-3) sign-extended (RAWS), or
; zero-extended with RM's FLAG_UNSIGNED (RAWU), its exponent and sign 0; A steps. istv: the element at pointer D =
; RW's bits 39-8, its low bytes by D's width, unrounded; D steps. Both put the format latch back to RM's FMT after,
; as fstv leaves it, so fldv and fstv go on working between them.

ildv:   dsrc=IMM imm=FLAG_UNSIGNED a=RM mi=NOP,AND,DA flags      ; Z: signed
        dsrc=IMM imm=FMT_RAWS mi=NOP,OR,DZ vmem=LDFMT
        seq=CJP cond=Z next=ildr
        dsrc=IMM imm=FMT_RAWU mi=NOP,OR,DZ vmem=LDFMT
ildr:   vmem=RDA+
        dsrc=VMEM b=RW mi=RAMF,OR,DZ ei=RAMF,OR,DZ sgn=XBAR
rmfmt:  a=RM mi=NOP,OR,ZA                                       ; the format latch from RM's FMT byte
        dsrc=ALIGN align=RIMM imm=24 mi=NOP,OR,DZ vmem=LDFMT seq=CRTN

istv:   dsrc=IMM imm=FMT_RAWS mi=NOP,OR,DZ vmem=LDFMT
        a=RW mi=NOP,OR,ZA vmem=WRD+
        seq=CJP next=rmfmt

; -- fxdiv (entry 14): RW = FixedDiv(RW, RT) (the spec's section 5; contracts/host.md, D1) -------------------------
; id's answer wherever id's code has one; where it has none, the true quotient's sign saturated: b = 0 with DZ (by
; a's sign), a = INT32_MIN with -65,536 <= b < 65,536 with OPERR. id's own overflow test, (abs(a) >> 14) >= abs(b),
; saturates with no flag, with C's abs: abs(INT32_MIN) is negative, so b = INT32_MIN always saturates and
; a = INT32_MIN never does. Every saturation is INT32_MIN where a XOR b is negative, else INT32_MAX (b = 0's too),
; so S[RT] keeps that sign from the first word. Otherwise the quotient, (a << 16) / b truncated toward 0, is
; |a| x 2^16 / |b| by udiv32, negated by that sign.

fxdiv:  a=RW b=RT mi=NOP,EXOR,AB sgn=N                           ; S[RT]: a XOR b's sign, the answer's
        a=RT mi=NOP,OR,ZA flags                                  ; Z: b = 0; N: b < 0
        seq=CJP cond=Z next=fxdz
        seq=CJP cond=N next=fxbn
fxa:    a=RW mi=NOP,OR,ZA flags                                  ; N: a < 0
        seq=CJP cond=N next=fxan
fxid:   a=RW mi=NOP,OR,ZA                                        ; id's test: |a| >> 14 against |b|
        dsrc=ALIGN align=RIMM imm=14 b=RK mi=RAMF,OR,DZ
        a=RK b=RT mi=NOP,SUBS,AB carry=ONE flags                 ; N: |a| >> 14 < |b|, so the quotient fits
        seq=CJP cond=N next=fxgo
        seq=CJP next=satx
fxbn:   a=RT b=RT mi=RAMF,SUBS,ZA carry=ONE flags                ; |b|; N: b = INT32_MIN, whose abs() is negative
        seq=CJP cond=N next=satx
        seq=CJP next=fxa
fxan:   a=RW b=RW mi=RAMF,SUBS,ZA carry=ONE flags                ; |a|; N: a = INT32_MIN
        seq=CJP cond=N next=fxmin
        seq=CJP next=fxid

; a = INT32_MIN (|a| is 2^31, at bit 39), b neither 0 nor INT32_MIN: OPERR where the quotient doesn't fit, |b|
; under 65,536, or 65,536 with b < 0 (+2^31); b = 65,536 gives INT32_MIN exactly, and a larger |b| fits
fxmin:  dsrc=IMM imm=1 mi=NOP,OR,DZ
        dsrc=ALIGN align=LIMM imm=24 b=RK mi=RAMF,OR,DZ          ; 65,536 at the integers' place
        a=RK b=RT mi=NOP,SUBR,AB carry=ONE flags                 ; |b| - 65,536
        seq=CJP cond=N next=fxoperr
        seq=CJP cond=Z next=fxedge
        seq=CJP next=fxgo
fxedge: a=RT sgn=TSTA flags                                      ; N: the answer negative (b > 0): it fits
        seq=CJP cond=N next=fxgo
fxoperr: dsrc=IMM imm=ERR_OPERR mi=NOP,OR,DZ host=ERR
        seq=CJP next=satx
fxdz:   dsrc=IMM imm=ERR_DZ mi=NOP,OR,DZ host=ERR
        seq=CJP next=satx

; the divide: the dividend |a| x 2^31 across RW (its high 40 bits) and Q (its low 40), so the quotient is
; |a| x 2^16 / |b| (udiv32)
fxgo:   a=RW mi=NOP,OR,ZA
        dsrc=ALIGN align=LIMM imm=23 mi=QREG,OR,DZ               ; Q: |a|'s low 9 bits at its top
        a=RW mi=NOP,OR,ZA
        dsrc=ALIGN align=RIMM imm=17 b=RW mi=RAMF,OR,DZ flags    ; RW: |a| >> 9; N clear for the first step
        seq=CJP next=udiv32

; -- idiv (entry 16): RW = RW / RT, truncated toward 0, as C (contracts/host.md, "Integer arithmetic") ------------
; Two's complement, or unsigned with RM's FLAG_UNSIGNED. b = 0 gives, with DZ, 0 for a = 0, else the largest or the
; smallest by a's sign (unsigned: the largest). INT32_MIN / -1 wraps to INT32_MIN, or with RM's FLAG_SAT gives
; INT32_MAX with OVF.

idiv:   a=RT mi=NOP,OR,ZA flags                                  ; Z: b = 0
        seq=CJP cond=Z next=idz
        dsrc=IMM imm=FLAG_UNSIGNED a=RM mi=NOP,AND,DA flags      ; Z: signed
        seq=CJP cond=Z next=ids
        b=RT sgn=CLR                                             ; unsigned: the values as they are, the answer
        seq=CJP next=idgo                                        ; positive
ids:    a=RW b=RT mi=NOP,EXOR,AB sgn=N                           ; S[RT]: the quotient's sign
        a=RT mi=NOP,OR,ZA flags                                  ; N: b < 0
        seq=CJP cond=N next=idbn
ida:    a=RW mi=NOP,OR,ZA flags                                  ; N: a < 0
        seq=CJP cond=N next=idan
        seq=CJP next=idgo
idbn:   a=RT b=RT mi=RAMF,SUBS,ZA carry=ONE                      ; |b| (INT32_MIN's is 2^31, as unsigned)
        seq=CJP next=ida
idan:   a=RW b=RW mi=RAMF,SUBS,ZA carry=ONE flags                ; |a|; N: a = INT32_MIN
        seq=CJP cond=N next=idmin

; the divide: the dividend |a| x 2^15 across RW and Q, so the quotient is |a| / |b| (udiv32)
idgo:   a=RW mi=NOP,OR,ZA
        dsrc=ALIGN align=LIMM imm=7 mi=QREG,OR,DZ                ; Q: |a|'s low 25 bits at its top
        a=RW mi=NOP,OR,ZA
        dsrc=ALIGN align=RIMM imm=33 b=RW mi=RAMF,OR,DZ flags    ; RW: |a| >> 25; N clear for the first step
        seq=CJP next=udiv32

; a = INT32_MIN, signed: only INT32_MIN / -1 doesn't fit (+2^31). The divide gives its wrap, INT32_MIN; with SAT,
; INT32_MAX and OVF
idmin:  dsrc=IMM imm=FLAG_SAT a=RM mi=NOP,AND,DA flags           ; Z: it wraps
        seq=CJP cond=Z next=idgo
        dsrc=IMM imm=$100 a=RT mi=NOP,EXOR,DA flags              ; Z: |b| is 1
        seq=CJP cond=Z next=idm1
        seq=CJP next=idgo
idm1:   a=RT sgn=TSTA flags                                      ; N: the answer negative (b = 1): it fits
        seq=CJP cond=N next=idgo
        dsrc=IMM imm=ERR_OVF mi=NOP,OR,DZ host=ERR
        seq=CJP next=satx                                        ; S[RT] clear: INT32_MAX

idz:    dsrc=IMM imm=ERR_DZ mi=NOP,OR,DZ host=ERR
        a=RW b=RT mi=NOP,OR,ZA sgn=N flags                       ; Z: 0 / 0 is 0; S[RT]: a's sign
        seq=CRTN cond=Z
        dsrc=IMM imm=FLAG_UNSIGNED a=RM mi=NOP,AND,DA flags
        seq=CJP cond=Z next=satx                                 ; signed: by a's sign
        dsrc=ZERO b=RW mi=RAMF,EXNOR,DZ                          ; unsigned: the largest, 2^32 - 1
        dsrc=IMM imm=$FF a=RW b=RW mi=RAMF,NOTRS,DA seq=CRTN

; -- satx: RW = INT32_MIN where S[RT] is set, else INT32_MAX: the divides' saturations ----------------------------

satx:   a=RT sgn=TSTA flags                                      ; N: S[RT]
        dsrc=ZERO b=RW mi=RAMD,OR,DZ carry=F1                    ; INT32_MIN: 1 at bit 39
        seq=CRTN cond=N
        dsrc=IMM imm=$100 a=RW b=RW mi=RAMF,SUBR,DA carry=ONE seq=CRTN   ; INT32_MAX: 2^39 - 2^8

; -- udiv32: the 32-bit quotient's magnitude by 32 DSTEPs, negated where S[RT] is set, into RW --------------------
; In: the dividend X across RW (its high 40 bits, the first partial remainder) and Q (its low 40), the divisor's
; magnitude |b| in RT (at bits 39-8), and the N flag clear, latched by the word that wrote RW. The divisor goes to
; bits 37-6 (|b| x 2^6, under 2^38), so a partial remainder, under twice it, keeps its sign across each step's
; shift. Each step is r = 2(r -+ |b| x 2^6) with Q's top bit in below and its quotient bit into Q
; (docs/microword.md, DSTEP; every DSTEP word carries FLAGS, so the next sees its sign): X doubled, less the divisor
; x 2^41 where the bit is 1. So after 32 the quotient, X / (|b| x 2^15), is Q's bits 31-0. The caller places X so
; that the quotient is under 2^32, which keeps the first partial remainder under twice the divisor.

        .macro DSTEP8
        a=RT b=RW mi=RAMQU,ADD,AB sgn=DSTEP flags
        a=RT b=RW mi=RAMQU,ADD,AB sgn=DSTEP flags
        a=RT b=RW mi=RAMQU,ADD,AB sgn=DSTEP flags
        a=RT b=RW mi=RAMQU,ADD,AB sgn=DSTEP flags
        a=RT b=RW mi=RAMQU,ADD,AB sgn=DSTEP flags
        a=RT b=RW mi=RAMQU,ADD,AB sgn=DSTEP flags
        a=RT b=RW mi=RAMQU,ADD,AB sgn=DSTEP flags
        a=RT b=RW mi=RAMQU,ADD,AB sgn=DSTEP flags
        .endm

udiv32: a=RT mi=NOP,OR,ZA
        dsrc=ALIGN align=RIMM imm=2 b=RT mi=RAMF,OR,DZ           ; the divisor at bits 37-6
        DSTEP8
        DSTEP8
        DSTEP8
        DSTEP8
        mi=NOP,OR,ZQ                                             ; the quotient, at bits 31-0
        dsrc=ALIGN align=LIMM imm=8 a=RT b=RW mi=RAMF,OR,DZ sgn=TSTA flags   ; at bits 39-8; N: S[RT]
        seq=CJP cond=N next=uneg
        seq=CRTN
uneg:   a=RW b=RW mi=RAMF,SUBS,ZA carry=ONE seq=CRTN

; -- FXMUL ($20), FXDIV ($21) and FXRECIP ($22): the scalar fixed-point commands (contracts/host.md) -------------
; OPBUF[0-3] = FixedMul or FixedDiv of OPBUF[0-3] and OPBUF[4-7], or FixedRecip of OPBUF[0-3]: fxmul's and fxdiv's
; words, and udiv32's. They ignore REGSEL and FMT, so they need no args. a is read raw (RAWS, at bits 39-8); b, at
; OPBUF[4-7], through format 8 (INT32HI), which gives its magnitude at bits 31-0 and its sign, made raw here. The
; answer is stored raw, bytes 0-3; FXDIV's flags are fxdiv's.

fxab:   dsrc=IMM imm=8 mi=NOP,OR,DZ vmem=LDFMT                   ; b, OPBUF[4-7]
        dsrc=OPBUF b=RT mi=RAMF,OR,DZ ei=RAMF,OR,DZ sgn=XBAR
        dsrc=IMM imm=FMT_RAWS mi=NOP,OR,DZ vmem=LDFMT            ; a, OPBUF[0-3]
        dsrc=OPBUF b=RW mi=RAMF,OR,DZ ei=RAMF,OR,DZ
        a=RT mi=NOP,OR,ZA
        dsrc=ALIGN align=LIMM imm=8 a=RT b=RT mi=RAMF,OR,DZ sgn=TSTA flags   ; |b| at bits 39-8; N: b < 0
        seq=CJP cond=N next=fxabn
        seq=CRTN
fxabn:  a=RT b=RT mi=RAMF,SUBS,ZA carry=ONE seq=CRTN             ; b, negative

fxmulc: seq=CJS next=fxab
        seq=CJS next=fxmul
fxput:  a=RW mi=NOP,OR,ZA ei=NOP,OR,ZA host=OPBUF                ; the format latch RAWS (or RAWU): bits 39-8
        seq=CRTN host=DONE
fxdivc: seq=CJS next=fxab
        seq=CJS next=fxdiv
        seq=CJP next=fxput

; FixedRecip: 0xFFFFFFFF / x unsigned, by udiv32: the dividend (2^32 - 1) x 2^15 across RW (127) and Q (2^40 -
; 2^15); x = 0 gives 0xFFFFFFFF
fxrcpc: dsrc=IMM imm=FMT_RAWU mi=NOP,OR,DZ vmem=LDFMT
        dsrc=OPBUF b=RT mi=RAMF,OR,DZ ei=RAMF,OR,DZ sgn=CLR      ; x, unsigned; the quotient positive
        a=RT mi=NOP,OR,ZA flags                                  ; Z: x = 0
        seq=CJP cond=Z next=fxr0
        dsrc=ZERO mi=NOP,EXNOR,DZ                                ; all 40 bits 1
        dsrc=ALIGN align=LIMM imm=15 mi=QREG,OR,DZ               ; Q: bits 39-15
        dsrc=IMM imm=127 b=RW mi=RAMF,OR,DZ flags                ; RW: 127; N clear for the first step
        seq=CJS next=udiv32
        seq=CJP next=fxput
fxr0:   dsrc=ZERO b=RW mi=RAMF,EXNOR,DZ
        dsrc=IMM imm=$FF a=RW b=RW mi=RAMF,NOTRS,DA
        seq=CJP next=fxput

        .map $20 fxmulc
        .map $21 fxdivc
        .map $22 fxrcpc
