---
eip: 8598
title: Key Registry Backfill
description: Record the registered public keys of existing validators and builders in the System Registry, a fixed number per block
author: Francesco Risitano (@frisitano), Toni Wahrstätter (@nerolation), Marius van der Wijden (@MariusVanDerWijden), lightclient (@lightclient), Mikhail Kalinin (@mkalinin), Ignacio Hagopian (@jsign), Potuz (@potuz), Kevaundray Wedderburn (@kevaundray), Francesco D'Amato (@fradamt)
discussions-to: <URL>
status: Draft
type: Standards Track
category: Core
created: 2026-12-30
requires: 7928, 8037, 8038, 8394, 8483, 8530, 8591
---

## Abstract

The upgrade that activates [EIP-8530](./eip-8530.md) assigns to validators and builders the public keys they registered through [EIP-8483](./eip-8483.md). This EIP records these keys in the [EIP-8591](./eip-8591.md) System Registry, where the [EIP-8394](./eip-8394.md) deposit contract looks up which keys are in use. The keys are a fixed list that ships with execution clients. It is final once that upgrade is finalized. From a fixed timestamp after that, each block records the next `BACKFILL_ENTRIES_PER_BLOCK` keys with a system call, until the list is exhausted. Deposits stay disabled until then.

## Motivation

The [EIP-8394](./eip-8394.md) deposit contract marks public keys that are in use, so that a deposit for a key that already has a validator reverts instead of becoming a top-up. This protects a depositor who does not hold the validator key, such as a staking pool, from an operator who registers the key first with different withdrawal credentials.

The contract learns keys from deposits. Validators and builders that exist when it opens obtained their keys through [EIP-8483](./eip-8483.md), so it does not know them. An operator can hand a depositor the key of such a validator, the deposit passes the check, and the consensus layer credits it to the operator's validator.

Writing all of these keys in one block is a state change of several hundred thousand storage slots that no block could otherwise contain. This EIP spreads it over many blocks, with a bounded amount of work in each.

## Specification

The key words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT", "SHOULD", "SHOULD NOT", "RECOMMENDED", "NOT RECOMMENDED", "MAY", and "OPTIONAL" in this document are to be interpreted as described in [RFC 2119](https://www.rfc-editor.org/rfc/rfc2119) and [RFC 8174](https://www.rfc-editor.org/rfc/rfc8174).

### Constants

| Name | Value | Comment |
| - | - | - |
| `BACKFILL_TIMESTAMP` | `TBD` | Timestamp from which keys are recorded, after the upgrade that activates [EIP-8530](./eip-8530.md) is finalized |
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

For each network, the list is derived from the beacon state. The upgrade is the consensus-layer upgrade that activates [EIP-8530](./eip-8530.md). It gives every validator and builder a leanXMSS public key: the key of an [EIP-8483](./eip-8483.md) registration if it has an eligible one, and otherwise a key derived from its BLS public key. The list holds:

1. `0x00 ++ pubkey` for every validator to which the upgrade assigned the key of a registration, in order of validator index.
2. `0x01 ++ pubkey` for every builder to which the upgrade assigned the key of a registration, in order of builder index.

A validator or builder with a derived key has no entry. The validator entries come first, then the builder entries. An entry that equals an earlier one is left out. The list is empty on a network on which the upgrade assigned no registered key.

The list is computed from two beacon states of the finalized chain: `pre`, the state at the last slot before the epoch of the upgrade, and `post`, the state at the first slot of that epoch. In `pre` the public keys are BLS public keys, in `post` they are the 40-byte leanXMSS public keys. A derived key is the first 40 bytes of the BLS public key, so a key that differs from those bytes is the key of a registration:

```python
def backfill_entries(pre: BeaconState, post: BeaconState) -> list[bytes]:
    entries = []
    for role, old, new in ((b'\x00', pre.validators, post.validators),
                           (b'\x01', pre.builders, post.builders)):
        for index in range(len(new)):
            # One that is not in `pre` was created at the upgrade and holds a derived key.
            if index < len(old) and new[index].pubkey != old[index].pubkey[:40]:
                entry = role + new[index].pubkey
                if entry not in entries:
                    entries.append(entry)
    return entries
```

The file that a client ships is the concatenation of these entries.

The upgrade is the only point at which a registration takes effect, so the list is final once the upgrade is finalized. `BACKFILL_TIMESTAMP` MUST be later than that. The list ships with client releases, which can only be built afterwards.

`BACKFILL_ENTRIES_HASH` is the `keccak256` hash of all entries, concatenated in the order of the list. It is set once the list of a network is final, and from then on the list of that network is the one with this hash. The rule above is how the list is built and how anyone can check the hash.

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

### Only the keys in use

A registered key is a key for which its holder has published a proof of possession. After the upgrade, a validator or builder holds a registered key that did not come through the deposit contract only if the upgrade assigned it. A registration that is not eligible at the upgrade never takes effect, because the consensus layer processes no registration afterwards. The keys the upgrade assigned are therefore all the registry needs, and every entry belongs to a validator or builder.

The list could instead hold every key that was ever sent to the registration contracts, which can be read from the execution chain alone. That list would also contain keys that were replaced by a later registration and keys of requests that never took effect. Such a key would be marked as in use without a validator behind it: its holder could not deposit with it, and a top-up for it would be accepted although the consensus layer has nothing to credit. Anyone could also lengthen that list, and with it the backfill, by sending registrations.

A validator or builder that never registered holds a derived key and has no entry. It needs none, because the deposit contract accepts a new key only with a proof of possession (see [Keys that were never registered](#keys-that-were-never-registered)).

### Two states

After the upgrade a registered key and a derived key cannot be told apart from the new state alone, because it no longer holds the BLS public keys. The state before the upgrade supplies them. Comparing the two states reads the outcome of the upgrade and does not repeat its rules for which registration is eligible.

A list of every key in the new state, derived ones included, would need one state and no comparison. It would have an entry for every validator that ever existed, which makes the list and the backfill several times longer.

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

A registered key that is missing from the list is not protected: a deposit for it passes the check although a validator already uses it. A key that is in the list by mistake can never be used for a new validator. `BACKFILL_ENTRIES_HASH` pins the list, but no block and no state commits to it, and the state transition does not check it. Anyone can rebuild the list from the two beacon states and compare its hash, and this should be done independently before the value is set. Running the upgrade of the consensus specification on the state before it is a second way to obtain `post`, and the two should agree. Beacon nodes prune old states, so the two states have to be kept when the upgrade happens.

### Keys assigned after the upgrade

The list is complete because no registration takes effect after the upgrade. A fork that lets a validator or builder obtain a registered key later, other than through the deposit contract, has to make sure that the registry holds that key before a deposit for it can pass. This EIP does not specify how.

### Finality of the upgrade

Before the upgrade is finalized, two branches can assign different keys, so a list built earlier can be wrong. The list MUST be taken from the finalized chain.

### Exited validators

The key of a validator or builder that exits stays in the registry. It cannot be used for a new deposit.

### Keys that were never registered

A validator or builder without an eligible registration holds a key that the upgrade derives from its BLS public key, and that key is not in the registry. This is safe only if nobody, including the owner, can produce a proof of possession for such a key. If the owner could, the attack described in the Motivation would work with that key. This EIP relies on the consensus layer to derive these keys accordingly.

### Write access to the registry

All writers of the registry share one set of values, so a writer can change any key. The backfill contract accepts calls only from `SYSTEM_ADDRESS`, and its write access is revoked in the block that completes the backfill.

### Missing contract

If the list is not empty and there is no code at `BACKFILL_CONTRACT_ADDRESS` or at `SYSTEM_REGISTRY_ADDRESS` at `BACKFILL_TIMESTAMP`, every block from then on is invalid. This EIP should not be activated before both are deployed.

### Unmetered work

Each block of the backfill writes up to `BACKFILL_ENTRIES_PER_BLOCK + 2` storage slots outside the block gas limit and adds up to `BACKFILL_ENTRIES_PER_BLOCK + 4` items to the block access list. `BACKFILL_ENTRIES_PER_BLOCK` needs to be small enough for both: the items have to fit the `BAL_SYSTEM_ITEMS` allowance of [EIP-8483](./eip-8483.md) together with those of the other system contracts. It also has to fit the gas of the call, since a call that runs out of gas makes the block invalid. At about 13,900 execution gas per entry, `30_000_000` gas is enough for about 2,100 entries.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
