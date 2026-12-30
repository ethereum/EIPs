---
title: Keep transaction sender after SELFDESTRUCT
description: Prevent SELFDESTRUCT from deleting or resetting the transaction sender, even if created in the same transaction
author: Milos Costantini (@milonite), Gary Rong (@rjl493456442), Jochem Brouwer (@jochem-brouwer), Rahul (@raxhvl), Thomas Thiery (@soispoke), lightclient (@lightclient)
discussions-to: https://ethereum-magicians.org/t/frame-transaction/27617
status: Draft
type: Standards Track
category: Core
created: 2026-12-29
requires: 161, 2929, 3529, 6780, 7708, 7928, 8037, 8246
---

## Abstract

This EIP modifies the `SELFDESTRUCT` (`0xFF`) opcode across all transaction types so that it never deletes or resets the transaction sender, even if the sender was created in the same transaction. When the executing account is the transaction sender, `SELFDESTRUCT` transfers the account's balance to the beneficiary and halts the frame while leaving its nonce, code, and storage intact. For every other account, [EIP-6780](./eip-6780.md) and [EIP-8246](./eip-8246.md) apply unchanged.

## Motivation

Two fundamental invariants protect Ethereum transactions from replay: every included transaction strictly increases its sender's nonce, and no account's nonce decreases across committed state transitions.

Historically, existing transaction types enforced "a transaction never deletes its own sender" structurally. Because the sender's nonce is incremented before execution, [EIP-3607](./eip-3607.md) rejects senders with non-delegation code, and [EIP-684](./eip-684.md) and [EIP-3541](./eip-3541.md) prevent deploying code at an address that already has a nonzero nonce or code, the transaction sender could never enter the EIP-6780 same-transaction created set. [EIP-7702](./eip-7702.md) authorities receive the same protection because their nonces are incremented before execution.

Transaction types that allow a transaction to deploy its own sender before payment approval increments the sender's nonce, such as [EIP-8141](./eip-8141.md) frame transactions, expose a gap in EIP-6780 and EIP-8246. If that newly created sender executes `SELFDESTRUCT` in the same transaction, end-of-transaction clearing resets its nonce to `0` and clears its code and storage. This erases the nonce increment made during the transaction, allowing the exact same transaction (with `nonce == 0`) to pass the nonce check again and charge its payer repeatedly.

Making this invariant explicit at the opcode level for all transaction types closes the replay vector without coupling `SELFDESTRUCT` semantics to a specific transaction type. Unlike full `SELFDESTRUCT` deactivation ([EIP-4758](./eip-4758.md)), it preserves backward compatibility for existing contracts that rely on same-transaction `CREATE2` and `SELFDESTRUCT` patterns, such as reusable deposit-sweeping addresses.

## Specification

The key words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT", "SHOULD", "SHOULD NOT", "RECOMMENDED", "NOT RECOMMENDED", "MAY", and "OPTIONAL" in this document are to be interpreted as described in [RFC 2119](https://www.rfc-editor.org/rfc/rfc2119) and [RFC 8174](https://www.rfc-editor.org/rfc/rfc8174).

### Transaction Sender

For the purposes of this specification, the **transaction sender** is the account whose nonce authorizes the transaction for replay protection:

- For signature-authenticated transaction types, this is the address recovered from the transaction signature.
- For transaction types that declare an explicit sender field, this is that sender address.

The transaction sender is fixed for the entire transaction. Implementations MUST identify the transaction sender from the transaction itself rather than from the `ORIGIN` (`0x32`) opcode when a transaction type can override `ORIGIN` during execution.

### `SELFDESTRUCT` Behavior

The behavior of `SELFDESTRUCT` (`0xFF`), as previously modified by EIP-6780 and EIP-8246, is updated as follows:

1. When `SELFDESTRUCT` is executed in a transaction other than the one in which the executing account was created, **or when the executing account is the transaction sender**:

   - The current execution frame halts.
   - The executing account MUST NOT be marked for end-of-transaction clearing or deletion; its nonce, code, and storage remain intact.
   - `SELFDESTRUCT` transfers the entire balance of the executing account to the beneficiary. If the beneficiary is the executing account itself, there is no net change in balances and no Ether is burned.
   - Note that [EIP-7708](./eip-7708.md) transfer log rules, [EIP-3529](./eip-3529.md) zero-refund rules, [EIP-2929](./eip-2929.md) access-cost rules, and [EIP-8037](./eip-8037.md) gas accounting remain unchanged.

2. When `SELFDESTRUCT` is executed in the same transaction in which the executing account was created, **and the executing account is not the transaction sender**:

   - `SELFDESTRUCT` continues to behave as specified by EIP-6780 and EIP-8246:
     - The current execution frame halts.
     - `SELFDESTRUCT` transfers the entire balance of the executing account to the beneficiary. If the beneficiary is the executing account itself, the balance remains unchanged per EIP-8246.
     - At transaction finalization (if the `SELFDESTRUCT` was not reverted), the account's nonce is reset to `0`, its code is cleared, its storage is cleared, and its remaining balance is preserved. If the resulting balance is `0`, the empty account is removed per [EIP-161](./eip-161.md).
   - Note that EIP-7708, EIP-3529, EIP-2929, and EIP-8037 rules remain unchanged.

Summary of `SELFDESTRUCT` behavior:

| Executing account | EIP-6780 and EIP-8246 | With this EIP |
| --- | --- | --- |
| Not created in the same transaction | Transfer only (`SENDALL`) | Transfer only (`SENDALL`) |
| Created in the same transaction, is transaction sender | Transfer and reset at finalization | **Transfer only (`SENDALL`)** |
| Created in the same transaction, not transaction sender | Transfer and reset at finalization | Transfer and reset at finalization |

### Block-Level Access Lists

When the executing account is the transaction sender, the [EIP-7928](./eip-7928.md) rule for in-transaction `SELFDESTRUCT` MUST NOT apply to it. Because the account is not cleared at transaction finalization, the block access list MUST record its post-transaction balance, nonce, code, and storage changes as for any other surviving account.

## Rationale

### Generalizing across all transaction types

Applying the rule to all transaction types makes an invariant that has held since genesis explicit at the opcode level, rather than introducing a frame-transaction-only special case in `SELFDESTRUCT`. Legacy through EIP-7702 transactions cannot trigger the new branch because their sender's nonce is already nonzero before EVM execution begins, so no existing transaction behaves differently across envelopes. Any future transaction type that defers the sender nonce increment automatically inherits the same replay protection.

### Scope

Only the transaction sender's nonce protects the transaction from replay, so the exemption covers a single account per transaction. Contracts that create and destroy other accounts in one transaction—including a separate gas payer in a sponsored transaction—continue to work as specified by EIP-6780 and EIP-8246. As a result, a self-deployed sender's code and storage persist after `SELFDESTRUCT`, and no later creation can target its address.

### Interaction with created-account tracking

Implementations that track same-transaction created accounts for bookkeeping beyond `SELFDESTRUCT` deletion (such as original-storage lookups) should still record the transaction sender as created and apply this exclusion only when marking accounts for `SELFDESTRUCT` clearing or executing the finalization clearing pass.

### Narrower scope than EIP-4758

Deactivating same-transaction `SELFDESTRUCT` globally via EIP-4758 also prevents sender replay, but breaks active mainnet contracts that use same-transaction `CREATE2` and `SELFDESTRUCT` to sweep reusable deposit addresses. Keeping only the transaction sender closes the replay bug with minimal specification and implementation complexity and without disrupting deployed contracts.

## Backwards Compatibility

This EIP requires a hard fork, since it modifies EVM consensus rules.

For legacy, [EIP-2930](./eip-2930.md), [EIP-1559](./eip-1559.md), [EIP-4844](./eip-4844.md), and EIP-7702 transactions, there is no behavioral change because the transaction sender cannot be created during the transaction in which it is the sender.

For transaction types that allow a transaction to create its own sender (such as EIP-8141), a sender that executes `SELFDESTRUCT` in the same transaction will no longer have its nonce, code, or storage cleared at transaction finalization, and subsequent `CREATE2` deployments to that address will collide under EIP-684.

## Test Cases

Implementations should verify the following cases:

1. **Self-deployed sender executes `SELFDESTRUCT` to a different beneficiary**: the sender's balance moves to the beneficiary (with the EIP-7708 transfer log if nonzero), its nonce, code, and storage persist, the EIP-7928 block access list records its nonce, code, and storage changes rather than in-transaction `SELFDESTRUCT` reads, and replaying the exact same transaction in the same block or a later block is rejected due to a nonce mismatch.
2. **Self-deployed sender executes `SELFDESTRUCT` to itself**: the sender's balance, nonce, code, and storage all persist and no Ether is burned.
3. **Subsequent transaction from the preserved sender**: a follow-up transaction using the incremented nonce executes against the sender's persisted code and storage.
4. **Sender `SELFDESTRUCT` invoked when `ORIGIN` differs from the transaction sender**: if a transaction type overrides `ORIGIN` in some frames (such as a `DEFAULT` frame in EIP-8141) and that frame triggers `SELFDESTRUCT` in the sender's context, the sender is still preserved.
5. **Non-sender created and destroyed in the same transaction**: creating and self-destructing any other account (including a separate payer in a sponsored transaction, or any contract in legacy through EIP-7702 transactions) still resets its nonce, code, and storage at finalization under EIP-6780 and EIP-8246.
6. **Reverted `SELFDESTRUCT` on the transaction sender**: if the frame or call executing `SELFDESTRUCT` reverts, the balance transfer is rolled back as usual.

## Security Considerations

- **Replay protection**: Preserving the transaction sender's nonce ensures that `SELFDESTRUCT` cannot undo a transaction's nonce consumption.
- **Immutable sender vs. `ORIGIN`**: Implementations must compare the executing account against the immutable transaction sender, not against a mutable `ORIGIN` context value. If an implementation compared against `ORIGIN` in a transaction type where `ORIGIN` can differ from the transaction sender (for example, `ENTRY_POINT` in EIP-8141 `DEFAULT` or `VERIFY` frames), a self-deployed sender could still be reset and replayed.
- **Other end-of-transaction reset mechanisms**: This EIP applies only to `SELFDESTRUCT` (`0xFF`). Any other mechanism that clears or resets accounts at transaction finalization (for example, `TCREATE` in [EIP-8360](./eip-8360.md)) must independently preserve the sender-nonce invariant, such as by rejecting creation at the transaction sender's address.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
