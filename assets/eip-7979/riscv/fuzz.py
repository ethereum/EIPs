"""Differential fuzzing: random programs, every compiled cell against
the interpreter.

    python3 fuzz.py [first-seed [count]] [cells=PREFIX,...] [keep]
    python3 fuzz.py regress              the programs of fuzz_cases.py
    python3 fuzz.py reduce SEED CELL     the smallest program that still fails

Each seed makes one random program in the Yul subset, built so that it
terminates: loops count to a small constant, functions call only
functions defined before them, and the one recursive shape counts its
argument down.  The program is compiled twice, for 256-bit words and
with the 64-bit instructions (there with no constant wider than 64
bits, which is what a slot in a register can hold), and each compilation is run by this
harness's interpreter (interp.c, built to report its gas), which is
the oracle at that width; at 256 bits run7979.py must agree with it.

Then every cell must agree with the oracle of its width three ways:
the same result; completion with exactly the oracle's gas; and a trap,
out of gas, with one less.  A cell may refuse a program, by raising
NotImplementedError or an assertion, where README.md's caveats say
it may; anything else is a failure, and the program is saved.
"""
import os
import random
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import harness as H                                 # noqa: E402
import gas_exact as G                               # noqa: E402
import naive                                        # noqa: E402
import opt                                          # noqa: E402
import stream                                       # noqa: E402
import validator                                    # noqa: E402
from evm64 import compile_yul, compile_yul64        # noqa: E402
from run7979 import execute                         # noqa: E402

CAP = 2_000_000              # programs that use more gas are discarded
OFFSETS = [0, 32, 64, 96, 128, 160, 192, 224]
BINARY = ["add", "mul", "sub", "div", "mod", "lt", "gt", "slt", "sgt",
          "eq", "and", "or", "xor", "shl", "shr"]
UNARY = ["iszero", "not"]
U256, MASK64 = (1 << 256) - 1, (1 << 64) - 1
UNIMPLEMENTED = "trap: unimplemented in translator subset"


class Gen:
    """One random program."""

    def __init__(self, seed, wide):
        self.r = random.Random(seed)
        self.wide = wide         # constants beyond 64 bits
        # the naive and LLVM rows divide one limb by one limb at 256
        # bits, no more: every other seed stays within that
        self.narrow_division = wide and seed % 2 == 0
        self.funcs = []          # (name, params, returns a value)
        self.text = []

    def num(self):
        r = self.r
        k = r.random()
        if k < 0.5:
            return str(r.randrange(0, 9))
        if k < 0.7:
            return str(r.choice([31, 32, 63, 64, 65, 255, 256, 257]))
        if k < 0.85:
            return hex(r.getrandbits(64))
        big = r.getrandbits(256), (1 << r.choice([32, 63, 64, 65, 128, 255, 256])) \
            + r.randrange(-2, 3)
        return hex((big[0] if k < 0.95 else big[1]) & (U256 if self.wide else MASK64))

    def offset(self, scope, depth, upto):
        """Where in memory: a constant, or computed and kept small."""
        if self.r.random() < 0.8:
            return str(self.r.choice(OFFSETS))
        return f"and({self.expr(scope, depth - 1, upto)}, 0xff)"

    def expr(self, scope, depth, upto):
        """An expression over the variables in scope, calling only the
        first `upto` functions."""
        r = self.r
        k = r.random()
        if depth <= 0 or k < 0.25:
            return r.choice(scope) if scope and r.random() < 0.7 else self.num()
        if k < 0.65:
            op = r.choice(BINARY)
            a, b = self.expr(scope, depth - 1, upto), self.expr(scope, depth - 1, upto)
            if self.narrow_division and op in ("div", "mod"):
                a, b = f"and({a}, {MASK64})", f"and({b}, {MASK64})"
            return f"{op}({a}, {b})"
        if k < 0.75:
            return f"{r.choice(UNARY)}({self.expr(scope, depth - 1, upto)})"
        if k < 0.82:
            return f"mload({self.offset(scope, depth, upto)})"
        values = [f for f in self.funcs[:upto] if f[2]]
        if not values:
            return self.num()
        name, params, _ = r.choice(values)
        return self.call(name, params, scope, depth - 1, upto)

    def call(self, name, params, scope, depth, upto):
        args = [self.expr(scope, depth, upto) for _ in range(params)]
        if name.startswith("rec"):               # its first argument counts down
            args[0] = f"and({args[0]}, 7)"
        return f"{name}({', '.join(args)})"

    def block(self, scope, assignable, depth, upto, in_func, in_loop, ind):
        r, out = self.r, []
        scope, pad = list(scope), "    " * ind
        for _ in range(r.randrange(1, 5)):
            k = r.random()
            if k < 0.22 and len(scope) < 7:
                name = f"v{len(scope)}_{ind}"
                out.append(f"{pad}let {name} := {self.expr(scope, 3, upto)}")
                scope.append(name)
                assignable = assignable + [name]
            elif k < 0.5 and assignable:
                out.append(f"{pad}{r.choice(assignable)} := {self.expr(scope, 3, upto)}")
            elif k < 0.62:
                out.append(f"{pad}mstore({self.offset(scope, 2, upto)}, "
                           f"{self.expr(scope, 2, upto)})")
            elif k < 0.75 and depth > 0:
                out.append(f"{pad}if {self.expr(scope, 2, upto)} {{")
                out += self.block(scope, assignable, depth - 1, upto, in_func, in_loop, ind + 1)
                out.append(pad + "}")
            elif k < 0.87 and depth > 0:
                i = f"i{ind}"
                out.append(f"{pad}for {{ let {i} := 0 }} lt({i}, {r.randrange(0, 6)}) "
                           f"{{ {i} := add({i}, 1) }} {{")
                out += self.block(scope + [i], assignable, depth - 1, upto, in_func, True, ind + 1)
                out.append(pad + "}")
            elif k < 0.91 and in_loop:
                out.append(pad + r.choice(["break", "continue"]))
                break
            elif k < 0.94 and in_func:
                out.append(pad + "leave")
                break
            else:
                procs = [f for f in self.funcs[:upto] if not f[2]]
                if procs:
                    name, params, _ = r.choice(procs)
                    out.append(pad + self.call(name, params, scope, 2, upto))
        return out

    def function(self, j):
        r = self.r
        params = [f"p{k}" for k in range(r.randrange(0, 4))]
        value = r.random() < 0.8
        name = f"f{j}"
        head = f"    function {name}({', '.join(params)})" + (" -> y {" if value else " {")
        body = self.block(params, params + (["y"] if value else []), 2, j,
                          True, False, 2)
        self.funcs.append((name, len(params), value))
        return [head] + body + ["    }"]

    def recursive(self, j):
        """rec(n, x): counts n down to nothing, calling itself once or
        twice on the way."""
        name = f"rec{j}"
        twice = self.r.random() < 0.4
        step = self.expr(["n", "x"], 2, j)
        body = [f"    function {name}(n, x) -> y {{",
                "        if iszero(n) { y := x leave }",
                f"        y := {name}(sub(n, 1), {step})"]
        if twice:
            body.append(f"        y := add(y, {name}(sub(n, 1), x))")
        body.append("    }")
        self.funcs.append((name, 2, True))
        return body

    def program(self):
        r = self.r
        fns = []
        for j in range(r.randrange(0, 5)):
            fns += self.recursive(j) if r.random() < 0.2 else self.function(j)
        n = len(self.funcs)
        main = ["    let a := calldataload(0)"]
        main += self.block(["a"], ["a"], 2, n, False, False, 1)
        main.append(f"    mstore(0, {self.expr(['a'], 3, n)})")
        main.append("    return(0, 32)")
        return "{\n" + "\n".join(main + fns) + "\n}\n"


def run(path):
    """What a binary prints; a run that does not end is a failure."""
    try:
        return subprocess.run([H.QEMU, path], env=H.ENV, capture_output=True,
                              text=True, timeout=30).stdout.strip()
    except subprocess.TimeoutExpired:
        return "did not end"


def oracle(tag, code, calldata):
    """interp.c on `code`, reporting its gas: (result, gas), or None if
    the run does not return within CAP."""
    obj = os.path.join(H.BUILD, f"{tag}.o")
    r = H.sh(H.GCC + H.CFLAGS + ["-DREPORT_GAS", f"-DGAS_LIMIT={CAP}UL",
                                 "-c", "-o", obj, os.path.join(HERE, "interp.c")])
    assert r.returncode == 0, r.stderr
    pd = os.path.join(H.BUILD, f"{tag}_pd.c")
    with open(pd, "w") as f:
        f.write(H.prog_data(code, calldata))
    out = os.path.join(H.BUILD, tag)
    r = H.sh(H.GCC + H.CFLAGS + ["-I", H.BUILD, "-o", out, pd,
                                 os.path.join(H.BUILD, "runtime.o"), obj])
    assert r.returncode == 0, r.stderr
    lines = run(out).split("\n")
    if len(lines) != 2 or len(lines[1]) != 64:
        return None
    return lines[1], int(lines[0], 16)


class InMemory(stream.Stream256):
    """jit/256 with no frame's value in a machine register: the code
    for a frame deeper than those registers, on every program."""
    FLAG = opt.SCRATCH


def in_memory(code):
    return InMemory(code, stream.loop_table(code, opt.Opt256))


def cells(c256, c64, cd):
    T = G.translated
    return [
        ("ir/256", 256, lambda g: G.interpreter("fz_r", c256, cd, g, 256)),
        ("ir/64", 64, lambda g: G.interpreter("fz_r", c64, cd, g, 64)),
        ("naive/256", 256, lambda g: T("fz_n", naive.Translate256, c256, cd, g)),
        ("naive/64", 64, lambda g: T("fz_n", naive.Translate64, c64, cd, g)),
        ("jit, no loop table/64", 64, lambda g: T("fz_s", stream.Stream64, c64, cd, g)),
        ("jit/256", 256, lambda g: T("fz_u", G.with_table256, c256, cd, g)),
        ("jit/256, frame in memory", 256,
         lambda g: T("fz_m", in_memory, c256, cd, g)),
        ("jit/64", 64, lambda g: T("fz_t", G.with_table, c64, cd, g)),
    ] + ([("llvm/256", 256, lambda g: G.compiled("fz_l", c256, cd, g, 256)),
          ("llvm/64", 64, lambda g: G.compiled("fz_l", c64, cd, g, 64))]
         if H.HAVE_LLVM else [])


def check(src, src64, cd, pick=()):
    """Run one program, in its 256-bit and its 64-bit text, through the
    cells.  Returns (failures, refusals, discarded)."""
    c256, c64 = compile_yul(src, "7979"), compile_yul64(src64, "7979")
    assert validator.validate(c256), "the compiler's code is not valid"
    ref = {256: oracle("fz_o", c256, cd), 64: oracle("fz_o", c64, cd)}
    if ref[256] is None or ref[64] is None:
        return [], [], True
    if ref[256][1] < 200_000:
        status, out, gas = execute(c256, cd, gas_limit=CAP)
        assert (status, out.hex(), gas) == ("return",) + ref[256], \
            "interp.c and run7979.py disagree"
    fails, refusals = [], []
    for name, width, build in cells(c256, c64, cd):
        if pick and not any(name.startswith(p) for p in pick):
            continue
        want, gas = ref[width]
        try:
            got = run(build(gas))
            less = run(build(gas - 1))
        except (NotImplementedError, AssertionError) as e:
            refusals.append((name, f"{type(e).__name__}: {str(e)[:70]}"))
            continue
        except Exception as e:                     # a crash in a translator
            fails.append((name, f"crash: {type(e).__name__}: {str(e)[:90]}"))
            continue
        if got == UNIMPLEMENTED:
            refusals.append((name, "traps: unimplemented"))
        elif got != want:
            fails.append((name, f"with gas {gas}: {got[:40]!r}, not {want[:40]!r}"))
        elif less != G.TRAP:
            fails.append((name, f"with gas {gas - 1}: {less[:40]!r}, not a trap"))
    return fails, refusals, False


def calldata_of(seed):
    return H.word(random.Random(seed ^ 0x5EED).choice(
        [0, 1, 2, 7, 255, (1 << 64) - 1, (1 << 255) + 3, 12345678901234567890123]))


def one(seed, pick, log):
    """Fuzz one seed."""
    src, src64 = Gen(seed, True).program(), Gen(seed, False).program()
    cd = calldata_of(seed)
    fails, refusals, skip = check(src, src64, cd, pick)
    if fails:
        with open(log, "a") as f:
            f.write(f"=== seed {seed} calldata {cd.hex()}\n")
            for name, why in fails:
                f.write(f"--- {name}: {why}\n")
            f.write(src if any(n.endswith("256") for n, _ in fails) else src64)
    return fails, refusals, skip


def kind(why):
    """What sort of failure a message reports, for telling failures alike."""
    return ("crash: " + why.split(":")[1].strip() if why.startswith("crash")
            else "trap" if "not a trap" in why
            else "out of gas" if "'trap: out of gas'" in why else "result")


def spans(lines):
    """Pieces of a program that might be deleted whole: each statement
    line, and each block from its opening line to its closing brace."""
    out = []
    for i, line in enumerate(lines[1:-1], 1):
        if line.rstrip().endswith("{"):
            pad = len(line) - len(line.lstrip())
            j = next(j for j in range(i + 1, len(lines))
                     if lines[j].rstrip() == " " * pad + "}")
            out.append((i, j + 1))
        elif line.strip() != "}":
            out.append((i, i + 1))
    return sorted(out, key=lambda s: s[0] - s[1])       # biggest first


def reduce(src, cd, cell, what):
    """The smallest program this can find, by deleting pieces of `src`,
    that still fails in `cell` the way `what` says."""
    def still(text):
        try:
            fails, _, skip = check(text, text, cd, [cell])
        except Exception:
            return False
        return any(n == cell and kind(w) == what for n, w in fails)
    lines, changed = src.rstrip("\n").split("\n"), True
    while changed:
        changed = False
        for a, b in spans(lines):
            trial = lines[:a] + lines[b:]
            if still("\n".join(trial) + "\n"):
                lines, changed = trial, True
                break
    return "\n".join(lines) + "\n"


def main(argv):
    if argv[1:2] == ["reduce"]:                   # reduce SEED CELL
        seed, cell = int(argv[2]), argv[3]
        wide = cell.endswith("256")
        src = Gen(seed, wide).program()
        H.compile_objects()
        fails, _, _ = check(src, src, calldata_of(seed), [cell])
        what = kind(next(w for n, w in fails if n == cell))
        print(f"# seed {seed} [{cell}]: {what}; calldata {calldata_of(seed).hex()}")
        print(reduce(src, calldata_of(seed), cell, what), end="")
        return 0
    if argv[1:2] == ["regress"]:                  # the programs of fuzz_cases.py
        from fuzz_cases import CASES
        H.compile_objects()
        bad = 0
        for name, cd, src, _ in CASES:
            fails, refusals, skip = check(src, src, H.word(cd))
            assert not skip, name
            for cell, why in fails:
                bad += 1
                print(f"FAIL  {name} [{cell}]: {why}")
            if not fails:
                print(f"PASS  {name}" + (f"  ({len(refusals)} cells refuse it)" if refusals else ""))
        return 1 if bad else 0
    nums = [int(a) for a in argv[1:] if a.isdigit()]
    pick = [p for a in argv[1:] if a.startswith("cells=") for p in a[6:].split(",")]
    first, count = (nums + [0, 20])[0], (nums + [0, 20])[1]
    log = os.path.join(H.BUILD, "fuzz-failures.txt")
    if "keep" not in argv and os.path.exists(log):
        os.unlink(log)
    H.compile_objects()
    bad = ran = discarded = 0
    refused = {}
    for seed in range(first, first + count):
        fails, refusals, skip = one(seed, pick, log)
        discarded += skip
        ran += not skip
        for name, why in refusals:
            refused[(name, why)] = refused.get((name, why), 0) + 1
        for name, why in fails:
            bad += 1
            print(f"FAIL  seed {seed} [{name}]: {why}")
    for (name, why), k in sorted(refused.items()):
        print(f"refused {k:3d}  [{name}] {why}")
    print(f"seeds {first}..{first + count - 1}: {ran} programs run, "
          f"{discarded} discarded, {bad} failures" + (f" (saved in {log})" if bad else ""))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
