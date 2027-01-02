# The native cost of translation

A C port of the naive 64-bit compiler (`Translate64` in `../naive.py`),
kept for one purpose: measuring what translation costs natively.  The
tables elsewhere in this directory count what compiled code costs to
run.  This counts what it costs to make.

    python3 measure.py

`measure.py` first establishes correctness: `naive64` must emit, byte
for byte, the assembly `naive.py` emits, on the kernels, the examples,
the programs of `enter_test.py` and three large programs, 35 in all.
Then it times `naive64` on the large programs.  Then, where the RISC-V
toolchain is present, it assembles what each compiler emits for a 9 KB
program and reports the machine code per byte of EVM code.

## Results

Measured on one 2.6 GHz Intel core (Core i7-9750H, gcc 11 -O2), in
December 2026:

    naive translation, 64-bit        60 to 70 ns per byte of EVM code

    machine code per byte of EVM code
      naive/256   42.7
      jit/256     16.1
      naive/64     7.7
      jit/64       2.9

For scale, the validator's port, among EIP-8337's assets, measures
validation on the same machine at 12 to 14 ns per byte on ordinary
code and 587 at the worst found; run again beside this measurement it
gave 9 to 11 and 496.  So naive translation costs about six times
what validating ordinary code costs, and about an eighth of the worst
case that validation's charge is sized for.  A contract of 24 KB takes
about 1.6 ms to translate.

Three limits on the first figure.  `naive64` emits assembly text, 36
bytes of it per byte of EVM code, and the time excludes assembling it;
a real translator would emit machine code, fewer bytes, and resolve
its own branches, and that was not built.  It starts from the tables
validation leaves behind (`tables.py` writes them from
`naive.annotate`), so the walk that computes them is counted as
validation, not here.  And it is the 64-bit translator alone: at 256
bits each instruction's code is longer.

On the sizes: the naive compiler's output is the bulkiest because it
emits every subroutine twice, the second copy testing the stack block
by block.  The JIT compiler emits one copy where validation has shown
that neither stack can overflow, as here.  At 256 bits each operation
carries both its forms, for values that fit a register and for values
that do not, and the arithmetic they call is not counted: `u256.c` is
linked once, whatever the code.

## What this bears on

Three schemes for a client, in order of simplicity.  Each needs one
compiler, and the line between interpreting and compiling is drawn by
validation, not by a heuristic: only validated code can be compiled.

1. Interpret everything.
2. Interpret what is not validated, and compile the rest at deploy.
3. Interpret to start, and compile validated code as it first runs.

One compiler serves both: the JIT compiler is a single pass, and can
make it over the whole code at deploy as well as a basic block at a
time.

Every row of the tables charges exactly the gas the EVM would, and
stops where the EVM would at either limit (`../gas_exact.py`,
`../limits_test.py`), so nothing observable depends on which scheme a
client runs, or on when it moves code from one to another.

At deploy is the simplest of the two that compile.  The compile
happens once, where gas already scales with the size of the code: the
figure above, which is the naive compiler's, adds about a ninth to
the worst case the validation charge covers.  Nothing is ever
evicted.  The cost is storage: three times the bytecode at 64 bits,
sixteen times at 256.

As it first runs needs one decision more: what to do with compiled
code.  Keep nothing, and the compile is paid on every run.  Keep
everything, and it is compiling at deploy in slow motion, except that
code never used is never compiled.  Anything between is a cache, and a cache needs a
replacement policy.  The simplest policy an attacker cannot steer is
random, drawn from the client's own randomness and not from anything
on chain.

Compiling at first use raises the question of who pays.  The gas for
touching a cold contract is flat, whatever the size of its code.  So
an attacker who has deployed many large contracts can fill a block
with first calls to them, and force a great deal of compiling in that
block.  Clients carry the same shape of risk today, when they scan a
contract's code for jump destinations on first use.  A translator
that compiles only the blocks reached narrows it, since that work
tracks code executed, which costs gas.  Charging a cold call by the
size of the code would close it, and is outside these proposals.

The figure above says a naive translator is fast enough to make
"translate as reached, keep nothing" a real option where storage is
dear.  It gives up the JIT's share — the rows of the main tables say
how much — and gains nothing on code that runs once.

Degrees of hotness, levels of optimization and the tuning of caches
are a client's engineering.  Nothing in these proposals needs them,
and none of the measurements here depend on them.
