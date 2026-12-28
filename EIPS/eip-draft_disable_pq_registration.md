---
eip: 8588
title: Disable Post-Quantum Material Registration
description: Disable the EIP-8483 registration contracts with a system call and stop dequeuing their requests
author: Ignacio Hagopian (@jsign), Toni Wahrstätter (@nerolation)
discussions-to: https://ethereum-magicians.org/t/eip-8588-disable-post-quantum-material-registration/30992
status: Draft
type: Standards Track
category: Core
created: 2026-12-27
requires: 7685, 7928, 8483
---

## Abstract

At a fixed block, this EIP disables the two [EIP-8483](./eip-8483.md) post-quantum (PQ) registration request contracts with one system call each, and ends the per-block system calls that dequeue their requests. From that block on, the contracts accept no requests and the execution layer produces no PQ registration requests.

## Motivation

[EIP-8483](./eip-8483.md) collects PQ material for validators and builders ahead of the fork that uses it. Once that collection ends, the contracts should stop accepting requests, and the execution layer should stop calling them in every block.

Both contracts have an inhibitor for this purpose, which only a system call can set. [EIP-8483](./eip-8483.md) leaves that path unused and reserves it for a later fork. This EIP uses it.

## Specification

The key words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT", "SHOULD", "SHOULD NOT", "RECOMMENDED", "NOT RECOMMENDED", "MAY", and "OPTIONAL" in this document are to be interpreted as described in [RFC 2119](https://www.rfc-editor.org/rfc/rfc2119) and [RFC 8174](https://www.rfc-editor.org/rfc/rfc8174).

### Constants

| Name | Value | Comment |
| - | - | - |
| `PQ_REGISTRATION_DISABLE_BLOCK` | `TBD` | Number of the block that disables the contracts |
| `DISABLE_CALLDATA` | `0x01` | Calldata of the system calls that disable the contracts |

`SYSTEM_ADDRESS`, `VALIDATOR_PQ_REGISTRATION_REQUEST_PREDEPLOY_ADDRESS`, `BUILDER_PQ_REGISTRATION_REQUEST_PREDEPLOY_ADDRESS`, `VALIDATOR_PQ_REGISTRATION_REQUEST_TYPE` and `BUILDER_PQ_REGISTRATION_REQUEST_TYPE` are as defined in [EIP-8483](./eip-8483.md).

### Disabling the contracts

At the start of processing the block with number `PQ_REGISTRATION_DISABLE_BLOCK`, before processing any transactions, call `VALIDATOR_PQ_REGISTRATION_REQUEST_PREDEPLOY_ADDRESS` and then `BUILDER_PQ_REGISTRATION_REQUEST_PREDEPLOY_ADDRESS`, each as `SYSTEM_ADDRESS` with calldata `DISABLE_CALLDATA`.

Each call stores `INHIBITOR` in the inhibitor slot of the called contract and returns empty data. It does not dequeue requests and does not change the queue.

The two calls follow the rules of the [EIP-8483](./eip-8483.md) system calls: the same gas limit, no accounting against the block's gas usage or gas limit, and no value transfer. If there is no code at either address, or if either call fails, the block MUST be invalid. The calls are recorded in the [EIP-7928](./eip-7928.md) block access list with block access index `0`.

These calls are made in no other block.

### Ending the dequeue system calls

In every block with a number greater than or equal to `PQ_REGISTRATION_DISABLE_BLOCK`:

* The end-of-block system calls to `VALIDATOR_PQ_REGISTRATION_REQUEST_PREDEPLOY_ADDRESS` and `BUILDER_PQ_REGISTRATION_REQUEST_PREDEPLOY_ADDRESS` specified in [EIP-8483](./eip-8483.md) MUST NOT be made.
* The [EIP-7685](./eip-7685.md) requests list MUST NOT contain requests of type `VALIDATOR_PQ_REGISTRATION_REQUEST_TYPE` or `BUILDER_PQ_REGISTRATION_REQUEST_TYPE`.

The block with number `PQ_REGISTRATION_DISABLE_BLOCK - 1` is the last block that dequeues PQ registration requests.

## Rationale

### Using the inhibitor

The inhibitor is part of the deployed contracts, so disabling them needs no new contract code and no change to their state other than one storage slot each. Once it is set, every request reverts in the contract.

### Disabling before transactions

The contracts are disabled before the transactions of the block are processed. A request sent in that block therefore reverts, instead of entering a queue that is no longer dequeued.

### Ending the system calls

A system call with empty calldata clears the inhibitor, so the contracts stay disabled only if these calls end. Ending them also removes their cost from every later block.

### Requests left in the queue

The queues are not drained before the contracts are disabled. Draining them would make the block that disables the contracts depend on the queue length, which anyone can extend at no fee. A fixed block gives a deadline that is known in advance.

## Backwards Compatibility

This EIP requires a hard fork. From `PQ_REGISTRATION_DISABLE_BLOCK` on, every call to the two contracts from an address other than `SYSTEM_ADDRESS` reverts. The contracts, their code and their storage remain in the state.

## Security Considerations

### Requests left in the queue

A request that is still queued when the contracts are disabled is never dequeued and never reaches the consensus layer. The contracts do not signal this to the sender. A request is certain to be processed only once it has been dequeued, so owners need to register early enough for their request to be dequeued in block `PQ_REGISTRATION_DISABLE_BLOCK - 1` or earlier. An attacker can fill the queue to delay honest requests past that block. [EIP-8483](./eip-8483.md) estimates the lead time an owner needs for a given attacker budget.

### Re-enabling

Only a system call with empty calldata clears the inhibitor. After `PQ_REGISTRATION_DISABLE_BLOCK` no system call is made to either contract, so the contracts stay disabled unless a later fork specifies such a call.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
