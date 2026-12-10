---
eip: 7851
title: Code-Controlled EOA Delegation
description: Allow EIP-7702 delegated EOAs to update delegation through code while permanently disabling residual ECDSA authority.
author: Liyi Guo (@colinlyguo), Nicolas Consigny (@nconsigny)
discussions-to: https://ethereum-magicians.org/t/eip-7851-code-controlled-eoa-delegation/22344
status: Draft
type: Standards Track
category: Core
created: 2024-12-27
requires: 7702, 8038
---

## Abstract

This EIP extends [EIP-7702](./eip-7702.md) with an ECDSA-disabled delegation prefix `0xef0101` and a self-only EVM instruction `SETSELFDELEGATE`. EIP-7702 bootstraps delegation by writing `0xef0100 || delegate_address` through the original EOA key. Delegated wallet code can then call `SETSELFDELEGATE` to write `0xef0101 || delegate_address`, permanently disabling residual ECDSA authority while preserving code-controlled delegate updates.

## Motivation

[EIP-7702](./eip-7702.md) bootstraps delegation with the original EOA key, but after control has moved into wallet code, users may operate the account through the wallet code itself. This EIP lets wallet code control the delegation lifecycle and permanently disable residual protocol-level ECDSA authority.

## Specification

`||` denotes byte concatenation.

`0xef0100 || delegate_address` is an ECDSA-enabled delegation, and `0xef0101 || delegate_address` is an ECDSA-disabled delegation. ECDSA-disabled means the original ECDSA key can no longer authorize transactions or [EIP-7702](./eip-7702.md) delegation changes. It does not mean the delegate target is frozen forever: wallet code is capable of updating the delegate while staying ECDSA-disabled. The irreversible invariant is that once ECDSA authority is disabled, it can never be restored.

### Parameters

| Parameter | Value |
| --- | --- |
| `SETSELFDELEGATE_OPCODE` | `0xA7` |
| `SETSELFDELEGATE_ACCESS_GAS` | `100` |
| `SETSELFDELEGATE_WRITE_GAS` | `9000` |

`SETSELFDELEGATE_ACCESS_GAS` and `SETSELFDELEGATE_WRITE_GAS` equal `WARM_ACCESS` and `ACCOUNT_WRITE` of [EIP-8038](./eip-8038.md).

### Delegated Code Execution

Clients must treat `0xef0101 || delegate_address` identically to `0xef0100 || delegate_address` for delegated code execution.

### SETSELFDELEGATE

`SETSELFDELEGATE(delegate_address)` is self-only. Define `authority` as the current execution-context address. The instruction updates only `authority`.

The instruction takes one stack item. The low 160 bits of the stack item are interpreted as `delegate_address`. Like `RETURN`, it ends the current call frame, so it pushes nothing.

Before execution:

```text
[..., delegate_address]
```

After execution, the call frame has exited.

The instruction costs `SETSELFDELEGATE_ACCESS_GAS` for each execution attempt.

Let `code` be the raw account code stored in state for `authority`, not the code obtained by following the delegation indicator for the current frame.

`SETSELFDELEGATE` must cause an exceptional halt if any of the following hold:

- Executed in a static context.
- `code` is not a 23-byte delegation indicator starting with `0xef0100` or `0xef0101` (including regular deployed contracts, empty accounts, and accounts under construction).
- `delegate_address == address(0)`.

Otherwise, let `indicator` be `0xef0101 || delegate_address`. If `indicator` differs from the pending delegation indicator of `authority`, or from `code` if none is pending, charge `SETSELFDELEGATE_WRITE_GAS`. Record `indicator` as the pending delegation indicator of `authority`, replacing any recorded before. Then exit the current call frame successfully with empty return data, as `RETURN` with a zero-length region would.

Recording does not change `code(authority)`. Pending delegation indicators follow normal EVM revert semantics: if a call frame reverts or halts exceptionally, each account has again the pending delegation indicator, if any, that it had when the frame was entered. `SETSELFDELEGATE_WRITE_GAS` is not returned when a pending indicator is replaced or discarded.

Pending delegation indicators are written when a top-level frame ends without reverting and without an exceptional halt: `code(authority)` of every account for which an indicator is pending is set to that indicator, and the pending indicators are cleared. A top-level frame is a frame that has no calling frame: the frame of a transaction, each frame of an [EIP-8141](./eip-8141.md) frame transaction, or a call that the protocol makes during block processing. The write charges no gas and cannot fail. In a frame transaction, the write is one of that frame's state changes: the frames that follow use the new indicator, and the write is undone if that frame's state changes are reverted afterwards.

Until the write, `code(authority)` is unchanged for every observer. `EXTCODESIZE`, `EXTCODEHASH`, and `EXTCODECOPY` of `authority` observe the indicator the account still holds, without following it. Calls that target `authority`, including re-entrant ones, follow that indicator. Every call frame keeps executing the code that was loaded for it, to which `CODESIZE` and `CODECOPY` refer. No instruction returns a pending indicator.

When [EIP-8037](./eip-8037.md) is active, the write creates no state, since it replaces a 23-byte delegation indicator with another, and charges no state gas.

Once written, an indicator recorded from an ECDSA-enabled delegation disables ECDSA authority and sets the delegate. One recorded from an ECDSA-disabled delegation redelegates while keeping ECDSA authority disabled.

### Validation

During [EIP-7702](./eip-7702.md) authorization processing, if `authority` currently has code that is exactly 23 bytes long and starts with `0xef0101`, any authorization signed by `authority` must be considered invalid and skipped.

An ECDSA-authenticated transaction whose recovered sender has code that is exactly 23 bytes long and starts with `0xef0101` in the current state is invalid and must not be included in a block. Transaction pools must reject such transactions.

When processing a new block, transaction pools should also evict pending ECDSA-authenticated transactions whose sender now has an ECDSA-disabled delegation.

### Public Mempool

These rules apply only to public mempool validation and do not affect consensus.

For [ERC-7562](./eip-7562.md) user-operation validation and [EIP-8141](./eip-8141.md) frame-transaction validation-prefix execution, `SETSELFDELEGATE` should be banned, as `SELFDESTRUCT` is. Because an account with `0xef0101 || delegate_address` can still update its delegate through `SETSELFDELEGATE`, public mempool rules should treat it as having mutable code, like an EIP-7702 delegation indicator. Regular deployed contracts cannot have their code modified by `SETSELFDELEGATE` and require no additional mempool rules.

## Rationale

[EIP-7702](./eip-7702.md) bootstraps delegation with the original EOA key. After bootstrap, the account may be controlled through wallet code, passkeys, multisig, social recovery, or modules. The ECDSA-disabled lifecycle should therefore be available from the delegated account's execution path.

`SETSELFDELEGATE` moves this decision into wallet code. The first successful call permanently disables residual ECDSA authority. Later calls may update the delegate, but ECDSA remains disabled.

`SETSELFDELEGATE` records the new indicator, and the protocol writes it when the top-level frame ends. Code that an account holds therefore never changes while a top-level frame executes, which is the case today. A contract that reads an account's delegate and then calls the account more than once runs the code it checked in every call, and no call frame keeps running a delegate that the account has already replaced. Writing at once would let a caller run the new delegate right after the instruction, at the price of these two properties. A wallet does not need it to check a new delegate, since it can run that code with `DELEGATECALL` first.

`SETSELFDELEGATE` ends the call frame that executes it, as `RETURN` does and as [EIP-8141](./eip-8141.md)'s `APPROVE` does. Every failure halts, so the instruction has no result to push. Halting when `authority` does not hold a delegation indicator preserves existing halt behavior for regular contracts.

A zero `delegate_address` halts. Under [EIP-7702](./eip-7702.md) an authorization to the zero address clears the delegation, which here would restore ECDSA authority to an account that disabled it. An account that wants to give up all authority can delegate to an address that holds no code.

An account without code cannot execute `SETSELFDELEGATE`. The default code of [EIP-8141](./eip-8141.md) defines a separate set-delegate operation that writes an ECDSA-disabled delegation for such an account, at `SETSELFDELEGATE_WRITE_GAS`.

`SETSELFDELEGATE_ACCESS_GAS` and `SETSELFDELEGATE_WRITE_GAS` are `WARM_ACCESS` and `ACCOUNT_WRITE` of [EIP-8038](./eip-8038.md): the instruction accesses the current account, which is already warm, and its code hash is written only if the indicator changes. An execution that records no new indicator therefore costs `100` gas, and one that records a new one costs `9100`. The write is charged when the indicator is recorded, since the deferred write cannot fail for lack of gas. The instruction does not access the delegate, verify a signature, process an authorization tuple, increment the account nonce, or touch another account. Under [EIP-8037](./eip-8037.md) the write replaces an existing indicator, which EIP-7702 authorizations also perform without a state-gas charge, so only the execution cost applies.

## Backwards Compatibility

Existing `0xef0100 || delegate_address` delegations are unchanged. Clients that implement this EIP must recognize `0xef0101 || delegate_address` as a delegation for execution and as an ECDSA-disabled authority for validation. Because `SETSELFDELEGATE` halts unless `authority` holds a delegation indicator, existing accounts with regular deployed code continue to halt on this opcode as before.

## Security Considerations

Entering ECDSA-disabled delegation is irreversible with respect to ECDSA authority. The original EOA key can never restore ECDSA authority after `0xef0101` is set.

Wallet code can still update the delegate while remaining ECDSA-disabled. Wallets should expose `SETSELFDELEGATE` only after explicit user confirmation and treat it as the highest privilege.

Because the write is deferred, calls that target `authority` in the same transaction, or in the same frame of an EIP-8141 frame transaction, keep following the previous indicator until the top-level frame ends, also after the instruction has executed. A wallet that replaces a compromised delegate must treat the previous delegate as active until then.

For the same reason, a wallet cannot call its new delegate before the write. To check the new delegate first, it can run that code with `DELEGATECALL` before it executes `SETSELFDELEGATE`. This does not show that the delegate can run for the account: `DELEGATECALL` follows a delegation indicator at its target and executes a precompile, while a delegate that holds a delegation indicator or is a precompile cannot run for the account, as described below. The wallet must also check that the new delegate holds code that is not a delegation indicator.

`SETSELFDELEGATE` accepts any non-zero `delegate_address` that an EIP-7702 authorization accepts, and delegated code resolution stops after one indirection as under EIP-7702. A delegate that is a precompile, or an address that will never hold code, resolves to empty code. A delegate that itself holds a delegation indicator, including `authority` itself, resolves to that indicator, which cannot execute. Under EIP-7702 the original key can repair such a delegation; after `0xef0101` is set, no key can, and the account can never act again. Wallet code must verify the new delegate before naming it. Delegating to an address at which code is deployed later, such as a counterfactual `CREATE2` address, is valid, and whoever can deploy code there then controls the account. This includes a delegate created in the same transaction, which [EIP-6780](./eip-6780.md) still lets `SELFDESTRUCT` remove: its address can receive other code afterwards. Wallet code cannot detect this case, so the software that builds the transaction must not name a delegate that the same transaction creates unless it knows that the delegate's code cannot be removed.

The execution load change is small. Execution paths that already resolve delegated code can reuse the existing delegation-code lookup. Transaction pools may need one additional account-code read for the sender to reject ECDSA-authenticated transactions from ECDSA-disabled authorities.

This EIP only invalidates protocol-level ECDSA-authenticated transactions and [EIP-7702](./eip-7702.md) authorizations. Contracts that verify ECDSA signatures directly, such as token `permit` functions, will not automatically reject signatures from an ECDSA-disabled authority. A separate proposal is needed to apply a corresponding restriction to the `ecRecover` precompile.

A future hard fork may let an ECDSA-disabled account hold regular code in place of a delegation indicator, for example with an instruction such as `SETCODEFROM` of [EIP-8298](./eip-8298.md). Developers have to expect that the following may change, and contracts that cannot be upgraded should not rely on any of it:

- The code of an ECDSA-disabled account is a 23-byte delegation indicator, and its delegate can be read from it.
- Code that is not a delegation indicator never changes once the transaction that deployed it has ended.
- The storage of an account with regular code was written only by its initcode and by that code.
- An account with regular code never had an ECDSA key.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
