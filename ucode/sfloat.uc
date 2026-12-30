; Scalar float, $0300-$05FF (design.md, "Control store map"). AP8 group 1 (ooap issue 16) writes FLD and FST, the
; loads and stores the primitives exist for, so the FLD vectors run them; ooap issue 46's step 6 adds FADD, FSUB,
; FMUL, FDIV and FSQRT; the rest of the block is group 2's.

        .org $300
        .context scalar

; -- FLD ($01): R[d] = OPBUF, loaded by FMT -------------------------------------------------------------------------
; contracts/host.md, "Loads": rounded to the register by the mode (a conversion's rule) and held to the range; an
; IEEE infinity +-max with OPERR, a NaN 0 with OPERR; an MBF64 that lost bits INEXACT. FMT 8-15: BADOP, and R[d] 0.

fld:    dsrc=OPBUF b=RW mi=RAMF,OR,DZ ei=RAMF,OR,DZ sgn=XBAR    ; through the crossbar, by FMT
        seq=CJS next=args
        dsrc=IMM imm=8 a=RM ei=NOP,AND,DA flags                 ; EZERO: FMT 0-7
        seq=CJP cond=EZERO next=fld1
        dsrc=IMM imm=ERR_BADOP mi=NOP,OR,DZ host=ERR
        dsrc=ZERO b=d mi=RAMF,OR,DZ ei=RAMF,OR,DZ sgn=CLR seq=CRTN host=DONE
fld1:   seq=CJS next=fldcvt
        a=RW b=d mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY
        seq=CRTN host=DONE

; fldcvt: RW, as the crossbar loaded it by RM's FMT, made a register's value: rounded by the mode, held to the
; range, an IEEE special and an MBF64's lost bits reported. FLD's and fldv's, shared.
fldcvt: dsrc=IMM imm=129 a=RW mi=NOP,OR,ZA ei=NOP,SUBR,DA carry=ONE flags   ; Z: 0; EZERO: IEEE's 255
        seq=CJP cond=EZERO next=fldsp
        seq=CJP cond=Z next=zero                                ; an integer's 0 has exponent 40
        seq=CJS next=norm                                       ; an integer's magnitude; a float is already
        seq=CJS next=round
        seq=CJS next=range
        dsrc=IMM imm=$F a=RM b=RK ei=RAMF,AND,DA                ; FMT
        dsrc=IMM imm=7 a=RK ei=NOP,EXOR,DA flags                ; EZERO: MBF64
        seq=CJP cond=EZERO next=fldx
        seq=CRTN
fldx:   a=RT mi=NOP,OR,ZA flags                                 ; Z: round dropped nothing
        seq=CRTN cond=Z
        dsrc=IMM imm=ERR_INEXACT mi=NOP,OR,DZ host=ERR seq=CRTN
fldsp:  dsrc=IMM imm=ERR_OPERR mi=NOP,OR,DZ host=ERR            ; an infinity's mantissa is 1 at bit 39 alone
        a=RW b=RK mi=RAMU,OR,ZA carry=Z
        a=RK mi=NOP,OR,ZA flags                                 ; Z: an infinity
        seq=CJP cond=Z next=max
        seq=CJP next=zero                                       ; a NaN

; -- FST ($02): OPBUF = R[s], stored by FMT ------------------------------------------------------------------------
; contracts/host.md, "Stores": MBF40 and MBF64 as they are; MBF32 rounded to 24 bits by the mode's rule and held to
; the range; IEEE32 rounded to 24 bits, under 2^-126 0 with UNF; the integers and FIXED by toint. FMT 8-15: BADOP.
; A format that rounds to 24 bits sets SINGLE in RM's mode word, which nothing after reads as the command's.

fst:    a=s b=RW mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY
        seq=CJS next=args
        dsrc=IMM imm=8 a=RM ei=NOP,AND,DA flags                 ; EZERO: FMT 0-7
        seq=CJP cond=EZERO next=fst1
        dsrc=IMM imm=ERR_BADOP mi=NOP,OR,DZ host=ERR
        seq=CRTN host=DONE
fst1:   seq=CJS next=fstcvt
        a=RW mi=NOP,OR,ZA ei=NOP,OR,ZA host=OPBUF
        seq=CRTN host=DONE

; fstcvt: RW made ready for a store by RM's FMT (0-7), and the format latch set to it: FST's and fstv's, shared.
; The integers' and FIXED's set the latch first and end in toint, so it returns for them (a tail call: FST's
; stack depth is what it was).
fstcvt: dsrc=IMM imm=4 a=RM ei=NOP,AND,DA flags
        seq=CJP cond=EZERO next=fst03
        dsrc=IMM imm=2 a=RM ei=NOP,AND,DA flags
        seq=CJP cond=EZERO next=fst45
        dsrc=IMM imm=1 a=RM ei=NOP,AND,DA flags
        seq=CJP cond=EZERO next=fmbf32
        seq=CJP next=fmbf64
fst45:  dsrc=IMM imm=1 a=RM ei=NOP,AND,DA flags
        seq=CJP cond=EZERO next=fint32
        seq=CJP next=ffixed
fst03:  dsrc=IMM imm=2 a=RM ei=NOP,AND,DA flags
        seq=CJP cond=EZERO next=fst01
        dsrc=IMM imm=1 a=RM ei=NOP,AND,DA flags
        seq=CJP cond=EZERO next=fint8
        seq=CJP next=fint16
fst01:  dsrc=IMM imm=1 a=RM ei=NOP,AND,DA flags
        seq=CJP cond=EZERO next=fmbf40
        seq=CJP next=fieee

fmbf40: dsrc=IMM imm=0 mi=NOP,OR,DZ vmem=LDFMT seq=CRTN
fmbf64: dsrc=IMM imm=7 mi=NOP,OR,DZ vmem=LDFMT seq=CRTN
fmbf32: dsrc=IMM imm=MODE_SINGLE a=RM b=RM ei=RAMF,OR,DA
        seq=CJS next=round
        seq=CJS next=range
        dsrc=IMM imm=6 mi=NOP,OR,DZ vmem=LDFMT seq=CRTN
fieee:  dsrc=IMM imm=MODE_SINGLE a=RM b=RM ei=RAMF,OR,DA
        seq=CJS next=round
        dsrc=IMM imm=126 a=RW ei=NOP,ADD,DA flags               ; the exponent plus 126, 0 or less: under 2^-126
        seq=CJP cond=ENEG next=fieeeu
        seq=CJP cond=EZERO next=fieeeu
        seq=CJP next=fieeew
fieeeu: dsrc=IMM imm=ERR_UNF mi=NOP,OR,DZ host=ERR
        seq=CJS next=zero
fieeew: dsrc=IMM imm=1 mi=NOP,OR,DZ vmem=LDFMT seq=CRTN
fint8:  dsrc=IMM imm=2 mi=NOP,OR,DZ vmem=LDFMT
        dsrc=IMM imm=8 b=RT ei=RAMF,OR,DZ
        seq=CJP next=toint
fint16: dsrc=IMM imm=3 mi=NOP,OR,DZ vmem=LDFMT
        dsrc=IMM imm=16 b=RT ei=RAMF,OR,DZ
        seq=CJP next=toint
fint32: dsrc=IMM imm=4 mi=NOP,OR,DZ vmem=LDFMT
        dsrc=IMM imm=32 b=RT ei=RAMF,OR,DZ
        seq=CJP next=toint
ffixed: dsrc=IMM imm=5 mi=NOP,OR,DZ vmem=LDFMT
        dsrc=IMM imm=16 a=RW b=RW ei=RAMF,ADD,DA                ; x 65,536
        dsrc=IMM imm=32 b=RT ei=RAMF,OR,DZ
        seq=CJP next=toint

; -- fldv and fstv: FLD and FST for a job, through vector memory (call-table entries 11 and 12) -----------------
; Job-safe: they end with CRTN, never DONE, and touch neither OPBUF nor TEXT. The format is RM's FMT, which jrest
; puts there from the job's FMT. fldv reads the element at pointer A into RW and steps A; fstv writes RW to the
; element at pointer D, in the job's format, and steps D. Like FLD and FST they may change RT, RK, Q, sticky, the
; flags and RM's SINGLE (a store that rounds to 24 bits sets it); fstv leaves the format latch at the job's FMT.

fldv:   vmem=RDA+
        dsrc=VMEM b=RW mi=RAMF,OR,DZ ei=RAMF,OR,DZ sgn=XBAR seq=CJP next=fldcvt
fstv:   seq=CJS next=fstcvt
        a=RW mi=NOP,OR,ZA ei=NOP,OR,ZA vmem=WRD+ seq=CRTN

; -- the arithmetic: FADD ($08), FSUB ($09), FMUL ($0A), FDIV ($0B) and FSQRT ($0D) -------------------------------
; R[d] = R[d] op src, FSQRT R[d] = the root of src (contracts/host.md, "Commands"): src is OPBUF loaded by FMT as FLD
; loads it, or R[s] with CMD's bit 6 ($48-$4B, $4D). FMT 8-15 sets BADOP and src is 0. Nearest-even mode rounds
; the true value once, to even; MBF mode takes GW-BASIC's own steps for FADD, FSUB, FMUL and FDIV (ref/gw.py),
; and FSQRT rounds once in both. On the one-cycle multiplier (FMUL's PROD HI40), the barrel shifter (FADD's
; alignment by REXP, every normalize by LLZC) and DSTEP (FDIV's quotient bits, FSQRT's root bits): ooap issue 46,
; step 6. They work in RW (src, then the result), RT (R[d]), RK and Q, and end in fdone, R[d] = RW.
;
; FADD, FMUL and FDIV are each a scalar end around a core (ooap issue 46, step 7): faddc, fmulc and fdivc take RT
; (R[d]'s operand, its sign too) and RW (src's) and answer in RW, ending with CRTN, never DONE, so a job's routine
; calls them too (jobs.uc). A core goes one deep (round, range, norm, max and the rest); the scalar ends call getd
; and the core, so FADD, FSUB, FMUL and FDIV go two deep, as they did. A core in MBF mode sets ROUND in RM (mbfrnd,
; rnde), which a job's routine puts back from RJ before it reads the mode again.

; SRC: src into RW, by FMT, with RM the mode word; then on to the operation's own words
        .macro SRC body
        dsrc=OPBUF b=RW mi=RAMF,OR,DZ ei=RAMF,OR,DZ sgn=XBAR
        seq=CJS next=args
        dsrc=IMM imm=8 a=RM ei=NOP,AND,DA flags                 ; EZERO: FMT 0-7
        seq=CJP cond=EZERO next={@}ok
        dsrc=IMM imm=ERR_BADOP mi=NOP,OR,DZ host=ERR
        dsrc=ZERO b=RW mi=RAMF,OR,DZ ei=RAMF,OR,DZ sgn=CLR seq=CJP next={body}
{@}ok:  seq=CJS next=fldcvt
        seq=CJP next={body}
        .endm
; SRCR: src from R[s] (CMD's bit 6)
        .macro SRCR body
        a=s b=RW mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY
        seq=CJS next=args
        seq=CJP next={body}
        .endm

fadd:   SRC fadd1
fsub:   SRC fsub1
fmul:   SRC fmul1
fdiv:   SRC fdiv1
fsqrt:  SRC fsqrt1
faddr:  SRCR fadd1
fsubr:  SRCR fsub1
fmulr:  SRCR fmul1
fdivr:  SRCR fdiv1
fsqrtr: SRCR fsqrt1

; the scalar ends: R[d] = RW; R[d] = 0
fdone:  a=RW b=d mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY seq=CRTN host=DONE
fz:     dsrc=ZERO b=d mi=RAMF,OR,DZ ei=RAMF,OR,DZ sgn=CLR seq=CRTN host=DONE

; the cores' ends, each with RW the answer: RW = RT, R[d]'s operand; RW = 0 with UNF; RW = +-max (its sign) with OVF
ckeep:  a=RT b=RW mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY seq=CRTN
cunf:   dsrc=IMM imm=ERR_UNF mi=NOP,OR,DZ host=ERR
        seq=CJP next=zero
covf:   dsrc=IMM imm=ERR_OVF mi=NOP,OR,DZ host=ERR
        seq=CJP next=max

; getd: RT = R[d], its sign too. A word can read R[d] only as B, and the sign unit copies only S[A] to S[B], so
; S[RT] is S[RW], turned where TSTX says S[d] differs
getd:   b=d mi=QREG,OR,ZB ei=QREG,OR,ZB
        a=RW b=RT mi=RAMF,OR,ZQ ei=RAMF,OR,ZQ sgn=COPY
        a=RW b=d sgn=TSTX flags                                 ; N: S[d] isn't S[RW]
        seq=CJP cond=N next=gdinv
        seq=CRTN
gdinv:  b=RT sgn=INV seq=CRTN

; mbfrnd: RW (normalized) rounded as GW-BASIC's $ROUNS does: of the extension byte below the precision only its top
; 3 bits count, $80 and up rounds up, exactly $80 to even. So the bits below those 3 and sticky are dropped, and
; the rest is round's even rule. rnde: round by the even rule whatever the mode. Both set ROUND in RM's mode word,
; which nothing after them reads as the command's.
mbfrnd: dsrc=IMM imm=MODE_SINGLE a=RM ei=NOP,AND,DA flags       ; EZERO: 32 bits
        seq=CJP cond=EZERO next=mbr32
        a=RW mi=NOP,OR,ZA
        dsrc=ALIGN align=RIMM imm=13 mi=NOP,OR,DZ               ; 24 bits: bits 12-0 out
        dsrc=ALIGN align=LIMM imm=13 b=RW mi=RAMF,OR,DZ host=CLRSTK
        seq=CJP next=rnde
mbr32:  dsrc=IMM imm=$1F a=RW b=RW mi=RAMF,NOTRS,DA host=CLRSTK ; 32 bits: bits 4-0 out
rnde:   dsrc=IMM imm=MODE_ROUND a=RM b=RM ei=RAMF,OR,DA
        seq=CJP next=round

; -- FADD and FSUB -------------------------------------------------------------------------------------------------
; FSUB is FADD with src's sign turned. A 0 operand gives the other. The larger exponent's operand, L, goes to RW
; (R[d]'s where the exponents are equal) and the other, S, to RT, shifted right by the difference in one word by
; REXP, its lost bits into sticky. Nearest-even mode: sticky jammed into S's bit 0, which is below every rounding
; boundary, then the sum or the difference, normalized, rounded and ranged. MBF mode: GW-BASIC's $FADDS, below.

fsub1:  b=RW sgn=INV
fadd1:  seq=CJS next=getd
        seq=CJS next=faddc
        seq=CJP next=fdone

; faddc: RW = RT + RW
faddc:  a=RW mi=NOP,OR,ZA flags                                 ; Z: src 0, R[d] as it is
        seq=CJP cond=Z next=ckeep
        a=RT mi=NOP,OR,ZA flags                                 ; Z: R[d] 0, src
        seq=CRTN cond=Z
        a=RT b=RW ei=NOP,SUBS,AB carry=ONE flags                ; R[d]'s exponent less src's: ENEG, src's larger
        seq=CJP cond=ENEG next=fa1
        a=RW b=RK mi=QREG,OR,ZA ei=QREG,OR,ZA sgn=COPY          ; swap: R[d]'s to RW, src's to RT
        a=RT b=RW mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY
        a=RK b=RT mi=RAMF,OR,ZQ ei=RAMF,OR,ZQ sgn=COPY
fa1:    a=RT b=RW mi=NOP,OR,ZA ei=QREG,SUBR,AB carry=ONE        ; Y: S; Q's exponent, and E: the difference
        dsrc=ALIGN align=REXP b=RT mi=RAMF,OR,DZ                ; S aligned, its lost bits into sticky
        dsrc=IMM imm=MODE_ROUND a=RM ei=NOP,AND,DA flags        ; EZERO: MBF mode
        seq=CJP cond=EZERO next=fam
        seq=CJP cond=STICKY next=fajam
        seq=CJP next=fa2
fajam:  dsrc=IMM imm=1 a=RT b=RT mi=RAMF,OR,DA
fa2:    a=RT b=RW sgn=TSTX flags                                ; N: the signs differ, a difference
        seq=CJP cond=N next=fasub
        a=RT b=RW mi=RAMF,ADD,AB flags                          ; C: a carry out
        seq=CJP cond=C next=fac
        seq=CJP next=fane
fac:    dsrc=IMM imm=1 a=RW b=RW mi=RAMD,OR,ZA ei=RAMF,ADD,DA carry=F1   ; the carry in at bit 39, the exponent + 1
fane:   seq=CJS next=round
        seq=CJP next=range
fasub:  a=RT b=RW mi=RAMF,SUBR,AB carry=ONE flags               ; L - S; C clear: S was larger (equal exponents)
        seq=CJP cond=C next=fas1
        a=RW b=RW mi=RAMF,SUBS,ZA carry=ONE sgn=INV             ; negated, and its sign turned
fas1:   a=RW mi=NOP,OR,ZA flags                                 ; Z: an exact 0
        seq=CJP cond=Z next=zero
        seq=CJS next=norm
        seq=CJP next=fane

; MBF mode (ref/gw.py's fadd, from GW-BASIC's $FADDS): L unrounded when the exponents are p + 1 or more apart.
; A sum is rounded by the even rule with sticky, or after a carry out as $ROUNS does (the bit shifted out lost),
; and an overflow is +max, whatever the sign. A difference takes the extension byte as $FADDS leaves it: the
; alignment's lost bits are its bit 5, 4 or 0 by where the shift ended (r, the difference's low 3 bits), and its
; bits 5, 4 and 0 the OR of the bits at and below them ($FADDS's sticky handling), bits 3-1 0. Then L less S,
; normalized, 0 with UNF at or below 2^-128 before rounding, rounded as $ROUNS, and ranged.
fam:    dsrc=IMM imm=MODE_SINGLE a=RM ei=NOP,AND,DA flags       ; EZERO: p 32
        seq=CJP cond=EZERO next=fam32
        dsrc=IMM imm=25 ei=NOP,SUBR,DQ carry=ONE flags          ; the difference less 25
        seq=CJP next=fam1
fam32:  dsrc=IMM imm=33 ei=NOP,SUBR,DQ carry=ONE flags
fam1:   seq=CJP cond=ENEG next=fam2
        seq=CRTN                                                ; p + 1 or more apart: L
fam2:   a=RT b=RW sgn=TSTX flags                                ; N: a difference
        seq=CJP cond=N next=fms
        a=RT b=RW mi=RAMF,ADD,AB flags                          ; C: a carry out
        seq=CJP cond=C next=fmac
        seq=CJS next=rnde                                       ; no carry: to even, with sticky
        seq=CJP next=fmov
fmac:   dsrc=IMM imm=1 a=RW b=RW mi=RAMD,OR,ZA ei=RAMF,ADD,DA carry=F1
        seq=CJS next=mbfrnd
fmov:   dsrc=IMM imm=128 a=RW ei=NOP,SUBR,DA carry=ONE flags    ; ENEG: in range
        seq=CRTN cond=ENEG
        b=RW sgn=CLR seq=CJP next=covf                          ; +max

fms:    dsrc=IMM imm=MODE_SINGLE a=RM ei=NOP,AND,DA flags
        seq=CJP cond=EZERO next=fms1
        a=RT mi=NOP,OR,ZA                                       ; 24 bits: the extension byte is bits 15-8, so
        dsrc=ALIGN align=RIMM imm=8 b=RT mi=RAMF,OR,DZ          ; a byte right, bits 7-0 into the lost ones
fms1:   dsrc=IMM imm=7 b=RK ei=RAMF,AND,DQ mi=RAMF,AND,DZ       ; RK: r in its exponent, 0 in its mantissa
        seq=CJP cond=STICKY next=fmlost
        seq=CJP next=fmext
fmlost: a=RK ei=NOP,OR,ZA flags                                 ; EZERO: r 0, the lost bits at bit 5
        seq=CJP cond=EZERO next=fml5
        dsrc=IMM imm=1 a=RK ei=NOP,EXOR,DA flags                ; EZERO: r 1, at bit 4
        seq=CJP cond=EZERO next=fml4
        dsrc=IMM imm=$01 a=RT b=RT mi=RAMF,OR,DA                ; else at bit 0
        seq=CJP next=fmext
fml5:   dsrc=IMM imm=$20 a=RT b=RT mi=RAMF,OR,DA
        seq=CJP next=fmext
fml4:   dsrc=IMM imm=$10 a=RT b=RT mi=RAMF,OR,DA
fmext:  dsrc=IMM imm=$3F a=RT mi=NOP,AND,DA flags               ; Z: bits 5-0 clear
        seq=CJP cond=Z next=fme4
        dsrc=IMM imm=$20 a=RK b=RK mi=RAMF,OR,DA
fme4:   a=RK ei=NOP,OR,ZA flags                                 ; EZERO: r 0, bit 4 as it is
        seq=CJP cond=EZERO next=fme4r
        dsrc=IMM imm=$1F a=RT mi=NOP,AND,DA flags               ; else bits 4-0
        seq=CJP next=fme4t
fme4r:  dsrc=IMM imm=$10 a=RT mi=NOP,AND,DA flags
fme4t:  seq=CJP cond=Z next=fme0
        dsrc=IMM imm=$10 a=RK b=RK mi=RAMF,OR,DA
fme0:   dsrc=IMM imm=$0F a=RT mi=NOP,AND,DA flags               ; bits 3-0 into bit 0
        seq=CJP cond=Z next=fmeset
        dsrc=IMM imm=$01 a=RK b=RK mi=RAMF,OR,DA
fmeset: dsrc=IMM imm=$3F a=RT b=RT mi=RAMF,NOTRS,DA             ; bits 5-0 the new ones
        a=RK b=RT mi=RAMF,OR,AB
        dsrc=IMM imm=MODE_SINGLE a=RM ei=NOP,AND,DA flags
        seq=CJP cond=EZERO next=fms2
        a=RT mi=NOP,OR,ZA
        dsrc=ALIGN align=LIMM imm=8 b=RT mi=RAMF,OR,DZ          ; 24 bits: back a byte left
fms2:   a=RT b=RW mi=RAMF,SUBR,AB carry=ONE flags               ; L - S, the extension byte whole
        seq=CJP cond=C next=fms3
        a=RW b=RW mi=RAMF,SUBS,ZA carry=ONE sgn=INV
fms3:   a=RW mi=NOP,OR,ZA flags                                 ; Z: an exact 0
        seq=CJP cond=Z next=zero
        seq=CJS next=norm
        dsrc=IMM imm=127 a=RW ei=NOP,ADD,DA flags               ; ENEG: at or below 2^-128
        seq=CJP cond=ENEG next=cunf
        seq=CJS next=mbfrnd
        seq=CJP next=range

; -- FMUL ----------------------------------------------------------------------------------------------------------
; The mantissas' bits 39-8 into the multiplier, the product's top 40 bits from HI40 in one word, the rest into
; sticky; the exponents added. Nearest-even mode: normalized (a bit at most), rounded, ranged. MBF mode
; (ref/gw.py's fmul, $FMULS): 0 with UNF where the exponents' sum is under -127, before the product; the product's
; top bits only, normalized, rounded as $ROUNS, ranged (its overflow signed).

fmul1:  seq=CJS next=getd
        seq=CJS next=fmulc
        seq=CJP next=fdone

; fmulc: RW = RT x RW
fmulc:  a=RT mi=NOP,OR,ZA flags                                 ; Z: R[d] 0
        seq=CJP cond=Z next=zero
        a=RW mi=NOP,OR,ZA flags                                 ; Z: src 0
        seq=CJP cond=Z next=zero
        a=RT b=RW mi=NOP,OR,ZA ei=RAMF,ADD,AB sgn=XOR align=LDMA   ; MA: R[d]'s; the exponents' sum; the sign
        a=RW mi=NOP,OR,ZA align=LDMB
        dsrc=PROD msel=HI40 b=RW mi=RAMF,OR,DZ                  ; the product's top 40 bits; the rest into sticky
        dsrc=IMM imm=MODE_ROUND a=RM ei=NOP,AND,DA flags        ; EZERO: MBF mode
        seq=CJP cond=EZERO next=fmm
        seq=CJS next=norm
        seq=CJP next=fane
fmm:    dsrc=IMM imm=127 a=RW ei=NOP,ADD,DA flags               ; ENEG: the sum under -127
        seq=CJP cond=ENEG next=cunf
        seq=CJS next=norm
        seq=CJS next=mbfrnd
        seq=CJP next=range

; -- FDIV ----------------------------------------------------------------------------------------------------------
; src 0: DZ, +-max by R[d]'s sign (+ for 0 / 0). R[d] 0: 0. Else 34 quotient bits by DSTEP, of the mantissas a
; quarter down (the divisor D at bits 37-6, so a partial remainder, under 2D, keeps its sign across the shift):
; floor(m_a / m_b x 2^33), to bits 39-6; bit 0 set where the remainder isn't 0 (the last step's F, or F + D where F
; is negative: 2F + 2D = 0). So the quotient is rounded once, as GW-BASIC's SDIV rounds it too. MBF mode keeps
; SDIV's range: +-max with OVF at 2^127 before rounding, 0 with UNF under 2^-128 before rounding, and +max where
; the rounding's carry overflows.

        .macro DSTEP2
        a=RW b=RT mi=RAMQU,ADD,AB sgn=DSTEP flags
        a=RW b=RT mi=RAMQU,ADD,AB sgn=DSTEP flags
        .endm

fdiv1:  seq=CJS next=getd
        seq=CJS next=fdivc
        seq=CJP next=fdone

; fdivc: RW = RT / RW
fdivc:  a=RW mi=NOP,OR,ZA flags                                 ; Z: src 0
        seq=CJP cond=Z next=fdz
        a=RT mi=NOP,OR,ZA flags                                 ; Z: R[d] 0
        seq=CJP cond=Z next=zero
        dsrc=ZERO mi=QREG,OR,DZ                                 ; Q 0: the quotient's bits come in below
        a=RT b=RW mi=NOP,OR,ZB ei=RAMF,SUBS,AB carry=ONE sgn=XOR   ; Y: m_b; the exponents' difference; the sign
        dsrc=ALIGN align=RIMM imm=1 b=RK mi=RAMF,OR,DZ          ; RK: 2D
        dsrc=ALIGN align=RIMM imm=1 b=RW mi=RAMF,OR,DZ          ; RW: D
        a=RT mi=NOP,OR,ZA
        dsrc=ALIGN align=RIMM imm=2 b=RT mi=RAMF,OR,DZ flags    ; RT: m_a / 4, the first remainder; N clear
        DSTEP2
        DSTEP2
        DSTEP2
        DSTEP2
        DSTEP2
        DSTEP2
        DSTEP2
        DSTEP2
        DSTEP2
        DSTEP2
        DSTEP2
        DSTEP2
        DSTEP2
        DSTEP2
        DSTEP2
        DSTEP2
        DSTEP2
        seq=CJP cond=N next=fdvn                                ; N: the last F negative
        seq=CJP cond=Z next=fdvx                                ; Z: exact
fdvi:   dsrc=IMM imm=1 a=RW b=RW mi=NOP,OR,ZQ ei=RAMF,ADD,DA    ; Y: the quotient; the exponent + 1
        dsrc=ALIGN align=LIMM imm=6 b=RW mi=RAMF,OR,DZ
        dsrc=IMM imm=1 a=RW b=RW mi=RAMF,OR,DA                  ; inexact: bit 0
        seq=CJP next=fdvr
fdvn:   a=RK b=RT mi=NOP,ADD,AB flags                           ; Z: 2F + 2D = 0, exact
        seq=CJP cond=Z next=fdvx
        seq=CJP next=fdvi
fdvx:   dsrc=IMM imm=1 a=RW b=RW mi=NOP,OR,ZQ ei=RAMF,ADD,DA
        dsrc=ALIGN align=LIMM imm=6 b=RW mi=RAMF,OR,DZ
fdvr:   seq=CJS next=norm
        dsrc=IMM imm=MODE_ROUND a=RM ei=NOP,AND,DA flags        ; EZERO: MBF mode
        seq=CJP cond=EZERO next=fdvm
        seq=CJP next=fane
fdvm:   dsrc=IMM imm=128 a=RW ei=NOP,SUBR,DA carry=ONE flags    ; ENEG: under 2^127
        seq=CJP cond=ENEG next=fdvm1
        seq=CJP next=covf                                       ; +-max
fdvm1:  dsrc=IMM imm=127 a=RW ei=NOP,ADD,DA flags               ; ENEG: under 2^-128
        seq=CJP cond=ENEG next=cunf
        seq=CJS next=rnde
        seq=CJP next=fmov                                       ; the rounding's overflow: +max
fdz:    dsrc=IMM imm=ERR_DZ mi=NOP,OR,DZ host=ERR
        a=RT b=RW sgn=COPY                                      ; R[d]'s sign
        seq=CJP next=max

; -- FSQRT ---------------------------------------------------------------------------------------------------------
; A negative: 0 with OPERR. 0: 0. Else the exponent made even (an odd one + 1, the mantissa a bit right), so the
; radicand X = m x 2^-40 is in [1/4, 1) and the root y in [1/2, 1), at exponent e / 2. The root by the
; non-restoring recurrence, a bit a step: y0 = 1/2, W0 = X - 1/4; each step with d = +1 where W >= 0, else -1,
; W = 2(W - d U) - H and U = U + d H, U = y / 2, H = 2^-(i+2). In registers at 2^37: W in RT (its sign in S[RT]),
; U in RW, -H in RK. DSTEP takes d from the latched N for W, then TSTA brings W's sign back for U. After 32 steps y
; = 2U is within 2^-33 of the root, below it where W >= 0, else above: the root's floor at 2^-33 is 16U, or 16U -
; 128 where W < 0, at mantissa bits 39-0, with bit 0 set where W isn't 0 (inexact). Rounded once; a root never
; ties, so the rule doesn't matter.

        .macro SQSTEP
        a=RW b=RT mi=RAMQU,ADD,AB sgn=DSTEP flags               ; W = 2(W -+ U)
        a=RT b=RK mi=RAMD,OR,ZB carry=FN sgn=TSTA flags         ; H halved; N: W's sign before the step
        a=RK b=RW mi=RAMF,ADD,AB sgn=DSTEP flags                ; U = U +- H
        a=RK b=RT mi=RAMF,ADD,AB sgn=N flags                    ; W = W - H; its sign to S[RT] and N
        .endm

fsqrt1: a=RW mi=NOP,OR,ZA sgn=TSTA flags                        ; Z: 0; N: negative
        seq=CJP cond=Z next=fdone
        seq=CJP cond=N next=fsqn
        dsrc=IMM imm=1 a=RW ei=NOP,AND,DA flags                 ; EZERO: the exponent even
        seq=CJP cond=EZERO next=fsq1
        dsrc=IMM imm=1 a=RW b=RW mi=RAMD,OR,ZA ei=RAMF,ADD,DA carry=Z
fsq1:   b=RW ei=RAMD,OR,ZB carry=FN                             ; the root's exponent, e / 2
        dsrc=ZERO mi=QREG,OR,DZ                                 ; Q 0: nothing comes in below W
        a=RW mi=NOP,OR,ZA
        dsrc=ALIGN align=RIMM imm=3 b=RT mi=RAMF,OR,DZ          ; W: X at 2^37
        dsrc=IMM imm=1 mi=NOP,OR,DZ
        dsrc=ALIGN align=LIMM imm=35 b=RW mi=RAMF,OR,DZ         ; U: 1/4
        a=RW b=RT mi=RAMF,SUBR,AB carry=ONE sgn=CLR flags       ; W0 = X - 1/4, not negative: N clear
        a=RW b=RK mi=RAMF,SUBS,ZA carry=ONE                     ; -H: -1/4, halved before its first use
        SQSTEP
        SQSTEP
        SQSTEP
        SQSTEP
        SQSTEP
        SQSTEP
        SQSTEP
        SQSTEP
        SQSTEP
        SQSTEP
        SQSTEP
        SQSTEP
        SQSTEP
        SQSTEP
        SQSTEP
        SQSTEP
        SQSTEP
        SQSTEP
        SQSTEP
        SQSTEP
        SQSTEP
        SQSTEP
        SQSTEP
        SQSTEP
        SQSTEP
        SQSTEP
        SQSTEP
        SQSTEP
        SQSTEP
        SQSTEP
        SQSTEP
        SQSTEP
        seq=CJP cond=N next=fsqlo                               ; W < 0: y is above the root
        seq=CJP cond=Z next=fsqx                                ; W 0: exact
        a=RW mi=NOP,OR,ZA
        dsrc=ALIGN align=LIMM imm=4 b=RW mi=RAMF,OR,DZ          ; 16U
fsqj:   dsrc=IMM imm=1 a=RW b=RW mi=RAMF,OR,DA                  ; inexact: bit 0
        seq=CJP next=fsqr
fsqlo:  dsrc=IMM imm=8 a=RW b=RW mi=RAMF,SUBR,DA carry=ONE      ; U - 8: 16U - 128 after the shift
        a=RW mi=NOP,OR,ZA
        dsrc=ALIGN align=LIMM imm=4 b=RW mi=RAMF,OR,DZ
        seq=CJP next=fsqj
fsqx:   a=RW mi=NOP,OR,ZA
        dsrc=ALIGN align=LIMM imm=4 b=RW mi=RAMF,OR,DZ
fsqr:   seq=CJS next=round
        seq=CJP next=fdone
fsqn:   dsrc=IMM imm=ERR_OPERR mi=NOP,OR,DZ host=ERR
        seq=CJP next=fz

        .map $01 fld
        .map $02 fst
        .map $08 fadd
        .map $09 fsub
        .map $0A fmul
        .map $0B fdiv
        .map $0D fsqrt
        .map $48 faddr
        .map $49 fsubr
        .map $4A fmulr
        .map $4B fdivr
        .map $4D fsqrtr
