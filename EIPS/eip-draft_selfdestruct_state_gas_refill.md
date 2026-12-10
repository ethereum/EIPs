---
title: State Gas Refill on SELFDESTRUCT
description: Refill account and code state gas for contracts created and destroyed in the same transaction
author: Milos Costantini (@milonite)
discussions-to: https://ethereum-magicians.org/t/TODO-set-after-the-forum-thread-exists/0
status: Draft
type: Standards Track
category: Core
created: 2026-12-10
requires: 6780, 7778, 8037, 8246
---

## Abstract

This EIP refills state gas for accounts that are created and destroyed by `SELFDESTRUCT` in the same transaction. Under [EIP-8037](./eip-8037.md) such a transaction pays state gas for an account leaf and for deposited code. At transaction finalization, [EIP-6780](./eip-6780.md) and [EIP-8246](./eip-8246.md) clear the code and, at zero balance, remove the leaf. When execution ends, and before any refund or fee payment, the transaction gets back the code-deposit state gas of each such account. It also gets back the account-creation state gas when the account had no leaf at transaction start and leaves none. State gas for storage is not refilled. In an [EIP-8141](./eip-8141.md) frame transaction the refill is one transaction-level amount that changes no frame receipt.

## Motivation

EIP-8037 meters state growth in a separate state gas dimension. Its rationale states that counting gross state gas "would make `block_state_gas_used` overstate actual state growth and invalidate the `CPSB` derivation, which assumes the block's state-gas approximates bytes written to state."

EIP-8037 refills state gas when a call frame reverts, when a `CALL*` or `CREATE` fails, and when a storage slot is set and reset in one transaction. It gives no refill when a contract is created and destroyed in one transaction. Such a contract leaves no code and no storage, and at zero balance it leaves no account leaf. Its state gas still counts toward `block_state_gas_used`.

The cost is large. Under EIP-8037, a transaction whose `CREATE2` runs initcode that executes `SELFDESTRUCT` costs 215,636 gas. Of this, 183,600 is state gas for an account that does not remain, which is 85% of the price. Under the rules of the Osaka fork the same transaction costs 58,036 gas. The price is 3.7 times as high under EIP-8037. With this EIP the same transaction costs 32,036 gas. That is below the Osaka value. [EIP-2780](./eip-2780.md) lowers the intrinsic cost of this transaction from 21,000 to 15,000. EIP-8037 and [EIP-8038](./eip-8038.md) replace the `GAS_CREATE` of 32,000 with 12,000 of execution gas plus the state gas. The values 215,636 and 32,036 were measured with the existing execution-specs test `test_create_selfdestruct_no_refund_account_and_storage`. The Osaka value was measured with the same transaction on the Osaka fork of the reference specification.

The pattern is in use. A count by the author over the mainnet blocks of 2 December 2026 found 2,581 transactions that created a contract and destroyed it in the same transaction. When such a contract has no account leaf before the transaction, each cycle pays 183,600 state gas for a leaf that does not remain.

## Specification

The key words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT", "SHOULD", "SHOULD NOT", "RECOMMENDED", "NOT RECOMMENDED", "MAY", and "OPTIONAL" in this document are to be interpreted as described in [RFC 2119](https://www.rfc-editor.org/rfc/rfc2119) and [RFC 8174](https://www.rfc-editor.org/rfc/rfc8174).

`CPSB` and `STATE_BYTES_PER_NEW_ACCOUNT` are the parameters of EIP-8037. The instructions named in this EIP are `SSTORE` (`0x55`), `CREATE` (`0xf0`), `CALL` (`0xf1`), `DELEGATECALL` (`0xf4`), `CREATE2` (`0xf5`) and `SELFDESTRUCT` (`0xff`), and `TXPARAM` (`0xb0`) and `FRAMEPARAM` (`0xb3`) of EIP-8141. `CALL*` is the `CALL` family as in EIP-8037.

### Definitions

The *deletion set* `D` of a transaction is the set of accounts that are marked for deletion under EIP-6780 when the execution of the transaction ends. An account is in `D` when it executed `SELFDESTRUCT` as the executing account in the transaction that created it, and that `SELFDESTRUCT` was not undone. A revert or an exceptional halt of an enclosing call frame undoes it. `D` is the set of accounts that EIP-8246 modifies at transaction finalization. Each account is in `D` at most once.

The *read point* is the moment when the execution of the transaction has ended and no gas refund, fee payment or EIP-8246 modification of the transaction has been applied.

An account *existed at transaction start* when it was existent, under the existence rule of EIP-8037, in the state after all earlier transactions of the block. For an account in `D` this is the same as a non-zero balance at transaction start. An account with a non-zero nonce or non-empty code at transaction start cannot be the target of a contract creation in the transaction ([EIP-684](./eip-684.md)).

The *gas refund recipient* is the sender for a transaction that is not an EIP-8141 frame transaction, and the payer for a frame transaction.

### Refill Amount

At the read point, compute:

```python
selfdestruct_refill = 0
for account in D:
    selfdestruct_refill += len(code(account)) * CPSB
    if (
        not existed_at_transaction_start(account)
        and balance(account) == 0
        and account != block.coinbase
        and account != gas_refund_recipient
    ):
        selfdestruct_refill += STATE_BYTES_PER_NEW_ACCOUNT * CPSB
```

`code(account)` and `balance(account)` are read at the read point. State gas charged for the storage of an account in `D` is not refilled. The account part does not depend on which operation of the transaction paid for the leaf. Examples are a `CREATE` or `CREATE2`, a contract-creation transaction, a `CALL*` with value, a `SELFDESTRUCT` beneficiary charge and an EIP-8141 frame value transfer. A `SELFDESTRUCT` beneficiary charge for an account that is not in `D` is not refilled.

### Transactions Other Than Frame Transactions

For a transaction that is not an EIP-8141 frame transaction, compute `selfdestruct_refill` at the read point. The EIP-8037 values then are:

```python
tx_gas_used_before_refund = (
    tx.gas
    - tx_output.gas_left
    - tx_output.state_gas_reservoir
    - selfdestruct_refill
)
tx_state_gas = tx_output.evm_state_gas_used - selfdestruct_refill
```

All other formulas of EIP-8037 apply unchanged to these two values: the refund cap, the calldata floor, `tx_gas_used`, the block-level accounting of EIP-8037 in its [EIP-7778](./eip-7778.md) form, and the receipt.

This is the same as crediting `selfdestruct_refill` to `state_gas_reservoir` and decrementing `evm_state_gas_used` by `selfdestruct_refill`, once. An implementation that derives `evm_state_gas_used` from the reservoir MUST NOT subtract the refill a second time.

The refill is not subject to the refund cap. It is not the LIFO refill operation of EIP-8037: no call frame remains to spend it, and `gas_left` does not change. If the top-level call frame reverts or halts exceptionally, `D` is empty and `selfdestruct_refill` is zero. `selfdestruct_refill` never exceeds `evm_state_gas_used`, and no clamp applies.

### Frame Transactions

When EIP-8141 is active, the following applies to a frame transaction. The transaction is the whole frame transaction. A contract created in one frame and marked by `SELFDESTRUCT` in the same or a later frame is in `D`. A mark made in a frame that reverts or halts exceptionally, or in a frame of an atomic batch that is unrolled, is not in `D`.

The read point is after the last frame, after every atomic-batch unroll and after the check that a frame approved payment. It is before `tx_unused_gas` is computed. The gas refund recipient is the payer.

`selfdestruct_refill` is not attributed to any frame. It changes no frame receipt, no `state_gas_left`, and no value that `FRAMEPARAM` or `TXPARAM` returns. Settlement uses:

```python
tx_unused_gas = sum(
    (frame.limits.execution - frame_receipt.gas_used.execution)
    + (frame.limits.state - frame_receipt.gas_used.state)
    for frame, frame_receipt in zip(tx.frames, frame_receipts)
) + selfdestruct_refill

tx_state_gas = sum(fr.gas_used.state for fr in frame_receipts) - selfdestruct_refill
```

These two formulas replace the `tx_unused_gas` and `tx_state_gas` formulas of EIP-8141 transaction settlement. All other settlement and block-accounting formulas of EIP-8141 apply unchanged. The sum of the frame receipts' `gas_used.state`, less `selfdestruct_refill`, is the transaction's final state gas. `selfdestruct_refill` never exceeds that sum.

### Invariant

For each account in `D`, the refill never exceeds the state gas that the same transaction charged, and did not undo, for that account's leaf and code. This holds because the protocol has two properties:

1. Code enters an account created in the transaction only through its code deposit, which charges `L * CPSB` of state gas for `L` bytes of code.
2. Every account leaf that the transaction creates before the read point is charged `STATE_BYTES_PER_NEW_ACCOUNT * CPSB` of state gas.

A later EIP can add another path that writes code into an account created in the transaction. It can also create an account leaf without that state gas charge. Such an EIP MUST specify how it interacts with this refill.

### Code of Deleted Accounts

The code of an account in `D` is not part of the state after the transaction. A client MUST NOT add that code to the state it stores unless an account in the state after the transaction has the same code hash.

## Rationale

### Refill at the End of the Transaction

The fate of an account is known only when execution ends. Value can arrive after `SELFDESTRUCT`, and EIP-8246 then keeps a balance-only leaf. Code can be deposited after a `SELFDESTRUCT` that ran through `DELEGATECALL` in initcode. The opcode can run more than once, and an enclosing call frame can still revert. A refill at the opcode would also be spendable in the same transaction, so one gas budget could pay many create-and-destroy cycles. In a frame transaction it would credit the destroying frame, which may not have paid the charge.

The end of the transaction is an existing metering point. EIP-8037 names it as one. Under EIP-8037, a cross-frame `SSTORE` refill that reaches the top-level call frame is returned to the sender by the end-of-transaction settlement. EIP-8141 returns a cross-frame refill during transaction settlement. An earlier version of EIP-8037 applied its `SELFDESTRUCT` refill at the same point.

The refill comes before the refund cap and before the fee payments. A term after the cap would leave the refilled state gas in the base of the refund cap, and the fee payments depend on the refill.

### Account and Code Without Storage

The code of an account in `D` never remains, and its leaf does not remain at zero balance, so their charges are refilled. Storage is not refilled. A walk over the storage slots of every deleted account was the largest part of earlier implementations of a refill, and the part where they differed most. A contract can clear its slots before `SELFDESTRUCT` and receive the existing `SSTORE` refill of EIP-8037.

An account that was not created in the transaction is not in `D`. When it runs `SELFDESTRUCT`, it keeps its leaf and gets no refill, as under EIP-8037.

### Leaf at Transaction Start

The account part depends on whether the account had a leaf at transaction start. It does not depend on which operation paid for the leaf. A leaf paid by a value transfer or by a `SELFDESTRUCT` beneficiary charge, and then used for a contract creation, is refilled like a leaf paid by the creation. A rule keyed on the creation charge would keep 183,600 state gas in these cases for a leaf that is gone.

For an account in `D` the only input from the state at transaction start is whether its balance was zero. [EIP-7928](./eip-7928.md) already makes clients compare the post-finalization balance, nonce and code of exactly these accounts with their pre-transaction values.

### Coinbase and Gas Refund Recipient

The fee payments come after the read point. A priority fee to `block.coinbase` or a gas refund to the payer can give a balance to an account in `D`, and EIP-8246 then keeps its leaf. The account part is therefore excluded for these two accounts. In a frame transaction the priority fee depends on `gas_used`, so a test on the fee amount would be circular. In a transaction that is not a frame transaction the sender is never in `D`. The exclusion can only lower the refill. It withholds the account part for a leaf that is removed only when the fee or the refund is zero.

### One Term in Frame Transactions

In a frame transaction the refill is one transaction-level term, like `refund_counter` and the calldata floor. A frame receipt keeps the state gas that the frame paid during execution, which is also the last value that `FRAMEPARAM` could return for that frame. Net frame receipts with the amounts of this EIP would need a record of the paying frame at every operation that can create a leaf. The term adds no journal entry, no owner record and no rollback rule, and frame execution does not change. Receipts of other transaction types carry no state gas.

### No Clamp

The invariant bounds the refill by the state gas of the same transaction, so no clamp is needed. A clamp would hide a broken invariant. A clamp in an earlier implementation of the refill under-refilled contract-creation transactions.

### Separate EIP

EIP-8037 and EIP-8246 are already scheduled for inclusion in a network upgrade, so this EIP leaves both unchanged. One rule covers every transaction type. An earlier version of EIP-8037 refilled the account, storage and code state gas of these accounts at the end of the transaction, and that rule was later removed. The amount rule for the account and the code follows an earlier proposed change to EIP-8037 that was not merged.

### Relation to SELFDESTRUCT Deprecation

`SELFDESTRUCT` is deprecated by [EIP-6049](./eip-6049.md). This EIP changes no behavior of the opcode. It only prices state that does not remain. If [EIP-4758](./eip-4758.md) deactivates `SELFDESTRUCT`, `D` is always empty and the refill is zero, so the two EIPs do not conflict. [EIP-8360](./eip-8360.md) proposes `TCREATE` with an address prefix that differs from the one of `CREATE2`, so addresses that are already computed with `CREATE2` cannot move to it.

## Backwards Compatibility

This EIP requires a hard fork, since it changes consensus rules. No opcode changes its behavior, and no contract observes the refill during execution. The block state gas of an affected transaction falls by `selfdestruct_refill`. Its gas used, its receipt `cumulative_gas_used`, the block `gas_used` and the fee paid by the sender or payer never rise.

In a frame transaction every frame receipt is unchanged, and `FRAMEPARAM` and `TXPARAM` return the same values. A tool that derives the state gas of a frame transaction from the sum of its frame receipts overstates it by `selfdestruct_refill`.

## Test Cases

The table gives `selfdestruct_refill`, the block state gas and the gas used (the last receipt `cumulative_gas_used`) without and with this EIP. `CPSB` is 1,530. The header and receipt values were measured with the execution-specs reference specification, once unchanged and once with the rule of this EIP added. A block state gas of 0 follows from a header value that equals the execution gas. The gas used depends on the exact test transaction, for example its calldata and factory code.

| # | Case | Refill | Block state gas | Gas used |
|---|---|---|---|---|
| 1 | `CREATE2`, initcode runs `SELFDESTRUCT` to an existing account, value 0 | 183,600 | 183,600 to 0 | 215,636 to 32,036 |
| 2 | As case 1, and the initcode writes one new storage slot | 183,600 | 281,520 to 97,920 | 325,662 to 142,062 |
| 3 | Contract-creation transaction with value 1, initcode runs `SELFDESTRUCT` to itself | 0 | 183,600 to 183,600 | 212,636 to 212,636 |
| 4 | An earlier transaction of the block sends 1 wei to `X`; this transaction creates `X` with `CREATE2`, and the initcode sends the balance away with `SELFDESTRUCT` | 0 | 183,600 to 183,600 | unchanged |
| 5 | A value `CALL` of 1 wei creates the leaf of `Y`; `CREATE2` then creates `Y`, and the initcode sends the balance away with `SELFDESTRUCT` | 183,600 | 183,600 to 0 | 231,399 to 47,799 |
| 6 | `CREATE2` of `A` with 1 wei; the initcode of `A` runs `SELFDESTRUCT` to `Y` and pays its leaf; `CREATE2` then creates `Y`, which destroys itself | 367,200 | 367,200 to 0 | 431,977 to 64,777 |
| 7 | Initcode runs `SELFDESTRUCT` through `DELEGATECALL`, then returns 65,536 bytes of code | 100,453,680 | 100,453,680 to 0 | 100,519,070 to 65,390 |
| 8 | `CREATE2` deploys 2 bytes of code at `block.coinbase`, a call destroys it, priority fee above 0 | 3,060 | 186,660 to 183,600 | 218,841 to 215,781 |
| 9 | Frame transaction: the payer is created with a balance and no prior leaf, pays, and destroys itself in a later frame | 64,260 | 247,860 to 183,600 | 285,448 to 221,188 |
| 10 | Frame transaction: the sender is deployed in frame 2 and destroyed in frame 6, with a separate payer | 316,710 | 414,630 to 97,920 | 482,556 to 165,846 |

In case 4 the 183,600 is the leaf charge of the earlier transaction, and `X` existed at transaction start. A client that reads the state at block start instead refills 183,600 against zero state gas used. In case 9 the payer keeps a balance of 26,551,371 wei from its gas refund, so its leaf remains and only its code is refilled. In cases 9 and 10 every frame receipt is unchanged.

## Security Considerations

1. Transient code. With this EIP, 65,536 bytes of code that are deposited and destroyed in one transaction cost 65,390 gas for the whole transaction (case 7). Without it they cost 100,519,070 gas. With a block gas limit of 120,000,000, about 1,579 such transactions fit in one block and deposit about 103 MB of code. The Specification therefore excludes the code of an account in `D` from the state after the transaction. A client that persisted it would store this code at the price of execution gas.
2. Bound on the refill. The invariant bounds the refill by charges of the same transaction, so the refill cannot create gas. `SETCODEFROM` of [EIP-8298](./eip-8298.md) charges no state gas for the code it installs and would break the first property. `PAY` of [EIP-5920](./eip-5920.md) charges `GAS_NEW_ACCOUNT`, which keeps the second property only if that charge is state gas.
3. Fee payments. A priority fee or a gas refund that reaches an account in `D` after the read point keeps its leaf. The coinbase and gas refund recipient exclusions prevent a refill for such a leaf (case 9).
4. Spending the refill. Inclusion still reserves `tx.gas` in the state dimension, and the refill comes after execution. No operation can spend it, and a transaction holds the gross state gas while it executes.
5. Transaction start. Existence at transaction start uses the state after the earlier transactions of the block. A client that reads the block-start state diverges from other clients (case 4).
6. Gas estimation. The gas a transaction needs is the value before the refill. A simulator that reports gas used after the refill underestimates the required `tx.gas` by up to `selfdestruct_refill`.
7. Block access lists. The refill reads only accounts in `D`, which EIP-7928 already records. An implementation that reads other accounts to find `D` can add them to its block access list by mistake.
8. Refund cap and calldata floor. The refill lowers the base of the refund cap and never raises the cap. The saving of the sender or payer is at most `selfdestruct_refill`. It is smaller when the refund cap binds, and in a transaction that is not a frame transaction also when the calldata floor binds.
9. Paymasters. A later frame reads values without the refill through `FRAMEPARAM`, because the refill comes after the last frame. The payer receives the saving through its gas refund at settlement.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
