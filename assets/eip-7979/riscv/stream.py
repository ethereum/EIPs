"""The streaming JIT: opt.py's compiler in one forward pass, at 64
bits (Stream64) and at 256 (Stream256).

opt.py runs its emitter over the whole code twice, the first time to
learn what the second needs to know ahead of time.  Most of what it
learns lies no further ahead than the end of the block being
translated.  This translator looks that far and no further.  It takes
the code in order, a block at a time: it runs the emitter over the
block once to look ahead and once to emit, and it never reads past
the first instruction of the next block.

A label is a jump destination or a CALLDEST.  A block is a run of
instructions that control enters only at the first and leaves only at
the last.  It begins at the start of the code, at a label, or after a
JUMPI; it ends with a JUMP, a JUMPI, a RETURNSUB or a halt, or before
the next label.  A CALLSUB does not end it: the call returns to the
next instruction or not at all.

From the block the translator learns

  * where each value is last read, and where it sits when the block
    ends;
  * the gas of each run of instructions from one CALLSUB to the next.

What lies further ahead it takes from tables made once, when the code
is validated.  A client can keep them from deploy, as it keeps its
JUMPDEST analysis today.  One it must have:

  * at each jump destination, the stack offset;
  * of each subroutine, how far below its entry it reaches, its net
    stack effect, and its highest stack offset.

The other it can do without.  It is what opt.py plans for the loops
(loop_table, below):

  * of a loop whose exit test and the block after it are charged
    together, the gas of that block;
  * of a loop that keeps constants in registers, where it ends, the
    constants, and their registers.

With the loop table this translator emits what opt.py emits.  Without
it a constant a loop needs in a register is loaded where it is used,
every time around, and the exit test and the block after it are
charged apart.  The check before a backward jump needs no table: the
jump itself says which way it goes.

A call is inlined, as in opt.py, if its subroutine has already
arrived.  The bounds a subroutine's entry tests cover what it inlines,
so they are not known until the subroutine has been seen, and are
patched then.  Forward branches are left to the assembler here; a
translator that emitted machine code would patch each when its label
arrived.

The class asserts what it claims.  The code, and every table with an
entry per instruction, can be read only as far as the code has
arrived.  An instruction that is not a label needs no stack offset
from the table: the translator has counted the items (opt.py, step).
The blocks' gas must add up to naive.py's, and the gas in the loop
table must be the gas found.  stream_test.py requires the output to
be, byte for byte, what opt.py emits: with its loop planning off when
there is no loop table, and as it stands when there is.
"""
import bisect
import struct

from naive import (INFO, JUMP, JUMPI, CALLSUB, CALLDEST, RETURNSUB, STOP,
                 RETURN, REVERT, OUTER, evm_gas, size_of)
from opt import Opt64, Opt256, Plan, POOL

ENDS = (JUMP, JUMPI, RETURNSUB, STOP, RETURN, REVERT)
LOOP = "<HHHB"         # head, end, gas, number of constants


def loop_table(code, two_pass=None):
    """What opt.py plans for the loops of `code`, in the bytes a client
    would keep.  A loop is here if its head pays for the block its
    exit test falls into (gas: that block's) or if it keeps constants
    in registers (end: its last instruction; then for each constant
    its register, its length in bytes, and its value)."""
    two_pass = (two_pass or Opt64)(code)
    two_pass.translate()
    plan = two_pass.plan
    leaders = sorted(pc for pc in two_pass.gas if pc not in plan.merged)
    merged = {leaders[bisect.bisect_right(leaders, last) - 1]: gas
              for last, gas in plan.refund.items()}
    hoists = {head: (end, consts) for head, end, consts in plan.hoists}
    table = bytearray()
    for head in sorted(set(merged) | set(hoists)):
        end, consts = hoists.get(head, (0, {}))
        table += struct.pack(LOOP, head, end, merged.get(head, 0),
                             len(consts))
        for const, reg in consts.items():
            value = const.to_bytes(max(1, (const.bit_length() + 7) // 8),
                                   "little")
            table += bytes([two_pass.POOL.index(reg), len(value)]) + value
    return bytes(table)


def deploy_table(code):
    """The table the translator must have, in the bytes a client would
    keep: of each jump destination its pc and the height of the frame
    there; of each subroutine its pc, inputs, net stack effect (or
    that it does not return) and highest offset.  Stream64 reads these
    from naive.py's annotate() rather than from here; this is for the
    size."""
    n = Opt64(code).n
    table = bytearray()
    for dest in sorted(n.dests):
        table += struct.pack("<HH", dest, n.inputs[n.entry[dest]]
                             + n.offset[dest])
    for entry in sorted(e for e in n.inputs if e is not OUTER):
        table += struct.pack("<HHhH", entry, n.inputs[entry],
                             n.net.get(entry, -0x8000), n.maxh[entry])
    return bytes(table)


class SoFar(dict):
    """A table with an entry per instruction, readable only as far as
    the code has arrived."""

    def __init__(self, table, stream):
        super().__init__(table)
        self.stream = stream

    def ok(self, pc):
        assert pc <= self.stream.far, \
            f"look-ahead: instruction {pc} read with the code at {self.stream.far}"

    def __getitem__(self, pc):
        self.ok(pc)
        return super().__getitem__(pc)

    def __contains__(self, pc):
        self.ok(pc)
        return super().__contains__(pc)

    def get(self, pc, default=None):
        self.ok(pc)
        return super().get(pc, default)


class Arriving:
    """The code, readable only as far as it has arrived."""

    def __init__(self, code, stream):
        self.code, self.stream = code, stream
        self.prefixed = getattr(code, "prefixed", False)

    def __len__(self):
        return len(self.code)

    def __getitem__(self, pc):
        assert isinstance(pc, int) and pc <= self.stream.far, \
            f"look-ahead: code at {pc} read with the code at {self.stream.far}"
        return self.code[pc]

    def raw(self, pc):
        assert pc <= self.stream.far
        return self.code.raw(pc)


class Stream64(Opt64):

    def __init__(self, code, loops=b""):
        super().__init__(code)           # annotate(): done at deploy
        n = self.n
        self.whole_gas, self.gas = self.gas, {}
        self.whole_need, self.need = self.need, {}
        self.reached = sorted(n.offset)
        # kept from deploy: n.dests, n.inputs, n.net, n.maxh, and the
        # stack offset at each destination
        self.labels = sorted(n.dests | {e for e in n.inputs if e is not OUTER})
        # and the loop table, if there is one
        self.merged, self.hoists, at = {}, [], 0
        while at < len(loops):
            head, end, gas, count = struct.unpack_from(LOOP, loops, at)
            at += struct.calcsize(LOOP)
            consts = {}
            for _ in range(count):
                reg, size = loops[at], loops[at + 1]
                consts[int.from_bytes(loops[at + 2:at + 2 + size],
                                      "little")] = self.POOL[reg]
                at += 2 + size
            if gas:
                self.merged[head] = gas
            if consts:
                self.hoists.append((head, end, consts))
        self.schedule(self.hoists)
        # everything else arrives with the code
        self.far = -1
        self.code = Arriving(code, self)
        n.offset, n.entry = SoFar(n.offset, self), SoFar(n.entry, self)
        n.const, n.callsite = SoFar(n.const, self), SoFar(n.callsite, self)
        n.folded = SoFar(dict.fromkeys(n.folded), self)

    # ---- the code as it arrives ----------------------------------------

    def instructions(self):
        """Each instruction that execution can reach, in the order of
        the code.  Where control does not go on, the next one reached
        is the next label."""
        code, n, pc = self.code, self.n, 0
        while pc < len(code):
            self.far = pc
            yield pc
            op = code[pc]
            nxt = pc + size_of(code, pc)
            if INFO[op][2] or (op == CALLSUB
                               and n.net.get(n.callsite[pc]) is None):
                at = bisect.bisect_left(self.labels, nxt)
                nxt = self.labels[at] if at < len(self.labels) else len(code)
            pc = nxt

    def blocks(self):
        """The blocks, each with the pc at which the next begins: the
        one instruction of the next block that is read early."""
        code, n, block = self.code, self.n, []
        for pc in self.instructions():
            if block and (code[block[-1]] in ENDS or code[pc] == CALLDEST
                          or pc in n.dests):
                yield block, pc
                block = []
            block.append(pc)
        yield block, None

    def block_gas(self, block):
        """naive.py's block_gas and block_need, of one block."""
        code, n, gas, need = self.code, self.n, {}, {}
        for i, pc in enumerate(block):
            if i == 0 or code[block[i - 1]] == CALLSUB:
                leader = pc
                gas[leader] = need[leader] = 0
            gas[leader] += evm_gas(code[pc])
            pops, pushes, _ = INFO[code[pc]]
            need[leader] = max(need[leader], n.inputs[n.entry[pc]]
                               + n.offset[pc] + max(0, pushes - pops))
        return gas, need

    # ---- one pass --------------------------------------------------------

    def translate(self):
        self.begin()
        seen, found, needed, paid, subs = [], {}, {}, (None, 0), {}
        for block, nxt in self.blocks():
            self.gas, self.need = self.block_gas(block)
            found.update(self.gas)
            needed.update(self.need)
            first = block[0]
            start = self.vs, self.vid, self.now
            mark = len(self.asm), self.uniq, len(self.patches)
            self.plan = None
            self.emit(block, nxt)        # look ahead; the output is dropped
            plan = Plan()
            plan.seen, plan.final, plan.vids = self.seen, self.final, self.vid
            plan.charge, plan.refund, plan.hoists = dict(self.gas), {}, []
            self.fold(plan, dict(self.need))     # what the block inlines
            for sub in plan.subneed:     # and its subroutine, so far
                need, nest = subs.get(sub, (0, 0))
                subs[sub] = (max(need, plan.subneed[sub]),
                             max(nest, plan.subnest[sub]))
            if first == paid[0]:         # the loop's head paid for this
                assert plan.charge[first] == paid[1], "a stale loop table"
                plan.charge[first] = 0
            if first in self.merged:     # a loop's head pays for the next
                paid = nxt, self.merged[first]
                plan.charge[first] += paid[1]
                plan.refund[block[-1]] = paid[1]
            del self.asm[mark[0]:], self.patches[mark[2]:]
            self.uniq = mark[1]
            self.plan = plan
            self.vs, self.vid, self.now = start
            self.emit(block, nxt)        # the fast copy
            assert self.vid == plan.vids, "look-ahead and emission disagree"
            if self.n.entry[first] is not OUTER and not self.safe:
                end = self.vs
                self.vs, self.vid, self.now = start
                self.asm, hot = self.cold, self.asm
                self.careful = True
                self.emit(block, nxt)    # and the careful one
                self.asm, self.careful = hot, False
                assert (self.vs, self.vid) == (end, plan.vids)
            assert self.far == (nxt if nxt is not None else block[-1])
            seen += block
        assert seen == self.reached, "an instruction missed or met twice"
        assert found == self.whole_gas, "the blocks' gas does not add up"
        assert needed == self.whole_need, "nor does their stack"
        for pc, at in self.patches:      # a subroutine's bounds, now known
            need, nest = subs.get(pc, (0, 0))
            self.asm[at:at + 4] = [
                "\t" + line for line in self.bounds(
                    pc, max(need, self.n.inputs[pc] + self.n.maxh[pc]), nest)]
        return self.finish()

    def emit(self, block, nxt):
        """Run the emitter over one block, and over the fall into the
        next if control falls into it."""
        self.seen, self.final = {}, {}
        self.vs = dict(self.vs) if self.vs is not None else None
        if block[0] == 0 and self.code[0] == CALLDEST:
            self.arrive(0)               # the code begins in a subroutine
        for pc in block:
            self.activate(pc)
            self.step(pc)
        if nxt is not None:
            self.arrive(nxt)


class Stream256(Stream64, Opt256):
    """The same, at 256 bits: Opt256's value instructions."""
