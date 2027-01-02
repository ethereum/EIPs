"""Wall-clock time: the kernels of harness.py, run by this machine's
own processor and timed.

    sh native-setup.sh DIR                       (once; evmone for x86-64)
    NATIVE_EVMONE=DIR/evmone-time python3 native.py [substring]

harness.py counts RISC-V instructions, and what two zkVMs would charge
for them.  This measures the other thing a count stands in for: time.
The machine is x86-64 Linux, so the rows are those whose code can be
made for it:

  evmone, evmone/adv   evmone's two interpreters, built for x86-64
  interp, ir           this harness's interpreters, the same C
  llvm                 validated code through llvm.py, then opt -O2
                       and llc -O2 for x86-64
  c                    the kernels written by hand in C

The naive compiler and the aot and jit compilers are not here: they
emit RISC-V, and there is no RISC-V processor to time them on.  The LLVM
row is the compiled row that can be timed.

The kernels are the harness's, with larger arguments (SIZES), so that
a run takes long enough to time.  Every run's result is checked
against the kernel's oracle.  A run is timed inside the process, from
entry to exit, by the monotonic clock: starting the process is not
counted.  Each cell is run RUNS times and the least time is taken.
The gas is not checked here: harness.py checks it at its own sizes.
"""
import math
import os
import subprocess
import sys

import harness as H

HERE = H.HERE
BUILD = os.path.join(H.BUILD, "native")
CC = os.environ.get("NATIVE_CC", "gcc").split()
EVMONE = os.environ.get("NATIVE_EVMONE")        # evmone-time (native-setup.sh)
RUNS = int(os.environ.get("NATIVE_RUNS", "10"))
TRIPLE = "x86_64-unknown-linux-gnu"
# As harness.py's CFLAGS, for the machine's own compiler: no libc, and
# so nothing that wants one (the stack protector keeps its canary in
# thread-local storage, which only a libc sets up).
CFLAGS = ("-O2 -static -nostdlib -nostartfiles -ffreestanding -DNATIVE"
          " -fno-stack-protector -fno-pie -no-pie").split()

# The argument each kernel is timed at (harness.py's is in its KERNELS).
# Store and sum stays small: the kernels in C keep 4096 words of memory
# and no more, so that is the most that every row can do.  Its times
# are microseconds where the others' are milliseconds, and less sure.
SIZES = {"mul chain": 5_000_000, "call tree": 1_500_000,
         "xorshift": 3_000_000, "euclid": 300_000, "store and sum": 4096,
         "state machine": 150_000, "fibonacci": 30}

ROWS = ["evmone", "evmone/adv", "interp/256", "interp/64", "ir/256", "ir/64",
        "llvm/256", "llvm/64", "c/256", "c/64"]


def sh(args):
    return subprocess.run(args, capture_output=True, text=True, timeout=1200)


def cc(args):
    r = sh(CC + CFLAGS + args)
    assert r.returncode == 0, r.stderr
    return r


def compile_objects():
    os.makedirs(BUILD, exist_ok=True)
    with open(os.path.join(BUILD, "ir_ops.h"), "w") as f:
        f.write(H.ir_ops_h())
    for src in ("interp.c", "runtime.c", "u256.c"):
        cc(["-Wall", "-c", "-o", os.path.join(BUILD, src[:-2] + ".o"),
            os.path.join(HERE, src)])
    for obj, extra in (("interp_ir256.o", []), ("interp_ir64.o", ["-DWIDTH64"])):
        cc(["-Wall", "-I", BUILD, "-c", "-o", os.path.join(BUILD, obj)] +
           extra + [os.path.join(HERE, "interp_ir.c")])


def link(tag, code, calldata, parts):
    pd = os.path.join(BUILD, tag + "_pd.c")
    with open(pd, "w") as f:
        f.write(H.prog_data(code, calldata))
    out = os.path.join(BUILD, tag)
    cc(["-I", BUILD, "-o", out, pd, os.path.join(BUILD, "runtime.o")] + parts)
    return out


def build_interp(tag, code, calldata):
    return link(tag, code, calldata, [os.path.join(BUILD, "interp.o")])


def build_ir(tag, code, calldata, width):
    pi = os.path.join(BUILD, tag + "_ir.c")
    with open(pi, "w") as f:
        f.write(H.translate_ir(code))
    return link(tag, code, calldata,
                [pi, os.path.join(BUILD, f"interp_ir{width}.o")])


def build_llvm(tag, code, calldata, width):
    ll = os.path.join(BUILD, tag + ".ll")
    with open(ll, "w") as f:
        f.write(H.translate_llvm(code, width))
    opt = os.path.join(BUILD, tag + ".opt.ll")
    r = H.sh([os.path.join(H.LLVM, "opt"), "-O2", "-S", "-mtriple=" + TRIPLE,
              ll, "-o", opt])
    assert r.returncode == 0, f"{tag}: {r.stderr}"
    s = os.path.join(BUILD, tag + ".llc.s")
    r = H.sh([os.path.join(H.LLVM, "llc"), "-O2", "-mtriple=" + TRIPLE,
              "-relocation-model=static", opt, "-o", s])
    assert r.returncode == 0, f"{tag}: {r.stderr}"
    return link(tag, code, calldata, [s, os.path.join(BUILD, "u256.o")])


def build_c(k, calldata, bits):
    pd = os.path.join(BUILD, f"c{bits}_{k}_pd.c")
    with open(pd, "w") as f:
        f.write(H.prog_data(b"\x00", calldata))
    out = os.path.join(BUILD, f"c{bits}_{k}")
    src = "kernels.c" if bits == 64 else "kernels256.c"
    cc(["-Wall", f"-DKERNEL={k}", "-I", BUILD, "-o", out,
        os.path.join(HERE, src), pd, os.path.join(BUILD, "runtime.o")])
    return out


def timed(args, want, what):
    """The least time of RUNS runs, in nanoseconds; each run's result
    is checked."""
    best = None
    for _ in range(RUNS):
        r = sh(args)
        lines = r.stdout.split("\n")
        got = lines[0].split()[-1] if lines[0].startswith("status") else lines[0]
        assert got == want, f"{what}: {r.stdout!r} {r.stderr!r}"
        f = lines[1].split()
        assert f[0] == "ns", f"{what}: {r.stdout!r}"
        ns = int(f[1], 16) if len(f[1]) == 16 else int(f[1])
        best = ns if best is None else min(best, ns)
    return best


def measure(which=None):
    compile_objects()
    table = {}
    for k, (name, src, _, oracle, _) in enumerate(H.KERNELS):
        if which and which not in name:
            continue
        n = SIZES[name]
        calldata = H.word(n)
        exp256 = H.word(oracle(n, (1 << 256) - 1)).hex()
        exp64 = H.word(oracle(n, H.MASK64)).hex()
        leg256 = H.compile_yul(src, "legacy")
        new256 = H.compile_yul(src, "7979")
        leg64 = H.compile_yul64(src, "legacy")
        new64 = H.compile_yul64(src, "7979")
        t = name.replace(" ", "_")
        cells = {
            "interp/256": build_interp(t + "_i256", leg256, calldata),
            "interp/64": build_interp(t + "_i64", leg64, calldata),
            "ir/256": build_ir(t + "_r256", new256, calldata, 256),
            "ir/64": build_ir(t + "_r64", new64, calldata, 64),
            "llvm/256": build_llvm(t + "_l256", new256, calldata, 256),
            "llvm/64": build_llvm(t + "_l64", new64, calldata, 64),
            "c/256": build_c(k, calldata, 256),
            "c/64": build_c(k, calldata, 64),
        }
        times = {}
        if EVMONE:
            p = os.path.join(BUILD, t + ".hex")
            with open(p, "w") as f:
                f.write(leg256.hex())
            for row, mode in H.EVMONE_ROWS:
                times[row] = timed([EVMONE, mode, p, calldata.hex(),
                                    str(H.EVM_GAS)], exp256, f"{name} [{row}]")
        for cell, path in cells.items():
            times[cell] = timed([path], exp64 if cell.endswith("/64") else exp256,
                                f"{name} [{cell}]")
        table[name] = times
        print(f"measured {name}: " +
              "  ".join(f"{c}={v / 1e6:.2f}ms" for c, v in times.items()),
              flush=True)
    rows = [r for r in ROWS if all(r in t for t in table.values())]
    names = list(table)
    print("\nwall-clock time, milliseconds (least of %d runs)" % RUNS)
    print("%-11s" % "" + "".join("%15s" % n for n in names))
    for r in rows:
        print("%-11s" % r + "".join("%15.3f" % (table[n][r] / 1e6) for n in names))
    base = H.REFERENCE if H.REFERENCE in rows else rows[0]
    print("\nratio to %s" % base + " " * 86 + "geo mean")
    for r in rows:
        ratios = [table[n][base] / table[n][r] for n in names]
        geo = math.exp(sum(math.log(x) for x in ratios) / len(ratios))
        print("%-11s" % r + "".join("%15.1f" % x for x in ratios) + "%10.1f" % geo)
    return table


if __name__ == "__main__":
    measure(sys.argv[1] if len(sys.argv) > 1 else None)
