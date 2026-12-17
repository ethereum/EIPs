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

This EIP introduces a new EVM opcode, `KECCAKF1600` (`0x21`), that computes the 24-round `Keccak-f[1600]` permutation in place on a 200-byte state in memory. It pops a single `offset` from the stack, applies `KECCAK-p[1600, 24]` as specified in FIPS 202 to `memory[offset : offset + 200]`, and writes the 200-byte result back to the same memory range.

## Motivation

The EVM currently exposes only `KECCAK256` (`0x20`), which fixes the sponge rate (136 bytes), padding and domain separation (`0x01 ... 0x80`), and output length (32 bytes). Many cryptographic constructions built on the same underlying `Keccak-f[1600]` permutation cannot use `KECCAK256` directly, including NIST FIPS 202 hash functions (SHA3-256, SHA3-512), extendable-output functions (SHAKE128, SHAKE256) used by post-quantum schemes such as ML-DSA and ML-KEM, incremental or streaming hashing, and sponge-based MACs or PRFs.

Emulating `Keccak-f[1600]` in EVM bytecode requires 24 rounds of 64-bit operations across 25 lanes and is orders of magnitude more expensive than native execution. Because execution clients already implement `Keccak-f[1600]` natively for `KECCAK256`, exposing the raw permutation as an opcode adds minimal complexity while enabling the full family of Keccak and SHA-3 constructions on chain.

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
| Static gas cost | `30` |

### Semantics

When `KECCAKF1600` is executed:

1. Pop one 256-bit unsigned integer `offset` from the stack. If the stack has fewer than 1 item, execution MUST halt with a stack underflow error.
2. Compute the memory expansion gas cost required to access the 200-byte range `[offset, offset + 200)`, expanding memory to `ceil((offset + 200) / 32) * 32` bytes if `offset + 200` exceeds the current memory size.
3. Charge `30 + memory_expansion_cost` gas. If `offset + 200` overflows or remaining gas is insufficient, execution MUST halt with an out-of-gas error without modifying memory.
4. Read the 200-byte array `B[0..199]` from `memory[offset : offset + 200]`.
5. Interpret `B` as a 5x5 array of 64-bit unsigned integer lanes `A[x][y]` (for `0 <= x < 5`, `0 <= y < 5`) in little-endian byte order per FIPS 202 Section 3.1.2:

   ```text
   A[x][y] = sum_{k=0}^{7} B[8 * (x + 5 * y) + k] * 2^(8 * k)
   ```

6. Apply the 24-round `KECCAK-p[1600, 24]` permutation (`Keccak-f[1600]`) as defined in FIPS 202 Section 3.3, consisting of rounds `i_r = 0, 1, ..., 23` of the step mappings `theta`, `rho`, `pi`, `chi`, and `iota`.
7. Encode the resulting 5x5 lane array back into 200 bytes `B'[0..199]` using the inverse of the little-endian mapping in step 5, and write `B'` to `memory[offset : offset + 200]`.

`KECCAKF1600` only mutates local execution memory and MUST be permitted in `STATICCALL` frames.

## Rationale

### In-place memory interface

A 1600-bit state is 200 bytes, which neither aligns to 32-byte EVM words nor fits within the 16-item stack reach of `DUP` and `SWAP` instructions. In sponge constructions, callers naturally XOR absorbed message blocks into a 200-byte memory buffer and read squeezed output bytes from that same buffer. Operating in place on a single `offset` keeps the opcode signature minimal, avoids stack juggling, and eliminates source/destination overlap edge cases. Callers that need to retain the pre-permutation state can copy it beforehand with `MCOPY`.

### Opcode assignment

Opcode `0x21` is unassigned and sits immediately after `KECCAK256` (`0x20`) in the cryptographic opcode range.

### Byte ordering

Using the FIPS 202 little-endian lane layout allows callers to absorb and squeeze message bytes directly in memory without byte-swapping, and matches the native memory layout used by existing client Keccak implementations.

### Gas cost

The static cost of `30` gas plus standard memory expansion cost matches the base cost of `KECCAK256`, which performs one `Keccak-f[1600]` permutation for an empty input. Exposing `KECCAKF1600` as an opcode rather than a precompile avoids call-frame overhead and buffer copying, which matters for multi-permutation workloads such as SHAKE128 and SHAKE256. The static gas constant may be adjusted based on execution client and proving benchmarks.

## Backwards Compatibility

This EIP introduces a previously unassigned opcode (`0x21`). Existing contracts that rely on `0x21` halting as an invalid opcode could exhibit different behavior. No other backwards compatibility issues are expected.

## Test Cases

In each test case below, `KECCAKF1600` is executed with `offset = 0` on initially empty memory. Expanding memory from 0 bytes to 224 bytes (7 words) costs `21` gas, so total gas used is `30 + 21 = 51` gas.

### Case 1: All-zero state

Input (200 bytes of `0x00`):

```text
0000000000000000000000000000000000000000000000000000000000000000
0000000000000000000000000000000000000000000000000000000000000000
0000000000000000000000000000000000000000000000000000000000000000
0000000000000000000000000000000000000000000000000000000000000000
0000000000000000000000000000000000000000000000000000000000000000
0000000000000000000000000000000000000000000000000000000000000000
0000000000000000
```

Output (200 bytes):

```text
e7dde140798f25f18a47c033f9ccd584eea95aa61e2698d54d49806f304715bd
57d05362054e288bd46f8e7f2da497ffc44746a4a0e5fe90762e19d60cda5b8c
9c05191bf7a630ad64fc8fd0b75a933035d617233fa95aeb0321710d26e6a6a9
5f55cfdb167ca58126c84703cd31b8439f56a5111a2ff20161aed9215a63e505
f270c98cf2febe641166c47b95703661cb0ed04f555a7cb8c832cf1c8ae83e8c
14263aae22790c94e409c5a224f94118c26504e72635f5163ba1307fe944f675
49a2ec5c7bfff1ea
```

### Case 2: Padded empty Keccak-256 block

Input (200 bytes: `B[0] = 0x01`, `B[135] = 0x80`, all other bytes `0x00`):

```text
0100000000000000000000000000000000000000000000000000000000000000
0000000000000000000000000000000000000000000000000000000000000000
0000000000000000000000000000000000000000000000000000000000000000
0000000000000000000000000000000000000000000000000000000000000000
0000000000000080000000000000000000000000000000000000000000000000
0000000000000000000000000000000000000000000000000000000000000000
0000000000000000
```

Output (200 bytes; the first 32 bytes equal `KECCAK256("")`):

```text
c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470
3dbb9a2cd87ca974b9a2b0ec61119bcb5cedf9c0c411221f6141a25f17c60d82
d24680abbcbfba815b762b24b751d5b1e85325ba5e6df23c10725bfe986ace3b
a2d24535a79f7dbabb153bb0d33c0dfa09cec712ebd7fe3b49a9194e859c82eb
ff11a645651a5d1b726be100f44641069fab7164e13487fe3609bbeebd88309c
baacb2a7ecb8e8de2145cf1db7623b16916d7210991b576bbe182362cf22fab7
d7af9f77f71afea3
```

### Case 3: Padded empty SHA3-256 block

Input (200 bytes: `B[0] = 0x06`, `B[135] = 0x80`, all other bytes `0x00`):

```text
0600000000000000000000000000000000000000000000000000000000000000
0000000000000000000000000000000000000000000000000000000000000000
0000000000000000000000000000000000000000000000000000000000000000
0000000000000000000000000000000000000000000000000000000000000000
0000000000000080000000000000000000000000000000000000000000000000
0000000000000000000000000000000000000000000000000000000000000000
0000000000000000
```

Output (200 bytes; the first 32 bytes equal `SHA3-256("")`):

```text
a7ffc6f8bf1ed76651c14756a061d662f580ff4de43b49fa82d80a4b80f8434a
5266beb7346bf3e26695ccca215987ff89bab376577bd9803b316afc55bdde28
cc8ee4f1193dac03e934e4c1ec3a1978791ee8af23a987c2331f6001e34a6821
5fe7099e467e2e28b8b682c2d21e7dd14e43afadd2e050f0b089a96afbf67553
1ef1fa3260b9c6c2b2a155f0d34d6863b2c28e988b3908d926d30b3e90103f91
1798474d6634fc3358de8f071a5c712b79973651927c0b145eebbdaaa7437385
e5707bfb0e6e1392
```

## Reference Implementation

The following Python 3 function implements the 200-byte `Keccak-f[1600]` permutation:

```python
import struct

MASK64 = (1 << 64) - 1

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
    return ((x << n) | (x >> (64 - n))) & MASK64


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
```

## Security Considerations

`KECCAKF1600` is a stateless, fixed-size permutation that performs constant work over 200 bytes of memory and charges standard EVM memory expansion gas, so its memory-exhaustion profile matches other memory-touching opcodes. Gas pricing should still be verified against execution client and ZK-EVM proving benchmarks to rule out computational denial-of-service vectors.

Because `KECCAKF1600` exposes the raw permutation rather than a complete hash function, contracts implementing sponge constructions (such as SHA-3 or SHAKE) are responsible for enforcing proper domain separation, padding, and capacity isolation.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
