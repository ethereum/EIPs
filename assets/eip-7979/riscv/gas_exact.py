"""Every cell must run out of gas exactly where the EVM does.  For each
kernel and each example, run7979.py gives the gas the program uses;
each cell must complete with that limit and trap with one less.  The
interpreters run the legacy compilation and the rest the 7979 one, so
there are two references; the 64-bit code is charged as the 256-bit.

    python3 gas_exact.py [index ...]      the programs to check; all if none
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
import llvm                                         # noqa: E402
from compile import compile_yul                     # noqa: E402
from evm64 import compile_yul64                     # noqa: E402
from ir import translate_ir                         # noqa: E402
from run7979 import execute                         # noqa: E402
from test_translator import EXAMPLES                # noqa: E402

TRAP = "trap: out of gas"

# Ten calls of seven calls each in one block.
EXTRA = [("many calls in a block", """{
    mstore(0, g(calldataload(0)))
    return(0, 32)
    function f0(x) -> r { r := add(x, 1) }
    function f1(x) -> r { r := f0(f0(x)) }
    function f2(x) -> r { r := f1(f1(x)) }
    function g(x) -> r { r := f2(f2(f2(f2(f2(f2(f2(f2(f2(f2(x)))))))))) }
}""")]


def interpreter(tag, code, calldata, limit, ir_width=None):
    """An interpreter binary with its gas limit compiled in."""
    obj = os.path.join(H.BUILD, f"{tag}.o")
    src = "interp.c" if ir_width is None else "interp_ir.c"
    flags = ["-DWIDTH64"] if ir_width == 64 else []
    r = H.sh(H.GCC + H.CFLAGS + [f"-DGAS_LIMIT={limit}UL", "-I", H.BUILD,
                                 "-c", "-o", obj] + flags +
             [os.path.join(HERE, src)])
    assert r.returncode == 0, r.stderr
    pd = os.path.join(H.BUILD, f"{tag}_pd.c")
    with open(pd, "w") as f:
        f.write(H.prog_data(code, calldata))
    parts = [pd, os.path.join(H.BUILD, "runtime.o"), obj]
    if ir_width is not None:
        pi = os.path.join(H.BUILD, f"{tag}_ir.c")
        with open(pi, "w") as f:
            f.write(translate_ir(code))
        parts.append(pi)
    out = os.path.join(H.BUILD, tag)
    r = H.sh(H.GCC + H.CFLAGS + ["-I", H.BUILD, "-o", out] + parts)
    assert r.returncode == 0, r.stderr
    return out


def translated(tag, cls, code, calldata, limit):
    jit.GAS_LIMIT = aot.GAS_LIMIT = limit      # each module's prelude reads its own
    try:
        return H.build(tag, code, calldata, cls(code).translate())
    finally:
        jit.GAS_LIMIT = aot.GAS_LIMIT = 10_000_000_000


def with_table(code):
    return stream.Stream64(code, stream.loop_table(code))



def compiled(tag, code, calldata, limit, width):
    llvm.GAS_LIMIT = limit
    try:
        return H.build_llvm(tag, code, calldata, width)
    finally:
        llvm.GAS_LIMIT = 10_000_000_000


def main(argv):
    H.compile_objects()
    programs = [(name, src, cd, H.word(oracle(n, H.MASK64)).hex())
                for name, src, cd, oracle, n in H.KERNELS]
    programs += [(name, src, cd, None) for name, src, cases in EXAMPLES
                 for cd, _ in cases]
    programs += [(name, src, H.word(3), None) for name, src in EXTRA]
    wrong = 0
    for k, (name, src, cd, narrow) in enumerate(programs):
        if argv[1:] and str(k) not in argv[1:]:
            continue
        leg256, new256 = compile_yul(src, "legacy"), compile_yul(src, "7979")
        leg64, new64 = compile_yul64(src, "legacy"), compile_yul64(src, "7979")
        status, out, legacy = execute(leg256, cd, gas_limit=10**10)
        status, out, valid = execute(new256, cd, gas_limit=10**10)
        assert status == "return"
        want256 = out.hex()
        want64 = narrow or H.word(int.from_bytes(out, "big")
                                  & H.MASK64).hex()
        cells = [
            ("interp/256", legacy, want256,
             lambda g: interpreter("ge_i", leg256, cd, g)),
            ("interp/64", legacy, want64,
             lambda g: interpreter("ge_i", leg64, cd, g)),
            ("ir/256", valid, want256,
             lambda g: interpreter("ge_r", new256, cd, g, 256)),
            ("ir/64", valid, want64,
             lambda g: interpreter("ge_r", new64, cd, g, 64)),
            ("jit/256", valid, want256,
             lambda g: translated("ge_j", jit.Translate256, new256, cd, g)),
            ("jit/64", valid, want64,
             lambda g: translated("ge_j", jit.Translate64, new64, cd, g)),
            ("stream/64", valid, want64,
             lambda g: translated("ge_s", stream.Stream64, new64, cd, g)),
            ("table/64", valid, want64,
             lambda g: translated("ge_t", with_table, new64, cd, g)),
            ("aot/256", valid, want256,
             lambda g: translated("ge_a", aot.Translate256, new256, cd, g)),
            ("aot/64", valid, want64,
             lambda g: translated("ge_a", aot.Translate64, new64, cd, g)),
        ]
        if H.HAVE_LLVM:
            cells.append(("llvm/256", valid, want256,
                          lambda g: compiled("ge_l", new256, cd, g, 256)))
            cells.append(("llvm/64", valid, want64,
                          lambda g: compiled("ge_l", new64, cd, g, 64)))
        bad = []
        for cell, gas, want, build in cells:
            at, below = H.run_binary(build(gas)), H.run_binary(build(gas - 1))
            if (at, below) != (want, TRAP):
                bad.append(f"{cell}: {at[-12:]!r} with {gas}, "
                           f"{below[-20:]!r} with one less")
        wrong += len(bad)
        print(f"{'PASS' if not bad else 'FAIL'}  {k:2d} {name:22s} gas"
              f" {legacy:7d} legacy, {valid:7d} valid" +
              "".join("\n      " + b for b in bad), flush=True)
    return wrong


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
