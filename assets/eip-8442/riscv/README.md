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
| Interpreted | every run | `simple`, `interp`, `evmone`, `evmone/adv`, `ethrex` |
| Compiled to a register code, then interpreted | once, at deploy | `ir` |
| Naive compiler: each instruction by itself, in one pass | once, at deploy | `naive` |
| AOT (ahead-of-time) compiler: the whole code, in two passes, the stack kept in registers | once, at deploy | `aot` |
| JIT (just-in-time) compiler: a basic block at a time, the stack kept in registers | as the code first runs, from small tables kept at deploy | `jit` |
| LLVM at -O2 | apart from deploy, with no bound on compile time | `llvm` |
| Hand-written C: the kernel itself in C, never EVM code | compiled beforehand | `c` |

`aot` and `jit` are two compilers, and here they emit the same code
(`stream_test.py` checks it, byte for byte), so their rows agree to the
instruction.  That is a finding about these two, not a rule: another
client's could differ widely.  The two zkVM tables have `aot` alone: a
zkVM's guest cannot make code as it runs, and what those tables cost
is code built in beforehand.  `../sp1-loaded/` costs the JIT's case in
a zkVM, code loaded as the guest runs.  Until 2 January 2027 the zkVM
tables named these rows `jit`; the figures are the same.

`simple` is the floor: the simplest interpreter, one loop and one
switch, all of it in `simple.c`, 194 lines.  It does what a client must
and nothing more.  `interp` does the same work with a jump table in
place of the switch, and the 64-bit instructions besides; it is 3%
ahead of `simple` in instructions, 10% in Zisk's cost and 7% in SP1's
gas.  `simple_test.py` checks that the two return the same results and
charge the same gas.

A row's name ends in the width of its words: `/256` is the EVM's own
256 bits, and `/64` uses the 64-bit opcodes.  evmone and ethrex are
real interpreters, running today's code.  evmone's Baseline
interpreter is the status quo, a row of every table, the instruction
counts and the Zisk and SP1 costs; ethrex's, built for Zisk, is a row
of the Zisk table.  The ratios of every table are taken to the floor,
`interp/256`: a plain interpreter that does what a client must and no
more.
`interp` is this harness's own interpreter.  Every other row runs
code with EIP-7979's instructions, validated, but for the C, which
runs no EVM code at all.  Every compiled row is measured as if its
code were cached.

The metric is executed RISC-V instructions, counted exactly by qemu.
It is a proxy for proving cost in a RISC-V zkVM — the costs two zkVMs
report are given below — and a rough proxy for native throughput.

## Measured results

The 256-bit rows are the table of EIP-7979.  The counts are
rounded.  In parentheses is each count's gain over the floor, the
plain interpreter, and the last column is the geometric mean of a
row's gains, a crude mark of its merit:

| | mul chain | call tree | xorshift | euclid | store and sum | state machine | fibonacci | geo mean |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **256-bit plain interpreter** | 4.8M | 7.3M | 4.9M | 7.5M | 7.4M | 6.2M | 5.1M | **1.0x** |
| **256-bit evmone Baseline** | 3.5M (1.4x) | 3.9M (1.9x) | 2.9M (1.7x) | 5.8M (1.3x) | 5.4M (1.4x) | 3.4M (1.8x) | 2.7M (1.9x) | **1.6x** |
| **256-bit interpreted register code** | 4.0M (1.2x) | 3.6M (2.0x) | 3.7M (1.3x) | 4.6M (1.6x) | 6.1M (1.2x) | 4.2M (1.5x) | 2.8M (1.8x) | **1.5x** |
| **256-bit naive compiler** | 1.3M (3.6x) | 1.1M (6.5x) | 1.2M (4.2x) | 1.4M (5.3x) | 2.2M (3.4x) | 1.3M (4.7x) | 864K (5.9x) | **4.7x** |
| **256-bit AOT compiler** | 415K (11x) | 55K (134x) | 628K (7.8x) | 264K (28x) | 715K (10x) | 186K (34x) | 277K (19x) | **22x** |
| **256-bit JIT compiler** | 415K (11x) | 55K (134x) | 628K (7.8x) | 264K (28x) | 715K (10x) | 186K (34x) | 277K (19x) | **22x** |
| **256-bit LLVM** | 306K (16x) | 68K (107x) | 202K (24x) | 328K (23x) | 991K (7.5x) | 226K (28x) | 427K (12x) | **22x** |
| **256-bit hand-written C** | 181K (26x) | 16K (458x) | 139K (35x) | 76K (99x) | 79K (94x) | 60K (105x) | 151K (34x) | **76x** |

Every row, exactly: executed instructions, whole program, freestanding
binaries (no libc, so the counts are pure); the evmone rows are taken
as "The status quo" says, below.  One row per machine, one column per
kernel:

    VM          mul chain  call tree  xorshift   euclid  store and sum  state machine  fibonacci
    evmone        3522604    3931969   2926637  5840640        5359766        3418625    2722208
    evmone/adv    4242881    5835606   3517118  7314908        6389056        4561427    3750265
    simple/256    4792936    7512403   4965344  7416150        8718557        6184051    5218095
    interp/256    4767567    7333571   4920005  7500717        7425193        6240325    5135098
    interp/64     4327245    7097749   4232683  6899426        6011852        5643538    4873893
    ir/256        3981584    3631584   3688644  4622583        6130805        4167748    2835528
    ir/64         1906173    2518173   2011214  2822286        2992326        2296155    1855769
    naive/256     1315948    1119948   1158976  1412799        2215000        1316355     863684
    naive/64       120665     405665    147676   234224         453662         198476     233136
    aot/256        415081      54920    627952   264257         714920         185742     277304
    aot/64          35639      15642     33645    75498         318633          80309     142710
    jit/256        415081      54920    627952   264257         714920         185742     277304
    jit/64          35639      15642     33645    75498         318633          80309     142710
    llvm/256       305911      68396    201895   327734         990929         226250     427118
    llvm/64         30602       8099     30604    70462         345641          69457     251184
    c/256          181227      16029    139036    75883          79034          59693     150860
    c/64            35581       8082     27584    64450          45589          51760     137492

    ratio to interp/256                                                                             geo mean
    evmone            1.4        1.9       1.7      1.3            1.4            1.8        1.9      1.6
    evmone/adv        1.1        1.3       1.4      1.0            1.2            1.4        1.4      1.2
    simple/256        1.0        1.0       1.0      1.0            0.9            1.0        1.0      1.0
    interp/256        1.0        1.0       1.0      1.0            1.0            1.0        1.0      1.0
    interp/64         1.1        1.0       1.2      1.1            1.2            1.1        1.1      1.1
    ir/256            1.2        2.0       1.3      1.6            1.2            1.5        1.8      1.5
    ir/64             2.5        2.9       2.4      2.7            2.5            2.7        2.8      2.6
    naive/256         3.6        6.5       4.2      5.3            3.4            4.7        5.9      4.7
    naive/64         39.5       18.1      33.3     32.0           16.4           31.4       22.0     26.3
    aot/256          11.5      133.5       7.8     28.4           10.4           33.6       18.5     21.6
    aot/64          133.8      468.8     146.2     99.3           23.3           77.7       36.0     92.8
    jit/256          11.5      133.5       7.8     28.4           10.4           33.6       18.5     21.6
    jit/64          133.8      468.8     146.2     99.3           23.3           77.7       36.0     92.8
    llvm/256         15.6      107.2      24.4     22.9            7.5           27.6       12.0     21.8
    llvm/64         155.8      905.5     160.8    106.5           21.5           89.8       20.4     99.3
    c/256            26.3      457.5      35.4     98.8           93.9          104.5       34.0     75.6
    c/64            134.0      907.4     178.4    116.4          162.9          120.6       37.3    151.7

Seven kernels, each driven by a count from calldata, each exercising a
different part of the machine: *mul chain*, the multiplier and the ALU
on a dependent chain; *call tree*, calls and returns, seven of each
per iteration; *xorshift*, the shifter and the logic unit; *euclid*,
the divider in a data-dependent loop; *store and sum*, the memory unit
alone; *state machine*, jumps between states that are subroutines;
*fibonacci*, the recursion, whose calls cannot be compiled away.
Their code is below.

**The status quo** is evmone 0.26.0, running each kernel's code as a
compiler emits it today, the bytecode of the `interp/256` row.  Its
Baseline interpreter has long been the steady baseline for EVM
performance.  The ratios in the tables are taken to the floor,
`interp/256`; the text below gives many of them over evmone, and says
so where it does.

**The naive compiler** removes the dispatch and nothing else: 2.4x to
4.1x over evmone at 256 bits.  It is naive by construction: at 256
bits every value stays in memory, 32 bytes to a stack slot, and the
EVM's stack shuffles become copies that a second look would remove.

**The JIT compiler** takes that second look, a basic block at a time:
4.7x to 72x over evmone at 256 bits, and 1.8x to 20x over the naive
compiler.  "The JIT compiler", below, says how.

**The 64-bit instructions** then put the same JIT at 17x to 251x.
Where a kernel's values fit 64 bits anyway, the instructions buy 1.9x
to 3.5x over the JIT at 256 bits: the cost of asking, at each
operation, whether they fit.  Where the values grow wide, on the mul
chain and xorshift, they buy 12x and 19x, and the kernel computes its
function modulo 2^64.

**Hand-written C** is the kernel itself written in C (`kernels.c`):
never EVM code, and no EVM memory, but the rules a chain would still
impose, gas and a limit on the depth of calls, kept as these compilers
keep them.  It is the ceiling.  At 64 bits the JIT is level with it on
the mul chain and fibonacci, within 1.2x on xorshift and euclid, 1.6x
behind on the state machine and 1.9x on the call tree, which the C
compiler dissolves.  Store and sum is 7.0x behind: the C keeps 64-bit
words in the machine's byte order, where the EVM code stores 32-byte
big-endian words and pays for memory as it grows.  Most of what is
left between compiled EVM code and C is the EVM's memory.

The other rows are here for research.

`c/256` is the C at 256 bits (`kernels256.c`).  Each kernel is written
twice: as the 64-bit kernel with every operation that could pass 64
bits tested, and in four limbs, where a run begins again if a test
fails.  It is within 1.1x to 2.0x of the 64-bit C on the five kernels
whose values fit, and 5.1x and 5.0x on the two where they do not.  The
JIT at 256 bits is 1.8x to 4.5x behind it, and 9.0x on store and sum.

`llvm` is the same validated code through LLVM at -O2 (the LLVM rows,
below): not a ceiling, but a practical target that is hard to beat,
within reach of chains that do not care about deploy time.  At 64
bits it is ahead of the JIT by 1.1x to 1.2x on four kernels and 1.9x
on the call tree, and behind it on store and sum and on fibonacci, by
1.1x and 1.8x.  At 256 bits it is behind the JIT by 1.2x to 1.5x on five
kernels and ahead on the mul chain and xorshift, by 1.4x and 3.1x: its
arithmetic is four limbs wide always, and the JIT's only where the
values are.

`evmone/adv` is evmone's Advanced interpreter, which threads the code
through a table of function pointers and checks gas and the stack
once a block.  It executes 1.2x to 1.5x more instructions than
Baseline on every kernel.  These are counts, not time: Advanced is
tuned for speed on a CPU, and is an experiment still going on.

`ir` is the code compiled once at deploy to a register code and
then interpreted.  It is level with evmone at 256 bits, 0.8x to 1.3x,
and 1.5x to 2.1x ahead with EVM64.  It keeps one dispatch per
operation, which is why it stops there.

`interp` is this harness's own interpreter, which executes 1.3x to
1.9x more than evmone's Baseline.  It is here because the 64-bit rows
and the prefix table need one interpreter at both widths.  Under it
EVM64 alone buys 1.0x to 1.2x: where dispatch dominates, cheap
arithmetic hardly matters.  Under the naive compiler it buys 2.8x to
11x, because a stack slot can live in a machine register only when its
offset is static (validation) *and* its value fits the register
(EVM64).  The proposals do not merely add; they compound.

And where calls cannot be compiled away no row is far ahead.
Fibonacci is the recursion, 5,167 calls for n = 17.  At 64 bits the
JIT takes 28 instructions a call, the C 27, the naive compiler 45, and
LLVM 49: its function for `fib` saves six registers, passes the three
upper limbs of its 256-bit argument, which are zero, and returns its
result through memory.  With recursion the two limits cannot be
decided ahead of time, so every row tests them at each call.  The call
tree's 251x is what calls cost when they can be dissolved; this is
what they cost when they cannot.

## The JIT compiler

The JIT reads the code once, a basic block at a time (`stream.py`),
and knows of what lies ahead only what was computed at deploy and
kept with the code:

- the stack offset at each jump destination;
- of each subroutine its inputs, its net stack effect and its deepest
  offset;
- of each loop where it is and which constants it uses;
- whether either stack can overflow at all, and where each
  subroutine's frame can sit in the registers above its callers'.

With them it keeps a virtual stack within the block, so `PUSH`, `DUP`,
`SWAP` and `POP` are renaming; folds constants into immediates; makes
one branch of a compare and the `JUMPI` it feeds; charges gas once per
block, and a loop's gas once an iteration; reads and writes memory in
line; and translates a call to a subroutine of at most a hundred
instructions that runs straight to its `RETURNSUB`, and that it has
already seen, as the subroutine's own instructions.  Where validation
has shown that neither stack can overflow it tests no limit.  Where
each frame has its own registers a call saves nothing, and a
subroutine that calls nothing does not save its return address.

At 64 bits every value is in a machine register.  Per iteration the
JIT executes 7.1 instructions on the mul chain, 10.4 on the call tree
and 11.2 on xorshift; 75 on euclid and 106 on store and sum; 14 for a
step of the state machine, and 28 for a call of fibonacci.

At 256 bits (`Opt256` in `opt.py`) it is the same compiler, emitting
the same instructions on wider values.  A value that fits 64 bits is
held in the machine register the 64-bit JIT would hold it in, and one
bit of a flags register says so.  An operation tests the bits of its
operands, runs as the machine's own instruction, and tests that its
result still fits.  A wider value is held in memory, and an operation
on one is a call to the 256-bit arithmetic the interpreter uses
(`u256.c`); the call says whether its result fits, so a value returns
to its register when it does.  The calls keep to the C convention, so
nine of a frame's twenty registers can hold values across them, and a
deeper frame keeps the rest in memory.  Per iteration the JIT executes
83 instructions on the mul chain, 37 on the call tree and 209 on
xorshift; 264 on euclid and 238 on store and sum; 32 for a step of
the state machine, and 54 for a call of fibonacci.

`opt.py` is the same compiler in two passes over the whole code.  It
plans the loop tables, and `stream_test.py` checks that the JIT emits
byte for byte what it emits, at both widths.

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

    VM          mul chain  call tree   xorshift     euclid  store and sum  state machine  fibonacci
    evmone      279097913  312014223  233832003  468027255      408208346      261692752  212851700
    ethrex      108727363  156323892  133262705  184544407      162788073      149016725  125625787
    simple/256  387400638  601484595  404415149  596669074      702229871      487820536  413508185
    interp/256  358358912  545827699  373760696  560779244      572886356      462959866  379551071
    interp/64   323182967  529929020  316909016  515892340      459531564      419653265  362205947
    ir/256      326635133  300319167  304168107  374248826      496273311      332931412  231789348
    ir/64       161721544  214512431  170016945  239029444      258999572      192623748  157104982
    naive/256   104616691   84831966   92676378  106213423      167839442       96153649   63777835
    naive/64      9173151   29420630   11317921   17378486       40414431       14260896   16867247
    aot/256      38249863    4414284   55720024   22797931       61818952       15316889   21030813
    aot/64        3521165    1238383    3524625    6496497       31091225        6245109   10529626
    llvm/256     27372053    4949984   20221622   23358339       83092430       15794767   29893701
    llvm/64       3167088     755205    3334146    6668047       35006189        5720745   18782782
    c/256        17843025    1348332   16003394    6674350        6364575        4518489   11441013
    c/64          3581178     768019    3147189    5601881        3860072        3842375   10455333

    ratio to interp/256                                                                             geo mean
    evmone            1.3        1.7        1.6        1.2            1.4            1.8        1.8      1.5
    ethrex            3.3        3.5        2.8        3.0            3.5            3.1        3.0      3.2
    simple/256        0.9        0.9        0.9        0.9            0.8            0.9        0.9      0.9
    interp/256        1.0        1.0        1.0        1.0            1.0            1.0        1.0      1.0
    interp/64         1.1        1.0        1.2        1.1            1.2            1.1        1.0      1.1
    ir/256            1.1        1.8        1.2        1.5            1.2            1.4        1.6      1.4
    ir/64             2.2        2.5        2.2        2.3            2.2            2.4        2.4      2.3
    naive/256         3.4        6.4        4.0        5.3            3.4            4.8        6.0      4.6
    naive/64         39.1       18.6       33.0       32.3           14.2           32.5       22.5     26.0
    aot/256           9.4      123.7        6.7       24.6            9.3           30.2       18.0     19.2
    aot/64          101.8      440.8      106.0       86.3           18.4           74.1       36.0     79.6
    llvm/256         13.1      110.3       18.5       24.0            6.9           29.3       12.7     20.7
    llvm/64         113.2      722.8      112.1       84.1           16.4           80.9       20.2     79.8
    c/256            20.1      404.8       23.4       84.0           90.0          102.5       33.2     65.0
    c/64            100.1      710.7      118.8      100.1          148.4          120.5       36.3    127.5

The first row is the status quo, as in the instruction counts:
evmone's Baseline interpreter, the same version on the same code,
built for Zisk ("The status quo", below).  The second is ethrex's
interpreter, built for Zisk.  It does its 256-bit arithmetic in Zisk's
accelerators, which evmone does not, and is 1.7x to 2.6x cheaper.
This harness's own interpreter costs 1.2x to 1.8x as much as evmone.
The naive compiler at 256 bits is 2.4x to 4.4x cheaper than evmone,
and the AOT compiler 4.2x to 71x.  With the 64-bit instructions the
naive compiler is 10x to 30x cheaper, the AOT compiler 13x to 252x,
and LLVM 11x to 413x.  The kernels written in C at 64 bits are 20x to
406x cheaper than evmone; the AOT compiler is between 0.98x and 1.2x
of them on four kernels, 1.6x on the call tree and the state machine,
and 8.1x on store and sum.

Row against row, the naive compiler at 256 bits is between 0.97x and
2.0x of ethrex: the compiled code does not use the accelerators.  The
AOT compiler at 256 bits is 2.4x to 35x cheaper than ethrex, and with
the 64-bit instructions 5.2x to 126x.

Outputs were verified in-VM (the UART echoes the returndata) and
costs are deterministic across runs.  On 1 January 2027 the table
was taken again with a ziskemu built by `zisk-setup.sh` as it stands,
nothing stubbed: every row but ethrex's, which was not run, came out
to the digit.  To reproduce: `sh zisk-setup.sh`
builds `ziskemu` from the zisk repo at tag v1.4.0-alpha (the script
says what it needs and why), then `python3 harness.py zisk`, with
`RV_EVMONE_ZISK` and `RV_ETHREX` naming evmone's object and ethrex's
guest for their rows.  The binaries differ from the qemu ones in `zisk.ld`, `-DZISK`,
`-mcmodel=medany` and `-march=rv64ima`, since Zisk does not decode
compressed instructions by default: output through Zisk's UART, exit
by the same ecall, the stack in Zisk's own stack region.  The ziskemu
used here, 1.4.0-alpha (64a1f16), was built with the prover's crates
stubbed out to fit this sandbox's build limits; `ziskemu -X` does not
use them.

## The cost in a second zkVM

The same binaries again, built for SP1 (Succinct's RV64IM zkVM) and
run in its executor.  The figure is SP1's gas: its own estimate, from
an execution, of what the run costs to prove.  No proof is generated.
Each figure is less that of a guest that only starts and halts, and
evmone's less that of a run whose code is STOP.

    VM                mul chain      call tree       xorshift         euclid  store and sum  state machine      fibonacci
    evmone              2676706        2980766        2228153        4583843        4555613        2587387        2068001
    simple/256          3943748        6166398        4049324        6138496        7565049        5037831        4292614
    interp/256          3769755        5775800        3856415        5963590        6102281        4921066        4064306
    interp/64           3410805        5597122        3304487        5459841        4906862        4451472        3862630
    ir/256              3122193        2833404        2934834        3736024        5063435        3281232        2220211
    ir/64               1569526        2037423        1653491        2351911        2605256        1878895        1508839
    naive/256           1037576         814951         946049        1121770        2031865        1039516         645830
    naive/64              82747         258810         105845         193521         518299         141163         153982
    aot/256              347446          44678         522166         247611         809463         157913         208808
    aot/64                30077          10488          32680          91644         427479          62828          92795
    llvm/256             251391          52470         207999         296878        1065161         202521         297496
    llvm/64               26017           6144          30726          92174         448736          58582         173566
    c/256                155162          11919         157828          95437         181377          52075         103632
    c/64                  28731           6111          29032          83268          62159          43448          92864

    ratio to interp/256
    VM                mul chain      call tree       xorshift         euclid  store and sum  state machine      fibonacci       geo mean
    evmone                  1.4            1.9            1.7            1.3            1.3            1.9            2.0            1.6
    simple/256              1.0            0.9            1.0            1.0            0.8            1.0            0.9            0.9
    interp/256              1.0            1.0            1.0            1.0            1.0            1.0            1.0            1.0
    interp/64               1.1            1.0            1.2            1.1            1.2            1.1            1.1            1.1
    ir/256                  1.2            2.0            1.3            1.6            1.2            1.5            1.8            1.5
    ir/64                   2.4            2.8            2.3            2.5            2.3            2.6            2.7            2.5
    naive/256               3.6            7.1            4.1            5.3            3.0            4.7            6.3            4.7
    naive/64               45.6           22.3           36.4           30.8           11.8           34.9           26.4           27.7
    aot/256                10.8          129.3            7.4           24.1            7.5           31.2           19.5           19.7
    aot/64                125.3          550.7          118.0           65.1           14.3           78.3           43.8           82.5
    llvm/256               15.0          110.1           18.5           20.1            5.7           24.3           13.7           19.7
    llvm/64               144.9          940.1          125.5           64.7           13.6           84.0           23.4           84.0
    c/256                  24.3          484.6           24.4           62.5           33.6           94.5           39.2           58.1
    c/64                  131.2          945.1          132.8           71.6           98.2          113.3           43.8          128.4

The first row is evmone's Baseline interpreter again, the same version
on the same code, built for SP1.  This harness's own interpreter costs
1.3x to 2.0x as much.  The naive compiler at 256 bits is 2.2x to 4.1x
cheaper than evmone, and the AOT compiler 4.3x to 67x.  With the
64-bit instructions the naive compiler is 8.8x to 32x cheaper, the AOT
compiler 11x to 284x, and LLVM 10x to 485x.  The kernels written in C
at 64 bits are 22x to 488x cheaper than evmone; the AOT compiler is
between 1.0x and 1.13x of them on four kernels, 1.45x on the state
machine, 1.7x on the call tree, and 6.9x on store and sum.

The instructions SP1 executes are the ones qemu counts: for the
interpreters, the naive compiler, the AOT compiler and the C, within
0.4% of the first table's figures, less start-up.  (The LLVM rows
differ by up to 5%, compiled here for RV64IM and there for RV64GC.)
SP1's gas is not a count of instructions.  It charges 0.65 to 0.85 per
instruction where a kernel computes in registers, and 1.2 to 1.4 where
it divides or works in memory, on euclid and on store and sum.  So the
gains in SP1's measure are those of the instruction counts where the
work is arithmetic and calls, and smaller where it is memory: the
64-bit AOT compiler is 16x ahead of evmone on store and sum by
instructions, and 11x by SP1's gas.

Outputs were verified in-VM (the executor returns what the guest
writes) and the figures are the same from run to run.  To reproduce:
`sh sp1-setup.sh` builds `sp1run`, a few lines over SP1's SDK, against
SP1 at the commit the script names (main at 7534b7c, 22 Dec 2026,
v6.10.0 and after), then `python3 harness.py sp1`, with
`RV_EVMONE_SP1` naming evmone's object for its row.  The binaries
differ from the qemu ones in `sp1.ld`, `-DSP1`, `-mcmodel=medany` and
`-march=rv64im`, since SP1 decodes neither compressed nor atomic
instructions: output by SP1's WRITE, the stack below the image at
0x78000000, and a halt by SP1's protocol, which commits the digest of
the public values (none here) before it stops.  There is no ethrex row:
ethrex's SP1 guest is not built here.

## Wall-clock time

The tables above count instructions, and what two zkVMs would charge
for them.  `native.py` measures the time itself, on the machine that
runs it: x86-64 Linux, with no emulator.

It can do so only for the rows whose code can be made for that
machine: evmone's two interpreters, this harness's two, the LLVM row,
and the kernels in C.  The naive compiler and the `aot` and `jit`
compilers emit RISC-V and are not here; the LLVM row is the compiled
code that can be timed.  The kernels take larger arguments than in the tables above, so
that a run lasts long enough to time: 5,000,000 for the mul chain,
1,500,000 for the call tree, 3,000,000 for xorshift, 300,000 for
euclid, 150,000 for the state machine, 30 for fibonacci.  Store and
sum stays at 4096 words, which is all the memory the kernels in C
keep; its times are microseconds and less sure than the rest.

    wall-clock time, milliseconds (least of 10 runs)
                     mul chain      call tree       xorshift         euclid  store and sum  state machine      fibonacci
    evmone             166.435        160.828        191.323         80.384          0.320        562.630         82.014
    evmone/adv         203.786        329.354        216.854        122.291          0.401        828.202        125.190
    interp/256         344.128        492.583        328.751        154.088          0.712       1451.432        182.449
    interp/64          308.049        471.680        298.068        136.329          0.565       1318.213        172.242
    ir/256             197.227        180.013        216.278         80.333          0.464        703.029         82.272
    ir/64              101.472        136.350        109.576         54.562          0.220        435.283         58.239
    llvm/256            11.297          3.302         11.202          7.810          0.067         44.752          8.675
    llvm/64              3.876          0.392          4.650          6.348          0.028         30.938          6.315
    c/256                9.047          0.972         11.174          6.311          0.017         25.989          4.627
    c/64                 3.876          0.396          4.650          6.301          0.009         24.594          4.590

    ratio to interp/256                                                                                      geo mean
    evmone                 2.1            3.1            1.7            1.9            2.2            2.6            2.2       2.2
    evmone/adv             1.7            1.5            1.5            1.3            1.8            1.8            1.5       1.6
    interp/256             1.0            1.0            1.0            1.0            1.0            1.0            1.0       1.0
    interp/64              1.1            1.0            1.1            1.1            1.3            1.1            1.1       1.1
    ir/256                 1.7            2.7            1.5            1.9            1.5            2.1            2.2       1.9
    ir/64                  3.4            3.6            3.0            2.8            3.2            3.3            3.1       3.2
    llvm/256              30.5          149.2           29.3           19.7           10.6           32.4           21.0      29.4
    llvm/64               88.8         1256.6           70.7           24.3           25.4           46.9           28.9      67.8
    c/256                 38.0          506.8           29.4           24.4           41.9           55.8           39.4      53.6
    c/64                  88.8         1243.9           70.7           24.5           79.1           59.0           39.7      86.2

Measured on one core of a two-core virtual machine (an Intel Xeon, its
model not reported; gcc 13.3 -O2 for the C, LLVM 15 for the LLVM row,
evmone by the compiler of `evmone-setup.sh`), 1 January 2027.  A
second run of the whole table differed from this one by at most 2.1%.

At 256 bits the gain in time is the gain in instructions: the LLVM
row is 13x faster than evmone here and executes 14x fewer
instructions above.  At 64 bits the time gains less than the count:
30x against 62x for the LLVM row, and 39x against 95x for the C.  The
compiled code is 0.4 to 31 ms where evmone takes 80 to 560, store and
sum apart; on four
kernels the LLVM row at 64 bits takes the time of the C, to within 1%.

Every run's result is checked against the kernel's oracle.  The time
is taken inside the process, from entry to exit, by the monotonic
clock, so starting the process is not counted; for evmone it is the
time of `execute()`, which includes its analysis of the code.  Each
cell is run ten times and the least time taken.  The gas is not
checked at these sizes: the tables above check it at theirs.  To
reproduce: `sh native-setup.sh DIR` with the directory given to
`evmone-setup.sh`, then `NATIVE_EVMONE=DIR/evmone-time python3
native.py`.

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

For the Zisk table `evmone-setup.sh` builds the same sources again,
with the same compiler and flags, for bare RV64IMA: Zisk has no
compressed or floating-point instructions and no operating system.
`evmone_zisk.cpp` takes the place of the driver and of the C library.
It is an allocator that never frees, the memory functions in plain C,
and stubs for evmone's tracing, which needs iostreams and is left out.
`RV_EVMONE_ZISK` names the object, which the harness links with each
kernel's code and calldata, as it links every other Zisk binary.  The
row's cost is the run's VARIABLE cost less that of a run whose code
is `STOP`, 1.7M.  Output and gas are checked as in the qemu row.
evmone does its 256-bit arithmetic in software here, as everywhere:
it makes no use of Zisk's accelerators.

ethrex-guest is LambdaClass's stateless block validator for zkVMs;
its EVM is a threaded interpreter that uses Zisk's accelerated
256-bit arithmetic.  Built with its `evm-test` feature,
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
limbs, computed-goto dispatch.  The compiled cells still meter gas —
per basic block, precomputed at translation, summing to the same
charges as the interpreter's per-op metering, and for memory where it
is touched; the JIT moves charges between blocks and tests the counter
only where gas could run out unnoticed, with the same sums on every
path — and keep the runtime checks validation cannot retire, stack
overflow and return-stack depth, with none per instruction.

Depth is one compare per call.  For the stack the compilers also make
one compare per call: does the subroutine's deepest path fit?  The
path taken may need less, so a call that fails it is not halted.  It
runs a second, careful copy of the subroutine, which asks of each
basic block whether that block fits; a block entered is a block
completed, so that is exactly the EVM's test of every push.  The JIT
makes neither test where validation has shown that neither stack can
overflow: where the calls make no cycle, and the deepest chain of them
fits both limits.  The register IR asks of each block always.  (What
the optimizer makes of these checks is described below.)

Every cell runs out of gas exactly where the EVM does, the 64-bit
instructions priced as their 256-bit twins: with the gas `run7979.py`
says a program uses every cell completes, and with one less every cell
traps (`gas_exact.py`).  And every cell stops a recursion exactly
where the stack interpreter does, at either limit (`limits_test.py`).
A jump or a fall into a `CALLDEST` enters a subroutine without a call:
no return address is pushed, and the return stack is no deeper.  Every
compiler makes it a jump, unless items of the frame stay beneath the
subroutine's arguments and it returns, when there is work to do after
it and it is called, without counting the call (`naive.py`, `enter`);
`enter_test.py` holds every cell to the same results, gas and limits
on programs that do it.

Not present in any cell: state access and merklization.  The kernels
touch no storage, so the table measures pure execution — the component
these proposals change; on many real transactions storage dominates.

Not counted: validation and translation themselves.  Those are
one-time costs — validation and IR translation at deploy, compiling
at first call or at deploy — and the compiled rows are measured as if
cached.  The counts here are the recurring execution the network pays
for.  `native-cost/` measures the one-time cost for the naive
compiler, 60 to 70 ns per byte of EVM code, and the size of what each
compiler emits; its README says what that bears on.

## The prefix encoding

EIP-7937 encodes the same 64-bit instructions as `0xC0` followed by
the twin's opcode; EIP-8442 encodes them as single-byte opcodes.
`prefix_table.py` measures the two encodings against each other in
three ways of running code.  The PREFIX64 build of interp.c adds one
handler, a second dispatch on the byte after the prefix, and runs
every interpreted cell of that table, so across the interpreted row
the encoding is the only difference; the translators read prefixed
code through `PrefixedCode`, which decodes each prefix at translation
time.  Executed RISC-V instructions, exact; `/64p` is the prefixed
encoding, `/64` single-byte:

    VM          mul chain  call tree  xorshift   euclid  store and sum  state machine  fibonacci
    interp/256    4957610    7651614   5109059  7842509        7653255        6404611    5336611
    interp/64p    4917422    7607926   4862911  7626986        6816150        6218752    5359670
    interp/64     4517288    7415792   4430737  7241218        6239914        5811544    5070240
    ir/256        3981584    3631584   3688644  4622583        6130805        4167748    2835528
    ir/64p        1906173    2518173   2011214  2822286        2992326        2296155    1855769
    ir/64         1906173    2518173   2011214  2822286        2992326        2296155    1855769
    naive/256     1315948    1119948   1158976  1412799        2215000        1316355     863684
    naive/64p      120665     405665    147676   234224         453662         198476     233136
    naive/64       120665     405665    147676   234224         453662         198476     233136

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

## The LLVM rows: an optimizing compiler

Mainnet clients cannot run an optimizing compiler at deploy: nothing
in LLVM is bounded, and deposit gas is linear in bytes.  They can run
one at build time: a precompile written as EVM code and compiled to
native with the rest of the client, by the people who ship it,
reviewed like the rest of the client.  And a chain that does not pay
for compile time — an L2 whose sequencer runs the binary while the
fraud proof interprets the bytecode, a prover that establishes the
binary once — can run it at deploy.  These rows measure what it buys;
the JIT rows measure how much of it a bounded compiler collects.
`llvm.py` emits the validated code as LLVM IR from the same recovered
facts naive.py spends: a stack slot is an alloca, a subroutine
is a function, a jump is a branch, a 64-bit twin is an i64 operation
on an i256 slot, trunc and zext.  Subroutines that jump or fall into
one another are one function, the jumps branches within it, so the
state machine is a loop.  Then `opt -O2` and `llc -O2` (LLVM
15) for the same RISC-V target, linked against the same runtime,
counted in the same qemu.  Gas is charged per block as in naive.py, and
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
but work the instruction set required.  It is also why the JIT is
ahead of LLVM at 256 bits on the five kernels whose values fit 64
bits.  The JIT asks, as the code runs, whether a value fits a
register.  This front end gives LLVM 256-bit values and no way to
ask.  At 256 bits it divides one limb by one limb, and traps on
wider operands.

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
does, and the JIT does: one charge per straight-line run of blocks,
one test per loop edge.  What is left in store and sum
is byte order: most of its load loop reverses the loaded word from
the EVM's big-endian memory into a little-endian register, and its
store loop writes the 32 bytes of each word one at a time.

## Testing

Every program runs in every cell and every cell must produce the same
result (the 64-bit cells modulo 2^64); the 256-bit cells are
additionally checked against the pure-Python interpreter.  Beyond the
kernels and the examples:

- `gas_exact.py`: every cell completes with exactly the EVM's gas and
  traps with one less.
- `limits_test.py`: every cell stops a recursion where the interpreter
  does, at either limit.
- `enter_test.py`: the same three, on programs that jump or fall into
  a `CALLDEST`.
- `stream_test.py`: the JIT emits what its two-pass form emits.
- `fuzz.py`: random programs, each run through every compiled cell
  and the register code, and held to the interpreter's result and
  exact gas.  `python3 fuzz.py 0 500` runs seeds 0 to 499.  A cell may
  decline a program, and the run says how many it declined and why; it
  may not get one wrong.  One more cell runs the 256-bit JIT with no
  frame value in a machine register, to exercise that path.
- `fuzz_cases.py`: the programs the fuzzer has found, reduced, each
  with what was wrong.  `python3 fuzz.py regress` runs them.

## Files

    evm64.py     EVM64 opcode remap over the yul-compiler
    asm.py       a small assembler, for the state machine and the
                 programs of enter_test.py
    naive.py     validated bytecode -> RISC-V assembly, each
                 instruction by itself (both widths): the naive
                 rows.  Also what every compiler here reads from
                 validation
    stream.py    the JIT compiler, a basic block at a time, from the
                 tables kept at deploy (both widths): the jit rows.
                 The tests also run it without its loop table
    opt.py       the same compiler in two passes, finding the loops
                 itself: it plans the loop tables, and is stream.py's
                 oracle.  Its last part is the 256-bit side
    u256.h       256-bit arithmetic in four limbs, used by interp.c
    u256.c       the same for the 256-bit JIT to call
    stream_test.py  stream.py against opt.py, byte for byte
    ir.py        validated bytecode -> register IR (both widths)
    llvm.py      validated bytecode -> LLVM IR (both widths), the LLVM rows
    interp.c     this harness's bytecode interpreter, both widths
    interp_ir.c  register-IR interpreter, block-level gas
    runtime.c    _start, syscalls, hex printer; keeps counts pure
    zisk.ld      linker script for the Zisk zkVM build
    sp1.ld       linker script for the SP1 zkVM build
    kernels.c    the kernels written in C, metered: the c/64 row
    kernels256.c the same at 256 bits: the c/256 row
    harness.py   builds all cells, verifies agreement, counts
    gas_exact.py, limits_test.py, enter_test.py, fuzz.py,
    fuzz_cases.py   as "Testing" says
    prefix_table.py  the prefix encoding against single-byte, printed
                 in the same layout
    setup.sh     non-root toolchain from Ubuntu 22.04 debs; pins to 22.04
                 on other hosts so the counts reproduce
    zisk-setup.sh  builds ziskemu for the Zisk rows
    sp1-setup.sh   builds sp1run for the SP1 rows
    sp1run/      runs a guest in SP1's executor and prints its counts
                 (sp1run/src/bin/sp1prove.rs would prove a guest and
                 verify the proof; it compiles, and has proved nothing:
                 SP1's prover wants more memory than the 8 GB it was
                 tried in)
    native-cost/ the naive compiler in C: what translating costs,
                 and how big compiled code is
    evmone_run.cpp  runs one bytecode in evmone: the evmone rows
    evmone_zisk.cpp  the same in Zisk and in SP1, with the little of a
                 C library that evmone needs there: the evmone row of
                 those tables
    evmone-setup.sh  builds evmone for RISC-V with each of them
    simple.c     the simplest interpreter: the simple row, the floor
    simple_test.py  simple.c against interp.c, results and gas
    tables.py    the EIPs' tables, made from the tables here
    native.py    wall-clock time on the machine's own processor
    evmone_time.cpp, native-setup.sh  evmone for that: its rows there
    ethrex.py    runs one bytecode in ethrex's Zisk guest: the ethrex row
    ethrex-setup.sh  builds that guest

Run `sh setup.sh` once, then `python3 harness.py` (or the phases
`examples`, `counter`, `measure [substring]`, `zisk [substring]`,
`sp1 [substring]`; without `RV_EVMONE`, `RV_EVMONE_ZISK`,
`RV_EVMONE_SP1` and `RV_ETHREX` the tables lack
those rows), then the tests above, and
`python3 prefix_table.py` for the prefix table.  The fast TB-log
counter is checked against plain singlestep counting.  The LLVM cells
are built when `llc` is present (setup.sh fetches LLVM 15; `RV_LLVM`
points elsewhere); `python3 llvm.py xorshift 64` prints the IR it
feeds LLVM.  The harness prints each table with one row per machine
and one column per kernel, as above, and the geometric mean of each
row's ratios.

## Caveats

Placeholder opcodes throughout: the 64-bit twin of x in 0x01..0x1C is
0xC0+x, CALLDATALOAD64/MLOAD64/MSTORE64 are 0xE0..0xE2, as in
interp.c.

The compilers take every valid pattern of control flow and stack use,
as best we know: `enter_test.py` covers the ones the Yul compiler does
not emit, and `fuzz.py` has run about a thousand random programs
through them.  They do not take every valid program.  They implement
the instructions the test programs execute, and none that touch state;
the interpreter traps likewise.  At 64 bits the naive compiler and the
JIT keep every slot of a frame in a register, and stop at a frame
deeper than the registers they have.  The naive compiler charges a
block's gas with one `addi`, and stops at a block that costs 2,048 gas
or more.  A translation of about a megabyte outruns its branches.
None takes top-level code whose deepest path alone would overflow the
stack.  The register IR stops at a constant wider than it can hold,
and the LLVM rows at 256 bits at a division of wide values.  They
also rely on a stronger rule than balance: that the stack is as deep
at each instruction however control arrives there, which every
program here meets (`naive.py` says more).

The programs in `fuzz_cases.py` are the faults the fuzzer has found,
most of them in a compiler since removed.  Compilers with that
history have others.

Instruction count ignores memory hierarchy and branch prediction: it
is the right proxy for zkVM cycles, a cruder one for wall clock.
