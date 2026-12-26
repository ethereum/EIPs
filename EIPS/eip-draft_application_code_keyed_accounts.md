---
title: Application Code for Keyed Accounts
description: Keyed accounts run application code when called, while the default code keeps authenticating them
author: Kushal Babel (@babelkushal), Jan Camenisch (@jcamenisch-cat)
discussions-to: https://ethereum-magicians.org/t/eip-application-code-for-keyed-accounts/30970
status: Draft
type: Standards Track
category: Core
created: 2026-12-24
requires: 7702, 7851, 8037, 8141
---

## Abstract

[EIP-7702](./eip-7702.md) delegation allows EOAs to authorize other parties to perform actions on the account's behalf and to enforce restrictions of such actions. Wallets, applications and deployed delegate contracts are built on these flows, so they must keep working when accounts move to post-quantum keys. However, [EIP-8141](./eip-8141.md) moves an account to a post-quantum key by delegating it to the default code, which turns its ECDSA key off and keeps the new key in the account's storage. Such a keyed account runs no code of its own, and giving it application logic means delegating it to a wallet that then also authenticates it.

This EIP adds the delegation indicator `0xef0102 || app`. An account that holds it is a keyed account, which the default code authenticates in `VERIFY` frames. Calls to it and the `SENDER` and `DEFAULT` frames that target it execute the code of `app`, as they would execute an EIP-7702 delegate. A plain set-delegate operation of the default code sets, replaces or removes `app` and leaves the account's key as it is. A `SENDER` frame that targets `DEFAULT_ACCOUNT` reaches the operations of the default code for an account whose own frames execute `app`.

## Motivation

EIP-8141 lets an EOA move to a post-quantum key in one frame transaction, which the old ECDSA key and the new key both authenticate. Its set-key operation stores the new key in the account's storage and sets the account's code to `0xef0101 || DEFAULT_ACCOUNT`. `DEFAULT_ACCOUNT` is a reserved address that stands for the default code, which EIP-8141 specifies and clients evaluate natively. From then on, the old ECDSA key approves nothing for the account, neither a transaction nor an EIP-7702 authorization. In each frame transaction, a `PROOF` frame proves a signature of the new key, and the default code in the `VERIFY` frame approves the transaction if the proven key is the one in the account's storage.

A keyed account executes no code when it is called. An account that wants more, sets a wallet as its delegate with the set-delegate operation of EIP-8141, and its code becomes `0xef0101 || wallet`. The wallet's code then validates the account's transactions and carries whatever other logic the account needs.

The drawback of this design is that now the same code needs to handle transaction authentication as well as the application logic required for many use cases. That means that whoever supplies the application logic also provides the logic that authenticates the account. Wallet vendors will have to rewrite, audit and redeploy the new code, every user has to sign a transaction that switches to it, and applications built on today's delegates have to follow. Thus the code will become more complex while the platform needs to restrict what is allowed to be run for transaction verification, both in terms of the gas it can consume and which contracts are allowed to be run. As the delegated code is now also used for authentication, it becomes much harder to move between wallets and applications, since each move also replaces the code that authenticates the account. On top of that, users now have to trust the delegated code also for authentication, while before they could rely on the protocol, which is one of the reasons that plain EOAs are popular and very useful.

### This proposal

This EIP lets a keyed account hold application code and keep the default code for authentication. Authentication stays with the default code, that checks the account's key natively. Application logic is delegated, as under EIP-7702, to any contract from any provider, for one transaction or for good. This allows accounts and applications to keep their battle-hardened workflows while moving the account to a post-quantum authentication scheme.

Table 1 shows which code runs where for each code an account can hold. Execution covers message calls to the account, as well as the `SENDER` and `DEFAULT` frames that target it.

| Account code | ECDSA key | Code run in `VERIFY` frames | Code run in execution |
| --- | --- | --- | --- |
| None | On | The default code, which checks the ECDSA key | None |
| `0xef0100 \|\| delegate` (EIP-7702) | On | `delegate` | `delegate` |
| `0xef0101 \|\| DEFAULT_ACCOUNT` (EIP-8141) | Off | The default code, which checks the stored key | None |
| `0xef0101 \|\| wallet` ([EIP-7851](./eip-7851.md)) | Off | `wallet` | `wallet` |
| `0xef0102 \|\| app` (this EIP) | Off | The default code, which checks the stored key | `app` |

**Table 1:** Code that runs for each account code.

## Specification

The key words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT", "SHOULD", "SHOULD NOT", "RECOMMENDED", "NOT RECOMMENDED", "MAY", and "OPTIONAL" in this document are to be interpreted as described in RFC 2119 and RFC 8174.

Names that this EIP does not define have their meaning from EIP-7702, EIP-7851, [EIP-8037](./eip-8037.md) and EIP-8141. `||` denotes byte concatenation.

### Constants

| Name | Value |
| --- | --- |
| `APP_INDICATOR_PREFIX` | `0xef0102` |
| `SET_PLAIN_DELEGATE_SELECTOR` | `0x03` |
| `SET_PLAIN_DELEGATE_DATA_LENGTH` | `21` |

**Table 2:** Constants defined by this EIP.

### Application indicator

An **application indicator** is the 23-byte code `0xef0102 || app`, where `app` is a 20-byte address other than the zero address and `DEFAULT_ACCOUNT`. An account whose code is an application indicator has **application code** `app`.

An account with application code is a keyed account. Every rule that EIP-7851 and EIP-8141 state for an account whose code is `0xef0101 || DEFAULT_ACCOUNT` applies to it, except the rules on which code a message call or a `SENDER` or `DEFAULT` frame executes, which this EIP gives.

Its ECDSA key is therefore off. A transaction of any type other than a frame transaction is invalid if its sender has application code, and an EIP-7702 authorization whose authority has application code is invalid and is skipped. The default code authenticates the account against the key stored at `KEY_SLOT`. The set-key, set-delegate and vouch operations of EIP-8141 apply to it unchanged, so set-key replaces its key and keeps its application code, and set-delegate replaces its code with `0xef0101 || delegate`. `EXTCODESIZE`, `EXTCODECOPY` and `EXTCODEHASH` read the 23 bytes of the indicator.

### Code execution

A `VERIFY` frame whose resolved target has application code executes the default code, as for any keyed account. It does not follow the indicator, so `app` is not accessed.

A `SENDER` or `DEFAULT` frame whose resolved target has application code, and any message call to such an account, executes the code of `app` as EIP-7702 specifies for an account whose code is `0xef0100 || app`. This includes a `SENDER` frame whose resolved target is `tx.sender`, whatever its data. The access of `app` is charged and warmed as EIP-7702 charges and warms a delegate. `app` is not followed further. An `app` that is a precompile, or whose code is itself a delegation indicator, is treated as EIP-7702 treats such a delegate.

### Plain set-delegate operation

The plain set-delegate operation sets the code that executes when an account is called, and leaves its key and how it is authenticated unchanged. The default code gains a rule, evaluated before its rule for other `SENDER` frames.

- If `mode` is `SENDER`, `resolved_target == tx.sender`, `len(frame.data) >= 1` and `frame.data[0] == SET_PLAIN_DELEGATE_SELECTOR`, perform the plain set-delegate operation.

`frame.data` is `SET_PLAIN_DELEGATE_SELECTOR || delegate`, where `delegate` is a 20-byte address. The operation is evaluated as follows.

1. If `len(frame.data) != SET_PLAIN_DELEGATE_DATA_LENGTH`, or `delegate` is `DEFAULT_ACCOUNT`, revert.
2. If the transaction does not prove the key of `tx.sender`, revert.
3. Charge `SETSELFDELEGATE_WRITE_GAS` from `gas_left`. If the code of `tx.sender` is empty and `delegate` is not the zero address, also charge `STATE_BYTES_PER_AUTH_BASE * CPSB` from `state_gas_left`, and `STATE_BYTES_PER_NEW_ACCOUNT * CPSB` if `tx.sender` does not exist under the existence rule of EIP-8037.
4. If `tx.sender` is a keyed account, set its code to `0xef0102 || delegate`, or to `0xef0101 || DEFAULT_ACCOUNT` if `delegate` is the zero address. Otherwise, set its code to `0xef0100 || delegate`, or to empty code if `delegate` is the zero address.

The frame then ends successfully, with no return data and no logs. A failed check in steps 1 and 2 reverts. A charge that its pool cannot cover, including one for reading the key of a keyed account, halts the frame exceptionally. `delegate` is not accessed. As for the set-delegate operation, `frame.value` is handled at frame entry, the operation changes neither the sender's nonce nor the approval context, and the write is made when the frame ends.

### Frames to the default account

A `SENDER` frame whose resolved target is `DEFAULT_ACCOUNT` acts for `tx.sender`. If `tx.sender` has no code or is a keyed account, the frame executes the default code with `tx.sender` in place of its resolved target, so it reaches the operations of the default code for `tx.sender`. Otherwise, the frame reverts.

### Public mempool

The public mempool validates a sender with application code as a keyed account. Its validation depends on its indicator and its key, and not on the code of `app`.

## Rationale

The indicator keeps the shape of the other delegation indicators, 23 bytes with the address of the executed code in the last 20. Its prefix says that the default code authenticates the account. A client therefore learns from the account's code alone which code each frame and call executes, with no further state access and no new account field.

This EIP separates transaction authentication from application-level authorization logic. Authentication happens in `VERIFY` frames, so they execute the default code. Everything else executes `app`, as callers of an EIP-7702 account expect, including the `SENDER` frames that the account sends to itself. The account's own calls to its application logic then behave as any other call to it. `app` needs no code for frames, claims or approval, so contracts written as EIP-7702 delegates may serve as application code without change. Since validation never runs `app`, it adds nothing to what the public mempool has to simulate.

The account's frames to itself execute `app`, so the account manages itself through another address. `DEFAULT_ACCOUNT` already stands for the default code and holds no code, so a `SENDER` frame to it is a request to the default code and takes nothing from the interface of `app`. Like the operations of the default code, the frame acts only for `tx.sender`.

Plain set-delegate changes only the code that executes when the account is called. Moving authentication to a wallet remains the set-delegate operation of EIP-8141. Each has its own selector, so the frame data that a signer approves shows whether authentication moves. For an account without code, the same operation writes an EIP-7702 delegation, so it means one thing for every account that the default code authenticates. A zero delegate returns the account to the code it had before.

### Example: migrating with application code

An EOA without code moves to a post-quantum key and sets its application code in one transaction.

```
#  mode    target                data
0  PROOF   SECP256K1_VERIFIER    claim(sender, sig_hash) || ecdsa_sig
1  PROOF   LEANSPHINCS_VERIFIER  claim(key, sig_hash) || signature
2  VERIFY  sender                empty
3  SENDER  sender                SET_KEY_SELECTOR || LEANSPHINCS_VERIFIER || key
4  SENDER  sender                SET_PLAIN_DELEGATE_SELECTOR || app
```

The default code approves the transaction in frame 2 with the ECDSA key that frame 0 proves. Frame 3 stores `key`, which frame 1 proves, and sets the code to `0xef0101 || DEFAULT_ACCOUNT`. Frame 4 executes the default code of the now keyed account and sets the code to `0xef0102 || app`. Frames 3 and 4 should form an atomic batch.

Frames that target an EOA with an EIP-7702 delegation execute its delegate and not the default code, and a frame transaction carries no authorization list. Such an EOA therefore first clears its delegation in an EIP-7702 transaction. Its storage is untouched, so the former delegate, set as `app`, finds the state it left.

### Example: borrowing code for one transaction

```
#  mode    target                data
0  PROOF   LEANSPHINCS_VERIFIER  claim(key, sig_hash) || signature
1  VERIFY  sender                empty
2  SENDER  sender                SET_PLAIN_DELEGATE_SELECTOR || FLASH_BORROWER
3  SENDER  lender                flashLoan(...)
4  SENDER  DEFAULT_ACCOUNT       SET_PLAIN_DELEGATE_SELECTOR || address(0)
```

The account is a keyed account without application code. Frame 2 executes the default code and sets `FLASH_BORROWER` as its application code, so the lender's callback in frame 3 reaches that code. The account's own frames now execute `FLASH_BORROWER`, so frame 4 reaches the default code through `DEFAULT_ACCOUNT` and returns the code to `0xef0101 || DEFAULT_ACCOUNT`. Frames 2 to 4 form one atomic batch, and the borrowed code never validates the account.

## Backwards Compatibility

This EIP changes nothing for an account without application code, apart from two kinds of frames that did nothing before. A `SENDER` frame whose resolved target is `DEFAULT_ACCOUNT` returned successfully as if calling empty code, and so did a `SENDER` frame to an account on the default code whose data starts with `SET_PLAIN_DELEGATE_SELECTOR`. Such frames now act for the sender or revert.

An application indicator is a new delegation indicator. Contracts and tools that recognize a delegated account by the prefix `0xef0100` or `0xef0101` do not recognize it, although it keeps the 23-byte shape with the address in the same place. EIP-7851 already tells developers to expect new shapes of an ECDSA-disabled account's code. With [EIP-8151](./eip-8151.md), `ecRecover` returns empty output for such an account unless the account has vouched for the signature, as for any keyed account.

A contract written as an EIP-7702 delegate keeps working as application code (cf.  Table 1). Code in it that checks the account's own signature with `ecRecover` accepts a signature only if the account has vouched for it, since the account's ECDSA key is off.

## Security Considerations

**Application code holds the account.** Application code executes in the account's context, as an EIP-7702 delegate does. It can move every asset the account holds and write the account's storage, including the key at `KEY_SLOT`, and it can execute `SETSELFDELEGATE` of EIP-7851 and `VOUCH` of [EIP-8565](./eip-8565.md). Wallets should treat setting application code with the care they give an EIP-7702 delegation.

**Validation does not run application code.** A faulty or malicious `app` cannot make the account's transactions invalid, since no `VERIFY` frame executes it. The account's key can replace or remove it through `DEFAULT_ACCOUNT`, unless `app` has already changed the key or the code. It can still spend the balance that pays for the account's transactions.

**Unchecked application code.** The protocol does not check `app`. If it has no code, calls to the account execute empty code until code is deployed at its address, and whoever deploys that code then acts for the account in execution. The account's authentication is unaffected, so its key can still replace `app`.

**Shared storage.** Application code shares the account's storage with its key. `KEY_SLOT` is the [ERC-7201](./eip-7201.md) location of its own namespace, so code with its own storage layout does not write the key by accident. As with any EIP-7702 delegate, application code should not rely on storage that earlier code of the account left behind.

**Keys inside application code.** Application code may accept signers of its own, such as session keys, and the protocol does not see them. A migrated account stays exposed to any ECDSA key that its application code still accepts.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
