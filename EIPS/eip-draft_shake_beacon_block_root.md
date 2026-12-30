---
title: SHAKE Beacon Block Root in the EVM
description: Expose SHAKE256/320 beacon chain roots in the EVM
author: Tomislav Glavaš (@tomoglava)
discussions-to: https://ethereum-magicians.org/t/shake-beacon-block-root-in-the-evm/31036
status: Draft
type: Standards Track
category: Core
created: 2026-12-28
requires: 1559, 4788, 7688, 7997, 8526
---

## Abstract

Commit to the SHAKE256/320 hash tree root of each beacon chain block in the corresponding execution payload header. Store each of these roots in a smart contract.

This EIP extends [EIP-4788](./eip-4788.md) to the 40-byte roots of [EIP-8526](./eip-8526.md). The contract stays empty until the beacon chain uses SHAKE256/320 for its blocks and its state. From then on, it receives the roots instead of the beacon roots contract of EIP-4788. Because this is defined in advance, a contract that verifies beacon chain data can support both hash functions from the day it is deployed.

## Motivation

Roots of the beacon chain blocks are cryptographic accumulators that allow proofs of arbitrary consensus state. Exposing these roots inside the EVM allows for trust-minimized access to the consensus layer. This functionality supports a wide variety of use cases that improve trust assumptions of staking pools, restaking constructions, smart contract bridges, MEV mitigations and more.

[EIP-7688](./eip-7688.md) keeps generalized indices stable across forks, but a new hash function still breaks all verifiers. If the beacon chain moves to the SHAKE256/320 roots of EIP-8526, SHA-256 proofs no longer match new blocks. The beacon roots contract cannot hold the new roots either, because it stores 32 bytes per root.

If the place of the new roots is only defined in the fork that introduces them, every verifier deployed earlier has to be changed for that fork. A verifier that nobody can change stops working, and funds that depend on its proofs can get stuck. To avoid this, contracts have to give someone the power to replace their code. Whoever holds this power can be hacked, bribed or legally forced, and can change much more than the proof check. As of December 2026, the author knows of seven live protocols on Ethereum mainnet that verify validator data through the beacon roots contract. In each of them, someone can replace the verification code.

If the place and the format are defined early, a verifier can support both hash functions from the start and follow the change without an upgrade.

## Specification

The key words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT", "SHOULD", "SHOULD NOT", "RECOMMENDED", "NOT RECOMMENDED", "MAY", and "OPTIONAL" in this document are to be interpreted as described in [RFC 2119](https://www.rfc-editor.org/rfc/rfc2119) and [RFC 8174](https://www.rfc-editor.org/rfc/rfc8174).

| constants                    | value                                        |
|---                           |---                                           |
| `HISTORY_BUFFER_LENGTH`      | `8191`                                       |
| `SYSTEM_ADDRESS`             | `0xfffffffffffffffffffffffffffffffffffffffe` |
| `BEACON_ROOTS_ADDRESS`       | `0x000F3df6D732807Ef1319fB7B8bB8522d0Beac02` |
| `SHAKE_BEACON_ROOTS_ADDRESS` | `TBD`                                        |

### Background

The high-level idea is that each execution block contains the parent beacon block's root. Even in the event of missed slots since the previous block root does not change, we only need a constant amount of space to represent this "oracle" in each execution block. To improve the usability of this oracle, a small history of block roots are stored in the contract.

To bound the amount of storage this construction consumes, a ring buffer is used that mirrors a block root accumulator on the consensus layer.

### SHAKE fork

The SHAKE fork takes the place of `FORK_TIMESTAMP` in EIP-4788. It is the first fork from which the consensus layer merkleizes both [`BeaconBlock`](https://github.com/ethereum/consensus-specs/blob/127fed65c87db1f03456b73d93f0681a3f8783ca/specs/phase0/beacon-chain.md#beaconblock) and [`BeaconState`](https://github.com/ethereum/consensus-specs/blob/127fed65c87db1f03456b73d93f0681a3f8783ca/specs/phase0/beacon-chain.md#beaconstate) with `Hasher.shake256_320` of EIP-8526, so that a proof from the block root into the state needs only one hash function. This EIP does not schedule that fork. Clients MUST NOT call `SHAKE_BEACON_ROOTS_ADDRESS` as `SYSTEM_ADDRESS` before it.

### Block structure and validity

Beginning at the SHAKE fork, execution clients **MUST** accept the new roots in the header field `parent_beacon_block_root`. This root consumes 40 bytes and is exactly the [hash tree root](./eip-8526.md#merkleization) of the parent beacon block for the given execution block. In the first block of the SHAKE fork, the parent beacon block can still have a SHA-256 root. The field then has 32 bytes as in EIP-4788.

Validity of the parent beacon block root is guaranteed from the consensus layer, much like how withdrawals are handled. When verifying a block, execution clients **MUST** ensure the root value in the block header matches the one provided by the consensus client. For a genesis block with no existing parent beacon block root the 40 zero bytes are used as a root placeholder.

#### SHAKE beacon roots contract

The SHAKE beacon roots contract has two operations: `get` and `set`. The input itself is not used to determine which function to execute, for that the result of `caller` is used. If `caller` is equal to `SYSTEM_ADDRESS` then the operation to perform is `set`. Otherwise, `get`.

##### `get`

* Callers provide the `timestamp` they are querying encoded as 32 bytes in big-endian format.
* If the input is not exactly 32 bytes, the contract MUST revert.
* If the input is equal to 0, the contract MUST revert.
* Given `timestamp`, the contract computes the storage index in which the timestamp is stored by computing the modulo `timestamp % HISTORY_BUFFER_LENGTH` and reads the value. The last 8 bytes of the value are the stored timestamp, and its first 8 bytes are the last 8 bytes of the root.
* If the `timestamp` does not match, the contract MUST revert.
* Finally, the beacon root associated with the timestamp is returned to the user. Its first 32 bytes are stored at `timestamp % HISTORY_BUFFER_LENGTH + HISTORY_BUFFER_LENGTH`.

##### `set`

* Caller provides the parent beacon block root as calldata to the contract.
* If the input is not exactly 40 bytes, the contract MUST revert.
* Set the storage value at `header.timestamp % HISTORY_BUFFER_LENGTH` to be `calldata[32:40]`, followed by 16 zero bytes and `header.timestamp` encoded as 8 bytes in big-endian format
* Set the storage value at `header.timestamp % HISTORY_BUFFER_LENGTH + HISTORY_BUFFER_LENGTH` to be `calldata[0:32]`

##### Pseudocode

```python
if evm.caller == SYSTEM_ADDRESS:
    set()
else:
    get()

def get():
    if len(evm.calldata) != 32:
        evm.revert()

    if to_uint256_be(evm.calldata) == 0:
        evm.revert()

    timestamp_idx = to_uint256_be(evm.calldata) % HISTORY_BUFFER_LENGTH
    entry = storage.get(timestamp_idx)
    timestamp = b"\x00" * 24 + entry[24:32]

    if timestamp != evm.calldata:
        evm.revert()

    root_idx = timestamp_idx + HISTORY_BUFFER_LENGTH
    root = storage.get(root_idx) + entry[0:8]

    evm.return(root)

def set():
    if len(evm.calldata) != 40:
        evm.revert()

    timestamp_idx = to_uint256_be(evm.timestamp) % HISTORY_BUFFER_LENGTH
    root_idx = timestamp_idx + HISTORY_BUFFER_LENGTH

    entry = evm.calldata[32:40] + b"\x00" * 16 + evm.timestamp[24:32]
    storage.set(timestamp_idx, entry)
    storage.set(root_idx, evm.calldata[0:32])
```

##### Bytecode

The exact contract bytecode is shared below.

```asm
caller
push20 0xfffffffffffffffffffffffffffffffffffffffe
eq
push1 0x5b
jumpi

push1 0x20
calldatasize
eq
push1 0x24
jumpi

push0
push0
revert

jumpdest
push0
calldataload
dup1
iszero
push1 0x57
jumpi

push3 0x001fff
dup2
mod
swap1
dup2
sload
dup1
push1 0x20
mstore
push8 0xffffffffffffffff
and
eq
push1 0x4a
jumpi

push0
push0
revert

jumpdest
push3 0x001fff
add
sload
push0
mstore
push1 0x28
push0
return

jumpdest
push0
push0
revert

jumpdest
push1 0x28
calldatasize
eq
push1 0x66
jumpi

push0
push0
revert

jumpdest
push3 0x001fff
timestamp
mod
timestamp
push1 0x20
calldataload
or
dup2
sstore
push0
calldataload
swap1
push3 0x001fff
add
sstore
stop
```

These are the instructions of the beacon roots contract in the same order, with 17 additional ones: eight for the last 8 bytes of the root and nine for the length check in `set`. The return size and three jump targets are adjusted.

#### Deployment

The SHAKE beacon roots contract is deployed like any other smart contract, through the `CREATE2` factory of [EIP-7997](./eip-7997.md) with a salt and this init code:

```
0x607e8060095f395ff33373fffffffffffffffffffffffffffffffffffffffe14605b57602036146024575f5ffd5b5f35801560575762001fff81069081548060205267ffffffffffffffff1614604a575f5ffd5b62001fff01545f5260285ff35b5f5ffd5b602836146066575f5ffd5b62001fff4206426020351781555f359062001fff015500
```

Note, the init code has a simple constructor prefixing the desired runtime code. The salt and `SHAKE_BEACON_ROOTS_ADDRESS` will be set once the code is final. The contract MUST be deployed before the SHAKE fork. Otherwise, the system call fails silently and no roots are stored.

### Block processing

At the start of processing any execution block from the SHAKE fork on (i.e. before processing any transactions), call `SHAKE_BEACON_ROOTS_ADDRESS` as `SYSTEM_ADDRESS` with the 40-byte input of `header.parent_beacon_block_root`, the same gas limit as for `BEACON_ROOTS_ADDRESS`, and `0` value. This will trigger the `set()` routine of the SHAKE beacon roots contract. This is a system operation and therefore:

* the call MUST execute to completion
* the call does not count against the block's gas limit
* the call does not follow the [EIP-1559](./eip-1559.md) burn semantics - no value should be transferred as part of the call
* if no code exists at `SHAKE_BEACON_ROOTS_ADDRESS`, the call MUST fail silently

This call replaces the call to `BEACON_ROOTS_ADDRESS`, and clients MUST NOT make both calls in the same block. If `header.parent_beacon_block_root` still has 32 bytes, clients MUST call `BEACON_ROOTS_ADDRESS` as specified in EIP-4788 instead.

Clients MAY decide to omit an explicit EVM call and directly set the storage values. Note: While this is a valid optimization for Ethereum mainnet, it could be problematic on non-mainnet situations in case a different contract is used.

If the SHAKE fork is active in a genesis block, the genesis header's `parent_beacon_block_root` MUST be `0x0` and no system transaction may occur.

### Layout of the proven data

The data below every root in the SHAKE beacon roots contract follows the rules of [EIP-7688](./eip-7688.md) for changes between forks, starting with the fork that includes this EIP and also when the hash function changes. This covers [`BeaconBlockHeader`](https://github.com/ethereum/consensus-specs/blob/127fed65c87db1f03456b73d93f0681a3f8783ca/specs/phase0/beacon-chain.md#beaconblockheader), `BeaconBlockBody`, `BeaconState` and all types inside them, including `Validator`. A fork:

* MAY add fields at indices that were never assigned
* MAY remove fields, which leaves their indices unused
* MUST NOT move a field to a different index
* MUST NOT use an assigned index for different data, even if the field was removed or the new data has the same size

If a fork breaks these rules, clients MUST NOT write its roots or the roots of later forks to `SHAKE_BEACON_ROOTS_ADDRESS`. Such a fork needs a new contract.

Packed lists such as `balances` get new generalized indices, because a 40-byte chunk holds five `uint64` values instead of four. This follows from EIP-8526 and does not break the rules.

## Rationale

### Why not repurpose the beacon roots contract?

The beacon roots contract could be repurposed to provide the 40-byte roots if a hard fork replaced its code. To minimize code change, avoid breaking changes to smart contracts, and simplify deployment to mainnet, this EIP suggests leaving the beacon roots contract alone and adding new functionality with the desired semantics.

Replacing the code of a live contract would also set a precedent. With a separate contract, the address tells a verifier which hash function a root uses.

### Beacon block root instead of state root

Block roots are preferred over state roots so there is a constant amount of work to do with each new execution block. Otherwise, skipped slots would require a linear amount of work with each new payload. While skipped slots are quite rare on mainnet, it is best to not add additional load under what would already be nonfavorable conditions.

Use of block root over state root does mean proofs will require a few additional nodes but this cost is negligible (and could be amortized across all consumers, e.g. with a singleton state root contract that caches the proof per slot).

### Why two ring buffers?

The first ring buffer only tracks `HISTORY_BUFFER_LENGTH` worth of roots and so for all possible timestamp values would consume a constant amount of storage. However, this design opens the contract to an attack where a skipped slot that has the same value modulo the ring buffer length would return an old root value, rather than the most recent one.

To nullify this attack while retaining a fixed memory footprint, this EIP keeps track of the pair of data `(parent_beacon_block_root, timestamp)` for each index into the ring buffer and verifies the timestamp matches the one originally used to write the root data when being read. Given the fixed size of storage slots (only 32 bytes), the requirement to store a pair of values necessitates two ring buffers, rather than just one.

A 40-byte root does not fit into one slot. The timestamp only needs 8 bytes of its slot, so the last 8 bytes of the root are stored there too.

### Size of ring buffers

The ring buffer data structures are sized to hold 8191 roots from the consensus layer. Using a prime number as the ring buffer size ensures that no value is overwritten until the entire ring buffer has been saturated and thereafter, each value will be updated once per iteration. This also means that even if the slot times were to change, we would continue to use at most 8191 storage slots per ring buffer.

Given the current mainnet values, 8191 roots provides about a day of coverage. This gives users plenty of time to make a transaction with a verification against a specific root and get the transaction included on-chain.

### Length check in `set`

The beacon roots contract does not check the input of `set`, because only `SYSTEM_ADDRESS` can call it and a root always has 32 bytes. From the SHAKE fork on, `parent_beacon_block_root` can have 32 or 40 bytes. If a client passed a 32-byte root by mistake, `get` would return it with 40 bytes, and verifiers would take it as a SHAKE256/320 root. With the check, `get` reverts for this block.

### Definition before use

An immutable verifier can only use an address that is known when it is deployed. This EIP is therefore meant for a fork before the SHAKE fork, although clients have nothing to implement until then. [EIP-8163](./eip-8163.md) is a similar case, because it only reserves an opcode. The date of the SHAKE fork does not have to be known, because each block has its root in exactly one of the two contracts and a verifier can ask both.

### No further writes to the beacon roots contract

Keeping both kinds of roots would force clients to maintain two hash trees of the beacon state, which is expensive. Without further writes, calls for new blocks revert, which is a clear signal.

### Rules for the layout

If a fork gives the index of a field to different data, a proof can be valid and still prove the wrong thing. For example, if the index of the withdrawal address went to a field that validators choose freely, an attacker could convince a contract that it receives the withdrawals of the attacker's validator.

EIP-7688 already contains most of these rules. However, it allows `Validator` to be restructured together with a new hash function, and it does not say what happens if a fork breaks the rules. The rules do not limit what a fork can change. They only decide which roots belong in this contract.

## Backwards Compatibility

Nothing changes before the SHAKE fork. From then on, contracts that only support SHA-256 stop working, but their proofs would not match the new blocks in any case. Software that decodes execution block headers has to support both lengths of `parent_beacon_block_root`.

## Test Cases

The following calls are made in this order, starting with an empty contract. `T` is the timestamp `1950000000`, and every timestamp is passed as 32 bytes. `R1` is `0x0102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f202122232425262728` and `R2` is `0xfffefdfcfbfaf9f8f7f6f5f4f3f2f1f0efeeedecebeae9e8e7e6e5e4e3e2e1e0dfdedddcdbdad9d8`.

| # | Caller | Block timestamp | Input | Result |
| - | - | - | - | - |
| 1 | any | `T` | `T` | reverts |
| 2 | `SYSTEM_ADDRESS` | `T` | `R1` | succeeds, returns no data |
| 3 | any | `T` | `T` | returns `R1` |
| 4 | any | `T` | `T + 1` | reverts |
| 5 | any | `T` | `T + 8191` | reverts |
| 6 | any | `T` | `T + 2**64` | reverts |
| 7 | any | `T` | `0` | reverts |
| 8 | any | `T` | the last 31 bytes of `T` | reverts |
| 9 | any | `T` | `R1` | reverts |
| 10 | `SYSTEM_ADDRESS` | `T` | the first 32 bytes of `R1` | reverts |
| 11 | any | `T` | `T` | returns `R1` |
| 12 | `SYSTEM_ADDRESS` | `T + 8191` | `R2` | succeeds, returns no data |
| 13 | any | `T + 8191` | `T` | reverts |
| 14 | any | `T + 8191` | `T + 8191` | returns `R2` |

After call 2, the contract has these storage values:

| Slot | Value |
| - | - |
| `1394` | `0x21222324252627280000000000000000000000000000000000000000743aa380` |
| `9585` | `0x0102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f20` |

## Reference Implementation

This example shows how a verifier can select the root and the hash function for the current block.

```solidity
pragma solidity ^0.8.20;

function currentRoot() public view returns (bytes memory root, bool isShake) {
    (bool ok, bytes memory data) = SHAKE_BEACON_ROOTS_ADDRESS.staticcall(abi.encode(block.timestamp));
    if (ok && data.length == 40) return (data, true);

    (ok, data) = BEACON_ROOTS_ADDRESS.staticcall(abi.encode(block.timestamp));
    require(ok && data.length == 32, "no root");
    return (data, false);
}
```

## Security Considerations

### Old SHA-256 roots

After the SHAKE fork, the last 8191 roots in the beacon roots contract stay readable forever. A verifier that accepts any timestamp would still accept proofs about the time before the fork, for example about a validator that has exited since then. Verifiers should therefore reject old timestamps.

### Order of the calls

A verifier should ask the SHAKE beacon roots contract first and use the beacon roots contract only if that call fails. The opposite order would break if a later fork wrote other values there. The verifier should also check that the answer has exactly 40 bytes, because a call to an address without code succeeds and returns nothing.

### Layout rules depend on later forks

The contract cannot check the data below a root, so the rules for the layout only hold if later forks follow them. Verifiers can check `active_fields` of [EIP-7495](./eip-7495.md) containers to detect removed fields.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
