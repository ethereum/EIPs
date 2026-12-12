# Compiling validated EVM code to RISC-V

Two proposals, one experiment.  Validation of static control flow
(validator.py in ../yul-compiler) proves every destination constant
and every instruction at one static stack offset; that makes it legal
to translate the code — to machine code, or to a register code a
client can interpret.  The proposed 64-bit opcodes, EVM64 below,
operate modulo 2^64 — no modes, no prefixes, just opcodes, which
validation covers for free as table entries under the fork rule.  The
experiment measures each proposal without the other and both
together, on the same programs, in each of these ways of running
code:

| How the code runs | When the work is done | Rows |
|---|---|---|
| Interpreted | every run | `evmone`, `evmone/adv`, `ethrex`, `interp` |
| Translated to a register code, then interpreted | once, at deploy | `ir` |
| Compiled naively: each instruction by itself | either time; it is one pass | `naive` |
| Compiled and optimized, just in time (JIT) | as the code first runs, a block at a time | `jit` |
| Compiled and optimized, ahead of time (AOT) | at deploy, in time linear in the code | `aot` |
| Compiled and optimized, ahead of time | before or apart from deploy, with no bound on compile time | `llvm` |
| Written in C, with gas and a call depth limit: no EVM code | compiled before deploy | `c` |

A row's name ends in the width of its words: `/256` is today's EVM,
and `/64` uses the 64-bit opcodes.  evmone and ethrex are real
interpreters, and the status quo: evmone in the instruction counts,
ethrex's interpreter in the Zisk costs.  `interp` is this harness's
own interpreter.  LLVM is not quite a ceiling, but a
practical target that is hard to beat.

The naive compiler translates each instruction from a template
(`jit.py`).  The JIT translates a basic block at a time, looking no
further ahead than the end of the block in hand (`stream.py`).  The
AOT is what a client can do at deploy with time to spare: every
optimization that is linear in the code, nothing superlinear, because
deploy gas is linear in bytes (`aot-design.md` says which passes and
why; `aot.py` is the translator).  Every compiled row is measured as
if its code were cached.

The metric is executed RISC-V instructions, counted exactly by qemu.
It is a proxy for proving cost in a RISC-V zkVM — the cost one zkVM
reports is given below — and a rough proxy for native throughput.

## Measured results

Executed instructions, whole program, freestanding binaries (no libc,
so the counts are pure); the evmone rows are taken as "The status quo"
says, below.  One row per machine, one column per kernel:

    VM            mul chain  call tree  xorshift   euclid  store and sum  state machine  fibonacci
    evmone          3522604    3931969   2926637  5840640        5359766        3418625    2722208
    evmone/adv      4242881    5835606   3517118  7314908        6389056        4561427    3750265
    interp/256      5957587    7570591   5334025  7986497        8853235        6983037    5439301
    interp/64       4327243    7097747   4232681  6899424        6011850        5643536    4873891
    ir/256          3981582    3631582   3688642  4622581        6130803        4167746    2835526
    ir/64           1906171    2518171   2011212  2822284        2992324        2296153    1855767
    naive/256       1315946    1119946   1158974  1412797        2214998        1316353     863682
    naive/64         120663     405663    147674   234222         453660         198474     233134
    jit/64            35654      15653     33660   113594         357646         130156     142714
    aot/256          275841     114845    183852   329181         930855         344056     334064
    aot/64            35624      15623     33630    66489         300614          74556     153039
    llvm/256         305909      68394    201893   327732         990927         226248     427116
    llvm/64           30600       8097     30602    70460         345639          69455     251182
    c/64              35579       8080     27582    64448          45587          51758     137490

    ratio to evmone
    evmone              1.0        1.0       1.0      1.0            1.0            1.0        1.0
    evmone/adv          0.8        0.7       0.8      0.8            0.8            0.7        0.7
    interp/256          0.6        0.5       0.5      0.7            0.6            0.5        0.5
    interp/64           0.8        0.6       0.7      0.8            0.9            0.6        0.6
    ir/256              0.9        1.1       0.8      1.3            0.9            0.8        1.0
    ir/64               1.8        1.6       1.5      2.1            1.8            1.5        1.5
    naive/256           2.7        3.5       2.5      4.1            2.4            2.6        3.2
    naive/64           29.2        9.7      19.8     24.9           11.8           17.2       11.7
    jit/64             98.8      251.2      86.9     51.4           15.0           26.3       19.1
    aot/256            12.8       34.2      15.9     17.7            5.8            9.9        8.1
    aot/64             98.9      251.7      87.0     87.8           17.8           45.9       17.8
    llvm/256           11.5       57.5      14.5     17.8            5.4           15.1        6.4
    llvm/64           115.1      485.6      95.6     82.9           15.5           49.2       10.8
    c/64               99.0      486.6     106.1     90.6          117.6           66.1       19.8

Seven kernels, each driven by a count from calldata, each exercising a
different part of the machine: *mul chain*, the multiplier and the ALU
on a dependent chain; *call tree*, calls and returns, seven of each
per iteration; *xorshift*, the shifter and the logic unit; *euclid*,
the divider in a data-dependent loop; *store and sum*, the memory unit
alone; *state machine*, jumps between states that are subroutines;
*fibonacci*, the recursion, whose calls cannot be compiled away.
Their code is below.

The first two rows are the status quo: evmone 0.26.0, running each
kernel's code as a compiler emits it today, the bytecode of the
`interp/256` row.  Its Baseline interpreter executes fewer
instructions than its Advanced one or this harness's own, and every
ratio in the table is taken to it.  Its Advanced interpreter, which threads the code
through a table of function pointers and checks gas and the stack
once a block, executes 1.2x to 1.5x more than Baseline on every
kernel.  This harness's own interpreter executes 1.4x to 2.0x more
than Baseline.  It stays in the table because the 64-bit rows and the
prefix table need one interpreter at both widths.

Six readings.  EVM64 alone buys 1.1–1.5x, `interp/64` over
`interp/256`, one interpreter at both widths: under a bytecode
interpreter, dispatch dominates and cheap arithmetic hardly matters.
The register IR — translated once at deploy under the validation
proofs, then interpreted — is 1.4–2.1x ahead of this harness's
interpreter at 256 bits, but only level with evmone, at 0.8–1.3x;
composed with EVM64 it is 1.5–2.1x ahead of evmone.  It keeps one
dispatch per operation, which is why it stops there.  Native code
removes the dispatch too: 2.4–4.1x over evmone at 256 bits, compiled
naively, and 9.7–29x composed with EVM64 — far more than the product of the two, because
a stack slot can live in a machine register only when its offset is
static (validation) *and* its value fits the register (EVM64).  The
proposals do not merely add; they compound.  And the AOT rows — the
same code translated at deploy with every pass that is linear in it —
come within 1.2x of the optimizing compiler, or under it, on six
kernels of seven at 64 bits and five at 256, and within 2x on the
rest; the JIT does as well on four: most of what the optimizer shows
is collectable without one.

The naive compiler is naive by construction — EVM stack shuffles
become `mv` chains that a second look would coalesce — so its ratios
are floors.  The last two rows are the same validated code through
LLVM at -O2 (the LLVM row, below): not quite a ceiling, but a
practical target that is hard to beat, and one within reach of chains
that do not care about deploy time.  At 256 bits the optimizer
buys 2.0x to 16x over the naive compiler, yet on six kernels of seven
it does not catch it at 64 bits: `llvm/256` trails `naive/64`
by 1.1x to 2.5x everywhere but the call tree, where inlining dissolves
the calls.  Width is worth more than the optimizer.  At 64 bits the
optimizer is 11x to 486x over evmone, and 1.7x to 10x over itself
at 256 bits — the width's share, which is the compounding again.  The
spread is the kernels': the optimizer sees through the call tree's
calls entirely, and can do little about store and sum's memory.

And where calls cannot be compiled away the target is not hard to
beat.  Fibonacci is the recursion, 5,167 calls for n = 17, and the
compiled cells land between 3.2x and 8.1x over evmone at 256 bits
and between 11x and 19x at 64.  The JIT is best, at 28 instructions
a call; the AOT takes 30, the naive compiler 45, and LLVM 49, behind
the naive compiler: its function for `fib` saves six registers,
passes the three upper limbs of its 256-bit argument, which are zero,
and returns its result through memory (the LLVM row, below).  With
recursion the two limits cannot be decided at translation, so every
cell tests them at each call.  The call tree's 252x is what calls
cost when they can be dissolved; this is what they cost when they
cannot.

The last row is the kernels written in C (`kernels.c`): no EVM code
and no EVM memory, but the rules a chain would still impose, gas and
a limit on the depth of calls, kept as these compilers keep them.  It
is what a contract written for the machine would cost.  The AOT is
level with it on the mul chain and euclid, within 1.1x to 1.4x on
fibonacci, xorshift and the state machine, and 1.9x behind on the
call tree, which the C compiler dissolves as LLVM does.  Store and sum
is 6.6x behind: the C keeps 64-bit words in the machine's byte order,
where the EVM code stores 32-byte big-endian words and pays for
memory as it grows.  Most of what is left between compiled EVM code
and C is the EVM's memory.

The `jit/64` row reads the code once, a basic block at a time, and
knows of what lies ahead only what was computed at deploy and kept
with the code: the stack offset at each jump destination; of each
subroutine its inputs, its net stack effect and its deepest offset;
and of each loop where it is and which constants it uses.  With them
it keeps a virtual stack within the block, so `PUSH`, `DUP`, `SWAP`
and `POP` are renaming; folds constants into immediates; makes one
branch of a compare and the `JUMPI` it feeds; charges gas once per
block, and a loop's gas once an iteration; and translates a call to a
subroutine of at most a hundred instructions that runs straight to its
`RETURNSUB`, and that it has already seen, as the subroutine's own
instructions.  Per iteration it is 7.1 instructions on the mul chain,
10.4 on the call tree and 11.2 on xorshift, the AOT's own figures;
114 on euclid and 119 on store and sum; 23 for a step of the state
machine, and 28 for a call of fibonacci.  The AOT is 1.7x ahead on
euclid, where it inlines `gcd`, loop and all, which the JIT does not;
1.2x ahead on store and sum; and 1.7x ahead on the state machine,
where the JIT tests the two limits each time a state is entered and
the AOT has decided them.  On fibonacci the JIT is ahead: it saves
across a call only the registers still to be read.  `stream_test.py`
checks that the JIT emits byte for byte what `opt.py`, a two-pass
translator that finds the loops itself, emits.

The `aot/64` row is the same code translated at deploy with every
optimization that is linear in it: a virtual stack within each basic
block, so `PUSH`, `DUP`, `SWAP` and `POP` emit nothing and an
assignment computes straight into its variable's register; constants
folded into immediates, into shifts, and into a small pool of
registers a loop reads instead of reloading; a compare and the `JUMPI`
it feeds fused into one branch; gas charged once per block, charged
in the predecessor when every path must enter the block, and tested
only at backward jumps and exits; memory operations inline; and calls
that know they are safe — when the call graph is acyclic and the
deepest path fits, the depth and height checks are decided at
translation, a leaf keeps `ra`, a subroutine whose call sites agree
on where its arguments sit gets that register base, so a call is
`jal` and `ret` with nothing saved or moved, and a small subroutine
whose calls are all inlined is inlined itself, on the caller's
virtual stack.  Per iteration it is 7.1 instructions on the mul chain
against the naive compiler's 24 and LLVM's 6.1; 11.2 on xorshift against 49 and
10.2; 10.4 on the call tree against 270 and 5.4, the tree being one
straight line of four `addi`s and a gas charge; 66 on euclid against
234 and 70, under the optimizer, `gcd` inlined into its caller's loop;
100 on store and sum against 151 and 115, under it again; 13 for a
step of the state machine against 35 and 12, each entry to a state
being a jump or nothing at all; and 30 for a call of fibonacci against
45 and 49.  What separates the row from the optimizer on the mul chain and xorshift is
one instruction an iteration, the gas test LLVM hoisted out of the
loop; on the call tree, that LLVM reassociated `x + 1 + 1 + 1 + 1`
into one add.

The `aot/256` row is the same passes at today's 256 bits.  A slot
lives in the frame in memory, as in the naive compiler, or in one
of five four-register groups, or is a constant.  Within a block a
value stays in the group that produced it until a group is needed or
the block ends; a group loaded from or stored to a slot is a clean
copy of it until either changes; the number of significant limbs of
a value is tracked where it is known — a constant, a compare result,
`i + 1` of a one-limb `i`, a product's factors — so the limb chains,
the compares and the loads and stores skip limbs known to be zero, a
one-limb constant makes a 256x64 product inline, and a compare
branches straight from its limb ladder.  And across a loop, its
variables — the slots below the header its body reads or writes,
ranked by use — live in groups for the loop's extent, loaded by the
reconcile that enters it and stored on the paths that leave it, two
or three per loop, with inner loops served first.  Per iteration it
is 55 instructions on the mul chain against the naive compiler's 263 and LLVM's
61; 77 on the call tree against 747 and 46; 61 on xorshift against
386 and 67; 329 on euclid against 1413 and 328; 310 on store and sum
against 738 and 330; 60 for a step of the state machine against 229
and 39; and 65 for a call of fibonacci against 167 and 83 — under the
optimizer on four, level on euclid, 1.7x on the call tree, where the
reassociation is the difference, and 1.5x on the state machine, whose
loop is made of jumps between subroutines and so keeps none of its
variables in registers.  And the width still dominates: `aot/64` beats
`aot/256` by 2.2x to 7.7x, as `llvm/64` beats `llvm/256`.  The linear-time
translator closes the gap to the optimizer at each width; nothing
closes the gap between the widths.

## The kernels

Each kernel but the state machine is a Yul program in the subset
`../yul-compiler` compiles, driven by a count from calldata, returning
one word.  The harness checks
every cell's result against a Python oracle at the width in use: the
64-bit cells compute the 64-bit function, the 256-bit cells the same
instructions at 256 bits, which for the chain and xorshift is a 256-bit
variant of the function and for the rest the same value.  Counts are
chosen so that each runs five to nine million interpreted instructions.

**mul chain** — the multiplier and the ALU on a dependent chain: one
multiply and two adds per iteration and nothing else, so dispatch and
arithmetic are all there is.  n = 5000.

    {
        mstore(0, chain(calldataload(0)))
        return(0, 32)
        function chain(n) -> r {
            for { let i := 0 } lt(i, n) { i := add(i, 1) } {
                r := add(mul(r, 31), i)
            }
        }
    }

**call tree** — calls and returns: seven `CALLSUB`s and seven
`RETURNSUB`s per iteration through a tree three deep, and almost no
arithmetic, so the return stack, the frames and the per-call checks are
what is measured.  n = 1500.

    {
        mstore(0, run(calldataload(0)))
        return(0, 32)
        function f0(x) -> r { r := add(x, 1) }
        function f1(x) -> r { r := f0(f0(x)) }
        function f2(x) -> r { r := f1(f1(x)) }
        function run(n) -> r {
            for { let i := 0 } lt(i, n) { i := add(i, 1) } {
                r := add(r, f2(i))
            }
        }
    }

**xorshift** — the shifter and the logic unit: the hash mixer's
instruction mix, shifts and exclusive-ors on one dependent value.  The
interpreter pays four-limb shifts; the twins pay one instruction each.
n = 3000.

    {
        mstore(0, mix(calldataload(0)))
        return(0, 32)
        function mix(n) -> x {
            x := 0x5851f42d4c957f2d
            for { let i := 0 } lt(i, n) { i := add(i, 1) } {
                x := xor(x, shl(13, x))
                x := xor(x, shr(7, x))
                x := xor(x, shl(17, x))
            }
        }
    }

**euclid** — the divider and a data-dependent loop: a remainder per
step, a step count that depends on the data, and a subroutine call per
pair.  The operands fit one limb, the 256-bit naive compiler's fast
path.
n = 1000.

    {
        mstore(0, gcds(calldataload(0)))
        return(0, 32)
        function gcd(a, b) -> g {
            for {} b {} {
                let t := mod(a, b)
                a := b
                b := t
            }
            g := a
        }
        function gcds(n) -> s {
            for { let i := 1 } lt(i, n) { i := add(i, 1) } {
                s := add(s, gcd(add(mul(i, i), 1), add(mul(i, 3), 7)))
            }
        }
    }

**store and sum** — the memory unit alone: n words stored, then read
back and added, with the address arithmetic and nothing else, so the
cost of the EVM's memory model shows by itself.  n = 3000.

    {
        mstore(0, sum(calldataload(0)))
        return(0, 32)
        function sum(n) -> s {
            for { let i := 0 } lt(i, n) { i := add(i, 1) } {
                mstore(mul(i, 32), add(i, 1))
            }
            for { let i := 0 } lt(i, n) { i := add(i, 1) } {
                s := add(s, mload(mul(i, 32)))
            }
        }
    }

**state machine** — jumps between states.  For each i from n down to
1 it counts the steps of the 3n + 1 walk from i to 1, and returns
their sum.  The walk is a machine of four states and a halt, each a
subroutine that the one before jumps or falls into without a call;
`HALT` returns to `START`'s caller.  A step is two states, a
comparison, a shift or a multiply, and little else, so what is
measured is the transfer from state to state.  The compiler makes
every transfer between subroutines a call, so this kernel is assembled
by hand (`asm.py`), as is its legacy form, in which the states are
blocks and `HALT`'s return is a dynamic jump.  n = 150: 5,742 steps.

           push0 calldataload push @RUN callsub
           push0 mstore push 32 push0 return
      RUN: calldest push 0 swap1                     ; total i
     NEXT: jumpdest dup1 iszero push @DONE jumpi
           dup1 push @START callsub                  ; steps of the walk from i
           swap1 swap2 add swap1                     ; total + steps, i
           push 1 swap1 sub push @NEXT jump          ; i - 1
     DONE: jumpdest pop returnsub
    START: calldest push 0                           ; n s, and on into TEST
     TEST: calldest push 2 dup3 lt push @HALT jumpi   ; n s: done at 1
           dup2 push 1 and push @ODD jumpi           ; odd?
     EVEN: calldest swap1 push 1 shr                 ; n / 2
           swap1 push 1 add push @TEST jump
      ODD: calldest swap1 push 3 mul push 1 add      ; 3n + 1
           swap1 push 1 add push @TEST jump
     HALT: calldest swap1 pop returnsub              ; s, to START's caller

**fibonacci** — calls that cannot be compiled away: the recursion.
Each call makes two more and one addition, so there is nothing to
measure but calling and returning, and no way to inline it.  n = 17:
5,167 calls.

    {
        mstore(0, fib(calldataload(0)))
        return(0, 32)
        function fib(n) -> r {
            if lt(n, 2) { r := n leave }
            r := add(fib(sub(n, 1)), fib(sub(n, 2)))
        }
    }

## The cost in a zkVM

The same binaries, built for the Zisk zkVM (Polygon's RV64IMA zkVM,
built for proving Ethereum blocks) and run in its emulator.  The
figure is Zisk's own cost for the run: the VARIABLE line of
`ziskemu -X`, its TOTAL less the constant base every run pays.  Zisk
charges for each step, for the operation the step runs, and for each
memory access by its width and alignment.

    VM            mul chain  call tree   xorshift     euclid  store and sum  state machine  fibonacci
    ethrex        108727363  156323892  133262705  184544407      162788073      149016725  125625787
    interp/256    453722339  566530838  406008919  596175243      677193547      519148059  405147864
    interp/64     323182967  529929020  317467016  515423992      459531564      419893205  362205947
    ir/256        326635133  300319167  304168107  374248826      496273311      332931412  231789348
    ir/64         161721544  214512431  170016945  239029444      258999572      192623748  157104982
    naive/256     104616691   84831966   92676378  106213423      167839442       96153649   63777835
    naive/64        9173151   29420630   11317921   17378486       40414431       14260896   16867247
    jit/64          3522449    1239366    3525909    9068287       34005330        9359719   10530108
    aot/256        25203595    7807929   18922361   23708850       73401237       24177800   23687132
    aot/64          3520153    1237070    3523613    5743998       29907868        5480780   11002165
    llvm/256       27371981    4949912   20221622   23358267       83092358       15794695   29893629
    llvm/64         3167016     755133    3334146    6667975       35006117        5720673   18782710
    c/64            3581178     768019    3147189    5601881        3860072        3842375   10455333

    ratio to ethrex
    ethrex              1.0        1.0        1.0        1.0            1.0            1.0        1.0
    interp/256          0.2        0.3        0.3        0.3            0.2            0.3        0.3
    interp/64           0.3        0.3        0.4        0.4            0.4            0.4        0.3
    ir/256              0.3        0.5        0.4        0.5            0.3            0.4        0.5
    ir/64               0.7        0.7        0.8        0.8            0.6            0.8        0.8
    naive/256           1.0        1.8        1.4        1.7            1.0            1.5        2.0
    naive/64           11.9        5.3       11.8       10.6            4.0           10.4        7.4
    jit/64             30.9      126.1       37.8       20.4            4.8           15.9       11.9
    aot/256             4.3       20.0        7.0        7.8            2.2            6.2        5.3
    aot/64             30.9      126.4       37.8       32.1            5.4           27.2       11.4
    llvm/256            4.0       31.6        6.6        7.9            2.0            9.4        4.2
    llvm/64            34.3      207.0       40.0       27.7            4.7           26.0        6.7
    c/64               30.4      203.5       42.3       32.9           42.2           38.8       12.0

The first row is the status quo here: ethrex's interpreter, built for
Zisk, on the same kernels ("The status quo", below).  This harness's
own interpreter costs 3.0x to 4.2x as much.  Against ethrex the naive
translator at 256 bits is between 0.97x and 2.0x: ethrex does its
256-bit arithmetic in Zisk's accelerators, and the translated code
does not.  The AOT at 256 bits is 2.2x to 20x cheaper.  With the
64-bit instructions the naive translator is 4.0x to 12x cheaper than
ethrex, the JIT 4.8x to 126x, the AOT 5.4x to 126x, and LLVM 4.7x to
207x.  The kernels written in C are 12x to 204x cheaper than ethrex;
the AOT is between 0.98x and 1.4x of them on five kernels, 1.6x on
the call tree, and 7.7x on store and sum.

Outputs were verified in-VM (the UART echoes the returndata) and
costs are deterministic across runs.  To reproduce: `sh zisk-setup.sh`
builds `ziskemu` from the zisk repo at tag v1.4.0-alpha (the script
says what it needs and why), then `python3 harness.py zisk`, with
`RV_ETHREX` naming ethrex's guest for its row.  The
binaries differ from the qemu ones in `zisk.ld`, `-DZISK`,
`-mcmodel=medany` and `-march=rv64ima`, since Zisk does not decode
compressed instructions by default: output through Zisk's UART, exit
by the same ecall, the stack in Zisk's own stack region.  The ziskemu
used here, 1.4.0-alpha (64a1f16), was built with the prover's crates
stubbed out to fit this sandbox's build limits; `ziskemu -X` does not
use them.

## The status quo

The first rows of the tables are real interpreters, running each
kernel as a compiler emits it today, its calls made of dynamic jumps:
the bytecode of the `interp/256` row.

evmone (v0.26.0) is the Ipsilon team's C++ interpreter.
`evmone-setup.sh` builds it for RISC-V with `evmone_run.cpp`, a
driver that runs one bytecode once, through EVMC, at the latest
stable revision; `RV_EVMONE` names the binary.  A row's count is the
instructions of that run less those of a run whose code is `STOP`:
about 43,500, the C library's start-up, the driver and the creation
of the VM.  It includes evmone's analysis of the code.  Each run's
output is checked against the kernel's oracle, and its gas against
`run7979.py`'s: they agree to the unit on every kernel.  Three
cautions.  The compiler differs: evmone needs C++23, so it is built
with clang 22, from the `ziglang` package, where the rest of the
harness is built with gcc 11.  The binary is linked with a C library,
where the others are freestanding, and qemu runs it with address-space
randomization off; with it on, the start-up varies by a few tens of
instructions.  And these are instruction counts, not time: the
Advanced interpreter was designed for speed on a CPU, and that it
executes more instructions than Baseline says nothing of how the two
compare there.

ethrex is the status quo of the Zisk table, evmone not being built
for Zisk.  ethrex-guest is LambdaClass's stateless block validator
for zkVMs; its EVM is a threaded interpreter that uses Zisk's
accelerated 256-bit arithmetic.  Built with its `evm-test` feature,
its Zisk guest runs one bare frame (`ethrex.py`); `RV_ETHREX` names
the guest.  The row's cost is the run's VARIABLE cost less that of a
frame whose code is `STOP`, 4.4M.  A bare frame has no calldata, so
each kernel runs with its argument written into its code as a
constant.  The hash of the result is checked against the oracle's,
and the gas against `run7979.py`'s, to the unit.  The guest measured
was built from ethrex's main branch of 1 December 2026 (6084404), by
hand, with the flags `cargo-zisk` passes; `ethrex-setup.sh` gives the
steps as ethrex's README does, and has not been run as written.

## What the counts include, and what they don't

This harness's interpreter cells pay everything a mainnet client
pays: JUMPDEST analysis before the first instruction, a dynamic
destination check at every jump, gas and stack bounds at every step,
the charge for memory as it grows, 256-bit arithmetic in four 64-bit
limbs, computed-goto dispatch.  The translated cells still meter gas
— per basic block, precomputed at translation, summing to the same
charges as the interpreter's per-op metering, and for memory where
it is touched; the
JIT and AOT cells move charges between blocks and test the
counter only where gas could run out unnoticed, with the same sums
on every path — and keep the runtime checks validation cannot retire,
stack overflow and return-stack depth, with none per instruction.
Depth is one compare per call.  For the stack the naive compiler and
the JIT also make one compare per call: does the subroutine's
deepest path fit?  The path taken may need less, so a call that fails
it is not halted.  It runs a second, careful copy of the subroutine,
which asks of each basic block whether that block fits; a block
entered is a block completed, so that is exactly the EVM's test of
every push.  The AOT decides both limits at translation when the call
graph is acyclic and its deepest paths fit, and otherwise asks of each
block.  The register IR asks of each block always.  (What the
optimizer makes of these checks is described below.)  Every cell runs
out of gas exactly where the EVM does, the 64-bit instructions priced
as their 256-bit twins: with the gas `run7979.py` says a program uses
every cell completes, and with one less every cell traps
(`gas_exact.py`).  And every cell stops a recursion exactly where the
stack interpreter does, at either limit (`limits_test.py`).  A jump or
a fall into a `CALLDEST` enters a subroutine without a call: no return
address is pushed, and the return stack is no deeper.  Every
translator makes it a jump, unless items of the frame stay beneath the
subroutine's arguments and it returns, when there is work to do after
it and it is called, without counting the call (`jit.py`, `enter`);
`enter_test.py` holds every cell to the same results, gas and limits
on programs that do it.  Not present in any cell: state access and merklization.  The kernels
touch no storage, so the table measures pure execution — the
component these proposals change; on many real transactions storage
dominates.

Not counted: validation and translation themselves.  Those are
one-time costs — validation, IR translation and AOT translation at
deploy, naive and JIT translation at first call, and those rows
are measured as if cached.  The counts here are the recurring
execution the network pays for.  `native-cost/` measures the one-time
cost for the naive translator, 60 to 70 ns per byte of EVM code, and
the size of what each compiler emits; its README says what that
bears on.

## The prefix encoding

EIP-7937 encodes the same 64-bit instructions as `0xC0` followed by
the twin's opcode; EIP-8442 encodes them as single-byte opcodes.
`prefix_table.py` measures the two encodings against each other at
four tiers.  The PREFIX64 build of interp.c adds one handler, a second
dispatch on the byte after the prefix, and runs every interpreted cell
of that table, so across the interpreted row the encoding is the only
difference; the translators read prefixed code through `PrefixedCode`,
which decodes each prefix at translation time.  Executed RISC-V
instructions, exact; `/64p` is the prefixed encoding, `/64`
single-byte:

    VM            mul chain  call tree   xorshift     euclid  store and sum  state machine  fibonacci
    interp/256      6167633    7900637    5559082    8350393        9108302        7186247    5653732
    interp/64p      4942423    7619927    4877912    7651086        6849153        6248086    5377752
    interp/64       4542289    7427793    4445738    7265318        6272917        5840878    5088322
    ir/256          3981582    3631582    3688642    4622581        6130803        4167746    2835526
    ir/64p          1906171    2518171    2011212    2822284        2992324        2296153    1855767
    ir/64           1906171    2518171    2011212    2822284        2992324        2296153    1855767
    naive/256       1315946    1119946    1158974    1412797        2214998        1316353     863682
    naive/64p        120663     405663     147674     234222         453660         198474     233134
    naive/64         120663     405663     147674     234222         453660         198474     233134
    aot/256          275841     114845     183852     329181         930855         344056     334064
    aot/64p           35624      15623      33630      66489         300614          74556     153039
    aot/64            35624      15623      33630      66489         300614          74556     153039

The prefix costs 16 instructions per prefixed instruction under this
interpreter — one more pass through the dispatch loop plus the
handler — 3% of the call tree's interpreted total, 5% of euclid's,
6% of fibonacci's, 7% of the state machine's, 9% of the mul chain's
and of store and sum's, 10% of xorshift's, and nothing after
translation.  The code is a byte longer per 64-bit
instruction: 60 bytes against 53 for the mul chain, 127 against 120
for the call tree, 91 against 80 for xorshift, 116 against 104 for
euclid, 100 against 86 for store and sum, 108 against 96 for the state
machine, 73 against 66 for fibonacci.  The interpreted cells
differ from the table above because the PREFIX64 build is a different
binary; within this table every interpreted cell is one binary.

## The LLVM row: an optimizing compiler

Mainnet clients cannot run an optimizing compiler at deploy: nothing
in LLVM is bounded, and deposit gas is linear in bytes.  They can run
one at build time: a precompile written as EVM code and compiled to
native with the rest of the client, by the people who ship it,
reviewed like the rest of the client.  And a chain that does not pay
for compile time — an L2 whose sequencer runs the binary while the
fraud proof interprets the bytecode, a prover that establishes the
binary once — can run it at deploy.  This row measures what it buys;
the JIT and AOT rows measure how much of it a bounded translator
collects.  `llvm.py` emits the validated code as LLVM IR from the same
recovered facts jit.py spends: a stack slot is an alloca, a subroutine
is a function, a jump is a branch, a 64-bit twin is an i64 operation
on an i256 slot, trunc and zext.  Subroutines that jump or fall into
one another are one function, the jumps branches within it, so the
state machine is a loop.  Then `opt -O2` and `llc -O2` (LLVM
15) for the same RISC-V target, linked against the same runtime,
counted in the same qemu.  Gas is charged per block as in jit.py, and
for memory as it grows.  Compilation is not counted; that is the
point.

What the optimizer did at 64 bits: inlined every subroutine, so the
call tree's `f2(f1(f0(x)))` became `x + 4`; promoted every slot to a
register and narrowed every value to 64 bits — no i256 survives in the
optimized IR; and coalesced the `mv` chains.  The mul chain's loop is
six instructions an iteration and the call tree's five.

At 256 bits it did the same things — the same inlining, the same
promotion, the same coalescing — and the arithmetic stayed four
limbs wide, because nothing told it otherwise.  The mul chain's loop
is about sixty instructions an iteration: a 256-bit multiply in
64-bit limbs is sixteen products and their carries, and the two adds
carry across four limbs each.  Xorshift pays the same way for its
shifts.  That is the whole of the gap between the two LLVM rows, and
it is what EVM64 removes: not work the optimizer could have found,
but work the instruction set required.

What it did not do is make a call cheap where a call must be made.
A subroutine is a function that takes the gas and its arguments, each
argument a 256-bit value, and returns the gas and its frame.  On
fibonacci, at 64 bits, the function for `fib` builds a frame of 144
bytes, saves six registers, is passed the three upper limbs of its
argument, which are zero, and returns the gas and its result through
memory:
49 instructions a call, against the naive compiler's 45.  An emitter that
narrowed the calling convention as the optimizer narrows the
arithmetic would do better; this one does not.

The optimizer did not merge gas checks across blocks: it cannot know
that out of gas is all or nothing within a frame.  The front end
does, and the JIT and AOT rows do: one charge per straight-line
run of blocks, one test per loop edge.  What is left in store and sum
is byte order: most of its load loop reverses the loaded word from
the EVM's big-endian memory into a little-endian register, and its
store loop writes the 32 bytes of each word one at a time.

## Files

    evm64.py     EVM64 opcode remap over the yul-compiler
    asm.py       a small assembler, for the state machine and the
                 programs of enter_test.py
    jit.py       validated bytecode -> RISC-V assembly, each
                 instruction from a template (both widths): the naive
                 rows
    stream.py    the just-in-time compiler, a block at a time, from the
                 tables kept at deploy (64 bits): the JIT row.  The
                 tests also run it without its loop table
    opt.py       the same translations in two passes, finding the loops
                 itself; stream.py's oracle
    stream_test.py  stream.py against opt.py, byte for byte
    aot.py       every linear-time pass, both widths: the AOT rows
                 (`python3 aot.py euclid 256` prints the assembly)
    aot-design.md  the AOT tier's design: each pass, why it is linear,
                 what it should buy, and what it did
    ir.py        validated bytecode -> register IR (both widths)
    llvm.py      validated bytecode -> LLVM IR (both widths), the LLVM row
    interp.c     this harness's bytecode interpreter, both widths
    interp_ir.c  register-IR interpreter, block-level gas
    runtime.c    _start, syscalls, hex printer; keeps counts pure
    zisk.ld      linker script for the Zisk zkVM build
    kernels.c    the kernels written in C, metered: the c row
    harness.py   builds all cells, verifies agreement, counts
    gas_exact.py every cell completes with exactly the EVM's gas and
                 traps with one less
    limits_test.py  every cell stops a recursion where the interpreter
                 does, at either limit
    enter_test.py   the same three, on programs that jump or fall into
                 a CALLDEST
    prefix_table.py  the prefix encoding against single-byte, four tiers,
                 printed in the same layout
    setup.sh     non-root toolchain from Ubuntu 22.04 debs; pins to 22.04
                 on other hosts so the counts reproduce
    zisk-setup.sh  builds ziskemu for the Zisk rows
    native-cost/ the naive translator in C: what translating costs,
                 and how big compiled code is
    evmone_run.cpp  runs one bytecode in evmone: the evmone rows
    evmone-setup.sh  builds evmone and evmone_run.cpp for RISC-V
    ethrex.py    runs one bytecode in ethrex's Zisk guest: the ethrex row
    ethrex-setup.sh  builds that guest

Run `sh setup.sh` once, then `python3 harness.py` (or the phases
`examples`, `counter`, `measure [substring]`, `zisk [substring]`;
without `RV_EVMONE` and `RV_ETHREX` the tables lack those rows and
take their ratios to `interp/256`),
`python3 gas_exact.py`, `python3 limits_test.py`, `python3
enter_test.py`, `python3 stream_test.py`, and `python3 prefix_table.py`
for the prefix table.
Every program runs in every cell and every cell must produce the same
result (the 64-bit cells modulo 2^64); the 256-bit cells are
additionally checked against the pure-Python interpreter, and the fast
TB-log counter is checked against plain singlestep counting.  The LLVM
cells are built when `llc` is present (setup.sh fetches LLVM 15;
`RV_LLVM` points elsewhere); `python3 llvm.py xorshift 64` prints the
IR it feeds LLVM.  The harness prints each table with one row per
machine and one column per kernel, as above.

## Caveats

Placeholder opcodes throughout: the 64-bit twin of x in 0x01..0x1C is
0xC0+x, CALLDATALOAD64/MLOAD64/MSTORE64 are 0xE0..0xE2, as in
interp.c.

The translators take every valid pattern of control flow and stack
use, as best we know: `enter_test.py` covers the ones the compiler
does not emit.  They do not take every valid program.  They implement
the instructions the test programs execute, and none that touch state;
the interpreter traps likewise.  At 64 bits the naive compiler and the
JIT keep every slot of a frame in a register, and stop at a
frame deeper than the registers they have.  The naive compiler charges a block's
gas with one `addi`, and stops at a block that costs 2,048 gas or
more.  A translation of about a megabyte outruns its branches.  And
none takes top-level code whose deepest path alone would overflow the
stack.  With recursion the AOT saves every register across a call,
where the JIT saves the ones still to be read: on
fibonacci it is behind.  They also rely on a stronger rule than
balance: that the stack
is as deep at each instruction however control arrives there, which
every program here meets (`jit.py` says more).

Instruction count ignores memory hierarchy and branch prediction: it
is the right proxy for zkVM cycles, a cruder one for wall clock.
