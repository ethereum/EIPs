---
title: leanSPHINCS Hash-Based Signature Scheme
description: Post-quantum stateless hash-based signature scheme over Keccak-256 and SHAKE256 for Ethereum
author: Tom Wambsgans (@TomWambsgans)
discussions-to: TBD
status: Draft
type: Informational
created: 2026-12-09
---

## Abstract

This document specifies leanSPHINCS, a stateless post-quantum hash-based digital signature scheme over Keccak-256 and SHAKE256 for Ethereum. It combines a Forest of Random Subsets (FORS) few-time signature (`k = 17, a = 10`) under a three-layer eXtended Merkle Signature Scheme (XMSS) hypertree (`h = 5 + 5 + 20 = 30`, bottom to top) of checksum-free Winternitz One-Time Signature Plus with Counter (WOTS+C) keys (`v = 40, w = 16, T = 375`) with 20-byte hash outputs (`n = 20`). Public keys and messages are 40 bytes, secret seeds are 32 bytes, and signatures are 6,772 bytes. Verification requires 900 Keccak-256 calls (920 Keccak-f[1600] permutations) and is identical across both supported signer pruning profiles (`standard` and `automated`), each formally proved to provide 159-bit single-user Strong Existential Unforgeability under Chosen Message Attacks (SUF-CMA) in the classical Random Permutation Model (RPM), along with multi-user RPM, Quantum Random Permutation Model (QRPM), and seed-recovery bounds.

## Motivation

Ethereum accounts currently rely on secp256k1 Elliptic Curve Digital Signature Algorithm (ECDSA), which is vulnerable to a cryptographically relevant quantum computer (CRQC). Stateless hash-based signatures offer the most conservative post-quantum security assumptions without the cross-device state-synchronization risks of stateful schemes such as XMSS.

General-purpose NIST FIPS 205 (SLH-DSA) parameter sets target up to `2^64` signatures and rely on SHA-256 or SHAKE256 during verification, resulting in larger signatures and higher on-chain costs than Ethereum accounts need. leanSPHINCS tailors the construction to Ethereum: verification uses only Keccak-256 (allowing direct verification in the Ethereum Virtual Machine (EVM) without a precompile, as well as protocol verification and aggregation via [EIP-8141](./eip-8141.md) and [EIP-8288](./eip-8288.md)), signatures shrink to 6,772 bytes, and top-tree pruning makes key generation and signing practical on hardware wallets without changing verification.

## Specification

The key words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT", "SHOULD", "SHOULD NOT", "RECOMMENDED", "NOT RECOMMENDED", "MAY", and "OPTIONAL" in this document are to be interpreted as described in [RFC 2119](https://www.rfc-editor.org/rfc/rfc2119) and [RFC 8174](https://www.rfc-editor.org/rfc/rfc8174).

### Normative Specification

The normative specification of leanSPHINCS, including its Keccak-256 and SHAKE256 sponge definitions, address layout, key generation (`keygen`), signing (`sign`), verification (`verify`), and byte encodings, is defined by the Lean 4 modules `formal/Scheme/Spec.lean`, `formal/Scheme/Keccak.lean`, and `formal/Scheme/Shake.lean` in the `ethereum/lean-sphincs` repository at commit `395169fc92c7c378aa7f39ef9c06af38a2ace67c`.

Implementations MUST match the input/output behavior and byte encodings of `leanSphincs.Spec.keygen`, `leanSphincs.Spec.sign`, and `leanSphincs.Spec.verify` in `formal/Scheme/Spec.lean`.

### Parameters and Encodings

| Property | Value |
| - | - |
| Hash output length (`N`) | `20` bytes (160 bits) |
| Hypertree layers (`LAYERS`, bottom first) | `[5, 5, 20]` (`h = 30` total) |
| FORS (`K`, `A`) | `17` trees of height `10` |
| WOTS+C (`V`, `W`, `T`) | `40` chains of length `16`, target digit sum `375` |
| Hash functions | Keccak-256 (verification and message hashing), SHAKE256 (off-chain secret derivation) |
| Message context (`CONTEXT`) | `"leanSPHINCS:160-v1"` (FIPS 205 framed as `0x00 \|\| 0x12 \|\| CONTEXT`) |
| Secret seed (`S`) | `32` bytes |
| Public key (`pk`) | `40` bytes (`P` 20 bytes `\|\|` `root` 20 bytes) |
| Message (`m`) | `40` bytes |
| Signature (`sig`) | `6,772` bytes (`R` 20 B `\|\|` FORS 3,740 B `\|\|` layer 0 904 B `\|\|` layer 1 904 B `\|\|` layer 2 1,204 B) |

### Signer Pruning Profiles

Key generation accepts a pruning profile parameter `b` specifying that the signer materializes the first `2^b` leaves of the top tree (layer 2) and replaces the remaining `20 - b` upper levels with pseudorandom surrogate siblings. Signers MUST use one of the following profiles:

| Profile | `b` | Kept top leaves | Signing request limit at 159-bit security |
| - | - | - | - |
| `standard` | `10` | `2^10 = 1,024` | `130,687` |
| `automated` | `20` | `2^20 = 1,048,576` | `33,981,680` |

A signing request limit counts every signing request made to a key, including repeated requests and requests that return no signature. Verification does not take `b` as an input and accepts valid signatures produced under either profile identically.

## Rationale

- **Keccak-256 verification and SHAKE256 secret derivation**: Restricting verification exclusively to Keccak-256 enables native on-chain verification in the EVM without a precompile (900 Keccak-256 calls, 920 Keccak-f[1600] permutations, and ~80.8k execution gas for a warm call on Prague, measured at 80,783–80,861 gas, which is absorbed by the 469,912 calldata floor gas under [EIP-2780](./eip-2780.md) and [EIP-7976](./eip-7976.md)) and efficient STARK aggregation. Off-chain secret derivation uses SHAKE256 over the same Keccak-f[1600] permutation with distinct domain separation (`0x1F` vs `0x01`) so that the secret seed `S` never enters Keccak-256.
- **Top-tree pruning with asymmetric layers (`5 + 5 + 20`)**: Keeping only `2^10` top leaves under the `standard` profile reduces key generation from 643,825,664 to 628,748 Keccak-f[1600] permutations and tree-node storage from ~40 MiB to ~40 KiB, at the cost of ~1,024 expected randomizer hashes during signing, making hardware wallets practical while leaving verification unchanged.
- **Checksum-free WOTS+C (`T = 375`)**: Grinding a 4-byte counter to hit target sum `375` removes explicit checksum chains and reduces verifier chain steps to 225 per layer.
- **40-byte messages**: Allows a 32-byte hash plus an 8-byte domain tag while keeping both `PRF_msg` (112 bytes) and `H_msg` (120 bytes) within a single 136-byte Keccak-f[1600] block.

## Backwards Compatibility

This Informational EIP introduces no changes to Ethereum consensus, transaction validity, or existing account standards.

## Test Cases

Known-answer test vectors for the Keccak-256 and SHAKE256 primitives, key generation intermediates, signing, and verification are maintained in `ethereum/lean-sphincs` at commit `395169fc92c7c378aa7f39ef9c06af38a2ace67c`:

- `formal/Tests/Vectors.lean` (Keccak-256 and SHAKE256 known answers)
- `formal/Tests/Spec.lean` (standard profile vector with seed `8081..9f`, message `a0a1..c7`, public key `4b63438300850703518aa350eae47e8f786ec3f6759fa3bee2fadfab29a18c6a067d5ec9a48c4e48`, and 6,772-byte signature with `keccak256(sig) = 6115c078ed16ea287c04d151736779fe38dd5926fe1db6d0242f45b4af9d5422`)
- `evm/test/LeanSphincs.t.sol` (Foundry test suite for EVM verification)

## Reference Implementation

Reference implementations matching `formal/Scheme/Spec.lean` are maintained in `ethereum/lean-sphincs` at commit `395169fc92c7c378aa7f39ef9c06af38a2ace67c`:

- **Python signer and verifier**: `evm/sphincs.py`
- **Standalone EVM verifier**: Geas assembly in `evm/asm/main.eas` (constructor in `evm/asm/ctor.eas`), assembled with `geas v0.3.3` into `evm/bytecode/leansphincs.hex` and `evm/bytecode/leansphincs_initcode.hex`, with Solidity interface and codehash validation helpers in `evm/src/ILeanSphincs.sol` and `evm/src/LeanSphincs.sol`
- **Lean 4 formal specification and proofs**: `formal/`

## Security Considerations

The security, correctness, and honest-party cost properties of leanSPHINCS are formally proved in Lean 4 in `ethereum/lean-sphincs` (`formal/Statements/Security.lean`, `formal/Statements/QuantumSecurity.lean`, `formal/Statements/SeedRecovery.lean`, `formal/Statements/Correctness.lean`, and `formal/Statements/Costs.lean`) at commit `395169fc92c7c378aa7f39ef9c06af38a2ace67c`:

- **SUF-CMA security**: In the classical RPM over Keccak-f[1600], a single-user adversary making at most `130,687` signing requests (`standard`) or `33,981,680` signing requests (`automated`) and at most `q` permutation queries (counting the adversary's forward and inverse queries plus the 920 permutation calls of the final verification) forges with probability at most `q / 2^159`. Multi-user RPM bounds are proved for up to `2^10`, `2^20`, `2^30`, and `2^40` users (154/148/144/140 bits for `standard` and 155/151/147/144 bits for `automated`), alongside single-user and multi-user QRPM SUF-CMA bounds (parameterized by quantum query width and depth) and 236-bit chosen-message seed-recovery resistance in the RPM.
- **Signature lifetime limits and non-uniqueness**: Security degrades gracefully past the stated limits as FORS instances are reused. The proved signing limits count every signing request to a key, including repeated requests and requests that return no signature, and neither the reference signer nor verifier enforces them; high-volume signers should track signing requests and rotate keys before approaching their profile's limit. In addition, although the reference signer is deterministic, multiple distinct signatures can still verify for the same `(pk, message)`, so callers needing replay protection must bind a domain-separated nonce or action ID inside `message` rather than keying on `sig`.
- **Seed and message hygiene**: Secret seeds must be drawn from a cryptographically secure random source and kept isolated across schemes. Callers signing 32-byte hashes should define an injective mapping into the 40-byte message input, and EVM callers packing 20-byte or 40-byte values into 32-byte words must reject non-zero trailing padding bytes (as the standalone EVM verifier enforces via canonical `abi.encodeCall`).

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
