"""simple.c against interp.c: on the kernels and the examples, on
today's code and on code with EIP-7979's instructions, the two must
return the same result and charge the same gas."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "yul-compiler"))

import harness as H                                 # noqa: E402
from run7979 import execute                         # noqa: E402


def run(src, tag, code, calldata):
    obj = os.path.join(H.BUILD, f"gas_{src}.o")
    r = H.sh(H.GCC + H.CFLAGS + ["-Wall", "-DREPORT_GAS", "-c", "-o", obj,
                                 os.path.join(HERE, src + ".c")])
    assert r.returncode == 0, r.stderr
    pd = os.path.join(H.BUILD, f"{tag}_pd.c")
    with open(pd, "w") as f:
        f.write(H.prog_data(code, calldata))
    out = os.path.join(H.BUILD, tag)
    r = H.sh(H.GCC + H.CFLAGS + ["-o", out, pd, obj,
                                 os.path.join(H.BUILD, "runtime.o")])
    assert r.returncode == 0, r.stderr
    return H.sh([H.QEMU, out]).stdout


def main():
    H.compile_objects()
    cases = [(name, src, calldata) for name, src, calldata, _, _ in H.KERNELS]
    more = [(n, s, [(H.word(c), H.word(r)) for c, r in cs])
            for n, s, cs in H.MORE_EXAMPLES]
    cases += [(name, src, cd) for name, src, cs in H.EXAMPLES + more
              for cd, _ in cs]
    bad = 0
    for name, src, calldata in cases:
        for kind in ("legacy", "7979"):
            code = H.compile_yul(src, kind)
            a = run("interp", "gas_i", code, calldata)
            b = run("simple", "gas_s", code, calldata)
            ok = a == b and a.strip() != ""
            bad += not ok
            print(("PASS  " if ok else "FAIL  ") + f"{name} ({kind}): "
                  + " ".join(a.split())[:60])
    # A CALLSUB to a 0xBB that is PUSH data must fail, in both and in the
    # Python reference: PUSH2 0xBB00; POP; PUSH1 1; CALLSUB; STOP.
    code = bytes([0x61, 0xBB, 0x00, 0x50, 0x60, 0x01, 0xBC, 0x00])
    want = "CALLSUB to non-CALLDEST"
    got = [run("interp", "gas_i", code, b""), run("simple", "gas_s", code, b""),
           execute(code, b"")[0]]
    ok = all(want in g for g in got)
    bad += not ok
    print(("PASS  " if ok else "FAIL  ") + "CALLSUB into PUSH data is refused")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
