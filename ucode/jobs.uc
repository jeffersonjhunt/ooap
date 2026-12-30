; Vector jobs, $0B00-$0DFF (design.md, "Control store map"): the job operations the lane unit doesn't take (ooap
; issue 46, step 7), each held to ref/jobs.py over vectors/job/ by usim.py, bit for bit and in element order:
;
; - on every format: VSCATTER ($25), VSCAN ($26), VHIST ($27), VCOMPRESS ($2A), VEXPAND ($2B), VCOUNT ($2C) and
;   VCROSS ($44);
; - on the float formats (MBF40, IEEE32, MBF32, MBF64): VABS ($19), VNEG ($1A), VMIN2 ($1B), VMAX2 ($1C), VAVG
;   ($1D), VCMP ($28), VSEL ($29) and VRAMP ($41). Their integer formats are the lane unit's (docs/design.md),
;   which usim.py doesn't model: these routines are held to the float formats' records alone.
;
; Each runs its elements as ref.jobs does: an element's operands read, its answer made by the scalar unit's own
; steps (fldcvt as FLD loads, fstv as FST stores, faddc and fmulc as FADD and FMUL), its exceptions raised, then
; ENDEL and jnext, where a waiting scalar command is served. Across an element's end a routine keeps its state in
; R12-R15 only (RJ, RX, RY, RZ), and puts RM and sticky back from RJ at each element's start: a store in MBF32 or
; IEEE32 sets SINGLE in RM, and mbfrnd and rnde set ROUND, so a routine also puts RM back between two of those
; steps in one element.
;
; The integer formats' arithmetic (VSCAN's and VHIST's adds) is done "left-justified": an element's bits at the top
; of the mantissa, bits 39 down, zeros below (its L form), so the 40-bit add's carry and overflow are the format's
; own, and a wrap is free. RY holds, for the job's FMT, 1 in L form with FMT in its low nibble, and in its exponent
; the shift that takes an L form back to the element's bits: 32 for INT8, 24 for INT16, 8 for INT32 and FIXED (jlk).
; An element is read raw (RAWU, its unit's bytes at bits 39-8) and multiplied by RY's bits 39-8 (LO32), which drops
; any bytes past the format's; it is written by the aligner's REXP and the format's own store, its bytes alone.

        .org $B00
        .context job

        .equ RX 13      ; ARGS2 (jargs2), or the routine's own
        .equ RY 14
        .equ RZ 15

; -- the shared pieces -----------------------------------------------------------------------------------------------

; ELEND: the element's end: ENDEL, a waiting command served (jnext), on to `end` after the last element, else RM and
; sticky put back from RJ and on to `top`
        .macro ELEND top end
        host=ENDEL seq=CJS next=jnext
        seq=CJP cond=CZERO next={end}
        a=RJ b=RM mi=RAMF,OR,ZA ei=RAMF,OR,ZA host=CLRSTK seq=CJP next={top}
        .endm

; LLD: dst = the element at a unit (rd: RDA+, RDB+, RDD and the rest) in L form; the format latch left RAWU
        .macro LLD rd dst
        dsrc=IMM imm=FMT_RAWU mi=NOP,OR,DZ vmem=LDFMT
        a=RY mi=NOP,OR,ZA align=LDMB vmem={rd}                  ; MB: 2^(32 - the format's bits)
        dsrc=VMEM mi=NOP,OR,DZ align=LDMA                       ; MA: the element raw, at bits 39-8
        dsrc=PROD msel=LO32 b={dst} mi=RAMF,OR,DZ               ; its low 32 bits: the element's own at the top
        .endm

; LST: RW, an L form, to the element at pointer D (wr: WRD or WRD+), in FMT, its bytes alone
        .macro LST wr
        a=RY mi=NOP,OR,ZA vmem=LDFMT                            ; the format latch: FMT, RY's low nibble
        a=RW b=RY mi=NOP,OR,ZA ei=NOP,OR,ZB                     ; Y: the L form; E: the shift back
        dsrc=ALIGN align=REXP a=RY mi=NOP,OR,DZ vmem={wr}       ; S[RY] is 0: the element's bits, unsigned
        .endm

; jisint: EZERO set where RM's FMT is a float format (0, 1, 6, 7), clear for INT8, INT16, INT32 and FIXED (2-5):
; FMT + 2 has bit 2 set for those alone
jisint: dsrc=IMM imm=2 a=RM b=RK ei=RAMF,ADD,DA
        dsrc=IMM imm=4 a=RK ei=NOP,AND,DA flags seq=CRTN

; jlk: RY = FMT's L-form 1 with FMT in its low nibble, its exponent the shift back, its sign 0 (above)
jlk:    a=RM mi=NOP,OR,ZA                                       ; ARGS: FMT is its byte 3
        dsrc=ALIGN align=RIMM imm=24 b=RT mi=RAMF,OR,DZ
        dsrc=IMM imm=$F a=RT b=RT mi=RAMF,AND,DA                ; RT: FMT
        dsrc=IMM imm=2 a=RT mi=NOP,EXOR,DA flags                ; Z: INT8
        seq=CJP cond=Z next=jlk8
        dsrc=IMM imm=3 a=RT mi=NOP,EXOR,DA flags                ; Z: INT16
        seq=CJP cond=Z next=jlk16
        dsrc=IMM imm=8 b=RY ei=RAMF,OR,DZ                       ; INT32 and FIXED: 1 at bit 8
        dsrc=IMM imm=$100 a=RT b=RY mi=RAMF,OR,DA sgn=CLR seq=CRTN
jlk16:  dsrc=IMM imm=24 b=RY ei=RAMF,OR,DZ
        dsrc=IMM imm=1 mi=NOP,OR,DZ
        dsrc=ALIGN align=LIMM imm=24 a=RT b=RY mi=RAMF,OR,DA sgn=CLR seq=CRTN
jlk8:   dsrc=IMM imm=32 b=RY ei=RAMF,OR,DZ
        dsrc=IMM imm=1 mi=NOP,OR,DZ
        dsrc=ALIGN align=LIMM imm=32 a=RT b=RY mi=RAMF,OR,DA sgn=CLR seq=CRTN

; iadd: RW = RT + RW, L forms, by the integer rules (contracts/host.md, "Integer arithmetic"): it wraps, or with
; RJ's SAT clamps to the format's range with OVF; unsigned with RJ's UNSIGNED (which a FIXED job's routine clears
; first: FIXED is signed). 1 in L form is RY less its low nibble.
iadd:   dsrc=IMM imm=FLAG_SAT a=RJ mi=NOP,AND,DA flags          ; Z: it wraps
        seq=CJP cond=Z next=iawrap
        dsrc=IMM imm=FLAG_UNSIGNED a=RJ mi=NOP,AND,DA flags     ; Z: signed
        seq=CJP cond=Z next=iasgn
        a=RT b=RW mi=RAMF,ADD,AB flags                          ; C: past the unsigned largest
        seq=CJP cond=C next=iaumax
        seq=CRTN
iaumax: dsrc=IMM imm=ERR_OVF mi=NOP,OR,DZ host=ERR
        dsrc=IMM imm=$F a=RY b=RK mi=RAMF,NOTRS,DA
        a=RK b=RW mi=RAMF,SUBS,ZA carry=ONE seq=CRTN            ; 0 - 1: every bit of the format set
iasgn:  a=RT b=RW mi=RAMF,ADD,AB flags                          ; V: past the signed range
        seq=CJP cond=V next=iasat
        seq=CRTN
iasat:  dsrc=IMM imm=ERR_OVF mi=NOP,OR,DZ host=ERR
        seq=CJP cond=N next=iamax                               ; the sum's top bit set: it went past the largest
        dsrc=ZERO b=RW mi=RAMD,OR,DZ carry=F1 seq=CRTN          ; the smallest: bit 39 alone
iamax:  dsrc=IMM imm=$F a=RY b=RK mi=RAMF,NOTRS,DA
        dsrc=ZERO b=RW mi=RAMD,OR,DZ carry=F1
        a=RK b=RW mi=RAMF,SUBR,AB carry=ONE seq=CRTN            ; the largest: 2^39 less 1
iawrap: a=RT b=RW mi=RAMF,ADD,AB seq=CRTN

; fldb, fldd: fldv's load through pointer B (stepping) and D (not stepping): RW = the element, as FLD loads it
fldb:   vmem=RDB+
        dsrc=VMEM b=RW mi=RAMF,OR,DZ ei=RAMF,OR,DZ sgn=XBAR seq=CJP next=fldcvt
fldd:   vmem=RDD
        dsrc=VMEM b=RW mi=RAMF,OR,DZ ei=RAMF,OR,DZ sgn=XBAR seq=CJP next=fldcvt

; jxset: RZ from the indices' format (PARAM's low nibble, RX's after jargs2), for jidx: its exponent 0 for a float
; format, 1 for FIXED, 2 for INT8, INT16 and INT32; its mantissa the mask an index's two's complement goes through,
; all 40 bits but for UNSIGNED's integer formats, whose own width it is (ref.jobs' _index reads them unsigned)
jxset:  dsrc=IMM imm=$F a=RX b=RT mi=RAMF,AND,DA                ; RT: the indices' format
        dsrc=ZERO b=RZ mi=RAMF,EXNOR,DZ ei=RAMF,OR,DZ sgn=CLR   ; all ones; a float's
        dsrc=IMM imm=2 a=RT b=RK mi=RAMF,ADD,DA
        dsrc=IMM imm=4 a=RK mi=NOP,AND,DA flags                 ; Z: a float format
        seq=CRTN cond=Z
        dsrc=IMM imm=5 a=RT mi=NOP,EXOR,DA flags                ; Z: FIXED
        seq=CJP cond=Z next=jxfix
        dsrc=IMM imm=2 b=RZ ei=RAMF,OR,DZ                       ; an integer
        dsrc=IMM imm=FLAG_UNSIGNED a=RJ mi=NOP,AND,DA flags     ; Z: signed: all ones
        seq=CRTN cond=Z
        dsrc=IMM imm=2 a=RT mi=NOP,EXOR,DA flags                ; Z: INT8
        seq=CJP cond=Z next=jxm8
        dsrc=IMM imm=3 a=RT mi=NOP,EXOR,DA flags                ; Z: INT16
        seq=CJP cond=Z next=jxm16
        a=RZ mi=NOP,OR,ZA                                       ; INT32: 32 ones
        dsrc=ALIGN align=RIMM imm=8 b=RZ mi=RAMF,OR,DZ seq=CRTN
jxm16:  a=RZ mi=NOP,OR,ZA
        dsrc=ALIGN align=RIMM imm=24 b=RZ mi=RAMF,OR,DZ seq=CRTN
jxm8:   dsrc=IMM imm=$FF b=RZ mi=RAMF,OR,DZ seq=CRTN
jxfix:  dsrc=IMM imm=1 b=RZ ei=RAMF,OR,DZ seq=CRTN

; jidx: RW = A's element as an index (ref.jobs' _index), a 40-bit two's complement integer for LDPTR; A steps. The
; format latch is the indices' for the read alone. An integer's own value (unsigned through RZ's mask); FIXED's
; integer part, toward 0; a float loaded as FLD loads it (its exceptions the element's), toward 0, and held to
; +-(2^39 - 1) past that, which is outside every handle but where the stride is 0, as ref.jobs has it too. Sticky
; is clear after.
jidx:   a=RX mi=NOP,OR,ZA vmem=LDFMT                            ; the indices' format
        vmem=RDA+
        dsrc=VMEM b=RW mi=RAMF,OR,DZ ei=RAMF,OR,DZ sgn=XBAR
        a=RM mi=NOP,OR,ZA                                       ; the format latch back: FMT
        dsrc=ALIGN align=RIMM imm=24 mi=NOP,OR,DZ vmem=LDFMT
        a=RZ ei=NOP,OR,ZA flags                                 ; EZERO: a float
        seq=CJP cond=EZERO next=jixf
        dsrc=IMM imm=2 a=RZ ei=NOP,EXOR,DA flags                ; EZERO: an integer
        seq=CJP cond=EZERO next=jixs
        a=RW mi=NOP,OR,ZA                                       ; FIXED: |raw| >> 16
        dsrc=ALIGN align=RIMM imm=16 b=RW mi=RAMF,OR,DZ
jixs:   a=RW sgn=TSTA flags                                     ; N: negative
        seq=CJP cond=N next=jixn
        a=RZ b=RW mi=RAMF,AND,AB host=CLRSTK seq=CRTN
jixn:   a=RW b=RW mi=RAMF,SUBS,ZA carry=ONE
        a=RZ b=RW mi=RAMF,AND,AB host=CLRSTK seq=CRTN
jixf:   seq=CJS next=fldcvt                                     ; a float, as FLD loads it
        a=RW mi=NOP,OR,ZA ei=NOP,OR,ZA flags                    ; Z: 0; ENEG or EZERO: under 1
        seq=CJP cond=Z next=jixz
        seq=CJP cond=ENEG next=jixz
        seq=CJP cond=EZERO next=jixz
        dsrc=IMM imm=40 a=RW ei=NOP,SUBR,DA carry=ONE flags     ; ENEG: under 2^39
        seq=CJP cond=ENEG next=jixt
        dsrc=ZERO b=RW mi=RAMF,EXNOR,DZ                         ; 2^39 - 1
        a=RW b=RW mi=RAMD,OR,ZA carry=Z seq=CJP next=jixs
jixt:   dsrc=IMM imm=40 a=RW mi=NOP,OR,ZA ei=NOP,SUBS,DA carry=ONE   ; Y: the mantissa; E: 40 less the exponent
        dsrc=ALIGN align=REXP b=RW mi=RAMF,OR,DZ seq=CJP next=jixs   ; its integer part
jixz:   dsrc=ZERO b=RW mi=RAMF,OR,DZ host=CLRSTK seq=CRTN

; fcmpv, fcmpx: RT = -1, 0 or 1, the sign of X - Y, exactly, with the flags from RT (Z: equal, N: less). X is RY,
; Y is RW: register values (a sign, an exponent, a mantissa normalized or 0); fcmpx's also have low parts below
; their mantissas, X's in RK and Y's in Q (VCROSS's exact products), which fcmpv makes 0. Changes RT and the flags.
fcmpv:  dsrc=ZERO b=RK mi=RAMF,OR,DZ
        dsrc=ZERO mi=QREG,OR,DZ
fcmpx:  a=RY mi=NOP,OR,ZA flags                                 ; Z: X is 0
        seq=CJP cond=Z next=cxz
        a=RW mi=NOP,OR,ZA flags                                 ; Z: Y is 0
        seq=CJP cond=Z next=csx
        a=RY b=RW sgn=TSTX flags                                ; N: their signs differ
        seq=CJP cond=N next=csx
        a=RW b=RY ei=NOP,SUBR,AB carry=ONE flags                ; X's exponent less Y's
        seq=CJP cond=ENEG next=cless
        seq=CJP cond=EZERO next=cmh
        seq=CJP next=csx
cmh:    a=RW b=RY mi=NOP,SUBR,AB carry=ONE flags                ; X's mantissa less Y's: C, not less
        seq=CJP cond=Z next=cml
        seq=CJP cond=C next=csx
        seq=CJP next=cless
cml:    b=RT mi=RAMF,OR,ZQ                                      ; the low parts
        a=RT b=RK mi=NOP,SUBR,AB carry=ONE flags
        seq=CJP cond=Z next=ceq
        seq=CJP cond=C next=csx
cless:  a=RY sgn=TSTA flags                                     ; |X| < |Y|, one sign: the opposite of X's
        seq=CJP cond=N next=cpos
        seq=CJP next=cneg
cxz:    a=RW mi=NOP,OR,ZA flags                                 ; X 0: 0, or the opposite of Y's sign
        seq=CJP cond=Z next=ceq
        a=RW sgn=TSTA flags
        seq=CJP cond=N next=cpos
        seq=CJP next=cneg
csx:    a=RY sgn=TSTA flags                                     ; X's sign
        seq=CJP cond=N next=cneg
cpos:   dsrc=IMM imm=1 b=RT mi=RAMF,OR,DZ flags seq=CRTN
cneg:   dsrc=IMM imm=1 b=RT mi=RAMF,SUBR,DZ carry=ONE flags seq=CRTN
ceq:    dsrc=ZERO b=RT mi=RAMF,OR,DZ flags seq=CRTN

; cfloat: RW = RT (-1, 0 or 1) as a register value, -1.0, 0 or 1.0. cint: RW = RT as an integer element's value,
; its magnitude and sign for the crossbar's store, on FIXED -1.0, 0 or 1.0 (raw +-65,536; R58-2)
cfloat: a=RT b=RW mi=NOP,OR,ZA sgn=N flags                      ; Z: 0; S[RW]: RT's sign
        seq=CJP cond=Z next=zero
        dsrc=ZERO b=RW mi=RAMD,OR,DZ carry=F1                   ; 1.0: 1 at bit 39, exponent 1
        dsrc=IMM imm=1 b=RW ei=RAMF,OR,DZ seq=CRTN
cint:   a=RT b=RW mi=NOP,OR,ZA sgn=N flags
        seq=CJP cond=Z next=zero
        dsrc=IMM imm=1 b=RW mi=RAMF,OR,DZ ei=RAMF,OR,DZ
        dsrc=IMM imm=$F a=RJ b=RK ei=RAMF,AND,DA
        dsrc=IMM imm=5 a=RK ei=NOP,EXOR,DA flags                ; EZERO: FIXED
        seq=CJP cond=EZERO next=cifx
        seq=CRTN
cifx:   a=RW mi=NOP,OR,ZA
        dsrc=ALIGN align=LIMM imm=16 b=RW mi=RAMF,OR,DZ seq=CRTN

; xmul: RW and Q = RW x RT exactly: RW the product's top 40 bits, normalized (bit 39 set), its exponent and its sign;
; Q its low 24 bits at bits 39-16. Two mantissas of 32 bits make 64, so a 1-bit normalize carries Q's top bit up
; (RAMQU). A 0 operand gives RW 0 and Q 0. Changes RW, Q, sticky, the flags, MA and MB.
xmul:   a=RW mi=NOP,OR,ZA flags
        seq=CJP cond=Z next=xmz
        a=RT mi=NOP,OR,ZA flags
        seq=CJP cond=Z next=xmz
        a=RT b=RW mi=NOP,OR,ZA ei=RAMF,ADD,AB sgn=XOR align=LDMA   ; the exponents' sum; the sign
        a=RW mi=NOP,OR,ZA align=LDMB
        dsrc=PROD msel=LO32 mi=NOP,OR,DZ                        ; the product's bits 31-0, at 39-8
        dsrc=ALIGN align=LIMM imm=8 mi=QREG,OR,DZ               ; Q: its bits 23-0, at 39-16
        dsrc=PROD msel=HI40 b=RW mi=RAMF,OR,DZ flags            ; RW: its bits 63-24; NORM
        seq=CRTN cond=NORM
        dsrc=IMM imm=1 a=RW b=RW mi=RAMQU,OR,ZA ei=RAMF,SUBR,DA carry=ONE seq=CRTN   ; a bit left, from Q
xmz:    dsrc=ZERO mi=QREG,OR,DZ
        seq=CJP next=zero

; jcount: R[s] = RY, a count (at most 65,535: exact in every mode), as a register value
jcount: a=RY b=RW mi=RAMF,OR,ZA sgn=CLR flags                   ; Z: none
        dsrc=IMM imm=40 b=RW ei=RAMF,OR,DZ
        seq=CJP cond=Z next=jcnt0
        seq=CJS next=norm
        a=RW b=d mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY seq=CRTN
jcnt0:  dsrc=ZERO b=d mi=RAMF,OR,DZ ei=RAMF,OR,DZ sgn=CLR seq=CRTN

; jrs1: RZ = R[s + 1] (its sign too): RSEL reaches R[s] alone, so SCALAR (ARGS's byte 2) picks the register by its
; bits. s is 0-6 here: R[s + 1] must be a host register (ref.jobs' badjob).
jrs1:   a=RJ mi=NOP,OR,ZA
        dsrc=ALIGN align=RIMM imm=16 b=RK mi=RAMF,OR,DZ         ; RK: SCALAR in bits 7-0
        dsrc=IMM imm=4 a=RK mi=NOP,AND,DA flags
        seq=CJP cond=Z next=jrs03
        dsrc=IMM imm=2 a=RK mi=NOP,AND,DA flags
        seq=CJP cond=Z next=jrs45
        a=7 b=RZ mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY seq=CRTN
jrs45:  dsrc=IMM imm=1 a=RK mi=NOP,AND,DA flags
        seq=CJP cond=Z next=jrs4
        a=6 b=RZ mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY seq=CRTN
jrs4:   a=5 b=RZ mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY seq=CRTN
jrs03:  dsrc=IMM imm=2 a=RK mi=NOP,AND,DA flags
        seq=CJP cond=Z next=jrs01
        dsrc=IMM imm=1 a=RK mi=NOP,AND,DA flags
        seq=CJP cond=Z next=jrs2
        a=4 b=RZ mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY seq=CRTN
jrs2:   a=3 b=RZ mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY seq=CRTN
jrs01:  dsrc=IMM imm=1 a=RK mi=NOP,AND,DA flags
        seq=CJP cond=Z next=jrs0
        a=2 b=RZ mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY seq=CRTN
jrs0:   a=1 b=RZ mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY seq=CRTN

; -- VSCATTER ($25): D's element i = B's element, i A's index (ref.jobs' _indexed) ----------------------------------
; D is the indexed unit: LDPTR places it at its row's start + i x its stride, and an i outside D's handle is OPERR
; with the write dropped. An integer format's bits go across as they are; a float's as FLD loads and FST stores.

vscatter: seq=CJS next=jargs
        seq=CJS next=jargs2
        seq=CJS next=jxset
        seq=CJS next=jisint
        seq=CJP cond=EZERO next=vscf
        a=RJ b=RM mi=RAMF,OR,ZA ei=RAMF,OR,ZA host=CLRSTK
vsci:   seq=CJS next=jidx                                       ; RW: the index; A steps
        a=RW mi=NOP,OR,ZA vmem=LDPTR unit=D
        vmem=RDB+
        dsrc=VMEM b=RW mi=RAMF,OR,DZ ei=RAMF,OR,DZ sgn=XBAR
        a=RW mi=NOP,OR,ZA ei=NOP,OR,ZA vmem=WRD
        ELEND vsci jend
vscf:   a=RJ b=RM mi=RAMF,OR,ZA ei=RAMF,OR,ZA host=CLRSTK
vscfl:  seq=CJS next=jidx
        a=RW mi=NOP,OR,ZA vmem=LDPTR unit=D
        seq=CJS next=fldb
        seq=CJS next=fstv
        ELEND vscfl jend

; -- VSCAN ($26): D = the running sum of A, in element order across rows (ref.jobs' _scan) --------------------------
; The sum is RZ: an L form held to the format at each element (iadd), or a register value, each add FADD's.

vscan:  seq=CJS next=jargs
        dsrc=ZERO b=RZ mi=RAMF,OR,DZ ei=RAMF,OR,DZ sgn=CLR      ; the sum: 0
        seq=CJS next=jisint
        seq=CJP cond=EZERO next=vsnf
        seq=CJS next=jlk
        a=RJ b=RM mi=RAMF,OR,ZA ei=RAMF,OR,ZA host=CLRSTK
vsni:   LLD RDA+ RW
        a=RZ b=RT mi=RAMF,OR,ZA
        seq=CJS next=iadd
        a=RW b=RZ mi=RAMF,OR,ZA
        LST WRD+
        ELEND vsni jend
vsnf:   seq=CJS next=fldv
        a=RZ b=RT mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY
        seq=CJS next=faddc                                      ; the sum + A
        a=RW b=RZ mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY
        a=RJ b=RM mi=RAMF,OR,ZA ei=RAMF,OR,ZA host=CLRSTK
        seq=CJS next=fstv
        ELEND vsnf jend

; -- VHIST ($27): D's element i plus 1, or with ACC plus B's element, i A's index (ref.jobs' _indexed) ----------
; D is the indexed unit, read and written in place. An integer format adds by iadd (RX keeps 1 in L form above the
; indices' format: both fit, 1 being at bit 8 or above); a float by FADD's add (RY 1.0, or B's element).

vhist:  seq=CJS next=jargs
        seq=CJS next=jargs2
        seq=CJS next=jxset
        seq=CJS next=jisint
        seq=CJP cond=EZERO next=vhf
        seq=CJS next=jlk
        dsrc=IMM imm=$F a=RY b=RT mi=RAMF,NOTRS,DA              ; RT: 1 in L form
        dsrc=IMM imm=$F a=RM b=RK ei=RAMF,AND,DA
        dsrc=IMM imm=5 a=RK ei=NOP,EXOR,DA flags                ; EZERO: FIXED
        seq=CJP cond=EZERO next=vhix
        seq=CJP next=vhi1
vhix:   a=RT mi=NOP,OR,ZA                                       ; FIXED: 1.0 is 65,536; its add is signed
        dsrc=ALIGN align=LIMM imm=16 b=RT mi=RAMF,OR,DZ
        dsrc=IMM imm=FLAG_UNSIGNED a=RJ b=RJ mi=RAMF,NOTRS,DA
vhi1:   dsrc=IMM imm=$F a=RX b=RX mi=RAMF,AND,DA                ; RX: the indices' format
        a=RT b=RX mi=RAMF,OR,AB                                 ; and 1 above it
        a=RJ b=RM mi=RAMF,OR,ZA ei=RAMF,OR,ZA host=CLRSTK
vhi:    seq=CJS next=jidx
        a=RW mi=NOP,OR,ZA vmem=LDPTR unit=D
        dsrc=IMM imm=$F a=RX b=RT mi=RAMF,NOTRS,DA              ; RT: 1
        dsrc=IMM imm=FLAG_ACC a=RJ mi=NOP,AND,DA flags          ; Z: no ACC
        seq=CJP cond=Z next=vhi2
        LLD RDB+ RT                                             ; RT: B's element
vhi2:   LLD RDD RW                                              ; RW: D's, there
        seq=CJS next=iadd
        LST WRD
        ELEND vhi jend
vhf:    dsrc=ZERO b=RY mi=RAMD,OR,DZ carry=F1 sgn=CLR           ; RY: 1.0
        dsrc=IMM imm=1 b=RY ei=RAMF,OR,DZ
        a=RJ b=RM mi=RAMF,OR,ZA ei=RAMF,OR,ZA host=CLRSTK
vhfl:   seq=CJS next=jidx
        a=RW mi=NOP,OR,ZA vmem=LDPTR unit=D
        dsrc=IMM imm=FLAG_ACC a=RJ mi=NOP,AND,DA flags          ; Z: no ACC, + 1.0
        seq=CJP cond=Z next=vhf1
        seq=CJS next=fldb
        a=RW b=RY mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY          ; RY: B's element
vhf1:   seq=CJS next=fldd                                       ; D's element, there
        a=RY b=RT mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY
        seq=CJS next=faddc
        a=RJ b=RM mi=RAMF,OR,ZA ei=RAMF,OR,ZA host=CLRSTK
        seq=CJS next=fstv
        ELEND vhfl jend

; -- VCOMPRESS ($2A), VEXPAND ($2B), VCOUNT ($2C) (ref.jobs' _pack) ---------------------------------------------------
; B is the mask: an element is set when it isn't 0 (a float's as FLD loads it). VCOMPRESS's D and VEXPAND's A are
; the packed operands, units that run their rows by their own steps, so they step only when an element is moved.
; The count is RY, and goes to R[s] at the end (VCOMPRESS, VCOUNT).

vcompress: seq=CJS next=jargs
        dsrc=ZERO b=RY mi=RAMF,OR,DZ                            ; the count
        seq=CJS next=jisint
        seq=CJP cond=EZERO next=vcpf
vcpi:   vmem=RDB+
        dsrc=VMEM mi=NOP,OR,DZ flags                            ; Z: the mask's element is 0
        vmem=RDA+ seq=CJP cond=Z next=vcpie
        dsrc=VMEM b=RW mi=RAMF,OR,DZ ei=RAMF,OR,DZ sgn=XBAR      ; A's element, its bits as they are
        a=RW mi=NOP,OR,ZA ei=NOP,OR,ZA vmem=WRD+                ; to D's next packed element
        dsrc=IMM imm=1 a=RY b=RY mi=RAMF,ADD,DA
vcpie:  ELEND vcpi vcpend
vcpf:   seq=CJS next=fldb                                       ; the mask
        a=RW mi=NOP,OR,ZA flags
        seq=CJP cond=Z next=vcpfn
        seq=CJS next=fldv
        seq=CJS next=fstv
        dsrc=IMM imm=1 a=RY b=RY mi=RAMF,ADD,DA
        seq=CJP next=vcpfe
vcpfn:  vmem=RDA+                                               ; A steps
vcpfe:  ELEND vcpf vcpend
vcpend: seq=CJS next=jcount
        seq=CJP next=jend

vexpand: seq=CJS next=jargs
        seq=CJS next=jisint
        seq=CJP cond=EZERO next=vxpf
vxpi:   vmem=RDB+
        dsrc=VMEM mi=NOP,OR,DZ flags
        seq=CJP cond=Z next=vxpin
        vmem=RDA+                                               ; A's next packed element
        dsrc=VMEM b=RW mi=RAMF,OR,DZ ei=RAMF,OR,DZ sgn=XBAR
        a=RW mi=NOP,OR,ZA ei=NOP,OR,ZA vmem=WRD+ seq=CJP next=vxpie
vxpin:  vmem=RDD+                                               ; D's element kept, and on
vxpie:  ELEND vxpi jend
vxpf:   seq=CJS next=fldb
        a=RW mi=NOP,OR,ZA flags
        seq=CJP cond=Z next=vxpfn
        seq=CJS next=fldv
        seq=CJS next=fstv
        seq=CJP next=vxpfe
vxpfn:  vmem=RDD+
vxpfe:  ELEND vxpf jend

vcount: seq=CJS next=jargs
        dsrc=ZERO b=RY mi=RAMF,OR,DZ
        seq=CJS next=jisint
        seq=CJP cond=EZERO next=vcnf
vcni:   vmem=RDA+
        dsrc=VMEM mi=NOP,OR,DZ flags
        seq=CJP cond=Z next=vcnie
        dsrc=IMM imm=1 a=RY b=RY mi=RAMF,ADD,DA
vcnie:  ELEND vcni vcpend
vcnf:   seq=CJS next=fldv
        a=RW mi=NOP,OR,ZA flags
        seq=CJP cond=Z next=vcnfe
        dsrc=IMM imm=1 a=RY b=RY mi=RAMF,ADD,DA
vcnfe:  ELEND vcnf vcpend

; -- VCROSS ($44): D = -1, 0 or 1, the sign of ax by - ay bx exactly, A's and B's elements (x, y) pairs -------------
; A and B step through each pair (group width 2). An integer format's two products are 64 bits, signed or unsigned
; (of L forms: both scaled alike), compared high half first; a float's exact (xmul), compared by fcmpx.

vcross: seq=CJS next=jargs
        seq=CJS next=jisint
        seq=CJP cond=EZERO next=vcrf
        seq=CJS next=jlk
        a=RJ b=RM mi=RAMF,OR,ZA ei=RAMF,OR,ZA host=CLRSTK
vcri:   LLD RDA+ RZ                                             ; ax
        LLD RDA+ RX                                             ; ay
        LLD RDB+ RT                                             ; bx
        LLD RDB+ RK                                             ; by
        dsrc=IMM imm=FLAG_UNSIGNED a=RJ mi=NOP,AND,DA flags     ; Z: signed
        a=RZ mi=NOP,OR,ZA align=LDMA                            ; ax x by
        a=RK mi=NOP,OR,ZA align=LDMB
        dsrc=PROD msel=LO32 b=RK mi=RAMF,OR,DZ                  ; RK: its low half
        seq=CJP cond=Z next=vcrs
        dsrc=PROD msel=HI40 b=RZ mi=RAMF,OR,DZ                  ; RZ: its high, unsigned
        a=RX mi=NOP,OR,ZA align=LDMA                            ; ay x bx
        a=RT mi=NOP,OR,ZA align=LDMB
        dsrc=PROD msel=LO32 b=RT mi=RAMF,OR,DZ
        dsrc=PROD msel=HI40 b=RX mi=RAMF,OR,DZ
        a=RX b=RZ mi=NOP,SUBR,AB carry=ONE flags                ; the highs, unsigned: C not less, Z equal
        seq=CJP cond=Z next=vcrlo
        seq=CJP cond=C next=vcrp
        seq=CJP next=vcrn
vcrs:   dsrc=PROD msel=HI32 b=RZ mi=RAMF,OR,DZ                  ; RZ: its high, signed
        a=RX mi=NOP,OR,ZA align=LDMA
        a=RT mi=NOP,OR,ZA align=LDMB
        dsrc=PROD msel=LO32 b=RT mi=RAMF,OR,DZ
        dsrc=PROD msel=HI32 b=RX mi=RAMF,OR,DZ
        a=RX b=RZ mi=NOP,SUBR,AB carry=ONE sgn=TSTLT flags      ; the highs, signed: N less, Z equal
        seq=CJP cond=Z next=vcrlo
        seq=CJP cond=N next=vcrn
        seq=CJP next=vcrp
vcrlo:  a=RT b=RK mi=NOP,SUBR,AB carry=ONE flags                ; the lows, unsigned
        seq=CJP cond=Z next=vcr0
        seq=CJP cond=C next=vcrp
vcrn:   dsrc=IMM imm=1 b=RT mi=RAMF,SUBR,DZ carry=ONE
        seq=CJP next=vcrw
vcrp:   dsrc=IMM imm=1 b=RT mi=RAMF,OR,DZ
        seq=CJP next=vcrw
vcr0:   dsrc=ZERO b=RT mi=RAMF,OR,DZ
vcrw:   seq=CJS next=cint
        a=RY mi=NOP,OR,ZA vmem=LDFMT                            ; the format latch: FMT
        a=RW mi=NOP,OR,ZA ei=NOP,OR,ZA vmem=WRD+
        ELEND vcri jend
vcrf:   seq=CJS next=fldv
        a=RW b=RX mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY          ; RX: ax
        seq=CJS next=fldv
        a=RW b=RZ mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY          ; RZ: ay
        seq=CJS next=fldb
        a=RW b=RY mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY          ; RY: bx
        seq=CJS next=fldb                                       ; RW: by
        a=RX b=RT mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY
        seq=CJS next=xmul                                       ; ax x by
        a=RW b=RX mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY          ; RX and RK: it
        b=RK mi=RAMF,OR,ZQ
        a=RZ b=RW mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY
        a=RY b=RT mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY
        seq=CJS next=xmul                                       ; ay x bx: RW and Q
        a=RX b=RY mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY
        seq=CJS next=fcmpx
        seq=CJS next=cfloat
        a=RJ b=RM mi=RAMF,OR,ZA ei=RAMF,OR,ZA host=CLRSTK
        seq=CJS next=fstv
        ELEND vcrf jend

; -- the float formats' element-wise operations (ref.jobs' _elementwise) ---------------------------------------------

; VABS ($19), VNEG ($1A): D = |A|, -A, exactly
vabs:   seq=CJS next=jargs
vabl:   seq=CJS next=fldv
        b=RW sgn=CLR
        seq=CJS next=fstv
        ELEND vabl jend

vneg:   seq=CJS next=jargs
vngl:   seq=CJS next=fldv
        a=RW mi=NOP,OR,ZA flags                                 ; Z: 0 stays 0
        seq=CJP cond=Z next=vngs
        b=RW sgn=INV
vngs:   seq=CJS next=fstv
        ELEND vngl jend

; VMIN2 ($1B), VMAX2 ($1C): D = the less (the greater) of A and B, A where they are equal
vmin2:  seq=CJS next=jargs
vmnl:   seq=CJS next=fldv
        a=RW b=RY mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY
        seq=CJS next=fldb
        seq=CJS next=fcmpv                                      ; A against B
        seq=CJP cond=N next=vmna
        seq=CJP cond=Z next=vmna
        seq=CJP next=vmns
vmna:   a=RY b=RW mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY
vmns:   seq=CJS next=fstv
        ELEND vmnl jend

vmax2:  seq=CJS next=jargs
vmxl:   seq=CJS next=fldv
        a=RW b=RY mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY
        seq=CJS next=fldb
        seq=CJS next=fcmpv
        seq=CJP cond=N next=vmxs
        a=RY b=RW mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY
vmxs:   seq=CJS next=fstv
        ELEND vmxl jend

; VAVG ($1D): D = (A + B) x 0.5, FADD's add then FMUL's halving, each rounded
vavg:   seq=CJS next=jargs
vavl:   seq=CJS next=fldv
        a=RW b=RY mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY
        seq=CJS next=fldb
        a=RY b=RT mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY
        seq=CJS next=faddc
        a=RJ b=RM mi=RAMF,OR,ZA ei=RAMF,OR,ZA host=CLRSTK
        dsrc=ZERO b=RT mi=RAMD,OR,DZ carry=F1 sgn=CLR           ; RT: 0.5, 1 at bit 39 and exponent 0
        dsrc=ZERO b=RT ei=RAMF,OR,DZ
        seq=CJS next=fmulc
        a=RJ b=RM mi=RAMF,OR,ZA ei=RAMF,OR,ZA host=CLRSTK
        seq=CJS next=fstv
        ELEND vavl jend

; VCMP ($28): D = -1.0, 0 or 1.0, the sign of A - B; or with PARAM 1-4 a mask, -1.0 where A <, <=, = or != B, else 0
vcmp:   seq=CJS next=jargs
        seq=CJS next=jargs2
        dsrc=IMM imm=$FF a=RX b=RZ mi=RAMF,AND,DA               ; RZ: PARAM's low byte, the test
        a=RJ b=RM mi=RAMF,OR,ZA ei=RAMF,OR,ZA host=CLRSTK
vcml:   seq=CJS next=fldv
        a=RW b=RY mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY
        seq=CJS next=fldb
        seq=CJS next=fcmpv                                      ; RT: the sign of A - B
        a=RZ mi=NOP,OR,ZA flags                                 ; Z: the sign itself
        seq=CJP cond=Z next=vcmo
        dsrc=IMM imm=1 a=RZ mi=NOP,EXOR,DA flags
        seq=CJP cond=Z next=vclt
        dsrc=IMM imm=2 a=RZ mi=NOP,EXOR,DA flags
        seq=CJP cond=Z next=vcle
        dsrc=IMM imm=3 a=RZ mi=NOP,EXOR,DA flags
        seq=CJP cond=Z next=vceq
        a=RT mi=NOP,OR,ZA flags                                 ; 4: !=
        seq=CJP cond=Z next=vcfal
        seq=CJP next=vctru
vclt:   a=RT mi=NOP,OR,ZA flags
        seq=CJP cond=N next=vctru
        seq=CJP next=vcfal
vcle:   a=RT mi=NOP,OR,ZA flags
        seq=CJP cond=N next=vctru
        seq=CJP cond=Z next=vctru
        seq=CJP next=vcfal
vceq:   a=RT mi=NOP,OR,ZA flags
        seq=CJP cond=Z next=vctru
vcfal:  dsrc=ZERO b=RT mi=RAMF,OR,DZ seq=CJP next=vcmo
vctru:  dsrc=IMM imm=1 b=RT mi=RAMF,SUBR,DZ carry=ONE
vcmo:   seq=CJS next=cfloat
        seq=CJS next=fstv
        ELEND vcml jend

; VSEL ($29): D = A where B's element isn't 0, else R[s]
vsel:   seq=CJS next=jargs
vsll:   seq=CJS next=fldv
        a=RW b=RY mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY
        seq=CJS next=fldb                                       ; the mask
        a=RW mi=NOP,OR,ZA flags
        seq=CJP cond=Z next=vslr
        a=RY b=RW mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY seq=CJP next=vsls
vslr:   a=s b=RW mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY
vsls:   seq=CJS next=fstv
        ELEND vsll jend

; VRAMP ($41): D = R[s] + i x R[s+1], i the element's number across rows: FMUL's product, then FADD's add. R[s] and
; R[s+1] are read once, at the start (RY, RZ); RX counts the elements.
vramp:  seq=CJS next=jargs
        a=s b=RY mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY
        seq=CJS next=jrs1
        dsrc=ZERO b=RX mi=RAMF,OR,DZ
        a=RJ b=RM mi=RAMF,OR,ZA ei=RAMF,OR,ZA host=CLRSTK
vrpl:   a=RX b=RW mi=RAMF,OR,ZA sgn=CLR flags                   ; RW: i, an integer
        dsrc=IMM imm=40 b=RW ei=RAMF,OR,DZ
        seq=CJP cond=Z next=vrp0
        seq=CJS next=norm
vrp0:   a=RZ b=RT mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY
        seq=CJS next=fmulc                                      ; i x R[s+1]
        a=RJ b=RM mi=RAMF,OR,ZA ei=RAMF,OR,ZA host=CLRSTK
        a=RY b=RT mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY
        seq=CJS next=faddc                                      ; R[s] + it
        a=RJ b=RM mi=RAMF,OR,ZA ei=RAMF,OR,ZA host=CLRSTK
        seq=CJS next=fstv
        dsrc=IMM imm=1 a=RX b=RX mi=RAMF,ADD,DA
        ELEND vrpl jend

        .mapjob $19 vabs
        .mapjob $1A vneg
        .mapjob $1B vmin2
        .mapjob $1C vmax2
        .mapjob $1D vavg
        .mapjob $25 vscatter
        .mapjob $26 vscan
        .mapjob $27 vhist
        .mapjob $28 vcmp
        .mapjob $29 vsel
        .mapjob $2A vcompress
        .mapjob $2B vexpand
        .mapjob $2C vcount
        .mapjob $41 vramp
        .mapjob $44 vcross
