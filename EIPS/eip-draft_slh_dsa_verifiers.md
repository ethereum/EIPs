---
title: SLH-DSA protocol verifiers for proof frames
description: Claim-only verifiers for the twelve FIPS 205 SLH-DSA parameter sets, evaluated natively in frame transaction proof frames
author: lightclient (@lightclient), Ansgar Dietrichs (@adietrichs)
discussions-to: https://ethereum-magicians.org/t/frame-transaction/27617
status: Draft
type: Standards Track
category: Core
created: 2026-12-16
requires: 8141
---

## Abstract

This EIP adds twelve protocol verifiers to [EIP-8141](./eip-8141.md), one for each parameter set of SLH-DSA, the stateless hash-based signature standard of FIPS 205[^fips205]. Each is a claim-only address that a proof frame targets. The proof carries the signer's public key and a signature; the claim's key is the Keccak-256 hash of the public key, and its message is signed as is, with the empty context string, so any FIPS 205 signer, including a hardware security module or a key management service, can authorize a frame transaction without exporting its key. A client evaluates the verifiers natively, and each is priced by the hash computations its parameter set runs, at the rates the EVM already charges for those hash functions.

## Motivation

EIP-8141 lets a proof frame carry a signature of any scheme a contract can verify, but a contract verifier runs the whole hash-based verification in the EVM. Contract verifiers for SLH-DSA-SHA2-128s have been measured at roughly 800,000 gas, several times `MAX_VERIFY_GAS`, so a transaction authorized this way cannot use the public mempool, and a signature that a contract verifies from its calldata can never leave the transaction, as EIP-8141 explains under *Claim-only protocol verifiers*.

leanSPHINCS is the post-quantum scheme the protocol verifies itself. It is new, built on Keccak, and not a NIST standard, and regulated custodians, issuers, and institutions must keep signing keys in validated hardware, which implements the NIST standards: FIPS 204 ML-DSA and FIPS 205 SLH-DSA. Of the two, SLH-DSA is the conservative choice: like leanSPHINCS it is a stateless hash-based scheme, so verifying it natively adds no assumption, such as the hardness of a lattice problem, to those the protocol's post-quantum security already rests on. Hardware security modules, cloud key management services, and smart cards ship FIPS 205 signing today.

Native verification gives those keys a cost that reflects the work, a place in the public mempool once its cap allows, and claims that a later aggregation EIP can cover.

## Specification

### Constants

| Name                          | Address           | Parameter set       | Gas cost |
|-------------------------------|-------------------|---------------------|----------|
| `SLHDSA_SHA2_128S_VERIFIER`   | `address(0x81a4)` | SLH-DSA-SHA2-128s   | 93500    |
| `SLHDSA_SHAKE_128S_VERIFIER`  | `address(0x81a5)` | SLH-DSA-SHAKE-128s  | 98400    |
| `SLHDSA_SHA2_128F_VERIFIER`   | `address(0x81a6)` | SLH-DSA-SHA2-128f   | 282100   |
| `SLHDSA_SHAKE_128F_VERIFIER`  | `address(0x81a7)` | SLH-DSA-SHAKE-128f  | 296700   |
| `SLHDSA_SHA2_192S_VERIFIER`   | `address(0x81a8)` | SLH-DSA-SHA2-192s   | 144700   |
| `SLHDSA_SHAKE_192S_VERIFIER`  | `address(0x81a9)` | SLH-DSA-SHAKE-192s  | 144000   |
| `SLHDSA_SHA2_192F_VERIFIER`   | `address(0x81aa)` | SLH-DSA-SHA2-192f   | 423800   |
| `SLHDSA_SHAKE_192F_VERIFIER`  | `address(0x81ab)` | SLH-DSA-SHAKE-192f  | 435900   |
| `SLHDSA_SHA2_256S_VERIFIER`   | `address(0x81ac)` | SLH-DSA-SHA2-256s   | 216000   |
| `SLHDSA_SHAKE_256S_VERIFIER`  | `address(0x81ad)` | SLH-DSA-SHAKE-256s  | 215700   |
| `SLHDSA_SHA2_256F_VERIFIER`   | `address(0x81ae)` | SLH-DSA-SHA2-256f   | 438700   |
| `SLHDSA_SHAKE_256F_VERIFIER`  | `address(0x81af)` | SLH-DSA-SHAKE-256f  | 447500   |

The addresses are provisional devnet assignments, like those of EIP-8141's verifiers, and are subject to the same placement rule.

The parameter sets are those of FIPS 205 Table 2. The ones this EIP relies on, with the public key and signature sizes they fix, are:

| Parameter set      | `n` | `h` | `d` | `h'` | `a` | `k` | `m` | Public key | Signature |
|--------------------|-----|-----|-----|------|-----|-----|-----|------------|-----------|
| SLH-DSA-SHA2-128s  | 16  | 63  | 7   | 9    | 12  | 14  | 30  | 32         | 7856      |
| SLH-DSA-SHAKE-128s | 16  | 63  | 7   | 9    | 12  | 14  | 30  | 32         | 7856      |
| SLH-DSA-SHA2-128f  | 16  | 66  | 22  | 3    | 6   | 33  | 34  | 32         | 17088     |
| SLH-DSA-SHAKE-128f | 16  | 66  | 22  | 3    | 6   | 33  | 34  | 32         | 17088     |
| SLH-DSA-SHA2-192s  | 24  | 63  | 7   | 9    | 14  | 17  | 39  | 48         | 16224     |
| SLH-DSA-SHAKE-192s | 24  | 63  | 7   | 9    | 14  | 17  | 39  | 48         | 16224     |
| SLH-DSA-SHA2-192f  | 24  | 66  | 22  | 3    | 8   | 33  | 42  | 48         | 35664     |
| SLH-DSA-SHAKE-192f | 24  | 66  | 22  | 3    | 8   | 33  | 42  | 48         | 35664     |
| SLH-DSA-SHA2-256s  | 32  | 64  | 8   | 8    | 14  | 22  | 47  | 64         | 29792     |
| SLH-DSA-SHAKE-256s | 32  | 64  | 8   | 8    | 14  | 22  | 47  | 64         | 29792     |
| SLH-DSA-SHA2-256f  | 32  | 68  | 17  | 4    | 9   | 35  | 49  | 64         | 49856     |
| SLH-DSA-SHAKE-256f | 32  | 68  | 17  | 4    | 9   | 35  | 49  | 64         | 49856     |

Every set uses `lg_w = 4`, so a WOTS+ signature has `len = 2n + 3` chains.

### Protocol verifiers

Each address above is a **protocol verifier** as EIP-8141 defines them: a reserved claim-only address, not a precompile, that only a proof frame targeting it directly can invoke. The rules EIP-8141 gives for its protocol verifiers apply unchanged: any other direct message call halts exceptionally in the called context, an [EIP-7702](./eip-7702.md) delegation designating the address resolves to empty code, native evaluation reads no state and records nothing in the block access list, the address may be the beneficiary of `SELFDESTRUCT`, and a proof frame targeting it pays the warm account access.

A client evaluates each verifier natively, without executing EVM code, on the proof frame's input `key (32 bytes) || msg (32 bytes) || proof`, where `msg` is the canonical signature hash when the frame's `msg` is zero. The claim holds if `proof` is a valid signature of `msg` under `key` and the frame's remaining execution gas covers the verifier's gas cost.

For the verifier of a parameter set with security parameter `n`:

- `key` is `keccak256(pk)`, where `pk` is the FIPS 205 public key `PK.seed || PK.root` of `2n` bytes.
- `proof` is `pk (2n bytes) || signature`, where `signature` is the FIPS 205 signature encoding `R || SIG_FORS || SIG_HT` of the length in the table above.
- The signature is checked over `msg` with `slh_verify`, FIPS 205 Algorithm 24, with the empty context string: the message it verifies internally, by Algorithm 20, is `0x00 || 0x00 || msg`, 34 bytes. This is the pure variant of SLH-DSA; `msg` is not pre-hashed again.

```python
def slhdsa_verifier(ps, input) -> bool:
    pk_len, sig_len = 2 * ps.n, ps.signature_length
    if len(input) != 64 + pk_len + sig_len:
        return False
    key, msg = input[0:32], input[32:64]
    pk, signature = input[64:64 + pk_len], input[64 + pk_len:]
    if key != keccak256(pk):
        return False
    # FIPS 205 Algorithm 24 for parameter set ps, with ctx = b"": it verifies
    # the 34-byte message 0x00 || 0x00 || msg by Algorithm 20.
    return slh_verify(ps, msg, signature, b"", pk)
```

Every string of the signature length is the encoding of exactly one signature, so the verifier parses nothing beyond the lengths: an input of any other length, a `key` that is not the hash of the public key, or a signature that Algorithm 24 rejects makes the claim fail, and the transaction with it.

### Gas

A proof frame targeting one of these verifiers is charged as EIP-8141 specifies: its full `limits.execution`, whatever the verifier consumes, plus `FRAME_TX_PER_FRAME_COST` and the warm account access. The claim holds only if the frame's remaining execution gas covers the verifier's gas cost from the table above.

### Mempool

In EIP-8141's mempool rules, a proof frame targeting one of these verifiers is treated like a proof frame whose verifier is a protocol verifier EIP-8141 defines: its semantics are fully protocol-defined, it depends on no state, a node may evaluate it directly, and the acceptance algorithm verifies its claim before reading any state, in frame order. This EIP does not change `MAX_VERIFY_GAS`.

### Aggregation

The claim of a proof frame targeting one of these verifiers is a dependency that a block's aggregate proof can cover, as EIP-8141 describes under *Aggregation*. This EIP defines no aggregate and adds no dependency that an aggregate proof must cover: the verifiers always run, and their proofs stay in the transaction until an aggregation EIP covers them.

## Rationale

### Pure signing with the empty context

FIPS 205 signs a message either as is, the pure variant, or as a pre-hash with an OID bound in, and both take a context string of up to 255 bytes. The verifier uses the pure variant with the empty context, the one input every FIPS 205 signer can produce: the context defaults to empty in the standard, and signing interfaces of hardware modules and key management services do not always expose it. The pre-hash variant would hash the 32-byte `msg`, itself a digest, once more and bind a hash OID into the signature for nothing. A context string would separate frame transaction signatures from other uses of the key, but the canonical signature hash is already separated by the typed transaction envelope it hashes, and a signer of an explicit `msg` chooses what it signs, as with every other verifier.

### The key is the hash of the public key

As for leanSPHINCS in EIP-8141, the claim's key is the Keccak-256 hash of the public key: it binds the claim to the key with 256 bits, `HASCLAIM` takes it as one word, and an account stores and tests it directly. A public key of the 128-bit sets is itself 32 bytes and could serve as the key without a hash, saving a permutation and 32 bytes of proof, but the keys of the other sets could not, and one encoding for all twelve verifiers is worth more than that saving. The verifier needs the public key itself, so the proof carries it before the signature.

### One address per parameter set

Each parameter set has its own verifier, as [EIP-8355](./eip-8355.md) gives each ML-DSA parameter set its own precompile. A claim then names its verification algorithm: account code that tests a claim with `HASCLAIM`, a mempool that prices a proof frame, and an aggregator that maps a claim to a scheme all read it from the address, without parsing the proof. One address taking a parameter set identifier in the proof would make the frame's cost depend on the proof's content, and binding the identifier into the key hash instead would fix a parameter set that account code cannot see. Twelve claim-only addresses cost the protocol nothing but the reservation.

### All twelve parameter sets

A hardware signer fixes the parameter set when it generates the key, and the sets trade off differently: the `s` sets have signatures of a third to half the size and sign in seconds, the `f` sets sign in milliseconds; SHA2 and SHAKE suit different accelerators; and categories 3 and 5 exist for policies that demand them. Supporting the whole standard means any FIPS 205 key works unmodified, every FIPS 205 implementation ships all twelve sets, and the cost of each set falls on the transaction that uses it. A user pays for a 50-kilobyte signature only by choosing SLH-DSA-256f.

### Gas cost

Verification of a signature runs a fixed sequence of hash computations whose count depends only on the parameter set, except for the WOTS+ chains, whose lengths depend on the digits of the hashed message. Each verifier is priced at the maximum, so a proof frame's cost is a constant per verifier, as for EIP-8141's verifiers.

By FIPS 205, `slh_verify_internal` computes the message digest with `H_msg` once; recovers the FORS public key with `k` leaf hashes `F`, `k * a` path hashes `H`, and one compression `T_k` of the `k` roots; and then, for each of the `d` hypertree layers, recovers a WOTS+ public key with at most `W` chain steps, each a call of `F`, compresses it with `T_len`, and climbs `h'` path hashes `H`. The chain steps of a WOTS+ verification total `csum + 3 * (w - 1)` minus the sum of the checksum's base-`w` digits, where `csum` is the sum of the message digits' distances from `w - 1`; the maximum, when every message digit is zero, is `W = 15 * 2n + 30`: 510 for `n = 16`, 750 for `n = 24`, and 990 for `n = 32`.

The hash functions are instantiated per FIPS 205 Section 11. For the SHAKE sets every function is one SHAKE256 computation, and the cost is counted in Keccak-f[1600] permutations, one per 136 bytes of padded input, at the 25.5 gas per permutation at which EIP-8141 prices leanSPHINCS, the rate of `KECCAK256`. For the SHA2 sets, `F` is SHA-256 in every set, while `H`, `T_l`, and `H_msg` use SHA-256 in the 128-bit sets and SHA-512 in the others; `H_msg` is one hash of the message followed by one MGF1 block. The cost is counted in compression function calls, one per 64 bytes of padded SHA-256 input and one per 128 bytes of padded SHA-512 input, at 12 gas per 32-byte word, the rate of the `SHA256` precompile: 24 gas per SHA-256 block and 48 per SHA-512 block. The first block of every `F`, `H`, and `T_l` call is `PK.seed` padded with zeros and is the same for the whole verification, so a client computes it once per hash function; it is counted once. Each verifier also hashes the public key once with Keccak-256, one permutation. The totals, with the raw gas and the cost rounded up to a multiple of 100:

| Parameter set      | `F`    | `H` | `T` | Compressions or permutations | Gas       | Charged |
|--------------------|--------|-----|-----|------------------------------|-----------|---------|
| SLH-DSA-SHA2-128s  | 3,584  | 231 | 8   | 3,894 SHA-256                | 93,481.5  | 93,500  |
| SLH-DSA-SHAKE-128s | 3,584  | 231 | 8   | 3,855 permutations           | 98,302.5  | 98,400  |
| SLH-DSA-SHA2-128f  | 11,253 | 264 | 23  | 11,751 SHA-256               | 282,049.5 | 282,100 |
| SLH-DSA-SHAKE-128f | 11,253 | 264 | 23  | 11,634 permutations          | 296,667.0 | 296,700 |
| SLH-DSA-SHA2-192s  | 5,267  | 301 | 8   | 5,268 SHA-256, 379 SHA-512   | 144,649.5 | 144,700 |
| SLH-DSA-SHAKE-192s | 5,267  | 301 | 8   | 5,644 permutations           | 143,922.0 | 144,000 |
| SLH-DSA-SHA2-192f  | 16,533 | 330 | 23  | 16,534 SHA-256, 561 SHA-512  | 423,769.5 | 423,800 |
| SLH-DSA-SHAKE-192f | 16,533 | 330 | 23  | 17,092 permutations          | 435,846.0 | 435,900 |
| SLH-DSA-SHA2-256s  | 7,942  | 372 | 9   | 7,943 SHA-256, 527 SHA-512   | 215,953.5 | 216,000 |
| SLH-DSA-SHAKE-256s | 7,942  | 372 | 9   | 8,458 permutations           | 215,679.0 | 215,700 |
| SLH-DSA-SHA2-256f  | 16,865 | 383 | 18  | 16,866 SHA-256, 704 SHA-512  | 438,601.5 | 438,700 |
| SLH-DSA-SHAKE-256f | 16,865 | 383 | 18  | 17,548 permutations          | 447,474.0 | 447,500 |

`F` is `k + d * W`, `H` is `k * a + d * h'`, and `T` is `1 + d`. The SHA2 gas includes the Keccak-256 permutation for the key; the permutation counts of the SHAKE sets include it. SLH-DSA-SHA2-128s, the cheapest set, costs 4.4 times leanSPHINCS, which verifies with 830 permutations: the standard trades verification work for a signature that any FIPS 205 hardware can produce.

The data of the proof is paid for as calldata like every other frame's data, and dominates the cost of the cheaper sets, as it does for leanSPHINCS.

### Mempool eligibility

Under the current `MAX_VERIFY_GAS` of 100,000, only a validation prefix with one of the two 128s verifiers can fit the public mempool at all, with little room left for the rest of the prefix; the other sets are valid but reach a block only through other channels, as EIP-8141 notes for any proof frame above the cap. The cap is EIP-8141's to set from its mempool measurements, so this EIP leaves it alone and states the verifiers' costs for those measurements to take into account.

### Claim-only verifiers

The verifiers are claim-only addresses rather than precompiles for the reasons EIP-8141 gives under *Claim-only protocol verifiers*: a signature verified from a proof frame can be aggregated out of the transaction later, no contract can reach the computation as a cheaper route to anything, and the verifier can be made a dependency of an aggregate proof.

## Backwards Compatibility

The twelve addresses become claim-only. As EIP-8141 specifies for its verifiers, a direct message call to any of them halts exceptionally in the called context, so a transaction of another type sent to one of them fails execution after activation. No code exists at these addresses. No other behavior changes.

## Test Cases

The [verifier vectors](../assets/eip-draft_slh_dsa_verifiers/verifier-vectors.json) give, for each parameter set, a public key, the key its claim uses, a message, the proof, and the gas cost, with the expected result `true`. Keys are generated from a seed derived deterministically from the parameter set's name, and each signature is the deterministic signature of the message with the empty context. Altering any byte of the proof, the key, or the message, or changing the length of the proof, makes each vector invalid. The vectors were produced by the [generator](../assets/eip-draft_slh_dsa_verifiers/generate-vectors.go) and cross-checked against a second FIPS 205 implementation.

## Security Considerations

### Assumptions

SLH-DSA's security reduces to properties of its hash functions: SHA-256 and SHA-512 for the SHA2 sets and SHAKE256 for the SHAKE sets. Verifying it natively adds the SHA-2 family, which the `SHA256` precompile already exposes, to the hash functions the protocol's post-quantum signatures rely on, and no structured assumption. The parameter sets target NIST security categories 1, 3, and 5, each for up to 2^64 signatures per key, so unlike a leanSPHINCS key, an SLH-DSA key has no signature limit a signer must count toward.

### Proof malleability

Every string of the signature length is a signature encoding, the verifier accepts exactly one length per set, and verification is deterministic, so each signature has one encoding. Altering any byte of a valid signature changes a hash input on the path to the recomputed root, so producing a second valid signature for the same key and message without the secret key is a second-preimage search. Replacing a proof with another valid proof of the same claim therefore remains the holder's prerogative, as for EIP-8141's verifiers, with the consequences given under *Proof Malleability* there.

### Verification cost of invalid proofs

Verification recomputes the root from the signature and compares it to the public key last, so an invalid signature costs a node the same work as a valid one, up to the maximum the gas table charges: at most 21 times a leanSPHINCS verification for the most expensive set. In a block the work is paid for. In the public mempool, EIP-8141 bounds the work of a validation prefix by `MAX_VERIFY_GAS` and verifies protocol verifier claims before reading any state, so an invalid proof is rejected at the cost of its own verification and nothing else; nodes should apply the peer-level mitigations EIP-8141 recommends against repeated invalid transactions.

### Signers

A signer must produce the pure variant with the empty context over the 32-byte `msg`: a signature of the pre-hash variant, or of a non-empty context, verifies against a different internal message and is rejected. A signer that signs the canonical signature hash authorizes the whole transaction, including the proof lengths it commits to, as EIP-8141 describes; a signer of an explicit `msg` must make the message specific to its purpose, since the verifier adds no domain separation of its own.

<!-- markdownlint-capture -->
<!-- markdownlint-disable code-block-style blanks-around-fences -->

[^fips205]:
    ```csl-json
    {
        "id": "https://doi.org/10.6028/NIST.FIPS.205",
        "type": "report",
        "title": "Stateless Hash-Based Digital Signature Standard",
        "author": [
            { "literal": "National Institute of Standards and Technology" }
        ],
        "issued": {
            "date-parts": [[2024, 8, 13]]
        },
        "publisher": "National Institute of Standards and Technology",
        "publisher-place": "Gaithersburg, MD",
        "collection-title": "Federal Information Processing Standards Publication",
        "number": "205",
        "URL": "https://doi.org/10.6028/NIST.FIPS.205",
        "DOI": "10.6028/NIST.FIPS.205"
    }
    ```

<!-- markdownlint-restore -->

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
