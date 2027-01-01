"""The streaming JIT's compiler, in two passes: naive.py's Translate64
with the simple optimizations a baseline compiler makes.  Two passes
over the code, each linear in its size: the first learns what the
second needs to know ahead of time, the second emits.  stream.py
emits the same code in one pass, a block at a time; this form plans
the loop tables a client keeps from deploy (stream.py, loop_table).
naive.py stays as it is, the naive baseline these are measured
against.

  * Stack shuffling is renaming.  Between the points where control
    joins or leaves -- a label, a branch, a call, a return -- the
    translator tracks where each stack item is: a register, a
    constant, or a comparison not yet computed.  DUP, SWAP, PUSH and
    POP emit nothing.
  * A value is computed into the register it must end up in.  The
    first pass records where each value is last read and where it
    sits when control next joins or leaves, so the second can reuse
    the register of a value that is on the stack but dead, and can
    choose a result's final register when it computes it.
  * Constants fold into their users: an immediate where one fits, a
    shift for a multiply by a power of two, arithmetic at translation
    time where both operands are known.  A constant that a loop needs
    in a register is loaded once, before the loop, if the loop makes
    no calls and is entered only at its head.
  * A comparison that feeds JUMPI is one conditional branch.
  * A call moves its arguments straight into the callee's registers
    and saves only what is live below them.
  * What validation can say of the frames is used (naive.py, frames).
    Where neither stack can overflow, no limit is tested.  Where each
    subroutine's frame can be given registers above its callers', a
    call saves nothing.  A subroutine that calls nothing does not
    save its return address.
  * A call to a subroutine that is one straight run to its RETURNSUB,
    and calls only such subroutines, is not made.  The callee's
    instructions are translated in place, on the caller's frame, and
    their gas joins the block's charge.
  * Gas is charged per block, as in naive.py, but checked less often:
    at a subroutine's entry, before a backward jump, and before a
    halt.  Between checks the counter may be negative.  The code then
    runs on in deficit, at most to the next check, and what it does
    in deficit is discarded when that check fails, as everything a
    frame does is discarded when it runs out of gas.  Every cycle has
    a check, so nothing runs on forever, and every halt has one, so
    nothing halts in deficit.  A loop's exit test and the block after
    it are charged together at the loop's head, and the exit edge
    refunds the block not entered.

    State bounds this.  A frame that runs out of gas leaves nothing
    behind but the fact, with one exception: EIP-7928 puts every
    account and storage slot a block accesses into consensus, those
    of a frame that then halts included.  So a halt may be noticed
    early, at a block's entry, or late, at the next check, only
    between instructions that touch state, never across one.  An
    instruction that touches state or observes gas (GAS, the calls
    and creates) must run with the exact count: everything before it
    charged and checked, nothing after it charged yet.  One priced by
    its operands must be charged and checked before it does its work,
    which in deficit would have no bound.  Memory expansion is the one
    such charge in the subset (naive.py, expand), and it is checked
    where it is made.  The subset has no instruction that touches
    state or observes gas, so that rule is stated here and not
    exercised.

Where the two limits must be tested they are tested as in naive.py:
once per call, with a careful copy of each subroutine that tests
block by block for the call that fails.  The tests at a subroutine's
entry cover what it inlines; the careful copy tests an inlined call's
depth at the head of its block.

Opt64 is the compiler at 64 bits.  It emits the instructions that
compute with values through one method, v, and Opt256, at the end,
gives those instructions 256-bit operands: everything else is shared.
"""
import bisect
from collections import Counter

from naive import (Translate64, REGS64, INFO, TWIN_OF, JUMP, JUMPI, JUMPDEST,
                 CALLSUB, CALLDEST, RETURNSUB, PUSH0, PUSH32, STOP, RETURN,
                 REVERT, OUTER, evm_gas, size_of, frames)

M64 = (1 << 64) - 1
POOL = [r for r in REGS64 if r != "t3"]     # t3: a saved branch condition
NEG = {"ltu": "geu", "geu": "ltu", "lt": "ge", "ge": "lt",
       "eq": "ne", "ne": "eq"}
DEAD = ("dead",)
HOIST_MAX = 4          # constants kept in registers through one loop
HOIST_SLACK = 3        # registers left free above the loop's frame
HOIST_DEPTH = 4        # loops deep that a loop may be and keep constants
BASE_SLACK = 4         # registers left free above a frame given a base
MEM_MAX = (1 << 20) - 32
INLINE_MAX = 100       # EVM instructions in one inlined call, callees and all


def s64(v):
    return v - (1 << 64) if v >> 63 else v


class Plan:
    """What the first pass learns for the second."""


class Simple:
    """A subroutine that can be inlined: the instructions between its
    CALLDEST and its RETURNSUB, and of it and all it calls: how many
    instructions, their gas, how deep the calls nest, and how many
    items its frame holds."""

    def __init__(self, body, count, gas, nest, need):
        self.body, self.count, self.gas = body, count, gas
        self.nest, self.need = nest, need


class Opt64(Translate64):
    """Items are ('r', register, value id), ('c', constant) or
    ('cmp', kind, x, y) with x and y registers or constants.  self.vs
    maps a frame position to its item, or is None where control cannot
    arrive by falling in.  A value id names one computed value through
    both passes, wherever it is copied."""

    BITS = 64              # the width of a value
    POOL = POOL            # the registers a frame's values take, in order
    MASK = M64
    WORDS = 1              # machine words a saved value takes
    BASE = TWIN_OF         # opcode -> the operation, by its 256-bit number
    CDLOAD, MLOAD, MSTORE = 0xE0, 0xE1, 0xE2
    DIV_BY_ZERO = False    # does the divide instruction give 0 by itself?

    def v(self, *lines):
        """Emit value instructions: the lines that compute with the
        values of the EVM's stack, in the registers of POOL and the
        scratch registers t3 to t6, as against the lines that keep the
        machine's own books.  They are RISC-V's instructions, and at
        this width that is all they are.  Opt256 gives the same
        instructions 256-bit operands."""
        self.e(*lines)

    def signed(self, v):
        return v - (self.MASK + 1) if v >> (self.BITS - 1) else v

    def imm12(self, v):
        """v as a 12-bit signed immediate, or None."""
        v = self.signed(v & self.MASK)
        return v if -2048 <= v < 2048 else None

    def evaluate(self, base, a, b):
        """The operation `base` on constants: a is the top of the stack."""
        M, B, s = self.MASK, self.BITS, self.signed
        if base == 0x01: return (a + b) & M
        if base == 0x02: return (a * b) & M
        if base == 0x03: return (a - b) & M
        if base == 0x04: return a // b if b else 0
        if base == 0x06: return a % b if b else 0
        if base == 0x10: return int(a < b)
        if base == 0x11: return int(a > b)
        if base == 0x12: return int(s(a) < s(b))
        if base == 0x13: return int(s(a) > s(b))
        if base == 0x14: return int(a == b)
        if base == 0x16: return a & b
        if base == 0x17: return a | b
        if base == 0x18: return a ^ b
        if base == 0x1B: return (b << a) & M if a < B else 0
        if base == 0x1C: return b >> a if a < B else 0
        raise NotImplementedError(hex(base))

    def r(self, idx):
        idx += self.lo                   # the frame's place in the registers
        assert 0 <= idx < len(self.POOL), \
            f"frame needs slot {idx}: too deep"
        return self.POOL[idx]

    def lo_of(self, entry):
        return self.regbase[entry] if self.regbase else 0

    # ---- the two passes ----------------------------------------------

    MERGE = True           # a loop's exit test and the block after it
                           # charged together
    HOIST = True           # a loop's constants kept in registers
    INLINE = True          # straight-line subroutines translated in place
    SAFE = True            # no test of a limit validation has ruled out

    def __init__(self, code):
        super().__init__(code)
        # kept from deploy: whether either stack can overflow at all;
        # where each subroutine's frame begins in the registers; and
        # which subroutines call nothing, and need not save ra
        n, self.lo = self.n, 0
        self.safe, self.regbase = \
            frames(code, n, len(self.POOL), BASE_SLACK) \
            if self.SAFE else (False, None)
        busy = {n.entry[pc] for pc in n.offset
                if code[pc] in (CALLSUB, 0xE0)}
        busy |= {n.entry[src] for (src, dest), off in n.enter.items()
                 if src is not None and n.net.get(dest) is not None
                 and n.inputs[n.entry[src]] + off > n.inputs[dest]}
        self.leaf = {e for e in n.inputs if e not in busy} \
            if self.safe else set()

    def translate(self):
        self.pcs = sorted(self.n.offset)
        self.plan = None
        self.schedule([])
        self.run()                       # look ahead; the output is dropped
        self.plan = self.planned()
        self.schedule(self.plan.hoists)
        asm = self.run()
        assert self.vid == self.plan.vids, "the two passes disagree"
        return asm

    def run(self):
        self.begin()
        for pc in self.pcs:
            self.arrive(pc)
            self.step(pc)
        if not self.safe:
            self.asm, hot = self.cold, self.asm  # the careful copies
            self.careful = True
            for pc in self.pcs:
                if self.n.entry[pc] is not OUTER:
                    self.arrive(pc)
                    self.step(pc)
            self.asm, self.careful = hot, False
        return self.finish()

    def begin(self):
        self.asm, self.uniq, self.vid = [], 0, 0
        self.cold, self.kuniq, self.careful = [], 0, False
        self.seen, self.final, self.sites, self.stubs = {}, {}, [], []
        self.hold, self.active, self.reserved, self.pc = [], {}, set(), 0
        self.now = 0                     # counts steps: the order of reads
        self.shift, self.simples = 0, {}
        self.inlined, self.patches, self.deep = {}, [], {}
        self.enters = []                 # out-of-line entries: see enter()
        self.nz = set()                  # values a branch has shown nonzero
        self.e(".text", ".globl evm_entry")
        self.label("evm_entry")
        self.prelude()
        self.canonical(0)

    def height(self, pc):
        """The items on the frame before the instruction at pc: of the
        caller's frame, if pc is in a subroutine being inlined."""
        return self.shift + self.base(pc) + self.n.offset[pc]

    def arrive(self, pc):
        """Before the instruction at pc: if it is a label and control
        falls into it, put the stack where every jump to it does."""
        self.pc = pc
        self.now += 1
        self.activate(pc)
        if self.code[pc] == CALLDEST:
            src = self.falls_in(pc)      # from another subroutine?
            if self.vs is not None and src is not False:
                self.enter(pc, len(self.vs))
            self.vs = None
        elif pc in self.n.dests and self.vs is not None:
            self.flush(self.height(pc))
            self.preheader(pc)

    def step(self, pc):
        """Translate the instruction at pc."""
        code, n = self.code, self.n
        self.pc, op = pc, code[pc]
        self.now += 1
        self.lo = self.lo_of(n.entry[pc])
        if op == CALLDEST or pc in n.dests:
            self.nz = set()              # what was known does not cross a join
        if op == CALLDEST:
            assert self.vs is None, "fall into CALLDEST"
            if self.careful:
                self.label(f"C{pc}")
                self.label(f"K{pc}")
                self.block_fits(pc)
            else:
                self.label(f"F{pc}")
                self.prologue(pc)        # to C{pc} if the frame may not fit
                self.label(f"L{pc}")
            self.charge(pc)
            self.check()
            self.canonical(n.inputs[pc])
            return
        if pc in n.dests:
            self.label(self.here(pc))
            self.canonical(self.height(pc))
        assert self.vs is not None, f"unreachable code at {pc}"
        # only a label needs its stack offset told: elsewhere it is the
        # count of the items tracked, plus one for a destination folded
        # into a branch or call
        assert len(self.vs) == self.height(pc) - (op in (JUMP, JUMPI, CALLSUB))
        if pc in self.gas and not (self.plan and pc in self.plan.merged):
            if self.careful:
                self.block_fits(pc)
            self.charge(pc)
        if pc in n.folded:
            return
        self.hold = []
        self.instr(pc, op)

    # ---- the two limits -------------------------------------------------

    def prologue(self, pc):
        """As naive.py's, but the two tests cover what the subroutine
        inlines as well: if its deepest path may not fit the stack,
        or its deepest inlined call the return stack, the careful copy
        runs instead.  The three lines that hold the bounds are noted,
        for a translator that learns them later."""
        n = self.n
        if self.safe:                    # neither limit can be passed
            if pc not in self.leaf:
                self.e("addi sp, sp, -8", "sd ra, 0(sp)")
            self.label(f"J{pc}")
            return
        need, nest = n.inputs[pc] + n.maxh[pc], 0
        if self.plan:
            need = max(need, self.plan.subneed.get(pc, 0))
            nest = self.plan.subnest.get(pc, 0)
        self.e("addi sp, sp, -8", "sd ra, 0(sp)", "addi s1, s1, 1")
        self.label(f"J{pc}")             # where a jump enters: see enter()
        self.patches.append((pc, len(self.asm)))
        self.e(*self.bounds(pc, need, nest))

    def epilogue(self):
        if not self.safe:
            super().epilogue()
        elif self.n.entry[self.pc] in self.leaf:
            self.e("ret")
        else:
            self.e("ld ra, 0(sp)", "addi sp, sp, 8", "ret")

    def bounds(self, pc, need, nest):
        self.deep[pc] = nest
        return (f"li t6, {1024 - nest}",
                f"bgtu s1, t6, {f'D{pc}' if nest else '__trap_depth'}",
                f"li t6, {1024 - need}", f"bgtu s0, t6, C{pc}")

    def block_fits(self, pc):
        """In a careful copy: halt unless the block fits the stack, and
        the calls inlined in it the return stack."""
        need, nest = self.need[pc], 0
        if self.plan:
            need = self.plan.blockneed[pc]
            nest = self.plan.blocknest.get(pc, 0)
        self.fits(need)
        if nest:
            self.e(f"li t6, {1024 - nest}", "bgtu s1, t6, __trap_depth")

    def L(self, hint):
        if not self.careful:
            return super().L(hint)
        self.kuniq += 1
        return f".K{hint}_{self.kuniq}"

    def finish(self):
        for careful in (False, True):
            if careful:
                self.asm += self.cold
            for label, amount, target, cold in self.stubs:
                if cold == careful:
                    self.label(label)
                    self.e(f"addi s2, s2, {amount}", f"j {target}")
            for label, lines, cold in self.enters:
                if cold == careful:
                    self.label(label)
                    self.asm += lines
        for pc in sorted(pc for pc, nest in self.deep.items() if nest):
            self.label(f"D{pc}")         # too deep for the inlined calls:
            self.e("li t6, 1024",        # too deep for this one?
                   "bgtu s1, t6, __trap_depth", f"j C{pc}")
        self.routines()
        self.traps()
        return "\n".join(self.asm) + "\n"

    def planned(self):
        """From the first pass: where each value is last read and where
        it ends up; which loops pay for their first block at the head;
        which constants a loop keeps in registers."""
        code, n = self.code, self.n
        pcs = sorted(n.offset)
        plan = Plan()
        plan.seen, plan.final, plan.vids = self.seen, self.final, self.vid
        jumps = [(pc, self.branch_dest(pc)) for pc in pcs
                 if code[pc] in (JUMP, JUMPI)]
        # a jump to a CALLDEST enters a subroutine, or begins it again:
        # neither is planned for as a loop
        jumps = [(pc, dest) for pc, dest in jumps if code[dest] != CALLDEST]
        loops = {}                       # head -> its last backward jump
        for pc, dest in jumps:
            if dest <= pc:
                loops[dest] = max(loops.get(dest, pc), pc)

        plan.charge, plan.refund, plan.hoists = dict(self.gas), {}, []
        self.fold(plan, dict(self.need))

        # Gas: a loop's head pays for the block its exit test falls into.
        leaders = sorted(pc for pc in self.gas if pc not in plan.merged)
        for head in loops if self.MERGE else ():
            i = bisect.bisect_right(leaders, head)
            if i == len(leaders):
                continue
            nxt = leaders[i]
            last = pcs[bisect.bisect_left(pcs, nxt) - 1]   # ends head's block
            if (self.DEFER_GAS and code[last] == JUMPI and nxt == last + 1
                    and self.branch_dest(last) > last
                    and nxt not in n.dests and code[nxt] != CALLDEST
                    and plan.charge[head] + plan.charge[nxt] < 2048):
                plan.refund[last] = plan.charge[nxt]
                plan.charge[head] += plan.charge[nxt]
                plan.charge[nxt] = 0

        # Constants: outermost loop first, so a constant is loaded as
        # seldom as it can be.  Each loop is looked through once, and a
        # loop inside HOIST_DEPTH others not at all, so the work is
        # bounded by that many looks at each instruction.
        if not self.HOIST:
            return plan
        calls = [pc for pc in pcs if code[pc] == CALLSUB
                 and pc not in self.inlined]
        labels, sources = sorted(n.dests), {}
        for pc, dest in jumps:           # the first and last jump to each
            lo, hi = sources.get(dest, (pc, pc))
            sources[dest] = min(lo, pc), max(hi, pc)
        sites = sorted(self.sites, key=lambda site: site[0])
        site_pcs = [pc for pc, _ in sites]
        inlined = sorted(self.inlined)
        around, taken = [], set()        # the loops still open: (end, consts)

        def span(seq, head, end):
            return range(bisect.bisect_left(seq, head),
                         bisect.bisect_right(seq, end))
        for head, end in sorted(loops.items()):
            while around and around[-1][0] < head:
                around.pop()
            around.append((end, {}))
            if len(around) > HOIST_DEPTH:
                continue
            if span(calls, head, end):
                continue                 # a callee uses every register
            if any(not head <= src <= end for i in span(labels, head, end)
                   for src in sources.get(labels[i], ())):
                continue                 # entered other than at its head
            at = bisect.bisect_left(pcs, head)
            prev = pcs[at - 1] if at else None
            if (prev is None or prev + size_of(code, prev) != head
                    or INFO[code[prev]][2]
                    or (code[prev] == CALLSUB
                        and n.net.get(n.callsite[prev]) is None)):
                continue                 # nothing falls into the head
            mine = [sites[i] for i in span(site_pcs, head, end)]
            wanted = Counter(c for site in mine for c in [site[1]]
                             if site not in taken)
            top = max([self.base(pcs[i]) + n.offset[pcs[i]]
                       for i in span(pcs, head, end)]
                      + [self.inlined[inlined[i]][0]
                         for i in span(inlined, head, end)]) + 1
            busy = {r for _, held in around for r in held.values()}
            regs = [r for r in reversed(self.POOL) if r not in busy
                    and self.POOL.index(r) >= self.lo_of(n.entry[head]) + top
                    + HOIST_SLACK]
            consts = dict(zip([c for c, _ in wanted.most_common(HOIST_MAX)],
                              regs))
            if consts:
                plan.hoists.append((head, end, consts))
                around[-1] = (end, consts)
                taken |= {site for site in mine if site[1] in consts}
        return plan

    # ---- inlining -------------------------------------------------------

    def simple(self, entry, before):
        """What inlining a call from `before` to `entry` needs to know,
        or None if the subroutine cannot be inlined.  It can be if it
        lies wholly before the call, so that it has been seen; is one
        straight run from its CALLDEST to its RETURNSUB, with no jump,
        no destination and no halt; calls only subroutines that are
        the same; and is not too long."""
        if entry > before:
            return None
        if entry not in self.simples:
            self.simples[entry] = None   # until proven: a cycle is not simple
            self.simples[entry] = self.survey(entry, before)
        return self.simples[entry]

    def survey(self, entry, before):
        code, n = self.code, self.n
        if n.net.get(entry) is None:
            return None
        body, count, gas, nest, need = [], 0, 0, 0, n.inputs[entry]
        pc = entry
        while True:
            if pc >= before:
                return None
            op = code[pc]
            if op in (JUMP, JUMPI, STOP, RETURN, REVERT) or pc in n.dests \
                    or (op == CALLDEST and pc != entry):
                return None
            count, gas = count + 1, gas + evm_gas(op)
            at = n.inputs[entry] + n.offset[pc]
            need = max(need, at + max(0, INFO[op][1] - INFO[op][0]))
            if op == RETURNSUB:
                break
            if op == CALLSUB:
                callee = n.callsite[pc]
                inner = self.simple(callee, before)
                if inner is None:
                    return None
                count, gas = count + inner.count, gas + inner.gas
                nest = max(nest, inner.nest)
                need = max(need, at - 1 - n.inputs[callee] + inner.need)
            if pc != entry:
                body.append(pc)
            pc += size_of(code, pc)
        if count > INLINE_MAX:
            return None
        return Simple(body, count, gas, nest + 1, need)

    def fold(self, plan, blockneed):
        """Fold the inlined calls into the plan.  The block after an
        inlined call is no longer a block of its own: its charge joins
        the charge of the block the call is in, with the gas of the
        inlined instructions.  For the careful copies, each block's
        need of the stack and of the return stack covers what it
        inlines; for the fast ones, each subroutine's does."""
        n = self.n
        plan.merged, plan.blockneed, plan.blocknest = {}, blockneed, {}
        plan.subneed, plan.subnest = {}, {}
        leaders = sorted(plan.charge)
        for pc in sorted(pc for pc in self.inlined if pc >= leaders[0]
                         and pc + 1 in plan.charge):
            need, nest, gas = self.inlined[pc]
            lead = leaders[bisect.bisect_right(leaders, pc) - 1]
            lead, after = plan.merged.get(lead, lead), pc + 1
            plan.merged[after] = lead
            plan.charge[lead] += gas + plan.charge[after]
            plan.charge[after] = 0
            plan.blockneed[lead] = max(plan.blockneed[lead], need,
                                       plan.blockneed[after])
            plan.blocknest[lead] = max(plan.blocknest.get(lead, 0), nest)
            sub = n.entry[pc]
            plan.subneed[sub] = max(plan.subneed.get(sub, 0), need)
            plan.subnest[sub] = max(plan.subnest.get(sub, 0), nest)

    # ---- gas -----------------------------------------------------------

    DEFER_GAS = True       # False: check at every block, as naive.py does

    def charge(self, pc):
        amount = self.plan.charge[pc] if self.plan else self.gas[pc]
        if amount >= 2048:               # too much for an immediate
            self.e(f"li t6, {amount}", "sub s2, s2, t6")
        elif amount:
            self.e(f"addi s2, s2, {-amount}")
        if amount and not self.DEFER_GAS:
            self.e("bltz s2, __trap_gas")

    def check(self):
        if self.DEFER_GAS:
            self.e("bltz s2, __trap_gas")

    # ---- constants kept through a loop ----------------------------------

    def schedule(self, hoists):
        """From the loops that keep constants in registers: the points
        in the code at which the constants held change, and what is
        held from each."""
        events = sorted([(head, 1, consts) for head, _, consts in hoists]
                        + [(end + 1, 0, consts) for _, end, consts in hoists],
                        key=lambda event: event[:2])
        self.points, self.held, held = [], [], []
        self.heads = {head: consts for head, _, consts in hoists}
        for pc, begins, consts in events:
            if begins:
                held.append(consts)
            else:
                held.remove(consts)
            if self.points and self.points[-1] == pc:
                self.points.pop(), self.held.pop()
            self.points.append(pc)
            self.held.append({c: reg for some in held
                              for c, reg in some.items()})

    def activate(self, pc):
        at = bisect.bisect_right(self.points, pc) - 1
        self.active = self.held[at] if at >= 0 else {}
        self.reserved = set(self.active.values())

    def preheader(self, pc):
        for c, reg in self.heads.get(pc, {}).items():
            self.v(f"li {reg}, {c}")

    # ---- values ---------------------------------------------------------

    def new(self):
        self.vid += 1
        return self.vid

    def canonical(self, height):
        assert not any(self.r(p) in self.reserved for p in range(height))
        self.vs = {p: ("r", self.r(p), self.new()) for p in range(height)}

    @staticmethod
    def refs(item):
        """The register items an item reads."""
        if item[0] == "r":
            return [item]
        if item[0] == "cmp":
            return [x for x in item[2:] if x[0] == "r"]
        return []

    def regs(self, item):
        return [x[1] for x in self.refs(item)]

    def alive(self, vid, strict):
        """Whether a value is read again, or sits on the stack when
        control next joins or leaves.  `strict`: or is read by the
        instruction being translated."""
        if self.plan is None or vid is None:
            return True
        if vid in self.plan.final:
            return True
        last = self.plan.seen.get(vid, -1)
        return last >= self.now if strict else last > self.now

    def read(self, item):
        vid = item[2]
        if vid is not None:
            assert self.alive(vid, True), "read of a value thought dead"
            self.seen[vid] = self.now

    def live_regs(self, strict):
        out = set(self.reserved)
        if strict:
            out |= set(self.hold)
        for it in self.vs.values():
            for x in self.refs(it):
                if self.alive(x[2], strict):
                    out.add(x[1])
        return out

    def free_reg(self, want=None, strict=False):
        """A register that holds nothing still needed: `want` if it can
        be.  `strict` for a temporary written before the instruction
        has read its operands; otherwise for its result."""
        used = self.live_regs(strict)
        if want and want not in used:
            return want
        for r in reversed(self.POOL[self.lo:]):  # below: the callers'
            if r not in used:
                return r
        raise AssertionError("no free register: frame too deep")

    def define(self, pos):
        """A register for the value about to be computed for position
        `pos`: the one it must end up in, if that is free."""
        vid = self.new()
        ends = self.plan.final.get(vid) if self.plan else None
        d = self.free_reg(self.r(min(ends)) if ends else None)
        self.vs[pos] = ("r", d, vid)
        return d

    def operand(self, item, scratch):
        """A register holding a register or constant item."""
        assert item[0] in "rc"
        if item[0] == "r":
            self.read(item)
            return item[1]
        if item[1] == 0:
            return "zero"
        if item[1] in self.active:
            return self.active[item[1]]
        self.sites.append((self.pc, item[1]))
        self.v(f"li {scratch}, {item[1]}")
        return scratch

    def plain(self, item):
        """A comparison computed into a free register; others unchanged."""
        if item[0] != "cmp":
            return item
        d = self.free_reg(strict=True)
        self.compute(item, d)
        self.hold.append(d)
        return ("r", d, self.new())

    def compute(self, item, d):
        """Emit the value of any item into register d."""
        if item[0] == "r":
            self.read(item)
            if item[1] != d:
                self.v(f"mv {d}, {item[1]}")
        elif item[0] == "c":
            self.v(f"li {d}, {item[1]}")
        else:
            _, kind, x, y = item
            if kind in ("eq", "ne"):
                set_ = "seqz" if kind == "eq" else "snez"
                if y == ("c", 0):
                    self.v(f"{set_} {d}, {self.operand(x, 't4')}")
                else:
                    xr, yr = self.operand(x, "t4"), self.operand(y, "t4")
                    self.v(f"xor t6, {xr}, {yr}", f"{set_} {d}, t6")
                return
            ins = "sltu" if kind in ("ltu", "geu") else "slt"
            imm = self.imm12(y[1]) if y[0] == "c" else None
            if x[0] == "r" and imm is not None and (ins == "slt" or 0 <= imm):
                self.read(x)
                self.v(f"{ins.replace('slt', 'slti')} {d}, {x[1]}, {imm}")
            else:
                xr, yr = self.operand(x, "t4"), self.operand(y, "t4")
                self.v(f"{ins} {d}, {xr}, {yr}")
            if kind in ("geu", "ge"):
                self.v(f"xori {d}, {d}, 1")

    def parallel(self, moves):
        """Emit item -> register for every (item, register), as if all
        at once.  t5 breaks a cycle of registers; a free register, a
        second cycle that arises while t5 is held."""
        for it, d in moves:
            if it[:2] == ("r", d):       # already there: still a read of it
                self.read(it)
        moves = [(it, d) for it, d in moves if it[:2] != ("r", d)]
        while moves:
            for i, (it, d) in enumerate(moves):
                if not any(d in self.regs(o) for j, (o, _) in
                           enumerate(moves) if j != i):
                    self.compute(it, d)
                    del moves[i]
                    break
            else:
                temp = "t5"
                if any("t5" in self.regs(o) for o, _ in moves):
                    # a second cycle while t5 is held: a free register
                    taken = set(self.live_regs(True)) | {d for _, d in moves}
                    taken |= {r for o, _ in moves for r in self.regs(o)}
                    free = [r for r in reversed(self.POOL[self.lo:])
                            if r not in taken]
                    assert free, "no register to break a cycle of moves"
                    temp = free[0]
                victim = moves[0][1]             # a register still needed
                self.v(f"mv {temp}, {victim}")

                def sub(x):
                    return ("r", temp, x[2]) if x[:2] == ("r", victim) else x
                moves = [((it[0], it[1], sub(it[2]), sub(it[3]))
                          if it[0] == "cmp" else sub(it), d)
                         for it, d in moves]

    def flush(self, height):
        """Put positions below `height` in their fixed registers."""
        for p in range(height):
            if self.vs[p][0] == "r":
                self.final.setdefault(self.vs[p][2], set()).add(p)
        self.parallel([(self.vs[p], self.r(p)) for p in range(height)])
        self.canonical(height)

    # ---- instructions ---------------------------------------------------

    def instr(self, pc, op):
        n, vs = self.n, self.vs
        at = self.height(pc)
        if PUSH0 <= op <= PUSH32:
            assert n.const[pc] <= self.MASK, "push constant too wide"
            vs[at] = ("c", n.const[pc])
        elif 0x80 <= op <= 0x8F:
            vs[at] = vs[at - (op - 0x7F)]
        elif 0x90 <= op <= 0x9F:
            d = op - 0x8F
            vs[at - 1], vs[at - 1 - d] = vs[at - 1 - d], vs[at - 1]
        elif op == 0x50:
            del vs[at - 1]
        elif op == JUMPDEST:
            pass
        elif op == JUMP:
            dest = self.branch_dest(pc)
            if (pc, dest) in n.enter:
                self.enter(dest, at - 1)
                return
            self.flush(at - 1)
            if dest <= pc:
                self.check()
            self.e(f"j {self.here(dest)}")
            self.vs = None
        elif op == JUMPI:
            dest = self.branch_dest(pc)
            label = self.here(dest)
            if (pc, dest) in n.enter:
                # the branch is taken with the stack in its fixed
                # registers: if that is all the subroutine's arguments,
                # that is where it wants them
                if at - 2 == n.inputs[dest]:
                    label = f"J{dest}"
                else:
                    label = self.L("enter")
                    if self.plan:
                        self.enters.append((
                            label, self.enter_lines(dest, at - 2),
                            self.careful))
            refund = self.plan.refund.get(pc) if self.plan else None
            if refund:
                label = self.L("refund")
                self.stubs.append((label, refund, self.here(dest),
                                   self.careful))
            self.jumpi_item(vs.pop(at - 2), at - 2, label, dest <= pc)
        elif op == CALLSUB:
            self.call(pc)
        elif op == RETURNSUB:
            self.flush(at)
            self.epilogue()
            self.vs = None
        elif op == RETURN:
            off, ln = vs.pop(at - 1), vs.pop(at - 2)
            self.hold += self.regs(off) + self.regs(ln)
            off, ln = self.plain(off), self.plain(ln)
            self.compute(off, "t4")
            self.compute(ln, "t5")
            self.machine("t4", "t5")
            self.expand_span("t4", "t5")
            self.check()
            self.e("la a0, MEM", "add a0, a0, t4", "mv a1, t5",
                   "call __rt_return")
            self.vs = None
        elif op in (REVERT, STOP):
            self.check()
            self.e("call __rt_revert" if op == REVERT else "call __rt_stop")
            self.vs = None
        elif op == 0x36:
            self.cdsize(self.define(at))
        else:
            self.alu(pc, op, at)

    def based_call(self, dest, k, i, net):
        """Call dest with the frame in its fixed registers and dest's
        frame given a base: its arguments go up to that base, if they
        are not there already, and its results come back down."""
        up = self.lo_of(dest) - (self.lo + k)
        assert up >= 0
        if up:
            for j in reversed(range(i)):
                self.v(f"mv {self.r(k + j + up)}, {self.r(k + j)}")
        self.e(f"jal ra, F{dest}")
        if net is None:
            self.e("j __trap_unimp")    # callee never returns: unreachable
        elif up:
            for j in range(i + net):
                self.v(f"mv {self.r(k + j)}, {self.r(k + j + up)}")

    def slide(self, k, i):               # as naive.py's, in value instructions
        for j in range(i):
            self.v(f"mv {self.r(j)}, {self.r(k + j)}")
        self.e(f"addi s0, s0, {k}")

    def call_emit(self, dest, k, i, net):
        if k:
            self.e(f"addi sp, sp, {-8 * self.WORDS * k}")
            for j in range(k):
                self.v(f"sd {self.r(j)}, {8 * j}(sp)")
            self.e(f"addi s0, s0, {k}")
            for j in range(i):
                self.v(f"mv {self.r(j)}, {self.r(k + j)}")
        self.e(f"jal ra, F{dest}")
        if net is None:
            self.e("j __trap_unimp")    # callee never returns: unreachable
            return
        if k:
            for j in reversed(range(i + net)):
                self.v(f"mv {self.r(k + j)}, {self.r(j)}")
            for j in range(k):
                self.v(f"ld {self.r(j)}, {8 * j}(sp)")
            self.e(f"addi sp, sp, {8 * self.WORDS * k}",
                   f"addi s0, s0, {-k}")

    def enter(self, dest, height):
        """Enter the subroutine at dest with no return address, from a
        frame of `height` items (naive.py, enter).  Nothing clever: the
        stack goes to its fixed registers first."""
        self.flush(height)
        self.asm += self.enter_lines(dest, height)
        self.vs = None

    def enter_lines(self, dest, height):
        """The instructions that enter dest from a frame of `height`
        items in their fixed registers.  The jump is to J{dest}: past
        what a call does, to the tests that send a frame that may not
        fit to the careful copy."""
        n = self.n
        i, net = n.inputs[dest], n.net.get(dest)
        k = height - i
        assert k >= 0
        saved, self.asm = self.asm, []
        if net is not None and k:
            if not self.safe:
                self.e("addi s1, s1, -1")
            if self.regbase:
                self.based_call(dest, k, i, net)
            else:
                self.call_emit(dest, k, i, net)
            if not self.safe:
                self.e("addi s1, s1, 1")
            self.epilogue()
        elif self.regbase:               # the arguments, up to its base
            up = self.lo_of(dest) - self.lo
            for j in (reversed(range(i)) if up > k else range(i)):
                if up != k:
                    self.v(f"mv {self.r(up + j)}, {self.r(k + j)}")
            self.e(f"j J{dest}")
        else:
            if k:
                self.slide(k, i)
            self.e(f"j J{dest}")
        lines, self.asm = self.asm, saved
        return lines

    def jumpi_item(self, cond, height, label, backward):
        if cond[0] == "c":
            self.flush(height)
            if cond[1]:
                if backward:
                    self.check()
                self.e(f"j {label}")
            return
        if cond[0] == "r":
            cond = ("cmp", "ne", cond, ("c", 0))
        # the flush must not overwrite what the condition reads
        written = {self.r(p) for p in range(height)
                   if self.vs[p][:2] != ("r", self.r(p))}
        if written & set(self.regs(cond)):
            self.compute(cond, "t3")
            cond = ("cmp", "ne", ("r", "t3", None), ("c", 0))
        self.flush(height)
        if backward:
            self.check()
        _, kind, x, y = cond
        xr = self.operand(x, "t4")
        yr = self.operand(y, "t6")
        self.v(f"b{kind} {xr}, {yr}, {label}")
        if kind == "eq" and y == ("c", 0) and x[0] == "r":
            # not taken: x is not zero, under whatever name it has now
            self.nz |= {it[2] for it in self.vs.values()
                        if it[:2] == ("r", x[1])}

    def call(self, pc):
        n, vs = self.n, self.vs
        dest = n.callsite[pc]
        height = self.height(pc) - 1                 # sans the folded dest
        i = n.inputs[dest]
        k = height - i
        assert k >= 0, "call reaches below caller frame: outside subset"
        net = n.net.get(dest)
        info = self.simple(dest, self.pc) if self.INLINE else None
        if info and self.lo + k + info.need <= len(self.POOL):
            if not self.shift:           # not itself inside an inlined call
                self.inlined[pc] = k + info.need, info.nest, info.gas
            outer, self.shift = self.shift, k
            for at in info.body:         # the callee's instructions, here:
                if at not in n.folded:   # its frame begins at the caller's k
                    self.now += 1
                    self.hold = []
                    assert len(self.vs) == self.height(at) \
                        - (self.code[at] == CALLSUB)
                    self.instr(at, self.code[at])
            self.shift = outer
            return
        if self.regbase:                 # the callee's frame lies above ours:
            self.flush(height)           # nothing to save
            self.based_call(dest, k, i, net)
            if net is None:
                self.vs = None
            else:
                self.canonical(k + i + net)
            return
        for p in range(k):               # what must survive the call
            it = vs[p]
            if it[0] == "cmp":
                vid = self.new()
                if self.alive(vid, False):
                    d = self.free_reg(strict=True)
                    self.compute(it, d)
                    vs[p] = ("r", d, vid)
                else:
                    vs[p] = DEAD
            elif it[0] == "r" and not self.alive(it[2], False):
                vs[p] = DEAD
        saved = [p for p in range(k) if vs[p][0] == "r"]
        if saved:
            self.e(f"addi sp, sp, {-8 * self.WORDS * len(saved)}")
            for slot, p in enumerate(saved):
                self.v(f"sd {vs[p][1]}, {8 * slot}(sp)")
        if k:
            self.e(*([] if self.safe else [f"addi s0, s0, {k}"]))
        self.parallel([(vs[k + j], self.r(j)) for j in range(i)])
        self.e(f"jal ra, F{dest}")
        if net is None:
            self.e("j __trap_unimp")    # callee never returns: unreachable
            self.vs = None
            return
        after = {k + j: ("r", self.r(j), self.new()) for j in range(i + net)}
        for p in range(k):
            after[p] = ("spilled", vs[p][2]) if p in saved else vs[p]
        self.vs = vs = after
        for slot, p in enumerate(saved):
            vid = vs[p][1]
            ends = self.plan.final.get(vid) if self.plan else None
            d = self.free_reg(self.r(min(ends)) if ends else self.r(p))
            self.v(f"ld {d}, {8 * slot}(sp)")
            vs[p] = ("r", d, vid)
        if saved:
            self.e(f"addi sp, sp, {8 * self.WORDS * len(saved)}")
        if k:
            self.e(*([] if self.safe else [f"addi s0, s0, {-k}"]))

    def word_at(self, off):
        """t4: the address of the 32-byte word of memory at the offset
        `off`, an item; memory grown to hold it, and paid for.  t5 and
        t6 are lost."""
        if off[0] == "c" and off[1] <= MEM_MAX:
            self.e(f"li t6, {(off[1] + 63) >> 5}")
        else:
            self.compute(off, "t4")
            lim = self.operand(("c", MEM_MAX), "t6")     # a loop may keep it
            self.v(f"bgtu t4, {lim}, __trap_mem")
            self.machine("t4")
            self.e("addi t6, t4, 63", "srli t6, t6, 5")
        self.e("bgeu tp, t6, 1f", "jal t5, __grow", "1:", "la t6, MEM")
        if off[0] == "c" and off[1] <= MEM_MAX:
            self.e(f"li t4, {off[1]}")
        self.e("add t4, t6, t4")

    def routines(self):
        super().routines()
        self.label("__grow")             # t6 words needed, more than tp:
        self.e("sub t6, t6, tp", "add tp, tp, t6",    # 3 gas a word, and
               "sub s2, s2, t6", "sub s2, s2, t6", "sub s2, s2, t6",
               "sub t6, tp, t6", "mul t6, t6, t6", "srli t6, t6, 9",
               "add s2, s2, t6",                      # the growth of the
               "mul t6, tp, tp", "srli t6, t6, 9",    # square over 512
               "sub s2, s2, t6", "bltz s2, __trap_gas", "jr t5")

    # what touches the machine: memory and calldata.  t4 holds an offset
    # or an address; these are the 64-bit instructions' forms

    def machine(self, *regs):
        """The values in these scratch registers are wanted as machine
        words: at this width they are."""

    def cdsize(self, d):
        self.e("la t6, CALLDATA_LEN", f"ld {d}, 0(t6)")

    def cdload(self, d):
        self.e("call __cdload64", f"mv {d}, t4")

    def load_word(self, d):
        self.e(f"lbu {d}, 24(t4)")
        for j in range(1, 8):
            self.e(f"slli {d}, {d}, 8", f"lbu t5, {24 + j}(t4)",
                   f"or {d}, {d}, t5")

    def store_word(self, br):
        for j in range(24):
            self.e(f"sb zero, {j}(t4)")
        for j in range(7):
            self.e(f"srli t6, {br}, {8 * (7 - j)}", f"sb t6, {24 + j}(t4)")
        self.e(f"sb {br}, 31(t4)")

    def shift_by(self, ins, d, br, ar):
        """br shifted by ar, a register: by 64 or more, nothing is left."""
        self.e(f"sltiu t6, {ar}, 64", "neg t6, t6",
               f"{ins} {d}, {br}, {ar}", f"and {d}, {d}, t6")

    def alu(self, pc, op, at):
        vs = self.vs
        base = self.BASE.get(op)
        pops = INFO[op][0]
        if op == self.CDLOAD:
            a = vs.pop(at - 1)
            self.hold += self.regs(a)
            self.compute(self.plain(a), "t4")
            self.cdload(self.define(at - 1))
            return
        if op == self.MLOAD:                         # in line
            a = vs.pop(at - 1)
            self.hold += self.regs(a)
            self.word_at(self.plain(a))
            self.load_word(self.define(at - 1))
            return
        if op == self.MSTORE:                        # in line
            a, b = vs.pop(at - 1), vs.pop(at - 2)
            self.hold += self.regs(a) + self.regs(b)
            a, b = self.plain(a), self.plain(b)
            self.word_at(a)
            self.store_word(self.operand(b, "t5"))
            return
        if base is None:
            raise NotImplementedError(f"opcode {op:#x} at this width")
        if pops == 1:
            a = vs.pop(at - 1)
            if base == 0x15:                         # ISZERO
                if a[0] == "c":
                    vs[at - 1] = ("c", int(a[1] == 0))
                elif a[0] == "cmp":
                    vs[at - 1] = ("cmp", NEG[a[1]], a[2], a[3])
                else:
                    vs[at - 1] = ("cmp", "eq", a, ("c", 0))
            else:                                    # NOT
                assert base == 0x19
                if a[0] == "c":
                    vs[at - 1] = ("c", a[1] ^ self.MASK)
                else:
                    self.hold += self.regs(a)
                    ar = self.operand(self.plain(a), "t4")
                    d = self.define(at - 1)
                    self.v(f"not {d}, {ar}")
            return
        a, b = vs.pop(at - 1), vs.pop(at - 2)
        self.hold += self.regs(a) + self.regs(b)
        a, b = self.plain(a), self.plain(b)
        res = at - 2
        ca = a[1] if a[0] == "c" else None           # the top, if constant
        cb = b[1] if b[0] == "c" else None
        if ca is not None and cb is not None:
            vs[res] = ("c", self.evaluate(base, ca, cb))
            return
        if base in (0x10, 0x11, 0x12, 0x13, 0x14):   # comparisons stay lazy
            kind = {0x10: "ltu", 0x11: "ltu", 0x12: "lt", 0x13: "lt",
                    0x14: "eq"}[base]
            x, y = (b, a) if base in (0x11, 0x13) else (a, b)
            vs[res] = ("cmp", kind, x, y)
            return
        # one operand constant: the other unchanged, or nothing left
        c, x = (ca, b) if ca is not None else (cb, a)
        if c == 0 and base in (0x01, 0x17, 0x18) \
                or c == 1 and base == 0x02 \
                or cb == 0 and base == 0x03 or ca == 0 and base in (0x1B, 0x1C):
            vs[res] = x
            return
        if c == 0 and base in (0x02, 0x16) or cb == 0 and base in (0x04, 0x06) \
                or ca is not None and ca >= self.BITS and base in (0x1B, 0x1C):
            vs[res] = ("c", 0)
            return
        if base in (0x01, 0x16, 0x17, 0x18):         # commutative
            ins = {0x01: "add", 0x16: "and", 0x17: "or", 0x18: "xor"}[base]
            if c is not None and self.imm12(c) is not None:
                xr = self.operand(x, "t4")
                self.v(f"{ins}i {self.define(res)}, {xr}, {self.imm12(c)}")
            else:
                ar, br = self.operand(a, "t4"), self.operand(b, "t5")
                self.v(f"{ins} {self.define(res)}, {ar}, {br}")
        elif base == 0x03:                           # a - b
            if cb is not None and self.imm12(-cb) is not None:
                ar = self.operand(a, "t4")
                self.v(f"addi {self.define(res)}, {ar}, {self.imm12(-cb)}")
            else:
                ar, br = self.operand(a, "t4"), self.operand(b, "t5")
                self.v(f"sub {self.define(res)}, {ar}, {br}")
        elif base == 0x02:
            if c is not None and c & (c - 1) == 0:   # a power of two
                xr = self.operand(x, "t4")
                self.v(f"slli {self.define(res)}, {xr}, "
                       f"{c.bit_length() - 1}")
            else:
                ar, br = self.operand(a, "t4"), self.operand(b, "t5")
                self.v(f"mul {self.define(res)}, {ar}, {br}")
        elif base in (0x04, 0x06):                   # a / b, a % b
            ins = "divu" if base == 0x04 else "remu"
            ar, br = self.operand(a, "t4"), self.operand(b, "t5")
            d = self.define(res)
            if cb or self.DIV_BY_ZERO or \
                    (b[0] == "r" and b[2] in self.nz):    # a nonzero divisor
                self.v(f"{ins} {d}, {ar}, {br}")
            else:
                skip, done = self.L("dz"), self.L("dd")
                self.v(f"beqz {br}, {skip}", f"{ins} {d}, {ar}, {br}",
                       f"j {done}", f"{skip}:", f"li {d}, 0", f"{done}:")
        elif base in (0x1B, 0x1C):                   # b shifted by a
            ins = "sll" if base == 0x1B else "srl"
            if ca is not None:
                br = self.operand(b, "t5")
                self.v(f"{ins}i {self.define(res)}, {br}, {ca}")
            else:
                ar, br = self.operand(a, "t4"), self.operand(b, "t5")
                self.shift_by(ins, self.define(res), br, ar)
        else:
            raise NotImplementedError(f"opcode {op:#x} at 64-bit width")


# ----------------------------------------------------------------------
# The same compiler at 256 bits
# ----------------------------------------------------------------------
# 256-bit values
# ----------------------------------------------------------------------

SCRATCH = ["t3", "t4", "t5", "t6"]
ARITH = ("add", "sub", "mul", "divu", "remu", "and", "or", "xor",
         "sll", "srl")                           # op d, a, b
ARITHI = ("addi", "andi", "ori", "xori", "slli", "srli")
SETS = ("sltu", "slt", "sltiu", "slti", "seqz", "snez")
BRANCH = ("beq", "bne", "bltu", "bgeu", "blt", "bge", "bgtu")
MIXED = ("add", "sub", "mul", "and")     # these take one operand of 64 bits


class Opt256(Opt64):
    """Opt64 with 256-bit values.  Everything Opt64 decides is decided
    the same way.  Only its value instructions differ.

    A value that fits 64 bits is held in the machine register Opt64
    would hold it in, and a value instruction on such values is that
    instruction and a test that its result still fits.  A wider value
    is held in memory, 32 bytes to a value register (u256.c, __vreg;
    a6 points at them), and an instruction on one is a call to the
    256-bit arithmetic the interpreter uses.  A bit of a7 for each
    value register says which: set, the value is the one in memory;
    clear, the one in the machine register.  It is set just when the
    value does not fit 64 bits.

    The calls keep to the C convention, so u256.c is compiled to leave
    alone the registers that hold values (FIXED; it saves any of
    s3-s11 that it uses), and eleven of the twenty value registers of
    a frame are in memory only: a0-a5 and t0-t2, which the calls and
    the lines below use freely, a6 and a7.
    They are the middle of POOL: a frame fills it from the bottom and
    takes its temporaries from the top."""

    BITS, MASK, WORDS = 256, (1 << 256) - 1, 4
    BASE = {x: x for x in TWIN_OF.values()}
    CDLOAD, MLOAD, MSTORE = 0x35, 0x51, 0x52
    DIV_BY_ZERO = True

    POOL = ("s3 s4 s5 s6 s7 a0 a1 a2 a3 a4 a5 a6 t0 t1 t2 a7 "
            "s8 s9 s10 s11").split()
    FIXED = ["a6", "a7"] + SCRATCH               # as -ffixed for u256.c
    # a value register's bit in a7; those past bit 10 cost an
    # instruction more to test, and bit 11 two
    FLAG = ["s11", "s10", "s9", "s8"] + SCRATCH + ["s3", "s4", "s5", None,
                                                   "s6", "s7"]

    def __init__(self, code):
        super().__init__(code)
        self.leaf = set()            # a value instruction may be a call
        self.flag = self.FLAG
        self.slot = self.POOL + SCRATCH + ["zero"]       # its 32 bytes

    def prelude(self):
        super().prelude()
        self.e("la a6, __vreg", "li a7, 0")

    # ---- where a value is ----------------------------------------

    def at(self, reg, limb=0):
        return f"{32 * self.slot.index(reg) + 8 * limb}(a6)"

    def ptr(self, arg, reg):
        self.e(f"addi {arg}, a6, {32 * self.slot.index(reg)}")

    def bits(self, *regs):
        return sum(1 << self.flag.index(r) for r in set(regs)
                   if r in self.flag)

    def homed(self, *regs):
        """Has each a machine register?  (zero is one.)"""
        return all(r in self.flag or r == "zero" for r in regs)

    def unless_wide(self, regs, label):
        """Go to label if all of these are in their machine registers."""
        mask = self.bits(*regs)
        if not mask:
            self.e(f"j {label}")
        elif mask < 2048:
            self.e(f"andi t0, a7, {mask}", f"beqz t0, {label}")
        else:
            self.e(f"li t0, {mask}", "and t0, a7, t0", f"beqz t0, {label}")

    def small(self, reg):
        """The value of reg is now the one in its machine register."""
        mask = self.bits(reg)
        if 0 < mask < 2048:
            self.e(f"andi a7, a7, {-mask - 1}")
        elif mask:
            self.e(f"li t2, {-mask - 1}", "and a7, a7, t2")

    def wide(self, reg):
        """The value of reg is now the one in memory."""
        mask = self.bits(reg)
        if 0 < mask < 2048:
            self.e(f"ori a7, a7, {mask}")
        elif mask:
            self.e(f"li t2, {mask}", "or a7, a7, t2")

    def limbs(self, reg, *words):
        """Store these machine registers as the limbs of reg in memory,
        the least first; the rest are as the last."""
        words += (words[-1],) * (4 - len(words))
        for limb, word in enumerate(words):
            self.e(f"sd {word}, {self.at(reg, limb)}")

    def copy(self, src, dest):
        """Four limbs, by way of t1: src and dest give where each is."""
        for limb in range(4):
            self.e(f"ld t1, {src(limb)}", f"sd t1, {dest(limb)}")

    def in_memory(self, *regs, tested=False):
        """Put each of these values in memory, if it is not there.
        tested: t0 holds their bits of a7, and one at least is set."""
        regs = [reg for reg in dict.fromkeys(regs) if reg in self.flag]
        if tested and len(regs) == 1:
            return                               # it is the one in memory
        if tested and self.bits(*regs) < 2048:   # both are, the usual case
            self.e(f"xori t1, t0, {self.bits(*regs)}", "beqz t1, 4f")
        for reg in regs:
            if self.bits(reg) < 2048:
                self.e(f"andi t1, a7, {self.bits(reg)}")
            else:
                self.e(f"srli t1, a7, {self.flag.index(reg)}",
                       "andi t1, t1, 1")
            self.e("bnez t1, 1f")
            self.limbs(reg, reg, "zero")
            self.e("1:")
        if tested:
            self.e("4:")

    def high(self, where):
        """t0: zero if the three upper limbs at `where` are."""
        self.e(f"ld t0, {where(1)}", f"ld t1, {where(2)}", "or t0, t0, t1",
               f"ld t1, {where(3)}", "or t0, t0, t1")

    def arrived(self, d, where=None, is_wide=False):
        """A value has been put in memory, at `where` or at d's own
        place, and t0 or a0 says whether its upper limbs are zero: put
        it where d's values are kept.  is_wide: d's bit is set."""
        test = "a0"
        if where:
            self.high(where)
            test = "t0"
        mine = where or (lambda limb: self.at(d, limb))
        if d not in self.flag:
            if where:
                self.copy(where, lambda limb: self.at(d, limb))
            return
        self.e(f"bnez {test}, 2f", f"ld {d}, {mine(0)}")
        self.small(d)
        self.e("j 3f", "2:")
        if where:
            self.copy(where, lambda limb: self.at(d, limb))
        if not is_wide:
            self.wide(d)
        self.e("3:")

    def word(self, d, reg):
        """The machine word in reg is the value of d."""
        if d in self.flag:
            if d != reg:
                self.e(f"mv {d}, {reg}")
            self.small(d)
        else:
            self.limbs(d, reg, "zero")

    def lib(self, name, *args):
        """Call u256.c: an argument is a value register, passed by its
        address, or a machine word."""
        for arg, x in zip(("a0", "a1", "a2"), args):
            if x in self.slot:
                self.ptr(arg, x)
            elif isinstance(x, int):
                self.e(f"li {arg}, {x}")
            else:
                self.e(f"mv {arg}, {x}")
        self.e(f"jal ra, __u256_{name}")

    # ---- the value instructions ----------------------------------

    def v(self, *lines):
        for line in lines:
            if line.endswith(":") or line.startswith("j "):
                self.e(line)
                continue
            op, rest = line.split(None, 1)
            a = [x.strip() for x in rest.split(",")]
            if op == "mv":
                self.v_mv(*a)
            elif op == "li":
                self.v_li(a[0], int(a[1]) & self.MASK)
            elif op in ("sd", "ld"):             # saved across a call
                self.v_saved(op, a[0], 4 * int(a[1].split("(")[0]))
            elif op in ARITH:
                self.v_arith(op, *a)
            elif op in ARITHI:
                self.v_arith(op, a[0], a[1], int(a[2]))
            elif op == "not":
                self.v_arith(op, a[0], a[1], None)
            elif op in SETS:
                self.v_set(op, *a)
            elif op in ("beqz", "bnez"):
                self.v_branch("b" + op[1:3], a[0], "zero", a[1])
            elif op in BRANCH:
                self.v_branch(op, *a)
            else:
                raise NotImplementedError(f"value instruction {op}")

    def v_mv(self, d, a):
        mine = lambda limb: self.at(a, limb)     # noqa: E731
        if a == "zero":
            self.word(d, "zero")
        elif a not in self.flag:
            self.arrived(d, mine)
        else:
            self.unless_wide([a], "5f")
            self.copy(mine, lambda limb: self.at(d, limb))
            self.wide(d)
            self.e("j 6f", "5:")
            self.word(d, a)
            self.e("6:")

    def v_li(self, d, c):
        if c <= M64 and d in self.flag:
            self.e(f"li {d}, {s64(c)}")
            self.small(d)
            return
        for limb in range(4):
            part = (c >> (64 * limb)) & M64
            if part:
                self.e(f"li t1, {s64(part)}")
            self.e(f"sd {'t1' if part else 'zero'}, {self.at(d, limb)}")
        self.wide(d)

    def v_saved(self, op, reg, off):
        there = lambda limb: f"{off + 8 * limb}(sp)"     # noqa: E731
        mine = lambda limb: self.at(reg, limb)           # noqa: E731
        if op == "ld":
            self.arrived(reg, there)
        elif reg not in self.flag:
            self.copy(mine, there)
        else:
            self.unless_wide([reg], "5f")
            self.copy(mine, there)
            self.e("j 6f", "5:", f"sd {reg}, {there(0)}")
            for limb in (1, 2, 3):
                self.e(f"sd zero, {there(limb)}")
            self.e("6:")

    def quick(self, op, d, a, b):
        """The lines of `op d, a, b` for values in machine registers,
        b a register, a constant or None; and the lines for when the
        result does not fit one, which are reached at 7 and may go on
        to the call at 9.  None, None: there is no quick way."""
        e, out = [], []
        t = d if d not in (a, b) else "t1"       # the operands survive
        done = [] if t == d else [f"mv {d}, t1"]
        carry = [f"sd {t}, {self.at(d)}", "li t0, 1",
                 f"sd t0, {self.at(d, 1)}", f"sd zero, {self.at(d, 2)}",
                 f"sd zero, {self.at(d, 3)}", "W"]
        borrow = ["li t0, -1", f"sd t0, {self.at(d, 1)}",
                  f"sd t0, {self.at(d, 2)}", f"sd t0, {self.at(d, 3)}", "W"]
        two = [f"sd t0, {self.at(d)}", f"sd t1, {self.at(d, 1)}",
               f"sd zero, {self.at(d, 2)}", f"sd zero, {self.at(d, 3)}", "W"]
        nothing = [f"li {d}, 0", "S"]
        if op == "add":
            e, out = [f"add {t}, {a}, {b}", f"bltu {t}, {a}, 7b"] + done, carry
        elif op == "addi" and b >= 0:
            e, out = [f"addi {t}, {a}, {b}", f"bltu {t}, {a}, 7b"] + done, carry
        elif op == "addi":
            e = [f"addi {t}, {a}, {b}", f"bgtu {t}, {a}, 7b"] + done
            out = [f"sd {t}, {self.at(d)}"] + borrow
        elif op == "sub":
            e = [f"bltu {a}, {b}, 7b", f"sub {d}, {a}, {b}"]
            out = [f"sub t1, {a}, {b}", f"sd t1, {self.at(d)}"] + borrow
        elif op == "mul":
            e = [f"mulhu t1, {a}, {b}", "bnez t1, 7b", f"mul {d}, {a}, {b}"]
            out = [f"mul t0, {a}, {b}"] + two
        elif op in ("divu", "remu"):
            e, out = [f"beqz {b}, 7b", f"{op} {d}, {a}, {b}"], nothing
        elif op in ("and", "or", "xor"):
            e = [f"{op} {d}, {a}, {b}"]
        elif op == "andi" or op in ("ori", "xori") and b >= 0:
            e = [f"{op} {d}, {a}, {b}"]
        elif op == "slli" and 0 < b < 64:
            e = [f"srli t1, {a}, {64 - b}", "bnez t1, 7b",
                 f"slli {d}, {a}, {b}"]
            out = [f"slli t0, {a}, {b}"] + two
        elif op == "srli":
            e = [f"srli {d}, {a}, {b}" if b < 64 else f"li {d}, 0"]
        elif op == "srl":
            e = [f"sltiu t1, {b}, 64", "beqz t1, 7b", f"srl {d}, {a}, {b}"]
            out = nothing
        elif op == "sll":
            e = [f"sltiu t1, {b}, 64", "beqz t1, 7b", f"sll t1, {a}, {b}",
                 f"srl t2, t1, {b}", f"bne t2, {a}, 7b", f"mv {d}, t1"]
            out = ["M", "j 9b"]
        elif op == "not":
            return None, [f"not t1, {a}", f"sd t1, {self.at(d)}"] + borrow
        else:
            return None, None
        return e, out

    def lib_arith(self, op, d, a, b):
        if op in ("slli", "srli") and 0 < b < 64:
            self.lib(op[:3] + "b", d, a, b)
        elif op == "addi":
            self.lib("add64" if b >= 0 else "sub64", d, a, abs(b))
        else:
            self.lib(op, d, a, *([] if b is None else [b]))

    def v_arith(self, op, d, a, b):
        regs = [a] + ([b] if isinstance(b, str) else [])
        e, out = self.quick(op, d, a, b) if self.homed(d, *regs) \
            else (None, None)
        if out is None and e is None:            # the call alone
            self.in_memory(*regs)
            self.lib_arith(op, d, a, b)
            self.arrived(d)
            return
        self.unless_wide(regs, "5f")
        mask = self.bits(*regs)
        if op == "andi" and b >= 0:              # only the least limb counts
            self.e(f"ld t1, {self.at(a)}", f"andi {d}, t1, {b}")
            self.small(d)
        elif op in MIXED and len(set(regs) & set(self.flag)) == 2 \
                and mask < 2048:
            # both in memory: the call at 9.  One: the other as it is
            self.e(f"xori t1, t0, {mask}", "beqz t1, 9f",
                   f"andi t1, t0, {self.bits(b)}", "bnez t1, 8f")
            self.mixed(op, d, a, b)
            self.e("8:")
            if op == "sub":
                self.limbs(a, a, "zero")
            else:
                self.mixed(op, d, b, a)
            self.e("9:")
            self.lib(op, d, a, b)
            self.e("10:")
            self.arrived(d)
        else:
            self.in_memory(*regs, tested=True)
            self.e("9:")
            self.lib_arith(op, d, a, b)
            self.arrived(d, is_wide=regs == [d])
        self.e("j 6f")
        if out:
            self.e("7:")
            for line in out:
                if line == "W":
                    self.wide(d)
                elif line == "S":
                    self.small(d)
                elif line == "M":
                    for reg in dict.fromkeys(regs):
                        if reg in self.flag:
                            self.limbs(reg, reg, "zero")
                else:
                    self.e(line)
            if out[-1] != "j 9b":
                self.e("j 6f")
        self.e("5:")
        if e is None:                            # not: wide from the start
            self.e("j 7b")
        else:
            self.e(*e)
            if d not in regs:
                self.small(d)
        self.e("6:")

    def mixed(self, op, d, a, b):
        """a is in memory and b in its machine register."""
        if op == "and":                          # only the least limb counts
            self.e(f"ld t1, {self.at(a)}", f"and {d}, t1, {b}")
            self.small(d)
            self.e("j 6f")
        else:
            self.ptr("a0", d), self.ptr("a1", a)
            self.e(f"mv a2, {b}", f"jal ra, __u256_{op}64", "j 10f")

    def v_set(self, op, d, a, b=None):
        """d: one or zero.  Values in machine registers are not
        negative, so the signed comparisons of them are unsigned."""
        if op in ("seqz", "snez"):
            quick = f"{op} W, {a}"
        elif op in ("sltu", "slt"):
            quick = f"sltu W, {a}, {b}"
        else:
            b = int(b)
            quick = f"sltiu W, {a}, {b}" if b >= 0 \
                else f"li W, {int(op == 'sltiu')}"
        regs = [a] + ([b] if isinstance(b, str) else [])
        w = d if d in self.flag else "t0"
        if not self.homed(*regs):
            self.slow_set(op, a, b)
            self.word(d, "a0")
            return
        self.unless_wide(regs, "5f")
        self.slow_set(op, a, b)
        self.word(d, "a0")
        self.e("j 6f", "5:", quick.replace("W", w))
        self.word(d, w)
        self.e("6:")

    def slow_set(self, op, a, b):
        """a0: one or zero, from the values in memory."""
        if op in ("seqz", "snez"):
            self.in_memory(a)
            self.high(lambda limb: self.at(a, limb))
            self.e(f"ld t1, {self.at(a)}", "or t0, t0, t1", f"{op} a0, t0")
        else:
            self.in_memory(*[x for x in (a, b) if isinstance(x, str)])
            self.lib({"sltu": "ltu", "slt": "lt", "sltiu": "ltiu",
                       "slti": "lti"}[op], a, b)

    def v_branch(self, op, x, y, label):
        if op == "bgtu":
            op, x, y = "bltu", y, x
        quick = {"blt": "bltu", "bge": "bgeu"}.get(op, op)   # as in v_set
        quick = f"{quick} {x}, {y}, {label}"
        test = {"beq": "eq", "bne": "eq", "blt": "lt", "bge": "lt",
                "bltu": "ltu", "bgeu": "ltu"}[op]
        slow = f"{'bnez' if op in ('beq', 'blt', 'bltu') else 'beqz'} " \
            f"a0, {label}"
        both = self.homed(x, y)
        if both:
            self.unless_wide([x, y], "5f")
        self.in_memory(x, y, tested=both)
        self.lib(test, x, y)
        self.e(slow)
        if both:
            self.e("j 6f", "5:", quick, "6:")

    # ---- what touches the machine --------------------------------

    def machine(self, *regs):
        """The machine's registers of these names: the values, which
        must fit them."""
        for reg in regs:
            assert reg in self.flag
            self.unless_wide([reg], "5f")
            self.high(lambda limb: self.at(reg, limb))
            self.e("bnez t0, __trap_mem", f"ld {reg}, {self.at(reg)}", "5:")

    def cdsize(self, d):
        self.e("la t6, CALLDATA_LEN", "ld t0, 0(t6)")
        self.word(d, "t0")

    def cdload(self, d):
        self.in_memory("t4")
        self.lib("cdload", d, "t4")
        self.arrived(d)

    def load_word(self, d):
        self.e("mv a1, t4")
        self.ptr("a0", d)
        self.e("jal ra, __u256_mload")
        self.arrived(d)

    def store_word(self, br):
        if self.homed(br):
            self.unless_wide([br], "5f")
        self.e("mv a0, t4")
        self.ptr("a1", br)
        self.e("jal ra, __u256_mstore")
        if self.homed(br):
            self.e("j 6f", "5:")
            super().store_word(br)
            self.e("6:")

    def shift_by(self, ins, d, br, ar):
        self.v(f"{ins} {d}, {br}, {ar}")
