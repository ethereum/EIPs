---
title: SLH-DSA protocol verifiers for proof frames
description: Claim-only verifiers for SLH-DSA-SHAKE-256s and SLH-DSA-SHAKE-256f, evaluated natively in frame transaction proof frames
author: lightclient (@lightclient), Ansgar Dietrichs (@adietrichs)
discussions-to: https://ethereum-magicians.org/t/frame-transaction/27617
status: Draft
type: Standards Track
category: Core
created: 2026-12-16
requires: 8141
---

## Abstract

This EIP adds two protocol verifiers to [EIP-8141](./eip-8141.md), for SLH-DSA-SHAKE-256s and SLH-DSA-SHAKE-256f, the parameter sets of FIPS 205[^fips205], the stateless hash-based signature standard, that use SHAKE256 at NIST security category 5. Each is a claim-only address that a proof frame targets. The proof carries the signer's public key and a signature; the claim's key is the Keccak-256 hash of the public key, and its message is signed as is, with the empty context string, so any FIPS 205 signer, including a hardware security module or a key management service, can authorize a frame transaction without exporting its key. A client evaluates the verifiers natively, and each is priced by the Keccak-f[1600] permutations its verification runs, at the rate `KECCAK256` charges.

## Motivation

EIP-8141 lets a proof frame carry a signature of any scheme a contract can verify, but a contract verifier runs the whole hash-based verification in the EVM. Contract verifiers for the smallest SLH-DSA parameter set have been measured at roughly 800,000 gas, several times `MAX_VERIFY_GAS`, and the sets this EIP covers hash more than twice as much. A transaction authorized this way cannot use the public mempool, and a signature that a contract verifies from its calldata can never leave the transaction, as EIP-8141 explains under *Claim-only protocol verifiers*.

leanSPHINCS is the post-quantum scheme the protocol verifies itself. It is new, built on Keccak, and not a NIST standard, and regulated custodians, issuers, and institutions must keep signing keys in validated hardware, which implements the NIST standards: FIPS 204 ML-DSA and FIPS 205 SLH-DSA. Of the two, SLH-DSA is the conservative choice: like leanSPHINCS it is a stateless hash-based scheme, so verifying it natively adds no assumption, such as the hardness of a lattice problem, to those the protocol's post-quantum security already rests on, and its SHAKE sets hash with the permutation leanSPHINCS and the EVM already use. Hardware security modules, cloud key management services, and smart cards ship FIPS 205 signing today.

Native verification gives those keys a cost that reflects the work, a place in the public mempool once its cap allows, and claims that a later aggregation EIP can cover.

## Specification

### Constants

| Name                         | Address           | Parameter set      | Gas cost |
|------------------------------|-------------------|--------------------|----------|
| `SLHDSA_SHAKE_256S_VERIFIER` | `address(0x81a4)` | SLH-DSA-SHAKE-256s | 215700   |
| `SLHDSA_SHAKE_256F_VERIFIER` | `address(0x81a5)` | SLH-DSA-SHAKE-256f | 447500   |

The addresses are provisional devnet assignments, like those of EIP-8141's verifiers, and are subject to the same placement rule.

The parameter sets are those of FIPS 205 Table 2. The parameters this EIP relies on, with the public key and signature sizes they fix, are:

| Parameter set      | `n` | `h` | `d` | `h'` | `a` | `k` | `m` | Public key | Signature |
|--------------------|-----|-----|-----|------|-----|-----|-----|------------|-----------|
| SLH-DSA-SHAKE-256s | 32  | 64  | 8   | 8    | 14  | 22  | 47  | 64         | 29792     |
| SLH-DSA-SHAKE-256f | 32  | 68  | 17  | 4    | 9   | 35  | 49  | 64         | 49856     |

Both sets use `lg_w = 4`, so a WOTS+ signature has `len = 67` chains, and instantiate every hash function with SHAKE256, per FIPS 205 Section 11.1.

### Protocol verifiers

Each address above is a **protocol verifier** as EIP-8141 defines them: a reserved claim-only address, not a precompile, that only a proof frame targeting it directly can invoke. The rules EIP-8141 gives for its protocol verifiers apply unchanged: any other direct message call halts exceptionally in the called context, an [EIP-7702](./eip-7702.md) delegation designating the address resolves to empty code, native evaluation reads no state and records nothing in the block access list, the address may be the beneficiary of `SELFDESTRUCT`, and a proof frame targeting it pays the warm account access.

A client evaluates each verifier natively, without executing EVM code, on the proof frame's input `key (32 bytes) || msg (32 bytes) || proof`, where `msg` is the canonical signature hash when the frame's `msg` is zero. The claim holds if `proof` is a valid signature of `msg` under `key` and the frame's remaining execution gas covers the verifier's gas cost.

For either verifier:

- `key` is `keccak256(pk)`, where `pk` is the 64-byte FIPS 205 public key `PK.seed || PK.root`.
- `proof` is `pk (64 bytes) || signature`, where `signature` is the FIPS 205 signature encoding `R || SIG_FORS || SIG_HT` of the length in the table above: 29792 bytes for SLH-DSA-SHAKE-256s and 49856 bytes for SLH-DSA-SHAKE-256f.
- The signature is checked over `msg` with `slh_verify`, FIPS 205 Algorithm 24, with the empty context string: the message it verifies internally, by Algorithm 20, is `0x00 || 0x00 || msg`, 34 bytes. This is the pure variant of SLH-DSA; `msg` is not pre-hashed again.

```python
def slhdsa_verifier(ps, input) -> bool:
    if len(input) != 64 + 64 + ps.signature_length:
        return False
    key, msg = input[0:32], input[32:64]
    pk, signature = input[64:128], input[128:]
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

### SHAKE256 at category 5

FIPS 205 defines twelve parameter sets: two hash families, three security categories, and a small or a fast variant of each. This EIP takes the two SHAKE sets of category 5.

SHAKE256 is a mode of Keccak-f[1600], the permutation behind `KECCAK256` and leanSPHINCS. Verifying the SHAKE sets natively rests the protocol's post-quantum signatures on one primitive, which every client already implements, and an aggregate proof of their verification needs the Keccak circuit that a proof of leanSPHINCS verifications needs, and nothing else. The SHA2 sets would add SHA-256 and, above category 1, SHA-512, which the EVM does not otherwise compute, to the functions those signatures depend on, and a second circuit to any aggregate.

Category 5 is the standard's strongest, with 256-bit hashes. The sets of categories 1 and 3 would halve or quarter the signature and the verification gas, but a signing key for an account is long-lived, and a verifier the protocol commits to is not cheap to retire. A signer that must use another set can still do so through a contract verifier.

The small variant signs in seconds and verifies with 8,458 permutations; the fast variant signs in milliseconds and verifies with 17,548, and its signature is two thirds larger. Which one suits a signer depends on its hardware and its signing volume, so both are supported, and each pays its own cost.

### Pure signing with the empty context

FIPS 205 signs a message either as is, the pure variant, or as a pre-hash with an OID bound in, and both take a context string of up to 255 bytes. The verifier uses the pure variant with the empty context, the one input every FIPS 205 signer can produce: the context defaults to empty in the standard, and signing interfaces of hardware modules and key management services do not always expose it. The pre-hash variant would hash the 32-byte `msg`, itself a digest, once more and bind a hash OID into the signature for nothing. A context string would separate frame transaction signatures from other uses of the key, but the canonical signature hash is already separated by the typed transaction envelope it hashes, and a signer of an explicit `msg` chooses what it signs, as with every other verifier.

### The key is the hash of the public key

The public key is 64 bytes and does not fit the 32-byte `key`, so, as for leanSPHINCS in EIP-8141, the claim's key is its Keccak-256 hash: it binds the claim to the key with 256 bits, `HASCLAIM` takes it as one word, and an account stores and tests it directly. The verifier needs the public key itself, so the proof carries it before the signature.

### One address per parameter set

Each set has its own verifier, as [EIP-8355](./eip-8355.md) gives each ML-DSA parameter set its own precompile. A claim then names its verification algorithm: account code that tests a claim with `HASCLAIM`, a mempool that prices a proof frame, and an aggregator that maps a claim to a scheme all read it from the address, without parsing the proof. One address taking a parameter set identifier in the proof would make the frame's cost depend on the proof's content, and binding the identifier into the key hash instead would fix a parameter set that account code cannot see. A claim-only address costs the protocol nothing but the reservation.

### Gas cost

Verification of a signature runs a fixed sequence of hash computations whose count depends only on the parameter set, except for the WOTS+ chains, whose lengths depend on the digits of the hashed message. Each verifier is priced at the maximum, so a proof frame's cost is a constant per verifier, as for EIP-8141's verifiers.

By FIPS 205, `slh_verify_internal` computes the message digest with `H_msg` once; recovers the FORS public key with `k` leaf hashes `F`, `k * a` path hashes `H`, and one compression `T_k` of the `k` roots; and then, for each of the `d` hypertree layers, recovers a WOTS+ public key with at most `W` chain steps, each a call of `F`, compresses it with `T_len`, and climbs `h'` path hashes `H`. The chain steps of a WOTS+ verification total `csum + 3 * (w - 1)` minus the sum of the checksum's base-`w` digits, where `csum` is the sum of the message digits' distances from `w - 1`; the maximum, when every message digit is zero, is `W = 990`: 15 steps for each of the 64 message chains and 30 over the three checksum chains.

Every function is one SHAKE256 computation, and a SHAKE256 computation over `L` bytes with at most 136 bytes of output is `ceil((L + 1) / 136)` Keccak-f[1600] permutations. With `n = 32`, `F`, `H`, and `H_msg` take one permutation each, `T_k` takes 6 for SLH-DSA-SHAKE-256s and 9 for SLH-DSA-SHAKE-256f, and `T_len` takes 17. Each verifier also hashes the public key once with Keccak-256, one permutation. A permutation is charged 25.5 gas, the rate at which `KECCAK256` (`0x20`) hashes 136 bytes, 6 gas per 32-byte word, and at which EIP-8141 prices leanSPHINCS. The totals, with the raw gas and the cost rounded up to a multiple of 100:

| Parameter set      | `F`    | `H` | `T` | Permutations | Gas     | Charged |
|--------------------|--------|-----|-----|--------------|---------|---------|
| SLH-DSA-SHAKE-256s | 7,942  | 372 | 9   | 8,458        | 215,679 | 215,700 |
| SLH-DSA-SHAKE-256f | 16,865 | 383 | 18  | 17,548       | 447,474 | 447,500 |

`F` is `k + d * W`, `H` is `k * a + d * h'`, and `T` is `1 + d`. SLH-DSA-SHAKE-256s costs ten times leanSPHINCS, which verifies with 830 permutations, and SLH-DSA-SHAKE-256f twenty-one times: the standard trades verification work for a signature that any FIPS 205 hardware can produce.

The proof's data is paid for as calldata like every other frame's data, and dominates the cost: at the 64 gas per byte of the [EIP-7976](./eip-7976.md) floor, the 29,856-byte proof of SLH-DSA-SHAKE-256s costs about 1.9 million gas and the 49,920-byte proof of SLH-DSA-SHAKE-256f about 3.2 million, as a leanSPHINCS proof costs about 360,000. Aggregation, which moves the proof out of the transaction, is where that cost goes away.

### Mempool eligibility

Under the current `MAX_VERIFY_GAS` of 100,000, neither verifier fits the public mempool: a transaction authorized by one is valid but reaches a block through other channels, as EIP-8141 notes for any proof frame above the cap. The cap is EIP-8141's to set from its mempool measurements, so this EIP leaves it alone and states the verifiers' costs for those measurements to take into account; a cap of 300,000 would admit SLH-DSA-SHAKE-256s.

### Claim-only verifiers

The verifiers are claim-only addresses rather than precompiles for the reasons EIP-8141 gives under *Claim-only protocol verifiers*: a signature verified from a proof frame can be aggregated out of the transaction later, no contract can reach the computation as a cheaper route to anything, and the verifier can be made a dependency of an aggregate proof.

## Backwards Compatibility

The two addresses become claim-only. As EIP-8141 specifies for its verifiers, a direct message call to either halts exceptionally in the called context, so a transaction of another type sent to one of them fails execution after activation. No code exists at these addresses. No other behavior changes.

## Test Cases

The [verifier vectors](../assets/eip-draft_slh_dsa_verifiers/verifier-vectors.json) give, for each parameter set, a public key, the key its claim uses, a message, the proof, and the gas cost, with the expected result `true`. Keys are generated from a seed derived deterministically from the parameter set's name, and each signature is the deterministic signature of the message with the empty context. Altering any byte of the proof, the key, or the message, or changing the length of the proof, makes each vector invalid. The vectors were produced by the [generator](../assets/eip-draft_slh_dsa_verifiers/generate-vectors.go) and cross-checked against a second FIPS 205 implementation.

## Security Considerations

### Assumptions

SLH-DSA-SHAKE's security reduces to properties of SHAKE256, a mode of Keccak-f[1600], the permutation behind `KECCAK256` and leanSPHINCS, so verifying it natively adds no primitive to those the protocol's post-quantum signatures already rest on. Both sets target NIST security category 5 for up to 2^64 signatures per key, so unlike a leanSPHINCS key, an SLH-DSA key has no signature limit a signer must count toward.

### Proof malleability

Every string of the signature length is a signature encoding, the verifier accepts exactly one length per set, and verification is deterministic, so each signature has one encoding. Altering any byte of a valid signature changes a hash input on the path to the recomputed root, so producing a second valid signature for the same key and message without the secret key is a second-preimage search. Replacing a proof with another valid proof of the same claim therefore remains the holder's prerogative, as for EIP-8141's verifiers, with the consequences given under *Proof Malleability* there.

### Verification cost of invalid proofs

Verification recomputes the root from the signature and compares it to the public key last, so an invalid signature costs a node the same work as a valid one, up to the maximum the gas table charges: at most 21 times a leanSPHINCS verification. In a block the work is paid for. In the public mempool, EIP-8141 bounds the work of a validation prefix by `MAX_VERIFY_GAS` and verifies protocol verifier claims before reading any state, so an invalid proof is rejected at the cost of its own verification and nothing else; nodes should apply the peer-level mitigations EIP-8141 recommends against repeated invalid transactions.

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
