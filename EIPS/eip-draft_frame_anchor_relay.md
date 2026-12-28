---
title: eth/XX - Anchored Frame Transaction Relay
description: Peers vouch for frame transactions at a named block, so a node runs account code only when a failure can be attributed
author: Alex Forshtat (@forshtat)
discussions-to: https://ethereum-magicians.org/t/placeholder/0
status: Draft
type: Standards Track
category: Networking
created: 2026-12-27
requires: 7928, 8070, 8141, 8571
---

## Abstract

A node that sends [EIP-8141](./eip-8141.md) frame transactions to a peer names an anchor: the hash of a recent block at which it vouches that every one of them is valid. The receiver runs a transaction's validation only if nothing that the validation depends on has changed between the anchor and its own head, and only if the anchor is on the same chain as that head. In that case both nodes compute the same result, so a failure is the sending peer's fault, and the receiver disconnects it. In every other case the receiver drops the transaction without running it. Peers that have not yet relayed useful transactions share a small budget of failed runs, and a peer that was disconnected starts among them again. The anchor adds less than 40 bytes to a message, whatever the number of transactions in it. This EIP replaces the peer handling rules of EIP-8141 and changes a few of its rules for the public mempool. It changes no consensus rule.

## Motivation

The validation prefix of a frame transaction runs code, up to `MAX_VERIFY_GAS` in the public mempool, and a transaction that fails validation pays no fee. A node that receives a failing transaction cannot tell two cases apart:

- an honest peer relayed a transaction that was valid at its head and became invalid before the receiver validated it;
- a malicious peer sent a transaction that never was valid, to make the receiver work.

EIP-8141 therefore forbids disconnecting a peer for a failure that depends on state, and recommends a rate limit. An attacker with many identities shares that limit with honest peers, so the limit either lets the attack through or holds back honest traffic.

Validation is deterministic given the state it reads. EIP-8141 restricts what the public mempool admits until all mutable state that validation reads belongs to the sender. Two nodes that agree on that state must agree on the result. What the receiver is missing is which state the peer validated against. A block hash says so in 32 bytes, and it covers all of the state, whatever validation reads.

An optional statement is not enough. If a node also ran transactions without one, an attacker would leave it out. This EIP therefore makes the statement a condition of running anything.

## Specification

The key words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT", "SHOULD", "SHOULD NOT", "RECOMMENDED", "NOT RECOMMENDED", "MAY", and "OPTIONAL" in this document are to be interpreted as described in RFC 2119 and RFC 8174.

### Parameters

| Name | Value | Meaning |
| --- | --- | --- |
| `ANCHOR_WINDOW` | `180` seconds | Largest distance between the anchor's timestamp and that of the receiver's head |
| `MIN_VALIDITY` | `180` seconds | Least time between the anchor's timestamp and the deadline of a transaction |
| `MAX_HOLD_TIME` | `12` seconds | How long a transaction waits for an unknown anchor |
| `MAX_HELD_BYTES` | `524288` | Bytes of waiting transactions per peer |
| `MAX_PEER_RUNS` | `1` | Transactions of one peer whose proofs or prefix are being checked at a time |
| `PROBATION_RATE` | `10` per second | Failed runs that all peers on probation share |
| `PROBATION_EXIT` | `10` | Included transactions that end a peer's probation |
| `REDIAL_DELAY` | `3600` seconds | How long a node does not dial a peer that it has blamed |

The values are provisional.

### Definitions

- The **validation prefix**, the **deploy frame**, the **expiry verifier frame** and the **payload hash** are as in EIP-8141. A **run** is the simulation of a validation prefix.
- The **anchor** of a message is the block whose hash the message names. The **head** is the receiver's canonical head block.
- The **path** between two blocks is the set of blocks on either branch after their latest common ancestor. If one block is an ancestor of the other, these are the blocks after the ancestor, up to and including the descendant. The path from a block to itself is empty.
- A **change** on a path is an entry in the `storage_changes`, `balance_changes`, `nonce_changes` or `code_changes` of the block-level access list ([EIP-7928](./eip-7928.md)) of a block on that path.
- The **sender's Keystore state** is the rows and the counts that the canonical Keystore of [EIP-8571](./eip-8571.md) holds for `tx.sender`. What this EIP says about the Keystore applies only where EIP-8141 permits the public mempool to call it during validation. Elsewhere no validation depends on it, and a node ignores its changes.
- A frame transaction is **valid at** a block if it passes every network rule below, evaluated against the state after that block and under the fork rules that are active at that block's timestamp.

### Messages

This EIP defines a new version of the `eth` protocol, `eth/XX`. It extends `eth/72` ([EIP-8070](./eip-8070.md)) and changes two messages:

- `Transactions (0x02)`: `[anchor, [tx₁, tx₂, ...]]`
- `PooledTransactions (0x0a)`: `[request-id: P, anchor, [tx₁, tx₂, ...]]`

`anchor` is a 32-byte block hash, or the empty string if the message contains no frame transaction. It makes no statement about other transaction types. The transaction lists and their encoding are as in the previous version of the protocol. Announcements do not change.

These are protocol violations:

- a message that is not encoded as above;
- a message that contains a frame transaction and has an empty `anchor`;
- a message that contains no frame transaction and has an `anchor` that is not empty;
- a frame transaction sent or announced over an earlier version of the protocol.

Frame transactions travel only over `eth/XX` or later. A node MUST NOT send or announce one over an earlier version. A node that receives one over an earlier version MUST drop it without running it, and MUST disconnect the peer.

A version of the protocol that also delivers frame transactions in another message MUST add an anchor to that message, with the same meaning. The proof wrappers of [EIP-8437](./eip-8437.md) are an example.

### Rules

#### Network rules

These rules are the same for every node. A violation at the anchor is the fault of the peer that sent the transaction. "Current" means in the state that the rule is evaluated against.

- **[NET-010]** The payload is correctly encoded and satisfies the static constraints of EIP-8141, and its chain ID is that of the network.
- **[NET-020]** The validation prefix satisfies the structural rules of EIP-8141's public mempool, including `MAX_VERIFY_GAS` and `MAX_VERIFY_STATE_GAS`, and `tx.fees.max_fee` is not zero.
- **[NET-030]** The claim of every proof frame holds.
- **[NET-040]** `tx.nonce` equals the sender's current nonce.
- **[NET-050]** The sender's current balance is at least `tx.fees.max_fee`.
- **[NET-060]** If the prefix has an expiry verifier frame, `EXPIRY_VERIFIER` holds the canonical code, and the deadline is at least `MIN_VALIDITY` after the timestamp of the block that the rule is evaluated at.
- **[NET-070]** If the prefix has a deploy frame, the state conditions of EIP-8141 for it hold.
- **[NET-080]** Every frame of the prefix succeeds, and the prefix ends with the sender's approval of both execution and payment.
- **[NET-090]** The run follows EIP-8141's rules on storage, instructions and calls, including those on calls to the Keystore where EIP-8141 permits them.
- **[NET-100]** The run starts without the block's beneficiary in the set of accessed addresses, and without another address in its place. No call in the prefix halts exceptionally, also when its caller handles the failure. A call to a precompile that fails counts as one that halts.

The network rules change only with a fork or with a new version of the `eth` protocol, so two peers always agree on them.

#### Local rules

These rules depend on a node's settings or on what its pool holds. A node MUST NOT blame a peer for a violation of one.

- **[LOC-010]** Minimum fees, including the comparison of `max_fee` with current base fees.
- **[LOC-020]** Pool capacity, duplicates, replacement, and the limit on pending transactions per sender.
- **[LOC-030]** Limits that a node sets below those of the network rules.
- **[LOC-040]** A deadline that is less than `MIN_VALIDITY` after the timestamp of the head, but at least `MIN_VALIDITY` after that of the anchor.
- **[LOC-050]** If the node removed a transaction with a deadline for lack of space, another transaction with the same sender and nonce that arrives before that deadline and does not satisfy the rules for replacing the removed one. A node SHOULD apply this rule.

A node MUST check its local rules before a run, and MUST NOT make one depend on the result of a run.

The pooled wrapper, the blob sidecar and its cells are outside the scope of this EIP. A node handles them as for other blob transactions, which includes disconnecting a peer that sends invalid ones.

### Sending

- A node MUST send a frame transaction only if its own validation shows that the transaction is valid at the anchor of the message. The validation can be one against an earlier block whose result still holds because none of its inputs changed.
- The anchor MUST be the node's head or an ancestor of it that the node has fully validated, and its timestamp MUST be at most `ANCHOR_WINDOW` before that of the node's head. It SHOULD be the node's current head. While a node still updates its pool for a new head, it can use the previous head for a message, if that is an ancestor of the new one.
- When the head changes, a node SHOULD use the block-level access lists of the path to update its pool. A transaction needs a new run only if the path has a change of the sender's code, storage or Keystore state, or of the code of another account or a storage slot that its last run accessed. For any other transaction, the node checks NET-040 to NET-070 at the new head, which needs no run. If the new head activates a fork, every transaction needs a new run.
- A node MUST NOT announce a frame transaction whose deadline is less than `MIN_VALIDITY` after the timestamp of its head. It SHOULD keep such a transaction in its pool until the deadline. If it removes a transaction with a deadline earlier for lack of space, LOC-050 applies.
- A node omits from a `PooledTransactions` message a requested transaction that is not valid at the anchor.
- A node MUST NOT send a new anchor for a transaction that it has already sent, unless the peer requests the transaction again.

### Receiving

A receiver handles each frame transaction in the order below. All steps for a transaction use the same head, the one with which the receiver began step 1, and the path to it. If the head changes before step 7, the receiver either finishes against that head or starts again at step 1 with the new one. Once it has begun step 7, it SHOULD finish against that head, so that a failed run always has its consequence. It MUST NOT combine checks made against different heads. A transaction that passes against a head that is no longer current is then revalidated like one in the pool, and a failure of that is not blamed.

"Drop" means that the receiver discards the transaction without blaming the peer. Outside the failure cache, it MUST NOT record a dropped transaction as invalid. Unless it drops the transaction because of a local rule or the failure cache, or `tx.nonce` is less than the sender's nonce at the head, it SHOULD remember the payload hash and the peers that announced or sent it, and request the transaction again shortly after, preferably from another of these peers. It SHOULD request the same payload from the same peer at most once per head.

1. **Anchor.** If the receiver does not know the anchor, has not validated it yet, or has validated it as a descendant of its head, it holds the transaction and does nothing else with it. It starts again at this step once it has validated the anchor and when its head changes. It drops the transaction after `MAX_HOLD_TIME`, or at once if the peer's held transactions would exceed `MAX_HELD_BYTES`. The anchor is **usable** if all of these hold, and otherwise the receiver drops the transaction:
   - the anchor is the head or an ancestor of the head;
   - the timestamp of the anchor is at most `ANCHOR_WINDOW` before that of the head;
   - the same fork rules are active at both;
   - the receiver has the block-level access list of every block on the path between them, and the receipts of each of these blocks whose list has a storage change of the Keystore.
2. **Sender.** If the payload cannot be decoded far enough to read `tx.sender`, continue with step 5. If the path has a change of the sender's nonce, code or storage, or of the sender's Keystore state, drop.
3. **Known failure.** If the payload hash is in the failure cache, drop. If the receiver is checking the same payload for another peer, wait for the result first.
4. **Local rules.** If a local rule is violated, drop.
5. **Format.** Check NET-010 and NET-020. On a violation, blame the peer.
6. **State.** Drop if the path has a change of
   - the code of the account that the sender delegates to; or
   - the code at `EXPIRY_VERIFIER` or `FACTORY_ADDRESS`, and the prefix has an expiry verifier frame or a deploy frame, respectively.

   Then check NET-040 to NET-070 at the head. On a violation of NET-050, drop if the path has a change of the sender's balance. NET-060 compares the deadline with the timestamp of the anchor, since LOC-040 covers the head. On any other violation, blame the peer.
7. **Proofs.** If the peer is on [probation](#probation), take one run from the shared budget. If none is left, hold the transaction as described there. Then check NET-030. On a violation, add the payload hash to the failure cache and blame the peer.
8. **Run.** Run the prefix against the state at the head, and end the run at the first violation of NET-080 to NET-100. If there is none, the transaction passes, and a run that was taken from the shared budget is returned to it. Otherwise add the payload hash to the failure cache and blame the peer.

A node MAY carry out steps 7 and 8 in parallel, if the outcome is the same as in this order. In particular, a violation of NET-030 takes precedence over any result of the run.

What a run accesses is what EIP-7928 would record for it, including in calls that revert. When the anchor is the head, the path is empty, and the steps that look for changes on it do nothing.

A node MUST NOT run a frame transaction that it received from a peer in any other way in order to admit it to its pool. How a node revalidates the transactions that it has admitted does not change, and a failure then is never blamed. A node MUST NOT check proofs or run prefixes for more than `MAX_PEER_RUNS` transactions of one peer at a time.

The **failure cache** holds the payload hashes of transactions that failed in step 7 or 8. These failures do not depend on the anchor. A violation found in an earlier step MUST NOT be cached. It is cheap to find again, and can depend on state for which the entry would not be removed. An entry stays for `ANCHOR_WINDOW`. The receiver removes it earlier if a new head activates a fork, or if the path from the head against which the transaction failed to the current head has a change of the sender's nonce, balance, code, storage or Keystore state, or of the code of another account or a storage slot that the failed run accessed. An entry for a violation of NET-030 depends on no state, and only a fork removes it early.

An EIP that lets validation in the public mempool depend on other state that can change between the anchor and the head MUST add that state to steps 2 or 6. If only the run shows which state that is, the EIP MUST define how a node handles a failure that such a change can explain.

### Probation

A peer is on **probation** until it has shown that it relays useful transactions. All peers on probation share one budget of failed runs, so that new identities do not add work.

- A node MUST limit the failed runs that peers on probation cause together, whatever their number. It takes a run from the budget before it checks the proofs, since the result is not known then, and returns it if the transaction passes. It SHOULD allow `PROBATION_RATE`, and SHOULD NOT let more than one second of unused budget build up.
- A peer that the node dialed itself is not on probation.
- A peer SHOULD leave probation once `PROBATION_EXIT` frame transactions have been included in the canonical chain that the node admitted from this peer first. Each transaction counts for one peer only.
- A node SHOULD NOT dial a peer within `REDIAL_DELAY` after it blamed the peer. Otherwise it does not have to remember a peer after it disconnects. A peer that connects again starts with a count of zero.
- If no budget is left, the node SHOULD hold the transaction, within the limits of step 1, instead of dropping it. When budget becomes available, it SHOULD pick an address range at random, then a peer within it, and then the oldest transaction that it holds from this peer. It handles this transaction again from step 1. The time that a transaction is held counts from its arrival.

Probation is local to a node. It never causes blame, and it does not limit announcements or other transaction types.

### Peer handling

This section replaces the section "Peer Handling" of EIP-8141.

- A node MUST disconnect a peer that commits a protocol violation.
- To **blame** a peer means to disconnect it because of a transaction that it sent. A node MUST do so wherever this EIP says that it blames the peer, and there is no exception. The node discards everything that it holds or has queued from the peer.
- Apart from protocol violations, a node MUST NOT blame or disconnect a peer for a drop or a violation of a local rule, and an announcement alone is never a reason for blame.

### Keeping the path

A node SHOULD keep the block-level access lists of all blocks whose timestamp is within `ANCHOR_WINDOW` of its head. A node that lacks some of them, for example after a restart, treats the anchors that need them as not usable. An anchor that is the head needs none.

The access list of a block shows that the Keystore's storage changed, but not for which account, since the slots are hashes. A node finds the accounts from the events `SignerAdded` and `SignerRemoved` of the canonical Keystore, which name the account. EIP-8571 requires one for every change of a row. A node therefore SHOULD also keep these events, or the receipts that contain them, for the same blocks, including those on other branches. The count of rows in the access list is no substitute, because a transaction that replaces a row leaves it unchanged.

## Rationale

### Why a block hash

The receiver needs to know whether it would compute the same result as the peer. An earlier proposal by Csaba Kiraly, "eth/XX - Relay Frame Validity Conditions", first showed how to attribute a failure this way, and this EIP follows its structure. There, the peer sends with each transaction the storage slots and code addresses that its validation read, and a hash of their values. The receiver compares the values with its own state.

A block hash states the same with less:

- **It is complete.** The state root in the block commits to every account and slot. A new kind of input, such as a Keystore row, needs no change to the message.
- **It is small.** One hash serves all transactions of a message. It adds 33 bytes to `PooledTransactions`, and 35 to 37 bytes to `Transactions`, which gets an outer list. A list of slots and addresses costs from about 60 bytes for a transaction of an account without code to several kilobytes in the worst case.
- **It leaves less to disagree on.** With lists, a difference between two clients in which reads they record can by itself make an honest peer look at fault. Here, blame does not depend on any record of a run.

The price is that the receiver has to know the block. Values can be compared across any two states, also after a reorganization, while an unknown anchor makes the transaction wait, and one on another branch gets it dropped. Nodes are on different heads for a short time around each new block. A transaction that is dropped then can be fetched again.

### Why nothing runs without a usable anchor

A malicious peer chooses what it sends. If a missing or unusable anchor led to a run under a rate limit, every attacker would use that path. With this rule, an anchor that is false, old or unknown gets the transaction dropped before any proof is checked. Honest peers lose little by it, since they revalidate their pool at each head and can name it.

### Why no old state is needed

The receiver never runs a transaction against the anchor's state. It only needs to know what changed since, and the block-level access lists of the last three minutes say so. That is about 15 blocks of 12 seconds. At the average of about 90 KiB that EIP-7928 reports for a compressed list, they take about 1.4 MB, or more if they are kept uncompressed, and EIP-7928 already requires nodes to keep them for much longer. A node can keep an index from an address to the last block that changed it, which turns the checks into lookups.

A node without any of these lists can still take part. It accepts the anchor that is its own head.

### Why state is checked before proofs

Proofs can take nearly all of `MAX_VERIFY_GAS`, and `tx.sender` is not authenticated until the prefix has run. An attacker could otherwise name any account whose balance has just changed, for example that of a recipient of withdrawals, attach many valid proofs, and have the transaction dropped without blame after all of them were checked. With the state checked first, every drop for changed state comes before the expensive work, and a transaction whose proofs are checked can only pass or get the peer blamed. The checks before the proofs read a few accounts.

### Why changed state means drop

[ERC-7562](./eip-7562.md) has peers send the block hash that a user operation was verified against. If the operation fails at the receiver's head, the receiver retries it at that block, and disconnects the peer only if it fails there too. This leaves a gap. An attacker changes the state of one account in one block. Every transaction of that account that passes before the change and fails after it then costs the receiver two runs, and nobody is to blame. There is no limit to how many such transactions the attacker can make. Checking for changes first makes each of them cost a lookup.

The check before the run looks at all storage of the sender, since the slots that a run will read are not known yet. It can drop a transaction whose own inputs did not change. That only happens when the anchor is not the head, and a later request solves it.

A change of balance alone does not count, as long as the balance still covers `max_fee`. Otherwise anyone could delay the transactions of an account by sending it one wei in each block.

### Why a transaction needs a minimum validity

A transaction that expires before a block includes it costs its sender nothing, and the sender can then send another one. With a deadline a few seconds ahead and a low tip, one account could make every node run its code again and again for free. `MIN_VALIDITY` gives builders time to include the transaction, and limits how often an account can repeat this. The check needs no run.

The sender of a message measures from the anchor, so the rule gives both peers the same result, and a violation is the peer's fault. A transaction that crosses the limit on the way is dropped without blame. A wallet should set the deadline later than `MIN_VALIDITY` requires, so that the transaction has time to spread. A transaction that needs a shorter deadline can go to a builder directly.

A low tip is not a violation. Each node decides for itself which tips are worth a run (LOC-010).

### Why the window is three minutes

Honest peers are rarely more than a block or two apart. The window leaves room for missed slots and slow nodes at little cost, since a longer window causes no more work that goes unblamed. It is measured between the timestamps of two blocks, so that clocks do not matter and a chain that stalls does not make its own head too old. It is an upper limit. A receiver that lacks part of it drops more transactions, so a sender should name its newest head.

### Why the prefix must not depend on the proposer

The beneficiary of a block is warm from the start of a transaction ([EIP-3651](./eip-3651.md)). An access to it costs less, and a call that receives less gas can run out of it and change the result. Two nodes that simulate with different beneficiaries could then disagree on the same state. NET-100 removes the difference.

### Why failures of mempool rules are blamed too

If only failures by consensus were blamed, an attacker would spend nearly all of `MAX_VERIFY_GAS` and then execute a forbidden instruction, or return without approval. The network rules are therefore part of what a peer vouches for. ERC-7562 makes the same distinction between network-wide rules, which hurt the reputation of a peer, and local rules, which do not.

### Why the anchor must be on the receiver's chain

A run can call contracts that are known only after the run, such as an authenticator of the Keystore. On one chain, the code of a deployed contract does not change, so a contract that a run used at the anchor is the same at every later block. On another branch it can be missing. An honest peer would then send a transaction that is valid on its branch and fails on that of the receiver. The block hash shows that the anchor is on another branch, so the receiver drops the transaction without a run.

Every failed run is therefore the fault of the peer, and no failure needs an exception. The cost is that nodes on different branches do not relay frame transactions to each other until they agree on the head. Such a transaction can be fetched again.

This relies on EIP-8141, which lets validation read only state that steps 2 and 6 check before the run, and code that does not change. Storage that many senders share would break it, as would an instruction that changes the code of a deployed contract, such as `SETCODEFROM` ([EIP-8298](./eip-8298.md)). An honest peer could then be blamed for a change in the latest block. An EIP that permits either in the public mempool has to add a rule for it.

### Why new peers share a budget

Blame costs an attacker an identity, and identities are free. A limit for each peer, or an equal share for each peer, grows with the number of identities. A budget that all unproven peers share does not.

A peer leaves probation with transactions that were paid for on chain, not with time, since waiting is free too. Any failed run gets the peer disconnected, and it loses its count. The failed runs that a node performs are therefore at most those of the shared budget, one for each time that it dials a peer, and one for every `PROBATION_EXIT` included transactions. This needs both limits on the count: if a transaction counted for every peer that delivers it, or if a peer kept its count after a failed run, one set of payments would buy many failed runs.

An attacker can use up the budget. Honest peers on probation then wait, but transactions still arrive through dialed and proven peers. Transactions are held rather than dropped when the budget is used up, since otherwise the peer that sends most often gets nearly all of it. Picking by address range keeps an attacker with many identities on few ranges from taking the whole budget. It does not help against one with many ranges.

Runs that pass are returned to the budget. A valid transaction is work that the node does anyway, since its other peers deliver the transaction too. If it counted, an attacker could use up the budget with valid transactions and never be blamed.

At `MAX_VERIFY_GAS`, 10 failed runs per second are 1,000,000 gas per second. How a peer proves itself does not affect other nodes, so this EIP requires only that the budget exists.

### Why there is no exception for client bugs

A client that evaluates the network rules differently from its peers disconnects them, or is disconnected by them. This is intended. The network rules are as much a part of the protocol as the encoding of a message, and a node that does not follow them has no place in the public mempool. A limit on disconnects would protect the faulty client at the expense of the others, and would let an attacker stay connected once it is reached.

A node does not have to refuse connections from identities that it has blamed. A new identity is free, so a blamed one is worth no less. Dialing is different, since a dialed peer is not on probation. The node chooses whom it dials, so it waits before it dials such a peer again.

### Why one anchor per message

The transactions of a message were validated at different times, but this does not call for different anchors. An anchor says where a transaction is valid, not where it was run. With the access list of a new block, a node moves almost all of its pool to the new head by lookups.

What remains are the transactions whose sender's code or storage changed, or that use other code that changed. An older anchor does not help them. A receiver at the new head finds the same change on the path, and drops most of them without a run. An older anchor would only help with receivers that have not reached the new head yet, which is a short time. A list of anchors, or one for each transaction, would make every message more complex for that.

### Why the delivery messages

A node validates a transaction after it has received it in full, and both messages that deliver transactions carry the anchor. Announcements go to many more peers, and an anchor there would save nothing that the receiver can check before it knows the sender.

## Backwards Compatibility

This EIP changes two messages of `eth/72` in a new version of the protocol. If other versions are adopted first, the change applies to the latest of them in the same way. Other transaction types travel over earlier versions as before. Frame transactions travel only over the new version, so clients need to support it when EIP-8141 activates. If earlier versions carried frame transactions without an anchor, an attacker would use them.

This EIP changes the following rules of EIP-8141 for the public mempool. All others stay as they are.

- The section "Peer Handling" is replaced.
- A node checks the sender's state before the proofs. The section "Validation Prefix" has the opposite order.
- A transaction is relayed only if its deadline is at least `MIN_VALIDITY` ahead. EIP-8141 only requires that the deadline has not passed.
- `max_fee` is not zero.
- NET-100 applies.

Expiring nonces ([EIP-8266](./eip-8266.md)) require a deadline at most 60 seconds ahead. Transactions that use them cannot satisfy NET-060, so the public mempool does not relay them. They are the case that `MIN_VALIDITY` is meant to exclude: they expire at no cost to the sender shortly after every node has run them.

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
| Anchor is a child of `H` that the receiver has validated, but that is not its head yet | Held, handled again when the head changes |
| Anchor is a hash of no block | Held, dropped after `MAX_HOLD_TIME` |
| Anchor is a sibling of `H` whose access list the receiver has, neither block changes anything of the sender | Drop without a run |
| Anchor is a sibling of `H`, only the sibling's branch has the authenticator that the run calls | Drop without a run |
| Timestamp of the anchor 180 seconds before that of `H`, nothing of the sender changed | Blame |
| Timestamp of the anchor 181 seconds before that of `H` | Drop without a run |
| Anchor `H-1`, the access list of `H` is missing | Drop without a run |
| Anchor `H-1`, `H` changes storage of the Keystore, the receipts of `H` are missing | Drop without a run |
| Anchor `H-1`, `H` pays a withdrawal to a sender whose balance is below `max_fee`, the prefix has 32 valid proofs | Drop before any proof is checked |
| A fork activates between the anchor and `H` | Drop without a run |
| The run executes `TIMESTAMP` after 99,000 gas, anchor `H` | Blame |
| The run returns without `APPROVE`, anchor `H` | Blame |
| The prefix fails in its deploy frame, anchor `H` | Blame |
| `tx.nonce` is too low, anchor `H` | Blame |
| Anchor `H-1`, deadline `MIN_VALIDITY` after the timestamp of `H-1` | Drop without a run |
| Anchor `H`, deadline one second less than `MIN_VALIDITY` after the timestamp of `H`, nothing of the sender changed | Blame without a run |
| `max_fee` below the node's minimum | Drop without a run |
| A payload in the failure cache, from another peer | Drop without a run, no blame |
| A blamed peer connects again and sends a frame transaction | Handled as from a peer on probation |
| Head changes to a child of `H` that includes the transaction, after step 2 passed at `H` | No blame. The transaction is dropped, or passes at `H` and fails the revalidation |
| Head changes during a run that fails at `H`, anchor `H` | Blame |
| A transaction with a used nonce is dropped | Not requested again |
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

This argument assumes that both clients implement the network rules correctly.

### What an attacker can still do

| Attempt | Result |
| --- | --- |
| Leave out the anchor | Protocol violation |
| Name an old, unknown or false anchor | Dropped before any proof is checked |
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
- **Memory and bandwidth.** A peer can make a node receive transactions that it drops, and hold up to `MAX_HELD_BYTES`. Existing limits on messages apply.
- **Transactions that become invalid.** An attacker can send valid transactions and then change the state of their senders in a block, or change it in each block to force nodes to run them again. This is not a failure of a peer. All mutable state that validation reads belongs to the sender, and a sender has one pending transaction, so each transaction that is invalidated or run again takes at least one write to the state of its sender. The attacker pays for each write on chain, and the cost grows in step with the effect. A change that lets one write affect the pending transactions of many senders would break this. `SETCODEFROM` ([EIP-8298](./eip-8298.md)) in a contract that many accounts delegate to is an example.
- **Transactions that expire unpaid.** An attacker with many funded accounts can let a transaction of each expire. `MIN_VALIDITY` limits how often each account can do so, and a node's minimum fees decide whether it runs the transaction at all.
- **Replacements.** Each replacement is a new valid transaction that nodes run, and at most one of them is paid for. The fee increase that EIP-8141 asks for limits their number, together with the balance of the sender.

### Client bugs

A client that evaluates a network rule wrongly loses its peers, and an attacker who finds such a difference can trigger it with transactions that one client accepts and relays. This is the same risk as a consensus bug, and the remedy is the same: the client has to be fixed.

Clients should test the network rules against each other with shared test vectors and generated transactions. They should first run this EIP on test networks in a mode that logs whom they would blame, and compare the logs between clients, before they disconnect anyone.

### Delayed transactions

Around a new block, honest transactions can be held or dropped because two nodes are on different heads. After a reorganization, transactions from peers on the other branch are dropped until both nodes have the same chain. A sender whose storage changes in every block is affected most, and only until a peer names an anchor that is the receiver's head. Someone who can write to the storage of an account can cause such drops, but not for peers on the same head.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
