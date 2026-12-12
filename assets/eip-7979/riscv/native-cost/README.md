# The native cost of translation

A C port of the naive 64-bit translator (`Translate64` in `../jit.py`),
kept for one purpose: measuring what translation costs natively.  The
tables elsewhere in this directory count what compiled code costs to
run.  This counts what it costs to make.

    python3 measure.py

`measure.py` first establishes correctness: `naive64` must emit, byte
for byte, the assembly `jit.py` emits, on the kernels, the examples,
the programs of `enter_test.py` and three large programs, 35 in all.
Then it times `naive64` on the large programs.  Then, where the RISC-V
toolchain is present, it assembles what each 64-bit compiler emits for
a 9 KB program and reports the machine code per byte of EVM code.

## Results

Measured on one 2.6 GHz Intel core (Core i7-9750H, gcc 11 -O2), in
December 2026:

    naive translation, 64-bit        60 to 70 ns per byte of EVM code

    machine code per byte of EVM code
      naive/64     7.7
      jit/64       5.2
      aot/64       2.2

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
`jit.annotate`), so the walk that computes them is counted as
validation, not here.  And it is the 64-bit translator alone: the
256-bit templates are longer.

On the sizes: the naive compiler's output is the bulkiest because it
emits every subroutine twice, the second copy testing the stack block
by block.  The ahead-of-time compiler's output is about twice the
size of the bytecode.

## What this bears on

Three schemes for a client, in order of simplicity.  Each needs one
compiler, and the line between interpreting and compiling is drawn by
validation, not by a heuristic: only validated code can be compiled.

1. Interpret everything.
2. Interpret what is not validated, and compile the rest ahead of
   time, at deploy.
3. Interpret to start, and compile validated code just in time.

Every row of the tables charges exactly the gas the EVM would, and
stops where the EVM would at either limit (`../gas_exact.py`,
`../limits_test.py`), so nothing observable depends on which scheme a
client runs, or on when it moves code from one to another.

Ahead of time is the simplest of the two that compile.  The compile
happens once, at deploy, where gas already scales with the size of
the code: the figure above adds about a ninth to the worst case the
validation charge covers.  Nothing is ever evicted.  The cost is
storage, about twice the bytecode.

Just in time needs one decision more: what to do with compiled code.
Keep nothing, and the compile is paid on every run.  Keep everything,
and it is ahead of time in slow motion, except that code never used
is never compiled.  Anything between is a cache, and a cache needs a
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
dear.  It gives up the optimizer's share — the rows of the main
tables say how much — and gains nothing on code that runs once.

Degrees of hotness, levels of optimization and the tuning of caches
are a client's engineering.  Nothing in these proposals needs them,
and none of the measurements here depend on them.
