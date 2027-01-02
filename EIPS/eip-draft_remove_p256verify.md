---
title: Remove P256VERIFY Precompile
description: Remove the secp256r1 signature verification precompile at address 0x100
author: Nicolas Consigny (@nconsigny)
discussions-to: <URL>
status: Draft
type: Standards Track
category: Core
created: 2026-12-04
requires: 2929, 7951
---

## Abstract

This EIP removes `P256VERIFY`, the precompile at address `0x100` introduced by [EIP-7951](./eip-7951.md), which performs ECDSA signature verification over the secp256r1 curve with a gas cost of `6900` gas.

## Motivation

The security assumptions under which `P256VERIFY` was adopted in [EIP-7951](./eip-7951.md) no longer hold for secp256r1. This EIP removes protocol-level support for the curve. Supporting details will be published separately. (TBD)

## Specification

The key words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT", "SHOULD", "SHOULD NOT", "RECOMMENDED", "NOT RECOMMENDED", "MAY", and "OPTIONAL" in this document are to be interpreted as described in [RFC 2119](https://www.rfc-editor.org/rfc/rfc2119) and [RFC 8174](https://www.rfc-editor.org/rfc/rfc8174).

We remove `P256VERIFY`, the precompile at the address `0x100` which performs ECDSA signature verification over the secp256r1 curve with a gas cost of `6900` gas.

Starting from and including the first block in which this EIP is active:

1. `0x100` MUST NOT be treated as a precompiled contract. Calls and transactions that target it MUST be processed under the rules that apply to any other account.
2. `0x100` MUST NOT be part of the set of precompiles used to initialize `accessed_addresses` under [EIP-2929](./eip-2929.md).
3. Activation MUST NOT modify the balance, nonce, code or storage of the account at `0x100`.
4. Later changes to Ethereum mainnet MUST NOT place a precompiled contract, a system contract or any other code at `0x100`.

On Ethereum mainnet the account at `0x100` has no code, so a call to it succeeds and returns empty data.

## Rationale

A call to an account without code returns the result `P256VERIFY` returns today for an invalid signature. Callers that handle invalid signatures correctly need no new case.

## Backwards Compatibility

This EIP requires a hard fork. From activation, contracts that rely on `P256VERIFY` reject every secp256r1 signature or revert, unless they fall back to an EVM implementation.

Accounts that authenticate with secp256r1 need to change their authentication before activation. Contract accounts do so through their own signer rotation or upgrade mechanism. For an EOA delegated to wallet code under [EIP-7702](./eip-7702.md), [EIP-7851](./eip-7851.md) and [EIP-8298](./eip-8298.md) propose ways to change the code it runs while keeping its address.

## Test Cases

For every entry of the EIP-7951 [test vectors](../assets/eip-7951/test-vectors.json), a call to `0x100` from activation succeeds and returns no data, whatever output the entry expects.

## Security Considerations

Removal cannot make a forged signature pass: the result of a call to `0x100` from activation is the result of an invalid signature today.

An account whose only signer depends on the precompile, and which cannot change its code or signer, loses access to its assets at activation.

Deployed contracts will keep calling `0x100` and read a non-zero return value as a valid signature. This is why the address is never reused.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
