---
title: Keccak-f[1600] Permutation Opcode
description: Add an EVM opcode computing the Keccak-f[1600] permutation in memory
author: Vitalik Buterin (@vbuterin)
discussions-to: https://ethereum-magicians.org/t/eip-keccak-f-1600-permutation-opcode/0
status: Draft
type: Standards Track
category: Core
created: 2026-12-17
---

## Abstract

This EIP introduces a new EVM opcode, `KECCAKF1600` (`0x21`), that computes the 24-round Keccak-f[1600] permutation in place on a 200-byte state in memory. It pops a single `offset` from the stack, applies `KECCAK-p[1600, 24]` as specified in National Institute of Standards and Technology (NIST) Federal Information Processing Standards (FIPS) 202 to `memory[offset : offset + 200]`, and writes the 200-byte result back to the same memory range.

## Motivation

The EVM currently exposes only `KECCAK256` (`0x20`), which fixes the sponge rate (136 bytes), padding and domain separation (`pad10*1`, i.e., `0x01 ... 0x80`, or `0x81` for a 1-byte pad), and output length (32 bytes). Many cryptographic constructions built on the same underlying Keccak-f[1600] permutation cannot use `KECCAK256` directly, including NIST FIPS 202 hash functions (SHA3-256, SHA3-512), extendable-output functions (SHAKE128, SHAKE256) used by post-quantum schemes such as Module-Lattice-Based Digital Signature Algorithm (ML-DSA) and Module-Lattice-Based Key-Encapsulation Mechanism (ML-KEM), incremental or streaming hashing, and sponge-based message authentication codes (MACs) or pseudorandom functions (PRFs).

Emulating Keccak-f[1600] in EVM bytecode requires 24 rounds of 64-bit operations across 25 lanes and is orders of magnitude more expensive than native execution. Because execution clients already implement Keccak-f[1600] natively for `KECCAK256`, exposing the raw permutation as an opcode adds minimal complexity while enabling the full family of Keccak and SHA-3 constructions on chain.

## Specification

The key words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT", "SHOULD", "SHOULD NOT", "RECOMMENDED", "NOT RECOMMENDED", "MAY", and "OPTIONAL" in this document are to be interpreted as described in [RFC 2119](https://www.rfc-editor.org/rfc/rfc2119) and [RFC 8174](https://www.rfc-editor.org/rfc/rfc8174).

### Opcode

A new opcode `KECCAKF1600` is introduced with the following parameters:

| Parameter | Value |
| --- | --- |
| Opcode | `0x21` |
| Mnemonic | `KECCAKF1600` |
| Stack inputs | 1 (`offset`) |
| Stack outputs | 0 |
| Static gas cost | 60 |

### Semantics

All integer calculations in steps 2 through 4 are performed in exact unbounded integer arithmetic. When `KECCAKF1600` is executed:

1. Pop one 256-bit unsigned integer `offset` from the stack. If the stack has fewer than 1 item, execution MUST halt with a stack underflow error.
2. Compute the memory expansion parameters for the 200-byte range `[offset, offset + 200)`:
   - `end = offset + 200`
   - `new_words = floor((end + 31) / 32)` (equivalently `ceil(end / 32)`)
   - `old_words = len(memory) / 32`
   - `memory_expansion_cost = C_mem(new_words) - C_mem(old_words)` if `new_words > old_words` else `0`, where `C_mem(a) = 3 * a + floor(a^2 / 512)`.
3. Charge `60 + memory_expansion_cost` gas. If remaining gas is less than `60 + memory_expansion_cost` (which also covers any `offset` large enough to overflow fixed-width client arithmetic during `offset + 200`, word-rounding, or `C_mem`), execution MUST halt with an out-of-gas error without expanding or modifying memory.
4. If `new_words > old_words`, extend `memory` with zero bytes to `new_words * 32` bytes (updating `MSIZE` accordingly). Unlike `KECCAK256`, there is no zero-length memory-expansion bypass because the accessed slice is always 200 bytes. Arbitrary byte-aligned `offset` values MUST be supported.
5. Read the 200-byte array `B[0..199]` from `memory[offset : offset + 200]`.
6. Interpret `B` as a 5x5 array of 64-bit unsigned integer lanes `A[x][y]` (`0 <= x < 5`, `0 <= y < 5`) in little-endian byte order per NIST FIPS PUB 202 (August 2015), Section 3.1.2 and Appendix B.1:

   ```text
   A[x][y] = sum_{k=0}^{7} B[8 * (x + 5 * y) + k] * 2^(8 * k)
   ```

7. Apply the 24-round `KECCAK-p[1600, 24]` permutation (Keccak-f[1600]) as defined in NIST FIPS 202 Sections 3.2, 3.3, and 3.4, consisting of rounds `i_r = 0, 1, ..., 23` of the step mappings theta, rho, pi, chi, and iota.
8. Encode the resulting 5x5 lane array back into 200 bytes `B'[0..199]` using the inverse of step 6, and write `B'` to `memory[offset : offset + 200]`. All memory bytes outside `[offset, offset + 200)` — including any bytes sharing the first or last 32-byte word — MUST remain unmodified.

`KECCAKF1600` only mutates local execution memory and MUST be permitted in `STATICCALL` frames. Upon normal completion, the program counter advances by 1.

## Rationale

### In-place memory interface

A 1600-bit state is 200 bytes, which neither aligns to 32-byte EVM words nor fits within the 16-item stack reach of `DUP` and `SWAP` instructions. In sponge constructions, callers naturally XOR absorbed message blocks into a 200-byte memory buffer and read squeezed output bytes from that same buffer. Operating in place on a single `offset` keeps the opcode signature minimal, avoids `DUP1` overhead on every sponge step, and eliminates source/destination overlap edge cases. Callers that need to reuse a precomputed midstate (for example, in keyed sponges or branching trees) can copy the 200-byte buffer beforehand using `MCOPY` ([EIP-5656](./eip-5656.md)).

### Fixed 24 rounds

Fixing the round count to 24 (Keccak-f[1600]) rather than exposing a configurable round count (`KECCAK-p[1600, n_r]`) keeps the stack interface to a single operand, prevents accidental weakened-round usage, and gives zero-knowledge Ethereum Virtual Machine (ZK-EVM) provers a single fixed-shape circuit. Although this omits 12-round variants such as TurboSHAKE and KangarooTwelve, 24-round Keccak-f[1600] covers all NIST FIPS 202 functions (SHA-3 and SHAKE) and Ethereum's Keccak-256.

### Opcode assignment and byte ordering

Opcode `0x21` is unassigned and sits immediately after `KECCAK256` (`0x20`) in the cryptographic opcode range. Note that `KECCAKF1600` is the first opcode in `0x00..0x2F` that writes to memory, so static analyzers, compilers, and tracers must account for its 200-byte memory write effect.

Using the FIPS 202 little-endian lane layout allows callers to absorb and squeeze message bytes directly in memory without byte-swapping. It also matches the native state representation already used by execution client Keccak implementations.

### Gas cost

The static cost of 60 gas plus standard memory expansion cost matches `KECCAK256(0, 135)` (one non-empty permutation block: `30 + 6 * 5 = 60` gas) and remains comfortably above the 24-gas cost of a 200-byte `MCOPY` to account for 400 bytes of memory I/O (200 bytes read plus 200 bytes written, spanning up to 8 unaligned words each) alongside the 24-round permutation. Exposing `KECCAKF1600` as an opcode rather than a precompile avoids `STATICCALL` frame overhead and calldata/returndata copying for multi-permutation workloads such as SHAKE128 and SHAKE256. The static gas constant is provisional and should be finalized against execution client benchmarks (including unaligned write-back such as `offset = 25`) and ZK-EVM proving costs (cf. [EIP-7667](./eip-7667.md)), where significantly higher hash proving costs could favor raising the constant or pairing with higher-level sponge precompiles.

## Backwards Compatibility

This EIP introduces a previously unassigned opcode (`0x21`). Existing contracts that rely on `0x21` halting as an invalid opcode could exhibit different behavior. No other backwards compatibility issues are expected.

## Test Cases

### Case 1: All-zero state from empty memory

- Pre-state: `offset = 0`, `len(memory) = 0`
- Post-state: `MSIZE = 224` (7 words)
- Gas used: `60 + 21 = 81`

Input (`memory[0 : 200]`, 200 zero bytes):

```text
0000000000000000000000000000000000000000000000000000000000000000
0000000000000000000000000000000000000000000000000000000000000000
0000000000000000000000000000000000000000000000000000000000000000
0000000000000000000000000000000000000000000000000000000000000000
0000000000000000000000000000000000000000000000000000000000000000
0000000000000000000000000000000000000000000000000000000000000000
0000000000000000
```

Output (`memory[0 : 200]`):

```text
e7dde140798f25f18a47c033f9ccd584eea95aa61e2698d54d49806f304715bd
57d05362054e288bd46f8e7f2da497ffc44746a4a0e5fe90762e19d60cda5b8c
9c05191bf7a630ad64fc8fd0b75a933035d617233fa95aeb0321710d26e6a6a9
5f55cfdb167ca58126c84703cd31b8439f56a5111a2ff20161aed9215a63e505
f270c98cf2febe641166c47b95703661cb0ed04f555a7cb8c832cf1c8ae83e8c
14263aae22790c94e409c5a224f94118c26504e72635f5163ba1307fe944f675
49a2ec5c7bfff1ea
```

### Case 2: Padded empty Keccak-256 block (partial memory expansion)

- Pre-state: `offset = 0`, `len(memory) = 160` (5 words, e.g., after `MSTORE8(0, 0x01)` and `MSTORE8(135, 0x80)`), with `B[0] = 0x01`, `B[135] = 0x80`, and all other bytes `0x00`
- Post-state: `MSIZE = 224` (7 words)
- Gas used: `60 + (21 - 15) = 66`

Input (`memory[0 : 200]` after zero-extension):

```text
0100000000000000000000000000000000000000000000000000000000000000
0000000000000000000000000000000000000000000000000000000000000000
0000000000000000000000000000000000000000000000000000000000000000
0000000000000000000000000000000000000000000000000000000000000000
0000000000000080000000000000000000000000000000000000000000000000
0000000000000000000000000000000000000000000000000000000000000000
0000000000000000
```

Output (`memory[0 : 200]`; the first 32 bytes equal `KECCAK256("")`):

```text
c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470
3dbb9a2cd87ca974b9a2b0ec61119bcb5cedf9c0c411221f6141a25f17c60d82
d24680abbcbfba815b762b24b751d5b1e85325ba5e6df23c10725bfe986ace3b
a2d24535a79f7dbabb153bb0d33c0dfa09cec712ebd7fe3b49a9194e859c82eb
ff11a645651a5d1b726be100f44641069fab7164e13487fe3609bbeebd88309c
baacb2a7ecb8e8de2145cf1db7623b16916d7210991b576bbe182362cf22fab7
d7af9f77f71afea3
```

### Case 3: Padded empty SHA3-256 block (pre-expanded memory)

- Pre-state: `offset = 0`, `len(memory) = 224` (7 words), with `B[0] = 0x06`, `B[135] = 0x80`, and all other bytes `0x00`
- Post-state: `MSIZE = 224` (7 words)
- Gas used: `60` (0 expansion gas)

Input (`memory[0 : 200]`):

```text
0600000000000000000000000000000000000000000000000000000000000000
0000000000000000000000000000000000000000000000000000000000000000
0000000000000000000000000000000000000000000000000000000000000000
0000000000000000000000000000000000000000000000000000000000000000
0000000000000080000000000000000000000000000000000000000000000000
0000000000000000000000000000000000000000000000000000000000000000
0000000000000000
```

Output (`memory[0 : 200]`; the first 32 bytes equal `SHA3-256("")`):

```text
a7ffc6f8bf1ed76651c14756a061d662f580ff4de43b49fa82d80a4b80f8434a
5266beb7346bf3e26695ccca215987ff89bab376577bd9803b316afc55bdde28
cc8ee4f1193dac03e934e4c1ec3a1978791ee8af23a987c2331f6001e34a6821
5fe7099e467e2e28b8b682c2d21e7dd14e43afadd2e050f0b089a96afbf67553
1ef1fa3260b9c6c2b2a155f0d34d6863b2c28e988b3908d926d30b3e90103f91
1798474d6634fc3358de8f071a5c712b79973651927c0b145eebbdaaa7437385
e5707bfb0e6e1392
```

### Case 4: Chained dense state at unaligned offset with adjacent-byte preservation

- Pre-state: `offset = 25`, `len(memory) = 256` (8 words), `memory[0 : 25]` and `memory[225 : 256]` filled with `0xFF`, and `memory[25 : 225]` set to the 200-byte output of Case 1 (exercising all 25 lanes including capacity bytes `B[136..199]`)
- Post-state: `MSIZE = 256`, `memory[0 : 25]` and `memory[225 : 256]` remain unchanged (`0xFF`), and `memory[25 : 225]` equals the output below
- Gas used: `60`

Output (`memory[25 : 225]`):

```text
3ccb6ef94d955c2d6db55770d02c336a6c6bd770128d3d0994d06955b2d9208a
56f1e7e5994f9c4f38fb65daa2b957f90daf7512ae3d7785f710d8c347f2f4fa
59879af7e69e1b1f25b498ee0fccfee4a168ceb9b661ce684f978fbac466eade
f5b1af6e833dc433d9db1927045406e065128309f0a9f87c434717bfa64954fd
404b99d833addd9774e70b5dfcd5ea483cb0b755eec8b8e3e9429e646e22a091
7bddbae729310e90e8cca3fac59e2a20b63d1c4e4602345b59104ca4624e9f60
5cbf8f6ad26cd020
```

### Case 5: Edge cases and exceptional halts

Implementations should also verify the following boundary conditions:

| Scenario | Pre-state | Expected result |
| --- | --- | --- |
| Stack underflow | Empty stack | Halt with stack underflow |
| Exact OOG (empty memory) | `offset = 0`, `len(memory) = 0`, `gas = 80` | Halt with out-of-gas; memory unchanged |
| Exact OOG (pre-expanded) | `offset = 0`, `len(memory) = 224`, `gas = 59` | Halt with out-of-gas; memory unchanged |
| Word-expansion boundary | `offset = 24`, `len(memory) = 0` | Succeeds; `MSIZE = 224`; gas = 81 |
| Word-expansion boundary +1 | `offset = 25`, `len(memory) = 0` | Succeeds; `MSIZE = 256`; gas = 84 |
| Arithmetic overflow bounds | `offset` in `{2^64 - 200, 2^256 - 231, 2^256 - 201, 2^256 - 200, 2^256 - 1}` | Halt with out-of-gas; memory unchanged |
| `STATICCALL` frame | `offset = 0`, `len(memory) = 0`, `gas >= 81` | Succeeds identically to Case 1 |

## Reference Implementation

The following Python 3 code implements both the 200-byte Keccak-f[1600] permutation and the EVM opcode execution wrapper:

```python
import struct

MASK64 = (1 << 64) - 1
GAS_KECCAKF1600 = 60

ROUND_CONSTANTS = (
    0x0000000000000001, 0x0000000000008082, 0x800000000000808A, 0x8000000080008000,
    0x000000000000808B, 0x0000000080000001, 0x8000000080008081, 0x8000000000008009,
    0x000000000000008A, 0x0000000000000088, 0x0000000080008009, 0x000000008000000A,
    0x000000008000808B, 0x800000000000008B, 0x8000000000008089, 0x8000000000008003,
    0x8000000000008002, 0x8000000000000080, 0x000000000000800A, 0x800000008000000A,
    0x8000000080008081, 0x8000000000008080, 0x0000000080000001, 0x8000000080008008,
)

ROTATION_OFFSETS = (
    (0, 36, 3, 41, 18),
    (1, 44, 10, 45, 2),
    (62, 6, 43, 15, 61),
    (28, 55, 25, 21, 56),
    (27, 20, 39, 8, 14),
)


def rotl64(x: int, n: int) -> int:
    return x if n == 0 else ((x << n) | (x >> (64 - n))) & MASK64


def keccak_f_1600(state: bytes) -> bytes:
    assert len(state) == 200
    lanes = struct.unpack("<25Q", state)
    a = [[lanes[x + 5 * y] for y in range(5)] for x in range(5)]

    for rc in ROUND_CONSTANTS:
        # Theta
        c = [a[x][0] ^ a[x][1] ^ a[x][2] ^ a[x][3] ^ a[x][4] for x in range(5)]
        d = [c[(x - 1) % 5] ^ rotl64(c[(x + 1) % 5], 1) for x in range(5)]
        for x in range(5):
            for y in range(5):
                a[x][y] ^= d[x]

        # Rho and Pi
        b = [[0] * 5 for _ in range(5)]
        for x in range(5):
            for y in range(5):
                b[y][(2 * x + 3 * y) % 5] = rotl64(a[x][y], ROTATION_OFFSETS[x][y])

        # Chi
        for x in range(5):
            for y in range(5):
                a[x][y] = b[x][y] ^ ((~b[(x + 1) % 5][y] & MASK64) & b[(x + 2) % 5][y])

        # Iota
        a[0][0] ^= rc

    return struct.pack("<25Q", *(a[x][y] for y in range(5) for x in range(5)))


def memory_cost(words: int) -> int:
    return 3 * words + (words * words) // 512


def keccakf1600_opcode(evm) -> None:
    if len(evm.stack) < 1:
        raise StackUnderflowError
    offset = evm.stack.pop()

    end = offset + 200
    new_words = (end + 31) // 32
    old_words = len(evm.memory) // 32
    expansion_cost = (
        memory_cost(new_words) - memory_cost(old_words) if new_words > old_words else 0
    )

    total_gas = GAS_KECCAKF1600 + expansion_cost
    if evm.gas_left < total_gas:
        raise OutOfGasError
    evm.gas_left -= total_gas

    if new_words > old_words:
        evm.memory.extend(b"\x00" * ((new_words - old_words) * 32))

    state = bytes(evm.memory[offset : offset + 200])
    evm.memory[offset : offset + 200] = keccak_f_1600(state)
    evm.pc += 1
```

## Security Considerations

`KECCAKF1600` is a stateless, fixed-size permutation that performs constant work over 200 bytes of memory and charges standard EVM memory expansion gas, so its memory-exhaustion profile matches other memory-touching opcodes. Gas pricing should still be verified against execution client benchmarks (including unaligned memory write-back) and ZK-EVM proving costs to rule out computational denial-of-service vectors. Clients targeting big-endian hosts or strict-alignment architectures must decode and encode the 200-byte slice explicitly in little-endian order rather than casting an unaligned memory pointer.

Because `KECCAKF1600` exposes the raw permutation rather than a complete hash function, contracts implementing sponge constructions (such as SHA-3 or SHAKE) are responsible for enforcing proper domain separation, padding, and capacity isolation. In particular, every standard FIPS 202 sponge rate (72, 104, 136, and 168 bytes) is congruent to 8 mod 32, so absorbing the trailing 8 bytes of a rate block with an unmasked 32-byte `MSTORE` will corrupt the capacity bytes of the state. Callers must also handle single-byte padding (`len % rate == rate - 1`), where the domain-separation byte and final `0x80` bit XOR into the same byte (`0x81` for Keccak, `0x86` for SHA-3, `0x9F` for SHAKE).

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
