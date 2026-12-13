"""A small assembler, for programs the compiler in ../yul-compiler does
not emit: a jump or a fall into a CALLDEST, which enters a subroutine
without a call.  `name:` is a label, `push @name` pushes its position,
`push n` a constant below 256; every other word is an opcode's name.
`;` starts a comment.

A program is assembled three ways, as the compiler's output is: with
today's 256-bit instructions; with the 64-bit instructions at the
harness's single-byte placeholder opcodes; and with them in the prefix
encoding, two bytes each (evm64.py).
"""

OPS = {"stop": 0x00, "add": 0x01, "mul": 0x02, "sub": 0x03, "div": 0x04,
       "mod": 0x06, "lt": 0x10, "gt": 0x11, "eq": 0x14, "iszero": 0x15,
       "and": 0x16, "or": 0x17, "xor": 0x18, "shl": 0x1B, "shr": 0x1C,
       "calldataload": 0x35, "pop": 0x50, "mload": 0x51, "mstore": 0x52,
       "jump": 0x56, "jumpi": 0x57, "jumpdest": 0x5B, "push0": 0x5F,
       "calldest": 0xBB, "callsub": 0xBC, "returnsub": 0xBF,
       "return": 0xF3, "revert": 0xFD}
OPS.update({f"dup{i}": 0x7F + i for i in range(1, 17)})
OPS.update({f"swap{i}": 0x8F + i for i in range(1, 17)})


def assemble(text, encoding="256"):
    """The bytes of an assembly text: encoding is "256", "64" or "64p"
    (the prefix encoding)."""
    from evm64 import TWIN
    assert encoding in ("256", "64", "64p")
    words = []
    for line in text.splitlines():
        words += line.split(";")[0].split()
    items, k = [], 0
    while k < len(words):
        if words[k] == "push":
            items.append(("push", words[k + 1]))
            k += 2
        else:
            items.append((words[k],))
            k += 1

    def encode(item, at):
        if item[0] == "push":
            v = at[item[1][1:]] if item[1].startswith("@") else int(item[1])
            assert 0 <= v < 256, "one-byte constants and destinations"
            return bytes([0x60, v])
        op = OPS[item[0]]
        if encoding == "64" and op in TWIN:
            return bytes([TWIN[op]])
        if encoding == "64p" and op in TWIN:
            return bytes([0xC0, op])
        return bytes([op])
    at, pc = {}, 0
    for item in items:
        if item[0].endswith(":"):
            at[item[0][:-1]] = pc
        elif item[0] == "push":
            pc += 2
        else:
            pc += len(encode(item, at))
    return b"".join(encode(item, at) for item in items
                    if not item[0].endswith(":"))


class Hand:
    """A program assembled by hand, in the two forms the compiler gives
    a Yul program: with today's instructions alone, calls made of
    dynamic jumps; and with EIP-7979's."""

    def __init__(self, legacy, new):
        self.text = {"legacy": legacy, "7979": new}

    def code(self, mode, encoding="256"):
        return assemble(self.text[mode], encoding)
