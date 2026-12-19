; Scalar float, $0300-$05FF (design.md, "Control store map"). AP8 group 1 (ooap issue 16) writes FLD and FST, the
; loads and stores the primitives exist for, so the FLD vectors run them; the rest of the block is group 2's.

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
fld1:   dsrc=IMM imm=129 a=RW mi=NOP,OR,ZA ei=NOP,SUBR,DA carry=ONE flags   ; Z: 0; EZERO: IEEE's 255
        seq=CJP cond=EZERO next=fldsp
        seq=CJP cond=Z next=fldz
        seq=CJS next=norm                                       ; an integer's magnitude; a float is already
        seq=CJS next=round
        seq=CJS next=range
        dsrc=IMM imm=$F a=RM b=RK ei=RAMF,AND,DA                ; FMT
        dsrc=IMM imm=7 a=RK ei=NOP,EXOR,DA flags                ; EZERO: MBF64
        seq=CJP cond=EZERO next=fldx
        seq=CJP next=fldw
fldx:   a=RT mi=NOP,OR,ZA flags                                 ; Z: round dropped nothing
        seq=CJP cond=Z next=fldw
        dsrc=IMM imm=ERR_INEXACT mi=NOP,OR,DZ host=ERR
fldw:   a=RW b=d mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY
        seq=CRTN host=DONE
fldz:   seq=CJS next=zero                                       ; an integer's 0 has exponent 40
        seq=CJP next=fldw
fldsp:  dsrc=IMM imm=ERR_OPERR mi=NOP,OR,DZ host=ERR            ; an infinity's mantissa is 1 at bit 39 alone
        a=RW b=RK mi=RAMU,OR,ZA carry=Z
        a=RK mi=NOP,OR,ZA flags                                 ; Z: an infinity
        seq=CJP cond=Z next=fldinf
        seq=CJS next=zero                                       ; a NaN
        seq=CJP next=fldw
fldinf: seq=CJS next=max
        seq=CJP next=fldw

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
fst1:   dsrc=IMM imm=4 a=RM ei=NOP,AND,DA flags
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

fmbf40: dsrc=IMM imm=0 mi=NOP,OR,DZ vmem=LDFMT
        seq=CJP next=fstw
fmbf64: dsrc=IMM imm=7 mi=NOP,OR,DZ vmem=LDFMT
        seq=CJP next=fstw
fmbf32: dsrc=IMM imm=MODE_SINGLE a=RM b=RM ei=RAMF,OR,DA
        seq=CJS next=round
        seq=CJS next=range
        dsrc=IMM imm=6 mi=NOP,OR,DZ vmem=LDFMT
        seq=CJP next=fstw
fieee:  dsrc=IMM imm=MODE_SINGLE a=RM b=RM ei=RAMF,OR,DA
        seq=CJS next=round
        dsrc=IMM imm=126 a=RW ei=NOP,ADD,DA flags               ; the exponent plus 126, 0 or less: under 2^-126
        seq=CJP cond=ENEG next=fieeeu
        seq=CJP cond=EZERO next=fieeeu
        seq=CJP next=fieeew
fieeeu: dsrc=IMM imm=ERR_UNF mi=NOP,OR,DZ host=ERR
        seq=CJS next=zero
fieeew: dsrc=IMM imm=1 mi=NOP,OR,DZ vmem=LDFMT
        seq=CJP next=fstw
fint8:  dsrc=IMM imm=8 b=RT ei=RAMF,OR,DZ
        seq=CJS next=toint
        dsrc=IMM imm=2 mi=NOP,OR,DZ vmem=LDFMT
        seq=CJP next=fstw
fint16: dsrc=IMM imm=16 b=RT ei=RAMF,OR,DZ
        seq=CJS next=toint
        dsrc=IMM imm=3 mi=NOP,OR,DZ vmem=LDFMT
        seq=CJP next=fstw
fint32: dsrc=IMM imm=32 b=RT ei=RAMF,OR,DZ
        seq=CJS next=toint
        dsrc=IMM imm=4 mi=NOP,OR,DZ vmem=LDFMT
        seq=CJP next=fstw
ffixed: dsrc=IMM imm=16 a=RW b=RW ei=RAMF,ADD,DA                ; x 65,536
        dsrc=IMM imm=32 b=RT ei=RAMF,OR,DZ
        seq=CJS next=toint
        dsrc=IMM imm=5 mi=NOP,OR,DZ vmem=LDFMT
        seq=CJP next=fstw
fstw:   a=RW mi=NOP,OR,ZA ei=NOP,OR,ZA host=OPBUF
        seq=CRTN host=DONE

        .map $01 fld
        .map $02 fst
