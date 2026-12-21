---
eip: TBD
title: Native Authenticator EOAs and Delegation
description: Derive EOAs from any stateless authenticator with zero initial code, plus an 0xef0101 designator for rotation and code delegation
author: Chris Hunter (@chunter-cb) <chris.hunter@coinbase.com>
discussions-to: https://ethereum-magicians.org/t/eip-native-authenticator-eoas-and-delegation/30876
status: Draft
type: Standards Track
category: Core
created: 2026-12-10
requires: 2, 2718, 2929, 3541, 3607, 7702, 8130, 8141, 8151, 8430
---

## Abstract

This proposal lets an externally owned account (EOA) be created directly from any stateless [EIP-8130](./eip-8130.md) `IAuthenticator` contract and `actorId`, with no secp256k1 key at birth, no factory or wallet bytecode in the address, and zero code or storage until the account rotates or delegates. A root actor `(authenticator, actorId)` commits to `commitment = keccak256(0x7904 ‖ authenticator ‖ actorId)`, and a derived EOA's address is `keccak256(0x7905 ‖ commitment ‖ salt)[12:]`. When `salt` is zero, an empty-code account authenticates directly against its derived address (`EXTCODESIZE == 0`). To claim a non-zero `salt`, rotate to a new root commitment, attach or update an optional execution `codeDelegate`, or migrate a legacy secp256k1 EOA, the transaction carries an authority change that writes the account designator `0xef0101 ‖ commitment [‖ codeDelegate]` (35 or 55 bytes). Direct claims require no second signature, because the transaction's own authentication already opens `commitment`; rotations and secp256k1 migrations are signed by the current authority and bound to the transaction nonce. Installing a designator permanently retires both the account's secp256k1 self-key and any prior derived birth key. This proposal replaces [EIP-7851](./eip-7851.md) and takes over its `0xef0101` prefix.

## Motivation

**EOAs without secp256k1 at birth, with the same address everywhere.** Post-quantum and passkey users should not have to generate a throwaway secp256k1 key at creation just to migrate away from it, nor deploy a smart-account proxy whose `CREATE2` address depends on a factory and `initCodeHash`. Deriving the 20-byte address directly from `(commitment, salt)` gives the user one EOA address across every EVM chain — including chains where the account has never transacted or where this proposal has not yet activated — with `EXTCODESIZE == 0` and zero state beyond the account leaf until the user chooses to rotate or add wallet code.

**Root-key agility and migration at the same address.** Existing secp256k1 EOAs and newly derived EOAs share one rotation target: the 35- or 55-byte `0xef0101` designator. Validation is one code read (or empty-code check) plus one bounded `STATICCALL` to a stateless verifier.

**Authority separate from execution.** Wallet execution logic is large and changes often; authentication logic is small and should almost never change. Keeping them in separate contracts (the authenticator, and an optional `codeDelegate`) means a bug in wallet code cannot rotate or bypass the account's root key, and an account that wants no wallet code stays code-free until rotation and delegate-free afterward.

**One account model across transports.** [EIP-8430](./eip-8430.md) AA transactions and [EIP-8141](./eip-8141.md) frame transactions both need a way to originate from, pay with, and rotate accounts whose keys are not secp256k1. This proposal defines one address derivation, one designator, one authentication rule, and one authority-change operation that both transports apply identically.

## Specification

The key words "MUST", "MUST NOT", "REQUIRED", "SHALL", "SHALL NOT", "SHOULD", "SHOULD NOT", "RECOMMENDED", "NOT RECOMMENDED", "MAY", and "OPTIONAL" in this document are to be interpreted as described in [RFC 2119](https://www.rfc-editor.org/rfc/rfc2119) and [RFC 8174](https://www.rfc-editor.org/rfc/rfc8174).

`‖` denotes byte concatenation, and `bytes32(0)` denotes 32 zero bytes.

### Constants

| Name | Value | Description |
|------|-------|-------------|
| `AUTH_DESIGNATOR_PREFIX` | `0xef0101` | Prefix of an auth designator. Any other unused `0xef01xx` version would work equally (see [Rationale](#why-0xef0101)) |
| `AUTH_ONLY_LENGTH` | `35` | Designator length without a code delegate |
| `AUTH_AND_CODE_LENGTH` | `55` | Designator length with a code delegate |
| `AUTH_CHANGE_TYPE` | `0x7903` | Signing domain of an authority-change digest |
| `AUTH_COMMITMENT_TYPE` | `0x7904` | Domain of a root-actor commitment |
| `AUTH_ADDRESS_TYPE` | `0x7905` | Domain of a derived EOA address |
| `AUTH_CHANGE_ENTRY` | `0x05` | [EIP-8430](./eip-8430.md) `account_changes` entry type for an authority change |
| `AUTH_CHANGE_ADDRESS` | TBD | Authority-change precompile for [EIP-8141](./eip-8141.md) frame transactions |
| `AUTH_CODE_COST` | `11000` | Designator deposit, `200 × AUTH_AND_CODE_LENGTH`, charged for every designator write regardless of the resulting length |
| `AUTH_READ_COST` | `2100` | Cold read of the authenticated account, charged when authentication calls an authenticator contract |
| `ECRECOVER_COST` | `3000` | Execution cost of native `K1_AUTHENTICATOR` verification inside an [EIP-8141](./eip-8141.md) `VERIFY` frame |
| `ENTRY_POINT` | `address(0xaa)` | Caller of authenticator `STATICCALL`s, as in [EIP-8141](./eip-8141.md) |

`K1_AUTHENTICATOR`, `K1_AUTH_COST`, and `MAX_AUTHENTICATION_GAS` are as defined in [EIP-8430](./eip-8430.md). On chains without EIP-8430, `K1_AUTHENTICATOR = address(1)`, `K1_AUTH_COST = 5100`, and `MAX_AUTHENTICATION_GAS` is a chain parameter (suggested `100000`).

### Relationship to EIP-7851

This proposal replaces [EIP-7851](./eip-7851.md). A chain that activates this proposal MUST NOT activate EIP-7851. There is no `SETSELFDELEGATE` opcode, the 23-byte `0xef0101 ‖ delegate` form does not exist, and account code beginning with `0xef0101` has only the meaning defined here. Retiring an account's secp256k1 key or derived birth key happens only by installing a root commitment through an [authority change](#authority-changes).

### Root Commitment and Address Derivation

A **root actor** is an `(authenticator, actorId)` pair, with `authenticator` as 20 bytes and `actorId` as 32 bytes. Its commitment is:

```
root_commitment(authenticator, actorId) = keccak256(AUTH_COMMITMENT_TYPE ‖ authenticator ‖ actorId)
```

A **derived EOA** with initial root commitment `commitment` (32 bytes) and `salt` (32 bytes) has address:

```
derive_address(commitment, salt) = keccak256(AUTH_ADDRESS_TYPE ‖ commitment ‖ salt)[12:]
```

An **unsalted** derived EOA uses `salt = bytes32(0)`. Neither `codeDelegate` nor any factory or initcode participates in `derive_address`. When `authenticator` sits at a chain-invariant address (such as a precompile or a stateless verifier deployed via [EIP-7997](./eip-7997.md)), `derive_address(commitment, salt)` produces the same 20-byte EOA address on every chain.

### Auth Designator

An account is **auth-designated** when its code is exactly one of:

```
0xef0101 ‖ commitment (32)                       // 35 bytes
0xef0101 ‖ commitment (32) ‖ codeDelegate (20)   // 55 bytes
```

For an auth-designated account `A`:

- `rootCommitment(A) = code(A)[3:35]`
- `codeDelegate(A) = code(A)[35:55]` if `len(code(A)) == 55`, otherwise none

`A`'s active root actor is any `(authenticator, actorId)` pair whose commitment equals `rootCommitment(A)`. The designator stores only the hash; wallets keep the preimage.

In the 55-byte form, `codeDelegate != address(0)`. [EIP-3541](./eip-3541.md) prevents contract creation from deploying code that begins with `0xef`, so only the mechanisms in this proposal can write a designator.

### Authenticator Interface

The authenticator is a contract implementing the [EIP-8130](./eip-8130.md) stateless verification interface:

```solidity
interface IAuthenticator {
    /// @notice Verifies `data` over `hash` and returns the authenticated actor identifier,
    ///         or bytes32(0) if verification fails.
    function authenticate(bytes32 hash, bytes calldata data) external view returns (bytes32 actorId);
}
```

### Root Authentication

An **auth blob** has the shape `authenticator (20) ‖ data`, as `sender_auth` does in [EIP-8430](./eip-8430.md). The same blob format is used in every transport.

`resolve_actor_commitment(A, hash, auth)` resolves an auth blob against account `A` as follows:

1. Require `len(auth) >= 20`. Let `authenticator = auth[0:20]` and `data = auth[20:]`.
2. If `authenticator == K1_AUTHENTICATOR`: require `len(data) == 65` as `r ‖ s ‖ v`, `s <= secp256k1n / 2` per [EIP-2](./eip-2.md), `v ∈ {27, 28}`, and that the recovered address `signer = ecrecover(hash, v, r, s)` is non-zero and `signer != A`. Let `actorId = bytes32(uint256(uint160(signer)))`.
3. Otherwise: a `STATICCALL` from `ENTRY_POINT` to `authenticator` with calldata `abi.encodeCall(IAuthenticator.authenticate, (hash, data))`, value `0`, and gas `min(available_gas, MAX_AUTHENTICATION_GAS)` MUST succeed and return 32 non-zero bytes. Let `actorId` be that return value.
4. Return `root_commitment(authenticator, actorId)`.

`authenticate_root(A, hash, auth)` succeeds when `resolve_actor_commitment(A, hash, auth)` succeeds with commitment `C` and either:

- `A` is auth-designated and `C == rootCommitment(A)`, or
- `code(A)` is empty and `derive_address(C, bytes32(0)) == A`.

The **cost** of `resolve_actor_commitment` (and therefore of `authenticate_root`) is `K1_AUTH_COST` in step 2, and `AUTH_READ_COST` plus the gas consumed by the `STATICCALL` in step 3. The commitment and address hashes are covered by these costs.

An unsalted derived EOA therefore authenticates while `code(A)` is empty, writing no designator until it rotates its root actor, sets a code delegate, or pins its commitment. A salted derived EOA (`salt != bytes32(0)`) claims its address through an [authority change](#authority-changes) on its first transaction per chain, after which `salt` is never carried again. A designated account MAY also use a secp256k1 key other than its own address by committing to `(K1_AUTHENTICATOR, bytes32(uint256(uint160(newKey))))`; step 2 rejects `signer == A`, so an account's own secp256k1 key can never satisfy root authentication.

### Authority Changes

An **authority change** installs a root commitment in `code(sender)` (`0xef0101 ‖ commitment [‖ codeDelegate]`) and optionally sets, keeps, or clears its code delegate. It handles four transitions with one structure: claiming a derived EOA, claiming and rotating a derived EOA in one step, migrating a secp256k1 EOA, and rotating or updating an already auth-designated account. It travels inside the transaction and is covered by the transaction's nonce. It is the only way to write or rewrite a root commitment.

#### Change Fields

| Field | Description |
|-------|-------------|
| `commitment` | 32-byte root commitment `root_commitment(authenticator, actorId)` to install |
| `code_delegate` | Empty to keep the current code delegate, 20 zero bytes to clear it, or a non-zero 20-byte address to set it |
| `salt` | Empty, or the 32-byte salt of a derived EOA when claiming from empty code |
| `auth` | Empty on a direct claim; otherwise an auth blob over `auth_change_digest` produced by the sender's current authority |

#### Change Digest

When `auth` is non-empty, it signs:

```
auth_change_digest = keccak256(AUTH_CHANGE_TYPE ‖ rlp([
  chain_id,        // the transaction's chain ID
  sender,          // the transaction's sender
  nonce,           // the transaction's sender nonce
  commitment,
  code_delegate
]))
```

`chain_id`, `sender`, and `nonce` are taken from the enclosing transaction, not carried in the change: `nonce_sequence` for [EIP-8430](./eip-8430.md) (where `nonce_key` is `0`), and `tx.nonce` for [EIP-8141](./eip-8141.md). A signed change is therefore valid in exactly one transaction slot, and including that transaction consumes it.

#### Eligibility and Authorization

`commitment` MUST be 32 bytes, `len(code_delegate)` MUST be `0` or `20`, and `len(salt)` MUST be `0` or `32`. Eligibility and authorization are determined by `(code(sender), len(salt), len(auth))`:

| `code(sender)` before | `salt` | `auth` | Transition and authorization rule |
|---|---|---|---|
| Empty | 32 bytes | Empty | **Direct claim:** `derive_address(commitment, salt) == sender` |
| Empty | 32 bytes | Non-empty | **Claim and rotate:** `resolve_actor_commitment(sender, auth_change_digest, auth)` succeeds with `C_0` and `derive_address(C_0, salt) == sender` |
| Empty or `0xef0100 ‖ target` (23 bytes) | Empty | Non-empty | **ECDSA migration:** `auth[0:20] == K1_AUTHENTICATOR`, and `auth[20:]` is a canonical `r ‖ s ‖ v` signature over `auth_change_digest` recovering `sender` |
| Auth-designated | Empty | Non-empty | **Rotation / update:** `resolve_actor_commitment(sender, auth_change_digest, auth)` succeeds with `rootCommitment(sender)` |
| Any other state or combination | — | — | Invalid |

#### Resulting Code

Let `next_delegate` be:

- If `code_delegate` is empty: `target` when the current code is `0xef0100 ‖ target`, `codeDelegate(sender)` when the sender is auth-designated, otherwise none.
- If `code_delegate` is 20 zero bytes: none.
- Otherwise: `code_delegate`.

Applying a valid change sets `code(sender) = AUTH_DESIGNATOR_PREFIX ‖ commitment`, followed by `‖ next_delegate` when `next_delegate` is not none. The change does not modify the account nonce; the transaction's own nonce update consumes it.

A pre-existing [EIP-7702](./eip-7702.md) delegation carries over as `codeDelegate` unless replaced or cleared, so a migrating EOA keeps its wallet code. Re-stating the current commitment is valid: on an empty-code unsalted derived EOA (`salt = bytes32(0)`, `auth` empty) it pins the 256-bit commitment or attaches an initial `codeDelegate` with no extra signature, and on a frame transaction it expresses a `codeDelegate`-only update.

#### Ordering

In every transport, the change is applied before the sender is authenticated, and the sender is authenticated against the resulting designator. The transaction that installs `commitment` is therefore always signed by a root actor that opens it — both on a direct claim (`auth` empty, where sender authentication is the sole signature and also covers `code_delegate`) and on a rotation (`auth` non-empty). A commitment that no key can open makes the installing transaction invalid instead of locking the account.

### Birth-Key and ECDSA Retirement

Once an account is auth-designated, neither its original secp256k1 self-key nor any derived birth commitment (`derive_address(C_0, salt) == account` with `C_0 != rootCommitment(account)`) authorizes anything at the protocol level:

- A transaction of type `0x00`–`0x04`, or any other type authenticated by recovering the sender with secp256k1, whose sender is auth-designated is invalid. Auth-designated code is not an [EIP-3607](./eip-3607.md) exemption.
- An [EIP-7702](./eip-7702.md) authorization whose authority is auth-designated is invalid and skipped.
- [EIP-8430](./eip-8430.md) and [EIP-8141](./eip-8141.md) authenticate auth-designated accounts only against `rootCommitment(account)`, which never accepts `signer == account` and ignores `derive_address`.
- No mechanism returns an auth-designated account to empty code or to an `0xef0100` indicator, so a retired birth commitment cannot reclaim the account.

On chains that also activate [EIP-8151](./eip-8151.md), `ecrecover` returns zero for an auth-designated account's original secp256k1 key, because its code is neither empty nor an `0xef0100` indicator. Without EIP-8151, contracts that verify secp256k1 signatures directly with `ecrecover` still accept a migrated EOA's original key (a derived EOA has no such key).

### EVM Semantics

For an auth-designated account `A`:

- **Code execution.** Every code-executing operation targeting `A` (`CALL`, `CALLCODE`, `DELEGATECALL`, `STATICCALL`, EIP-8430 `calls`, and EIP-8141 frames except where [overridden](#designator-and-default-code)) executes the code at `codeDelegate(A)` with [EIP-7702](./eip-7702.md) delegated-code semantics: only the first hop is followed, a precompile delegate yields empty code, and access to `codeDelegate(A)` is charged warm or cold like an EIP-7702 delegation target. If `A` has no code delegate, it executes as empty code, so calls and value transfers to it succeed without running any code.
- **Code reading.** `EXTCODESIZE`, `EXTCODECOPY`, and `EXTCODEHASH` targeting `A` operate on its raw 35- or 55-byte designator. During delegated execution, `CODESIZE` and `CODECOPY` operate on the delegate's code. Both follow EIP-7702.

An unclaimed derived EOA has empty code, so all EVM operations treat it identically to any other empty-code EOA (`EXTCODESIZE == 0` and `EXTCODEHASH == EMPTY_CODE_HASH` once existing).

### EIP-8430 Integration

This section applies on chains where [EIP-8430](./eip-8430.md) is active. It extends EIP-8430's authenticator selector, its delegation entry, and its `account_changes` registry, and replaces its EIP-7851 rules.

#### Sender and Payer Authentication

For a named `account` (`sender`, or a 20-byte `payer`) with digest `sig_hash` and blob `auth`:

- **Auth-designated `account`:** `auth` authenticates `account` if and only if `authenticate_root(account, sig_hash, auth)` succeeds. The root actor authorizes originating, paying, and updating `codeDelegate` via a `0x01` entry. This replaces EIP-8430's rule for ECDSA-disabled accounts.
- **Empty-code `account`:** `auth` authenticates `account` if EIP-8430's native secp256k1 check succeeds (`auth[0:20] == K1_AUTHENTICATOR` recovering `account`), or if `authenticate_root(account, sig_hash, auth)` succeeds (an unsalted derived EOA). An unclaimed derived EOA's root actor authorizes originating and paying; setting an initial `codeDelegate` uses a `0x05` claim entry rather than `0x01`.
- **Any other `code(account)` (such as `0xef0100 ‖ target`):** EIP-8430 authentication is unchanged.

#### Authority Change Entry (`0x05`)

```
rlp([
  0x05,            // type: authority change
  commitment,      // bytes32
  code_delegate,   // empty | 20 bytes
  salt,            // empty | 32 bytes
  auth             // empty | auth blob over auth_change_digest
])
```

Rules:

- At most one `0x05` entry per transaction, and a transaction MUST NOT contain both a `0x05` entry and a delegation entry (`0x01`). `code_delegate` covers delegation in the same step.
- `nonce_key` MUST be `0`, as for a delegation entry. When `auth` is non-empty, `auth_change_digest` uses the transaction's `chain_id`, `sender`, and `nonce_sequence`.
- The entry is applied per [Authority Changes](#authority-changes). If the change is invalid, the transaction is invalid.
- `sender_auth`, and `payer_auth` when `payer == sender`, are authenticated against `code(sender)` **after** the entry is applied. On a direct claim (`auth` empty), `sender_auth` opens `commitment`; on a migration or rotation (`auth` non-empty), `auth` is produced by the outgoing authority and `sender_auth` by the new root actor.

#### Delegation Entry (`0x01`)

On chains that activate this proposal, `disable_ecdsa` MUST be `0` in every delegation entry. Retiring a key without installing a root commitment would leave the account uncontrollable, so designators are first installed only by a `0x05` entry.

When `sender` is auth-designated, a delegation entry `rlp([0x01, target, 0])` changes only `codeDelegate`, and is authorized by `sender_auth` through root authentication. This replaces EIP-8430's requirement that the delegating sender authenticate with its own secp256k1 key and have empty or `0xef0100` code:

- `target != address(0)` sets the 55-byte form with `codeDelegate = target`. `target == address(0)` sets the 35-byte form. `rootCommitment(sender)` is unchanged.
- `nonce_key` MUST be `0`, as for every delegation entry.

When `sender` is not auth-designated, EIP-8430's delegation rules apply unchanged: `sender` MUST have empty or `0xef0100` code and authenticate with its own secp256k1 key, so an unclaimed derived EOA cannot accidentally write a `0xef0100` indicator that omits its commitment.

#### Validation Flow

EIP-8430's [mempool acceptance](./eip-8430.md#mempool-acceptance) and [block execution](./eip-8430.md#block-execution) are extended as follows:

1. Structural validation additionally checks the `0x05` entry count and field lengths, its exclusion with `0x01`, `nonce_key == 0`, and `disable_ecdsa == 0` in any delegation entry.
2. Before authenticating the sender, nodes validate any `0x05` entry against current state and compute the resulting `code(sender)`. Sender authentication, and explicit self-pay payer authentication, use the resulting code.
3. In block execution, the `0x05` entry is applied with the other `account_changes` (EIP-8430 step 3). The transaction is valid only if `sender_auth` authenticates against `code(sender)` after `account_changes` are applied.

#### Intrinsic Gas

| Component | Value |
|-----------|-------|
| `sender_auth_cost` | `K1_AUTH_COST` if `sender` is recovered or `sender_auth[0:20] == K1_AUTHENTICATOR`, otherwise the [root authentication](#root-authentication) cost. `sender_auth` bytes are metered in `tx_payload_cost` per EIP-8430 |
| `payer_auth_cost` | As for `sender_auth_cost`, plus EIP-8430's `10` gas per token over `payer_auth` bytes. MUST NOT exceed `MAX_AUTHENTICATION_GAS` |
| `account_changes_cost` (`0x05`) | `AUTH_CODE_COST` when `auth` is empty, otherwise `AUTH_CODE_COST` plus the [root authentication](#root-authentication) cost of `auth` (`K1_AUTH_COST` for ECDSA migration) |
| `account_changes_cost` (`0x01` on a designated sender) | `AUTH_CODE_COST` instead of `DELEGATION_COST` |

Authenticator gas is bounded by `MAX_AUTHENTICATION_GAS` per `STATICCALL`, as in [EIP-8130](./eip-8130.md).

### EIP-8141 Integration

This section applies on chains where [EIP-8141](./eip-8141.md) is active.

#### Designator and Default Code

In EIP-8141 frame dispatch:

- **Auth-designated `resolved_target` (designator code):** after the precompile and empty-code-hash checks, if `resolved_target` is auth-designated:
  - If `mode` is `VERIFY`:
    - Let `allowed_scope = frame.flags & APPROVE_SCOPE_MASK`. If `allowed_scope == APPROVE_SCOPE_NONE`, revert.
    - Let `sig_index = 0` if `allowed_scope & APPROVE_EXECUTION != 0`, else `sig_index = 1`.
    - Require that `tx.signatures[sig_index]` exists, has `scheme == ARBITRARY` and empty `msg`, and that `authenticate_root(resolved_target, compute_sig_hash(tx), sig.signature)` succeeds, charging `ECRECOVER_COST` from the frame's `gas_left` when `sig.signature[0:20] == K1_AUTHENTICATOR` and drawing the authenticator `STATICCALL` gas from `gas_left` otherwise. If `gas_left` is insufficient or authentication fails, revert.
    - Apply the effects of `APPROVE(allowed_scope)`. No opcode executes; the protocol approves directly, as for default code.
  - If `mode` is `SENDER` or `DEFAULT`: execute `codeDelegate(resolved_target)` per [EVM Semantics](#evm-semantics), or return successfully as empty code if there is none.
- **Empty-code `resolved_target` (extended default code):** in EIP-8141's [default code](./eip-8141.md#default-code) `VERIFY` branch, if `tx.signatures[sig_index]` has `scheme == ARBITRARY` and empty `msg` instead of `SECP256K1`, verify `authenticate_root(resolved_target, compute_sig_hash(tx), sig.signature)` with the same `gas_left` deduction as designator code, revert on failure, and apply `APPROVE(allowed_scope)` on success.

`VERIFY` frames targeting an auth-designated account never run its code delegate. `compute_sig_hash` elides the `ARBITRARY` entry's signature bytes because its `msg` is empty, so the auth blob signs over a hash that excludes itself while covering all frame targets and calldata (including any `auth_change` frame).

#### `APPROVE` Restriction

`APPROVE` executed in code whose `ADDRESS` is an auth-designated account reverts. Only the protocol-defined `VERIFY` logic above can approve execution or payment for such an account.

#### Authority Changes in Frame Transactions

Frame transactions carry an authority change in an **`auth_change` frame**: frame `0` of the transaction, with `mode == DEFAULT`, `flags == 0`, `value == 0`, and `target == AUTH_CHANGE_ADDRESS`, whose `data` calls the precompile:

```solidity
interface IAuthChange {
    /// @param codeDelegate empty keeps the current delegate, 20 zero bytes clears it, otherwise sets it.
    /// @param salt empty, or 32 bytes when claiming a derived EOA from empty code.
    /// @param auth empty on a direct claim, otherwise an auth blob over auth_change_digest.
    function applyAuthChange(
        bytes32 commitment,
        bytes calldata codeDelegate,
        bytes calldata salt,
        bytes calldata auth
    ) external;
}
```

- The precompile succeeds only as the top-level target of frame `0` in a frame transaction (`mode == DEFAULT`, `flags == 0`, `value == 0`), before `sender_approved` is set. Any other call reverts.
- The change applies to `tx.sender`, with `auth_change_digest` (when `auth` is non-empty) computed from `tx.chain_id`, `tx.sender`, and `tx.nonce`. The precompile does not modify the nonce: the sender's `APPROVE` consumes `tx.nonce` as usual, and EIP-8141 requires a subsequent `VERIFY` frame for `tx.sender` to approve before the transaction can be valid.
- If the `auth_change` frame reverts, the transaction is invalid, as for a failed `VERIFY` frame.
- The designator write is charged as a code deposit of `AUTH_AND_CODE_LENGTH` bytes under the frame transaction's gas model, plus (when `auth` is non-empty) the authentication cost of `auth`.
- The effect is visible to later frames: `tx.sender`'s `VERIFY` frame authenticates against the newly installed designator.
- On success the precompile SHOULD emit a log `AuthChanged(address indexed account, bytes32 commitment, address codeDelegate)`, with `codeDelegate = address(0)` when the resulting designator has none.

#### Public Mempool

- An `auth_change` frame MAY occupy the `deploy` position (frame `0`) in each recognized validation prefix, in place of a `deploy` frame.
- A validation prefix whose frames are designator code or extended default code authenticated by `K1_AUTHENTICATOR` or a chain-accepted authenticator, `auth_change` frames, or EIP-8141's existing protocol-defined species MAY be evaluated directly. Otherwise the authenticator `STATICCALL` is simulated under EIP-8141's validation trace and opcode rules.
- Authenticator execution gas counts against `MAX_VERIFY_GAS`.

### Interaction with EIP-8130

On chains where [EIP-8130](./eip-8130.md) is also active:

- On an empty-code account `A`, an auth blob that satisfies `authenticate_root(A, hash, auth)` (an unsalted derived EOA's birth root actor) is `A`'s implicit root actor alongside EIP-8130's implicit secp256k1 self-actor, holding every capability (`CONFIG`, `OPERATOR`, and `PAYER`) with no Keystore storage.
- Installing an `0xef0101` designator takes the place of EIP-8130's EIP-7851 retirement and retires both implicit empty-code paths. On an auth-designated account, an auth blob that satisfies `authenticate_root` holds every capability (`CONFIG`, `OPERATOR`, and `PAYER`).
- When an auth blob does not satisfy `authenticate_root`, the `actorId` already returned by `authenticator` resolves through the Keystore as EIP-8130 specifies, without calling `authenticator` a second time.
- The Keystore's `authenticateActor` SHOULD resolve `authenticate_root` the same way, so EVM consumers see the same root authority as the protocol.

### Acceptance Policy

Chains choose which authenticators they accept on transaction validation paths (EIP-8430 `sender_auth`, `payer_auth`, and `0x05` `auth`, and EIP-8141 designator code, extended default code, and `auth_change` frames), following [EIP-8130](./eip-8130.md)'s acceptance policy: **permissive** chains accept any authenticator that returns within `MAX_AUTHENTICATION_GAS`, and **canonical-only** chains accept only a fixed set at enshrined costs. Wallets SHOULD NOT derive from or commit to a root actor whose authenticator a target chain does not accept, because the account could then not originate or pay for transactions there.

## Rationale

### Why Derive EOA Addresses from a Commitment and Salt?

A smart-account `CREATE2` address commits to a factory address and `initCodeHash`, which couples the address to wallet bytecode and requires code deployment before first use. Deriving `keccak256(0x7905 ‖ commitment ‖ salt)[12:]` commits only to root authority and an optional 32-byte `salt`:

- **No secp256k1 key at birth.** Passkey, post-quantum, and threshold accounts are native EOAs from creation, rather than secp256k1 EOAs that must sign a migration transaction with a throwaway elliptic-curve key.
- **Same EOA address on every chain.** When the stateless authenticator is a precompile or deployed deterministically via [EIP-7997](./eip-7997.md), the derived address is identical across L1 and every L2, and can receive funds before the authenticator is deployed or this proposal is active.
- **Zero code and zero storage by default.** With `salt = bytes32(0)`, an empty-code account authenticates directly against `derive_address(C, bytes32(0)) == account`. Unrotated accounts without wallet code pay no `11000`-gas code deposit, add no code-trie entries, keep `EXTCODESIZE == 0` (preserving `onERC721Received` and `isContract` compatibility), work immediately as sponsored `payer`s on any chain, and run in two frames (`VERIFY` + `SENDER`) on EIP-8141.
- **`salt` is never carried after claiming.** A non-zero `salt` lets one credential (such as a single synced WebAuthn passkey or hardware key) derive multiple independent accounts, or blind the commitment before first use. Supplying `salt` once in an authority change writes `0xef0101 ‖ commitment`, after which `salt` is never stored in state or sent in later transactions.
- **Disjoint preimage space.** `0x7905 ‖ commitment ‖ salt` is 66 bytes starting with `0x79` (`< 0xc0`), making it disjoint from 64-byte secp256k1 public keys, RLP-encoded `CREATE` preimages (first byte `>= 0xc0`), 85-byte `0xff` `CREATE2` preimages, and 55-byte `0xef0100` delegation-clone preimages.

### Why Zero Extra Signature on a Direct Claim?

When an empty-code derived EOA claims its own birth commitment (`derive_address(commitment, salt) == sender`), `commitment` is already bound to `sender` by the address hash, and the transaction's own authentication (`sender_auth` in EIP-8430, or `tx.sender`'s `VERIFY` frame in EIP-8141) already verifies a signature opening `commitment` over a digest that covers `code_delegate` and the transaction body. Requiring a second signature in `auth` from the same key would double signature bytes and verification gas for no security gain, which is acute for multi-kilobyte post-quantum signatures. When `commitment` differs from the birth commitment (`C_0 -> C_1`), `auth` is non-empty and proves `C_0` while sender authentication proves `C_1`, letting an account rotate its birth key on a fresh chain without `C_0` ever remaining active there.

### Why `0xef0101`?

It is the next designator version after [EIP-7702](./eip-7702.md)'s `0xef0100`. [EIP-7851](./eip-7851.md) used the same byte for a 23-byte ECDSA-disabled delegation, but this proposal replaces EIP-7851, and the two never coexist on a chain, so the byte has one meaning wherever this proposal is active. A chain that has already activated EIP-7851 can assign any other unused `0xef01xx` version without changing anything else in this proposal.

### Why Replace EIP-7851?

EIP-7851 lets wallet code retire the secp256k1 key and change its own delegate with `SETSELFDELEGATE`, which puts root authority in wallet code. It also allows retiring the key without installing any replacement authority. This proposal retires the key only by installing a root commitment, and puts both authority changes and delegate changes behind the root actor rather than behind wallet code.

### Why a Commitment?

The protocol already learns both halves of the root actor from every authorization: `authenticator` from the auth blob, and `actorId` from `authenticate()`'s return value. Hashing them into 32 bytes costs no witness, saves 20 bytes in every designator, gives `derive_address` and `0xef0101` a single 32-byte authority handle, and lets `actorId` itself commit to a threshold configuration or Merkle root of keys. Wallets keep the `(authenticator, actorId)` preimage alongside key material.

The `0x05` entry and `applyAuthChange` carry only `commitment`, because usability of the new commitment is proven by the installing transaction's own authentication, and the rule `signer != account` in `resolve_actor_commitment` prevents an account from re-committing to its own secp256k1 address.

### Why No Version?

The root actor is an admin key. It signs only transactions and authority changes, and both are bound to the transaction nonce, so no signature it produces can be replayed. Application signatures, session keys, and their revocation belong to the account's code, which can manage them however the wallet needs. A design in which the root key also signs application messages needs a version in its commitment and signature digests, so that a rotation revokes outstanding signatures, and pays for it by voiding long-lived ones such as payment-channel vouchers on every rotation. Decoupling authority from execution avoids both.

### Why a Separate Signature Only When Changing Keys?

Replacing one key with another (`k1 -> C_1`, `C_0 -> C_1` at claim, or `C -> C'`) requires approval from the outgoing authority and proof that the incoming key opens the new commitment. Direct claims (`C_0 -> C_0`) and `codeDelegate`-only updates on EIP-8430 (`0x01`) do not change authority, so they ride on `sender_auth` with a single signature.

### Why Does the Transaction Nonce Cover the Change?

An authority change, like an [EIP-8430](./eip-8430.md) delegation entry, is part of the transaction that uses it. Binding its digest to the transaction's chain, sender, and nonce makes it valid in exactly one transaction slot, and inclusion consumes that slot. No separate counter or extra nonce increment is needed, and because nonces only increase, an old change can never be replayed, even after the account returns to an earlier root actor. The cost is that rotations are per chain: rotating on several chains takes one transaction per chain, whereas birth derivation works across all chains with zero writes.

### Why Can't Delegate Code Approve or Change Authority?

The point of separating authority from execution is that wallet code cannot exercise root authority. If an EIP-8141 `VERIFY` frame ran the code delegate, or if delegate code could call `APPROVE` or write its own designator, a bug in the delegate would compromise the root key. Session keys and policies registered by the account's code act through calls into that code, made by callers that originate their own transactions, as with [EIP-8130](./eip-8130.md) policy grants. For the same reason, there is no recovery hook in the code delegate: recovery belongs in a threshold or guardian authenticator.

### Why a Precompile at Frame `0` for Frame Transactions?

[EIP-8141](./eip-8141.md) has no `account_changes` field. Placing `AUTH_CHANGE_ADDRESS` in frame `0` (`DEFAULT` mode, `flags == 0`, `value == 0`) matches EIP-8141's `deploy` slot, keeps the frame outside atomic batches, binds the change to `tx.nonce`, and guarantees that `tx.sender`'s subsequent `VERIFY` frame authenticates against the newly installed commitment.

### Relationship to EIP-8130

[EIP-8130](./eip-8130.md)'s Keystore supports many actors per account with capability scopes and expiry. This proposal is the base EOA layer beneath it: one root actor with full authority, derived in the address at birth and stored in code on rotation. The two compose without redundant authenticator calls.

## Backwards Compatibility

Existing accounts and [EIP-7702](./eip-7702.md) delegations are unchanged, and no existing account is designated automatically. [EIP-3541](./eip-3541.md) ensures no deployed contract begins with `0xef`. This proposal replaces [EIP-7851](./eip-7851.md); a chain that has already activated EIP-7851 must either choose a different prefix or migrate existing 23-byte `0xef0101` accounts.

Unclaimed derived EOAs (`salt = bytes32(0)`) have empty code, so `EXTCODESIZE == 0` and token transfer callbacks such as `onERC721Received` behave identically to secp256k1 EOAs. Once an `0xef0101` designator is written, `EXTCODESIZE` is `35` or `55` (as `23` for EIP-7702): a 35-byte account without a `codeDelegate` runs as empty code despite non-zero `EXTCODESIZE`, so `isValidSignature` and `onERC721Received` calls to it fail unless a `codeDelegate` is set. Tools that detect delegated EOAs solely by `0xef0100` need updating for `0xef0101`.

Installing an `0xef0101` designator is irreversible for an account's original secp256k1 key and for any derived birth commitment.

## Test Cases

With authenticator `P = 0x1111111111111111111111111111111111111111`, `actorId` `X = 0x2222222222222222222222222222222222222222222222222222222222222222`, code delegate `W = 0x3333333333333333333333333333333333333333`, and salt `S = 0x4444444444444444444444444444444444444444444444444444444444444444`:

```
C   = root_commitment(P, X)          = 0xc79761b5ddf63059dd050076b5c139c8d8c57e6d6f602b3cc06eaba8d70db9bc
A_0 = derive_address(C, bytes32(0))  = 0x97ff1f88a7385c912e5c2ff09cf3958f42031cc2
A_S = derive_address(C, S)           = 0x5a489a50729e37a29d37381baaac3fdc0541e617

35-byte designator: 0xef0101 ‖ C
55-byte designator: 0xef0101 ‖ C ‖ 3333333333333333333333333333333333333333

auth_change_digest(chain_id=1, sender=A_0, nonce=0, commitment=C, code_delegate=W)
  = 0xf2827f71d188d493ccc4dc38a92ba266ffdd05acef12f1aedb539173e9ea1b06
```

Transactions with no authority change:

| Account | `code(account)` | `sender_auth` / `payer_auth` | Result |
|---|---|---|---|
| `A_0` | empty | root actor `(P, X)` | Valid; `code(A_0)` stays empty |
| `A_S` | empty | root actor `(P, X)` | Invalid: `salt != bytes32(0)` must be claimed first |
| `A_0` | 35-byte `C'` (`C' != C`) | birth actor `(P, X)` | Invalid: birth key retired once designated |

Authority changes, each in a transaction whose sender authentication opens the installed `commitment`:

| Sender | `code(sender)` before | Change `(commitment, code_delegate, salt)` | `auth` | Result |
|---|---|---|---|---|
| `A_0` | empty | `(C, W, bytes32(0))` | empty | 55-byte `C ‖ W` (single-sig delegate attach + pin) |
| `A_S` | empty | `(C, empty, S)` | empty | 35-byte `C` (single-sig salted claim) |
| `A_S` | empty | `(C', empty, S)` | birth actor `(P, X)` | 35-byte `C'` (claim and rotate; `C` never active) |
| `A_S` | empty | `(C', empty, S)` | empty | Invalid: `derive_address(C', S) != A_S` |
| `E` (k1 EOA) | empty | `(C, empty, empty)` | secp256k1 by `E` | 35-byte `C` |
| `E` (k1 EOA) | `0xef0100 ‖ W` | `(C, empty, empty)` | secp256k1 by `E` | 55-byte `C ‖ W` |
| `E` (k1 EOA) | `0xef0100 ‖ W` | `(C, 20 zero bytes, empty)` | secp256k1 by `E` | 35-byte `C` |
| `A_0` | 35-byte `C` | `(C', W, empty)` | root actor `(P, X)` | 55-byte `C' ‖ W` |
| `E` | 35-byte `C` | `(C', empty, empty)` | secp256k1 by `E` | Invalid: ECDSA retired |
| `E` | empty | `(root_commitment(K1_AUTHENTICATOR, bytes32(E)), empty, empty)` | secp256k1 by `E` | Invalid: `signer == E` rejected |
| contract | deployed bytecode | any | any | Invalid: not eligible |

EIP-8430 delegation entries (`0x01`):

| Sender | `code(sender)` before | `sender_auth` | Entry | Result |
|---|---|---|---|---|
| `A_0` | 55-byte `C ‖ W` | root actor `(P, X)` | `[0x01, address(0), 0]` | 35-byte `C` |
| `A_0` | empty | root actor `(P, X)` | `[0x01, W, 0]` | Invalid: unclaimed derived EOA must use `0x05` |
| `E` | empty | secp256k1 by `E` | `[0x01, W, 1]` | Invalid: `disable_ecdsa` must be `0` |

## Reference Implementation

```python
PREFIX = bytes.fromhex("ef0101")
AUTH_CHANGE_TYPE = bytes.fromhex("7903")
AUTH_COMMITMENT_TYPE = bytes.fromhex("7904")
AUTH_ADDRESS_TYPE = bytes.fromhex("7905")
ZERO32 = bytes(32)

def is_auth_designated(code: bytes) -> bool:
    return code[:3] == PREFIX and len(code) in (35, 55)

def root_commitment(authenticator: bytes, actor_id: bytes) -> bytes:
    return keccak256(AUTH_COMMITMENT_TYPE + authenticator + actor_id)

def derive_address(commitment: bytes, salt: bytes) -> bytes:
    return keccak256(AUTH_ADDRESS_TYPE + commitment + salt)[12:]

def resolve_actor_commitment(account: bytes, digest: bytes, auth: bytes):
    if len(auth) < 20:
        return None
    authenticator, data = auth[:20], auth[20:]
    if authenticator == K1_AUTHENTICATOR:
        signer = recover_canonical_rsv(digest, data)  # low-s, v in {27, 28}, len 65
        if signer is None or signer == account:
            return None
        actor_id = left_pad_32(signer)
    else:
        ok, ret = static_call(
            caller=ENTRY_POINT, to=authenticator,
            data=encode_authenticate(digest, data), gas=MAX_AUTHENTICATION_GAS,
        )
        if not ok or len(ret) != 32 or ret == ZERO32:
            return None
        actor_id = ret
    return root_commitment(authenticator, actor_id)

def authenticate_root(state, account: bytes, digest: bytes, auth: bytes) -> bool:
    code = state[account].code
    c = resolve_actor_commitment(account, digest, auth)
    if c is None:
        return False
    if is_auth_designated(code):
        return c == code[3:35]
    if len(code) == 0:
        return derive_address(c, ZERO32) == account
    return False

def apply_auth_change(state, tx, commitment: bytes, code_delegate: bytes, salt: bytes, auth: bytes):
    sender = tx.sender
    code = state[sender].code
    assert len(commitment) == 32 and len(code_delegate) in (0, 20) and len(salt) in (0, 32)

    digest = keccak256(AUTH_CHANGE_TYPE + rlp([tx.chain_id, sender, tx.nonce, commitment, code_delegate]))
    if len(salt) == 32:
        assert len(code) == 0
        if len(auth) == 0:
            assert derive_address(commitment, salt) == sender
        else:
            c0 = resolve_actor_commitment(sender, digest, auth)
            assert c0 is not None and derive_address(c0, salt) == sender
        current_delegate = None
    else:
        assert len(auth) > 0
        if len(code) == 0 or (len(code) == 23 and code[:3] == bytes.fromhex("ef0100")):
            assert auth[:20] == K1_AUTHENTICATOR and recover_canonical_rsv(digest, auth[20:]) == sender
            current_delegate = code[3:23] if code else None
        elif is_auth_designated(code):
            assert resolve_actor_commitment(sender, digest, auth) == code[3:35]
            current_delegate = code[35:55] if len(code) == 55 else None
        else:
            raise Invalid("sender not eligible")

    if len(code_delegate) == 0:
        next_delegate = current_delegate
    elif code_delegate == bytes(20):
        next_delegate = None
    else:
        next_delegate = code_delegate

    state[sender].code = PREFIX + commitment + (next_delegate or b"")
    # The caller then authenticates tx.sender against the new code; failure invalidates the transaction.
```

## Security Considerations

**Address-derivation strength, grinding, and commitment pinning.** Grinding hardness comes from the hash width rather than authenticator cryptography: even on a canonical-only chain an attacker can fix one valid `C_attacker` and grind `salt` at one `keccak256` per trial, and on a permissive chain a trivial authenticator that echoes `actorId` from calldata achieves the same rate with `salt = bytes32(0)`. Before an `0xef0101` designator is written, an unclaimed derived EOA is bound by its 160-bit address (`derive_address`), giving the same `2^160` classical second-preimage bound (`2^80` sequential `keccak256` iterations under Grover's algorithm) as every counterfactual `CREATE2` address, and a `2^80` classical birthday bound when an attacker chooses the address (such as colliding `(C_honest, salt_1)` with `(C_attacker, salt_2)` before the address is claimed). Unlike a secp256k1 EOA that has revealed its public key, an unclaimed derived EOA has no elliptic-curve public key behind its hash-derived address, so Shor's algorithm does not apply. Once `0xef0101 ‖ commitment` is written (via rotation, delegation, or a zero-extra-signature direct claim `(C, empty, salt)`), `derive_address` is permanently disabled and `authenticator` is bound inside the stored 256-bit `commitment`, raising preimage resistance on that chain to `2^256` classical / `2^128` quantum regardless of permissive authenticators. Counterparties funding an address chosen by another party SHOULD require the commitment to be pinned on chain (or randomize `salt` via commit-reveal) before depositing large value.

**Cross-chain authenticator addresses.** `derive_address` hashes `authenticator`'s 20-byte address inside `commitment`. To keep a derived EOA's address identical and spendable on every chain, wallets MUST use authenticators at chain-invariant addresses — either protocol-assigned addresses or stateless immutable contracts deployed via deterministic `CREATE2` ([EIP-7997](./eip-7997.md)) with identical initcode.

**Irreversible key retirement.** Installing a designator permanently retires an EOA's secp256k1 self-key and any derived birth commitment at the protocol level. If the active root actor's key is lost, the account is unrecoverable unless the root actor itself provides recovery. In both transports the transaction that installs a commitment is authenticated by a root actor that opens it, so a wrong commitment or an unusable authenticator makes the installing transaction invalid rather than bricking the account.

**Commitment preimage.** Neither a derived address nor a designator reveals `(authenticator, actorId)` in the clear (nor `salt` before claiming). Wallets MUST retain the `(authenticator, actorId, salt)` preimage; after any transaction on chain, `authenticator` and the public key material in the auth blob also appear in transaction history.

**Per-chain rotation.** Derived EOAs share one birth address across all chains without writes, whereas authority changes are bound to one `chain_id`. An account that rotates `C_0 -> C_1` or migrates from secp256k1 on one chain still accepts `C_0` or its secp256k1 key on chains where it has not yet applied a change. If `C_0` is compromised before an account ever transacts on another chain, the user SHOULD submit a claim-and-rotate change (`salt` + `auth` from `C_0`, `sender_auth` from `C_1`) on each chain where the account holds value.

**Authenticator trust.** An account trusts its authenticator's code permanently. An upgradeable authenticator (a proxy, or code that depends on mutable state) hands control of every account that uses it to whoever can upgrade it. Authenticators SHOULD be immutable and stateless. Chains with a canonical-only acceptance policy limit validation to a reviewed set.

**Shared actors.** One root actor MAY control multiple accounts (for example, one passkey deriving several accounts via distinct `salt` values). Every digest this proposal authenticates binds the target account (`sender` in `auth_change_digest`, and `sender` / `payer` in the EIP-8430 and EIP-8141 signature hashes), so a signature for one account cannot be replayed on another.

**Execution is still powerful.** Separating authority from execution protects the root key, not the account's assets. A code delegate runs as the account and can move its funds, and session keys it registers are only as safe as its code. What it cannot do is approve EIP-8141 frames, change the root commitment or the code delegate, or re-enable a retired key.

**Mempool denial of service.** Authenticator calls run during validation. Each is bounded by `MAX_AUTHENTICATION_GAS` (and by `MAX_VERIFY_GAS` on EIP-8141), and permissive chains MUST apply the EIP-8141 validation trace rules or equivalent storage and opcode restrictions so that validity depends only on state the mempool tracks. Because neither an empty-code derived address nor a designator reveals `authenticator` before `authenticate()` returns, a node cannot reject a blob naming the wrong authenticator statically; permissive chains SHOULD verify fee payment solvability and rate-limit failed authentications per peer and per account. A pending transaction is invalidated when the sender's or payer's code, the sender's nonce, or state read by a non-canonical authenticator changes.

**Recovery.** There is no protocol fallback for a lost root key. Accounts that need social or multisig recovery SHOULD use a threshold or guardian authenticator as their root actor, or register recovery actors in the [EIP-8130](./eip-8130.md) Keystore.

## Copyright

Copyright and related rights waived via [CC0](../LICENSE.md).
