"""The tables of the EIPs, made from the harness's tables.

harness.py prints each table of exact figures, and README.md keeps
them.  This reads them there and writes the Markdown tables that the
EIPs carry: each figure rounded, its gain over the floor in
parentheses, and the geometric mean of a row's gains last.

    python3 tables.py                        every table
    python3 tables.py 7979-zisk              one of them
    python3 tables.py --from FILE            read harness.py's output, not README.md
    python3 tables.py --check FILE NAME...   is each named table in FILE, to the letter?

What a row is called in an EIP is said here and nowhere else.
"""

import math
import os
import re
import sys

# What each machine is called in an EIP.  A row of the harness is a
# machine and a word width, as jit/64; evmone and ethrex have no width
# in their names and are 256-bit.
MACHINES = {
    "interp": "plain interpreter",
    "evmone": "evmone Baseline",
    "ethrex": "ethrex",
    "ir": "interpreted register code",
    "naive": "naive compiler",
    "aot": "AOT compiler",
    "jit": "JIT compiler",
    "llvm": "LLVM",
    "c": "hand-written C",
}

# The row every gain is over: the floor, the plain interpreter.
REFERENCE = "interp/256"

# Each table of an EIP: the table of the harness it is taken from, and
# its rows in order.  interp is the floor, and the reference: gains are
# over it.  evmone is the status quo, a row like any other.  llvm and c
# are yardsticks, not machines proposed.  simple.c is in no EIP's table.  EIP-7979 shows the
# 256-bit rows, and EIP-8442 each machine at both widths.
TABLES = {
    "7979-instructions": ("instructions",
                          ["interp/256", "evmone", "ir/256", "naive/256",
                           "aot/256", "jit/256", "llvm/256", "c/256"]),
    # The Zisk table has no JIT compiler: a zkVM's guest cannot make
    # code as it runs.  It has ethrex, which is measured only there.
    "7979-zisk": ("zisk",
                  ["interp/256", "evmone", "ethrex", "ir/256", "naive/256",
                   "aot/256", "llvm/256", "c/256"]),
    "8442-instructions": ("instructions",
                          ["interp/256", "interp/64", "evmone",
                           "ir/256", "ir/64", "naive/256", "naive/64",
                           "aot/256", "aot/64", "jit/256", "jit/64",
                           "llvm/256", "llvm/64", "c/256", "c/64"]),
}

# Where each table of the harness begins: its heading in README.md, and
# the title harness.py prints over it.  The table is the first one of
# whole numbers after either.
SOURCES = {
    "instructions": ("## Measured results",
                     "executed RISC-V instructions (qemu)"),
    "zisk": ("## The cost in a zkVM", "Zisk zkVM cost"),
    "sp1": ("## The cost in a second zkVM", "SP1 gas"),
}


def read(path):
    """The harness's tables in the file at path: {source: (kernels,
    {row: [figure for each kernel]})}."""
    lines = open(path).read().split("\n")
    found = {}
    for source, marks in SOURCES.items():
        at = next((i for i, line in enumerate(lines)
                   if line.strip() in marks), None)
        if at is None:
            continue
        head = next(i for i in range(at, len(lines))
                    if lines[i].split()[:1] == ["VM"])
        kernels = re.split(r"\s{2,}", lines[head].strip())[1:]
        rows = {}
        for line in lines[head + 1:]:
            cells = line.split()
            if not cells:
                break
            rows[cells[0]] = [int(c) for c in cells[1:]]
            assert len(rows[cells[0]]) == len(kernels), line
        found[source] = (kernels, rows)
    return found


def figure(n):
    """A count, rounded: 8K, 864K, 3.5M, 279M."""
    millions = n / 1e6
    if round(millions, 1) >= 10:
        return f"{millions:.0f}M"
    if n >= 999_500:
        return f"{millions:.1f}M"
    return f"{n / 1e3:.0f}K"


def gain(r):
    """A gain: 2.7x, 9.8x, 10x, 251x."""
    return f"{r:.1f}x" if r < 9.95 else f"{r:.0f}x"


def label(row):
    machine, _, bits = row.partition("/")
    return f"{bits or 256}-bit {MACHINES[machine]}"


def table(name, found):
    """The lines of one EIP's table."""
    source, rows = TABLES[name]
    if source not in found:
        raise SystemExit(f"{name}: the source has no {source} table")
    kernels, figures = found[source]
    lacking = [r for r in rows if r not in figures]
    if lacking:
        raise SystemExit(f"{name}: the {source} table has no row "
                         + ", ".join(lacking))
    base = figures[REFERENCE]
    out = ["| | " + " | ".join(kernels) + " | geo mean |",
           "|---|" + "---:|" * (len(kernels) + 1)]
    for row in rows:
        counts = figures[row]
        gains = [b / c for b, c in zip(base, counts)]
        mean = math.prod(gains) ** (1 / len(gains))
        cells = [figure(c) if row == REFERENCE else f"{figure(c)} ({gain(g)})"
                 for c, g in zip(counts, gains)]
        out.append(f"| **{label(row)}** | " + " | ".join(cells)
                   + f" | **{gain(mean)}** |")
    return out


def main(argv):
    here = os.path.dirname(os.path.abspath(__file__))
    source = os.path.join(here, "README.md")
    args = argv[1:]
    if args[:1] == ["--from"]:
        source, args = args[1], args[2:]
    found = read(source)
    if args[:1] == ["--check"]:
        text = open(args[1]).read()
        missing = [n for n in args[2:]
                   if "\n".join(table(n, found)) + "\n" not in text]
        for n in args[2:]:
            print(("MISSING  " if n in missing else "present  ") + n)
        return 1 if missing else 0
    for n in args or TABLES:
        print(f"{n}\n\n" + "\n".join(table(n, found)) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
