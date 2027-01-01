---
eip: 8605
title: Recover signatures whose public key is the point at infinity
description: Treat a signature that recovers the point at infinity as recovering the address keccak256(0x00 * 64)[12:]
author: knarfy (@knarfy)
discussions-to: TBD
status: Draft
type: Standards Track
category: Core
created: 2027-01-01
---

## Abstract

When secp256k1 public key recovery yields the point at infinity, execution clients treat the signature as invalid. This EIP specifies that such a signature is valid and that it recovers the address `keccak256(0x00 * 64)[12:]`, the address derived from the private key `0x00 * 32`.

## Motivation

The private key `d = 0` has the point at infinity as its public key. Signatures for it are constructible and verify: for any nonce `k`, setting `r = x(kG) mod n` and `s = k^-1 * e mod n` gives `s * R == e * G (mod n)`, so recovery computes `Q = r^-1 (sR - eG) = O`. Verification succeeds; only recovery fails, because the recovered point is the identity.

The consequence is that the address `0x3f17f1962B36e491b30A40b2405849e597Ba5FB5`, which currently holds 10.476115937874594433 ETH, cannot be spent by any transaction or EIP-7702 authorization. The failure has been reported since 2015 (go-ethereum issue #248) and affects every execution client.

## Specification

Let `recover(h, v, r, s)` be the standard secp256k1 public key recovery. If `r` and `s` are in `[1, n-1]`, `v` is a valid recovery id, and `recover` yields the point at infinity, then the recovered public key is the 64 zero bytes and the recovered address is `keccak256(0x00 * 64)[12:]`.

This applies to:

1. Sender recovery for all transaction types.
2. Authority recovery for EIP-7702 authorization tuples.

The `ecrecover` precompile at address `0x01` is not modified by this EIP.

## Rationale

The change is minimal: it only affects signatures that are rejected outright today, so no previously valid transaction or block becomes invalid. The address is the natural continuation of the existing rule that the address is the last 20 bytes of the hash of the 64-byte uncompressed public key: for the identity, those 64 bytes are zero.

The alternative, keeping the rejection, leaves the funds at any such address permanently unspendable.

## Backwards Compatibility

This EIP relaxes a validity rule. A block containing such a transaction becomes valid under the new rule and invalid under the old one, so activation requires a coordinated upgrade of all execution clients at a fork.

## Test Cases

- A transfer with `chainId = 1`, `nonce = 0`, `r = x(G)`, `s = e mod n` and either recovery id must recover the sender `0x3f17f1962B36e491b30A40b2405849e597Ba5FB5`.
- The same holds for `k != 1`, with `r = x(kG)` and `s = k^-1 * e`.
- A block containing such a transaction must be accepted by an updated node and rejected by a non-updated one.

## Reference Implementation

- go-ethereum: https://github.com/ethereum/go-ethereum/pull/36564
- alloy: https://github.com/alloy-rs/alloy/pull/4716
- core-geth: https://github.com/etclabscore/core-geth/pull/724
- Reproducer, patched binary and twin block test: https://github.com/knarfy/infinity-recovery

## Security Considerations

Anyone can produce a valid signature for an address derived from the point at infinity, because the private key is public. This is inherent to `d = 0` and is not changed by this EIP. Nonce and chain id rules apply unchanged, so replay protection is unaffected.