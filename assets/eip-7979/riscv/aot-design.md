# The AOT translator: the best we can do in linear time

Design note for the rewrite of `aot.py`, 5 December 2026.  The code
comes after this is agreed.

## The ladder

Five execution tiers, two widths, ten cells.  Each row is a machine a
client could run; the last is the ceiling no client runs on-chain.

    interp   bytecode interpreter: the status quo
    ir       register IR, translated once at deploy, then interpreted:
             for clients that will not generate machine code
    jit      what a streaming JIT emits: one pass over the bytecode,
             machine code on the fly, no second look.  This is the
             translator that was `aot.py` until today, renamed `jit.py`.
    aot      what a client does at deploy with time to spare: every
             optimization that is linear in the code.  This note.
    llvm     the same code through an optimizing compiler, unbounded:
             the ceiling

Every translated row is measured as if cached: the count is the
instructions the translated program executes, not the translation.

The JIT and AOT rows emit code from the same facts.  The difference is
what they are allowed to spend: the JIT one pass, because it runs on
the critical path at first call; the AOT as many passes as it likes,
because deploy happens once and is amortized over every execution.

## The rule

Every pass is linear in the size of the code, with any constant.  Every
expansion is bounded by a constant.  Nothing superlinear, ever: a
superlinear pass at deploy is a denial-of-service vector, and the
linear-time guarantee is what makes the tier safe for every client to
run.  Deploy gas is linear in bytes; this translator must be too.

Linearity is argued per pass below.  "One sweep" means one traversal
of the instructions in address order or reverse address order.

## What validation gives us

Validation (EIP-8337; `validator.py`) proves, and `annotate()`
re-derives, for every instruction: its stack offset, constant; its
jump targets, constant; its subroutine, with known inputs, net stack
effect and maximum height.  From these, in one sweep each:

- basic blocks, from the jump targets and the terminators;
- back-edges: every cycle in the control-flow graph contains a jump to
  a lower address, since fall-through and forward jumps only increase
  the address.  So a check at every backward jump is a check in every
  loop;
- the call graph, and by one depth-first search whether it is acyclic;
  if it is, the maximum call depth and the maximum frame height are
  numbers, not runtime quantities;
- leaf subroutines: those that call nothing;
- the size of each subroutine, for the inlining bound.

## The passes

### 1. Virtual stack

The JIT maps stack slot *k* to register *k* and emits a `mv` for every
`DUP` and three for every `SWAP`.  The AOT keeps, within a basic block,
a map from each slot to where its value is: a register, a constant, or
another slot.  `DUP` adds an alias.  `SWAP` renames.  `POP` drops.
`PUSH` records a constant and emits nothing.  An operation reads its
operands wherever they are and writes its result to a free register.

At the end of the block, and before anything that observes the real
layout — a call, a return, a jump to a block with other predecessors —
one parallel-move sequence puts every slot in its canonical register:
slot *k* in register *k*, with one temporary to break cycles.  This
is where the `mv` chains go: most of them to nowhere.

Linear: one sweep per block; the map is bounded by the frame height;
the reconciliation emits at most one move per slot.

### 2. Constants into instructions

A constant operand becomes an immediate where RISC-V has one: `addi`,
`andi`, `ori`, `xori`, `slli`, `srli`, `srai`, `sltiu`.  `MUL` by a
power of two is a shift.  A shift by a constant under 64 needs no
range check; the JIT spends three instructions guarding every shift.
Two constant operands fold at translation.  A constant too large for
an immediate is materialized once per block in a scratch register and
reused.

A small pool of registers per subroutine holds constants that a loop
reuses, so `li` is paid at loop entry and not per iteration.  The pool
is fixed in size; when it is full, constants are materialized as now.

Linear: a lookup per operand.

### 3. Fused compare-and-branch

`LT; JUMPI` is `bltu`.  `GT`, `SLT`, `SGT`, `EQ`, `ISZERO` likewise.
`JUMPI` on a value no compare produced is `bnez`.  A compare whose
result is also used elsewhere is materialized as well.  A constant
condition folds the branch: the taken edge is a `j` or nothing.

Linear: a one-instruction lookahead.

### 4. Gas: charge per block, test where it matters

Each block still charges its cost with one `addi`.  The test moves to
the places a program can loop or leave: backward jumps, calls, and
`RETURN`, `STOP`, `REVERT`, `RETURNSUB`.  Out of gas is all or nothing
within a frame, so nothing observable happens between a charge and the
next test; the run of forward-only blocks between two tests is bounded
by the code size.  A forward-only block pays one instruction instead
of two.

Where a block has a single predecessor and that predecessor falls
through to it, the two charges merge.

Linear: predecessor counts from one sweep; one instruction per block.

### 5. Calls that know they are safe

- If the call graph is acyclic, the maximum call depth and the maximum
  frame height are known at translation.  If they fit, no depth or
  overflow check is emitted anywhere; if not, the checks stay.  (Not
  rejected: the deepest path may never be taken, and validation does
  not prove overflow.)  Every prologue loses the five check
  instructions and the depth counter it maintains, every epilogue the
  decrement.
- A leaf subroutine keeps `ra` in its register: no save, no restore.
  A leaf in an acyclic graph has a prologue of nothing and an epilogue
  of `ret`.
- A caller saves only the slots below the arguments that are live after
  the call.  Liveness: one backward sweep over the whole program in
  reverse address order, with every slot assumed live at a loop header.
  Conservative, and linear.
- Arguments are shifted into the callee's registers as now.  When the
  caller's base matches the callee's, no shift is needed.

### 6. Bounded inlining

A callee of at most K instructions, calling nothing, is inlined at
each site.  Each site grows by at most K, so the program grows by at
most K per call site: linear.  K is a constant of the translator (first
try: 24 instructions).  Subroutines are visited once, callees before
callers, so a subroutine whose calls were all inlined is itself a leaf
and a candidate.  In the call tree kernel `f0` goes into `f1`, `f1`
into `f2`, and `f2` into `run`, if each stays under the bound.  A
callee on a cycle is never inlined; the acyclic test settles that.

### 7. Memory operations inline

`MLOAD64`, `MSTORE64` and `CALLDATALOAD64` emit their bounds check and
their byte-serial copy inline instead of a `call` with register
shuffles around it.  The copy stays byte-serial: the baseline is
RV64IM for every row, and Zisk has no Zbb (there is no `rev8` anywhere
in its emulator).  The README already reports what `rev8` buys the
LLVM row on store and sum (213619: the loads fixed, the stores not);
the AOT can take the same flag so the two stay comparable, and with
unaligned access as well the memory unit would shrink by about two
thirds.

### 8. The 256-bit width

The same passes over limb groups.  Slots live in the frame in memory
as now, so the virtual stack's gain is in copies not made: a `DUP` is
four loads and four stores in the JIT and nothing here.  A constant
that fits one limb is known to fit at translation, and the one-limb
fast paths are chosen then, not tested at run time.  Compares fuse
into the limb ladder's final branch.

## What is deliberately not done

- No register allocation across blocks beyond the canonical layout.
  The JIT rejects a frame deeper than its 21 slot registers; the AOT
  keeps that limit until a program needs more.  Spilling is linear
  and can come later.
- No loop-invariant code motion except constants.
- No inlining beyond the bound, no unrolling, no scheduling.
- No speculation: nothing is guessed about values.  EVM64 already said
  what fits in a register.

Each of these is either superlinear or needs facts the bytecode does
not carry.  They are the ceiling's business.

## What it should buy

Instructions per iteration at 64 bits.  The jit and llvm columns are
today's counts divided by n; the aot column is an estimate from the
passes above.

    kernel          jit    expected aot    llvm
    mul chain        24           ~7         6
    call tree       270          ~10         5     ~45 without inlining
    xorshift         49          ~11        10
    euclid          234          ~90        70
    store and sum   132          ~90        91

Store and sum is the memory unit, and the memory unit is byte-serial
on RV64IM for every row, LLVM included: the AOT can only remove the
call overhead around it.  On the other four kernels the estimate is
within about 1.3x of the ceiling, and within 2x on the call tree.  If
it lands there, the README's argument changes: the leaders do not need
an optimizing compiler to collect most of what validation and EVM64
offer.

## Correctness

Every cell is checked by the harness against a Python oracle at its
width and, at 256 bits, against the pure-Python interpreter.  The AOT
is also checked against the JIT: same program, same input, same
result, on every kernel and every example.  The JIT is kept for this
reason as much as for its row.

## Milestones

1. This note, agreed.
2. `jit.py` is `aot.py` renamed; the harness gains `jit/256` and
   `jit/64` with today's AOT numbers.  No new code.
3. `aot.py` rewritten at 64 bits: passes 1–4 and 7.  Measured.
4. Passes 5 and 6: the call tree.  Measured.
5. The 256-bit width.  Measured.
6. Zisk rows for all ten cells; README tables and prose; the prefix
   table gains the AOT tier.

## Status, 5 December 2026

Milestones 1 to 4 are done; `aot/64` is in the README.  Per
iteration: mul chain 7.1 (estimate ~7, LLVM 6.1), xorshift 11.2
(~11, 10.2), euclid 66 (~90, 70), store and sum 79 (~90, 91), call
tree 10.4 (~10, 5.4).  Where the code differs from the plan above:

- Pass 4 tests gas at backward jumps and frame exits only.  A
  subroutine call needs no test: a cycle of calls is bounded by the
  depth check, and charges cannot wrap before the next test.  The
  harness's `gas` phase checks that the AOT and the JIT charge the
  same total on every program.
- Pass 5 took a form the note did not foresee: matched bases.  A
  subroutine whose call sites all leave its arguments at the same
  register gets that register as its base, so its frame sits above
  the caller's and a call is `jal` and `ret` with nothing saved or
  moved.  Sites that disagree, frames past the register file, and
  cyclic graphs keep the JIT's convention.  Live-only saves were not
  needed: no kernel saves anything.
- Pass 6 inlines at the translator, not the bytecode: the callee's
  blocks are emitted at the site on the caller's virtual stack, so a
  constant argument folds through the body.  Size is counted in
  operations (not stack shuffles), bound 24.
- Falling through `beq x, zero` proves `x` nonzero until it is
  rewritten; a division by it then needs no zero test.  One block's
  worth of fact, linear, and not speculation.
- Not done, and worth a few instructions where it applies: a dead
  slot (a result variable's initial 0) is still materialized at a
  loop header, and `x + 1 + 1 + 1 + 1` is four `addi`s where LLVM
  has one.  Both are refinements of the virtual stack, not passes.

Milestone 5, the 256-bit width, is done (`aot/256`), per iteration
against the JIT and LLVM: mul chain 69 (263, 61), call tree 92 (747,
46), xorshift 80 (386, 67), euclid 411 (1413, 328), store and sum 318
(719, 308).  Pass 8 took more than the note gave it:

- A slot lives in the frame, in one of three register groups (t0-t3,
  a0-a3, s4-s7), or is a constant.  A result stays in its group until
  a group is needed or a block ends; a group loaded from or stored to
  a slot is a clean copy of it, so the slot is not reloaded and the
  copy is dropped for free; a group whose only remaining uses are
  slots the assignment chain pops is overwritten without a store.
- Significant limbs are tracked, not just for constants: a compare
  result is one limb, `i + 1` of a one-limb `i` is two, a product of
  two one-limb factors is two, a shift and a mask follow from their
  inputs.  The chains, the ladders, the loads and the stores skip
  limbs known to be zero.
- Where a result goes is a cost decision: a surviving value must be
  stored first, a clean copy of a surviving slot is lost -- dearer
  when the next instruction reads it (the assignment simulation
  looks one DUP ahead).  Commutative and single-instruction
  operations may take either operand's group.
- The routines (full multiply, variable shifts, memory, calldata)
  take their operands in registers where the JIT took pointers.
- The one-limb constants a loop needs are pooled in s8-s11.

What separates the row from the ceiling is cross-block register
allocation, which LLVM has and the design excludes: a loop's
variables are loaded and stored at the block edges.  The width still
dominates: `aot/64` beats `aot/256` by 4x to 9.7x.

Milestone 6 is done: the prefix table has the AOT tier (the two
encodings translate to the same code, as for the JIT), both tables
and the prose in the README carry all ten cells, and the Zisk rows
reproduce every cell at qemu + 444.  All six milestones are complete.

## Pass 9: a loop's variables in registers, at 256 bits

Milestone 7, proposed 5 December 2026.  Agreed before code, like
the rest.

At 64 bits a slot is a register, so a loop's variables already live
in registers across the loop; nothing to do.  At 256 bits the
canonical layout at a block boundary is the frame in memory, so a
loop loads its variables at the header and stores them at the
latch: 20 of the mul chain's 69 instructions an iteration, about a
quarter of xorshift's and the call tree's, and the inner-loop
traffic in euclid.  This pass gives a loop's variables a register
group for the loop's extent.

### The loop

A backward jump at `l` to `h` spans the loop `[h, l]`.  Its
variables are the slots below the header's height that the body
reads or writes -- known statically, since every instruction's
offset is known: `DUP n` at offset `o` reads slot `o - n`, `SWAP n`
touches `o - 1` and `o - 1 - n`.  One sweep counts the uses of each
such slot in the body; the slots are ranked by count.  An
instruction inside several nested loops is counted for each of
them, up to a constant nesting depth (first try: 4), which keeps the
sweep linear.

A loop qualifies when its only entry is the fall-through into `h`,
which is what the Yul compiler emits; a loop entered by a jump from
outside is left alone.

### Homes

The canonical layout becomes a function of the slot: a pinned slot's
home is its group, every other slot's is its frame slot.  Everything
in the translator that asks "where is slot k" asks this function;
the virtual stack, the chains, the eviction and the cost rule are
unchanged, with three additions:

- a pinned group is never free: not evicted, not grabbed, not a
  cycle temporary, never a clean copy of memory (its memory is stale
  while the loop runs);
- a result goes into a pinned group only when the assignment chain
  puts it in that group's slot and nothing surviving refers to the
  old value -- `i := add(i, 1)` computes in place; `add(i, 1)` used
  as a temporary while `i` lives on goes to a free group, which the
  chains allow, since their result may sit apart from both operands;
- a routine that writes its result to the frame writes it there as
  now; the slot's value is simply in memory until the next
  reconcile moves it home.

### Groups

Five groups: `t0-t3`, `a0-a3`, `a4-a7`, `s4-s7`, `s8-s11`; the
constant pool in `s8-s11` goes, it was worth two percent.  `t0-t3`
and `a0-a3` stay temporaries, since the routines take their operands
and leave their results there.  `s4-s7` and `s8-s11` are always
pinnable; `a4-a7` when the loop calls no routine that uses it (the
memory unit's byte temporary, the full multiply's second factor).
So a loop pins two or three variables; the kernels' hot loops have
two or three.  A loop with more variables than groups pins the most
used and the rest stay in memory, correct and still linear.

Which groups a loop gets is decided when its header is emitted, from
the groups not pinned by an enclosing loop: a stack of active pins,
so nesting works and so does a loop inside an inlined body, whatever
loops surround the site.  Which slots are pinned was decided in the
sweep.

### Edges

- Entry: the preamble's reconcile before the header targets the
  header's layout, which now has the pinned slots in their groups.
  No new code; the loads are the reconcile.
- Back-edge: both sides have the pinned layout.  Nothing.
- Exit by the header's `JUMPI`: the taken side goes through a stub
  that stores the pinned groups to their slots and jumps on.  Paid
  once per loop, not per iteration.
- Exit by `break`: the stores, then the jump.  Exit by falling out
  of a latch `JUMPI`: the stores on the fall-through side.
- `RETURNSUB` inside the loop: the stores, then the frame layout the
  caller expects.  `RETURN`, `STOP`, `REVERT`: nothing; the frame
  ends.
- A call inside the loop: the callee uses the same registers, so the
  pinned groups are stored before `jal` and reloaded after; the
  callee's frame starts above them.  A loop around a call still
  saves the loads and stores of everything between calls.

### What it should buy

From the loops as they stand, instructions per iteration:

    kernel          aot/256 now    expected    llvm/256
    mul chain            69          ~50          61
    call tree            92          ~70          46
    xorshift             80          ~65          67
    euclid              411         ~300         328
    store and sum       318         ~310         308

The deployable 256-bit tier at or below the optimizer on four
kernels of five.  The call tree keeps the reassociation gap.

### Not done

Widths across iterations: a counter's width grows every iteration,
so the fixpoint is "unknown"; a compare result stays one limb, but
no kernel carries one around a loop.  Pinning across subroutine
calls without the save: the callee would have to know.  Both are
the ceiling's business still.

### Milestones

7a. This section, agreed.
7b. The pass at 256 bits, the examples, the gas check, the counts.
7c. The README rows and prose; the Zisk rows; the prefix table.

### Status, 5 December 2026

Done.  Per iteration, `aot/256` against the JIT and LLVM: mul chain
55 (263, 61), call tree 77 (747, 46), xorshift 61 (386, 67), euclid
329 (1413, 328), store and sum 289 (719, 308).  Under the optimizer
on three, level on euclid, 1.7x on the call tree.  What differed
from the plan above:

- Nesting through inlining: euclid's inner loop lies inside the outer
  only because `gcd` is inlined into `gcds`' loop, which the address
  sweep cannot see; the loop tree takes an inlined call site's loops
  as children of the loop around the site, and the reservation for
  inner loops is computed children-first over that tree.  Without
  it the outer loop took both always-pinnable groups and the inner
  loop, the hot one, had one group for two variables.
- A `MUL` whose factor is a pushed one-limb constant is the inline
  product, not the routine, so such a loop may still pin `a4-a7`;
  the mul chain's `n` lives there.
- A result the assignment chain puts in a pinned slot is computed
  straight into that group, whichever operand's group it would
  otherwise take.
- One latent bug surfaced at both widths while placing the loop
  entries, in code older than this pass: a call whose return point
  is itself a jump target reset the layout without writing the
  constants the call had left virtual.  Fixed in the shared block
  driver; the harness now carries six loop-shaped programs of its
  own beside test_translator's eight, all checked at every cell.

The register budget held: no kernel's loop wanted more than three.

## Status, 9 December 2026: exact gas and limits

The rest of the harness charges memory expansion, prices `STOP`,
`RETURN` and `REVERT` at nothing, and stops exactly where the EVM
does at either limit; the AOT now does the same.

- Memory: each access whose end may lie past the words in use (kept
  in `tp`) tests that in one compare and, when memory grows, calls
  `__grow` out of line: 3 gas a word and the growth of the square
  over 512, tested at once, since the charge depends on an operand.
- Gas: `gas_exact.py` replaces the harness's `gas` phase.  Every
  cell, the AOT among them, completes with exactly the gas
  `run7979.py` says a program uses and traps with one less.
- The stack: where the checks stay (a cycle in the call graph, or a
  deepest path that does not fit), each basic block tests on entry
  whether it fits, as the JIT's careful copy does; a block entered is
  a block completed, so that is exactly the EVM's test of every push.
- The return stack: the deepest chain counts inlined calls too, and
  where the checks stay an inlined body tests the depth its call
  would have reached.  `limits_test.py` checks both limits at every
  cell.
- A bug, older than this note: at 256 bits a subroutine that calls
  nothing kept `ra` unsaved even when its code called a memory or
  arithmetic routine, which overwrote `ra`; any acyclic chain of eight
  or more subroutines touching memory looped forever.  `translate`
  now notes which subroutines call a routine and, if any was taken
  for a leaf, translates again with `ra` saved there.

Store and sum pays most for memory: 100 instructions an iteration at
64 bits (151 for the JIT, 115 for LLVM) and 310 at 256 (738, 330).

## Status, 10 December 2026: entering a subroutine without a call

A jump or a fall into a `CALLDEST` enters a subroutine with no return
address (`jit.py`, `annotate` and `enter`).  The translator now takes
them.

- Subroutines joined by such an entry with nothing left beneath the
  arguments share one frame, and are a *group* for passes 5 and 6: one
  register base, one way of keeping `ra`, one place in the call graph.
  Entering is a jump to the label after the prologue.  An entry that
  leaves items beneath counts as a call that moves the frame up.
- A subroutine that is entered so, or enters another, is not inlined.
- A backward jump to a `CALLDEST` is not a loop for passes 2 and 9: at
  256 bits a loop made of jumps between subroutines keeps none of its
  variables in groups.  That is the state machine kernel's 1.5x behind
  the optimizer.
- The gas test at a backward jump covers these jumps: around any cycle
  of them one is backward.

Two bugs, older than this note, surfaced on the way and are fixed.
Pass 4 charged the block after a call in the block before it, though
a callee that halts never reaches it: such a program ran out of gas
with exactly the gas it needed.  And an inlined subroutine whose one
`RETURNSUB` was not its last instruction fell from its return into the
code after it: with a halting block there, it halted.

Where the limits are not decided at translation the AOT now does as
`jit.py` does, and emits such a subroutine twice: once with one test
of the stack where it is entered, against its deepest path, and once,
for an entry that fails that test, with a test in every block.  On
fibonacci that is 30 instructions a call where a test in every block
made it 34; the streaming translator's 28 is still ahead, since with
a cycle in the call graph this translator saves every register across
a call.

