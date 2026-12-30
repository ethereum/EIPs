---
eip: 8591
title: System Registry
description: A system-administered registry of 32-byte values with explicit writer grants
author: Francesco Risitano (@frisitano)
status: Draft
type: Standards Track
category: Core
created: 2026-12-24
---

## Abstract

The System Registry maps 32-byte keys to 32-byte values. Anyone can read it. The system caller grants write access to designated system contracts, such as a validator deposit contract.

This working draft awaits an EIP number, a discussion link, and deployment parameters.

## Motivation

System contracts can keep shared state in the registry across runtime upgrades. [EIP-8394](./eip-8394.md) uses it to preserve validator and builder occupancy when replacing the deposit contract.

## Specification

### Interface

The Solidity interface shows the three entry points. The calldata rules below
define the exact dispatch and validation in the pinned GEAS runtime.

```solidity
interface ISystemRegistry {
    function getValue(bytes32 key) external view returns (bytes32 value);
    function setValue(bytes32 key, bytes32 value) external;
    function setAuthority(address writer, bool enabled) external;
}
```

Calls follow the static Solidity ABI.

| Signature | Selector | Calldata bytes | Output | Description |
| --- | --- | --- | --- | --- |
| `getValue(bytes32)` | `0x69843940` | 36 | One word | Read a value |
| `setValue(bytes32,bytes32)` | `0x15459db9` | 68 | Empty | Write a value as an authorized caller |
| `setAuthority(address,bool)` | `0xb5f0d35c` | 68 | Empty | Grant or revoke write access as the system caller |

Require zero value and an exact selector and length. For `setAuthority`, require a zero-extended address and a boolean word of zero or one. Interface and permission failures revert with empty data. Calls emit no logs.

### Storage and access

| Constant | Value | Purpose |
| --- | --- | --- |
| `VALUE_DOMAIN` | 32 zero bytes | Value slot suffix |
| `AUTHORITY_DOMAIN` | 31 zero bytes followed by `0x01` | Writer authority slot suffix |
| `SYSTEM_ADDRESS` | `0xfffffffffffffffffffffffffffffffffffffffe` | [EIP-7002](./eip-7002.md) system caller |

The following Solidity fragment shows storage and authorization after the
Interface section's calldata checks. The pinned GEAS runtime defines the
executable dispatch and validation. Both mappings hash two complete words.

```solidity
// First two storage declarations in the illustrative layout.
mapping(bytes32 => bytes32) internal values;       // slot 0
mapping(address => uint256) internal writeAccess;   // slot 1, word 0 or 1
address constant SYSTEM_ADDRESS = 0xffffFFFfFFffffffffffffffFfFFFfffFFFfFFfE;

function valueSlot(bytes32 key) internal pure returns (bytes32) {
    uint256 domain;
    assembly { domain := values.slot }
    return keccak256(abi.encode(key, domain));
}

function authoritySlot(address writer) internal pure returns (bytes32) {
    uint256 domain;
    assembly { domain := writeAccess.slot }
    return keccak256(abi.encode(writer, domain));
}

function readValue(bytes32 key) internal view returns (bytes32 value) {
    bytes32 slot = valueSlot(key);
    assembly {
        value := sload(slot)
    }
}

function writeValue(bytes32 key, bytes32 value) internal {
    bytes32 grantSlot = authoritySlot(msg.sender);
    bytes32 slot = valueSlot(key);
    assembly {
        if iszero(eq(sload(grantSlot), 1)) { revert(0, 0) }
        sstore(slot, value)
    }
}

function writeAuthority(address writer, bool enabled) internal {
    if (msg.sender != SYSTEM_ADDRESS) {
        assembly { revert(0, 0) }
    }
    bytes32 slot = authoritySlot(writer);
    uint256 grant = enabled ? 1 : 0;
    assembly {
        sstore(slot, grant)
    }
}
```

`abi.encode` zero-extends the writer address to 32 bytes. Each slot is
`keccak256(key32 || domain32)`, where `key32` is the application key or
the zero-extended writer address. Only an authority word equal to one
permits a value write.

The 32-byte suffixes retain the accepted fixture's two-word EVM hash input. The consensus layer uses domains for a different encoding. Shortening these suffixes would change existing slot addresses and require a migration. [Consensus domain computation](https://github.com/ethereum/consensus-specs/blob/b0ed6f5e2ab2394043b97d2c45f70fc1d4f79dc5/specs/phase0/beacon-chain.md#compute_domain).

### Writer Permission Management

Only `SYSTEM_ADDRESS` can call `setAuthority(address,bool)`. Calling
`setAuthority(writer, true)` lets that address use `setValue` on any
key. Calling `setAuthority(writer, false)` revokes that permission.
Neither call changes existing registry values.

To replace a writer, revoke the old address's permission and grant the
new address permission. The system caller can revoke its own write
permission and still administer grants.

### Fork transition

At the Izar fork, predeploy the System Registry with an initial writer
grant for `SYSTEM_ADDRESS`.

## Rationale

Explicit immediate-caller permissions let multiple protocol contracts share persistent state and let the fork revoke a retired writer. Domain-separated derivation inputs distinguish value entries from authority entries. The functional map model assumes distinct derived slots for the entries in use. It makes no claim of injectivity across all possible inputs.

## Backwards Compatibility

The fork must specify the deployment address and account prestate and establish the grants required by consumers. Replacing a consumer does not require reinstalling this registry.

## Test Cases

Exercise zero and maximum keys, unrestricted reads, exact dispatch and length checks, nonzero value, and invalid address and boolean words. Cover independent keys, multiple writers, same-value writes, clear-to-zero, revocation and regrant, system self-revocation, and static calls to each setter. Check that successful calls change only the selected entry and failed calls roll back. Test grant transfer with a consumer, populated pre-state installation, and identical storage roots for the same key set. Verify that the first block's BAL has no entries solely from the allocation.

## Reference Implementation

[sys-asm PR #67](https://github.com/ethereum/sys-asm/pull/67) provides
the 191-byte registry runtime and the constructor that seeds the system
writer grant. The reference revision is
[`bfc4d0fa`](https://github.com/ethereum/sys-asm/pull/67/commits/bfc4d0fad901027ef829bdcd86a3a2c6a1305571).
Source and bytecode are under `src/registry/` and `bytecode/registry/`.

## Security Considerations

A grant trusts every reachable call path of the writer with all registry values. Applications must coordinate their keys and grant only the reviewed code required for the approved operation. Authority follows the immediate caller's address, so code changes at that address require renewed review of its write paths.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
