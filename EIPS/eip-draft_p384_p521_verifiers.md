---
title: P-384 and P-521 verifiers for proof frames
description: Claim-only ECDSA verifiers for NIST P-384 and P-521 with SHA-384 and SHA-512, evaluated natively in frame transaction proof frames
author: lightclient (@lightclient), Ansgar Dietrichs (@adietrichs)
discussions-to: https://ethereum-magicians.org/t/frame-transaction/27617
status: Draft
type: Standards Track
category: Core
created: 2026-12-17
requires: 8141
---

## Abstract

This EIP adds two protocol verifiers to [EIP-8141](./eip-8141.md), for ECDSA[^fips186] over the NIST curves P-384 and P-521 of SP 800-186[^sp800186], with SHA-384 and SHA-512 respectively, the hash functions signing interfaces pair with them. Each is a claim-only address that a proof frame targets. The claim's key is the hash of the signer's public key under the verifier's hash function, and its message is hashed and signed as every ECDSA signing interface does, so a hardware security module, a key management service, or a smart card that holds a P-384 or P-521 key authorizes a frame transaction as it signs anything else. A client evaluates the verifiers natively, and each is priced from the measured cost of its verification relative to `P256VERIFY`.

## Motivation

Every ECDSA signature the protocol verifies is over a 256-bit curve: secp256k1 for transactions and [EIP-7702](./eip-7702.md) authorizations, and P-256 through `P256VERIFY`. A 256-bit curve offers 128 bits of classical security and no margin above it. In December 2026 the NSA's advisory on the move to post-quantum cryptography listed elliptic curves other than P-384 and P-521 among the algorithms to replace, with ECDSA on P-384 as the interim signature, and a joint statement by Anthropic and OpenAI reported weaknesses, found but not published, in cryptography in use. The design for Bitcoin's cryptography upgrade, published the same week, pairs a hash-based scheme with P-521. P-384 offers 192 bits of classical security and P-521 256, the most any standardized curve does.

The protocol's answer to a break of elliptic curves is hash-based: leanSPHINCS, which EIP-8141 verifies, and SLH-DSA. Their signatures are kilobytes to tens of kilobytes, and their keys do not derive, threshold, or aggregate as elliptic-curve keys do. An ECDSA signature on P-384 is 96 bytes and on P-521 132, the keys keep every property wallets, custodians, and multi-party protocols have built on for fifteen years, and the hardware that holds institutional keys today signs on these curves: hardware security modules, cloud key management services, and smart cards. The NSA's Commercial National Security Algorithm Suite 1.0 specifies ECDSA on P-384 with SHA-384 for every classification level, and regulated signers are moving to it now.

EIP-8141 lets a contract verify any scheme, but no precompile computes on P-384 or P-521, so a contract verifier would do 384- and 521-bit field arithmetic in 256-bit words. Contract verifiers for P-256 cost a few hundred thousand gas before `P256VERIFY` existed; these curves cost several times that, past `MAX_VERIFY_GAS`, so the transaction could not use the public mempool, and a signature that a contract verifies from its calldata can never leave the transaction, as EIP-8141 explains under *Claim-only protocol verifiers*. Native verification gives these keys a cost that reflects the work, a place in the public mempool where the cap allows, and claims that a later aggregation EIP can cover.

## Specification

### Constants

| Name             | Value                                                                                                                                  |
|------------------|----------------------------------------------------------------------------------------------------------------------------------------|
| `P384_VERIFIER`  | `address(0x81a6)`                                                                                                                      |
| `P521_VERIFIER`  | `address(0x81a7)`                                                                                                                      |
| `P384N`          | `0xffffffffffffffffffffffffffffffffffffffffffffffffc7634d81f4372ddf581a0db248b0a77aecec196accc52973`                                   |
| `P521N`          | `0x01fffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffa51868783bf2f966b7fcc0148f709a5d03bb5c9b8899c47aebb6fb71e91386409` |

The addresses are provisional devnet assignments, like those of EIP-8141's verifiers, and are subject to the same placement rule.

P-384 and P-521 are the curves of those names in SP 800-186, also known as secp384r1 and secp521r1. P-384 is over the field of `2^384 - 2^128 - 2^96 + 2^32 - 1` elements and P-521 over the field of `2^521 - 1`; both have prime order, `P384N` and `P521N`, and cofactor 1. The parameters this EIP relies on:

| Verifier        | Curve | Hash    | Coordinate width `w` | Public key | Key | Proof | Gas cost |
|-----------------|-------|---------|----------------------|------------|-----|-------|----------|
| `P384_VERIFIER` | P-384 | SHA-384 | 48                   | 96         | 48  | 192   | 63100    |
| `P521_VERIFIER` | P-521 | SHA-512 | 66                   | 132        | 64  | 264   | 260600   |

### Protocol verifiers

Each address above is a **protocol verifier** as EIP-8141 defines them: a reserved claim-only address, not a precompile, that only a proof frame targeting it directly can invoke. The rules EIP-8141 gives for its protocol verifiers apply unchanged: any other direct message call halts exceptionally in the called context, an EIP-7702 delegation designating the address resolves to empty code, native evaluation reads no state and records nothing in the block access list, the address may be the beneficiary of `SELFDESTRUCT`, and a proof frame targeting it pays the warm account access.

A client evaluates each verifier natively, without executing EVM code, on the resolved claim followed by the proof, `k || m || key || msg || proof`, as EIP-8141 passes it to a protocol verifier. If the frame's remaining execution gas is less than the verifier's gas cost, the claim fails without verification. Otherwise the claim holds if and only if the verifier accepts.

For either verifier, with `H` its hash function and `w` its coordinate width:

- `key` is `H(qx || qy)`, where `qx || qy` are the affine coordinates of the signer's public key, each `w` bytes big-endian, which is the uncompressed point of SEC 1 without its leading `0x04`: `k` is 48 for `P384_VERIFIER` and 64 for `P521_VERIFIER`.
- `msg` is any message the claim format allows, 32 to 64 bytes. The 40-byte signature hash is the intended one.
- `proof` is `qx || qy || r || s`, each `w` bytes big-endian: 192 bytes for `P384_VERIFIER` and 264 bytes for `P521_VERIFIER`.
- `(r, s)` is checked as an ECDSA signature of `msg` under the public key with the hash function `H`, FIPS 186-5 Section 6.4.2: the message digest is `H(msg)`, taken whole as the integer `e`, since neither digest is longer than its curve's order.

```python
def p384_verifier(input) -> bool:
    return ecdsa_verifier(P384, 48, sha384, input)

def p521_verifier(input) -> bool:
    return ecdsa_verifier(P521, 66, sha512, input)

def ecdsa_verifier(curve, w, H, input) -> bool:
    k, m = input[0], input[1]
    if k != H.digest_size or len(input) != 2 + k + m + 4 * w:
        return False
    key, msg = input[2:2 + k], input[2 + k:2 + k + m]
    pk = input[2 + k + m:2 + k + m + 2 * w]
    qx, qy, r, s = (int.from_bytes(input[i:i + w], "big") for i in range(2 + k + m, len(input), w))
    if key != H(pk):
        return False
    # r and s must be canonical, with low-s, so each signature has one encoding.
    if not (0 < r < curve.n) or not (0 < s <= curve.n // 2):
        return False
    # The public key must be a point on the curve. Both curves have cofactor 1.
    if qx >= curve.p or qy >= curve.p or not curve.contains(qx, qy):
        return False
    # FIPS 186-5 Section 6.4.2, with the whole digest as the integer e.
    return ecdsa_verify(curve, int.from_bytes(H(msg), "big"), r, s, (qx, qy))
```

An input whose key length is not the digest length, whose total length does not match its lengths, whose key is not the hash of the public key it carries, whose public key is not on the curve, or whose signature is out of range, not low-s, or invalid makes the claim fail, and the transaction with it. The claim's lengths `k` and `m` are within EIP-8141's bounds before the verifier runs.

### Gas

A proof frame targeting one of these verifiers is charged as EIP-8141 specifies: its full `limits.execution`, whatever the verifier consumes, plus `FRAME_TX_PER_FRAME_COST` and the warm account access. The claim holds only if the frame's remaining execution gas covers the verifier's gas cost from the table above.

### Mempool

In EIP-8141's mempool rules, a proof frame targeting one of these verifiers is treated like a proof frame whose verifier is a protocol verifier EIP-8141 defines: its semantics are fully protocol-defined, it depends on no state, a node may evaluate it directly, and the acceptance algorithm verifies its claim before reading any state, in frame order. This EIP does not change `MAX_VERIFY_GAS`.

### Aggregation

The claim of a proof frame targeting one of these verifiers is a dependency that a block's aggregate proof can cover, as EIP-8141 describes under *Aggregation*. This EIP defines no aggregate and adds no dependency that an aggregate proof must cover: the verifiers always run, and their proofs stay in the transaction until an aggregation EIP covers them.

## Rationale

### P-384 and P-521

The two curves are the largest prime-field curves of SP 800-186 and the curves above 256 bits that hardware supports most widely. P-384 is the curve of CNSA 1.0, so every hardware security module, key management service, and smart card that signs on NIST curves signs on it. P-521 is the largest standardized curve and the one Bitcoin's upgrade design takes; most hardware security modules and the key management services of AWS and Azure sign on it, while Google Cloud KMS and YubiKeys stop at P-384. Each verifier costs the protocol a reserved address and a routine every client's cryptographic library already has, so both are supported, and a signer takes the curve its hardware and its security margin call for.

P-256 is not included: it is a 256-bit curve, and `P256VERIFY` lets a contract verifier cover it within `MAX_VERIFY_GAS`. Ed448 has almost no hardware support, the Brainpool curves have little outside European identity cards, and a larger curve in the style of secp256k1 has no standard and no hardware.

### The key is the hash of the public key

A public key is 96 or 132 bytes and does not fit the 64-byte `key`, so the key is its hash. A compressed P-384 point, 49 bytes, would fit, but a P-521 point does not in any encoding, and one rule for both is simpler. The hash is the verifier's own, so each verifier computes one hash function, and its output, 48 or 64 bytes, binds the claim to the key at the curve's security level, 192 or 256 bits: a 32-byte Keccak-256 hash would bind with 128 bits of collision resistance, below the 160 that EIP-8141's 40-byte signature hash targets, and so cap what the curve adds. `HASCLAIM` tests the key as part of the claim, so an account stores and tests the hash directly. The verifier needs the public key itself, so the proof carries it, uncompressed, and the verifier decompresses nothing.

### ECDSA with the curve's hash function

The verifier hashes `msg` with SHA-384 or SHA-512 and checks the signature over the digest, which is ECDSA with SHA-384 on P-384 and ECDSA with SHA-512 on P-521: the pairings that match the curves' security strengths, the first of them CNSA 1.0's, and the only ones most signing interfaces offer. AWS KMS signs with a P-384 key under `ECDSA_SHA_384` and with a P-521 key under `ECDSA_SHA_512`, Azure Key Vault under `ES384` and `ES512`, and Google Cloud KMS under `EC_SIGN_P384_SHA384`; each either hashes the message itself or takes a digest of exactly that hash function's length, and none takes a 32- or 40-byte digest for the curve. Checking the signature over `msg` taken directly as the integer `e`, as the secp256k1 verifier does, would exclude every key management service, while a PKCS#11 module or a smart card that signs a raw digest can hash first as easily. The cost is one hash computation, nothing against the curve arithmetic.

The hash binds the message's length along with its bytes: a signature of a message is not a signature of that message padded. The verifier therefore accepts every message length the claim format allows. The 40-byte signature hash is the message a signer of a frame transaction should use: its 160 bits of collision resistance exceed the 128 of the 32-byte hash, which would otherwise cap what a P-384 or P-521 key buys.

### One encoding per signature

`r` and `s` are fixed-width and canonical, with low-s, as for EIP-8141's secp256k1 verifier, and the public key is a fixed-width uncompressed point, so each signature has exactly one encoding, and the signature hash's commitment to the proof's length is a commitment to one proof per claim. Hardware signers return `(r, s)` in DER or as fixed-width integers and do not normalize `s`; since `(r, n - s)` is a signature of the same message under the same key, the wallet replaces an `s` above `n / 2` with `n - s` before building the proof, with no access to the key.

### Gas cost

Each verifier is priced from `P256VERIFY`, whose 6,900 gas [EIP-7951](./eip-7951.md) set from measurements against `ECRECOVER`: the cost is 6,900 times the ratio of the verification time on the curve to a P-256 verification in the same implementation, at the largest ratio among the implementations clients use. Verification time on one core of an AMD EPYC 7B13, each with the signature's hash included:

| Implementation             | P-256  | P-384           | P-521            |
|----------------------------|--------|-----------------|------------------|
| Go 1.24 `crypto/ecdsa`     | 75 µs  | 632 µs (8.4×)   | 2,841 µs (37.8×) |
| OpenSSL 3.5                | 63 µs  | 579 µs (9.1×)   | 545 µs (8.6×)    |
| AWS-LC, through aws-lc-rs  | 55 µs  | 212 µs (3.9×)   | 364 µs (6.6×)    |
| RustCrypto 0.13            | 314 µs | 1,240 µs (4.0×) | 1,504 µs (4.8×)  |

The largest ratios, OpenSSL's for P-384 and Go's for P-521, give 63,066 and 260,567 gas, charged as 63,100 and 260,600. The P-521 cost is set by Go's generic field arithmetic for that curve; OpenSSL and AWS-LC, which implement P-521 specifically, verify it in the time of a P-384 signature or less, and an implementation of that kind in every client would bring the cost to about 60,000. Verification runs the same work whatever its input, so each cost is a constant, as for EIP-8141's verifiers.

The claim and the proof are paid for as frame data like every other frame's: at the 64 gas per byte of the [EIP-7976](./eip-7976.md) floor, the 282 bytes of a P-384 proof frame's data cost 18,048 gas and the 370 bytes of a P-521 one 23,680, as the 131 bytes of a secp256k1 proof frame cost 8,384 and the 5,716 bytes of a leanSPHINCS one 365,824.

### Mempool eligibility

Under the current `MAX_VERIFY_GAS` of 100,000, a P-384 proof frame fits the public mempool with room for the rest of the validation prefix, and a P-521 proof frame does not: a transaction it authorizes is valid but reaches a block through other channels, as EIP-8141 notes for any proof frame above the cap. The cap is EIP-8141's to set from its mempool measurements, so this EIP leaves it alone and states the verifiers' costs for those measurements to take into account; the P-521 cost that an implementation like OpenSSL's supports would fit.

### Claim-only verifiers

The verifiers are claim-only addresses rather than precompiles for the reasons EIP-8141 gives under *Claim-only protocol verifiers*: a signature verified from a proof frame can be aggregated out of the transaction later, no contract can reach the computation as a cheaper route to anything, and the verifier can be made a dependency of an aggregate proof.

## Backwards Compatibility

The two addresses become claim-only. As EIP-8141 specifies for its verifiers, a direct message call to either halts exceptionally in the called context, so a transaction of another type sent to one of them fails execution after activation. No code exists at these addresses. No other behavior changes.

## Test Cases

The [verifier vectors](../assets/eip-draft_p384_p521_verifiers/verifier-vectors.json) give, for each curve, a public key, the key its claim uses, a message, the proof, the gas cost, and the expected result. The valid vectors sign a 40-byte and a 32-byte message. The invalid ones present the same signature with `s` replaced by `n - s`, which is a valid ECDSA signature but not low-s; the signature of the 32-byte message for that message padded to 40 bytes, which the hash binds; and a public key that is not on the curve, with the key that hashes it. Keys are derived deterministically from the curve's name, and each signature is the deterministic ECDSA signature of [RFC 6979](https://www.rfc-editor.org/rfc/rfc6979) over the message's digest, normalized to low-s. The vectors were produced by the [generator](../assets/eip-draft_p384_p521_verifiers/generate-vectors.go) and cross-checked against an independent implementation of the verifier over OpenSSL.

## Security Considerations

### Assumptions

A claim under either verifier rests on the discrete logarithm problem of its curve: 192 bits of classical security for P-384 and 256 for P-521, against the 128 of secp256k1 and P-256. Neither curve is post-quantum, and the weaknesses reported in December 2026 are not published: if they cost security in proportion to the field, the margin these curves add is the protection; if they do not, no elliptic curve is safe and only the protocol's hash-based verifiers remain. A wallet that accepts a P-384 or P-521 key should therefore also hold a key for a hash-based verifier and test for either claim, as Bitcoin's upgrade design requires of every output, so that the account outlives the curve.

### Nonces

ECDSA leaks the private key when a nonce repeats or is biased. Hardware signers generate nonces internally; a software signer should derive them deterministically per RFC 6979, as the test vectors do, or from a random value reduced from well above the order's width. P-521's order has 521 bits, so a nonce taken from 512 random bits is biased in its top 9 bits, which let PuTTY keys be recovered from about 60 signatures in 2024 (CVE-2024-31497).

### Proof malleability

Each signature has one encoding, so altering any byte of a valid proof changes the claim or makes the proof invalid, and producing another valid signature for the same key and message requires the private key. Replacing a proof with another valid proof of the same claim therefore remains the holder's prerogative, as for EIP-8141's verifiers, with the consequences given under *Proof Malleability* there.

### Verification cost of invalid proofs

An invalid signature costs a node the same work as a valid one, up to the cost the gas table charges, since the checks that precede the curve arithmetic are cheap and the arithmetic has no early exit. In a block the work is paid for. In the public mempool, EIP-8141 bounds the work of a validation prefix by `MAX_VERIFY_GAS` and verifies protocol verifier claims before reading any state, so an invalid proof is rejected at the cost of its own verification and nothing else; nodes should apply the peer-level mitigations EIP-8141 recommends against repeated invalid transactions.

### Signers

A signer must sign the digest of exactly the message bytes the claim resolves to, under the verifier's hash function, and the wallet must normalize `s`: a signature over another digest, or over a different length of the same bytes, is rejected. A signer that signs a signature hash authorizes the whole transaction, including the proof lengths it commits to, as EIP-8141 describes; code that tests the claim of a 40-byte signature hash must test all 40 bytes, as EIP-8141 requires. A signer of an explicit `msg` must make the message specific to its purpose, since the verifier adds no domain separation of its own.

<!-- markdownlint-capture -->
<!-- markdownlint-disable code-block-style blanks-around-fences -->

[^sp800186]:
    ```csl-json
    {
        "id": "https://doi.org/10.6028/NIST.SP.800-186",
        "type": "report",
        "title": "Recommendations for Discrete Logarithm-based Cryptography: Elliptic Curve Domain Parameters",
        "author": [
            { "given": "Lily",   "family": "Chen"       },
            { "given": "Dustin", "family": "Moody"      },
            { "given": "Andrew", "family": "Regenscheid" },
            { "given": "Karen",  "family": "Randall"    },
            { "given": "Angela", "family": "Robinson"   }
        ],
        "issued": {
            "date-parts": [[2023, 2, 3]]
        },
        "publisher": "National Institute of Standards and Technology",
        "publisher-place": "Gaithersburg, MD",
        "collection-title": "Special Publication",
        "number": "800-186",
        "URL": "https://doi.org/10.6028/NIST.SP.800-186",
        "DOI": "10.6028/NIST.SP.800-186"
    }
    ```

[^fips186]:
    ```csl-json
    {
        "id": "https://doi.org/10.6028/NIST.FIPS.186-5",
        "type": "report",
        "title": "Digital Signature Standard (DSS)",
        "author": [
            { "literal": "National Institute of Standards and Technology" }
        ],
        "issued": {
            "date-parts": [[2023, 2, 3]]
        },
        "publisher": "National Institute of Standards and Technology",
        "publisher-place": "Gaithersburg, MD",
        "collection-title": "Federal Information Processing Standards Publication",
        "number": "186-5",
        "URL": "https://doi.org/10.6028/NIST.FIPS.186-5",
        "DOI": "10.6028/NIST.FIPS.186-5"
    }
    ```

<!-- markdownlint-restore -->

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
