"""The kernels in ethrex's interpreter, in the Zisk zkVM: the status quo
of the Zisk tables.

ethrex-guest is the stateless block validator LambdaClass built for
zkVMs.  Its EVM is a threaded interpreter that uses Zisk's accelerated
256-bit arithmetic.  Built with its `evm-test` feature, the Zisk guest
runs one bare frame per input: code, calldata and a gas limit in, and
out the status, the gas left and the Keccak-256 hash of the return data.

    RV_ETHREX   the guest ELF (ethrex-setup.sh says how to build it)
    RV_ZISKEMU  ziskemu (zisk-setup.sh)

A bare frame has no calldata, so each kernel runs with its argument
written into its code as a constant, in place of calldataload(0).  The
harness's own interpreter costs within 0.005% of its table figure on
that code.
"""
import os
import re
import subprocess
import tempfile

ETHREX = os.environ.get("RV_ETHREX")
OSAKA = 0x12
GAS = 10_000_000_000

_RC = [0x0000000000000001, 0x0000000000008082, 0x800000000000808A,
       0x8000000080008000, 0x000000000000808B, 0x0000000080000001,
       0x8000000080008081, 0x8000000000008009, 0x000000000000008A,
       0x0000000000000088, 0x0000000080008009, 0x000000008000000A,
       0x000000008000808B, 0x800000000000008B, 0x8000000000008089,
       0x8000000000008003, 0x8000000000008002, 0x8000000000000080,
       0x000000000000800A, 0x800000008000000A, 0x8000000080008081,
       0x8000000000008080, 0x0000000080000001, 0x8000000080008008]
_ROT = [[0, 36, 3, 41, 18], [1, 44, 10, 45, 2], [62, 6, 43, 15, 61],
        [28, 55, 25, 21, 56], [27, 20, 39, 8, 14]]
_M = (1 << 64) - 1


def keccak256(data):
    """Keccak-256, as the EVM's KECCAK256 (not SHA3-256's padding)."""
    rol = lambda v, n: ((v << n) | (v >> (64 - n))) & _M if n else v
    a = [[0] * 5 for _ in range(5)]
    data = bytearray(data) + b"\x01" + bytes(-(len(data) + 1) % 136)
    data[-1] |= 0x80
    for off in range(0, len(data), 136):
        for i in range(17):
            a[i % 5][i // 5] ^= int.from_bytes(data[off + 8 * i:off + 8 * i + 8], "little")
        for rc in _RC:
            c = [a[x][0] ^ a[x][1] ^ a[x][2] ^ a[x][3] ^ a[x][4] for x in range(5)]
            d = [c[(x - 1) % 5] ^ rol(c[(x + 1) % 5], 1) for x in range(5)]
            a = [[a[x][y] ^ d[x] for y in range(5)] for x in range(5)]
            b = [[0] * 5 for _ in range(5)]
            for x in range(5):
                for y in range(5):
                    b[y][(2 * x + 3 * y) % 5] = rol(a[x][y], _ROT[x][y])
            a = [[b[x][y] ^ (~b[(x + 1) % 5][y] & _M & b[(x + 2) % 5][y])
                  for y in range(5)] for x in range(5)]
            a[0][0] ^= rc
    return b"".join(a[i % 5][i // 5].to_bytes(8, "little") for i in range(4))


def frame(code, calldata=b"", gas=GAS, fork=OSAKA):
    """ethrex's evm::test_vector::encode_frame, in Zisk's input framing."""
    pad = lambda b: b + bytes(-len(b) % 8)
    raw = (b"evmt" + bytes([1, 2, fork, 0]) + gas.to_bytes(8, "little")
           + len(code).to_bytes(4, "little") + len(calldata).to_bytes(4, "little")
           + pad(code) + pad(calldata))
    return pad(len(raw).to_bytes(8, "little") + raw)


def run(ziskemu, code, env=None):
    """One frame.  Returns (Zisk VARIABLE cost, steps, ok, gas used,
    hash of the return data): ok is a successful return."""
    with tempfile.TemporaryDirectory() as d:
        inp, outp = os.path.join(d, "in"), os.path.join(d, "out")
        with open(inp, "wb") as f:
            f.write(frame(code))
        r = subprocess.run([ziskemu, "-e", ETHREX, "-i", inp, "-o", outp, "-X"],
                           env=env, capture_output=True, text=True)
        rep = r.stdout + r.stderr
        num = lambda k: int(re.search(rf"^{k}\s+([\d,]+)", rep, re.M)
                            .group(1).replace(",", ""))
        with open(outp, "rb") as f:
            out = f.read()
    assert len(out) >= 48, f"ethrex: {rep[-600:]}"
    ok = (out[0], out[1]) == (0, 0)
    length = int.from_bytes(out[4:8], "little")
    return (num("VARIABLE"), num("STEPS"), ok,
            GAS - int.from_bytes(out[8:16], "little"),
            out[16:48] if length else b"")


def constant_argument(src, n):
    """A kernel's source with its argument a constant."""
    if isinstance(src, str):
        assert src.count("calldataload(0)") == 1
        return src.replace("calldataload(0)", str(n))
    from asm import Hand
    text = {}
    for mode, t in src.text.items():
        assert t.count("push0 calldataload") == 1
        text[mode] = t.replace("push0 calldataload", f"push {n}")
    return Hand(text["legacy"], text["7979"])
