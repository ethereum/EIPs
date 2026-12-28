"""EVM64 as pure opcode addition: no modes, no prefixes -- and, for
measurement against it, the EIP-7937 prefix encoding of the same set.

The 64-bit twin of an arithmetic or comparison opcode x in
0x01..0x1C is 0xC0+x, operating modulo 2^64; CALLDATALOAD64=0xE0,
MLOAD64=0xE1, MSTORE64=0xE2 move words whose values fit 64 bits.
Stack items remain 256-bit words.  All opcode numbers are
placeholders for measurement.

Because the twins are ordinary opcodes, validation covers
them for free: they are table entries under the fork rule — a fork
that adds instructions defines validation over its full instruction
set.  Nothing else changes.

compile_yul64() compiles the yul-compiler subset with 64-bit opcodes by
remapping the compiler's output stream before assembly; the stack
scheduling, calling conventions, and both backends (7979 and legacy)
are untouched.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "yul-compiler"))

from compile import Compiler, Parser                # noqa: E402
from compile import compile_yul as compile_yul_     # noqa: E402
from asm import Hand                                # noqa: E402

TWIN = {x: 0xC0 + x for x in (0x01, 0x02, 0x03, 0x04, 0x06, 0x10, 0x11,
                              0x12, 0x13, 0x14, 0x15, 0x16, 0x17, 0x18,
                              0x19, 0x1B, 0x1C)}
TWIN[0x35] = 0xE0                                   # CALLDATALOAD64
TWIN[0x51] = 0xE1                                   # MLOAD64
TWIN[0x52] = 0xE2                                   # MSTORE64


class Compiler64(Compiler):
    def assemble(self):
        out, i, src = [], 0, self.out
        while i < len(src):
            item = src[i]
            i += 1
            if isinstance(item, tuple):             # LABEL / PUSHLBL
                out.append(item)
                continue
            out.append(TWIN.get(item, item))
            if 0x5F < item <= 0x7F:                 # skip PUSH data
                n = item - 0x5F
                out.extend(src[i:i + n])
                i += n
        self.out = out
        return super().assemble()


def compile_yul(src, mode="7979"):
    """Compile a Yul-subset source text to EVM bytecode -- or assemble
    a program written by hand (asm.py), which has both modes' text."""
    if isinstance(src, Hand):
        return src.code(mode)
    return compile_yul_(src, mode)


def compile_yul64(src, mode="7979"):
    """Compile a Yul-subset source text to EVM64 bytecode."""
    if isinstance(src, Hand):
        return src.code(mode, "64")
    return Compiler64(mode).program(Parser(src).parse())


# EIP-7937 encoding of the same instruction set: C0 then the twin's own
# opcode (the memory twins after their own opcodes 0x35, 0x51, 0x52).
PREFIX_OF = {v: k for k, v in TWIN.items()}


class Compiler64Prefix(Compiler64):
    def assemble(self):
        out, i, src = [], 0, self.out
        while i < len(src):
            item = src[i]
            i += 1
            if isinstance(item, tuple):             # LABEL / PUSHLBL
                out.append(item)
                continue
            if item in TWIN:
                out.extend((0xC0, item))
            else:
                out.append(item)
            if 0x5F < item <= 0x7F:                 # skip PUSH data
                n = item - 0x5F
                out.extend(src[i:i + n])
                i += n
        self.out = out
        return Compiler.assemble(self)


def compile_yul64_prefix(src, mode="7979"):
    """Compile a Yul-subset source text to prefix-encoded EVM64 bytecode."""
    if isinstance(src, Hand):
        return src.code(mode, "64p")
    return Compiler64Prefix(mode).program(Parser(src).parse())


class PrefixedCode(bytes):
    """Prefix-encoded bytecode, read by the translators as if single-byte:
    code[pc] at a 0xC0 yields the twin's single-byte opcode, and
    size_of() steps over both bytes.  Positions are unchanged, so the
    PUSHed destinations in the code stay valid.  Slices and iteration
    are raw, as PUSH data must be."""
    prefixed = True

    def raw(self, i):
        return bytes.__getitem__(self, i)

    def __getitem__(self, i):
        v = bytes.__getitem__(self, i)
        if isinstance(i, int) and v == 0xC0:
            return TWIN[bytes.__getitem__(self, i + 1)]
        return v
