---
title: Raise Maximum Effective Balance to 8192 ETH
description: Let compounding validators opt in to a maximum effective balance of up to 8,192 ETH
author: Francesco D'Amato (@fradamt), Justin Traglia (@jtraglia)
discussions-to: https://ethereum-magicians.org/t/TODO
status: Draft
type: Standards Track
category: Core
created: 2026-12-15
requires: 7251
---

## Abstract

This EIP raises the maximum effective balance of a compounding validator from 2,048 ETH to 8,192 ETH. The increase is opt-in. A validator keeps the current maximum of 2,048 ETH unless its owner chooses a higher one.

## Motivation

Many costs of the consensus layer scale with the number of validators rather than with the amount staked. [EIP-7251](./eip-7251.md) raised the maximum effective balance to 2,048 ETH, allowing the same stake to be held by fewer validators. Raising it to 8,192 ETH allows even greater consolidation.

## Specification

### Constants

| Name | Value |
| - | - |
| `MAX_EFFECTIVE_BALANCE_EIPXXXX` | `Gwei(2**13 * 10**9)` (= 8,192,000,000,000) |

### Consensus layer

A compounding validator's maximum effective balance defaults to `MAX_EFFECTIVE_BALANCE_ELECTRA`, and its owner can raise it to any value up to `MAX_EFFECTIVE_BALANCE_EIPXXXX`. Balance above that maximum is still withdrawn by the sweep. `MAX_EFFECTIVE_BALANCE_EIPXXXX` also replaces `MAX_EFFECTIVE_BALANCE_ELECTRA` wherever validators are sampled by effective balance.

## Rationale

### Opt-in

For a compounding validator, the maximum effective balance is also the threshold above which its balance is swept. Raising it for every compounding validator would stop the sweep for those above 2,048 ETH. Making the increase opt-in leaves every validator that does not choose it unchanged.

### 8,192 ETH

Post-quantum signatures are much larger than BLS signatures and cannot be aggregated natively, which makes each attestation more expensive to propagate. Raising the maximum to 8,192 ETH lets stake consolidate into fewer validators, so fewer attestations need to be propagated.

## Backwards Compatibility

This EIP changes consensus rules and requires a hard fork. Validators that do not opt in are unaffected.

## Security Considerations

Larger validators mean that fewer validators attest in each slot, so the share of stake an adversary holds in a slot's committees varies more. The effect grows with the amount of stake that consolidates above 2,048 ETH.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
