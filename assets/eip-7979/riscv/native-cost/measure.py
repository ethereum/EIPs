"""The native cost of naive translation, and the size of compiled code.

    python3 measure.py

First correctness: naive64 must emit, byte for byte, the assembly
naive.py emits, on the kernels, the examples, the programs of
enter_test.py and three large programs.  Then the time naive64 takes
on the large programs, in nanoseconds per byte of EVM code.  Then, if
the RISC-V toolchain is present, the machine code each compiler emits
per byte of EVM code.
"""
import os
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import tables                                 # noqa: E402  (sets the path)
import asm                                    # noqa: E402
import enter_test                             # noqa: E402
import harness                                # noqa: E402
import naive                                  # noqa: E402
import opt                                    # noqa: E402
import stream                                 # noqa: E402
from evm64 import compile_yul, compile_yul64  # noqa: E402

TMP = tempfile.mkdtemp()
NAIVE = os.path.join(TMP, "naive64")


def big(k, compile=None):
    """A large valid program: k copies of four of the kernels' functions
    under different names, and a main that calls every one."""
    fns, calls = [], []
    for j in range(k):
        fns.append(f"""
        function chain{j}(n) -> r {{
            for {{ let i := 0 }} lt(i, n) {{ i := add(i, 1) }} {{
                r := add(mul(r, {31 + j}), i) }}
        }}
        function mix{j}(n) -> x {{
            x := {0x5851f42d4c957f2d + j}
            for {{ let i := 0 }} lt(i, n) {{ i := add(i, 1) }} {{
                x := xor(x, shl(13, x)) x := xor(x, shr(7, x))
                x := xor(x, shl(17, x)) }}
        }}
        function gcd{j}(a, b) -> g {{
            for {{}} b {{}} {{ let t := mod(a, b) a := b b := t }}
            g := a
        }}
        function sum{j}(n) -> s {{
            for {{ let i := 0 }} lt(i, n) {{ i := add(i, 1) }} {{
                mstore(mul(i, 32), add(i, {j + 1})) }}
            for {{ let i := 0 }} lt(i, n) {{ i := add(i, 1) }} {{
                s := add(s, mload(mul(i, 32))) }}
        }}""")
        calls.append(f"r := add(r, add(add(chain{j}(n), mix{j}(n)), "
                     f"add(gcd{j}(add(n, {j + 7}), {j + 3}), sum{j}(n))))")
    return (compile or compile_yul64)(
        "{ let n := calldataload(0) let r := 0 " + "\n".join(calls) +
        " mstore(0, r) return(0, 32) " + "\n".join(fns) + " }", "7979")


def programs():
    for name, src, *_ in harness.KERNELS:
        yield name, compile_yul64(src, "7979")
    for name, src, _ in harness.EXAMPLES + harness.MORE_EXAMPLES:
        yield name, compile_yul64(src, "7979")
    for item in enter_test.PROGRAMS:
        if item[2] is not None:               # None: the program before
            yield item[0], asm.assemble(item[2], "64")
    for k in (1, 40, 110):
        yield f"{k} copies", big(k)


def text_size(assembly):
    """Bytes of code and read-only data in the object the assembly makes:
    what `size` reports as text."""
    s, o = os.path.join(TMP, "t.s"), os.path.join(TMP, "t.o")
    with open(s, "w") as f:
        f.write(assembly)
    r = harness.sh(harness.GCC + ["-c", "-o", o, s])
    assert r.returncode == 0, r.stderr
    elf = open(o, "rb").read()
    shoff, = struct.unpack_from("<Q", elf, 0x28)
    shentsize, shnum = struct.unpack_from("<HH", elf, 0x3A)
    total = 0
    for i in range(shnum):
        kind, flags, _, _, size = struct.unpack_from(
            "<IQQQQ", elf, shoff + i * shentsize + 4)
        if kind == 1 and flags & 2 and not flags & 1:   # PROGBITS, ALLOC, not WRITE
            total += size
    return total


def main():
    r = subprocess.run(["gcc", "-O2", "-o", NAIVE,
                        os.path.join(HERE, "naive64.c")])
    assert r.returncode == 0
    path, same, timed = os.path.join(TMP, "tables"), 0, []
    for name, code in programs():
        want = tables.dump(code, path)
        got = subprocess.run([NAIVE, path], capture_output=True, text=True)
        assert got.stdout == want, f"{name}: naive64 differs from naive.py"
        same += 1
        if name.endswith("copies"):
            reps = max(100, 5_000_000 // len(code))
            timed.append(subprocess.run([NAIVE, path, str(reps)],
                                        capture_output=True, text=True).stdout)
    print(f"naive64 emits what naive.py emits: {same} programs")
    print("".join(timed), end="")
    if not os.path.exists(harness.GCC[0]):
        print("(no RISC-V toolchain: sizes skipped)")
        return
    stop = bytes([0])
    wide, narrow = big(40, compile_yul), big(40)
    print(f"machine code per byte of EVM code, on {len(wide)} bytes at "
          f"256 bits and {len(narrow)} at 64:")
    for name, code, translate in (
            ("naive/256", wide, lambda c: naive.Translate256(c).translate()),
            ("jit/256", wide, lambda c: stream.Stream256(
                c, stream.loop_table(c, opt.Opt256)).translate()),
            ("naive/64", narrow, lambda c: naive.Translate64(c).translate()),
            ("jit/64", narrow, lambda c: stream.Stream64(
                c, stream.loop_table(c)).translate())):
        full, fixed = text_size(translate(code)), text_size(translate(stop))
        print(f"  {name:9s} {(full - fixed) / len(code):4.1f}"
              f"   ({full} bytes, {fixed} of them fixed)")


if __name__ == "__main__":
    main()
