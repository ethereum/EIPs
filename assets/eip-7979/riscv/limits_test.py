"""Every cell must stop a recursion exactly where the EVM does: at the
1024th item on the data stack, or the 1024th return address.  The
stack interpreter, which tests every push and every call, is the
reference; each program is run in every cell with arguments on both
sides of the first that halts, and each cell must return what the
reference returns or halt where it halts.

    python3 limits_test.py [index ...]     the programs to check; all if none
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "yul-compiler"))

import aot                                          # noqa: E402
import jit                                          # noqa: E402
import stream                                       # noqa: E402
import harness as H                                 # noqa: E402
from compile import compile_yul                     # noqa: E402
from evm64 import compile_yul64                     # noqa: E402
from run7979 import execute                         # noqa: E402

TREE = """
        function f0(x) -> r { r := add(x, 1) }
        function f1(x) -> r { r := f0(f0(x)) }
        function f2(x) -> r { r := f1(f1(x)) }"""

PROGRAMS = [
    ("the stack: a plain recursion", """{
        mstore(0, sum(calldataload(0)))
        return(0, 32)
        function sum(n) -> r {
            if lt(n, 1) { r := 5 leave }
            r := add(n, sum(sub(n, 1)))
        }
    }"""),
    ("the stack: the deepest path not taken", """{
        mstore(0, f(calldataload(0), 0))
        return(0, 32)
        function f(n, deep) -> r {
            if deep {
                let a := 1 let b := 2 let c := 3 let d := 4 let e := 5
                let g := 6 let h := 7 let i := 8 let j := 9 let k := 10
                let l := 11 let m := 12
                r := add(a, m) leave
            }
            if lt(n, 1) { r := 7 leave }
            r := f(sub(n, 1), 0)
        }
    }"""),
    ("the stack: calls at the bottom", """{
        mstore(0, sum(calldataload(0)))
        return(0, 32)
        function sum(n) -> r {
            if lt(n, 1) { r := f2(5) leave }
            r := add(n, sum(sub(n, 1)))
        }""" + TREE + """
    }"""),
    ("the return stack: a recursion that keeps nothing", """{
        mstore(0, calldataload(0))
        down()
        return(0, 32)
        function down() {
            if mload(0) { mstore(0, sub(mload(0), 1)) down() }
        }
    }"""),
    ("the return stack: calls at the bottom", """{
        mstore(0, calldataload(0))
        down()
        return(0, 32)
        function down() {
            if mload(0) { mstore(0, sub(mload(0), 1)) down() leave }
            mstore(0, f2(mload(0)))
        }""" + TREE + """
    }"""),
]


def outcomes(c256, c64, calldata):
    """What each cell does: the returndata, or the trap."""
    cells = {
        "interp/256": H.build("lt_i", c256, calldata),
        "interp/64": H.build("lt_j", c64, calldata),
        "ir/256": H.build("lt_r", c256, calldata, ir_width=256),
        "ir/64": H.build("lt_s", c64, calldata, ir_width=64),
        "jit/256": H.build("lt_a", c256, calldata,
                           jit.Translate256(c256).translate()),
        "jit/64": H.build("lt_b", c64, calldata,
                          jit.Translate64(c64).translate()),
        "stream/64": H.build("lt_s", c64, calldata,
                             stream.Stream64(c64).translate()),
        "table/64": H.build("lt_t", c64, calldata, stream.Stream64(
            c64, stream.loop_table(c64)).translate()),
        "aot/256": H.build("lt_c", c256, calldata,
                           aot.Translate256(c256).translate()),
        "aot/64": H.build("lt_d", c64, calldata,
                          aot.Translate64(c64).translate()),
    }
    if H.HAVE_LLVM:
        cells["llvm/256"] = H.build_llvm("lt_k", c256, calldata, 256)
        cells["llvm/64"] = H.build_llvm("lt_l", c64, calldata, 64)
    out = {cell: H.run_binary(path) for cell, path in cells.items()}
    status, data, _ = execute(c256, calldata, gas_limit=10**10)
    out["run7979.py"] = data.hex() if status == "return" else "trap: " + status
    return out


def main(argv):
    H.compile_objects()
    wrong = 0
    for k, (name, src) in enumerate(PROGRAMS):
        if argv[1:] and str(k) not in argv[1:]:
            continue
        c256, c64 = compile_yul(src, "7979"), compile_yul64(src, "7979")

        def halts(n):
            return H.run_binary(H.build("lt_i", c256, H.word(n))) \
                .startswith("trap")
        lo, hi = 1, 4096                 # the first argument that halts
        assert halts(hi) and not halts(lo)
        while lo < hi:
            mid = (lo + hi) // 2
            lo, hi = (lo, mid) if halts(mid) else (mid + 1, hi)
        bad = {}
        for n in range(lo - 8, lo + 3):
            got = outcomes(c256, c64, H.word(n))
            want = got["interp/256"]
            for cell, did in got.items():
                same = (did.startswith("trap") if want.startswith("trap")
                        else did == want)
                if not same:
                    bad.setdefault(cell, []).append(n)
        wrong += len(bad)
        print(f"{'PASS' if not bad else 'FAIL'}  {name}: the interpreter"
              f" first halts at {lo}" + "".join(
                  f"\n      {cell} differs at {ns[0]}..{ns[-1]}"
                  for cell, ns in bad.items()), flush=True)
    return wrong


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
