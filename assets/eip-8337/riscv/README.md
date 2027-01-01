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
| Naive compiler: each instruction by itself, from a template | as the code first runs, or at deploy; it is one pass | `naive` |
| Streaming JIT: a block at a time, the stack kept in registers | as the code first runs, from small tables kept at deploy | `jit` |
| LLVM at -O2 | apart from deploy, with no bound on compile time | `llvm` |
| Hand-written C: the kernel itself in C, never EVM code | compiled beforehand | `c` |

A row's name ends in the width of its words: `/256` is the EVM's own
256 bits, and `/64` uses the 64-bit opcodes.  evmone and ethrex are
real interpreters, running today's code.  evmone's Baseline
interpreter is the status quo of every table, the instruction counts
and the Zisk and SP1 costs; ethrex's, built for Zisk, is a row of the
Zisk table.
`interp` is this harness's own interpreter.  Every other row runs
code with EIP-7979's instructions, validated, but for the C, which
runs no EVM code at all.  Every compiled row is measured as if its
code were cached.

The metric is executed RISC-V instructions, counted exactly by qemu.
It is a proxy for proving cost in a RISC-V zkVM — the costs two zkVMs
report are given below — and a rough proxy for native throughput.

## Measured results

Five rows carry the argument, and are the table of EIP-7979.  The
counts are rounded.  In parentheses is each count's gain over evmone's
Baseline interpreter, and the last column is the geometric mean of a
row's gains, a crude mark of its merit:

| | mul chain | call tree | xorshift | euclid | store and sum | state machine | fibonacci | geo mean |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **256-bit evmone Baseline** | 3.5M | 3.9M | 2.9M | 5.8M | 5.4M | 3.4M | 2.7M | **1.0x** |
| **256-bit naive compiler** | 1.3M (2.7x) | 1.1M (3.5x) | 1.2M (2.5x) | 1.4M (4.1x) | 2.2M (2.4x) | 1.3M (2.6x) | 864K (3.2x) | **2.9x** |
| **256-bit streaming JIT** | 415K (8.5x) | 55K (72x) | 628K (4.7x) | 264K (22x) | 715K (7.5x) | 186K (18x) | 277K (9.8x) | **14x** |
| **64-bit streaming JIT** | 36K (99x) | 16K (251x) | 34K (87x) | 75K (77x) | 319K (17x) | 80K (43x) | 143K (19x) | **58x** |
| **64-bit hand-written C** | 36K (99x) | 8K (487x) | 28K (106x) | 64K (91x) | 46K (118x) | 52K (66x) | 137K (20x) | **95x** |

Every row, exactly: executed instructions, whole program, freestanding
binaries (no libc, so the counts are pure); the evmone rows are taken
as "The status quo" says, below.  One row per machine, one column per
kernel:

    VM          mul chain  call tree  xorshift   euclid  store and sum  state machine  fibonacci
    evmone        3522604    3931969   2926637  5840640        5359766        3418625    2722208
    evmone/adv    4242881    5835606   3517118  7314908        6389056        4561427    3750265
    interp/256    4767567    7333571   4920005  7500717        7425193        6240325    5135098
    interp/64     4327245    7097749   4235683  6899426        6011852        5647408    4873893
    ir/256        3981584    3631584   3688644  4622583        6130805        4167748    2835528
    ir/64         1906173    2518173   2011214  2822286        2992326        2296155    1855769
    naive/256     1315948    1119948   1158976  1412799        2215000        1316355     863684
    naive/64       120665     405665    147676   234224         453662         198476     233136
    jit/256        415081      54920    627952   264257         714920         185742     277304
    jit/64          35639      15642     33645    75498         318633          80309     142710
    llvm/256       305911      68396    201895   327734         990929         226250     427118
    llvm/64         30602       8099     30604    70462         345641          69457     251184
    c/256          181227      16029    139036    75883          79034          59693     150860
    c/64            35581       8082     27584    64450          45589          51760     137492

    ratio to evmone                                                                                 geo mean
    evmone            1.0        1.0       1.0      1.0            1.0            1.0        1.0      1.0
    evmone/adv        0.8        0.7       0.8      0.8            0.8            0.7        0.7      0.8
    interp/256        0.7        0.5       0.6      0.8            0.7            0.5        0.5      0.6
    interp/64         0.8        0.6       0.7      0.8            0.9            0.6        0.6      0.7
    ir/256            0.9        1.1       0.8      1.3            0.9            0.8        1.0      0.9
    ir/64             1.8        1.6       1.5      2.1            1.8            1.5        1.5      1.7
    naive/256         2.7        3.5       2.5      4.1            2.4            2.6        3.2      2.9
    naive/64         29.2        9.7      19.8     24.9           11.8           17.2       11.7     16.5
    jit/256           8.5       71.6       4.7     22.1            7.5           18.4        9.8     13.6
    jit/64           98.8      251.4      87.0     77.4           16.8           42.6       19.1     58.3
    llvm/256         11.5       57.5      14.5     17.8            5.4           15.1        6.4     13.7
    llvm/64         115.1      485.5      95.6     82.9           15.5           49.2       10.8     62.4
    c/256            19.4      245.3      21.0     77.0           67.8           57.3       18.0     47.4
    c/64             99.0      486.5     106.1     90.6          117.6           66.0       19.8     95.3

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
performance, and every ratio in the tables is taken to it.

**The naive compiler** removes the dispatch and nothing else: 2.4x to
4.1x over evmone at 256 bits.  It is naive by construction: at 256
bits every value stays in memory, 32 bytes to a stack slot, and the
EVM's stack shuffles become copies that a second look would remove.

**The streaming JIT** takes that second look, a block at a time: 4.7x
to 72x over evmone at 256 bits, and 1.8x to 20x over the naive
compiler.  "The streaming JIT", below, says how.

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

`ir` is the code translated once at deploy to a register code and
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

## The streaming JIT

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
    interp/256  358358912  545827699  373760696  560779244      572886356      462959866  379551071
    interp/64   323182967  529929020  317095016  515892340      459531564      419893205  362205947
    ir/256      326635133  300319167  304168107  374248826      496273311      332931412  231789348
    ir/64       161721544  214512431  170016945  239029444      258999572      192623748  157104982
    naive/256   104616691   84831966   92676378  106213423      167839442       96153649   63777835
    naive/64      9173151   29420630   11317921   17378486       40414431       14260896   16867247
    jit/256      38249863    4414284   55720024   22797931       61818952       15316889   21030813
    jit/64        3521165    1238383    3524625    6496497       31091225        6245109   10529626
    llvm/256     27372053    4949984   20221622   23358339       83092430       15794767   29893701
    llvm/64       3167088     755205    3334146    6668047       35006189        5720745   18782782
    c/256        17843025    1348332   16003394    6674350        6364575        4518489   11441013
    c/64          3581178     768019    3147189    5601881        3860072        3842375   10455333

    ratio to evmone                                                                                 geo mean
    evmone            1.0        1.0        1.0        1.0            1.0            1.0        1.0      1.0
    ethrex            2.6        2.0        1.8        2.5            2.5            1.8        1.7      2.1
    interp/256        0.8        0.6        0.6        0.8            0.7            0.6        0.6      0.7
    interp/64         0.9        0.6        0.7        0.9            0.9            0.6        0.6      0.7
    ir/256            0.9        1.0        0.8        1.3            0.8            0.8        0.9      0.9
    ir/64             1.7        1.5        1.4        2.0            1.6            1.4        1.4      1.5
    naive/256         2.7        3.7        2.5        4.4            2.4            2.7        3.3      3.0
    naive/64         30.4       10.6       20.7       26.9           10.1           18.4       12.6     17.1
    jit/256           7.3       70.7        4.2       20.5            6.6           17.1       10.1     12.6
    jit/64           79.3      252.0       66.3       72.0           13.1           41.9       20.2     52.2
    llvm/256         10.2       63.0       11.6       20.0            4.9           16.6        7.1     13.6
    llvm/64          88.1      413.2       70.1       70.2           11.7           45.7       11.3     52.4
    c/256            15.6      231.4       14.6       70.1           64.1           57.9       18.6     42.6
    c/64             77.9      406.3       74.3       83.5          105.8           68.1       20.4     83.7

The first row is the status quo, as in the instruction counts:
evmone's Baseline interpreter, the same version on the same code,
built for Zisk ("The status quo", below).  The second is ethrex's
interpreter, built for Zisk.  It does its 256-bit arithmetic in Zisk's
accelerators, which evmone does not, and is 1.7x to 2.6x cheaper.
This harness's own interpreter costs 1.2x to 1.8x as much as evmone.
The naive compiler at 256 bits is 2.4x to 4.4x cheaper than evmone,
and the JIT 4.2x to 71x.  With the 64-bit instructions the naive
compiler is 10x to 30x cheaper, the JIT 13x to 252x, and LLVM 11x to
413x.  The kernels written in C at 64 bits are 20x to 406x cheaper
than evmone; the JIT is between 0.98x and 1.2x of them on four
kernels, 1.6x on the call tree and the state machine, and 8.1x on
store and sum.

Row against row, the naive compiler at 256 bits is between 0.97x and
2.0x of ethrex: the compiled code does not use the accelerators.  The
JIT at 256 bits is 2.4x to 35x cheaper than ethrex, and with the
64-bit instructions 5.2x to 126x.

Outputs were verified in-VM (the UART echoes the returndata) and
costs are deterministic across runs.  To reproduce: `sh zisk-setup.sh`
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
    interp/256          3769755        5775800        3856415        5963590        6102281        4921066        4064306
    interp/64           3410805        5597122        3306325        5459841        4906862        4453842        3862630
    ir/256              3122193        2833404        2934834        3736024        5063435        3281232        2220211
    ir/64               1569526        2037423        1653491        2351911        2605256        1878895        1508839
    naive/256           1037576         814951         946049        1121770        2031865        1039516         645830
    naive/64              82747         258810         105845         193521         518299         141163         153982
    jit/256              347446          44678         522166         247611         809463         157913         208808
    jit/64                30077          10488          32680          91644         427479          62828          92795
    llvm/256             251391          52470         207999         296878        1065161         202521         297496
    llvm/64               26017           6144          30726          92174         448736          58582         173566
    c/256                155162          11919         157828          95437         181377          52075         103632
    c/64                  28731           6111          29032          83268          62159          43448          92864

    ratio to evmone
    VM                mul chain      call tree       xorshift         euclid  store and sum  state machine      fibonacci       geo mean
    evmone                  1.0            1.0            1.0            1.0            1.0            1.0            1.0            1.0
    interp/256              0.7            0.5            0.6            0.8            0.7            0.5            0.5            0.6
    interp/64               0.8            0.5            0.7            0.8            0.9            0.6            0.5            0.7
    ir/256                  0.9            1.1            0.8            1.2            0.9            0.8            0.9            0.9
    ir/64                   1.7            1.5            1.3            1.9            1.7            1.4            1.4            1.6
    naive/256               2.6            3.7            2.4            4.1            2.2            2.5            3.2            2.9
    naive/64               32.3           11.5           21.1           23.7            8.8           18.3           13.4           16.9
    jit/256                 7.7           66.7            4.3           18.5            5.6           16.4            9.9           12.1
    jit/64                 89.0          284.2           68.2           50.0           10.7           41.2           22.3           50.6
    llvm/256               10.6           56.8           10.7           15.4            4.3           12.8            7.0           12.1
    llvm/64               102.9          485.2           72.5           49.7           10.2           44.2           11.9           51.5
    c/256                  17.3          250.1           14.1           48.0           25.1           49.7           20.0           35.6
    c/64                   93.2          487.8           76.7           55.0           73.3           59.6           22.3           78.7

The first row is evmone's Baseline interpreter again, the same version
on the same code, built for SP1.  This harness's own interpreter costs
1.3x to 2.0x as much.  The naive compiler at 256 bits is 2.2x to 4.1x
cheaper than evmone, and the JIT 4.3x to 67x.  With the 64-bit
instructions the naive compiler is 8.8x to 32x cheaper, the JIT 11x to
284x, and LLVM 10x to 485x.  The kernels written in C at 64 bits are
22x to 488x cheaper than evmone; the JIT is between 1.0x and 1.13x of
them on four kernels, 1.45x on the state machine, 1.7x on the call
tree, and 6.9x on store and sum.

The instructions SP1 executes are the ones qemu counts: for the
interpreters, the naive compiler, the JIT and the C, within 0.4% of
the first table's figures, less start-up.  (The LLVM rows differ by up
to 5%, compiled here for RV64IM and there for RV64GC.)  SP1's gas is
not a count of instructions.  It charges 0.65 to 0.85 per instruction
where a kernel computes in registers, and 1.2 to 1.4 where it divides
or works in memory, on euclid and on store and sum.  So the gains in
SP1's measure are those of the instruction counts where the work is
arithmetic and calls, and smaller where it is memory: the 64-bit JIT
is 16x ahead of evmone on store and sum by instructions, and 11x by
SP1's gas.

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
                 instruction from a template (both widths): the naive
                 rows.  Also what every compiler here reads from
                 validation
    stream.py    the streaming JIT, a block at a time, from the tables
                 kept at deploy (both widths): the jit rows.  The tests
                 also run it without its loop table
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
    native-cost/ the naive compiler in C: what translating costs,
                 and how big compiled code is
    evmone_run.cpp  runs one bytecode in evmone: the evmone rows
    evmone_zisk.cpp  the same in Zisk and in SP1, with the little of a
                 C library that evmone needs there: the evmone row of
                 those tables
    evmone-setup.sh  builds evmone for RISC-V with each of them
    ethrex.py    runs one bytecode in ethrex's Zisk guest: the ethrex row
    ethrex-setup.sh  builds that guest

Run `sh setup.sh` once, then `python3 harness.py` (or the phases
`examples`, `counter`, `measure [substring]`, `zisk [substring]`,
`sp1 [substring]`; without `RV_EVMONE`, `RV_EVMONE_ZISK`,
`RV_EVMONE_SP1` and `RV_ETHREX` the tables lack
those rows and take their ratios to their first row), then the tests above, and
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
