---
title: ML-DSA-44 Protocol Verifiers
description: EIP-8141 protocol verifiers for FIPS 204 ML-DSA-44 signatures, plain and WebAuthn
author: Marc Harvey-Hill (@Marchhill)
status: Draft
type: Standards Track
category: Core
created: 2026-12-09
requires: 8141
---

## Abstract

This EIP adds two protocol verifiers for [EIP-8141](./eip-8141.md) proof frames that check a FIPS 204 ML-DSA-44 signature: `MLDSA44_VERIFIER`, for a signature of the claim's message, and `MLDSA44_WEBAUTHN_VERIFIER`, for a WebAuthn assertion whose challenge is that message, as a passkey produces. A proof frame names the signer by the hash of its public key and carries the public key and signature as its proof. Both are claim-only: they verify signatures only for proof frames, and any other call to them halts.

## Motivation

EIP-8141 lets an account authorize a transaction with a post-quantum signature, but its post-quantum verifier relies on aggregation ([EIP-8288](./eip-8288.md)) to keep that signature out of the block. An account that is not covered by an aggregator still has to carry, and every node has to verify, each signature on its own. This applies to users on constrained devices, to wallets that cannot or will not depend on an aggregator, and to every transaction in the mempool before it reaches a block. These users need a compact standalone post-quantum signature. Signing devices such as passkeys and hardware security modules produce signatures but cannot prove anything, so they need a scheme whose signature is itself the proof.

ML-DSA is that signature. FIPS 204 was published as a final standard in August 2024, and ML-DSA-44 has the smallest encodings of its three parameter sets: a 1312-byte public key and a 2420-byte signature, 3732 bytes of proof in a proof frame.

ML-DSA is also the post-quantum scheme the wider signing ecosystem is converging on. [RFC 9964](https://www.rfc-editor.org/rfc/rfc9964) registers ML-DSA-44 for COSE as algorithm `-48`, the identifier family that WebAuthn uses to name credential algorithms, and [draft-vitap-ml-dsa-webauthn](https://datatracker.ietf.org/doc/draft-vitap-ml-dsa-webauthn/) specifies ML-DSA passkeys, advising ML-DSA-44 or ML-DSA-65. Hardware security modules and cloud key management services sign with it (TBD: cite specific products).

A passkey does not sign a message it is given. It signs a WebAuthn assertion, which embeds the message as its challenge, and no frame can read a proof to check that envelope in contract code. Passkeys therefore need a second verifier that checks the envelope itself.

## Specification

The key words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT", "SHOULD", "SHOULD NOT", "RECOMMENDED", "NOT RECOMMENDED", "MAY", and "OPTIONAL" in this document are to be interpreted as described in RFC 2119 and RFC 8174.

### Constants

| Name | Value |
|------|-------|
| `MLDSA44_VERIFIER` | `address(0x81a4)` |
| `MLDSA44_PK_LENGTH` | `1312` |
| `MLDSA44_SIG_LENGTH` | `2420` |
| `MLDSA44_PROOF_LENGTH` | `3732` (`MLDSA44_PK_LENGTH + MLDSA44_SIG_LENGTH`) |
| `MLDSA44_VERIFIER_GAS` | TBD |
| `MLDSA44_WEBAUTHN_VERIFIER` | `address(0x81a5)` |
| `MAX_WEBAUTHN_ENVELOPE_LENGTH` | `1024` |
| `MLDSA44_WEBAUTHN_VERIFIER_GAS` | TBD |

Both addresses are provisional devnet assignments. Their final addresses follow the EIP-8141 rule for protocol verifiers.

### Verification

A public key `pk` is the `pkEncode(ρ, t1)` encoding of FIPS 204 Algorithm 22, `MLDSA44_PK_LENGTH` bytes. A signature `sig` is the `sigEncode(c̃, z, h)` encoding of FIPS 204 Algorithm 26, `MLDSA44_SIG_LENGTH` bytes. Both use the ML-DSA-44 parameter set of FIPS 204 Table 1.

`mldsa44_verify(pk, M, sig)`, for a byte string `M`, is `ML-DSA.Verify(pk, M, sig, ctx)` of FIPS 204 Algorithm 3 with ML-DSA-44 parameters and the empty context string `ctx`, so the message representative is `M' = 0x00 || 0x00 || M`. It returns `True` if and only if that algorithm returns `true`. In particular it returns `False` when:

- `HintBitUnpack` (FIPS 204 Algorithm 21) returns `⊥`, that is, when the hint indices of a polynomial are not strictly increasing, a cumulative hint count decreases or exceeds `ω = 80`, or a byte after the last used index of the hint encoding is nonzero;
- the infinity norm of `z` is not below `γ1 − β = 2^17 − 78`;
- the recomputed commitment hash `c̃'` differs from `c̃`.

Every byte string of the right length decodes to a public key and to `c̃` and `z`, so these are the only malformed-input rules.

### Protocol verifier

`MLDSA44_VERIFIER` is a protocol verifier in the sense of EIP-8141. A proof frame whose resolved target is `MLDSA44_VERIFIER` is evaluated natively, without executing EVM code and without reading state, on the input `key (32 bytes) || msg (32 bytes) || proof`, with `msg` resolved by `resolve_claim` as in EIP-8141, so a zero `msg` stands for the canonical signature hash `compute_sig_hash(tx)`. The claim holds if `mldsa44_verifier(input)` returns `True` and the frame's remaining execution gas, after its entry access charge, covers `MLDSA44_VERIFIER_GAS`.

| Verifier | `key` | `proof` encoding | Gas cost |
|----------|-------|------------------|----------|
| `MLDSA44_VERIFIER` | `keccak256(pk)` | `pk (1312 bytes) || sig (2420 bytes)` | `MLDSA44_VERIFIER_GAS` |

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

### WebAuthn verifier

`MLDSA44_WEBAUTHN_VERIFIER` is a protocol verifier evaluated as `MLDSA44_VERIFIER` is, with the same `key`, on the same input `key || msg || proof`. Its proof carries a WebAuthn assertion: the authenticator data `auth_data` and the client data `client_data` of [WebAuthn](https://www.w3.org/TR/webauthn-3/), with the signature over `auth_data || sha256(client_data)` that draft-vitap-ml-dsa-webauthn specifies.

| Verifier | `key` | `proof` encoding | Gas cost |
|----------|-------|------------------|----------|
| `MLDSA44_WEBAUTHN_VERIFIER` | `keccak256(pk)` | `pk (1312 bytes) || sig (2420 bytes) || auth_data_length (2 bytes) || client_data_length (2 bytes) || auth_data || client_data || padding` | `MLDSA44_WEBAUTHN_VERIFIER_GAS` |

```python
def mldsa44_webauthn_verifier(input) -> bool:
    key, msg, proof = input[0:32], input[32:64], input[64:]
    header = MLDSA44_PROOF_LENGTH + 4
    if not header <= len(proof) <= header + MAX_WEBAUTHN_ENVELOPE_LENGTH:
        return False
    pk = proof[:MLDSA44_PK_LENGTH]
    sig = proof[MLDSA44_PK_LENGTH:MLDSA44_PROOF_LENGTH]
    auth_data_length = int.from_bytes(proof[MLDSA44_PROOF_LENGTH:MLDSA44_PROOF_LENGTH + 2], "big")
    client_data_length = int.from_bytes(proof[MLDSA44_PROOF_LENGTH + 2:header], "big")
    end = header + auth_data_length + client_data_length
    # The padding fixes the proof's length before signing and has one encoding.
    if end > len(proof) or any(proof[end:]):
        return False
    auth_data = proof[header:header + auth_data_length]
    client_data = proof[header + auth_data_length:end]
    if key != keccak256(pk):
        return False
    # Authenticator data holds a 32-byte RP ID hash, then flags, whose bit 0 is user presence.
    if len(auth_data) < 37 or auth_data[32] & 0x01 == 0:
        return False
    # WebAuthn serializes the type and challenge first, so a prefix fixes both.
    prefix = b'{"type":"webauthn.get","challenge":"' + base64url_nopad(msg) + b'"'
    if not client_data.startswith(prefix):
        return False
    return mldsa44_verify(pk, auth_data + sha256(client_data), sig)
```

`base64url_nopad` is the base64url encoding of RFC 4648 without padding, 43 characters for 32 bytes. `HASCLAIM(MLDSA44_WEBAUTHN_VERIFIER, keccak256(pk), msg)` tests for the claim.

## Rationale

### Gas

`MLDSA44_VERIFIER_GAS` is TBD pending benchmarks.

### Protocol verifier

ML-DSA-44 is a protocol verifier for the reasons the secp256k1 verifier of EIP-8141 is, none of which depends on aggregation:

- **Validation without execution.** A node checks the claim natively, before reading any state and without executing EVM code. An account could verify ML-DSA-44 in a contract verifier instead, but every node would then have to execute that verifier to admit the transaction to its mempool.
- **Known semantics.** Every client knows what the claim means, so it can cache verdicts, apply mempool rules to the signer, and test for the claim with `HASCLAIM`.
- **A narrow interface.** The input has a bounded length and a 32-byte message, nothing can call the verifier, and its cost does not depend on its input.

### Claim-only

Like the protocol verifiers of EIP-8141, `MLDSA44_VERIFIER` is claim-only, so that its signatures are statements about the transaction rather than inputs to execution, and its pricing is independent of the precompiles.

### Two paths

Proving an ML-DSA-44 verification is costly, since its SHAKE expansion and modular arithmetic are not native to hash-based proof systems, so this EIP does not expect a block's aggregate to cover its claims. An ML-DSA-44 key has two paths instead:

- **Native.** The transaction carries the 3732-byte proof, which every node verifies natively. No prover or aggregator is involved.
- **Proven.** Where a protocol verifier for STARKs is available, the signer, or a prover it relies on, proves the signature's verification and the transaction carries that smaller proof instead. The signer pays for proving rather than data.

An account can accept either claim for the same public key.

### A separate WebAuthn verifier

A passkey signs an envelope that embeds the claim's message, and contract code cannot check that envelope, since no frame can read a proof. The verifier checks it instead, and a second address keeps `MLDSA44_VERIFIER`'s input fixed for every other signer.

The checks follow WebAuthn's limited verification algorithm, which relies on the client data starting with its type and challenge in a fixed serialization, so the verifier needs no JSON parser. The challenge binds the assertion to the claim, the type rules out a registration's signature, and the user presence flag is what a relying party must check. The RP ID hash and origin are not checked: a credential is scoped to one relying party by the authenticator, and its `key` already names it. Whether the user was verified is left to the wallet, since an account cannot read the flags.

A browser can add members to the client data, so its length is not known before signing, but EIP-8141 signs each proof's length. The proof is therefore zero-padded to a length the wallet fixes in advance, up to `MAX_WEBAUTHN_ENVELOPE_LENGTH` bytes of envelope, and the verifier rejects nonzero padding so each assertion has one encoding.

### Pure ML-DSA

FIPS 204 defines pure ML-DSA, which signs a message, and HashML-DSA, which signs a digest bound to an object identifier of its hash function. The message of a proof frame is already a 32-byte Keccak-256 digest, the canonical signature hash or an explicit `msg`, so pure ML-DSA over it adds a single SHAKE256 block and binds the signature to exactly the bytes EIP-8141 commits to. draft-vitap-ml-dsa-webauthn also signs WebAuthn assertions with pure ML-DSA.

### Empty context string

The context string of FIPS 204 separates applications sharing a key. EIP-8141 messages are already domain-separated: the canonical signature hash commits to the transaction type, the chain ID, and the claim, which names the verifier. RFC 9964 requires the empty context string for ML-DSA in COSE and JOSE, and some libraries verify only with the empty context.

### ML-DSA-44 only

ML-DSA-44 targets NIST security category 2, comparable to the 128-bit classical security of the curves Ethereum uses today, and has the smallest key and signature. ML-DSA-65 and ML-DSA-87 would add 1,529 and 3,487 bytes to every proof, which every node relays and stores. They can be added later as separate protocol verifiers at fresh addresses, as EIP-8141 provides.

### Key as a hash of the public key

The claim's `key` is a single 32-byte word, which the 1312-byte public key does not fit, so the key is its Keccak-256 hash and the public key travels in the proof, as the leanSPHINCS public key does for `LEANSPHINCS_VERIFIER`. The full 32-byte hash, rather than a 20-byte address, keeps the binding between claim and public key at 256 bits. An account stores `keccak256(pk)` and tests for it with `HASCLAIM`. Carrying the public key in each proof costs 1312 bytes; EIP-8141 sketches state-backed public key aliases as a separate extension.

## Backwards Compatibility

No backward compatibility issues found.

## Test Cases

The verification is tested with the NIST ACVP `ML-DSA-sigVer-FIPS204` vectors (`usnistgov/ACVP-Server`, `gen-val/json-files/ML-DSA-sigVer-FIPS204/`), restricted to the ML-DSA-44 test groups with `signatureInterface: external`, `preHash: pure`, an empty `context`, and 32-byte messages. Their expected results cover malformed hints and the norm bound of `z`. TBD: add Wycheproof `mldsa_44_verify_test.json` vectors.

Ethereum-specific cases, with vectors TBD:

1. A proof frame with a zero `msg` whose proof signs `compute_sig_hash(tx)`: the claim holds, and `HASCLAIM(MLDSA44_VERIFIER, keccak256(pk), TXPARAM(0x08))` returns `1`.
2. The same frame with an explicit 32-byte `msg`: the claim holds for that `msg` only.
3. A proof frame whose `key` is not `keccak256(pk)`, or whose proof is 3731 or 3733 bytes: the transaction is invalid.
4. A proof frame whose `limits.execution` covers its entry access charge but not `MLDSA44_VERIFIER_GAS`: the transaction is invalid.
5. A signature whose hint encoding is non-canonical, and one whose `z` exceeds the norm bound: the transaction is invalid.
6. A `STATICCALL` to `MLDSA44_VERIFIER` from contract code: halts exceptionally in the called context.
7. A `MLDSA44_WEBAUTHN_VERIFIER` proof frame with an assertion whose challenge is `compute_sig_hash(tx)`: the claim holds. With a challenge of another message, a type of `webauthn.create`, the user presence flag clear, or nonzero padding: the transaction is invalid.

## Security Considerations

### Malleability

FIPS 204 designs ML-DSA to be strongly unforgeable under chosen-message attack: without the secret key, no one can produce a new valid signature even for a message already signed. Each signature has exactly one encoding, since `HintBitUnpack` rejects non-canonical hint encodings, and the public key is fixed by `key`. A relay therefore cannot replace an `MLDSA44_VERIFIER` proof with another valid one, nor a `MLDSA44_WEBAUTHN_VERIFIER` proof, whose envelope the signature covers and whose padding is canonical, which satisfies the expectation in EIP-8141 that protocol verifiers accept one encoding per signature. A signer can produce several valid signatures of one message, since hedged ML-DSA signing is randomized, and each yields a different transaction hash; only the key holder can do so.

### Denial of service

Each verifier does a bounded amount of work for an input of bounded length and is charged, for the longest input, before verification. It reads no state, so a node verifies it before any state access, a transaction whose claim fails is rejected at that cost, and its gas counts against the mempool's `MAX_VERIFY_GAS` like any other proof frame.

### WebAuthn envelope

A `MLDSA44_WEBAUTHN_VERIFIER` claim does not show that the user was verified, nor which origin requested the assertion. A wallet that needs user verification requires it when it requests the assertion. The challenge is the canonical signature hash or an explicit `msg`, so an assertion for one claim cannot be replayed for another.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
