"""What naive.py's naive translator reads -- naive.annotate's notes and the
gas and the need of each basic block -- as flat tables for naive64.c."""
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "yul-compiler"))

import naive                                  # noqa: E402

NO_NET = 1 << 40


def dump(code, path):
    """Write the tables for `code` to `path`.  Returns the assembly
    naive.py's translator emits for it, which naive64 must match."""
    T = naive.Translate64(code)
    n, N = T.n, len(code)
    col = lambda fill: [fill] * N             # noqa: E731
    isin, offset, entry, cst, flags = col(0), col(0), col(-1), col(0), col(0)
    gas, need, callsite, entj, entf = col(-1), col(0), col(-1), col(-1), col(-1)
    inputs, net, maxh = col(0), col(NO_NET), col(0)
    for pc, off in n.offset.items():
        isin[pc], offset[pc] = 1, off
        entry[pc] = -1 if n.entry[pc] is naive.OUTER else n.entry[pc]
    for pc, v in n.const.items():
        assert 0 <= v < 1 << 64, "constant wider than 64 bits"
        cst[pc] = v - (1 << 64) if v >= 1 << 63 else v
        flags[pc] |= 1
    for pc in n.folded:
        flags[pc] |= 2
    for pc in n.dests:
        flags[pc] |= 4
    for pc, g in T.gas.items():
        gas[pc] = g
    for pc, v in T.need.items():
        need[pc] = v
    for pc, d in n.callsite.items():
        callsite[pc] = d
    start = -1
    for (src, dest), off in n.enter.items():
        if src is None:
            start = off
            continue
        hit = False
        if code[src] in (naive.JUMP, naive.JUMPI) and T.branch_dest(src) == dest:
            entj[src] = off                   # entered by the jump
            hit = True
        if src + naive.size_of(code, src) == dest:
            entf[src] = off                   # entered by falling in
            hit = True
        assert hit
    for table, notes in ((inputs, n.inputs), (net, n.net), (maxh, n.maxh)):
        for e, v in notes.items():
            if e is not naive.OUTER:
                table[e] = v
    twin = [naive.TWIN_OF.get(op, -1) for op in range(256)]
    pops = [naive.INFO[op][0] if op in naive.INFO else 0 for op in range(256)]
    data = [N, naive.GAS_LIMIT, start, n.maxh[naive.OUTER]] + list(code)
    for a in (isin, offset, entry, cst, flags, gas, need, callsite, entj,
              entf, inputs, net, maxh, twin, pops):
        data += a
    with open(path, "wb") as f:
        f.write(struct.pack(f"<{len(data)}q", *data))
    return T.translate()
