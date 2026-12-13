"""Entering a subroutine without a call: a JUMP, a JUMPI or a fall into
a CALLDEST.  The compiler in ../yul-compiler emits none of these, so
the programs here are assembled by hand.  With them, a subroutine that
takes its arguments from its caller's caller, and one that halts.  Each must give run7979.py's
result in every cell, complete with exactly the gas run7979.py says
it uses and trap with one less, and stop at the stack limit where the
stack interpreter does.

    python3 enter_test.py [index ...]      the programs to check; all if none
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "yul-compiler"))

import asm                                          # noqa: E402
import naive                                        # noqa: E402
import stream                                       # noqa: E402
import opt                                          # noqa: E402
import harness as H                                 # noqa: E402
import gas_exact as G                               # noqa: E402
from run7979 import execute                         # noqa: E402



def assemble(text, wide=True):
    return asm.assemble(text, "256" if wide else "64")


OUT = "push0 mstore push 32 push0 return"

PROGRAMS = [
    ("a tail call", 20, """
        push0 calldataload push @A callsub """ + OUT + """
     A: calldest push 1 add push @B jump        ; A(x) = B(x + 1)
     B: calldest dup1 add returnsub             ; B(y) = 2y
    """),
    ("a halt block entered at four depths", 9, """
        push0 calldataload                           ; x
        dup1 iszero push @FAIL jumpi                 ; beneath: 1
        push 5
        push 1 dup3 sub iszero push @FAIL jumpi      ; beneath: 2
        push 7
        push 2 dup4 sub iszero push @FAIL jumpi      ; beneath: 3
        add add
        push @S callsub """ + OUT + """
     S: calldest dup1 push 15 sub iszero push @FAIL jumpi returnsub
  FAIL: calldest push 99 """ + OUT + """
    """),
    ("the same, halting from the first depth", 0, None),
    ("the same, halting from the second", 1, None),
    ("the same, halting from the third", 2, None),
    ("the same, halting from a subroutine", 3, None),
    ("a jump that keeps an item beneath", 20, """
        push0 calldataload push @A callsub add """ + OUT + """
     A: calldest dup1 push 3 add push @B jump   ; A(x) = x, B(x + 3)
     B: calldest dup1 add returnsub
    """),
    ("a chain from the top level", 20, """
        push0 calldataload push @A jump
     A: calldest push 1 add push @B jump
     B: calldest dup1 add """ + OUT + """
    """),
    ("a fall into the next subroutine", 20, """
        push0 calldataload push @A callsub push @B callsub """ + OUT + """
     A: calldest push 1 add                     ; and on into B
     B: calldest dup1 add returnsub
    """),
    ("a conditional tail call, taken", 20, """
        push0 calldataload push @A callsub """ + OUT + """
     A: calldest dup1 push @B jumpi push 1 add returnsub
     B: calldest dup1 add returnsub
    """),
    ("the same, not taken", 0, None),
    ("the code starts at a CALLDEST", 20, """
     T: calldest push0 calldataload push @B callsub """ + OUT + """
     B: calldest dup1 add returnsub
    """),
    ("a return point that is a CALLDEST", 20, """
        push0 calldataload push @S callsub
   FIN: calldest """ + OUT + """
     S: calldest push 1 add returnsub
    """),
    ("arguments from the caller's caller", 20, """
        push 5 push0 calldataload push @A callsub """ + OUT + """
     A: calldest push @B callsub returnsub      ; A has nothing of its own
     B: calldest add returnsub
    """),
    ("a called subroutine that halts", 1, """
        push0 calldataload push @S callsub """ + OUT + """
     S: calldest dup1 push @H jumpi returnsub
     H: jumpdest push 99 """ + OUT + """
    """),
    ("the same, returning", 0, None),
    ("5000 turns of two subroutines that jump to each other", 5000, """
        push 0 push0 calldataload push @LOOP callsub """ + OUT + """
  LOOP: calldest dup1 iszero push @DONE jumpi push @STEP jump
  STEP: calldest swap1 dup2 add swap1 push 1 swap1 sub push @LOOP jump
  DONE: jumpdest pop returnsub
    """),
]

# A subroutine that enters itself with one more item beneath each time,
# and never returns: the stack must overflow where the interpreter's does.
GROWS = """
        push0 calldataload push @G jump
     G: calldest dup1 iszero push @END jumpi
        push 7 swap1 push 1 swap1 sub push @G jump
   END: jumpdest """ + OUT


def table(code):
    return stream.Stream64(code, stream.loop_table(code))


def cells(c256, c64, cd, gas=None):
    """{cell: a function building its binary}, at a gas limit if given."""
    def tr(tag, cls, code):
        if gas is None:
            return lambda: H.build(tag, code, cd, cls(code).translate())
        return lambda: G.translated(tag, cls, code, cd, gas)

    def it(tag, code, width=None):
        if gas is None:
            return lambda: H.build(tag, code, cd, ir_width=width)
        return lambda: G.interpreter(tag, code, cd, gas, width)

    def ll(tag, code, width):
        if gas is None:
            return lambda: H.build_llvm(tag, code, cd, width)
        return lambda: G.compiled(tag, code, cd, gas, width)

    out = {
        "interp/256": it("en_i", c256), "interp/64": it("en_i", c64),
        "ir/256": it("en_r", c256, 256), "ir/64": it("en_r", c64, 64),
        "naive/256": tr("en_j", naive.Translate256, c256),
        "naive/64": tr("en_j", naive.Translate64, c64),
        "jit, no loop table/64": tr("en_s", stream.Stream64, c64),
        "jit/256": tr("en_u", lambda c: stream.Stream256(
            c, stream.loop_table(c, opt.Opt256)), c256),
        "jit/64": tr("en_t", table, c64),
    }
    if H.HAVE_LLVM:
        out["llvm/256"] = ll("en_l", c256, 256)
        out["llvm/64"] = ll("en_l", c64, 64)
    return out


def run(build):
    try:
        return H.run_binary(build())
    except (NotImplementedError, AssertionError, KeyError) as e:
        return f"{type(e).__name__}: {str(e).splitlines()[0][:60]}"


def main(argv):
    H.compile_objects()
    only = {a for a in argv[1:] if not a.startswith("cells=")}
    pick = [a[6:].split(",") for a in argv[1:] if a.startswith("cells=")]

    def chosen(d):
        return {c: b for c, b in d.items()
                if not pick or any(c.startswith(p) for p in pick[0])}
    wrong, text = 0, None
    for k, (name, arg, src) in enumerate(PROGRAMS):
        text = src or text
        if only and str(k) not in only:
            continue
        c256, c64 = assemble(text), assemble(text, wide=False)
        cd = H.word(arg)
        status, out, gas = execute(c256, cd, gas_limit=10**10)
        assert status == "return", status
        want = {256: out.hex(),
                64: H.word(int.from_bytes(out, "big") & H.MASK64).hex()}
        bad = []
        less = chosen(cells(c256, c64, cd, gas - 1))
        for cell, build in chosen(cells(c256, c64, cd, gas)).items():
            width = 64 if cell.endswith("/64") else 256
            at, below = run(build), run(less[cell])
            if (at, below) != (want[width], G.TRAP):
                bad.append(f"{cell}: {at[-40:]!r} with {gas}, "
                           f"{below[-40:]!r} with one less")
        wrong += len(bad)
        print(f"{'PASS' if not bad else 'FAIL'}  {k:2d} {name}: "
              f"{int.from_bytes(out, 'big')}, gas {gas}" +
              "".join("\n      " + b for b in bad), flush=True)

    if not only or "grows" in only:
        c256, c64 = assemble(GROWS), assemble(GROWS, wide=False)

        def halts(n):
            return H.run_binary(H.build("en_i", c256, H.word(n))) \
                .startswith("trap")
        lo, hi = 1, 4096
        assert halts(hi) and not halts(lo)
        while lo < hi:
            mid = (lo + hi) // 2
            lo, hi = (lo, mid) if halts(mid) else (mid + 1, hi)
        bad = {}
        for n in range(lo - 4, lo + 3):
            want = H.run_binary(H.build("en_i", c256, H.word(n)))
            for cell, build in chosen(cells(c256, c64, H.word(n))).items():
                did = run(build)
                same = (did.startswith("trap") if want.startswith("trap")
                        else did[-16:] == want[-16:])
                if not same:
                    bad.setdefault(cell, []).append((n, did[-40:]))
        wrong += len(bad)
        print(f"{'PASS' if not bad else 'FAIL'}  a subroutine that enters "
              f"itself one deeper each time: the interpreter first halts "
              f"at {lo}" + "".join(
                  f"\n      {cell} differs at {ns[0][0]}..{ns[-1][0]}: "
                  f"{ns[0][1]!r}" for cell, ns in bad.items()), flush=True)
    return wrong


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
