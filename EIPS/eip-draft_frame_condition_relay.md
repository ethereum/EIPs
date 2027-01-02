---
title: eth/XX - Relay Frame Validity Conditions
description: Send each frame transaction with a hash of the state its validation read, so failing on the same inputs is the forwarding peer's fault
author: Csaba Kiraly (@cskiraly)
discussions-to: https://ethereum-magicians.org/t/placeholder/0
status: Draft
type: Standards Track
category: Networking
created: 2026-12-16
requires: 8141
---

## Abstract

A node that sends an [EIP-8141](./eip-8141.md) frame transaction to a peer also sends a validity condition: the storage slots and the code its own validation of the transaction read, a hash of their values, and the time of the head it validated against. Outside a few cases that this EIP excludes, the outcome of validation depends only on the transaction, the fork rules and these inputs. A receiver that reads the same inputs under the same rules, and still finds the transaction invalid by consensus, knows that the peer sent a transaction that fails on the inputs the peer validated, and may disconnect it. Every other case is handled as without this EIP. It changes no consensus rule: the condition travels in the `eth` protocol only.

## Motivation

The validation prefix of a frame transaction runs code, up to `MAX_VERIFY_GAS` in the public mempool, and a transaction that fails validation pays no fee. Nodes therefore bound the validation work they spend per peer. They cannot tell why a peer sent a failing transaction, though:

- an honest peer relays a transaction that was valid at its head and became invalid before the receiver validated it;
- a malicious peer sends transactions that fail on purpose.

Both show up as a failed validation. A receiver cannot disconnect for it without also disconnecting honest peers, so it can only throttle, and an attacker with fresh identities shares the validation budget with honest peers.

Validation is deterministic given its inputs. EIP-8141's public mempool trace rules ban the block context, `BALANCE` and `SELFBALANCE` during validation, allow `SLOAD` only of `tx.sender`'s storage, and allow calls and code reads only of existing contracts or precompiles without an [EIP-7702](./eip-7702.md) delegation. A canonical paymaster's `pay` frame is exempt from these rules and reads the paymaster's own storage. For a prefix made only of protocol-defined frames, EIP-8141 already lists the state the outcome depends on, and nodes index pending transactions by it. For a prefix that runs code, each node discovers that state by running it. The node checks the rest itself, outside the prefix: the sender's nonce, the fee caps against the base fees, the payer's funds, a canonical paymaster's tracked state, and the expiry deadline.

So a frame transaction's validity splits into a part that every node computes alike and a part that depends on state. If the sending node states the state part it saw, compactly, the receiver can tell the two cases apart. With the same inputs, a failure is the sending peer's: it sent a transaction that fails on the inputs it validated. With different inputs, a failure is a change of state, handled as without this EIP.

## Specification

The key words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT", "SHOULD", "SHOULD NOT", "RECOMMENDED", "NOT RECOMMENDED", "MAY", and "OPTIONAL" in this document are to be interpreted as described in RFC 2119 and RFC 8174.

### Parameters

| Name | Value |
| --- | --- |
| `MAX_CONDITION_SLOTS` | `128` |
| `MAX_CONDITION_CODES` | `32` |
| `FORK_MARGIN` | `120` seconds |

### Definitions

- The **validation prefix** of a frame transaction, its **trace rules**, its **recognized prefixes** and the **acceptance algorithm** are as in EIP-8141.
- **As today** means as the node would handle the transaction without this EIP.
- The **read set** of a validation is the list of `[address, key]` pairs of the storage slots whose values the validation prefix used: those that `SLOAD` (`0x54`) read, in any call context and also in calls that later revert, and those that a frame the protocol evaluates natively reads. The list is in ascending order of address and then key, without duplicates. It holds the slots of `tx.sender` that the acceptance algorithm records in its step 7, and the slots a canonical paymaster's `pay` frame reads.
- The **code set** of a validation is the list of addresses whose code the validation prefix used, in ascending order, without duplicates:
  - the resolved target of each frame of the prefix;
  - each address the prefix calls;
  - each address whose code the prefix reads through `EXTCODESIZE` (`0x3b`), `EXTCODECOPY` (`0x3c`) or `EXTCODEHASH` (`0x3f`), a precompile's address included;
  - for each frame or call that runs the code an [EIP-7702](./eip-7702.md) delegation designates, the designated address;
  - each address whose code a precompile reads, as `ecRecover` does under [EIP-8151](./eip-8151.md);
  - each account whose code a frame that the protocol evaluates natively checks.

  A precompile or a protocol verifier that is only called, or only a frame's target, is not in the code set. This includes accesses in calls that later revert.
- The **code hash** of an address is the value `EXTCODEHASH` returns for it: zero for an account that does not exist, and otherwise the `keccak256` of the code stored at it. That is the hash of the empty string for an account without code, and the hash of the delegation indicator for an account with an EIP-7702 delegation.
- The **inputs hash** of a validation is

  ```
  keccak256(rlp([[[address, key, value] for [address, key] in read set], [[address, code_hash] for address in code set]]))
  ```

  where `value` is the 32-byte value of the slot and `code_hash` the address's code hash, both in the state before the validation prefix ran.
- The read set and the code set are those that simulating the prefix records, also when a node evaluates protocol-defined frames directly, as EIP-8141's "Direct Evaluation of Protocol-Defined Frames" allows. For those frames:
  - a canonical paymaster's `pay` frame reads the instance's `owner` slot, and runs the code of the instance and of its pay helper;
  - an expiry verifier frame runs the code at `EXPIRY_VERIFIER`;
  - a frame that runs the default code puts its resolved target in the code set;
  - a proof frame whose verifier is a protocol verifier adds nothing.
- A validation is **eligible** when its validation prefix has no `deploy` frame, it runs no `CALLCODE` (`0xf2`) with a non-zero value, the coinbase of the block environment it ran in is not in its code set, and, for a transaction that selects nonce keys under [EIP-8250](./eip-8250.md), it does not read `TXPARAM_LEGACY_NONCE`.

### Messages

This EIP changes two messages of the `eth` protocol in a new version, `eth/XX`:

- `Transactions (0x02)`: `[[tx₁, tx₂, ...], [condition₁, condition₂, ...]]`
- `PooledTransactions (0x0a)`: `[request-id: P, [tx₁, tx₂, ...], [condition₁, condition₂, ...]]`

where

```
condition = [] | [time: P, slots, codes, inputs-hash: B_32]
slots     = [[address: B_20, key: B_32], ...]
codes     = [address: B_20, ...]
```

`time` is the timestamp of the head the validation ran against. `slots`, `codes` and `inputs-hash` are the read set, the code set and the inputs hash of that validation. `[]` is the **empty condition**.

The transaction lists, and their encoding, are as in the previous version of the protocol. The two lists MUST have the same length, and `conditionᵢ` belongs to `txᵢ`. It is the empty condition for a transaction that is not a frame transaction, and for a frame transaction for which the sending node gives no condition. Conditions do not change a transaction's encoding, hash or announced size, and they count toward the message size limits.

These are protocol violations:

- a message whose two lists differ in length;
- a non-empty condition for a transaction that is not a frame transaction;
- a condition whose `slots` holds more than `MAX_CONDITION_SLOTS` entries, or whose `codes` holds more than `MAX_CONDITION_CODES`;
- a condition whose lists are not in ascending order without duplicates;
- a condition whose `slots` names an address other than `tx.sender` and the target of the transaction's `pay` frame.

### Sending

- A node MUST send each frame transaction with the condition of its own latest successful validation of that transaction, or with the empty condition.
- It MUST send the empty condition when that validation was not eligible, or when its read set exceeds `MAX_CONDITION_SLOTS` entries or its code set `MAX_CONDITION_CODES`.
- A node MUST NOT send a condition it did not compute.

### Receiving

A receiver handles a frame transaction with the empty condition as today. For a frame transaction with a non-empty condition:

- The condition **matches** when the inputs hash computed from the condition's `slots` and `codes`, with their values in the state the receiver validates against, equals `inputs-hash`.
- The receiver **may blame** the peer for the transaction only when all of these hold:
  1. no fork activates within `FORK_MARGIN` of `time`, within `FORK_MARGIN` of the timestamp of the receiver's head, or between the two;
  2. the receiver's own validation of the transaction is eligible;
  3. the transaction passed the checks before and outside the validation prefix: the static checks, the recognized prefixes and the declared limits; the claims of protocol verifiers, which the acceptance algorithm checks before it reads any state; the sender's nonce; the fee caps against the base fees of the block the receiver validates for; the payer's balance against the transaction's `max_cost` at those base fees, and the payer's exposure; a canonical paymaster's canonical code and tracked state; and the expiry deadline;
  4. the condition matches.

A receiver MAY compute whether the condition matches before it runs the validation prefix, and handle the transaction as today when it does not. Where the receiver may blame the peer, the following are protocol violations, and the receiver MAY disconnect the peer:

- The validation reads a slot that is not in `slots`, or uses the code of an address that is not in `codes`. The condition does not describe this validation, and the receiver can stop the validation there.
- The validation fails in a way that makes the transaction invalid by consensus: a `VERIFY` frame of the prefix reverts or halts exceptionally, or a proof frame's claim does not hold.

Everything else is handled as today and is never a protocol violation under this EIP. That includes every case where the receiver may not blame the peer, and every refusal under the public mempool's rules: a breach of the trace rules, a banned opcode, a recognized prefix that ends without the approval its shape requires, declared limits above the node's caps, and any other rule that clients may set differently. The rules on messages above apply at all times.

## Rationale

### Why the sender's own validation

A condition says what one node saw, not what is true. A node that validated a transaction has run its prefix once at a known state. EIP-8141's acceptance algorithm already records the sender slots that validation read, so that the node can revalidate when a block touches them. The node records the code set, the paymaster's reads and the values in the same simulation, and hashes them.

### What validation can observe

A condition makes a failure blamable only if the transaction, the fork rules and the condition's inputs fix the outcome. These are the inputs a validation prefix can observe, and where each one is covered:

- the transaction itself, including other frames' data through `FRAMEDATALOAD` and proofs through `HASCLAIM`: the same at both nodes;
- storage, through `SLOAD` and natively evaluated frames: the read set;
- code, through frame dispatch, calls, delegations, `EXTCODE*` and precompiles that read code: the code set;
- balances: `BALANCE` and `SELFBALANCE` are banned. `CALLCODE` with a value shows whether the executing account's balance covers it, as EIP-8141 notes for proof frames, so a validation that runs it is not eligible. The payer's balance is a precondition, and the sender's existence shows in its code hash, as below;
- the sender's nonce: the receiver checks the transaction's nonce as a precondition. Under EIP-8250, a transaction that selects nonce keys can also read the sender's legacy account nonce through `TXPARAM_LEGACY_NONCE`, which is neither a precondition nor in the condition, so a validation that reads it is not eligible;
- the block: its context opcodes are banned, the expiry is a precondition, and the base fees enter only through the fee checks, which are preconditions;
- gas: `GAS` is banned except right before a call, but `FRAMEPARAM` returns the gas that earlier frames used. That depends on the code path and on which addresses were warm. Only `tx.sender`, the precompiles and the coinbase are warm at the start, so a validation whose code set holds the coinbase is not eligible. State gas arises in the prefix only in a `deploy` frame and in `APPROVE`'s account-creation charge;
- transient storage: EIP-8141 discards it between frames, and within a frame it follows from the inputs above;
- the fork rules: `time` and `FORK_MARGIN`.

A `deploy` frame depends on more than its reads: the address `CREATE` uses follows the factory's nonce, `SSTORE` gas follows the slots' current values, and later frames can observe the frame's gas. A validation with a `deploy` frame is therefore not eligible.

### What the condition leaves out

The receiver checks the preconditions itself, and a failure of one is never blamed: the nonce, the fee caps, the payer's balance and exposure, a canonical paymaster's state, and the expiry.

A protocol verifier's claim depends on the transaction alone, and the acceptance algorithm checks it before reading any state. A failing claim needs no condition to identify the peer that sent it, so this EIP leaves its handling to clients, which may already disconnect for it.

Whether the sender exists decides the account-creation charge of `APPROVE`. An account without code and with nonce 0 stops existing when its balance reaches zero. Paying for another sender's transaction can do that, through the account's default code, without changing its nonce, and the charge can then exhaust the frame's state gas. Every recognized prefix has a frame that targets `tx.sender`, so `tx.sender` is in the code set. Its code hash is zero exactly when it does not exist under the existence rule that decides the charge. The condition therefore commits existence, and a change of it is a mismatch, never blamed.

### Why a hash and the lists

The receiver needs to know which inputs to compare, and it can compare them before spending the validation work. The lists name the inputs, and the hash commits to their values in 32 bytes. A receiver can read the slots and code hashes and compare the hash before it runs anything.

Each slot costs 55 bytes of RLP and each code address 21. Validation reads few slots: `MAX_VERIFY_GAS` of 100,000 gas buys at most 47 cold `SLOAD`s. The parameters bound a condition at under 8 KB, and a node whose validation read more sends the empty condition.

### Why code hashes

Storage alone does not fix the outcome. The trace rules let validation call any existing contract or precompile without an EIP-7702 delegation, and frames may target delegated accounts. Under [EIP-8298](./eip-8298.md), a contract whose code contains `SETCODEFROM` can adopt other code without any storage change, and EIP-8141 excludes such code only for proof verifiers. A frame that targets an account without code runs the default code until the account installs a delegation. A delegated account runs the code its delegation designates, which can change without any change to the account. Committing the code hash of every address whose code validation used covers all of these. The code hash of a precompile's address shows whether an account exists there, so a code read of it is committed. A precompile's or protocol verifier's behavior changes only at a fork.

### Why only consensus failures

Public mempool rules differ between clients and versions: the trace rules a client enforces, the opcodes it bans, the caps it applies. A transaction that one honest client accepts and forwards, another may refuse by policy on the same inputs. Disconnecting for such refusals would split the network along client lines. Only failures that make the transaction invalid by consensus, given its inputs, are the same on every client, and only these are blamed. A recognized prefix that ends without approval is a policy failure: EIP-8141 makes a transaction invalid only when no frame ever sets the payer, and a frame after the prefix still could.

### Why the head time and a fork margin

A fork can change the validation rules, so the same inputs can give different results on either side of it. A node can also serve a validation that it ran earlier, against an older head. `time` says which head, and so which rules, the sending node's validation used. The margin covers the time around a fork, when nodes may validate for the next block under either rule set.

### Why a mismatch is not blamed

A receiver whose state differs from the peer's cannot tell an honest race from a false condition, so a condition that does not match is handled as today. A stronger rule was considered. With [EIP-7928](./eip-7928.md) block-level access lists, a receiver knows which slots and accounts recent blocks changed. If none of a condition's entries changed since the head it names, an honest peer that validated at that head would have computed the receiver's hash, and a mismatch would show a false condition.

This EIP does not adopt that rule, for two reasons. First, it does not remove the escape. A peer that the rule would catch sends the empty condition instead, or names a head the receiver cannot check, and honest peers do both: for validations that are not eligible or too large, and from heads the receiver has not seen. Second, it would put honest peers at a risk that this EIP otherwise avoids. A peer whose head was later reorganized away validated against a state that no canonical block holds, and `time` cannot tell the receiver so. Excluding that case would need block hashes in place of `time`.

### Why the delivery messages

The condition matters only to a receiver that validates the transaction, which it does after receiving it in full. A frame transaction can arrive in full in `Transactions` without an announcement, so both delivery messages carry conditions. Blob-carrying frame transactions travel only in `PooledTransactions`, as EIP-8141 specifies. Announcements stay as they are.

### Relation to conditions in the transaction

A transaction could carry its conditions itself, for the chain to check: natively, which changes consensus, or through a canonical helper contract that its validation calls, which does not. A node can already do the exact case alone: it records what validation read and compares the values after each block. This EIP changes no consensus rule. It uses only what nodes already know, and it binds only the peer that sent the transaction. The read set and the code set count the reads of any frame that the protocol evaluates natively, so that a future frame of that kind stays covered.

### Relation to announced nonces

[EIP-8077](./eip-8077.md) announces a transaction's source and nonce, so that a receiver can skip fetching a transaction it can already refuse. A validity condition commits every state input that validation reads, for a receiver that has the transaction and validates it.

## Backwards Compatibility

This EIP changes the `Transactions` and `PooledTransactions` messages in a new version of the `eth` protocol. Peers on earlier versions exchange the messages unchanged, without conditions, and the receiver handles their transactions as today.

## Security Considerations

### Blaming honest peers

An honest peer sends the condition of its own validation. If the state changes before the receiver validates, the receiver reads different values, the condition does not match, and the receiver handles the transaction as today. The receiver blames a peer only when the peer sent a transaction that fails on the very inputs, and under the very rules, the peer reports, which an honest peer that validated the transaction does not do. The cases where equal inputs could still give different outcomes are not eligible, and checks outside the prefix are never blamed.

An attacker cannot make an honest peer's condition match a failing validation. To do so, the transaction would have to fail on the honest peer's own inputs, and the honest peer would have refused it.

### What a dishonest peer can still do

The condition is an unauthenticated statement by the peer that sends it. A peer that sends the empty condition, or one that does not match, gets the handling it would get without this EIP, never better, and this EIP does not stop it. What the EIP adds is that a transaction that fails by consensus with a matching condition identifies the peer that sent it, so a peer cannot send such transactions without risking its connection. Peers that send no condition, or conditions that do not match, keep today's throttling. A peer can also send transactions that fail under the public mempool's rules rather than by consensus, which are never blamed. An honest peer's condition fails to match only when a block changed its inputs in between.

### Cost of the check

Reading a condition's slots and code hashes costs the receiver state reads. Its lists are bounded by the parameters, its slots name only `tx.sender` and the payer, and a receiver can read them after its stateless checks. When the validation's own read set and code set equal the lists, the receiver can compute the hash from the values the validation read, and reads nothing extra.

### Client bugs

A bug that makes one client fail a valid transaction, or accept an invalid one, would make that client disconnect honest peers. Disconnecting is optional, and a client can limit it, for example to reverts of `VERIFY` frames.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
