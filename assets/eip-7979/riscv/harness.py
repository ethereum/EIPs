"""EIP-7979's instructions, validated, and the 64-bit instructions,
alone and together, by every way of running the code that is here.

Baselines (rows of real interpreters, on today's code; evmone is the
status quo.  The ratios of every table are taken to the floor,
interp/256, and these are rows like any other):
  evmone      evmone's Baseline interpreter, in both tables
              (RV_EVMONE names the binary evmone-setup.sh builds for
              qemu, RV_EVMONE_ZISK the object it builds for Zisk,
              RV_EVMONE_SP1 the object it builds for SP1)
  evmone/adv  evmone's Advanced interpreter, in the qemu tables
  ethrex      ethrex's interpreter, in the Zisk tables
              (RV_ETHREX names the guest ethrex-setup.sh builds)

Cells (one row each in the tables; kernels are the columns).  A name
ends in the width of its words: /256 is today's EVM, /64 uses the
proposed 64-bit opcodes.  The interp cells run today's code; the rest
run code with EIP-7979's instructions, validated:
  simple/256  the floor: the simplest interpreter, one loop and one
              switch (simple.c)
  interp/256  this harness's own interpreter, with a jump table
  interp/64   the same interpreter
  ir/256      compiled at deploy to a register code, then interpreted
  ir/64       the same
  naive/256   compiled naively, each instruction by itself, in one
              pass (naive.py)
  naive/64    the same
  aot/256     compiled at deploy, the whole code, in two passes each
              linear in its size (opt.py).  Values are held as in jit/256
  aot/64      the same, every value in a register
  jit/256     the JIT compiler: compiled a basic block at a time, as
              the code first runs, from the tables kept at deploy
              (stream.py).  A value that fits 64 bits is in a machine
              register; a wider one is in memory, its arithmetic the
              interpreter's own (u256.c)
  jit/64      the same, every value in a register
  llvm/256    compiled ahead of time by LLVM at -O2, with no bound on
              compile time: a practical target that is hard to beat
  llvm/64     the same
              (the llvm cells need LLVM with the RISC-V target)
  c/256       hand-written C: the kernel itself in C, never EVM code,
              with gas and a call depth limit, its values 256 bits wide
              (kernels256.c)
  c/64        the same at 64 bits (kernels.c)

The metric is executed RISC-V instructions, counted exactly by qemu
(-singlestep -d nochain,exec).  RISC-V instruction count is a proxy
for proving cost in a RISC-V zkVM (the `zisk` and `sp1` phases each
report a zkVM's own cost) and a rough proxy for native throughput; it ignores
memory hierarchy and branch prediction.  Deploy-time costs (validation, translation) are not in
the counts — they are one-time and measured in EIP-8337's native-cost/ assets.

Correctness first: every cell of every program must produce the same
result — the 64-bit cells the same value modulo 2^64, exact for our
programs since add/mul/sub commute with truncation and all other
operands stay small.  The 256-bit cells are also checked against the
pure-Python interpreter (run7979.py) and the expected outputs of
test_translator.py.  The 7979 compilations must pass the reference
validator; the legacy ones must fail it.

Toolchain: riscv64 cross gcc + qemu-user, paths via environment or
the defaults below (see README.md for non-root setup from .debs).
"""
import math
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "yul-compiler"))

from run7979 import execute                         # noqa: E402
from asm import Hand                                # noqa: E402
from evm64 import compile_yul, compile_yul64        # noqa: E402
from naive import Translate64, Translate256           # noqa: E402
from stream import Stream64, Stream256, loop_table     # noqa: E402
from opt import Opt64, Opt256                              # noqa: E402
from ir import translate_ir, ir_ops_h               # noqa: E402
from llvm import translate_llvm                     # noqa: E402
import validator                            # noqa: E402
import ethrex                               # noqa: E402
from test_translator import EXAMPLES                # noqa: E402

# programs of our own, in test_translator's form, for cases the
# translators' virtual stacks must get right
MORE_EXAMPLES = [
    ("call then loop", """
{
    let n := calldataload(0)
    let r := run(n)
    mstore(0, r)
    return(0, 32)
    function run(n) -> s {
        let k := 7
        let z := bump(n)
        for {} lt(z, n) {} {
            s := add(s, k)
            z := add(z, 1)
        }
        s := add(s, z)
    }
    function bump(x) -> y { y := add(x, 2) }
}
""", [(10, 12), (20, 22)]),            # (calldata, result) as ints
    ("loop around a call", """
{
    let n := calldataload(0)
    let r := run(n)
    mstore(0, r)
    return(0, 32)
    function run(n) -> s {
        let k := 3
        for { let i := 0 } lt(i, n) { i := add(i, 1) } {
            s := add(s, big(i, k))
        }
    }
    function big(x, m) -> y {
        for { let j := 0 } lt(j, m) { j := add(j, 1) } {
            y := add(y, mul(x, j))
            y := add(y, 1)
            y := xor(y, shl(3, j))
            y := add(y, mod(y, 7))
            y := sub(y, div(y, 5))
            y := or(y, and(j, 1))
        }
    }
}
""", [(0, 0), (4, 47)]),
    ("leave in a loop", """
{
    let n := calldataload(0)
    let r := run(n)
    mstore(0, r)
    return(0, 32)
    function run(n) -> s {
        s := 1
        for { let i := 0 } lt(i, n) { i := add(i, 1) } {
            s := add(s, i)
            if eq(s, 7) { leave }
        }
        s := add(s, 100)
    }
}
""", [(2, 102), (10, 7)]),
    ("nested loops", """
{
    let n := calldataload(0)
    let r := run(n)
    mstore(0, r)
    return(0, 32)
    function run(n) -> s {
        let t := 0
        for { let i := 0 } lt(i, n) { i := add(i, 1) } {
            let u := 0
            for { let j := 0 } lt(j, i) { j := add(j, 1) } {
                u := add(u, j)
                t := add(t, 1)
            }
            s := add(s, u)
        }
        s := add(s, mul(t, 1000))
    }
}
""", [(1, 0), (4, 6004)]),
    ("many variables", """
{
    let n := calldataload(0)
    let r := run(n)
    mstore(0, r)
    return(0, 32)
    function run(n) -> s {
        let a := 1
        let b := 2
        let c := 3
        let d := 4
        for { let i := 0 } lt(i, n) { i := add(i, 1) } {
            a := add(a, b)
            b := add(b, c)
            c := add(c, d)
            d := add(d, a)
            s := add(s, add(a, d))
        }
    }
}
""", [(1, 10), (3, 88)]),
    ("memory in a loop", """
{
    let n := calldataload(0)
    let r := run(n)
    mstore(0, r)
    return(0, 32)
    function run(n) -> s {
        let w := 5
        for { let i := 0 } lt(i, n) { i := add(i, 1) } {
            mstore(mul(i, 32), mul(w, w))
            w := add(w, mload(mul(i, 32)))
            s := add(s, w)
        }
    }
}
""", [(1, 30), (2, 960)]),
]

GCC = os.environ.get("RV_GCC", (
    "/tmp/rv/usr/bin/riscv64-linux-gnu-gcc-11"
    " -B /tmp/rv/usr/lib/gcc-cross/riscv64-linux-gnu/11/"
    " -B /tmp/rv/usr/riscv64-linux-gnu/bin/")).split()
QEMU = os.environ.get("RV_QEMU", "/tmp/rv/usr/bin/qemu-riscv64")
ZISKEMU = os.environ.get("RV_ZISKEMU",
                         "/tmp/zisk-src/target/release/ziskemu")
LLVM = os.environ.get("RV_LLVM", "/tmp/rv/usr/lib/llvm-15/bin")
HAVE_LLVM = os.path.exists(os.path.join(LLVM, "llc"))
EVMONE = os.environ.get("RV_EVMONE")      # evmone-run (evmone-setup.sh)
EVMONE_ZISK = os.environ.get("RV_EVMONE_ZISK")    # evmone-zisk.o (the same)
EVMONE_SP1 = os.environ.get("RV_EVMONE_SP1")      # evmone-sp1.o (the same)
SP1RUN = os.environ.get("RV_SP1RUN",              # sp1-setup.sh builds it
                        "/tmp/sp1-rv/sp1run/target/release/sp1run")
EVMONE_ROWS = [("evmone", "baseline"), ("evmone/adv", "advanced")]
EVM_GAS = 10_000_000_000
LLC_FLAGS = ("-O2 -mtriple=riscv64-unknown-linux-gnu -mattr=+m,+a,+f,+d,+c"
             " -target-abi=lp64d").split()
ZLLC_FLAGS = ("-O2 -mtriple=riscv64-unknown-linux-gnu -mattr=+m,+a"
              " -target-abi=lp64").split()
CFLAGS = "-O2 -static -nostdlib -nostartfiles -ffreestanding".split()
ZFLAGS = ["-DZISK", "-mcmodel=medany", "-march=rv64ima", "-mabi=lp64"]
SLLC_FLAGS = ("-O2 -mtriple=riscv64-unknown-linux-gnu -mattr=+m"
              " -target-abi=lp64").split()
SFLAGS = ["-DSP1", "-mcmodel=medany", "-march=rv64im", "-mabi=lp64"]
# The zkVMs a binary can be built for: what marks its files, the flags
# and linker script of its build, and llc's flags for the LLVM cells.
VMS = {"zisk": ("_z", ZFLAGS, "zisk.ld", ZLLC_FLAGS),
       "sp1": ("_s", SFLAGS, "sp1.ld", SLLC_FLAGS)}


def vm_build(vm):
    """The file suffix and the compiler's extra flags for a build: for
    qemu (vm None), or for the zkVM named."""
    if not vm:
        return "", []
    suffix, flags, ld, _ = VMS[vm]
    return suffix, flags + ["-T", os.path.join(HERE, ld)]
BUILD = os.environ.get("RV_BUILD", "/tmp/rvbuild")
ENV = dict(os.environ,
           LD_LIBRARY_PATH=os.environ.get("RV_LIBS",
                                          "/tmp/rv/usr/lib/x86_64-linux-gnu"))

MASK64 = (1 << 64) - 1


def word(v):
    return v.to_bytes(32, "big")


# Measurement kernels: workloads big enough that counts are signal,
# each exercising a different part of the machine.  Values wrap modulo
# the word size; the oracles below wrap with them.
#   mul chain      the multiplier and the ALU on a dependent chain
#   call tree      calls and returns: seven of each per iteration
#   xorshift       the shifter and the logic unit: the hash mixer's mix
#   euclid         the divider, in a data-dependent loop, called per pair
#   store and sum  the memory unit alone: n words stored, then summed
#   state machine  jumps between states: the 3n + 1 walk, each state a
#                  subroutine that the last one jumps or falls into
#   fibonacci      calls that cannot be compiled away: the recursion
def mulchain_oracle(n, mask):
    s = 0
    for i in range(n):
        s = (s * 31 + i) & mask
    return s


def calls_oracle(n, mask):
    s = 0
    for i in range(n):
        s = (s + i + 4) & mask
    return s


def xorshift_oracle(n, mask):
    x = 0x5851F42D4C957F2D
    for _ in range(n):
        x ^= (x << 13) & mask
        x ^= x >> 7
        x ^= (x << 17) & mask
    return x


def euclid_oracle(n, mask):
    s = 0
    for i in range(1, n):
        a, b = i * i + 1, 3 * i + 7
        while b:
            a, b = b, a % b
        s = (s + a) & mask
    return s


def sum_oracle(n, mask):
    return (n * (n + 1) // 2) & mask


def walk_oracle(n, mask):
    total = 0
    for i in range(1, n + 1):
        while i > 1:
            i = i // 2 if i % 2 == 0 else 3 * i + 1
            total += 1
    return total & mask


def fib_oracle(n, mask):
    a, b = 0, 1
    for _ in range(n):
        a, b = b, a + b
    return a & mask


# The state machine is assembled by hand (asm.py): the compiler makes
# every transfer between subroutines a call.  run(n) adds up, for i
# from n down to 1, the steps of the 3n + 1 walk from i to 1.  The walk
# is a machine of four states -- START, TEST, EVEN and ODD -- and HALT.
# In the EIP-7979 code each is a subroutine, entered by a jump or by
# falling into it, and HALT's RETURNSUB returns to START's caller.  In
# the legacy code they are blocks, and HALT's return is a dynamic jump.
OUT = "push0 mstore push 32 push0 return"
STATES = """
    TEST: {dest} push 2 dup3 lt push @HALT jumpi   ; n s: done at 1
          dup2 push 1 and push @ODD jumpi           ; odd?
    EVEN: {dest} swap1 push 1 shr                 ; n / 2
          swap1 push 1 add push @TEST jump
     ODD: {dest} swap1 push 3 mul push 1 add      ; 3n + 1
          swap1 push 1 add push @TEST jump
"""
MACHINE = Hand(legacy="""
          push @BACK push0 calldataload push @RUN jump
    BACK: jumpdest """ + OUT + """
     RUN: jumpdest push 0 swap1                     ; total i
    NEXT: jumpdest dup1 iszero push @DONE jumpi
          push @HERE dup2 push @START jump          ; steps of the walk from i
    HERE: jumpdest swap1 swap2 add swap1            ; total + steps, i
          push 1 swap1 sub push @NEXT jump          ; i - 1
    DONE: jumpdest pop swap1 jump
   START: jumpdest push 0                           ; n s, and on into TEST
""" + STATES.format(dest="jumpdest") + """
    HALT: jumpdest swap1 pop swap1 jump             ; s, to the return address
""", new="""
          push0 calldataload push @RUN callsub """ + OUT + """
     RUN: calldest push 0 swap1                     ; total i
    NEXT: jumpdest dup1 iszero push @DONE jumpi
          dup1 push @START callsub                  ; steps of the walk from i
          swap1 swap2 add swap1                     ; total + steps, i
          push 1 swap1 sub push @NEXT jump          ; i - 1
    DONE: jumpdest pop returnsub
   START: calldest push 0                           ; n s, and on into TEST
""" + STATES.format(dest="calldest") + """
    HALT: calldest swap1 pop returnsub              ; s, to START's caller
""")


KERNELS = [
    ("mul chain", """{
        mstore(0, chain(calldataload(0)))
        return(0, 32)
        function chain(n) -> r {
            for { let i := 0 } lt(i, n) { i := add(i, 1) } {
                r := add(mul(r, 31), i)
            }
        }
    }""", word(5000), mulchain_oracle, 5000),

    ("call tree", """{
        mstore(0, run(calldataload(0)))
        return(0, 32)
        function f0(x) -> r { r := add(x, 1) }
        function f1(x) -> r { r := f0(f0(x)) }
        function f2(x) -> r { r := f1(f1(x)) }
        function run(n) -> r {
            for { let i := 0 } lt(i, n) { i := add(i, 1) } {
                r := add(r, f2(i))
            }
        }
    }""", word(1500), calls_oracle, 1500),

    ("xorshift", """{
        mstore(0, mix(calldataload(0)))
        return(0, 32)
        function mix(n) -> x {
            x := 0x5851f42d4c957f2d
            for { let i := 0 } lt(i, n) { i := add(i, 1) } {
                x := xor(x, shl(13, x))
                x := xor(x, shr(7, x))
                x := xor(x, shl(17, x))
            }
        }
    }""", word(3000), xorshift_oracle, 3000),

    ("euclid", """{
        mstore(0, gcds(calldataload(0)))
        return(0, 32)
        function gcd(a, b) -> g {
            for {} b {} {
                let t := mod(a, b)
                a := b
                b := t
            }
            g := a
        }
        function gcds(n) -> s {
            for { let i := 1 } lt(i, n) { i := add(i, 1) } {
                s := add(s, gcd(add(mul(i, i), 1), add(mul(i, 3), 7)))
            }
        }
    }""", word(1000), euclid_oracle, 1000),

    ("store and sum", """{
        mstore(0, sum(calldataload(0)))
        return(0, 32)
        function sum(n) -> s {
            for { let i := 0 } lt(i, n) { i := add(i, 1) } {
                mstore(mul(i, 32), add(i, 1))
            }
            for { let i := 0 } lt(i, n) { i := add(i, 1) } {
                s := add(s, mload(mul(i, 32)))
            }
        }
    }""", word(3000), sum_oracle, 3000),

    ("state machine", MACHINE, word(150), walk_oracle, 150),

    ("fibonacci", """{
        mstore(0, fib(calldataload(0)))
        return(0, 32)
        function fib(n) -> r {
            if lt(n, 2) { r := n leave }
            r := add(fib(sub(n, 1)), fib(sub(n, 2)))
        }
    }""", word(17), fib_oracle, 17),
]


def sh(args, **kw):
    return subprocess.run(args, env=ENV, capture_output=True, text=True,
                          timeout=600, **kw)


def compile_objects(vm=None):
    os.makedirs(BUILD, exist_ok=True)
    with open(os.path.join(BUILD, "ir_ops.h"), "w") as f:
        f.write(ir_ops_h())
    suffix = vm_build(vm)[0]
    extra0 = VMS[vm][1] if vm else []
    # u256.c leaves alone the registers the 256-bit compiler keeps values in
    fixed = ["-ffixed-" + reg for reg in Opt256.FIXED]
    for src in ("simple.c", "interp.c", "runtime.c", "u256.c"):
        obj = os.path.join(BUILD, src.replace(".c", suffix + ".o"))
        r = sh(GCC + CFLAGS + extra0 + (fixed if src == "u256.c" else []) +
               ["-Wall", "-c", "-o", obj, os.path.join(HERE, src)])
        assert r.returncode == 0, r.stderr
    obj = os.path.join(BUILD, f"interp_p{suffix}.o")
    r = sh(GCC + CFLAGS + extra0 + ["-Wall", "-DPREFIX64", "-c", "-o", obj,
                                    os.path.join(HERE, "interp.c")])
    assert r.returncode == 0, r.stderr
    for obj, extra in ((f"interp_ir256{suffix}.o", []),
                       (f"interp_ir64{suffix}.o", ["-DWIDTH64"])):
        r = sh(GCC + CFLAGS + extra0 + ["-Wall", "-I", BUILD, "-c", "-o",
                                        os.path.join(BUILD, obj)] + extra +
               [os.path.join(HERE, "interp_ir.c")])
        assert r.returncode == 0, r.stderr


def prog_data(code, calldata):
    def arr(b):
        return ",".join(str(x) for x in b) if b else "0"
    return (f"typedef unsigned long u64;\n"
            f"const unsigned char CODE[] = {{{arr(code)}}};\n"
            f"const u64 CODE_LEN = {len(code)};\n"
            f"const unsigned char CALLDATA[] = {{{arr(calldata)}}};\n"
            f"const u64 CALLDATA_LEN = {len(calldata)};\n")


def build(tag, code, calldata, asm=None, ir_width=None, vm=None,
          prefix=False, simple=False):
    """Link a bytecode-interpreter binary (default), a translated binary
    (asm given), or an IR-interpreter binary (ir_width given) — for
    qemu, or for a zkVM (vm "zisk" or "sp1")."""
    suffix, extra = vm_build(vm)
    pd = os.path.join(BUILD, f"{tag}{suffix}_pd.c")
    with open(pd, "w") as f:
        f.write(prog_data(code, calldata))
    out = os.path.join(BUILD, tag + suffix)
    parts = [pd, os.path.join(BUILD, f"runtime{suffix}.o")]
    if asm is not None:
        s = os.path.join(BUILD, f"{tag}.s")
        with open(s, "w") as f:
            f.write(asm)
        parts += [s, os.path.join(BUILD, f"u256{suffix}.o")]   # for 256-bit values
    elif ir_width is not None:
        pi = os.path.join(BUILD, f"{tag}_ir.c")
        with open(pi, "w") as f:
            f.write(translate_ir(code))
        parts += [pi, os.path.join(BUILD, f"interp_ir{ir_width}{suffix}.o")]
    elif simple:
        parts.append(os.path.join(BUILD, f"simple{suffix}.o"))
    else:
        parts.append(os.path.join(
            BUILD, f"interp{'_p' if prefix else ''}{suffix}.o"))
    r = sh(GCC + CFLAGS + extra + ["-I", BUILD, "-o", out] + parts)
    assert r.returncode == 0, f"{tag}: {r.stderr}"
    return out


def build_llvm(tag, code, calldata, width, vm=None):
    """The LLVM row: validated code through llvm.py, then opt -O2
    and llc -O2 — the optimizing compiler a chain that does not pay
    for compile time could run, or a client could run offline on
    precompiles written as EVM code.  Needs LLVM with the RISC-V
    target (setup.sh fetches it)."""
    ll = os.path.join(BUILD, f"{tag}.ll")
    with open(ll, "w") as f:
        f.write(translate_llvm(code, width))
    opt = os.path.join(BUILD, f"{tag}.opt.ll")
    r = sh([os.path.join(LLVM, "opt"), "-O2", "-S",
            "-mtriple=riscv64-unknown-linux-gnu", ll, "-o", opt])
    assert r.returncode == 0, f"{tag}: {r.stderr}"
    s = os.path.join(BUILD, f"{tag}.llc.s")
    flags = (VMS[vm][3] + ["-code-model=medium"]) if vm else LLC_FLAGS
    r = sh([os.path.join(LLVM, "llc")] + flags + [opt, "-o", s])
    assert r.returncode == 0, f"{tag}: {r.stderr}"
    return build(tag, code, calldata, open(s).read(), vm=vm)


def run_binary(path):
    r = sh([QEMU, path])
    return r.stdout.strip()


def count_instructions(path, args=(), fixed=False, stdout=None):
    """Exact executed-instruction count: -d nochain,exec logs every executed
    translation block, -d in_asm gives each block's instruction count.
    Equivalent to -singlestep counting (verified) but ~10x faster.
    fixed runs qemu with address-space randomization off, for a binary
    whose C library's start-up otherwise varies by a few instructions.
    stdout, a list, receives what the program printed."""
    log = os.path.join(BUILD, "qemu.log")
    pre = ["setarch", os.uname().machine, "-R"] if fixed else []
    r = sh(pre + [QEMU, "-d", "nochain,exec,in_asm", "-D", log, path, *args])
    assert r.returncode == 0, f"count run failed: {r.stderr}"
    if stdout is not None:
        stdout.append(r.stdout.strip())
    sizes, total = {}, 0
    with open(log, errors="replace") as f:
        it = iter(f)
        for line in it:
            if line.startswith("IN:"):
                pc, n = None, 0
                for asm in it:
                    if not asm.strip():
                        break
                    if asm.startswith("0x"):
                        if pc is None:
                            pc = int(asm.split(":")[0], 16)
                        n += 1
                if pc is not None:
                    sizes[pc] = n
            elif line.startswith("Trace"):
                pc = int(line.split("[")[1].split("/")[1], 16)
                total += sizes[pc]
    os.unlink(log)
    return total


_evmone_startup = {}


def evmone(mode, code, calldata):
    """One run of code in evmone's `mode` interpreter.  Returns the
    instructions executed, less those of a run whose code is STOP --
    the process's start-up, the driver and the VM's creation -- with
    the gas used and the output.  The count includes evmone's analysis
    of the code."""
    def run(code, calldata):
        p = os.path.join(BUILD, "evmone-code.hex")
        with open(p, "w") as f:
            f.write(code.hex())
        out = []
        n = count_instructions(EVMONE, [mode, p, calldata.hex(), str(EVM_GAS)],
                               fixed=True, stdout=out)
        f = out[0].split()
        assert f[1] == "0", f"evmone: {out[0]}"
        return n, int(f[3]), f[5] if len(f) > 5 else ""
    if mode not in _evmone_startup:
        _evmone_startup[mode] = run(b"\x00", b"")[0]
    n, gas, out = run(code, calldata)
    return n - _evmone_startup[mode], gas, out


def measure_evmone(name, src, calldata, want):
    """The evmone rows for one kernel: today's code, the result checked
    against the oracle and the gas against run7979.py's."""
    code = compile_yul(src, "legacy")
    _, _, gas = execute(code, calldata, gas_limit=EVM_GAS)
    counts = {}
    for row, mode in EVMONE_ROWS:
        n, used, out = evmone(mode, code, calldata)
        assert out == want, f"{name} [{row}]: {out}"
        assert used == gas, f"{name} [{row}]: gas {used}, not {gas}"
        counts[row] = n
    return counts


_evmone_zisk_startup = []


def evmone_zisk(tag, code, calldata):
    """One run of code in evmone's Baseline interpreter in Zisk: the
    interpreter (evmone-zisk.o) linked with the code, as every other
    Zisk binary here is.  Returns the run's Zisk cost, the gas used and
    the output."""
    pd = os.path.join(BUILD, f"{tag}_z_pd.c")
    with open(pd, "w") as f:
        f.write(prog_data(code, calldata))
    out = os.path.join(BUILD, tag + "_z")
    r = sh(GCC + CFLAGS + ZFLAGS + ["-T", os.path.join(HERE, "zisk.ld"),
                                    "-o", out, pd, EVMONE_ZISK])
    assert r.returncode == 0, f"{tag}: {r.stderr}"
    f = run_zisk(out).split()
    assert f[:2] == ["status", "0"], f"{tag}: {f}"
    return count_zisk(out), int(f[3]), f[5] if len(f) > 5 else ""


def measure_evmone_zisk(name, src, calldata, want):
    """The evmone row of the Zisk table for one kernel: the code and
    the checks of its row in the qemu table, the cost Zisk's, less that
    of a run whose code is STOP."""
    code = compile_yul(src, "legacy")
    _, _, gas = execute(code, calldata, gas_limit=EVM_GAS)
    if not _evmone_zisk_startup:
        _evmone_zisk_startup.append(evmone_zisk("evmone_stop", b"\x00", b"")[0])
    cost, used, out = evmone_zisk(name.replace(" ", "_") + "_evmone",
                                  code, calldata)
    assert out == want, f"{name} [evmone]: {out}"
    assert used == gas, f"{name} [evmone]: gas {used}, not {gas}"
    return cost - _evmone_zisk_startup[0]


def measure_ethrex(name, src, n, want):
    """The ethrex row for one kernel: its Zisk cost, less that of a
    frame whose code is STOP."""
    code = compile_yul(ethrex.constant_argument(src, n), "legacy")
    _, _, gas = execute(code, b"", gas_limit=EVM_GAS)
    empty = ethrex.run(ZISKEMU, b"\x00", ENV)[0]
    cost, _, ok, used, digest = ethrex.run(ZISKEMU, code, ENV)
    assert ok and digest == ethrex.keccak256(bytes.fromhex(want)), \
        f"{name} [ethrex]"
    assert used == gas, f"{name} [ethrex]: gas {used}, not {gas}"
    return cost - empty


def build_c(k, calldata, vm=None, bits=64, four=False):
    """The c/64 or c/256 cell of kernel number k: kernels.c or
    kernels256.c, by the same compiler and with the same runtime as
    the other cells.  four: kernels256.c's second writing alone."""
    suffix, extra = vm_build(vm)
    pd = os.path.join(BUILD, f"c{k}{suffix}_pd.c")
    with open(pd, "w") as f:
        f.write(prog_data(b"\x00", calldata))
    out = os.path.join(BUILD, f"c{bits}_{k}{suffix}{'_four' * four}")
    src = "kernels.c" if bits == 64 else "kernels256.c"
    r = sh(GCC + CFLAGS + extra + ["-DFOUR"] * four +
           ["-Wall", f"-DKERNEL={k}", "-I", BUILD, "-o", out,
            os.path.join(HERE, src), pd,
            os.path.join(BUILD, f"runtime{suffix}.o")])
    assert r.returncode == 0, f"c/{bits} {k}: {r.stderr}"
    return out


def cells(name, src, calldata, vm=None):
    """Build every cell's binary for one program; return {cell: path}."""
    leg256 = compile_yul(src, "legacy")
    new256 = compile_yul(src, "7979")
    leg64 = compile_yul64(src, "legacy")
    new64 = compile_yul64(src, "7979")
    assert validator.validate(new256), f"{name}: 7979 must validate"
    assert not validator.validate(leg256), f"{name}: legacy must not"
    t = name.replace(" ", "_")
    z = vm
    return {
        "simple/256": build(f"{t}_s256", leg256, calldata, simple=True,
                            vm=z),
        "interp/256": build(f"{t}_i256", leg256, calldata, vm=z),
        "interp/64":  build(f"{t}_i64", leg64, calldata, vm=z),
        "ir/256":     build(f"{t}_r256", new256, calldata, ir_width=256,
                            vm=z),
        "ir/64":      build(f"{t}_r64", new64, calldata, ir_width=64,
                            vm=z),
        "naive/256":  build(f"{t}_j256", new256, calldata,
                            Translate256(new256).translate(), vm=z),
        "naive/64":   build(f"{t}_j64", new64, calldata,
                            Translate64(new64).translate(), vm=z),
        "aot/256":    build(f"{t}_a256", new256, calldata,
                            Opt256(new256).translate(), vm=z),
        "aot/64":     build(f"{t}_a64", new64, calldata,
                            Opt64(new64).translate(), vm=z),
        # A zkVM's guest cannot make code as it runs: there the compiled
        # rows are the AOT's alone (sp1-loaded/ measures the JIT's case).
        **({"jit/256": build(f"{t}_t256", new256, calldata,
                             Stream256(new256, loop_table(new256, Opt256)
                                       ).translate(), vm=z),
            "jit/64": build(f"{t}_t64", new64, calldata,
                            Stream64(new64, loop_table(new64)).translate(),
                            vm=z)}
           if vm is None else {}),
        **({"llvm/256": build_llvm(f"{t}_l256", new256, calldata, 256,
                                   vm=z),
            "llvm/64": build_llvm(f"{t}_l64", new64, calldata, 64, vm=z)}
           if HAVE_LLVM else {}),
    }


# The row every ratio is taken to: the floor, a plain interpreter.
REFERENCE = "interp/256"


def cell_order(vm=None):
    """The cells cells() builds, in the order of the tables' rows."""
    return (["simple/256", "interp/256", "interp/64", "ir/256", "ir/64",
             "naive/256", "naive/64", "aot/256", "aot/64"] +
            (["jit/256", "jit/64"] if vm is None else []) +
            (["llvm/256", "llvm/64"] if HAVE_LLVM else []))


CELL_ORDER = cell_order()


def check_examples():
    """All 8 test_translator programs and our own, all cells, exact
    agreement."""
    failures = 0
    more = [(n, s, [(word(c), word(r)) for c, r in cases])
            for n, s, cases in MORE_EXAMPLES]
    for name, src, cases in EXAMPLES + more:
        for calldata, expected in cases:
            bins = cells(name, src, calldata)
            exp256 = expected.hex()
            exp64 = word(int.from_bytes(expected, "big") & MASK64).hex()
            want = {c: exp64 if c.endswith("/64") else exp256
                    for c in CELL_ORDER}
            # cross-check the pure-Python interpreter on the same code
            s, r, _ = execute(compile_yul(src, "7979"), calldata)
            assert (s, r.hex()) == ("return", exp256), f"{name}: run7979"
            for cell in CELL_ORDER:
                got = run_binary(bins[cell])
                if got != want[cell]:
                    print(f"FAIL  {name} [{cell}]: got {got},"
                          f" want {want[cell]}")
                    failures += 1
        print(f"PASS  {name}")
    return failures


def check_counter():
    """The TB-log counter must agree with plain singlestep counting."""
    name, src, cases = EXAMPLES[0]
    path = cells(name, src, cases[0][0])["naive/64"]
    r = subprocess.run(
        f"{QEMU} -singlestep -d nochain,exec {path} 2>&1 >/dev/null"
        f" | grep -c '^Trace'",
        shell=True, env=ENV, capture_output=True, text=True, timeout=120)
    slow, fast = int(r.stdout.strip()), count_instructions(path)
    assert slow == fast, f"counters disagree: {slow} vs {fast}"
    print(f"counter check: {fast} instructions both ways")


def print_table(title, table):
    """VMs as rows, kernels as columns: the counts, then the ratio of
    each VM to the reference -- the floor, interp/256 -- and the
    geometric mean of a row's ratios, a crude mark of its merit.
    table is {kernel: {row: count}}."""
    names = list(table)
    rows = list(table[names[0]])
    base = REFERENCE if REFERENCE in rows else rows[0]
    w = max(len(n) for n in names) + 2
    print(f"\n{title}\n")
    print(f"{'VM':12s}" + "".join(f"{n:>{w}s}" for n in names))
    for cell in rows:
        print(f"{cell:12s}" + "".join(f"{table[n][cell]:{w}d}" for n in names))
    print(f"\nratio to {base}")
    print(f"{'VM':12s}" + "".join(f"{n:>{w}s}" for n in names)
          + f"{'geo mean':>{w}s}")
    for cell in rows:
        ratios = [table[n][base] / table[n][cell] for n in names]
        mean = math.prod(ratios) ** (1 / len(ratios))
        print(f"{cell:12s}" + "".join(f"{r:{w}.1f}" for r in ratios)
              + f"{mean:{w}.1f}")


def measure(which=None):
    table = {}
    for k, (name, src, calldata, oracle, n) in enumerate(KERNELS):
        if which is not None and which not in name:
            continue
        bins = cells(name, src, calldata)
        exp256 = word(oracle(n, (1 << 256) - 1)).hex()
        exp64 = word(oracle(n, MASK64)).hex()
        want = {c: exp64 if c.endswith("/64") else exp256
                for c in CELL_ORDER}
        counts = measure_evmone(name, src, calldata, exp256) if EVMONE else {}
        for cell in CELL_ORDER:
            got = run_binary(bins[cell])
            assert got == want[cell], f"{name} [{cell}]: {got}"
            counts[cell] = count_instructions(bins[cell])
        again = count_instructions(bins["naive/64"])
        assert again == counts["naive/64"], "counts must be deterministic"
        for bits, exp in ((256, exp256), (64, exp64)):
            c = build_c(k, calldata, bits=bits)
            assert run_binary(c) == exp, f"{name} [c/{bits}]"
            counts[f"c/{bits}"] = count_instructions(c)
        assert run_binary(build_c(k, calldata, bits=256, four=True)) \
            == exp256, f"{name} [c/256, in four limbs]"
        table[name] = counts
        print(f"measured {name}: " +
              " ".join(f"{c}={counts[c]}" for c in counts))
    print_table("executed RISC-V instructions (qemu)", table)
    return table


def run_zisk(path):
    r = sh([ZISKEMU, "-e", path])
    lines = [l for l in r.stdout.strip().splitlines() if l]
    return lines[-1] if lines else ""


def count_zisk(path):
    """Zisk's own cost for a run: the VARIABLE line of `ziskemu -X`,
    its TOTAL less the constant base that every run pays."""
    import re
    r = sh([ZISKEMU, "-e", path, "-X"])
    m = re.search(r"^VARIABLE\s+([\d,]+)", r.stdout, re.M)
    assert m, f"no cost in ziskemu output: {r.stdout!r} {r.stderr!r}"
    return int(m.group(1).replace(",", ""))


def measure_zisk(which=None):
    """The same cells, costed by the Zisk zkVM's emulator."""
    compile_objects(vm="zisk")
    table = {}
    for k, (name, src, calldata, oracle, n) in enumerate(KERNELS):
        if which is not None and which not in name:
            continue
        bins = cells(name, src, calldata, vm="zisk")
        exp256 = word(oracle(n, (1 << 256) - 1)).hex()
        exp64 = word(oracle(n, MASK64)).hex()
        want = {c: exp64 if c.endswith("/64") else exp256
                for c in cell_order("zisk")}
        counts = {}
        if EVMONE_ZISK:
            counts["evmone"] = measure_evmone_zisk(name, src, calldata, exp256)
        if ethrex.ETHREX:
            counts["ethrex"] = measure_ethrex(name, src, n, exp256)
        for cell in cell_order("zisk"):
            got = run_zisk(bins[cell])
            assert got == want[cell], f"{name} [{cell}]: {got!r}"
            counts[cell] = count_zisk(bins[cell])
        for bits, exp in ((256, exp256), (64, exp64)):
            c = build_c(k, calldata, vm="zisk", bits=bits)
            assert run_zisk(c) == exp, f"{name} [c/{bits}]"
            counts[f"c/{bits}"] = count_zisk(c)
        table[name] = counts
        print(f"measured {name} in zisk: " +
              " ".join(f"{c}={counts[c]}" for c in counts))
    print_table("Zisk zkVM cost", table)
    return table


def run_sp1(path):
    """One run in SP1's executor (sp1run: no proof is generated):
    what the guest printed, the RISC-V instructions it executed, and
    SP1's gas, its own estimate of the cost of proving the run."""
    r = sh([SP1RUN, path])
    line = [l for l in r.stdout.splitlines() if l.startswith(path + "\t")]
    assert line, f"no result from sp1run: {r.stdout!r} {r.stderr[-2000:]!r}"
    status, *fields = line[0].split("\t")[1:]
    assert status == "ok", line[0]
    f = dict(x.split("=", 1) for x in fields)
    return f["out"], int(f["instructions"]), int(f["gas"])


_sp1_startup = {}


def sp1_startup(kind):
    """What a guest that does nothing costs in SP1, to take from each
    cell: for the cells, one that starts and halts; for evmone, a run
    whose code is STOP."""
    if kind not in _sp1_startup:
        if kind == "evmone":
            _sp1_startup[kind] = evmone_sp1("evmone_stop", b"\x00", b"")[:2]
        else:
            out, n, gas = run_sp1(build(
                "null_cell", b"\x00", b"", vm="sp1",
                asm=".text\n.globl evm_entry\nevm_entry:\n\tcall __rt_stop\n"))
            assert out == "stop", out
            _sp1_startup[kind] = n, gas
    return _sp1_startup[kind]


def evmone_sp1(tag, code, calldata):
    """One run of code in evmone's Baseline interpreter in SP1
    (evmone-sp1.o linked with the code).  Returns the instructions
    executed, SP1's gas, the gas used and the output."""
    pd = os.path.join(BUILD, f"{tag}_s_pd.c")
    with open(pd, "w") as f:
        f.write(prog_data(code, calldata))
    out = os.path.join(BUILD, tag + "_s")
    r = sh(GCC + CFLAGS + vm_build("sp1")[1] + ["-o", out, pd, EVMONE_SP1])
    assert r.returncode == 0, f"{tag}: {r.stderr}"
    printed, n, gas = run_sp1(out)
    f = printed.replace("|", "").split()    # sp1run marks each write
    assert f[:2] == ["status", "0"], f"{tag}: {f}"
    return n, gas, int(f[3]), f[5] if len(f) > 5 else ""


def measure_sp1(which=None):
    """The same cells in the SP1 zkVM: two tables, the instructions
    SP1 executes and SP1's gas, each cell less the start-up of a guest
    that does nothing."""
    compile_objects(vm="sp1")
    counts, gases = {}, {}
    for k, (name, src, calldata, oracle, n) in enumerate(KERNELS):
        if which is not None and which not in name:
            continue
        bins = cells(name, src, calldata, vm="sp1")
        exp256 = word(oracle(n, (1 << 256) - 1)).hex()
        exp64 = word(oracle(n, MASK64)).hex()
        want = {c: exp64 if c.endswith("/64") else exp256
                for c in cell_order("sp1")}
        for bits, exp in ((256, exp256), (64, exp64)):
            bins[f"c/{bits}"] = build_c(k, calldata, vm="sp1", bits=bits)
            want[f"c/{bits}"] = exp
        count, gas = {}, {}
        if EVMONE_SP1:
            code = compile_yul(src, "legacy")
            _, _, evm_gas = execute(code, calldata, gas_limit=EVM_GAS)
            i, g, used, out = evmone_sp1(name.replace(" ", "_") + "_evmone",
                                         code, calldata)
            assert out == exp256, f"{name} [evmone]: {out}"
            assert used == evm_gas, f"{name} [evmone]: gas {used}, not {evm_gas}"
            i0, g0 = sp1_startup("evmone")
            count["evmone"], gas["evmone"] = i - i0, g - g0
        i0, g0 = sp1_startup("cell")
        for cell in bins:
            got, i, g = run_sp1(bins[cell])
            assert got == want[cell], f"{name} [{cell}]: {got!r}"
            count[cell], gas[cell] = i - i0, g - g0
        counts[name], gases[name] = count, gas
        print(f"measured {name} in sp1: " +
              " ".join(f"{c}={count[c]}/{gas[c]}" for c in count))
    print_table("executed RISC-V instructions (SP1)", counts)
    print_table("SP1 gas", gases)
    return counts, gases


def main(argv):
    """Phases so a run fits in one sitting: `examples`, `counter`,
    `measure [substring]`, `zisk [substring]`, `sp1 [substring]`, or
    everything with no arguments (zisk and sp1 run only if ziskemu and
    sp1run are present).  gas_exact.py
    and limits_test.py check gas and the two limits in every cell."""
    compile_objects()
    phase = argv[1] if len(argv) > 1 else "all"
    if phase in ("examples", "all"):
        if check_examples():
            return 1
    if phase in ("counter", "all"):
        check_counter()
    if phase in ("measure", "all"):
        measure(argv[2] if len(argv) > 2 else None)
    if phase == "zisk" or (phase == "all" and os.path.exists(ZISKEMU)):
        measure_zisk(argv[2] if len(argv) > 2 else None)
    if phase == "sp1" or (phase == "all" and os.path.exists(SP1RUN)):
        measure_sp1(argv[2] if len(argv) > 2 else None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
