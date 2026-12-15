"""stream.py must emit, byte for byte, what opt.py emits: with its loop
planning off when stream.py has no loop table, and as it stands when it
has one, at 64 bits and at 256.  The kernels and the examples.  Translating each
also runs the assertions in stream.py: nothing read ahead of the block,
every instruction met once, the blocks' gas adding up."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "yul-compiler"))

from evm64 import compile_yul, compile_yul64        # noqa: E402
from harness import KERNELS                         # noqa: E402
from opt import Opt64, Opt256                       # noqa: E402
from stream import (Stream64, Stream256, loop_table,    # noqa: E402
                    deploy_table)
from test_translator import EXAMPLES                # noqa: E402


class NoLoops(Opt64):
    MERGE = HOIST = False


def main():
    programs = [(name, src) for name, src, *_ in KERNELS]
    programs += [(name, src) for name, src, _ in EXAMPLES]
    differ = 0
    for name, src in programs:
        code = compile_yul64(src, "7979")
        loops = loop_table(code)
        same = (Stream64(code).translate() == NoLoops(code).translate()
                and Stream64(code, loops).translate()
                == Opt64(code).translate())
        wide = compile_yul(src, "7979")
        same = same and Stream256(wide, loop_table(wide, Opt256)).translate() \
            == Opt256(wide).translate()
        differ += not same
        sizes = [len(block) for block, _ in Stream64(code).blocks()]
        print(f"{'PASS' if same else 'FAIL'}  {name:22s} code {len(code):3d} bytes,"
              f" tables {len(deploy_table(code)):2d} + {len(loops):2d};"
              f" {len(sizes):2d} blocks, the longest {max(sizes):2d} instructions")
    return differ


if __name__ == "__main__":
    raise SystemExit(main())
