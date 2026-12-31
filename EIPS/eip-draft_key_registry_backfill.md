---
title: Key Registry Backfill
description: Record the public keys registered through EIP-8483 in the System Registry, a fixed number per block
author: Francesco Risitano (@frisitano), Toni Wahrstätter (@nerolation), Marius van der Wijden (@MariusVanDerWijden), lightclient (@lightclient), Mikhail Kalinin (@mkalinin), Ignacio Hagopian (@jsign), Potuz (@potuz), Kevaundray Wedderburn (@kevaundray)
discussions-to: <URL>
status: Draft
type: Standards Track
category: Core
created: 2026-12-30
requires: 7928, 8037, 8038, 8394, 8483, 8588, 8591
---

## Abstract

This EIP records every public key that was registered through [EIP-8483](./eip-8483.md) in the [EIP-8591](./eip-8591.md) System Registry, where the [EIP-8394](./eip-8394.md) deposit contract looks up which keys are in use. The keys are a fixed list that ships with execution clients. It is final once the block in which [EIP-8588](./eip-8588.md) disables the registration contracts is finalized. From a fixed timestamp after that, each block records the next `BACKFILL_ENTRIES_PER_BLOCK` keys with a system call, until the list is exhausted. Deposits stay disabled until then.

## Motivation

The [EIP-8394](./eip-8394.md) deposit contract marks public keys that are in use, so that a deposit for a key that already has a validator reverts instead of becoming a top-up. This protects a depositor who does not hold the validator key, such as a staking pool, from an operator who registers the key first with different withdrawal credentials.

The contract learns keys from deposits. Validators and builders that exist when it opens obtained their keys through [EIP-8483](./eip-8483.md), so it does not know them. An operator can hand a depositor the key of such a validator, the deposit passes the check, and the consensus layer credits it to the operator's validator.

Writing all of these keys in one block is a state change of several hundred thousand storage slots that no block could otherwise contain. This EIP spreads it over many blocks, with a bounded amount of work in each.

## Specification

The key words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT", "SHOULD", "SHOULD NOT", "RECOMMENDED", "NOT RECOMMENDED", "MAY", and "OPTIONAL" in this document are to be interpreted as described in [RFC 2119](https://www.rfc-editor.org/rfc/rfc2119) and [RFC 8174](https://www.rfc-editor.org/rfc/rfc8174).

### Constants

| Name | Value | Comment |
| - | - | - |
| `BACKFILL_TIMESTAMP` | `TBD` | Timestamp from which keys are recorded, later than `PQ_REGISTRATION_DISABLE_TIMESTAMP` of [EIP-8588](./eip-8588.md) |
| `BACKFILL_ENTRIES_PER_BLOCK` | `TBD` | Maximum number of keys recorded in one block |
| `BACKFILL_ENTRIES_HASH` | `TBD` | `keccak256` of the concatenated entries of `BACKFILL_ENTRIES`, per network |
| `BACKFILL_CONTRACT_ADDRESS` | `TBD` | Address of the backfill contract |
| `BACKFILL_COUNT_SLOT` | `0` | Storage slot of the backfill contract that holds the number of keys recorded |
| `SYSTEM_REGISTRY_ADDRESS` | `TBD` | Address of the [EIP-8591](./eip-8591.md) System Registry |
| `SYSTEM_ADDRESS` | `0xfffffffffffffffffffffffffffffffffffffffe` | Address that makes system calls |
| `VALIDATOR_KEY_DOMAIN` | `keccak256("PQ validator key occupancy v1")` | Domain of validator keys, as in [EIP-8394](./eip-8394.md) |
| `BUILDER_KEY_DOMAIN` | `keccak256("PQ builder key occupancy v1")` | Domain of builder keys, as in [EIP-8394](./eip-8394.md) |

### Entry list

`BACKFILL_ENTRIES` is a list of 41-byte entries. Each entry is a role byte, `0x00` for a validator and `0x01` for a builder, followed by a 40-byte leanXMSS public key. The list is part of the network configuration of an execution client, like the genesis state, and is not part of any block.

For each network, the list is derived from the logs of the two [EIP-8483](./eip-8483.md) contracts. Each contract emits one anonymous log for every request it accepts. The list holds:

1. `0x00 ++ data[68:108]` for every log of the validator contract in which `data[68:100]` is not all zero. These are the registrations. A log in which these bytes are zero is a consolidation and carries no key.
2. `0x01 ++ data[68:108]` for every log of the builder contract.

In both logs, `data[68:108]` is the leanXMSS public key, the first 40 bytes of `pq_data`. The validator entries come first, then the builder entries, each in the order of their logs on the chain. An entry that equals an earlier one is left out. The list is empty on a network without registrations.

`BACKFILL_ENTRIES_HASH` is the `keccak256` hash of all entries, concatenated in the order of the list. It is set once the list of a network is final, and from then on the list of that network is the one with this hash. The rule above is how the list is built and how anyone can check the hash.

The contracts accept no request from the disabling block of [EIP-8588](./eip-8588.md) on, so the list is final once that block is. `BACKFILL_TIMESTAMP` MUST be later than `PQ_REGISTRATION_DISABLE_TIMESTAMP`. The list ships with client releases, which can only be built once the disabling block is finalized, so the two timestamps are at least that far apart.

### Backfill contract

The backfill contract records the entries it is given in the System Registry and counts them. It handles a call as follows, where `registry.setValue` is a call to `setValue(bytes32,bytes32)` at `SYSTEM_REGISTRY_ADDRESS`:

```python
def backfill(entries: bytes):
    require(msg.sender == SYSTEM_ADDRESS)
    require(msg.value == 0)
    require(len(entries) > 0 and len(entries) % 41 == 0)

    for offset in range(0, len(entries), 41):
        role = entries[offset]
        require(role <= 1)
        domain = VALIDATOR_KEY_DOMAIN if role == 0 else BUILDER_KEY_DOMAIN
        key = keccak256(domain ++ entries[offset + 1:offset + 41])
        registry.setValue(key, 1)  # reverts if the call fails

    count = sload(BACKFILL_CONTRACT_ADDRESS, BACKFILL_COUNT_SLOT)
    sstore(BACKFILL_CONTRACT_ADDRESS, BACKFILL_COUNT_SLOT, count + len(entries) // 41)
```

The calldata is the concatenated entries, without a selector. The contract is deployed at `BACKFILL_CONTRACT_ADDRESS` before `BACKFILL_TIMESTAMP` (see [Missing contract](#missing-contract)).

### Block processing

At the start of processing every block with a timestamp greater than or equal to `BACKFILL_TIMESTAMP`, after the other system calls made at the start of a block and before processing any transactions:

```python
def process_registry_backfill():
    count = sload(BACKFILL_CONTRACT_ADDRESS, BACKFILL_COUNT_SLOT)
    entries = BACKFILL_ENTRIES[count:count + BACKFILL_ENTRIES_PER_BLOCK]
    if len(entries) == 0:
        return

    if count == 0:
        system_call(SYSTEM_REGISTRY_ADDRESS, setAuthority(BACKFILL_CONTRACT_ADDRESS, True))

    system_call(BACKFILL_CONTRACT_ADDRESS, b''.join(entries))

    if count + len(entries) == len(BACKFILL_ENTRIES):
        system_call(SYSTEM_REGISTRY_ADDRESS, setAuthority(BACKFILL_CONTRACT_ADDRESS, False))
```

`setAuthority(address,bool)` is the call of the System Registry by which `SYSTEM_ADDRESS` grants or revokes write access. It and `setValue(bytes32,bytes32)` are encoded as [EIP-8591](./eip-8591.md) specifies. The first block grants the backfill contract write access to the registry, and the block that records the last entry revokes it.

The backfill is complete once the value at `BACKFILL_COUNT_SLOT` equals the length of `BACKFILL_ENTRIES`. No call is made after that. With an empty list it is complete from the start and no call is ever made.

The read of the count at the top is made by the execution client and is not a state access in the sense of [EIP-7928](./eip-7928.md). While the backfill runs, the slot is part of the state that the processing of a block depends on. Once a finalized block has completed the backfill, a client no longer needs to read it.

The calls and the processing of the block MUST conform to the following:

* The call to the backfill contract has `30_000_000` gas, plus `(BACKFILL_ENTRIES_PER_BLOCK + 1) × STATE_BYTES_PER_STORAGE_SET × CPSB` in the [EIP-8037](./eip-8037.md) state-gas reservoir. The calls to the registry have the gas of any other system call, which covers the one slot they write.
* Gas consumed by the calls does not count against the block's gas usage or gas limit.
* No value is transferred.
* If there is no code at the called address, or if a call fails, the block MUST be invalid.
* The calls are recorded in the [EIP-7928](./eip-7928.md) block access list with block access index `0`.

### Opening deposits

The [EIP-8394](./eip-8394.md) deposit contract starts inhibited, and only a system call can activate it. The fork that specifies this call MUST NOT have it made before the backfill is complete. The first block in which it may be made is the block that records the last entry, or any block if the list is empty.

## Rationale

### Entries per block

Recording a key writes one new storage slot. In the gas schedule of [EIP-8037](./eip-8037.md) and [EIP-8038](./eip-8038.md) that is `COLD_STORAGE_ACCESS + STORAGE_WRITE` (12,100) execution gas and `STATE_BYTES_PER_STORAGE_SET × CPSB` (97,920) state gas. These parameters come from benchmarks of state access and from a target for state growth, both described in those EIPs. With the call to the registry and the hashing, a prototype uses about 13,900 execution gas per entry, so 1,024 entries use about half of the call's gas.

`BACKFILL_ENTRIES_PER_BLOCK` is to be set from the same benchmarks, so that a block at the gas limit plus the backfill stays within the execution time and state growth that clients are tested for. The work is not paid for by any transaction, so it comes on top of the worst case of a block. It ends when the backfill is complete: 600,000 entries take 2,344 blocks at 256 entries per block and 586 blocks at 1,024.

### A list defined by the execution layer

A registered key is a key for which its holder has published a proof of possession. A validator or builder can hold a registered key that did not come through the deposit contract only if that key was registered through [EIP-8483](./eip-8483.md). Every such key appears in a log of those contracts. The execution layer cannot know which registrations the consensus layer accepts, or when it processes them, so the list takes all of them. It then depends on the execution chain alone, and it does not change after the contracts are disabled, whatever the consensus layer still has to process.

The list is therefore a superset of the registered keys in use. It also holds keys that were replaced by a later registration, keys of requests that the consensus layer ignored, and keys of requests that were still queued when the contracts were disabled. An entry too many keeps a key from being claimed through the deposit contract. Its holder has to use a new key.

A validator or builder that never registered keeps a key that the consensus layer derives for it. Such a key is in no log and not in the list. It needs no entry, because the deposit contract accepts a new key only with a proof of possession (see [Keys that were never registered](#keys-that-were-never-registered)).

### A list in the client

The keys are known before this EIP activates and never change. Shipping them with the client needs no new block field and no new validity rule for block contents. Putting the entries in the block body would add 41 bytes per key to every block of the backfill and require the same check against the same list.

For 600,000 keys the list is about 25 MB.

### A hash in the configuration, no proof in the contract

`BACKFILL_ENTRIES_HASH` fixes the list in the same place as the other constants of the fork. A client can check its list against it before the fork, and two client teams cannot ship different lists without noticing.

The contract does not check the entries against it or against a root. The execution layer takes them from its own list, so a proof would only compare that list with itself. A client with a different list writes different slots, computes a different state root and rejects the block.

### A counter in the contract

The contract counts the entries it has recorded, and the execution layer reads that count to choose the next entries. The position in the list is then part of the state. A client needs no record of when the backfill started, and a reorg needs no special handling.

### A contract between the system call and the registry

The registry writes one value per call. The backfill contract turns one system call per block into the writes for all entries of that block and derives the registry key of each entry as the deposit contract does. Its write access lasts only for the blocks of the backfill.

### Deposits open after the backfill

The registry gives a depositor a guarantee only when it holds every registered key in use. If deposits opened earlier, a key that is not yet recorded would pass the check.

## Backwards Compatibility

This EIP requires a hard fork. It changes no existing contract and no transaction behavior. The backfill takes `ceil(len(BACKFILL_ENTRIES) / BACKFILL_ENTRIES_PER_BLOCK)` blocks, starting with the first block at or after `BACKFILL_TIMESTAMP`. Deposits through the [EIP-8394](./eip-8394.md) contract open in the last of these blocks at the earliest.

## Security Considerations

### Correctness of the entry list

A registered key that is missing from the list is not protected: a deposit for it passes the check although a validator already uses it. A key that is in the list by mistake can never be used for a new validator. `BACKFILL_ENTRIES_HASH` pins the list, but no block and no state commits to it, and the state transition does not check it. Anyone can rebuild the list from the receipts of the execution chain and compare its hash, and this should be done independently before the value is set.

### Registrations after the list is fixed

The list is complete because [EIP-8588](./eip-8588.md) disables the registration contracts before it is built. Requests that were queued at that point are in the list already. A fork that lets these contracts accept new requests again has to make sure that the registry holds the keys of those requests before a deposit for them can pass. Otherwise a validator can obtain a key that the registry does not hold. This EIP does not specify how.

### Keys that no validator uses

A key enters the list only with a proof of possession signed by its holder, so nobody can block a key whose holder never published one. Anyone can add keys of their own by sending registrations, and pays the gas of each, including the verification of its proof of possession. This makes the list and the backfill longer, and adds one storage slot per key to the registry.

A request that was still queued when the contracts were disabled never reaches the consensus layer, but its key is in the list. That key cannot be used for a deposit afterwards. A validator in this position needs a new key to deposit again.

The deposit contract accepts a top-up for any key that the registry holds. For a key in the list that no validator uses, it therefore accepts a top-up that the consensus layer cannot credit. [EIP-8394](./eip-8394.md) has to define what happens to such a top-up.

### Keys that were never registered

A validator or builder without a registration holds a key that the consensus layer derives for it, and that key is not in the registry. This is safe only if nobody, including the owner, can produce a proof of possession for such a key. If the owner could, the attack described in the Motivation would work with that key. This EIP relies on the consensus layer to derive these keys accordingly.

### Write access to the registry

All writers of the registry share one set of values, so a writer can change any key. The backfill contract accepts calls only from `SYSTEM_ADDRESS`, and its write access is revoked in the block that completes the backfill.

### Missing contract

If the list is not empty and there is no code at `BACKFILL_CONTRACT_ADDRESS` or at `SYSTEM_REGISTRY_ADDRESS` at `BACKFILL_TIMESTAMP`, every block from then on is invalid. This EIP should not be activated before both are deployed.

### Unmetered work

Each block of the backfill writes up to `BACKFILL_ENTRIES_PER_BLOCK + 2` storage slots outside the block gas limit and adds up to `BACKFILL_ENTRIES_PER_BLOCK + 4` items to the block access list. `BACKFILL_ENTRIES_PER_BLOCK` needs to be small enough for both: the items have to fit the `BAL_SYSTEM_ITEMS` allowance of [EIP-8483](./eip-8483.md) together with those of the other system contracts. It also has to fit the gas of the call, since a call that runs out of gas makes the block invalid. At about 13,900 execution gas per entry, `30_000_000` gas is enough for about 2,100 entries.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
