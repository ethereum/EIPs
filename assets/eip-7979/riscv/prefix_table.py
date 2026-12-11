"""EIP-7937's prefix encoding against EIP-8442's single-byte opcodes, at
the four deployable tiers.

The same 64-bit instruction set is assembled two ways -- EIP-7937's
prefix (0xC0, then the twin's opcode) and EIP-8442's single-byte opcodes
(the twin's opcode plus 0xC0) -- and run on every kernel at each tier.
One bytecode interpreter, the PREFIX64 build of interp.c, runs every
interpreted cell, so across those rows the encoding is the only
difference.  The translators read prefixed code through PrefixedCode,
which decodes each prefix at translation time, as any translator would,
so after translation the encodings are the same code.
The metric is executed RISC-V instructions, counted exactly by qemu.

Prints one row per machine and encoding, one column per kernel, in the
layout README.md uses.  Run after setup.sh:

    . /tmp/rvenv.sh; python3 prefix_table.py
"""
import harness as H
from harness import compile_yul, Translate64, Translate256, Aot64, Aot256
from evm64 import compile_yul64, compile_yul64_prefix, PrefixedCode

# row name -> (tier, encoding); /64p is prefixed, /64 single-byte
ROWS = ["interp/256", "interp/64p", "interp/64",
        "ir/256", "ir/64p", "ir/64",
        "naive/256", "naive/64p", "naive/64",
        "aot/256", "aot/64p", "aot/64"]


def build_cells(name, src, calldata):
    t = name.replace(" ", "_")
    leg256, new256 = compile_yul(src, "legacy"), compile_yul(src, "7979")
    leg64, new64 = compile_yul64(src, "legacy"), compile_yul64(src, "7979")
    leg64p = compile_yul64_prefix(src, "legacy")
    new64p = PrefixedCode(compile_yul64_prefix(src, "7979"))
    return {
        "interp/256": H.build(f"{t}_pi256", leg256, calldata, prefix=True),
        "interp/64p": H.build(f"{t}_pi64p", leg64p, calldata, prefix=True),
        "interp/64":  H.build(f"{t}_pi64", leg64, calldata, prefix=True),
        "ir/256":     H.build(f"{t}_pr256", new256, calldata, ir_width=256),
        "ir/64p":     H.build(f"{t}_pr64p", new64p, calldata, ir_width=64),
        "ir/64":      H.build(f"{t}_pr64", new64, calldata, ir_width=64),
        "naive/256":    H.build(f"{t}_pj256", new256, calldata,
                              Translate256(new256).translate()),
        "naive/64p":    H.build(f"{t}_pj64p", new64p, calldata,
                              Translate64(new64p).translate()),
        "naive/64":     H.build(f"{t}_pj64", new64, calldata,
                              Translate64(new64).translate()),
        "aot/256":    H.build(f"{t}_pa256", new256, calldata,
                              Aot256(new256).translate()),
        "aot/64p":    H.build(f"{t}_pa64p", new64p, calldata,
                              Aot64(new64p).translate()),
        "aot/64":     H.build(f"{t}_pa64", new64, calldata,
                              Aot64(new64).translate()),
    }, len(leg64p), len(leg64)


def main():
    H.compile_objects()
    table, sizes = {}, {}
    for name, src, calldata, oracle, n in H.KERNELS:
        bins, nbytes_p, nbytes_s = build_cells(name, src, calldata)
        exp256 = H.word(oracle(n, (1 << 256) - 1)).hex()
        exp64 = H.word(oracle(n, H.MASK64)).hex()
        counts = {}
        for row in ROWS:
            got = H.run_binary(bins[row])
            assert got == (exp256 if row.endswith("/256") else exp64), (name, row, got)
            counts[row] = H.count_instructions(bins[row])
        table[name], sizes[name] = counts, (nbytes_p, nbytes_s)
        print(f"measured {name}: " + " ".join(f"{r}={counts[r]}" for r in ROWS))

    names = list(table)
    w = max(len(n) for n in names) + 2
    print("\nexecuted RISC-V instructions (qemu); /64p prefixed, /64 single-byte\n")
    print(f"{'VM':12s}" + "".join(f"{n:>{w}s}" for n in names))
    for row in ROWS:
        print(f"{row:12s}" + "".join(f"{table[n][row]:{w}d}" for n in names))
    print(f"\n{'ratio to interp/256':12s}")
    for row in ROWS:
        print(f"{row:12s}" + "".join(
            f"{table[n]['interp/256'] / table[n][row]:{w}.1f}" for n in names))
    print(f"\n{'prefix cost, interpreted':12s}")
    print(f"{'instructions':12s}" + "".join(
        f"{table[n]['interp/64p'] - table[n]['interp/64']:{w}d}" for n in names))
    print(f"{'over 1-byte':12s}" + "".join(
        f"{100 * (table[n]['interp/64p'] - table[n]['interp/64']) / table[n]['interp/64']:{w-1}.0f}%"
        for n in names))
    print(f"\n{'code bytes':12s}")
    print(f"{'prefixed':12s}" + "".join(f"{sizes[n][0]:{w}d}" for n in names))
    print(f"{'single-byte':12s}" + "".join(f"{sizes[n][1]:{w}d}" for n in names))


if __name__ == "__main__":
    main()
