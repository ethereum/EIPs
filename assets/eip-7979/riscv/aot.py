"""Linear-time optimizing translation of validated EVM code to RISC-V:
the AOT tier, at both widths.

Same input and the same recovered facts as jit.py -- every destination
a constant, every instruction at one static stack offset, every
subroutine with known inputs and net effect, gas per basic block --
spent with more passes.  Every pass is linear in the code and every
expansion is bounded by a constant: what a client can afford at
deploy.  aot-design.md says why each pass is there; this file says
what it does.

The passes, as they show in the output:

  1. Virtual stack.  Within a basic block a stack slot is a register
     (a frame slot at 256 bits), a constant, or another slot.  PUSH,
     DUP, SWAP and POP emit nothing; an operation reads its operands
     where they are.  Where the real layout must hold -- a jump
     target, a call, a return -- one parallel move puts slot k in
     place k.  An assignment (`SWAPn POP` pairs right after the
     operation) computes straight into the assigned slot's register.
  2. Constants into instructions: addi, andi, ori, xori, slti(u), the
     immediate shifts, shifts for multiplication and division by a
     power of two; constant operands fold at translation; a constant
     divisor needs no zero test; a constant shift no range test.  At
     64 bits a constant a loop needs in a register -- a multiplier, a
     branch operand, the memory base and limit -- is loaded once at
     subroutine entry into a register above every frame (a pool of
     at most POOL per subroutine), and again after each call, since
     the callee's pool uses the same registers.
  3. A compare whose result goes straight to JUMPI (through any
     number of ISZEROs) is one branch instruction -- at 256 bits, the
     limb ladder branching straight to the target.
  4. Gas is charged once per block and, when every predecessor of a
     block must enter it, charged in those predecessors instead.  It
     is tested only where gas could matter: at every backward jump,
     and at RETURN, STOP and REVERT.  A subroutine call needs no test:
     a cycle of calls is bounded by the depth check, and charges
     cannot wrap before the next test.
  5. Calls that know they are safe.  When the call graph is acyclic
     (one depth-first search) the deepest call chain and the highest
     frame base are numbers; when they fit, no prologue checks depth
     or height and no register tracks them.  A subroutine that calls
     nothing keeps ra where the call put it: no save, no restore.
     At 64 bits a subroutine whose call sites all leave its arguments
     at the same register gets that register as its base: its frame
     sits above the caller's, the arguments are already in place, the
     results come back in place, nothing is saved -- the call is jal
     and ret.  A subroutine whose sites disagree, or whose frame would
     run past the register file, keeps jit.py's convention: arguments
     shift down to register 0 and the caller saves what the callee
     will clobber (every register below its own frame, and its own
     slots that live in registers; constants are not saved).  So does
     everything when the call graph has a cycle.  At 256 bits the
     frame pointer moves up by k slots, as in jit.py, and nothing is
     ever saved.
  6. Bounded inlining.  A subroutine that returns, whose calls are
     all inlined (so after expansion it calls nothing) and whose
     expanded size is at most INLINE operations is translated in
     place at every call site, on the caller's virtual stack: its
     result variable and its stack shuffles vanish like the caller's
     own, and a constant argument folds straight through it.  Gas
     stays charged per original block, so the accounting is the
     JIT's to the unit.  Decided callees first, in one pass over the
     call graph; each site grows by at most the bound.
  7. At 64 bits MLOAD64 and MSTORE64 emit their bounds check and
     byte-serial copy inline; division by a variable keeps its zero
     test on a branch whose rare side is out of line -- unless the
     block was entered by falling through a branch on that register
     being zero, which proves it is not.
  8. The 256-bit width.  A slot lives in the frame in memory, as in
     jit.py, or in one of three register groups (t0-t3, a0-a3, s4-s7)
     that hold the values most recently produced, or is a constant; a
     value goes
     to memory only when a group is needed for another value, or at
     a block boundary.  So a DUP or SWAP, four loads and four stores
     in jit.py, costs nothing, and an operand produced by the previous
     operation is already in registers.  The number of significant
     limbs of a value is tracked when it is known -- a constant, a
     compare result, the width of a sum, a product, a shift, a mask
     -- and the arithmetic, the compares, the loads and the stores
     skip the limbs known to be zero.  A group loaded from or stored
     to a frame slot is a clean copy of it until either changes, so
     the slot is not loaded again and the copy is dropped for free;
     a group whose only remaining uses are slots the assignment chain
     is about to pop is overwritten without a store.  A one-limb
     constant multiplier makes a 256x64 product inline; two one-limb
     factors, one mul and one mulhu; a one-limb divisor and dividend,
     one divu with no runtime width test.  A constant shift is
     inline.  Everything else is jit.py's routine, called with its
     operands in registers.
  9. A loop's variables in groups, at 256 bits.  A backward jump
     spans a loop; the slots below its header that the body reads or
     writes, ranked by use, get a group each for the loop's extent --
     two or three of the five, inner loops served first, a4-a7 only
     when the loop calls no routine that uses it.  The canonical
     layout becomes a function of the slot: a pinned slot's home is
     its group, every other slot's its frame slot.  The reconcile that
     enters the loop loads them; the paths that leave it store them
     (a stub on a conditional exit, inline on an unconditional one or
     a return); a call inside the loop saves and reloads them.  A
     pinned group is never free, and a result goes into one only when
     the assignment chain puts it in that group's slot.

Not here: live-only saves, and the refinements the design note's
status section lists.  Subset and placeholder opcodes as in jit.py;
raises on the rest.
"""
import copy
import heapq

from jit import (annotate, block_gas, block_need, size_of, INFO, TWIN_OF, GAS_LIMIT,
                 REGS64, Translator, JUMP, JUMPI, JUMPDEST, CALLSUB,
                 CALLDEST, RETURNSUB, PUSH0, PUSH32, STOP, RETURN, REVERT)

MASK64 = (1 << 64) - 1
MASK256 = (1 << 256) - 1
MEM_MAX = (1 << 20) - 32
CMP = {0x10: "bltu", 0x11: "bltu", 0x12: "blt", 0x13: "blt", 0x14: "beq"}
SWAPPED = (0x11, 0x13)           # GT and SGT: b < a
INVERT = {"bltu": "bgeu", "bgeu": "bltu", "blt": "bge", "bge": "blt",
          "beq": "bne", "bne": "beq"}
POOL = 4                         # pooled constants per subroutine, at most
INLINE = 24                      # operations an inlined subroutine may hold
SHUFFLE = set(range(PUSH0, PUSH32 + 1)) | set(range(0x80, 0xA0)) | \
    {0x50, JUMPDEST, CALLDEST, RETURNSUB}
MEM = "MEM"                      # the memory base, as a pool value
# scratch at 64 bits: t4 and t5 hold materialized constants and
# addresses for one instruction; t6 breaks parallel-move cycles and
# holds limits.  At 256 bits t4-t6 are the chains' carries and temps.
COND = object()                  # a slot whose value is a pending branch
RES = object()                   # the result being placed, in a simulation


def s64(v):
    v &= MASK64
    return v - (1 << 64) if v >> 63 else v


def fits12(v):
    return -2048 <= v <= 2047


def log2(v):
    return v.bit_length() - 1 if v > 0 and v & (v - 1) == 0 else None


def fold(base, a, b, bits):
    """Constant folding at the given width; a is the top operand."""
    mask = (1 << bits) - 1

    def signed(v):
        return v - (1 << bits) if v >> (bits - 1) else v
    a &= mask
    if base == 0x15:
        return int(a == 0)
    if base == 0x19:
        return a ^ mask
    b &= mask
    if base == 0x01:
        return (a + b) & mask
    if base == 0x02:
        return (a * b) & mask
    if base == 0x03:
        return (a - b) & mask
    if base == 0x04:
        return a // b if b else 0
    if base == 0x06:
        return a % b if b else 0
    if base == 0x10:
        return int(a < b)
    if base == 0x11:
        return int(a > b)
    if base == 0x12:
        return int(signed(a) < signed(b))
    if base == 0x13:
        return int(signed(a) > signed(b))
    if base == 0x14:
        return int(a == b)
    if base == 0x16:
        return a & b
    if base == 0x17:
        return a | b
    if base == 0x18:
        return a ^ b
    if base == 0x1B:
        return (b << a) & mask if a < bits else 0
    if base == 0x1C:
        return b >> a if a < bits else 0
    raise NotImplementedError(f"fold {base:#x}")


class Aot(Translator):
    """What both widths share: the analysis and the emission drivers.
    The slot model -- where a value lives, how operations read and
    write it -- is the subclass's."""
    BITS = 64
    MASK = MASK64
    GASREG = "s2"
    ISZERO = 0xC0 + 0x15             # the opcode that reads as ISZERO
    CDLOAD = 0xE0                    # and the one that reads calldata
    POOL_REGS = ()

    def __init__(self, code):
        super().__init__(code)
        self.vs = []                 # the virtual stack: slot -> location
        self.cond = None             # the pending branch of a COND slot
        self.stubs = []              # out-of-line rare paths
        self.hold = []               # locations an operation is reading
        self.next_read = None        # what the next instruction DUPs
        self.target = None           # the slot the result is assigned to
        self.reset_facts()
        self.analyze()

    def reset_facts(self):
        self.nonzero = set()

    # ------------------------------------------------------------------
    # the analysis, from the facts jit.py recovers
    # ------------------------------------------------------------------

    def analyze(self):
        code, n = self.code, self.n
        pcs = sorted(n.offset)
        leaders = self.gas                       # every block leader
        blocks = []
        for pc in pcs:
            if pc in leaders:
                blocks.append((pc, []))
            blocks[-1][1].append(pc)
        self.blocks = blocks
        self.block_of = {pc: ld for ld, bpcs in blocks for pc in bpcs}
        self.blocks_of = {}                       # subroutine -> its blocks
        for ld, bpcs in blocks:
            self.blocks_of.setdefault(n.entry[ld], []).append((ld, bpcs))
        after = {ld: (blocks[i + 1][0] if i + 1 < len(blocks) else None)
                 for i, (ld, _) in enumerate(blocks)}
        self.after = after
        succ = {}
        for ld, bpcs in blocks:
            op = code[bpcs[-1]]
            if op == JUMP:
                succ[ld] = {self.branch_dest(bpcs[-1])}
            elif op == JUMPI:
                succ[ld] = {self.branch_dest(bpcs[-1]), after[ld]} - {None}
            elif op in (RETURNSUB, RETURN, REVERT, STOP):
                succ[ld] = set()
            else:                                # CALLSUB returns; or falls
                succ[ld] = {after[ld]} - {None}
        preds = {ld: [] for ld, _ in blocks}
        for ld in succ:
            for s in succ[ld]:
                preds[s].append(ld)
        self.succ, self.preds = succ, preds

        # pass 3: does an instruction's value go straight to a JUMPI,
        # through ISZEROs only?  One backward sweep.
        feeds = {}
        for pc in reversed(pcs):
            q = pc + size_of(code, pc)
            if q in n.folded and q not in leaders and \
                    code[q + size_of(code, q)] == JUMPI:
                feeds[pc] = True
            elif q in n.offset and q not in leaders and \
                    code[q] == self.ISZERO:
                feeds[pc] = feeds[q]
            else:
                feeds[pc] = False
        self.feeds = feeds

        # pass 2: constants a loop needs in a register, per subroutine.
        # An instruction is in a loop when some backward jump spans it:
        # a difference array over the code, one sweep.
        span = {}
        for ld, bpcs in blocks:
            last = bpcs[-1]
            if code[last] in (JUMP, JUMPI):
                d = self.branch_dest(last)
                if d < last and code[d] != CALLDEST:
                    span[d] = span.get(d, 0) + 1
                    span[last + 1] = span.get(last + 1, 0) - 1
        wants, depth = {}, 0                      # entry -> value -> uses
        for pc in pcs:
            depth += span.get(pc, 0)
            if depth:
                self.loop_want(wants.setdefault(n.entry[pc], {}), pc)
        self.wants = wants

        # passes 5 and 6: the call graph.  sites: caller -> [(callee,
        # k)], k the caller's slots below the arguments.  One
        # depth-first search gives a postorder (callees first) and
        # whether there is a cycle.
        sites = {e: [] for e in n.inputs}
        for pc, dest in n.callsite.items():
            k = self.base(pc) + n.offset[pc] - 1 - n.inputs[dest]
            sites[n.entry[pc]].append((dest, k))
        # A jump or a fall into a CALLDEST enters a subroutine without
        # a call (jit.py, annotate).  With nothing of the frame left
        # beneath the arguments the two subroutines share one frame:
        # they are one group, with one register base and one way of
        # keeping ra, and entering is a jump.  With k items beneath it
        # is, for these analyses, a call that moves the frame up by k.
        group = {e: e for e in n.inputs}          # entry -> its group's

        def find(e):
            while group[e] != e:
                group[e] = group[group[e]]
                e = group[e]
            return e
        moves = {e: [] for e in n.inputs}         # entries, k beneath
        self.entered, self.enters = set(), set()
        for (src, dest), off in n.enter.items():
            e = None if src is None else n.entry[src]
            k = n.inputs[e] + off - n.inputs[dest]
            self.entered.add(dest)
            self.enters.add(e)
            if k:
                moves[e].append((dest, k))
            else:
                group[find(e)] = find(dest)
        self.group = {e: find(e) for e in n.inputs}
        members = {}
        for e in n.inputs:
            members.setdefault(self.group[e], []).append(e)
        self.members = members

        def edges(g, which):                      # a group's, to groups
            return [(self.group[d], k) for e in members[g]
                    for d, k in which[e] + moves[e]]
        gorder, state = [], {}                    # 1 open, 2 done
        self.acyclic = True
        for root in members:
            if root in state:
                continue
            stack = [(root, iter(edges(root, sites)))]
            state[root] = 1
            while stack:
                g, it = stack[-1]
                for callee, _ in it:
                    if state.get(callee) == 1:
                        self.acyclic = False
                    elif callee not in state:
                        state[callee] = 1
                        stack.append((callee, iter(edges(callee, sites))))
                        break
                else:
                    state[g] = 2
                    gorder.append(g)
                    stack.pop()
        order = [e for g in gorder for e in members[g]]

        # pass 6: inlining, callees first.  ops: operations after
        # expansion; height: frame slots after expansion; cdl: reads
        # calldata (a routine call that clobbers ra); rets: RETURNSUBs
        # (`leave` makes more than one)
        ops = {e: 0 for e in n.inputs}
        cdl = {e: False for e in n.inputs}
        rets = {e: 0 for e in n.inputs}
        height = {e: n.inputs[e] + n.maxh[e] for e in n.inputs}
        for pc in pcs:
            e, op = n.entry[pc], code[pc]
            if op not in SHUFFLE and op != CALLSUB and pc not in n.folded:
                ops[e] += 1
            cdl[e] |= op == self.CDLOAD
            rets[e] += op == RETURNSUB
        self.rets = rets
        # an inlined body's returns meet at one label unless there is
        # one, and it is the body's last instruction
        self.joined = {e: rets[e] > 1 or
                       code[self.blocks_of[e][-1][1][-1]] != RETURNSUB
                       for e in self.blocks_of if e is not None}
        self.inlined = set()
        if self.acyclic:
            for e in order:
                if e is None or n.net.get(e) is None:
                    continue
                if e in self.entered or e in self.enters:
                    continue                      # it is not only called
                if all(d in self.inlined for d, _ in sites[e]):
                    size = ops[e] + sum(ops[d] for d, _ in sites[e])
                    if size <= INLINE:
                        ops[e] = size
                        self.inlined.add(e)
        for e in order:                           # what an inlined body
            for d, k in sites[e]:                 # brings its caller
                if d in self.inlined:
                    cdl[e] |= cdl[d]
                    height[e] = max(height[e], k + height[d])
                    w = wants.setdefault(e, {})
                    for v, c in wants.get(d, {}).items():
                        w[v] = w.get(v, 0) + c
        self.height = height

        # pass 9: loops.  A backward jump at l to h spans [h, l]; a loop
        # qualifies when nothing jumps into it from outside and loops
        # nest or are disjoint.  Its variables are the slots below the
        # header's height the body reads or writes, ranked by use; an
        # instruction inside nested loops counts for each, to a depth
        # bound.  A loop that calls a routine clobbering a4-a7 -- the
        # memory unit, calldata, the full multiply -- cannot pin there.
        ends = {}
        for ld, bpcs in blocks:
            last = bpcs[-1]
            if code[last] in (JUMP, JUMPI):
                d = self.branch_dest(last)
                if d < last and code[d] != CALLDEST:
                    ends[d] = max(ends.get(d, d), last)
        bad = set()
        for ld, bpcs in blocks:
            last = bpcs[-1]
            if code[last] in (JUMP, JUMPI):
                d = self.branch_dest(last)
                for h, l in ends.items():
                    if h <= d <= l and not h <= last <= l:
                        bad.add(h)
        def narrow_mul(pc):
            """A MUL with a pushed one-limb constant factor (through any
            DUPs and SWAPs) is inline; the routine needs a4-a7."""
            q = pc - 1
            while q in n.offset and 0x80 <= code[q] <= 0x9F:
                q -= 1
            return q in n.offset and PUSH0 <= code[q] <= PUSH32 and \
                n.const[q] < (1 << 64)
        clobbers = {pc for pc in pcs if code[pc] in (0x35, 0x51, 0x52) or
                    (code[pc] == 0x02 and not narrow_mul(pc))}
        clob = {e: False for e in n.inputs}       # uses a4-a7, expanded
        for pc in clobbers:
            clob[n.entry[pc]] = True
        for e in order:
            for d, _ in sites[e]:
                if d in self.inlined:
                    clob[e] |= clob[d]
        uses, cok, active, inner = {}, {}, [], {}
        roots = {}                                # subroutine -> its
        for pc in pcs:                            # outermost loops
            if pc in ends and pc not in bad:
                if active and ends[pc] > active[-1][1]:   # overlap
                    bad.add(pc)
                    bad.add(active[-1][0])
                else:
                    if active:
                        inner.setdefault(active[-1][0], []).append(pc)
                    else:
                        roots.setdefault(n.entry[pc], []).append(pc)
                    active.append((pc, ends[pc]))
                    uses[pc], cok[pc] = {}, True
            if code[pc] == CALLSUB and n.callsite[pc] in self.inlined and \
                    active:                       # its loops nest here
                inner.setdefault(active[-1][0], []).extend(
                    roots.get(n.callsite[pc], []))
            op, at = code[pc], self.base(pc) + n.offset[pc]
            touched = []
            if 0x80 <= op <= 0x8F:
                touched = [at - (op - 0x7F)]
            elif 0x90 <= op <= 0x9F:
                touched = [at - 1, at - 1 - (op - 0x8F)]
            for h, l in active[-4:]:
                if h in bad:
                    continue
                top = self.base(h) + n.offset[h]
                for sl in touched:
                    if sl < top:
                        uses[h][sl] = uses[h].get(sl, 0) + 1
                if pc in clobbers or \
                        (op == CALLSUB and n.callsite[pc] in self.inlined
                         and clob[n.callsite[pc]]):
                    cok[h] = False
            while active and active[-1][1] <= pc:
                h, l = active.pop()
                if l < pc:                        # ended under another
                    bad.add(h)
        self.loops = {h: (l, heapq.nlargest(3, uses[h], key=uses[h].get),
                          cok[h])
                      for h, l in ends.items()
                      if h not in bad and h in uses and uses[h]}
        # what the loops inside a loop will want of the groups it could
        # take: reserved when it is entered.  Inner loops first, over
        # the nesting, which inlining makes a DAG; each loop once.
        self.reserve = {}

        def reserve(h):
            if h in self.reserve:
                return self.reserve[h]
            want = 0
            for h2 in inner.get(h, []):
                if h2 in self.loops:
                    w = len(self.loops[h2][1]) + reserve(h2)
                    if self.loops[h2][2] and not self.loops[h][2]:
                        w -= 1                    # a4-a7 is theirs alone
                    want = max(want, w)
            self.reserve[h] = want
            return want
        for h in self.loops:
            reserve(h)

        # pass 4: a block every predecessor must enter is charged in
        # those predecessors.  A block is sunk before the blocks it
        # sinks into (reverse postorder over those edges), so a moved
        # charge moves on; subroutines callees first, so an inlined
        # body's entry charge reaches its call's block before that
        # block is sunk.
        charge = dict(self.gas)
        at = {}                                   # callee -> its sites
        for pc, d in n.callsite.items():
            at.setdefault(d, []).append(pc)
        # A block that ends in a call must enter the block after it
        # only if the callee cannot halt: by STOP, RETURN or REVERT, by
        # running off the end, or by going on to a subroutine that
        # does not return or can halt.  (Out of gas takes everything,
        # whatever was charged.)
        halts = {e: False for e in n.inputs}
        for ld, bpcs in blocks:
            op = code[bpcs[-1]]
            if op in (STOP, RETURN, REVERT) or (
                    after[ld] is None and
                    op not in (JUMP, RETURNSUB)):
                halts[n.entry[ld]] = True
        for (src, dest), _ in n.enter.items():
            if src is not None and n.net.get(dest) is None:
                halts[n.entry[src]] = True
        goes = {e: [d for d, _ in sites[e] + moves[e]] for e in n.inputs}
        for (src, dest), _ in n.enter.items():
            if src is not None:
                goes[n.entry[src]].append(dest)
        changed = True
        while changed:
            changed = False
            for e in n.inputs:
                if not halts[e] and any(halts[d] for d in goes[e]):
                    halts[e] = changed = True
        ends_in = {ld: bpcs[-1] for ld, bpcs in blocks}

        def must(p, ld):                          # p entered: ld is too
            last = ends_in[p]
            return succ[p] == {ld} and not (
                code[last] == CALLSUB and halts[n.callsite[last]])
        for e in order:
            into = {ld: (preds[ld] if ld and code[ld] != CALLDEST and
                         preds[ld] and all(must(p, ld)
                                           for p in preds[ld]) else [])
                    for ld, _ in self.blocks_of.get(e, ())}
            post, seen = [], set()
            for root in into:
                if root in seen:
                    continue
                seen.add(root)
                stack = [(root, iter(into[root]))]
                while stack:
                    ld, it = stack[-1]
                    for p in it:
                        if p not in seen:
                            seen.add(p)
                            stack.append((p, iter(into[p])))
                            break
                    else:
                        post.append(ld)
                        stack.pop()
            for ld in reversed(post):
                for p in into[ld]:
                    charge[p] += charge[ld]
                if into[ld]:
                    charge[ld] = 0
            if e in self.inlined:
                for pc in at[e]:
                    charge[self.block_of[pc]] += charge[e]
                charge[e] = 0
        self.charge = charge

        # pass 5: calls that are not inlined.  Leaves need no ra save.
        # If the graph is acyclic, the longest chain and the highest
        # frame base are static.
        chain = {}                                # calls deep, inlined too
        if self.acyclic:
            for g in gorder:
                chain[g] = max((chain[c] + 1 for c, _ in edges(g, sites)),
                               default=0)
        sites = {e: [(d, k) for d, k in sites[e] if d not in self.inlined]
                 for e in n.inputs}
        self.sites = sites
        self.moves = moves
        self.order = order
        self.gorder = gorder
        # a group keeps ra where the call put it if nothing in it calls
        self.leaf = {e for g in members for e in members[g]
                     if not any(sites[m] or cdl[m] or
                                [d for d, _ in moves[m]
                                 if n.net.get(d) is not None]
                                for m in members[g])}
        self.checks = True
        if self.acyclic:
            top = {g: 0 for g in members}         # highest base at entry
            for g in reversed(gorder):
                for c, k in edges(g, sites):
                    top[c] = max(top[c], top[g] + k)
            self.checks = chain[self.group[None]] > 1024 or any(
                top[self.group[e]] + height[e] > 1024 for e in n.inputs)
        self.base_of = {e: 0 for e in n.inputs}
        self.assign_bases()
        self.lo = 0                               # this subroutine's base
        self.koff = 0                             # caller slots below an
        self.suffix = ""                          # inlined body; its labels
        self.body_end = None                      # its last instruction
        self.copies = 0
        self.nest = 0                             # inlined calls open
        self.need = block_need(code, n)
        self.pool = {}
        self.pool_regs = ()

    def loop_want(self, wants, pc):
        """Record a constant the loop around pc needs in a register."""

    def enter_loop(self, h):
        """The block falling into h is ending: pin h's loop (256 bits)."""

    def leave_loops(self, pc):
        """Loops ending at pc are over."""

    def exit_loops(self, dest):
        """A jump to dest leaves loops: store what they pinned."""

    def return_layout(self):
        """The layout a RETURNSUB needs: by default the canonical one."""
        return None

    def assign_bases(self):
        """Register bases for subroutines (64 bits only)."""

    def feeds_branch(self, pc):
        """Does the value this instruction produces go straight to a
        JUMPI, through ISZEROs only, within the block?"""
        return self.feeds[pc]

    # ------------------------------------------------------------------
    # emission drivers
    # ------------------------------------------------------------------

    def e(self, *lines):
        if any(l.startswith("call ") for l in lines):
            self.ra_users.add(self.cur)          # a routine was called
        super().e(*lines)

    def translate(self):
        """A subroutine that calls nothing keeps ra -- unless its code
        turns out to call a runtime routine, which is known only once
        it is emitted.  Then it is emitted again, saving ra."""
        self.ra_users, self.cur, self.careful = set(), None, False
        asm = self.emit()
        wrong = self.leaf & self.ra_users
        if wrong:
            again = type(self)(self.code)
            again.leaf -= {e for w in wrong
                           for e in again.members[again.group[w]]}
            again.ra_users, again.cur, again.careful = set(), None, False
            asm = again.emit()
            assert not again.leaf & again.ra_users
        return asm

    def emit(self):
        code, n = self.code, self.n
        self.e(".text", ".globl evm_entry")
        self.label("evm_entry")
        self.prelude()
        if (None, 0) in n.enter:                 # the code begins in a
            self.e("j J0")                       # subroutine: not by a call
        pools = {}
        for e, w in self.wants.items():
            best = heapq.nlargest(len(self.pool_regs), w, key=w.get)
            pools[e] = list(zip(best, self.pool_regs))
        # Where the two limits are not decided here, a subroutine is
        # emitted twice, as in jit.py: once with one test of the stack
        # where it is entered, against its deepest path, and once,
        # for an entry that fails that test, with a test in every
        # block.  The path taken may need less than the deepest.
        for careful in (False, True) if self.checks else (False,):
            self.careful = careful
            for ld, pcs in self.blocks:
                e = n.entry[ld]
                if e in self.inlined:            # emitted at its sites
                    continue
                if careful and e is None:
                    continue
                self.lo = self.base_of[e]
                self.cur = e
                self.frame_height = self.height[e]
                if code[ld] == CALLDEST:
                    if careful:
                        self.label(f"C{ld}")
                    else:
                        self.label(f"F{ld}")
                        self.prologue(ld)
                        self.label(f"J{ld}")     # where a jump enters
                        if self.checks:
                            self.roomy(ld)       # to C{ld} if it may not fit
                    self.vs = self.canon(n.inputs[ld])
                    self.reset_facts()
                    self.pool = dict(pools.get(ld, ()))
                    self.emit_pool()
                elif ld == 0:
                    self.vs = []
                    self.pool = dict(pools.get(None, ()))
                    self.emit_pool()
                self.block(ld, pcs)
        self.careful = False
        self.routines()
        self.asm.extend(self.stubs)
        self.traps()
        return "\n".join(self.asm) + "\n"

    def emit_pool(self):
        """Load the subroutine's pooled constants (64 bits only)."""

    def lab(self, dest):
        return f"L{dest}{self.suffix or ('c' if self.careful else '')}"

    def block(self, ld, pcs):
        """One basic block, in the current frame; at an inlined site,
        koff caller slots lie below the body's own."""
        code, n = self.code, self.n
        if ld in n.dests:
            self.label(self.lab(ld))
            self.vs = self.canon(self.koff + self.base(ld) + n.offset[ld])
            self.reset_facts()
        elif code[ld] != CALLDEST and ld != 0:
            # after a JUMPI or a CALLSUB: the state carries over
            assert len(self.vs) == self.koff + self.base(ld) + \
                n.offset[ld], ld
        if self.checks and (self.careful or self.cur is None):
            self.fits(self.koff + self.need[ld])
        if self.charge[ld]:
            self.charge_gas(self.charge[ld])
        for pc in pcs:
            if pc in n.folded or code[pc] == CALLDEST:
                continue
            self.instr(pc, code[pc])
        assert self.cond is None, "branch left pending in a block"
        last = code[pcs[-1]]
        if last != JUMP and (pcs[-1], self.after[ld]) in n.enter:
            self.enter(pcs[-1], self.after[ld])  # a fall into a subroutine
        elif last not in (JUMP, JUMPI, CALLSUB, RETURNSUB, RETURN,
                          REVERT, STOP):
            if self.after[ld] is None:           # ran off the end: STOP
                self.test_gas()
                self.e("call __rt_stop")
            else:
                self.enter_loop(self.after[ld])
                self.reconcile()
        elif last == CALLSUB and self.after[ld] in n.dests:
            # the return point is a jump target: the canonical layout
            # must hold there, constants the call left virtual included
            self.enter_loop(self.after[ld])
            self.reconcile()
        self.leave_loops(pcs[-1])

    def enter(self, src, dest, test=True):
        """Enter the subroutine at dest from the instruction at src with
        no return address (jit.py, enter).  If it returns and items of
        this frame stay beneath its arguments, they are this
        subroutine's results too, to be put in place after it: so it
        is called, uncounted, and this subroutine returns.  Otherwise
        it is a jump to J{dest}, past what a call does; around a cycle
        of such jumps one is backward, and tests the gas."""
        n = self.n
        i, net = n.inputs[dest], n.net.get(dest)
        k = len(self.vs) - i
        assert k >= 0 and not self.suffix
        if net is not None and k:
            if self.checks:
                self.e("addi s1, s1, -1")
            self.call_out(dest, i, net, k)
            if self.checks:
                self.e("addi s1, s1, 1")
            self.reconcile(self.return_layout())
            self.epilogue(self.cur)
            return
        self.jump_in(dest, k, i)
        if test and dest < src:
            self.test_gas()
        self.e(f"j J{dest}")

    def branch_to(self, pc, dest):
        """The label a branch at pc to dest goes to, the stack being in
        its canonical layout: for an entry into another subroutine,
        J{dest} if that layout is its arguments', or else a stub that
        does the rest."""
        if (pc, dest) not in self.n.enter:
            return self.lab(dest)
        kept = {name: copy.copy(getattr(self, name)) for name in
                ("vs", "nonzero", "limbs", "clean", "pins", "pinned",
                 "pin_stack", "hold") if hasattr(self, name)}
        asm, self.asm = self.asm, []
        self.enter(pc, dest, test=False)         # the branch tested
        lines, self.asm = self.asm, asm
        for name, value in kept.items():
            setattr(self, name, value)
        if lines == [f"\tj J{dest}"]:
            return f"J{dest}"
        label = self.L("en")
        self.stubs.append(f"{label}:")
        self.stubs.extend(lines)
        return label

    def inline(self, dest):
        """The callee's blocks, here, on this virtual stack.  A body with
        one RETURNSUB ends with its results in place and its state
        still virtual; with more, every return meets at one label in
        the canonical layout."""
        saved = (self.koff, self.suffix, self.body_end)
        self.copies += 1
        self.nest += 1
        if self.checks:                          # the call it stands for
            self.e(f"li t6, {1024 - self.nest}",
                   "bgtu s1, t6, __trap_depth")
        self.koff = len(self.vs) - self.n.inputs[dest]
        self.suffix = f"_{self.copies}"
        self.body_end = self.blocks_of[dest][-1][1][-1]
        for ld, pcs in self.blocks_of[dest]:
            self.block(ld, pcs)
        if self.joined[dest]:
            self.label(f"Lret{self.suffix}")
            self.reset_facts()
            self.vs = self.canon(self.koff + self.n.inputs[dest]
                                 + self.n.net[dest])
        self.nest -= 1
        self.koff, self.suffix, self.body_end = saved

    def charge_gas(self, amount):
        g = self.GASREG
        if amount < 2048:
            self.e(f"addi {g}, {g}, {-amount}")
        else:
            self.e(f"li t6, {amount}", f"sub {g}, {g}, t6")

    def test_gas(self):
        self.e(f"bltz {self.GASREG}, __trap_gas")

    def grow(self):
        """Memory expansion.  t6 holds the words an access needs and tp
        the words in use; growing is rare and out of line.  t5 and t6
        are lost."""
        self.e("bgeu tp, t6, 1f", "jal t5, __grow", "1:")

    def grow_span(self):
        """Expansion for a1 bytes at t4: none if there are no bytes."""
        self.e("beqz a1, 1f", "add t6, t4, a1", "addi t6, t6, 31",
               "srli t6, t6, 5", "bgeu tp, t6, 1f", "jal t5, __grow", "1:")

    def grow_routine(self):
        """3 gas a word and the growth of the square of the words over
        512, checked here: the charge depends on an operand, so it
        cannot wait for the block's."""
        g = self.GASREG
        self.label("__grow")
        self.e("sub t6, t6, tp", "add tp, tp, t6",
               f"sub {g}, {g}, t6", f"sub {g}, {g}, t6", f"sub {g}, {g}, t6",
               "sub t6, tp, t6", "mul t6, t6, t6", "srli t6, t6, 9",
               f"add {g}, {g}, t6",
               "mul t6, tp, tp", "srli t6, t6, 9", f"sub {g}, {g}, t6",
               f"bltz {g}, __trap_gas", "jr t5")

    def assign_target(self, pc):
        """Where the result of the operation at pc ends up: the `SWAPn
        POP` pairs that follow it move a value into a variable and a
        return value into place.  Simulated on a copy of the virtual
        stack: (final slot, the locations that survive the pairs).
        With no pairs the result is the new top and everything
        survives.  Bounded by the stack height: each pair pops one."""
        code, n, q = self.code, self.n, pc + size_of(self.code, pc)
        sim = list(self.vs) + [RES]
        self.next_read = None
        while q in n.offset and q not in self.gas and \
                0x90 <= code[q] <= 0x9F and q + 1 in n.offset and \
                q + 1 not in self.gas and code[q + 1] == 0x50:
            d = code[q] - 0x8F
            sim[-1], sim[-1 - d] = sim[-1 - d], sim[-1]
            if sim.pop() is RES:                 # the value is dropped
                return len(self.vs), list(self.vs)
            q += 2
        if q in n.offset and q not in self.gas and 0x80 <= code[q] <= 0x8F:
            d = code[q] - 0x7F                   # the next read: a DUP
            if d <= len(sim) and sim[-d] is not RES:
                self.next_read = sim[-d]
        return sim.index(RES), [l for l in sim if l is not RES]

    # ------------------------------------------------------------------
    # instructions: what both widths share
    # ------------------------------------------------------------------

    def instr(self, pc, op):
        vs = self.vs
        if PUSH0 <= op <= PUSH32:
            vs.append(self.n.const[pc])
        elif 0x80 <= op <= 0x8F:
            vs.append(vs[-(op - 0x7F)])
        elif 0x90 <= op <= 0x9F:
            d = op - 0x8F
            vs[-1], vs[-1 - d] = vs[-1 - d], vs[-1]
        elif op == 0x50:
            vs.pop()
        elif op == JUMPDEST:
            pass
        elif op == JUMP:
            dest = self.branch_dest(pc)
            if (pc, dest) in self.n.enter:
                self.enter(pc, dest)
                return
            self.reconcile()
            self.exit_loops(dest)
            if dest < pc:
                self.test_gas()
            self.e(f"j {self.lab(dest)}")
        elif op == JUMPI:
            self.jumpi(pc)
        elif op == CALLSUB:
            self.call(pc)
        elif op == RETURNSUB:
            if self.suffix:                      # inlined: results in place
                if self.joined[self.n.entry[pc]]:
                    self.reconcile(self.return_layout())
                    if pc != self.body_end:
                        self.e(f"j Lret{self.suffix}")
                return
            self.reconcile(self.return_layout())
            self.epilogue(self.n.entry[pc])
        elif op == RETURN:
            self.test_gas()
            self.ret_data()
        elif op == REVERT:
            self.test_gas()
            self.e("call __rt_revert")
        elif op == STOP:
            self.test_gas()
            self.e("call __rt_stop")
        else:
            self.op(pc, op)

    def simplify(self, base, a, b):
        """An operation whose result is one of its operands, or a
        constant: returns the location, else None."""
        if isinstance(a, int) and (b is None or isinstance(b, int)):
            return fold(base, a, b, self.BITS)
        ca = a if isinstance(a, int) else None
        cb = b if isinstance(b, int) else None
        if base in (0x01, 0x17, 0x18):           # ADD OR XOR
            if ca == 0:
                return b
            if cb == 0:
                return a
        elif base == 0x02:                       # MUL
            if ca == 0 or cb == 0:
                return 0
            if ca == 1:
                return b
            if cb == 1:
                return a
        elif base == 0x03 and cb == 0:           # SUB
            return a
        elif base == 0x04:                       # DIV
            if cb == 0 or ca == 0:
                return 0
            if cb == 1:
                return a
        elif base == 0x06:                       # MOD
            if cb in (0, 1) or ca == 0:
                return 0
        elif base == 0x16:                       # AND
            if ca == 0 or cb == 0:
                return 0
            if ca == self.MASK:
                return b
            if cb == self.MASK:
                return a
        elif base in (0x1B, 0x1C):               # SHL SHR: a is the shift
            if cb == 0 or (ca is not None and ca >= self.BITS):
                return 0
            if ca == 0:
                return b
        return None

    def call(self, pc):
        n, vs = self.n, self.vs
        dest = n.callsite[pc]
        i = n.inputs[dest]
        net = n.net.get(dest)
        k = len(vs) - i
        assert k >= 0, "call reaches below caller frame: outside subset"
        if dest in self.inlined:
            self.inline(dest)
        else:
            self.call_out(dest, i, net, k)


# ----------------------------------------------------------------------
# 64 bits: a slot is a register
# ----------------------------------------------------------------------

class Translate64(Aot):
    BITS = 64
    MASK = MASK64
    GASREG = "s2"

    def analyze(self):
        super().analyze()
        hi = max(self.base_of[e] + self.height[e] for e in self.n.inputs
                 if e not in self.inlined)
        self.pool_regs = REGS64[hi:hi + POOL]

    def loop_want(self, w, pc):
        code, n, op = self.code, self.n, self.code[pc]
        if op in (0xE1, 0xE2):
            w[MEM] = w.get(MEM, 0) + 2
            w[MEM_MAX] = w.get(MEM_MAX, 0) + 2
        elif PUSH0 <= op <= PUSH32 and pc not in n.folded:
            c = n.const[pc]
            if c and self.needs_register(pc, c):
                w[c] = w.get(c, 0) + 1

    def needs_register(self, pc, c):
        """Would the constant PUSHed at pc be materialized by the
        instruction that consumes it?  A guess that only affects which
        constants are pooled."""
        code, n, q = self.code, self.n, pc + size_of(self.code, pc)
        while q in n.offset and 0x80 <= code[q] <= 0x9F:
            q += 1
        if q not in n.offset:
            return False
        op = TWIN_OF.get(code[q], code[q])
        if op in (0x02, 0x04, 0x06):
            return log2(c) is None
        if op in CMP:
            return self.feeds_branch(q) or not fits12(s64(c))
        return not fits12(s64(c)) and not fits12(-s64(c))

    def assign_bases(self):
        """Matched bases, callers first, so a callee sees final bases:
        a subroutine whose sites agree on where its arguments sit gets
        that register base and is called directly."""
        n, sites = self.n, self.sites
        self.direct = set()
        if self.checks:
            return
        callers = {e: [] for e in n.inputs}
        for c in n.inputs:
            for e, k in sites[c] + self.moves[c]:
                callers[e].append((c, k))
        for g in reversed(self.gorder):           # a group has one base
            group = self.members[g]
            if None in group or any(e in self.inlined for e in group):
                continue
            bases = {self.base_of[c] + k for e in group
                     for c, k in callers[e]}
            if len(bases) == 1:
                b = bases.pop()
                if b + max(self.height[e] for e in group) <= len(REGS64):
                    for e in group:
                        self.base_of[e] = b
                        self.direct.add(e)

    def emit_pool(self):
        for v, r in self.pool.items():
            self.e(f"la {r}, MEM" if v == MEM else f"li {r}, {s64(v)}")

    def prelude(self):
        if self.checks:
            self.e("li s0, 0", "li s1, 0")
        self.e("li tp, 0", f"li {self.GASREG}, {GAS_LIMIT}")

    def prologue(self, pc):
        if pc not in self.leaf:
            self.e("addi sp, sp, -8", "sd ra, 0(sp)")
        if self.checks:
            self.e("addi s1, s1, 1", "li t6, 1024",
                   "bgtu s1, t6, __trap_depth")

    def fits(self, need):
        """Halt unless the stack has room for `need` items above the
        start of the frame.  A block entered is a block completed, so
        this halts exactly where the interpreter does."""
        self.e(f"li t6, {1024 - need}", "bgtu s0, t6, __trap_ovf")

    def roomy(self, pc):
        """To the careful copy if the subroutine's deepest path, with
        what it inlines, may not fit."""
        self.e(f"li t6, {1024 - self.height[pc]}", f"bgtu s0, t6, C{pc}")

    def epilogue(self, pc):
        if pc not in self.leaf:
            self.e("ld ra, 0(sp)", "addi sp, sp, 8")
        if self.checks:
            self.e("addi s1, s1, -1")
        self.e("ret")

    # pass 1: the virtual stack

    def R(self, slot):
        """The canonical register of a slot of the current subroutine."""
        return REGS64[self.lo + slot]

    def canon(self, count):
        return [self.R(j) for j in range(count)]

    def referenced(self):
        return {l for l in self.vs if isinstance(l, str)}

    def result(self, target):
        """A register for a new value: the canonical register of the slot
        it ends up in, when no slot that outlives the assignment lives
        there, else any register no slot lives in."""
        t, survivors = target
        want = self.R(t)
        live = {l for l in survivors if isinstance(l, str)}
        if want not in live:
            self.nonzero.discard(want)
            return want
        for r in REGS64[self.lo:]:               # below lo: the callers'
            if r not in live and r not in self.referenced() and \
                    r not in self.pool_regs:
                self.nonzero.discard(r)
                return r
        raise AssertionError("frame too deep for the register file")

    def reg(self, loc, scratch="t4"):
        """A register holding a location's value: a constant goes to the
        scratch register, zero to the zero register."""
        if isinstance(loc, str):
            return loc
        if loc == 0:
            return "zero"
        if loc in self.pool:
            return self.pool[loc]
        self.e(f"li {scratch}, {s64(loc)}")
        return scratch

    def plan(self, pairs):
        """(destination register, source location) pairs as a parallel
        assignment: the register moves and the constant loads."""
        moves = [(d, s) for d, s in pairs if isinstance(s, str) and s != d]
        loads = [(d, s) for d, s in pairs if isinstance(s, int)]
        return moves, loads

    def emit_moves(self, plan):
        moves, loads = plan
        self.nonzero -= {d for d, _ in moves} | {d for d, _ in loads}
        moves = list(moves)
        while moves:
            sources = {s for _, s in moves}
            ready = [m for m in moves if m[0] not in sources]
            if ready:
                d, s = ready[0]
                self.e(f"mv {d}, {s}")
                moves.remove((d, s))
            else:                                # a cycle: break it
                d = moves[0][0]
                self.e(f"mv t6, {d}")
                moves = [(dd, "t6" if ss == d else ss) for dd, ss in moves]
        for d, c in loads:
            self.e(f"li {d}, {s64(c)}")

    def canonical(self):
        return [(self.R(s), l) for s, l in enumerate(self.vs)]

    def reconcile(self, target=None):
        """Slot k into register k, for every slot."""
        self.emit_moves(self.plan(self.canonical()))
        self.vs = self.canon(len(self.vs))

    # the instructions the width defines

    def op(self, pc, op):
        if op == 0x36:
            rd = self.result(self.assign_target(pc))
            self.e("la t6, CALLDATA_LEN", f"ld {rd}, 0(t6)")
            self.vs.append(rd)
        elif op == 0xE0:
            self.cdload(pc)
        elif op == 0xE1:
            self.mload(pc)
        elif op == 0xE2:
            self.mstore()
        elif op in TWIN_OF:
            self.alu(pc, TWIN_OF[op])
        else:
            raise NotImplementedError(f"opcode {op:#x} at 64-bit width")

    def jump_in(self, dest, k, i):
        """The arguments of the subroutine at dest, the top i items,
        where it wants them; k items lie beneath."""
        vs = self.vs
        if dest in self.direct:                  # its base is here + k
            assert self.base_of[dest] == self.lo + k, "base mismatch"
            self.emit_moves(self.plan(
                [(self.R(s), l) for s, l in enumerate(vs) if s >= k]))
        else:                                    # its base is register 0
            assert self.lo == 0 or self.n.net.get(dest) is None
            self.emit_moves(self.plan(
                [(REGS64[j], vs[k + j]) for j in range(i)]))
            if k and self.checks:
                self.e(f"addi s0, s0, {k}")

    # pass 3: compare-and-branch

    def jumpi(self, pc):
        dest = self.branch_dest(pc)
        c = self.vs.pop()
        if c is COND:
            br, x, y = self.cond
            self.cond = None
        elif isinstance(c, int):
            br, x, y = ("bne" if c else None), "zero", "zero"
        else:
            br, x, y = "bne", c, "zero"
        if br is None:                           # never taken
            self.reconcile()
            return
        x, y = self.reg(x, "t4"), self.reg(y, "t5")
        plan = self.plan(self.canonical())
        clobbered = {d for d, _ in plan[0]} | {d for d, _ in plan[1]}
        if x in clobbered:
            self.e(f"mv t4, {x}")
            x = "t4"
        if y in clobbered:
            self.e(f"mv t5, {y}")
            y = "t5"
        self.emit_moves(plan)
        self.vs = self.canon(len(self.vs))
        if dest < pc:
            self.test_gas()
        self.e(f"{br} {x}, {y}, {self.branch_to(pc, dest)}")
        # falling through `beq x, zero` proves x nonzero
        self.nonzero = {x} if br == "beq" and y == "zero" and \
            x in REGS64 else set()

    # the ALU, with pass 2

    def alu(self, pc, base):
        vs = self.vs
        pops = INFO[base][0]
        a = vs.pop()
        b = vs.pop() if pops == 2 else None
        if base == 0x15 and a is COND:           # ISZERO flips the branch
            br, x, y = self.cond
            self.cond = (INVERT[br], x, y)
            vs.append(COND)
            return
        s = self.simplify(base, a, b)
        if s is not None:
            vs.append(s)
            return
        if base in CMP and self.feeds_branch(pc):
            self.cond = (CMP[base],) + ((b, a) if base in SWAPPED else (a, b))
            vs.append(COND)
            return
        if base == 0x15 and self.feeds_branch(pc):
            self.cond = ("beq", a, "zero")
            vs.append(COND)
            return
        rd = self.result(self.assign_target(pc))
        e = self.e
        ca = a if isinstance(a, int) else None
        cb = b if isinstance(b, int) else None
        if base == 0x01:
            if cb is not None and fits12(s64(cb)):
                e(f"addi {rd}, {a}, {s64(cb)}")
            elif ca is not None and fits12(s64(ca)):
                e(f"addi {rd}, {b}, {s64(ca)}")
            else:
                e(f"add {rd}, {self.reg(a)}, {self.reg(b, 't5')}")
        elif base == 0x02:
            c, r = (ca, b) if ca is not None else (cb, a)
            if c is None:
                e(f"mul {rd}, {a}, {b}")
            elif log2(c) is not None:
                e(f"slli {rd}, {r}, {log2(c)}")
            else:
                e(f"mul {rd}, {r}, {self.reg(c)}")
        elif base == 0x03:
            if cb is not None and fits12(-s64(cb)):
                e(f"addi {rd}, {a}, {-s64(cb)}")
            else:
                e(f"sub {rd}, {self.reg(a)}, {self.reg(b, 't5')}")
        elif base in (0x04, 0x06):
            insn = "divu" if base == 0x04 else "remu"
            if cb is not None:                   # nonzero: no test
                if base == 0x04 and log2(cb) is not None:
                    e(f"srli {rd}, {a}, {log2(cb)}")
                elif base == 0x06 and log2(cb) is not None \
                        and fits12(cb - 1):
                    e(f"andi {rd}, {a}, {cb - 1}")
                else:
                    e(f"{insn} {rd}, {a}, {self.reg(cb, 't5')}")
            elif b in self.nonzero:
                e(f"{insn} {rd}, {self.reg(a)}, {b}")
            else:
                ra = self.reg(a)
                zero, back = self.L("dz"), self.L("dd")
                e(f"beqz {b}, {zero}", f"{insn} {rd}, {ra}, {b}", f"{back}:")
                self.stubs += [f"{zero}:", f"\tli {rd}, 0", f"\tj {back}"]
        elif base == 0x10:
            if cb is not None and fits12(cb):
                e(f"sltiu {rd}, {a}, {cb}")
            else:
                e(f"sltu {rd}, {self.reg(a)}, {self.reg(b, 't5')}")
        elif base == 0x11:
            if ca is not None and fits12(ca):
                e(f"sltiu {rd}, {b}, {ca}")
            else:
                e(f"sltu {rd}, {self.reg(b, 't5')}, {self.reg(a)}")
        elif base == 0x12:
            if cb is not None and fits12(s64(cb)):
                e(f"slti {rd}, {a}, {s64(cb)}")
            else:
                e(f"slt {rd}, {self.reg(a)}, {self.reg(b, 't5')}")
        elif base == 0x13:
            if ca is not None and fits12(s64(ca)):
                e(f"slti {rd}, {b}, {s64(ca)}")
            else:
                e(f"slt {rd}, {self.reg(b, 't5')}, {self.reg(a)}")
        elif base == 0x14:
            c, r = (ca, b) if ca is not None else (cb, a)
            if c == 0:
                e(f"seqz {rd}, {r}")
            elif c is not None and fits12(s64(c)):
                e(f"xori {rd}, {r}, {s64(c)}", f"seqz {rd}, {rd}")
            else:
                e(f"xor {rd}, {self.reg(a)}, {self.reg(b, 't5')}",
                  f"seqz {rd}, {rd}")
        elif base == 0x15:
            e(f"seqz {rd}, {a}")
        elif base in (0x16, 0x17, 0x18):
            insn = {0x16: "and", 0x17: "or", 0x18: "xor"}[base]
            c, r = (ca, b) if ca is not None else (cb, a)
            if c is not None and fits12(s64(c)):
                e(f"{insn}i {rd}, {r}, {s64(c)}")
            else:
                e(f"{insn} {rd}, {self.reg(a)}, {self.reg(b, 't5')}")
        elif base == 0x19:
            e(f"not {rd}, {a}")
        elif base in (0x1B, 0x1C):               # a is the shift amount
            insn = "sll" if base == 0x1B else "srl"
            if ca is not None:
                e(f"{insn}i {rd}, {b}, {ca}")
            else:
                rb = self.reg(b, "t5")
                e(f"sltiu t6, {a}, 64", "neg t6, t6",
                  f"{insn} {rd}, {rb}, {a}", f"and {rd}, {rd}, t6")
        else:
            raise NotImplementedError(f"opcode {base:#x}")
        vs.append(rd)

    # pass 7: the memory unit inline

    def mem_addr(self, off):
        """t4 = MEM + off after the bounds check; off is a location."""
        base = self.pool.get(MEM)
        if isinstance(off, int):
            if off > MEM_MAX:
                self.e("j __trap_mem")
            if base is None:
                self.e("la t4, MEM")
                base = "t4"
            self.e(f"li t6, {(off + 63) >> 5}")
            self.grow()
            if fits12(off):
                if off or base != "t4":
                    self.e(f"addi t4, {base}, {off}")
            else:
                self.e(f"li t6, {off}", f"add t4, {base}, t6")
        else:
            lim = self.reg(MEM_MAX, "t6")
            self.e(f"bgtu {off}, {lim}, __trap_mem")
            self.e(f"addi t6, {off}, 63", "srli t6, t6, 5")
            self.grow()
            if base is None:
                self.e("la t4, MEM")
                base = "t4"
            self.e(f"add t4, {base}, {off}")

    def mload(self, pc):
        off = self.vs.pop()
        rd = self.result(self.assign_target(pc))
        self.mem_addr(off)
        self.e(f"lbu {rd}, 24(t4)")
        for j in range(1, 8):
            self.e(f"slli {rd}, {rd}, 8", f"lbu t5, {24 + j}(t4)",
                   f"or {rd}, {rd}, t5")
        self.vs.append(rd)

    def mstore(self):
        off = self.vs.pop()
        val = self.vs.pop()
        self.mem_addr(off)
        for j in range(24):
            self.e(f"sb zero, {j}(t4)")
        if isinstance(val, int):
            for j in range(8):
                byte = (val >> (8 * (7 - j))) & 0xFF
                if byte:
                    self.e(f"li t5, {byte}", f"sb t5, {24 + j}(t4)")
                else:
                    self.e(f"sb zero, {24 + j}(t4)")
        else:
            for j in range(7):
                self.e(f"srli t5, {val}, {8 * (7 - j)}",
                       f"sb t5, {24 + j}(t4)")
            self.e(f"sb {val}, 31(t4)")

    def cdload(self, pc):
        off = self.reg(self.vs.pop())
        if off != "t4":
            self.e(f"mv t4, {off}")
        self.e("call __cdload64")
        rd = self.result(self.assign_target(pc))
        self.e(f"mv {rd}, t4")
        self.vs.append(rd)

    def ret_data(self):
        off = self.reg(self.vs.pop(), "t4")
        ln = self.reg(self.vs.pop(), "t5")
        if off != "t4":
            self.e(f"mv t4, {off}")
        self.e(f"mv a1, {ln}")
        self.grow_span()
        self.e("la a0, MEM", "add a0, a0, t4", "call __rt_return")

    # calls

    def call_out(self, dest, i, net, k):
        vs = self.vs
        lower, args = vs[:k], vs[k:]
        r = i + (net or 0)
        if dest in self.direct:
            # the callee's frame sits above this one: everything into
            # its canonical register (constants below the arguments
            # stay constants), jal, and the results are in place
            assert self.base_of[dest] == self.lo + k, "base mismatch"
            self.emit_moves(self.plan(
                [(self.R(s), l) for s, l in enumerate(vs)
                 if s >= k or isinstance(l, str)]))
            self.e(f"jal ra, F{dest}")
            if net is None:                      # callee never returns
                self.e("j __trap_unimp")
                self.vs = []
                return
            self.vs = [l if isinstance(l, int) else self.R(s)
                       for s, l in enumerate(lower)] + \
                      [self.R(k + j) for j in range(r)]
            self.nonzero = set()
            self.emit_pool()
            return
        # jit.py's convention: the callee runs at register 0 and clobbers
        # everything below this frame's arguments, so save it -- the
        # callers' registers whole, this frame's slots that live in
        # registers
        regs = list(REGS64[:self.lo])
        for l in lower:
            if isinstance(l, str) and l not in regs:
                regs.append(l)
        if regs:
            self.e(f"addi sp, sp, {-8 * len(regs)}")
            for j, x in enumerate(regs):
                self.e(f"sd {x}, {8 * j}(sp)")
        self.emit_moves(self.plan([(REGS64[j], args[j]) for j in range(i)]))
        if k and self.checks:
            self.e(f"addi s0, s0, {k}")
        self.e(f"jal ra, F{dest}")
        if net is None:                          # callee never returns
            self.e("j __trap_unimp")
            self.vs = []
            return
        if self.lo + k:
            for j in reversed(range(r)):
                self.e(f"mv {self.R(k + j)}, {REGS64[j]}")
            for s, l in enumerate(lower):
                if isinstance(l, str):
                    self.e(f"ld {self.R(s)}, {8 * regs.index(l)}(sp)")
            for j in range(self.lo):
                self.e(f"ld {REGS64[j]}, {8 * j}(sp)")
            if regs:
                self.e(f"addi sp, sp, {8 * len(regs)}")
            if self.checks:
                self.e(f"addi s0, s0, {-k}")
        self.vs = [self.R(s) if isinstance(l, str) else l
                   for s, l in enumerate(lower)] + \
                  [self.R(k + j) for j in range(r)]
        self.nonzero = set()
        self.emit_pool()

    def routines(self):
        self.grow_routine()
        self.label("__cdload64")                 # as in jit.py
        self.e("addi sp, sp, -16", "sd s2, 0(sp)", "sd s3, 8(sp)",
               "la s3, CALLDATA",
               "la t5, CALLDATA_LEN", "ld t5, 0(t5)",
               "addi t4, t4, 24", "li s2, 0")
        for b in range(8):
            self.e("slli s2, s2, 8",
                   f"addi t6, t4, {b}",
                   "bgeu t6, t5, 1f",
                   "add t6, s3, t6", "lbu t6, 0(t6)", "or s2, s2, t6",
                   "1:")
        self.e("mv t4, s2", "ld s2, 0(sp)", "ld s3, 8(sp)",
               "addi sp, sp, 16", "ret")


# ----------------------------------------------------------------------
# 256 bits: a slot is a frame slot in memory, a register group, or a
# constant; a value's significant limbs are tracked
# ----------------------------------------------------------------------

class Translate256(Aot):
    BITS = 256
    MASK = MASK256
    GASREG = "s3"
    ISZERO = 0x15
    CDLOAD = 0x35
    A = ("t0", "t1", "t2", "t3")     # temporaries; the full multiply's
    B = ("a0", "a1", "a2", "a3")     # result and the shifts' value
    C = ("a4", "a5", "a6", "a7")     # the full multiply's second factor,
    S = ("s4", "s5", "s6", "s7")     # the memory unit's byte; pinnable
    P = ("s8", "s9", "s10", "s11")   # when a loop uses neither
    GROUPS = {"A": A, "B": B, "C": C, "S": S, "P": P}
    PINNABLE = ("S", "P", "C")

    def __init__(self, code):
        self.pins = {}               # slot -> its group, while its loop runs
        self.pinned = set()          # those groups
        self.pin_stack = []          # (h, l, suffix, [(slot, group)])
        super().__init__(code)

    def reset_facts(self):
        self.nonzero = set()
        self.limbs = {}              # location -> significant limbs (1-3)
        self.clean = {}              # group -> frame slot it is a copy of
        self.survivors = None        # slots that outlive the operation

    # pass 9: a loop's variables in groups

    def home(self, s):
        """Where slot s lives at a block boundary."""
        g = self.pins.get(s)
        return ("m", s) if g is None else ("g", g)

    def enter_loop(self, h):
        if h not in self.loops:
            return
        l, ranked, cok = self.loops[h]
        avail = [g for g in self.PINNABLE
                 if g not in self.pinned and (cok or g != "C")]
        take = max(1, len(avail) - self.reserve[h])
        pins = []
        for slot in ranked:
            if not avail or len(pins) == take:
                break
            s = self.koff + slot
            if s in self.pins:                   # an outer loop's already
                continue
            g = avail.pop(0)
            pins.append((s, g))
            self.pins[s] = g
            self.pinned.add(g)
            self.clean.pop(g, None)
        self.pin_stack.append((h, l, self.suffix, pins))

    def leave_loops(self, pc):
        while self.pin_stack and self.pin_stack[-1][1] == pc and \
                self.pin_stack[-1][2] == self.suffix:
            _, _, _, pins = self.pin_stack.pop()
            for s, g in pins:
                del self.pins[s]
                self.pinned.discard(g)
                self.clean.pop(g, None)
                self.limbs.pop(("g", g), None)

    def exiting(self, dest):
        """The active loops of this subroutine a jump to dest leaves,
        innermost first."""
        return [e for e in reversed(self.pin_stack)
                if e[2] == self.suffix and not e[0] <= dest <= e[1]]

    def store_pins(self, loops):
        for _, _, _, pins in loops:
            for s, g in pins:
                self.store(s, self.GROUPS[g], self.wid(("g", g)))

    def exit_loops(self, dest):
        self.store_pins(self.exiting(dest))

    def return_layout(self):
        """What a RETURNSUB needs: every slot of this subroutine in
        memory -- its own loops' pins stored -- while an enclosing
        (inlining) subroutine's pins stay."""
        own = {s for h, l, suf, pins in self.pin_stack if suf == self.suffix
               for s, _ in pins}
        return [("m", s) if s in own else self.home(s)
                for s in range(len(self.vs))]

    # locations

    @staticmethod
    def isgrp(loc):
        return isinstance(loc, tuple) and loc[0] == "g"

    @staticmethod
    def ismem(loc):
        return isinstance(loc, tuple) and loc[0] == "m"

    def at(self, idx, limb=0):
        return f"{32 * idx + 8 * limb}(s0)"

    def canon(self, count):
        return [self.home(j) for j in range(count)]

    def wid(self, loc):
        """Significant limbs of a location's value, 1 to 4."""
        if isinstance(loc, int):
            return max(1, (loc.bit_length() + 63) // 64)
        return self.limbs.get(loc, 4)

    def setw(self, loc, w):
        if w >= 4:
            self.limbs.pop(loc, None)
        else:
            self.limbs[loc] = w

    def needed(self, g):
        """Does a slot that outlives the operation refer to group g?"""
        live = self.vs if self.survivors is None else self.survivors
        return ("g", g) in live

    def where(self, loc):
        """The group holding a location's value, if one does: its own,
        or a clean copy of its frame slot."""
        if self.isgrp(loc):
            return loc[1]
        if self.ismem(loc):
            for g, idx in self.clean.items():
                if idx == loc[1]:
                    return g
        return None

    def unclean(self, idx):
        """Frame slot idx is being written."""
        self.nonzero.discard(("m", idx))
        for g in [g for g, i in self.clean.items() if i == idx]:
            del self.clean[g]

    def free_slot(self, keep=()):
        """A frame slot no live slot and no held operand lives in."""
        used = {l[1] for l in self.vs + list(keep) + self.hold
                if self.ismem(l)}
        for idx in range(self.frame_height):
            if idx not in used:
                return idx
        raise AssertionError("no free frame slot")

    def result_slot(self, target):
        """A frame slot for a value a routine writes to memory: the slot
        it ends up in, when nothing that outlives the assignment lives
        there, else a free one."""
        t, survivors = target
        if ("m", t) not in survivors and ("m", t) not in self.hold:
            return t
        return self.free_slot(survivors)

    def evict(self, g):
        """Make group g free for a new value: store it to a frame slot
        when a surviving slot refers to it, and point that slot there.
        A clean copy, or a value only dying slots refer to, just goes."""
        loc = ("g", g)
        self.clean.pop(g, None)
        if not self.needed(g):
            return
        assert g not in self.pinned, "evicting a pinned group"
        s = self.vs.index(loc)
        idx = s if ("m", s) not in self.vs and ("m", s) not in self.hold \
            else self.free_slot()
        w = self.wid(loc)
        self.store(idx, self.GROUPS[g], w)
        self.clean[g] = idx
        self.vs = [("m", idx) if l == loc else l for l in self.vs]
        self.limbs.pop(loc, None)
        self.setw(("m", idx), w)

    def grab(self, avoid=()):
        """A group free for a new value: the cheapest to take, evicting
        its value if a surviving slot needs it; never one a held
        operand lives in."""
        held = {self.where(l) for l in self.hold} | set(avoid) | self.pinned
        best = None
        for g in self.GROUPS:
            if g in held:
                continue
            c = 4 if self.needed(g) else \
                1 if any(self.ismem(l) and self.clean.get(g) == l[1]
                         for l in (self.survivors if self.survivors
                                   is not None else self.vs)) else 0
            if best is None or c < best[0]:
                best = (c, g)
        assert best is not None, "every group held"
        self.evict(best[1])
        return best[1]

    def store(self, idx, regs, w):
        self.unclean(idx)
        for l in range(4):
            self.e(f"sd {regs[l] if l < w else 'zero'}, {self.at(idx, l)}")

    def names_in(self, g, w):
        regs = self.GROUPS[g]
        return tuple(regs[l] if l < w else "zero" for l in range(4))

    def groups_of(self, names):
        return {g for g, regs in self.GROUPS.items()
                if any(n in regs for n in names)}

    def load(self, loc, g=None):
        """A location's limbs as register names, 'zero' where a limb is
        known zero: a group's own, a clean copy's, or a frame slot or
        constant brought into group g."""
        have = self.where(loc)
        if have is not None:
            return self.names_in(have, self.wid(loc))
        if isinstance(loc, int) and loc in self.pool:
            return (self.pool[loc], "zero", "zero", "zero")
        regs = self.GROUPS[g]
        self.clean.pop(g, None)
        if isinstance(loc, int):
            names = []
            for l in range(4):
                part = (loc >> (64 * l)) & MASK64
                if part:
                    self.e(f"li {regs[l]}, {s64(part)}")
                    names.append(regs[l])
                else:
                    names.append("zero")
            return tuple(names)
        w = self.wid(loc)
        for l in range(w):
            self.e(f"ld {regs[l]}, {self.at(loc[1], l)}")
        self.clean[g] = loc[1]
        return self.names_in(g, w)

    def realize(self, names, g):
        """All four limbs in group g's registers, zeros written: what a
        routine expects."""
        regs = self.GROUPS[g]
        if any(n != "zero" and n not in regs for n in names):
            self.clean.pop(g, None)
        for l in range(4):
            if names[l] == "zero":
                self.e(f"li {regs[l]}, 0")
            elif names[l] != regs[l]:
                self.e(f"mv {regs[l]}, {names[l]}")

    def place(self, loc, g):
        """A location's value, all four limbs, in group g's registers."""
        if self.where(loc) != g:
            self.evict(g)
        self.realize(self.load(loc, g), g)

    def cost(self, loc):
        """What writing over the group holding loc would cost: a store,
        when a surviving slot refers to the group; a later reload,
        when it is a clean copy of a surviving slot; else nothing."""
        g = self.where(loc)
        if self.needed(g):
            return 99 if g in self.pinned else 4
        if self.ismem(loc) and self.survivors is not None and \
                loc in self.survivors:
            return 3 if loc == self.next_read else 1
        return 0

    def unary_out(self, a):
        """The group for the result of an operation on a alone: a's
        own when nothing still needs its value, else the other."""
        ga = self.where(a)
        th = self.target_home()
        if th is not None:
            return th
        if ga is not None and self.cost(a) == 0:
            self.clean.pop(ga, None)
            return ga
        return self.grab(avoid=() if ga is None else (ga,))

    def operands(self, a, b, commute=False, either=False):
        """Bring the top (a) and next (b) operands into register groups
        and return (ra, rb, g): their limb names and the group that
        takes the result.  The chains may write over their second
        operand, never their first, so the result goes over b -- or
        over a when that is cheaper and the operation allows it:
        commutative (the roles swap) or a single instruction (either).
        Cost: a surviving value must be stored first; a clean copy of
        a surviving slot is lost, dearer when the next instruction
        reads it."""
        if commute and self.where(a) is not None and self.where(b) is None:
            a, b = b, a
        ga, gb = self.where(a), self.where(b)
        if ga is not None and ga == gb:           # one value, used twice
            o = self.grab(avoid=(ga,))
            w = self.wid(a)
            for l in range(w):
                self.e(f"mv {self.GROUPS[o][l]}, {self.GROUPS[ga][l]}")
            ra = self.names_in(o, w)
            self.evict(ga)
            return ra, self.load(b), ga
        if gb is None:
            gb = self.grab(avoid=() if ga is None else (ga,))
            rb = self.load(b, gb)
        else:
            rb = self.load(b)
        if ga is None:
            ga = self.grab(avoid=(gb,))
            ra = self.load(a, ga)
        else:
            ra = self.load(a)
        cb, ca = self.cost(b), self.cost(a) if (commute or either) else 99
        th = self.target_home()
        if th is not None and th not in (ga, gb):
            return ra, rb, th                    # straight into its home
        if th == gb or (th == ga and (commute or either)):
            cb, ca = (-1, ca) if th == gb else (cb, -1)
        if min(ca, cb) >= 4:                     # a third group is cheaper
            g = self.grab(avoid=(ga, gb))
            return ra, rb, g
        if ca < cb:
            self.evict(ga)
            return (rb, ra, ga) if commute else (ra, rb, ga)
        self.evict(gb)
        return ra, rb, gb

    def target_home(self):
        """The pinned group the result is assigned to, when nothing
        surviving still needs that group's old value."""
        if self.target is None:
            return None
        g = self.pins.get(self.target)
        return g if g is not None and not self.needed(g) else None

    def produce(self, g, w):
        """The operation's result is in group g, w limbs wide."""
        loc = ("g", g)
        self.nonzero.discard(loc)
        self.clean.pop(g, None)
        self.limbs.pop(loc, None)
        self.setw(loc, w)
        self.vs.append(loc)

    # the parallel move through memory

    def move(self, dst, l):
        """dst := the value at location l; dst is a frame slot or a
        group (a home)."""
        w = self.wid(l)
        if self.isgrp(dst):
            g = dst[1]
            regs = self.GROUPS[g]
            self.clean.pop(g, None)
            if isinstance(l, int):
                for i in range(w):
                    part = (l >> (64 * i)) & MASK64
                    self.e(f"li {regs[i]}, {s64(part)}")
            else:
                names = self.load(l, g)          # its own, a copy's, or ld
                for i in range(w):
                    if names[i] != regs[i]:
                        self.e(f"mv {regs[i]}, {names[i]}")
                if self.ismem(l) and self.where(l) == g:
                    self.clean[g] = l[1]
            self.setw(dst, w)
            return
        s = dst[1]
        self.unclean(s)
        if self.isgrp(l):
            self.clean[l[1]] = s
        if isinstance(l, int):
            for i in range(4):
                part = (l >> (64 * i)) & MASK64
                if part:
                    self.e(f"li t4, {s64(part)}", f"sd t4, {self.at(s, i)}")
                else:
                    self.e(f"sd zero, {self.at(s, i)}")
        elif self.isgrp(l):
            self.store(s, self.GROUPS[l[1]], w)
        elif self.where(l) is not None:          # a clean copy: store it
            self.store(s, self.GROUPS[self.where(l)], w)
        else:
            for i in range(4):
                if i < w:
                    self.e(f"ld t4, {self.at(l[1], i)}",
                           f"sd t4, {self.at(s, i)}")
                else:
                    self.e(f"sd zero, {self.at(s, i)}")
        self.setw(dst, w)

    def sequence(self, moves, reserved=()):
        """(destination, location) pairs as a parallel assignment; a
        destination is a frame slot or a group."""
        moves = list(moves)
        while moves:
            srcs = {l for _, l in moves if isinstance(l, tuple)}
            ready = [m for m in moves if m[0] not in srcs]
            if ready:
                d, l = ready[0]
                self.move(d, l)
                moves.remove((d, l))
                continue
            d = moves[0][0]                       # a cycle through d
            gsrcs = {l[1] for _, l in moves if self.isgrp(l)}
            held = {self.where(l) for l in self.hold}
            free = [g for g in self.GROUPS
                    if g not in gsrcs and g not in reserved and
                    g not in held and g not in self.pinned and
                    ("g", g) not in [dd for dd, _ in moves]]
            w = self.wid(d)
            if free:
                tmp = ("g", free[0])
            else:
                tmp = ("m", self.free_slot([l for _, l in moves]))
            self.move(tmp, d)
            moves = [(dd, tmp if l == d else l) for dd, l in moves]

    def jump_in(self, dest, k, i):
        """The frame of the subroutine at dest begins k slots up."""
        self.reconcile()
        self.exit_loops(dest)
        if k:
            self.e(f"addi s0, s0, {32 * k}")

    def reconcile(self, target=None, reserved=()):
        """Every slot into its home, or into the given layout."""
        vs = self.vs
        if target is None:
            target = self.canon(len(vs))
        self.sequence([(t, l) for t, l in zip(target, vs) if l != t],
                      reserved)
        self.limbs = {t: self.wid(l) for t, l in zip(target, vs)
                      if self.wid(l) < 4}
        for g in self.pinned:                    # a pin is its own copy
            self.clean.pop(g, None)
        self.vs = list(target)

    # frame and calls

    def prelude(self):
        self.e("la s0, FRAME")
        if self.checks:
            self.e("li s1, 0", "la s2, FRAME", "li t6, 32768",
                   "add s2, s2, t6")
        self.e("li tp, 0", f"li {self.GASREG}, {GAS_LIMIT}")

    def prologue(self, pc):
        if pc not in self.leaf:
            self.e("addi sp, sp, -8", "sd ra, 0(sp)")
        if self.checks:
            self.e("addi s1, s1, 1", "li t6, 1024",
                   "bgtu s1, t6, __trap_depth")

    def fits(self, need):
        self.e(f"li t6, {32 * need}", "add t6, s0, t6",
               "bgtu t6, s2, __trap_ovf")

    def roomy(self, pc):
        self.e(f"li t6, {32 * self.height[pc]}", "add t6, s0, t6",
               f"bgtu t6, s2, C{pc}")

    def epilogue(self, pc):
        if pc not in self.leaf:
            self.e("ld ra, 0(sp)", "addi sp, sp, 8")
        if self.checks:
            self.e("addi s1, s1, -1")
        self.e("ret")

    def call_out(self, dest, i, net, k):
        """jit.py's convention: the callee's frame starts k slots up.
        Everything into its frame slot, except constants below the
        arguments, which stay constants."""
        vs = self.vs
        target = [self.home(s) if s < k else ("m", s) for s in range(len(vs))]
        self.sequence([(t, l) for s, (t, l) in enumerate(zip(target, vs))
                       if l != t and (s >= k or not isinstance(l, int))])
        lower = [l if isinstance(l, int) else target[s]
                 for s, l in enumerate(vs[:k])]
        widths = {t: self.wid(l) for t, l in zip(target[:k], vs[:k])
                  if not isinstance(l, int) and self.wid(l) < 4}
        # the callee uses the same registers: pinned values go to
        # their slots for the call and come back after
        pins = sorted(self.pins.items())
        for s, g in pins:
            self.store(s, self.GROUPS[g], widths.get(("g", g), 4))
        if k:
            self.e(f"addi s0, s0, {32 * k}")
        self.e(f"jal ra, F{dest}")
        if net is None:                          # callee never returns
            self.e("j __trap_unimp")
            self.vs = []
            return
        if k:
            self.e(f"addi s0, s0, {-32 * k}")
        for s, g in pins:
            for l in range(widths.get(("g", g), 4)):
                self.e(f"ld {self.GROUPS[g][l]}, {self.at(s, l)}")
        self.limbs = widths
        self.clean = {}
        self.nonzero = set()
        self.vs = lower + [("m", k + j) for j in range(i + net)]

    def ret_data(self):
        off = self.vs.pop()
        ln = self.vs.pop()
        self.hold = [off, ln]
        o = self.limb0(off, "t4")
        if o != "t4":
            self.e(f"mv t4, {o}")
        n = self.limb0(ln, "t5")
        self.e(f"mv a1, {n}")
        self.hold = []
        self.grow_span()
        self.e("la a0, MEM", "add a0, a0, t4", "call __rt_return")

    def limb0(self, loc, scratch):
        """The register holding a location's low limb."""
        if isinstance(loc, int):
            if loc & MASK64 == 0:
                return "zero"
            self.e(f"li {scratch}, {s64(loc & MASK64)}")
            return scratch
        g = self.where(loc)
        if g is not None:
            return self.GROUPS[g][0]
        self.e(f"ld {scratch}, {self.at(loc[1], 0)}")
        return scratch

    # the instructions the width defines

    def op(self, pc, op):
        vs = self.vs
        if op == 0x35:
            return self.cdload(pc)
        if op == 0x36:
            g = self.grab()
            self.e("la t6, CALLDATA_LEN", f"ld {self.GROUPS[g][0]}, 0(t6)")
            return self.produce(g, 1)
        if op == 0x51:
            return self.mload(pc)
        if op == 0x52:
            return self.mstore()
        if op not in INFO or op > 0x1D:
            raise NotImplementedError(f"opcode {op:#x} at 256-bit width")
        pops = INFO[op][0]
        a = vs.pop()
        b = vs.pop() if pops == 2 else None
        if op == 0x15 and a is COND:             # ISZERO flips the branch
            kind, x, y, inv = self.cond
            self.cond = (kind, x, y, not inv)
            vs.append(COND)
            return
        s = self.simplify(op, a, b)
        if s is not None:
            vs.append(s)
            return
        if self.feeds_branch(pc) and 0x10 <= op <= 0x15:
            if op == 0x15:
                self.cond = ("nz", a, None, True)
            elif op == 0x14:
                self.cond = ("eq", a, b, False)
            else:
                kind = "slt" if op in (0x12, 0x13) else "lt"
                x, y = (b, a) if op in SWAPPED else (a, b)
                self.cond = (kind, x, y, False)
            vs.append(COND)
            return
        self.hold = [a] if b is None else [a, b]
        self.target, self.survivors = self.assign_target(pc)
        self.alu(op, a, b)
        self.survivors = None
        self.target = None
        self.hold = []

    def alu(self, op, a, b):
        e = self.e
        wa = self.wid(a)
        wb = self.wid(b) if b is not None else None
        if op == 0x01:
            ra, rb, g = self.operands(a, b, True)
            self.produce(g, self.add(ra, rb, self.GROUPS[g], wa, wb))
        elif op == 0x03:
            ra, rb, g = self.operands(a, b)
            self.produce(g, self.sub(ra, rb, self.GROUPS[g]))
        elif op == 0x02:
            self.mul(a, b, wa, wb)
        elif op in (0x04, 0x06):
            self.div(op, a, b, wa, wb)
        elif op in (0x10, 0x11, 0x12, 0x13):
            if op in SWAPPED:
                a, b, wa, wb = b, a, wb, wa
            ra, rb, g = self.operands(a, b)
            out = self.GROUPS[g]
            one, end = self.L("c1"), self.L("ce")
            self.lt_branch(ra, rb, op in (0x12, 0x13), False, one)
            e(f"li {out[0]}, 0", f"j {end}", f"{one}:", f"li {out[0]}, 1",
              f"{end}:")
            self.produce(g, 1)
        elif op == 0x14:
            ra, rb, g = self.operands(a, b, True)
            out = self.GROUPS[g]
            acc = None
            for l in range(4):
                x, y = ra[l], rb[l]
                if x == "zero" and y == "zero":
                    continue
                if x == "zero" or y == "zero":
                    t = y if x == "zero" else x
                else:
                    e(f"xor t4, {x}, {y}")
                    t = "t4"
                if acc is None:
                    acc = t
                    if t == "t4":
                        e("mv t5, t4")
                        acc = "t5"
                else:
                    e(f"or t5, {acc}, {t}")
                    acc = "t5"
            e(f"seqz {out[0]}, {acc}")
            self.produce(g, 1)
        elif op == 0x15:
            ra = self.load(a, self.where(a) or self.grab())
            g = self.unary_out(a)
            out = self.GROUPS[g]
            nz = [x for x in ra if x != "zero"]
            for i, x in enumerate(nz[1:]):
                e(f"or t4, {nz[0] if i == 0 else 't4'}, {x}")
            e(f"seqz {out[0]}, {nz[0] if len(nz) == 1 else 't4'}")
            self.produce(g, 1)
        elif op in (0x16, 0x17, 0x18):
            sym = {0x16: "and", 0x17: "or", 0x18: "xor"}[op]
            ra, rb, g = self.operands(a, b, True)
            self.produce(g, self.bitwise(sym, ra, rb, self.GROUPS[g], wa, wb))
        elif op == 0x19:
            ra = self.load(a, self.where(a) or self.grab())
            g = self.unary_out(a)
            out = self.GROUPS[g]
            for l in range(4):
                if ra[l] == "zero":
                    e(f"li {out[l]}, -1")
                else:
                    e(f"not {out[l]}, {ra[l]}")
            self.produce(g, 4)
        elif op in (0x1B, 0x1C):
            self.shift(op == 0x1B, a, b, wb)
        else:
            raise NotImplementedError(f"opcode {op:#x} at 256-bit width")

    # the chains, over limb names ('zero' where a limb is known zero);
    # out is a group's four registers and may hold the second operand

    def add(self, ra, rb, out, wa, wb):
        w = max(wa, wb)
        carry = None
        for l in range(4):
            x, y = ra[l], rb[l]
            if l >= w:
                if carry:
                    self.e(f"mv {out[l]}, {carry}")
                    return w + 1
                return w
            if x == "zero" or y == "zero":
                z = y if x == "zero" else x
                if carry is None:
                    if out[l] != z:
                        self.e(f"mv {out[l]}, {z}")
                else:
                    self.e(f"add {out[l]}, {z}, {carry}",
                           f"sltu t4, {out[l]}, {carry}")
                    carry = "t4"
            elif carry is None:
                k = y if out[l] == x else x      # the operand still intact
                self.e(f"add {out[l]}, {x}, {y}", f"sltu t4, {out[l]}, {k}")
                carry = "t4"
            else:
                k = y if out[l] == x else x
                self.e(f"add {out[l]}, {x}, {y}", f"sltu t5, {out[l]}, {k}",
                       f"add {out[l]}, {out[l]}, {carry}",
                       f"sltu t6, {out[l]}, {carry}", "or t4, t5, t6")
                carry = "t4"
        return 4

    def sub(self, ra, rb, out):
        borrow = None
        for l in range(4):
            x, y = ra[l], rb[l]
            if borrow is None:
                if y == "zero":
                    if out[l] != x:
                        self.e(f"mv {out[l]}, {x}")
                else:
                    self.e(f"sltu t4, {x}, {y}", f"sub {out[l]}, {x}, {y}")
                    borrow = "t4"
            elif x == "zero" and y == "zero":
                self.e(f"sub {out[l]}, zero, t4")
            elif y == "zero":
                self.e(f"sltu t5, {x}, t4", f"sub {out[l]}, {x}, t4",
                       "mv t4, t5")
            else:
                self.e(f"sltu t5, {x}, {y}", f"sub {out[l]}, {x}, {y}",
                       f"sltu t6, {out[l]}, t4", f"sub {out[l]}, {out[l]}, t4",
                       "or t4, t5, t6")
        return 4

    def bitwise(self, sym, ra, rb, out, wa, wb):
        if sym == "and":
            w = max([l + 1 for l in range(min(wa, wb))
                     if ra[l] != "zero" and rb[l] != "zero"], default=0)
            if w == 0:
                self.e(f"li {out[0]}, 0")
                return 1
            for l in range(w):
                if ra[l] == "zero" or rb[l] == "zero":
                    self.e(f"li {out[l]}, 0")
                else:
                    self.e(f"and {out[l]}, {ra[l]}, {rb[l]}")
            return w
        w = max(wa, wb)
        for l in range(w):
            x, y = ra[l], rb[l]
            if x == "zero" and y == "zero":
                self.e(f"li {out[l]}, 0")
            elif x == "zero":
                if out[l] != y:
                    self.e(f"mv {out[l]}, {y}")
            elif y == "zero":
                if out[l] != x:
                    self.e(f"mv {out[l]}, {x}")
            else:
                self.e(f"{sym} {out[l]}, {x}, {y}")
        return w

    def mul(self, a, b, wa, wb):
        e = self.e
        for c, v, wv in ((a, b, wb), (b, a, wa)):
            if isinstance(c, int) and log2(c) is not None:
                return self.shift_const(True, log2(c), v, wv)
        if wa == 1 and wb == 1:
            ra, rb, g = self.operands(a, b, True)
            out = self.GROUPS[g]
            e(f"mulhu {out[1]}, {ra[0]}, {rb[0]}", f"mul {out[0]}, {ra[0]}, {rb[0]}")
            return self.produce(g, 2)
        if wa == 1 or wb == 1:
            if wb == 1:                          # the narrow factor in a
                a, b, wa, wb = b, a, wb, wa
            ra, rb, g = self.operands(a, b)
            out = self.GROUPS[g]
            y = ra[0]
            carry = None
            for l in range(4):
                if l >= wb:
                    if carry:
                        e(f"mv {out[l]}, {carry}")
                        return self.produce(g, wb + 1)
                    return self.produce(g, wb)
                x = rb[l]
                if carry is None:
                    if l < 3:
                        e(f"mulhu t4, {x}, {y}")
                    e(f"mul {out[l]}, {x}, {y}")
                    carry = "t4" if l < 3 else None
                elif l < 3:
                    e(f"mulhu t5, {x}, {y}", f"mul t6, {x}, {y}",
                      f"add {out[l]}, t6, t4", f"sltu t4, {out[l]}, t6",
                      "add t4, t5, t4")
                else:
                    e(f"mul t6, {x}, {y}", f"add {out[l]}, t6, t4")
            return self.produce(g, 4)
        # the full product, by routine: x in a0-a3, y in a4-a7, low
        # 256 bits of x*y in t0-t3.  x is whichever factor is in B.
        if self.where(a) == "B":
            x, y = a, b
        else:
            x, y = b, a
        self.evict("A")
        self.evict("C")
        if self.where(x) == "B":
            self.realize(self.load(x), "B")
        else:
            self.evict("B")
            self.realize(self.load(x, "B"), "B")
        if self.where(y) is not None:
            ry = self.load(y)
            for l in range(4):
                e(f"li {self.C[l]}, 0" if ry[l] == "zero"
                  else f"mv {self.C[l]}, {ry[l]}")
        elif isinstance(y, int):
            for l in range(4):
                e(f"li {self.C[l]}, {s64((y >> (64 * l)) & MASK64)}")
        else:
            for l in range(4):
                e(f"ld {self.C[l]}, {self.at(y[1], l)}"
                  if l < self.wid(y) else f"li {self.C[l]}, 0")
        e("call __mul256r")
        self.produce("A", 4)

    def div(self, op, a, b, wa, wb):
        e = self.e
        insn = "divu" if op == 0x04 else "remu"
        if isinstance(b, int) and log2(b) is not None:
            if op == 0x04:
                return self.shift_const(False, log2(b), a, wa)
            ra, rb, g = self.operands(a, b - 1, True)
            return self.produce(g, self.bitwise("and", ra, rb, self.GROUPS[g],
                                                wa, self.wid(b - 1)))
        ra, rb, g = self.operands(a, b, either=True)
        out = self.GROUPS[g]
        hi = [x for x in ra[1:] + rb[1:] if x != "zero"]
        if hi:                                   # one limb each, or trap
            if len(hi) == 1:
                e(f"bnez {hi[0]}, __trap_unimp")
            else:
                e(f"or t4, {hi[0]}, {hi[1]}")
                for x in hi[2:]:
                    e(f"or t4, t4, {x}")
                e("bnez t4, __trap_unimp")
        if isinstance(b, int) or b in self.nonzero or \
                ("g", self.where(b)) in self.nonzero:
            e(f"{insn} {out[0]}, {ra[0]}, {rb[0]}")     # nonzero: no test
        else:
            zero, back = self.L("dz"), self.L("dd")
            e(f"beqz {rb[0]}, {zero}", f"{insn} {out[0]}, {ra[0]}, {rb[0]}",
              f"{back}:")
            self.stubs += [f"{zero}:", f"\tli {out[0]}, 0", f"\tj {back}"]
        self.produce(g, 1)

    def shift(self, left, a, b, wb):
        """b shifted by a (the top operand)."""
        if isinstance(a, int):
            return self.shift_const(left, a, b, wb)
        # the routine: value in a0-a3, amount in t0-t3, result in a0-a3.
        # An operand sitting in the other's group moves first.
        a_in_B = self.where(a) == "B"
        b_in_A = self.where(b) == "A"
        if a_in_B and b_in_A:                    # swap through a4-a7
            for l in range(wb):
                self.e(f"mv {self.C[l]}, {self.A[l]}")
            self.place(a, "A")
            self.evict("B")
            for l in range(4):
                self.e(f"mv {self.B[l]}, {self.C[l]}" if l < wb
                       else f"li {self.B[l]}, 0")
        elif a_in_B:
            self.place(a, "A")
            self.place(b, "B")
        else:
            self.place(b, "B")
            self.place(a, "A")
        self.e("call __shl256" if left else "call __shr256")
        self.produce("B", 4)

    def shift_const(self, left, s, v, wv):
        """v shifted by the constant s, in place in a group."""
        e = self.e
        if s >= 256:
            g = self.grab()
            e(f"li {self.GROUPS[g][0]}, 0")
            return self.produce(g, 1)
        rv = self.load(v, self.where(v) or self.grab())
        g = self.unary_out(v)
        out = self.GROUPS[g]
        words, bits = s // 64, s % 64
        if left:
            w = min(4, wv + words + (1 if bits else 0))
            for l in range(w - 1, -1, -1):
                src = l - words
                hi = rv[src] if src >= 0 else "zero"
                lo = rv[src - 1] if src - 1 >= 0 and bits else "zero"
                if hi == "zero" and lo == "zero":
                    e(f"li {out[l]}, 0")
                elif lo == "zero":
                    if bits:
                        e(f"slli {out[l]}, {hi}, {bits}")
                    elif out[l] != hi:
                        e(f"mv {out[l]}, {hi}")
                elif hi == "zero":
                    e(f"srli {out[l]}, {lo}, {64 - bits}")
                else:
                    e(f"slli {out[l]}, {hi}, {bits}",
                      f"srli t4, {lo}, {64 - bits}", f"or {out[l]}, {out[l]}, t4")
        else:
            w = max(1, wv - words)
            for l in range(w):
                src = l + words
                lo = rv[src] if src < 4 else "zero"
                hi = rv[src + 1] if src + 1 < 4 and bits else "zero"
                if lo == "zero" and hi == "zero":
                    e(f"li {out[l]}, 0")
                elif hi == "zero":
                    if bits:
                        e(f"srli {out[l]}, {lo}, {bits}")
                    elif out[l] != lo:
                        e(f"mv {out[l]}, {lo}")
                elif lo == "zero":
                    e(f"slli {out[l]}, {hi}, {64 - bits}")
                else:
                    e(f"srli {out[l]}, {lo}, {bits}",
                      f"slli t4, {hi}, {64 - bits}", f"or {out[l]}, {out[l]}, t4")
        self.produce(g, w)

    # pass 3: the ladders branching straight to the target

    def lt_branch(self, ra, rb, signed, invert, taken):
        """Jump to taken when (a < b) differs from invert; else fall
        through."""
        e = self.e
        fall = self.L("f")
        T, F = (taken, fall) if not invert else (fall, taken)
        if signed and not (ra[3] == "zero" and rb[3] == "zero"):
            same = self.L("sg")
            e(f"srli t4, {ra[3]}, 63", f"srli t5, {rb[3]}, 63",
              f"beq t4, t5, {same}", f"bnez t4, {T}", f"j {F}", f"{same}:")
        for l in (3, 2, 1):
            x, y = ra[l], rb[l]
            if x == "zero" and y == "zero":
                continue
            if x == "zero":
                e(f"bnez {y}, {T}")
            elif y == "zero":
                e(f"bnez {x}, {F}")
            else:
                e(f"bltu {x}, {y}, {T}", f"bltu {y}, {x}, {F}")
        e(f"{'bltu' if not invert else 'bgeu'} {ra[0]}, {rb[0]}, {taken}")
        e(f"{fall}:")

    def eq_branch(self, ra, rb, invert, taken):
        e = self.e
        fall = self.L("f")
        ne = fall if not invert else taken
        for l in (3, 2, 1):
            x, y = ra[l], rb[l]
            if x == "zero" and y == "zero":
                continue
            e(f"bne {x}, {y}, {ne}")
        e(f"{'beq' if not invert else 'bne'} {ra[0]}, {rb[0]}, {taken}")
        e(f"{fall}:")

    def nz_branch(self, ra, invert, taken):
        nz = [x for x in ra if x != "zero"]
        r = nz[0]
        if len(nz) > 1:
            self.e(f"or t4, {nz[0]}, {nz[1]}")
            for x in nz[2:]:
                self.e(f"or t4, t4, {x}")
            r = "t4"
        self.e(f"{'bnez' if not invert else 'beqz'} {r}, {taken}")

    def jumpi(self, pc):
        dest = self.branch_dest(pc)
        c = self.vs.pop()
        if c is COND:
            kind, a, b, inv = self.cond
            self.cond = None
        elif isinstance(c, int):
            self.reconcile()
            if c:
                if dest < pc:
                    self.test_gas()
                self.e(f"j {self.branch_to(pc, dest)}")
            return
        else:
            kind, a, b, inv = "nz", c, None, False
        self.hold = [a] if b is None else [a, b]
        if kind == "nz":
            g = self.where(a) or self.grab()
            ra, rb = self.load(a, g), None
            reserved = {g}
        else:
            ra, rb, g = self.operands(a, b, kind == "eq")
            reserved = self.groups_of(ra) | self.groups_of(rb)
        self.hold = []
        self.reconcile(reserved=reserved)
        if dest < pc:
            self.test_gas()
        taken = self.branch_to(pc, dest)
        left = self.exiting(dest)
        if left:                                 # leaving loops: a stub
            onward, taken = taken, self.L("lx")  # stores, then on
            self.stubs.append(f"{taken}:")
            asm, self.asm = self.asm, []
            self.store_pins(left)
            self.e(f"j {onward}")
            self.stubs.extend(self.asm)
            self.asm = asm
        if kind == "nz":
            self.nz_branch(ra, inv, taken)
            # falling through `beqz` proves the value nonzero: in its
            # group, and in its frame slot
            self.nonzero = set()
            if inv:
                self.nonzero = {("g", g) for g in self.groups_of(ra)}
                if self.ismem(a):
                    self.nonzero.add(a)
        elif kind == "eq":
            self.eq_branch(ra, rb, inv, taken)
        else:
            self.lt_branch(ra, rb, kind == "slt", inv, taken)
        # falling out of a loop's last block leaves it; falling into a
        # loop header enters one
        self.store_pins([e for e in reversed(self.pin_stack)
                         if e[1] == pc and e[2] == self.suffix])
        nxt = self.after[self.block_of[pc]]
        if nxt in self.loops:
            self.enter_loop(nxt)
            self.reconcile()

    # the memory unit, by routine

    def offset(self, off):
        """t4 = a memory offset known to fit one limb, or trap."""
        if isinstance(off, int):
            if off > MEM_MAX:
                self.e("j __trap_mem")
            self.e(f"li t6, {(off + 63) >> 5}")
            self.grow()
            self.e(f"li t4, {off}")
            return
        g = self.where(off) or self.grab()
        r = self.load(off, g)
        hi = [x for x in r[1:] if x != "zero"]
        if len(hi) == 1:
            self.e(f"bnez {hi[0]}, __trap_mem")
        elif hi:
            self.e(f"or t4, {hi[0]}, {hi[1]}")
            for x in hi[2:]:
                self.e(f"or t4, t4, {x}")
            self.e("bnez t4, __trap_mem")
        self.e(f"mv t4, {r[0]}", "addi t6, t4, 63", "srli t6, t6, 5")
        self.grow()

    def mload(self, pc):
        off = self.vs.pop()
        self.hold = [off]
        idx = self.result_slot(self.assign_target(pc))
        self.offset(off)
        self.hold = []
        self.evict("C")
        self.e(f"addi t5, s0, {32 * idx}", "call __mload256")
        self.unclean(idx)
        self.limbs.pop(("m", idx), None)
        self.vs.append(("m", idx))

    def mstore(self):
        off = self.vs.pop()
        val = self.vs.pop()
        self.hold = [off, val]
        self.offset(off)
        if self.ismem(val) and self.where(val) is None:
            self.evict("C")
            self.e(f"addi t5, s0, {32 * val[1]}", "call __mstore256")
        else:
            self.place(val, "B")
            self.evict("C")
            self.e("call __mstore256r")
        self.hold = []

    def cdload(self, pc):
        idx = self.vs.pop()
        if self.ismem(idx) and idx not in self.vs:
            slot = idx[1]                        # read and overwritten there
        else:
            self.hold = [idx]
            slot = self.result_slot(self.assign_target(pc))
            self.move(("m", slot), idx)
            self.hold = []
        self.evict("C")
        self.e(f"addi t4, s0, {32 * slot}", "call __cdload256")
        self.unclean(slot)
        self.limbs.pop(("m", slot), None)
        self.vs.append(("m", slot))

    def routines(self):
        e = self.e
        self.grow_routine()
        # __mul256r: x in a0-a3, y in a4-a7, low 256 bits of x*y in
        # t0-t3; t4-t6 clobbered.  jit.py's column accumulation.
        self.label("__mul256r")
        for limb in range(4):
            e(f"li t{limb}, 0")

        def addto(col, reg):
            e(f"add t{col}, t{col}, {reg}")
            if col < 3:
                e(f"sltu t6, t{col}, {reg}")
                addto(col + 1, "t6")
        for i in range(4):
            for j in range(4 - i):
                a, b = f"a{i}", f"a{4 + j}"
                if i + j < 3:
                    e(f"mulhu t5, {a}, {b}")
                e(f"mul t4, {a}, {b}")
                addto(i + j, "t4")
                if i + j < 3:
                    addto(i + j + 1, "t5")
        e("ret")

        # __cdload256: t4 = &index slot, result written back to it.
        # jit.py's, with a4 as the accumulator instead of t0.
        self.label("__cdload256")
        e("addi sp, sp, -16", "sd s3, 0(sp)", "sd s4, 8(sp)",
          "ld a4, 8(t4)", "ld t6, 16(t4)", "or a4, a4, t6",
          "ld t6, 24(t4)", "or a4, a4, t6",
          "ld t5, 0(t4)",
          "la s3, CALLDATA",
          "la t6, CALLDATA_LEN", "ld s4, 0(t6)")
        far = self.L("far")
        e(f"bnez a4, {far}")
        for limb in (3, 2, 1, 0):
            e("li a4, 0")
            for b in range(8):
                e("slli a4, a4, 8",
                  f"addi t6, t5, {8 * (3 - limb) + b}",
                  "bgeu t6, s4, 1f",
                  "add t6, s3, t6", "lbu t6, 0(t6)", "or a4, a4, t6",
                  "1:")
            e(f"sd a4, {8 * limb}(t4)")
        out = self.L("cdout")
        e(f"j {out}", f"{far}:")
        for limb in range(4):
            e(f"sd zero, {8 * limb}(t4)")
        e(f"{out}:", "ld s3, 0(sp)", "ld s4, 8(sp)",
          "addi sp, sp, 16", "ret")

        # __mload256: t4 = offset, t5 = &result slot; a4, t6 clobbered
        self.label("__mload256")
        e(f"li t6, {MEM_MAX}", "bgtu t4, t6, __trap_mem",
          "la t6, MEM", "add t4, t6, t4")
        for limb in (3, 2, 1, 0):
            base = 8 * (3 - limb)
            e("li t6, 0")
            for b in range(8):
                e("slli t6, t6, 8", f"lbu a4, {base + b}(t4)",
                  "or t6, t6, a4")
            e(f"sd t6, {8 * limb}(t5)")
        e("ret")

        # __mstore256: t4 = offset, t5 = &value in the frame;
        # __mstore256r: t4 = offset, value in a0-a3.  a4, t6 clobbered.
        for name, regs in (("__mstore256", None), ("__mstore256r", self.B)):
            self.label(name)
            e(f"li t6, {MEM_MAX}", "bgtu t4, t6, __trap_mem",
              "la t6, MEM", "add t4, t6, t4")
            for limb in (3, 2, 1, 0):
                if regs is None:
                    e(f"ld t6, {8 * limb}(t5)")
                    src = "t6"
                else:
                    src = regs[limb]
                base = 8 * (3 - limb)
                for b in range(8):
                    e(f"srli a4, {src}, {8 * (7 - b)}",
                      f"sb a4, {base + b}(t4)")
            e("ret")

        # __shl256, __shr256: as in jit.py.  The value in a0-a3, the
        # amount in t0-t3; result in a0-a3; t4-t6 clobbered.
        for name, left in (("__shl256", True), ("__shr256", False)):
            zero, w1, w2, bits = (f".L{name}_zero", f".L{name}_w1",
                                  f".L{name}_w2", f".L{name}_bits")
            self.label(name)
            e("or t4, t1, t2", "or t4, t4, t3", f"bnez t4, {zero}",
              "li t4, 256", f"bgeu t0, t4, {zero}",
              "srli t4, t0, 6", "andi t5, t0, 63",
              f"beqz t4, {bits}",
              "li t6, 1", f"beq t4, t6, {w1}",
              "li t6, 2", f"beq t4, t6, {w2}")
            if left:
                e("mv a3, a0", "li a2, 0", "li a1, 0", "li a0, 0",
                  f"j {bits}", f"{w2}:",
                  "mv a3, a1", "mv a2, a0", "li a1, 0", "li a0, 0",
                  f"j {bits}", f"{w1}:",
                  "mv a3, a2", "mv a2, a1", "mv a1, a0", "li a0, 0",
                  f"{bits}:", "li t6, 63", "sub t6, t6, t5")
                for hi, lo in (("a3", "a2"), ("a2", "a1"), ("a1", "a0")):
                    e(f"srli t4, {lo}, 1", "srl t4, t4, t6",
                      f"sll {hi}, {hi}, t5", f"or {hi}, {hi}, t4")
                e("sll a0, a0, t5", "ret")
            else:
                e("mv a0, a3", "li a1, 0", "li a2, 0", "li a3, 0",
                  f"j {bits}", f"{w2}:",
                  "mv a0, a2", "mv a1, a3", "li a2, 0", "li a3, 0",
                  f"j {bits}", f"{w1}:",
                  "mv a0, a1", "mv a1, a2", "mv a2, a3", "li a3, 0",
                  f"{bits}:", "li t6, 63", "sub t6, t6, t5")
                for lo, hi in (("a0", "a1"), ("a1", "a2"), ("a2", "a3")):
                    e(f"slli t4, {hi}, 1", "sll t4, t4, t6",
                      f"srl {lo}, {lo}, t5", f"or {lo}, {lo}, t4")
                e("srl a3, a3, t5", "ret")
            e(f"{zero}:", "li a0, 0", "li a1, 0", "li a2, 0", "li a3, 0",
              "ret")


if __name__ == "__main__":
    import sys
    sys.path.insert(0, "../yul-compiler")
    from evm64 import compile_yul, compile_yul64
    import harness
    name = sys.argv[1] if len(sys.argv) > 1 else "mul chain"
    width = int(sys.argv[2]) if len(sys.argv) > 2 else 64
    src = next(s for k, s, *_ in harness.KERNELS if name in k)
    if width == 256:
        print(Translate256(compile_yul(src, "7979")).translate())
    else:
        print(Translate64(compile_yul64(src, "7979")).translate())
