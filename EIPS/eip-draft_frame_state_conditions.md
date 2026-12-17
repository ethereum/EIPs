---
title: State Conditions for Frame Transactions
description: A frame transaction declares the storage values, ranges and code its validation reads, and the protocol checks them
author: Csaba Kiraly (@cskiraly)
discussions-to: https://ethereum-magicians.org/t/placeholder/0
status: Draft
type: Standards Track
category: Core
created: 2026-12-17
requires: 8141
---

## Abstract

This EIP adds a condition frame to [EIP-8141](./eip-8141.md) frame transactions. In it, a transaction declares the inputs of its validation: exact values and ranges of its sender's storage slots, and the code hashes of the accounts whose code its validation runs or reads. The protocol checks the declaration natively, before the sender's own validation, and a block can include the transaction only while it holds. In the public mempool, a validation that runs account code must read nothing beyond what its transaction declares. Its outcome then depends only on the transaction, its declared state, the fork rules and a few inputs that nodes check themselves. A node rechecks such a pending transaction by comparing values instead of running its validation, keeps it while a value moves within a declared range, and may disconnect a peer that sends it a transaction which fails while its declared state holds.

## Motivation

A frame transaction's validation prefix runs code, and its outcome depends on the state that the prefix reads. A node learns that state by running the prefix: it records the sender's slots that the prefix read, and after each block it runs the prefix again for the transactions whose recorded slots the block changed. Running the prefix does not tell a node three things.

- **Whether the outcome depends only on a range.** Code that reads a value can branch on any bit of it. Take a smart account that gives its session keys an allowance. A payment checks that its amount fits in what is left. Every transaction that changes what is left, including one that adds to it, makes a node validate again every pending payment that read it, although each stays valid while its own amount fits.
- **Whether a peer forwarded a failing transaction in good faith.** A receiver that finds a forwarded transaction invalid cannot tell a peer that forwards transactions failing on their own inputs from one that validated against older state. A condition sent from peer to peer alongside the transaction can tell them apart, but a peer can send an empty condition or one that does not match, and neither is blamed.
- **What a transaction depends on before running it.** A mempool that wants to admit several pending transactions of one sender, or validations that read beyond the sender's storage, needs to know which slots each depends on, to bound how many transactions one write can invalidate.

Declared inputs answer all three. When a transaction declares every slot and code hash its validation uses, and its validation reads nothing else, the outcome is a function of the transaction and its declared state. A node then rechecks the transaction by reading the declared slots and code hashes. A range lets the value move without a new run. A failure while the declared state holds is a property of the transaction, whoever forwarded it. The dependencies are known before execution.

Today the first point costs little: EIP-8141's public mempool should keep at most one pending transaction per sender, and validation may read only the sender's storage, so few transactions change what a pending transaction read. It costs more where several transactions of one sender are pending at once. [EIP-8250](./eip-8250.md) gives frame transactions keyed nonces, so that a shared sender, a smart wallet's session keys or a relayer can send independent transactions, and it leaves to future mempools the admission of concurrent transactions from the same sender. The second point matters now: every node that relays frame transactions is exposed to peers that send transactions failing validation.

## Specification

The key words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT", "SHOULD", "SHOULD NOT", "RECOMMENDED", "NOT RECOMMENDED", "MAY", and "OPTIONAL" in this document are to be interpreted as described in RFC 2119 and RFC 8174.

### Parameters

| Name | Value |
| --- | --- |
| `CONDITION_VERIFIER` | `TBD` |
| `MAX_CONDITIONS` | `64` |
| `FORK_MARGIN` | `120` seconds |

`CONDITION_VERIFIER` is an address without code that is neither a precompile, a protocol verifier, `ENTRY_POINT` nor `EXPIRY_VERIFIER`. The protocol never runs code at it.

### Condition frame

A frame with mode `VERIFY` whose `frame.target` is explicitly `CONDITION_VERIFIER` is a **condition frame**. A transaction is invalid unless each condition frame satisfies all of the following:

- `frame.flags == 0`, `frame.value == 0` and `frame.limits.state == 0`;
- the transaction has no other condition frame;
- only proof frames and expiry verifier frames come before it;
- `frame.data` is a valid condition list.

A condition frame is part of the validation prefix, and it counts like any frame toward `MAX_FRAMES`, the transaction's gas limits and the public mempool's `MAX_VERIFY_GAS`. For EIP-8141's structural rules of the public mempool, including the recognized prefixes and the position of a `deploy` frame, it is skipped, like proof frames and the expiry verifier frame.

### Condition list

`frame.data` is the canonical RLP encoding of a list of 1 to `MAX_CONDITIONS` conditions, each one of:

```
[0, key: B_32, value: B_32]             the storage slot key of tx.sender holds value
[1, key: B_32, lo: B_32, hi: B_32]      the storage slot key of tx.sender holds v with lo <= v <= hi
[2, address: B_20, code_hash: B_32]     the code hash of address is code_hash
```

The first two are **storage conditions**: an **exact** and a **bounded** one. The third is a **code condition**. The tag is an RLP unsigned integer, so tag `0` is encoded as `0x80`. Values and bounds are compared as unsigned big-endian 256-bit integers. The **code hash** of an address is the `keccak256` of the code stored at it: of the empty string for an account without code, whether or not the account exists, and of the delegation indicator for a delegated account. Unlike `EXTCODEHASH` (`0x3f`), it does not tell an account without code from one that does not exist.

A condition list is valid only if it is canonical RLP with no trailing bytes, every condition has a known tag and exactly the fields above at exactly their widths, `lo <= hi` in every bounded condition, no storage key appears in more than one storage condition, and no address appears in more than one code condition. Checking this needs no state.

### Execution

When the processing of a frame transaction begins, `CONDITION_VERIFIER` is added to `accessed_addresses`, as the precompiles are.

The protocol executes a condition frame natively, in place of EIP-8141's dispatch on the target's code:

1. It takes the entry charge of any frame, which is a warm access to `CONDITION_VERIFIER`.
2. For each condition in order, it charges from the frame's execution gas what `SLOAD` (`0x54`) of `tx.sender`'s slot `key` would charge, for a storage condition, or what `EXTCODEHASH` of `address` would, for a code condition. These are cold or warm charges under the active access-cost rules. It marks the slot or the address as accessed, as those instructions do. If the gas does not cover a charge, the frame halts exceptionally before that read.
3. After all charges, it evaluates every condition against the state at the frame's entry.
4. If every condition holds, the frame returns successfully, with no return data, no logs and no state gas used. Otherwise it reverts.

As for any `VERIFY` frame, a condition frame that reverts or halts makes the transaction invalid. The frame approves nothing and has no effect besides its charges and the accessed set. In an [EIP-7928](./eip-7928.md) block-level access list, `CONDITION_VERIFIER` is recorded as any frame's target is, and the frame's reads as those of `SLOAD` and `EXTCODEHASH` would be.

EIP-8141's signature hash covers the condition frame unchanged, as it covers every frame other than proofs. An authorization over that hash, such as the default code's or the canonical paymaster's, commits to the conditions. An account that authenticates some other message must bind the condition frame itself if it relies on the conditions.

### Public mempool rules

These rules add to EIP-8141's public mempool rules and do not affect consensus.

- **Validation environment.** A node runs a validation prefix, for admission and for rechecks, in the block environment of the block it validates for, except that the coinbase is `tx.sender`.
- **Protocol-defined frames.** A condition frame is a protocol-defined frame, in EIP-8141's "Direct Evaluation of Protocol-Defined Frames" and in the rules below. Its state dependencies are the slots and code hashes in its conditions.
- **Code set.** The code set of a validation is the set of addresses whose code it used, also in calls that later revert:
  - each frame's resolved target, other than `CONDITION_VERIFIER`;
  - each address it calls;
  - each address whose code it reads through `EXTCODESIZE` (`0x3b`), `EXTCODECOPY` (`0x3c`) or `EXTCODEHASH`;
  - the address an [EIP-7702](./eip-7702.md) delegation designates, for each frame or call that runs that code;
  - each address whose code a precompile reads, as `ecRecover` does under [EIP-8151](./eip-8151.md).

  A precompile or a protocol verifier that is only called, or only a frame's target, is not in it. Neither are the reads of the condition frame, nor the target, the helper and the reads of a canonical paymaster's `pay` frame.
- **Code conditions.** A transaction MAY have a code condition only for an address in its validation's code set. A node MUST refuse a transaction with any other code condition.
- **Eligible validations.** A validation is **eligible** when it:
  - has no `deploy` frame;
  - follows EIP-8141's validation trace rules;
  - runs no `CALLCODE` (`0xf2`) with a non-zero value;
  - reads by `SLOAD`, in any call context and also in calls that later revert, only slots of `tx.sender` under exact conditions, and none under bounded conditions;
  - reads by `EXTCODEHASH` no address whose code condition names the code hash of the empty string;
  - has a code condition for every address in its code set, other than `EXPIRY_VERIFIER` in an expiry verifier frame that runs EIP-8141's canonical expiry code.
- **Declared inputs required.** A node MUST refuse a transaction whose validation prefix has no `deploy` frame, has a frame that is not protocol-defined, and is not eligible. After the checks that need no state and the claims of protocol verifiers, a node MAY refuse a transaction without running its prefix when the prefix has no `deploy` frame, a frame of the prefix targets an account that has code at the node's head and is neither the canonical expiry verifier nor a canonical paymaster instance, and the resolved target of some frame of the prefix has no code condition and is none of `CONDITION_VERIFIER`, a protocol verifier, a precompile, the canonical expiry verifier and a canonical paymaster instance. A transaction whose prefix has a `deploy` frame, or consists only of protocol-defined frames, is admitted and rechecked as EIP-8141 specifies, with its conditions among its dependencies.
- **New senders.** If `tx.sender` does not exist at the node's head, the prefix has no `deploy` frame and the transaction selects no EIP-8250 nonce keys, a node MUST refuse the transaction without running its prefix when the frame of its recognized prefix that approves payment, `self_verify` or `pay`, has a state limit below `STATE_BYTES_PER_NEW_ACCOUNT * CPSB`. The payment approval would halt at that head.
- **Rechecks.** For an eligible transaction, after a block that changes a slot or code hash named in its conditions, a node reads them again, keeps the transaction while they all hold, and drops it when one doesn't. This replaces EIP-8141's rerun of the validation prefix when a block touches the transaction's dependencies. The node still rechecks, as EIP-8141 specifies, the nonce (under EIP-8250, the selected nonce sequences), the fee caps, the payer's balance and exposure, a canonical paymaster's canonical code and tracked state, and the expiry. It runs the prefix again when `tx.sender` starts or stops existing, and, under EIP-8250, when the sender's legacy nonce changes and validation read it through `TXPARAM` (`0xb0`) parameter `0x0C`. It runs the prefix of every pending transaction again when the block it validates for moves to other fork rules, in either direction.
- **Canonical paymaster.** A canonical paymaster's `pay` frame stays exempt from these rules, as from EIP-8141's trace rules, and its state is tracked under EIP-8141's paymaster rules.

### Peer rule

A node that receives a frame transaction from a peer, in a `Transactions` or `PooledTransactions` message, MAY disconnect the peer if all of the following hold:

1. the validation prefix has no `deploy` frame, and the resolved target of each of its frames is `CONDITION_VERIFIER`, a protocol verifier, a precompile, `EXPIRY_VERIFIER` in an expiry verifier frame, a canonical paymaster instance in a `pay` frame, or an address with a code condition;
2. no fork activates from `FORK_MARGIN` before the timestamp of the node's head to `FORK_MARGIN` after the time of its clock;
3. the transaction passed the checks before and outside its validation prefix: the static checks, the recognized prefixes and the declared limits; the claims of protocol verifiers; the sender's nonce; the new-sender check; the fee caps against the base fees of the block the node validates for; the payer's balance against the transaction's `max_cost` at those base fees, and the payer's exposure; a canonical paymaster's canonical code and tracked state; and the expiry deadline;
4. every condition of the transaction holds at the node's head;
5. the node's validation of the transaction, up to the point where it failed, is eligible, read no `TXPARAM` parameter `0x0B` (the state gas left) after the payment approval, and, under EIP-8250 with nonce keys selected, read no `TXPARAM` parameter `0x0C` (the legacy nonce);
6. the validation fails by consensus: a `VERIFY` frame of the prefix, other than a canonical paymaster's `pay` frame, reverts or halts exceptionally.

A node MUST NOT disconnect a peer for any other failure under this rule, and in particular not for a refusal under "Declared inputs required" or "New senders". It applies the rule only to peers that use a version of the `eth` protocol introduced at or after the fork that activates this EIP, which apply the public mempool rules above.

A node MUST NOT send a frame transaction with a condition frame in a `Transactions` or `PooledTransactions` message while a fork activates between the timestamp of its head and the time of its clock.

## Rationale

### Why declared inputs

Validation is deterministic given what it reads. EIP-8141's trace rules already ban the block context, `BALANCE` (`0x31`) and `SELFBALANCE` (`0x47`), and allow `SLOAD` only of `tx.sender`'s storage. What remains are the sender's slots, the code of the accounts that validation runs or reads, and a few inputs that nodes check outside the prefix, such as the nonce and the payer's balance. Declaring the slots and the code turns validation into a function of the transaction, its declared state and those checked inputs. The protocol checks the declaration, so a transaction whose declared state no longer holds is invalid. The public mempool requires the declaration to be complete, so a node knows that nothing else matters.

### Why a native frame

The sender's own code can read its storage and check it, but then the check is part of the code whose dependencies a node learns only by running it. A contract other than `tx.sender` that a frame targets runs in its own storage context and cannot read `tx.sender`'s storage. A check of the sender's storage that does not depend on the sender's code needs the protocol. A native frame follows the pattern of the protocol verifiers: the protocol recognizes the frame by its target and evaluates it without the EVM, and it is part of the frame list that the signature hash covers. It runs before the sender's own validation, and it states the conditions in the transaction, where a node can read them before running anything.

### Why bounded conditions need no new opcode

Validation code that reads a value with `SLOAD` can branch on any bit of it, so a node cannot tell from one run that the outcome depends only on a range. For a bounded condition, the protocol checks the bound, and the validation must not read the slot at all, in any call context. A transaction that needs the bound to hold, for example "the remaining allowance is at least this payment", states it as a bounded condition. Its validation code checks, through `FRAMEPARAM` (`0xb3`) and `FRAMEDATALOAD` (`0xb1`), that the frame at a known index is the condition frame, by its mode and target, and that the condition at a known position in its data has the expected tag, key and bounds. A byte pattern found at some other offset proves nothing, since a value can contain it. A payment of an amount `A` needs a lower bound of at least `A`. The outcome then depends on the range alone by construction. The test cases below give the offsets for one such list. The opcodes proposed for bounded storage credit and debit, `SCREDIT` and `SDEBIT`, write storage and halt in a static context, so a `VERIFY` frame cannot use them.

### Why charges follow `SLOAD` and `EXTCODEHASH`

The frame does the reads those instructions do, so it pays what they would, under whatever access-cost rules are active. Its target is warm from the start, as the precompiles are: the entry charge prices reading the target's code, and the protocol reads no code at `CONDITION_VERIFIER`. A first storage condition thus costs 2,100 gas, plus 100 for the entry and EIP-8141's per-frame cost of 475, and whether `CONDITION_VERIFIER` is the coinbase changes nothing. Marking the slots as accessed means that the validation's own `SLOAD` of an exactly fixed slot pays the warm price, so a transaction pays for a cold read once. `MAX_CONDITIONS` bounds the frame in consensus. The public mempool's `MAX_VERIFY_GAS` bounds it further: at today's cold prices, at most 47 storage conditions fit in 100,000 gas, and fewer fit beside a real prefix.

### Why a fixed validation environment

The coinbase is warm from the start of a transaction ([EIP-3651](./eip-3651.md)), so an access to it costs less, and a later frame can read the difference through `FRAMEPARAM`. If the public mempool validated with the coinbase of each head, eligibility would have to exclude validations that access it. A block producer could then set its fee recipient to an address that many validations use, such as a common wallet implementation, and make all of them ineligible at once. With the coinbase set to `tx.sender`, which is warm anyway, the outcome does not depend on any block's fee recipient. A transaction that accesses the fee recipient of the block that includes it can still behave differently there, and the block's builder finds that out when it simulates the transaction, as for any transaction.

### Why code conditions

The trace rules let validation call any existing contract or precompile without an EIP-7702 delegation, and frames may target delegated accounts. Under [EIP-8298](./eip-8298.md), a contract whose code contains `SETCODEFROM` (`0xa7`) can adopt other code without any storage change. A frame that targets an account without code runs the default code until the account installs a delegation. A delegated account runs the code its delegation designates. A code condition on every address whose code validation used makes the outcome of an eligible validation depend only on the conditions, the transaction and what the pool rechecks.

A code condition commits code, not existence. `tx.sender` is in every code set, and a sponsored first transaction comes from an account that may not exist yet. Under `EXTCODEHASH`'s values, anyone could invalidate that transaction by sending the account one wei.

### Why the declaration is required in the public mempool and not in consensus

If conditions were optional, validation could still read freely, and conditions would be hints: a node could skip a run only for a validation that happens to read nothing else, and could blame a peer for nothing. Requiring a complete declaration for every validation that runs account code makes the benefits hold for every such transaction in the public mempool.

The requirement is a public mempool rule. A stronger variant would make an undeclared read halt the frame in consensus. That would make every block's validations pure, not only the public mempool's, but it needs every node to trace validation in block execution, and it would invalidate the validations of accounts already in use if it came after EIP-8141. The public mempool rule gives rechecks and blame without it: a node checks its own run, and a transaction that a block producer includes from elsewhere is not the public mempool's concern.

Transactions with a `deploy` frame stay outside the requirement, since deployment depends on more than its reads (below), and so do prefixes made only of protocol-defined frames, whose dependencies EIP-8141 already lists.

### Why some transactions are not eligible

A `deploy` frame depends on more than its reads: the address `CREATE` (`0xf0`) uses follows the factory's nonce, `SSTORE` (`0x55`) gas follows the slots' current values, and later frames can observe the frame's gas through `FRAMEPARAM`. `CALLCODE` with a value shows whether the executing account's balance covers it. `EXTCODEHASH` returns zero for an address that does not exist and the hash of the empty string for one that exists without code, and the trace rules allow it for a precompile, which may or may not exist as an account. None of these is in the conditions.

Whether the sender exists is not in the conditions either, but it does not make a validation ineligible. An account without code and with nonce 0 stops existing when its balance reaches zero, which paying for another sender's transaction can cause without changing its nonce. Existence decides only the account-creation charge of `APPROVE` (`0xaa`). The new-sender check refuses, before running anything, a transaction whose frame cannot cover that charge at the node's head, which would fail there anyway. Otherwise the charge changes only the state gas left, which the peer rule excludes when the run reads it after the payment approval. Requiring existence instead would refuse the first transaction of an account sponsored by a paymaster other than the canonical one, which EIP-8141 admits. Likewise, under EIP-8250, a transaction with nonce keys can read the sender's legacy nonce, which no condition declares: the node rechecks it as EIP-8250 requires, and the peer rule excludes such runs.

### Why the peer rule is sound

Take an honest peer that validated the transaction against some state and admitted it, and a node for which rules 1 to 6 hold. At the peer, the condition frame succeeded, so the conditions held there too: every exact slot held the same value as at the node, every bounded slot lay within its bounds, and every address with a code condition had the same code. By rule 1, both sides then classify every frame the same way: a frame whose target has a code condition runs the same code or the same default code on both, and the other targets are evaluated by the protocol. `EXPIRY_VERIFIER` runs the canonical expiry code on both: the node's eligibility exempts it only while it runs that code, and at the peer, without code there, the expiry verifier frame would have run the default code, which reverts on a frame without an approval scope.

Both runs use the same coinbase, `tx.sender`, and the same fork rules. The peer sent the transaction while its head and its clock were under the same fork rules, and rule 2 puts the node's head and clock under those rules too, as long as the two clocks differ by less than `FORK_MARGIN`. Both runs start with the same addresses warm. The rest of the block environment, such as the timestamp and the base fees, differs, but it reaches validation only through the checks of rule 3: the trace rules ban the block context, and the canonical expiry code reads the timestamp only to check the deadline.

By induction over the node's run up to its failure, which is eligible by rule 5, both runs read the same locations with the same results: each slot read is under an exact condition, no slot under a bounded condition is read, each address whose code is used is under a code condition, and no `EXTCODEHASH` reads the existence of an address without code. Each access is priced the same on both sides, since both start with the same warm set and access the same addresses and slots in the same order. The remaining inputs are checked by the node itself, by rule 3, or cannot change the outcome. Whether the sender exists changes only the account-creation charge, which the new-sender check lets the node's frame cover and which code can see only through the state gas left after the payment approval, excluded by rule 5; the legacy nonce is excluded there too. So both runs take the same path and fail the same way, and the peer would have refused the transaction.

A refusal under "Declared inputs required" is not blamed: after the first read that no condition declares, the two runs may differ. A failure in a canonical paymaster's `pay` frame is not blamed either, since that frame depends on the paymaster's tracked state and not on the conditions.

Unlike a condition sent from peer to peer, the conditions cannot be left out: they are part of the transaction, which the signature hash covers. A peer that removes the condition frame creates another transaction, which the node refuses before running anything. And the rule needs no exclusion for reorganizations: the outcome is the same wherever the conditions hold, whatever head the peer validated against.

### Why the expiry verifier needs no code condition

An expiry verifier frame counts as protocol-defined only while the code at `EXPIRY_VERIFIER` matches the canonical code exactly, which EIP-8141 checks at admission. That code cannot change. Requiring a code condition on it, as on any other code, would cost each transaction with an expiry frame a warm account access, since the expiry verifier frame has already accessed the address, and 56 bytes of frame data, and protect against nothing. A canonical paymaster's `pay` frame is exempt for the same kind of reason: EIP-8141 recognizes the paymaster by its code and tracks its state.

### The options

A node that admits a frame transaction learns what its validation depends on by running it. The designs below differ in what a node can learn without running it again, and in what they change.

| Option | Consensus change | After a block changes a slot validation read | Gas of a first read of a slot |
| --- | --- | --- | --- |
| 1. EIP-8141 as written | none | run validation again | 2,100, a plain `SLOAD` with no range |
| 2. Canonical helper | none | compare the value with its range, for slots read only through the helper | about 4,800 |
| 3. Optional native conditions | yes | compare, if validation reads nothing else | about 2,700 as a frame, with its entry; about 2,100 as an opcode |
| 4. Declared inputs (this EIP) | yes | compare, for every eligible transaction | as 3, for every declared read |

Options 2 to 4 also pay for the data that states the bounds or values: 16 gas per non-zero byte and 4 per zero byte, and 64 gas per byte toward EIP-8141's calldata floor, which sets the charge when a transaction uses little gas for its size. The gas figures are under [EIP-2929](./eip-2929.md); under [EIP-8038](./eip-8038.md) an account access costs 400 more when cold.

**1. EIP-8141 as written.** A node records the slots of the sender that validation read, and runs validation again, up to `MAX_VERIFY_GAS`, for each pending transaction whose recorded slots a block changes. A change that keeps a value within what validation needs causes a run too. A receiver cannot tell from a failing transaction whether the peer forwarded it in good faith. A condition sent from peer to peer can tell it, without a consensus change, but a peer can send an empty one or one that does not match.

**2. A canonical helper.** Validation calls, through `DELEGATECALL` (`0xf4`), a helper contract that reads a slot and reverts unless its value is within a given range, with no return data and the same gas for every value with the same outcome. A node that recognizes the helper by its exact code records the range instead of the value. Nothing in consensus changes. The bound binds in blocks as far as the account's code lets the helper's failure revert its frame. The cold access to the helper's account costs 2,600 gas. A node learns the range only by running validation once, only reads through the helper get ranges, and blame is as in option 1.

**3. Optional native conditions.** A condition frame, or a read-only opcode that checks a bound, does the same inside the protocol. Such an opcode could be a variant of the zero-amount probe of `SDEBIT`, proposed for bounded storage credit and debit, that is allowed in a static context. It is cheaper than the helper. A frame pays EIP-8141's per-frame cost of 475 gas, and it states the range in the transaction, where a node can check it before running anything; an opcode shows its ranges only when validation runs. As long as conditions are optional and validation may still read freely, they are hints: a node can skip a run only for a validation that reads nothing else.

**4. Declared inputs.** This EIP. Its costs are bytes and flexibility. An exact storage condition takes 69 bytes, a bounded one 102 and a code condition 56. An exact condition fails on any change of the value, so values that move need ranges. Wallets must simulate to learn what to declare, and a validation that reads a slot whose key derives from the signature hash cannot declare it, since the conditions are part of what the hash covers. The consensus change is the condition frame, which can come with the fork that activates EIP-8141.

### Relation to the per-hop condition

A companion Networking EIP, "eth/XX - Relay Frame Validity Conditions", sends a condition with each frame transaction from peer to peer, with no consensus change. It serves where this EIP does not: before this EIP activates, and for transactions this EIP leaves without declared inputs, such as those whose prefix consists only of protocol-defined frames. Neither blames the failure of a validation with a `deploy` frame. The two do not conflict: the per-hop condition counts the condition frame's reads among the reads it reports. It commits exact values, so a value that moves within a declared range changes the per-hop condition while the transaction's conditions still hold.

### Relation to bounded storage credit and debit

The bounded condition applies to validation the idea of the proposal for bounded storage credit and debit (`SCREDIT` and `SDEBIT`): a transaction depends on the range a stored value lies in, not on the exact value, and an exact value is the range [v, v]. The two act in different phases. Those opcodes change storage and halt in a static context, so they cannot run in a `VERIFY` frame; the condition frame reads and changes nothing. Together they make a payment depend on a range in both phases: its validation declares that the allowance is at least the amount, and its execution debits the allowance with `SDEBIT` without reading it. Payments whose total the starting allowance covers then succeed in any order, as that proposal argues for transfers out of a balance that covers them all. Both follow the same principle: the transaction states the range its outcome depends on, and nodes do not infer it by analysing code.

## Backwards Compatibility

This EIP adds a frame kind and so needs a consensus change, which can come with the fork that activates EIP-8141. Before it, a `VERIFY` frame targeting `CONDITION_VERIFIER`, an address without code, runs EIP-8141's default code, which reverts, since a frame with zero flags has no approval scope. A transaction with a condition frame is therefore invalid before the fork.

The public mempool rule changes what nodes relay: a transaction whose validation runs account code is relayed only with a complete declaration of its inputs. Transactions made only of protocol-defined frames, such as those of accounts using the default code, and transactions with a `deploy` frame need no declaration. Consensus validity of transactions without a condition frame is unchanged.

Wallets whose validation runs account code must add the condition frame, and a wallet that expects fixed frame indices or a fixed number of frames must allow for it. A prefix that mixes account code with protocol-defined frames, such as a sender using the default code with a paymaster that runs its own code, needs code conditions on all of their targets. A code condition commits the exact code, so it fails when an account moves between no code and a delegation, even where validation would still succeed. A validation that reads a slot under a bounded condition cannot read another field packed into the same slot. A validation that reads a slot whose key derives from the signature hash cannot be declared, so the public mempool does not relay it.

Validating with the coinbase set to `tx.sender` changes the outcome only for validations that access the fee recipient of the block that includes them; such a transaction can be admitted and still fail in that block.

## Test Cases

A condition list with a bounded condition on slot `K` of `tx.sender`, with bounds `L` and `H`, followed by a code condition on `tx.sender` with code hash `C`, encodes as:

```
f8 9e
   f8 64 01 a0 <K> a0 <L> a0 <H>
   f7 02 94 <tx.sender> a0 <C>
```

`frame.data` is 160 bytes long, and `FRAMEDATALOAD` at offsets 6, 39 and 72 returns `K`, `L` and `H`. Under the access costs of EIP-2929, the frame charges 100 gas for its entry, 2,100 for the cold slot and 100 for `tx.sender`, since both `CONDITION_VERIFIER` and `tx.sender` are warm from the start.

| Case | Expected result |
| --- | --- |
| The slot holds `L`, or `H` | The frame succeeds |
| The slot holds `L - 1` (with `L > 0`), or `H + 1` (with `H < 2**256 - 1`) | The frame reverts and the transaction is invalid |
| `L = 0` and `H = 2**256 - 1` | The frame succeeds for every value |
| The same key in an exact and a bounded condition | The transaction is invalid |
| An unknown tag, a missing field, a 31-byte word, trailing bytes, or `lo > hi` | The transaction is invalid |
| The frame's execution gas is below its charges | The frame halts and the transaction is invalid |
| A condition frame before a proof frame, or two condition frames | The transaction is invalid |
| A later frame reads the condition frame's execution gas, in a block whose coinbase is `CONDITION_VERIFIER` and in one whose coinbase is not | The same value in both |
| A condition changed after signing | The signature hash changes |
| A code condition with the empty-code hash on an account that does not exist, before and after it receives a transfer | The condition holds both times |
| Validation reads the bounded slot through `DELEGATECALL` | Not eligible: the public mempool refuses the transaction |
| Validation reads `EXTCODEHASH` of a precompile whose code condition names the empty-code hash | Not eligible: the public mempool refuses the transaction |
| A `self_verify` frame targets `tx.sender`, which has code, and no code condition names `tx.sender` | The public mempool refuses the transaction before running it |
| A code condition on an address outside the code set | The public mempool refuses the transaction |
| A prefix of a proof frame and a `self_verify` frame running the default code, with no condition frame | Admitted and rechecked as EIP-8141 specifies |
| A sponsored sender that does not exist, whose paymaster's `pay` frame has a state limit below the account-creation charge | Refused before running; the peer is not disconnected |
| An eligible transaction whose `self_verify` frame reverts while its conditions hold, with no fork within `FORK_MARGIN` of the receiver's head and clock | The receiver may disconnect the peer |
| The same transaction, received while the receiver's head is ten minutes behind its clock and a fork activated in between | The peer is not disconnected |
| The same transaction, with an exact condition that no longer holds | Invalid; the peer is not disconnected |
| The same transaction, whose validation reads the state gas left after the payment approval before it reverts | Invalid; the peer is not disconnected |
| A refusal because validation reads a slot that no condition declares | The peer is not disconnected |

Complete transactions with expected validity, gas and receipts will follow once `CONDITION_VERIFIER` is assigned.

## Security Considerations

### Mass invalidation

Storage conditions name only `tx.sender`'s slots, as the trace rules already require for reads, and EIP-8141's public mempool should keep at most one pending transaction per sender. Code conditions may name only addresses whose code validation uses, so a transaction cannot add a dependency on an account it does not use. Code that many senders run, such as a common wallet implementation, is still a shared dependency: a change of it invalidates all of their pending transactions at once. EIP-8141's and EIP-8298's public mempool rules on mutable code, such as the bans on delegated helpers and on `SETCODEFROM` during validation, still apply. Since validation does not depend on the coinbase, a block producer cannot make transactions ineligible by its choice of fee recipient. Bounded conditions reduce invalidation further: a change within the bounds affects nothing. A mempool that admits several pending transactions per sender still needs its own limit on how many of them may depend on one slot, since one write to it can invalidate them all. Declared inputs let it enforce that limit before running anything, but they do not replace it.

### Cost of rechecks and admission

A node reads at most `MAX_CONDITIONS` slots and code hashes per eligible pending transaction after a block that changes one of them, instead of running up to `MAX_VERIFY_GAS` of validation. It can index pending transactions by their conditions to find those a block affects. Admission costs what validation costs today, plus the condition reads, which the gas limit of the prefix bounds. A transaction without the code conditions its frames need is refused before execution.

### Blame

Outside the peer rule's conditions, a node handles a failing transaction as without this EIP. A dishonest peer can still send, without being disconnected under this rule, transactions that fail the checks outside the validation prefix, that have a `deploy` frame, or that do work before a read that makes them ineligible or excluded, such as an undeclared slot or the state gas left, and then fail. Blame therefore does not replace per-peer limits on the validation work a peer can cause. An honest peer is not disconnected for a transaction it admitted, by the argument in the Rationale, provided it applies the same public mempool rules and its clock is within `FORK_MARGIN` of the node's. A node that implements these rules differently, for example by validating with the block's coinbase, can be disconnected by peers for transactions it forwards.

### Authentication

The conditions bind the sender only as far as its authorization covers them. An account whose validation authenticates EIP-8141's signature hash commits to them. An account that authenticates another message, and does not bind the condition frame, lets anyone who relays its transaction change the conditions, for example to widen a bound.

### Stale bounds

A bounded condition commits to a range, not a value. A sender that wants its transaction to stay valid longer can widen the bounds, but only within what its validation logic accepts, and that logic can read the bounds from the condition frame. A bound that is too wide is the sender's choice. It cannot make another sender's transaction invalid.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
