"""A better translator: jit.py's Translate64 with the simple
optimizations a baseline compiler makes.  Two passes over the code,
each linear in its size: the first learns what the second needs to
know ahead of time, the second emits.  jit.py stays as it is, the
naive baseline these are measured against.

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
  * A call to a subroutine that is one straight run to its RETURNSUB,
    and calls only such subroutines, is not made.  The callee's
    instructions are translated in place, on the caller's frame, and
    their gas joins the block's charge.
  * Gas is charged per block, as in jit.py, but checked less often:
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
    such charge in the subset (jit.py, expand), and it is checked
    where it is made.  The subset has no instruction that touches
    state or observes gas, so that rule is stated here and not
    exercised.

The two limits are tested as in jit.py: once per call, with a careful
copy of each subroutine that tests block by block for the call that
fails.  The tests at a subroutine's entry cover what it inlines; the
careful copy tests an inlined call's depth at the head of its block.
"""
import bisect
from collections import Counter

from jit import (Translate64, REGS64, INFO, TWIN_OF, JUMP, JUMPI, JUMPDEST,
                 CALLSUB, CALLDEST, RETURNSUB, PUSH0, PUSH32, STOP, RETURN,
                 REVERT, OUTER, evm_gas, size_of)

M64 = (1 << 64) - 1
POOL = [r for r in REGS64 if r != "t3"]     # t3: a saved branch condition
NEG = {"ltu": "geu", "geu": "ltu", "lt": "ge", "ge": "lt",
       "eq": "ne", "ne": "eq"}
DEAD = ("dead",)
HOIST_MAX = 4          # constants kept in registers through one loop
HOIST_SLACK = 3        # registers left free above the loop's frame
HOIST_DEPTH = 4        # loops deep that a loop may be and keep constants
INLINE_MAX = 100       # EVM instructions in one inlined call, callees and all


def s64(v):
    return v - (1 << 64) if v >> 63 else v


def imm12(v):
    """v as a 12-bit signed immediate, or None."""
    v = s64(v & M64)
    return v if -2048 <= v < 2048 else None


def fold(base, a, b):
    """The 64-bit twin `base` on constants: a is the top of the stack."""
    if base == 0x01: return (a + b) & M64
    if base == 0x02: return (a * b) & M64
    if base == 0x03: return (a - b) & M64
    if base == 0x04: return a // b if b else 0
    if base == 0x06: return a % b if b else 0
    if base == 0x10: return int(a < b)
    if base == 0x11: return int(a > b)
    if base == 0x12: return int(s64(a) < s64(b))
    if base == 0x13: return int(s64(a) > s64(b))
    if base == 0x14: return int(a == b)
    if base == 0x16: return a & b
    if base == 0x17: return a | b
    if base == 0x18: return a ^ b
    if base == 0x1B: return (b << a) & M64 if a < 64 else 0
    if base == 0x1C: return b >> a if a < 64 else 0
    raise NotImplementedError(hex(base))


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

    def r(self, idx):
        assert 0 <= idx < len(POOL), f"frame needs slot {idx}: too deep"
        return POOL[idx]

    # ---- the two passes ----------------------------------------------

    MERGE = True           # a loop's exit test and the block after it
                           # charged together
    HOIST = True           # a loop's constants kept in registers
    INLINE = True          # straight-line subroutines translated in place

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
        self.asm, hot = self.cold, self.asm      # the careful copies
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
        """As jit.py's, but the two tests cover what the subroutine
        inlines as well: if its deepest path may not fit the stack,
        or its deepest inlined call the return stack, the careful copy
        runs instead.  The three lines that hold the bounds are noted,
        for a translator that learns them later."""
        n = self.n
        need, nest = n.inputs[pc] + n.maxh[pc], 0
        if self.plan:
            need = max(need, self.plan.subneed.get(pc, 0))
            nest = self.plan.subnest.get(pc, 0)
        self.e("addi sp, sp, -8", "sd ra, 0(sp)", "addi s1, s1, 1")
        self.label(f"J{pc}")             # where a jump enters: see enter()
        self.patches.append((pc, len(self.asm)))
        self.e(*self.bounds(pc, need, nest))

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
            regs = [r for r in reversed(POOL) if r not in busy
                    and POOL.index(r) >= top + HOIST_SLACK]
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

    DEFER_GAS = True       # False: check at every block, as jit.py does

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
            self.e(f"li {reg}, {c}")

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
        for r in reversed(POOL):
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
        self.e(f"li {scratch}, {item[1]}")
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
                self.e(f"mv {d}, {item[1]}")
        elif item[0] == "c":
            self.e(f"li {d}, {item[1]}")
        else:
            _, kind, x, y = item
            if kind in ("eq", "ne"):
                set_ = "seqz" if kind == "eq" else "snez"
                if y == ("c", 0):
                    self.e(f"{set_} {d}, {self.operand(x, 't4')}")
                else:
                    xr, yr = self.operand(x, "t4"), self.operand(y, "t4")
                    self.e(f"xor t6, {xr}, {yr}", f"{set_} {d}, t6")
                return
            ins = "sltu" if kind in ("ltu", "geu") else "slt"
            if y[0] == "c" and x[0] == "r" and imm12(y[1]) is not None \
                    and (ins == "slt" or 0 <= imm12(y[1])):
                self.read(x)
                self.e(f"{ins.replace('slt', 'slti')} {d}, {x[1]}, "
                       f"{imm12(y[1])}")
            else:
                xr, yr = self.operand(x, "t4"), self.operand(y, "t4")
                self.e(f"{ins} {d}, {xr}, {yr}")
            if kind in ("geu", "ge"):
                self.e(f"xori {d}, {d}, 1")

    def parallel(self, moves):
        """Emit item -> register for every (item, register), as if all
        at once.  t5 breaks a cycle of registers."""
        moves = [(it, d) for it, d in moves if it[:2] != ("r", d)]
        while moves:
            for i, (it, d) in enumerate(moves):
                if not any(d in self.regs(o) for j, (o, _) in
                           enumerate(moves) if j != i):
                    self.compute(it, d)
                    del moves[i]
                    break
            else:
                assert not any("t5" in self.regs(o) for o, _ in moves)
                victim = moves[0][1]             # a register still needed
                self.e(f"mv t5, {victim}")

                def sub(x):
                    return ("r", "t5", x[2]) if x[:2] == ("r", victim) else x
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
            assert n.const[pc] <= M64, "push constant too wide"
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
            d = self.define(at)
            self.e("la t6, CALLDATA_LEN", f"ld {d}, 0(t6)")
        else:
            self.alu(pc, op, at)

    def enter(self, dest, height):
        """Enter the subroutine at dest with no return address, from a
        frame of `height` items (jit.py, enter).  Nothing clever: the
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
            self.e("addi s1, s1, -1")
            self.call_emit(dest, k, i, net)
            self.e("addi s1, s1, 1")
            self.epilogue()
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
        self.e(f"b{kind} {xr}, {yr}, {label}")

    def call(self, pc):
        n, vs = self.n, self.vs
        dest = n.callsite[pc]
        height = self.height(pc) - 1                 # sans the folded dest
        i = n.inputs[dest]
        k = height - i
        assert k >= 0, "call reaches below caller frame: outside subset"
        net = n.net.get(dest)
        info = self.simple(dest, self.pc) if self.INLINE else None
        if info and k + info.need <= len(POOL):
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
            self.e(f"addi sp, sp, {-8 * len(saved)}")
            for slot, p in enumerate(saved):
                self.e(f"sd {vs[p][1]}, {8 * slot}(sp)")
        if k:
            self.e(f"addi s0, s0, {k}")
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
            self.e(f"ld {d}, {8 * slot}(sp)")
            vs[p] = ("r", d, vid)
        if saved:
            self.e(f"addi sp, sp, {8 * len(saved)}")
        if k:
            self.e(f"addi s0, s0, {-k}")

    def alu(self, pc, op, at):
        vs = self.vs
        base = TWIN_OF.get(op)
        pops = INFO[op][0]
        if op in (0xE0, 0xE1):                       # CALLDATALOAD64, MLOAD64
            a = vs.pop(at - 1)
            self.hold += self.regs(a)
            self.compute(self.plain(a), "t4")
            self.e("call __cdload64" if op == 0xE0 else "call __mload64")
            d = self.define(at - 1)
            self.e(f"mv {d}, t4")
            return
        if op == 0xE2:                               # MSTORE64
            a, b = vs.pop(at - 1), vs.pop(at - 2)
            self.hold += self.regs(a) + self.regs(b)
            a, b = self.plain(a), self.plain(b)
            self.compute(a, "t4")
            self.compute(b, "t5")
            self.e("call __mstore64")
            return
        if base is None:
            raise NotImplementedError(f"opcode {op:#x} at 64-bit width")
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
                    vs[at - 1] = ("c", a[1] ^ M64)
                else:
                    self.hold += self.regs(a)
                    ar = self.operand(self.plain(a), "t4")
                    d = self.define(at - 1)
                    self.e(f"not {d}, {ar}")
            return
        a, b = vs.pop(at - 1), vs.pop(at - 2)
        self.hold += self.regs(a) + self.regs(b)
        a, b = self.plain(a), self.plain(b)
        res = at - 2
        ca = a[1] if a[0] == "c" else None           # the top, if constant
        cb = b[1] if b[0] == "c" else None
        if ca is not None and cb is not None:
            vs[res] = ("c", fold(base, ca, cb))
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
                or ca is not None and ca >= 64 and base in (0x1B, 0x1C):
            vs[res] = ("c", 0)
            return
        if base in (0x01, 0x16, 0x17, 0x18):         # commutative
            ins = {0x01: "add", 0x16: "and", 0x17: "or", 0x18: "xor"}[base]
            if c is not None and imm12(c) is not None:
                xr = self.operand(x, "t4")
                self.e(f"{ins}i {self.define(res)}, {xr}, {imm12(c)}")
            else:
                ar, br = self.operand(a, "t4"), self.operand(b, "t5")
                self.e(f"{ins} {self.define(res)}, {ar}, {br}")
        elif base == 0x03:                           # a - b
            if cb is not None and imm12(-cb) is not None:
                ar = self.operand(a, "t4")
                self.e(f"addi {self.define(res)}, {ar}, {imm12(-cb)}")
            else:
                ar, br = self.operand(a, "t4"), self.operand(b, "t5")
                self.e(f"sub {self.define(res)}, {ar}, {br}")
        elif base == 0x02:
            if c is not None and c & (c - 1) == 0:   # a power of two
                xr = self.operand(x, "t4")
                self.e(f"slli {self.define(res)}, {xr}, "
                       f"{c.bit_length() - 1}")
            else:
                ar, br = self.operand(a, "t4"), self.operand(b, "t5")
                self.e(f"mul {self.define(res)}, {ar}, {br}")
        elif base in (0x04, 0x06):                   # a / b, a % b
            ins = "divu" if base == 0x04 else "remu"
            ar, br = self.operand(a, "t4"), self.operand(b, "t5")
            d = self.define(res)
            if cb:                                   # a known nonzero divisor
                self.e(f"{ins} {d}, {ar}, {br}")
            else:
                skip, done = self.L("dz"), self.L("dd")
                self.e(f"beqz {br}, {skip}", f"{ins} {d}, {ar}, {br}",
                       f"j {done}", f"{skip}:", f"li {d}, 0", f"{done}:")
        elif base in (0x1B, 0x1C):                   # b shifted by a
            ins = "sll" if base == 0x1B else "srl"
            if ca is not None:
                br = self.operand(b, "t5")
                self.e(f"{ins}i {self.define(res)}, {br}, {ca}")
            else:
                ar, br = self.operand(a, "t4"), self.operand(b, "t5")
                d = self.define(res)
                self.e(f"sltiu t6, {ar}, 64", "neg t6, t6",
                       f"{ins} {d}, {br}, {ar}", f"and {d}, {d}, t6")
        else:
            raise NotImplementedError(f"opcode {op:#x} at 64-bit width")
