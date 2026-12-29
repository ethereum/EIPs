---
title: Invalid Frame Transaction Mempool Peer Blaming
description: Peers declare frame transactions valid at a named block so sudden failures can be attributed to original peer
author: Alex Forshtat (@forshtat)
discussions-to: https://ethereum-magicians.org/t/placeholder/0
status: Draft
type: Standards Track
category: Networking
created: 2026-12-27
requires: 7928, 8070, 8141, 8571
---

<!--toc:start-->
- [Abstract](#abstract)
- [Motivation](#motivation)
- [Specification](#specification)
  - [Parameters](#parameters)
  - [Definitions](#definitions)
  - [Messages](#messages)
  - [Rules](#rules)
    - [Payload rules](#payload-rules)
    - [State rules](#state-rules)
    - [Execution rules](#execution-rules)
    - [Local rules](#local-rules)
  - [Sending](#sending)
  - [Receiving](#receiving)
  - [Probation](#probation)
  - [Peer handling](#peer-handling)
  - [Keeping the path](#keeping-the-path)
- [Rationale](#rationale)
  - [Why a block hash](#why-a-block-hash)
  - [Why new peers share a budget](#why-new-peers-share-a-budget)
- [Backwards Compatibility](#backwards-compatibility)
- [Test Cases](#test-cases)
- [Security Considerations](#security-considerations)
  - [Blaming honest peers](#blaming-honest-peers)
  - [What an attacker can still do](#what-an-attacker-can-still-do)
  - [Client bugs](#client-bugs)
  - [Delayed transactions](#delayed-transactions)
- [Copyright](#copyright)
<!--toc:end-->

## Abstract

A node that sends [EIP-8141](./eip-8141.md) Frame Transactions to a peer provides a verification anchor - the hash of a recent block at which it declares that every transaction in this message is valid. In case receiver computes a different result for the declared block, a failure can be clearly attributed to the sending peer and the receiver disconnects it. Peers that have not yet relayed useful transactions share a small budget of validation runs, and a peer that was disconnected starts among them again. The anchor adds less than 40 bytes to a message, whatever the number of transactions in it. This EIP changes no consensus rule.

## Motivation

The validation prefix of a frame transaction runs code, up to `MAX_VERIFY_GAS` in the public mempool, and a transaction that fails validation pays nothing to the mempool nodes for running the code in the validation prefix.

A node that receives a failing transaction cannot tell two cases apart:

- an honest peer relayed a transaction that was valid at its head and became invalid before the receiver validated it;
- a malicious peer sent a transaction it knew was invalid, to make the receiver perform free work.

There is currently no enforced standard for peers' behaviour in the mempool, and an intuitive solution to such a problem is to introduce some form of a rate limit attributed per peer. However, an attacker with many free mempool identities might be able to overwhelm individual mempool nodes for a significant amount of time.

Validation is deterministic given the state it reads. Two nodes that agree on that state must agree on the result. What the receiver is missing is which state the peer validated against. A block hash says so in 32 bytes, and it covers all of the state, whatever validation reads.

## Specification

The key words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT", "SHOULD", "SHOULD NOT", "RECOMMENDED", "NOT RECOMMENDED", "MAY", and "OPTIONAL" in this document are to be interpreted as described in RFC 2119 and RFC 8174.

### Parameters

| Name             | Value           | Meaning                                                                         |
| ---------------- | --------------- | ------------------------------------------------------------------------------- |
| `ANCHOR_WINDOW`  | `180` seconds   | Largest distance between the anchor's timestamp and that of the receiver's head |
| `MIN_VALIDITY`   | `180` seconds   | Least time between the receiver's head time and the deadline of a transaction   |
| `PROBATION_RATE` | `10` per second | Failed runs that all peers on probation share                                   |
| `PROBATION_EXIT` | `10`            | Included transactions that end a peer's probation                               |
| `REDIAL_DELAY`   | `3600` seconds  | How long a node does not dial a peer that it has blamed                         |
| `MAX_HOLD_TIME`  | `60` seconds    | How long a transaction waits for an unknown anchor                              |
| `MAX_HELD_BYTES` | `1 MiB`         | Bytes of waiting transactions per peer                                          |

### Definitions

- The **validation prefix**, the **deploy frame**, the **expiry verifier frame** and the **payload hash** are defined in EIP-8141.
- The **run** usually refers to the execution of the simulation of a validation prefix of a transaction.
- The **anchor** of a message is the declared block hash at which all frame transactions in the message were validated by the sender.
- The **head** is the receiver's canonical head block.
- The **path** is a list of contiguous blocks on the chain connecting two known blocks.
- A **change** is an entry in the `storage_changes`, `balance_changes`, `nonce_changes` or `code_changes` of the block-level access list ([EIP-7928](./eip-7928.md)) of a block on a path.
- A frame transaction is **valid at** a block if it satisfies all payload, state and execution [rules](#rules), evaluated against the state after that block and under the fork rules that are active at that block's timestamp.
- To **drop** a transaction means that the receiver discards the incoming transaction without blaming the peer for sending it.
- To **blame a peer** means to disconnect it because of a transaction that it sent, discard everything from it that is still waiting, and not dial it again for `REDIAL_DELAY`.

### Messages

This EIP defines a new version of the `eth` protocol, `eth/XX`. It extends `eth/72` ([EIP-8070](./eip-8070.md)) and changes two messages:

- `Transactions (0x02)`: `[anchor, [tx₁, tx₂, ...]]`
- `PooledTransactions (0x0a)`: `[request-id: P, anchor, [tx₁, tx₂, ...]]`

`anchor` is a 32-byte block hash, or the empty string if the message contains no frame transaction. It makes no statement about other transaction types. The transaction lists and their encoding are as in the previous version of the protocol.

These are protocol violations:

- a message that is not encoded as above;
- a message that contains a frame transaction and has an empty `anchor`;
- a message that contains no frame transaction and has an `anchor` that is not empty;
- a frame transaction sent or announced over an earlier version of the protocol.

Frame transactions travel only over `eth/XX` or later. A node MUST NOT send or announce a frame transaction over any other version.
A node that receives one over an earlier version MUST drop it without running it, and MUST disconnect the peer.

### Rules

A frame transaction has to satisfy all payload, state and execution rules. These are the same for every node, and change only with a fork or with a new version of the `eth` protocol. Local rules are each node's own choice.

#### Payload rules

These rules depend only on the transaction itself.

- **[PAYLOAD-1] Valid encoding.** The payload is correctly encoded, satisfies the static constraints of EIP-8141, and has the chain ID of the network.
- **[PAYLOAD-2] Valid prefix structure.** The validation prefix satisfies the structural rules of EIP-8141's public mempool, including `MAX_VERIFY_GAS` and `MAX_VERIFY_STATE_GAS`.
- **[PAYLOAD-3] Nonzero fee.** `tx.fees.max_fee` is not zero.

#### State rules

These rules compare the transaction with the state at a block. Verifying them does not run any code.

- **[STATE-1] Current nonce.** `tx.nonce` equals the sender's nonce.
- **[STATE-2] Sufficient balance.** The sender's balance is at least `tx.fees.max_fee`.
- **[STATE-3] Sufficient time before the deadline.** If the prefix has an expiry verifier frame, the deadline is at least `MIN_VALIDITY` after the timestamp of the block, and `EXPIRY_VERIFIER` holds the canonical code.
- **[STATE-4] Deployable sender.** If the prefix has a deploy frame, the sender has no code and a nonce of zero, and `FACTORY_ADDRESS` holds the code that [EIP-7997](./eip-7997.md) specifies.

#### Execution rules

These rules are verified by checking the proofs and running the validation prefix.

- **[EXECUTION-1] Valid proofs.** The claim of every proof frame holds.
- **[EXECUTION-2] Successful validation.** Every frame of the prefix succeeds, and the prefix ends with the sender's approval of both execution and payment.
- **[EXECUTION-3] Permitted operations.** The run uses only the storage, instructions and calls that EIP-8141 permits in the public mempool.
- **[EXECUTION-4] Same result for every block proposer.** The run starts without the block's beneficiary, or another address in its place, in the set of accessed addresses. No call in the prefix halts exceptionally, even if its caller handles the failure. A call to a precompile that fails counts as one that halts.

#### Local rules

These rules depend on a node's settings or on what its pool holds, so a violation is never the fault of the peer. A node verifies them before a run.

- **[LOCAL-1] Minimum fee.** The transaction pays at least the fee that the node asks for.
- **[LOCAL-2] Pool limits.** The transaction fits the node's limits on pool capacity, duplicates, replacements and pending transactions per sender, and any limit that the node sets below those of the other rules.
- **[LOCAL-3] No free replacement of removed transactions.** If the node removed a transaction with a deadline to free space, it SHOULD NOT accept another one with the same sender and nonce before that deadline, unless the new one would have qualified as a replacement.

The blob sidecar and its cells are outside the scope of this EIP. A node handles them as for other blob transactions, which includes disconnecting a peer that sends invalid ones.

### Sending

- A node MUST send a frame transaction only if its own validation shows that the transaction is valid at the anchor of the message. The validation can be one against an earlier block whose result still holds because none of its inputs changed.
- The anchor MUST be the node's head or an ancestor of it that the node has fully validated, and its timestamp MUST be at most `ANCHOR_WINDOW` before that of the node's head. It SHOULD be the node's current head. While a node still updates its pool for a new head, it can use the previous head for a message, if that is an ancestor of the new one.
- When the head changes, a node SHOULD use the block-level access lists of the path to update its pool. A transaction needs a new run only if the path has a change of the sender's code, storage or Keystore state, or of the code of another account or a storage slot that its last run accessed. For any other transaction, the node only verifies the [state rules](#state-rules) at the new head. If the new head activates a fork, every transaction needs a new run.
- A node MUST NOT announce a frame transaction whose deadline is less than `MIN_VALIDITY` after the timestamp of its head. It SHOULD keep such a transaction in its pool until the deadline.
- A node omits from a `PooledTransactions` message a requested transaction that is not valid at the anchor.
- A node MUST NOT send a new anchor for a transaction that it has already sent, unless the peer requests the transaction again.

### Receiving

The receiver handles each frame transaction in the order below.
The receiver performs all operations using the same head it considers to be the latest block on the chain.
If the head changes while a transaction is being checked, the receiver starts again from step 1 with the new head.
Receiving a new chain head block requires reevaluation of the transactions in the mempool.

1. **Anchor.** If the receiver does not know the anchor or has not validated it yet, it holds the transaction and does nothing else with it. It starts again at this step once it has validated the anchor and when its head changes. If the anchor is still unknown after `MAX_HOLD_TIME`, and the receiver's head is newer than the arrival of the message, the receiver blames the peer. Otherwise, it drops the transaction after `MAX_HOLD_TIME`. It drops the transaction at once if the peer's held transactions would exceed `MAX_HELD_BYTES`. The anchor is **usable** if all of these hold, and otherwise the receiver drops the transaction:
   - the anchor is the head or an ancestor of the head;
   - the timestamp of the anchor is at most `ANCHOR_WINDOW` before that of the head;
   - the same fork rules are active at both.
2. **Sender.** If the path has a change of the sender's nonce, code or storage, [or of the sender's Keystore state](./eip-8571.md), drop it.
3. **Known failure or duplicate.** If the payload hash is in the recent failures cache, drop it. If the receiver is checking the same payload for another peer, wait for the result first.
4. **Local rules.** Verify all [local rules](#local-rules). On a violation, drop it.
5. **Payload.** Verify all [payload rules](#payload-rules). On a violation, blame the peer, as it has no valid reason to send an invalid message payload.
6. **State.** Drop the transaction if the path has a change of
   - the code of the account that the sender delegates to; or
   - the code at `EXPIRY_VERIFIER` or `FACTORY_ADDRESS`, and the prefix has an expiry verifier frame or a deploy frame, respectively.

   Then verify all [state rules](#state-rules) at the head. On a violation, blame the peer, unless the transaction may have become invalid since the anchor. That is the case, and the receiver drops the transaction, if
   - the sender no longer has a [sufficient balance](#state-rules), and the path has a change of that balance; or
   - there is no longer [sufficient time before the deadline](#state-rules), but there was at the anchor.

7. **Proofs.** If the peer is on [probation](#probation), take one run from the shared budget. If none is left, hold the transaction until there is. Then verify that the transaction has [valid proofs](#execution-rules). If it does not, add the payload hash to the recent failures cache and blame the peer.
8. **Run.** Run the prefix against the state at the head, and end the run at the first violation of any [execution rule](#execution-rules). If there is none, the transaction passes, and a run that was taken from the shared budget is returned to it. Otherwise add the payload hash to the recent failures cache.
TODO: Hey the step 9 text is written by a human being. Double and triple confirm changhing text in step 9.
9. **Investigate**. For the canonical mempool compatible transactions, the full extend of the state readable during the validation run is fully predictable from the transaction payload itself. In such cases the peer can be blamed based on the fact the transaction is not valid at head and the accessible state was not modified since the anchor. However, if the validatoin accesses other storage slots, it is still possible to trace every accessed storage slot, compare its value with its history using the BAL information, and see if the state was legitimately modified between the anchor and the head. If there was not legitimate state change, blame the peer. This does not require a re-run against the head chain state, only a comparison of the accessed storage slots.

A node MAY carry out steps 7 and 8 in parallel. If the proofs are invalid, the result of the run does not matter.

A node MUST NOT run a frame transaction that it received from a peer in any other way, and runs at most one transaction of each peer at a time. A transaction that is already in the pool and becomes invalid is never a reason to blame a peer.

The **recent failures cache** holds the payload hashes of transactions that failed in step 7 or 8. An entry stays for `ANCHOR_WINDOW`. The node removes it earlier if a fork activates, or if any code or storage that the failed run used has changed. A violation found in an earlier step MUST NOT be cached.

### Probation

A peer is on **probation** until it has shown that it relays useful transactions. All peers on probation share one budget of failed runs, so that new identities do not add work.

- A node MUST limit the failed runs that peers on probation cause together, whatever their number. It takes a run from the budget before it checks the proofs, since the result is not known then, and returns it if the transaction passes. It SHOULD allow `PROBATION_RATE`, and SHOULD NOT let more than one second of unused budget build up.
- A peer that the node dialed itself is not on probation.
- A peer SHOULD leave probation once `PROBATION_EXIT` frame transactions have been included in the canonical chain that the node admitted from this peer first. Each transaction counts for one peer only.
- A peer that connects again starts with a count of zero.
- If no budget is left, the node SHOULD hold the transaction, within the limits of step 1, instead of dropping it. When budget becomes available, it SHOULD pick an address range at random, then a peer within it, and then the oldest transaction that it holds from this peer. It handles this transaction again from step 1. The time that a transaction is held counts from its arrival.

Probation is local to a node. It never causes blame, and it does not limit announcements or other transaction types.

### Peer handling

This section replaces the section "Peer Handling" of EIP-8141.

- A node MUST disconnect a peer that commits a protocol violation.
- Apart from protocol violations, a node MUST NOT disconnect a peer for a dropped transaction, a violation of a local rule or an announcement.

### Keeping the path

A node SHOULD keep the block-level access lists of all blocks whose timestamp is within `ANCHOR_WINDOW` of its head. A node that lacks some of them, for example after a restart, treats the anchors that need them as not usable. An anchor that is the head needs none.

The access list of a block shows that the Keystore's storage changed, but not for which account, since the slots are hashes. A node finds the accounts from the events `SignerAdded` and `SignerRemoved` of the canonical Keystore, which name the account. EIP-8571 requires one for every change of a row. A node therefore SHOULD also keep these events, or the receipts that contain them, for the same blocks, including those on other branches. The count of rows in the access list is no substitute, because a transaction that replaces a row leaves it unchanged.

## Rationale

### Why a block hash

A block hash commits to the whole state in 32 bytes, and the block-level access lists show what changed since that block, so the receiver never needs old state. An earlier proposal by Csaba Kiraly, "eth/XX - Relay Frame Validity Conditions", first showed how to attribute failures this way. It sends the storage slots and code that validation read, with a hash of their values. That works without a shared block, but a peer that sends no condition or a wrong hash cannot be blamed.

### Why new peers share a budget

Identities are free, so a limit per peer grows with the number of identities that an attacker creates. A budget that all unproven peers share does not. A peer leaves probation by delivering transactions that were paid for on chain, not by waiting, since waiting is free too.

## Backwards Compatibility

This EIP changes two messages of `eth/72` in a new version of the protocol. If other versions are adopted first, the change applies to the latest of them in the same way. Other transaction types travel over earlier versions as before. Frame transactions travel only over the new version, so clients need to support it when EIP-8141 activates. If earlier versions carried frame transactions without an anchor, an attacker would use them.

This EIP changes the following rules of EIP-8141 for the public mempool. All others stay as they are.

- The section "Peer Handling" is replaced.
- A node checks the sender's state before the proofs. The section "Validation Prefix" has the opposite order.
- A transaction is relayed only if its deadline is at least `MIN_VALIDITY` ahead. EIP-8141 only requires that the deadline has not passed.
- `max_fee` is not zero.
- Validation has to give the [same result for every block proposer](#execution-rules).

Expiring nonces ([EIP-8266](./eip-8266.md)) require a deadline at most 60 seconds ahead. Transactions that use them never have [sufficient time before the deadline](#state-rules), so the public mempool does not relay them. They are the case that `MIN_VALIDITY` is meant to exclude: they expire at no cost to the sender shortly after every node has run them.

## Test Cases

The receiver's head is `H`, and `H-1` is its parent. Unless stated otherwise, the transaction fails when it is run at `H`.

| Case | Expected result |
| --- | --- |
| Anchor `H` | Blame |
| Anchor `H-1`, `H` changes nothing of the sender | Blame |
| Anchor `H-1`, `H` changes a storage slot of the sender | Drop without a run |
| Anchor `H-1`, `H` changes a Keystore row of the sender | Drop without a run |
| Anchor `H-1`, `H` only sends one wei to the sender | Blame |
| `tx.fees.max_fee` is zero | Blame |
| Anchor `H-1`, `H` contains a transaction that deploys the sender of a transaction with a deploy frame | Drop without a run |
| Anchor `H-1`, `H` deploys the authenticator that the run calls | Blame, since the transaction was not valid at `H-1` either |
| A payload that failed because its authenticator is missing, from another peer after a new head deploys the authenticator | Run again |
| Anchor `H-1`, the run reads a slot that validation is never permitted to read, and `H` changes that slot | Blame |
| Anchor is a child of `H` that the receiver has not seen | Held, handled again once the child is validated |
| Anchor is a hash of no block, and the receiver gets a new head during `MAX_HOLD_TIME` | Held, then blame |
| Anchor is a hash of no block, and the receiver gets no new head during `MAX_HOLD_TIME` | Held, then dropped |
| Anchor is a sibling of `H` whose access list the receiver has, neither block changes anything of the sender | Drop without a run |
| Anchor is a sibling of `H`, only the sibling's branch has the authenticator that the run calls | Drop without a run |
| Timestamp of the anchor 180 seconds before that of `H`, nothing of the sender changed | Blame |
| Timestamp of the anchor 181 seconds before that of `H` | Drop without a run |
| Anchor `H-1`, the access list of `H` is missing | Drop without a run |
| Anchor `H-1`, `H` pays a withdrawal to a sender whose balance is below `max_fee`, the prefix has 32 valid proofs | Drop before any proof is checked |
| A fork activates between the anchor and `H` | Drop without a run |
| The run executes `TIMESTAMP` after 99,000 gas, anchor `H` | Blame |
| The run returns without `APPROVE`, anchor `H` | Blame |
| The prefix fails in its deploy frame, anchor `H` | Blame |
| `tx.nonce` is too low, anchor `H` | Blame |
| Anchor `H-1`, deadline `MIN_VALIDITY` after the timestamp of `H-1` | Drop without a run |
| Anchor `H`, deadline one second less than `MIN_VALIDITY` after the timestamp of `H`, nothing of the sender changed | Blame without a run |
| `max_fee` below the node's minimum | Drop without a run |
| A payload in the recent failures cache, from another peer | Drop without a run, no blame |
| A blamed peer connects again and sends a frame transaction | Handled as from a peer on probation |
| Head changes to a child of `H` that includes the transaction, after step 2 passed at `H` | Drop without blame |
| Head changes during a run that fails at `H`, anchor `H`, the new head changes nothing of the sender | Blame after the restart |
| A message without frame transactions has a block hash as its anchor | Protocol violation |
| A transaction is removed for lack of space, then the sender sends another with the same nonce and fees before the deadline | Drop without a run |
| A peer on probation sends a transaction that passes | The budget is as before |
| A peer on probation, no budget left | Held, dropped after `MAX_HOLD_TIME` if there is still none |
| A peer that the node dialed, no probation budget left | Blame |
| Two peers deliver the same transaction, which is then included | Counts for the first peer only |
| A frame transaction with an empty anchor | Protocol violation |
| A frame transaction over an earlier version of `eth` | Protocol violation, drop without a run |

## Security Considerations

### Blaming honest peers

Take an honest peer that found a transaction valid at the anchor, and a receiver that reaches a run in step 8. All steps use the same head, and the same fork rules apply at the anchor and at that head. Both runs start with the same accessed addresses, since neither has a warm beneficiary. The anchor is the head or an ancestor of it. The sender's code, storage and Keystore state, and the code of the account it delegates to, did not change on the path. EIP-8141 permits a run to read no other storage. By induction over the run, each further contract that it calls existed at the anchor, or the call would have been a violation there, and its code is the same at the head. The rules on instructions forbid reading anything else that differs between the two blocks: the block context, balances and gas. The balance check of `APPROVE` passes for both, since both checked the balance against `max_fee`, which bounds the cost. Since `max_fee` is not zero, these checks also mean that the sender exists at both blocks. So the two runs are the same, and the peer would have seen the failure.

The nonce, the balance and the conditions of the expiry verifier and deploy frames are blamed only when the path did not change what they depend on, and the deadline only against the timestamp of the anchor. An attacker cannot use an honest peer to deliver a transaction that gets the peer blamed, as the honest peer validates what it relays and names the block that it used.

One rare case remains. An honest peer is blamed for an unknown anchor if it names a block that lost a reorganization and never reached the receiver.

This argument assumes that both clients implement the rules correctly.

### What an attacker can still do

| Attempt | Result |
| --- | --- |
| Leave out the anchor | Protocol violation |
| Name an old anchor | Dropped before any proof is checked |
| Name an anchor that does not exist | Held, then blamed without a run |
| Attach many valid proofs to a transaction whose sender changed | Dropped before any proof is checked |
| Use an earlier version of `eth` | Dropped, and the peer is disconnected |
| Name a real anchor for a failing transaction | Blamed after one run |
| Break a mempool rule late in the run | Blamed after one run |
| Hide the failure in a deploy frame | Blamed after one run |
| Change the sender's state, then send variants that passed before | Dropped by a lookup |
| Name an anchor on another branch | Dropped before any proof is checked |
| Resend a failed payload from other identities | Dropped by a lookup |
| Return with a new identity after each blame | Limited by the budget that peers on probation share |

The following costs remain:

- **The probation budget.** An attacker with many identities can keep it in use, which costs the node up to `PROBATION_RATE` failed runs and delays honest new peers. A node SHOULD also limit how often it accepts new inbound connections, in particular from one address range.
- **One failed run for each proven or dialed peer.** To prove an identity again, an attacker has to be the first to deliver `PROBATION_EXIT` more transactions that are included. They can be transactions of others, so a well-connected attacker earns this by relaying.
- **Memory and bandwidth.** A peer can make a node receive transactions that it drops, and hold up to `MAX_HELD_BYTES` for `MAX_HOLD_TIME`, after which the peer is blamed if the anchors do not exist. Existing limits on messages apply.
- **Transactions that become invalid.** An attacker can send valid transactions and then change the state of their senders in a block, or change it in each block to force nodes to run them again. This is not a failure of a peer. All mutable state that validation reads belongs to the sender, and a sender has one pending transaction, so each transaction that is invalidated or run again takes at least one write to the state of its sender. The attacker pays for each write on chain, and the cost grows in step with the effect. A change that lets one write affect the pending transactions of many senders would break this. `SETCODEFROM` ([EIP-8298](./eip-8298.md)) in a contract that many accounts delegate to is an example.
- **Transactions that expire unpaid.** An attacker with many funded accounts can let a transaction of each expire. `MIN_VALIDITY` limits how often each account can do so, and a node's minimum fees decide whether it runs the transaction at all.
- **Replacements.** Each replacement is a new valid transaction that nodes run, and at most one of them is paid for. The fee increase that EIP-8141 asks for limits their number, together with the balance of the sender.

### Client bugs

A client that evaluates one of these rules wrongly loses its peers, and an attacker who finds such a difference can trigger it with transactions that one client accepts and relays. This is the same risk as a consensus bug, and the remedy is the same: the client has to be fixed.

Clients should test the rules against each other with shared test vectors and generated transactions. They should first run this EIP on test networks in a mode that logs whom they would blame, and compare the logs between clients, before they disconnect anyone.

### Delayed transactions

Around a new block, honest transactions can be held or dropped because two nodes are on different heads. After a reorganization, transactions from peers on the other branch are dropped until both nodes have the same chain. A sender whose storage changes in every block is affected most, and only until a peer names an anchor that is the receiver's head. Someone who can write to the storage of an account can cause such drops, but not for peers on the same head.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
