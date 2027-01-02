---
title: leanSPHINCS Protocol Verifier
description: Claim-only frame-transaction protocol verifier for leanSPHINCS post-quantum signatures
author: Kevaundray Wedderburn (@kevaundray)
discussions-to: TBD
status: Draft
type: Standards Track
category: Core
created: 2026-12-22
requires: 8141
---

## Abstract

This EIP defines `LEANSPHINCS_VERIFIER` (`address(0x81a3)`), a claim-only [EIP-8141](./eip-8141.md) protocol verifier for leanSPHINCS stateless post-quantum hash-based signatures as specified in EIP-XXXX (TBD). A proof frame passes the 40-byte public key directly as `key`, a 40-byte message as `msg` (with 40 zero bytes resolving to EIP-8141's 40-byte SHAKE256 signature hash `sig_hash_40`), and the 6,772-byte signature as `proof`. Clients evaluate the verifier natively at `23,500` execution gas with a `48` gas-per-byte proof calldata floor, and admit its proof frames to EIP-8141's public mempool.

## Motivation

[EIP-8141](./eip-8141.md) enables post-quantum account authentication through proof frames and protocol verifiers. Although leanSPHINCS can be verified in the EVM via `KECCAK256` (`0x20`) in ~80,800 gas, native claim-only verification is needed for four reasons:

1. **Mempool efficiency**: Native evaluation checks signatures before reading state without EVM simulation and consumes far less of `MAX_VERIFY_GAS` (`100,000`).
2. **Calldata floor**: Because a protocol verifier enforces a single canonical signature length and rejects invalid proofs, its proof bytes qualify for EIP-8141's `48` gas/byte floor rather than the `64` gas/byte contract-verifier floor, saving ~108,000 gas per signature on floor-bound transactions.
3. **Aggregation readiness**: Claim-only protocol verification ensures every leanSPHINCS verification flows through a proof frame whose claim a future EIP-8141-compatible aggregation upgrade can cover and strip from blocks.
4. **Modularity**: Extracting `LEANSPHINCS_VERIFIER` into its own Standards Track EIP decouples the core frame-transaction envelope from the leanSPHINCS cryptographic specification.

leanSPHINCS relies solely on Keccak-f[1600], produces 6,772-byte signatures that verify in 920 Keccak-f[1600] permutations (900 Keccak-256 calls), fits its 40-byte public key and 40-byte message directly into EIP-8141 claims without hashing or padding, and supports hardware-wallet signing via top-tree pruning without changing verification.

## Specification

The key words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT", "SHOULD", "SHOULD NOT", "RECOMMENDED", "NOT RECOMMENDED", "MAY", and "OPTIONAL" in this document are to be interpreted as described in [RFC 2119](https://www.rfc-editor.org/rfc/rfc2119) and [RFC 8174](https://www.rfc-editor.org/rfc/rfc8174).

> **Dependency placeholder**: This EIP depends on [EIP-8141](./eip-8141.md) and the standalone Informational leanSPHINCS specification (EIP-XXXX, TBD). Once EIP-XXXX is assigned an EIP number, add it to `requires` in the preamble and replace all `EIP-XXXX (TBD)` references.

### Constants

| Name | Value |
|------|-------|
| `LEANSPHINCS_VERIFIER` | `address(0x81a3)` |
| `LEANSPHINCS_VERIFIER_GAS` | `23500` |

`LEANSPHINCS_VERIFIER` reuses the provisional devnet assignment in [EIP-8141](./eip-8141.md) and is subject to EIP-8141's final placement rule for protocol verifier addresses. This EIP specifies `LEANSPHINCS_VERIFIER` standalone and is intended to supersede the inline `LEANSPHINCS_VERIFIER` definition in EIP-8141.

### Protocol Verifier

`LEANSPHINCS_VERIFIER` is a **protocol verifier** as defined in [EIP-8141](./eip-8141.md). All EIP-8141 protocol-verifier rules—claim-only dispatch, exceptional halts on other direct calls and transactions, [EIP-7702](./eip-7702.md)/[EIP-7851](./eip-7851.md) delegation resolution to empty code (not default code), isolated proof-frame access sets, `SELFDESTRUCT` (`0xff`) beneficiary handling, and [EIP-7928](./eip-7928.md) block access list recording—apply unchanged.

Signature verification uses `leansphincs_verify(pk, msg, sig)`, defined as `verify` in EIP-XXXX (TBD) over a 40-byte public key `pk` (`P || root`, equivalently `PK.seed || PK.root`), a 40-byte message `msg` passed unchanged, and a 6,772-byte signature `sig`. Verification is independent of the signer's pruning profile (`standard` or `automated`).

When a `PROOF` frame's resolved target is `LEANSPHINCS_VERIFIER`, clients MUST evaluate it natively without executing EVM code on EIP-8141's resolved input `claim || proof` (where `resolve_claim` has already replaced a `msg` of 40 zero bytes with `sig_hash_40 = compute_sig_hash_40(tx)`). If remaining `gas_left` after EIP-8141's frame-entry account access charge is less than `LEANSPHINCS_VERIFIER_GAS`, the claim MUST fail without verification (invalidating the transaction). Otherwise, the claim holds if and only if `leansphincs_verifier(input)` returns `True`:

```python
def leansphincs_verifier(input: bytes) -> bool:
    if len(input) != 6854 or input[:2] != bytes([40, 40]):
        return False
    return leansphincs_verify(input[2:42], input[42:82], input[82:])
```

### Calldata Floor Extension

This EIP extends EIP-8141's `frame_floor_gas` rule: when `frame.mode == PROOF` and `frame.target == LEANSPHINCS_VERIFIER`, `proof_bytes = len(frame.data) - claim_length(frame.data)` MUST be priced at EIP-8141's `PROOF_FLOOR_GAS_PER_BYTE` (`48`), and all remaining bytes of `rlp(frame)` at `FLOOR_GAS_PER_BYTE` (`64`). All other EIP-8141 gas accounting applies unchanged.

### Public Mempool Extension

This EIP extends EIP-8141's public mempool structural rules by adding `LEANSPHINCS_VERIFIER` to the set of protocol verifiers permitted as targets of `PROOF` frames in the public mempool.

## Rationale

### Direct 40-Byte `key` and `msg`

Because [EIP-8141](./eip-8141.md) supports variable-length claims (`32 <= k <= 64`, `32 <= m <= 64`), the 40-byte leanSPHINCS public key fits directly in `key` (`k = 40`) instead of hashing `pk` to 32 bytes and carrying `pk` inside `proof`:

- Moving `pk` out of `proof` (`-40` B) into `key` (`+8` B) saves **32 bytes** per proof frame (**512** standard calldata gas for non-zero bytes, and **1,408** floor gas: `40 * 48 - 8 * 64`).
- Verification avoids an extra `keccak256(pk)` binding check.
- Under EIP-8141's default-code keyed-account layout, `LEANSPHINCS_VERIFIER (20 B) || 0x28 (1 B) || pk (40 B)` is 61 bytes (`k <= 43`), fitting in two storage slots (`KEY_SLOT` and `KEY_SLOT + 1`).

leanSPHINCS takes 40-byte messages natively so that `PRF_msg` (112 B) and `H_msg` (120 B) each fit in a single 136-byte Keccak-f[1600] block with 160-bit classical collision resistance. Passing EIP-8141's 40-byte `sig_hash_40` unchanged (and accepting only `m = 40`) avoids padding or rehashing a 32-byte digest—which would cap collision resistance at 128 bits—and prevents cross-length padding ambiguity.

### Gas Cost and Proof Floor

Verification makes at most 900 Keccak-256 calls and 920 Keccak-f[1600] permutations (formally proved in EIP-XXXX, TBD):

| Component | Keccak-256 calls | Keccak-f[1600] permutations |
|-----------|------------------|-----------------------------|
| Message digest (`H_msg`) | `1` | `1` |
| FORS (`17` leaves + `170` path hashes + `1` root compression) | `188` | `190` |
| WOTS+C × 3 layers (`1` digit hash + `225` chain steps + `1` pk compression per layer) | `681` | `699` |
| XMSS authentication paths (`5 + 5 + 20`) | `30` | `30` |
| **Total** | **`900`** | **`920`** |

Pricing each 136-byte permutation at the marginal `KECCAK256` (`0x20`) rate of `6` gas per 32-byte word (`25.5` gas/permutation, excluding the 30-gas per-opcode base) yields `920 * 25.5 = 23,460`, rounded up to `23,500` gas. This analytical price is provisional pending native execution-client benchmarks. Under current warm access (`100` gas), a valid proof frame needs at least `23,600` execution gas—well within `MAX_VERIFY_GAS` (`100,000`)—though for simple transfers the calldata floor still dominates total transaction gas.

Applying EIP-8141's `PROOF_FLOOR_GAS_PER_BYTE` (`48`) reduces a 6,772-byte signature's floor cost from `433,408` to `325,056` gas. Because `LEANSPHINCS_VERIFIER` accepts one fixed signature length and invalidates the transaction on any invalid proof, proof bytes cannot smuggle arbitrary data, justifying relaxing [EIP-7976](./eip-7976.md)'s `64`-gas/byte calldata bound by up to ~33% on proof bytes while matching EIP-8141's block-size budget.

### Claim-Only Design and Future Aggregation

Claim-only semantics prevent contracts from calling the verifier as an un-aggregatable precompile, keep pricing independent of EVM precompiles, and allow a future EIP-8141-compatible aggregation upgrade to replace leanSPHINCS proofs with a block-level aggregate covering `(LEANSPHINCS_VERIFIER, 0x2828 || pk || resolved_msg)` claims (note that [EIP-8288](./eip-8288.md) currently uses 32-byte dependency triples and would require adaptation to cover 40-byte EIP-8141 proof-frame claims).

## Backwards Compatibility

`LEANSPHINCS_VERIFIER` (`address(0x81a3)`) becomes a reserved claim-only address; direct calls outside proof frames halt exceptionally and non-frame transactions sent to it fail execution. No code exists at `address(0x81a3)` on mainnet.

[EIP-8141](./eip-8141.md) currently defines `LEANSPHINCS_VERIFIER` inline at `address(0x81a3)` with the same wire format, gas cost, and floor rate (pinning `ethereum/lean-sphincs` commit `27c690a4`, whose `formal/Scheme/` specification is identical to EIP-XXXX's revision `395169fc`). A coordinated follow-up update to EIP-8141 will remove the inline definition once this EIP is adopted.

## Test Cases

- **Scheme known-answer vectors**: Defined in EIP-XXXX (TBD), including the standard-profile vector (`pk = 0x4b63438300850703518aa350eae47e8f786ec3f6759fa3bee2fadfab29a18c6a067d5ec9a48c4e48`, `msg = 0xa0a1..c7`, `keccak256(sig) = 0x6115c078ed16ea287c04d151736779fe38dd5926fe1db6d0242f45b4af9d5422`).
- **Frame transaction vector**: [mixed-signatures.json](../assets/eip-8141/mixed-signatures.json) exercises a valid `LEANSPHINCS_VERIFIER` proof frame over `bytes(40)` resolved to `wideSigHash` (`sig_hash_40`) with `limits.execution = 23600`. Dedicated standalone test vectors (including full KAT signature bytes) will be added under `../assets/eip-XXXX/` once an EIP number is assigned.

Implementations SHOULD cover the following cases:

1. Valid `PROOF` frame over `msg = bytes(40)` (`sig_hash_40`) and over an explicit non-zero 40-byte `msg`, verified via `HASCLAIM` (`0xb4`).
2. Literal all-zero message rejection: a valid signature over literal `bytes(40)` fails because `resolve_claim` substitutes `sig_hash_40`.
3. Invalid claim/proof lengths (`k != 40`, `m != 40`, all-zero `pk`, or `len(proof) != 6772`) and invalid signatures (mutated byte or bad WOTS+C sum `!= 375`) invalidate the transaction.
4. Gas boundaries: entry-access OOG (`limits.execution < 100`), verifier OOG (`limits.execution = 23599`), exact minimum (`23600`), and over-provisioned budget (`30000`, verifying `gas_used.execution == 30000`).
5. `frame_floor_gas` calculation (`48` on `proof_bytes` vs `64` on claim and RLP bytes, including malformed proof lengths).
6. Claim-only enforcement: direct `CALL` (`0xf1`), `CALLCODE` (`0xf2`), `DELEGATECALL` (`0xf4`), `STATICCALL` (`0xfa`), non-proof frames, non-frame transactions, `SELFDESTRUCT` (`0xff`) beneficiary, EIP-7702/7851 delegation (executes empty code, not default code), and EIP-7928 BAL rules.
7. Default-code keyed account storing `LEANSPHINCS_VERIFIER || 0x28 || pk` across `KEY_SLOT` and `KEY_SLOT + 1`, and public mempool `MAX_VERIFY_GAS` boundary (4 valid proofs vs 5 proofs).

## Security Considerations

### Cryptographic Assumptions and Signing Limits

leanSPHINCS's security reduces solely to Keccak-f[1600]. Full formal security proofs are specified in EIP-XXXX (TBD): in the ideal-permutation classical Random Permutation Model (RPM), single-user SUF-CMA security is 159 bits, degrading to 140 bits (`standard`) and 144 bits (`automated`) at `2^40` users, alongside QRPM and seed-recovery bounds (the mixed-profile multi-user reduction is currently a sketch).

Each key has a fixed signing request budget chosen at key generation—`130,687` (`standard`) or `33,981,680` (`automated`)—counting every signing request including repeats and failed requests. Neither `LEANSPHINCS_VERIFIER` nor the protocol enforces this limit; wallets and multi-device signers MUST track signing counts and rotate keys (e.g., via EIP-8141's set-key operation) before approaching the bound.

### `HASCLAIM` Semantics, Malleability, and Message Binding

- **Zero-message substitution**: Contracts passing a caller-supplied 40-byte `msg` to `HASCLAIM` (`0xb4`) MUST reject `msg == bytes(40)` unless they specifically intend `sig_hash_40`, so a transaction-authorization signature cannot spoof an explicit-message claim. Callers should also note that `sig_hash_40` shares its 32-byte prefix with EIP-8141's 32-byte `sig_hash`.
- **Non-uniqueness and message binding**: Under SUF-CMA, a relay cannot forge a second valid signature for a signed `(pk, msg)` without the secret key. However, multiple valid signatures can exist for the same `(pk, msg)`, and message-binding attacks (by a malicious signer) require well below `2^100` work. Off-chain indexers, wallets, and relayers MUST NOT treat a leanSPHINCS signature as a unique transaction or message identifier; on-chain contracts cannot read proof-frame signatures and authenticate solely through `HASCLAIM` over `(LEANSPHINCS_VERIFIER, pk, msg)`.

### Denial of Service

`LEANSPHINCS_VERIFIER` takes a fixed 6,854-byte input, reads no state, and executes at most 920 Keccak-f[1600] permutations (early exit is possible only on bad WOTS+C sums). The provisional `23,500`-gas cost MUST be validated by native client benchmarks prior to network activation. In the public mempool, `MAX_VERIFY_GAS = 100,000` bounds a transaction to at most four `LEANSPHINCS_VERIFIER` proof frames (3,680 permutations, ~27.4 KB); invalid proofs are rejected before state access and trigger peer disconnection, while valid proofs paired with a failing `VERIFY` frame are state-dependent failures subject to EIP-8141's peer rate-limiting rather than disconnection.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
