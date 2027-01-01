"""Validated EVM to LLVM IR: the optimizing back end that validation
makes possible, for a chain that does not pay for compile time.

Same input as naive.py and the same recovered facts -- every destination
a constant, every instruction at one static stack offset, every
subroutine with known inputs and net effect -- emitted as LLVM IR
instead of RISC-V assembly: a stack slot is an alloca, a subroutine is
a function, a jump is a branch.  mem2reg turns the slots into SSA
values, the inliner removes the calls, and the rest of -O2 does what it
does.  The metering is emitted as in naive.py -- every block's gas
charge, the same sums, and the charge for memory as it grows -- and so
are the checks validation cannot retire, stack overflow and return
depth once per call; what the optimizer makes of them is in README.md.

Width 64 types the twins as i64 on i256 slots -- trunc, operate, zext
-- and leaves the narrowing to the optimizer.  Width 256 is the same
code on i256; 256-bit division takes the JIT's one-limb path and traps
otherwise, since there is no compiler-rt to link.  The output links
against runtime.c exactly as the JIT output does.

Pipeline (see harness.py): opt -O2, llc -O2 -mtriple=riscv64, then the
cross gcc assembles and links.  Compilation itself is not counted:
that is the point of the cell.

Subset and placeholder opcodes as in naive.py.
"""
import sys

from naive import (annotate, block_gas, block_need, INFO, TWIN_OF, GAS_LIMIT,
                 JUMP, JUMPI, JUMPDEST, CALLSUB, CALLDEST, RETURNSUB,
                 PUSH0, PUSH32, STOP, RETURN, REVERT, OUTER)

MEM_MAX = (1 << 20) - 32
TRAPS = (("depth", "return stack overflow"), ("ovf", "stack overflow"),
         ("gas", "out of gas"), ("mem", "memory out of range"),
         ("unimp", "unimplemented in translator subset"))


class Fn:
    """Text of one IR function: SSA numbering, labels, terminator state."""

    def __init__(self, header):
        self.lines = [header + " {"]
        self.k = 0
        self.terminated = True
        self.cur = None                              # current block's label

    def tmp(self):
        self.k += 1
        return f"%t{self.k}"

    def fresh(self, hint):
        self.k += 1
        return f"{hint}{self.k}"

    def emit(self, line):
        self.lines.append("  " + line)
        self.terminated = line.startswith(("br ", "ret ", "unreachable"))

    def op(self, text):
        t = self.tmp()
        self.emit(f"{t} = {text}")
        return t

    def label(self, name):
        self.lines.append(f"{name}:")
        self.terminated = False
        self.cur = name

    def goto(self, name):
        """Fall through to a block unless the current one has ended."""
        if not self.terminated:
            self.emit(f"br label %{name}")

    def text(self):
        return "\n".join(self.lines + ["}", ""])


class TranslateLLVM:
    def __init__(self, code, width):
        assert width in (64, 256)
        self.code, self.width = code, width
        self.n = annotate(code)
        self.gas = block_gas(code, self.n)
        self.need = block_need(code, self.n)
        if self.n.maxh[OUTER] > 1024:
            raise NotImplementedError("the top level overflows the stack")
        self.fns = []
        self.grouping()

    # -- module ----------------------------------------------------------

    def grouping(self):
        """A jump or a fall into a CALLDEST enters a subroutine without
        a call (naive.py, annotate and enter).  Where naive.py makes that a
        jump -- the subroutine entered never returns, or nothing of the
        frame stays beneath its arguments -- the two subroutines are
        made one function here, the jump a branch within it: so a
        state machine is a loop, however long it runs.  A function of
        several subroutines takes the entry to begin at as an argument,
        and keeps the base of its frame in a slot, since an entry with
        items left beneath moves it up.  Top-level code enters a
        subroutine once at most, and calls it."""
        n = self.n
        group = {e: e for e in n.inputs if e is not OUTER}

        def find(e):
            while group[e] != e:
                group[e] = group[group[e]]
                e = group[e]
            return e
        merged = set()
        for (src, dest), off in n.enter.items():
            e = OUTER if src is None else n.entry[src]
            if e is OUTER or self.kept(src, dest) and \
                    n.net.get(dest) is not None:
                continue                 # a call
            group[find(e)] = find(dest)
            merged |= {e, dest}
        self.group = {}                  # entry -> its function's first
        self.members = {}
        for e in merged:
            self.group[e] = find(e)
        for e, g in self.group.items():
            self.members.setdefault(g, []).append(e)

    def kept(self, src, dest):
        """The items of the frame beneath the arguments, on entering
        the subroutine at dest from the instruction at src."""
        n = self.n
        e = OUTER if src is None else n.entry[src]
        return n.inputs[e] + n.enter[(src, dest)] - n.inputs[dest]

    def translate(self):
        n = self.n
        self.function(OUTER)
        entries = sorted(p for p in n.offset if self.code[p] == CALLDEST
                         and (p not in self.group or self.group[p] == p))
        for pc in entries:
            self.function(pc)
        for pc in entries:               # the careful copies: see naive.py
            self.function(pc, careful=True)
        return "\n".join([self.header()] + [f.text() for f in self.fns] +
                         [self.helpers()])

    def header(self):
        lines = ["; generated by llvm.py",
                 "@MEM = external global [1048576 x i8], align 32",
                 "@MWORDS = internal global i64 0",
                 "@CALLDATA = external global i8",
                 "@CALLDATA_LEN = external constant i64",
                 "declare void @__rt_return(ptr, i64) noreturn",
                 "declare void @__rt_stop() noreturn",
                 "declare void @__rt_revert() noreturn",
                 "declare void @__rt_trap(ptr) noreturn", ""]
        for name, msg in TRAPS:
            lines.append(f'@.msg_{name} = private constant '
                         f'[{len(msg) + 1} x i8] c"{msg}\\00"')
        return "\n".join(lines) + "\n"

    def ret_type(self, entry):
        """A subroutine returns the gas remaining and its frame; a
        function of several, the longest frame any of them returns."""
        n = self.n
        items = max(0 if n.net.get(e) is None else n.inputs[e] + n.net[e]
                    for e in self.members.get(self.group.get(entry), [entry]))
        return "{" + ", ".join(["i64"] + ["i256"] * items) + "}"

    def callee(self, f, dest, careful, base, depth, gas, args):
        """The call of the subroutine at dest: its function, with the
        entry and the arguments its other subroutines take, if it has
        others."""
        n = self.n
        g = self.group.get(dest)
        which = ""
        if g is not None:
            which = f", i32 {dest}"
            most = max(n.inputs[e] for e in self.members[g])
            args = args + ["undef"] * (most - len(args))
        return (f"call {self.ret_type(dest)} "
                f"@{'C' if careful else 'F'}{dest if g is None else g}"
                f"(i64 {base}, i64 {depth}, i64 {gas}{which}"
                + "".join(f", i256 {a}" for a in args) + ")")

    # -- one function per subroutine -------------------------------------

    def function(self, entry, careful=False):
        n, code = self.n, self.code
        members = self.members.get(self.group.get(entry), [entry])
        several = entry in self.group
        pcs = sorted(pc for pc in n.offset if n.entry[pc] in members)
        b = max(n.inputs[e] for e in members)
        nslots = max(n.inputs[e] + n.maxh[e] for e in members)
        self.cur, self.careful, self.several = entry, careful, several
        if entry is OUTER:
            f = Fn("define void @evm_entry()")
            first = 0
        else:
            args = "".join(f", i256 %in{j}" for j in range(b))
            which = ", i32 %which" if several else ""
            f = Fn(f"define internal {self.ret_type(entry)} "
                   f"@{'C' if careful else 'F'}{entry}"
                   f"(i64 %base, i64 %depth, i64 %gas0{which}{args})")
            first = entry
        self.fns.append(f)
        f.label("entry")
        for s in range(nslots):
            f.emit(f"%s{s} = alloca i256")
        f.emit("%gasp = alloca i64")
        if entry is OUTER:
            f.emit(f"store i64 {GAS_LIMIT}, ptr %gasp")
            base, depth = "0", "0"
            if (None, 0) in n.enter:     # the code begins in a subroutine
                self.enter(f, None, 0, 0, base, depth)
        elif several:
            f.emit("%basep = alloca i64")
            f.emit("store i64 %base, ptr %basep")
            f.emit("store i64 %gas0, ptr %gasp")
            depth = f.op("add i64 %depth, 1")
            self.check(f, f"icmp ugt i64 {depth}, 1024", "depth")
            f.emit("switch i32 %which, label %trap_unimp [" + " ".join(
                f"i32 {e}, label %E{e}" for e in sorted(members)) + "]")
            for e in sorted(members):    # begin at e, with its arguments
                f.label(f"E{e}")
                for j in range(n.inputs[e]):
                    f.emit(f"store i256 %in{j}, ptr %s{j}")
                if not careful:
                    self.roomy(f, e, "%base", "%depth", "%gas0",
                               [f"%in{j}" for j in range(n.inputs[e])])
                f.emit(f"br label %B{e}")
            base = None                  # in %basep
        else:
            f.emit("store i64 %gas0, ptr %gasp")
            for j in range(b):
                f.emit(f"store i256 %in{j}, ptr %s{j}")
            # the two checks validation cannot retire, once per call
            depth = f.op("add i64 %depth, 1")
            self.check(f, f"icmp ugt i64 {depth}, 1024", "depth")
            if not careful:              # if the deepest path may not fit,
                tight = f.op(f"icmp ugt i64 %base, {1024 - nslots}")
                f.emit(f"br i1 {tight}, label %tight, label %roomy")
                f.label("tight")         # the careful copy runs instead
                ty = self.ret_type(entry)
                r = f.op(f"tail call {ty} @C{entry}"
                         f"(i64 %base, i64 %depth, i64 %gas0{args})")
                f.emit(f"ret {ty} {r}")
                f.label("roomy")
            base = "%base"
        if not f.terminated:
            f.emit(f"br label %B{first}")
        for pc in pcs:
            op = code[pc]
            if pc in self.gas:                       # block leader
                f.goto(f"B{pc}")
                f.label(f"B{pc}")
                if careful:              # does this block fit?
                    self.check(f, f"icmp ugt i64 {self.base(f, base)}, "
                               f"{1024 - self.need[pc]}", "ovf")
                self.gas_check(f, self.gas[pc])
            if op == CALLDEST or pc in n.folded:
                continue
            self.instr(f, pc, op, base, depth)
            nxt = pc + 1                 # a fall into another subroutine
            if not f.terminated and (pc, nxt) in n.enter:
                self.enter(f, pc, nxt, n.inputs[n.entry[pc]]
                           + n.enter[(pc, nxt)], base, depth)
        if not f.terminated:                         # ran off the end
            f.emit("call void @__rt_stop()")
            f.emit("unreachable")
        for name, _ in TRAPS:
            f.label(f"trap_{name}")
            f.emit(f"call void @__rt_trap(ptr @.msg_{name})")
            f.emit("unreachable")

    def base(self, f, base):
        """The base of the frame: an argument, or kept in a slot by a
        function of several subroutines."""
        return f.op("load i64, ptr %basep") if base is None else base

    def roomy(self, f, e, base, depth, gas, args):
        """In a fast copy of a function of several subroutines, about
        to begin the one at e: if its deepest path may not fit, the
        careful copy runs instead."""
        n = self.n
        tight = f.op(f"icmp ugt i64 {base}, "
                     f"{1024 - (n.inputs[e] + n.maxh[e])}")
        yes, no = f.fresh("tight"), f.fresh("roomy")
        f.emit(f"br i1 {tight}, label %{yes}, label %{no}")
        f.label(yes)
        ty = self.ret_type(e)
        r = f.op("tail " + self.callee(f, e, True, base, depth, gas, args))
        f.emit(f"ret {ty} {r}")
        f.label(no)

    def enter(self, f, src, dest, height, base, depth):
        """Enter the subroutine at dest, with no return address, from a
        frame of `height` items: the three cases of naive.py's enter."""
        n = self.n
        i, net = n.inputs[dest], n.net.get(dest)
        k = height - i
        g = f.op("load i64, ptr %gasp")
        if self.cur is OUTER:            # once, and it never returns
            f.op(self.callee(f, dest, False, k, -1, g,
                             [self.ld(f, k + j) for j in range(i)]))
            f.emit("unreachable")
            return
        if net is not None and k:        # called, uncounted; then return
            cb = f.op(f"add i64 {self.base(f, base)}, {k}")
            ty, mine = self.ret_type(dest), self.ret_type(self.cur)
            r = f.op(self.callee(f, dest, False, cb, "%depth", g,
                                 [self.ld(f, k + j) for j in range(i)]))
            v = f.op(f"insertvalue {mine} undef, i64 "
                     f"{f.op(f'extractvalue {ty} {r}, 0')}, 0")
            for j in range(k):
                v = f.op(f"insertvalue {mine} {v}, i256 {self.ld(f, j)}, "
                         f"{j + 1}")
            for j in range(i + net):
                x = f.op(f"extractvalue {ty} {r}, {j + 1}")
                v = f.op(f"insertvalue {mine} {v}, i256 {x}, {k + j + 1}")
            f.emit(f"ret {mine} {v}")
            return
        assert self.several and self.group[dest] == self.group[self.cur]
        if k:                            # the arguments down, the base up
            for j in range(i):
                self.st(f, j, self.ld(f, k + j))
            f.emit(f"store i64 "
                   f"{f.op(f'add i64 {self.base(f, base)}, {k}')}, "
                   f"ptr %basep")
        if not self.careful:
            self.roomy(f, dest, self.base(f, base), "%depth", g,
                       [self.ld(f, j) for j in range(i)])
        f.emit(f"br label %B{dest}")

    def check(self, f, cond, trap):
        c = f.op(cond)
        ok = f.fresh("ok")
        f.emit(f"br i1 {c}, label %trap_{trap}, label %{ok}")
        f.label(ok)

    def gas_check(self, f, amount):
        """Charge a basic block's gas -- the metering a mainnet
        translator cannot omit, and the optimizer cannot remove."""
        g = f.op("load i64, ptr %gasp")
        g = f.op(f"sub i64 {g}, {amount}")
        f.emit(f"store i64 {g}, ptr %gasp")
        self.check(f, f"icmp slt i64 {g}, 0", "gas")

    # -- instructions ----------------------------------------------------

    def ld(self, f, slot):
        return f.op(f"load i256, ptr %s{slot}")

    def st(self, f, slot, v):
        f.emit(f"store i256 {v}, ptr %s{slot}")

    def instr(self, f, pc, op, base, depth):
        n = self.n
        at = n.inputs[n.entry[pc]] + n.offset[pc]   # one past the top
        if PUSH0 <= op <= PUSH32:
            self.st(f, at, str(n.const[pc]))
        elif 0x80 <= op <= 0x8F:
            self.st(f, at, self.ld(f, at - (op - 0x7F)))
        elif 0x90 <= op <= 0x9F:
            d = op - 0x8F
            a, bd = self.ld(f, at - 1), self.ld(f, at - 1 - d)
            self.st(f, at - 1, bd)
            self.st(f, at - 1 - d, a)
        elif op in (0x50, JUMPDEST):
            pass
        elif op == JUMP:
            dest = self.branch_dest(pc)
            if (pc, dest) in n.enter:
                self.enter(f, pc, dest, at - 1, base, depth)
            else:
                f.emit(f"br label %B{dest}")
        elif op == JUMPI:
            dest = self.branch_dest(pc)
            c = f.op(f"icmp ne i256 {self.ld(f, at - 2)}, 0")
            taken, on = f"B{dest}", f"B{pc + 1}"
            if (pc, dest) in n.enter:
                taken = f.fresh("enter")
            if (pc, pc + 1) in n.enter:  # and falls into one
                on = f.fresh("enter")
            f.emit(f"br i1 {c}, label %{taken}, label %{on}")
            if (pc, dest) in n.enter:
                f.label(taken)
                self.enter(f, pc, dest, at - 2, base, depth)
            if (pc, pc + 1) in n.enter:
                f.label(on)
                self.enter(f, pc, pc + 1, at - 2, base, depth)
        elif op == CALLSUB:
            self.call(f, pc, base, depth)
        elif op == RETURNSUB:
            self.ret(f, pc, at)
        elif op == RETURN:
            off = f.op(f"trunc i256 {self.ld(f, at - 1)} to i64")
            ln = f.op(f"trunc i256 {self.ld(f, at - 2)} to i64")
            end = f.op(f"add i64 {off}, {ln}")       # no bytes, no growth
            none = f.op(f"icmp eq i64 {ln}, 0")
            end = f.op(f"select i1 {none}, i64 0, i64 {end}")
            f.op(f"call i64 @expand(i64 {end}, i64 "
                 f"{f.op('load i64, ptr %gasp')})")
            p = f.op(f"getelementptr i8, ptr @MEM, i64 {off}")
            f.emit(f"call void @__rt_return(ptr {p}, i64 {ln})")
            f.emit("unreachable")
        elif op == REVERT:
            f.emit("call void @__rt_revert()")
            f.emit("unreachable")
        elif op == STOP:
            f.emit("call void @__rt_stop()")
            f.emit("unreachable")
        elif op == 0x36:
            v = f.op("load i64, ptr @CALLDATA_LEN")
            self.st(f, at, f.op(f"zext i64 {v} to i256"))
        else:
            self.alu(f, op, at)

    def branch_dest(self, pc):
        n, code = self.n, self.code
        for back in range(1, 34):                    # the folded PUSH
            if pc - back in n.const and pc - back + \
                    (code[pc - back] - 0x5E) == pc:
                return n.const[pc - back]
        raise AssertionError("unfolded branch in valid code?")

    def call(self, f, pc, base, depth):
        n = self.n
        dest = n.callsite[pc]
        h = n.offset[pc] - 1                         # sans the folded dest
        b = n.inputs[n.entry[pc]]
        i = n.inputs[dest]
        k = b + h - i                                # caller items kept
        assert k >= 0, "call reaches below caller frame: outside subset"
        net = n.net.get(dest)
        args = [self.ld(f, k + j) for j in range(i)]
        g = f.op("load i64, ptr %gasp")
        cb = self.base(f, base)
        cb = cb if k == 0 else f.op(f"add i64 {cb}, {k}")
        r = f.op(self.callee(f, dest, False, cb, depth, g, args))
        if net is None:                              # callee never returns
            f.emit("unreachable")
            return
        g = f.op(f"extractvalue {self.ret_type(dest)} {r}, 0")
        f.emit(f"store i64 {g}, ptr %gasp")
        for j in range(i + net):
            self.st(f, k + j,
                    f.op(f"extractvalue {self.ret_type(dest)} {r}, {j + 1}"))

    def ret(self, f, pc, at):
        ty = self.ret_type(self.cur)
        v = f.op(f"insertvalue {ty} undef, i64 "
                 f"{f.op('load i64, ptr %gasp')}, 0")
        for j in range(at):                          # the whole frame
            v = f.op(f"insertvalue {ty} {v}, i256 {self.ld(f, j)}, {j + 1}")
        f.emit(f"ret {ty} {v}")

    # -- arithmetic and data ---------------------------------------------

    def alu(self, f, op, at):
        narrow = op in TWIN_OF or op in (0xE0, 0xE1, 0xE2)
        base = TWIN_OF.get(op, op)
        ty = "i64" if narrow else "i256"
        pops = INFO[op][0]
        a = self.ld(f, at - 1)                       # top
        b = self.ld(f, at - 2) if pops == 2 else None
        if narrow:
            a = f.op(f"trunc i256 {a} to i64")
            if b is not None:
                b = f.op(f"trunc i256 {b} to i64")
        if op in (0xE0, 0x35):
            r = f.op(f"call {ty} @cdload{self.width}({ty} {a})")
        elif op in (0xE1, 0x51):                     # the gas left, the word
            both = f"{{i64, {ty}}}"
            g = f.op("load i64, ptr %gasp")
            got = f.op(f"call {both} @mload{self.width}({ty} {a}, i64 {g})")
            g = f.op(f"extractvalue {both} {got}, 0")
            f.emit(f"store i64 {g}, ptr %gasp")
            r = f.op(f"extractvalue {both} {got}, 1")
        elif op in (0xE2, 0x52):
            g = f.op("load i64, ptr %gasp")
            g = f.op(f"call i64 @mstore{self.width}({ty} {a}, {ty} {b}, "
                     f"i64 {g})")
            f.emit(f"store i64 {g}, ptr %gasp")
            return
        elif base == 0x01:
            r = f.op(f"add {ty} {a}, {b}")
        elif base == 0x02:
            r = f.op(f"mul {ty} {a}, {b}")
        elif base == 0x03:
            r = f.op(f"sub {ty} {a}, {b}")
        elif base in (0x04, 0x06):
            r = self.divmod(f, base, ty, a, b)
        elif base in (0x10, 0x11, 0x12, 0x13, 0x14):
            pred = {0x10: "ult", 0x11: "ugt", 0x12: "slt", 0x13: "sgt",
                    0x14: "eq"}[base]
            r = f.op(f"icmp {pred} {ty} {a}, {b}")
            r = f.op(f"zext i1 {r} to {ty}")
        elif base == 0x15:
            r = f.op(f"icmp eq {ty} {a}, 0")
            r = f.op(f"zext i1 {r} to {ty}")
        elif base in (0x16, 0x17, 0x18):
            sym = {0x16: "and", 0x17: "or", 0x18: "xor"}[base]
            r = f.op(f"{sym} {ty} {a}, {b}")
        elif base == 0x19:
            r = f.op(f"xor {ty} {a}, -1")
        elif base in (0x1B, 0x1C):                   # shift by top
            sym = "shl" if base == 0x1B else "lshr"
            ok = f.op(f"icmp ult {ty} {a}, {64 if narrow else 256}")
            s = f.op(f"{sym} {ty} {b}, {a}")
            r = f.op(f"select i1 {ok}, {ty} {s}, {ty} 0")
        else:
            raise NotImplementedError(f"opcode {op:#x} in LLVM subset")
        if narrow:
            r = f.op(f"zext i64 {r} to i256")
        self.st(f, at - pops, r)

    def divmod(self, f, base, ty, a, b):
        """EVM division: by zero gives zero.  At 256 bits only the
        one-limb case, as in naive.py; wider operands trap."""
        insn = "udiv" if base == 0x04 else "urem"
        if ty == "i256":
            hi = f.op(f"or i256 {a}, {b}")
            hi = f.op(f"lshr i256 {hi}, 64")
            self.check(f, f"icmp ne i256 {hi}, 0", "unimp")
            a = f.op(f"trunc i256 {a} to i64")
            b = f.op(f"trunc i256 {b} to i64")
        z = f.op(f"icmp eq i64 {b}, 0")
        do, done, pred = f.fresh("div"), f.fresh("divdone"), f.cur
        f.emit(f"br i1 {z}, label %{done}, label %{do}")
        f.label(do)
        q = f.op(f"{insn} i64 {a}, {b}")
        f.emit(f"br label %{done}")
        f.label(done)
        r = f.op(f"phi i64 [ {q}, %{do} ], [ 0, %{pred} ]")
        if ty == "i256":
            r = f.op(f"zext i64 {r} to i256")
        return r

    # -- memory and calldata, as IR functions the inliner may absorb ------

    def helpers(self):
        out = [self.h_expand()]
        for width in (64, 256):
            out.append(self.h_mload(width))
            out.append(self.h_mstore(width))
            out.append(self.h_cdload(width))
        return "\n".join(out)

    @staticmethod
    def bound(f, off_ty, off):
        """Offset must fit 64 bits and leave room for a 32-byte word,
        as naive.py checks; returns the i64 offset."""
        if off_ty == "i256":
            hi = f.op(f"lshr i256 {off}, 64")
            c = f.op(f"icmp ne i256 {hi}, 0")
            f.emit(f"br i1 {c}, label %trap, label %fits")
            f.label("fits")
            off = f.op(f"trunc i256 {off} to i64")
        c = f.op(f"icmp ugt i64 {off}, {MEM_MAX}")
        f.emit(f"br i1 {c}, label %trap, label %go")
        f.label("go")
        return off

    @staticmethod
    def h_expand():
        """Memory must reach byte %end: the gas left once it does.
        Growing it costs 3 gas a word, and the square of the words
        over 512."""
        f = Fn("define internal i64 @expand(i64 %end, i64 %gas)")
        f.label("entry")
        need = f.op(f"lshr i64 {f.op('add i64 %end, 31')}, 5")
        have = f.op("load i64, ptr @MWORDS")
        c = f.op(f"icmp ugt i64 {need}, {have}")
        f.emit(f"br i1 {c}, label %grow, label %done")
        f.label("grow")
        f.emit(f"store i64 {need}, ptr @MWORDS")
        cost = f.op(f"mul i64 {f.op(f'sub i64 {need}, {have}')}, 3")
        new = f.op(f"lshr i64 {f.op(f'mul i64 {need}, {need}')}, 9")
        old = f.op(f"lshr i64 {f.op(f'mul i64 {have}, {have}')}, 9")
        cost = f.op(f"sub i64 {f.op(f'add i64 {cost}, {new}')}, {old}")
        g = f.op(f"sub i64 %gas, {cost}")
        c = f.op(f"icmp slt i64 {g}, 0")
        f.emit(f"br i1 {c}, label %trap, label %paid")
        f.label("paid")
        f.emit(f"ret i64 {g}")
        f.label("done")
        f.emit("ret i64 %gas")
        f.label("trap")
        f.emit("call void @__rt_trap(ptr @.msg_gas)")
        f.emit("unreachable")
        return f.text()

    def h_mload(self, width):
        ty = f"i{width}"
        f = Fn(f"define internal {{i64, {ty}}} @mload{width}"
               f"({ty} %off, i64 %gas)")
        f.label("entry")
        off = self.bound(f, ty, "%off")
        g = f.op(f"call i64 @expand(i64 {f.op(f'add i64 {off}, 32')}, "
                 f"i64 %gas)")
        lo = 32 - width // 8                         # first byte of the value
        acc = "0"
        for i in range(width // 8):
            p = f.op(f"getelementptr i8, ptr @MEM, i64 "
                     f"{f.op(f'add i64 {off}, {lo + i}')}")
            v = f.op(f"load i8, ptr {p}")
            v = f.op(f"zext i8 {v} to {ty}")
            sh = width - 8 * (i + 1)
            if sh:
                v = f.op(f"shl {ty} {v}, {sh}")
            acc = f.op(f"or {ty} {acc}, {v}")
        both = f"{{i64, {ty}}}"
        r = f.op(f"insertvalue {both} undef, i64 {g}, 0")
        r = f.op(f"insertvalue {both} {r}, {ty} {acc}, 1")
        f.emit(f"ret {both} {r}")
        f.label("trap")
        f.emit("call void @__rt_trap(ptr @.msg_mem)")
        f.emit("unreachable")
        return f.text()

    def h_mstore(self, width):
        ty = f"i{width}"
        f = Fn(f"define internal i64 @mstore{width}"
               f"({ty} %off, {ty} %v, i64 %gas)")
        f.label("entry")
        off = self.bound(f, ty, "%off")
        g = f.op(f"call i64 @expand(i64 {f.op(f'add i64 {off}, 32')}, "
                 f"i64 %gas)")
        for i in range(32):                          # the whole word
            p = f.op(f"getelementptr i8, ptr @MEM, i64 "
                     f"{f.op(f'add i64 {off}, {i}')}")
            sh = 8 * (31 - i)
            if sh >= width:
                f.emit(f"store i8 0, ptr {p}")
                continue
            v = f.op(f"lshr {ty} %v, {sh}") if sh else "%v"
            v = f.op(f"trunc {ty} {v} to i8")
            f.emit(f"store i8 {v}, ptr {p}")
        f.emit(f"ret i64 {g}")
        f.label("trap")
        f.emit("call void @__rt_trap(ptr @.msg_mem)")
        f.emit("unreachable")
        return f.text()

    def h_cdload(self, width):
        """Bytes past the end of calldata read as zero; an index past
        2^64 reads all zero (naive.py's `far` path)."""
        ty = f"i{width}"
        f = Fn(f"define internal {ty} @cdload{width}({ty} %idx)")
        f.label("entry")
        idx = "%idx"
        if width == 256:
            hi = f.op("lshr i256 %idx, 64")
            c = f.op(f"icmp ne i256 {hi}, 0")
            f.emit("br i1 %s, label %%far, label %%near" % c)
            f.label("near")
            idx = f.op("trunc i256 %idx to i64")
        ln = f.op("load i64, ptr @CALLDATA_LEN")
        lo = 32 - width // 8
        acc = "0"
        for i in range(width // 8):
            at = f.op(f"add i64 {idx}, {lo + i}")
            c = f.op(f"icmp ult i64 {at}, {ln}")
            inb, nxt, here = f.fresh("in"), f.fresh("next"), f.cur
            f.emit(f"br i1 {c}, label %{inb}, label %{nxt}")
            f.label(inb)
            p = f.op(f"getelementptr i8, ptr @CALLDATA, i64 {at}")
            v = f.op(f"load i8, ptr {p}")
            v = f.op(f"zext i8 {v} to {ty}")
            f.emit(f"br label %{nxt}")
            f.label(nxt)
            v = f.op(f"phi {ty} [ {v}, %{inb} ], [ 0, %{here} ]")
            sh = width - 8 * (i + 1)
            if sh:
                v = f.op(f"shl {ty} {v}, {sh}")
            acc = f.op(f"or {ty} {acc}, {v}")
        f.emit(f"ret {ty} {acc}")
        if width == 256:
            f.label("far")
            f.emit("ret i256 0")
        return f.text()


def translate_llvm(code, width):
    return TranslateLLVM(code, width).translate()


if __name__ == "__main__":
    # python3 llvm.py <kernel substring> [64|256]: the IR, for reading
    from harness import KERNELS, compile_yul, compile_yul64
    which = sys.argv[1] if len(sys.argv) > 1 else "mul"
    width = int(sys.argv[2]) if len(sys.argv) > 2 else 64
    for name, src, *_ in KERNELS:
        if which in name:
            code = (compile_yul64 if width == 64 else compile_yul)(src, "7979")
            print(translate_llvm(code, width))
            break
