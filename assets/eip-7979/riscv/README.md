# Compiling validated EVM code to RISC-V

Two proposals, one experiment.  Validation of static control flow
(validator.py in ../yul-compiler) proves every destination constant
and every instruction at one static stack offset; that makes
translation legal — to native code, or to a register intermediate code
a client can interpret.  EVM64 adds instructions operating modulo
2^64 — no modes, no prefixes, just opcodes, which validation covers
for free as table entries under the fork rule.  The experiment
measures each proposal alone and both together, on the same programs,
at five deployable execution tiers and a sixth, an optimizing
compiler, as the ceiling:

|                     | 256-bit words | 64-bit words |
|---------------------|---------------|--------------|
| **Interpreted bytecode** | status quo | EVM64 alone |
| **Interpreted register IR** | validation alone: the deployable middle path | both, interpreted |
| **Compiled, one pass, naive (JIT)** | validation alone | both |
| **Compiled in a stream, a block at a time** | | both, with and without the loop table |
| **Compiled at deploy, linear time (AOT)** | validation alone, every linear-time pass | both, every linear-time pass |
| **Compiled by LLVM** | validation alone, optimized | both, optimized: the ceiling |

The JIT row translates each instruction by itself, from a template, in
one pass over the bytecode.  The streaming row is what a streaming JIT
emits when it translates a basic block at a time, as the code first
runs, looking no further ahead than the end of the block in hand
(`stream.py`).  The AOT row is what a client can do at deploy with
time to spare: every optimization that is linear in the code, nothing
superlinear, because deploy gas is linear in bytes (`aot-design.md`
says which passes and why; `aot.py` is the translator).  Every
translated row is measured as if cached.

The metric is executed RISC-V instructions, counted exactly by qemu.
It is a proxy for proving cost in a RISC-V zkVM — the cost one zkVM
reports is given below — and a rough proxy for native throughput.

## Measured results

Executed instructions, whole program, freestanding binaries (no libc,
so the counts are pure).  One row per machine, one column per kernel;
`table/64` is the streaming translator given the loop table.  The EIPs'
tables name the rows they show by what they do: `jit` is "compiled
naively", `table/64` "compiled just in time", `aot` "compiled ahead of
time", `llvm` "LLVM -O2":

    VM            mul chain  call tree   xorshift     euclid  store and sum
    interp/256      5957587    7570591    5334025    7986497        8853235
    interp/64       4327243    7097747    4232681    6899424        6011850
    ir/256          4131608    3736608    3850672    4842741        6322841
    ir/64           1906171    2518171    2011212    2822284        2992324
    jit/256         1315946    1119946    1158974    1412797        2214998
    jit/64           120663     405663     147674     234222         453660
    stream/64         45651      17151      36658     120147         363642
    table/64          35654      15653      33660     113594         357646
    aot/256          275841     114845     183852     329181         930855
    aot/64            35624      15623      33630      66489         300614
    llvm/256         305909      68394     201893     327732         990927
    llvm/64           30600       8097      30602      70460         345639

    ratio to interp/256
    interp/256          1.0        1.0        1.0        1.0            1.0
    interp/64           1.4        1.1        1.3        1.2            1.5
    ir/256              1.4        2.0        1.4        1.6            1.4
    ir/64               3.1        3.0        2.7        2.8            3.0
    jit/256             4.5        6.8        4.6        5.7            4.0
    jit/64             49.4       18.7       36.1       34.1           19.5
    stream/64         130.5      441.4      145.5       66.5           24.3
    table/64          167.1      483.7      158.5       70.3           24.8
    aot/256            21.6       65.9       29.0       24.3            9.5
    aot/64            167.2      484.6      158.6      120.1           29.5
    llvm/256           19.5      110.7       26.4       24.4            8.9
    llvm/64           194.7      935.0      174.3      113.3           25.6

Five kernels, each a loop driven by a count from calldata, each
exercising a different part of the machine: *mul chain*, the multiplier
and the ALU on a dependent chain; *call tree*, calls and returns, seven
of each per iteration; *xorshift*, the shifter and the logic unit;
*euclid*, the divider in a data-dependent loop; *store and sum*, the
memory unit alone.  Their code is below.  Five readings.  EVM64 alone
buys 1.1–1.5x: under a bytecode interpreter, dispatch dominates and
cheap arithmetic hardly matters.  The register IR — translated once at
deploy under the validation proofs, then interpreted — buys 1.4–2.0x at
256 bits and 2.7–3.1x composed with EVM64: this is the row for
consensus clients that will never JIT, and it keeps one dispatch per
operation, which is why it stops there.  Native code removes the
dispatch too: 4.0–6.8x from validation alone, and 19–49x composed —
far more than the product of the two, because a stack slot can live
in a machine register only when its offset is static (validation)
*and* its value fits the register (EVM64).  The proposals do not
merely add; they compound.  And the AOT rows — the same code
translated at deploy with every pass that is linear in it — come
within 1.2x of the optimizing compiler, or under it, on four kernels
of five at each width, and within 2x on the call tree; the streaming
translator with its loop table does as well on three: most of what
the ceiling shows is collectable without an optimizer.

The JIT translation is naive by construction — EVM stack shuffles
become `mv` chains that a second look would coalesce — so its ratios
are floors.  The last two rows are the ceiling: the same validated code
through LLVM at -O2 (the LLVM row, below).  At 256 bits the optimizer
buys 2.2x to 16x over the JIT, yet on four kernels of five it does
not catch the naive translator at 64 bits: `llvm/256` trails `jit/64`
by 1.4x to 2.5x everywhere but the call tree, where inlining dissolves
the calls.  Width is worth more than the optimizer.  At 64 bits the
ceiling is 26x to 935x over the baseline, 1.3x to 50x over the JIT,
and 2.9x to 10x over the optimizer at 256 bits — the width's share at
the ceiling, which is the compounding again.  The spread is the
kernels': the optimizer sees through the call tree's calls entirely,
and can do little about store and sum's memory.

The `stream/64` row reads the code once, a basic block at a time, and
knows of what lies ahead only what validation already computed: the
stack offset at each jump destination, and of each subroutine its
inputs, its net stack effect and its deepest offset, kept from
deploy.  With them it keeps a virtual stack within the block, so
`PUSH`, `DUP`, `SWAP` and `POP` are renaming; folds constants into
immediates; makes one branch of a compare and the `JUMPI` it feeds;
charges gas once per block, testing it at subroutine entry, before a
backward jump and before a halt; and translates a call to a
subroutine of at most a hundred instructions that runs straight to its
`RETURNSUB`, and that it has already seen, as the subroutine's own
instructions.  Per iteration it is 9.1 instructions on the mul chain,
11.4 on the call tree, 12.2 on xorshift, 120 on euclid and 121 on
store and sum.  The `table/64` row is the same translator given a loop
table — seven bytes a loop, and two more and the constant's own for
each constant the loop keeps in a register, kept from deploy — that
lets it charge a loop's gas once an
iteration and load the loop's constants once: 7.1, 10.4, 11.2, 114
and 119, the AOT's own figures on the first three.  The AOT is 1.7x
ahead on euclid, where it inlines `gcd`, loop and all, which a
streaming translator does not, and 1.2x ahead on store and sum.
`stream_test.py` checks that, given the loop table, the streaming
translator emits byte for byte what `opt.py`, a two-pass translator
that finds the loops itself, emits.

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
against the JIT's 24 and LLVM's 6.1; 11.2 on xorshift against 49 and
10.2; 10.4 on the call tree against 270 and 5.4, the tree being one
straight line of four `addi`s and a gas charge; 66 on euclid against
234 and 70, under the optimizer, `gcd` inlined into its caller's loop;
and 100 on store and sum against 151 and 115, under it again.  What
separates the row from the ceiling on the mul chain and xorshift is
one instruction an iteration, the gas test LLVM hoisted out of the
loop; on the call tree, that LLVM reassociated `x + 1 + 1 + 1 + 1`
into one add.

The `aot/256` row is validation alone, with the same passes at 256
bits.  A slot lives in the frame in memory, as in the JIT, or in one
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
is 55 instructions on the mul chain against the JIT's 263 and LLVM's
61; 77 on the call tree against 747 and 46; 61 on xorshift against
386 and 67; 329 on euclid against 1413 and 328; and 310 on store and
sum against 738 and 330 — under the optimizer on three, level on
euclid, and 1.7x on the call tree, where the reassociation is the
difference.  And the width still dominates: `aot/64` beats `aot/256`
by 3.1x to 7.7x, as `llvm/64` beats `llvm/256`.  The linear-time
translator closes the gap to the optimizer at each width; nothing
closes the gap between the widths.

## The kernels

Each kernel is a Yul program in the subset `../yul-compiler` compiles,
driven by a count from calldata, returning one word.  The harness checks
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
pair.  The operands fit one limb, the 256-bit JIT's fast path.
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

## The cost in a zkVM

The same binaries, built for the Zisk zkVM (Polygon's RV64IMA zkVM,
built for proving Ethereum blocks) and run in its emulator.  The
figure is Zisk's own cost for the run: the VARIABLE line of
`ziskemu -X`, its TOTAL less the constant base every run pays.  Zisk
charges for each step, for the operation the step runs, and for each
memory access by its width and alignment.

    VM             mul chain   call tree    xorshift      euclid  store and sum
    interp/256     453722339   566530838   406008919   596175243      677193547
    interp/64      323182967   529929020   317467016   515423992      459531564
    ir/256         336836901   307460935   315186147   389348124      509295895
    ir/64          161721544   214512431   170016945   239029444      258999572
    jit/256        104616691    84831966    92676378   106213423      167839442
    jit/64           9173151    29420630    11317921    17378486       40414431
    stream/64        4247242     1363721     3774764     9633186       34503040
    table/64         3522449     1239366     3525909     9068287       34005330
    aot/256         25203595     7807929    18922361    23708850       73401237
    aot/64           3520153     1237070     3523613     5743998       29907868
    llvm/256        27371981     4949912    20221622    23358267       83092358
    llvm/64          3167016      755133     3334146     6667975       35006117

    ratio to interp/256
    interp/256           1.0         1.0         1.0         1.0            1.0
    interp/64            1.4         1.1         1.3         1.2            1.5
    ir/256               1.3         1.8         1.3         1.5            1.3
    ir/64                2.8         2.6         2.4         2.5            2.6
    jit/256              4.3         6.7         4.4         5.6            4.0
    jit/64              49.5        19.3        35.9        34.3           16.8
    stream/64          106.8       415.4       107.6        61.9           19.6
    table/64           128.8       457.1       115.2        65.7           19.9
    aot/256             18.0        72.6        21.5        25.1            9.2
    aot/64             128.9       458.0       115.2       103.8           22.6
    llvm/256            16.6       114.5        20.1        25.5            8.1
    llvm/64            143.3       750.2       121.8        89.4           19.3

Outputs were verified in-VM (the UART echoes the returndata) and
costs are deterministic across runs.  To reproduce: `sh zisk-setup.sh`
builds `ziskemu` from the zisk repo at tag v1.4.0-alpha (the script
says what it needs and why), then `python3 harness.py zisk`.  The
binaries differ from the qemu ones in `zisk.ld`, `-DZISK`,
`-mcmodel=medany` and `-march=rv64ima`, since Zisk does not decode
compressed instructions by default: output through Zisk's UART, exit
by the same ecall, the stack in Zisk's own stack region.  The ziskemu
used here, 1.4.0-alpha (64a1f16), was built with the prover's crates
stubbed out to fit this sandbox's build limits; `ziskemu -X` does not
use them.

## What the counts include, and what they don't

The interpreter cells pay everything a mainnet client pays: JUMPDEST
analysis before the first instruction, a dynamic destination check at
every jump, gas and stack bounds at every step, the charge for memory
as it grows, 256-bit arithmetic in four 64-bit limbs, computed-goto
dispatch (the respectable technique; the baseline must not be a
strawman).  The translated cells still meter gas — per basic block,
precomputed at translation, summing to the same charges as the
baseline's per-op metering, and for memory where it is touched; the
streaming and AOT cells move charges between blocks and test the
counter only where gas could run out unnoticed, with the same sums
on every path — and keep the runtime checks validation cannot retire,
stack overflow and return-stack depth, with none per instruction.
Depth is one compare per call.  For the stack the JIT and streaming
translators also make one compare per call: does the subroutine's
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
stack interpreter does, at either limit (`limits_test.py`).  Not
present in any cell: state access and merklization.  The kernels
touch no storage, so the table measures pure execution — the
component these proposals change; on many real transactions storage
dominates.

Not counted: validation and translation themselves.  Those are
one-time costs — validation, IR translation and AOT translation at
deploy, JIT and streaming translation at first call, and those rows
are measured as if cached.  The counts here are the recurring
execution the network pays for.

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

    VM            mul chain  call tree   xorshift     euclid  store and sum
    interp/256      6167633    7900637    5559082    8350393        9108302
    interp/64p      4942423    7619927    4877912    7651086        6849153
    interp/64       4542289    7427793    4445738    7265318        6272917
    ir/256          4131608    3736608    3850672    4842741        6322841
    ir/64p          1906171    2518171    2011212    2822284        2992324
    ir/64           1906171    2518171    2011212    2822284        2992324
    jit/256         1315946    1119946    1158974    1412797        2214998
    jit/64p          120663     405663     147674     234222         453660
    jit/64           120663     405663     147674     234222         453660
    aot/256          275841     114845     183852     329181         930855
    aot/64p           35624      15623      33630      66489         300614
    aot/64            35624      15623      33630      66489         300614

The prefix costs 16 instructions per prefixed instruction under this
interpreter — one more pass through the dispatch loop plus the
handler — 3% of the call tree's interpreted total, 5% of euclid's,
9% of the mul chain's and of store and sum's, 10% of xorshift's, and
nothing after translation.  The code is a byte longer per 64-bit
instruction: 60 bytes against 53 for the mul chain, 127 against 120
for the call tree, 91 against 80 for xorshift, 116 against 104 for
euclid, 100 against 86 for store and sum.  The interpreted cells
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
the streaming and AOT rows measure how much of it a bounded translator
collects.  `llvm.py` emits the validated code as LLVM IR from the same
recovered facts jit.py spends: a stack slot is an alloca, a subroutine
is a function, a jump is a branch, a 64-bit twin is an i64 operation
on an i256 slot, trunc and zext.  Then `opt -O2` and `llc -O2` (LLVM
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

The optimizer did not merge gas checks across blocks: it cannot know
that out of gas is all or nothing within a frame.  The front end
does, and the streaming and AOT rows do: one charge per straight-line
run of blocks, one test per loop edge.  What is left in store and sum
is byte order: most of its load loop reverses the loaded word from
the EVM's big-endian memory into a little-endian register, and its
store loop writes the 32 bytes of each word one at a time.

## Files

    evm64.py     EVM64 opcode remap over the yul-compiler
    jit.py       validated bytecode -> RISC-V assembly, each
                 instruction from a template (both widths): the JIT row
    stream.py    the streaming translator, a block at a time, from the
                 tables kept at deploy, with or without the loop table
                 (64 bits): the streaming rows
    opt.py       the same translations in two passes, finding the loops
                 itself; stream.py's oracle
    stream_test.py  stream.py against opt.py, byte for byte
    aot.py       every linear-time pass, both widths: the AOT rows
                 (`python3 aot.py euclid 256` prints the assembly)
    aot-design.md  the AOT tier's design: each pass, why it is linear,
                 what it should buy, and what it did
    ir.py        validated bytecode -> register IR (both widths)
    llvm.py      validated bytecode -> LLVM IR (both widths), the LLVM row
    interp.c     baseline bytecode interpreter, both widths
    interp_ir.c  register-IR interpreter, block-level gas
    runtime.c    _start, syscalls, hex printer; keeps counts pure
    zisk.ld      linker script for the Zisk zkVM build
    harness.py   builds all cells, verifies agreement, counts
    gas_exact.py every cell completes with exactly the EVM's gas and
                 traps with one less
    limits_test.py  every cell stops a recursion where the interpreter
                 does, at either limit
    prefix_table.py  the prefix encoding against single-byte, four tiers,
                 printed in the same layout
    setup.sh     non-root toolchain from Ubuntu 22.04 debs; pins to 22.04
                 on other hosts so the counts reproduce
    zisk-setup.sh  builds ziskemu for the Zisk rows

Run `sh setup.sh` once, then `python3 harness.py` (or the phases
`examples`, `counter`, `measure [substring]`, `zisk [substring]`),
`python3 gas_exact.py`, `python3 limits_test.py`, `python3
stream_test.py`, and `python3 prefix_table.py` for the prefix table.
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
interp.c.  The translators raise on valid-but-unused EIP-7979
patterns (a JUMP into a CALLDEST, reads below the caller's own
arguments) and on opcodes the test programs never execute; the
interpreter traps likewise.  They also rely on a stronger rule than
balance: that the stack is as deep at each instruction however control
arrives there, which every program here meets (jit.py says more).
Instruction count ignores memory hierarchy and branch prediction: it
is the right proxy for zkVM cycles, a cruder one for wall clock.
