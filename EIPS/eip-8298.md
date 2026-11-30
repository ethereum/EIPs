---
eip: 8298
title: SETCODEFROM Code Reuse Instruction
description: Adds an instruction that sets an account's code hash from an existing deployed contract.
author: Liyi Guo (@colinlyguo), Ben Adams (@benaadams), Carlos Perez (@CPerezz), Nicolas Consigny (@nconsigny)
discussions-to: https://ethereum-magicians.org/t/eip-8298-setcodefrom-code-reuse-instruction/28779
status: Draft
type: Standards Track
category: Core
created: 2026-06-11
requires: 3607, 6780, 7702, 7928, 8037, 8038
---

## Abstract

This EIP introduces `SETCODEFROM`, an EVM instruction that sets the current account's code hash to the code hash of a source account with existing deployed code. The change takes effect at the end of the transaction or, for an account under construction, when its creation completes. An account adopts only from its own code: the regular code it holds, the code it is delegated to, or its initcode while it is being created.

## Motivation

This EIP has two primary use cases.

First, it improves code reuse and deployment economics. Deploying many contracts with identical runtime code is expensive, especially when contract deployment is repriced more closely to state growth, for example under [EIP-8037](./eip-8037.md). Initcode can initialize per-instance storage and then adopt shared deployed code, without paying code-deposit gas for identical runtime code. A contract whose own code contains `SETCODEFROM` can also adopt a new shared implementation later.

Second, it provides an account migration path for disabling ECDSA-based EOA transaction authority. Migration code can store account-specific wallet state, including post-quantum (PQ) wallet state, then adopt regular wallet code. After that update, account control is through the installed wallet code rather than ECDSA transaction origination. This is because the account now has regular deployed code, not an [EIP-7702](./eip-7702.md) delegation indicator, so ECDSA-authenticated transactions remain invalid under [EIP-3607](./eip-3607.md). [EIP-7702](./eip-7702.md) authorization processing can no longer redelegate the account because the authority code check only accepts empty code or an existing delegation indicator. The account can still upgrade through upgrade logic in the installed code, for example by executing `SETCODEFROM` again from that code or by using other methods. Protocol-level ECDSA transaction origination remains permanently disabled.

`SETCODEFROM` provides the code-adoption step for both cases after any per-instance state has been initialized.

## Specification

### Parameters

The opcode is defined as follows:

| Parameter                | Value |
| ------------------------ | ----- |
| `SETCODEFROM_OPCODE`     | `0xA7` |

### `SETCODEFROM`

`SETCODEFROM(source)` takes one stack item. The low 160 bits of the stack item are interpreted as `source`.

Before execution:

```text
[..., source]
```

After execution:

```text
[..., success]
```

`success` is `1` if `source` is a valid source account, and `0` otherwise.

The instruction is address-based: its input is `source` address, not a raw code hash. It reads `source.codeHash` from a live account in consensus state.

For this instruction, the current account is the current execution-environment address, meaning the account returned by `ADDRESS` and whose storage is affected by `SSTORE`. If the executing code was loaded from another account, including through [EIP-7702](./eip-7702.md) delegated execution, `SETCODEFROM` updates the execution-environment account, not the code source account.

A source account is valid for `SETCODEFROM` if all of the following are true:

- The source account exists in the state.
- `source.codeHash != EMPTYCODEHASH`, where `EMPTYCODEHASH = 0xc5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470`.
- `source.code` is valid regular deployed code under the active fork, i.e. it does not start with `0xEF`, which is reserved by [EIP-3541](./eip-3541.md) and used by [EIP-7702](./eip-7702.md) delegation indicators.
- The source account was not created in the current transaction. An account counts as created in the current transaction exactly when [EIP-6780](./eip-6780.md) would let `SELFDESTRUCT` delete it. This restriction applies to the source only: the current account may itself have been created in the current transaction, including during its own initcode.

If executed in a static context, `SETCODEFROM` causes an exceptional halt.

If the current account is a system contract, `SETCODEFROM` causes an exceptional halt. A system contract is an account that the protocol calls from `SYSTEM_ADDRESS` (`0xfffffffffffffffffffffffffffffffffffffffe`) during block processing; the [EIP-6110](./eip-6110.md) deposit contract, whose logs are read but which is never called, is not one.

If the current account's code is neither empty nor an [EIP-7702](./eip-7702.md) delegation indicator, and the code executing in the current frame is not that code, `SETCODEFROM` causes an exceptional halt. The comparison is between code hashes: the hash of the code loaded for the frame and the current account's `codeHash`. They differ in a frame entered by `DELEGATECALL` or `CALLCODE` into different code. The address the code was loaded from is irrelevant: a frame entered by `DELEGATECALL` or `CALLCODE` into an account that holds identical code, or into an account delegated to the current account by an EIP-7702 delegation indicator, executes the current account's code. An account that holds regular deployed code therefore adopts only from its own code, and not from a library, a module or a proxy implementation that it runs.

If the current account's code is empty and the current frame is not the creation frame of that account, `SETCODEFROM` causes an exceptional halt. Code executes for an account whose code is empty only while that account is being created: in its creation frame, which executes the initcode, and in frames entered from it, directly or indirectly, by `DELEGATECALL` or `CALLCODE`. An account under construction therefore adopts only from its initcode, and not from code that the initcode runs.

If the current account's code is an [EIP-7702](./eip-7702.md) delegation indicator, and the code executing in the current frame is not the code of the account that the indicator names, `SETCODEFROM` causes an exceptional halt. The comparison is again between code hashes: the hash of the code loaded for the frame and the `codeHash` of the named account, which has already been accessed in the transaction because every frame of the current account descends from a call that resolved the delegation. An EOA under a delegation therefore adopts only from the code it is delegated to, also when that code reaches itself through `DELEGATECALL`, and not from a module, a library or an implementation that it runs.

These halts happen before `SETCODEFROM_SOURCE_GAS` is charged, so `source` is not accessed.

If `source` is not a valid source account, `SETCODEFROM` pushes `0` and makes no state change.

If `source` is a valid source account, `SETCODEFROM` records `source.codeHash` as the *pending code hash* of the current account, replacing any pending code hash recorded for it earlier, and pushes `1`. Recording does not change the current account's `codeHash`: the pending code hash is written as specified in [Deferred Effect](#deferred-effect). Validity and the recorded hash are determined when the instruction executes. Subsequent changes to `source` must not affect the pending code hash or the `codeHash` written from it, and must not affect the availability of the bytecode referenced by that code hash. `source` is validated and read by its `codeHash`; a code hash pending for `source` itself is not taken into account. This also holds when `source` is the current account: recording the code hash that the current account still holds replaces a pending code hash, and nothing is then written.

Pending code hashes follow normal EVM revert semantics. If a frame reverts or halts exceptionally, the recordings made in it and in the frames it entered are discarded, and each account has again the pending code hash, if any, that it had when the frame was entered. A code hash that has been written reverts like any other state change.

### Deferred Effect

Pending code hashes are written at the end of the transaction, when its top-level frame ends. If a top-level frame ends successfully, i.e. without reverting and without an exceptional halt, the `codeHash` of every account for which a code hash is pending is set to that pending code hash, and the pending code hashes are cleared. A top-level frame is a frame that has no calling frame: the frame of a transaction, each frame of an [EIP-8141](./eip-8141.md) frame transaction, or a call that the protocol makes during block processing. The write charges no gas and cannot fail. If the pending code hash equals the account's `codeHash`, the write changes nothing. The write precedes the deletion of accounts under [EIP-6780](./eip-6780.md): an account that `SELFDESTRUCT` deletes at the end of the transaction is deleted whether or not a code hash is pending for it.

In a frame transaction, pending code hashes are therefore written when each frame ends successfully. The write is one of that frame's state changes, and the frames that follow use the new code.

The pending code hash of an account that is being created is written earlier, when its creation completes, as specified in [Contract Creation](#contract-creation).

Until the write, the account's code is unchanged for every observer. `EXTCODESIZE`, `EXTCODEHASH` and `EXTCODECOPY` of the account, calls that target it, and the validation of the account as a `source` all use the `codeHash` the account still holds. No instruction returns a pending code hash; the gas cost of `SETCODEFROM` reveals only whether the code hash of a given `source` is the pending one. Every frame keeps executing the code that was loaded for it, and `CODESIZE` and `CODECOPY` refer to that code. `SETCODEFROM` therefore never changes code that an account already holds while a top-level frame executes: if an account holds code at any point of a top-level frame, regular code or a delegation indicator, it holds that code until the frame ends.

### Contract Creation

`SETCODEFROM` is permitted during initcode execution, both in a contract-creation transaction and during `CREATE` and `CREATE2`. It behaves as specified above, except for the time of the write: the current account is the account being created, whose code is empty, and its pending code hash is written when the creation completes, not at the end of the transaction. Only the initcode itself adopts for the account being created: in a frame that the initcode enters through `DELEGATECALL` or `CALLCODE`, the instruction causes an exceptional halt, as specified above. `CODESIZE` and `CODECOPY` in the creation frame continue to refer to the initcode being executed. Until the creation completes, `EXTCODESIZE`, `EXTCODEHASH` and `EXTCODECOPY` of the account being created report empty code and calls that target it execute no code, as for any account under construction.

When initcode execution completes successfully, contract creation installs code as follows:

- If no code hash is pending for the created account, the initcode's return data is validated, charged code-deposit gas, and installed as the account's code.
- If a code hash is pending for the created account and the initcode's return data is empty, the created account has adopted code through `SETCODEFROM`. The pending code hash is written: the created account's `codeHash` is set to it and it is cleared. No code-deposit cost is charged as part of this creation for the adopted code.
- If a code hash is pending for the created account and the initcode's return data is not empty, the creation fails with an exceptional halt, as it does when the returned code is invalid. Every state change made in the creation frame, including the pending code hash, is discarded.

Whether a code hash is pending is determined before the return data is examined. When one is pending, the return data is examined only for its length and is not validated.

In the second case, the code the creation deploys is the code behind the pending code hash when initcode execution completes, i.e. the code of the last successful `SETCODEFROM` of the creation that was not reverted. Clients that report a creation's deployed code, for example in execution traces or `eth_call` results, report that code. As for every creation, a successful `CREATE` or `CREATE2` still leaves the caller's return data buffer empty ([EIP-211](./eip-211.md)).

The account-creation costs of the creation itself are unchanged. In particular, if creation adds a new account leaf, the normal account-creation state-gas charge still applies. If the destination account already exists, no account-creation state-gas is charged, as usual.

When creation completes with code adopted through `SETCODEFROM`, no code-deposit state gas or code-deposit execution gas is charged for the adopted code. The adoption only updates the created account's `codeHash` to reference code that already exists.

Failure handling is unchanged: if the creation frame reverts or halts exceptionally, the pending code hash is discarded with every state change made in that frame.

### ECDSA Transaction Origination

After an adoption installs regular deployed code on an account, i.e. once its pending code hash has been written, the account is controlled through that code. If the account held an [EIP-7702](./eip-7702.md) delegation indicator, the adopted code replaces it. The account has nonempty regular code, so an ECDSA-authenticated transaction whose recovered sender is that account is invalid under [EIP-3607](./eip-3607.md). It also disables [EIP-7702](./eip-7702.md) redelegation, because EIP-7702 authorization processing accepts only empty code or an existing valid delegation indicator for the authority account. From then on, only the adopted code itself can adopt again for the account.

### Gas Costs

The following gas parameters are used:

- `SOURCE_ACCOUNT_ACCESS_COST` is `COLD_ACCOUNT_ACCESS` if `source` is cold, otherwise `WARM_ACCESS`
- `SETCODEFROM_SOURCE_GAS` is `SOURCE_ACCOUNT_ACCESS_COST + WARM_ACCESS`
- `SETCODEFROM_CURRENT_ACCESS_GAS` is `WARM_ACCESS`
- `SETCODEFROM_WRITE_GAS` is `ACCOUNT_WRITE`
- `SETCODEFROM_STATE_GAS` is `0`

`SETCODEFROM` charges `SETCODEFROM_SOURCE_GAS` in execution gas for each execution attempt. This covers the source lookup and validation:

- carrying the `source` address = `0`, charged by ordinary calldata or deployed-code costs
- loading the source account leaf = `SOURCE_ACCOUNT_ACCESS_COST`
- validating source code = `WARM_ACCESS`, a fixed charge covering the additional code-store access required when deployed bytecode must be inspected

Once `SETCODEFROM_SOURCE_GAS` is charged, `source` is added to `accessed_addresses` ([EIP-2929](./eip-2929.md)) whether or not it is valid. Validation reads `source`'s own code and never resolves an [EIP-7702](./eip-7702.md) delegation, so the delegation target of a delegated `source` is not accessed, charged or warmed.

If `source` is valid, the instruction charges `SETCODEFROM_CURRENT_ACCESS_GAS` before comparing `source.codeHash` with the current account's pending code hash if one is recorded, and with its `codeHash` otherwise:

- accessing the already warm current account leaf = `WARM_ACCESS`

If the two code hashes differ, the instruction charges `SETCODEFROM_WRITE_GAS`. Its write component follows [EIP-8038](./eip-8038.md):

- updating the current account's code hash when the pending code hash is written = `ACCOUNT_WRITE`

`SETCODEFROM_WRITE_GAS` is charged when the instruction executes. Writing the pending code hash charges nothing, and the charge is not returned when the pending code hash is replaced or discarded.

An invalid source charges neither `SETCODEFROM_CURRENT_ACCESS_GAS` nor `SETCODEFROM_WRITE_GAS`. A valid source with the same code hash charges `SETCODEFROM_CURRENT_ACCESS_GAS` but not `SETCODEFROM_WRITE_GAS`. Under the current EIP-8038 parameters, `ACCOUNT_WRITE` is `9000`, `COLD_ACCOUNT_ACCESS` is `3000`, and `WARM_ACCESS` is `100`. The resulting execution-gas costs are:

| Result                                 | Cold source | Warm source |
| -------------------------------------- | ----------: | ----------: |
| Invalid source                         |      `3100` |       `200` |
| Valid source with unchanged code hash  |      `3200` |       `300` |
| Pending code hash is set or replaced   |     `12200` |      `9300` |

Under [EIP-8037](./eip-8037.md), `SETCODEFROM_STATE_GAS` is `0`. `SETCODEFROM` performs no code-deposit operation. An adoption only updates the current account leaf to reference the `codeHash => code` mapping of the source's code, which is already in the state or was deposited earlier in the same block. The gas cost is not affected by source code size.

This also applies when `SETCODEFROM` executes in initcode. The enclosing contract creation may independently incur the normal state-gas charge for creating a new account leaf, but adopting code through `SETCODEFROM` incurs no code-deposit state gas and no code-deposit execution gas. In particular, neither cost depends on the size of the adopted code.

### Block-Level Access Lists

For block-level access lists (BALs) as defined by [EIP-7928](./eip-7928.md), this EIP extends `CodeChange` with an optional trailing element, `new_code_hash`. A code hash change made by writing a pending code hash is recorded as that hash, never as bytecode:

```python
# CodeChange: [block_access_index, new_code]             code installed by contract creation or EIP-7702
#          or [block_access_index, b"", new_code_hash]   code adopted by SETCODEFROM
CodeChange = [BlockAccessIndex, Bytecode, Optional[Hash32]]
```

An adoption is recorded by its net effect on the transaction. If an account's code hash at the end of a transaction differs from its code hash at the start of that transaction, and the final value was set by writing a pending code hash, the change must be recorded as `[block_access_index, b"", code_hash]`; otherwise `SETCODEFROM` records no code change. Every other code change keeps the two-element form, and a BAL that records a code change in any other way is invalid.

The bytecode behind `new_code_hash` is in the pre-block state or in the `new_code` of a `code_changes` entry with a lower block access index; no entry refers to bytecode recorded at the same or a higher index.

`SETCODEFROM` accesses `source` once `SETCODEFROM_SOURCE_GAS` has been charged, whether or not `source` is valid. From then on `source` must be included in the BAL, with empty change lists if it has no other changes. If the instruction halts before that charge, or the charge fails, `source` is not accessed and must not be included. In [EIP-7928](./eip-7928.md)'s gas validation before state access, the pre-state validation cost of `SETCODEFROM` is `SETCODEFROM_SOURCE_GAS`.

### Public Mempool

These rules apply only to public mempool validation and do not affect consensus.

An EOA's ECDSA-signed transactions stay valid while its code is empty or an [EIP-7702](./eip-7702.md) delegation indicator. Once it adopts regular code, [EIP-3607](./eip-3607.md) makes them invalid, including those already pending, so nodes should evict them when processing a new block and reject new ones. This retires the account's key, not the account: the account keeps transacting as the sender of [EIP-8141](./eip-8141.md) frame transactions that its code approves, which the public mempool accepts under EIP-8141's rules and the ones below, and keeps acting when other transactions call it. An EOA adopts code only by running EIP-7702 delegated code, so an adoption invalidates no more pending transactions than delegated code already can, and EIP-7702's recommendation of one pending transaction per delegated EOA applies as is.

[ERC-7562](./eip-7562.md) validation of user operations should block `SETCODEFROM`, as it blocks `SELFDESTRUCT`: executed during validation, it changes code that the validation of other pending operations can depend on.

For EIP-8141 frame transactions:

- `SETCODEFROM` should be banned during validation-prefix execution.
- A contract reached through `CALL*` or `EXTCODE*` during the validation prefix, or targeted by a deploy frame, whose code contains a `SETCODEFROM` instruction, excluding `PUSH` data and other immediates, should be treated like an account with an [EIP-7702](./eip-7702.md) delegation indicator, i.e. as having mutable code. The regular code stored at the sender's address, running as the resolved target of a validation-prefix frame, is not treated as mutable merely because it contains `SETCODEFROM`; executing the instruction there is still covered by the first rule.
- An account holding regular deployed code that contains no `SETCODEFROM` instruction cannot change its code, whichever code it reaches through `DELEGATECALL` or `CALLCODE`, and is not treated as mutable on that ground. Code that it reaches this way during the validation prefix is itself subject to the previous rule. Proxy-based accounts therefore need no additional rule.

## Rationale

Using an address rather than a raw code hash avoids depending on client-local code database contents, which may differ across nodes. A newly synced node may have a smaller local code database than a long-running node because it may not keep historical or unreferenced bytecode entries. For this reason, this EIP makes `SETCODEFROM` copy the code hash from a live source account, so the adopted code hash is confirmed by current consensus state. A valid source cannot be deleted, but it can replace its own code hash later in the same block; the bytecode it deposited at creation must then still be persisted for the accounts that adopted it.

`SETCODEFROM` requires that the source account exists, even though a nonexistent account has no code and is already excluded by the `EMPTYCODEHASH` condition in a state model where a nonexistent account reads as an empty account. Implementations that represent a nonexistent account's code hash as zero rather than as `EMPTYCODEHASH` would otherwise accept such an account as a valid source and install a code hash with no code behind it. Stating existence separately removes that reading.

A `SETCODEFROM` code change records a code hash instead of bytecode because the bytecode already exists, in the pre-block state or in the `code_changes` entry of the creation that deposited it; repeating it would price BAL bytes far below any other operation (see Security Considerations). The change still needs an entry, because consumers that read an account's code at a block access index, such as parallel executors or nodes that apply the BAL without executing, would otherwise see the old code. The hash is a separate element of `CodeChange` because a 32-byte `new_code` value is indistinguishable from 32 bytes of runtime code, and keeping it inside `CodeChange` leaves each account with one list of code changes. With no bytecode fallback, an entry's form identifies its origin, two elements for creation or an [EIP-7702](./eip-7702.md) delegation and three for adoption, and its size is fixed, so a byte-floor scheme such as [EIP-8279](./eip-8279.md) can meter the instruction when it executes.

A source created in the current transaction is rejected because its code is transient: under [EIP-6780](./eip-6780.md) the account can be deleted before the transaction ends, and it can replace its own code hash with `SETCODEFROM`. Either way an adopter keeps a code hash whose bytecode is in neither the pre-block state nor the BAL, which records end-of-transaction values only and nothing for a deleted account. The gap is transitive, since a pre-existing account can adopt from the created source, be adopted from in turn, and then adopt something else, so checking the immediate source is not enough. Rejecting created sources is: every adopted code hash was then held, at the start of the adopting transaction, by an account not created in it, so its bytecode is in the pre-block state, in the `new_code` of an earlier creation, or was itself adopted earlier, to which the same argument applies. The cost is that a template cannot be adopted in the transaction that deploys it: deploying new code and its first adopters takes two transactions, which can be in the same block.

The instruction is self-only during deployed-code execution to keep authority local to the account whose code is executing. It does not allow the executing code to update any other account's code hash.

An account that holds regular deployed code adopts only from its own code. Since [EIP-6780](./eip-6780.md), regular code does not change after the transaction that deploys it, and code that a contract runs through `DELEGATECALL` or `CALLCODE` can no longer remove or replace the contract's code. Libraries, modules, proxy implementations and governance payloads are run with the caller's storage and balance on that basis, and checks that run after such a call, registries of reviewed addresses and mempool rules that treat helper code as immutable rely on it. If delegated code could adopt for its caller, a contract's code would be only as stable as everything the contract ever delegates to, and an implementation that can be made to run chosen code in its own context could have its code replaced for every proxy that uses it. [EIP-6913](./eip-6913.md) specified this restriction for its `SETCODE` instruction, in a stricter form that also covers initcode, so that code which does not contain the instruction can be assumed immutable. The same holds here: an account whose regular code contains no `SETCODEFROM` instruction never changes its code. An account under construction is treated the same way, with its initcode as its own code. Constructors run other code through `DELEGATECALL`, for example a proxy that initializes itself through its implementation, and creation code that was written before this EIP must keep deploying the code it returns, whatever that other code does. An EOA under a delegation is treated the same way, with the code it is delegated to as its own code. The delegation is what its key authorized; a module, an executor or the implementation behind a forwarding delegate is not, and an adoption retires the key for good. The cost is that proxies, clones and other contracts cannot adopt through the code they delegate to: a contract that is meant to adopt later must contain the instruction in its own code, creation code that adopts must execute it itself, and an EOA adopts only through a delegate that contains the instruction. An EOA that can no longer sign a delegation, and whose delegate does not contain the instruction, cannot adopt. The refusal is an exceptional halt before any charge, which is what `0xA7` does in such a frame before this EIP.

The adopted code hash is written at the end of the transaction, not when the instruction executes, so that code which an account holds does not change while a transaction executes. That is the case today: [EIP-7702](./eip-7702.md) delegations are set before execution begins, [EIP-6780](./eip-6780.md) deletes accounts after it ends, and a creation gives code only to an account that has none. Contracts rely on it in two ways. First, they identify other accounts by their code, for example a router that lets every clone of a pair template move the tokens that users approved to the router. With an immediate update, a frame could adopt such code, keep executing its own code, and call the router while presenting the adopted code; adopting its previous code back before returning would leave no code change in the state or in the block access list. EIP-7702 keeps `EXTCODEHASH` from following delegations for the same reason: an account must not be able to temporarily masquerade as having a particular code hash. Second, a contract that has checked the code hash of an account expects its later calls to that account in the same transaction to execute that code. Writing as soon as the frames of the adopting account have ended would give the first property and not the second, since the account could change between two calls from the same caller. The cost is that an account which holds code does not execute the code it adopts in the same transaction. Storage that the adopted code needs is written before the adoption, by the adopting code or by the source's initialization code run through `DELEGATECALL`, and a call that must execute the adopted code is made in a later transaction. In an [EIP-8141](./eip-8141.md) frame transaction both properties hold for each frame, and such a call can be made in a later frame: frames share no memory or transient storage, so no execution spans two of them, and an atomic batch makes the adoption and the call succeed or fail together. An account under construction is written earlier because it holds no code that another contract could have relied on: its code is empty until its creation completes, as in every creation. A recording replaces an earlier one, as every state write replaces the previous value, and the write gas is judged against the pending code hash, so that repeating an adoption is not charged as a second write.

Allowing `SETCODEFROM` during initcode keeps one code-installation rule for creation: creation installs either the bytes returned by initcode or the code hash adopted during it, never both, and an initcode that adopts and also returns data fails. Ignoring the returned bytes instead would let a creation succeed while it discards code that its initcode returned. A mistake in the initcode would pass unnoticed, return data that fails any other creation, such as code that starts with `0xEF` or exceeds the size limit, would be accepted unexamined, and a tool that takes the return data of a creation as the code it deployed would report code that the account does not have. With the failure, the return data of a successful creation, when it is not empty, is always the deployed code. Contract creation is not the first operation whose outcome is decided by state changes made inside the creation frame: under [EIP-6780](./eip-6780.md), `SELFDESTRUCT` executed in the transaction that created an account deletes that account after creation completes, discarding the code that creation installed.

Initcode support makes per-instance initialization atomic on every creation path. Initcode writes per-instance storage, adopts shared code with `SETCODEFROM`, and returns no data. A contract-creation transaction with a nil `to` field therefore initializes and adopts in one transaction, and a factory does not need to deploy an initializer runtime and call back into it.

### Usage

The flows below show how the instruction is meant to be used under this specification. They are informative.

**Deploying a contract whose code is already deployed.** A creation is still needed, by a contract-creation transaction or by `CREATE` or `CREATE2`; what is avoided is the code deposit. The initcode writes the storage of the new instance, adopts the template and returns no data:

```
SSTORE(name_slot, "MyToken")
SSTORE(symbol_slot, "MYT")
SSTORE(owner_slot, msg.sender)
if SETCODEFROM(ERC20_TEMPLATE) == 0: REVERT()
STOP
```

The new account holds the template's code when the creation completes and can be called in the same transaction. The template must have been deployed in an earlier transaction, the initcode must execute the instruction itself and return no data, and whatever differs between instances lives in storage, because the adopted code is the template's code byte for byte.

**Migrating an EOA that has no delegation.** An account without code executes nothing, so other code has to run as the account. With [EIP-7702](./eip-7702.md), one transaction carries an authorization that delegates the account to a migrator, a contract whose code contains `SETCODEFROM`, and calls the account. The migrator runs as the account, writes the state that the wallet needs and adopts the wallet template:

```
SSTORE(pq_pubkey_slot, userPubkey)
SSTORE(recovery_slot, recoveryConfig)
if SETCODEFROM(PQ_WALLET_TEMPLATE) == 0: REVERT()
STOP
```

At the end of the transaction the account holds the wallet's code, and from then on it acts only through that code. The migrator should accept only a call from the account itself, or parameters signed by the account's key, because anyone can include a signed authorization in a transaction and the delegation stays in place when the call reverts. An [EIP-8141](./eip-8141.md) frame transaction is not a second path by itself: the default code of an account without code executes no instruction. If EIP-8141 gave its default code an operation that adopts for the sender, the account could adopt in one frame and call the adopted code in the next, within one atomic batch and without a delegation; such an operation would be specified there, since no code of the account executes.

**Migrating an EOA that is under a delegation.** With its key, the account signs a new authorization that delegates it to a migrator and proceeds as above. Without its key, for example when a wallet discarded the key after delegating, the account can adopt only if the code it is delegated to contains the instruction, which no delegate deployed before this EIP does. Code that the delegate runs through `DELEGATECALL`, such as a module or the implementation behind a forwarding delegate, does not adopt for the account: the same path would let any such code retire the account's key and replace its code for good. Such an account has no way to adopt under this EIP.

**Changing code later.** An account that holds regular code adopts only from its own code, so a wallet or contract that is meant to change its code later must contain the instruction. The change takes effect at the end of the transaction, so the code that adopts first writes what the new code needs, for example by running the new code's migration function through `DELEGATECALL`.

**Not supported.** A proxy or a clone cannot replace its code with its implementation's code, after deployment or in its constructor, because the implementation runs through `DELEGATECALL` and code reached that way never adopts for a contract or for an account under construction. If it could, every library, module and implementation that a contract runs could replace the contract's code. A contract that should hold an implementation's code adopts it in its initcode, or contains the instruction and adopts later. Nor can an account that holds code call the code it adopts in the same transaction; it does so in a later transaction, or in a later frame of a frame transaction.

## Backwards Compatibility

This EIP requires a hard fork to implement because it introduces a new instruction which did not exist previously. Before this EIP, `0xA7` causes an exceptional halt. After it, for an account that holds regular deployed code, `0xA7` still causes an exceptional halt in every frame that executes code other than the account's own, so libraries, modules and implementations that such an account runs through `DELEGATECALL` or `CALLCODE`, including code deployed after this EIP, cannot change its code. The same holds while an account is being created: code that its initcode runs through `DELEGATECALL` or `CALLCODE` cannot adopt for it, so creation code that does not execute `0xA7` itself keeps deploying the code it returns. An EOA under a delegation adopts only from the code it is delegated to, so an account delegated to code deployed before this EIP does not adopt without a new delegation. The behavior of an already deployed contract therefore changes only if its own code, or creation code that it uses, executes `0xA7`. A scan of the code left by contract creations on Ethereum mainnet up to block 26,430,999 (104,313,762 creations, 3,031,417 distinct codes) found two codes in which the instruction would execute without halting, and both halt exceptionally on the next instruction for every input, as they halt on `0xA7` before this EIP. The scan follows each code from its first instruction through fall-through and through every jump destination that the code pushes as a constant, under the instructions assigned at the time of writing. A further analysis of the 6,650 codes in which `0xA7` follows a jump destination that no such jump reaches found no jump that a caller can direct there and after which the frame ends successfully. In 6,007 of these codes the frame halts or reverts right after the instruction, in 637 no path from the first instruction reaches it, and in the remaining 6 the byte lies in data and the code was read by hand. For one of those six the analysis did not finish: its `0xA7` byte lies in the compiler metadata that follows the code, and every jump in the 12,000,000 states that were explored goes to a constant destination. The scan describes the code deployed up to that block and does not cover creation code, in which `0xA7` makes the creation fail before this EIP. Code deployed after it and before activation in which `0xA7` can execute halts there until activation and executes `SETCODEFROM` from then on, so a contract that is relied on as immutable should be checked for the instruction whenever it was deployed.

This EIP also alters the [EIP-7928](./eip-7928.md) BAL encoding by adding an optional `new_code_hash` element to `CodeChange`. A client implementing only EIP-7928 will reject blocks that use it, and vice versa.

The `0xEF` source restriction also excludes three contracts whose code starts with `0xEF`. These contracts were deployed on Ethereum mainnet after [EIP-3541](./eip-3541.md)'s state survey but before its activation. Because `0xEF` is an undefined instruction that causes an exceptional halt, none of them provides executable source code. Excluding these contracts therefore has no negative effect on practical code reuse.

## Test Cases

<!-- TODO -->

## Security Considerations

`SETCODEFROM` can change the code used by later executions of an account. Contracts that expose this instruction must restrict access to trusted control paths, because a successful call can permanently change account behavior if the transaction does not revert. A path restricted to calls from the account itself is still reachable by code that the account runs through `DELEGATECALL` or `CALLCODE`, which can call the account with the account as caller.

`SETCODEFROM` copies whatever code hash the source holds when it executes, and a valid source can replace its own code hash, including between the time an adoption is authorized and the time it executes. An adoption authorized in advance, by a signature, a proposal or any other commitment, should therefore name the expected code hash and not only a source address, and the adopting code should compare `EXTCODEHASH(source)` with that hash immediately before `SETCODEFROM`, with no intervening external calls, so that a source whose code has changed in the meantime is rejected rather than adopted.

A template is itself an account. A template whose code contains no `SETCODEFROM` instruction never changes its code, so it can be named by address. A template whose code contains the instruction can adopt at its own address whenever its own authorization passes there, for example through an initializer that was left open on the template. Accounts that adopted its code earlier are not affected, but accounts delegated to it, later adopters and factories that name it by address then follow the code it adopted. Such a template should refuse to execute `SETCODEFROM` at its own address, for example by comparing `ADDRESS` with an immutable that holds the address it was deployed at, and should be deployed with its initialization closed.

When `SETCODEFROM` executes several times for an account in one transaction, the last recording that is not reverted is the one written, and the result of an earlier instruction says nothing about later ones. Until the end of the transaction the account keeps executing its previous code, with everything that code permits: it can be called again, by the same caller or by another, record a different adoption, and write storage that the adopted code will read. Code that adopts should therefore execute `SETCODEFROM` after any call that could lead to another recording for the same account, should treat the adoption as the account's last action in the transaction, and should not assume that the previous code has stopped running. In particular, an initializer that is deployed as an account's code and adopts when it is called remains callable until the transaction ends; adopting in initcode avoids this, because the account has no code before its creation completes.

`SETCODEFROM` changes account-code identity semantics. Code executing with an account's authority can replace the code identity visible to later execution and code-inspection with regular code from another account. Because the new code hash is written only at the end of the transaction, an account does not present one code while it executes another, and a code hash that a contract has read remains valid for its later calls in that transaction: code identity changes between transactions, or between the frames of a frame transaction, not during them. A pending code hash cannot be observed, however, so a code hash read during a transaction says which code the account executes until that transaction ends, not which code it holds afterwards. A contract that stores such a reading, or that takes control of an account in the same transaction, must not treat it as the account's code after the transaction. An account that holds regular code can discard a pending code hash by naming itself as `source`, provided it was not created in the same transaction; an account whose code is a delegation indicator is not a valid source and cannot.

Like [EIP-6913](./eip-6913.md), this EIP forbids code replacement when the executing code is not the account's own code: code that a contract, an initcode or the delegate of an EOA runs through `DELEGATECALL` or `CALLCODE` cannot adopt for the account. Such code can still call the account, with the account as caller. For an EOA an adoption retires the key and cannot be undone, so a delegate that contains the instruction should require the account's primary authority for it and should not accept a call from the account itself as sufficient: a module, an executor or a session key that the delegate lets act for the account can produce such a call.

An [EIP-7702](./eip-7702.md) delegation executes its target's current code, so delegating to an account whose code can reach `SETCODEFROM` trusts every code that account may adopt. This now includes EOAs. A delegation to an EOA used to execute nothing, since an EOA's code is empty or a delegation indicator, which delegations do not follow. Once the EOA adopts code, every account delegated to it executes that code. As for the adopting account itself, the change takes effect at the end of the transaction, so while a top-level frame executes a delegated account executes the code that its delegate presents.

The source restriction requires valid regular deployed code under the active fork, e.g. code that does not use the `0xEF` prefix reserved by [EIP-3541](./eip-3541.md) and used by [EIP-7702](./eip-7702.md) delegation indicators. It also excludes empty code. Precompiles are excluded without a separate condition: a precompile has no deployed code in state, so its address either does not exist in the state or has `EMPTYCODEHASH`. This prevents `SETCODEFROM` from bypassing deployed-code validity rules or treating precompile behavior as deployed code.

Protocol-level ECDSA transaction origination is disabled once the account has regular deployed code, meaning code that is not an [EIP-7702](./eip-7702.md) delegation indicator. Contracts that verify ECDSA signatures directly through `ecRecover` may still recover that address. This affects signature-based authorization such as `permit`. A companion `ecRecover` change, such as [EIP-8151](./eip-8151.md), can reject recovered addresses whose account code is regular deployed code rather than an [EIP-7702](./eip-7702.md) delegation indicator, and return empty output with `success = 1`, as for a failed recovery.

An EOA that adopts regular code retires its key and cannot undo the adoption: it can no longer originate ECDSA transactions, [EIP-7702](./eip-7702.md) can no longer redelegate it, and no instruction returns it to empty code. The adopted code is then the only way for the account to act; with [EIP-8151](./eip-8151.md), `ecRecover` no longer returns its address either, so code that authorizes through `ecRecover` against the account's own address fails permanently, and a fallback to the account's own key when no other key is set locks the account out at adoption. If authorization depends entirely on uninitialized state and no separately authenticated initialization path exists, the account may become unusable. Initialization should therefore be completed in the adopting transaction; initialization left open to anyone can be front-run.

Adoption also changes how the account receives: a plain ETH transfer sent by `CALL`, or a token transfer with a receiver hook, now executes the adopted code and fails where the code rejects it or lacks the hook. This EIP does not require [EIP-8141](./eip-8141.md). On a chain without it, [EIP-3607](./eip-3607.md) leaves the account unable to originate transactions, so the account acts only when called. Adopted code that offers no relay path of its own, for example through an [ERC-4337](./eip-4337.md) entry point, is then stranded. If the chain later adds EIP-8141, the account can act again only if the adopted code supports EIP-8141 validation and approval. The EVM gives the code no reliable way to learn which EIPs are active on the chain.

Implementations must keep pending code hashes apart from account code hashes and journal them with the other state changes of a frame, so that a revert restores them. Every call into an account before its pending code hash is written executes the code the account still holds. Code that adopts and then needs the adopted code to run, for example to initialize it, must write the storage that the adopted code expects before adopting, for example by running the source's initialization code through `DELEGATECALL`, or have the account called in a later transaction, or in a later frame of an [EIP-8141](./eip-8141.md) frame transaction within the same atomic batch.

The two own-code conditions that compare code hashes use hashes that an implementation already has: the code of the frame was loaded from an account, and its hash is that account's `codeHash`. Implementations should record it when the frame is entered and should not hash the frame's code when `SETCODEFROM` executes, because the conditions are evaluated before any gas is charged.

An account under construction can be called before its initcode returns, for example through a callback from a contract that the initcode calls. Such a call executes no code, as for any account under construction, also after a successful `SETCODEFROM` in the same initcode: the adopted code runs only once the creation has completed, against the storage that the initcode wrote.

Recording adopted bytecode in the BAL would let one `SETCODEFROM`, at `9300` gas for a warm source, add up to the maximum code size to the BAL, below one gas per byte, where the [EIP-7928](./eip-7928.md) `bal_items` bound assumes small items. An adoption instead adds a 32-byte hash, and because a source created in the current transaction is invalid, the hash always resolves, so no adoption adds bytecode.

Mempool rules that assume deployed code is immutable must account for `SETCODEFROM`; see [Public Mempool](#public-mempool).

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
