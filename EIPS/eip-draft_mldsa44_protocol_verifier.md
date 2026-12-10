---
title: ML-DSA-44 Protocol Verifier
description: An EIP-8141 protocol verifier for FIPS 204 ML-DSA-44 signatures
author: Marc Harvey-Hill (@Marchhill)
status: Draft
type: Standards Track
category: Core
created: 2026-12-09
requires: 8141, 8355
---

## Abstract

This EIP adds `MLDSA44_VERIFIER`, a protocol verifier for [EIP-8141](./eip-8141.md) proof frames that checks an ML-DSA-44 signature as specified in FIPS 204, in its pure form with an empty context string. A proof frame names the signer by the Keccak-256 hash of its 1312-byte public key and carries the public key and the 2420-byte signature as its proof. Like the other protocol verifiers of EIP-8141, it is claim-only; contracts verify ML-DSA-44 signatures through the `VERIFY_MLDSA44` precompile of [EIP-8355](./eip-8355.md).

## Motivation

EIP-8141 lets an account authorize a transaction with a post-quantum signature, but its post-quantum verifier relies on aggregation ([EIP-8288](./eip-8288.md)) to keep that signature out of the block. An account that is not covered by an aggregator still has to carry, and every node has to verify, each signature on its own. This applies to users on constrained devices, to wallets that cannot or will not depend on an aggregator, and to every transaction in the mempool before it reaches a block. These users need a compact standalone post-quantum signature.

ML-DSA is that signature. FIPS 204 was published as a final standard in August 2024, and ML-DSA-44 has the smallest encodings of its three parameter sets: a 1312-byte public key and a 2420-byte signature, 3732 bytes of proof in a proof frame.

ML-DSA is also the post-quantum scheme the wider signing ecosystem is converging on. [RFC 9964](https://www.rfc-editor.org/rfc/rfc9964) registers ML-DSA-44 for COSE as algorithm `-48`, the identifier family that WebAuthn uses to name credential algorithms, and hardware security modules and cloud key management services sign with it (TBD: cite specific products). An account whose key is an ML-DSA-44 key can therefore later also accept post-quantum passkeys: a contract verifier checks a WebAuthn assertion over `authenticatorData || SHA-256(clientDataJSON)` with EIP-8355's arbitrary-length `VERIFY_MLDSA44`, as passkey verifiers use `P256VERIFY` ([EIP-7951](./eip-7951.md)) today.

## Specification

The key words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT", "SHOULD", "SHOULD NOT", "RECOMMENDED", "NOT RECOMMENDED", "MAY", and "OPTIONAL" in this document are to be interpreted as described in RFC 2119 and RFC 8174.

### Constants

| Name | Value |
|------|-------|
| `MLDSA44_VERIFIER` | `address(0x81a4)` |
| `MLDSA44_PK_LENGTH` | `1312` |
| `MLDSA44_SIG_LENGTH` | `2420` |
| `MLDSA44_PROOF_LENGTH` | `3732` (`MLDSA44_PK_LENGTH + MLDSA44_SIG_LENGTH`) |
| `MLDSA44_VERIFIER_GAS` | `6506` |

`MLDSA44_VERIFIER` is a provisional devnet assignment, the address following the three protocol verifiers of EIP-8141. Its final address follows the EIP-8141 rule for protocol verifiers.

### Verification

A public key `pk` is the `pkEncode(ρ, t1)` encoding of FIPS 204 Algorithm 22, `MLDSA44_PK_LENGTH` bytes. A signature `sig` is the `sigEncode(c̃, z, h)` encoding of FIPS 204 Algorithm 26, `MLDSA44_SIG_LENGTH` bytes. Both use the ML-DSA-44 parameter set of FIPS 204 Table 1.

`mldsa44_verify(pk, msg, sig)` is `ML-DSA.Verify(pk, msg, sig, ctx)` of FIPS 204 Algorithm 3 with ML-DSA-44 parameters and the empty context string `ctx`, so the message representative is `M' = 0x00 || 0x00 || msg`. It returns `True` if and only if that algorithm returns `true`, and is the verification that EIP-8355's `VERIFY_MLDSA44` performs. In particular it returns `False` when:

- `HintBitUnpack` (FIPS 204 Algorithm 21) returns `⊥`, that is, when the hint indices of a polynomial are not strictly increasing, a cumulative hint count decreases or exceeds `ω = 80`, or a byte after the last used index of the hint encoding is nonzero;
- the infinity norm of `z` is not below `γ1 − β = 2^17 − 78`;
- the recomputed commitment hash `c̃'` differs from `c̃`.

Every byte string of the right length decodes to a public key and to `c̃` and `z`, so these are the only malformed-input rules.

### Protocol verifier

`MLDSA44_VERIFIER` is a protocol verifier in the sense of EIP-8141. A proof frame whose resolved target is `MLDSA44_VERIFIER` is evaluated natively, without executing EVM code and without reading state, on the input `key (32 bytes) || msg (32 bytes) || proof`, with `msg` resolved by `resolve_claim` as in EIP-8141, so a zero `msg` stands for the canonical signature hash `compute_sig_hash(tx)`. The claim holds if `mldsa44_verifier(input)` returns `True` and the frame's remaining execution gas, after its entry access charge, covers `MLDSA44_VERIFIER_GAS`.

| Verifier | `key` | `proof` encoding | Gas cost |
|----------|-------|------------------|----------|
| `MLDSA44_VERIFIER` | `keccak256(pk)` | `pk (1312 bytes) || sig (2420 bytes)` | 6506 |

```python
def mldsa44_verifier(input) -> bool:
    if len(input) != 64 + MLDSA44_PROOF_LENGTH:
        return False
    key, msg = input[0:32], input[32:64]
    pk = input[64:64 + MLDSA44_PK_LENGTH]
    sig = input[64 + MLDSA44_PK_LENGTH:]
    # The key commits to the whole public key, so the proof cannot substitute another.
    if key != keccak256(pk):
        return False
    return mldsa44_verify(pk, msg, sig)
```

The proof has a fixed length, so the canonical signature hash, which commits to it, is known before signing. Every other rule that EIP-8141 states for protocol verifiers applies to `MLDSA44_VERIFIER` unchanged, including that it is claim-only, so any other message call to it halts exceptionally. `HASCLAIM(MLDSA44_VERIFIER, keccak256(pk), msg)` tests for the claim.

## Rationale

### Gas

`MLDSA44_VERIFIER_GAS` is the cost of EIP-8355's `VERIFY_MLDSA44` on a 32-byte message, `6500 + 6 * ceil(32 / 32)`. The verifier does the same work as that precompile on the same message, so it is priced the same, and neither is a cheaper route to the other's computation, the reason EIP-8141 gives for its secp256k1 and P-256 verifiers charging what `ECRECOVER` and `P256VERIFY` charge.

Both values are TBD pending benchmarks across clients and CPU architectures. As a data point, OpenSSL 4.1.0 (`openssl speed`, Apple M2 Max) measured an ML-DSA-44 verification at 63–69 µs and a P-256 verification at 52–57 µs, a ratio of about 1.2, which against the 6900 gas of `P256VERIFY` suggests about 8300 gas. OpenSSL's P-256 is assembly-optimized and its ML-DSA is portable C, so vectorized ML-DSA implementations are expected to narrow the gap; the pure-Rust `fips204` 0.4.6 crate measured 66 µs on the same machine. Should benchmarks move the EIP-8355 cost, this verifier follows it.

### Claim-only

EIP-8141 keeps protocol verifiers claim-only so that a post-quantum signature verified from calldata cannot escape aggregation, so that their pricing is independent of the precompiles, and so that a later EIP can add a dependency the block's aggregate must cover. All three hold here. Contracts and messages of other lengths are served by EIP-8355's `VERIFY_MLDSA44` at `0x12`, which a contract verifier can call in the pure context since it reads no state.

As a protocol verifier, ML-DSA-44 is declarative and stateless: a node checks the claim before reading any state and without executing EVM code, and every client knows its semantics. A contract verifier calling `VERIFY_MLDSA44` would also be pure, but the mempool would have to execute it.

### Pure ML-DSA

FIPS 204 defines pure ML-DSA, which signs a message, and HashML-DSA, which signs a digest bound to an object identifier of its hash function. The message of a proof frame is already a 32-byte Keccak-256 digest, the canonical signature hash or an explicit `msg`, so pure ML-DSA over it adds a single SHAKE256 block and binds the signature to exactly the bytes EIP-8141 commits to. It is also the variant EIP-8355 verifies, so a key and its signatures work with both.

### Empty context string

The context string of FIPS 204 separates applications sharing a key. EIP-8141 messages are already domain-separated: the canonical signature hash commits to the transaction type, the chain ID, and the claim, which names the verifier. RFC 9964 requires the empty context string for ML-DSA in COSE and JOSE, EIP-8355 fixes it too, and some libraries verify only with the empty context.

### ML-DSA-44 only

ML-DSA-44 targets NIST security category 2, comparable to the 128-bit classical security of the curves Ethereum uses today, and has the smallest key and signature. ML-DSA-65 and ML-DSA-87 would add 1,529 and 3,487 bytes to every proof, which every node relays and stores. They can be added later as separate protocol verifiers at fresh addresses, as EIP-8141 provides.

### Key as a hash of the public key

The claim's `key` is a single 32-byte word, which the 1312-byte public key does not fit, so the key is its Keccak-256 hash and the public key travels in the proof, as the P-256 public key does for `P256_VERIFIER`. The full 32-byte hash, rather than a 20-byte address, keeps the binding between claim and public key at 256 bits. An account stores `keccak256(pk)` and tests for it with `HASCLAIM`. Carrying the public key in each proof costs 1312 bytes; EIP-8141 sketches state-backed public key aliases as a separate extension.

## Backwards Compatibility

The address `0x81a4` is unassigned before activation. After activation it is a claim-only protocol verifier, and EIP-8141 transactions that do not use it are unaffected.

## Test Cases

The verification is tested with the NIST ACVP `ML-DSA-sigVer-FIPS204` vectors (`usnistgov/ACVP-Server`, `gen-val/json-files/ML-DSA-sigVer-FIPS204/`), restricted to the ML-DSA-44 test groups with `signatureInterface: external`, `preHash: pure`, an empty `context`, and 32-byte messages. Their expected results cover malformed hints and the norm bound of `z`. TBD: add Wycheproof `mldsa_44_verify_test.json` vectors.

Ethereum-specific cases, with vectors TBD:

1. A proof frame with a zero `msg` whose proof signs `compute_sig_hash(tx)`: the claim holds, and `HASCLAIM(MLDSA44_VERIFIER, keccak256(pk), TXPARAM(0x08))` returns `1`.
2. The same frame with an explicit 32-byte `msg`: the claim holds for that `msg` only.
3. A proof frame whose `key` is not `keccak256(pk)`, or whose proof is 3731 or 3733 bytes: the transaction is invalid.
4. A proof frame whose `limits.execution` covers its entry access charge but not `MLDSA44_VERIFIER_GAS`: the transaction is invalid.
5. A signature whose hint encoding is non-canonical, and one whose `z` exceeds the norm bound: the transaction is invalid.
6. A `STATICCALL` to `MLDSA44_VERIFIER` from contract code: halts exceptionally in the called context.
7. A signature valid for a proof frame, re-encoded as `pk || sig || msg`: `VERIFY_MLDSA44` returns `1`.

## Security Considerations

### Malleability

FIPS 204 designs ML-DSA to be strongly unforgeable under chosen-message attack: without the secret key, no one can produce a new valid signature even for a message already signed. Each signature has exactly one encoding, since `HintBitUnpack` rejects non-canonical hint encodings, and the public key is fixed by `key`. A relay therefore cannot replace an `MLDSA44_VERIFIER` proof with another valid one, which satisfies the expectation in EIP-8141 that protocol verifiers accept one encoding per signature. A signer can produce several valid signatures of one message, since hedged ML-DSA signing is randomized, and each yields a different transaction hash; only the key holder can do so.

### Constant time

Verification handles only public data, the public key, message, and signature, so implementations need not run in constant time.

### Denial of service

The verifier does a fixed amount of work for a fixed-length input and is charged before verification. It reads no state, so a node verifies it before any state access, a transaction whose claim fails is rejected at that cost, and `MLDSA44_VERIFIER_GAS` counts against the mempool's `MAX_VERIFY_GAS` like any other proof frame.

### Proving cost

A zkEVM guest proves an ML-DSA-44 verification as about 100 Keccak-f[1600] permutations, about 80 of them for expanding `Â` with SHAKE128 rejection sampling, plus forward and inverse number-theoretic transforms over the 23-bit modulus `q = 8380417`. A guest without a lattice accelerator executes that modular arithmetic in software. TBD: measure cycles in a reference guest.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
