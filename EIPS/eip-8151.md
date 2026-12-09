---
eip: 8151
title: Account Code Restricted ecRecover
description: Restrict ecRecover results to accounts with empty code or a delegation indicator
author: Liyi Guo (@colinlyguo), Nicolas Consigny (@nconsigny)
discussions-to: https://ethereum-magicians.org/t/eip-8151-account-code-restricted-ecrecover/27690
status: Draft
type: Standards Track
category: Core
created: 2026-02-09
requires: 1153, 3607, 7702, 8038
---

## Abstract

This EIP modifies the `ecRecover` precompile at address `0x0000000000000000000000000000000000000001` to apply the [EIP-3607](./eip-3607.md) account-code restriction, except for delegation indicators specified by [EIP-7702](./eip-7702.md). After performing ECDSA public key recovery, the precompile returns the recovered address only if its current raw account code is empty, or exactly an EIP-7702 delegation indicator. Otherwise, it returns empty output, the same result `ecRecover` already returns when recovery fails.

An account that fails this check can still make `ecRecover` return its address for a single signature, by marking that signature in its own transient storage ([EIP-1153](./eip-1153.md)).

## Motivation

EOAs can use [EIP-7702](./eip-7702.md) as a bridge to post-quantum authorization. After migration, the account has regular deployed code instead of an EIP-7702 delegation indicator `0xef0100 || delegate_address`, so [EIP-3607](./eip-3607.md) disables protocol-level ECDSA transaction origination. However, `ecRecover` ignores account state. A quantum-capable attacker deriving the old ECDSA private key could still authorize token transfers through contracts, including [ERC-20](./eip-20.md) `permit` implementations ([ERC-2612](./eip-2612.md)). This EIP applies the same rule to `ecRecover`: recovery returns empty output when the account has non-empty raw code that is not a valid EIP-7702 delegation indicator. As a result, after the account has migrated to post-quantum authorization, the old ECDSA private key can no longer be used for contract authorization that relies on `ecRecover`.

Some contracts accept only `ecRecover` and cannot be changed, for example a multisig with a fixed list of owner addresses. A migrated owner could never sign for such a contract again. An account that fails the check can therefore vouch for single signatures from its own code, under whatever authorization that code requires.

## Specification

### Modified `ecRecover` Behavior

Starting at the activation of this EIP, the `ecRecover` precompile at address `0x0000000000000000000000000000000000000001` must perform the following steps. Recovery failure and a rejected code check without a vouch both return empty output with `success = 1`.

1. Consume `3000` gas. If the gas is insufficient, halt for out of gas.
2. Perform ECDSA public key recovery from the input `(hash, v, r, s)` as currently specified. If recovery fails, return empty output.
3. If recovery succeeds, compute the code-check cost from [EIP-8038](./eip-8038.md). Cold or warm comes from `accessed_addresses`, before the account is read. This is the pre-state gas check from [EIP-7928](./eip-7928.md).
   - If `recovered_address` is absent from `accessed_addresses`, the account-access component is `COLD_ACCOUNT_ACCESS` (`3000` gas). Otherwise it is `WARM_ACCESS` (`100` gas).
   - Add one `WARM_ACCESS` (`100` gas) as the code-query fee. Empty code does not waive this fee, and a code check that later rejects the account does not waive it either.
4. Consume the code-check cost. If the gas is insufficient, halt for out of gas. This operation then makes no account access.
5. Add `recovered_address` to `accessed_addresses`, record the account read specified below, and read its raw code.
6. If that raw code is empty or exactly an EIP-7702 delegation indicator, return `recovered_address` left-padded to 32 bytes.
7. Otherwise, if `recovered_address` vouches for this call ([Vouched Signatures](#vouched-signatures)), return `recovered_address` left-padded to 32 bytes.
8. Otherwise, return empty output.

### Account Code Check

The check uses the raw account code stored in state for `recovered_address`, without following a delegation indicator. An absent account is treated as having empty code.

```python
code = state.get_raw_code(recovered_address)
is_permitted = len(code) == 0 or (len(code) == 23 and code[:3] == bytes.fromhex("ef0100"))
```

Thus, without a vouch, the recovered address is returned only when its raw code is empty or exactly `0xef0100 || delegate_address`.

### Vouched Signatures

An account that fails the account code check vouches for a call of `ecRecover` by holding a non-zero value in its own transient storage, at a slot derived from the call's input:

```python
VOUCH_PREFIX = keccak256(b"EIP-8151 vouch")  # 0x0a49df071b52ad385cf3b868cfb9a22dcb15cf05316eb181a1c94a3b7ef68e19
slot = keccak256(VOUCH_PREFIX + hash + v + r + s)
vouched = state.get_transient_storage(recovered_address, slot) != 0
```

`hash`, `v`, `r` and `s` are the four 32-byte words that recovery used. The slot covers all of them, so a vouch holds for one signature, not for every signature over the same hash.

The slot is written with `TSTORE`, which only code executing as the account can do. `ecRecover` only reads it. A vouch therefore lasts as long as the transient storage: to the end of the transaction, or to the end of the frame in an [EIP-8141](./eip-8141.md) frame transaction, unless the account clears it earlier.

The signature must still recover to the account's address. Recovery is what tells `ecRecover` which account to read.

Reading the slot adds no gas, no entry in `accessed_addresses` and no block access list record.

### Gas Cost

When ECDSA recovery fails, no state access is performed and no fee is added to the base `3000` gas.

When ECDSA recovery succeeds, the code-check cost is [EIP-8038](./eip-8038.md) `COLD_ACCOUNT_ACCESS` (`3000` gas) or `WARM_ACCESS` (`100` gas), plus one `WARM_ACCESS` (`100` gas) for the code query. That is `3100` gas cold and `200` gas warm. The total cost is `6100` gas cold and `3200` gas warm. The address is added to `accessed_addresses` only after this cost is paid, and it stays warm for later operations unless an enclosing scope reverts.

### Block Access List

When [EIP-7928](./eip-7928.md) is active, paying the code-check cost is an account read of `recovered_address`:

- Record the read only after that cost is paid. An out-of-gas code check contributes no account access.
- The read is the raw code of `recovered_address`. Its delegation target is not loaded.
- If the account has no other changes, include it with empty change lists.
- A rejected code check leaves the read in place. An outer scope that later reverts also leaves the read in place. A reverted scope restores `accessed_addresses` to its contents on entry to that scope. Accesses that already existed stay.

### Public Mempool

These rules apply only to public mempool validation of [EIP-8141](./eip-8141.md) frame transactions. They do not affect consensus.

With this EIP, `ecRecover` reads the raw code of the address it recovers. A validation prefix that calls `ecRecover` therefore depends on the code of each address it recovers, and that address may be a third party rather than the sender.

Only the outcome of the account code check matters. This section calls it the address's code class: permitted (empty code or an EIP-7702 delegation indicator) or rejected (any other code, including an ECDSA-disabled delegation `0xef0101 || delegate_address` of [EIP-7851](./eip-7851.md)). A vouch adds no dependency: transient storage is empty when a transaction or a frame begins, so a vouch made during the validation prefix follows from the transaction and from code the node already tracks. Moving between empty code and an EIP-7702 delegation indicator does not change the class. An address whose private key is known can change class by adopting code, for example with `SETCODEFROM` ([EIP-8298](./eip-8298.md)), and a reorg can change it back.

#### Signer Dependencies

While simulating the validation prefix, a node should record each address whose raw code `ecRecover` reads, together with its code class, as a signer dependency of the transaction. `tx.sender` is the exception: its code is already a dependency of the transaction, so recovering it adds no signer dependency.

A node should revalidate a transaction when the code class of one of its signer dependencies at the new head differs from the recorded class. This applies in either direction, including after a reorg. A block that touches the address but leaves its class unchanged does not require revalidation. A node that skips those revalidations should keep signer dependencies apart from other code dependencies on the same address. An example is the code hash of a `DELEGATECALL` helper tracked under EIP-8298, which still needs code-hash tracking.

#### Pending Transaction Limit

A node should limit how many pending transactions may depend on any one recovered address, so that one code adoption cannot invalidate an unbounded number of transactions. The limit is split in two by the digest passed to `ecRecover`:

- A recovery whose digest is the transaction's canonical signature hash, as returned by `TXPARAM(0x08)`, counts against a reserved share; recoveries over other digests cannot use it. Only the holder of that key can produce such a recovery, by signing this transaction.
- A recovery over any other digest counts against a separate, smaller share. When this share is full, nodes may keep the transactions with the highest fees.

The split exists because a recovery over any other digest needs nothing new from the key holder. Anyone holding one signature made with a key, for example from an earlier transaction, can pass it to `ecRecover` again in the validation prefix of their own transactions. Anyone who knows the key's public key, which any transaction it has signed reveals, can also construct a `(digest, v, r, s)` tuple that recovers the key's address without the private key, because nothing constrains which digest such a recovery uses. They cannot do this for the transaction's canonical signature hash, which is why only that digest gets the reserved share. Without the split, they could fill the limit for that key's address.

The split covers every recovery in the validation prefix, including those in a `deploy` frame or a `pay` frame. Recoveries in a `pay` frame are made by the paymaster's own code. They are counted apart from recoveries in other frames, with the same split, and within each share they count once per paymaster, not once per transaction.

#### Canonical Paymaster Signer

A node that handles a canonical paymaster `pay` frame without tracing it, for example by direct evaluation, does not see the paymaster's `ecRecover` call. It should add the paymaster's signer to the transaction's signer dependencies explicitly, counted as a `pay` frame recovery over the canonical signature hash, which is the digest the canonical paymaster uses.

Like any `pay` frame recovery, the signer counts once per paymaster. A canonical paymaster has no cap on its number of pending transactions, so one code adoption by its signer invalidates all of them. Their number is bounded by that paymaster's balance reservation in EIP-8141, not by this limit, which bounds only how many paymasters may count against one signer.

## Rationale

### Protocol-Level Modification

Modifying `ecRecover` at the protocol level is chosen because many deployed contracts that rely on `ecRecover` for signature-based authorization (e.g., [ERC-20](./eip-20.md) `permit` implementations) are immutable and cannot be updated to check the recovered account's code. A protocol-level change ensures these existing contracts automatically apply the same restriction without requiring redeployment.

### Empty Output on Failure

Recovery failure and a rejected code check without a vouch return empty output with `success = 1`.

Current `ecRecover` returns empty output, with `RETURNDATASIZE == 0`, when `v` is malformed, `r` or `s` is out of range, or recovery fails. A 32-byte zero return would change that result. A caller that compares `mload(returndatasize())` with the authorized address would, when that address is the zero address, accept 32 zero bytes. A caller that rejects a signature because `RETURNDATASIZE` is `0` would accept the same 32 bytes. Empty output keeps a rejected account on the same path as recovery failure.

An execution failure (`success = 0`) would break deployed contracts that wrap `ecRecover` with a low level `staticcall` and `require(success)`, turning an invalid signature into a revert.

### Account Access Gas

The base `3000` gas is charged once, before recovery. A failed recovery stops there.

Successful recovery loads raw code, so it pays [EIP-8038](./eip-8038.md) `COLD_ACCOUNT_ACCESS` or `WARM_ACCESS`, plus one `WARM_ACCESS` for the code read, as `EXTCODESIZE` and `EXTCODECOPY` do. The account is loaded before the check can observe empty or disallowed code, so neither outcome waives the fee.

The code-check fee is charged before the address is warmed, recorded, or read. Unpaid gas is an out-of-gas halt and adds no account access. Cold or warm is known from `accessed_addresses`.

### Block Access List Recording

The read uses the [EIP-7928](./eip-7928.md) rule for an accessed account: a read that has happened stays recorded if the code check rejects the account or an outer scope reverts. A reverted scope restores the warm set to its contents on entry. The precompile only reads, so an otherwise unchanged account has empty change lists.

### Vouching From Account Code

Rejecting a migrated account outright would cut it off from every contract that accepts only `ecRecover`. Where such a contract cannot be changed and ties its authority to fixed addresses, the account or the funds behind it would be stuck. A vouch lets the account keep its address in these contracts without any change to them.

The vouch is the account's own decision. Only its code can write the slot, so the account applies its own authorization, for example a post-quantum signature over the same input, before it vouches. The precompile does not call into the account and needs no key for it.

Transient storage is used because it needs no new instruction and leaves nothing behind. An approval that should last longer can be kept by the account in its own storage and turned into a vouch when it is needed.

The slot covers the whole input and not only the hash. Once secp256k1 is broken, anyone can produce further signatures over a hash that the account has vouched for. A contract that tracks used signatures would accept them if the vouch were per hash.

The read is a lookup in memory that touches no state, so it is not charged.

## Backwards Compatibility

For addresses whose raw code is neither empty nor exactly an EIP-7702 delegation indicator, `ecRecover` now returns empty output where it previously returned the recovered address, unless the account vouches for the input. Recovery failure still returns empty output and still costs `3000` gas.

On every successful ECDSA recovery, the precompile charges `3100` gas for a cold address or `200` gas for a warm address on top of the base `3000`, for totals of `6100` and `3200`. Transactions that invoke `ecRecover` near their gas limit may fail with an out-of-gas error after activation. A call that forwards a fixed `3000` gas, such as `staticcall(3000, 1, ...)`, runs out of gas after activation whenever ECDSA recovery succeeds, even when the signature is valid. Increasing the transaction's total gas does not fix it. A paid code check also records the recovered address in the block access list when [EIP-7928](./eip-7928.md) is active. That record remains when the code check rejects the address or a later scope reverts.

An account that never writes a vouch slot is not affected by [Vouched Signatures](#vouched-signatures).

## Reference Implementation

```python
BASE_GAS = 3000
COLD_ACCOUNT_ACCESS = 3000
WARM_ACCESS = 100
DELEGATION_PREFIX = b'\xef\x01\x00'
DELEGATION_CODE_LEN = 23
VOUCH_PREFIX = keccak256(b"EIP-8151 vouch")

def code_check_cost(state, recovered_address):
    # Cold or warm comes from accessed_addresses, before the account is read.
    if recovered_address in state.accessed_addresses:
        cost = WARM_ACCESS
    else:
        cost = COLD_ACCOUNT_ACCESS
    cost += WARM_ACCESS
    return cost

def permits_ecrecover(state, recovered_address):
    code = state.get_raw_code(recovered_address)
    return len(code) == 0 or (len(code) == DELEGATION_CODE_LEN and code[:3] == DELEGATION_PREFIX)

def vouches(state, recovered_address, hash: bytes, v: int, r: int, s: int) -> bool:
    # The slot covers the whole input, so the vouch holds for this signature only.
    words = hash + v.to_bytes(32, "big") + r.to_bytes(32, "big") + s.to_bytes(32, "big")
    slot = keccak256(VOUCH_PREFIX + words)
    return state.get_transient_storage(recovered_address, slot) != 0

def record_account_read(state, recovered_address):
    # Empty change lists when nothing else changed the account.
    # An outer revert keeps this read and restores accessed_addresses
    # to the scope's prior contents.
    state.record_bal_account_read(recovered_address)

def ecrecover(state, hash: bytes, v: int, r: int, s: int) -> bytes:
    # consume_gas halts for out of gas.
    state.consume_gas(BASE_GAS)

    # None means recovery failure.
    recovered_address = ecdsa_recover(hash, v, r, s)
    if recovered_address is None:
        return b""

    state.consume_gas(code_check_cost(state, recovered_address))
    state.accessed_addresses.add(recovered_address)
    if state.eip_7928_active:
        record_account_read(state, recovered_address)

    if not permits_ecrecover(state, recovered_address) and not vouches(state, recovered_address, hash, v, r, s):
        return b""
    return recovered_address.rjust(32, b'\x00')
```

## Security Considerations

### Callers That Do Not Reject a Failed Recovery

When an account fails the account-code check and has not vouched for the input, `ecrecover` returns the same empty output used for an invalid signature, so contracts that already treat that result as failure continue to behave correctly. Callers that do not correctly reject a failed recovery may accept an invalid signature.

### Vouching

For an account that fails the account code check, the signature gives no security of its own once secp256k1 is broken. The vouch is the authorization. An account should vouch only after it has checked an authorization that covers its own address and the full input, and it should treat code that can write its transient storage, including code it runs through `DELEGATECALL`, as able to sign for it.

While a vouch is set, every call of `ecRecover` with the same input returns the account's address, whoever makes it. An account should clear the slot after the call it was meant for.

A vouch exists only where the account's code has run first. Elsewhere `ecRecover` returns empty output for the account, for example in an [EIP-8141](./eip-8141.md) `VERIFY` frame, which is static and starts with empty transient storage, or in a call that is simulated on its own. A signature also cannot be used against an account that no longer vouches for it. A contract that needs either property cannot rely on vouched signatures.

### Application-Level ECDSA Verification

This EIP only modifies the `ecrecover` precompile. Contracts that perform ECDSA recovery in application-level code (e.g., pure Solidity implementations) bypass the precompile and will not observe the account-code restriction.

### Cross-Domain / L2 Fault Proof Implications

Some systems re-execute `ecrecover` in a different context (different chain, different layer, or asynchronously at a later time) and assume it is a pure function of `(hash, v, r, s)`. Because this EIP introduces a read of the recovered account's current raw code, that assumption no longer holds.

In particular, L2 fault proof systems that obtain the final `ecrecover` result by executing the L1 precompile may become incorrect when L1 and L2 state differ. An L2 adopting this EIP must recover the address and then apply the account-code check, the vouch check and the [EIP-8038](./eip-8038.md) access costs using its own raw account code, the account's transient storage at the time of the call and its own transaction access status. Systems that need recovery to remain independent of account state must use a separate secp256k1 recovery implementation instead of this precompile.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
